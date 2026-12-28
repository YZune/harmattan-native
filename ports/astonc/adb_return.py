# SPDX-License-Identifier: GPL-2.0-only
"""Bounded, foreground return to one previously authorized stock Ace 3 on macOS."""
import re
import time

import survey

# ADB may appear before the framework is ready. Never wait for a user unlock.
BOOT = ('getprop sys.boot_completed; getprop sys.user.0.ce_available; '
        'am get-started-user-state 0 2>/dev/null | grep -E "^RUNNING_(UN)?LOCKED$" || true')


def transport(serial, location, devices, listing):
    """Correlate ioreg with adb. Do not take over other transports or accept a new port."""
    if (not isinstance(serial, str) or not re.fullmatch('[A-Za-z0-9_-]{4,64}', serial)
            or type(location) is not int or location <= 0):
        raise ValueError('missing original Android connection')
    here = [d for d in devices if d.get('locationID') == location]
    matched = [d for d in devices if d.get('USB Serial Number', '').lower() == serial.lower()]
    if len(here) > 1 or (matched and (len(matched) != 1 or matched != here)):
        raise ValueError('Android USB path changed')
    lines = [row.split() for row in listing.splitlines() if row.strip()]
    if not lines or lines[0] != ['List', 'of', 'devices', 'attached'] or len(lines) > 2:
        raise ValueError('unexpected ADB inventory')
    if len(lines) == 2 and (len(lines[1]) < 2 or lines[1][0] != serial):
        raise ValueError('different Android device')
    if not here:
        return 'usb_absent', None
    if not matched:
        if here[0].get('USB Serial Number'):
            raise ValueError('different USB device on original path')
        return 'usb_enumerating', None
    if len(lines) == 1:
        return 'waiting_for_adb', None
    _, state, *fields = lines[1]
    ids = [s[13:] for s in fields if s.startswith('transport_id:')]
    if len(ids) > 1 or (ids and not re.fullmatch(r'[1-9][0-9]{0,18}', ids[0])):
        raise ValueError('invalid ADB transport')
    if state in ('unauthorized', 'authorizing', 'connecting'):
        return state, None
    if state == 'offline':
        return state, ids[0] if ids and any(k.startswith('usb:') for k in fields) else None
    if state != 'device':
        raise ValueError('unexpected ADB state')
    if not all(any(s.startswith(k+':') for s in fields) for k in ('product', 'model', 'device')):
        return 'identifying', None
    survey.check_listing(listing)
    return 'online', ids[0] if ids else None


def boot_state(output):
    fields = output.splitlines()
    if not fields or fields[0] != '1':
        return 'booting'
    if fields[2:] == ['RUNNING_LOCKED'] and fields[1] in ('', '0', 'false'):
        return 'booted_locked'
    if fields[2:] == ['RUNNING_UNLOCKED'] and fields[1] in ('1', 'true'):
        return 'booted_unlocked'
    return 'booted'


def wait(serial, location, *, devices, verify, observe, timeout=300):
    """Run only after the RAM accessory disconnects. No reboot, settings or global ADB reset."""
    start = time.monotonic()
    last = offline_since = None
    reset = False

    def snapshot():
        listing = survey.adb('devices', '-l')
        return transport(serial, location, list(devices()), listing)

    def update(phase):
        nonlocal last
        if last != phase:
            observe(phase, round(time.monotonic()-start, 2))
            last = phase

    while time.monotonic()-start < timeout:
        state, target = snapshot()
        if state != 'offline' or target is None:
            offline_since = None
        if state == 'online':
            selector = ('-t', target) if target else ('-d',)
            try:
                state = boot_state(survey.adb(*selector, 'shell', '-T', BOOT))
            except ValueError:
                # A transient USB function may disappear early during boot.
                if snapshot() == ('online', target):
                    raise
                state = 'reconfiguring'
            if state.startswith('booted'):
                update(state)
                time.sleep(1)
                if snapshot() != ('online', target):
                    continue
                result = verify()
                if snapshot() != ('online', target):
                    raise ValueError('Android changed during verification')
                update('verified')
                return result
        update(state)
        if not reset and state == 'offline' and target is not None:
            now = time.monotonic()
            if not offline_since or offline_since[0] != target:
                offline_since = target, now
            if now-offline_since[1] >= 8 and snapshot() == ('offline', target):
                reset = True
                update('reconnect_usb')
                survey.adb('-t', target, 'reconnect')
        time.sleep(1)
    raise ValueError('timed out waiting for the original stock Ace 3')
