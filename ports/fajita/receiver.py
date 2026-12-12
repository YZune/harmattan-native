"""Read one diagnostic session from its macOS serial child. Never issues a boot command."""
import argparse
import json
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import termios
import time
import tty
import zlib

from image import require, sha

FRAME_COUNT_LIMIT = 40
FRAME_BYTES_LIMIT = 1600000


def ports(tree, device):
    for block in re.split(r'(?m)^\+-o ', tree):
        top = block.split('+-o ', 1)[0]
        if ('"USB Product Name" = "Fajita Harmattan RAM"' in top
                and (f'"USB Serial Number" = "{device}"' in top or
                     f'"kUSBSerialNumberString" = "{device}"' in top)
                and '"idVendor" = 7531\n' in top and '"idProduct" = 260\n' in top):
            yield from re.findall(r'"IOCalloutDevice" = "(/dev/cu\.usbmodem[a-zA-Z0-9_.-]+)"', block)


def decode(data):
    """Accept exactly our unfiltered, noninterlaced RGB readback format."""
    require(data.startswith(b'\x89PNG\r\n\x1a\n') and 57 < len(data) <= 1600000, 'bad PNG length')
    i = 8
    for kind in (b'IHDR', b'IDAT', b'IEND'):
        require(i+12 <= len(data), 'short PNG chunk')
        n, = struct.unpack_from('>I', data, i)
        require(n+i+12 <= len(data) and data[i+4:i+8] == kind, 'wrong PNG chunk')
        block = data[i+8:i+8+n]
        require(zlib.crc32(kind+block) == struct.unpack_from('>I', data, i+8+n)[0], 'bad CRC')
        if kind == b'IHDR':
            require(block == struct.pack('>IIBBBBB', 1080, 2340, 8, 2, 0, 0, 0), 'unexpected panel')
        if kind == b'IDAT':
            size = 3241*2340
            z = zlib.decompressobj()
            pixels = z.decompress(block, size+1)
            require(z.eof and not z.unused_data and len(pixels) == size and not any(pixels[::3241]),
                    'PNG scanlines differ')
        if kind == b'IEND':
            require(n == 0, 'bad PNG end')
        i += n+12
    require(i == len(data), 'unexpected PNG trailer')
    return pixels


class Capture:
    def __init__(self, run_id, out, panel=False, expected_utc=None, progress=None):
        require(re.fullmatch('HT6[0-9A-F]{10}', run_id), 'bad report ID')
        self.out = out
        self.panel = panel
        self.expected_utc = expected_utc
        self.progress = progress
        self.head = ('HARMATTAN-RAM '+run_id+'\n').encode()
        self.begin = ('---BEGIN '+run_id+'---\n').encode()
        self.end = ('---END '+run_id+'---\n').encode()
        self.png = re.compile(rb'---PNG '+run_id.encode()+rb' (\d{1,2}) (\d{2,7})---\n')
        self.buf = bytearray()
        self.report = b''
        self.files = {}

    def add(self, data):
        self.buf.extend(data)
        require(len(self.buf) <= 1800000, 'oversized diagnostic record')
        while True:
            a = self.buf.find(self.begin)
            m = self.png.search(self.buf)
            if m and (a < 0 or m.start() < a):
                require(not self.panel, 'image in panel status stream')
                index, n = int(m[1]), int(m[2])
                require(0 <= index < FRAME_COUNT_LIMIT and 57 < n <= FRAME_BYTES_LIMIT,
                        'unexpected image header')
                if len(self.buf) < m.end()+n:
                    return
                block = bytes(self.buf[m.end():m.end()+n])
                del self.buf[:m.end()+n]
                decode(block)
                require(index not in self.files, 'repeated frame')
                name = f'frame-{index:02}.png'
                with (self.out/name).open('xb') as f:
                    f.write(block)
                self.files[index] = sha(block)
                print('Framebuffer', index, n, flush=True)
            elif a >= 0:
                b = self.buf.find(self.end, a+len(self.begin))
                if b < 0:
                    return
                rec = bytes(self.buf[a+len(self.begin):b])
                del self.buf[:b+len(self.end)]
                require(rec.startswith(self.head) and len(rec) < 49152 and b'\0' not in rec,
                        'invalid report')
                require(rec.startswith(self.report), 'non-monotonic report')
                if self.expected_utc is not None:
                    times = re.findall(rb'^CLOCK source=host sample=(\d+) realtime=\d+$', rec, re.M)
                    require(times == [str(self.expected_utc).encode('ascii')], 'wrong boot time')
                if rec != self.report:
                    for line in rec[len(self.report):].decode('utf-8', 'replace').splitlines():
                        if self.progress:
                            self.progress(line)
                            continue
                        if line.startswith(('POWER ', 'SUPPLY ', 'CORE=', 'SESSION_BUS=', 'Early return:',
                                            'IDLE ', 'END ', 'REPLAY failure ', 'VIEWER_EXIT=', 'EXIT ')) or (
                            self.panel and line.startswith(('PANEL_REPORT ', 'DISPLAY_', 'DRM', 'PRESENT ',
                                                            'CONTACT ', 'KMS ', 'DISPLAY ', 'INPUT ',
                                                            'BRIGHTNESS ', 'REFRESH ', 'WAKE_KEY ',
                                                            'WAKE_REQUEST ', 'DCS phase='))):
                            print(line, flush=True)
                    self.report = rec
            else:
                del self.buf[:-96]
                return


def listen(manifest, out, timeout=160, *, expected_utc=None, progress=None):
    device = manifest['usb_id']
    require(re.fullmatch('HT6[0-9A-F]{10}', device) and device != manifest['run_id'], 'USB ID')
    reader = Capture(manifest['run_id'], out, panel=manifest.get('mode') == 'panel',
                     expected_utc=expected_utc, progress=progress)
    fd = None
    start = time.monotonic()
    stop = start+timeout
    try:
        while time.monotonic() < stop:
            if fd is None:
                if time.monotonic() - start > 65:
                    break
                tree = subprocess.check_output(['/usr/sbin/ioreg', '-p', 'IOService', '-r',
                     '-c', 'IOUSBHostDevice', '-l', '-w0', '-d', '12'],
                     text=True, errors='replace', timeout=5)
                candidates = set(ports(tree, device))
                if len(candidates) != 1:
                    time.sleep(.35)
                    continue
                try:
                    fd = os.open(candidates.pop(), os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
                    tty.setraw(fd, termios.TCSANOW)
                    if not progress:
                        print('Serial connected', flush=True)
                except (OSError, termios.error):
                    if fd is not None:
                        os.close(fd)
                        fd = None
                    time.sleep(.35)
                    continue
            try:
                if not select.select([fd], [], [], 1)[0]:
                    continue
                data = os.read(fd, 16384)
            except BlockingIOError:
                continue
            except OSError:
                break
            if not data:
                break
            reader.add(data)
    finally:
        if fd is not None:
            os.close(fd)
        if reader.report:
            with (out/'report.txt').open('xb') as f:
                f.write(reader.report)
            with (out/'frames.json').open('x') as f:
                f.write(json.dumps(reader.files, indent=2)+'\n')
    require(reader.report, 'no report with matching ID')
    if not progress:
        print('Received', len(reader.report), 'bytes and', len(reader.files), 'images')


def main():
    from verify import check_build
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('build', type=Path)
    ap.add_argument('--out', type=Path, required=True, help='new private folder for this run')
    args = ap.parse_args()
    os.umask(0o077)
    meta = check_build(args.build)
    require(meta['mode'] in ('diagnostic', 'panel'), 'regular interactive images have no USB interface')
    require(Path('/usr/sbin/ioreg').is_file(), 'this receiver needs macOS IOKit')
    args.out.mkdir(parents=True, exist_ok=False)
    timeout = 5580 if meta['wait_on_usb'] else 185 if meta['mode'] == 'panel' else 160
    print('Listening for', meta['run_id'], 'for up to', timeout, 'seconds', flush=True)
    listen(meta, args.out, timeout)


if __name__ == '__main__':
    main()
