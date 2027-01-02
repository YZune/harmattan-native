"""Hardware and ownership boundaries for the two group-networks transports."""
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bluetooth739 as bt
import connectivity
import upstart
import wcn739
from image import sha


class Bluetooth(unittest.TestCase):
    def test_panel_round_trip_changes_only_one_status_property(self):
        prefix = b'\0\0\0\x01serial@898000\0\0\0\0\x03'
        off = prefix+b'\0\0\0\x09name'+b'disabled\0\0\0\0'
        on = prefix+b'\0\0\0\x05name'+b'okay\0\0\0\0\0\0\0\x04'
        with patch.dict(wcn739.KERNEL, panel_dtb=sha(off)), patch.object(bt, 'PANEL', sha(on)):
            self.assertEqual(bt.uart(off), on)
            self.assertEqual(bt.uart(on, undo=True), off)
            for bad in (on, off+b'x', off.replace(b'name', b'addr')):
                with self.assertRaises(ValueError):
                    bt.uart(bad)
            with self.assertRaises(ValueError):
                bt.uart(off, undo=True)

    def test_transports(self):
        self.assertEqual(list(bt.files(False)), ['modules/'+name+'.ko' for name in
                                                ('rfkill', 'ecc', 'ecdh_generic', 'bluetooth')])
        self.assertEqual(len(bt.files(True)), 10)
        extra = bt.extra(True, wlan=True)
        self.assertEqual(set(bt.names(True)) - set(extra), {'rfkill', 'pwrseq-qcom-wcn'})
        self.assertFalse(set(extra) & set(wcn739.WLAN))
        self.assertEqual(extra, tuple(n for n in bt.names(True) if n not in wcn739.WLAN))
        self.assertEqual(set(bt.files(True))-set(bt.files(True, wlan=True)),
                         {'modules/rfkill.ko', 'modules/pwrseq-qcom-wcn.ko'})
        self.assertEqual(bt.names(True)[-1], 'hci_uart')
        for name in bt.names(True):
            with self.assertRaises(ValueError):
                bt.check(name, b'')
        for radio in (False, True):
            files = bt.files(radio)
            self.assertFalse(any('cfg80211' in k or 'ath10k' in k or 'wlan' in k for k in files))
            self.assertEqual(sum(n.startswith('lib/firmware/') for n in files), 2 if radio else 0)
            pins = connectivity.network_inputs(radio)
            self.assertEqual(any(k.endswith('libicd_network_gprs.so') for k in pins), radio)
            self.assertNotIn(connectivity.WLAN, pins)
        with self.assertRaises(ValueError):
            wcn739.panel_for(dict(upstart=upstart.BLUETOOTH_MODE, hardware={}))
        self.assertEqual(wcn739.panel_for(dict(upstart=upstart.NETWORK_MODEM)), wcn739.KERNEL['panel_dtb'])

    def test_resident_preview_requires_two_idle_samples_and_no_wlan_owner(self):
        owners = {upstart.CELL: (90, 10), upstart.BLUETOOTH: (101, 20), upstart.ICD: (110, 21)}
        idle = 'bluetooth=20 adapters=0 powered=0 icd=21 names=4 other=0 active=0 wlancond=0 context=disconnected\n'
        sample = (''.join(f'module /modules/{n}.ko loaded\n' for n in bt.extra(False)) +
                  'CELL_WAIT first_boot=1 start=100 deadline=110 check=120 stamp=130 root=1 allowed=1\n'
                  'MPI cell-wait=observed 1\nNETWORK begin=20.14\nNETWORK event=21.18 NETWORKS_STARTED\n'
                  'NETWORK phase=started '+idle+'[OK] Networks final rc=0\nNETWORK phase=final '+idle+
                  'UP init=final 1\n')

        def verify(text):
            def once(prefix, pattern):
                values = re.findall('^'+re.escape(prefix)+'(.*)$', text, re.M)
                self.assertEqual(len(values), 1)
                return re.fullmatch(pattern, values[0])
            return upstart.wireless_receipt(text, owners, lambda *args: 21, once, daily=True,
                                            bluetooth=True, overlay=True, preview=True)
        self.assertFalse(verify(sample)['powered'])
        for bad in (sample.replace('powered=0', 'powered=1', 1), sample.replace('21.18', '20.22'),
                    sample.replace('wlancond=0', 'wlancond=1'), sample.replace('phase=final', 'phase=started'),
                    sample.replace('MPI cell-wait=observed', 'MPI cell-wait=unknown')):
            self.assertRaises(ValueError, verify, bad)
        owners[upstart.WLAN] = (102, 22)
        self.assertRaises(ValueError, verify, sample)

    def test_two_reads_and_order(self):
        owners = {upstart.CELL: (90, 10), upstart.BLUETOOTH: (101, 20), upstart.ICD: (110, 21)}

        def verify(text, radio, *, daily=False):
            def once(prefix, pattern):
                values = re.findall('^'+re.escape(prefix)+'(.*)$', text, re.M)
                self.assertEqual(len(values), 1)
                return re.fullmatch(pattern, values[0])
            if daily:
                return upstart.wireless_receipt(text, owners, lambda *args: 21, once, daily=True, bluetooth=radio, overlay=True)
            return upstart.network_receipt(text, owners, lambda *args: 21, once,
                                           cellular=radio, bluetooth=radio)

        for radio in (False, True):
            drivers = ''.join(f'module /modules/{n}.ko loaded\n' for n in bt.names(radio))
            samples = ''.join(f'HCI phase={p} error=0 bus=3 up=1 running=1 raw=0\n'
                              for p in ('started', 'final')) if radio else ''
            if radio:
                samples = samples.replace('HCI phase=final', 'HCI setup=1\nHCI phase=final')
            reply = (f'bluetooth=20 adapters={int(radio)} powered={int(radio)} icd=21 names=4 '
                     'other=0 active=0 wlancond=0 context=disconnected\n')
            valid = (drivers+'FIFO VIDEO_END=1\n'+samples+'NETWORK event=21.18 NETWORKS_STARTED\n'
                     'NETWORK phase=started '+reply+'[OK] Networks final rc=0\nNETWORK phase=final '+
                     reply+'CELL cell=2 lock=1 done=20.14\n')
            if radio:
                drivers_once = ''.join(f'module /modules/{n}.ko loaded\n' for n in bt.extra(True, wlan=True))
                wifi = valid.replace(drivers, drivers_once).replace('active=0 wlancond=0 context=disconnected', 'wlancond=1')
                wifi = wifi.replace('FIFO VIDEO_END=1\n',
                                    'CELL_WAIT first_boot=1 start=100 deadline=110 check=120 stamp=130 root=1 allowed=1\n'
                                    'MPI cell-wait=observed 1\nNETWORK begin=20.14\n')
                wifi = wifi.replace('CELL cell=2 lock=1 done=20.14', 'UP init=final 1')
                for events in ('MOBILE profile\nMOBILE icd2\nMOBILE libconic\n',
                               'MOBILE wlan-started\nBASEBAND cellular=absent\n'):
                    live = wifi.replace('NETWORK event=', events+'NETWORK event=')
                    self.assertRaises(ValueError, verify, live, True, daily=True)
                owners[upstart.WLAN] = (111, 22)
                managed = wifi.replace('wlancond=1', 'wlancond=1 wlan_pid=22')+'MOBILE wlan-ready\n'
                for events in ('', 'MOBILE profile\nMOBILE icd2\n'):
                    log = managed + events
                    self.assertEqual(verify(log, True, daily=True)['gprs'], bool(events))
                    self.assertRaises(ValueError, verify, log.replace('wlan_pid=22', 'wlan_pid=23', 1),
                                      True, daily=True)
                for bad in [managed.replace('powered=1', 'powered=0', 1),
                            managed.replace('icd=21', 'icd=20', 1),
                            managed.replace('wlancond=1', 'wlancond=0', 1),
                            managed.replace(drivers_once, drivers), managed.replace('MOBILE wlan-ready', '')]:
                    self.assertRaises(ValueError, verify, bad, True, daily=True)
                del owners[upstart.WLAN]
            result = verify(valid, radio)
            self.assertEqual(result['delay_ms'], 1040)
            self.assertEqual(result['powered'], radio)
            for before, after in [('21.18', '20.16'), ('icd=21', 'icd=23'), ('started ', 'late '),
                                  ('active=0', 'active=1'), ('powered=', 'stale='), ('loaded', 'failed'),
                                  ('bluetooth=20', 'bluetooth=18'), ('other=0', 'other=1'),
                                  ('context=disconnected', 'context=connected'), ('wlancond=0', 'wlancond=1'),
                                  ('running=1', 'running=0'), ('raw=0', 'raw=1')]:
                if before in valid:
                    with self.subTest(field=before, radio=radio), self.assertRaises(ValueError):
                        verify(valid.replace(before, after, 1), radio)
            with self.assertRaises(ValueError):
                verify(valid, not radio)
