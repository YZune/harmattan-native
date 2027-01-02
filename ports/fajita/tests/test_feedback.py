"""Check ordinary desktop haptics and the two stricter PR1.3 diagnostics."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from paired_fixture import evidence_directory
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import build_linux739
import feedback
import image
import packages
import retail_ui
import sysuid
import vibra


def capture(sound=False):
    rows = ['VIBRA preparing', 'module /fajita_vibra.ko loaded', 'VIBRA evdev=1', 'VIBRA device=1']
    pids = {}
    clients = feedback.CLIENTS | {'Policy': sysuid.CLIENTS['Policy'],
                                  'Keyboard': retail_ui.KEYBOARD_CLIENTS['Keyboard'],
                                  'KeyboardFeedback': ('usr/bin/meego-im-uiserver', 'libmeegofeedback.so.0')}
    if sound:
        clients.update(feedback.AUDIO_CLIENTS, NotificationWave=('usr/bin/ngfd', 'libgstwavparse.so'),
                       NotificationPulse=('usr/bin/ngfd', 'libgstpulse.so'))
    for role, (path, module) in clients.items():
        pid = pids.setdefault(path, 101+len(pids))
        qt = int(path == 'usr/bin/meego-im-uiserver')
        rows += [f'PROCESS {role} /{path} pid={pid} QtGui={qt} {module}=1 emulation=0',
                 f'OWNER {role} pid={pid} uid=1000 gid=1000']
    pid = pids['usr/sbin/immvibed']
    for phase, nr, on in [('initial', 0, 0), ('unlocked', 2, 1), ('notification', 8, 3),
                          ('note', 9, 4), ('text', 33, 8), ('final', 36, 9)]:
        if phase == 'notification':
            rows.append('EXIT ngf-check=0')
        rows.append(f'VIBRA {phase} pid={pid} slots=32 requests={nr} starts={on} stops={on} '
                    f'full=0 expired={on} drive_us={on*5000} step_us={on*60000} '
                    f'busy_stop={on} drained={on//2} play_clear={on} peak={12 if on else 0} active=0 errors=0')
    return '\n'.join(rows+['FEEDBACK request=1 reply=1 player=1 maps=1'])+'\n'


class Haptics(unittest.TestCase):
    def test_upstart_fifo_checks_follow_the_service_root(self):
        session = (SRC/'session.h').read_text()
        guest = session.rindex('#ifdef PR13_OVERLAY', 0, session.index('#define UP_GUEST('))
        source = session[guest:session.index('#endif', guest)+len('#endif')]+'\n'+(SRC/'feedback.h').read_text()
        for overlay in (False, True):
            with self.subTest(overlay=overlay):
                flags = ['-DPR13_OVERLAY'] if overlay else []
                expanded = subprocess.check_output(['cc', '-E', '-P', '-x', 'c', '-DPR13_UPSTART', *flags, '-'],
                                                   input=source, text=True)
                code = re.sub(r'"\s+"', '', expanded)
                base = ('/proc/1/root' if overlay else '')+'/var/run/immvibed'
                for fifo in ('tspreq', 'tsprsp'):
                    # Poll, final startup gate and shutdown evidence must agree.
                    self.assertEqual(code.count(f'feedback_file("{base}/{fifo}", S_IFIFO)'), 3)
                self.assertEqual('mkdir("/var/run/immvibed"' in code, not overlay)
                wakeup = f'process_report(feedback_pid, "FeedbackWakeup", "{feedback.WAKEUP}")'
                self.assertEqual(code.count(wakeup), int(overlay))
                self.assertNotIn('mkdir("/proc/1/root/var/run/immvibed"', code)
                self.assertIn('imm_pid = up_graphics(UP_IMM)', code)
                self.assertIn('symlink("/dev/input/pr13-touch", "/proc/1/root/dev/input/ts")', code)

    def test_audio_requires_live_plugins_callback_and_a_new_drain(self):
        text = ('AUDIO pcm=2 rate=48000 frames=153600 drained=1\n' + capture(True).replace('VIBRA note ',
                'EXIT ngf-sound=0\nAUDIO pcm=2 rate=48000 frames=164864 drained=2\n'
                'AUDIO gaps=0 interrupted=0\nVIBRA note '))
        self.assertEqual(feedback.check_runtime(text, sound=True)['notification_frames'], 11264)
        for key in ('libngfd_callstate.so', 'libngfd_tonegen.so', 'libngfd_mce.so', 'libngfd_gst.so',
                    'libngfd_streamrestore.so', 'libgstwavparse.so', 'libgstpulse.so', 'EXIT ngf-sound=0',
                    'drained=2', 'gaps=0'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                feedback.check_runtime(text.replace(key, 'missing'), sound=True)
        for bad in ('153600 drained=2', '164864 drained=3'):
            self.assertRaises(ValueError, feedback.check_runtime, text.replace('164864 drained=2', bad), sound=True)

    def test_arm64_patch_sites_need_aligned_sections_and_offsets(self):
        elf = """  [ 9] .text PROGBITS 0000000000000000 000308 001c64 00 AX 0 0 8
  [17] .text.unlikely. PROGBITS 0000000000000000 001fd8 000068 00 AX 0 0 8
Relocation section '.rela__patchable_function_entries' at offset 0x50c0 contains 2 entries:
    Offset             Info             Type               Symbol's Value  Symbol's Name + Addend
0000000000000000  0000006f00000101 R_AARCH64_ABS64        0000000000000000 .text + 830
0000000000000008  0000007200000101 R_AARCH64_ABS64        0000000000000000 .text.unlikely. + 0
"""
        vibra.check_ftrace(elf)
        for old, new in (('000068 00 AX 0 0 8', '000068 00 AX 0 0 4'), ('+ 830', '+ 834'),
                         ('2 entries', '3 entries'), ('R_AARCH64_ABS64', 'R_AARCH64_NONE'),
                         ('__patchable_function_entries', 'other')):
            with self.subTest(old=old), self.assertRaises(ValueError):
                vibra.check_ftrace(elf.replace(old, new))

    def test_manual_pairing_is_isolated_and_one_use(self):
        from test_modem_checks import target
        from test_probes import manifest
        import paired_boot
        meta, profile = target('preflight')
        del profile['modem_check']
        meta.update(manifest('feedback'), display_recommit=False, feedback_test=True)
        del meta['probe']
        meta['mode'] = 'panel'
        profile.update(hardware_sha256=meta['hardware']['sha256'])
        self.assertRaises(ValueError, paired_boot.check_target, profile, meta, panel=True)
        regular = dict(meta, feedback=True)
        del regular['feedback_test']
        with evidence_directory() as tmp:
            root = Path(tmp)
            (root/'boot.img').write_bytes(b'test')
            with patch.object(paired_boot.PairedPhone, '_transfer') as transfer:
                for name in ('first', 'second'):
                    phone = paired_boot.PairedPhone(profile, Path(sys.executable))
                    phone.boot_once(root, regular, panel_out=root/name)
                self.assertEqual(transfer.call_count, 2)
                self.assertFalse((root/'feedback-requested').exists())
        profile['feedback_test'] = True
        self.assertRaises(ValueError, paired_boot.check_target, profile, regular, panel=True)
        with evidence_directory() as tmp:
            root = Path(tmp)
            (root/'boot.img').write_bytes(b'test')
            phone = paired_boot.PairedPhone(profile, Path(sys.executable))
            with patch.object(phone, '_transfer', side_effect=OSError('no transfer')) as transfer:
                with self.assertRaises(OSError):
                    phone.boot_once(root, meta, panel_out=root/'first')
                self.assertEqual((root/'feedback-requested').read_text(), meta['sha256']+'\n')
                with self.assertRaisesRegex(ValueError, 'already'):
                    phone.boot_once(root, meta, panel_out=root/'second')
                transfer.assert_called_once()
                self.assertFalse((root/'second').exists())

    def test_manual_mode_has_no_replay_or_resident_path(self):
        from test_probes import manifest
        meta = manifest('feedback')
        self.assertRaises(ValueError, retail_ui.mode, meta | dict(feedback_test=True))
        del meta['probe']
        meta.update(mode='panel', feedback_test=True)
        self.assertTrue(retail_ui.mode(meta) and feedback.enabled(meta))
        for change in (dict(performance=True), dict(feedback_test=False), dict(live_session={}),
                       dict(mode='standalone'), dict(hardware=meta['hardware'] | {'wifi': True})):
            self.assertRaises(ValueError, retail_ui.mode, meta | change)

    def test_desktop_feedback_is_separate_from_diagnostics(self):
        from test_probes import manifest
        meta = manifest('feedback')
        self.assertRaises(ValueError, retail_ui.mode, meta | dict(feedback=True))
        del meta['probe']
        meta.update(mode='panel', feedback=True)
        self.assertTrue(retail_ui.mode(meta) and feedback.enabled(meta))
        for change in (dict(feedback=False), dict(feedback_test=True), dict(mode='ui-check'),
                       dict(performance=True), dict(live_session={}),
                       dict(hardware=meta['hardware'] | dict(storage_survey=True, boot_audit=True, seconds=120))):
            self.assertRaises(ValueError, retail_ui.mode, meta | change)
        for mode, source in [('panel', 'usb'), ('standalone', 'partition')]:
            info = meta['hardware'] | dict(resident=True, rom=dict(source=source))
            resident = meta | dict(mode=mode, hardware=info)
            self.assertRaisesRegex(ValueError, 'OverlayFS', retail_ui.mode, resident)
            resident['pr13_overlay'] = dict(boot_files=1)
            self.assertTrue(retail_ui.mode(resident) and feedback.enabled(resident))
        del meta['feedback']
        self.assertTrue(retail_ui.mode(meta))
        self.assertFalse(feedback.enabled(meta))

    def test_desktop_allows_idle_but_requires_original_services_and_clean_shutdown(self):
        text = re.sub(r'^.*(?:Keyboard|ngf-check|VIBRA (?:unlocked|notification|note|text)).*\n',
                      '', capture(), flags=re.M)
        self.assertEqual(feedback.check_runtime(text, desktop=True)['starts'], 9)
        initial = re.search(r'^VIBRA initial (.*)$', text, re.M)[1]
        idle = re.sub(r'^VIBRA final .*$', 'VIBRA final '+initial, text, flags=re.M)
        self.assertEqual(feedback.check_runtime(idle, desktop=True)['starts'], 0)
        self.assertRaises(ValueError, feedback.check_runtime, idle, manual=True)
        self.assertRaises(ValueError, feedback.check_runtime, idle)
        for bad in (capture(), text+'EXIT ngf-check=0\n', text+'VIBRA manual '+initial+'\n',
                    text.replace('VIBRA final', 'missing'), text.replace('slots=32', 'slots=31'),
                    text.replace('active=0', 'active=1'), text.replace('errors=0', 'errors=1'),
                    text.replace('stops=9', 'stops=8'), text.replace('maps=1', 'maps=0'),
                    text.replace('libohm_vibra.so=1', 'libohm_vibra.so=0')):
            self.assertRaises(ValueError, feedback.check_runtime, bad, desktop=True)

    def test_upstart_panel_uses_the_kernel_touchsense_pid(self):
        text = re.sub(r'^.*(?:Keyboard|ngf-check|VIBRA (?:unlocked|notification|note|text)).*\n',
                      '', capture(), flags=re.M)
        inner = int(re.search(r'^OWNER TouchSense pid=(\d+) ', text, re.M)[1])
        panel = re.sub(r'^(VIBRA \w+ pid=)\d+', r'\g<1>382', text, flags=re.M)
        self.assertEqual(feedback.check_runtime(panel, desktop=True, upstart_owner=(382, inner)),
                         feedback.check_runtime(text, desktop=True))
        for owner in (None, (381, inner), (382, inner+1), (inner, 382)):
            with self.subTest(owner=owner), self.assertRaises(ValueError):
                feedback.check_runtime(panel, desktop=True, upstart_owner=owner)
        self.assertRaises(ValueError, feedback.check_runtime, text, desktop=True, upstart_owner=(inner, inner))

    def test_overlay_requires_wakeup_and_qtgui_in_the_feedback_daemon(self):
        old = re.sub(r'^.*(?:Keyboard|ngf-check|VIBRA (?:unlocked|notification|note|text)).*\n',
                     '', capture(), flags=re.M)
        inner = int(re.search(r'^OWNER TouchSense pid=(\d+) ', old, re.M)[1])
        old = re.sub(r'^(VIBRA \w+ pid=)\d+', r'\g<1>382', old, flags=re.M)
        pid = re.search(r'^OWNER Feedback pid=(\d+) ', old, re.M)[1]
        daemon = f'/usr/bin/meegofeedbackd pid={pid} QtGui='
        indirect = old.replace(daemon+'0', daemon+'1')
        target = '/usr/lib/meegofeedbackd/libmeegofeedback-wakeup.so'
        mapping = f'PROCESS FeedbackWakeup {daemon}1 {target}=1 emulation=0\n'
        owner = f'OWNER FeedbackWakeup pid={pid} uid=1000 gid=1000\n'
        text = indirect+mapping+owner
        args = dict(desktop=True, upstart_owner=(382, inner))
        self.assertEqual(feedback.check_runtime(text, overlay=True, **args), feedback.check_runtime(old, **args))
        self.assertRaises(ValueError, feedback.check_runtime, text, **args)
        self.assertRaises(ValueError, feedback.check_runtime, text, desktop=True, overlay=True)
        for bad in (old, indirect, text+mapping, text+owner, text.replace(target+'=1', target+'=0'),
                    text.replace(target, target+'.other'), text.replace(owner, owner.replace('uid=1000', 'uid=0')),
                    text.replace(mapping+owner, (mapping+owner).replace(f'pid={pid}', 'pid=77')),
                    text.replace('QtGui=0 libngfd_dbus', 'QtGui=1 libngfd_dbus')):
            self.assertRaises(ValueError, feedback.check_runtime, bad, overlay=True, **args)
        for role in ('Feedback', 'FeedbackImmVibe', 'ReactionMap', 'FeedbackWakeup'):
            with self.subTest(role=role):
                label = f'PROCESS {role} '+daemon
                self.assertIn(label+'1', text)
                self.assertRaises(ValueError, feedback.check_runtime, text.replace(label+'1', label+'0'),
                                  overlay=True, **args)

    def test_manual_readbacks_are_not_a_notification_or_keyboard_replay(self):
        text = re.sub(r'^.*(?:Keyboard|ngf-check).*\n', '', capture(), flags=re.M)
        text = re.sub(r'VIBRA (unlocked|notification|note|text) ', 'VIBRA manual ', text)
        self.assertEqual(feedback.check_runtime(text, manual=True),
                         dict(requests=36, starts=9, play_clear=9, peak=12, full=0, expired=9,
                              drive_us=45000, step_us=540000, busy_stop=9, drained=4))
        self.assertRaises(ValueError, feedback.check_runtime, text)
        self.assertRaises(ValueError, feedback.check_runtime, capture(), manual=True)
        self.assertRaises(ValueError, feedback.check_runtime, text+'EXIT ngf-check=0\n', manual=True)
        silent = re.sub(r'VIBRA manual (.*?) requests=.*? peak=12 ',
                        r'VIBRA manual \1 requests=0 starts=0 stops=0 full=0 expired=0 '
                        r'drive_us=0 step_us=0 busy_stop=0 drained=0 play_clear=0 peak=0 ', text)
        self.assertRaisesRegex(ValueError, 'no actuator', feedback.check_runtime, silent, manual=True)
        for fault in ('failed=read-enable rc=-110 target=18 observed=-1 shutdown=0',
                      'failed=read-mode rc=-5 target=18 observed=1 status=-1 shutdown=0',
                      'failed=play rc=-5 target=18 observed=-1 status=0 shutdown=0',
                      'failed=read-play rc=-5 target=18 observed=0 shutdown=0',
                      'failed=read-play rc=-5 target=18 observed=0 status=2 shutdown=0',
                      'failed=read-status rc=-5 target=0 observed=1 status=2 shutdown=-5',
                      'failed=read-status rc=-5 target=18 observed=-1 status=-1 shutdown=0',
                      'failed=write-vmax rc=-5 target=18 observed=-1 shutdown=-5'):
            bad = text.replace('errors=0', 'errors=1 '+fault, 1)
            with self.subTest(fault=fault), self.assertRaisesRegex(ValueError, 'driver fault at initial '+fault):
                feedback.check_runtime(bad, manual=True)

    def test_board_source_and_cycles(self):
        lock = json.loads((SRC/'inputs.json').read_bytes())
        pin = lock['hardware']['vibra']
        self.assertEqual(pin['source'], {p: image.file_sha(SRC/p) for p in ('vibra_ff.h', 'vibra_pmic.h', 'vibra_wave.h')})
        pins = build_linux739.llvm739.current(lock['linux739'])
        _, sources = build_linux739.board_inputs(SRC/'kernel739', pins)
        source = sources['fajita_vibra.c']
        self.assertEqual(source, (SRC/'kernel739/fajita_vibra.c').read_bytes())
        self.assertEqual(image.sha(source), pins['board_sources']['fajita_vibra.c'])
        for marker in (b'#include "vibra_pmic.h"', b'#include "vibra_ff.h"',
                       b'oneplus,fajita', b'vibra_register'):
            self.assertIn(marker, source)
        header = sources['include/dt-bindings/input/qcom,spmi-haptics.h']
        self.assertEqual(image.sha(header),
                         pins['board_sources']['include/dt-bindings/input/qcom,spmi-haptics.h'])
        self.compile_and_run('vibra')

    def test_pmic_arming_faults_and_irq_latch(self):
        self.compile_and_run('vibra_pmic')
        for stage in ('pre-status', 'armed-status', 'brake-status', 'read-status', 'idle-status', 'irq-status',
                      'pre-enable', 'pre-play', 'read-debounce', 'read-limit', 'read-brake'):
            fault = f'failed={stage} rc=-5 target=18 observed=0 status=8 shutdown=0'
            text = capture().replace('peak=12 active=0 errors=0', 'peak=12 active=0 errors=1 '+fault, 1)
            with self.subTest(stage=stage), self.assertRaisesRegex(ValueError, 'driver fault at unlocked '+fault):
                feedback.check_runtime(text)

    def compile_and_run(self, name):
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work)/name
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            Path(__file__).with_name(name+'.c'), '-o', exe], check=True)
            subprocess.run([exe], check=True)

    def test_offline_policy_and_assets(self):
        data = b'[general]\nplugins = dbus;gst;callstate;immvibe\n\n[keytypes]\nimmvibe.lookup = BOOLEAN\n'
        with patch.dict(feedback.PINS, {feedback.CONFIG: dict(sha256=image.sha(data))}):
            config = feedback.offline(data)
            self.assertEqual(config, b'[general]\nplugins = dbus;transform;resource;profile;immvibe\n'
                             b'sink-order = immvibe\n\n[keytypes]\nimmvibe.lookup = BOOLEAN\n')
            self.assertRaisesRegex(ValueError, 'configuration', feedback.offline, data+b' ')
        self.assertLessEqual(set(feedback.LINKS.values()), feedback.PINS.keys())
        self.assertIn('usr/share/sounds/vibra/tct_warning.ivt', feedback.PINS)
        self.assertIn('usr/share/ngfd/events.d/warning_tacticon.ini', feedback.PINS)
        self.assertIn('etc/init/xsession/mfeedbackd.conf', feedback.PINS)
        self.assertEqual({name.split('/')[-1] for name in feedback.PINS if name.startswith('usr/lib/ngf/')},
                         {'libngfd_'+n+'.so' for n in ('dbus', 'transform', 'resource', 'profile', 'immvibe')})

    def test_bank_layout(self):
        silence = bytes(306)
        def half(n):
            return ((1 << n)-1).to_bytes(306)
        bank = b''.join(half(n) + silence for n in [*range(29), 1558])
        bank += silence + half(1) + silence + half(1558)
        feedback.verify_waves(bank)
        for bad in (bank[:-1], bank[612:] + bank[:612], bank[:612]*2 + bank[1224:],
                    bank[:-612] + bank[612:1224]):
            self.assertRaises(ValueError, feedback.verify_waves, bad)

    def test_isolation_and_module_lock(self):
        from test_display import fake_tree
        import ams641rw
        original, panel = fake_tree(), fake_tree(ams641rw.PANEL)
        lock = dict(vmlinuz=image.sha(b'kernel'), dtb=image.sha(original), modules={}, panel_state={},
                    ams641rw=dict(dtb_sha256=image.sha(panel), sha256=image.sha(b'normal'),
                                  state_sha256=image.sha(b'state')),
                    hardware=dict(modules={'algif_hash.ko': image.sha(b'hash')},
                                  vibra=dict(sha256=image.sha(b'driver'))), **{'uinput.ko': image.sha(b'input')})
        tree = image.Tree()
        for name, data in [('uinput', b'input'), ('algif_hash', b'hash'), ('fajita_panel_state', b'state'),
                           ('fajita_ams641rw', b'normal')]:
            tree.file(name+'.ko', data, 0o600)

        def check(**opts):
            packages.verify_payload(tree, lock, b'kernel', panel, False, True, True, True, desktop=True, **opts)

        check()
        self.assertRaisesRegex(ValueError, 'unexpected modules', check, haptics=True)
        tree.file(feedback.MODULE, b'driver', 0o600)
        check(haptics=True)
        self.assertRaisesRegex(ValueError, 'unexpected modules', check)
        self.assertRaisesRegex(ValueError, 'unexpected modules', check, haptics=True, resident=True)
        with patch.dict(packages.POWER_MODULES, {'charger': (image.sha(b'power'), b'')}, clear=True):
            tree.file('charger.ko', b'power', 0o600)
            check(haptics=True, resident=True)
            del tree.rows['charger.ko']
        tree.rows[feedback.MODULE] = image.Entry(0o100600, b'changed')
        self.assertRaisesRegex(ValueError, 'changed kernel module', check, haptics=True)

    def test_play_bit_is_diagnostic_for_verified_starts(self):
        text = capture()
        high = re.sub(r'play_clear=\d+', 'play_clear=0', text)
        self.assertEqual(feedback.check_runtime(high)['play_clear'], 0)
        mixed = text.replace('play_clear=9', 'play_clear=8')
        self.assertEqual(feedback.check_runtime(mixed)['play_clear'], 8)
        for change in (text.replace('play_clear=9', 'play_clear=7'),
                       text.replace('play_clear=3', 'play_clear=4'),
                       high.replace('play_clear=0', 'play_clear=1', 1),
                       high.replace('play_clear=0 ', '', 1)):
            self.assertRaises(ValueError, feedback.check_runtime, change)

    def test_kernel_uses_only_the_verified_outer_touchsense_pid(self):
        original = capture()
        inner = int(re.search(r'^OWNER TouchSense pid=(\d+) ', original, re.M)[1])
        text = re.sub(r'^(VIBRA \w+ pid=)\d+', r'\g<1>382', original, flags=re.M)
        self.assertEqual(feedback.check_runtime(text, upstart_owner=(382, inner)),
                         feedback.check_runtime(original))
        for owner in (None, (381, inner), (382, inner+1), (inner, 382)):
            with self.subTest(owner=owner), self.assertRaises(ValueError):
                feedback.check_runtime(text, upstart_owner=owner)
        self.assertRaises(ValueError, feedback.check_runtime, text.replace('pid=382', f'pid={inner}', 1),
                          upstart_owner=(382, inner))

    def test_original_owners_and_two_disjoint_readbacks(self):
        text = capture()
        self.assertEqual(feedback.check_runtime(text),
                         dict(requests=36, starts=9, play_clear=9, notification=2, keyboard=4, peak=12,
                              full=0, expired=9, drive_us=45000, step_us=540000, busy_stop=9, drained=4,
                              notification_drive=dict(requests=6, full=0, expired=2, drive_us=10000, step_us=120000,
                                                      busy_stop=2, drained=1),
                              keyboard_drive=dict(requests=24, full=0, expired=4, drive_us=20000, step_us=240000,
                                                  busy_stop=4, drained=2)))
        for old, new in [('ngf-check=0', 'ngf-check=4'), ('slots=32', 'slots=31'),
                         ('evdev=1', 'timeout=evdev'), ('device=1', 'device=0'),
                         ('busy_stop=8', 'busy_stop=9'), ('drained=4', 'drained=5'),
                         ('drained=2', 'drained=0'), ('busy_stop=4', 'busy_stop=3'),
                         ('full=0', 'full=1'), ('expired=8', 'expired=3'), ('expired=9', 'expired=12'),
                         ('drive_us=40000', 'drive_us=19999'), ('step_us=480000', 'step_us=480001'),
                         ('drive_us=5000', 'drive_us=0'), ('step_us=60000', 'step_us=4999'),
                         ('active=0', 'active=3'), ('errors=0', 'errors=2'), ('peak=12', 'peak=19'),
                         ('starts=8 stops=8', 'starts=7 stops=7'), ('starts=3 stops=3', 'starts=1 stops=1'),
                         ('stops=9', 'stops=8'), ('notification pid=', 'notification pid=9'),
                         ('requests=33', 'requests=10'), ('reply=1', 'reply=0'), ('player=1', 'player=0'),
                         ('maps=1', 'maps=0'), ('NotificationProfile /usr/bin/ngfd', 'NotificationProfile /other'),
                         ('libohm_notification.so=1', 'libohm_notification.so=0'), ('libngfd_immvibe.so=1', ''),
                         ('libmeegofeedback-vibra.so=1', ''), ('libmeegofeedback.so.0=1', ''),
                         ('VIBRA text', 'VIBRA note'), ('VIBRA preparing', 'EXIT immvibed=0\nVIBRA preparing')]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                feedback.check_runtime(text.replace(old, new, 1))

    def test_early_activity_cannot_supply_the_warning_or_keyboard_intervals(self):
        text = capture()
        expected = feedback.check_runtime(text)

        def add_early(match):
            field, count = match.groups()
            extra = dict(requests=88, starts=3, stops=3, expired=3, drive_us=440000,
                         step_us=1320000, play_clear=3)
            return f'{field}={int(count)+extra[field]}'

        first = text.index('VIBRA unlocked')
        early = text[:first] + re.sub(r'\b(requests|starts|stops|expired|drive_us|step_us|play_clear)=(\d+)',
                                     add_early, text[first:])
        result = feedback.check_runtime(early)
        self.assertEqual(result['requests'], expected['requests']+88)
        for key in ('notification', 'keyboard', 'notification_drive', 'keyboard_drive'):
            self.assertEqual(result[key], expected[key])
