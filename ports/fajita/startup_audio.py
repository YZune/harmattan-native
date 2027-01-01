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
    install_decoder(tree, cache)


def install_decoder(tree, cache):
    for name, pin in DECODER.items():
        package = cache/pin['package']
        require(package.is_file() and sha(package.read_bytes()) == pin['archive_sha256'],
                'missing or changed startup decoder package '+str(package))
        archive = subprocess.check_output(['ar', 'p', package, pin['archive']])
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            data = tar.extractfile(pin['member']).read()
        require(len(data) == pin['size'] and sha(data) == pin['sha256'], 'wrong startup decoder '+name)
        tree.file(name, data, 0o755)


def verify(tree, late, *, overlay=False):
    for name, pin in (DECODER if overlay else PLAYER | DECODER).items():
        data = late[name] if name in late else tree.resolve(name)
        require(len(data) == pin['size'] and sha(data) == pin['sha256'], 'wrong startup component '+name)
    if not overlay:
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
    require(not re.search(r'^AUDIO movie_error=', text, re.M) and
            first and 96000 <= int(first[1]) <= 204800 and int(first[1]) % 1024 == 0 and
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


def _startup_records(text):
    def once(prefix, pattern):
        rows = re.findall('^'+re.escape(prefix)+'(.*)$', text, re.M)
        result = len(rows) == 1 and re.fullmatch(pattern, rows[0])
        require(result, 'missing or invalid startup report '+prefix)
        return tuple(map(int, result.groups()))
    return once


def _logo(text, once):
    once('BOOT_LOGO graphics=', '1')
    stride, elapsed = once('BOOT_LOGO readback=', r'1 stride=(\d+) ms=(\d+)')
    require(4320 <= stride <= 4608 and stride % 4 == 0 and elapsed > 0 and
            0 <= text.find('BOOT_LOGO graphics=') < text.find('[OK] PR1.3 logo rc=0\n') <
            text.find('BOOT_LOGO readback=') < text.find('DEVICES_SAMPLED\n') < text.find('MPI start='),
            'missing or late early MPI still')
    return elapsed


def _player_ids(once):
    player, worker = once('MPI start=', r'(\d+) renderer=(\d+)')
    require(min(player, worker) > 1 and player != worker, 'invalid startup processes')
    return player, worker


def _player(once):
    player, worker = _player_ids(once)
    for role, module in (('Startup', 'libGLESv2.so'), ('StartupRenderer', 'libgallium-25.2.7.so'),
                         ('StartupSink', 'libgstximagesink.so'), ('StartupDecoder', 'libgstxvid.so'),
                         ('StartupMP3', 'libgstnokiamp3dec.so'), ('StartupSound', 'libgstpulse.so')):
        pid, program = ((worker, '/bin/gles-worker') if role == 'StartupRenderer'
                        else (player, '/usr/bin/MProgressIndicator'))
        once('PROCESS '+role+' ', re.escape(f'{program} pid={pid} QtGui=0 {module}=1 emulation=0'))
        once('OWNER '+role+' ', f'pid={pid} uid=1000 gid=1000')
    return player, worker


def _movie(text, once, boundary):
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
    return wave, movie, gap


def check_animation(text, *, dispatched=False, supervised=False, first_boot=False):
    """Require a real MPI window, decoder, end of stream and matching scanout inputs."""
    once = _startup_records(text)
    elapsed = _logo(text, once)
    player, worker = _player(once)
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
    wave, movie, gap = _movie(text, once, boundary)
    return dict(player=player, renderer=worker, logo_ms=elapsed, wave_frame=boundary,
                wave=wave, movie=movie, max_gap_ms=gap)


_HOME_TIMEOUT_MS = 20_000


def check_overlay_animation(text, *, replay=False, panel_lifecycle=False, preview=False):
    """Validate the original job-owned lifecycle, including the PIDFD exit.

    start-celluid waits for VIDEO_END. Only DESKTOP_VISIBLE stops the
    player, well after EOS and the pipeline's transition to NULL. The
    legacy worker's 17.5 s forced stop does not run in this namespace.
    """
    from upstart import CELL_WAIT_MS

    require(bool(re.search(r'^UI_CHECK ', text, re.M)) == replay, 'wrong retail player mode')
    evidence = inspect_overlay_animation(text, panel_lifecycle=panel_lifecycle, preview=preview)
    for field in ('owners', 'fifo', 'pidfd', 'pipeline', 'scanout', 'window', 'desktop', 'audio'):
        require(evidence[field], 'invalid retail startup '+field)
    facts = evidence['facts']
    # The retained first-boot captures all have six texture uploads.
    # Bound player residency separately from the bridge's own clock.
    require(facts['textures'] == 6, 'wrong retail startup texture count')
    minimum = _HOME_TIMEOUT_MS + FIRST_BOOT_EXTRA_MS
    require(re.search(r'^CELL_WAIT first_boot=1 ', text, re.M) and
            minimum < facts['finish_ms'] < minimum + CELL_WAIT_MS,
            'wrong retail first-boot player lifetime')
    return dict(**facts, signal_sender='unverified')


def inspect_overlay_animation(text, *, panel_lifecycle=False, preview=False):
    """Report separate retail observations. No receipt identifies the signal
    sender or the original welcome delay, so this cannot certify check_animation.
    Only fixed labels and aggregate timing or frame counts leave this function.
    """
    from upstart import CELL, CELL_WAIT_MS, FIFO, OVERLAY_FIFO_LIBC, PLAYER
    once = _startup_records(text)
    facts, issues = {}, ['signal-unobserved']
    result = dict(facts=facts, issues=issues)
    launch = 'xsession/ui-startup/start-celluid'

    def ordered(*markers):
        places = [text.index('\n'+mark) for mark in markers]
        require(places == sorted(set(places)), 'wrong player observation order')

    def statuses(phase, expected):
        start, end = 'UP control='+phase, 'UP end='+phase
        once(start+' ', 'rc=0')
        once(end, '')
        left = text.index('\n'+start+' rc=0\n') + len(start+' rc=0\n') + 1
        right = text.index('\n'+end+'\n')
        require(left < right, 'reversed status markers')
        block = text[left:right]
        require(block and not re.search(r'^UP (?:control|end)=', block, re.M), 'invalid status block')
        for name, state in expected.items():
            require(re.findall('^'+re.escape(name)+r'\s(.*)$', block, re.M) == [state],
                    'unexpected player status')

    def owners():
        player, _ = _player(once)
        once('DESK job='+PLAYER+' ', f'pid={player} group=default channels=2')
        outer, parent = once('DESK player ', rf'outer=(\d+) inner={player} parent=(\d+)')
        require(min(outer, parent) > 1 and parent != outer, 'wrong player owner')
        once('UP init=session ', f'outer={parent} inner=1 parent=1')
        statuses('player', {PLAYER: f'start/running, process {player}'})
        ordered('DESK job='+PLAYER+' ', 'MPI start=', 'OWNER Startup ', 'OWNER StartupRenderer ',
                'DESK player ', 'UP control=player ', 'UP end=player', 'UP init=session ')

    def fifo():
        require(result['owners'], 'unknown player')
        player, renderer = once('MPI start=', r'(\d+) renderer=(\d+)')
        outer, parent = once('DESK player ', rf'outer=(\d+) inner={player} parent=(\d+)')
        reader, = once('FIFO reader=', r'(\d+) pipe=1')
        once('PROCESS StartupFifo ', re.escape(
            f'/bin/busybox pid={reader} QtGui=0 {OVERLAY_FIFO_LIBC}=1 emulation=0'))
        once('OWNER StartupFifo ', f'pid={reader} uid=0 gid=0')
        cell, = once('OWNER CellUI ', r'pid=(\d+) uid=1000 gid=1000')
        once('PROCESS CellUI ', re.escape(
            f'/usr/bin/celluid pid={cell} QtGui=1 libcellular-qt.so.1=1 emulation=0'))
        require(re.findall(r'^\[OK\] CellUI owner rc=0\n(\d+)$', text, re.M) == [str(cell)] and
                min(reader, cell) > 1 and len({player, renderer, reader, cell}) == 4,
                'wrong reader or Cell UI identity')
        expected = {FIFO: reader, CELL: cell}
        seen = {parent, outer}
        for job, pid in expected.items():
            prefix = 'UP owner=session job='+job+' '
            owner, = once(prefix, rf'outer=(\d+) inner={pid} parent={parent}')
            require(owner > 1 and owner not in seen, 'invalid guest owner')
            seen.add(owner)
            ordered('UP init=session ', prefix, 'UP control=session ')
        statuses('session', {**{job: f'start/running, process {pid}' for job, pid in expected.items()},
                             PLAYER: f'start/running, process {player}', launch: 'start/running'})
        ordered('MPI start=', 'FIFO reader=', 'OWNER StartupFifo ', 'DESK player ',
                'UP end=player', 'UP control=session ', 'UP end=session')

    def observed_wait():
        recorded, entered, checked = once(
            'MPI cell-wait=', r'observed recorded=(\d+) phase=(?:early|session)(?:-after-post-start)? '
                              r'entered=(\d+) checked=(\d+)')
        # These are the worker's CLOCK_MONOTONIC samples. Its animation
        # timer starts before entering session and ends after this check.
        # The bridge has its own start, so its elapsed time is not a bound.
        elapsed, = once('MPI finished ', r'ms=([1-9]\d*)')
        require(entered <= recorded <= checked <= entered+elapsed,
                'player lifetime shorter than the observed session interval')
        return recorded, entered, checked

    def pidfd():
        once('MPI exit ', 'status=0 signal=0')
        elapsed, = once('MPI finished ', r'ms=([1-9]\d*)')
        if re.search(r'^MPI cell-wait=observed ', text, re.M):
            observed_wait()
        require(not re.search(r'^(?:MPI (?:still-running|reaped=|end=)|EXIT MProgressIndicator=|DESK stopped )',
                              text, re.M), 'unexpected player supervisor')
        ordered('MPI start=', 'UP end=player', 'UP end=session', 'MPI exit ', 'MPI finished ',
                'UP init=final ', 'UP control=final ', 'UP end=final', 'UP control=stop ')
        parent, = once('UP init=session ', r'outer=(\d+) inner=1 parent=1')
        once('UP init=final ', f'outer={parent} inner=1 parent=1')
        final = {PLAYER: 'stop/waiting'}
        for job in (FIFO, CELL):
            outer, pid = once('UP owner=session job='+job+' ', rf'outer=(\d+) inner=(\d+) parent={parent}')
            once('UP owner=final job='+job+' ', f'outer={outer} inner={pid} parent={parent}')
            ordered('UP init=final ', 'UP owner=final job='+job+' ', 'UP control=final ')
            final[job] = f'start/running, process {pid}'
        statuses('final', final)
        facts['finish_ms'] = elapsed
        if elapsed >= 17500:
            issues.append('legacy-residency')

    def pipeline():
        for name in ('decoder', 'sink', 'audio', 'watch', 'bus_return', 'stop'):
            once('MPI '+name+'=', '1')
        once('MPI events=', '0')
        once('MPI log=0 ', 'textures=0 swaps=0 errors=0')
        once('MPI eos=', '1 errors=0')
        require(not re.search(r'^(?:MPI (?:error|invalid|rejected|animation|welcome)=|FIFO VIDEO_END=|'
                              r'AUDIO arm32=)', text, re.M), 'invalid player evidence')
        require(re.findall(r'^MPI state=(.*)$', text, re.M) in (
            ['3 result=2', '4 result=1', '3 result=1', '1 result=1'],
            ['3 result=2', '4 result=2', '3 result=1', '1 result=1']), 'wrong playbin state')
        # The worker re-encodes stderr after pidfd exit. The EOS count
        # follows both log summaries and is not a timestamp for the event.
        ordered('MPI finished ', 'MPI state=3 result=2', 'MPI state=4 result=', 'MPI frame=101 ',
                'MPI state=3 result=1', 'MPI bus_return=', 'MPI state=1 result=1', 'MPI movie=',
                'MPI stop=', 'MPI log=0 ', 'MPI eos=')
        issues.append('legacy-stop-order')

    def scanout():
        elapsed = _logo(text, once)
        once('MPI layer=', '6')
        once('MPI surface=', '854 depth=24')
        boundary, = once('MPI wave_frame=', r'(\d+)')
        textures, = once('MPI log=1 ', r'textures=([1-9]\d*) swaps=[1-9]\d* errors=0')
        once('MPI log=0 ', 'textures=0 swaps=0 errors=0')
        once('EXIT startup-renderer=', '0')
        wave, movie, gap = _movie(text, once, boundary)
        flips, = once('KMS flips=', r'([1-9]\d*) readbacks=[1-9]\d* restored=1')
        once('GPU completed=', rf'{flips} dispatch_ms=[1-9]\d* fallback=0')
        require(movie['scans'] <= flips, 'more scanouts than flips')
        ordered('MPI log=1 ', 'MPI wave_frame=', 'MPI frame=1 ', 'MPI frame=101 ',
                'MPI movie=', 'MPI video=0 ', 'MPI video=1 ', 'MPI log=0 ', 'EXIT startup-renderer=')
        facts.update(logo_ms=elapsed, wave_frame=boundary, wave_changes=wave['changes'],
                     movie_frames=movie['sent'], movie_changes=movie['changes'],
                     span_ms=movie['span_ms'], max_gap_ms=gap, textures=textures)
        if textures != 3:
            issues.append('legacy-textures')

    def window():
        require(result['fifo'] and result['pipeline'], 'missing original VIDEO_END consumer')
        recorded, entered, checked = observed_wait()
        # Older reports have no marker evidence and only qualify for the ordinary wait.
        extra = FIRST_BOOT_EXTRA_MS if re.search(r'^CELL_WAIT first_boot=1 ', text, re.M) else 0
        start, deadline, check, stamp = once(
            'CELL_WAIT ', r'(?:first_boot=[01] )?start=(\d+) deadline=(\d+) check=(\d+) stamp=(\d+) root=1 allowed=1')
        require(0 <= start <= entered <= recorded == stamp <= deadline == start+_HOME_TIMEOUT_MS+extra and
                recorded <= checked <= check and deadline < check <= deadline+CELL_WAIT_MS,
                'invalid no-modem wait')
        early = 'MPI cell-wait=observed recorded='+str(recorded)+' phase=early' in text
        ordered('UP end=player', 'MPI cell-wait=' if early else 'UP end=session',
                'UP init=session ' if early else 'MPI cell-wait=', 'CELL_WAIT ', 'MPI exit ')
        facts['window_margin_ms'] = deadline - recorded

    def desktop():
        require(result['window'] and result['pidfd'] and result['scanout'], 'incomplete desktop handoff')
        once('PANEL controls=', 'ready')
        once('MODE desktop=', 'ready')
        once('EXIT bridge=', '0')
        require('Home timeout' not in text, 'timed out before desktop')
        replay = re.search(r'^UI_CHECK ', text, re.M)
        if replay or panel_lifecycle:
            import upstart
            require(not (replay and panel_lifecycle), 'unexpected panel replay')
            first = upstart.overlay_display_exit(text, replay=bool(replay), preview=preview)
        else:
            first = 'EXIT bridge='
        gate = 'WM overlay_init_ms=' if replay else first
        # check_view reaps the renderer with WNOHANG. The bridge reports
        # LOCK_DESKTOP independently. Require both after the player's EOS
        # summary and before the replay begins or the panel bridge exits.
        ordered('CELL_WAIT ', 'MPI exit ', 'MPI finished ', 'MPI eos=', 'MODE desktop=', gate)
        ordered('MPI eos=', 'EXIT startup-renderer=', gate)
        if replay:
            ordered(gate, 'WM replay_after=INIT_DONE', 'UI_TEST image=0 ', first)
        else:
            ordered('PANEL controls=', 'CELL_WAIT ', gate, 'UP control=final ')
        if replay or panel_lifecycle:
            ordered(first, '[OK] Modem final ' if preview else '[OK] Offline final ', 'UP control=final ', 'VIEWER_EXIT=finished')

    def audio():
        # Check the same first drain as check_playback, even if a later
        # client reports a second valid pair. Sensor messages may interleave.
        _player_ids(once)
        start = re.search(r'^MPI start=', text, re.M)
        first = re.search(r'^AUDIO pcm=', text, re.M)
        require(start and first and start.start() < first.start(), 'PCM drain before player start')
        facts['pcm_frames'] = check_playback(text)

    for check in (owners, fifo, pidfd, pipeline, scanout, window, desktop, audio):
        try:
            check()
        except ValueError:
            issues.append(check.__name__)
            result[check.__name__] = False
        else:
            result[check.__name__] = True
    return result
