#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Collect and verify one authorized Ace 3 Linux RAM session from stock Android."""
import argparse
import fcntl
import importlib.util
import json
import os
import re
import secrets
import select
import shutil
import signal
import subprocess
import sys
import termios
import threading
import time
import tty
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum, IntEnum
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'ports/astonc'), str(ROOT)]

import desktop_report
import edge_report
import ram
import ram_report
import survey
import usb_identity
from tools.host import fdt, host_work
from tools.host.checks import file_sha, require, sha


def load_verifier():
    # Importing ram also imports the Ace 3 checker, which puts ports/fajita
    # ahead on sys.path. There is a second verify.py there, so select ours.
    path = ROOT/'ports/astonc/verify.py'
    spec = importlib.util.spec_from_file_location('astonc_verify', path)
    if spec is None or spec.loader is None:
        raise ValueError('missing Ace 3 verifier')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


verify = load_verifier()

FASTBOOT_IDS = ('18d1', 'd00d')
GADGET_IDS = ('1d6b', '0104')
FASTBOOT_PRODUCT = 'kalama'
FASTBOOT_SLOT_COUNT = '2'
SERIAL_TIMEOUT = 140
ANDROID_TIMEOUT = 180
BOOTLOADER_TIMEOUT = 40
GADGET_TIMEOUT = 35
BOOT_IMAGE_TIMEOUT = 120
# init.rs observes for 75 s after PID 1 starts; observed Fastboot returns
# from the boot request took 96.5-101 s. Time this from the boot
# acknowledgement so a slow image transfer cannot shorten recovery.
RAM_RETURN_TIMEOUT = 110
RETURN_REBOOT_TIMEOUT = 20
# The final read-only stock survey starts after Android readiness is confirmed.
# It uses its own bounded budget instead of extending the Android return window.
FINAL_SURVEY_TIMEOUT = 12
SERIAL_BASE_LIMIT = 64 * 1024**2
SERIAL_EXTRA = 16 * 1024**2
BOOTLOADER_FIELDS = (
    'product', 'is-userspace', 'unlocked', 'snapshot-update-status', 'battery-soc-ok',
    'battery-voltage', 'slot-count', 'current-slot', 'max-download-size',
    'slot-successful:a', 'slot-successful:b', 'slot-unbootable:a', 'slot-unbootable:b',
    'slot-retry-count:a', 'slot-retry-count:b',
    *[f'partition-size:{name}_{slot}'
      for name in ('boot', 'init_boot', 'vendor_boot', 'dtbo', 'recovery', 'vbmeta')
      for slot in ('a', 'b')],
)
SLOT_FIELDS = tuple(name for name in BOOTLOADER_FIELDS
                    if name == 'current-slot' or name.startswith('slot-'))
SLOT_STATE_FIELDS = tuple(name for name in SLOT_FIELDS if name != 'slot-count')


class AndroidState(Enum):
    READY = 'ready'
    BOOTING = 'booting'
    RECONNECTING = 'reconnecting'
    IDENTIFYING = 'identifying'
    OFFLINE = 'offline'
    CONFLICT = 'conflict'
    UNKNOWN = 'unknown'


class FastbootState(Enum):
    READY = 'ready'
    ABSENT = 'absent'
    PENDING = 'pending'
    EXPIRED = 'expired'
    WRONG = 'wrong'
    USERSPACE = 'userspace'
    UNKNOWN = 'unknown'


class Stage(IntEnum):
    PREFLIGHT = 0
    REQUEST_BOOTLOADER = 1
    CONFIRM_BOOTLOADER = 2
    CONFIRM_STOCK = 3
    REQUEST_RAM = 4
    CAPTURE = 5
    RETURN_FASTBOOT = 6
    RETURN_ANDROID = 7
    ANDROID_CONFIRM = 8
    FINISH = 9


@dataclass(frozen=True)
class AndroidObservation:
    state: AndroidState
    serial: str | None = None
    path: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class FastbootObservation:
    state: FastbootState
    usb: 'UsbDevice | None' = None
    detail: str | None = None


@dataclass(frozen=True)
class UsbDevice:
    name: str
    vendor: str
    product_id: str
    product: str | None
    serial: str | None


@dataclass
class RebootState:
    attempted: bool = False
    rebooted: bool = False
    failed: bool = False


class TerminationRequest(SystemExit):
    def __init__(self, number):
        self.signum = number
        super().__init__(128 + number)


class IdentityConflict(ValueError):
    """A confirmed device or accessory identity mismatch."""


class FastbootConflict(ValueError):
    """A confirmed Fastboot mode or boot state contradiction."""
    def __init__(self, reason, message, *, state=None, detail=None):
        self.reason = reason
        self.state = state
        self.detail = detail
        super().__init__(message)


def fastboot_mode_conflict(value):
    """Classify one is-userspace value; only explicit no is classic Fastboot."""
    if value == 'no':
        return None
    if value == 'yes':
        detail = 'fastbootd is not classic Fastboot'
        return FastbootConflict('wrong_mode', detail,
                                state=FastbootState.USERSPACE, detail=detail)
    return FastbootConflict('wrong_mode', 'classic Fastboot required',
                            state=FastbootState.UNKNOWN,
                            detail='classic Fastboot required')


@contextmanager
def termination_signals():
    previous = {}
    if threading.current_thread() is threading.main_thread():
        def handler(number, frame):
            raise TerminationRequest(number)
        for number in (signal.SIGHUP, signal.SIGTERM):
            previous[number] = signal.signal(number, handler)
    try:
        yield
    finally:
        for number, old in previous.items():
            signal.signal(number, old)


def usb_text(path):
    try:
        return (path/'idVendor').read_text().strip().lower()
    except OSError:
        return None


def usb_product(path):
    try:
        return (path/'idProduct').read_text().strip().lower()
    except OSError:
        return None


def read_optional(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


def usb_devices(root=Path('/sys/bus/usb/devices')):
    result = []
    try:
        entries = sorted(Path(root).iterdir())
    except OSError:
        return result
    for path in entries:
        vendor, product = usb_text(path), usb_product(path)
        if vendor is None or product is None:
            continue
        result.append(UsbDevice(path.name, vendor, product,
                                read_optional(path/'product'), read_optional(path/'serial')))
    return result


def find_usb(ids, root=Path('/sys/bus/usb/devices')):
    matches = [device for device in usb_devices(root)
               if (device.vendor, device.product_id) == tuple(ids)]
    if len(matches) > 1:
        raise IdentityConflict('multiple USB devices match')
    return matches[0] if matches else None


def ram_accessory_conflict(device, manifest, usb_path=None, expected_product=None):
    """Return a conflict message for each known RAM accessory field."""
    if usb_path is not None and device.name != usb_path:
        return 'USB path changed for RAM accessory'
    product = usb_identity.PRODUCT if expected_product is None else expected_product
    if device.product and device.product != product:
        return 'unexpected RAM accessory'
    if device.serial:
        try:
            digest = sha(device.serial.encode('ascii'))
        except UnicodeEncodeError:
            return 'different RAM accessory'
        if digest != manifest['usb_sha256']:
            return 'different RAM accessory'
    return None


def ram_accessory_complete(device):
    return bool(device.product and device.serial)


def gadget_tty(gadget, sys_root=Path('/sys'), dev_root=Path('/dev')):
    matches = []
    for entry in sorted((Path(sys_root)/'class/tty').glob('ttyACM*')):
        for parent in (entry.resolve(), *entry.resolve().parents):
            vendor, product = usb_text(parent), usb_product(parent)
            if vendor is None or product is None:
                continue
            if parent.name == gadget.name and (vendor, product) == GADGET_IDS:
                matches.append(Path(dev_root)/entry.name)
            break
    if len(matches) > 1:
        raise IdentityConflict('ambiguous RAM serial port')
    return matches[0] if matches else None


def android_connection(listing, *, serial=None, usb_path=None):
    """Classify one ADB listing without waiting or sending commands."""
    lines = [line for line in listing.splitlines() if line.strip()]
    if not lines or lines[0] != 'List of devices attached':
        return AndroidObservation(AndroidState.UNKNOWN, detail='unexpected ADB listing')
    rows = [line.split() for line in lines[1:]]
    if not rows:
        return AndroidObservation(AndroidState.OFFLINE)
    if len(rows) != 1 or len(rows[0]) < 2:
        return AndroidObservation(AndroidState.CONFLICT, detail='expected one Android device')
    fields = rows[0]
    current, state = fields[0], fields[1]
    if not re.fullmatch(r'[0-9A-Za-z]+', current):
        return AndroidObservation(AndroidState.CONFLICT, detail='missing Android device identity')
    if serial is not None:
        if current != serial:
            return AndroidObservation(AndroidState.CONFLICT, detail='different Android device')
    usb = [field[4:] for field in fields if field.startswith('usb:')]
    if len(usb) > 1:
        return AndroidObservation(AndroidState.CONFLICT, detail='ambiguous Android USB path')
    if usb:
        path = usb[0]
        if not re.fullmatch(r'[0-9]+-[0-9]+(?:\.[0-9]+)*', path):
            return AndroidObservation(AndroidState.CONFLICT, detail='missing Android USB path')
        if usb_path is not None and path != usb_path:
            return AndroidObservation(AndroidState.CONFLICT, detail='Android USB path changed')
    else:
        path = None
    missing = path is None
    for key, value in (('product', 'PJE110'), ('model', 'PJE110'), ('device', 'OP5CF9L1')):
        matches = [field for field in fields[2:] if field.startswith(key+':')]
        if len(matches) > 1:
            return AndroidObservation(AndroidState.CONFLICT,
                                      detail='expected a stock PJE110 Android USB connection')
        if matches:
            if matches[0] != key+':'+value:
                return AndroidObservation(AndroidState.CONFLICT,
                                          detail='expected a stock PJE110 Android USB connection')
        else:
            missing = True
    if state in ('offline', 'unauthorized', 'authorizing', 'connecting'):
        return AndroidObservation(AndroidState.RECONNECTING, serial=current, path=path)
    if state != 'device':
        return AndroidObservation(AndroidState.CONFLICT, detail='unexpected Android state')
    if missing:
        return AndroidObservation(AndroidState.IDENTIFYING, serial=current, path=path,
                                  detail='missing Android identity fields')
    try:
        survey.check_listing(listing)
    except ValueError as exc:
        return AndroidObservation(AndroidState.CONFLICT, detail=str(exc))
    return AndroidObservation(AndroidState.READY, serial=current, path=path)


def android_ready(listing, *, serial=None, usb_path=None, allow_identifying=False):
    observation = android_connection(listing, serial=serial, usb_path=usb_path)
    if observation.state is AndroidState.READY:
        return observation.serial, observation.path
    if observation.state is AndroidState.IDENTIFYING:
        require(allow_identifying, observation.detail or 'missing Android identity fields')
        return None
    if observation.state in (AndroidState.OFFLINE, AndroidState.RECONNECTING):
        return None
    raise ValueError(observation.detail or 'unexpected Android listing')


def observe_android(serial=None, usb_path=None, deadline=None, late_ready=False):
    """Return an explicit Android state without deciding how to proceed."""
    def failed(detail, observation=None):
        serial_value = observation.serial if observation is not None else None
        path_value = observation.path if observation is not None else None
        if past_deadline(deadline, time.monotonic()):
            detail = 'Android deadline expired'
        return AndroidObservation(AndroidState.UNKNOWN, serial=serial_value,
                                  path=path_value, detail=detail)

    timeout = remaining_timeout(deadline, 12)
    if timeout is None:
        return AndroidObservation(AndroidState.UNKNOWN, detail='Android deadline expired')
    try:
        listing = survey.adb('devices', '-l', timeout=timeout)
    except (OSError, ValueError):
        return failed('ADB device listing failed')
    observation = android_connection(listing, serial=serial, usb_path=usb_path)
    if observation.state is AndroidState.CONFLICT:
        return observation
    if past_deadline(deadline, time.monotonic()):
        return AndroidObservation(AndroidState.UNKNOWN, serial=observation.serial,
                                  path=observation.path, detail='Android deadline expired')
    if observation.state is not AndroidState.READY:
        return observation
    timeout = remaining_timeout(deadline, 12)
    if timeout is None:
        return AndroidObservation(AndroidState.UNKNOWN, serial=observation.serial,
                                  path=observation.path, detail='Android deadline expired')
    try:
        if serial is None:
            boot = survey.adb('-d', 'shell', '-T',
                              'getprop sys.boot_completed', timeout=timeout).strip()
        else:
            boot = survey.adb('-s', serial, 'shell', '-T',
                              'getprop sys.boot_completed', timeout=timeout).strip()
    except (OSError, ValueError):
        return failed('Android readiness query failed', observation)
    if past_deadline(deadline, time.monotonic()):
        if late_ready and boot == '1' and observation.state is AndroidState.READY:
            return observation
        return AndroidObservation(AndroidState.UNKNOWN, serial=observation.serial,
                                  path=observation.path, detail='Android deadline expired')
    if boot == '1':
        return observation
    return AndroidObservation(AndroidState.BOOTING, serial=observation.serial,
                              path=observation.path)


def android_ready_path(listing):
    device = android_ready(listing)
    return device[1] if device is not None else None


def power_summary(text):
    values = {}
    for line in text.splitlines():
        match = re.fullmatch(r'\s*(status|health|level|scale|temperature):\s*([0-9]+)\s*', line)
        if match:
            require(match[1] not in values, 'duplicate battery field')
            values[match[1]] = int(match[2])
    require(all(key in values for key in ('status', 'health', 'level', 'temperature')),
            'missing battery field')
    return {key: values[key] for key in ('status', 'health', 'level', 'temperature')}


def classic_fastboot_serial(text):
    rows = [line for line in text.splitlines() if line.strip()]
    if not rows:
        return None
    require(not any('no permissions' in row for row in rows), 'Fastboot USB access denied')
    require(len(rows) == 1, 'expected one classic Fastboot device')
    fields = rows[0].split()
    require(len(fields) == 2, 'unexpected Fastboot device listing')
    require(fields[1] == 'fastboot', 'classic Fastboot required')
    require(re.fullmatch(r'[0-9A-Za-z]+', fields[0]), 'unexpected Fastboot device identity')
    return fields[0]


def classic_fastboot_ready(text):
    return classic_fastboot_serial(text) is not None


def clean_environment():
    env = os.environ.copy()
    for key in ('ANDROID_SERIAL', 'ADB_TRACE', 'ADB_SERVER_SOCKET',
                'ANDROID_ADB_SERVER_ADDRESS', 'ANDROID_ADB_SERVER_PORT'):
        env.pop(key, None)
    return env


def run_fastboot(args, timeout=30):
    try:
        return subprocess.run(['fastboot', *args], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, env=clean_environment(), timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        raise ValueError('Fastboot command could not run') from None


def fastboot_getvar(text, name):
    matches = re.findall(rf'^\s*(?:\(bootloader\)\s*)?{re.escape(name)}:\s*(.*?)\s*$',
                         text, re.M)
    require(len(matches) == 1 and matches[0], 'missing Fastboot field '+name)
    return matches[0]


def fastboot_devices(timeout=10):
    result = run_fastboot(['devices'], timeout=timeout)
    require(result.returncode == 0, 'Fastboot device listing failed')
    return classic_fastboot_serial((result.stdout or '')+(result.stderr or ''))


def remaining_timeout(deadline, default, now=None):
    if deadline is None:
        return default
    remaining = deadline - (time.monotonic() if now is None else now)
    if remaining <= 0:
        return None
    return min(default, remaining)


def past_deadline(deadline, now):
    return deadline is not None and now >= deadline


def wait_classic_fastboot(serial, usb_path, deadline, session=None):
    """Wait for the confirmed original device before an absolute deadline."""
    if session is None:
        session = Session()
        session.bind(serial, usb_path)
    return session.wait_fastboot(deadline)


def observe_fastboot(serial, usb_path, deadline=None):
    """Return an explicit classic Fastboot state for the target identity."""
    def failure(detail):
        if past_deadline(deadline, time.monotonic()):
            return FastbootObservation(FastbootState.EXPIRED,
                                       detail='Fastboot deadline expired')
        return FastbootObservation(FastbootState.UNKNOWN, detail=detail)

    timeout = remaining_timeout(deadline, 10)
    if timeout is None:
        return FastbootObservation(FastbootState.EXPIRED, detail='Fastboot deadline expired')
    try:
        found = fastboot_devices(timeout=timeout)
    except (OSError, ValueError) as exc:
        return failure(str(exc))
    if found is not None and found != serial:
        return FastbootObservation(FastbootState.WRONG, detail='different Fastboot device')
    if past_deadline(deadline, time.monotonic()):
        return FastbootObservation(FastbootState.EXPIRED, detail='Fastboot deadline expired')
    if found is None:
        return FastbootObservation(FastbootState.ABSENT)
    try:
        usb = find_usb(FASTBOOT_IDS)
    except (OSError, ValueError) as exc:
        return failure(str(exc))
    if usb is not None and usb.name != usb_path:
        return FastbootObservation(FastbootState.WRONG,
                                   detail='USB path changed before Fastboot')
    if past_deadline(deadline, time.monotonic()):
        return FastbootObservation(FastbootState.EXPIRED, detail='Fastboot deadline expired')
    if usb is None:
        return FastbootObservation(FastbootState.PENDING,
                                   detail='Fastboot USB path is not available yet')
    timeout = remaining_timeout(deadline, 15)
    if timeout is None:
        return FastbootObservation(FastbootState.EXPIRED, detail='Fastboot deadline expired')
    try:
        userspace = bootloader_value(serial, 'is-userspace', timeout=timeout)
    except (OSError, ValueError) as exc:
        return failure(str(exc))
    conflict = fastboot_mode_conflict(userspace)
    if conflict is not None:
        return FastbootObservation(conflict.state, detail=conflict.detail)
    if past_deadline(deadline, time.monotonic()):
        return FastbootObservation(FastbootState.EXPIRED, detail='Fastboot deadline expired')
    return FastbootObservation(FastbootState.READY, usb=usb)


def require_tools():
    for name in ('adb', 'fastboot'):
        require(shutil.which(name) is not None, name + ' is not available on PATH')


def used_directory():
    return ROOT / usb_identity.DEFAULT / 'used'


def writable_directory(directory, message):
    directory = Path(directory)
    host_work.durable(directory)
    if not directory.exists() and not directory.is_symlink():
        try:
            directory.mkdir(mode=0o700, parents=True)
        except FileExistsError:
            pass
    info = host_work.private(directory, directory=True)
    require(info.st_mode & 0o300 == 0o300, message)
    probe = directory/('.check-'+secrets.token_hex(8))
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(probe, flags, 0o600)
    except OSError:
        raise ValueError(message) from None
    try:
        try:
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
    finally:
        try:
            probe.unlink()
        except FileNotFoundError:
            pass
    return directory


def check_used_directory(directory):
    return writable_directory(directory, 'registry directory is not writable')


@contextmanager
def session_lock():
    """Serialize sessions against the shared phone before any device change."""
    path = ROOT / usb_identity.DEFAULT / 'session.lock'
    writable_directory(path.parent, 'session lock directory is not writable')
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(path, flags, 0o600)
    except OSError:
        raise ValueError('session lock is not writable') from None
    try:
        os.fchmod(fd, 0o600)
        host_work.private(path, directory=False)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('another Ace 3 session is already running') from None
        except OSError:
            raise ValueError('session lock is not available') from None
        yield
    finally:
        os.close(fd)


def write_stderr(text):
    """Write without buffering; a closed terminal must not change exit status."""
    try:
        fileno = sys.stderr.fileno()
    except (AttributeError, OSError, ValueError):
        try:
            sys.stderr.write(text)
            sys.stderr.flush()
        except (AttributeError, OSError, ValueError):
            pass
        return
    try:
        os.write(fileno, text.encode())
    except OSError:
        pass


def used_marker(tag, directory=None):
    require(isinstance(tag, str) and re.fullmatch('[0-9a-f]{16}', tag), 'invalid image tag')
    directory = check_used_directory(
        used_directory() if directory is None else Path(directory))
    marker = directory/tag
    host_work.durable(marker)
    return marker


def reserve_image(tag, boot_sha, directory=None):
    """Atomically claim this image tag before the first boot request."""
    marker = used_marker(tag, directory)
    host_work.private(marker.parent, directory=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(marker, flags, 0o600)
    except FileExistsError:
        raise ValueError('this one-use image has already been requested') from None
    with os.fdopen(fd, 'wb') as out:
        os.fchmod(out.fileno(), 0o600)
        out.write((json.dumps(dict(tag=tag, sha256=boot_sha), sort_keys=True)+'\n').encode())
    return marker


def bootloader_value(serial, name, timeout=15):
    result = run_fastboot(['-s', serial, 'getvar', name], timeout=timeout)
    text = (result.stdout or '')+(result.stderr or '')
    require(result.returncode == 0 and 'FAILED' not in text,
            'Fastboot getvar failed: '+name)
    return fastboot_getvar(text, name)


def slot_state_matches(state, name, value):
    if name == 'current-slot':
        return state['current'] == value
    side = name[-1]
    if side not in ('a', 'b'):
        return False
    index = 0 if side == 'a' else 1
    if name.startswith('slot-successful:'):
        return state['successful'][index] == value
    if name.startswith('slot-unbootable:'):
        return state['unbootable'][index] == value
    if name.startswith('slot-retry-count:'):
        allowed = state['retry'][index]
        return value in ((allowed,) if isinstance(allowed, str) else allowed)
    return False


def bootloader_values(serial, deadline=None, *, session=None, stock_slot=None,
                      before=None):
    conflict = None
    slot_states = list(ram_report.SLOTS)

    def lock(candidate):
        nonlocal conflict
        if candidate is None:
            return
        if conflict is None:
            conflict = candidate
        elif conflict.reason == 'unconfirmed' and candidate.reason != 'unconfirmed':
            conflict = candidate
        else:
            return
        if session is not None:
            session.note_fastboot_conflict(candidate)

    def check_slot_field(name, value):
        nonlocal slot_states
        slot_states = [state for state in slot_states
                       if slot_state_matches(state, name, value)]
        if not slot_states:
            lock(FastbootConflict('slot_conflict', 'unexpected bootloader slot state'))

    def before_changed(name, value):
        if (not isinstance(before, dict) or name == 'battery-voltage'
                or name not in before or value == before[name]):
            return None
        reason = 'slot_conflict' if name in SLOT_FIELDS else 'unconfirmed'
        return FastbootConflict(reason, 'bootloader observations changed')

    def read(name):
        timeout = remaining_timeout(deadline, 15)
        if timeout is None:
            raise ValueError('Fastboot deadline expired')
        value = bootloader_value(serial, name, timeout=timeout)
        if past_deadline(deadline, time.monotonic()):
            raise ValueError('Fastboot deadline expired')
        return value

    values = {}
    confirmed = {}
    try:
        for name in BOOTLOADER_FIELDS:
            values[name] = read(name)
            value = values[name]
            if name == 'product':
                if value != FASTBOOT_PRODUCT:
                    lock(FastbootConflict('other_device',
                                          'unexpected bootloader field product'))
            elif name == 'is-userspace':
                lock(fastboot_mode_conflict(value))
            elif name == 'slot-count':
                if value != FASTBOOT_SLOT_COUNT:
                    lock(FastbootConflict('unconfirmed',
                                          'unexpected bootloader field slot-count'))
            elif name == 'current-slot':
                if (isinstance(stock_slot, str) and stock_slot in ('_a', '_b')
                        and value != stock_slot[1:]):
                    lock(FastbootConflict('slot_conflict',
                                          'Android and Fastboot slots differ'))
            if name in SLOT_STATE_FIELDS:
                check_slot_field(name, value)
            lock(before_changed(name, value))
        # Query slot state again after the other fields. Reading every value at
        # once would accept a slot change during the remaining partition queries.
        for name in SLOT_FIELDS:
            value = read(name)
            confirmed[name] = value
            if value != values[name]:
                lock(FastbootConflict('slot_conflict',
                                      'inconsistent A/B observations'))
            if name in SLOT_STATE_FIELDS:
                check_slot_field(name, value)
            lock(before_changed(name, value))
    except ValueError:
        if conflict is not None:
            raise conflict from None
        raise
    return dict(values=values, confirmed_ab=confirmed)


def validate_bootloader(loader, image_bytes, *, before=None, stock=None):
    """Classify complete Fastboot reads before accepting or recovering.

    Query failures happen before this function and stay ValueError so recovery
    may revalidate the original serial, USB path and classic mode. Confirmed
    userspace Fastboot, slot/retry contradictions and changed boot states are
    terminal and leave the handset in Fastboot for manual confirmation.
    """
    values = loader.get('values') if isinstance(loader, dict) else None
    if not isinstance(values, dict):
        raise ValueError('missing bootloader fields')
    if 'is-userspace' in values:
        conflict = fastboot_mode_conflict(values['is-userspace'])
        if conflict is not None:
            raise conflict
    if 'product' in values and values['product'] != FASTBOOT_PRODUCT:
        raise FastbootConflict('other_device', 'unexpected bootloader field product')
    slots = {key: value for key, value in values.items()
             if key == 'current-slot' or key.startswith('slot-')}
    if loader.get('confirmed_ab') != slots:
        raise FastbootConflict('slot_conflict', 'inconsistent A/B observations')
    if (isinstance(stock, dict) and stock.get('slot') in ('_a', '_b')
            and values.get('current-slot') != stock['slot'][1:]):
        raise FastbootConflict('slot_conflict', 'Android and Fastboot slots differ')
    if isinstance(before, dict) and before.keys() == values.keys():
        changed = {key for key in before if key != 'battery-voltage'
                   and values.get(key) != before[key]}
        if changed:
            message = 'bootloader observations changed'
            reason = 'slot_conflict' if changed & set(SLOT_FIELDS) else 'unconfirmed'
            raise FastbootConflict(reason, message)
    try:
        return ram_report.boot_observation(loader, image_bytes,
                                           before=before, stock=stock)
    except ValueError as exc:
        raise_bootloader_conflict(exc)


def raise_bootloader_conflict(error):
    """Map one offline bootloader validation error to a terminal reason."""
    message = str(error)
    if message == 'unexpected bootloader slot state':
        raise FastbootConflict('slot_conflict', message) from None
    prefix = 'unexpected bootloader field '
    if message.startswith(prefix):
        field = message[len(prefix):]
        if field == 'product':
            raise FastbootConflict('other_device', message) from None
        if field == 'is-userspace':
            raise FastbootConflict('wrong_mode', message,
                                   state=FastbootState.UNKNOWN,
                                   detail=message) from None
        raise FastbootConflict('unconfirmed', message) from None
    if message in ('inconsistent A/B observations', 'Android and Fastboot slots differ',
                   'bootloader observations changed'):
        raise FastbootConflict('slot_conflict', message) from None
    raise error


def acknowledgement(returncode, text):
    return dict(status=returncode,
                ok_count=text.count('OKAY'),
                fail=('FAILED' in text) or returncode != 0,
                sending=("Sending '" in text),
                booting=('Booting' in text))


def boot_image(serial, path):
    result = run_fastboot(['-s', serial, 'boot', str(path)], timeout=BOOT_IMAGE_TIMEOUT)
    return acknowledgement(result.returncode, (result.stdout or '')+(result.stderr or ''))


def wait_android_path(timeout=ANDROID_TIMEOUT, serial=None, usb_path=None,
                      deadline=None, session=None):
    if session is None:
        session = Session()
        session.bind(serial, usb_path)
    if deadline is None:
        deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        observation = session.observe_android(deadline)
        now = time.monotonic()
        if observation.state is AndroidState.CONFLICT:
            raise ValueError(observation.detail or 'different Android device')
        if past_deadline(deadline, now):
            break
        if observation.state is AndroidState.READY:
            if serial is not None and observation.serial != serial:
                raise ValueError('different Android device')
            if usb_path is not None and observation.path != usb_path:
                raise ValueError('USB path changed after returning to Android')
            return observation.path
        time.sleep(0.5)
    raise ValueError('stock Android did not return')


def read_android_survey(serial, deadline):
    """Run the final read-only stock survey inside its independent budget."""
    timeout = remaining_timeout(deadline, FINAL_SURVEY_TIMEOUT)
    if timeout is None:
        raise ValueError('Android survey deadline expired')
    response = survey.adb('-s', serial, 'shell', '-T', survey.query(), timeout=timeout)
    if past_deadline(deadline, time.monotonic()):
        raise ValueError('Android survey deadline expired')
    result = survey.summary(response)
    if past_deadline(deadline, time.monotonic()):
        raise ValueError('Android survey deadline expired')
    return result


def write_private(path, data):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, 'wb') as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(data)


def write_json(path, value):
    write_private(path, (json.dumps(value, indent=2, sort_keys=True)+'\n').encode('utf-8'))


def write_observation(path, name, result):
    write_json(path/(name+'.json'), {'result': result})


def record_bootloader(obs, name, loader, image_bytes, session, *, before=None, stock=None):
    """Classify and lock a conflict before attempting to persist its evidence."""
    try:
        result = validate_bootloader(loader, image_bytes, before=before, stock=stock)
    except FastbootConflict as conflict:
        session.note_fastboot_conflict(conflict)
        try:
            write_observation(obs, name, loader)
        except (OSError, ValueError):
            pass
        raise
    except BaseException:
        try:
            write_observation(obs, name, loader)
        except (OSError, ValueError):
            pass
        raise
    write_observation(obs, name, loader)
    return result


def create_observations(path):
    path = path.resolve()
    host_work.durable(path)
    require(not path.exists() and not path.is_symlink(), 'choose a fresh observation directory')
    path.mkdir(mode=0o700, parents=True)
    os.chmod(path, 0o700)
    host_work.private(path, directory=True)
    return path


def load_image(image, rootfs=None):
    image = Path(image).resolve()
    require(image.is_dir() and not image.is_symlink(), 'missing image directory')
    host_work.durable(image)
    if rootfs is not None:
        rootfs = Path(rootfs).resolve()
        require(rootfs.is_file() and not rootfs.is_symlink(), 'missing original filesystem')
        host_work.durable(rootfs)
    manifest = ram.verify(image, rootfs)
    tree = fdt.parse((image/'astonc.dtb').read_bytes())
    require(isinstance(manifest.get('tag'), str)
            and re.fullmatch('[0-9a-f]{16}', manifest['tag']), 'invalid image tag')
    require(isinstance(manifest.get('usb_sha256'), str)
            and re.fullmatch('[0-9a-f]{64}', manifest['usb_sha256']), 'missing RAM accessory identity')
    return manifest, tree


def serial_limit(manifest):
    if 'desktop' in manifest and 'edge_replay' in manifest:
        limit = edge_report.LIMIT if manifest.get('renderer') == 'FD740' else edge_report.CPU_LIMIT
        return limit*(256+((edge_report.MAX_PACKED+edge_report.BLOCK-1)//edge_report.BLOCK)*4096) \
            + SERIAL_EXTRA
    return SERIAL_BASE_LIMIT


class LineUploader:
    """Watch serial lines and send one exact desktop supplement request."""
    def __init__(self, request, wire, send):
        self.request = request
        self.wire = wire
        self.send = send
        self.buffer = bytearray()
        self.sent = False

    def feed(self, data):
        self.buffer.extend(data)
        while b'\n' in self.buffer:
            line, _, rest = self.buffer.partition(b'\n')
            self.buffer = bytearray(rest)
            line = line.rstrip(b'\r')
            if line.startswith(b'ASTONC-PACK '):
                require(self.request is not None and line == self.request,
                        'unexpected desktop transfer request')
                if not self.sent:
                    self.send(self.wire)
                    self.sent = True
        require(len(self.buffer) <= 8192, 'oversized serial line')


def write_all(fd, data, deadline):
    offset = 0
    while offset < len(data):
        if time.monotonic() >= deadline:
            return False
        try:
            written = os.write(fd, data[offset:offset+65536])
        except (BlockingIOError, InterruptedError):
            written = 0
        if written:
            offset += written
        else:
            select.select([], [fd], [], 0.25)
    return True


def wait_gadget(manifest, usb_path=None):
    deadline = time.monotonic()+GADGET_TIMEOUT
    while time.monotonic() < deadline:
        gadget = find_usb(GADGET_IDS)
        if gadget:
            conflict = ram_accessory_conflict(gadget, manifest, usb_path)
            if conflict:
                raise IdentityConflict(conflict)
            if ram_accessory_complete(gadget):
                return gadget
        time.sleep(0.25)
    raise ValueError('RAM USB accessory did not appear')


def open_raw_tty(path):
    """Open the ACM node raw and discard input queued under default modes."""
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        tty.setraw(fd, termios.TCSAFLUSH)
    except (OSError, termios.error):
        os.close(fd)
        raise
    return fd


def capture_serial(obs, manifest, gadget, request, wire, timeout=SERIAL_TIMEOUT):
    serial_path = obs/'serial.bin'
    deadline = time.monotonic()+timeout
    fd = open_error = permission_since = None
    uploader = LineUploader(request, wire,
                            lambda data: require(write_all(fd, data, time.monotonic()+28),
                                                 'desktop supplement upload failed'))
    limit = serial_limit(manifest)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
    raw_fd = os.open(serial_path, flags, 0o600)
    os.fchmod(raw_fd, 0o600)
    total = 0
    with os.fdopen(raw_fd, 'wb') as raw:
        try:
            while time.monotonic() < deadline:
                current = find_usb(GADGET_IDS)
                if current is None:
                    break
                conflict = ram_accessory_conflict(
                    current, manifest, gadget.name, gadget.product)
                if conflict:
                    raise IdentityConflict('different RAM accessory')
                if not ram_accessory_complete(current):
                    time.sleep(0.1)
                    continue
                if fd is None:
                    if not (entry := gadget_tty(current)):
                        time.sleep(0.1)
                        continue
                    try:
                        fd = open_raw_tty(entry)
                        open_error = None
                    except PermissionError:
                        open_error = 'RAM serial node is not accessible; check the udev rule'
                        permission_since = permission_since or time.monotonic()
                        if time.monotonic()-permission_since > 10:
                            raise ValueError(open_error) from None
                        time.sleep(0.2)
                        continue
                    except (OSError, termios.error):
                        open_error = 'could not open the RAM serial node'
                        time.sleep(0.2)
                        continue
                ready, _, _ = select.select([fd], [], [], 0.25)
                if not ready:
                    continue
                try:
                    data = os.read(fd, 8192)
                except (BlockingIOError, InterruptedError):
                    continue
                except OSError:
                    break
                if not data:
                    break
                raw.write(data)
                raw.flush()
                total += len(data)
                require(total <= limit, 'serial capture exceeded its bound')
                uploader.feed(data)
        finally:
            if fd is not None:
                os.close(fd)
    if total == 0 and open_error:
        raise ValueError(open_error)
    return uploader.sent


def report_from_serial(path, tag, tree):
    frames = ram_report.Frames(tag, tree, resync=True)
    with path.open('rb') as stream:
        while block := stream.read(1024*1024):
            receipt = frames.feed(block)
            if receipt is not None:
                return receipt
    raise ValueError('serial stream did not contain two matching reports')


def desktop_from_serial(path, image, manifest, obs, tag):
    require('desktop' in manifest, 'not a desktop image')
    wire = (image/ram.desktop_pack.PACK).read_bytes()
    transfer = desktop_report.Transfer(tag, wire)
    replay = 'edge_replay' in manifest
    edge = None
    lines = 0
    if replay:
        edge = os.fdopen(os.open(obs/'edge.acm', os.O_WRONLY | os.O_CREAT | os.O_EXCL
                                 | getattr(os, 'O_NOFOLLOW', 0), 0o600), 'wb')
        os.fchmod(edge.fileno(), 0o600)
    try:
        with path.open('rb') as stream:
            for raw_line in stream:
                row = raw_line.rstrip(b'\r\n')
                transfer.line(row)
                if replay and row.startswith((b'ASTONC-PAGE ', b'ASTONC-X ')):
                    edge.write(row+b'\n')
                    lines += 1
    finally:
        if edge is not None:
            edge.close()
    require(transfer.sent and len(transfer.rgb) == 480*854*3,
            'incomplete display readback')
    require(not replay or lines, 'edge replay pages were not captured')
    write_private(obs/'home.rgb', bytes(transfer.rgb))


RECOVERY_MESSAGES = {
    'already_android': 'original Android is already running',
    'android_returned': 'stock Android returned at the same serial and USB path',
    'reboot_sent': 'reboot accepted; stock Android was not confirmed before timeout',
    'not_found': 'confirmed original device did not appear before the deadline',
    'other_device': 'different device or USB path found; no command sent',
    'wrong_mode': 'Fastboot userspace mode or another non-classic mode; no command sent',
    'slot_conflict': 'A/B slot, retry or boot state conflict; no command sent',
    'unconfirmed': 'could not confirm the original device; no command sent',
    'failed': 'Fastboot reboot command failed',
    'unknown': 'recovery command result could not be confirmed',
}


def failure_summary(error):
    if isinstance(error, TerminationRequest):
        return dict(kind='signal', signal=error.signum,
                    type=type(error).__name__, message=None)
    if isinstance(error, KeyboardInterrupt):
        return dict(kind='interrupt', signal=None,
                    type=type(error).__name__, message=None)
    if isinstance(error, SystemExit):
        message = None if error.code is None else str(error.code)[:512]
        return dict(kind='exit', signal=None, type=type(error).__name__, message=message)
    message = str(error)
    return dict(kind='error', signal=None, type=type(error).__name__,
                message=message[:512] or None)


class Session:
    """Own the target, stage, command attempts and deadlines of one session.

    Stages and their shared rules:
      PREFLIGHT          read image/tools/registry, survey stock Android, no
                         state-changing command
      REQUEST_BOOTLOADER record the attempt, then one adb reboot bootloader;
                         BOOTLOADER_TIMEOUT is fixed before the command; the
                         ADB child receives the remaining time
      CONFIRM_BOOTLOADER shared Fastboot observation until that deadline
      CONFIRM_STOCK      read-only slot/digest checks and one-use reservation
      REQUEST_RAM        record the attempt, then one fastboot boot;
                         RAM_RETURN_TIMEOUT starts when the attempt ends
      CAPTURE            entered only after acknowledged boot and confirmed
                         accessory; serial capture and optional desktop upload
      RETURN_FASTBOOT    wait for the returned bootloader, then at most one
                         fastboot reboot and one Android window; its deadline
                         is fixed at entry as max(entry+BOOTLOADER_TIMEOUT,
                         boot end + RAM_RETURN_TIMEOUT); slot queries and the
                         reboot child receive the remaining time and their
                         completion is rechecked against the deadline
      RETURN_ANDROID     wait for Android in one window recorded at entry
      ANDROID_CONFIRM    read-only stock survey and return record; the final
                         survey has its own budget from Android readiness,
                         capped at FINAL_SURVEY_TIMEOUT
      FINISH             offline evidence check

    Each stage records one absolute deadline at entry; normal waits,
    cancellation and recovery compute remaining time from it. Recovery may
    only observe and send the single return reboot. It never repeats the
    bootloader switch or RAM boot request, and polling never extends an
    already recorded Android confirmation window. Stage fields are prepared
    before the stage changes, recovery entry ensures a bounded deadline, and
    Fastboot queries are capped by remaining time and rechecked after return.
    A non-timeout Fastboot unknown, an accessory conflict or another confirmed
    identity conflict sets a terminal stop reason that later observations
    cannot clear. Active Android windows cap each ADB query by remaining time.
    Child processes that share a stage deadline receive the remaining time,
    and a late result cannot advance the stage. A return reboot keeps its
    attempted flag when its result is unknown and is never sent twice. The
    final stock survey budget starts when Android readiness is confirmed and
    its result is recorded separately from the confirmed return. A recovery
    observation after a stage deadline has expired records the actual Android
    state with the ordinary bounded ADB timeout, but never marks it on time or
    opens a new Android confirmation window from a booting result.
    """
    def __init__(self):
        self.stage = Stage.PREFLIGHT
        self.android_serial = None
        self.android_path = None
        self.transitioned_at = None
        self.transition_deadline = None
        self.boot_started = None
        self.ram_deadline = None
        self.fastboot_return_deadline = None
        self.android_deadline = None
        self.bootloader_request_attempted = False
        self.ram_boot_attempted = False
        self.ram_acknowledged = False
        self.accessory_confirmed = False
        self.fastboot_seen = False
        self.left_android = False
        self.android_confirmed = False
        self.returned_on_time = False
        self.stop_reason = None
        self.reboot = RebootState()
        self.capture = 'not_started'
        self.survey = 'not_started'
        self.survey_deadline = None
        self.last_android = None
        self.last_fastboot = None

    def bind(self, serial, usb_path):
        self.android_serial, self.android_path = serial, usb_path

    def begin_bootloader_request(self):
        require(self.stage is Stage.PREFLIGHT, 'bootloader switch requires preflight')
        now = time.monotonic()
        deadline = now + BOOTLOADER_TIMEOUT
        self.transitioned_at = now
        self.transition_deadline = deadline
        self.bootloader_request_attempted = True
        self.stage = Stage.REQUEST_BOOTLOADER

    def begin_bootloader_confirm(self):
        require(self.stage is Stage.REQUEST_BOOTLOADER,
                'Fastboot confirmation requires a switch request')
        self.stage = Stage.CONFIRM_BOOTLOADER

    def confirm_bootloader(self):
        require(self.awaiting_bootloader(),
                'bootloader confirmation requires a pending switch')
        self.fastboot_seen = True
        self.left_android = True
        self.stage = Stage.CONFIRM_STOCK

    def begin_ram_request(self):
        require(self.stage is Stage.CONFIRM_STOCK, 'RAM boot requires stock confirmation')
        now = time.monotonic()
        deadline = now + BOOT_IMAGE_TIMEOUT + RAM_RETURN_TIMEOUT
        self.ram_boot_attempted = True
        self.ram_deadline = deadline
        self.stage = Stage.REQUEST_RAM

    def finish_ram_request(self):
        require(self.stage is Stage.REQUEST_RAM and self.ram_boot_attempted,
                'RAM boot end requires a boot attempt')
        now = time.monotonic()
        deadline = now + RAM_RETURN_TIMEOUT
        self.boot_started = now
        self.ram_deadline = deadline

    def acknowledge_ram(self):
        require(self.stage is Stage.REQUEST_RAM and self.ram_boot_attempted,
                'RAM acknowledgement requires a boot attempt')
        self.ram_acknowledged = True

    def confirm_accessory(self):
        require(self.stage is Stage.REQUEST_RAM and self.ram_acknowledged,
                'accessory confirmation requires an acknowledged boot')
        self.accessory_confirmed = True

    def begin_capture(self):
        require(self.stage is Stage.REQUEST_RAM and self.ram_acknowledged
                and self.accessory_confirmed,
                'capture requires an acknowledged boot and confirmed accessory')
        self.stage = Stage.CAPTURE

    def begin_return_fastboot(self):
        require(self.stage is Stage.CAPTURE, 'return phase requires completed capture')
        require(self.boot_started is not None, 'return wait requires a finished RAM boot')
        now = time.monotonic()
        deadline = max(now + BOOTLOADER_TIMEOUT,
                       self.boot_started + RAM_RETURN_TIMEOUT)
        self.fastboot_return_deadline = deadline
        self.stage = Stage.RETURN_FASTBOOT

    def confirm_returned_fastboot(self):
        require(self.stage in (Stage.REQUEST_RAM, Stage.CAPTURE, Stage.RETURN_FASTBOOT),
                'returned Fastboot requires a RAM boot or return wait')
        if self.stage is Stage.RETURN_FASTBOOT and self.fastboot_return_deadline is not None:
            deadline = self.fastboot_return_deadline
        else:
            now = time.monotonic()
            ram = self.ram_deadline if self.ram_deadline is not None else now + RAM_RETURN_TIMEOUT
            deadline = max(now + BOOTLOADER_TIMEOUT, ram)
        self.left_android = True
        self.fastboot_seen = True
        self.fastboot_return_deadline = deadline
        self.stage = Stage.RETURN_FASTBOOT

    def begin_return_android(self):
        require(self.stage is Stage.CAPTURE, 'return phase requires completed capture')
        deadline = time.monotonic() + ANDROID_TIMEOUT
        self.android_deadline = deadline
        self.stage = Stage.RETURN_ANDROID

    def confirm_android(self):
        require(self.stage in (Stage.RETURN_FASTBOOT, Stage.RETURN_ANDROID)
                and self.android_deadline is not None,
                'Android confirmation requires a return wait')
        self.android_confirmed = True
        self.returned_on_time = True
        self.stage = Stage.ANDROID_CONFIRM

    def begin_survey(self):
        require(self.stage is Stage.ANDROID_CONFIRM and self.android_confirmed,
                'final survey requires confirmed Android')
        self.survey_deadline = time.monotonic() + FINAL_SURVEY_TIMEOUT
        self.survey = 'started'

    def finish(self):
        require(self.stage is Stage.ANDROID_CONFIRM and self.android_confirmed,
                'finish requires confirmed Android')
        self.stage = Stage.FINISH

    def open_android_window(self, now=None, reset=False):
        if self.android_deadline is None or reset:
            self.android_deadline = (time.monotonic() if now is None else now) + ANDROID_TIMEOUT

    def awaiting_bootloader(self):
        return self.stage in (Stage.REQUEST_BOOTLOADER, Stage.CONFIRM_BOOTLOADER)

    def recoverable(self):
        return (self.stage >= Stage.REQUEST_BOOTLOADER
                and self.android_serial is not None and self.android_path is not None)

    def send_return_reboot(self, deadline=None):
        """Record the one return command before sending it; never retried."""
        now = time.monotonic()
        timeout = remaining_timeout(deadline, RETURN_REBOOT_TIMEOUT, now)
        if timeout is None:
            raise ValueError('Fastboot deadline expired')
        self.reboot.attempted = True
        self.open_android_window(now=now, reset=True)
        result = run_fastboot(['-s', self.android_serial, 'reboot'], timeout=timeout)
        now = time.monotonic()
        if deadline is not None and past_deadline(deadline, now):
            raise ValueError('Fastboot deadline expired')
        if result.returncode != 0:
            self.reboot.failed = True
            return result
        self.reboot.rebooted = True
        self.open_android_window(now=now, reset=True)
        return result

    def stage_deadline(self):
        """The one absolute deadline for the current stage."""
        if self.stage in (Stage.REQUEST_RAM, Stage.CAPTURE):
            return self.ram_deadline
        if self.stage is Stage.RETURN_FASTBOOT:
            return self.fastboot_return_deadline
        if self.stage in (Stage.RETURN_ANDROID, Stage.ANDROID_CONFIRM):
            if self.stage is Stage.ANDROID_CONFIRM and self.survey_deadline is not None:
                return self.survey_deadline
            return self.android_deadline
        if self.stage is Stage.PREFLIGHT:
            return None
        if self.stage is Stage.FINISH:
            return self.android_deadline or self.transition_deadline
        return self.transition_deadline

    def ensure_recovery_deadline(self):
        if self.stage_deadline() is not None:
            return
        now = time.monotonic()
        if self.stage in (Stage.REQUEST_BOOTLOADER, Stage.CONFIRM_BOOTLOADER,
                          Stage.CONFIRM_STOCK):
            self.transition_deadline = now + BOOTLOADER_TIMEOUT
        elif self.stage in (Stage.REQUEST_RAM, Stage.CAPTURE):
            self.ram_deadline = now + BOOT_IMAGE_TIMEOUT + RAM_RETURN_TIMEOUT
        elif self.stage is Stage.RETURN_FASTBOOT:
            self.fastboot_return_deadline = now + BOOTLOADER_TIMEOUT
        elif self.stage in (Stage.RETURN_ANDROID, Stage.ANDROID_CONFIRM):
            self.android_deadline = now + ANDROID_TIMEOUT
        else:
            self.transition_deadline = now + BOOTLOADER_TIMEOUT

    def final_device(self):
        android = (self.last_android.state.value if self.last_android is not None else
                   ('ready' if self.android_confirmed else 'unknown'))
        fastboot = (self.last_fastboot.state.value if self.last_fastboot is not None
                    else 'not_observed')
        return dict(android=android, fastboot=fastboot)

    def failure_record(self, stage, error, status):
        return dict(stage=stage.name.lower(), stop_reason=self.stop_reason,
                    failure=failure_summary(error),
                    capture=self.capture, device=self.final_device(), recovery=status,
                    returned_on_time=self.returned_on_time, survey=self.survey,
                    command=dict(bootloader_request=self.bootloader_request_attempted,
                                 ram_boot=self.ram_boot_attempted,
                                 return_reboot=self.reboot.attempted),
                    reboot=dict(attempted=self.reboot.attempted,
                                rebooted=self.reboot.rebooted,
                                failed=self.reboot.failed))

    def observe_android(self, deadline=None, late_ready=False):
        observation = observe_android(self.android_serial, self.android_path,
                                      deadline=deadline, late_ready=late_ready)
        self.last_android = observation
        if observation.state is AndroidState.CONFLICT:
            self.stop_reason = 'other_device'
        return observation

    def note_fastboot_conflict(self, conflict):
        if self.stop_reason is None:
            self.stop_reason = conflict.reason
        elif (self.stop_reason == 'unconfirmed'
              and conflict.reason != 'unconfirmed'):
            self.stop_reason = conflict.reason
        if conflict.state is not None:
            usb = self.last_fastboot.usb if self.last_fastboot is not None else None
            self.last_fastboot = FastbootObservation(
                conflict.state, usb=usb, detail=conflict.detail or str(conflict))

    def observe_fastboot(self, deadline=None):
        observation = observe_fastboot(self.android_serial, self.android_path,
                                       deadline=deadline)
        self.last_fastboot = observation
        if observation.state is FastbootState.WRONG:
            self.stop_reason = 'other_device'
        elif observation.state is FastbootState.USERSPACE:
            self.stop_reason = 'wrong_mode'
        elif observation.state is FastbootState.UNKNOWN:
            if deadline is None or not past_deadline(deadline, time.monotonic()):
                self.stop_reason = 'unconfirmed'
        return observation

    def wait_fastboot(self, deadline):
        require(deadline is not None, 'Fastboot wait requires a deadline')
        while True:
            if past_deadline(deadline, time.monotonic()):
                raise ValueError('classic Fastboot did not appear')
            observation = self.observe_fastboot(deadline)
            now = time.monotonic()
            if observation.state is FastbootState.WRONG:
                raise ValueError(observation.detail or 'different Fastboot device')
            if observation.state is FastbootState.USERSPACE:
                raise ValueError(observation.detail or 'classic Fastboot required')
            if observation.state is FastbootState.EXPIRED or past_deadline(deadline, now):
                raise ValueError('classic Fastboot did not appear')
            if observation.state is FastbootState.UNKNOWN:
                raise ValueError(observation.detail or 'Fastboot observation failed')
            if observation.state is FastbootState.READY:
                return observation.usb
            pause = min(0.25, max(0.0, deadline-now))
            if pause > 0:
                time.sleep(pause)

    def android_timeout_status(self):
        if self.reboot.failed:
            return 'failed'
        if self.reboot.rebooted:
            return 'reboot_sent'
        if self.reboot.attempted:
            return 'unknown'
        return 'unconfirmed'

    def recover(self, deferred=None):
        if self.android_confirmed:
            return 'android_returned'
        if self.stop_reason is not None:
            return self.stop_reason
        while True:
            try:
                self.ensure_recovery_deadline()
                now = time.monotonic()
                if (self.android_deadline is not None
                        and past_deadline(self.android_deadline, now)):
                    return self.android_timeout_status()
                deadline = (self.android_deadline if self.android_deadline is not None
                            else self.stage_deadline())
                query_deadline = deadline
                if deadline is not None and past_deadline(deadline, now):
                    # The stage deadline has already expired. Observe the actual
                    # device state with the ordinary bounded ADB timeout so the
                    # record distinguishes a late return from an absent one,
                    # but never accept it as on time.
                    query_deadline = None
                observation = self.observe_android(query_deadline, late_ready=True)
                now = time.monotonic()
                status = self.recovery_step(observation, now, deadline)
                if status is not None:
                    return status
                time.sleep(0.5)
            except (KeyboardInterrupt, TerminationRequest) as interrupt:
                if deferred is None or deferred:
                    raise
                deferred.append(interrupt)
                time.sleep(0.5)

    def recovery_step(self, android, now, deadline=None):
        if self.stop_reason is not None:
            return self.stop_reason
        if android.state is AndroidState.CONFLICT:
            self.stop_reason = 'other_device'
            return 'other_device'
        if android.state is AndroidState.OFFLINE:
            self.left_android = True
        if android.state is AndroidState.READY:
            return self.recovery_ready(now, deadline)
        if (self.android_deadline is not None
                and past_deadline(self.android_deadline, now)):
            return self.android_timeout_status()
        if self.reboot.failed:
            return 'failed'
        if self.reboot.attempted or self.android_deadline is not None:
            return self.recovery_wait_android(android, now)
        if (android.state is AndroidState.BOOTING and self.left_android
                and not self.awaiting_bootloader()
                and (deadline is None or not past_deadline(deadline, now))):
            self.open_android_window(now)
            return self.recovery_wait_android(android, now)
        if self.awaiting_bootloader():
            return self.recovery_transition(android, now)
        if self.stage is Stage.CONFIRM_STOCK:
            return self.recovery_from_fastboot(android, now)
        if self.stage >= Stage.REQUEST_RAM:
            return self.recovery_ram_return(android, now)
        return 'unconfirmed'

    def recovery_ready(self, now, deadline=None):
        if deadline is None:
            deadline = (self.android_deadline if self.android_deadline is not None
                        else self.stage_deadline())
        on_time = deadline is None or not past_deadline(deadline, now)
        if self.awaiting_bootloader():
            if deadline is not None and now < deadline:
                return None
            if self.left_android:
                if on_time:
                    self.returned_on_time = True
                return 'android_returned'
            return 'already_android'
        if self.left_android or self.reboot.attempted:
            if on_time:
                self.returned_on_time = True
            return 'android_returned'
        return 'already_android'

    def recovery_transition(self, android, now):
        deadline = self.stage_deadline()
        if past_deadline(deadline, now):
            return 'not_found' if android.state is AndroidState.OFFLINE else 'unconfirmed'
        if android.state in (AndroidState.RECONNECTING, AndroidState.IDENTIFYING,
                             AndroidState.OFFLINE, AndroidState.UNKNOWN):
            fastboot = self.observe_fastboot(deadline)
            now = time.monotonic()
            if fastboot.state is FastbootState.WRONG:
                return 'other_device'
            if fastboot.state is FastbootState.USERSPACE:
                return 'wrong_mode'
            if fastboot.state is FastbootState.EXPIRED or past_deadline(deadline, now):
                return 'not_found' if android.state is AndroidState.OFFLINE else 'unconfirmed'
            if fastboot.state is FastbootState.UNKNOWN:
                return 'unconfirmed'
            if fastboot.state is FastbootState.READY:
                self.confirm_bootloader()
                try:
                    self.send_return_reboot(deadline)
                except (OSError, ValueError):
                    pass
                return None
        return None

    def recovery_from_fastboot(self, android, now):
        deadline = self.stage_deadline()
        if past_deadline(deadline, now):
            return 'not_found' if self.left_android else 'unconfirmed'
        fastboot = self.observe_fastboot(deadline)
        now = time.monotonic()
        if fastboot.state is FastbootState.WRONG:
            return 'other_device'
        if fastboot.state is FastbootState.USERSPACE:
            return 'wrong_mode'
        if fastboot.state is FastbootState.EXPIRED or past_deadline(deadline, now):
            return 'not_found' if self.left_android else 'unconfirmed'
        if fastboot.state is FastbootState.UNKNOWN:
            return 'unconfirmed'
        if fastboot.state is FastbootState.READY:
            self.left_android = True
            self.fastboot_seen = True
            try:
                self.send_return_reboot(deadline)
            except (OSError, ValueError):
                pass
            return None
        return None

    def recovery_ram_return(self, android, now):
        deadline = self.stage_deadline()
        if past_deadline(deadline, now):
            return 'not_found' if android.state is AndroidState.OFFLINE else 'unconfirmed'
        if android.state in (AndroidState.RECONNECTING, AndroidState.IDENTIFYING,
                             AndroidState.OFFLINE, AndroidState.UNKNOWN):
            fastboot = self.observe_fastboot(deadline)
            now = time.monotonic()
            if fastboot.state is FastbootState.WRONG:
                return 'other_device'
            if fastboot.state is FastbootState.USERSPACE:
                return 'wrong_mode'
            if fastboot.state is FastbootState.EXPIRED or past_deadline(deadline, now):
                return 'not_found' if android.state is AndroidState.OFFLINE else 'unconfirmed'
            if fastboot.state is FastbootState.UNKNOWN:
                return 'unconfirmed'
            if fastboot.state is FastbootState.READY:
                self.confirm_returned_fastboot()
                try:
                    self.send_return_reboot(self.fastboot_return_deadline)
                except (OSError, ValueError):
                    pass
                return None
        return None

    def recovery_wait_android(self, android, now):
        if self.reboot.failed:
            return 'failed'
        if self.android_deadline is None:
            self.open_android_window(now)
        if past_deadline(self.android_deadline, now):
            return self.android_timeout_status()
        return None


def safe_android_return(serial, usb_path, deadline, deferred=None, reboot=None,
                        awaiting_transition=False, session=None):
    """Recover from the recorded session stage, not from re-inferred flags.

    The shared Session owns the target, stage, command attempts and deadlines.
    Without one, build a minimal state from the arguments. With a list in
    `deferred`, the first interrupt is recorded and waiting continues; a
    second interrupt propagates.
    """
    if session is None:
        session = Session()
        session.bind(serial, usb_path)
        session.stage = (Stage.CONFIRM_BOOTLOADER if awaiting_transition
                         else Stage.CONFIRM_STOCK)
        session.transition_deadline = deadline
        if reboot is not None:
            session.reboot = reboot
    return session.recover(deferred)


def _run_session(image, observations, rootfs=None, timeout=SERIAL_TIMEOUT):
    image, observations = Path(image).resolve(), Path(observations)
    manifest, tree = load_image(image, rootfs)
    obs = create_observations(Path(observations))
    tag = manifest['tag']
    boot_size = (image/'boot.img').stat().st_size
    boot_sha = file_sha(image/'boot.img')
    require(boot_sha == manifest.get('sha256', {}).get('boot.img'),
            'image changed after verification')
    session = Session()
    try:
        require_tools()
        marker = used_marker(tag)
        require(not marker.exists() and not marker.is_symlink(),
                'this one-use image has already been requested')
        listing = survey.adb('devices', '-l')
        android = android_ready(listing)
        require(android is not None, 'start from stock Android with one authorized device')
        android_serial, android_path = android
        session.bind(android_serial, android_path)
        require(find_usb(FASTBOOT_IDS) is None and find_usb(GADGET_IDS) is None,
                'unexpected USB device before session')
        stock = survey.summary(survey.adb('-s', android_serial, 'shell', '-T', survey.query()))
        power = power_summary(survey.adb('-s', android_serial, 'shell', '-T', 'dumpsys battery'))
        write_observation(obs, 'android', stock)
        write_observation(obs, 'power', power)
        ram_report.stock(stock, tree)
        ram_report.power(power)
        session.begin_bootloader_request()
        reboot_timeout = remaining_timeout(session.transition_deadline, 12)
        if reboot_timeout is None:
            raise ValueError('Fastboot deadline expired')
        try:
            survey.adb('-s', android_serial, 'reboot', 'bootloader',
                       timeout=reboot_timeout)
        except ValueError:
            pass
        session.begin_bootloader_confirm()
        boot_usb = wait_classic_fastboot(android_serial, android_path,
                                         session.transition_deadline, session=session)
        session.confirm_bootloader()
        before = bootloader_values(
            android_serial, session=session,
            stock_slot=stock.get('slot') if isinstance(stock, dict) else None)
        record_bootloader(obs, 'bootloader', before, boot_size, session, stock=stock)
        require(file_sha(image/'boot.img') == boot_sha,
                'boot image changed after verification')
        reserve_image(tag, boot_sha)
        write_observation(obs, 'used', dict(method='fastboot boot', bytes=boot_size,
                                            sha256=boot_sha))
        session.begin_ram_request()
        try:
            ack = boot_image(android_serial, image/'boot.img')
        finally:
            session.finish_ram_request()
        write_observation(obs, 'ack', ack)
        require(not ack['fail'] and ack['ok_count'] == 2
                and ack['sending'] and ack['booting'],
                'Fastboot boot was not acknowledged')
        session.acknowledge_ram()
        gadget = wait_gadget(manifest, android_path)
        if gadget.name != android_path:
            raise IdentityConflict('USB path changed for RAM accessory')
        session.confirm_accessory()
        session.begin_capture()
        descriptor = dict(product=gadget.product,
                          usb_sha256=sha(gadget.serial.encode('ascii')))
        write_json(obs/'descriptor.json', descriptor)
        desktop = 'desktop' in manifest
        wire = (image/ram.desktop_pack.PACK).read_bytes() if desktop else None
        request = desktop_report.request(tag, wire) if desktop else None
        session.capture = 'started'
        sent = capture_serial(obs, manifest, gadget, request, wire, timeout=timeout)
        session.capture = 'captured'
        require(not desktop or sent, 'desktop supplement was not requested')
        if desktop:
            write_observation(obs, 'upload', dict(bytes=len(wire), sha256=sha(wire)))
        receipt = report_from_serial(obs/'serial.bin', tag, tree)
        session.capture = 'parsed'
        write_observation(obs, 'report', receipt)
        if desktop:
            desktop_from_serial(obs/'serial.bin', image, manifest, obs, tag)
        if manifest.get('return_to') == 'bootloader':
            session.begin_return_fastboot()
            after_usb = wait_classic_fastboot(
                android_serial, android_path, session.fastboot_return_deadline,
                session=session)
            after = bootloader_values(android_serial,
                                      deadline=session.fastboot_return_deadline,
                                      session=session, before=before['values'])
            record_bootloader(obs, 'return-bootloader', after, boot_size, session,
                              before=before['values'])
            result = session.send_return_reboot(session.fastboot_return_deadline)
            require(result.returncode == 0, 'could not leave Fastboot')
            returned_path = wait_android_path(
                serial=android_serial, usb_path=android_path,
                deadline=session.android_deadline, session=session)
            require(returned_path == android_path, 'USB path changed after returning to Android')
            session.confirm_android()
            write_observation(obs, 'start',
                              dict(mode='android',
                                   same_usb=android_path == boot_usb.name == gadget.name
                                   == after_usb.name == returned_path,
                                   returned_on_time=session.returned_on_time,
                                   survey=session.survey))
        else:
            session.begin_return_android()
            after_path = wait_android_path(
                serial=android_serial, usb_path=android_path,
                deadline=session.android_deadline, session=session)
            require(after_path == android_path, 'USB path changed after returning to Android')
            session.confirm_android()
            session.begin_survey()
            try:
                after_stock = read_android_survey(android_serial, session.survey_deadline)
            except BaseException:
                session.survey = 'failed'
                raise
            session.survey = 'succeeded'
            write_observation(obs, 'return', after_stock)
            write_observation(obs, 'start',
                              dict(mode='android',
                                   same_usb=android_path == boot_usb.name == gadget.name
                                   == after_path,
                                   returned_on_time=session.returned_on_time,
                                   survey=session.survey))
        session.finish()
        verify.check_run(obs, image, manifest)
        return obs, manifest
    except BaseException as error:
        if isinstance(error, IdentityConflict):
            session.stop_reason = 'other_device'
        elif isinstance(error, FastbootConflict):
            session.note_fastboot_conflict(error)
        if session.recoverable():
            failed_stage = session.stage
            deferred = []
            interrupted = None
            try:
                status = safe_android_return(
                    session.android_serial, session.android_path,
                    session.stage_deadline(), deferred, session.reboot,
                    awaiting_transition=not session.fastboot_seen, session=session)
            except (KeyboardInterrupt, SystemExit) as signal_error:
                status = 'unknown'
                interrupted = signal_error
            except Exception:
                status = 'unknown'
            try:
                write_observation(obs, 'recovery', dict(status=status))
            except (OSError, ValueError):
                pass
            try:
                write_observation(obs, 'failure',
                                  session.failure_record(failed_stage, error, status))
            except (OSError, ValueError):
                pass
            write_stderr(f'Ace 3 recovery: {status} '
                         f'({RECOVERY_MESSAGES.get(status, "unknown")})\n')
            if interrupted is not None:
                raise interrupted from error
            if deferred:
                raise deferred[0] from error
        raise


def run_session(image, observations, rootfs=None, timeout=SERIAL_TIMEOUT):
    with termination_signals(), session_lock():
        return _run_session(image, observations, rootfs, timeout)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('image', type=Path)
    parser.add_argument('observations', type=Path)
    parser.add_argument('--rootfs', type=Path, help='original PR1.3 filesystem for the image check')
    parser.add_argument('--timeout', type=int, default=SERIAL_TIMEOUT,
                        help='seconds to wait for the RAM serial session')
    args = parser.parse_args()
    if sys.platform != 'linux':
        parser.error('requires a Linux host with USB sysfs and /dev/ttyACM')
    if not 1 <= args.timeout <= 300:
        parser.error('timeout must be between 1 and 300 seconds')
    os.umask(0o077)
    try:
        obs, manifest = run_session(args.image, args.observations, args.rootfs, args.timeout)
        print('Ace 3 Linux session captured and verified.')
        if 'retail_rootfs' in manifest and args.rootfs is None:
            print('Original PR1.3 filesystem not checked; rerun verify.py with --rootfs.')
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(f'astonc: {exc}') from None


if __name__ == '__main__':
    main()
