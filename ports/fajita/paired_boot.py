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
import tempfile
import time

import clock_image
import hardware
import layout
import receiver
from image import file_sha, require, sha


AB_KEYS = ('current-slot',) + tuple(
    key + ':' + slot for slot in ('a', 'b')
    for key in ('slot-unbootable', 'slot-successful', 'slot-retry-count'))
FIXED = {'product': 'sdm845', 'unlocked': 'yes', 'battery-soc-ok': 'yes'}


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

    def boot_once(self, build, meta, accepted=None, *, panel_out=None, progress=None):
        require(not self.sent, 'a boot was already attempted')
        check_target(self.profile, meta, panel=panel_out is not None)
        require(not hardware.radio_hold(meta), hardware.RADIO_HOLD)
        # Finder can open a second terminal while a run is in flight. Keep
        # an advisory lock on the pinned base, including the USB return wait.
        with (build/'boot.img').open('rb') as base:
            try:
                fcntl.flock(base, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError('an interactive boot is already in progress') from exc
            if panel_out is not None:
                panel_out.mkdir(mode=0o700, exist_ok=False)
            return self._transfer(build, meta, accepted, panel_out, progress)

    def _transfer(self, build, meta, accepted, panel_out, progress):
        extra = meta.get('hardware')
        wire = hardware.transfer_bytes(build, extra) if extra else None
        duration = extra['seconds'] if extra else 120
        serial, before = self.check()
        with tempfile.TemporaryDirectory(dir=build) as tmp:
            path = Path(tmp)/'one-use.img'
            utc, fingerprint = clock_image.prepare(build, meta, path)
            original = (build/'boot.img').read_bytes()
            require(sha(original) == self.profile['image_sha256'] and
                    path.read_bytes() == clock_image.stamp(original, utc) and
                    file_sha(path) == fingerprint, 'temporary copy mismatch')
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
        while time.monotonic() - start < duration + 65:
            time.sleep(2)
            current = self.connected()
            if current is None:
                disconnected = True
                if panel_out is not None:
                    # The device can return to fastboot even if macOS declines
                    # the accessory. Still check the phone and both slots.
                    try:
                        receiver.listen(meta, panel_out, timeout=duration + 38,
                                        expected_utc=utc, progress=progress, wire=wire)
                    except (OSError, ValueError, subprocess.SubprocessError) as error:
                        self.panel_error = error
                        message = 'Panel report interrupted. No retry. Waiting for paired return checks.'
                        if progress:
                            progress(message)
                        else:
                            print(message, flush=True)
                    panel_out = None
            elif disconnected:
                require(serial == current, 'unexpected device')
                again, after = self.check()
                require(again == serial, 'different phone returned')
                return before, after, int(time.monotonic()-start)
        raise TimeoutError(f'no verified fastboot return within {duration + 65} seconds')


def check_target(profile, meta, *, panel=False):
    validate_profile(profile)
    require(meta.get('mode') != 'standalone' and 'embedded' not in (meta.get('hardware') or {}),
            'standalone images are for offline examination only')
    require(meta['sha256'] == profile['image_sha256'], 'unpaired image')
    ams = meta.get('ams641rw', False)
    require(type(ams) is bool and meta.get('display_cycle') is (not ams) and
            (not ams or (panel and meta.get('panel_state') is True and
                         meta.get('display_recommit') is True and meta.get('display_recovery') is True)),
            'image lacks the OnePlus 6T display wake sequence')
    extra = meta.get('hardware')
    usb_network = (extra or {}).get('usb_network', False)
    require(type(usb_network) is bool and profile.get('usb_network', False) is usb_network and
            (not usb_network or (panel and not extra['wifi'] and 'rom' not in extra and
                                  not extra.get('storage_survey') and not extra.get('acoustic_check'))),
            'unpaired USB network policy')
    if extra is not None:
        require(panel and ams and re.fullmatch('[0-9a-f]{64}', extra.get('sha256', '')) and
                extra['sha256'] == profile.get('hardware_sha256') and
                type(extra['seconds']) is int and 120 <= extra['seconds'] <= 1800 and
                type(extra['wifi']) is bool and extra['wifi'] is profile.get('wifi_calibration_readonly'),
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
        require(meta['mode'] == 'panel' and meta.get('usb_id') == profile.get('panel_usb_id')
                and re.fullmatch('HT6[0-9A-F]{10}', meta.get('usb_id') or '')
                and meta.get('run_id') != meta['usb_id'], 'unpaired panel monitor')
    else:
        require(meta['mode'] == 'interactive' and meta['usb_id'] is None,
                'expected an interactive image without a USB interface')
    require(not any(meta.get(k) for k in ('app_cycle','shell_views','kernel_power','wait_on_usb')) and
            meta['system_ui'] and meta.get('heartbeat') and meta['compression'] in ('gzip','xz'),
            'expected manual interaction and a clock')


def main():
    from verify import check_build
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('--profile', required=True, type=Path, help='local, independently pinned JSON')
    parser.add_argument('--fastboot', type=Path, help='trusted local platform-tools executable')
    parser.add_argument('--panel-status', type=Path,
                        help='new status directory for --boot, completed survey for --check-layout')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--check-phone', action='store_true', help='read the paired phone state only')
    group.add_argument('--check-layout', action='store_true', help='read paired boot/system/vendor and userdata sizes')
    group.add_argument('--boot', action='store_true', help='request one temporary interactive boot')
    args = parser.parse_args()
    os.umask(0o077)
    profile = json.loads(args.profile.read_bytes())
    meta = check_build(args.build)
    check_target(profile, meta, panel=args.panel_status is not None)
    require(not hardware.radio_hold(meta), hardware.RADIO_HOLD)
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
            before, after, elapsed = phone.boot_once(args.build, meta,
                lambda: print('Boot acknowledged, waiting for fastboot to return.', flush=True),
                panel_out=args.panel_status)
            print('Verified A/B return', elapsed, 'seconds, mV',
                  before['battery-voltage'], after['battery-voltage'])
            if args.panel_status:
                with (args.panel_status/'return.json').open('x') as f:
                    json.dump(dict(before=before, after=after, elapsed=elapsed, image=meta['sha256']),
                              f, indent=2)
            if phone.panel_error:
                raise ValueError('no verified panel report') from phone.panel_error


if __name__ == '__main__':
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise SystemExit('Stopped without retry. '+str(error))
