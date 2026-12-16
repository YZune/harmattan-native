"""Small, synthetic RIFF fixtures. No firmware or audio files required."""
import struct
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import image
import startup_audio as startup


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

    def test_player_and_track_belong_together(self):
        tree = image.Tree()
        player = b'libgstreamer-0.10.so.0 /etc/startup.mp3 mpegaudioparse nokiamp3dec pulsesink'
        tree.file('bin/alert', player, 0o755)
        tree.file('bin/hardware', b'/tmp/observer-ready', 0o755)
        tree.file(startup.TRACK, b'fixed')
        with patch.dict(startup.PIN, mp3_sha256=image.sha(b'fixed')):
            startup.verify(tree)
            for name, data in (('bin/alert', player.replace(b'nokiamp3dec', b'other')),
                               (startup.TRACK, b'changed'), ('etc/chime.wav', b'chat')):
                with patch.dict(tree.rows, {name: image.Entry(0o100644, data)}):
                    self.assertRaises(ValueError, startup.verify, tree)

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
