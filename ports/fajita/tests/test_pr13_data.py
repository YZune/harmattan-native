"""No device or private data needed for persistent volume policy checks."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

PORT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT))
import image
import pr13_data
import toolchain


class DataPolicy(unittest.TestCase):
    def test_gated_on_existing_healthy_filesystem(self):
        hw = dict(boot_audit=dict(slot='a', suffixes=1, aliases=0, gpt_error=0, attributes=dict(a=127, b=58)),
                  partitions={'userdata': dict(bytes=118112366592, type='f2fs')},
                  userdata_check=dict(checkpoint=68, superblock=0, encrypted=False, exists=True,
                                      free_mib=512, pin='a'*64))
        self.assertEqual(pr13_data.usable(hw), 'a'*64)
        for key, changes in [('boot_audit', dict(slot='b', aliases=1, suffixes=2, gpt_error=1, attributes={})),
                             ('userdata_check', dict(checkpoint=70, superblock=1, encrypted=True,
                                                     exists=False, free_mib=511, pin='a'*63)),
                             ('partitions', dict(userdata=dict(bytes=118112366592, type='ext')))]:
            for name, value in changes.items():
                with self.subTest(name=name), self.assertRaises(ValueError):
                    pr13_data.usable(hw | {key: hw[key] | {name: value}})

    def test_default_and_unsupported_builds_do_not_touch_the_survey(self):
        self.assertIsNone(pr13_data.plan(SimpleNamespace()))
        with self.assertRaisesRegex(ValueError, 'needs --pr13-data'):
            pr13_data.plan(SimpleNamespace(data_probe='write-'+'a'*32))
        args = dict(pr13_data=Path('unused'), pr13_overlay=True, rehearse_rom=False, replay_739=False,
                    resident=True, standalone_a=1800000000, run_id=None, system_bank=3, offline=False)
        with mock.patch('check_rom.evidence') as survey:
            for changes in (dict(pr13_overlay=False), dict(rehearse_rom=True), dict(replay_739='core'),
                            dict(system_bank=0), dict(standalone_a=None), dict(run_id='HT6ABCDEF0123'),
                            dict(resident=False), dict(data_probe='clean-'+'a'*32)):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    pr13_data.plan(SimpleNamespace(**(args | changes)))
            survey.assert_not_called()

    def test_only_installed_upgrades_can_use_the_resident_directory(self):
        data = dict(pin='a'*64, phase='resident', token='')
        meta = dict(mode='standalone', pr13_data=data, pr13_overlay={'offline': False},
                    upstart='networks', pr13_setup='configured', run_id='HT6ABCDEF0123',
                    hardware=dict(resident=True, rom=dict(bank=3)))
        init = b'\0'.join([pr13_data.RW_OPTIONS, b'PR13_DATA stage=', b'PR13_DATA mode=resident\n',
                           b'a'*64, b'PR13-DATA-A/HT6ABCDEF0123', b'pr13-v1', b''])
        pr13_data.verify(meta, init)
        for changes in (dict(mode='panel'), dict(run_id='HT6ABCDEF0000'),
                        dict(hardware=dict(resident=True, rom=dict(bank=0)))):
            with self.assertRaises(ValueError):
                pr13_data.verify(meta | changes, init)
        for bad in (init+b'PR13_DATA discarded=1', init.replace(b'pr13-v1', b'MyDocs')):
            with self.assertRaises(ValueError):
                pr13_data.verify(meta, bad)

    def test_mode_separation(self):
        data = dict(pin='a'*64, phase='write', token='b'*32)
        meta = dict(mode='panel', pr13_data=data, pr13_overlay={'offline': True}, upstart='networks', pr13_setup='configured',
                    chinese=True, hardware={'seconds': 120, 'wifi': False})
        init = b'\0'.join([pr13_data.RW_OPTIONS, b'PR13_DATA stage=', b'PR13_DATA mode=write\n', b'a'*64,
                          b'PR13-persistent-bookmark', b'Data set', b'Data insert',
                          b'INSERT { <urn:fajita:storage>', b'probe-'+b'b'*32, b''])
        pr13_data.verify(meta, init)
        for changes in (dict(mode='standalone'), dict(mode='ui-check'), dict(pr13_setup='fresh'),
                        dict(hardware=dict(seconds=120, wifi=True)), dict(pr13_overlay={'offline': False}),
                        dict(hardware=dict(seconds=120, wifi=False, wcn739='daily')), dict(pr13_data=data | dict(phase='read')),
                        dict(pr13_data=data | dict(token='c'*32)), dict(pr13_data=data | dict(pin='a'*60+'../b'))):
            with self.assertRaises(ValueError):
                pr13_data.verify(meta | changes, init)
        with self.assertRaises(ValueError):
            pr13_data.verify({}, init)
        for phase, token in [('resident', 'b'*32), ('read', ''), ('clean', 'pr13-v1'), ('clean', '../'+'a'*29)]:
            with self.assertRaises(ValueError):
                pr13_data.flags(data | dict(phase=phase, token=token))

    def test_installed_tag_is_not_a_ram_capability(self):
        tree = image.Tree()
        self.assertEqual(image.boot_board(tree), bytes(16))
        tag = b'HT6ABCDEF0123'
        tree.file('init', b'PR13-DATA-A/'+tag+b'\0')
        with self.assertRaises(ValueError):
            image.boot_board(tree)
        tree = image.Tree()
        tree.file('init', b'CLOCK source=seed\0PR13-DATA-A/'+tag+b'\0')
        self.assertEqual(image.boot_board(tree), tag.ljust(16, b'\0'))

    def test_recovery_requires_separate_image_and_request(self):
        import paired_boot
        data = dict(pin='a'*64, phase='recover', token='b'*32)
        meta = dict(mode='panel', pr13_data=data, pr13_overlay={'offline': True}, upstart='networks',
                    pr13_setup='configured', chinese=True, hardware={'seconds': 120, 'wifi': False})
        init = b'\0'.join([pr13_data.RECOVERY_OPTIONS, b'PR13_DATA stage=', b'PR13_DATA mode=recover\n',
                          b'a'*64, b'PR13_DATA recovered=1', b'probe-'+b'b'*32, b''])
        pr13_data.verify(meta, init)
        for bad in (init + pr13_data.RW_OPTIONS, init + b'PR13_DATA discarded=1',
                    init.replace(b'recovered=1', b'recovered=0')):
            self.assertRaises(ValueError, pr13_data.verify, meta, bad)
        with self.assertRaisesRegex(ValueError, 'recover-pr13-data'):
            pr13_data.plan(SimpleNamespace(data_probe='recover-'+'b'*32))
        for overrides in ({}, dict(data_probe=True), dict(data_probe=True, data_recovery=True)):
            with self.assertRaisesRegex(ValueError, 'require'):
                paired_boot.PairedPhone.boot_once(None, None, meta, **overrides)
        log = ('PR13_DATA mode=recover\nPR13_DATA stage=ready\nPR13_DATA recovered=1\n'
               'PROCESS StorageCalc /usr/bin/applauncherd.bin pid=32 QtGui=1 /usr/bin/calc=1 emulation=0\n'
               'OWNER StorageCalc pid=32 uid=1000 gid=1000\n')
        self.assertEqual(pr13_data.observation(meta, log), dict(phase='recover', isolated=False))
        for bad in (log+'PR13_DATA guest=1\n', log.replace('recovered=1', 'recovered=0'),
                    log+'[OK] Data insert rc=0\n'):
            self.assertRaises(ValueError, pr13_data.observation, meta, bad)

    def test_read_does_not_seed_again(self):
        meta = {'pr13_data': dict(phase='read')}
        log = ('PR13_DATA mode=read\nPR13_DATA stage=ready\nPR13_DATA guest=1\n'
               '[OK] Data clock rc=0\n12\n[OK] Data bookmark rc=0\n[Argument: aas {{"PR13-persistent-bookmark"}}]\n'
               'PR13_DATA files=1 gconf=1 tracker=1\n'
               'PROCESS StorageCalc /usr/bin/applauncherd.bin pid=32 QtGui=1 /usr/bin/calc=1 emulation=0\n'
               'OWNER StorageCalc pid=32 uid=1000 gid=1000\nPR13_DATA sync=1\n')
        self.assertEqual(pr13_data.observation(meta, log)['phase'], 'read')
        for bad in (log*2, log+'[OK] Data insert rc=0\n', log+'[OK] Set locale formats rc=0\n',
                    log.replace('persistent-bookmark', 'persistent-bookmark-other'), log.replace('sync=1', 'sync=0'),
                    log+'EXIT storage-invoker=1\n', log.replace('/usr/bin/calc=1', '/usr/bin/calc=0'),
                    log.replace('uid=1000', 'uid=0'), log.replace('12', '24'),
                    log.replace('guest=1', 'guest=0'), log.replace('bookmark', 'missing')):
            with self.assertRaises(ValueError):
                pr13_data.observation(meta, bad)

    def test_storage_rust(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory)/'storage'
            subprocess.run([toolchain.rustc(), '--edition=2024', '--test', '-Dwarnings',
                            PORT/'upstart/storage.rs', '-o', binary], check=True)
            subprocess.run([binary], check=True, timeout=10)
