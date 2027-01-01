#!/usr/bin/env python3
"""Compare a local candidate to a complete RAM rehearsal and two layout readings.
No device access. Capacity checks cannot establish bootability or authorize installation.
"""
import argparse
import json
from pathlib import Path
import re

import hardware
import layout
import linux739
import paired_boot
import rom
import verify
import wcn739
from image import require, sha


def sizes(path, meta):
    lines = path.read_text().splitlines()
    require(len(lines) == 3 and lines[0] == 'Verified '+meta['run_id']+' '+meta['sha256'],
            'different survey build in fastboot log')
    m = re.fullmatch(r'Matched A/B state before and after capacity check, mV ([0-9]{4}) ([0-9]{4})',
                     lines[1])
    require(m and all(3750 <= int(m[k]) <= 4500 for k in (1, 2)), 'missing paired size checks')
    values = json.loads(lines[2])
    require(set(values) == set(layout.SIZES) and all(map(layout.size_ok, values.values()))
            and json.dumps(values, sort_keys=True) == lines[2], 'invalid capacity log')
    return values


def evidence(build, session):
    meta = verify.check_build(build)
    report = verify.check_panel(meta, session)
    verify.check_paired_return(meta, build, session)
    require(not report['kernel_errors'], 'display error in capture')
    last = json.loads((session/'return.json').read_bytes())['after']
    return meta, report['hardware'], {k: last[k] for k in paired_boot.AB_KEYS}


def compare_sessions(candidate, trial):
    """The only programs expected to change are PID 1 and the loader.
    A different time limit also changes the bridge and the hardware service.
    Keep those identical by requiring a rehearsal of the same duration.
    """
    require(linux739.same_kernel(candidate, trial),
            'different rehearsal kernel or board inputs')
    require(candidate['hardware']['seconds'] == trial['hardware']['seconds'],
            'need a rehearsal with the same time limit')
    if 'companion' in candidate or 'companion' in trial:
        require(candidate.get('companion_id') == trial.get('usb_id') and candidate.get('companion_id')
                and candidate.get('companion') == trial.get('companion'), 'different companion pairing')
    entries = candidate['entries']
    other = trial['entries']
    transport = {'init', 'bin/load-pack'}
    identity = 'var/lib/dbus/machine-id'
    identities = {identity}
    if 'pr13_overlay' in candidate:
        identities.add('pr13-board/'+identity)
    require(entries.keys() == other.keys() and transport | identities <= entries.keys(),
            'different rehearsal file set')
    for meta in (candidate, trial):
        machine = (sha(meta['run_id'].encode())[:32]+'\n').encode()
        require(all(meta['entries'][name] == dict(mode='0o100644', size=len(machine), sha256=sha(machine))
                    for name in identities),
                'unexpected session machine ID')
    for path in entries:
        if path in transport:
            require(entries[path]['mode'] == other[path]['mode'] == '0o100755' and
                    entries[path]['sha256'] != other[path]['sha256'], 'unexpected ROM program '+path)
        elif path not in identities:
            require(entries[path] == other[path], 'different rehearsal entry '+path)
    return len(entries) - len(transport) - len(identities)


def compare(args):
    candidate = verify.check_build(args.candidate)
    require(not hardware.radio_hold(candidate), hardware.RADIO_HOLD)
    require(not candidate['hardware'].get('embedded'), 'self-contained images have no system_b rehearsal')
    trial, hw, ab = evidence(args.rehearsal, args.capture)
    diagnostic, survey, initial = evidence(args.survey, args.survey_capture)
    require(linux739.same_kernel(candidate, trial) and
            linux739.same_kernel(candidate, diagnostic),
            'candidate, rehearsal and survey must use the same kernel and board inputs')
    require(diagnostic['hardware'].get('storage_survey') is True and ab == initial and
            trial['usb_id'] == diagnostic['usb_id'], 'mismatched survey or slot states')
    station = wcn739.resident(candidate['hardware'])
    require(station == wcn739.rehearsal(trial['hardware']) and (not station or
            (linux739.storage_board(diagnostic) and hw.get('resident_wlan_idle') is True and
             hw.get('modem_powered') is False)), 'missing unpowered WLAN rehearsal or matching survey')
    hardware.require_active(survey)
    hardware.require_active(hw, radio_idle=hw.get('radio_idle', False))
    result = rom.feasibility(candidate, trial, survey['partitions'], sizes(args.sizes, diagnostic),
                             ab['current-slot'])
    if 'mydocs' in candidate:
        import resident
        import rescue
        require(ab == rescue.RESIDENT and candidate['mydocs'] == resident.storage_policy(survey),
                'candidate differs from the paired userdata survey')
        result['storage'] = 'userdata/MyDocs'
    require(candidate.get('system_files') == trial.get('system_files') and
            all(candidate[k] == trial[k] for k in ('retail_sha256', 'sources', 'keyboard', 'system_ui',
            'organiser', 'chinese', 'ams641rw', 'touch_context', 'single_pointer', 'power_context')),
            'different desktop or application set')
    result['matched_entries'] = compare_sessions(candidate, trial)
    result['transport_specific'] = ['init', 'bin/load-pack', 'var/lib/dbus/machine-id']
    if 'pr13_overlay' in candidate:
        result['transport_specific'].append('pr13-board/var/lib/dbus/machine-id')
    if args.rootfs:
        result['original_files'] = verify.compare_retail(candidate, args.rootfs)
    if candidate['hardware'].get('resident'):
        bank = candidate['hardware']['rom'].get('bank', 0)
        offset, capacity = rom.bank_layout(bank)
        result.update(boot_target='boot_a', system_target='system_b', bank=bank, bank_offset=offset,
                      bank_spare=capacity-candidate['hardware']['rom']['bytes'],
                      slot_success='preserve' if ab['slot-successful:a'] == 'yes' else 'separate acceptance',
                      installation='separate paired tool required', automatic_timeout=False)
    result.update(current_slot=ab['current-slot'], successful=[s for s in ('a', 'b')
                  if ab['slot-successful:'+s] == 'yes'], boot_bytes=candidate['bytes'],
                  system_bytes=candidate['hardware']['rom']['bytes'],
                  rehearsal_seconds=trial['hardware']['seconds'],
                  candidate_seconds=None if candidate['hardware'].get('resident') else candidate['hardware']['seconds'],
                  reboot_verified='RAM to fastboot only', clock_confirmed=hw.get('clock_confirmed', False),
                  wifi_included=station or trial['hardware']['wifi'], resident_wlan_idle=station,
                  wifi_scan=bool(hw.get('scan_counts')),
                  ipv4_lease=hw.get('ipv4_lease', False))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('candidate', type=Path)
    p.add_argument('--rehearsal', type=Path, required=True)
    p.add_argument('--capture', type=Path, required=True)
    p.add_argument('--survey', type=Path, required=True)
    p.add_argument('--survey-capture', type=Path, required=True)
    p.add_argument('--sizes', type=Path, required=True, help='private stdout of paired_boot --check-layout')
    p.add_argument('--rootfs', type=Path, help='compare the selected PR1.3 originals')
    args = p.parse_args()
    print(json.dumps(compare(args), indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, KeyError, ValueError) as error:
        raise SystemExit('No verified ROM plan. ' + str(error))
