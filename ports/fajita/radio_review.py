#!/usr/bin/env python3
"""Summarize a paired radio diagnostic offline, including an interrupted one.

No phone operations, boot authorization, acceptance result or raw log output.
Receipt times mark the first complete USB prefix containing an event. They
are not device timestamps or the time of a crash.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

import hardware
from image import require
import paired_boot
import verify


MARKERS = {
    'PACK result=0': 'pack',
    'MODEM preflight offline=1': 'offline',
    'MODEM host_check=1': 'host_permission',
    'MODEM host_check=0': 'host_denied',
    'MODEM requested=manual': 'manual_request',
    'MODEM requested=button': 'button_request',
    'MODEM requested=host': 'host_request',
    'MODEM calibration_ram=1 driver=1': 'calibration_copy',
    'MODEM services=1 recovery=disabled': 'local_services',
    'MODEM start_errno=0': 'start_write',
    'MODEM started=1': 'running',
    'MODEM ready=1 ipa=1 link_down=1': 'ipa_ready',
    'MODEM ready=1 ipa=1 link_down=1 wlfw=1': 'ipa_wlfw_ready',
    'MODEM ready=1 ipa=1 wlfw=1': 'ipa_wlfw_ready',
    'WLAN armed=button': 'driver_button',
    'WLAN permit=1': 'driver_permission',
    'WLAN permit=0': 'driver_denied',
    'DRIVER group=wifi count=7 errno=0': 'wlan_modules',
    'MODEM running=1 rmtfs=1 interface=1': 'wlan_interface',
    'WIFI scan=passive api=nl80211': 'passive_scan_request',
    'WIFI scan=opening': 'interface_opening',
    'WIFI scan=up carrier=0': 'interface_up_unassociated',
    'WIFI scan=ack': 'scan_ack',
    'WIFI scan=results': 'scan_results',
    'WIFI station=starting': 'station_start',
    'WIFI scan=no_profile': 'no_configured_match',
    'WIFI supplicant=1 scan=started': 'station_scan',
    'WIFI association=requested': 'station_request',
    'WIFI association=completed': 'station_associated',
    'WIFI lease=ipv4': 'station_lease',
    'WIFI stopped=manual': 'station_disconnected',
    'RADIO_LOG lost=1': 'kernel_monitor_lost',
    'VIEWER_EXIT=finished': 'viewer_finished',
}


def summarize(data, times):
    """Only fixed categories and bounded numeric diagnostics can leave this parser."""
    events = []
    kernel = Counter()
    samples = []
    offset = 0
    for ms, end in times or [(None, len(data))]:
        for raw in data[offset:end].split(b'\n'):
            line = raw.decode('ascii', errors='replace')
            event = MARKERS.get(line)
            if event:
                events.append(dict(event=event, received_ms=ms))
            elif match := re.fullmatch(r'WLAN (inserting|inserted)=([1-7])', line):
                events.append(dict(event='module_'+match[1], received_ms=ms, index=int(match[2])))
            elif match := re.fullmatch(r'WLAN monitor down=1 ms=([0-9]{1,6})', line):
                samples.append(int(match[1]))
            elif match := re.fullmatch(r'WIFI scan=complete bss=([0-9]{1,5})', line):
                events.append(dict(event='bss_count', received_ms=ms, count=int(match[1])))
            elif match := re.fullmatch(r'WIFI listed=([0-9]{1,2})', line):
                events.append(dict(event='station_list', received_ms=ms, count=int(match[1])))
            elif match := re.fullmatch(r'WIFI monitor carrier=1 ipv4=1 ms=([0-9]{1,6})', line):
                events.append(dict(event='connected', received_ms=ms, elapsed_ms=int(match[1])))
            elif match := re.fullmatch(r'WIFI monitor carrier=0 ms=([0-9]{1,6})', line):
                events.append(dict(event='unassociated', received_ms=ms, elapsed_ms=int(match[1])))
            elif match := re.fullmatch(r'MODEM start_errno=([1-9][0-9]{0,3})', line):
                events.append(dict(event='start_error', received_ms=ms, errno=int(match[1])))
            elif match := re.fullmatch(r'DRIVER group=(modem|ipa|wifi) count=([0-7]) errno=([1-9][0-9]{0,3})', line):
                events.append(dict(event='driver_error', received_ms=ms, group=match[1],
                                   inserted=int(match[2]), errno=int(match[3])))
            elif match := re.fullmatch(r'RADIO_WINDOW ms=([0-9]{1,5}) samples=([0-9]{1,5}) max_gap_ms=([0-9]{1,4})', line):
                events.append(dict(event='readiness_window', received_ms=ms, duration_ms=int(match[1]),
                                   samples=int(match[2]), max_gap_ms=int(match[3])))
            elif re.fullmatch(hardware.MODEM_FAILURE+'|'+hardware.LEGACY_FAILURE, line):
                failure = dict(item.split('=') for item in line.split()[1:])
                events.append(dict(event='modem_stop', received_ms=ms,
                                   **{k: v if k == 'reason' else int(v) for k, v in failure.items()}))
            elif match := re.fullmatch(r'GPU fallback step=([0-9]{1,3})(?: vk_result=(-?[0-9]{1,10}))?', line):
                events.append(dict(event='gpu_fallback', received_ms=ms, step=int(match[1]),
                                   vk_result=int(match[2]) if match[2] else None))
            elif match := re.fullmatch('RADIO_LOG '+hardware.KERNEL_EVENT, line):
                kernel[match[1]] += 1
                events.append(dict(event='kernel_'+match[1], received_ms=ms, device_ms=int(match[2])))
            elif match := re.fullmatch(r'MODEM (?:monitor running=1 rmtfs=1 ipa=1 link_down=1(?: wlfw=1)?'
                                       r'|preflight host=1 offline=1) ms=([0-9]{1,7})', line):
                samples.append(int(match[1]))
            elif re.fullmatch(r'WIFI failed=[0-9]{1,6}', line):
                events.append(dict(event='wifi_stop', received_ms=ms, error=int(line.split('=')[1])))
            elif line.startswith('Early return:'):
                events.append(dict(event='early_return', received_ms=ms))
        offset = end
    return dict(events=events, kernel_categories=dict(kernel), samples=len(samples),
                last_sample_ms=samples[-1] if samples else None,
                usb_reports=len(times) if times else None, last_receipt_ms=times[-1][0] if times else None)


def review(build, profile, session):
    meta = verify.check_build(build)
    info = meta.get('hardware') or {}
    mode = hardware.modem_mode(info)
    scan = hardware.scan_mode(info)
    driver = hardware.driver_mode(info)
    guarded = hardware.guarded_scan(info)
    connection = hardware.connection_mode(info)
    require(meta['mode'] == 'panel' and (mode or scan or driver or connection),
            'expected a dedicated radio diagnostic')
    paired_boot.validate_profile(profile)
    # A historical held scan is evidence only. Never use it as a launch target.
    require(profile.get('panel_usb_id') == meta['usb_id'] and profile['image_sha256'] == meta['sha256']
            and profile.get('hardware_sha256') == info['sha256'] and profile.get('modem_check') == mode
            and profile.get('wifi_connection_only', False) is connection
            and profile.get('wifi_scan_only', False) is scan and profile.get('wifi_driver_only', False) is driver,
            'unpaired diagnostic')
    if driver or guarded or hardware.guarded_connection(info):
        paired_boot.check_target(profile, meta, panel=True)
    request = json.loads((session/'request.json').read_bytes())
    data = (session/'report.txt').read_bytes()
    require(0 < len(data) < 49152 and data.startswith(('HARMATTAN-RAM '+meta['run_id']+'\n').encode())
            and data.endswith(b'\n') and b'\0' not in data, 'missing or invalid report')
    verify.check_paired_request(meta, build, request, data.decode('utf-8', errors='replace'),
                                expected_ab=profile['ab'])
    # Early boot may have no pack banner at all. Never attribute events
    # after a transfer to a different experiment.
    banners = re.findall(rb'^(?:MODEM_TEST|WIFI_TEST|WLAN_TEST) .*$', data, re.M)
    expected = (b'WIFI_TEST connection=1 guarded=1 events=2' if hardware.guarded_connection(info) else
                b'WIFI_TEST connection=1 guarded=1' if connection else
                b'WLAN_TEST driver=1' if driver else b'WIFI_TEST passive=1 guarded=1' if guarded else
                b'WIFI_TEST passive=1' if scan else
                b'MODEM_TEST mode='+mode.encode('ascii'))
    require(banners == [expected] or (not banners and not re.search(
            rb'^(?:PACK ready|PACK result=|MODEM |WIFI |WLAN |RADIO_LOG |RADIO_WINDOW )', data, re.M)),
            'mismatched diagnostic banner')
    require((driver or guarded or connection or b'\nWLAN ' not in data) and (not driver or b'\nWIFI ' not in data),
            'mixed radio activity')
    times = verify.check_timeline(session) if (session/'timeline.jsonl').exists() else []
    require(times or not (driver or guarded or connection or mode in hardware.HOST_CHECKS), 'missing USB journal')
    label = 'wifi-connection' if connection else 'wlan-driver' if driver else mode or 'passive-scan'
    result = dict(diagnostic_only=True, mode=label, paired_return=None, **summarize(data, times))
    if connection:
        post = [e['elapsed_ms'] for e in result['events'] if e['event'] == 'connected']
        result.update(guarded=True, connection_samples=len(post), last_connection_ms=post[-1] if post else None)
    if guarded:
        post = [e['elapsed_ms'] for e in result['events'] if e['event'] == 'unassociated']
        result.update(guarded=True, scan_samples=len(post), last_scan_ms=post[-1] if post else None)
    if (session/'return.json').exists():
        returned = json.loads((session/'return.json').read_bytes())
        elapsed = returned['elapsed']
        require(returned['image'] == meta['sha256'] and returned['before'] == request['before']
                and type(elapsed) is int and 0 <= elapsed < 86400, 'mismatched paired return')
        paired_boot.validate_phone(profile, returned['after'])
        result['paired_return'] = dict(slots_unchanged=True, elapsed_s=elapsed,
                                       within_duration=info['seconds'] <= elapsed <= info['seconds']+75)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('--profile', required=True, type=Path)
    parser.add_argument('--capture', required=True, type=Path)
    args = parser.parse_args()
    try:
        result = review(args.build, json.loads(args.profile.read_bytes()), args.capture)
    except (KeyError, OSError, TypeError, ValueError):
        parser.error('missing, inconsistent or unpaired diagnostic evidence')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
