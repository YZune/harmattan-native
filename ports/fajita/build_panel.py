#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Reproduce the pinned arm64 panel, sensor and haptics modules on macOS. No USB or network."""
import argparse
from contextlib import nullcontext
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile

import ams641rw
from image import file_sha, require, sha
import packages
import vibra

SRC = Path(__file__).resolve().parent


def config(kernel, lock):
    require(sha(kernel) == lock['vmlinuz'], 'unexpected kernel')
    image = gzip.decompress(kernel)
    start, end = b'IKCFG_ST\x1f\x8b', b'IKCFG_ED'
    require(image.count(start) == image.count(end) == 1, 'ambiguous IKCONFIG')
    data = gzip.decompress(image[image.index(start)+8:image.index(end)])
    require(sha(data) == lock['panel_state']['kconfig_sha256'] and
            b'\n# CONFIG_MODVERSIONS is not set\n' in data, 'wrong kernel configuration')
    return data, image


def host_headers(folder, elf):
    folder.mkdir()
    (folder/'elf.h').write_bytes(elf)
    endian = ['#pragma once', '#include <libkern/OSByteOrder.h>', '#include <machine/endian.h>']
    swap = ['#pragma once', '#include <stdint.h>']
    for n in (16, 32, 64):
        swap.append(f'#define bswap_{n}(x) __builtin_bswap{n}(x)')
        for short, long in (('le', 'Little'), ('be', 'Big')):
            endian.append(f'#define {short}{n}toh(x) OSSwap{long}ToHostInt{n}(x)')
            endian.append(f'#define hto{short}{n}(x) OSSwapHostTo{long}Int{n}(x)')
    (folder/'endian.h').write_text('\n'.join(endian)+'\n')
    (folder/'byteswap.h').write_text('\n'.join(swap)+'\n')
    # Only file2alias.o needs the Linux and Darwin uuid_t declarations separated.
    (folder/'darwin-uuid.h').write_text(''.join(f'#include <{name}.h>\n' for name in
        ('sys/types', 'uuid/uuid', 'unistd', 'stdlib', 'stdio', 'sys/stat', 'fcntl', 'sys/mman'))
        + '#define uuid_t linux_file2alias_uuid_t\n')


def environment(tools, work):
    return dict(PATH=f'{tools}:/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin',
                KBUILD_BUILD_USER='local', KBUILD_BUILD_HOST='fajita', LC_ALL='C',
                KBUILD_BUILD_TIMESTAMP='Sat Dec 12 08:00:00 UTC 2026',
                TMPDIR=str(work), MAKE_TMPDIR=str(work))


def kbuild_args(work, make, directory, compiler, jobs):
    headers = work/'host-headers'
    return [make, '-C', work/'linux', f'O={directory}', f'-j{jobs}', 'ARCH=arm64', 'LLVM=1',
            f'CC={compiler}', 'HOSTCC=/usr/bin/clang', 'HOSTCXX=/usr/bin/clang++',
            f'HOSTCFLAGS=-I{headers}', f'HOSTCFLAGS_file2alias.o=-include {headers}/darwin-uuid.h']


def build(args):
    require((platform.system(), platform.machine()) == ('Darwin', 'arm64'), 'macOS arm64 only')
    os.umask(0o077)
    out = args.out.resolve()
    require(re.fullmatch(r'[A-Za-z0-9_./-]+', str(out)), 'Kbuild requires a simple output path')
    require(1 <= args.jobs <= 16, 'expected between 1 and 16 jobs')
    native = args.native.resolve(strict=True)
    tools = native/'llvm/bin'
    make = args.make.resolve(strict=True)
    require('GNU Make 4.4.1' in subprocess.check_output([make, '--version'], text=True),
            'expected GNU Make 4.4.1')
    lock = json.loads((SRC/'inputs.json').read_bytes())
    state = lock['panel_state']
    with args.source.open('rb') as f:
        require(hashlib.file_digest(f, 'sha512').hexdigest() == state['kernel_source_sha512'],
                'wrong SDM845 kernel source')
    driver = args.driver.read_bytes()
    require(sha(driver) == lock['ams641rw']['source_sha256'], 'wrong upstream panel driver')
    elf = (native/'sysroot/usr/include/elf.h').read_bytes()
    require(sha(elf) == state['elf_header_sha256'], 'wrong native SDK elf.h')
    with packages.payload(args.kernel_apk, lock['packages']['kernel.apk']) as archive:
        kernel = archive.extractfile('boot/vmlinuz').read()
        dtb = archive.extractfile('boot/dtbs/qcom/sdm845-oneplus-fajita.dtb').read()
    base, actual = config(kernel, lock)
    ams641rw.bind(dtb, lock)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    if args.keep_kbuild:
        require(args.trials, '--keep-kbuild requires --trials')
        (out/'kbuild').mkdir()
    # Intermediate kernel objects supply only the built-in export list. Neither
    # this object tree nor a locally linked kernel goes in the phone image.
    scratch = nullcontext(out/'kbuild') if args.keep_kbuild else tempfile.TemporaryDirectory(dir=out)
    with scratch as tmp, (out/'build.log').open('xb') as log:
        work = Path(tmp)
        env = environment(tools, work)
        linux, headers = work/'linux', work/'host-headers'
        symbols, obj, modules = work/'symbols', work/'objects', work/'modules'
        linux.mkdir()
        host_headers(headers, elf)
        ams641rw.prepare(driver, lock, modules)
        for path in (symbols, obj):
            path.mkdir()
            (path/'.config').write_bytes(base)

        def run(*command):
            subprocess.run(command, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=log,
                           stderr=subprocess.STDOUT, check=True)

        run('/usr/bin/tar', '-xzf', args.source.resolve(), '--strip-components=1', '-C', linux)

        def kbuild(directory, compiler, goal, *flags):
            print('Kbuild', goal, flush=True)
            run(*kbuild_args(work, make, directory, compiler, args.jobs), *flags, goal)

        kbuild(obj, '/usr/bin/clang', 'modules_prepare')
        exports = symbols/'vmlinux.symvers'
        if args.exports:
            shutil.copyfile(args.exports, exports)
            require(file_sha(exports) == lock['ram_modules']['exports'], 'wrong built-in export table')
        else:
            kbuild(symbols, 'clang', 'modpost', 'KBUILD_MODULES=')
        shutil.copyfile(exports, obj/'Module.symvers')
        names = {x.split()[1] for x in exports.read_text().splitlines()}

        def publish(directory, name, output, digest):
            path = work/(output+'.ko')
            source = directory/(name+'.ko')
            strip = ('--strip-debug', '--remove-section=.note.gnu.build-id')
            if name == 'fajita_vibra':
                # Apple Clang gives the outlined short-circuit handler only
                # 4-byte alignment. Preserve its code and ftrace entries.
                run(tools/'llvm-objcopy', *strip, '--set-section-alignment=.text.unlikely.=8', source, path)
                vibra.check_ftrace(subprocess.check_output([tools/'llvm-readelf', '-SWr', path],
                                                          text=True, env=env))
            else:
                run(tools/'llvm-strip', *strip, '-o', path, source)
            require(file_sha(path) == digest, 'unexpected module '+output)
            refs = subprocess.check_output([tools/'llvm-nm', '-u', path], text=True, env=env)
            require(refs and all(k in names and k.encode()+b'\0' in actual
                                 for k in (line.split()[-1] for line in refs.splitlines())),
                    'unknown kernel reference in '+name)
            print(path.name, file_sha(path), flush=True)

        kbuild(obj, '/usr/bin/clang', 'modules', f'M={modules}')
        for name, field in [('fajita_ams641rw', 'sha256'), ('fajita_panel_state', 'state_sha256')]:
            publish(modules, name, name, lock['ams641rw'][field])
        for key in ('apds', 'accel', 'vibra'):
            folder = work/key
            folder.mkdir()
            pin = lock['hardware'][key]
            for name, digest in pin['source'].items():
                require(file_sha(SRC/name) == digest, 'changed board driver '+name)
                shutil.copyfile(SRC/name, folder/name)
            module = 'fajita_'+key
            if key == 'vibra':
                driver = vibra.adapt((linux/vibra.UPSTREAM).read_bytes(), pin)
                require(sha(driver) == pin['adapted'], 'unexpected SPMI haptics adaptation')
                (folder/(module+'.c')).write_bytes(driver)
            (folder/'Kbuild').write_text(f'obj-m := {module}.o\n')
            kbuild(obj, '/usr/bin/clang', 'modules', f'M={folder}')
            publish(folder, module, module, pin['sha256'])
        if args.trials:
            import hot_modules
            require(b'\nCONFIG_MODULE_UNLOAD=y\n' in base, 'the kernel must support normal removal')
            for key, digest in lock['ram_modules']['kernel'].items():
                folder = work/key
                folder.mkdir()
                hot_modules.prepare_kernel(key, folder, lock)
                kbuild(obj, '/usr/bin/clang', 'modules', f'M={folder}')
                publish(folder, 'fajita_trial', key, digest)
            display = {'panel': lock['ram_modules']['panel'], **lock['ram_modules']['display']}
            display.update(lock['ram_modules']['live'])
            for key, digest in display.items():
                folder = work/key
                folder.mkdir()
                name = hot_modules.prepare_display(key, folder, modules, lock)
                kbuild(obj, '/usr/bin/clang', 'modules', f'M={folder}')
                publish(folder, name, key, digest)
            require(file_sha(exports) == lock['ram_modules']['exports'], 'unexpected trial export table')
            shutil.copyfile(exports, out/'vmlinux.symvers')
        for path in work.glob('*.ko'):
            path.rename(out/path.name)
        if args.keep_kbuild:
            import rebuild_module
            rebuild_module.record(out, make, tools)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--kernel-apk', type=Path, required=True)
    p.add_argument('--source', type=Path, required=True, help='pinned SDM845 .tar.gz')
    p.add_argument('--driver', type=Path, required=True, help='Linux v6.19 single panel .c file')
    p.add_argument('--make', type=Path, required=True, help='path to GNU Make 4.4.1')
    p.add_argument('--native', type=Path, required=True, help='native SDK with llvm and sysroot')
    p.add_argument('--out', type=Path, required=True, help='new directory on a local filesystem')
    p.add_argument('--jobs', type=int, default=6)
    p.add_argument('--trials', action='store_true', help='also reproduce the pinned RAM trial modules')
    p.add_argument('--keep-kbuild', action='store_true', help='retain a private Kbuild tree for rebuild_module.py')
    p.add_argument('--exports', type=Path, help='reuse the pinned vmlinux.symvers instead of a kernel rebuild')
    build(p.parse_args())
