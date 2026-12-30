# SPDX-License-Identifier: GPL-2.0-only
"""Private data and touch ACM channels for opt-in, interactive paired desktops."""
import hmac
import json
import os
import plistlib
import re
import secrets
import select
import struct
import subprocess
import termios
import threading
import time
import tty
import zlib

try:
    from compression import zstd
except ImportError:  # Python 3.12 / 3.13 or built without libzstd
    zstd = None

from image import require, sha


RESIDENT_PRODUCT = 'Fajita Harmattan Companion'


def rehearsal_pair(folder, seconds, *, release=None, lock=None, station=False):
    import linux739
    import paired_boot
    import verify
    meta = verify.check_build(folder)
    hw = meta['hardware']
    require(meta.get('companion_touch') and hw.get('resident') and hw['rom']['source'] == 'usb' and
            hw['seconds'] == seconds, 'expected matching resident companion rehearsal')
    if release is not None:
        require(linux739.release_of(meta) == release, 'rehearsal kernel differs from candidate')
        if release == linux739.RELEASE:
            import wcn739
            require(lock is not None and wcn739.rehearsal(hw) == station and (not station or hw['wcn739'] == 'daily'),
                    'different resident radio mode')
            pins = wcn739.KERNEL if station else lock['linux739']
            require(meta.get('kernel_sha256') == pins['vmlinuz']
                    and meta.get('dtb_sha256') == (wcn739.panel_for(meta) if station else pins['panel_dtb']),
                    'rehearsal kernel or board inputs differ from candidate')
    paired_boot.check_target(json.loads((folder/'profile.json').read_bytes()), meta, panel=True)
    return meta['usb_id'], read_key(folder, meta)


def stage(tree, out, key=None):
    if key is None:
        key = secrets.token_bytes(32)
    require(len(key) == 32, 'invalid companion key')
    with (out/'companion.key').open('xb') as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(key)
    tree.file('etc/companion-auth', key, 0o400)
    return sha(key)


def read_key(build, meta):
    path = build/'companion.key'
    info = path.lstat()
    require(path.is_file() and not path.is_symlink() and info.st_uid == os.getuid() and
            info.st_mode & 0o777 == 0o600, 'private companion key required')
    key = path.read_bytes()
    require(len(key) == 32 and sha(key) == meta['companion'], 'wrong companion key')
    return key


def verify_image(tree, meta, folder):
    enabled = 'companion' in meta
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    installed = enabled and meta.get('mode') == 'standalone'
    require(('companion_id' in meta) == (RESIDENT_PRODUCT.encode() in init) == installed,
            'unexpected resident USB identity')
    if installed:
        device = meta['companion_id']
        require(re.fullmatch('HT6[A-F0-9]{10}', device) and device != meta['run_id'] and
                device.encode() in init and not meta['usb_id'] and b'/functions/acm.usb0' not in init and
                b'Fajita Harmattan RAM' not in init, 'unexpected resident diagnostic channel')
    require((b'/functions/acm.usb1' in init) == (b'/dev/ttyGS1' in bridge) ==
            (b'/etc/companion-auth' in bridge) == ('etc/companion-auth' in tree.rows) == enabled,
            'unexpected companion channel')
    touch = 'companion_touch' in meta
    require((b'/functions/acm.usb2' in init) == (b'/dev/ttyGS2' in bridge) == touch and
            (not touch or enabled and meta['companion_touch'] is True), 'unexpected input channel')
    if enabled:
        hw = meta.get('hardware') or {}
        resident = hw.get('resident', False)
        require((not installed or resident) and
                (not resident or (touch and (hw.get('rom') or {}).get('source') ==
                                  ('partition' if installed else 'usb') and b'/dev/ttyGS0' in bridge)) and
                ('rom' in hw) == resident and (installed or meta.get('mode') == 'panel') and
                meta.get('chinese') is True and
                meta.get('ams641rw') is True and hw.get('mcompositor') is True and hw.get('wifi') is False and
                not set(hw).intersection(('embedded', 'usb_network', 'modem_check',
                                          'acoustic_check', 'storage_survey')) and
                not set(meta).intersection(('probe', 'live_session', 'trace_version', 'feedback_test',
                                            'performance', 'threads', 'maintenance', 'rescue_copy')) and
                tree.rows['etc/companion-auth'].mode == 0o100400 and
                tree.resolve('etc/companion-auth') == read_key(folder, meta), 'unpaired companion image')


def channels(nodes, device, *, installed=False):
    """Identify each function by USB interface, never by tty enumeration order."""
    product = RESIDENT_PRODUCT if installed else 'Fajita Harmattan RAM'
    count = 2 if installed else 3
    matches = [d for d in nodes if d.get('idVendor') == 7531 and d.get('idProduct') == 260 and
               d.get('USB Product Name') == product and
               d.get('USB Serial Number', d.get('kUSBSerialNumberString')) == device]
    if not matches:
        return None
    require(len(matches) == 1, 'ambiguous companion device')
    found = {}

    def visit(node, interface=None):
        if node.get('IOObjectClass') == 'IOUSBHostInterface':
            interface = node.get('bInterfaceNumber')
        if 'IOCalloutDevice' in node:
            path = node['IOCalloutDevice']
            require(type(interface) is int and interface in range(count*2) and interface//2 not in found and
                    re.fullmatch(r'/dev/cu\.usbmodem[a-zA-Z0-9_.-]+', path) and path not in found.values(),
                    'unexpected companion interface')
            found[interface//2] = path
        for child in node.get('IORegistryEntryChildren', ()):
            visit(child, interface)

    visit(matches[0])
    return tuple(found[i] for i in range(count)) if len(found) == count else None


HEADER = struct.Struct('<4s16sIIII')
ENTRY = struct.Struct('<BBQ')
LIMIT = 48 << 20
OPS = ('list', 'get', 'put', 'mkdir', 'rename', 'delete', 'preview', 'screen', 'photos', 'tracks',
       'ping', 'storage')


class FileError(Exception):
    """Linux errno from a complete, authenticated response."""


def entries(data):
    result = []
    while data:
        require(len(data) >= ENTRY.size, 'short directory entry')
        folder, size, length = ENTRY.unpack_from(data)
        end = ENTRY.size + size
        require(folder in (0, 1) and size and end <= len(data), 'invalid directory entry')
        name = bytes(data[ENTRY.size:end]).decode()
        require(not name.startswith('.') and not set(name).intersection('/\\') and
                all(ord(c) >= 32 and ord(c) != 127 for c in name), 'invalid name')
        result.append(dict(name=name, folder=bool(folder), size=length))
        data = data[end:]
    return result


def pixels(data, op, codec=0):
    size = 1080 * 2340 * 4 // (9 if op == 'preview' else 1)
    require(codec == 0 or (codec == 1 and zstd is not None and op == 'preview'), 'unexpected screen codec')
    decoder = zstd.ZstdDecompressor() if codec else zlib.decompressobj()
    frame = decoder.decompress(data, size+1)
    require(decoder.eof and not decoder.unused_data and len(frame) == size, 'invalid frame')
    return frame


class Serial:
    def write(self, data):
        view = memoryview(data)
        while view:
            require(select.select([], [self.fd], [], 10)[1], 'USB write timeout')
            try:
                sent = os.write(self.fd, view[:65536])
            except BlockingIOError:
                continue
            require(sent > 0, 'USB write stalled')
            view = view[sent:]

    def read(self, n):
        value = bytearray()
        while len(value) < n:
            require(select.select([self.fd], [], [], 12)[0], 'USB read timeout')
            try:
                data = os.read(self.fd, min(65536, n-len(value)))
            except BlockingIOError:
                continue
            require(data, 'USB closed')
            value.extend(data)
        return value


class TouchChannel(Serial):
    """One in-flight report, signed separately from media and preview."""
    phases = ('off', 'on', 'down', 'move', 'up', 'hold')

    def __init__(self, fd, key, nonce):
        self.fd, self.key, self.nonce = fd, key, nonce
        self.seq = 0

    def send(self, phase, points=()):
        require(phase in self.phases and
                (len(points) in (2, 4) if phase in ('down', 'move') else not points) and
                all(type(v) is int and 0 <= v < (1080, 2340)[i%2] for i, v in enumerate(points)),
                'invalid pointer report')
        self.seq += 1
        body = struct.pack('<'+'H'*len(points), *points)
        head = HEADER.pack(b'HT01', self.nonce, self.seq, self.phases.index(phase), len(points)//2, len(body))
        self.write(head+body+hmac.digest(self.key, head+body, 'sha256'))
        packet = self.read(HEADER.size+32)
        head = packet[:HEADER.size]
        require(hmac.compare_digest(packet[HEADER.size:], hmac.digest(self.key, head, 'sha256')),
                'bad pointer tag')
        magic, nonce, seq, status, arg, size = HEADER.unpack(head)
        require(magic == b'HA01' and nonce == self.nonce and seq == self.seq and not size and not arg,
                'unexpected pointer acknowledgement')
        if status:
            raise FileError(status)


class Link(Serial):
    """Exactly one outstanding request. Never retry a mutation or a bad tag."""
    def __init__(self, key, serve, failure, *, resident=False):
        self.key = key
        self.resident = resident
        self.persistent = False
        self.serve, self.failure = serve, failure
        self.started = False
        self.seq = 0
        self.preview = None

    @staticmethod
    def discover(device, *, installed=False):
        tree = subprocess.check_output(['/usr/sbin/ioreg', '-p', 'IOService', '-r',
             '-c', 'IOUSBHostDevice', '-l', '-a', '-d', '12'], timeout=5)
        # ioreg emits zero bytes between fastboot disconnect and ACM enumeration.
        return channels(plistlib.loads(tree), device, installed=installed) if tree else None

    def find_status(self, device):
        pair = self.discover(device)
        if not pair:
            return set()
        status, self.path, self.input_path = pair
        return {status}

    def attach(self, device):
        # IOKit publishes the parent before the two serial drivers finish.
        # Wait for enumeration only. Never retry a handshake or operation.
        require(self.resident and not self.started, 'already attached or wrong mode')
        deadline = time.monotonic() + 8
        while not (pair := self.discover(device, installed=True)):
            require(time.monotonic() < deadline, 'resident ports unavailable')
            time.sleep(.35)
        self.path, self.input_path = pair
        self.started = True
        self.run()

    def observe(self, report):
        if self.started or b'\nEarly return:' in report or b'\nVIEWER_EXIT=' in report:
            return
        if all(row in report for row in (b'\nPACK result=0\n', b'\nMODE desktop=ready\n',
                                         b'\nPROCESS Swipe /usr/bin/mcompositor ', b' libnokiaswipeextension.so=1 ',
                                         b'\nPROCESS FileMiner ', b'\nDCS phase=settled ')):
            self.started = True
            threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            self.fd = os.open(self.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            try:
                tty.setraw(self.fd, termios.TCSANOW)
                self.write(b'HD01' if self.resident else b'HC01')
                self.nonce = self.read(16)
                # Require a signed reply to a fresh host challenge on each attach.
                self.request('ping' if self.resident else 'list')
                if self.resident:
                    self.request('storage')
                control = os.open(self.input_path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
                try:
                    tty.setraw(control, termios.TCSANOW)
                    self.touch = TouchChannel(control, self.key, self.nonce)
                    self.serve(self)
                finally:
                    os.close(control)
            finally:
                os.close(self.fd)
        except Exception as error:
            self.failure(error)

    def request(self, op, path='', extra=b''):
        if op == 'put' and path.lower().endswith(('.jpg', '.jpeg', '.mp3')):
            # On the paired F2FS mount PR1.3's miner misses the link of an
            # anonymous inode. Publish imports with the move event it uses
            # for discovery, keeping both operations in the same directory.
            parent, slash, name = path.rpartition('/')
            if name.startswith('.') or '\\' in name or any(ord(c) < 32 or ord(c) == 127 for c in name):
                raise FileError(22)
            if len(path.encode()) > 1024 or len(name.encode()) > 255:
                raise FileError(27)
            pending = parent + slash + 'Harmattan-' + secrets.token_hex(12) + '.part'
            self._exchange('put', pending, extra)
            try:
                return self._exchange('rename', pending, name.encode())
            except FileError as error:
                # Only a signed EEXIST confirms that the original is intact
                # and this session still owns the staged name. Do not replay
                # or delete anything after a transport or durability failure.
                if error.args == (17,):
                    self._exchange('delete', pending, b'')
                raise
        return self._exchange(op, path, extra)

    def _exchange(self, op, path, extra):
        if op == 'ping':
            require(self.resident and not path and not extra, 'invalid heartbeat')
            extra = secrets.token_bytes(16)
        name = path.encode()
        if len(name) > 1024 or len(extra) > LIMIT:
            raise FileError(27)
        follow = op == 'next'
        arg = len(name)
        if follow or op == 'preview':
            require(not name and not extra and (not follow or self.preview is not None), 'invalid preview request')
            op = 'preview'
            arg = int(zstd is not None) | (2 if follow else 0)
        self.seq += 1
        head = HEADER.pack(b'HC01', self.nonce, self.seq, OPS.index(op)+1, arg, len(name)+len(extra))
        mac = hmac.new(self.key, head+name, 'sha256')
        mac.update(extra)
        self.write(head+name)
        self.write(extra)
        self.write(mac.digest())
        head = self.read(HEADER.size)
        magic, nonce, seq, status, arg, size = HEADER.unpack(head)
        require(magic == b'HR01' and nonce == self.nonce and seq == self.seq and size <= LIMIT,
                'unexpected response')
        data = self.read(size)
        mac = hmac.new(self.key, head, 'sha256')
        mac.update(data)
        require(hmac.compare_digest(mac.digest(), self.read(32)), 'bad companion tag')
        if op == 'storage':
            # 1.3 replies EINVAL to unknown commands. Only a confirmed
            # persistent mount changes the units of subsequent file replies.
            require(not size and ((status == 22 and not arg) or (not status and arg in (0, 1))),
                    'invalid storage mode')
            self.persistent = bool(arg)
            return {}, b''
        if status:
            raise FileError(status)
        if op == 'ping':
            require(not arg and data == extra, 'wrong companion challenge')
            return {}, b''
        if op == 'list':
            return dict(items=entries(memoryview(data)), free=arg << (10 if self.persistent else 0)), b''
        if op in ('preview', 'screen'):
            if follow and not size:
                require(not arg, 'unexpected preview heartbeat')
                return {}, b''
            frame = pixels(data, op, arg)
            if op == 'preview':
                if follow and frame == self.preview:
                    return {}, b''
                self.preview = frame
            return {}, frame
        if op in ('tracks', 'photos'):
            return dict(count=arg), b''
        return dict(free=arg << (10 if self.persistent else 0)), data
