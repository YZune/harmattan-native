"""Exercise pairing, a one-use clock stamp, and return checking without device access."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import image
import paired_boot as pb


class Pairing(unittest.TestCase):
    def setUp(self):
        self.blob = image.MAGIC.ljust(64, b'\0') + image.CMDLINE.ljust(512,b'\0') + bytes(4096)
        self.device = 'TestOnly123'
        ab = {'current-slot':'b'}
        for slot in ('a','b'):
            ab['slot-unbootable:'+slot] = 'no'
            ab['slot-successful:'+slot] = 'no'
            ab['slot-retry-count:'+slot] = '7'
        self.profile = dict(model='oneplus,fajita', ab=ab, serial_sha256=image.sha(self.device.encode()),
                            image_sha256=image.sha(self.blob))
        self.state = pb.FIXED | ab | {'battery-voltage':'3890'}
        self.meta = dict(mode='interactive', usb_id=None, system_ui=True, heartbeat=True, display_cycle=True,
                         compression='xz',sha256=image.sha(self.blob))

    def test_selection_and_ambiguous_reply(self):
        other = 'other\tfastboot\n'
        row = self.device+'\tfastboot\n'
        digest = self.profile['serial_sha256']
        self.assertIsNone(pb.match_device(other, digest))
        self.assertEqual(pb.match_device(other+row, digest), self.device)
        with self.assertRaises(ValueError):
            pb.match_device(row+row, digest)
        self.assertEqual(pb.value('current-slot: b\nFinished.\n','current-slot'),'b')
        for text in ('wrong: 0\n','current-slot: b\ncurrent-slot: a\n'):
            with self.assertRaises(ValueError):
                pb.value(text,'current-slot')

    def test_all_flags_and_power(self):
        pb.validate_profile(self.profile)
        pb.validate_phone(self.profile,self.state)
        for key in self.state:
            with self.assertRaises(ValueError):
                pb.validate_phone(self.profile,self.state|{key:'unknown'})
        for voltage in ('3650','3749','4501','3811 mV'):
            with self.assertRaises(ValueError):
                pb.validate_phone(self.profile,self.state|{'battery-voltage':voltage})
        for key,value in [('current-slot','d'), ('slot-unbootable:b','yes'),
                          ('slot-retry-count:a','0'), ('slot-successful:a','invalid')]:
            with self.assertRaises(ValueError):
                pb.validate_profile(self.profile|{'ab':self.profile['ab']|{key:value}})

    def test_interactive_only(self):
        pb.check_target(self.profile,self.meta)
        for key,bad in [('mode','diagnostic'), ('app_cycle',True), ('shell_views',True), ('usb_id','anything'),
                        ('wait_on_usb',True), ('kernel_power',True), ('system_ui',False),
                        ('compression','zstd'), ('heartbeat',False), ('sha256','x'*64),
                        ('mode','panel'), ('display_cycle',False), ('display_cycle',1)]:
            with self.assertRaises(ValueError):
                pb.check_target(self.profile,self.meta|{key:bad})
        old = self.meta.copy()
        del old['display_cycle']
        with self.assertRaisesRegex(ValueError, 'wake sequence'):
            pb.check_target(self.profile,old)

    def test_panel_must_have_exactly_one_display_path(self):
        profile = self.profile | dict(panel_usb_id='HT6ABCDEF0000')
        meta = self.meta | dict(mode='panel', usb_id=profile['panel_usb_id'], run_id='HT61111111111',
                                display_cycle=False, ams641rw=True, panel_state=True,
                                display_recovery=True, display_recommit=True)
        pb.check_target(profile, meta, panel=True)
        for key, value in [('display_cycle', True), ('display_cycle', 0), ('ams641rw', False),
                           ('ams641rw', 1), ('panel_state', False), ('display_recommit', False),
                           ('display_recovery', False), ('usb_id', 'HT6ABCDEF0001')]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                pb.check_target(profile, meta | {key: value}, panel=True)
        with self.assertRaises(ValueError):
            pb.check_target(profile, meta | dict(mode='interactive', usb_id=None))

    def test_boot_command_is_scoped_and_one_shot(self):
        phone = pb.PairedPhone(self.profile,Path(sys.executable))
        connected = iter([True,False,True,True])
        sent = []
        def command(*args,**kwargs):
            if args == ('devices',):
                return self.device+'\tfastboot\n' if next(connected) else ''
            self.assertEqual(args[:2],('-s',self.device))
            self.assertEqual(len(args),4)
            if args[2] == 'getvar':
                return args[3]+': '+self.state[args[3]]+'\n'
            self.assertEqual(args[2],'boot')
            sent.append(Path(args[3]))
            self.assertIn(b' HARMATTAN_UTC=', sent[-1].read_bytes())
            return 'Sending OKAY\nBooting OKAY\n'
        with tempfile.TemporaryDirectory() as tmp, patch.object(phone,'_command',command), \
             patch.object(pb.time,'sleep',return_value=None):
            folder = Path(tmp)
            (folder/'boot.img').write_bytes(self.blob)
            before,after,_ = phone.boot_once(folder,self.meta)
            self.assertEqual(before,after)
            self.assertEqual(len(sent),1)
            self.assertFalse(sent[0].exists())
            self.assertEqual((folder/'boot.img').read_bytes(),self.blob)
            with self.assertRaisesRegex(ValueError, 'already attempted'):
                phone.boot_once(folder,self.meta)

    def test_panel_launcher_requires_a_second_pinned_id_and_explicit_mode(self):
        profile = self.profile|dict(panel_usb_id='HT60011223344')
        meta = self.meta|dict(mode='panel',usb_id=profile['panel_usb_id'],run_id='HT6FF00112233')
        pb.check_target(profile,meta,panel=True)
        with self.assertRaises(ValueError):
            pb.check_target(profile,meta)
        with self.assertRaises(ValueError):
            pb.check_target(self.profile,meta,panel=True)
        for changes in (dict(usb_id='HT60011223345'),dict(run_id=meta['usb_id']),
                        dict(mode='diagnostic'),dict(usb_id=None),dict(mode='interactive'),
                        dict(app_cycle=True),dict(kernel_power=True),dict(shell_views=True)):
            with self.assertRaises(ValueError):
                pb.check_target(profile,meta|changes,panel=True)

    def test_missing_status_still_checks_return_and_never_reboots_again(self):
        profile = self.profile|dict(panel_usb_id='HT60011223344')
        meta = self.meta|dict(mode='panel',usb_id=profile['panel_usb_id'],run_id='HT6FF00112233')
        phone = pb.PairedPhone(profile,Path(sys.executable))
        with tempfile.TemporaryDirectory() as tmp, patch.object(phone,'_command',return_value='OKAY OKAY') as cmd, \
                patch.object(phone,'check',return_value=(self.device,self.state)) as checked, \
                patch.object(phone,'connected',side_effect=[None,None,self.device]), \
                patch.object(pb.time,'sleep'), patch.object(pb.receiver,'listen',side_effect=ValueError('missing')) as capture:
            root = Path(tmp)
            (root/'boot.img').write_bytes(self.blob)
            before,after,_ = phone.boot_once(root,meta,panel_out=root/'out')
            self.assertEqual(before,after)
            self.assertEqual(checked.call_count,2)
            self.assertEqual(cmd.call_count,1)
            self.assertEqual(cmd.call_args.args[:3],('-s',self.device,'boot'))
            self.assertEqual(capture.call_count,1)
            self.assertGreater(capture.call_args.kwargs['expected_utc'],0)
            info = pb.json.loads((root/'out'/'request.json').read_bytes())
            self.assertEqual(info['host_utc'],capture.call_args.kwargs['expected_utc'])
            self.assertEqual(info['boot_sha256'],pb.sha(pb.clock_image.stamp(self.blob,info['host_utc'])))
            self.assertEqual(info['before'],self.state)
            self.assertNotIn(self.device,pb.json.dumps(info))
            self.assertIsInstance(phone.panel_error,ValueError)
            with self.assertRaisesRegex(ValueError,'already attempted'):
                phone.boot_once(root,meta,panel_out=root/'again')

    def test_concurrent_launcher_stops_before_usb_access(self):
        phone = pb.PairedPhone(self.profile,Path(sys.executable))
        with tempfile.TemporaryDirectory() as tmp, patch.object(phone,'_command') as send:
            folder = Path(tmp)
            (folder/'boot.img').write_bytes(self.blob)
            with (folder/'boot.img').open('rb') as other:
                pb.fcntl.flock(other, pb.fcntl.LOCK_EX | pb.fcntl.LOCK_NB)
                with self.assertRaisesRegex(ValueError, 'in progress'):
                    phone.boot_once(folder, self.meta)
            send.assert_not_called()
        self.assertFalse(phone.sent)

    def test_state_change_fails_before_any_boot_command(self):
        phone = pb.PairedPhone(self.profile,Path(sys.executable))
        def command(*args, **kwargs):
            if args == ('devices',):
                return self.device+'\tfastboot\n'
            self.assertEqual(args[2], 'getvar')
            return args[3]+': '+self.state[args[3]]+'\n'
        self.state['slot-unbootable:a'] = 'yes'
        with tempfile.TemporaryDirectory() as tmp, patch.object(phone,'_command',command):
            folder = Path(tmp)
            (folder/'boot.img').write_bytes(self.blob)
            with self.assertRaisesRegex(ValueError,'slot-unbootable:a'):
                phone.boot_once(folder,self.meta)
        self.assertFalse(phone.sent)

    def test_rejection_is_not_retried(self):
        phone = pb.PairedPhone(self.profile,Path(sys.executable))
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(phone,'check',return_value=(self.device,self.state)), \
             patch.object(phone,'_command',return_value='Sending OKAY\nBooting FAILED\n') as send:
            folder = Path(tmp)
            (folder/'boot.img').write_bytes(self.blob)
            with self.assertRaisesRegex(ValueError, 'not acknowledged'):
                phone.boot_once(folder,self.meta)
            with self.assertRaisesRegex(ValueError, 'already attempted'):
                phone.boot_once(folder,self.meta)
            self.assertEqual(send.call_count,1)
            self.assertEqual([p.name for p in folder.iterdir()],['boot.img'])
