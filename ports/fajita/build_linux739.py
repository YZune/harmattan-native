#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build the offline 7.3.9 SDM845 RAM kernel and its matching drivers on Darwin."""
import argparse
import gzip
import hashlib
import io
import json
import lzma
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tarfile

import ams641rw
import board
import build_panel
import linux739
import packages
import tfa739
import vibra
from image import file_sha, require, sha

SRC = Path(__file__).resolve().parent
DTS = 'arch/arm64/boot/dts/qcom/sdm845-oneplus-fajita.dts'
OLD = 'linux-sdm845-6.16.7-r0/'
HAPTICS = 'include/dt-bindings/input/qcom,spmi-haptics.h'

# Match the existing, separately verified PR1.3 hardware pack. Use the same
# single panel binding as build.py. pd-mapper 1.0 scans the parent of every
# remoteproc firmware name, including CDSP, even without a CDSP payload.
# USB carries the pack before any Type-C modules could be loaded.
BOARD = """
&display_panel { compatible = "samsung,s6e3fc2x01"; };
&rmi4_f12 { syna,clip-y-high = <2339>; };
&gpu_zap_shader { firmware-name = "qcom/sdm845/oneplus6/a630_zap.mbn"; };
&adsp_pas { firmware-name = "qcom/sdm845/oneplus6/adsp.mbn"; };
&cdsp_pas { firmware-name = "qcom/sdm845/oneplus6/cdsp.mbn"; };
&slpi_pas { firmware-name = "qcom/sdm845/oneplus6/slpi.mbn"; };

&pmi8998_haptics {
    compatible = "qcom,pmi8998-haptics", "qcom,spmi-haptics";
    qcom,wave-play-rate-us = <4255>;
    qcom,brake-pattern = <3 3 2 1>;
};

&pmi8998_typec { status = "disabled"; };
&pmi8998_vbus { status = "disabled"; };
&pmi8998_hs_in { /delete-property/ remote-endpoint; };
&usb_1_dwc3_hs { /delete-property/ remote-endpoint; };
&usb_1_dwc3 {
    dr_mode = "peripheral";
    /delete-property/ usb-role-switch;
};

&mss_pil { status = "disabled"; };
&ipa { status = "disabled"; };
&wifi { status = "disabled"; };
&uart6 { status = "disabled"; };
"""


def drivers(dest, linux, old_source, lock):
    """Carry the accepted TouchSense and TFA9894 drivers from the locked board kernel."""
    panel = (linux/'drivers/gpu/drm/panel/panel-samsung-s6e3fc2x01.c').read_bytes()
    ams641rw.prepare(panel, lock, dest)
    with old_source.open('rb') as stream:
        require(hashlib.file_digest(stream, 'sha512').hexdigest() ==
                lock['panel_state']['kernel_source_sha512'], 'wrong board driver source tree')
    with tarfile.open(old_source, 'r:gz') as archive:
        source = archive.extractfile(OLD+vibra.UPSTREAM).read()
        header = archive.extractfile(OLD+HAPTICS).read()
        tfa739.prepare(archive, OLD, linux)
    (dest/HAPTICS).parent.mkdir(parents=True)
    (dest/HAPTICS).write_bytes(header)
    for key in ('apds', 'accel', 'vibra'):
        pin = lock['hardware'][key]
        for name, digest in pin['source'].items():
            require(file_sha(SRC/name) == digest, 'wrong source '+name)
            shutil.copyfile(SRC/name, dest/name)
    pin = lock['hardware']['vibra']
    adapted = vibra.adapt(source, pin)
    require(sha(adapted) == pin['adapted'], 'wrong haptics adaptation')
    (dest/'fajita_vibra.c').write_bytes(adapted)
    with (dest/'Kbuild').open('a') as f:
        f.write('ccflags-y += -I$(src)/include\nobj-m += fajita_apds.o fajita_accel.o fajita_vibra.o\n')


def darwin(linux):
    # BSD sed needs the POSIX spelling. gen_init_cpio has a buffered fallback.
    for rel, changes in {
        'arch/arm64/tools/gen-kernel-hwcaps.sh': [(r'\+', r'\{1,\}'), (r'\t', '\t')],
        'scripts/tools-support-relr.sh': [('$CC -c -x c', '$CC --target=aarch64-linux-gnu -c -x c')],
        'usr/gen_initramfs.sh': [('date -d"$1" +%s || :', 'date -j -u -f "%a %b %e %T %Z %Y" "$1" +%s'),
                                (r'find "$1" -printf "%T@\n" | sort -r | head -n 1', 'stat -f %m "$1"')],
        'usr/gen_init_cpio.c': [('copy_file_range(file, NULL, outfd, NULL, size, 0)',
                                 '-1 /* Darwin, use the buffered path below */'), (' | O_LARGEFILE', '')],
    }.items():
        path = linux/rel
        text = path.read_text()
        for before, after in changes:
            require(text.count(before) == 1, 'unexpected host tool '+rel)
            text = text.replace(before, after)
        path.write_text(text)


def sdm845_display(linux):
    # Keep the SDM845 pixel clocks on the 6.16.7 policy. Enabling a parent
    # during orphan resolution tries to lock the 10 nm DSI PLL before the
    # host has powered the PHY. The DSI host enables it during modeset.
    disp = linux/'drivers/clk/qcom/dispcc-sdm845.c'
    clocks = disp.read_text()
    before = '.flags = CLK_SET_RATE_PARENT | CLK_OPS_PARENT_ENABLE,\n\t\t.ops = &clk_pixel_ops,'
    after = '.flags = CLK_SET_RATE_PARENT,\n\t\t.ops = &clk_pixel_ops,'
    require(clocks.count(before) == 2, 'unexpected SDM845 pixel clock definitions')

    # Only a8xx_hfi_send_perf_table consumes the extra dependency votes.
    # A630 uses the v1 table and its existing GX, CX and bandwidth votes.
    adreno = linux/'drivers/gpu/drm/msm/adreno'
    gmu = adreno/'a6xx_gmu.c'
    votes = gmu.read_text()
    call = ('\tret |= a6xx_gmu_rpmh_dep_votes_init(&gpu->pdev->dev, gmu->dep_arc_votes,\n'
            '\t\tgmu->gpu_freqs, gmu->nr_gpu_freqs);')
    hfi = (adreno/'a6xx_hfi.c').read_text()
    require(votes.count(call) == 1 and hfi.count('gmu->dep_arc_votes') == 1 and
            'if (adreno_is_a8xx(adreno_gpu))\n\t\treturn a8xx_hfi_send_perf_table(gmu);' in hfi,
            'unexpected Adreno dependency vote consumer')
    disp.write_text(clocks.replace(before, after))
    guarded = '\tif (adreno_is_a8xx(adreno_gpu))\n\t'+call.replace('\n', '\n\t')
    gmu.write_text(votes.replace(call, guarded))


def check_remote_firmware(dtb):
    try:
        board.check_remoteproc(dtb)
    except ValueError as error:
        raise ValueError('remoteproc firmware check failed: '+str(error)) from error


def bundle(work, out):
    """Only the pinned offline modules can leave Kbuild. Check real dependencies in load order."""
    obj = work/'obj'
    boot = obj/'arch/arm64/boot'
    config = (obj/'.config').read_bytes()
    require(b'\nCONFIG_REGULATOR_QCOM_REFGEN=y\n' in config and
            b'kernel/drivers/regulator/qcom-refgen-regulator.ko' in (obj/'modules.builtin').read_bytes().splitlines(),
            'missing built-in SDM845 DSI reference supply')
    require(b'\nCONFIG_SCHED_INFO=y\n' in config, 'missing per-thread scheduler counters')
    require(b'\nCONFIG_CPU_IDLE_GOV_TEO=y\n' in config and
            b'\n# CONFIG_CPU_IDLE_GOV_MENU is not set\n' in config, 'unexpected CPU idle governor')
    kernel = (boot/'Image.gz').read_bytes()
    dtb = (obj/(DTS[:-1]+'b')).read_bytes()
    check_remote_firmware(dtb)
    panel = ams641rw.change_panel(dtb, ams641rw.LEGACY, ams641rw.PANEL)
    raw = gzip.decompress(kernel)
    require(b'Linux version '+linux739.RELEASE.encode()+b' ' in raw and
            board.extract_config(raw) == config,
            'wrong kernel or configuration')
    info = {'desktop': True, 'mcompositor': True, 'wifi': False}
    mode = board.mode_for(linux739.RELEASE, info, ams=True,
                          panel_state=True, haptics=True, kernel_power=True)
    config_values = board.parse_config(config)
    board.verify_config_values(config_values, mode)
    tree_nodes = board.verify_dtb(panel, release=linux739.RELEASE, info=info, ams=True)
    require(len(kernel)+len(panel)+0x8000 < 0x1000000, 'RAM kernel overlaps initramfs')
    mod = {}
    for root in (obj, work/'modules'):
        for path in root.rglob('*.ko'):
            mod.setdefault(path.name, []).append(path)
    groups = board.expected_groups(mode)
    plan = board.load_plan(mode, groups)
    board_modules = board.FAJITA_MODULES
    out.mkdir(mode=0o700)
    archive = out/'kernel.tar'
    records = {'boot/vmlinuz': kernel, 'boot/dtbs/qcom/sdm845-oneplus-fajita.dtb': dtb}
    pins = {}
    module_data = {}
    for _, module_path, logical in plan:
        filename = logical+'.ko'
        paths = mod.get(filename)
        require(paths is not None and len(paths) == 1,
                'missing or duplicate bundled module '+filename)
        data = paths[0].read_bytes()
        if logical == 'snd-soc-tfa98xx':
            require(all(key in data for key in (b'dsp-state\0', b'fw-state\0', b'Init complete\n\0')),
                    'missing TFA9894 read-only state')
        module_data[module_path] = data
        pins[filename] = dict(size=len(data), sha256=sha(data))
        if logical in board_modules:
            (out/filename).write_bytes(data)
        else:
            records['modules/'+filename] = data
    board.verify_modules(mode, tree_nodes, config_values, module_data, groups)
    with tarfile.open(archive, 'x:', format=tarfile.USTAR_FORMAT) as tar:
        for path, data in sorted(records.items()):
            entry = tarfile.TarInfo(path)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return dict(config=sha(config), vmlinuz=sha(kernel), dtb=sha(dtb), panel_dtb=sha(panel),
                archive=file_sha(archive), modules=pins)


def seed_config(base):
    # None of the old modular IPv6 or packet filter drivers ship in the RAM
    # image. xt_TCPMSS and xt_tcpmss also collide on case-insensitive APFS.
    off = ('LOCALVERSION_AUTO DEBUG_INFO_DWARF_TOOLCHAIN_DEFAULT DEBUG_INFO_REDUCED '
           'KALLSYMS_ALL KVM XEN FUNCTION_TRACER WERROR QCOM_Q6V5_MSS QCOM_IPA ATH10K '
           'ATH10K_SNOC INPUT_QCOM_PMI8998_HAPTICS DRM_PANEL_SAMSUNG_S6E3FC2X01 '
           'IPV6 NETFILTER_XT_TARGET_TCPMSS NETFILTER_XT_MATCH_TCPMSS CPU_IDLE_GOV_MENU')
    # The DSI host requests refgen before the panel or USB pack can load.
    # Keep /proc/PID/schedstat for --threads without pulling KVM back in.
    # Use TEO's history of short, non-timer wakeups during X11 exchanges.
    on = ('REGULATOR_QCOM_REFGEN TASK_DELAY_ACCT RELR DEBUG_INFO_NONE CPU_IDLE_GOV_TEO '
          'CRYPTO_USER_API_AEAD CRYPTO_USER_API IKCONFIG COMPAT KUSER_HELPERS '
          'F2FS_FS USB_CONFIGFS_ACM ARM64_4K_PAGES NETFILTER_NETLINK MULTIPLEXER CRYPTO_LIB_CURVE25519_GENERIC')
    options = dict.fromkeys(off.split(), 'n') | dict.fromkeys(on.split(), 'y')
    options.update(CRYPTO_USER_API_HASH='m', SND_SOC_TFA98XX='m', QCOM_FASTRPC='m')
    replace = re.compile(r'^(?:# )?CONFIG_('+'|'.join(options)+r')(?:=| )')
    original = ''.join(line for line in base.decode().splitlines(True) if not replace.match(line))
    return original+''.join(f'CONFIG_{key}={value}\n' for key, value in options.items())


def sources(inputs, linux, pins, env):
    for name, digest in pins['sources'].items():
        require(file_sha(inputs/name) == digest, 'wrong SDM845 input '+name)
    linux.mkdir()
    subprocess.run(['/usr/bin/tar', '-xzf', inputs/'linux-sdm845-7.3.7-r0.tar.gz',
                    '--strip-components=1', '-C', linux], check=True, env=env)
    for change in ('7-8', '8-9'):
        data = lzma.decompress((inputs/f'patch-7.3.{change}.xz').read_bytes())
        subprocess.run(['git', 'apply', '--whitespace=nowarn', '-'], input=data,
                       cwd=linux, check=True, env=env)
    require('VERSION = 7\nPATCHLEVEL = 3\nSUBLEVEL = 9\nEXTRAVERSION =\n' in
            (linux/'Makefile').read_text(), 'wrong kernel version')
    darwin(linux)
    sdm845_display(linux)
    with (linux/DTS).open('a') as f:
        f.write(BOARD)


def build(args):
    require((platform.system(), platform.machine()) == ('Darwin', 'arm64'), 'macOS arm64 only')
    os.umask(0o077)
    work = args.out.resolve()
    require(re.fullmatch(r'[A-Za-z0-9_./-]+', str(work)), 'Kbuild requires a simple output path')
    require(1 <= args.jobs <= 16, 'expected between 1 and 16 jobs')
    lock = json.loads((SRC/'inputs.json').read_bytes())
    pins = lock['linux739']
    make = args.make.resolve(strict=True)
    require('GNU Make 4.4.1' in subprocess.check_output([make, '--version'], text=True),
            'expected GNU Make 4.4.1')
    native = args.native.resolve(strict=True)
    elf = (native/'sysroot/usr/include/elf.h').read_bytes()
    require(sha(elf) == lock['panel_state']['elf_header_sha256'], 'wrong native SDK elf.h')
    with packages.payload(args.kernel_apk, lock['packages']['kernel.apk']) as archive:
        base, _ = build_panel.config(archive.extractfile('boot/vmlinuz').read(), lock)
    tools = args.llvm.resolve(strict=True)
    env = build_panel.environment(f'{tools}:{native}/llvm/bin', work)
    env.update(KBUILD_BUILD_TIMESTAMP='Sat Dec 19 10:00:00 UTC 2026', KBUILD_BUILD_VERSION='1',
               GIT_CEILING_DIRECTORIES=str(work), PKG_CONFIG_PATH=f'{args.openssl}/lib/pkgconfig')
    linux, obj, headers = work/'linux', work/'obj', work/'host-headers'
    work.mkdir(mode=0o700, parents=True, exist_ok=False)
    build_panel.host_headers(headers, elf)
    sources(args.inputs, linux, pins, env)
    drivers(work/'modules', linux, args.old_source, lock)
    obj.mkdir()
    (obj/'.config').write_text(seed_config(base))
    command = [make, '-C', linux, f'O={obj}', f'-j{args.jobs}', 'ARCH=arm64', 'LLVM=1',
               'HOSTCC=/usr/bin/clang', 'HOSTCXX=/usr/bin/clang++',
               f'HOSTCFLAGS=-I{headers} -I{args.openssl}/include', f'HOSTLDFLAGS=-L{args.openssl}/lib',
               f'HOSTCFLAGS_file2alias.o=-include {headers}/darwin-uuid.h',
               'KCFLAGS=-Wno-array-bounds', 'LOCALVERSION=']
    with (work/'build.log').open('xb') as log:
        def run(*goals):
            print('Kbuild', *goals, flush=True)
            subprocess.run([*command, *goals], env=env, cwd=work, stdin=subprocess.DEVNULL,
                           stdout=log, stderr=subprocess.STDOUT, check=True)

        run('olddefconfig')
        require(file_sha(obj/'.config') == pins['config'], 'unexpected 7.3.9 kernel configuration')
        run('Image.gz', 'modules', 'qcom/sdm845-oneplus-fajita.dtb')
        run('M='+str(work/'modules'), 'modules')
    actual = bundle(work, work/'bundle')
    for key, value in actual.items():
        require(pins[key] == value, '7.3.9 input lock mismatch for '+key)
    print('Verified', linux739.RELEASE, actual['vmlinuz'], len(actual['modules']), 'modules')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', type=Path, required=True, help='SDM845 archive and two incremental patches')
    parser.add_argument('--old-source', type=Path, required=True, help='locked 6.16.7 source archive')
    parser.add_argument('--kernel-apk', type=Path, required=True, help='locked 6.16.7 kernel APK')
    parser.add_argument('--native', type=Path, required=True, help='OpenHarmony native SDK root')
    parser.add_argument('--llvm', type=Path, required=True, help='LLVM 24 bin directory')
    parser.add_argument('--make', type=Path, required=True, help='GNU Make 4.4.1')
    parser.add_argument('--openssl', type=Path, default=Path('/opt/homebrew/opt/openssl@3'))
    parser.add_argument('--out', type=Path, required=True, help='new, private build directory')
    parser.add_argument('--jobs', type=int, default=16)
    build(parser.parse_args())


if __name__ == '__main__':
    main()
