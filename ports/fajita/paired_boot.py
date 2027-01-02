#!/usr/bin/env python3
"""One bounded interactive boot on a previously identified, unlocked OnePlus 6T.

No automatic pairing. A product of "sdm845" alone cannot identify a 6T.
The local profile pins both the phone and the exact base image. No profile,
serial, firmware or device-specific fastboot executable is shipped here.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import time

import clock_image
import hardware
from shared import host_resources, host_work
import layout
import linux739
import wcn739
import receiver
import upstart
import retail_ui
import probe_groups
import sensors
from image import require, sha


AB_KEYS = ('current-slot',) + tuple(
    key + ':' + slot for slot in ('a', 'b')
    for key in ('slot-unbootable', 'slot-successful', 'slot-retry-count'))
FIXED = {'product': 'sdm845', 'unlocked': 'yes', 'battery-soc-ok': 'yes'}


def require_release(meta, operation):
    """Keep historical read-only records, but only 7.3.9 may start new work."""
    release = linux739.release_of(meta)
    require(release == linux739.RELEASE,
            f'retired {release} {operation}; use a verified 7.3.9 build')
    return release


def validate_profile(profile):
    require(profile['model'] == 'oneplus,fajita', 'expected a paired OnePlus 6T')
    for key in ('serial_sha256', 'image_sha256'):
        require(re.fullmatch('[0-9a-f]{64}', profile[key]), 'invalid digest '+key)
    validate_ab(profile['ab'])


def validate_ab(ab):
    require(set(ab) == set(AB_KEYS) and ab['current-slot'] in ('a','b'), 'missing A/B fields')
    for slot in ('a', 'b'):
        good = ab['slot-successful:'+slot]
        attempts = ab['slot-retry-count:'+slot]
        require(ab['slot-unbootable:'+slot] == 'no' and good in ('yes','no') and
                re.fullmatch('[0-7]', attempts) and (good == 'yes' or int(attempts) > 0),
                'unusable or unknown slot '+slot)


def validate_phone(profile, values):
    for name, expected in (FIXED | profile['ab']).items():
        require(values.get(name) == expected, 'unexpected fastboot state '+name)
    voltage = values.get('battery-voltage','')
    require(re.fullmatch('[0-9]{4}',voltage) and 3750 <= int(voltage) <= 4500,
            'battery voltage outside the test range')


def match_device(output, digest):
    found = []
    for row in output.splitlines():
        parts = row.split()
        if len(parts) >= 2 and parts[1] == 'fastboot' and re.fullmatch('[0-9a-zA-Z]+', parts[0]):
            if sha(parts[0].encode('ascii')) == digest:
                found.append(parts[0])
    require(len(found) < 2, 'ambiguous device')
    return found[0] if found else None


def value(output, key):
    matches = re.findall(r'^'+re.escape(key)+r':[ \t]*([^\r\n]+)', output, re.M)
    require(len(matches) == 1, 'no unique fastboot value for '+key)
    return matches[0].strip()


class PairedPhone:
    def __init__(self, profile, fastboot):
        validate_profile(profile)
        self.profile = profile
        self.fastboot = fastboot.resolve(strict=True)
        self.sent = False
        self.panel_error = None

    def _command(self, *args, timeout=8):
        try:
            result = subprocess.run([self.fastboot, *args], text=True, timeout=timeout,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        except subprocess.TimeoutExpired:
            # The command line can contain a private serial number.
            raise TimeoutError('paired fastboot command timed out') from None
        require(result.returncode == 0 and 'FAILED' not in result.stdout, 'fastboot failed')
        return result.stdout

    def connected(self):
        return match_device(self._command('devices'), self.profile['serial_sha256'])

    def check(self):
        serial = self.connected()
        require(serial, 'paired 6T not found in fastboot')
        readings = {}
        for key in (*FIXED, *AB_KEYS, 'battery-voltage'):
            readings[key] = value(self._command('-s', serial, 'getvar', key), key)
        validate_phone(self.profile, readings)
        return serial, readings

    def check_layout(self, partitions):
        """Get a short, fixed list of capacities with two full pairing checks."""
        require(self.profile.get('storage_survey') is True, 'unpaired size check')
        require(all(label in partitions and layout.size_ok(partitions[label]['bytes'])
                    for label in layout.SIZES), 'missing RAM size check')
        serial, before = self.check()
        sizes = {}
        for label in layout.SIZES:
            key = 'partition-size:' + label
            sizes[label] = layout.fastboot_size(value(self._command('-s', serial, 'getvar', key), key))
            require(sizes[label] == partitions[label]['bytes'], 'different partition size ' + label)
        again, after = self.check()
        require(again == serial, 'different phone after size check')
        return sizes, before, after

    def boot_once(self, build, meta, accepted=None, *, panel_out=None, progress=None,
                  preflight=None, host_mode=None, wlfw=None, driver=None, expired_scan=None, scan=None,
                  station_stop=None, connection=None, live=False, companion=None, data_probe=False,
                  data_recovery=False):
        require((companion is not None) == ('companion' in meta), 'use the paired Mac companion launcher')
        require(live == ('live_session' in meta),
                '--live-once is retired with the 6.16.7 live diagnostic; use a verified 7.3.9 build')
        recovering = meta.get('pr13_data', {}).get('phase') == 'recover'
        require(data_recovery == recovering, 'F2FS recovery requires --recover-pr13-data-once')
        require(data_probe == ('pr13_data' in meta and not recovering), 'persistent tests require --data-probe-once')
        require(not self.sent, 'a boot was already attempted')
        require('maintenance' not in meta, 'maintenance images require commission.py and independent evidence')
        check_target(self.profile, meta, panel=panel_out is not None)
        if (host_mode is None and 'pr13_overlay' in meta and upstart.daily_desktop(meta)
                and not wcn739.rehearsal(meta['hardware'])):
            host_mode = 'wcn-daily'
        require(host_mode == hardware.launch_mode(meta),
                'need the matching build and launch option; --live-once, --driver-desk-once, '
                '--host-power-once, --host-wlfw-once, --wlan-driver-once, --passive-scan-once and '
                '--wifi-connection-once are retired with 6.16.7; use --ui-check-once or '
                '--rescue-copy-once on a verified 7.3.9 build')
        require_release(meta, 'boot launch')
        if host_mode == 'wcn-station':
            require(meta['hardware'].get('wcn_target_check') is True, 'a new station must verify the requested SSID')
        receipt = check_preflight(self.profile, meta, preflight)
        driver_receipt = check_wlfw(self.profile, meta, wlfw, preflight=preflight)
        scan_receipt = check_driver(self.profile, meta, driver, expired_scan=expired_scan, preflight=preflight)
        connection_receipt = check_connection_source(self.profile, meta, scan, preflight=preflight,
                                                     station_stop=station_stop, connection=connection)
        if 'pr13_layer' in meta:
            require(panel_out == build/'status' and host_mode in (None, 'ui-check', 'wcn-daily') and not companion,
                    'dedicated PR1.3 RAM session required')
            # Replays and daily images already consume their matching ticket below.
            if not host_mode:
                receipt = build/'pr13-requested'
                require(not receipt.exists(), 'this PR1.3 RAM session has already been requested')
        if meta.get('feedback_test'):
            receipt = build/'feedback-requested'
            require(not receipt.exists(), 'this manual haptics test has already been requested')
        if 'crash_review_utc' in meta:
            receipt = build/'review-requested'
            require(not receipt.exists(), 'this crash review has already been requested')
        if host_mode == 'rescue-copy':
            import rescue
            rescue.preflight(build, meta, self.profile, panel_out)
            receipt = build/'rescue-requested'
            require(not receipt.exists(), 'this rescue copy has already been requested')
        if host_mode in wcn739.LAUNCHES:
            require(panel_out == build/'status' and not live and not companion,
                    'dedicated WCN739 panel required')
        if host_mode in wcn739.POWER_LAUNCHES:
            if host_mode.removeprefix('wcn-') in wcn739.ONLINE:
                # One standalone boot. The exclusive image receipt below is
                # still consumed before the first transfer.
                require(receipt is None and preflight is None, 'unexpected online predecessor')
            elif wcn739.stage(meta['hardware']) in wcn739.DIRECT:
                evidence = scan_receipt if host_mode == 'wcn-station' else driver_receipt
                require(receipt is None and evidence is not None, 'missing direct WCN739 evidence')
            else:
                require(receipt is not None, 'missing one-use WCN739 preflight')
        if host_mode in ('ui-check', 'driver-desk', 'wcn-preflight'):
            receipt = build/(host_mode+'-requested')
            require(not receipt.exists(), 'this one-use image has already been requested')
        host_work.durable(build, build/'boot.img', panel_out, receipt, driver_receipt, scan_receipt, connection_receipt)
        host_work.check(clean=True)
        host_resources.check_space(build, 0.125, panel_out, 0.25)
        # Finder can open a second terminal while a run is in flight. Keep
        # an advisory lock on the pinned base, including the USB return wait.
        with (build/'boot.img').open('rb') as base:
            try:
                fcntl.flock(base, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError('an interactive boot is already in progress') from exc
            if panel_out is not None:
                panel_out.mkdir(mode=0o700, exist_ok=False)
            dedicated = build/(host_mode+'-requested') if host_mode in wcn739.POWER_LAUNCHES else None
            for ticket in (receipt, driver_receipt, scan_receipt, connection_receipt, dedicated):
                if ticket is None:
                    continue
                # One attempt even if the transfer or return check fails.
                with ticket.open('x') as record:
                    record.write(meta['sha256']+'\n')
            if host_mode == 'wcn-phone':
                import getpass
                target = receiver.Dial(getpass.getpass('One test mobile number (11 digits): '))
                return self._transfer(build, meta, accepted, panel_out, progress, host_mode, target=target)
            if host_mode == 'wcn-station':
                import wcn_station
                frame = wcn_station.prompt()
                try:
                    return self._transfer(build, meta, accepted, panel_out, progress, host_mode, station=frame)
                finally:
                    frame.close()
            if 'pr13_layer' in meta:
                import pr13_layer
                with (build/pr13_layer.NAME).open('rb') as stream:
                    layer = pr13_layer.Sender(stream, meta)
                    return self._transfer(build, meta, accepted, panel_out, progress, host_mode, layer=layer)
            return self._transfer(build, meta, accepted, panel_out, progress, host_mode, companion=companion)

    def _transfer(self, build, meta, accepted, panel_out, progress, host_mode, *, service=None, companion=None, station=None, target=None, layer=None):
        extra = meta.get('hardware')
        copying = host_mode == 'rescue-copy'
        require(('maintenance' in meta) == (service is not None), 'wrong maintenance transport')
        if service is not None:
            import commission
            maintenance = meta.get('maintenance')
            embedded = maintenance.get('plan') if isinstance(maintenance, dict) else None
            plan = getattr(service, 'plan', None)
            require(isinstance(embedded, dict) and isinstance(plan, dict) and plan == embedded,
                    'maintenance plan differs from image')
            require(plan.get('action') in commission.ACTIONS, 'unexpected maintenance operation')
        require_release(meta, 'maintenance transfer' if service is not None else 'boot transfer')
        host_work.durable(build, panel_out)
        wire = hardware.transfer_bytes(build, extra) if extra and not (copying or service) else None
        options = {}
        require((station is not None) == (host_mode == 'wcn-station'), 'unexpected station input')
        if target is not None:
            options['target'] = target
        if station is not None:
            options['station'] = station
        if companion is not None:
            options['companion'] = companion
        if 'live_session' in meta:
            import live_session
            require(host_mode in ('ui-check', 'driver-desk') and wire is not None, 'unpaired live session')
            options['live_key'] = live_session.session_key(build, meta)
        if 'hot_time' in meta:
            import hot_time
            require(host_mode == 'ui-check' and wire is not None, 'unpaired RAM clock trials')
            options['trials'] = hot_time.payload(build, meta)
        duration = 360 if service else 1800 if copying else extra['seconds'] if extra else 120
        duration += retail_ui.boot_allowance(meta)
        if layer is not None:
            import pr13_layer
            options['layer'] = layer
            duration += pr13_layer.SECONDS
        serial, before = self.check()
        print('Matched A/B state, mV', before['battery-voltage'], flush=True)
        with host_work.session(build) as tmp:
            path = tmp/'one-use.img'
            # check_target has bound the manifest digest to this phone.
            # prepare rechecks the actual base and the exact transfer copy.
            utc, fingerprint = clock_image.prepare(build, meta, path)
            if panel_out is not None:
                # Written before USB transfer, not evidence of a successful boot.
                with (panel_out/'request.json').open('x') as record:
                    json.dump(dict(run_id=meta['run_id'], host_utc=utc, sha256=meta['sha256'],
                                   boot_sha256=fingerprint, before=before), record, indent=2)
            print('UTC', utc, 'SHA-256', fingerprint, flush=True)
            self.sent = True
            response = self._command('-s', serial, 'boot', str(path), timeout=35)
            require(response.count('OKAY') >= 2, 'boot request not acknowledged')
        start = time.monotonic()
        if accepted:
            accepted()
        disconnected = False
        returning_until = start
        while time.monotonic() - start < duration + 65:
            time.sleep(.25 if time.monotonic() < returning_until else 2)
            current = self.connected()
            if current is None:
                disconnected = True
                if panel_out is not None:
                    # The device can return to fastboot even if macOS declines
                    # the accessory. Still check the phone and both slots.
                    try:
                        if service:
                            service.exchange(build, meta, panel_out, utc)
                        elif copying:
                            import rescue
                            rescue.listen(build, meta, panel_out, utc, self.profile['ab'])
                        else:
                            # Keep the same fastboot return deadline. Only the
                            # desktop loads the sensor DSP before starting the UI.
                            warmup = sensors.START_SECONDS if extra and extra.get('desktop') else 0
                            receiver.listen(meta, panel_out, timeout=duration + 38 + warmup,
                                            expected_utc=utc, progress=progress, wire=wire, host_mode=host_mode, **options)
                            # A complete capture has already seen USB disconnect.
                            # Poll briefly for fastboot with the same deadline
                            # and the same full return checks.
                            if host_mode == 'ui-check' and meta.get('kernel_release') == linux739.RELEASE:
                                returning_until = time.monotonic() + 8
                    except (OSError, ValueError, subprocess.SubprocessError) as error:
                        self.panel_error = error
                        detail = str(error) if isinstance(error, hardware.ModemCheckError) else 'Panel report interrupted'
                        if isinstance(error, receiver.CaptureError):
                            detail += ', '+str(error)
                        if copying or service:
                            cause = str(error) if isinstance(error, ValueError) else f'OS error {getattr(error, "errno", None)}'
                            detail = 'Paired transfer stopped, '+cause
                        message = detail+'. No retry. Waiting for paired return checks.'
                        if progress:
                            progress(message)
                        else:
                            print(message, flush=True)
                    panel_out = None
            elif disconnected:
                require(serial == current, 'unexpected device')
                if service:
                    again, after = service.check_return(self)
                else:
                    again, after = self.check()
                require(again == serial, 'different phone returned')
                return before, after, int(time.monotonic()-start)
        raise TimeoutError(f'no verified fastboot return within {duration + 65} seconds')


def check_preflight(profile, meta, folder):
    info = meta.get('hardware') or {}
    trial = hardware.driver_mode(info) or hardware.guarded_scan(info) or hardware.connection_mode(info)
    wcn = wcn739.stage(info) in wcn739.WITH_PREFLIGHT
    if not wcn and info.get('modem_check') not in hardware.POWER_CHECKS and not trial:
        require(folder is None, 'unexpected preflight evidence')
        return None
    import verify
    require(folder is not None, 'power test requires an unpowered preflight')
    pre = verify.check_build(folder)
    prior = json.loads((folder/'profile.json').read_bytes())
    check_target(prior, pre, panel=True)
    if wcn:
        issued = folder/'wcn-preflight-requested'
        require(wcn739.stage(pre['hardware']) == 'preflight' and issued.is_file() and
                not issued.is_symlink() and issued.read_text() == pre['sha256']+'\n' and
                pre['kernel_release'] == meta['kernel_release'] == linux739.RELEASE,
                'missing dedicated WCN739 preflight receipt')
    require((wcn or (pre.get('hardware') or {}).get('modem_check') == 'preflight') and
            pre['sha256'] == profile.get('preflight_sha256') and
            all(prior[k] == profile[k] for k in ('model', 'serial_sha256', 'panel_usb_id', 'ab')) and
            all(pre[k] == meta[k] for k in ('kernel_sha256', 'dtb_sha256')) and
            pre['run_id'] != meta['run_id'], 'different preflight, platform or phone')
    status = folder/'status'
    result = verify.check_panel(pre, status)
    verify.check_paired_return(pre, folder, status, expected_ab=profile['ab'])
    if hardware.host_check(meta) or trial or wcn:
        reports = result.get('radio_reports')
        require(type(reports) is int and reports >= 2, 'host power needs a journaled preflight')
    require(not result['kernel_errors'] and result['hardware'].get('modem_check') == 'preflight',
            'unverified offline modem status')
    hardware.require_active(result['hardware'])
    if wcn:
        if info['wcn739'] in wcn739.MODEM_ONLY:
            text = (status/'report.txt').read_text()
            require('\nWCN739 settings=1\n' in text and '\nCONTACT ' not in text and
                    '\nGLES swaps=10 ' in text and '\nOWNER Swipe pid=' in text and
                    re.search(r'^END status=0 updates=\d+ touch=0 swipes=0 cancelled=0 errors=0$', text, re.M),
                    'need an uninterrupted unattended preflight')
        request = json.loads((status/'request.json').read_bytes())
        require(result['hardware'].get('modem_powered') is False and
                0 <= time.time() - request['host_utc'] <= 3600, 'stale or powered WCN739 preflight')
    receipt = status/'power-requested'
    require(not receipt.exists(), 'this preflight has already been used')
    return receipt


def check_wlfw(profile, meta, folder, *, preflight=None):
    """Require an independent successful firmware-only session on this phone."""
    stage = wcn739.paired_stage(meta.get('hardware') or {})
    if stage == 'host-driver':
        require(folder is not None and preflight is None, 'need a verified 7.3.9 WLFW session')
        return check_radio_evidence(profile, meta, folder, source='wcn-services')
    if stage == 'driver':
        require(folder is not None and preflight is not None, 'need 7.3.9 services and fresh preflight')
        return check_radio_evidence(profile, meta, folder, source='wcn-services', preflight=preflight)
    if not hardware.driver_mode(meta.get('hardware') or {}):
        require(folder is None, 'unexpected WLAN firmware evidence')
        return None
    require(folder is not None, 'driver test requires a journaled host-wlfw session')
    return check_radio_evidence(profile, meta, folder, source='host-wlfw')


def check_driver(profile, meta, folder, *, expired_scan=None, preflight=None):
    """A scan needs the completed driver-only trial, never an old scan or a firmware-only boot."""
    if wcn739.paired_stage(meta.get('hardware') or {}) == 'station':
        require(folder is not None and expired_scan is None and preflight is None, 'need a verified 7.3.9 listener')
        return check_radio_evidence(profile, meta, folder, source='wcn-host-driver')
    require((expired_scan is not None) == ('expired_scan_sha256' in profile),
            'expired scan needs its own paired evidence')
    if not hardware.guarded_scan(meta.get('hardware') or {}):
        require(folder is None and expired_scan is None, 'unexpected WLAN driver evidence')
        return None
    require(folder is not None, 'passive scan requires a journaled driver check')
    return check_radio_evidence(profile, meta, folder, source='wlan-driver', expired_scan=expired_scan,
                                preflight=preflight)


def check_connection_source(profile, meta, folder, *, preflight=None, station_stop=None, connection=None):
    require((connection is not None) == ('connection_sha256' in profile),
            'previous connection needs its own paired evidence')
    require((station_stop is not None) == ('station_stop_sha256' in profile),
            'station stop needs its own paired evidence')
    if not hardware.guarded_connection(meta.get('hardware') or {}):
        require(folder is None and station_stop is None and connection is None, 'unexpected connection evidence')
        return None
    if connection is not None:
        require(folder is None and station_stop is None and preflight is not None and 'scan_sha256' not in profile,
                'use one completed connection and a fresh preflight')
        return check_radio_evidence(profile, meta, connection, source='wifi-connection', preflight=preflight)
    require(folder is not None and preflight is not None,
            'connection needs a completed guarded scan and new preflight')
    return check_radio_evidence(profile, meta, folder, source='passive-scan', preflight=preflight,
                                station_stop=station_stop)


def check_radio_evidence(profile, meta, folder, *, source, expired_scan=None, preflight=None, station_stop=None):
    import verify
    previous = verify.check_build(folder)
    prior = json.loads((folder/'profile.json').read_bytes())
    check_target(prior, previous, panel=True)
    pin, ticket = {
        'wcn-services': ('wcn_services_sha256', 'wcn-driver-requested'),
        'wcn-host-driver': ('wcn_driver_sha256', 'wcn-station-requested'),
        'host-wlfw': ('wlfw_sha256', 'driver-requested'),
        'wlan-driver': ('driver_sha256', 'scan-requested'),
        'passive-scan': ('scan_sha256', 'connection-requested'),
        'wifi-connection': ('connection_sha256', 'next-connection-requested'),
    }[source]
    direct = wcn739.paired_stage(meta.get('hardware') or {}) in wcn739.DIRECT
    if direct:
        # The earlier firmware result is evidence, not a power token. Issue
        # a separate exclusive receipt for each exact, independently paired
        # RAM image. Never consume or reset a volume-key trial's receipts.
        expected = 'wcn-host-driver' if meta['hardware']['wcn739'] == 'station' else 'wcn-services'
        require(source == expected and not any((preflight, station_stop, expired_scan)),
                'unexpected direct WCN739 predecessor')
        ticket = hardware.launch_mode(meta)+'-'+meta['sha256']+'-requested'
    require(hardware.launch_mode(previous) == source and previous['sha256'] == profile[pin]
            and (direct or prior['preflight_sha256'] != profile['preflight_sha256'])
            and all(prior[k] == profile[k] for k in ('model', 'serial_sha256', 'panel_usb_id', 'ab'))
            and all(previous[k] == meta[k] for k in ('kernel_sha256', 'dtb_sha256'))
            and (source != 'wlan-driver' or prior['hardware_sha256'] == profile['hardware_sha256'])
            and previous['run_id'] != meta['run_id'], 'different radio check, platform, payload or phone')
    status = folder/'status'
    result = verify.check_panel(previous, status)
    returned = verify.check_paired_return(previous, folder, status, expected_ab=profile['ab'])
    hw = result['hardware']
    require(not result['kernel_errors'] and result.get('radio_reports', 0) >= 2,
            'incomplete WLAN evidence')
    if source == 'wifi-connection':
        check_matching_station(previous, meta)
        require(hw.get('wifi_connection_only') is True and hw.get('associated') is True and
                hw.get('ipv4_lease') is True and hw.get('connection_observed_ms', 0) >= 60000,
                'incomplete previous connection')
    elif source == 'passive-scan':
        require(hw.get('wifi_scan_only') is True and hw.get('scan_recheck') is True and
                hw.get('scan_bss', 0) > 0 and hw.get('scan_observed_ms', 0) >= 60000 and
                hw.get('driver_observed_ms', 0) >= 30000 and
                hw.get('associated') is False and hw.get('ipv4_lease') is False,
                'incomplete passive scan observation')
    if source == 'wcn-host-driver':
        issued = folder/'wcn-host-driver-requested'
        require(issued.is_file() and not issued.is_symlink() and issued.read_text() == previous['sha256']+'\n' and
                hw.get('modem_check') == 'host-driver' and hw.get('wlancond_owner') is True and
                hw.get('wifi_driver_only') is True and hw.get('wlan_down') is True and
                hw.get('driver_observed_ms', 0) >= 60000, 'incomplete 7.3.9 original WLAN listener')
    if source == 'wcn-services':
        issued = folder/'wcn-services-requested'
        require(issued.is_file() and not issued.is_symlink() and
                issued.read_text() == previous['sha256']+'\n' and
                hw.get('modem_check') == 'services' and hw.get('modem_powered') is True and
                hw.get('modem_observed_ms', 0) >= 120000, 'incomplete 7.3.9 WLAN firmware observation')
    if direct:
        request = json.loads((status/'request.json').read_bytes())
        require(request['host_utc'] + returned['elapsed'] < time.time(), 'unfinished prior radio session')
    elif source in ('passive-scan', 'wifi-connection', 'wcn-services'):
        request = json.loads((status/'request.json').read_bytes())
        fresh = json.loads((preflight/'status/request.json').read_bytes())
        require(fresh['sha256'] == profile['preflight_sha256'] and
                request['host_utc'] + returned['elapsed'] < fresh['host_utc'],
                'need a new preflight after the previous radio stage')
    elif source == 'wlan-driver':
        require(hw.get('wifi_driver_only') is True and hw.get('wlan_down') is True and
                hw.get('driver_observed_ms', 0) >= 60000, 'incomplete WLAN driver observation')
    else:
        require(hw.get('modem_check') == 'host-wlfw' and hw.get('modem_observed_ms', 0) >= 240000,
                'incomplete WLAN firmware observation')
    hardware.require_active(hw, connected=source == 'wifi-connection')
    receipt = status/ticket
    if expired_scan is not None:
        # The first receipt is immutable. Allow a single separately requested
        # session only after a fully observed, late first touch without arming.
        require(source == 'wlan-driver' and preflight is not None and not receipt.is_symlink() and
                receipt.read_bytes() == (profile['expired_scan_sha256']+'\n').encode(),
                'different original driver receipt')
        check_expired_scan(profile, meta, expired_scan, preflight)
        receipt = status/'scan-after-expiry-requested'
    if station_stop is not None:
        # The original scan receipt remains spent. A distinct revised
        # image can use a new ticket only for the archived listener stop.
        require(source == 'passive-scan' and not receipt.is_symlink() and
                receipt.read_bytes() == (profile['station_stop_sha256']+'\n').encode(),
                'different original connection receipt')
        check_station_history(profile, meta, station_stop, preflight,
                              request['host_utc'] + returned['elapsed'])
        receipt = status/'connection-after-station-stop-requested'
    require(not receipt.exists(), 'this radio test has already been used')
    return receipt


def check_matching_station(previous, meta):
    """Only the same guarded client, firmware and configuration can qualify again.

    The verified init binary and D-Bus identity embed the per-image run ID.
    The paired tool independently pins the entire new boot image.
    """
    variable = {'init', 'var/lib/dbus/machine-id'}

    def fixed(build):
        common = {k: v for k, v in build.items() if k not in ('bytes', 'run_id', 'sha256', 'entries')}
        entries = build['entries'].copy()
        for name in variable:
            entries[name] = {k: v for k, v in entries[name].items() if k != 'sha256'}
        return common, entries

    required = variable | {'bin/hardware', 'bin/xbridge', 'usr/bin/fajita-settings', 'etc/wpa.conf',
                           'etc/hardware.list'}
    require(hardware.guarded_connection(previous['hardware']) and previous['sha256'] != meta['sha256']
            and previous['run_id'] != meta['run_id'] and 'retail_sha256' in meta
            and all(required.issubset(m['entries']) for m in (previous, meta))
            and fixed(previous) == fixed(meta), 'different guarded station build')


def check_station_history(profile, meta, folder, preflight, scan_end):
    import verify
    prior = json.loads((folder/'profile.json').read_bytes())
    validate_profile(prior)
    previous = verify.check_build(folder)
    info = previous.get('hardware') or {}
    require(hardware.guarded_connection(meta['hardware']) and hardware.connection_mode(info) and
            not hardware.guarded_connection(info) and 'station_stop_sha256' not in prior and
            'connection_sha256' not in prior and
            all(prior.get(k) is True for k in ('manual_wifi', 'wifi_calibration_readonly', 'wifi_connection_only'))
            and previous['sha256'] == prior['image_sha256'] == profile['station_stop_sha256']
            and previous['mode'] == 'panel' and previous['ams641rw'] is True
            and previous['run_id'] != meta['run_id'] and previous['usb_id'] == profile['panel_usb_id']
            and info['sha256'] == profile['hardware_sha256']
            and all(prior[k] == profile[k] for k in ('model', 'serial_sha256', 'panel_usb_id', 'ab',
                                                     'scan_sha256', 'hardware_sha256'))
            and all(previous[k] == meta[k] for k in ('kernel_sha256', 'dtb_sha256'))
            and prior['preflight_sha256'] != profile['preflight_sha256'],
            'different or repeated station stop')
    stopped = verify.check_station_stop(previous, folder, expected_ab=profile['ab'])
    original = json.loads((folder/'status/request.json').read_bytes())
    fresh = json.loads((preflight/'status/request.json').read_bytes())
    require(scan_end < original['host_utc'] < stopped < fresh['host_utc'] and
            fresh['sha256'] == profile['preflight_sha256'], 'need a new preflight after the station stop')


def check_expired_scan(profile, meta, folder, preflight):
    import verify
    previous = verify.check_build(folder)
    prior = json.loads((folder/'profile.json').read_bytes())
    check_target(prior, previous, panel=True)
    require(hardware.guarded_scan(previous.get('hardware') or {}) and 'expired_scan_sha256' not in prior and
            previous['sha256'] == profile['expired_scan_sha256'] and previous['run_id'] != meta['run_id'] and
            prior['preflight_sha256'] != profile['preflight_sha256'] and
            all(prior[k] == profile[k] for k in ('driver_sha256', 'hardware_sha256', 'model',
                                                'serial_sha256', 'panel_usb_id', 'ab')) and
            all(previous[k] == meta[k] for k in ('kernel_sha256', 'dtb_sha256')),
            'different or repeated expired scan')
    status = folder/'status'
    verify.check_expired_scan(previous, status)
    returned = verify.check_paired_return(previous, folder, status, expected_ab=profile['ab'])
    request = json.loads((status/'request.json').read_bytes())
    fresh = json.loads((preflight/'status/request.json').read_bytes())
    require(fresh['sha256'] == profile['preflight_sha256'] and
            request['host_utc'] + returned['elapsed'] < fresh['host_utc'],
            'need a new preflight after the expired scan')


def check_target(profile, meta, *, panel=False):
    validate_profile(profile)
    require(('pr13_data' in profile) == ('pr13_data' in meta), 'unpaired data probe')
    if 'pr13_data' in meta:
        import rescue
        import pr13_data
        require(panel and profile['ab'] == rescue.RESIDENT and profile['pr13_data'] == meta['pr13_data']
                and meta['pr13_data']['phase'] in pr13_data.PHASES, 'different data probe')
    require(('upstart' in profile) == ('upstart' in meta) and
            ('upstart' not in meta or (panel and (
                profile['upstart'] is True and meta['upstart'] is True or
                profile['upstart'] == meta['upstart'] in upstart.GENERATIONS))),
            'unpaired Upstart experiment')
    require(('pr13_sha256' in profile) == ('pr13_layer' in meta) and
            ('pr13_overlay' not in meta or 'pr13_layer' in meta), 'unpaired PR1.3 layer')
    if 'pr13_layer' in meta:
        import pr13_layer
        require(panel and pr13_layer.check_mode(meta)['sha256'] == profile['pr13_sha256'],
                'wrong paired PR1.3 layer')
    desktop = retail_ui.mode(meta)
    # A direct --ui-check-once must not start an archived core image either.
    if desktop and retail_ui.core_replay(meta):
        upstart.check_mode(meta)
    require(('companion' in profile) == ('companion' in meta) and
            ('companion' not in meta or (desktop and panel and meta['mode'] == 'panel' and
             re.fullmatch('[0-9a-f]{64}', meta['companion']) and profile['companion'] == meta['companion'])),
            'unpaired companion desktop')
    stage = wcn739.paired_stage(meta.get('hardware') or {})
    for key in ('wcn_settings', 'wcn_settings_check'):
        require((key in profile) == bool(stage and meta['hardware'].get(key)) and
                (key not in profile or profile[key] is True), 'unpaired WLAN settings mode')
    require(('wcn_interactive' in profile) == bool((meta.get('hardware') or {}).get('wcn_interactive')) and
            ('wcn_interactive' not in profile or profile['wcn_interactive'] is True), 'unpaired interactive WLAN')
    require(('wcn_web' in profile) == bool((meta.get('hardware') or {}).get('wcn_web')) and
            ('wcn_web' not in profile or profile['wcn_web'] is True), 'unpaired web access')
    require(('wcn739' in profile) == bool(stage) and (not stage or
            (panel and profile['wcn739'] == stage and hardware.launch_mode(meta) == 'wcn-'+stage)),
            'unpaired WCN739 stage')
    require(('wcn_services_sha256' in profile) == (stage in ('driver', 'host-driver')) and
            ('wcn_driver_sha256' in profile) == (stage == 'station'), 'wrong 7.3.9 services or listener pin')
    if stage in wcn739.POWERED:
        pins = ['preflight_sha256'] if stage in wcn739.WITH_PREFLIGHT else []
        if stage in wcn739.DRIVERS:
            pins.append('wcn_driver_sha256' if stage == 'station' else 'wcn_services_sha256')
        require(all(isinstance(profile.get(k), str) and re.fullmatch('[0-9a-f]{64}', profile[k]) for k in pins)
                and len({meta['sha256'], *(profile[k] for k in pins)}) == len(pins)+1,
                'invalid or repeated 7.3.9 predecessor pin')
    ui_check = meta.get('mode') == 'ui-check'
    require(('feedback_test' in profile) == ('feedback_test' in meta) and
            ('feedback_test' not in meta or (panel and desktop and profile['feedback_test'] is True)),
            'unpaired manual haptics test')
    require(('ui_check' in profile) == ui_check and (not ui_check or profile['ui_check'] is True),
            'unpaired UI check')
    require(meta.get('mode') != 'standalone' and 'embedded' not in (meta.get('hardware') or {}),
            'standalone images are for offline examination only')
    require(meta['sha256'] == profile['image_sha256'], 'unpaired image')
    ams = meta.get('ams641rw', False)
    require(type(ams) is bool and meta.get('display_cycle') is (not ams) and
            (not ams or (panel and meta.get('panel_state') is True and
                         meta.get('display_recommit') is (not desktop) and meta.get('display_recovery') is True)),
            'image lacks the OnePlus 6T display wake sequence')
    extra = meta.get('hardware')
    require(('maintenance' in meta) == ('maintenance' in profile) and
            ('maintenance' not in meta or (panel and meta['mode'] == 'panel' and
             profile['maintenance'] == meta['maintenance']['key'] and not (extra or {}).get('wifi') and
             'rescue_copy' not in meta)), 'unpaired maintenance tool')
    require(('rescue_copy' in meta) == ('rescue_copy' in profile) and
            ('rescue_copy' not in meta or (panel and meta.get('mode') == 'panel' and
             meta['rescue_copy'] == profile['rescue_copy'] and (extra or {}).get('boot_audit') is True and
             re.fullmatch('[a-f0-9]{64}', meta['rescue_copy']))), 'unpaired rescue copy')
    audit = (extra or {}).get('boot_audit', False)
    require(type(audit) is bool and audit is profile.get('boot_audit', False)
            and (not audit or (extra.get('storage_survey') is True and not extra.get('wifi')
                               and not extra.get('modem_check') and 'rom' not in extra)),
            'unpaired boot audit')
    data_check = (extra or {}).get('userdata_check', False)
    require(type(data_check) is bool and data_check is profile.get('userdata_check', False)
            and (not data_check or audit and desktop and 'rescue_copy' not in meta), 'unpaired userdata check')
    review = meta.get('crash_review_utc')
    require(('crash_review_utc' in meta) == ('crash_review_utc' in profile) and
            ('crash_review_utc' not in meta or
             (panel and ams and extra is None and type(review) is int and
              1325376000 <= review <= 2147480000 and profile['crash_review_utc'] == review and
              not any(profile.get(k) for k in ('hardware_sha256', 'manual_wifi', 'wifi_calibration_readonly')))),
            'unpaired or mixed crash review')
    check = hardware.modem_mode(extra or {})
    driver = hardware.driver_mode(extra or {})
    scan = hardware.guarded_scan(extra or {})
    connection = hardware.guarded_connection(extra or {})
    if 'station_stop_sha256' in profile:
        digest = profile['station_stop_sha256']
        require(connection and 'scan_sha256' in profile and isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest) and
                digest not in (profile.get('preflight_sha256'), profile.get('scan_sha256'), meta['sha256']),
                'invalid station stop pin')
    if 'expired_scan_sha256' in profile:
        digest = profile['expired_scan_sha256']
        require(scan and isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest) and
                digest not in (profile.get('preflight_sha256'), profile.get('driver_sha256'), meta['sha256']),
                'invalid expired scan pin')
    require((not hardware.radio_hold(meta) or driver or scan or connection) and
            ('wifi_scan_only' in profile) == ('scan_recheck' in profile) == ('driver_sha256' in profile) == scan and
            'modem_evidence_sha256' not in profile, hardware.RADIO_HOLD)
    require(('wifi_driver_only' in profile) == ('wlfw_sha256' in profile) == driver, 'unpaired driver check')
    source_pins = {'scan_sha256', 'connection_sha256'}.intersection(profile)
    require(('wifi_connection_only' in profile) == connection and len(source_pins) == int(connection),
            'unpaired connection check')
    if scan or driver or connection:
        mode, marker, pin = (('wifi-connection', 'wifi_connection_only', next(iter(source_pins))) if connection else
                             ('passive-scan', 'wifi_scan_only', 'driver_sha256') if scan else
                             ('wlan-driver', 'wifi_driver_only', 'wlfw_sha256'))
        require(panel and ams and 'modem_check' not in profile and
                profile[marker] is True and
                (not scan or profile['scan_recheck'] is True) and
                hardware.launch_mode(meta) == mode and
                all(isinstance(profile.get(k), str) and re.fullmatch('[0-9a-f]{64}', profile[k])
                    for k in ('preflight_sha256', pin)) and
                len({profile['preflight_sha256'], profile[pin], meta['sha256']}) == 3,
                'unpaired WLAN diagnostic')
    require(check == profile.get('modem_check') and
            (stage in wcn739.WITH_PREFLIGHT or check in hardware.POWER_CHECKS or driver or scan or connection) == ('preflight_sha256' in profile) and
            (not check or (panel and ams and meta['kernel_sha256'] == hardware.CRASHDUMP_KERNEL)),
            'unpaired modem check')
    usb_network = (extra or {}).get('usb_network', False)
    require(type(usb_network) is bool and profile.get('usb_network', False) is usb_network and
            (not usb_network or (panel and not extra['wifi'] and 'rom' not in extra and
                                  not extra.get('storage_survey') and not extra.get('acoustic_check'))),
            'unpaired USB network policy')
    if extra is not None:
        require(panel and ams and re.fullmatch('[0-9a-f]{64}', extra.get('sha256', '')) and
                extra['sha256'] == profile.get('hardware_sha256') and
                type(extra['seconds']) is int and 120 <= extra['seconds'] <= 1800 and
                type(extra['wifi']) is bool and
                (extra['wifi'] or check in hardware.POWER_CHECKS or stage in wcn739.POWERED) is profile.get('wifi_calibration_readonly'),
                'unpaired hardware pack or calibration policy')
        require(extra.get('manual_wifi', False) is extra['wifi'] and
                profile.get('manual_wifi', False) is extra['wifi'], 'unpaired manual Wi-Fi policy')
        if 'rom' in extra:
            desc = extra['rom']
            require(desc['source'] == 'usb' and re.fullmatch('[0-9a-f]{64}', desc['sha256']) and
                    profile.get('rom_sha256') == desc['sha256'] and
                    not extra.get('acoustic_check') and not extra.get('storage_survey'), 'unpaired ROM rehearsal')
        else:
            require('rom_sha256' not in profile, 'expected a ROM rehearsal')
        mic = extra.get('acoustic_check', False)
        require(type(mic) is bool and not (mic and extra['wifi']) and
                mic is profile.get('acoustic_check', False), 'unpaired microphone policy')
        survey = extra.get('storage_survey', False)
        require(type(survey) is bool and survey is profile.get('storage_survey', False) and
                not (survey and (mic or extra['wifi'] or extra['seconds'] != 120)), 'unpaired storage survey')
    else:
        require(not profile.get('storage_survey'), 'storage check requires its own paired image')
    if panel:
        require(meta['mode'] in ('panel', 'ui-check') and meta.get('usb_id') == profile.get('panel_usb_id')
                and re.fullmatch('HT6[0-9A-F]{10}', meta.get('usb_id') or '')
                and meta.get('run_id') != meta['usb_id'], 'unpaired panel monitor')
    else:
        require(meta['mode'] == 'interactive' and meta['usb_id'] is None,
                'expected an interactive image without a USB interface')
    require(not any(meta.get(k) for k in ('app_cycle','shell_views','kernel_power','wait_on_usb')) and
            meta['system_ui'] and meta.get('heartbeat') and meta['compression'] in ('gzip','xz'),
            'expected manual interaction and a clock')


def replay_arguments(meta, build, capture, rootfs, expected, *, compare=False):
    """One explicit 7.3.9 RAM replay. Never infer acceptance from a probe."""
    info = meta.get('hardware') or {}
    require(meta.get('kernel_release') == linux739.RELEASE and meta['mode'] == 'ui-check'
            and info.get('desktop') and info.get('mcompositor') and info.get('wifi') is False
            and not {'resident', 'rom', 'modem_check', 'usb_network'}.intersection(info)
            and not {'power_check', 'live_session', 'hot_time', 'module_trials', 'performance'}.intersection(meta),
            'expected an ordinary 7.3.9 offline RAM replay')
    require(compare == ('gles_reference' in meta) and (not compare or expected == 'appgl'),
            'worker comparisons require a separate --compare-gles AppGL run')
    require(expected in retail_ui.REPLAY_739 and retail_ui.replay_case(meta) == expected,
            'different 7.3.9 replay or diagnostic')
    if expected == 'media':
        require(('pr13_layer' in meta) != (meta.get('pr13_media') is True), 'expected one media source')
    if expected == 'local_actions':
        require(retail_ui.action_inputs(meta), 'expected packaged local actions')
    if 'pr13_overlay' in meta or 'pr13_layer' in meta:
        import pr13_layer
        require('pr13_layer' in meta and (expected == 'media' or expected in retail_ui.OVERLAY_REPLAYS),
                'unexpected layer replay')
        pr13_layer.check_mode(meta)
    if retail_ui.core_replay(meta):
        upstart.check_mode(meta)
    probe = meta.get('probe')
    argv = [str(build), '--capture', str(capture), '--rootfs', str(rootfs),
            '--check-shader', '--require-hardware']
    if probe:
        argv += ['--probe', probe]
    if compare:
        argv += ['--compare-gles']
    if expected == 'motion':
        review = build/'motion-review'
        require(not review.exists() and not review.is_symlink(), 'need a fresh motion review directory')
        argv += ['--motion-out', str(review)]
    return argv


def replay_summary(case, result, *, layer=False):
    """Summarise the offline verifier's completed checks without private IDs."""
    ui = result['retail_ui']
    timing = result['hardware']['presentation']
    scanout = timing['scanout']
    returned = result['paired_return']
    probe = retail_ui.REPLAY_739[case].get('probe')
    require(returned['slots_unchanged'] and ui.get('diagnostic') == probe,
            'missing paired return or mismatched diagnostic')
    require(not layer or case == 'media' or case in retail_ui.OVERLAY_REPLAYS, 'unexpected layer replay')
    configured = case in (retail_ui.OVERLAY_REPLAYS if layer else retail_ui.CONFIGURED_REPLAYS)
    kind = 'diagnostic only' if probe and not configured else 'replay'
    if probe == 'appgl' and 'trial_ms' in ui.get('appgl', {}):
        kind = 'development comparison only (current/reference/current ms ' + str(ui['appgl']['trial_ms']) + ')'
    members = probe_groups.GROUPS.get(probe)
    require(ui.get('members') == (list(members) if members else None),
            'missing or mismatched diagnostic members')
    if members:
        kind += ' (' + ', '.join(members) + ')'
    if configured:
        chain = ui.get('upstart', {})
        require(chain.get('overlay', False) is layer and
                chain.get('setup', {}).get('branch') == 'configured' and
                chain.get('setup', {}).get('completed') is True and
                chain.get('boot', {}).get('init_done') is True and
                chain.get('replay_after') == 'INIT_DONE', 'missing configured Upstart replay evidence')
        kind += ', configured Upstart through INIT_DONE'
        if layer:
            kind += ' on OverlayFS'
    metrics = ''
    home = timing.get('motion', {}).get('home')
    queue = timing.get('queue', {}).get('home')
    if home and queue:
        metrics += (f"Home {home['submissions_per_second']:.2f} fps, "
                    f"P95 interval {home['p95_ms']} ms, P95 age {queue['p95_ms']} ms, ")
    if probe == 'raster' and 'raster' in ui:
        scroll = ui['raster']
        metrics += (f"Settings scroll {scroll['fps']:.2f} fps, "
                    f"P95 interval {scroll['p95_ms']} ms, ")
        if case == 'retina':
            metrics += f"{scroll['doubled']}/{scroll['frames']} at 2x, "
    return (f"Verified 7.3.9 {case} {kind}, {ui['compositor']['renderer']}, "
            f"{ui['frames']} images, {scanout['readbacks']} readbacks, {scanout['flips']} flips, "
            f"{metrics}A/B unchanged, {returned['elapsed']} s on device")


def main(argv=None):
    import verify
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('--profile', required=True, type=Path, help='local, independently pinned JSON')
    parser.add_argument('--data-probe-once', action='store_true',
                        help='permit this one paired, isolated F2FS test boot')
    parser.add_argument('--recover-pr13-data-once', action='store_true',
                        help='authorize one native F2FS mount recovery on the pinned data volume')
    parser.add_argument('--fastboot', type=Path, help='trusted local platform-tools executable')
    parser.add_argument('--panel-status', type=Path,
                        help='new status directory for --boot, completed survey for --check-layout')
    parser.add_argument('--replay-739', metavar='CASE', choices=retail_ui.REPLAY_739,
                        help='verify a single named 7.3.9 RAM replay before and after --boot --ui-check-once')
    parser.add_argument('--rootfs', type=Path, help='original PR1.3 ext4 for a replay or wireless session')
    parser.add_argument('--compare-gles', action='store_true', help='run a development-only AppGL worker comparison')
    # Retired radio and live launch options stay accepted for historical record
    # verification but are not advertised as current actions.
    parser.add_argument('--preflight', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--wlfw-evidence', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--driver-evidence', type=Path, help=argparse.SUPPRESS)
    station = parser.add_mutually_exclusive_group()
    station.add_argument('--scan-evidence', type=Path, help=argparse.SUPPRESS)
    station.add_argument('--connection-evidence', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--station-stop-evidence', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--expired-scan', type=Path, help=argparse.SUPPRESS)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--check-phone', action='store_true', help='read the paired phone state only')
    group.add_argument('--check-layout', action='store_true', help='read paired boot/system/vendor and userdata sizes')
    group.add_argument('--boot', action='store_true', help='request one temporary interactive boot')
    host = parser.add_mutually_exclusive_group()
    host.add_argument('--rescue-copy-once', action='store_const', const='rescue-copy', dest='host_mode',
                      help='make one private read-only boot_a and system_b backup on the paired host')
    parser.add_argument('--live-once', action='store_true', help=argparse.SUPPRESS)
    host.add_argument('--driver-desk-once', action='store_const', const='driver-desk', dest='host_mode',
                      help=argparse.SUPPRESS)
    parser.add_argument('--wcn-settings-check', action='store_true', help='allow the fixed WLAN settings replay')
    parser.add_argument('--wcn-web', action='store_true', help='allow the fixed station web checks for this boot')
    host.add_argument('--wcn-station-once', action='store_const', const='wcn-station',
                      dest='host_mode', help=argparse.SUPPRESS)
    host.add_argument('--wcn-host-driver-once', action='store_const', const='wcn-host-driver',
                      dest='host_mode', help=argparse.SUPPRESS)
    host.add_argument('--wcn-driver-once', action='store_const', const='wcn-driver',
                      dest='host_mode', help='one locally confirmed 7.3.9 WCN3990 binding check')
    host.add_argument('--wcn-modem-once', action='store_const', const='wcn-modem',
                      dest='host_mode', help='one authorized MSS/IPA only start without WLAN firmware or drivers')
    host.add_argument('--wcn-baseband-once', action='store_const', const='wcn-baseband',
                      dest='host_mode', help='one paired MSS/IPA start with read-only cellular status queries')
    host.add_argument('--wcn-activation-once', action='store_const', const='wcn-activation',
                      dest='host_mode', help='one MSS/IPA start with a single primary GW activation attempt')
    host.add_argument('--wcn-mobile-once', action='store_const', const='wcn-mobile',
                      dest='host_mode', help='one RAM boot with PR1.3 ICD2 and China Mobile data')
    host.add_argument('--wcn-data-once', action='store_const', const='wcn-data',
                      dest='host_mode', help='one direct RAM boot with CMNET IPv4 and fixed HTTPS checks')
    host.add_argument('--wcn-ims-once', action='store_const', const='wcn-ims',
                      dest='host_mode', help='serve one modem-requested IMS IPv6 bearer without dialing')
    host.add_argument('--wcn-incoming-once', action='store_const', const='wcn-incoming',
                      dest='host_mode', help='one incoming call using the original PR1.3 answer control')
    host.add_argument('--wcn-phone-once', action='store_const', const='wcn-phone',
                      dest='host_mode', help='one paired PR1.3 CallUi test to a privately entered mobile number')
    host.add_argument('--wcn-voice-once', action='store_const', const='wcn-voice',
                      dest='host_mode', help='one RAM test call to China Mobile 10086')
    host.add_argument('--wcn-online-once', action='store_const', const='wcn-online',
                      dest='host_mode', help='one direct RAM boot with primary USIM and RF online. '
                      'The hal-cellular, networks-cellular and networks-bluetooth profiles also request one '
                      'low power and online cycle to test recovery')
    host.add_argument('--wcn-services-once', action='store_const', const='wcn-services',
                      dest='host_mode', help='one locally confirmed 7.3.9 firmware observation')
    host.add_argument('--wcn-preflight-once', action='store_const', const='wcn-preflight',
                      dest='host_mode', help='one paired, unpowered 7.3.9 MSS/IPA observation')
    host.add_argument('--ui-check-once', action='store_const', const='ui-check', dest='host_mode',
                      help='one isolated offline UI replay with synthetic input and screenshots')
    host.add_argument('--host-power-once', action='store_const', const='host-power', dest='host_mode',
                      help=argparse.SUPPRESS)
    host.add_argument('--host-wlfw-once', action='store_const', const='host-wlfw', dest='host_mode',
                      help=argparse.SUPPRESS)
    host.add_argument('--wlan-driver-once', action='store_const', const='wlan-driver', dest='host_mode',
                      help=argparse.SUPPRESS)
    host.add_argument('--passive-scan-once', action='store_const', const='passive-scan', dest='host_mode',
                      help=argparse.SUPPRESS)
    host.add_argument('--wifi-connection-once', action='store_const', const='wifi-connection', dest='host_mode',
                      help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    os.umask(0o077)
    if args.compare_gles and args.replay_739 != 'appgl':
        parser.error('--compare-gles requires --replay-739 appgl')
    if args.data_probe_once and not args.boot:
        parser.error('--data-probe-once requires --boot')
    if args.recover_pr13_data_once and (not args.boot or args.data_probe_once):
        parser.error('--recover-pr13-data-once requires a separate --boot')
    if args.boot:
        host_work.durable(args.build, args.profile, args.panel_status, args.rootfs, args.preflight,
                          args.wlfw_evidence, args.driver_evidence, args.scan_evidence,
                          args.connection_evidence, args.station_stop_evidence, args.expired_scan)
    profile = json.loads(args.profile.read_bytes())
    if (args.boot and args.host_mode is None and profile.get('wcn_interactive') is True
            and profile.get('wcn739') == 'station'):
        args.host_mode = 'wcn-station'
    if (args.boot and args.host_mode is None and profile.get('wcn739') == 'daily'
            and 'pr13_sha256' in profile):
        args.host_mode = 'wcn-daily'
    wcn = args.host_mode in wcn739.LAUNCHES
    if wcn and not (args.boot and args.fastboot and args.panel_status == args.build/'status' and
                    args.rootfs and not args.live_once and not args.replay_739):
        parser.error('WCN739 needs --boot, --rootfs, --fastboot and --panel-status BUILD/status')
    if bool(args.rootfs) != bool(args.replay_739 or wcn) or (args.replay_739 and not (
            args.boot and args.host_mode == 'ui-check' and args.panel_status and args.fastboot
            and not args.live_once)):
        parser.error('--replay-739 needs --rootfs, --fastboot, --panel-status, --boot and --ui-check-once')
    if args.replay_739 or wcn:
        meta, _, original_files = verify.check_retail_build(args.build, args.rootfs, check_shader=True)
    else:
        meta = verify.check_build(args.build)
    if args.wcn_settings_check != bool(args.boot and (meta.get('hardware') or {}).get('wcn_settings_check')):
        parser.error('settings captures require matching --wcn-settings-check')
    if args.wcn_web != bool(args.boot and (meta.get('hardware') or {}).get('wcn_web')):
        parser.error('public station boots require matching --wcn-web')
    if args.live_once and not (args.boot and args.host_mode in ('ui-check', 'driver-desk')):
        parser.error('--live-once is retired with the 6.16.7 live diagnostic; use a verified 7.3.9 build')
    if args.host_mode and not args.boot:
        parser.error('host test authorization requires --boot')
    if not args.boot or args.replay_739 or wcn:
        check_target(profile, meta, panel=args.panel_status is not None)
    # boot_once checks all prior evidence before opening any receipt.
    if not args.boot or args.replay_739:
        check_preflight(profile, meta, args.preflight)
        check_wlfw(profile, meta, args.wlfw_evidence, preflight=args.preflight)
        check_driver(profile, meta, args.driver_evidence, expired_scan=args.expired_scan, preflight=args.preflight)
        check_connection_source(profile, meta, args.scan_evidence, preflight=args.preflight,
                                station_stop=args.station_stop_evidence, connection=args.connection_evidence)
    if args.replay_739:
        verification = replay_arguments(meta, args.build, args.panel_status, args.rootfs, args.replay_739,
                                        compare=args.compare_gles)
        print('Verified original PR1.3 files', original_files, flush=True)
    print('Verified', meta['run_id'], meta['sha256'], flush=True)
    if args.check_phone or args.check_layout or args.boot:
        if not args.fastboot:
            parser.error('--fastboot is required for phone access')
        phone = PairedPhone(profile, args.fastboot)
        if args.check_layout:
            from verify import check_panel, check_paired_return
            require(profile.get('storage_survey') is True and args.panel_status,
                    'need the completed paired storage survey')
            evidence = check_panel(meta, args.panel_status)['hardware']['partitions']
            check_paired_return(meta, args.build, args.panel_status, expected_ab=profile['ab'])
            sizes, before, after = phone.check_layout(evidence)
            print('Matched A/B state before and after capacity check, mV',
                  before['battery-voltage'], after['battery-voltage'])
            print(json.dumps(sizes, sort_keys=True))
        elif args.check_phone:
            _, state = phone.check()
            print('Matched A/B state, mV',state['battery-voltage'])
        else:
            if args.replay_739 or wcn:
                # Preflight before consuming the one-use receipt. The normal
                # transfer still repeats the full check just before boot.
                _, state = phone.check()
                print('Preflight matched A/B state, mV', state['battery-voltage'], flush=True)
            before, after, elapsed = phone.boot_once(args.build, meta,
                lambda: print('Boot acknowledged, waiting for fastboot to return.', flush=True),
                panel_out=args.panel_status, preflight=args.preflight, host_mode=args.host_mode, live=args.live_once,
                data_probe=args.data_probe_once, data_recovery=args.recover_pr13_data_once,
                wlfw=args.wlfw_evidence, driver=args.driver_evidence,
                expired_scan=args.expired_scan,
                scan=args.scan_evidence, station_stop=args.station_stop_evidence, connection=args.connection_evidence)
            print('Verified A/B return', elapsed, 'seconds, mV',
                  before['battery-voltage'], after['battery-voltage'])
            if args.panel_status:
                with (args.panel_status/'return.json').open('x') as f:
                    json.dump(dict(before=before, after=after, elapsed=elapsed, image=meta['sha256']),
                              f, indent=2)
            if isinstance(phone.panel_error, hardware.ModemCheckError):
                raise phone.panel_error
            if phone.panel_error:
                if meta.get('rescue_copy') and isinstance(phone.panel_error, ValueError):
                    raise ValueError('rescue interrupted: '+str(phone.panel_error)) from phone.panel_error
                raise ValueError('no verified panel report') from phone.panel_error
            if wcn:
                result = verify.check_panel(meta, args.panel_status)
                verify.check_paired_return(meta, args.build, args.panel_status, expected_ab=profile['ab'])
                stage = wcn739.stage(meta['hardware'])
                require(not result['kernel_errors'] and result['hardware']['modem_check'] == stage
                        and result['hardware']['modem_powered'] is (stage in wcn739.POWERED)
                        and result['radio_reports'] >= 2, 'unverified WCN739 status')
                hardware.require_active(result['hardware'], connected=stage == 'station')
                print('Verified WCN739', stage, 'ms', result['hardware']['modem_observed_ms'])
                if stage == 'daily':
                    print('Daily startup from USB receiver start (ms)',
                          *(f'{key}={ms}' for key, ms in result['daily_startup_ms'].items()))
            if args.replay_739:
                # Reopen the image and capture using exactly the offline CLI's
                # hardware, rendering, original-file and paired-return gates.
                print(replay_summary(args.replay_739, verify.main(verification), layer='pr13_layer' in meta))


if __name__ == '__main__':
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise SystemExit('Stopped without retry. '+str(error))
