"""Counter-only review of retained records. Never mount or contact a real device."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

import paired_boot
import verify
from test_modem_checks import assert_retired_boot, target


class CrashReview(unittest.TestCase):
    def test_only_counters_leave_the_classifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root/'review'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            SRC/'tests/crash_review.c', '-o', exe], check=True)

            def read():
                output = subprocess.check_output([exe], cwd=root, text=True)
                self.assertNotIn('PRIVATE', output)
                self.assertNotIn('1700000000', output)
                return verify.check_crash_review(output)

            self.assertEqual(read(), dict(records={}, unreadable=0))
            logs = {
                'console-ramoops-0': (b'Kernel command line: PRIVATE HARMATTAN_UTC=1700000000\n'
                                      b'Modules linked in: ath10k PRIVATE\n'
                                      b'ath10k_snoc: failed to download board data file PRIVATE\x00'
                                      b'4080000.remoteproc: fatal error received PRIVATE\n'),
                'dmesg-ramoops-0': (b'Kernel panic PRIVATE\narm-smmu: Unhandled context fault\n'
                                     b'PID: 1 Comm: init PRIVATE\nspmi_haptics_probe+0x80\n'
                                     b'pmic_arb_read_cmd PRIVATE\nvibra_stop+0x18 [fajita_vibra]\n'
                                     b'input_ff_flush+0x88\nevdev_release+0x14 PRIVATE\n'),
                'dmesg-ramoops-1': b'Kernel command line: HARMATTAN_UTC=17000000001\nmodem crash PRIVATE\n',
                'dmesg-ramoops-2': b'x'*(260*1024 + 1),
                'pmsg-ramoops-0': b'PRIVATE Kernel panic\n',
                'dmesg-efi-0': b'PRIVATE Oops:\n',
            }
            for name, content in logs.items():
                (root/name).write_bytes(content)
            (root/'dmesg-ramoops-3').symlink_to(root/'pmsg-ramoops-0')
            result = read()
            self.assertEqual(result['unreadable'], 2)
            records = result['records']
            self.assertEqual(set(records), {'console-0', 'dmesg-0', 'dmesg-1'})
            self.assertEqual(records['console-0']['clock'], 'matched')
            self.assertEqual(records['console-0']['categories']['wifi'], dict(lines=1, error_lines=1))
            self.assertEqual(set(records['console-0']['categories']), {'wifi', 'board', 'modem', 'remote'})
            self.assertEqual(records['dmesg-0']['clock'], 'unknown')
            self.assertEqual(set(records['dmesg-0']['categories']),
                             {'panic', 'smmu', 'pidone', 'haptics', 'spmi', 'vibraprobe',
                              'vibrastop', 'forcefeedback', 'evdev'})
            self.assertEqual(records['dmesg-1']['clock'], 'different')
            self.assertFalse(records['dmesg-1']['categories'])
            self.assertEqual(logs, {name: (root/name).read_bytes() for name in logs})

    def test_inconsistent_or_unexpected_records_fail(self):
        text = ('PSTORE record=console index=0 clock=matched lines=1\n'
                'PSTORE category=wifi count=1 errors=1\n'
                'PSTORE mounted=1 opened=1 records=1 errors=0 detached=1\n')
        for bad in (text+text, text+'PSTORE name=private\n', text+'MODEM deferred=1\n',
                    text.replace('wifi', 'private'), text.replace('matched', 'different'),
                    text.replace('count=1', 'count=2'), text.replace('records=1', 'records=0'),
                    text.replace('detached=1', 'detached=0')):
            with self.assertRaises(ValueError):
                verify.check_crash_review(bad)

    def test_historical_review_pairing_and_retired_boot(self):
        meta, profile = target('preflight')
        del meta['hardware'], profile['modem_check'], profile['hardware_sha256']
        meta['crash_review_utc'] = profile['crash_review_utc'] = 1700000000
        paired_boot.check_target(profile, meta, panel=True)
        for change in (dict(crash_review_utc=1700000001), dict(manual_wifi=True),
                       dict(wifi_calibration_readonly=True), dict(hardware_sha256='b'*64)):
            with self.assertRaises(ValueError):
                paired_boot.check_target(profile | change, meta, panel=True)
        with self.assertRaises(ValueError):
            paired_boot.check_target(profile, meta | dict(hardware=target('power')[0]['hardware']), panel=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'boot.img').write_bytes(b'test')
            phone = paired_boot.PairedPhone(profile, Path(sys.executable))
            before = {p for p in root.rglob('*')}
            assert_retired_boot(self, phone, root, meta, panel_out=root/'status')
            self.assertFalse((root/'status').exists())
            self.assertFalse((root/'review-requested').exists())
            self.assertEqual({p for p in root.rglob('*')}, before)
            # Simulate the old consumed review receipt: replay must still be refused.
            (root/'review-requested').write_text(meta['sha256']+'\n')
            assert_retired_boot(self, phone, root, meta, panel_out=root/'second')
            self.assertEqual((root/'review-requested').read_text(), meta['sha256']+'\n')
            self.assertFalse((root/'second').exists())
            self.assertEqual({p for p in root.rglob('*')}, before | {root/'review-requested'})
