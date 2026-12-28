# SPDX-License-Identifier: GPL-2.0-only
"""Convert one local track in a recoverable Mac helper session."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared import host_resources, host_work
from image import require

LIMIT = 48 << 20


def convert(config, source, output):
    sessions = Path(config['sessions']).resolve(strict=True)
    host_work.durable(sessions)
    host_work.REGISTRY = sessions/'.harmattan-tmp'
    require(config['lame'] and source.is_file() and not source.is_symlink(), 'expected local audio')
    host_resources.check_space(sessions, 0.5)
    with host_work.session(sessions) as work:
        wav, mp3 = work/'audio.wav', work/'audio.mp3'
        env = os.environ | host_work.environment(work)
        for command in (['/usr/bin/afconvert', '-f', 'WAVE', '-d', 'LEI16@44100', '-c', '2', source, wav],
                        [config['lame'], '--silent', '-V', '2', '--tt', source.stem, wav, mp3]):
            host_work.checked(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        require(0 < mp3.stat().st_size <= LIMIT, 'converted file exceeds transfer limit')
        with mp3.open('rb') as stream:
            shutil.copyfileobj(stream, output, length=1 << 20)


if __name__ == '__main__':
    os.umask(0o077)
    destination = sys.stdout.buffer
    # Recovery messages must never be mixed with the audio stream.
    with contextlib.redirect_stdout(sys.stderr):
        settings = json.loads(Path(sys.argv[1]).read_bytes())
        convert(settings, Path(sys.argv[2]), destination)
