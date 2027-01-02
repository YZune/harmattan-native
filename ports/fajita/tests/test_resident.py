"""No live phone, raw device, privileged operation, or guest media."""
import io
import os
from pathlib import Path
import re
import struct
import zlib
import subprocess
import sys
import tempfile
import unittest
from replay_script import script
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SRC), str(SRC/'tests')]
import hardware
from image import Tree, sha
import power_replay
import rescue
import resident
import retail_ui
import wcn739
from test_boot_gpt import disk


class Resident(unittest.TestCase):
    def test_accepted_a_backup_requires_both_full_retry_counts(self):
        self.assertEqual(rescue.backup_attribute(rescue.INITIAL), 63)
        self.assertEqual(rescue.backup_attribute(rescue.RESIDENT), 127)
        for key, value in [('current-slot', 'b'), ('slot-successful:b', 'yes'),
                           ('slot-retry-count:a', '6'), ('slot-retry-count:b', '6')]:
            with self.assertRaises(ValueError):
                rescue.backup_attribute(rescue.RESIDENT | {key: value})

    def test_confirmation_timing_and_power_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp)/'menu'
            subprocess.run([os.getenv('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                            SRC/'tests/resident.c', '-o', binary], check=True)
            subprocess.run([binary], check=True)

    def test_scrolled_launcher_checks_shifted_home_and_power_cell(self):
        import hashlib
        cell = power_replay.POWER_CELL
        x, y, width, height = cell
        offset = power_replay.launcher_grid.BOTTOM_SCROLL
        top = y - offset
        self.assertEqual((x, top), (354, 712))
        visible = 854 - top
        home = bytearray(480*854*3)
        for row in range(36, 854):
            line = hashlib.sha256(str(row).encode()).digest()
            home[row*1440:(row+1)*1440] = (line * 45)[:1440]
        scrolled = bytearray(480*854*3)
        for row in range(36, 854 - offset):
            scrolled[row*1440:(row+1)*1440] = home[(row+offset)*1440:(row+offset+1)*1440]
        for i, factor in enumerate(retail_ui.TOP_SHADE):
            row = 36 + i
            scrolled[row*1440:(row+1)*1440] = bytes(
                (p*factor + 127)//255 for p in scrolled[row*1440:(row+1)*1440])
        for row in range(854 - offset, 854):
            line = hashlib.sha256(('strip'+str(row)).encode()).digest()
            scrolled[row*1440:(row+1)*1440] = (line * 45)[:1440]
        for row in range(top, 854):
            start = (row*480+x)*3
            scrolled[start:start+width*3] = bytes(((row + c) % 251 for c in range(width*3)))
        tile = power_replay.shell.crop(scrolled, x, top, x+width, 854)
        actual = retail_ui.home_clean(power_replay.mask_power(scrolled, top, visible, cell), scroll=offset)
        strip = actual[(854-offset)*1440:]
        with patch.multiple(power_replay, POWER_TILE=sha(tile), RETAIL_STRIP=sha(strip)):
            power_replay.check_retail_scroll(bytes(scrolled), bytes(home))
            changed = bytearray(scrolled)
            changed[(480*800+x+2)*3] ^= 1
            self.assertRaises(ValueError, power_replay.check_retail_scroll, changed, home)
            changed = bytearray(scrolled)
            changed[(480*100+10)*3] ^= 1
            with self.assertRaises(ValueError):
                power_replay.check_retail_scroll(bytes(changed), bytes(home))
            changed = bytearray(scrolled)
            changed[36*1440+10*3] ^= 1
            with self.assertRaises(ValueError):
                power_replay.check_retail_scroll(bytes(changed), bytes(home))
            changed = bytearray(scrolled)
            changed[(480*800+150)*3] ^= 1
            with self.assertRaises(ValueError):
                power_replay.check_retail_scroll(bytes(changed), bytes(home))
            changed_home = bytearray(home)
            changed_home[(offset+100)*1440+10*3] ^= 1
            with self.assertRaises(ValueError):
                power_replay.check_retail_scroll(bytes(scrolled), bytes(changed_home))

    def test_ui_build_pairs(self):
        info = dict(bytes=20, sha256='b'*64, seconds=150, wifi=False, retail_ui=True, mcompositor=True,
                    desktop=True, resident=True, rom=dict(source='usb'))
        base = dict(pr13_overlay=dict(boot_files=1), page_flip=True, card_cache=True, card_filter=True, card_worker=True,
                    mode='panel', ams641rw=True, organiser=True, keyboard=True, system_ui=True, chinese=True)
        candidate = base | dict(mode='standalone', hardware=info | dict(rom=dict(source='partition')))
        replay = base | dict(mode='ui-check', power_check=True, hardware=info)
        self.assertFalse(wcn739.rehearsal(info))
        self.assertTrue(wcn739.rehearsal(info | dict(wcn739='daily')))
        self.assertFalse(wcn739.rehearsal(candidate['hardware'] | dict(wcn739='daily')))
        self.assertEqual(hardware.launch_mode(replay), 'ui-check')
        powered = replay | dict(feedback=True)
        self.assertTrue(retail_ui.mode(powered) and retail_ui.feedback.enabled(powered))
        self.assertEqual(hardware.launch_mode(powered), 'ui-check')
        for invalid in (dict(feedback=False), dict(feedback_test=True), dict(probe='feedback'),
                        dict(power_check=False), dict(motion_check=True), dict(live_session={})):
            with self.assertRaises(ValueError):
                retail_ui.mode(powered | invalid)
        self.assertTrue(retail_ui.mode(candidate))
        with self.assertRaisesRegex(ValueError, 'OverlayFS'):
            retail_ui.mode({k: v for k, v in candidate.items() if k != 'pr13_overlay'})
        self.assertTrue(retail_ui.mode(base | dict(hardware=info)))
        for item in (candidate, replay):
            with self.assertRaises(ValueError):
                retail_ui.mode(item | dict(hardware=item['hardware'] | dict(startup_muted=True)))
        for item in (candidate | dict(hardware=info), replay | dict(mode='standalone'),
                     replay | dict(performance=True), replay | dict(power_check=False),
                     replay | dict(ui_check=True, desktop_check=True), candidate | dict(power_check=True),
                     *(replay | dict(hardware=info | {k: v}) for k, v in
                       (('wifi', True), ('desktop', False), ('rom', {}), ('resident', 1), ('modem_check', 'power')))):
            with self.assertRaises(ValueError):
                retail_ui.mode(item)
        steps = script(SRC, 'power_check.h')
        self.assertEqual(re.findall(r'SNAP\(\d+, (\w+)\)', steps), power_replay.SHOTS)
        self.assertEqual(re.findall(r'GLIDE, "(\w+)"', steps), ['lock', 'scroll', 'scroll_back', 'home'])
        for chinese in (True, False):
            entry = resident.launcher(chinese)
            self.assertIn(b'Exec=/usr/bin/fajita-power --show\n', entry)
            self.assertNotIn(b'reboot', entry)
        self.assertTrue(resident.icon().startswith(b'\x89PNG\r\n\x1a\n'))

    def test_rejects_persistent_mydocs_markers_in_init_and_menu(self):
        meta = dict(hardware=dict(resident=True), pr13_overlay=dict(boot_files=1))
        for path in ('init', resident.PROGRAM):
            tree = Tree()
            for name in ('init', resident.PROGRAM, 'bin/xbridge'):
                tree.file(name, b'/run/mydocs-persistent' if path == name else b'')
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'MyDocs mount'):
                resident.verify(tree, meta)

    def test_power_order_uses_readback_intervals_not_serial_delivery(self):
        def key(start, duration=200, indication=''):
            return (f'POWER_EDGE down=1 ms={start}\n{indication}'
                    f'POWER_EDGE down=0 ms={start+duration}\n')

        mode = 'Heartbeat pid=13\n'+''.join(key(2000*i) for i in range(1, 5))
        mode += key(20000, 2400)+key(24000)
        mode += key(28000, 2400, 'MODE shutdown=dsme pid=13 ms=29575 held=1\n')
        samples = dict(locked_again=19000, locked_pressed=21000, locked_held=22000,
                       standby=23600, after_key=25000, back_home=27000, holding=29000,
                       shutdown=30100, logo=30750, blank=31800, end=34500)
        frames = ''
        for i, label in enumerate(power_replay.SHOTS, 1):
            start = samples.get(label, i*1000)
            frames += f'WM power_frame={label} start={start} end={start+30}\n'
        self.assertEqual(power_replay.check_power_timing(mode+frames), 1575)
        # USB delivery used to stall the key dispatcher. Reject a delayed
        # press even if the release was delayed by exactly as much.
        for down, up in ((20700, 23100), (20000, 23052)):
            with self.assertRaises(ValueError):
                power_replay.check_power_timing(mode.replace(key(20000, 2400), key(down, up-down))+frames)
        for changed in (frames+frames, frames.replace('locked_held', 'wrong'),
                        frames.replace('start=22000', 'start=21499'), frames.replace('end=22030', 'end=22401'),
                        frames.replace('end=29030', 'end=29576'), frames.replace('start=30100', 'start=29574'),
                        frames.replace('end=30130', 'end=30401'), frames.replace('start=30750', 'start=30399')):
            with self.assertRaises(ValueError):
                power_replay.check_power_timing(mode+changed)

    def test_paired_gpt_receipt(self):
        with tempfile.TemporaryFile() as f:
            p = rescue.PAGE
            disk(f, p, n=96)
            f.seek(p)
            header = f.read(p)
            entries = f.read(96*128)
            f.seek(-p, 2)
            data = header + f.read(p) + entries
        self.assertEqual(rescue.boot_table(data), {'boot_a': 1, 'boot_b': 2})
        for bad in (data[:-1], data+bytes(1), data[:p]+header+entries, data[:2*p]+bytes(len(entries))):
            with self.assertRaises(ValueError):
                rescue.boot_table(bad)

    def test_private_readback(self):
        class Stream(io.BytesIO):
            def send(self, data):
                if data != b'\3':
                    self.last = struct.unpack('<I', data)[0]

            def receive(self, n):
                b = self.read(n)
                if len(b) != n:
                    raise ValueError('short')
                return b

        data = b'*'*rescue.CHUNK + bytes(rescue.CHUNK) + b'\xff'*rescue.CHUNK
        block = data[:rescue.CHUNK]
        sample = (struct.pack('<III', 0, 1, zlib.crc32(block)) + block +
                  struct.pack('<III', 1, 0, 0) + struct.pack('<III', 2, 2, 0) + sha(data).encode())
        previous = os.umask(0o077)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/'backup'
                self.assertEqual(rescue.copy_image(Stream(sample), path, len(data)), sha(data))
                self.assertEqual(data, path.read_bytes())
                with self.assertRaises(FileExistsError):
                    rescue.copy_image(Stream(sample), path, len(data))
                for i, bad in enumerate((b'\2', b'\1'+sample[1:], sample[:12]+b'X'+sample[13:],
                                         sample[:-1], sample[:-64]+b'0'*64)):
                    with self.assertRaises(ValueError):
                        rescue.copy_image(Stream(bad), Path(tmp)/str(i), len(data))
                path.chmod(0o644)
                with self.assertRaises(ValueError):
                    rescue.private_file(path, len(data))
        finally:
            os.umask(previous)
