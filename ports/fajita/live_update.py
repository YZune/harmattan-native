#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Submit a reviewed source revision to the active paired launch diagnostic."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
import time

import hot_modules
from image import require, sha
import live_session as live
import rebuild_module as build


def read(path):
    return json.loads(path.read_bytes())


def review(target, data):
    """Keep device selection, module lifetime and the public interface pinned.
    This is a review boundary, not a sandbox for untrusted C.
    """
    kind = build.TARGETS[target]
    lock = read(build.SRC/'inputs.json')
    if kind == 'live':
        baseline = hot_modules.source(lock, 'live-display/fajita_trial.c')
        prefix = baseline[:baseline.index(b'{')+1]
        suffix = baseline[baseline.index(b'}'):]
        body = data[len(prefix):-len(suffix)]
        require(data.startswith(prefix) and data.endswith(suffix) and 0 < len(body) < 4096 and
                not any(t in body for t in (b'#', b'{', b'}')), 'edit only the encode_level body')
        return
    baseline = hot_modules.source(lock, 'hot-'+kind+'/fajita_trial.c')
    first, last = b'#ifdef FAJITA_CPU\n', b'#endif\n}'
    prefix, region = baseline.split(first, 1)
    region, suffix = region.split(last, 1)
    a, b = region.split(b'#else\n', 1)
    if target == 'cpu':
        prefix, suffix = prefix+first, b'#else\n'+b+last+suffix
    else:
        prefix, suffix = prefix+first+a+b'#else\n', last+suffix
    require(data.startswith(prefix) and data.endswith(suffix) and
            len(prefix)+len(suffix) < len(data) <= 65536 and b'#' not in data[len(prefix):-len(suffix)],
            'edit only the selected implementation within the pinned trial')


def validate(session, seq, target, data, source):
    if target in live.transport_dev.MODULES:
        return live.transport_dev.validate(session, seq, target, data, source)
    if target == 'driver':
        import driver_update
        return driver_update.validate(session, seq, data, source)
    folder = session/f'update-{seq}'/'build'
    src = (folder/'fajita_trial.c').read_bytes()
    review(target, src)
    receipt = read(folder/'revision.json')
    require(sha(src) == source.hex() == receipt['source'] and receipt['target'] == target and
            receipt['module'] == sha(data) and (folder/(target+'.ko')).read_bytes() == data and
            receipt['build_us'] > 0 and data.startswith(b'\x7fELF\x02\x01\x01') and
            b'name=fajita_trial\0' in data, 'missing matching live build')
    return receipt


def check_backlight(pair, i, count, first, second, page, ready, unload, finish, done):
    matches = []
    for label, value in zip(('trial', 'restored'), pair, strict=True):
        r = re.fullmatch(rf'{label}={i} start=(\d+) read=(\d+) trials={count} failed=0 normal_us=(\d+) level=384',
                         value)
        require(r, 'missing successful bound backlight transfer')
        matches.append(tuple(map(int, r.groups())))
    (start, read_us, old), (restore, confirm, normal) = matches
    a = re.fullmatch(rf'sample={i} backlight seq=1 us=(\d+) calls=0 at=0 level=0 status=0', first)
    b = re.fullmatch(rf'sample={i} backlight seq=2 us=(\d+) calls=1 at=(\d+) level=384 status=0', second)
    require(a and b and 0 < old < ready <= int(a[1]) <= start <= int(b[2]) <= read_us <=
            page['read_us'] <= page['us'] <= int(b[1]) <= unload and
            finish <= restore <= normal <= confirm <= done, 'incorrect backlight write or restore time')
    return dict(written_us=int(b[2]), restored_us=normal, level=384)


def check_modules(session, text, events, rows):
    records = re.findall(r'^MODULE (.*)$', text, re.M)
    pages = [e for e in events if e['kind'] == 'page']
    writes = re.findall(r'^BACKLIGHT (.*)$', text, re.M)
    count = 0
    require(len(writes) == 2*sum(r['target'] == 'backlight' for r in rows), 'wrong backlight count')
    require(len(records) == 4*len(rows), 'missing or duplicate module records')
    for i, row in enumerate(rows, 1):
        target = row['target']
        start, first, second, stop = records[i*4-4:i*4]
        active = re.fullmatch(rf'live={i} us=(\d+)', start)
        absent = re.fullmatch(rf'absent={i} page=(\d+) stop=(\d+) us=(\d+)', stop)
        require(active and absent, 'incomplete live module lifetime')
        ready = int(active[1])
        page, unload, finish = map(int, absent.groups())
        require(row['verified'] <= ready < unload < finish <= row['done'] and
                1 <= page <= len(pages), 'bad live module clock or page')
        row.update(load_us=ready-row['verified'], unload_us=finish-unload, page=page, resident_us=unload-ready)
        if target == 'backlight':
            count += 1
            row.update(check_backlight(writes[count*2-2:count*2], i, count, first, second,
                                       pages[page-1], ready, unload, finish, row['done']))
            continue
        samples = []
        for idx, value in enumerate((first, second), 1):
            prefix = f'sample={i} '
            require(value.startswith(prefix), 'wrong live module sample')
            samples.append(hot_modules.kernel_sample(target, value[len(prefix):], idx, ready, unload))
        a, b = samples
        require(a['us'] <= pages[page-1]['read_us'] <= pages[page-1]['us'] <= b['us'] and
                (target != 'memory' or a['total'] == b['total']), 'missing live page or changed total')
        row['samples'] = samples


def active(build_dir, capture):
    meta = read(build_dir/'manifest.json')
    request = read(capture/'request.json')
    window = read(capture/'window.json')
    plan = meta['live_session']
    desk = plan['mode'] == 'desk'
    seconds = meta['hardware']['seconds']-65 if desk else 90
    require(meta.get('probe') == (None if desk else 'launch') and plan['mode'] in live.MODES[1:] and
            request['run_id'] == meta['run_id'] and request['sha256'] == meta['sha256'] and
            window['mode'] == plan['mode'] and not (capture/'return.json').exists() and
            0 <= live.clock()-window['opened'] < (seconds-1)*1_000_000, 'not an active paired module session')
    with (build_dir/'boot.img').open('rb') as fp:
        try:
            fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            raise ValueError('paired receiver is no longer active')
    return plan['mode'], live.session_key(build_dir, meta), bytes.fromhex(window['token'])


def submit(build_dir, capture, kit=None, target=None, source=None, digest=None, owner=None):
    start = live.clock()
    mode, key, nonce = active(build_dir, capture)
    seq = 1
    while (capture/f'ack-{seq}.json').exists():
        prior = read(capture/f'ack-{seq}.json')
        require(' type=0 ' not in prior['receipt'], 'session already closed')
        seq += 1
    out = capture/f'update-{seq}'
    require(seq <= 9 and not out.exists(), 'already sent or pending, never retry a transfer')
    with tempfile.TemporaryDirectory(dir=capture) as tmp:
        staging = Path(tmp)
        if target:
            require(seq <= 8 and target in live.TYPES.values() and kit and source and digest,
                    'choose a target and pin its source')
            kind = live.kind(target)
            data = source.read_bytes()
            build.approved(data, digest)
            device = mode in live.transport_dev.MODULES
            require((target == 'driver') == (mode in live.DRIVERS) and
                    (target == mode if device else target not in live.transport_dev.MODULES) and
                    bool(owner) == (device or mode in live.DRIVERS), 'wrong owner or mode')
            if device:
                record = live.transport_dev.rebuild(kit, owner.resolve(), target, staging/'build', seq, data, digest)
                module = (staging/'build'/'checked.ko').read_bytes()
            elif target == 'driver':
                import driver_update
                record = driver_update.rebuild(kit, owner.resolve(), staging/'build', seq, data, digest)
                module = (staging/'build'/'checked.ko').read_bytes()
            else:
                review(target, data)
                copy = staging/'reviewed.c'
                copy.write_bytes(data)
                record = build.rebuild(kit, target, staging/'build', copy, digest)
                module = (staging/'build'/(target+'.ko')).read_bytes()
            require(record['module'] == sha(module), 'changed build')
            packet = live.encode(key, nonce, seq, kind, module, bytes.fromhex(digest))
        else:
            require(seq > 1 and not any((kit, source, digest, owner)), 'finish after one or more revisions')
            packet = live.encode(key, nonce, seq, 0, b'')
        live.decode(mode, key, nonce, seq, packet)
        require((mode, key, nonce) == active(build_dir, capture), 'session changed while building')
        live.write_json(staging/'host.json', dict(start=start, queued=live.clock()))
        (staging/'request.bin').write_bytes(packet)
        staging.rename(out)
    receipt = capture/f'ack-{seq}.json'
    end = live.clock()+6_000_000
    while not receipt.exists() and live.clock() < end and not (capture/'return.json').exists():
        time.sleep(.005)
    require(receipt.exists(), 'missing device acknowledgement, stop and preserve evidence')
    ack = read(receipt)
    require(ack['receipt'].endswith('tag='+packet[-32:].hex()), 'wrong device acknowledgement')
    return dict(seq=seq, target=target or 'finish', elapsed_us=ack['received']-start)


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('build', type=Path)
    p.add_argument('--capture', type=Path, required=True)
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument('--target', choices=live.TYPES.values())
    choice.add_argument('--finish', action='store_true')
    p.add_argument('--kit', type=Path)
    p.add_argument('--owner', type=Path, help='verified development driver build for retained revisions')
    p.add_argument('--source', type=Path)
    p.add_argument('--sha256')
    a = p.parse_args()
    print(json.dumps(submit(a.build, a.capture, a.kit, a.target, a.source, a.sha256, a.owner)))


if __name__ == '__main__':
    main()
