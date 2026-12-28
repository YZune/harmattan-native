"""Exercise the return monitor without a real ADB server or phone."""
from unittest import TestCase
from unittest.mock import Mock, patch
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import adb_return

HEADER = 'List of devices attached\n'
USB = {'USB Serial Number': 'example', 'locationID': 10}
ONLINE = HEADER + 'example device usb:1 product:PJE110 model:PJE110 device:OP5CF9L1 transport_id:4\n'
OFFLINE = HEADER + 'example offline usb:1 transport_id:4\n'


class Return(TestCase):
    def test_path_and_identity(self):
        for devices, rows, expected in (
            ([], HEADER, ('usb_absent', None)),
            ([{'locationID': 10}], HEADER, ('usb_enumerating', None)),
            ([USB], HEADER, ('waiting_for_adb', None)),
            ([USB], HEADER+'example unauthorized usb:1', ('unauthorized', None)),
            ([USB], HEADER+'example device usb:1', ('identifying', None)),
            ([USB], OFFLINE, ('offline', '4')),
            ([USB], OFFLINE.replace('usb:1', ''), ('offline', None)),
            ([USB], ONLINE, ('online', '4')),
        ):
            self.assertEqual(adb_return.transport('example', 10, devices, rows), expected)
        for devices, rows in (
            ([USB, USB], HEADER), ([USB | {'locationID': 11}], ONLINE),
            ([USB | {'USB Serial Number': 'other'}], HEADER),
            ([USB], ONLINE+'other unauthorized'), ([USB], ONLINE.replace('example', 'other')),
            ([USB], ONLINE.replace('PJE110', 'unknown')), ([USB], OFFLINE+' transport_id:7'),
            ([USB], OFFLINE.replace(':4', ':-1')), ([USB], HEADER+'example recovery'),
        ):
            with self.assertRaises(ValueError):
                adb_return.transport('example', 10, devices, rows)

    def run_loop(self, replies, *, timeout=30):
        self.calls = []
        self.events = []
        self.verify = Mock(return_value='stock')
        ticks = 0

        def sleep(seconds):
            nonlocal ticks
            ticks += seconds

        def run(*args):
            self.calls.append(args)
            return next(replies)

        with (patch.object(adb_return.time, 'sleep', sleep),
              patch.object(adb_return.time, 'monotonic', lambda: ticks),
              patch.object(adb_return.survey, 'adb', run)):
            return adb_return.wait('example', 10, devices=lambda: [USB], timeout=timeout,
                                   verify=self.verify, observe=lambda s, t: self.events.append(s))

    def test_direct_boot_without_unlock(self):
        data = iter([HEADER, ONLINE, '\n\n', ONLINE, '1\n\nRUNNING_LOCKED\n', ONLINE, ONLINE])
        self.assertEqual(self.run_loop(data), 'stock')
        self.assertEqual(self.events, ['waiting_for_adb', 'booting', 'booted_locked', 'verified'])
        self.verify.assert_called_once_with()
        self.assertEqual(adb_return.boot_state('1\ntrue\nRUNNING_UNLOCKED\n'), 'booted_unlocked')
        self.assertEqual(adb_return.boot_state('1\n\n'), 'booted')

    def test_only_one_targeted_reconnect(self):
        self.assertEqual(self.run_loop(iter([OFFLINE]*10+['']+[OFFLINE]*10+
                                           [ONLINE, '1\ntrue\n', ONLINE, ONLINE])), 'stock')
        self.assertEqual([args for args in self.calls if 'reconnect' in args], [('-t', '4', 'reconnect')])

    def test_no_authorization_or_unscoped_reconnect(self):
        with self.assertRaisesRegex(ValueError, 'timed out'):
            self.run_loop(iter([HEADER+'example unauthorized usb:1 transport_id:4']*16), timeout=15)
        self.assertEqual(set(self.calls), {('devices', '-l')})
        self.verify.assert_not_called()

    def test_stale_transport_rejected(self):
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.run_loop(iter([ONLINE, '1\ntrue\n', ONLINE, ONLINE.replace(':4', ':5')]))
        self.assertNotIn('verified', self.events)
