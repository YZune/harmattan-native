"""The original PR1.3 MProgressIndicator audio stream, without the OMAP video path."""
import json
from pathlib import Path
import re
import struct
import subprocess

from image import require, sha

PIN = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['startup_audio']
TRACK = 'etc/startup.mp3'


def chunks(data):
    offset = 0
    while offset < len(data):
        require(offset + 8 <= len(data), 'truncated startup chunk')
        tag, size = struct.unpack_from('<4sI', data, offset)
        start = offset + 8
        offset = start + size + (size & 1)
        require(offset <= len(data), 'truncated startup data')
        yield tag, data[start:start+size]


def extract(movie):
    # Despite its suffix the locked PR1.3 file is a RIFF AVI. Copy stream 01
    # byte-for-byte. No host decoder, resampling, fades or volume changes.
    require(sha(movie) == PIN['sha256'] and movie[:4] == b'RIFF' and movie[8:12] == b'AVI ' and
            int.from_bytes(movie[4:8], 'little') == len(movie)-8, 'wrong PR1.3 startup movie')
    lists = [body[4:] for tag, body in chunks(movie[12:]) if tag == b'LIST' and body[:4] == b'movi']
    require(len(lists) == 1, 'missing or duplicate startup stream')
    audio = b''.join(frame for tag, frame in chunks(lists[0]) if tag == b'01wb')
    require(sha(audio) == PIN['mp3_sha256'], 'wrong PR1.3 startup audio')
    return audio


def install(tree, retail):
    _, inode, _ = retail.resolve(PIN['source'])
    movie = subprocess.check_output([retail.debugfs, '-R', f'cat <{inode}>', retail.fs],
                                    stderr=subprocess.PIPE)
    tree.file(TRACK, extract(movie))


def verify(tree):
    program = tree.resolve('bin/alert')
    require(sha(tree.resolve(TRACK)) == PIN['mp3_sha256'] and
            all(word in program for word in (b'libgstreamer-0.10.so.0', b'/etc/startup.mp3',
                                              b'mpegaudioparse', b'nokiamp3dec', b'pulsesink')) and
            'etc/chime.wav' not in tree.rows and b'/tmp/observer-ready' in tree.resolve('bin/hardware'),
            'wrong PR1.3 startup player or audio')


def check_playback(text):
    # Check the first drain, before later media can add to the counters.
    # The 4.2 s original contains a long quiet tail. A short chat alert or
    # a missed start cannot pass on its own by merely advancing ALSA.
    # PID 1 may forward unrelated sensor or panel messages between the
    # worker's two lines. Match the first pair in emission order.
    rows = re.findall(r'^AUDIO ((?:pcm|gaps)=.*)$', text, re.M)
    first = rows and re.fullmatch(r'pcm=2 rate=48000 frames=(\d+) drained=1', rows[0])
    require(first and 96000 <= int(first[1]) <= 204800 and int(first[1]) % 1024 == 0 and
            len(rows) >= 2 and rows[1] == 'gaps=0 interrupted=0',
            'missing or interrupted startup audio')
    return int(first[1])
