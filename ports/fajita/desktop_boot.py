#!/usr/bin/env python3
"""Paired trials of one verified resident candidate. No host-side writes to partitions.
The RAM trial uses the real system_b payload. Each return to fastboot is
a separate check from the operator's observation of the screen and touch.
"""
import argparse
import fcntl
import os
from pathlib import Path
import time

import commission
from shared import host_resources, host_work
import image_store
from commission import read_json, record
from image import file_sha, require, sha
import paired_boot
import rescue
import rom


def returned_ab(phase, values, *, expected=None):
    """An ordinary first boot may consume one A attempt. Never forgive a slot change."""
    ab = rescue.INITIAL.copy()
    if phase in ('first', 'trial') and expected == rescue.RESIDENT:
        ab = rescue.RESIDENT
    elif phase == 'exercise':
        require(isinstance(expected, dict) and expected.get('slot-successful:a') == 'yes' and
                expected.get('slot-retry-count:a') in ('6', '7') and
                expected == ab | {'slot-successful:a': 'yes',
                                  'slot-retry-count:a': expected['slot-retry-count:a']},
                'need a verified successful A slot')
        paired_boot.validate_ab(expected)
        ab = expected
    elif phase == 'first':
        attempts = values['slot-retry-count:a']
        success = values['slot-successful:a']
        require(attempts in ('6', '7') and success in ('no', 'yes'), 'unexpected first boot status')
        ab.update({'slot-retry-count:a': attempts, 'slot-successful:a': success})
    else:
        require(phase == 'trial', 'unexpected return phase')
    paired_boot.validate_phone({'ab': ab}, values)
    return ab


def attributes(ab):
    paired_boot.validate_ab(ab)
    return 7 | (int(ab['slot-retry-count:a']) << 3) | (64 if ab['slot-successful:a'] == 'yes' else 0)


def binding(phase, profile, plan, meta):
    return dict(phase=phase, serial_sha256=profile['serial_sha256'], model=profile['model'],
                system=plan['new_system'], boot=plan['new_boot'], image=meta['sha256'],
                run_id=meta['run_id'], table=plan['table'])


def check_return(history, phase, profile, plan, meta, *, expected=None):
    folder = history/phase
    request, back = read_json(folder/'request.json'), read_json(folder/'return.json')
    bound = binding(phase, profile, plan, meta)
    require(read_json(folder/'departure.json') == dict(request=request, disconnect=True)
            and request == bound | dict(before=request['before']) and back['request'] == request
            and back['disconnect'] is True and type(back['elapsed']) is int and 1 <= back['elapsed'] <= 1800,
            'unmatched desktop return')
    initial = rescue.RESIDENT if 'bank' in plan else rescue.INITIAL
    after = returned_ab(phase, back['after'], expected=expected if phase == 'exercise' else initial)
    paired_boot.validate_phone({'ab': after if phase == 'exercise' else initial}, request['before'])
    return after


def check_payload(candidate, plan, meta):
    hw = meta['hardware']
    data = (candidate/'boot.img').read_bytes()
    require(meta['mode'] == 'standalone' and meta.get('usb_id') is None and not hw['wifi']
            and hw.get('resident') is True and hw['rom']['source'] == 'partition'
            and hw['rom'].get('bank', 0) == plan.get('bank', 0)
            and hw['retail_ui'] and meta['ams641rw'] and meta['display_recovery']
            and hw['rom']['sha256'] == file_sha(candidate/rom.NAME) == plan['new_prefix']
            and 0 < len(data) == meta['bytes'] <= rom.LIMIT and sha(data) == meta['sha256']
            and sha(data.ljust(rom.BOOT_CAPACITY, b'\0')) == plan['new_boot'],
            'wrong paired desktop payload')
    return data


def dispatch(phone, serial, phase, candidate, data, meta):
    require(not phone.sent, 'desktop was already requested')
    phone.sent = True
    if phase == 'trial':
        # Never stamp, alter or flash this standalone image.
        with host_work.session(candidate) as folder:
            image = folder/'trial.img'
            require(sha(data) == meta['sha256'], 'trial changed')
            if not image_store.clone_private(candidate/'boot.img', image):
                with image.open('xb') as copy:
                    copy.write(data)
            require(file_sha(image) == meta['sha256'], 'trial changed')
            response = phone._command('-s', serial, 'boot', str(image), timeout=35)
            require(response.count('OKAY') >= 2, 'trial not acknowledged')
    else:
        require(phase in ('first', 'exercise', 'launch'), 'unknown desktop phase')
        response = phone._command('-s', serial, 'reboot')
        require('OKAY' in response, 'reboot not acknowledged')
    start = time.monotonic()
    while time.monotonic()-start < 15:
        time.sleep(1)
        if phone.connected() is None:
            print('Acknowledged', phase, 'and verified USB departure.', flush=True)
            return start
    raise TimeoutError('no departure, stop and inspect')


def wait_for_return(phone, phase, serial, start, folder, request):
    while time.monotonic()-start < 1800:
        time.sleep(2)
        current = phone.connected()
        if current is None:
            continue
        require(current == serial, 'different fastboot peer')
        values = {}
        for k in (*paired_boot.FIXED, *paired_boot.AB_KEYS, 'battery-voltage'):
            values[k] = paired_boot.value(phone._command('-s', serial, 'getvar', k), k)
        record(folder/'observed.json', values)
        ab = returned_ab(phase, values, expected=phone.profile['ab'])
        other = paired_boot.PairedPhone(phone.profile | dict(ab=ab), phone.fastboot)
        same, after = other.check()
        require(same == serial, 'different return phone')
        elapsed = int(time.monotonic()-start)
        record(folder/'return.json', dict(request=request, disconnect=True, after=after, elapsed=elapsed))
        print('Observed paired return after', elapsed, 's, A attributes', attributes(ab),
              'successful', ab['slot-successful:a'], 'unchanged B, mV', after['battery-voltage'], flush=True)
        return
    raise TimeoutError('no paired return within 30 minutes, inspect phone')


def watch_launch(phone, folder, start, seconds):
    """Look for a premature fastboot return through the RAM session's full window.
    Absence from the fastboot device list cannot establish display or OS health.
    """
    require(120 <= seconds <= 1800, 'wrong comparison window')
    limit = seconds + 65
    while True:
        elapsed = int(time.monotonic()-start)
        if phone.connected() is not None:
            record(folder/'unexpected.json', dict(elapsed=elapsed, fastboot=True))
            raise ValueError('unexpected return to fastboot, inspect without retrying')
        if elapsed >= limit:
            record(folder/'watch.json', dict(elapsed=elapsed, ram_seconds=seconds, fastboot=False))
            print('No paired fastboot return observed for', elapsed, 's. Check the screen by hand.', flush=True)
            return
        time.sleep(min(3, limit-elapsed))


def previous(history, phase, profile, plan, meta):
    """A reboot requires the matching boot write. Final launch requires successful A."""
    ab = rescue.RESIDENT if 'bank' in plan else rescue.INITIAL
    for step in commission.before_trial(history, plan):
        commission.check_step(history/step, step, plan, profile, expected=meta)
    if phase == 'trial':
        require(not (history/'boot').exists(), 'trial requires untouched boot')
    else:
        require(phase in ('first', 'exercise', 'launch'), 'unknown desktop phase')
        check_return(history, 'trial', profile, plan, meta)
        commission.check_step(history/'boot', 'boot', plan, profile, expected=meta)
    if phase in ('exercise', 'launch'):
        ab = check_return(history, 'first', profile, plan, meta)
        if ab['slot-successful:a'] != 'yes':
            commission.check_step(history/'accept-a', 'accept-a', plan, profile, expected=meta)
            last = read_json(history/'accept-a'/'return.json')
            paired_boot.validate_phone({'ab': ab}, last['before'])
            ab = ab | {'slot-successful:a': 'yes'}
            paired_boot.validate_phone({'ab': ab}, last['after'])
        if phase == 'launch' and (history/'exercise').exists():
            check_return(history, 'exercise', profile, plan, meta, expected=ab)
    require(not any((history/stage).exists() for stage in ('restore-boot', 'restore-system')),
            'desktop unavailable during recovery')
    return ab


def run(paths, source, plan, history, phase, fastboot):
    import verify
    host_work.durable(history, paths.candidate)
    host_work.check(clean=True)
    host_resources.check_space(paths.candidate, 0.125, history, 0.125)
    meta = verify.check_build(paths.candidate, check_shader=True)
    paired_boot.require_release(meta, 'desktop trial')
    data = check_payload(paths.candidate, plan, meta)
    ab = previous(history, phase, source, plan, meta)
    profile = {k: source[k] for k in ('model', 'serial_sha256')}
    profile.update(image_sha256=meta['sha256'], ab=ab)
    phone = paired_boot.PairedPhone(profile, fastboot)
    folder = history/phase
    with (paths.candidate/'boot.img').open('rb') as base:
        fcntl.flock(base, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not (paths.candidate/(phase+'-requested')).exists(), 'phase already attempted')
        serial, before = phone.check()
        request = binding(phase, source, plan, meta) | dict(before=before)
        folder.mkdir(mode=0o700, exist_ok=False)
        record(paths.candidate/(phase+'-requested'), request)
        record(folder/'request.json', request)
        print('Matched A/B state, mV', before['battery-voltage'], flush=True)
        start = dispatch(phone, serial, phase, paths.candidate, data, meta)
        record(folder/'departure.json', dict(request=request, disconnect=True))
        if phase == 'launch':
            watch_launch(phone, folder, start, meta['hardware']['seconds'])
        else:
            wait_for_return(phone, phase, serial, start, folder, request)
            check_return(history, phase, source, plan, meta, expected=ab)


def main():
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--context', type=Path, required=True)
    ap.add_argument('--history', type=Path, required=True)
    ap.add_argument('--fastboot', type=Path, required=True)
    ap.add_argument('--once', choices=('trial', 'first', 'exercise', 'launch'), required=True)
    args = ap.parse_args()
    paths, source, plan = commission.checked_context(args.context, 'boot',
                                                      127 if 'previous' in read_json(args.context) else 63)
    run(paths, source, plan, args.history, args.once, args.fastboot)


if __name__ == '__main__':
    main()
