"""Small, synthetic RIFF fixtures. No firmware or audio files required."""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import image
import startup_audio as startup
import toolchain


def chunk(tag, data):
    return tag + struct.pack('<I', len(data)) + data + b'\0'*(len(data) % 2)


class StartupAudio(unittest.TestCase):
    def test_only_original_audio_packets(self):
        frames = chunk(b'00dc', b'video01wb') + chunk(b'01wb', b'one') + chunk(b'01wb', b'two')
        stream = chunk(b'LIST', b'movi'+frames)
        movie = chunk(b'RIFF', b'AVI '+chunk(b'JUNK', b'01wb')+stream)
        with patch.dict(startup.PIN, sha256=image.sha(movie), mp3_sha256=image.sha(b'onetwo')):
            self.assertEqual(startup.extract(movie), b'onetwo')
            self.assertRaises(ValueError, startup.extract, movie.replace(b'video', b'other'))
            for bad in (stream+stream, stream[:-2], chunk(b'LIST', b'movi'+frames[:-1]),
                        chunk(b'LIST', b'movi'+b'bad'), stream.replace(b'two', b'xxx')):
                changed = chunk(b'RIFF', b'AVI '+bad)
                with patch.dict(startup.PIN, sha256=image.sha(changed)):
                    self.assertRaises(ValueError, startup.extract, changed)

    def test_player_and_movie_belong_together(self):
        tree = image.Tree()
        tree.file('init', b'/usr/bin/MProgressIndicator\0/bin/startup-logo\0BOOT_LOGO readback=', 0o755)
        tree.file('bin/startup-logo', b'/usr/share/MProgressIndicator/themes/custom/nokia-logo.jpg\0'
                  b'libjpeg.so.62\0jpeg_read_scanlines', 0o755)
        tree.file('usr/lib/libfajita-mpi.so', b'ximagesink\0_MEEGO_STACKING_LAYER', 0o755)
        movie = chunk(b'RIFF', b'AVI '+chunk(b'LIST', b'movi'+chunk(b'01wb', b'one')))
        name = startup.PIN['source'][1:]
        late = {name: movie, 'usr/bin/MProgressIndicator': b'player', 'lib/decoder': b'codec'}
        pins = {key: dict(size=len(data), sha256=image.sha(data)) for key, data in late.items()}
        with patch.dict(startup.PIN, sha256=image.sha(movie), mp3_sha256=image.sha(b'one')), \
                patch.dict(startup.PLAYER, pins, clear=True), \
                patch.dict(startup.DECODER, {'lib/decoder': pins['lib/decoder']}, clear=True):
            startup.verify(tree, late)
            for key in late:
                self.assertRaises(ValueError, startup.verify, tree, late | {key: b'wrong'})
            for key in ('bin/alert', 'etc/chime.wav', 'etc/startup.mp3', 'init', 'bin/startup-logo',
                        'usr/lib/libfajita-mpi.so'):
                with patch.dict(tree.rows, {key: image.Entry(0o100644, b'other')}):
                    self.assertRaises(ValueError, startup.verify, tree, late)

    def test_later_music_cannot_cover_missing_startup(self):
        first = 'AUDIO pcm=2 rate=48000 frames=145408 drained=1\nAUDIO gaps=0 interrupted=0\n'
        later = 'AUDIO pcm=2 rate=48000 frames=180224 drained=2\nAUDIO gaps=0 interrupted=0\n'
        self.assertEqual(startup.check_playback(first+later), 145408)
        self.assertEqual(startup.check_playback(first.replace('\n', '\nSENSOR ready=1 wait=10100\n')), 145408)
        for bad in ('', first.replace('145408', '6144'), first.replace('145408', '8192'),
                    first.split('AUDIO gaps')[0], 'AUDIO gaps=0 interrupted=0\n'+first,
                    first.replace('drained=1', 'drained=2'), first.replace('gaps=0', 'gaps=1'),
                    first.replace('interrupted=0', 'interrupted=1'), first.replace('145408', '145409')):
            self.assertRaises(ValueError, startup.check_playback, bad+later)

    @staticmethod
    def report():
        lines = ['BOOT_LOGO graphics=1', '[OK] PR1.3 logo rc=0', 'BOOT_LOGO readback=1 stride=4352 ms=815',
                 'DEVICES_SAMPLED', 'MPI start=120 renderer=119', 'MPI animation=1', 'MPI welcome=1 ms=6020',
                 'MPI layer=6', 'MPI wave_frame=36', 'MPI surface=854 depth=24',
                 'MPI decoder=1', 'MPI sink=1', 'MPI audio=1',
                 'MPI state=3 result=2', 'MPI state=4 result=1', 'MPI state=3 result=1',
                 'MPI state=1 result=1', 'MPI watch=1', 'MPI end=1 ms=14200', 'MPI eos=1 errors=0',
                 'EXIT MProgressIndicator=0', 'EXIT startup-renderer=0',
                 'MPI log=1 textures=3 swaps=400 errors=0', 'MPI log=0 textures=0 swaps=0 errors=0',
                 'MPI movie=101 span=4128 gap=48',
                 'MPI video=0 sent=401 matched=70 changes=51 span=9900 scans=190',
                 'MPI video=1 sent=101 matched=100 changes=96 span=4128 scans=190']
        for role, module in (('Startup', 'libGLESv2.so'), ('StartupRenderer', 'libgallium-25.2.7.so'),
                             ('StartupSink', 'libgstximagesink.so'), ('StartupDecoder', 'libgstxvid.so'),
                             ('StartupMP3', 'libgstnokiamp3dec.so'), ('StartupSound', 'libgstpulse.so')):
            pid, program = ((119, '/bin/gles-worker') if role == 'StartupRenderer'
                            else (120, '/usr/bin/MProgressIndicator'))
            lines += [f'PROCESS {role} {program} pid={pid} QtGui=0 {module}=1 emulation=0',
                      f'OWNER {role} pid={pid} uid=1000 gid=1000']
        for frame, digest in startup.MOVIE_GRID.items():
            timestamp = max(0, frame-2)*1001//24
            lines.append(f'MPI frame={frame} ms={timestamp} hash={digest} shown=1')
        return '\n'.join(lines)+'\n'

    def test_player_stop_glib_watch(self):
        libdir = subprocess.check_output(['pkg-config', '--variable=libdir', 'glib-2.0'], text=True).strip()
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/'mpi-exit'
            subprocess.run([toolchain.rustc(), '--edition=2024', '--test', '-Dwarnings',
                            Path(__file__).resolve().parents[1]/'mpi_exit.rs',
                            '-L', libdir, '-lglib-2.0', '-o', exe], check=True)
            subprocess.run([exe], check=True, timeout=10)

    def test_stop_binding_is_derived_from_both_binaries(self):
        init = b'MPI events=# MPI bus_return=# MPI stop=#'
        adapter = b'signalfd\0g_io_add_watch\0handle-events\0MPI bus_return=%u MPI stop=1'
        self.assertTrue(startup.stop_dispatch(init, adapter))
        self.assertFalse(startup.stop_dispatch(b'old', b'old'))
        for pair in ((init, b'old'), (b'old', adapter), (init, adapter[1:])):
            with self.assertRaises(ValueError):
                startup.stop_dispatch(*pair)

    def test_stop_must_follow_bus_return_and_precede_the_original_null_transition(self):
        old = self.report()
        markers = 'MPI events=0\nMPI bus_return=1\nMPI stop=1\n'
        text = old.replace('MPI state=1 ', markers+'MPI state=1 ')
        startup.check_animation(text, dispatched=True)
        for bad in (old, text.replace('stop=1', 'stop=0'), text.replace(markers, markers*2),
                    text.replace(markers, 'MPI events=0\nMPI stop=1\nMPI bus_return=1\n'),
                    text.replace('events=0', 'events=1'), text.replace('bus_return=1', 'bus_return=2'),
                    old+markers, text.replace('MProgressIndicator=0', 'MProgressIndicator=137'),
                    text.replace('MPI state=1 result=1\n', ''), text.replace('eos=1', 'eos=0')):
            with self.assertRaises(ValueError):
                startup.check_animation(bad, dispatched=True)

    def test_first_boot_adds_the_original_four_seconds_only_to_the_welcome_wait(self):
        report = self.report().replace('EXIT MProgressIndicator=0', 'MPI reaped=1')
        for first, begin in ((False, 6000), (True, 10000)):
            for delay in (begin, begin+1999):
                startup.check_welcome(delay, first_boot=first)
            for delay in (begin-1, begin+2000):
                self.assertRaises(ValueError, startup.check_welcome, delay, first_boot=first)
        first = report.replace('ms=6020', 'ms=11585').replace('ms=14200', 'ms=16209')
        startup.check_animation(first, supervised=True, first_boot=True)
        self.assertRaises(ValueError, startup.check_animation, first, supervised=True)
        for bad in (report, first.replace('ms=16209', 'ms=17500')):
            self.assertRaises(ValueError, startup.check_animation, bad, supervised=True, first_boot=True)

    def test_player_has_exactly_one_supervisor(self):
        old = self.report()
        current = old.replace('EXIT MProgressIndicator=0', 'MPI reaped=1')
        startup.check_animation(current, supervised=True)
        self.assertRaises(ValueError, startup.check_animation, current)
        for bad in (old, old+'MPI reaped=1\n', current+'MPI reaped=1\n',
                    current.replace('MPI reaped=1', 'MPI reaped=0'),
                    current.replace('EXIT startup-renderer=0', 'EXIT startup-renderer=1')):
            self.assertRaises(ValueError, startup.check_animation, bad, supervised=True)

    def test_logo_precedes_the_hardware_pack(self):
        text = self.report()
        self.assertEqual(startup.check_animation(text)['logo_ms'], 815)
        for bad in ('graphics=0', 'readback=0', 'stride=4321', 'stride=4224', 'ms=0', 'rc=1'):
            key = bad.split('=')[0]
            field = next(item for item in text.split() if item.startswith(key+'='))
            self.assertRaises(ValueError, startup.check_animation, text.replace(field, bad, 1))
        late = text.replace('DEVICES_SAMPLED\n', '') + 'DEVICES_SAMPLED\n'
        self.assertRaises(ValueError, startup.check_animation, late)

    def test_error_is_not_end_of_stream(self):
        text = self.report()
        self.assertEqual(startup.check_animation(text)['movie']['matched'], 100)
        # A correct preroll upload can still lack a matching display update.
        # Distinguish that failure from wrong pixels or a late submission.
        for before, after, reason in (('shown=1', 'shown=0', 'has no matching display update'),
                                      ('hash=', 'hash=0', 'has the wrong pixel hash'),
                                      ('frame=1 ms=0', 'frame=1 ms=126', 'is outside the 125 ms timing limit'),
                                      ('shown=1', 'shown=2', 'has an invalid sample')):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, 'startup frame 1 ' + reason):
                startup.check_animation(text.replace(before, after, 1))
        edge = text.replace('frame=1 ms=0', 'frame=1 ms=125')
        self.assertEqual(startup.check_animation(edge)['movie']['matched'], 100)
        for before, after in (('wave_frame=36', 'wave_frame=0'), ('wave_frame=36', 'wave_frame=401'),
                              ('MProgressIndicator=0', 'MProgressIndicator=72'), ('layer=6', 'layer=0'),
                              ('eos=1', 'eos=0'), ('errors=0', 'errors=1'), ('ms=6020', 'ms=80'),
                              ('state=4 result=1', 'state=4 result=0'), ('ms=14200', 'ms=17500'),
                              ('movie=101', 'movie=99'), ('movie=101', 'movie=102'),
                              ('gap=48', 'gap=501'), ('span=4128', 'span=400'),
                              ('changes=51', 'changes=0'), ('uid=1000', 'uid=0'), ('renderer=119', 'renderer=120'),
                              ('libgstxvid.so=1', 'libgstxvid.so=0'), ('textures=3', 'textures=0'),
                              ('MPI end=1', 'MPI end=0'), ('matched=100', 'matched=102'),
                              ('shown=1', 'shown=0'), ('frame=25', 'frame=24'), ('hash=', 'hash=9'),
                              ('frame=50 ms=', 'frame=50 ms=5'), ('changes=96', 'changes=40')):
            with self.subTest(before=before):
                self.assertRaises(ValueError, startup.check_animation, text.replace(before, after))
        for extra in ('MPI wave_frame=36\n', 'MPI layer=6\n', 'MPI eos=1 errors=0\n', 'MPI rejected=4 bytes=0\n'):
            self.assertRaises(ValueError, startup.check_animation, text+extra)
