import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import video


class VideoTests(unittest.TestCase):
    def test_sample_is_a_deterministic_silent_motion_jpeg_avi(self):
        data = video.clip()
        self.assertEqual(data, video.clip())
        self.assertEqual(video.samples(), {'etc/Sample.avi': data})
        self.assertEqual(data[:4], b'RIFF')
        self.assertEqual(struct.unpack_from('<I', data, 4)[0], len(data) - 8)
        self.assertEqual(data[8:16], b'AVI LIST')
        self.assertNotIn(b'01wb', data)
        self.assertNotIn(b'auds', data)
        offset = data.index(b'avih')
        fields = struct.unpack_from('<10I4I', data, offset + 8)
        self.assertEqual(fields[4], video.SAMPLE_FRAMES)
        self.assertEqual(fields[8:10], video.SAMPLE_SIZE)
        self.assertEqual(fields[0], 1000000 // video.SAMPLE_FPS)
        stream = data.index(b'strh') + 8
        self.assertEqual(data[stream:stream+8], b'vidsMJPG')
        self.assertEqual(struct.unpack_from('<II', data, stream + 20), (1, video.SAMPLE_FPS))
        self.assertEqual(struct.unpack_from('<I', data, stream + 32)[0], video.SAMPLE_FRAMES)
        movi = data.index(b'movi')
        frame_tag = data.index(b'00dc', movi)
        frame_size = struct.unpack_from('<I', data, frame_tag + 4)[0]
        frame = data[frame_tag+8:frame_tag+8+frame_size]
        self.assertEqual(frame[:2], b'\xff\xd8')
        self.assertEqual(frame[-2:], b'\xff\xd9')
        sof = frame.index(b'\xff\xc0')
        height, width = struct.unpack_from('>HH', frame, sof + 5)
        self.assertEqual((width, height), video.SAMPLE_SIZE)
        idx = data.index(b'idx1')
        self.assertEqual(struct.unpack_from('<I', data, idx + 4)[0], video.SAMPLE_FRAMES * 16)

    def test_sample_exists_only_in_the_video_probe(self):
        samples = video.samples()
        with patch.object(video, 'FILES', {}), patch.object(video, 'LATE', {}), \
                patch.object(video, 'XVID', {'size': 1, 'sha256': video.sha(b'x')}):
            for enabled in (False, True):
                files = {'init': b'ramfs', 'bin/xbridge': b''}
                late = {'usr/lib/fajita-mpi/libgstxvid.so': b'x'}
                if enabled:
                    files.update(samples)
                    files.update({'init': b'ramfs /etc/Sample.avi /home/user/MyDocs/Movies /run/video-played',
                                  'bin/xbridge': b'WM video= /run/video-played'})
                tree = SimpleNamespace(rows=files, resolve=files.__getitem__)
                meta = dict(sources={}, hardware={'desktop': True},
                            probe='video' if enabled else 'search')
                video.verify(tree, meta, late)
                for name in samples:
                    if enabled:
                        files[name] = b'wrong'
                        with self.assertRaises(ValueError):
                            video.verify(tree, meta, late)
                        del files[name]

    def test_frame_pins_cover_every_video_view(self):
        self.assertEqual(set(video.PAGES), set(video.VIDEO_SHOTS))
        self.assertEqual(len(set(video.PAGES.values())), 3)

    def test_query_constructor_dispatch_stays_scoped_to_video(self):
        root = Path(__file__).resolve().parents[1]
        compat = (root/'launcher-compat.c').read_text()
        session = (root/'session.h').read_text()
        query = (root/'video-query.cpp').read_text()
        self.assertIn('setenv("LD_PRELOAD", "/usr/lib/libfajita-session.so '
                      '/usr/lib/libfajita-dcp.so" RASTER_EXTRA, 1)', session)
        self.assertNotIn('/usr/lib/libfajita-query.so', session)
        self.assertEqual(compat.count('fajita_query_forward'), 1)
        branch = compat.index('if (application == VIDEO) {')
        self.assertLess(branch, compat.index('dlsym(RTLD_DEFAULT, "fajita_query_forward")'))
        self.assertLess(branch, compat.index('real(self, query, type);'))
        self.assertIn('else if (id == VIDEO)\n        plugin = "/usr/lib/libfajita-query.so";', compat)
        self.assertEqual(compat.count('plugin = "/usr/lib/libfajita-query.so"'), 1)
        self.assertEqual(query.count('abort();'), 1)
        self.assertIn('original QSparqlQuery constructor', query)

    def test_flow_binds_the_original_window_to_indexed_metadata(self):
        lines = ['OWNER Video pid=41 uid=1000 gid=1000']
        lines += [f'WM video={shot} pid=41' for shot in video.VIDEO_SHOTS]
        lines += ['BOOSTED Video /usr/bin/video-suite pid=41',
                  'PROCESS VideoQuery /usr/bin/applauncherd.bin pid=41 QtGui=1 '
                  'libfajita-query.so=1 emulation=0',
                  'OWNER VideoQuery pid=41 uid=1000 gid=1000',
                  'PROCESS CallState /sbin/mce pid=77 QtGui=0 libcallstate.so=1 emulation=0',
                  'OWNER CallState pid=77 uid=1000 gid=1000',
                  '[OK] PR1.3 call state rc=0', 'none', 'normal', '',
                  '[OK] PR1.3 VideoSuite owner rc=0', '41', '',
                  '[OK] PR1.3 video index rc=0', 'Results:',
                  '  57, Sample.avi, video/x-msvideo, 8, 320, 176, '
                  'file:///home/user/MyDocs/Movies/Sample.avi', '']
        text = '\n'.join(lines) + '\n'
        self.assertEqual(video.check_flow(text), dict(videos=1, duration=8, size=[320, 176]))
        for old, new in (
                ('libfajita-query.so=1', 'libfajita-query.so=0'),
                ('PROCESS VideoQuery /usr/bin/applauncherd.bin pid=41',
                 'PROCESS VideoQuery /usr/bin/applauncherd.bin pid=42'),
                ('BOOSTED Video /usr/bin/video-suite', 'BOOSTED Video /usr/bin/other'),
                ('PROCESS VideoQuery /usr/bin/applauncherd.bin', 'PROCESS VideoQuery /usr/bin/camera-ui'),
                ('OWNER VideoQuery pid=41', 'OWNER VideoQuery pid=42'),
                ('OWNER VideoQuery pid=41 uid=1000 gid=1000\n', '')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                video.check_flow(text.replace(old, new, 1))
        for old, new in (('pid=41', 'pid=42'), ('Sample.avi, video/x-msvideo', 'Other.avi, video/x-msvideo'),
                         ('320, 176', '320, 240'), ('Results:\n', 'Results:\n  57, Extra\n'),
                         ('rc=0', 'rc=2'), ('41\n\n', '43\n\n'),
                         ('libcallstate.so=1', 'libcallstate.so=0'), ('none\nnormal', 'none\nactive'),
                         ('[OK] PR1.3 call state rc=0\n', '')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                video.check_flow(text.replace(old, new, 1))


if __name__ == '__main__':
    unittest.main()
