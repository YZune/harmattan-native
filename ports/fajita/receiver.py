"""Read one diagnostic session from its macOS serial child. Never issues a boot command."""
import argparse
from contextlib import ExitStack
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

from shared import host_work
import performance
import replay_trace
import wcn739
from image import require, sha

FRAME_COUNT_LIMIT = 40
MOTION_FRAME_LIMIT = 44
FRAME_BYTES_LIMIT = 1600000
BILINEAR_BYTES_LIMIT = 9000000


def ports(tree, device):
    for block in re.split(r'(?m)^\+-o ', tree):
        top = block.split('+-o ', 1)[0]
        if ('"USB Product Name" = "Fajita Harmattan RAM"' in top
                and (f'"USB Serial Number" = "{device}"' in top or
                     f'"kUSBSerialNumberString" = "{device}"' in top)
                and '"idVendor" = 7531\n' in top and '"idProduct" = 260\n' in top):
            yield from re.findall(r'"IOCalloutDevice" = "(/dev/cu\.usbmodem[a-zA-Z0-9_.-]+)"', block)


def decode(data, *, bilinear=False):
    """Only the filtered replay also carries the original X RGB in faXt."""
    limit = BILINEAR_BYTES_LIMIT if bilinear else FRAME_BYTES_LIMIT
    require(data.startswith(b'\x89PNG\r\n\x1a\n') and 57 < len(data) <= limit, 'bad PNG length')
    i = 8
    chunks = (b'IHDR', b'IDAT', b'faXt', b'IEND') if bilinear else (b'IHDR', b'IDAT', b'IEND')
    for kind in chunks:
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
        if kind == b'faXt':
            size = 480*854*3
            z = zlib.decompressobj()
            source = z.decompress(block, size+1)
            require(z.eof and not z.unused_data and len(source) == size, 'bad logical raster')
        i += n+12
    require(i == len(data), 'unexpected PNG trailer')
    return (pixels, source) if bilinear else pixels


class RadioJournal:
    """Persist each fresh, complete USB report before any progress callback.

    The receipt time is relative to the host listener, not the device clock.
    A partial capture can be inspected but is never a completion receipt.
    """
    def __init__(self, out, files):
        self.report = files.enter_context((out/'report.txt').open('xb'))
        self.times = files.enter_context((out/'timeline.jsonl').open('x'))
        self.start = time.monotonic_ns()

    def append(self, prior, record):
        elapsed = (time.monotonic_ns() - self.start) // 1000000
        self.report.write(record[len(prior):])
        self.report.flush()
        os.fsync(self.report.fileno())
        self.times.write(json.dumps(dict(ms=elapsed, size=len(record), sha256=sha(record)))+'\n')
        self.times.flush()
        os.fsync(self.times.fileno())


NO_UI_EXIT_SPACE = 'UI report has no room for the missing VIEWER_EXIT marker'


class CaptureError(ValueError):
    """Safe diagnostics. Never include untrusted report text, paths or USB names."""

    def __init__(self, fault, reader, *, termination=None):
        known = ('bad PNG length', 'short PNG chunk', 'wrong PNG chunk', 'bad CRC',
                 'unexpected panel', 'bad PNG end', 'unexpected PNG trailer',
                 'unexpected image header', 'repeated frame', 'invalid report',
                 'non-monotonic report', 'wrong boot time', 'oversized diagnostic record',
                 'unexpected performance stream', 'nested diagnostic record', 'PNG scanlines differ',
                 'bad logical raster', 'partial record',
                 NO_UI_EXIT_SPACE)
        if isinstance(fault, OSError):
            code = f'OS error {fault.errno}'
        elif isinstance(fault, zlib.error):
            code = 'PNG compression'
        else:
            code = str(fault) if str(fault) in known else 'incomplete stream'
        if termination in ('deadline', 'EOF'):
            code += ' at '+termination
        elif isinstance(termination, OSError):
            code += f' at OS error {termination.errno}'
        if reader.png_end:
            code += f', pending PNG bytes={reader.png_end-len(reader.buf)}'
        super().__init__(f'{code}, frames={len(reader.files)} report={len(reader.report)} '
                         f'buffered={len(reader.buf)}')


def report_limit(workload, *, motion=False, ui=False, web=False, interactive=False, modem_jobs=False):
    if web or interactive or modem_jobs:
        return 131072
    # Match init.c. Settings carries the sheet trace, Upstart its job snapshots.
    return 65536 if workload or motion or ui else 49152


def interactive_report(hw):
    # Match the report buffer in init.c. A daily desktop streams the
    # larger reports even though it does not wait for a touch prompt.
    return hw.get('wcn_interactive', False) or wcn739.mobile_live(hw.get('wcn739'), hw.get('seconds'))


def modem_report(manifest):
    if 'upstart' not in manifest:
        return False
    import upstart
    # Late network jobs add two owners and four jobs to every initctl
    # snapshot. Keep the original 64 KiB bound for earlier offline images.
    return manifest['upstart'] in (*upstart.MODEM_MODES, *upstart.NETWORK_MODES)


def wide_ui_report(manifest):
    if manifest.get('mode') != 'ui-check' or any(manifest.get(key) for key in
            ('desktop_check', 'motion_check', 'apps_check', 'power_check')):
        return False
    probe = manifest.get('probe')
    if 'upstart' not in manifest:
        return probe in (None, 'wallpaper')
    # The eight-service build used 48 KiB. Later PR13_UPSTART images use 64 KiB.
    generation = manifest['upstart']
    if generation in ('recovery', 'policy-recovery', 'ohm-graphics', 'ohm-recovery', 'fifo-graphics', 'fifo-recovery', 'cell-graphics', 'cell-recovery', 'hal-graphics', 'hal-recovery'):
        return probe == 'keyboard'
    if generation in ('shell', 'policy', 'ohm', 'fifo', 'cell', 'hal'):
        return probe in ('history', 'media', 'keyboard', 'feedback')
    return (generation in ('system', 'desktop') and
            (probe in ('history', 'media') or (generation == 'desktop' and probe == 'keyboard')))


def check_ui_report_space(report, limit):
    # init.c appends whole lines with a trailing NUL. A complete USB record
    # can therefore lack the final lines even when every PNG arrived.
    marker = b'VIEWER_EXIT=finished\n'
    if (len(report) + len(marker) >= limit and b'\n'+marker not in report and
            b'\nEarly return:' not in report):
        raise ValueError(NO_UI_EXIT_SPACE)


class Capture:
    def __init__(self, run_id, out, panel=False, expected_utc=None, progress=None, journal=None,
                 performance_log=None, seconds=None, threads=False, workload=False, motion=False, trace=False, ui=False,
                 web=False, interactive=False, settings_check=False, bilinear=False, mobile=False, modem_jobs=False):
        require(re.fullmatch('HT6[0-9A-F]{10}', run_id), 'bad report ID')
        self.out = out
        require(not workload or (not panel and performance_log is not None), 'unexpected workload stream')
        require(not motion or (not panel and performance_log is None and not threads and not workload),
                'unexpected motion stream')
        require(not web or (panel and not any((trace, performance_log, motion, ui, workload))),
                'public browser capture requires a dedicated panel')
        require(not interactive or (panel and not any((web, trace, performance_log, motion, ui, workload))),
                'interactive WLAN requires a dedicated panel')
        require(not settings_check or interactive, 'WLAN settings check needs its own interactive station')
        self.settings_check = settings_check
        self.bilinear = bilinear
        self.frame_bytes = BILINEAR_BYTES_LIMIT if bilinear else FRAME_BYTES_LIMIT
        require(not mobile or panel and not any((web, interactive, trace, performance_log, motion, ui, workload)),
                'mobile browser requires a dedicated panel')
        self.mobile = mobile
        self.web = web
        self.report_limit = report_limit(workload, motion=motion, ui=ui, web=web, interactive=interactive,
                                         modem_jobs=modem_jobs)
        self.frame_limit = 2 if mobile else 4 if web else MOTION_FRAME_LIMIT if motion else FRAME_COUNT_LIMIT
        if settings_check:
            import wcn_ui
            self.frame_limit = len(wcn_ui.SHOTS)
        self.panel = panel
        self.expected_utc = expected_utc
        self.progress = progress
        self.journal = journal
        self.performance_log = performance_log
        if performance_log is not None:
            require(expected_utc is not None and seconds is not None, 'unpaired performance capture')
            self.samples = performance.Samples(run_id, expected_utc, seconds, threads=threads, retain=False)
        self.head = ('HARMATTAN-RAM '+run_id+'\n').encode()
        self.begin = ('---BEGIN '+run_id+'---\n').encode()
        self.end = ('---END '+run_id+'---\n').encode()
        self.png = re.compile(rb'---PNG '+run_id.encode()+rb' (\d{1,2}) (\d{2,7})---\n')
        require(not trace or not (panel or performance_log), 'unexpected UI trace mode')
        self.trace = trace
        self.header = re.compile(rb'---TRACE ([A-Za-z0-9]+) (\d+)---\n')
        self.run_id = run_id.encode()
        self.buf = bytearray()
        self.png_end = 0
        self.report = b''
        self.files = {}

    def add(self, data):
        self.buf.extend(data)
        require(len(self.buf) <= self.frame_bytes + 200000, 'oversized diagnostic record')
        # Once the header is validated the entire payload is opaque. Do not
        # rescan a multi-megabyte PNG for markers on every short serial read.
        if len(self.buf) < self.png_end:
            return
        self.png_end = 0
        while True:
            a = self.buf.find(self.begin)
            m = self.png.search(self.buf)
            p = self.buf.find(performance.MARK)
            trace = self.header.search(self.buf)
            if trace and (a < 0 or trace.start() < a) and (p < 0 or trace.start() < p) and (
                    not m or trace.start() < m.start()):
                require(self.trace and trace[1] == self.run_id and len(trace[2]) <= 6,
                        'unexpected UI trace')
                size = int(trace[2])
                require(4 <= size <= replay_trace.LIMIT and (size-4) % 24 == 0, 'invalid UI trace length')
                end = trace.end() + size
                if len(self.buf) < end:
                    return
                with (self.out/'trace.bin').open('xb') as stream:
                    stream.write(self.buf[trace.end():end])
                self.trace = False
                del self.buf[:end]
                continue
            if p >= 0 and (a < 0 or p < a) and (not m or p < m.start()):
                require(self.performance_log is not None, 'unexpected performance stream')
                stop = self.buf.find(b'\n', p)
                if stop < 0:
                    require(len(self.buf) - p < performance.LIMIT, 'oversized performance row')
                    return
                line = bytes(self.buf[p:stop+1])
                del self.buf[:stop+1]
                row = self.samples.add(line)
                self.performance_log.write(line)
                self.performance_log.flush()
                if len(self.samples.rows) == 2 or len(self.samples.rows) % 5 == 0:
                    message = 'PERF '+performance.describe(row)
                    top = self.samples.peak
                    if top:
                        message += f"  ·  top {top['role']}/{top['tid']} {top['thread_cpu_pct']}% of one CPU"
                    if self.progress:
                        self.progress(message)
                    else:
                        print(message, flush=True)
            elif m and (a < 0 or m.start() < a):
                index, n = int(m[1]), int(m[2])
                require(not self.panel or (self.settings_check and index == len(self.files) and
                        self.report.count(b'\nWCN_UI ready=1\n') == 1 and
                        self.report.count(b'\nWCN_DESK touch=1\n') == 1 and
                        b'\nCONTACT ' not in self.report and b'\nWCN_DAEMON failed=' not in self.report) or
                        (self.mobile and index == len(self.files) and
                        b'\nWCN739 stage=mobile\n' in self.report and b'\nMOBILE libconic\n' in self.report and
                        b'\nCONTACT ' not in self.report and b'\nBASEBAND data=stopped' not in self.report) or
                        (self.web and index == len(self.files) and
                        b'\nWCN_WEB ready=1\n' in self.report and b'\nWCN_STA connected=1\n' in self.report and
                        b'\nWCN_WEB open='+str(index//2+1).encode()+b'\n' in self.report),
                        'image in panel status stream')
                require(0 <= index < self.frame_limit and 57 < n <= self.frame_bytes,
                        'unexpected image header')
                if len(self.buf) < m.end()+n:
                    self.png_end = m.end()+n
                    return
                block = bytes(self.buf[m.end():m.end()+n])
                del self.buf[:m.end()+n]
                decode(block, bilinear=self.bilinear)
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
                require(self.begin not in rec and not self.png.search(rec) and not self.header.search(rec),
                        'nested diagnostic record')
                del self.buf[:b+len(self.end)]
                require(rec.startswith(self.head) and len(rec) < self.report_limit and b'\0' not in rec,
                        'invalid report')
                require(rec.startswith(self.report), 'non-monotonic report')
                if self.expected_utc is not None:
                    times = re.findall(rb'^CLOCK source=host sample=(\d+) realtime=\d+$', rec, re.M)
                    require(times == [str(self.expected_utc).encode('ascii')], 'wrong boot time')
                if rec != self.report:
                    if self.journal:
                        self.journal.append(self.report, rec)
                    for line in rec[len(self.report):].decode('utf-8', 'replace').splitlines():
                        if self.progress:
                            self.progress(line)
                            continue
                        if line.startswith(('POWER ', 'SUPPLY ', 'CORE=', 'SESSION_BUS=', 'Early return:',
                                            'IDLE ', 'END ', 'REPLAY failure ', 'VIEWER_EXIT=', 'EXIT ',
                                            'VIBRA ', 'FEEDBACK ')) or (
                            self.panel and line.startswith(('PANEL_REPORT ', 'DISPLAY_', 'DRM', 'PRESENT ',
                                                            'CONTACT ', 'KMS ', 'DISPLAY ', 'INPUT ',
                                                            'BRIGHTNESS ', 'REFRESH ', 'WAKE_KEY ',
                                                            'HARDWARE ', 'PACK ', 'AUDIO ', 'GPU ',
                                                            'LOCK ', 'STANDBY ',
                                                            'LIGHT ', 'CONTROLS ', 'STORAGE ', 'PSTORE ',
                                                            'WIFI ', 'WIFI_TEST ', 'WLAN ', 'WLAN_TEST ',
                                                            'USB_NET ', 'DSP ', 'SENSOR ',
                                                            'MODEM ', 'MODEM_TEST ', 'RADIO_LOG ', 'RADIO_WINDOW ', 'DRIVER ',
                                                            'WAKE_REQUEST ', 'DCS phase='))):
                            print(line, flush=True)
                    self.report = rec
            else:
                del self.buf[:-96]
                return


class Sender:
    """Send only the checked byte stream once, after a matching, fresh panel report."""
    def __init__(self, manifest, wire, expected_utc, *, host_mode=None):
        import hardware
        self.sent = 0
        self.wire = wire
        require(host_mode == hardware.launch_mode(manifest) and (not host_mode or wire is not None),
                'missing or misplaced host power authorization')
        if wire is not None:
            extra = manifest['hardware']
            require('embedded' not in extra, 'standalone image is not a USB transfer')
            self.ready = (f'\nHARDWARE session={extra["seconds"]} wifi={int(extra["wifi"])}'
                          '\nPACK ready\n').encode('ascii')
            if host_mode in wcn739.POWER_LAUNCHES:
                self.ready += ('WCN739 stage='+extra['wcn739']+'\n').encode('ascii')
                if wcn739.mobile_live(extra['wcn739'], extra['seconds']):
                    self.ready += b'MOBILE_DESK ready=1\n'
                if extra.get('wcn_web'):
                    self.ready += b'WCN_WEB ready=1\n'
                if extra.get('wcn_interactive'):
                    self.ready += b'WCN_DESK ready=1\n'
                    if extra.get('wcn_settings_check'):
                        self.ready += b'WCN_UI ready=1\n'
            if host_mode == 'wcn-preflight':
                self.ready += b'MODEM_TEST mode=preflight\nWCN739 stage=preflight\n'
            if host_mode == 'ui-check':
                self.ready += b'UI_CHECK isolated=1\n'
            if wcn739.rehearsal(extra):
                self.ready += ('WCN739 stage='+extra['wcn739']+'\n').encode('ascii')
            if host_mode == 'driver-desk':
                self.ready += b'DRIVER_DESK paired=1\n'
            check = hardware.modem_mode(extra)
            if check:
                self.ready += ('MODEM_TEST mode='+check+'\n').encode('ascii')
            if hardware.driver_mode(extra):
                self.ready += b'WLAN_TEST driver=1\n'
            if hardware.guarded_scan(extra):
                self.ready += b'WIFI_TEST passive=1 guarded=1\n'
            if hardware.guarded_connection(extra):
                self.ready += b'WIFI_TEST connection=1 guarded=1 events=2\n'
            if extra.get('usb_network'):
                require(not extra['wifi'] and 'rom' not in extra, 'mixed USB network transfer')
                self.ready += b'USB_NET mode=manual\n'
            desc = extra.get('rom', extra)
            if 'rom' in extra:
                require(desc['source'] == 'usb', 'partition payload cannot be sent')
                self.ready += b'ROM rehearsal\n'
            require(manifest['mode'] == ('ui-check' if host_mode == 'ui-check' else 'panel')
                    and expected_utc is not None and
                    len(wire) == desc['bytes'] and sha(wire) == desc['sha256'],
                    'unexpected transfer')
            if 'layer_bytes' in desc:
                # Authenticate the complete ROM first. Send its two streams at
                # the same loader boundaries as the normal paired RAM session.
                import rom
                layer = manifest['pr13_layer']
                split = rom.envelope_bytes(extra['bytes'])
                require(layer['bytes'] == desc['layer_bytes'] and layer['sha256'] == desc['layer_sha256'] and
                        sha(memoryview(wire)[split:split+layer['bytes']]) == layer['sha256'],
                        'unexpected USB ROM layer')
                self.wire = wire[:split]

    def pending(self, record):
        return (self.wire is not None and self.sent < len(self.wire) and
                record.count(self.ready) == 1 and
                record.count(b'\nWCN739 ') == int(b'WCN739 stage=' in self.ready) and
                record.count(b'\nMOBILE_DESK ') == int(b'MOBILE_DESK ready=1' in self.ready) and
                record.count(b'\nWCN_DESK ') == int(b'WCN_DESK ready=1' in self.ready) and
                record.count(b'\nWCN_UI ') == int(b'WCN_UI ready=1' in self.ready) and
                record.count(b'\nWCN_WEB ') == int(b'WCN_WEB ready=1' in self.ready) and
                record.count(b'\nDRIVER_DESK ') == int(b'DRIVER_DESK paired=1' in self.ready) and
                record.count(b'\nUI_CHECK ') == int(b'UI_CHECK isolated=1' in self.ready) and
                record.count(b'\nMODEM_TEST ') == int(b'MODEM_TEST mode=' in self.ready) and
                record.count(b'\nWLAN_TEST ') == int(b'WLAN_TEST driver=1' in self.ready) and
                record.count(b'\nWIFI_TEST ') == int(b'\nWIFI_TEST ' in self.ready) and
                record.count(b'\nUSB_NET mode=') == int(b'USB_NET mode=manual' in self.ready) and
                b'\nPACK result=' not in record and
                b'\nEarly return:' not in record)

    def write(self, fd):
        count = os.write(fd, memoryview(self.wire)[self.sent:self.sent+65536])
        require(count > 0, 'hardware transfer stalled')
        self.sent += count


class Dial:
    """Single private destination, separate from the pinned hardware pack."""
    def __init__(self, digits):
        require(re.fullmatch(r'1[3-9][0-9]{9}', digits), 'expected one mainland mobile number')
        self.frame = b'D'+digits.encode('ascii')

    def pending(self, record):
        return bool(self.frame) and b'\nBASEBAND online=accepted\n' in record and b'\nEarly return:' not in record

    def write(self, fd):
        count = os.write(fd, self.frame)
        require(count > 0, 'destination transfer stalled')
        self.frame = self.frame[count:]


class Pickup:
    """Forward a manual answer for this offer only. Never pre-arm a call."""
    def __init__(self, out):
        self.out = out
        self.frame = None
        self.deferred = False

    def pending(self, record):
        if self.frame is not None:
            return bool(self.frame)
        if not self.deferred and b'\nPHONE stage=listen\n' in record and b'\nPHONE offer=' not in record:
            try:
                (self.out/'defer-ui').rmdir()
            except FileNotFoundError:
                pass
            else:
                self.frame = b'W'
                self.deferred = True
                return True
        offers = re.findall(rb'^PHONE offer=([0-9a-f]{16})\n', record, re.M)
        if (len(offers) != 1 or b'\nPHONE stage=listen\n' not in record or
                re.findall(rb'^VOICE state=(.*)$', record, re.M) != [b'incoming mode=lte type=ip'] or
                any(event in record for event in (b'\nVOICE idle=after', b'\nPHONE stage=answer',
                                                  b'\nPHONE stage=release', b'\nEarly return:'))):
            return False
        # mkdir is the local operator action. The nonce belongs to the current
        # live capture. No number, message, or other command can be sent.
        token = offers[0].decode()
        actions = [('answer-', b'A'), ('answer-acoustic-', b'P'), ('answer-repeat-', b'R'),
                   ('answer-cues-', b'C')]
        if self.deferred and b'\nPHONE stage=deferred\n' in record:
            actions.append(('answer-acoustic-if-exited-', b'F'))
        for prefix, action in actions:
            try:
                (self.out/(prefix+token)).rmdir()
            except FileNotFoundError:
                continue
            self.frame = action+bytes.fromhex(token)
            return True
        return False

    def write(self, fd):
        sent = os.write(fd, self.frame)
        require(sent > 0, 'answer transfer stalled')
        self.frame = None if self.frame == b'W' else self.frame[sent:]


def hardware_ending(report, *, info=None):
    """An acknowledged request or an unplugged serial port is not successful completion."""
    endings = re.findall(rb'^Early return: (.*)$', report, re.M)
    ends = re.findall(rb'^END (.*)$', report, re.M)
    require(re.findall(rb'^PACK result=(.*)$', report, re.M) == [b'0'] and
            not re.search(rb'^EXIT hardware=', report, re.M), 'incomplete payload or failed hardware service')
    if info and info.get('wifi_connection_only'):
        from hardware import check_connection_report, guarded_connection
        require(guarded_connection(info), 'invalid connection session')
        check_connection_report(report.decode('utf-8', errors='replace'))
    elif info and info.get('wifi_driver_only'):
        from hardware import check_driver_report, driver_mode
        require(driver_mode(info), 'invalid driver session')
        check_driver_report(report.decode('utf-8', errors='replace'))
    elif info and info.get('wifi_scan_only'):
        from hardware import check_scan_report, scan_mode, guarded_scan
        require(scan_mode(info) and not endings, 'scan ended early')
        check_scan_report(report.decode('utf-8', errors='replace'), guarded=guarded_scan(info))
    elif info and info.get('manual_wifi'):
        # A normal display exit (or Power) cannot clear a failed modem attempt.
        from hardware import check_radio_start
        check_radio_start(report.decode('utf-8', errors='replace'), ipa=info.get('modem_ipa', False))
    if info and info.get('modem_check'):
        from hardware import check_modem_report
        check_modem_report(report.decode('utf-8', errors='replace'), info['modem_check'], info['seconds'],
                           measured=info.get('host_recheck'))
        require(not endings, 'modem check ended early')
    if endings == [b'power key'] and not ends:
        require(not re.search(rb'^(?:EXIT bridge=|VIEWER_EXIT=|GPU completed=|GPU display_error=)',
                              report, re.M), 'conflicting power and bridge exit records')
        return 'power key'
    require(not endings and report.count(b'\nVIEWER_EXIT=finished\n') == 1 and
            re.findall(rb'^EXIT bridge=(.*)$', report, re.M) == [b'0'] and
            len(ends) == 1 and re.fullmatch(rb'status=0 updates=[1-9]\d* touch=\d+ swipes=\d+ '
                                           rb'cancelled=\d+ errors=0', ends[0]) and
            len(re.findall(rb'^GPU completed=\d+ dispatch_ms=\d+ fallback=[01]$', report, re.M)) == 1,
            'incomplete or abnormal hardware session, do not retry automatically')
    return 'completed'


def listen(manifest, out, timeout=160, *, expected_utc=None, progress=None, wire=None, host_mode=None,
           trials=None, live_key=None, companion=None, station=None, target=None, layer=None):
    require(('pr13_layer' in manifest) == (layer is not None) and
            (layer is None or (wire is not None and expected_utc and
                               host_mode in (None, 'ui-check', 'wcn-daily') and
                               not any((trials, live_key, companion, station, target)))),
            'unexpected retail layer transfer')
    if layer is not None:
        import pr13_layer
        pr13_layer.check_mode(manifest)
    host_work.durable(out)
    require((target is not None) == (host_mode == 'wcn-phone') and
            (target is None or (wire is not None and wcn739.paired_stage(manifest.get('hardware') or {}) == 'phone'
                                 and not any((live_key, trials, companion, station)))), 'unexpected phone transfer')
    require((station is not None) == (host_mode == 'wcn-station') and
            (station is None or (wire is not None and wcn739.paired_stage(manifest.get('hardware') or {}) == 'station'
                                 and not any((live_key, trials, companion)))), 'unexpected station transfer')
    require((companion is not None) == ('companion' in manifest), 'unexpected companion receiver')
    require((live_key is not None) == ('live_session' in manifest), 'missing or unexpected live key')
    live = None
    if live_key is not None:
        import live_session
        desk = manifest['live_session']['mode'] == 'desk'
        require(host_mode == ('driver-desk' if desk else 'ui-check') and trials is None and
                wire is not None and manifest.get('probe') == (None if desk else 'launch'),
                'unpaired live transport')
        live = live_session.Exchange(manifest['live_session'], live_key, out)
    device = manifest['usb_id']
    require(re.fullmatch('HT6[0-9A-F]{10}', device) and device != manifest['run_id'], 'USB ID')
    sender = Sender(manifest, wire, expected_utc, host_mode=host_mode)
    wire = sender.wire  # The verified lower has its own request and sender.
    require((trials is not None) == ('hot_time' in manifest), 'missing or unexpected RAM clock trials')
    if trials is not None:
        import hot_time
        hot = hot_time.Trials(manifest, trials)
    fd = None
    reader = None
    files = ExitStack()
    start = time.monotonic()
    stop = start+timeout
    termination = 'deadline'
    draining_png = False
    try:
        perf = files.enter_context((out/'performance.txt').open('xb')) if manifest.get('performance') else None
        hw = manifest.get('hardware') or {}
        pickup = (Pickup(out) if host_mode == 'wcn-incoming' and wire is not None and
                  wcn739.paired_stage(hw) == 'incoming' else None)
        mobile_live = wcn739.mobile_live(hw.get('wcn739'), hw.get('seconds'))
        waiting_for_touch = hw.get('wcn_interactive', False) or (mobile_live and hw.get('wcn739') != 'daily')
        reader = Capture(manifest['run_id'], out, panel=manifest.get('mode') == 'panel',
                         bilinear=manifest.get('bilinear', False),
                         expected_utc=expected_utc, progress=progress, performance_log=perf,
                         trace='trace_version' in manifest,
                         workload=manifest.get('workload'), motion=manifest.get('motion_check'),
                         ui=wide_ui_report(manifest), web=(manifest.get('hardware') or {}).get('wcn_web'),
                         interactive=interactive_report(hw), modem_jobs=modem_report(manifest),
                         mobile=hw.get('wcn739') == 'mobile' and not mobile_live,
                         settings_check=(manifest.get('hardware') or {}).get('wcn_settings_check'),
                         seconds=(manifest.get('hardware') or {}).get('seconds'), threads=manifest.get('threads'))
        if wire is not None and expected_utc is not None and (
                wcn739.paired_stage(manifest['hardware']) or manifest['hardware'].get('modem_check') or manifest['hardware'].get('wifi_driver_only') or
                manifest['hardware'].get('scan_recheck') or manifest['hardware'].get('wifi_connection_only')):
            reader.journal = RadioJournal(out, files)
        while time.monotonic() < stop:
            if fd is None:
                if time.monotonic() - start > 65:
                    break
                if companion is not None:
                    candidates = companion.find_status(device)
                else:
                    tree = subprocess.check_output(['/usr/sbin/ioreg', '-p', 'IOService', '-r',
                         '-c', 'IOUSBHostDevice', '-l', '-w0', '-d', '12'],
                         text=True, errors='replace', timeout=5)
                    candidates = set(ports(tree, device))
                require(len(candidates) <= 1, 'ambiguous USB status interface')
                if not candidates:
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
                transfer = hot if trials is not None and sender.sent == len(wire) else sender
                if layer is not None and sender.sent == len(wire):
                    transfer = layer
                if station is not None and sender.sent == len(wire):
                    transfer = station
                if target and sender.sent == len(wire):
                    transfer = target
                if pickup and sender.sent == len(wire):
                    transfer = pickup
                if live and sender.sent == len(wire):
                    transfer = live
                pending = transfer.pending(reader.report)
                # Drain queued fragments of a length-checked PNG on the
                # nonblocking port. Poll again on EAGAIN or any pending write.
                if draining_png and not pending:
                    read, write = True, False
                else:
                    read, write, _ = select.select([fd], [fd] if pending else [], [],
                                                   .025 if live and live.nonce and not live.closed else 1)
                if write:
                    # A full host-to-board queue must not starve a pending
                    # report on the other direction of the same ACM port.
                    try:
                        transfer.write(fd)
                    except BlockingIOError:
                        pass
                if not read:
                    continue
                data = os.read(fd, 16384)
            except BlockingIOError:
                draining_png = False
                continue
            except OSError as exc:
                termination = exc
                break
            if not data:
                termination = 'EOF'
                break
            try:
                reader.add(data)
                draining_png = bool(reader.png_end) and host_mode == 'ui-check'
                if waiting_for_touch and mobile_live and b'\nMOBILE libconic\n' in reader.report:
                    print('China Mobile connected. Touch is now available.', flush=True)
                    waiting_for_touch = False
                if waiting_for_touch and b'\nWCN_DESK touch=1\n' in reader.report:
                    print('Wi-Fi connected. Keep hands off during the Settings replay.' if reader.settings_check
                          else 'Wi-Fi connected. Touch is now available.', flush=True)
                    waiting_for_touch = False
                if companion is not None and sender.sent == len(wire):
                    companion.observe(reader.report)
            except (ValueError, OSError, zlib.error) as error:
                if manifest.get('mode') == 'ui-check':
                    raise CaptureError(error, reader) from error
                raise
    finally:
        files.close()
        if fd is not None:
            os.close(fd)
        if reader is not None and reader.report:
            if not reader.journal:
                with (out/'report.txt').open('xb') as f:
                    f.write(reader.report)
            with (out/'frames.json').open('x') as f:
                f.write(json.dumps(reader.files, indent=2)+'\n')
            if 'trace_version' in manifest:
                replay_trace.save(out)
    require(reader.report, 'no report with matching ID')
    if layer is not None:
        import pr13_layer
        require(layer.sent == layer.length, 'incomplete retail layer transfer')
        pr13_layer.receipt(reader.report.decode(errors='replace'), manifest)
    if wire is not None:
        require(sender.sent == len(wire) and b'\nPACK result=0\n' in reader.report,
                'no verified RAM extension receipt')
        if station is not None:
            require(station.sent == len(station.frame) and b'\nWCN_STA iap=1\n' in reader.report,
                    'missing original IAP receipt')
        if live:
            require(live.closed, 'missing live close receipt')
        if trials is not None:
            require(hot.sent == len(trials) and b'\nHOT loaded=' in reader.report, 'missing RAM clock receipt')
        if (reader.web or reader.mobile or reader.settings_check or manifest.get('mode') == 'ui-check') and (reader.begin in reader.buf or
                reader.png.search(reader.buf) or reader.header.search(reader.buf)):
            raise CaptureError(ValueError('partial record'), reader, termination=termination)
        try:
            if manifest.get('mode') == 'ui-check':
                check_ui_report_space(reader.report, reader.report_limit)
            ending = hardware_ending(reader.report, info=manifest['hardware'])
        except ValueError as error:
            if manifest.get('mode') == 'ui-check':
                raise CaptureError(error, reader) from error
            raise
        if ending == 'completed' and reader.performance_log is not None:
            reader.samples.check_receipt(reader.report.decode('utf-8', 'replace'))
        print('Hardware session ended:', ending)
    if not progress:
        print('Received', len(reader.report), 'bytes and', len(reader.files), 'images')


def main():
    from verify import check_build
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('build', type=Path)
    ap.add_argument('--out', type=Path, required=True, help='new private folder for this run')
    args = ap.parse_args()
    os.umask(0o077)
    host_work.durable(args.build, args.out)
    meta = check_build(args.build)
    require(meta['mode'] in ('diagnostic', 'panel'), 'regular interactive images have no USB interface')
    require(not meta.get('hardware'), 'hardware builds require paired_boot.py with --panel-status')
    require(Path('/usr/sbin/ioreg').is_file(), 'this receiver needs macOS IOKit')
    args.out.mkdir(parents=True, exist_ok=False)
    timeout = 5580 if meta['wait_on_usb'] else 185 if meta['mode'] == 'panel' else 160
    print('Listening for', meta['run_id'], 'for up to', timeout, 'seconds', flush=True)
    listen(meta, args.out, timeout)


if __name__ == '__main__':
    main()
