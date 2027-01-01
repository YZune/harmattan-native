#!/usr/bin/env python3
"""Plan, build or run one verified offline 180-second Harmattan desktop on a OnePlus 6T."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import platform
import re
import secrets
import subprocess
import sys
import tempfile
from http.client import HTTPException

import fajita
from tools.host import host_resources as resources
from tools.host import host_work
from image import require
import original_media
import start_host
import start_network

ROOT = fajita.ROOT
MEDIA = [dict(original_media.MEDIA[key], kind=key) for key in ('firmware', 'sdk')]


def result(status, message, **fields):
    print(json.dumps(dict(status=status, message=message, **fields), ensure_ascii=False), flush=True)


def location(name, default):
    return Path(os.environ.get(name) or default).expanduser().absolute()


def media_files(folder, fetch, config=None):
    missing = []
    for item in MEDIA:
        path = folder/item['filename']
        if path.exists() or path.is_symlink():
            original_media.verify(path, item)
        else:
            missing.append(item)
    if not missing or not fetch:
        return [item['filename'] for item in missing]
    with resources.reserve_space(folder, sum(item['bytes'] for item in missing)/resources.GIB):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        for item in missing:
            name = item['filename']
            require(item['url'].startswith('https://'), 'Expected an HTTPS media URL')
            print('Fetching authorized original / 下载已授权的原始介质', name)
            with host_work.session(folder) as work:
                try:
                    urls = start_network.media_urls(item, config or {})
                    with fajita.dep.open_source(urls, name) as source:
                        fajita.dep.verified_copy(source, work/name, item['sha256'], name, item['bytes'], downloading=True)
                except (OSError, HTTPException) as error:
                    if isinstance(error, OSError) and error.filename:
                        raise
                    print('No download available / 无法下载原始介质', name)
                    return [m['filename'] for m in missing if not (folder/m['filename']).is_file()]
                original_media.verify(work/name, item)
                # Atomic publication on the same volume, never overwrite a user's copy.
                os.link(work/name, folder/name)
    return []


def previous_image(root):
    if os.environ.get('HARMATTAN_REUSE_FROM'):
        return Path(os.environ['HARMATTAN_REUSE_FROM']).absolute()
    marker = root/'first-build'
    if marker.exists():
        host_work.private(marker, directory=False)
        name = marker.read_text().strip()
        require(re.fullmatch('run-[a-z0-9_]+', name), 'Check first-build / 请检查首次构建记录')
        return root/name/'image'


def add_terminal(inputs, cache, setup):
    """Upgrade a prepared desktop without replacing any existing input."""
    dep = fajita.dep
    row, = (r for r in dep.plan('offline') if r.variable == 'TERMINAL_INPUTS')
    target = inputs/row.target
    if target.exists() or target.is_symlink():
        return  # The full profile check below validates existing copies.
    host_work.private(target.parent, directory=True)
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    with host_work.session(inputs) as tmp:
        dep.acquire(row, tmp/row.filename, cache, setup, os.environ)
        os.link(tmp/row.filename, target)


def build(python, root, folder, media, panel, setup):
    def step(*args):
        command = [python, '-B', '-u', ROOT/'scripts/fajita.py', *args]
        if args[0] == 'doctor':
            report = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
            if report.returncode:
                missing = [line for line in report.stdout.splitlines() if line.startswith('[missing')]
                raise ValueError('Check / 检查 ' + args[1] + ' ' + ', '.join(missing))
        else:
            env = os.environ.copy()
            if args[0] == 'desktop':
                env.update(PANEL_USB_ID=panel, HARMATTAN_BT_739=str(stack),
                           HARMATTAN_OVERLAY_739=str(overlay))
                env.setdefault('HARMATTAN_PR13_CACHE', str(root/'.harmattan-pr13'))
            status = host_work.execute(command, env=env, cwd=ROOT)
            hint = ' (sh start sources, downloads/public/)' if args[0] in ('prepare', 'tools') else ''
            require(status == 0, 'Stopped at / 停在 fajita.py ' + args[0] + hint)

    cache = location('HARMATTAN_INPUT_CACHE', ROOT/'extracted/fajita-cache')
    tools = location('HARMATTAN_TOOLS', root/'tools')
    inputs = root/'inputs'
    bundle = location('HARMATTAN_LINUX_739', root/'kernel/build/bundle')
    download = ['--cache', cache] + (['--fetch'] if setup else [])
    print('[2/5] Public sources and LLVM / 公开输入和编译工具')
    if not inputs.exists():
        step('prepare', 'offline', *download, '--out', inputs)
    else:
        add_terminal(inputs, cache, setup)
    step('prepare', 'offline', '--check', inputs)
    if not tools.exists() and not os.environ.get('HARMATTAN_TOOLS'):
        step('tools', '--shaders', *download, '--out', folder/'tools')
        (folder/'tools').rename(tools)
    dirs = ['--tools', tools, '--inputs', inputs]
    step('doctor', 'kernel', *dirs)
    step('doctor', 'desktop', *dirs)
    print('[3/5] Offline Linux 7.3.9 / 离线内核')
    if not bundle.exists() and not os.environ.get('HARMATTAN_LINUX_739'):
        step('kernel', *dirs, '--out', folder/'kernel')
        (folder/'kernel').rename(root/'kernel')
    # Recover missing exports in one build. Leave old bundles and explicit paths intact.
    def module(variable, name, cached):
        adjacent = bundle.parent/name
        if os.environ.get(variable) or os.path.lexists(adjacent) or not bundle.is_dir():
            return location(variable, adjacent)
        target = root/cached
        if not os.path.lexists(target):
            if not (folder/'protocols').exists():
                step('kernel', *dirs, '--out', folder/'protocols')
            (folder/'protocols/build'/name).rename(target)
        return target

    stack = module('HARMATTAN_BT_739', 'bluetooth', 'bluetooth-739')
    overlay = module('HARMATTAN_OVERLAY_739', 'overlay.ko', 'overlay-739.ko')
    # Never publish an interrupted first build as a base for --reuse-from.
    base = previous_image(root)
    reuse = ['--reuse-from', base] if base else []
    image = folder/'image'
    print('[4/5] PR1.3 desktop / 构建桌面')
    store = [] if host_work.temporary(folder) else ['--image-store', fajita.image_store.default_store(folder)]
    step('desktop', *dirs, '--media', media, '--kernel', bundle, *reuse, *store, '--out', image)
    print('[5/5] Independent comparison / 独立核验原始文件和着色器')
    step('verify', image, '--tools', tools, *reuse)
    if not base:
        with open(root/'first-build', 'x', opener=lambda name, flags: os.open(name, flags, 0o600)) as marker:
            marker.write(folder.name+'\n')
    return image/'desktop', (base or image)/'retail/retail-rootfs.ext4', tools


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('action', choices=['plan', 'sources', 'network', 'build', 'run'], default='plan', nargs='?',
                        help='plan or list sources offline, sample HTTPS access, build, or boot once on Mac')
    parser.add_argument('--setup', action='store_true',
                        help='install missing host tools, set up Python and Rust, fetch pinned public inputs')
    parser.add_argument('--fetch-media', action='store_true',
                        help='also download missing N9 and Qt originals only if authorized to use them')
    parser.add_argument('--china', action='store_true',
                        help='prefer the mirror list in docs/mirrors.json for this command')
    parser.add_argument('--direct', action='store_true',
                        help='ignore system and environment proxies for network samples only')
    args = parser.parse_args(argv)
    if args.direct and args.action != 'network':
        parser.error('use --direct with network')
    if args.action not in ('build', 'run') and (args.setup or args.fetch_media):
        parser.error('use build or run to opt in to downloads')
    if args.china and not (args.setup or args.action in ('sources', 'network')):
        parser.error('use --china with --setup, sources or network')
    boot = args.action == 'run'
    host = platform.system(), platform.machine()
    if host not in fajita.HOSTS or (boot and host != ('Darwin', 'arm64')):
        result('UNSUPPORTED', 'USB requires Apple Silicon. Linux can use sh start build --setup. / 真机启动需要 Apple Silicon，Linux 可构建。')
        return 2
    os.environ['HARMATTAN_CHINA'] = str(int(args.china))
    config = fajita.dep.mirrors(os.environ) if args.action != 'plan' else {}
    if args.action in ('sources', 'network'):
        rows = start_network.archives(host)
        if args.action == 'sources':
            start_network.sources(rows, MEDIA, config)
        else:
            failed = start_network.check(rows, MEDIA, config, args.china, args.direct)
            result('NETWORK', 'Samples only, no files verified / 仅抽测连接，未校验文件',
                   direct=args.direct, unavailable=failed)
            return int(bool(failed))
        return 0
    root = location('HARMATTAN_WORKSPACE', ROOT/'extracted/quickstart')
    media = location('GUEST_INPUTS', ROOT/'downloads/guest-media')
    if args.action == 'plan':
        resources.report(root, location('HARMATTAN_INPUT_CACHE', ROOT/'extracted/fajita-cache'))
        result('PLAN', 'No changes or phone access / 未改动文件，未访问手机',
               can_boot=start_host.MAC, missing_packages=sorted(set(start_host.packages(start_host.MAC))),
               missing_media=[item['filename'] for item in MEDIA if not (media/item['filename']).is_file()])
        return 0
    os.environ['HARMATTAN_PUBLIC'] = str(ROOT/'downloads/public')
    if args.china:
        os.environ.setdefault('PIP_INDEX_URL', start_network.PYPI)
        rust = os.environ.setdefault('RUSTUP_DIST_SERVER', start_network.RUST)
        os.environ.setdefault('RUSTUP_UPDATE_ROOT', rust.rstrip('/')+'/rustup')
        print('Using preferred mirrors / 本次优先使用镜像')
    require(re.fullmatch(r'[a-zA-Z0-9_./-]+', str(root.resolve())),
            'Use a simple ASCII path without spaces for HARMATTAN_WORKSPACE / 工作目录请用无空格的英文路径')
    host_work.check()
    if boot:
        host_work.durable(root)
    resources.check_space(root, resources.REPEAT if previous_image(root) else resources.DESKTOP)
    print('[1/5] Originals and host / 核对原始介质和主机')
    missing = media_files(media, args.fetch_media, config)
    if missing:
        result('NEED_MEDIA', 'Place authorized originals in downloads/guest-media/ or GUEST_INPUTS. / 请将有权使用的原始介质放入指定目录。',
               files=missing)
        return 2
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    host_work.private(root, directory=True)
    with (root/'start.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        folder = Path(tempfile.mkdtemp(dir=root, prefix='run-'))
        print('Private run / 本地记录', folder.name)
        pairing = None
        if boot:
            import start_phone
            try:
                pairing = start_phone.load_pairing(root)
            except (ValueError, KeyError, TypeError, OSError):
                result('DEVICE_STOP', 'Check the private pairing record. Do not replace it. / 请核对私有配对记录，禁止覆盖。')
                return 1
        python = start_host.prepare(root, folder, setup=args.setup, phone=boot)
        panel = pairing['panel_usb_id'] if pairing else 'HT6'+secrets.token_hex(5).upper()
        image, original, tools = build(python, root, folder, media, panel, args.setup)
        if not boot:
            result('IMAGE_VERIFIED', 'Verified image only. No phone access. / 镜像通过核验，未访问手机。',
                   directory=folder.name)
            return 0
        print('Image verified. Keep the 6T connected in fastboot. / 镜像已核验，请保持 6T 在 fastboot 并连接 USB。')
        try:
            start_phone.launch(root, folder, image, original, tools, pairing, panel)
        except (Exception, KeyboardInterrupt) as error:
            # Do not surface subprocess arguments (a fastboot timeout can include a serial).
            step = next((name for name in ('capture', 'boot', 'check-phone')
                         if (folder/(name+'.log')).exists()), 'pairing')
            result('DEVICE_STOP', 'Stop. Inspect the phone and private logs. Never retry automatically. / 请停止并检查手机和本地记录，禁止自动重试。',
                   directory=folder.name, step=step, error=type(error).__name__)
            return 1
        result('RAM_VERIFIED', 'Desktop report and paired A/B return verified. Check screen and touch by hand. / 桌面回传和双槽返回已核验，屏幕和触控需本人确认。',
               directory=folder.name)
        return 0


if __name__ == '__main__':
    os.umask(0o077)
    try:
        sys.exit(main())
    except BrokenPipeError:
        # A caller such as "sh start sources | head" stopped reading.
        sys.exit(1)
    except BlockingIOError:
        result('BUSY', 'A session is already running / 已有会话运行中')
        sys.exit(1)
    except ValueError as error:
        result('STOP', str(error))
        sys.exit(1)
    except (OSError, HTTPException, subprocess.SubprocessError, KeyboardInterrupt):
        result('STOP', 'Check storage, host setup and downloads / 请检查磁盘、主机依赖和下载')
        sys.exit(1)
