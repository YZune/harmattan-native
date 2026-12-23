"""No-USB resident image trial and first boot. No phone is contacted."""
import json
from pathlib import Path
import sys
import tempfile
from unittest import TestCase, mock

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import commission
import desktop_boot as db
from image import sha
import paired_boot
import rescue


class DesktopTrial(TestCase):
    def setUp(self):
        self.plan = {k: sha(k.encode()) for k in commission.HASHES} | dict(length=4096, flags=63, action='boot')
        self.before = paired_boot.FIXED | rescue.INITIAL | {'battery-voltage': '3901'}
        self.profile = dict(model='oneplus,fajita', serial_sha256=sha(b'test'))
        self.meta = dict(run_id='desktop', sha256=sha(b'boot'))

    def test_strict_first_status(self):
        for retry in (6, 7):
            for good in ('yes', 'no'):
                ab = db.returned_ab('first', self.before | {
                    'slot-retry-count:a': str(retry), 'slot-successful:a': good})
                self.assertEqual(db.attributes(ab), 7 + 8*retry + 64*(good == 'yes'))
        for key, change in (('slot-retry-count:a', '5'), ('slot-successful:a', 'maybe'),
                            ('slot-unbootable:a', 'yes'), ('slot-retry-count:b', '6'),
                            ('slot-successful:b', 'yes'), ('current-slot', 'b'), ('battery-voltage', '3720'),
                            ('unlocked', 'no'), ('product', 'test')):
            for phase in ('first', 'trial'):
                with self.assertRaises(ValueError):
                    db.returned_ab(phase, self.before | {key: change})
        with self.assertRaises(ValueError):
            db.returned_ab('trial', self.before | {'slot-retry-count:a': '6'})

    def test_restart_and_cold_boot_require_accepted_slot(self):
        ab = rescue.INITIAL | {'slot-successful:a': 'yes'}
        after = self.before | ab
        self.assertEqual(db.returned_ab('exercise', after, expected=ab), ab)
        for expected, result in ((rescue.INITIAL, self.before), (None, after), (ab, self.before),
                                 (ab, after | {'slot-retry-count:a': '6'}),
                                 (ab, after | {'slot-unbootable:b': 'yes'})):
            with self.assertRaises(ValueError):
                db.returned_ab('exercise', result, expected=expected)

    def test_upgrade_cannot_consume_attempts_or_lose_success(self):
        after = self.before | rescue.RESIDENT
        for phase in ('trial', 'first'):
            self.assertEqual(db.returned_ab(phase, after, expected=rescue.RESIDENT), rescue.RESIDENT)
            for bad in (self.before, after | {'slot-retry-count:a': '6'}, after | {'current-slot': 'b'}):
                with self.assertRaises(ValueError):
                    db.returned_ab(phase, bad, expected=rescue.RESIDENT)

    def test_accepted_exercise_receipt(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            folder = root/'exercise'
            folder.mkdir()
            ab = rescue.INITIAL | {'slot-successful:a': 'yes'}
            req = db.binding('exercise', self.profile, self.plan, self.meta) | dict(before=self.before | ab)
            db.record(folder/'request.json', req)
            db.record(folder/'departure.json', dict(request=req, disconnect=True))
            db.record(folder/'return.json', dict(request=req, disconnect=True, after=self.before | ab, elapsed=157))
            self.assertEqual(db.check_return(root, 'exercise', self.profile, self.plan, self.meta, expected=ab), ab)
            for state in (rescue.INITIAL, None, {}, ab | {'slot-retry-count:a': '3'}):
                with self.assertRaises(ValueError):
                    db.check_return(root, 'exercise', self.profile, self.plan, self.meta, expected=state)

    def test_matched_receipt(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            folder = root/'trial'
            folder.mkdir()
            req = db.binding('trial', self.profile, self.plan, self.meta) | dict(before=self.before)
            db.record(folder/'request.json', req)
            db.record(folder/'departure.json', dict(request=req, disconnect=True))
            ret = dict(request=req, disconnect=True, after=self.before, elapsed=67)
            db.record(folder/'return.json', ret)
            check = lambda plan: db.check_return(root, 'trial', self.profile, plan, self.meta)
            self.assertEqual(check(self.plan), rescue.INITIAL)
            with self.assertRaises(ValueError):
                check(self.plan | dict(new_boot=sha(b'other')))
            for diff in (dict(disconnect=False), dict(elapsed=0), dict(request={}),
                         dict(after=self.before | {'slot-successful:b': 'yes'})):
                (folder/'return.json').write_text(json.dumps(ret | diff))
                with self.assertRaises(ValueError):
                    check(self.plan)

    def test_ordinary_reboot_and_trial_send_once(self):
        for phase in ('first', 'trial', 'exercise', 'launch'):
            with tempfile.TemporaryDirectory() as temp, mock.patch.object(db.time, 'sleep'):
                phone = mock.Mock(sent=False)
                phone._command.return_value = 'OKAY\nOKAY\n'
                phone.connected.return_value = None
                (Path(temp)/'boot.img').write_bytes(b'boot')
                args = (phone, 'peer', phase, Path(temp), b'boot', self.meta)
                db.dispatch(*args)
                call = phone._command.call_args.args
                self.assertEqual(call[:3], ('-s', 'peer', 'boot' if phase == 'trial' else 'reboot'))
                self.assertEqual(len(call), 4 if phase == 'trial' else 3)
                with self.assertRaises(ValueError):
                    db.dispatch(*args)
                phone._command.assert_called_once()

    def test_watch_only_lists_devices_and_stops_on_return(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(db.time, 'sleep'), \
                mock.patch.object(db.time, 'monotonic', side_effect=(1, 182, 245, 10, 185)):
            folder = Path(td)
            phone = mock.Mock()
            phone.connected.side_effect = (None, None, None, None, 'peer')
            db.watch_launch(phone, folder, 0, 180)
            self.assertEqual(db.read_json(folder/'watch.json'),
                             dict(elapsed=245, ram_seconds=180, fastboot=False))
            with self.assertRaises(ValueError):
                db.watch_launch(phone, folder, 0, 180)
            self.assertEqual(db.read_json(folder/'unexpected.json'), dict(elapsed=185, fastboot=True))
            phone._command.assert_not_called()

    def test_no_stale_or_different_trial(self):
        phone = mock.Mock(sent=False)
        with tempfile.TemporaryDirectory() as temp, self.assertRaises(ValueError):
            db.dispatch(phone, 'peer', 'trial', Path(temp), b'other', self.meta)
        phone._command.assert_not_called()
