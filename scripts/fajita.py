#!/usr/bin/env python3
"""Prepare a private toolchain and build or verify an offline 6T image. No device access."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tarfile
import tempfile

import dependencies as dep
from tools.host import cross
from tools.host import host_resources as resources
import image_store
import original_media
from tools.host import host_work as scratch
from tools.host.host_work import MAKE, SHADERS
from image import require

ROOT = Path(__file__).resolve().parents[1]
PORT = ROOT/'ports/fajita'
SCRIPTS = ROOT/'scripts'
HOSTS = {
    ('Darwin', 'arm64'): ('macOS-ARM64', 'f260f4f7c0d430828a81ae8a3826a1d63fc0963ec2459489308cc23b1f7eab4f'),
    ('Linux', 'aarch64'): ('Linux-ARM64', '805efad2bb91cb4967fa569e0881d10c0f69c04461cf671cccbae19f547acc34'),
    ('Linux', 'x86_64'): ('Linux-X64', 'df0e1ecf16caf3489a272a5eea4eec9b0d82878f6477fa309504f918a0006384'),
}
PYTHON = [sys.executable, '-B']
# Include the actual executables behind clang, ld.lld, readelf and strip.
LLVM_BINARIES = set(cross.TOOLS) | {
    'clang-'+cross.VERSION.split('.')[0], 'clang-cpp', 'lld', 'llvm-readobj',
    'llvm-link', 'llvm-ranlib', 'llvm-addr2line', 'llvm-symbolizer', 'llvm-size',
}


def llvm_members(archive):
    """Keep Clang resources and shared libraries, skip IDEs and LLVM development archives."""
    for member in archive:
        parts = Path(member.name).parts[1:]
        if len(parts) >= 2:
            folder, name = parts[:2]
            if folder == 'bin' and name not in LLVM_BINARIES:
                continue
            if folder == 'include' and name != 'c++':
                continue
            if folder == 'lib' and len(parts) == 2 and name.endswith('.a'):
                continue
        yield member


def tool_sources(host, *, shaders):
    require(host in HOSTS, 'unsupported build host')
    platform_name, sha = HOSTS[host]
    llvm = 'LLVM-'+cross.VERSION+'-'+platform_name+'.tar.xz'
    rows = [dep.Source('tools/'+llvm, 'llvm/'+llvm, sha, 'TOOLCHAIN_INPUTS'),
            dep.Source('tools/'+MAKE+'.tar.gz', 'gnu/'+MAKE+'.tar.gz',
                       'dd16fb1d67bfab79a72f5e8390735c49e3e8e70b4945a15ab1f81ddb78658fb3', 'TOOLCHAIN_INPUTS')]
    if shaders:
        rows.append(dep.Source('tools/'+SHADERS+'.tar.gz', 'glslang/11.0.0',
                               '3c8004dd19c88dce18077338b565450c330ca207066c4284d3024dcd1840736e',
                               'TOOLCHAIN_INPUTS'))
    return rows


def run(args, env, log, *, cwd=ROOT):
    """Keep child output and diagnostics (including any image IDs) local."""
    print('Running', log.stem, flush=True)
    with open(log, 'xb', opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        status = scratch.execute(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                 stdout=stream, stderr=subprocess.STDOUT)
    require(status == 0, 'step failed, see private '+log.name)


def tools(args, env, rows):
    out = args.work
    if args.cache:
        args.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    for row in rows:
        # Extract only after checking the whole immutable upstream archive.
        path = out/'archives'/Path(row.target).name
        print('Preparing / 准备工具', path.name, flush=True)
        dep.acquire(row, path, args.cache, args.fetch, env)
        print('Extracting / 解压', path.name, flush=True)
        with tarfile.open(path, 'r:*') as archive:
            members = llvm_members(archive) if row.origin.startswith('llvm/') else None
            archive.extractall(out, members=members, filter='data')
    (out/Path(rows[0].target).name.removesuffix('.tar.xz')).rename(out/'llvm')
    cross.check_tools(out/'llvm/bin')
    run(['./configure', '--without-guile', '--disable-nls'], env, args.out/'configure.log', cwd=out/MAKE)
    run(['make', '-j', str(args.jobs)], env, args.out/'make.log', cwd=out/MAKE)
    if args.shaders:
        build = out/'glslang-build'
        run(['cmake', '-S', out/SHADERS, '-B', build, '-G', 'Ninja', '-DCMAKE_BUILD_TYPE=Release',
             '-DENABLE_OPT=OFF', '-DENABLE_PCH=OFF', '-DENABLE_CTEST=OFF', '-DENABLE_SPVREMAPPER=OFF',
             '-DBUILD_EXTERNAL=OFF', '-DENABLE_HLSL=OFF'], env, args.out/'shaders-configure.log')
        run(['cmake', '--build', build, '--target', 'glslangValidator', '--parallel', str(args.jobs)],
            env, args.out/'shaders.log')


def environment(tool_dir, inputs):
    env = os.environ.copy()
    env.pop('PANEL_USB_ID', None)
    env['RUSTUP_AUTO_INSTALL'] = '0'
    if tool_dir:
        env.update(LLVM=str(tool_dir/'llvm'), LLVM_BIN=str(tool_dir/'llvm/bin'),
                   GNUMAKE=str(tool_dir/MAKE/'make'), HARMATTAN_ARMEL_CLANG=str(tool_dir/'llvm/bin/clang'))
        shader = tool_dir/'glslang-build/StandAlone/glslangValidator'
        if shader.is_file():
            env['GLSLANG_VALIDATOR'] = str(shader)
        env['PATH'] = env['LLVM_BIN']+os.pathsep+env.get('PATH', os.defpath)
    if inputs:
        env.update(LINUX_INPUTS=str(inputs/'kernel'), MESA_INPUTS=str(inputs/'mesa'))
    return env


def kernel(args, env):
    out = args.out
    dep.check(dep.plan('kernel'), args.inputs)
    run([*PYTHON, SCRIPTS/'doctor.py', 'kernel'], env, out/'doctor.log')
    options = ['--openssl', env['OPENSSL_PREFIX']] if env.get('OPENSSL_PREFIX') else []
    run([*PYTHON, PORT/'build_linux739.py', '--inputs', args.inputs/'kernel',
         '--llvm', env['LLVM_BIN'], '--make', env['GNUMAKE'], '--out', args.work/'build',
         '--jobs', str(args.jobs), '--keep-work', '--bluetooth', '--overlay', *options], env, out/'kernel.log')
    run([*PYTHON, SCRIPTS/'inputs.py', 'bundle-offline', '--check', args.work/'build/bundle'],
        env, out/'verify.log')


def verify(image, rootfs, env, log):
    run([*PYTHON, PORT/'verify.py', image, '--rootfs', rootfs, '--check-shader'], env, log)
    print('Verified boot image, original PR1.3 files and embedded shaders')


def desktop(args, env, panel):
    out, inputs = args.out, args.inputs
    dep.check(dep.plan('offline'), inputs)
    run([*PYTHON, SCRIPTS/'inputs.py', 'bundle-offline', '--check', args.kernel], env, out/'bundle.log')
    env.pop('FAJITA_BUILTINS', None)
    run([*PYTHON, SCRIPTS/'doctor.py', 'desktop'], env, out/'doctor.log')
    run([*PYTHON, SCRIPTS/'inputs.py', 'guest', '--check', args.media], env, out/'media.log')
    guest = json.loads((ROOT/'docs/guest-media.json').read_bytes())
    firmware, installer = [args.media/guest[role]['filename'] for role in ('firmware', 'sdk')]
    if not args.reuse_from:
        run([*PYTHON, PORT/'rootfs.py', '--firmware', firmware, '--lzo-library', env['LZO_LIBRARY'],
             '--out', args.work/'retail'], env, out/'rootfs.log')
    headers = args.reuse_from/'headers' if args.reuse_from else None
    if headers and (headers.exists() or headers.is_symlink()):
        run([*PYTHON, PORT/'sdk_headers.py', '--check', headers], env, out/'headers.log')
    else:
        headers = args.work/'headers'
        run([*PYTHON, PORT/'sdk_headers.py', '--sdk-exe', installer, '--out', headers], env, out/'headers.log')
    mesa = args.mesa or args.work/'mesa'
    if not args.mesa:
        run([*PYTHON, PORT/'freedreno.py', '--inputs', inputs/'mesa', '--llvm', env['LLVM'],
             '--out', mesa, '-j', str(args.jobs), '--keep-work'], env, out/'mesa.log')
    env['FAJITA_BUILTINS'] = str(mesa/'compiler-rt'/cross.BUILTINS)
    rootfs = (args.reuse_from or args.work)/'retail/retail-rootfs.ext4'
    store = args.image_store or (None if scratch.temporary(out) else image_store.default_store(out))
    options = ['--image-store', store] if store else []
    # Older --reuse-from directories remain read-only, even when they have no layer.
    if args.reuse_from and 'HARMATTAN_PR13_CACHE' not in env:
        cache = args.reuse_from/'.harmattan-pr13'
        if os.path.lexists(cache/'retail.z') or os.path.lexists(cache/'retail.z.json'):
            env['HARMATTAN_PR13_CACHE'] = str(cache)
    run([*PYTHON, PORT/'build.py', *options, '--offline', '--pr13-overlay',
         '--linux-739', args.kernel, '--rootfs', rootfs,
         '--packages', inputs/'packages', '--hardware', inputs/'hw-cache',
         '--power-context', headers, '--touch-context', headers,
         '--xorg-inputs', inputs/'xorg', '--mcompositor', mesa/'install/usr',
         '--keyboard', '--system-ui', '--chinese', '--panel-usb', panel,
         '--session-seconds', '180', '--out', out/'desktop'], env, out/'desktop.log')
    verify(out/'desktop', rootfs, env, out/'verify.log')


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['prepare']:
        return dep.main(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='step', required=True)
    plan = commands.add_parser('plan', help='show host resources and estimated peak disk use without writing')
    plan.add_argument('--out', type=Path, default=Path.cwd(), help='planned workspace on the target volume')
    plan.add_argument('--cache', type=Path, help='also check the planned cache volume')
    commands.add_parser('prepare', help='select and verify public inputs (see prepare --help)')
    doctor = commands.add_parser('doctor', help='check local prerequisites')
    doctor.add_argument('scope', nargs='?', default='quick')
    tool = commands.add_parser('tools', help='extract LLVM and build GNU Make locally')
    tool.add_argument('--fetch', action='store_true', help='allow HTTPS for missing tool sources')
    tool.add_argument('--cache', type=Path)
    tool.add_argument('--shaders', action='store_true', help='also build glslangValidator')
    kern = commands.add_parser('kernel', help='build and verify the offline kernel')
    desk = commands.add_parser('desktop', help='build and verify an offline 180-second image')
    desk.add_argument('--kernel', type=Path, required=True, help='verified offline bundle')
    desk.add_argument('--image-store', type=Path, help='private same-volume store shared by retained builds')
    desk.add_argument('--media', type=Path, required=True, help='private N9 firmware and Qt SDK installer')
    reuse = desk.add_mutually_exclusive_group()
    reuse.add_argument('--mesa', type=Path, help='reuse an existing verified Mesa build directory')
    reuse.add_argument('--reuse-from', type=Path, help='reuse the checked rootfs, headers and Mesa from a desktop build')
    check = commands.add_parser('verify', help='recheck a desktop directory')
    check.add_argument('directory', type=Path)
    check.add_argument('--reuse-from', type=Path, help='use the original desktop directory for the checked rootfs')
    for group in (doctor, kern, desk, check):
        group.add_argument('--tools', type=Path, help='use the local toolchain created by tools')
    for group in (doctor, kern, desk):
        group.add_argument('--inputs', type=Path, required=group is not doctor)
    for group in (tool, kern, desk):
        group.add_argument('--out', type=Path, required=group is not tool, help='fresh private output')
        group.add_argument('--keep-work', action='store_true', help='keep compiler work trees for inspection')
        group.add_argument('--jobs', type=int, help='1 to 16 compiler jobs (default based on CPU and available RAM)')
    args = parser.parse_args(argv)
    for key, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, key, value.absolute())
    if args.step == 'plan':
        resources.report(args.out, args.cache)
        return
    env = environment(getattr(args, 'tools', None), getattr(args, 'inputs', None))
    if args.step == 'tools' and args.out is None:
        if args.cache or args.fetch:
            parser.error('--cache and --fetch require --out')
        for row in tool_sources((platform.system(), platform.machine()), shaders=args.shaders):
            print(row.digest, Path(row.target).name, row.url)
        return
    if args.step == 'doctor':
        return subprocess.call([*PYTHON, SCRIPTS/'doctor.py', args.scope], env=env, cwd=ROOT)
    if args.step == 'verify':
        folder = args.directory
        require(folder.is_dir(), 'missing build directory')
        record = Path(tempfile.mkdtemp(prefix='recheck-', dir=folder.parent))
        print('Private verification log directory', record.name)
        with scratch.session(record) as work:
            env.update(scratch.environment(work))
            verify(folder/'desktop', (args.reuse_from or folder)/'retail/retail-rootfs.ext4', env, record/'verify.log')
        return
    panel = os.environ.get('PANEL_USB_ID', '')
    if args.step == 'desktop':
        require(re.fullmatch(r'HT6[A-F0-9]{10}', panel), 'set a private PANEL_USB_ID for this device')
    if args.jobs is None:
        args.jobs = resources.detect().jobs()
    require(1 <= args.jobs <= 16, 'use 1 to 16 jobs')
    require(not args.out.exists() and not args.out.is_symlink(), 'choose a fresh output directory')
    scratch.check(clean=True)
    cache, extra = None, 0
    if args.step == 'tools':
        require(not args.fetch or args.cache, 'fetch needs a private cache directory')
        require(not args.cache or not args.cache.resolve().is_relative_to(args.out.resolve()),
                'keep cache outside the output')
        rows = tool_sources((platform.system(), platform.machine()), shaders=args.shaders)
        space, cache, extra = resources.TOOLS, args.cache, dep.cache_budget(rows, args.cache, 2)
    elif args.step == 'kernel':
        space = resources.KERNEL
    elif args.reuse_from:
        space = resources.REPEAT
    else:
        space = resources.DESKTOP
    with resources.reserve_space(args.out, space, cache, extra, store=getattr(args, 'image_store', None)) as lease:
        if args.step == 'desktop' and args.reuse_from:
            original_media.verify(args.reuse_from/'retail/retail-rootfs.ext4', original_media.MEDIA['retail_rootfs'])
            args.mesa = args.reuse_from/'mesa'
        env.update(lease)
        print('Compiler jobs:', args.jobs)
        args.out.mkdir(mode=0o700, parents=True)
        with scratch.session(args.out, 'debug' if args.keep_work else args.step) as work:
            env.update(scratch.environment(work))
            args.work = args.out if args.keep_work else work
            if args.step == 'desktop':
                desktop(args, env, panel)
            elif args.step == 'kernel':
                kernel(args, env)
            else:
                tools(args, env, rows)
    if args.step == 'kernel':
        print('Verified 7.3.9 kernel in build/bundle')


if __name__ == '__main__':
    os.umask(0o077)
    try:
        sys.exit(main())
    except (OSError, ValueError, tarfile.TarError) as error:
        sys.exit(str(error) if isinstance(error, ValueError) else 'Check the local tools and private directories.')
