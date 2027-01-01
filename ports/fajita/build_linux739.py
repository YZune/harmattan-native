#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build the offline 7.3.9 SDM845 RAM kernel and its matching drivers on macOS and Linux."""
import argparse
import gzip
import io
import json
import lzma
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile

import ams641rw
import board
import build_panel
from shared import cross
from shared import host_resources, host_work
import llvm739
import linux739
import wcn739
import tfa739
from image import file_sha, require, sha

SRC = Path(__file__).resolve().parent
DTS = 'arch/arm64/boot/dts/qcom/sdm845-oneplus-fajita.dts'
HAPTICS = 'include/dt-bindings/input/qcom,spmi-haptics.h'
BOARD_CONFIG = 'fajita.config'
VIBRA_SOURCE = 'fajita_vibra.c'
BOARD_SOURCE_COUNT = 38
TFA_SOURCE_COUNT = 36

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


def _board_digest(digest, label):
    require(isinstance(digest, str) and re.fullmatch(r'[0-9a-f]{64}', digest) is not None,
            'invalid '+label+' digest')


def _board_source_kind(key):
    if not isinstance(key, str):
        raise ValueError('invalid kernel739 board source path '+repr(key))
    if key in (VIBRA_SOURCE, HAPTICS):
        return 'fixed'
    if re.fullmatch(r'tfa98xx/[A-Za-z0-9_]+\.[ch]', key):
        return 'tfa'
    raise ValueError('unexpected kernel739 board source path '+repr(key))


def _board_tree(path, expected_files):
    """Check only the exact directories and direct names required by the pins."""
    expected = {}
    dirs = set()
    for rel in expected_files:
        parts = rel.split('/')
        for depth, name in enumerate(parts):
            parent = '/'.join(parts[:depth])
            expected.setdefault(parent, set()).add(name)
            if depth < len(parts)-1:
                dirs.add('/'.join(parts[:depth+1]))
    for folder_rel in [''] + sorted(dirs, key=lambda rel: (rel.count('/'), rel)):
        folder = path if not folder_rel else path/folder_rel
        if folder_rel:
            try:
                info = os.lstat(folder)
            except OSError as error:
                raise ValueError('cannot stat kernel739 board input directory '+
                                 folder_rel) from error
            if stat.S_ISLNK(info.st_mode):
                raise ValueError('symlink in kernel739 board inputs: '+folder_rel)
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError('non-directory kernel739 board input: '+folder_rel)
        try:
            with os.scandir(folder) as scan:
                entries = list(scan)
        except OSError as error:
            raise ValueError('cannot scan kernel739 board inputs: '+str(error)) from error
        wanted = expected[folder_rel]
        wanted_folded = {name.casefold() for name in wanted}
        names, modes, seen = set(), {}, set()
        for entry in entries:
            rel = f'{folder_rel}/{entry.name}' if folder_rel else entry.name
            try:
                mode = entry.stat(follow_symlinks=False).st_mode
            except OSError as error:
                raise ValueError('cannot stat kernel739 board input '+rel) from error
            if stat.S_ISLNK(mode):
                raise ValueError('symlink in kernel739 board inputs: '+rel)
            folded = entry.name.casefold()
            if folded in seen or (entry.name not in wanted and folded in wanted_folded):
                raise ValueError('case collision in kernel739 board inputs: '+rel)
            seen.add(folded)
            names.add(entry.name)
            modes[entry.name] = mode
        missing = sorted(wanted - names)
        if missing:
            rel = f'{folder_rel}/{missing[0]}' if folder_rel else missing[0]
            if rel in dirs:
                raise ValueError('missing kernel739 board directory: '+rel)
            raise ValueError('missing kernel739 board input: '+rel)
        for name in sorted(names):
            rel = f'{folder_rel}/{name}' if folder_rel else name
            if name not in wanted:
                kind = 'directory' if stat.S_ISDIR(modes[name]) else 'file'
                raise ValueError('unexpected extra kernel739 board '+kind+': '+rel)
            if rel in dirs:
                if not stat.S_ISDIR(modes[name]):
                    raise ValueError('non-directory kernel739 board input: '+rel)
            elif not stat.S_ISREG(modes[name]):
                raise ValueError('non-regular kernel739 board input: '+rel)


def board_inputs(root, pins):
    """Read the locked 7.3.9 configuration and GPL board sources from root."""
    require(isinstance(pins, dict), 'missing 7.3.9 kernel pins')
    board_sources = pins.get('board_sources')
    require(isinstance(board_sources, dict), 'missing 7.3.9 board sources')
    kinds = {}
    for key, digest in board_sources.items():
        kinds[key] = _board_source_kind(key)
        _board_digest(digest, '7.3.9 board source')
    require(len(board_sources) == BOARD_SOURCE_COUNT,
            'expected 38 locked 7.3.9 board sources')
    require(sum(kind == 'tfa' for kind in kinds.values()) == TFA_SOURCE_COUNT and
            VIBRA_SOURCE in kinds and HAPTICS in kinds,
            'unexpected 7.3.9 board source set')
    require(len({key.casefold() for key in board_sources}) == len(board_sources),
            'duplicate kernel739 board source path with different case')
    config_pin = pins.get('config')
    _board_digest(config_pin, '7.3.9 kernel configuration')
    require(isinstance(root, (str, os.PathLike)), 'invalid kernel739 board input directory')
    try:
        path = Path(root)
    except (TypeError, ValueError) as error:
        raise ValueError('invalid kernel739 board input directory') from error
    try:
        info = os.lstat(path)
    except OSError as error:
        raise ValueError('missing kernel739 board input directory') from error
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise ValueError('invalid kernel739 board input directory')
    _board_tree(path, {BOARD_CONFIG} | set(board_sources))

    def read(rel, digest, label):
        try:
            with os.fdopen(os.open(path/rel, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ValueError('non-regular '+label+' '+rel)
                data = stream.read()
        except OSError as error:
            raise ValueError('cannot read '+label+' '+rel) from error
        if sha(data) != digest:
            raise ValueError('wrong '+label+' digest for '+rel)
        return data

    config = read(BOARD_CONFIG, config_pin, 'kernel739 configuration')
    sources = {key: read(key, digest, 'kernel739 board source')
               for key, digest in board_sources.items()}
    return config, sources


def drivers(dest, linux, lock, board_sources):
    """Install the locked board sources and external modules into the build tree."""
    require(isinstance(board_sources, dict), 'missing locked 7.3.9 board source')
    require(VIBRA_SOURCE in board_sources and HAPTICS in board_sources,
            'missing locked 7.3.9 board source')
    tfa = {}
    for key, data in board_sources.items():
        kind = _board_source_kind(key)
        require(isinstance(data, (bytes, bytearray)), 'invalid locked 7.3.9 board source')
        if kind == 'tfa':
            tfa[key.split('/', 1)[1]] = data
    require(len(board_sources) == BOARD_SOURCE_COUNT and len(tfa) == TFA_SOURCE_COUNT and
            len({key.casefold() for key in board_sources}) == len(board_sources),
            'unexpected TFA9894 source layout')
    panel = (linux/'drivers/gpu/drm/panel/panel-samsung-s6e3fc2x01.c').read_bytes()
    ams641rw.prepare(panel, lock, dest)
    tfa_dest = linux/tfa739.DIRECTORY
    require(tfa_dest.is_dir() and not tfa_dest.is_symlink(),
            'unexpected TFA9894 source layout')
    for path in tfa_dest.iterdir():
        require(path.name in tfa and not path.is_symlink() and path.is_file(),
                'unexpected TFA9894 source layout')
    driver = tfa.get('tfa98xx.c')
    require(driver is not None, 'missing TFA9894 driver source')
    try:
        tfa739.check_status(driver.decode())
    except UnicodeDecodeError as error:
        raise ValueError('invalid TFA9894 status interface') from error
    for name, data in tfa.items():
        (tfa_dest/name).write_bytes(data)
    require({path.name for path in tfa_dest.iterdir()} == set(tfa),
            'unexpected TFA9894 source layout')
    (dest/HAPTICS).parent.mkdir(parents=True)
    (dest/HAPTICS).write_bytes(board_sources[HAPTICS])
    for key in ('apds', 'accel', 'vibra'):
        pin = lock['hardware'][key]
        for name, digest in pin['source'].items():
            require(file_sha(SRC/name) == digest, 'wrong source '+name)
            shutil.copyfile(SRC/name, dest/name)
    (dest/VIBRA_SOURCE).write_bytes(board_sources[VIBRA_SOURCE])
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
    # Keep the SDM845 pixel clocks on the accepted downstream policy. Enabling a parent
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


def bundle(work, out, *, wcn=False):
    """Only the selected lock's modules can leave Kbuild. Check dependencies in load order."""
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
    if wcn:
        info['wcn739'] = 'preflight'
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
    if wcn:
        # Validate the whole bundle, including modules not sent in preflight.
        groups['wifi'] = wcn739.WLAN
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
    if platform.system() == 'Darwin':
        darwin(linux)
    sdm845_display(linux)
    with (linux/DTS).open('a') as f:
        f.write(BOARD)


def wcn3990_disconnect(linux):
    """Apply only to the interactive, paired WCN3990 build.

    The firmware failed on a pairwise WMI_CIPHER_NONE during
    disassociation. Use ath10k's existing group-key invalidation path
    for this radio as well. Keep the completion and error checks.
    """
    mac = linux/'drivers/net/wireless/ath/ath10k/mac.c'
    source = mac.read_bytes()
    site = b'if (cmd == DISABLE_KEY) {\n\t\tif (flags & WMI_KEY_GROUP) {'
    require(source.count(site) == 1, 'changed ath10k key removal path')
    mac.write_bytes(source.replace(site, site.replace(b'flags & WMI_KEY_GROUP',
        b'(flags & WMI_KEY_GROUP) || ar->hw_rev == ATH10K_HW_WCN3990')))


def build(args):
    radio = ('wcn_739', 'wcn_settings', 'rmnet')
    if getattr(args, 'overlay', False) and any(getattr(args, key, False) for key in radio):
        require(all(getattr(args, key, False) for key in (*radio, 'bluetooth')),
                'overlay.ko requires the offline kernel or the complete daily radio bundle')
    require(not (getattr(args, 'camera', False) and getattr(args, 'wcn_739', False)),
            'camera requires the offline kernel')
    system = platform.system()
    require((system, platform.machine()) in (('Darwin', 'arm64'), ('Linux', 'aarch64'), ('Linux', 'x86_64')),
            'expected macOS arm64 or Linux arm64/x86_64')
    os.umask(0o077)
    work = args.out.resolve()
    require(re.fullmatch(r'[A-Za-z0-9_./-]+', str(work)), 'Kbuild requires a simple output path')
    require(1 <= args.jobs <= 16, 'expected between 1 and 16 jobs')
    lock = json.loads((SRC/'inputs.json').read_bytes())
    pins = llvm739.current(lock['linux739'])
    config, board_sources = board_inputs(SRC/'kernel739', pins)
    make = args.make.resolve(strict=True)
    require('GNU Make 4.4.1' in subprocess.check_output([make, '--version'], text=True),
            'expected GNU Make 4.4.1')
    tools = args.llvm.resolve(strict=True)
    cross.check_tools(tools)
    env = build_panel.environment(tools, work)
    env.update(KBUILD_BUILD_TIMESTAMP='Sat Dec 19 10:00:00 UTC 2026', KBUILD_BUILD_VERSION='1',
               GIT_CEILING_DIRECTORIES=str(work))
    if system == 'Darwin':
        env['PKG_CONFIG_PATH'] = f'{args.openssl}/lib/pkgconfig'
    linux, obj, headers = work/'linux', work/'obj', work/'host-headers'
    work.mkdir(mode=0o700, parents=True, exist_ok=False)
    if system == 'Darwin':
        build_panel.host_headers(headers, cross.host_elf(args.inputs))
    sources(args.inputs, linux, pins, env)
    drivers(work/'modules', linux, lock, board_sources)
    wcn = getattr(args, 'wcn_739', False)
    settings = getattr(args, 'wcn_settings', False)
    require(not getattr(args, 'rmnet', False) or wcn, '--rmnet needs --wcn-739')
    # Settings only changes ath10k_core. The Bluetooth and RMNET exports
    # share the same WCN kernel and keep their independent module pins.
    require(not (getattr(args, 'bluetooth', False) and getattr(args, 'camera', False)),
            'Bluetooth export needs a non-camera kernel')
    require(not settings or wcn, '--wcn-settings needs --wcn-739')
    if wcn:
        if settings:
            wcn3990_disconnect(linux)
        pins = wcn739.pins(pins, settings=settings)
        config = wcn739.seed(config)
        with (linux/DTS).open('a') as stream:
            stream.write(wcn739.OVERLAY)
    obj.mkdir()
    (obj/'.config').write_bytes(config)
    kgzip = shlex.join([sys.executable, '-I', '-B', str(SRC.parents[1]/'tools/host/kgzip.py')])
    command = [make, '-C', linux, f'O={obj}', f'-j{args.jobs}', 'ARCH=arm64', 'LLVM=1',
               'KGZIP='+kgzip, *cross.host_flags(system, headers, args.openssl),
               'KCFLAGS=-Wno-array-bounds', 'LOCALVERSION=']
    with (work/'build.log').open('xb') as log:
        def run(*goals):
            print('Kbuild', *goals, flush=True)
            host_work.checked([*command, *goals], env=env, cwd=work, stdin=subprocess.DEVNULL,
                              stdout=log, stderr=subprocess.STDOUT)

        run('olddefconfig')
        require(file_sha(obj/'.config') == pins['config'], 'unexpected 7.3.9 kernel configuration')
        run('Image.gz', 'modules', 'qcom/sdm845-oneplus-fajita.dtb')
        run('M='+str(work/'modules'), 'modules')
    actual = bundle(work, work/'bundle', wcn=wcn)
    for key, value in actual.items():
        require(pins[key] == value, '7.3.9 input lock mismatch for '+key)
    if getattr(args, 'rmnet', False):
        module = obj/'drivers/net/ethernet/qualcomm/rmnet/rmnet.ko'
        require(module.stat().st_size == wcn739.RMNET_SIZE and
                file_sha(module) == wcn739.RMNET_SHA256, 'unexpected 7.3.9 rmnet module')
        (work/'rmnet.ko').write_bytes(module.read_bytes())
    if getattr(args, 'bluetooth', False):
        import bluetooth739
        bluetooth739.export(obj, work/'bluetooth', radio=wcn)
    if getattr(args, 'camera', False):
        import camera739
        camera739.export(obj, work/'camera')
    if getattr(args, 'overlay', False):
        import moduleinfo
        import packages
        data = packages.overlay_module(obj/'fs/overlayfs/overlay.ko')
        info = moduleinfo.validate('modules/overlay.ko', data, linux739.RELEASE)
        require(not info.depends, f'overlay.ko must be independent, found {info.depends}')
        (work/'overlay.ko').write_bytes(data)
    print('Verified', linux739.RELEASE, actual['vmlinuz'], len(actual['modules']), 'modules')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', type=Path, required=True, help='SDM845 archive and two patches, plus the musl archive on macOS')
    parser.add_argument('--llvm', type=Path, required=True, help='upstream LLVM 22.1.8 bin directory')
    parser.add_argument('--make', type=Path, required=True, help='GNU Make 4.4.1')
    parser.add_argument('--openssl', type=Path, default=Path('/opt/homebrew/opt/openssl@3'))
    parser.add_argument('--out', type=Path, required=True, help='new, private build directory')
    parser.add_argument('--keep-work', action='store_true', help='retain compiler work trees for inspection')
    parser.add_argument('--rmnet', action='store_true', help='also export rmnet.ko for --wcn-739 data')
    parser.add_argument('--bluetooth', action='store_true',
                        help='export pinned Bluetooth core modules and, with --wcn-739, the UART transport')
    parser.add_argument('--camera', action='store_true', help='also export the pinned offline camera modules')
    parser.add_argument('--overlay', action='store_true', help='export the pinned overlay.ko for offline or daily RAM desktops')
    parser.add_argument('--wcn-739', action='store_true', help='build only the separate WCN RAM bundle')
    parser.add_argument('--wcn-settings', action='store_true', help='interactive WCN3990 disconnect support')
    parser.add_argument('--jobs', type=int, help='default based on CPU and available RAM')
    args = parser.parse_args()
    if args.jobs is None:
        args.jobs = host_resources.detect().jobs()
    with host_resources.reserve_space(args.out, host_resources.KERNEL), \
            host_work.compiler_tree(args.out, 'kernel', keep=args.keep_work) as target:
        args.out = target
        build(args)


if __name__ == '__main__':
    main()
