"""Compile and validate individual ARM32 clock adapters for a fixed RAM experiment."""
import argparse
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time

from image import file_sha, require, sha
import time_service

SRC = Path(__file__).resolve().parent
NAME = 'libfajita-time-device.so'
LIBS = ('libdl.so.2', 'libgcc_s.so.1', 'libc.so.6')
LIMIT = 65536
PLAN = 'etc/hot-time'


def adapter(data):
    require(512 < len(data) <= LIMIT and data[:7] == b'\x7fELF\x01\x01\x01' and
            struct.unpack_from('<HH', data, 16) == (3, 40) and
            all(marker in data for marker in (b'settimeofday\0', NAME.encode()+b'\0', b'/run/fajita')) and
            b'clock_settime' not in data, 'unexpected time adapter')
    return dict(bytes=len(data), sha256=sha(data))


def compile_trial(base, sdk, opt, out):
    import verify
    meta, inputs = verify._checked_image(base, check_shader=True, clock_libs=True)
    lock = json.loads((SRC/'inputs.json').read_bytes())['context_sdk']
    for name, digest in (lock['headers'] | lock['hardware_headers'] | lock['retail_ui_headers']).items():
        require(file_sha(sdk/'usr/include'/name) == digest, 'wrong SDK header '+name)
    out.mkdir(mode=0o700, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        libs = []
        for name in LIBS:
            dest = Path(tmp)/name
            dest.write_bytes(inputs[name])
            libs.append(dest)
        start = time.monotonic()
        subprocess.run([os.environ.get('HARMATTAN_ARMEL_CLANG', 'clang'), '-fuse-ld=lld', '-nostdlib',
                        '-Wall', '-Wextra', '-Werror', '-O'+opt, '-fno-stack-protector', '-fno-pie',
                        '-Wl,--build-id=none,-z,max-page-size=4096', '--target=arm-linux-gnueabihf',
                        '-mcpu=cortex-a8', '-mfpu=neon', '-mfloat-abi=hard', '--sysroot='+str(sdk.resolve()),
                        '-fPIC', '-shared', '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs',
                        '-Wl,-soname,'+NAME, SRC/'time-device.c', *libs, '-o', out/NAME], check=True)
        elapsed = time.monotonic()-start
    info = adapter((out/NAME).read_bytes())
    info.update(optimization=opt, base=meta['sha256'], source=file_sha(SRC/'time-device.c'),
                libs={name: sha(inputs[name]) for name in LIBS})
    (out/'trial.json').write_text(json.dumps(info, indent=2)+'\n')
    print(f'Compiled {info["bytes"]} bytes in {elapsed:.3f}s after base and SDK verification')


def plan(items):
    require(isinstance(items, list) and 1 <= len(items) <= 3 and
            all(isinstance(i, dict) and set(i) == {'sha256', 'bytes'} and
                type(i['bytes']) is int and 512 < i['bytes'] <= LIMIT and
                isinstance(i['sha256'], str) and re.fullmatch('[0-9a-f]{64}', i['sha256']) for i in items)
            and len({i['sha256'] for i in items}) == len(items), 'invalid RAM time trials')
    return (str(len(items))+'\n'+''.join(f"{i['bytes']} {i['sha256']}\n" for i in items)).encode()


def stage(candidates, tree, out):
    items = []
    for pos, source in enumerate(candidates, 1):
        record = json.loads((source/'trial.json').read_bytes())
        with (source/NAME).open('rb') as stream:
            data = stream.read(LIMIT+1)
        item = adapter(data)
        require(all(item[key] == record.get(key) for key in item) and
                record.get('libs') == {lib: sha(tree.resolve('lib/'+lib)) for lib in LIBS} and
                data != tree.resolve(time_service.DEVICE), 'changed or redundant clock trial')
        items.append(item)
        with (out/f'trial-{pos}.so').open('xb') as stream:
            stream.write(data)
        # Include each candidate in the normal ABI and dependency checks.
        tree.file(f'usr/lib/trial-{pos}.so', data, 0o755)
    tree.file(PLAN, plan(items), 0o600)
    return items


def payload(folder, meta):
    items = meta.get('hot_time')
    plan(items)
    require(meta.get('probe') == 'launch' and meta.get('mode') == 'ui-check' and
            meta.get('trace_version') == 1, 'unexpected RAM trial mode')
    data = []
    for pos, expected in enumerate(items, 1):
        with (folder/f'trial-{pos}.so').open('rb') as stream:
            trial = stream.read(LIMIT+1)
        require(adapter(trial) == expected, 'clock trial bytes changed')
        data.append(trial)
    return b''.join(data)


def verify(tree, meta, folder):
    enabled = 'hot_time' in meta
    require((PLAN in tree.rows) == (b'HOT ready=' in tree.resolve('init')) == enabled,
            'wrong RAM time entry point')
    if enabled:
        require(tree.resolve(PLAN) == plan(meta['hot_time']) and
                not any(i['sha256'] == sha(tree.resolve(time_service.DEVICE)) for i in meta['hot_time']),
                'unmatched RAM time plan')
        payload(folder, meta)


class Trials:
    """One transfer, following this run's extension receipt and fixed readiness marker."""
    def __init__(self, meta, wire):
        items = meta['hot_time']
        plan(items)
        require(meta.get('probe') == 'launch' and meta.get('mode') == 'ui-check' and
                meta.get('trace_version') == 1, 'unexpected trial transport')
        offset = 0
        for item in items:
            size = item['bytes']
            require(adapter(wire[offset:offset+size]) == item, 'unmatched trial bytes')
            offset += size
        require(offset == len(wire), 'extra trial bytes')
        self.ready = f'\nHOT ready={len(items)}\n'.encode()
        self.wire = wire
        self.sent = 0

    def pending(self, report):
        return (self.sent < len(self.wire) and report.count(self.ready) == 1 and
                report.count(b'\nHOT ready=') == report.count(b'\nPACK result=0\n') == 1 and
                report.count(b'\nUI_CHECK isolated=1\n') == 1 and
                not any(word in report for word in (b'\nHOT loaded=', b'\nEarly return:',
                                                     b'\nEXIT timed=', b'\nVIEWER_EXIT=')))

    def write(self, fd):
        n = os.write(fd, self.wire[self.sent:self.sent+16384])
        require(n > 0, 'RAM clock transfer stalled')
        self.sent += n


def check(meta, text):
    import retail_ui
    items = meta['hot_time']
    plan(items)
    n = len(items)
    rows = re.findall(r'^HOT (.*)$', text, re.M)
    require(len(rows) == n+3 and rows[0] == f'ready={n}' and
            re.fullmatch(rf'loaded={n} ms=\d+', rows[1]), 'missing RAM clock transfer')
    result = dict(transfer_ms=int(rows[1].split('=')[-1]), cycles=[])
    owners = retail_ui.clock_probes(text, 'Trial owner')
    readings = retail_ui.clock_probes(text, 'Trial read')
    require(len(owners) == len(readings) == n+1 and
            all(value.startswith('[Argument: (bbbba(iu)asaiai(iu)ssisbs) false, false, true, true, ') and
                value.endswith('"/usr/share/zoneinfo/Asia/Shanghai", "Asia/Shanghai", 28800, '
                               '"CST", false, "Asia/Shanghai"]') for _, value in readings) and
            text.index('HOT ready=') < text.index('HOT loaded=') < text.index('HOT slot=') and
            not re.search(r'^EXIT timed=', text, re.M),
            'missing trial bus checks')
    original = re.findall(r'^OWNER TimeDevice pid=(\d+) uid=1000 gid=1000$', text, re.M)
    require(len(original) == 1, 'missing cold time service')
    require(0 <= result['transfer_ms'] <= 5000, 'unexpected trial transfer duration')
    pids = [original[0]]
    block = text.split('HOT loaded=', 1)[1]
    for i, (row, (_, pid)) in enumerate(zip(rows[2:], owners, strict=True), 1):
        slot = i if i <= n else 0
        path = f'/run/trial-{i}.so' if slot else '/'+time_service.DEVICE
        event = re.fullmatch(rf'slot={slot} old={pids[-1]} stopped=(0|143) pid=(\d+) ms=(\d+)', row)
        current, marker, block = block.partition('HOT '+row+'\n')
        require(marker and current.count('[OK] Trial owner rc=0\n'+pid+'\n') == 1 and
                current.count('[OK] Trial read rc=0\n') == 1, 'out-of-order clock evidence')
        require(event and event[2] == pid and int(pid) > 1 and pid not in pids and
                0 < int(event[3]) <= 4000, 'invalid RAM clock restart')
        for role, module in [('Service', 'libtimed.so.0'), ('Adapter', path)]:
            name = f'Trial{role}{slot}'
            require(f'PROCESS {name} ' in current and f'OWNER {name} ' in current and
                    re.findall(rf'^PROCESS {name} (.*)$', text, re.M) ==
                    [f'/usr/bin/timed pid={pid} QtGui=0 {module}=1 emulation=0'] and
                    re.findall(rf'^OWNER {name} (.*)$', text, re.M) == [f'pid={pid} uid=1000 gid=1000'],
                    'missing trial module or UID')
        pids.append(pid)
        result['cycles'].append(dict(slot=slot, pid=int(pid), ms=int(event[3])))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--touch-context', type=Path, required=True)
    parser.add_argument('--opt', choices=['1', '2', '3', 's'], default='s')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    compile_trial(args.base, args.touch_context, args.opt, args.out)
