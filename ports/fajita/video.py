"""PR1.3 Video & TV, its Tracker index and local GStreamer playback."""
import json
from pathlib import Path
import re
import struct

import probe_groups
from image import require, sha

_LOCK = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
FILES = _LOCK['video_pack']
# Late libraries are resolved by SONAME in /lib like the existing music set.
LATE = {name: dict(size=pin['size'], sha256=pin['sha256'])
        for name, pin in FILES.items() if name.startswith('lib/')}
XVID = _LOCK['startup_decoder']['usr/lib/fajita-mpi/libgstxvid.so']
SAMPLE = 'etc/Sample.avi'
VIDEO_DIR = '/home/user/MyDocs/Movies'
VIDEO_NAME = 'Sample.avi'
SAMPLE_FRAMES = 40
SAMPLE_FPS = 5
SAMPLE_SIZE = (320, 176)
CLIENTS = {
    'Video': ('usr/bin/video-suite', 'libvsvideowidget.so.1'),
    'VideoTracker': ('usr/bin/video-suite', 'libqtsparqltrackerextensions.so.0'),
    'VideoSink': ('usr/bin/qmafw-dbus-wrapper', 'libgstximagesink.so'),
    'VideoDecoder': ('usr/bin/qmafw-dbus-wrapper', 'libgstjpeg.so'),
    'VideoCompat': ('usr/bin/qmafw-dbus-wrapper', 'libfajita-media.so'),
}
# Plain RGB reference colors, one per second in the silent local sample.
COLORS = ('dc2828', '28c828', '283cdc', 'e6dc28', 'e6e6e6', '0a0a0a')

_DC_BITS = [0x00, 0x01, 0x05, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0,
            0, 0, 0, 0, 0, 0]
_AC_BITS = [0x00, 0x02, 0x01, 0x03, 0x03, 0x02, 0x04, 0x03, 0x05, 0x05, 0x04, 0x04, 0x00, 0x00, 0x01, 0x7d]
_AC_VALS = [
    0x01, 0x02, 0x03, 0x00, 0x04, 0x11, 0x05, 0x12, 0x21, 0x31, 0x41, 0x06, 0x13, 0x51, 0x61, 0x07,
    0x22, 0x71, 0x14, 0x32, 0x81, 0x91, 0xa1, 0x08, 0x23, 0x42, 0xb1, 0xc1, 0x15, 0x52, 0xd1, 0xf0,
    0x24, 0x33, 0x62, 0x72, 0x82, 0x09, 0x0a, 0x16, 0x17, 0x18, 0x19, 0x1a, 0x25, 0x26, 0x27, 0x28,
    0x29, 0x2a, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3a, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49,
    0x4a, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5a, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68, 0x69,
    0x6a, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7a, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88, 0x89,
    0x8a, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9a, 0xa2, 0xa3, 0xa4, 0xa5, 0xa6, 0xa7,
    0xa8, 0xa9, 0xaa, 0xb2, 0xb3, 0xb4, 0xb5, 0xb6, 0xb7, 0xb8, 0xb9, 0xba, 0xc2, 0xc3, 0xc4, 0xc5,
    0xc6, 0xc7, 0xc8, 0xc9, 0xca, 0xd2, 0xd3, 0xd4, 0xd5, 0xd6, 0xd7, 0xd8, 0xd9, 0xda, 0xe1, 0xe2,
    0xe3, 0xe4, 0xe5, 0xe6, 0xe7, 0xe8, 0xe9, 0xea, 0xf1, 0xf2, 0xf3, 0xf4, 0xf5, 0xf6, 0xf7, 0xf8,
    0xf9, 0xfa]


def _huffman(bits, values):
    table, code, pos = {}, 0, 0
    for length in range(1, 17):
        for _ in range(bits[length - 1]):
            table[values[pos]] = code, length
            pos += 1
            code += 1
        code <<= 1
    require(pos == len(values), 'incomplete JPEG Huffman table')
    return table


_DC = _huffman(_DC_BITS, list(range(12)))
_AC = _huffman(_AC_BITS, _AC_VALS)


class _Bits:
    def __init__(self):
        self.data = bytearray()
        self.acc = 0
        self.count = 0

    def put(self, value, count):
        for shift in range(count - 1, -1, -1):
            self.acc = (self.acc << 1) | ((value >> shift) & 1)
            self.count += 1
            if self.count == 8:
                self.data.append(self.acc)
                if self.acc == 0xff:
                    self.data.append(0)
                self.acc = 0
                self.count = 0

    def finish(self):
        if self.count:
            self.put((1 << (8 - self.count)) - 1, 8 - self.count)
        return bytes(self.data)


def _ycc(r, g, b):
    return (round(0.299 * r + 0.587 * g + 0.114 * b),
            round(-0.168736 * r - 0.331264 * g + 0.5 * b + 128),
            round(0.5 * r - 0.418688 * g - 0.081312 * b + 128))


def _category(value):
    return abs(value).bit_length()


def _frame(width, height, color):
    """One solid baseline JPEG frame with 4:4:4 blocks and a single DC term."""
    comps = _ycc(*color)
    out = bytearray(b'\xff\xd8')
    out += b'\xff\xe0' + struct.pack('>H', 16) + b'JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00'
    out += b'\xff\xdb' + struct.pack('>H', 67) + b'\x00' + bytes([1] * 64)
    out += b'\xff\xc0' + struct.pack('>H', 17) + bytes([8]) + struct.pack('>HH', height, width)
    out += bytes([3, 1, 0x11, 0, 2, 0x11, 0, 3, 0x11, 0])
    out += b'\xff\xc4' + struct.pack('>H', 2 + 1 + 16 + 12) + bytes([0]) + bytes(_DC_BITS) + bytes(range(12))
    out += b'\xff\xc4' + struct.pack('>H', 2 + 1 + 16 + len(_AC_VALS)) + bytes([0x10]) + bytes(_AC_BITS) + bytes(_AC_VALS)
    out += b'\xff\xda' + struct.pack('>H', 12) + bytes([3, 1, 0, 2, 0, 3, 0, 0, 63, 0])
    bits, previous = _Bits(), [0, 0, 0]
    for _y in range(0, height, 8):
        for _x in range(0, width, 8):
            for index, value in enumerate(comps):
                dc = 8 * (max(0, min(255, value)) - 128)
                diff = dc - previous[index]
                previous[index] = dc
                size = _category(diff)
                code, length = _DC[size]
                bits.put(code, length)
                if size:
                    bits.put(diff if diff > 0 else diff + (1 << size) - 1, size)
                code, length = _AC[0]
                bits.put(code, length)
    return bytes(out + bits.finish() + b'\xff\xd9')


def _chunk(tag, data):
    return tag + struct.pack('<I', len(data)) + data + (b'\0' if len(data) & 1 else b'')


def clip():
    """A deterministic silent 8 s Motion JPEG AVI for the local library."""
    width, height = SAMPLE_SIZE
    frames = []
    for index in range(SAMPLE_FRAMES):
        color = COLORS[index // (SAMPLE_FPS * 2) % len(COLORS)]
        frames.append(_frame(width, height, tuple(int(color[p:p+2], 16) for p in (0, 2, 4))))
    largest = max(map(len, frames))
    header = struct.pack('<IIIIIIIIII4I', 1000000 // SAMPLE_FPS, largest * SAMPLE_FPS, 0, 0x10,
                         SAMPLE_FRAMES, 0, 1, largest, width, height, 0, 0, 0, 0)
    stream = struct.pack('<4s4sIHHIIIIIIIIhhhh', b'vids', b'MJPG', 0, 0, 0, 0, 1, SAMPLE_FPS, 0,
                         SAMPLE_FRAMES, largest, 0xffffffff, 0, 0, 0, width, height)
    bitmap = struct.pack('<IiiHH4sIiiII', 40, width, height, 1, 24, b'MJPG', width * height * 3, 0, 0, 0, 0)
    lists = _chunk(b'LIST', b'hdrl' + _chunk(b'avih', header) +
                   _chunk(b'LIST', b'strl' + _chunk(b'strh', stream) + _chunk(b'strf', bitmap)))
    body, index, offset = bytearray(b'movi'), bytearray(), 4
    for frame in frames:
        body += _chunk(b'00dc', frame)
        index += struct.pack('<4sIII', b'00dc', 0x10, offset, len(frame))
        offset += 8 + len(frame) + (len(frame) & 1)
    payload = b'AVI ' + lists + _chunk(b'LIST', bytes(body)) + _chunk(b'idx1', bytes(index))
    return b'RIFF' + struct.pack('<I', len(payload)) + payload


def samples():
    return {SAMPLE: clip()}


NONEXEC = ('.xml', '.service', '.desktop', '.conf', '.css', '.svg', '.png', '.jpg', '.qm')


def executable(name):
    return name.startswith(('usr/bin/', 'usr/lib/', 'lib/')) and not name.endswith(NONEXEC)


def select(retail, chinese):
    for name, pin in FILES.items():
        retail.include(pin['source'], name, executable=executable(name))


def verify(tree, meta, late):
    enabled = bool((meta.get('hardware') or {}).get('desktop'))
    for name, pin in FILES.items():
        delayed = name in LATE
        present = (name in late) if delayed else (name in tree.rows)
        require(present == enabled, 'unexpected Video input '+name)
        if not enabled:
            continue
        data = late[name] if delayed else tree.resolve(name)
        require(meta['sources'].get(name) == dict(source=pin['source'], sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'], 'changed PR1.3 Video input '+name)
    if not enabled:
        return
    data = late.get('usr/lib/fajita-mpi/libgstxvid.so')
    require(data is not None and len(data) == XVID['size'] and sha(data) == XVID['sha256'],
            'missing PR1.3-decoder-compatible GStreamer Xvid plugin')
    probe = 'video' in probe_groups.members(meta.get('probe'))
    for name, data in samples().items():
        require(name not in late and name not in meta['sources'] and
                (name in tree.rows) == (('/'+name).encode() in tree.resolve('init')) ==
                (b'/home/user/MyDocs/Movies' in tree.resolve('init')) == probe,
                'wrong Video sample '+name)
        if probe:
            require(tree.resolve(name) == data, 'wrong Video sample contents')
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    require((b'WM video=' in bridge) == (b'/run/video-played' in bridge) ==
            (b'/run/video-played' in init) == probe, 'wrong Video inspection')
    camera = (meta.get('hardware') or {}).get('camera', False)
    require((b'ramfs' in init) == (enabled and not camera) and
            (b'size=256m' in init) == camera and (not camera or (enabled and b'tmpfs' in init)),
            'wrong PR1.3 MyDocs volume')


def check_flow(text):
    owners = re.findall(r'^OWNER Video pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing PR1.3 Video owner')
    pid = owners[0]
    rows = re.findall(r'^WM video=(.*)$', text, re.M)
    require(rows == [f'{shot} pid={pid}' for shot in VIDEO_SHOTS], 'wrong Video window owner')
    labels = re.findall(r'^\[(\w+)\] PR1\.3 (VideoSuite owner|video index) rc=(\d+)$', text, re.M)
    require(labels == [('OK', 'VideoSuite owner', '0'), ('OK', 'video index', '0')],
            'incomplete Video service or index check')
    service = re.findall(r'^\[OK\] PR1\.3 VideoSuite owner rc=0\n([1-9]\d*)\n\n', text, re.M)
    require(service == [pid], 'wrong Video suite D-Bus owner')
    require(re.findall(r'^BOOSTED Video /usr/bin/video-suite pid='+pid+r'$', text, re.M) ==
            [f'BOOSTED Video /usr/bin/video-suite pid={pid}'], 'wrong Video booster application')
    query = re.findall(r'^PROCESS VideoQuery /usr/bin/applauncherd\.bin pid=(\d+) QtGui=1 '
                       r'libfajita-query\.so=1 emulation=0$', text, re.M)
    require(query == [pid], 'missing PR1.3 Video SPARQL query module in video process')
    require(len(re.findall(r'^OWNER VideoQuery pid='+pid+r' uid=1000 gid=1000$', text, re.M)) == 1,
            'wrong PR1.3 Video SPARQL query owner')
    require(len(re.findall(r'^PROCESS CallState /sbin/mce pid=\d+ QtGui=0 libcallstate\.so=1 emulation=0$',
                           text, re.M)) == 1, 'missing PR1.3 call state module')
    require(len(re.findall(r'^\[OK\] PR1\.3 call state rc=0\nnone\nnormal\n', text, re.M)) == 1,
            'wrong PR1.3 call state')
    reports = re.findall(r'^\[OK\] PR1\.3 video index rc=0\nResults:\n((?:  [^\n]+\n)+)\n', text, re.M)
    require(len(reports) == 1, 'missing indexed video')
    lines = reports[0].splitlines()
    require(len(lines) == 1, 'wrong video count')
    row = re.fullmatch(r'  (\d+), Sample\.avi, video/x-msvideo, 8, 320, 176, '
                       r'file:///home/user/MyDocs/Movies/Sample\.avi', lines[0])
    require(row and int(row[1]) > 0, 'changed Tracker video metadata')
    return dict(videos=1, duration=8, size=[320, 176])


VIDEO_SHOTS = ('videos', 'playing_a', 'playing_b')
# Whole-page references below the status bar. The two playback frames
# show the red and blue 2 s bands of the silent sample.
PAGES = {
    'videos': '2f2b2f19e67a43457fcc1fbd8116c65a5ca581191d5c92186522a803bfe70384',
    'playing_a': 'fed531102fc071bf7390083bb60230605b1fe5dca0a18b90a5747ec7716b5be7',
    'playing_b': 'e7dcfc4e4ef9da379af02cbfaf9d8c2d0d0717a2cb3b3ca36f0ed5171643c263',
}


def check_frame(key, rgb):
    require(len(rgb) == 480*854*3 and key in VIDEO_SHOTS, 'unknown Video view or wrong resolution')
    require(key in PAGES and sha(rgb[36*1440:]) == PAGES[key], 'wrong PR1.3 Video view '+key)
