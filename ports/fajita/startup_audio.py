"""Original PR1.3 MProgressIndicator, OpenGL theme and interleaved startup movie."""
import io
import json
from pathlib import Path
import re
import struct
import subprocess
import tarfile

from image import require, sha
from core.pr13.desktop_boot import FIRST_BOOT_EXTRA_MS

INPUTS = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
PIN = INPUTS['startup_audio']
PLAYER = INPUTS['startup_player']
DECODER = INPUTS['startup_decoder']
LATE = {name: pin for name, pin in PLAYER.items()
        if name.endswith(('.pvr', '.mp4', '.so')) or name == 'usr/bin/MProgressIndicator'}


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


def install(tree, retail, cache):
    for name in PLAYER:
        retail.include('/'+name, executable=name.startswith(('usr/bin/', 'usr/lib/')))
    for name, pin in DECODER.items():
        package = cache/pin['package']
        require(package.is_file() and sha(package.read_bytes()) == pin['archive_sha256'],
                'missing or changed startup decoder package '+str(package))
        archive = subprocess.check_output(['ar', 'p', package, pin['archive']])
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            data = tar.extractfile(pin['member']).read()
        require(len(data) == pin['size'] and sha(data) == pin['sha256'], 'wrong startup decoder '+name)
        tree.file(name, data, 0o755)


def verify(tree, late):
    for name, pin in (PLAYER | DECODER).items():
        data = late[name] if name in late else tree.resolve(name)
        require(len(data) == pin['size'] and sha(data) == pin['sha256'], 'wrong startup component '+name)
    extract(late[PIN['source'][1:]])
    init = tree.resolve('init')
    still = tree.resolve('bin/startup-logo')
    require(b'/bin/startup-logo' in init and b'BOOT_LOGO readback=' in init and
            b'HARMATTAN / ONEPLUS 6T' not in init and b'/dev/console' not in init and
            b'/usr/share/MProgressIndicator/themes/custom/nokia-logo.jpg' in still and
            b'libjpeg.so.62' in still and b'jpeg_read_scanlines' in still, 'wrong early MPI still')
    adapter = tree.resolve('usr/lib/libfajita-mpi.so')
    require(not {'bin/alert', 'etc/startup.mp3', 'etc/chime.wav'}.intersection(tree.rows) and
            b'/usr/bin/MProgressIndicator' in init and
            b'ximagesink' in adapter and b'_MEEGO_STACKING_LAYER' in adapter, 'wrong startup path')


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


# RGB samples from the locked film, including the first XImage preroll.
# The sink shows the first buffer twice. Movie time starts at buffer 2.
MOVIE_GRID = {1: 2334345223, 25: 3160302899, 50: 81182521, 75: 3258408886,
              100: 4008004959, 101: 3176614020}


def stop_dispatch(init, adapter):
    """Recognise retained images from the actual player binding and supervisor."""
    present = [token in adapter for token in (b'signalfd\0', b'g_io_add_watch\0', b'handle-events\0',
                                              b'MPI bus_return=%u', b'MPI stop=1')]
    present.extend(token in init for token in (b'MPI events=#', b'MPI bus_return=#', b'MPI stop=#'))
    require(all(present) or not any(present), 'incomplete startup stop binding')
    return all(present)


def check_welcome(delay, *, first_boot):
    # group-desktop sleeps five seconds instead of one while the
    # sysconfig-early first-boot marker exists. Keep the same jitter budget.
    minimum = 6000 + (FIRST_BOOT_EXTRA_MS if first_boot else 0)
    require(minimum <= delay < minimum+2000, 'wrong group-desktop startup order')


def check_animation(text, *, dispatched=False, supervised=False, first_boot=False):
    """Require a real MPI window, decoder, end of stream and matching scanout inputs."""
    def once(prefix, pattern):
        rows = re.findall('^'+re.escape(prefix)+'(.*)$', text, re.M)
        result = len(rows) == 1 and re.fullmatch(pattern, rows[0])
        require(result, 'missing or invalid startup report '+prefix)
        return tuple(map(int, result.groups()))

    once('BOOT_LOGO graphics=', '1')
    stride, elapsed = once('BOOT_LOGO readback=', r'1 stride=(\d+) ms=(\d+)')
    require(4320 <= stride <= 4608 and stride % 4 == 0 and elapsed > 0 and
            0 <= text.find('BOOT_LOGO graphics=') < text.find('[OK] PR1.3 logo rc=0\n') <
            text.find('BOOT_LOGO readback=') < text.find('DEVICES_SAMPLED\n') < text.find('MPI start='),
            'missing or late early MPI still')
    player, worker = once('MPI start=', r'(\d+) renderer=(\d+)')
    require(min(player, worker) > 1 and player != worker, 'invalid startup processes')
    for role, module in (('Startup', 'libGLESv2.so'), ('StartupRenderer', 'libgallium-25.2.7.so'),
                         ('StartupSink', 'libgstximagesink.so'), ('StartupDecoder', 'libgstxvid.so'),
                         ('StartupMP3', 'libgstnokiamp3dec.so'), ('StartupSound', 'libgstpulse.so')):
        pid, program = ((worker, '/bin/gles-worker') if role == 'StartupRenderer'
                        else (player, '/usr/bin/MProgressIndicator'))
        once('PROCESS '+role+' ', re.escape(f'{program} pid={pid} QtGui=0 {module}=1 emulation=0'))
        once('OWNER '+role+' ', f'pid={pid} uid=1000 gid=1000')
    once('MPI animation=', '1')
    delay, = once('MPI welcome=', r'1 ms=(\d+)')
    check_welcome(delay, first_boot=first_boot)
    once('MPI layer=', '6')
    boundary, = once('MPI wave_frame=', r'(\d+)')
    once('MPI surface=', '854 depth=24')
    once('MPI decoder=', '1')
    once('MPI sink=', '1')
    once('MPI audio=', '1')
    once('MPI watch=', '1')
    if dispatched:
        once('MPI events=', '0')
        once('MPI bus_return=', '1')
        once('MPI stop=', '1')
        require(0 <= text.find('MPI state=3 result=1\n') < text.index('MPI bus_return=')
                < text.index('MPI stop=') < text.find('MPI state=1 result=1\n'),
                'startup stop outside the bus return and NULL transition')
    end, = once('MPI end=', r'1 ms=(\d+)')
    require(delay+4000 < end < 17500 and
            re.findall(r'^MPI state=(.*)$', text, re.M) in (
                ['3 result=2', '4 result=1', '3 result=1', '1 result=1'],
                ['3 result=2', '4 result=2', '3 result=1', '1 result=1']),
            'incomplete startup pipeline or timeout')
    once('MPI eos=', '1 errors=0')
    if supervised:
        once('MPI reaped=', '1')
        require('EXIT MProgressIndicator=' not in text, 'duplicate player supervisor')
    else:
        once('EXIT MProgressIndicator=', '0')
        require('MPI reaped=' not in text, 'unexpected player supervisor')
    once('EXIT startup-renderer=', '0')
    once('MPI log=1 ', r'textures=3 swaps=[1-9]\d* errors=0')
    once('MPI log=0 ', 'textures=0 swaps=0 errors=0')
    require(not re.search(r'^MPI (?:error|invalid|rejected)=', text, re.M), 'startup renderer or decoder error')
    frames, span, gap = once('MPI movie=', r'(\d+) span=(\d+) gap=(\d+)')
    # The source has 100 frames at 24000/1001 fps. The first image is
    # presented at preroll and again at the start of the pipeline clock.
    require(frames == 101 and abs(span-4129) <= 125 and 0 < gap <= 125,
            'incomplete or stalled startup movie')
    phases = []
    for phase in (0, 1):
        sent, matched, changes, duration, scans = once(
            f'MPI video={phase} ', r'sent=(\d+) matched=(\d+) changes=(\d+) span=(\d+) scans=(\d+)')
        require(sent >= matched >= changes > 0 and scans >= matched and duration > 0,
                'invalid startup frame observations')
        phases.append(dict(sent=sent, matched=matched, changes=changes, span_ms=duration, scans=scans))
    wave, movie = phases
    require(wave['scans'] == movie['scans'] and wave['matched']+movie['matched'] <= movie['scans'] and
            0 < boundary < wave['sent'] and wave['changes'] >= 10 and
            movie['sent'] == frames and movie['span_ms'] == span,
            'missing original startup phases')
    samples = re.findall(r'^MPI frame=(.*)$', text, re.M)
    require(len(samples) == len(MOVIE_GRID), 'missing startup sample')
    for row, (number, digest) in zip(samples, MOVIE_GRID.items(), strict=True):
        sample = re.fullmatch(rf'{number} ms=(\d+) hash=(\d+) shown=([01])', row)
        label = f'startup frame {number}'
        require(sample, label+' has an invalid sample')
        require(sample[2] == str(digest), label+' has the wrong pixel hash')
        expected = max(0, number-2)*1001/24
        require(abs(int(sample[1])-expected) <= 125, label+' is outside the 125 ms timing limit')
        require(sample[3] == '1', label+' has no matching display update')
    require(movie['changes'] >= 95, 'incomplete startup display')
    return dict(player=player, renderer=worker, logo_ms=elapsed, wave_frame=boundary,
                wave=wave, movie=movie, max_gap_ms=gap)
