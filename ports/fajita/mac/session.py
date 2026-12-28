# SPDX-License-Identifier: GPL-2.0-only
"""Run one paired desktop. Keep the supervisor alive even if the app closes."""
import contextlib
import json
import os
import queue
from pathlib import Path
import sys
import tempfile
import threading
import traceback

PORT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT))
import companion_link as link
import hardware
from shared import host_work
import paired_boot
import retail_ui
import verify
from image import file_sha, require

output = sys.stdout.buffer
lock = threading.Lock()


def emit(event, payload=b'', **fields):
    with lock:
        try:
            output.write(json.dumps(dict(event=event, length=len(payload), **fields)).encode()+b'\n')
            if payload:
                output.write(payload)
            output.flush()
        except BrokenPipeError:
            pass


def checked(config):
    build = Path(config['build'])
    for name, digest in config['pins'].items():
        require(file_sha(build/name) == digest, 'changed input')
    fastboot = Path(config['fastboot'])
    require(file_sha(fastboot) == config['fastbootHash'], 'changed fastboot')
    profile = json.loads((build/'profile.json').read_bytes())
    meta = verify.check_build(build)
    require(meta.get('companion_touch') and meta['hardware']['seconds'] == config['seconds'], 'wrong desktop')
    paired_boot.check_target(profile, meta, panel=True)
    return build, profile, meta, paired_boot.PairedPhone(profile, fastboot)


def serve(channel):
    # Preview can wait for a flip and Tracker can take seconds. Read pointer
    # reports independently, without racing two readers on the same stream.
    jobs = queue.Queue(maxsize=1)
    failed = threading.Event()

    def ordinary():
        try:
            while True:
                try:
                    job = jobs.get(timeout=2 if channel.resident else None)
                except queue.Empty:
                    channel.request('ping')
                    continue
                if job is None:
                    return
                try:
                    fields, payload = channel.request(*job)
                    emit('reply', payload, **fields)
                except link.FileError as error:
                    emit('reply', error=error.args[0])
        except Exception as error:
            failed.set()
            channel.failure(error)

    worker = threading.Thread(target=ordinary, daemon=True)
    worker.start()
    emit('ready', persistent=channel.persistent)
    with open(os.dup(sys.stdin.fileno()), 'rb') as source:
        while line := source.readline(16384):
            if failed.is_set():
                return
            query = json.loads(line)
            op, length = query['op'], query['length']
            if op == 'touch':
                require(length == 0, 'unexpected pointer payload')
                try:
                    channel.touch.send(query['phase'], query['points'])
                    emit('touch')
                except link.FileError as error:
                    emit('touch', error=error.args[0])
                continue
            require((op in link.OPS or op == 'next') and 0 <= length <= link.LIMIT and
                    (not length or op in ('put', 'rename')), 'invalid client request')
            extra = source.read(length)
            require(len(extra) == length, 'incomplete request')
            jobs.put_nowait((op, query['path'], extra))
    if not failed.is_set():
        jobs.put(None)
    worker.join()


def resident_link(config, failure):
    # Direct connection has no boot operation, fastboot or image dependency.
    pair = config['resident']
    key = link.read_key(Path(pair['build']), pair)
    return link.Link(key, serve, failure, resident=True)


def attach(config):
    def failure(error):
        traceback.print_exception(error)
        emit('lost')

    channel = resident_link(config, failure)
    channel.attach(config['resident']['device'])


def run(config, check_only):
    build, profile, meta, phone = checked(config)
    if check_only:
        if 'resident' in config:
            resident_link(config, None)
        emit('checked')
        return
    folder = Path(tempfile.mkdtemp(dir=config['sessions'], prefix='usb-'))
    session = folder/'status'
    ending = threading.Event()
    lost = threading.Event()

    def failure(error):
        if ending.is_set():
            return
        lost.set()
        traceback.print_exception(error)
        emit('lost')

    def progress(line):
        if line == 'PACK result=0':
            emit('desktop')
        elif line.startswith('DISPLAY stride='):
            emit('timer')
        elif line.startswith(('Early return:', 'Panel report interrupted', 'EXIT bridge=', 'VIEWER_EXIT=')):
            ending.set()
            emit('ending')

    channel = link.Link(link.read_key(build, meta), serve, failure, resident=bool(meta['hardware'].get('resident')))
    emit('checking')
    before, after, elapsed = phone.boot_once(build, meta, lambda: emit('booted'),
        panel_out=session, progress=progress, companion=channel)
    with (session/'return.json').open('x') as stream:
        json.dump(dict(before=before, after=after, elapsed=elapsed, image=meta['sha256']), stream, indent=2)
    emit('returned')
    try:
        if phone.panel_error:
            raise phone.panel_error
        verify.check_paired_return(meta, build, session, expected_ab=profile['ab'])
        result = verify.check_panel(meta, session)
        require(not result['kernel_errors'], 'kernel errors')
        hardware.require_active(result['hardware'])
        retail_ui.require_graphics(meta, result)
        require(channel.started and not lost.is_set(), 'channel unavailable')
    except Exception as error:
        traceback.print_exception(error)
        emit('failed', message='手机已返回 fastboot，A/B 槽位状态未变。完整桌面校验未通过，请查看会话记录。')
        sys.exit(1)
    emit('finished')


if __name__ == '__main__':
    os.umask(0o077)
    with contextlib.redirect_stdout(sys.stderr):
        try:
            require(len(sys.argv) == 3 and sys.argv[2] in ('check', 'boot', 'attach'), 'choose check, boot or attach')
            config = json.loads(Path(sys.argv[1]).read_bytes())
            # A signed application bundle is never a writable checkout.
            host_work.REGISTRY = Path(config['sessions']).resolve()/'.harmattan-tmp'
            host_work.durable(Path(config['sessions']), Path(config['build']), Path(config['fastboot']),
                              Path(config['resident']['build']) if 'resident' in config else None)
            host_work.check(clean=True)
            if sys.argv[2] == 'attach':
                attach(config)
            else:
                run(config, sys.argv[2] == 'check')
        except Exception as error:
            traceback.print_exception(error)
            messages = {'paired 6T not found in fastboot': '未找到已配对的 6T，请检查 USB 连接和 fastboot 模式。',
                        'battery voltage outside the test range': '电压不在 3750 至 4500 mV 范围内，已停止启动。',
                        'changed input': '配对文件或镜像有变动，请用核验过的构建重新打包助手。',
                        'resident ports unavailable': '未找到配对的常驻桌面，请检查 USB 连接和手机系统版本。',
                        'changed fastboot': 'fastboot 已变更，请核对版本并重新打包助手。'}
            emit('failed', message=messages.get(str(error), '配对或会话校验失败，已停止。请检查本次记录。'))
            sys.exit(1)
