"""PR1.3 sound service, board profile and native owner evidence."""
from pathlib import Path
import stat
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hardware
import image
import pulse_service as pulse


class AudioService(unittest.TestCase):
    def test_overlay_uses_only_the_effective_retail_job_and_module_directory(self):
        import pr13_layer
        import upstart
        tree = image.Tree()
        reference = b'call profile\noriginal media profile\n'
        source = dict(source='/'+pulse.REFERENCE, sha256=image.sha(reference))
        self.enterContext(patch.object(pulse, 'PINS', {pulse.REFERENCE: dict(source, size=len(reference))}))
        tree.file(pulse.REFERENCE, reference)
        tree.file('etc/passwd', pulse.ACCOUNT)
        tree.file('etc/group', pulse.GROUP)
        tree.file('bin/hardware', b'/bin/pulse-output\0')
        tree.file('bin/pulse-output', b'fajita.monitor\0pa_simple_read\0')
        tree.file('bin/screen-service', b'StepsUpdated\0ListenForSignal\0/var/run/pulse/dbus-socket\0')
        for name in pulse.audio.DAEMONS:
            if name.startswith('etc/pulse/'):
                tree.file(name, b'input')
        pulse.install(tree, sound=True)
        pr13_layer._pulse_files(tree, reference)
        tree.file('pr13-board/etc/passwd', pulse.ACCOUNT)
        tree.file('pr13-board/etc/group', pulse.GROUP)
        path = 'pr13-board/etc/init/pulseaudio.conf'
        tree.file(path, (upstart.OVERLAY_PULSE_COMMAND+'\n').encode()*2)
        meta = dict(pr13_overlay={}, upstart='networks', sources=pulse.audio.JOBS | {pulse.REFERENCE: source})
        pulse.verify(tree, meta, {})
        for name, data in ((path, (upstart.PULSE_COMMAND+'\n').encode()*2),
                           (path, upstart.OVERLAY_PULSE_COMMAND.encode()),
                           ('pr13-board/etc/group', b'pulse:x:0:\n'),
                           ('pr13-board/'+pulse.PROFILE, b'changed')):
            with self.subTest(name=name), patch.dict(tree.rows, {name: image.Entry(0o100644, data)}), \
                    self.assertRaisesRegex(ValueError, 'OverlayFS PulseAudio'):
                pulse.verify(tree, meta, {})

    def test_desktop_excludes_second_server(self):
        diagnostic = set(hardware.paths(False))
        desktop = set(hardware.paths(False, desktop=True))
        self.assertNotIn('bin/pulseaudio', desktop)
        self.assertLessEqual({'bin/pulseaudio', 'xl/lib/module-pipe-sink.so', 'xl/lib/libpulsecore-17.0.so'},
                             diagnostic - desktop)
        self.assertIn('xl/lib/libpulsecommon-17.0.so', desktop)
        self.assertIn(pulse.SERVER, pulse.LATE)
        self.assertEqual(pulse.PINS[pulse.SERVER]['source'], '/usr/bin/pulseaudio')
        for module in pulse.MODULES.values():
            self.assertIn('lib/'+module, pulse.LATE)
        profile = pulse.SCRIPT.decode().splitlines()
        self.assertEqual([line.split()[1] for line in profile if line.startswith('load-module ')],
                         ['module-null-sink', 'module-dbus-protocol', 'module-meego-parameters',
                          'module-meego-mainvolume.so', 'module-match', 'module-native-protocol-unix'])
        self.assertIn('auth-anonymous=no', profile[-1])
        self.assertIn('auth-group=pulse-access', profile[-1])
        self.assertIn('access=local', profile[3])

    def test_stream_restore_after_dbus_before_native_clients(self):
        self.assertEqual(pulse.profile(False), pulse.SCRIPT)
        lines = pulse.profile(True).splitlines()
        self.assertEqual(len(lines), len(pulse.SCRIPT.splitlines())+1)
        self.assertTrue(lines[-2].startswith(b'load-module module-stream-restore '))
        self.assertIn(b'restore_muted=no restore_device=no', lines[-2])
        self.assertIn(b'module-native-protocol-unix', lines[-1])
        self.assertIn(b'auth-anonymous=no', lines[-1])
        self.assertIn('lib/module-stream-restore.so', pulse.LATE)

    def test_parameters_resolve_relative_to_mode_directory(self):
        tree = image.Tree()
        first = b'x-maemo.mainvolume.call = "0:-3500,1:0"\n'
        reference = first + b'x-maemo.mainvolume.media = "0:-30000,1:0"\n'
        tree.file(pulse.REFERENCE, reference)
        with patch.dict(pulse.PINS, {pulse.REFERENCE: dict(sha256=image.sha(reference))}):
            pulse.install(tree)
            self.assertRaises(ValueError, pulse.steps, reference+b' ')
        self.assertEqual(tree.rows[pulse.ROUTE].data, b'../../algs/mainvolume/speaker')
        self.assertEqual(tree.target(pulse.ROUTE), pulse.SPEAKER)
        restored = image.Tree()
        restored.rows = image.unpack(tree.pack())
        self.assertEqual(restored.resolve(pulse.ROUTE),
                         first+b'x-maemo.mainvolume.media = "0:-30000,1:-2408,2:-1806,3:-1454,4:-1204,5:-1010"\n')
        self.assertEqual(restored.resolve(pulse.REFERENCE), reference)

    def test_relative_link_validation(self):
        for target in (b'../../../etc/file', b'.././file', b'/../file', b'x/../z', b'../missing', b'../b/y'):
            tree = image.Tree()
            tree.file('a/file', b'1')
            tree.file('etc/file', b'2')
            tree.file('a/b/z', b'3')
            tree.insert('a/b/y', image.Entry(stat.S_IFLNK | 0o777, target))
            self.assertRaises(ValueError, tree.pack)
        tree = image.Tree()
        self.assertRaises(ValueError, tree.link, 'a/b', '/../foo', relative=True)
        tree.link('a/b', '/a/c', relative=True)
        tree.link('a/c', '/a/b', relative=True)
        self.assertRaises(ValueError, tree.pack)

    def test_only_the_locked_local_profile_and_original_server(self):
        tree = image.Tree()
        reference = b'call profile\noriginal media profile\n'
        tree.file(pulse.REFERENCE, reference)
        tree.file('etc/passwd', pulse.ACCOUNT)
        tree.file('etc/group', pulse.GROUP)
        tree.file('bin/hardware', b'/usr/bin/pulseaudio\0--system\0--disallow-exit=yes\0'
                  b'--disallow-module-loading=yes\0/bin/pulse-output\0/etc/pulse/fajita.pa\0')
        tree.file('bin/pulse-output', b'fajita.monitor\0pa_simple_read\0')
        tree.file('bin/screen-service', b'StepsUpdated\0ListenForSignal\0/var/run/pulse/dbus-socket\0')
        late = {pulse.SERVER: b'test audio server'}
        pins = {name: dict(source='/'+name, size=len(data), sha256=image.sha(data))
                for name, data in {**late, pulse.REFERENCE: reference}.items()}
        meta = dict(sources={name: dict(source=pin['source'], sha256=pin['sha256']) for name, pin in pins.items()})
        with patch.object(pulse, 'PINS', pins):
            pulse.install(tree)
            pulse.verify(tree, meta, late)
            self.assertRaises(ValueError, pulse.verify, tree, meta, {pulse.SERVER: b'another server'})
            for name, extra in (('etc/passwd', b'pulse:x:0:0:root:/:/bin/false\n'),
                                ('etc/group', b'pulse-access:x:1003:root\n'), (pulse.PROFILE, b'load-module other\n'),
                                ('bin/screen-service', b'dbus_server_listen\0'), ('bin/hardware', b'/run/music\0'),
                                ('etc/pulse/default.pa', b'load-module other\n'), ('bin/pulseaudio', b'another')):
                original = tree.rows.get(name, image.Entry(stat.S_IFREG))
                row = image.Entry(original.mode, original.data+extra)
                with patch.dict(tree.rows, {name: row}):
                    self.assertRaises(ValueError, pulse.verify, tree, meta, late)
            with patch.dict(tree.rows, {pulse.ROUTE: image.Entry(stat.S_IFLNK, ('/'+pulse.SPEAKER).encode())}):
                self.assertRaises(ValueError, pulse.verify, tree, meta, late)

    @staticmethod
    def server_report(*, overlay=False):
        text = ('AUDIO pr13=110 monitor=112 worker=113\nAUDIO server=1 fifo=1\n'
                'PULSE peer=110 steps=6 current=1\n'
                'BUS system org.pulseaudio.Server pid=110 other=0\n')
        modules = pulse.MODULES.copy()
        if overlay:
            modules['StreamRestore'] = 'module-stream-restore.so'
        else:
            text += 'AUDIO arm32=0\n'
        for role, module in modules.items():
            text += f'PROCESS {role} /usr/bin/pulseaudio pid=110 QtGui=0 {module}=1 emulation=0\n'
            text += f'OWNER {role} pid=110 uid=1002 gid=1002\n'
        return text

    def test_server_and_volume_evidence(self):
        text = self.server_report()
        self.assertEqual(pulse.check_runtime(text+'EXIT screen-service=0\n'), dict(pid=110, steps=6, initial=1))
        for bad in (text.replace('peer=110', 'peer=111'), text.replace('steps=6', 'steps=20'),
                    text.replace('current=1', 'current=0'), text.replace('other=0', 'other=1'),
                    text.replace('worker=113', 'worker=112'), text.replace('monitor=112', 'monitor=1'),
                    text.replace('arm32=0', 'arm32=1'), text.replace('fifo=1', 'fifo=0'),
                    text.replace('uid=1002', 'uid=0', 1), text.replace('gid=1002', 'gid=1000'),
                    text.replace('/usr/bin/pulseaudio', '/bin/pulseaudio'),
                    text.replace('module-meego-mainvolume.so=1', 'module-meego-mainvolume.so=0'),
                    text.replace('MainVolume pid=110', 'MainVolume pid=115'),
                    text.replace('Server pid=110 other', 'Server pid=114 other'),
                    text+'AUDIO direct=1\n', text+'AUDIO monitor_exit=0\n', text+'EXIT screen-service=33\n',
                    text+'PULSE peer=110 steps=6 current=1\n', text+'AUDIO fifo=0 errno=1\n'):
            self.assertRaises(ValueError, pulse.check_runtime, bad)

    def test_overlay_requires_original_player_and_separate_pcm_check(self):
        import startup_audio
        from ports.fajita.tests.test_startup_audio import overlay_report

        server = self.server_report(overlay=True)
        text = server + overlay_report()
        expected = dict(pid=110, steps=6, initial=1)
        self.assertEqual(pulse.check_runtime(text, overlay=True), expected)
        self.assertRaises(ValueError, pulse.check_runtime, text)
        self.assertRaises(ValueError, pulse.check_runtime, self.server_report(), overlay=True)
        interrupted = text.replace('gaps=0 interrupted=0', 'gaps=0 interrupted=1')
        self.assertNotEqual(interrupted, text)
        self.assertEqual(pulse.check_runtime(interrupted, overlay=True), expected)
        self.assertRaises(ValueError, startup_audio.check_playback, interrupted)

        for before, after in (
                ('MPI exit status=0 signal=0', 'MPI exit status=1 signal=0'),
                ('MPI eos=1 errors=0', 'MPI eos=1 errors=0\nMPI eos=1 errors=0'),
                ('MPI bus_return=1', 'MPI bus_return=0'),
                ('MPI movie=101', 'MPI movie=100'),
                ('libgstpulse.so=1', 'libgstpulse.so=0'),
                ('OWNER Startup pid=120 uid=1000', 'OWNER Startup pid=120 uid=0'),
                ('monitor=112', 'monitor=120'), ('worker=113', 'worker=120'),
                ('module-stream-restore.so=1', 'module-stream-restore.so=0'),
                ('uid=1002', 'uid=1000'), ('peer=110', 'peer=111'),
                ('org.pulseaudio.Server pid=110', 'org.pulseaudio.Server pid=111')):
            with self.subTest(field=before):
                self.assertIn(before, text)
                self.assertRaises(ValueError, pulse.check_runtime, text.replace(before, after, 1), overlay=True)
        for bad in (text+'AUDIO arm32=0\n', text+'AUDIO arm32=1\n', text+'AUDIO direct=1\n',
                    overlay_report()+server, server):
            self.assertRaises(ValueError, pulse.check_runtime, bad, overlay=True)
