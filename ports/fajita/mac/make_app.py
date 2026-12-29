#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Pair the Mac app with a verified RAM desktop and optional resident candidate."""
import argparse
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys

MAC = Path(__file__).resolve().parent
PORT = MAC.parent
sys.path.insert(0, str(PORT))
from shared import host_resources, host_work
import paired_boot
import rom
import verify
from image import file_sha, require


def copy_sources(resources):
    """Keep imports local when mac/session.py runs in isolated mode."""
    snapshot = resources/'ports/fajita'
    (snapshot/'mac').mkdir(parents=True)
    for path in [*PORT.glob('*.py'), PORT/'inputs.json', PORT/'xorg.conf', PORT/'session.conf',
                 PORT/'power.context', MAC/'session.py', MAC/'transcode.py']:
        shutil.copyfile(path, snapshot/path.relative_to(PORT))
    for group in ('tools/host', 'core/pr13', 'adapters/graphics'):
        target = resources/group
        target.mkdir(parents=True)
        for path in (PORT.parents[1]/group).glob('*.py'):
            shutil.copyfile(path, target/path.name)
    return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('--fastboot', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True, help='fresh private directory')
    parser.add_argument('--resident', type=Path, help='verified standalone companion candidate for the same 6T')
    parser.add_argument('--rootfs', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    require(platform.system() == 'Darwin' and sys.version_info >= (3, 12), 'use macOS and Python 3.12+')
    host_work.durable(args.out, args.build, args.resident, args.fastboot)
    with host_resources.reserve_space(args.out, 1):
        package(args)


def package(args):
    build = args.build.resolve(strict=True)
    meta = verify.check_build(build, check_shader=True)
    paired_boot.require_release(meta, 'Mac companion packaging')
    require(meta.get('companion_touch'), 'rebuild with --companion for the input channel')
    if args.rootfs:
        print('Checked PR1.3 originals', verify.compare_retail(meta, args.rootfs))
    profile = json.loads((build/'profile.json').read_bytes())
    paired_boot.check_target(profile, meta, panel=True)
    resident = None
    if args.resident:
        folder = args.resident.resolve(strict=True)
        candidate = verify.check_build(folder, check_shader=True)
        paired_boot.require_release(candidate, 'Mac resident candidate')
        require(candidate.get('companion_id') == profile['panel_usb_id'] and candidate['mode'] == 'standalone'
                and candidate.get('companion_touch') and candidate['hardware'].get('resident'),
                'resident companion not paired with this phone')
        if args.rootfs:
            print('Checked resident PR1.3 originals', verify.compare_retail(candidate, args.rootfs))
        resident = dict(build=str(folder), device=candidate['companion_id'], companion=candidate['companion'])
    fastboot = args.fastboot.resolve(strict=True)
    out = args.out.resolve()
    out.mkdir(mode=0o700)
    sessions = out/'sessions'
    sessions.mkdir()
    app = out/'Harmattan 助手.app'
    resources, binaries = app/'Contents/Resources', app/'Contents/MacOS'
    binaries.mkdir(parents=True)
    snapshot = copy_sources(resources)
    for name in ('LICENSE', 'NOTICE'):
        shutil.copyfile(PORT.parents[1]/name, resources/name)
    pack = rom.NAME if 'rom' in meta['hardware'] else 'hardware.gz'
    config = dict(build=str(build), sessions=str(sessions), seconds=meta['hardware']['seconds'],
                  python=sys.executable, fastboot=str(fastboot), fastbootHash=file_sha(fastboot),
                  lame=shutil.which('lame'), pins={name: file_sha(build/name) for name in
                      ('boot.img', 'manifest.json', pack, 'companion.key', 'profile.json')})
    if resident:
        config['resident'] = resident
    settings = resources/'desktop.json'
    settings.write_text(json.dumps(config, indent=2))
    info = dict(CFBundleIdentifier='org.harmattan.fajita.companion', CFBundleName='Harmattan 助手',
                CFBundleDisplayName='Harmattan 助手', CFBundlePackageType='APPL', CFBundleExecutable='Companion',
                CFBundleVersion='5', CFBundleShortVersionString='1.4', LSMinimumSystemVersion='14.0',
                NSHighResolutionCapable=True, CFBundleIconFile='Companion.icns',
                CFBundleDevelopmentRegion='zh_CN', CFBundleLocalizations=['zh_CN'])
    (app/'Contents/Info.plist').write_bytes(plistlib.dumps(info))
    env = os.environ.copy()
    if Path('/Applications/Xcode.app').exists():
        env.setdefault('DEVELOPER_DIR', '/Applications/Xcode.app/Contents/Developer')
    sources = sorted(p for p in MAC.glob('*.swift') if p.name != 'Icon.swift')
    with host_work.session(out) as work:
        env.update(host_work.environment(work))
        env['CLANG_MODULE_CACHE_PATH'] = str(work/'modules')
        env['SWIFT_MODULECACHE_PATH'] = str(work/'modules')
        host_work.checked(['xcrun', 'swiftc', '-swift-version', '6', '-O', '-target',
                           platform.machine()+'-apple-macos14', *sources, '-o', binaries/'Companion'], env=env)
        icons = work/'Companion.iconset'
        icons.mkdir()
        host_work.checked(['xcrun', 'swift', MAC/'Icon.swift', icons], env=env)
        host_work.checked(['iconutil', '-c', 'icns', icons, '-o', resources/'Companion.icns'], env=env)
    subprocess.run([sys.executable, '-I', '-B', snapshot/'mac/session.py', settings, 'check'], check=True)
    subprocess.run(['codesign', '--sign', '-', app], check=True)
    subprocess.run(['codesign', '--verify', '--strict', app], check=True)
    print(app)


if __name__ == '__main__':
    main()
