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


def overlay_report():
    """Synthetic IDs and times for one complete, retail-supervised player."""
    common = StartupAudio.report().splitlines()
    modules = [line for line in common if line.startswith(('PROCESS ', 'OWNER '))]
    frames = [line for line in common if line.startswith('MPI frame=')]
    def jobs(phase, state):
        return [f'UP init={phase} outer=160 inner=1 parent=1',
                f'UP owner={phase} job=xsession/fifo-to-initctl outer=280 inner=130 parent=160',
                f'UP owner={phase} job=xsession/celluid outer=290 inner=140 parent=160',
                f'UP control={phase} rc=0', f'xsession/mprogressindicator {state}',
                'xsession/ui-startup/start-celluid start/running',
                'xsession/celluid start/running, process 140',
                'xsession/fifo-to-initctl start/running, process 130', f'UP end={phase}']

    running = 'start/running, process 120'
    return '\n'.join([
        *common[:4], 'DESK job=xsession/mprogressindicator pid=120 group=default channels=2',
        'MPI start=120 renderer=119', *modules[:4], 'FIFO reader=130 pipe=1',
        'PROCESS StartupFifo /bin/busybox pid=130 QtGui=0 /lib/libc-2.10.1.so=1 emulation=0',
        'OWNER StartupFifo pid=130 uid=0 gid=0', 'DESK player outer=270 inner=120 parent=160',
        'UP control=player rc=0', 'xsession/mprogressindicator '+running, 'UP end=player',
        *modules[4:], 'MPI cell-wait=observed recorded=23000 phase=early entered=16000 checked=23001',
        *jobs('session', running),
        'PROCESS CellUI /usr/bin/celluid pid=140 QtGui=1 libcellular-qt.so.1=1 emulation=0',
        'OWNER CellUI pid=140 uid=1000 gid=1000', '[OK] CellUI owner rc=0', '140',
        'AUDIO pcm=2 rate=48000 frames=145408 drained=1', 'AUDIO gaps=0 interrupted=0',
        'PRESENT updates=1 contacts=0', 'PANEL controls=ready',
        'CELL_WAIT start=10000 deadline=30000 check=30001 stamp=23000 root=1 allowed=1',
        'MPI exit status=0 signal=0', 'MPI finished ms=26000',
        'MPI log=1 textures=6 swaps=400 errors=0', 'MPI layer=6', 'MPI decoder=1',
        'MPI audio=1', 'MPI expose=0', 'MPI events=0', 'MPI sink=1', 'MPI watch=1',
        'MPI surface=854 depth=24', 'MPI wave_frame=36', 'MPI state=3 result=2',
        frames[0], 'MPI state=4 result=1', *frames[1:], 'MPI state=3 result=1',
        'MPI bus_return=1', 'MPI state=1 result=1', 'MPI movie=101 span=4128 gap=48',
        'MPI stop=1', 'MPI video=0 sent=401 matched=70 changes=51 span=26900 scans=190',
        'MPI video=1 sent=101 matched=100 changes=96 span=4128 scans=190',
        'MPI log=0 textures=0 swaps=0 errors=0', 'MPI eos=1 errors=0',
        'EXIT startup-renderer=0', 'MODE desktop=ready', 'EXIT bridge=0',
        *jobs('final', 'stop/waiting'), 'UP control=stop rc=0', 'UP end=stop',
        'KMS flips=220 readbacks=7 restored=1', 'GPU completed=220 dispatch_ms=42 fallback=0', ''])


class StartupAudio(unittest.TestCase):
    def test_overlay_acceptance_requires_the_measured_retail_lifecycle(self):
        text = overlay_report().replace('CELL_WAIT ', 'CELL_WAIT first_boot=1 ').replace(
            'deadline=30000 check=30001', 'deadline=34000 check=34001')
        result = startup.check_overlay_animation(text)
        self.assertEqual((result['movie_frames'], result['textures'], result['pcm_frames']), (101, 6, 145408))
        self.assertEqual(result['signal_sender'], 'unverified')
        self.assertRaises(ValueError, startup.check_animation, text, dispatched=True, supervised=True)
        self.assertRaises(ValueError, startup.check_overlay_animation, overlay_report())
        for old, new in (
                ('MPI finished ms=26000', 'MPI finished ms=24000'),
                ('MPI finished ms=26000', 'MPI finished ms=34000'),
                ('textures=6', 'textures=3'), ('textures=6', 'textures=7'),
                ('MPI exit status=0', 'MPI exit status=1'),
                ('MPI state=1 result=1', 'MPI stop=1\nMPI state=1 result=1'),
                ('MPI eos=1 errors=0', 'MPI eos=1 errors=1'),
                ('changes=96', 'changes=94'), ('gap=48', 'gap=126'),
                ('first_boot=1', 'first_boot=0'), ('stamp=23000', 'stamp=23001'),
                ('PROCESS StartupSound', 'missing'), ('frames=145408', 'frames=8192'),
                ('MPI finished', 'AUDIO arm32=0\nMPI finished')):
            self.assertIn(old, text)
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                startup.check_overlay_animation(text.replace(old, new))

    def test_offline_panel_display_drain_is_bounded_by_the_real_player_and_final_checks(self):
        text = overlay_report().replace('CELL_WAIT ', 'CELL_WAIT first_boot=1 ').replace(
            'deadline=30000 check=30001', 'deadline=34000 check=34001')
        peer, bridge = 'EXIT screen-service=0\n', 'EXIT bridge=0\n'
        for first, last in ((peer, bridge), (bridge, peer)):
            early = text.replace(bridge, first+'[OK] Offline final rc=0\n')+'VIEWER_EXIT=finished\n'
            late = early+last
            for valid in (early.replace(first, first+last), late):
                self.assertEqual(startup.check_overlay_animation(valid, panel_lifecycle=True)['textures'], 6)
            for bad in (early, late+last, late+first, late.replace(first, ''), late.replace(last, last.replace('=0', '=5')),
                        early.replace('UP control=final ', last+'UP control=final '),
                        late.replace(first, '').replace('MODE desktop=', first+'MODE desktop='),
                        late.replace(first, '').replace('EXIT startup-renderer=', first+'EXIT startup-renderer=')):
                self.assertRaises(ValueError, startup.check_overlay_animation, bad, panel_lifecycle=True)
        self.assertRaises(ValueError, startup.check_overlay_animation, text.replace(bridge, peer)+bridge)

    def test_replay_controls_and_usb_drain_are_independent_of_the_player(self):
        text = overlay_report().replace('CELL_WAIT ', 'CELL_WAIT first_boot=1 ').replace(
            'deadline=30000 check=30001', 'deadline=34000 check=34001')
        controls = 'PANEL controls=ready\n'
        gate = 'WM overlay_init_ms=39870\nWM replay_after=INIT_DONE\nUI_TEST image=0 label=home\n'
        peer, bridge = 'EXIT screen-service=0\n', 'EXIT bridge=0\n'
        text = 'UI_CHECK isolated=1\n'+text.replace(controls, '').replace(bridge, gate+'[OK] Offline final rc=0\n')
        text += 'VIEWER_EXIT=finished\n'
        for first, last in ((peer, bridge), (bridge, peer)):
            for marker in ('CELL_WAIT ', 'WM overlay_init_ms=', '[OK] Offline final '):
                early = text.replace(marker, controls+marker).replace('[OK] Offline final ', first+'[OK] Offline final ')
                late = early+last
                self.assertTrue(startup.inspect_overlay_animation(late)['desktop'])
                self.assertEqual(startup.check_overlay_animation(late, replay=True)['textures'], 6)
                preview = late.replace('[OK] Offline final ', '[OK] Modem final ')
                self.assertEqual(startup.check_overlay_animation(preview, replay=True, preview=True)['textures'], 6)
                self.assertRaises(ValueError, startup.check_overlay_animation, late, replay=True, preview=True)
                self.assertRaises(ValueError, startup.check_overlay_animation, preview, replay=True)
                self.assertRaises(ValueError, startup.check_overlay_animation, late)
                for bad in (early, late.replace(first, ''), late.replace(last, last.replace('=0', '=1')),
                            early.replace('UP control=final ', last+'UP control=final '), late.replace(controls, '')+controls):
                    self.assertRaises(ValueError, startup.check_overlay_animation, bad, replay=True)

    def test_renderer_reaping_and_desktop_notification_join_before_replay(self):
        panel = overlay_report().replace('CELL_WAIT ', 'CELL_WAIT first_boot=1 ').replace(
            'deadline=30000 check=30001', 'deadline=34000 check=34001')
        gate = 'WM overlay_init_ms=39870\n'
        replay = 'UI_CHECK isolated=1\n'+panel.replace(
            'EXIT bridge=0\n', gate+'WM replay_after=INIT_DONE\nUI_TEST image=0 label=home\n'
            'EXIT bridge=0\nEXIT screen-service=0\n[OK] Offline final rc=0\n')+'VIEWER_EXIT=finished\n'
        exit_ok = 'EXIT startup-renderer=0\n'
        ready = 'MODE desktop=ready\n'
        for text, boundary, scripted in ((panel, 'EXIT bridge=0\n', False), (replay, gate, True)):
            def check(row):
                return startup.check_overlay_animation(row, replay=scripted)

            reordered = text.replace(exit_ok+ready, ready+exit_ok)
            self.assertNotEqual(text, reordered)
            self.assertEqual(check(text), check(reordered))
            for marker in (exit_ok, ready):
                missing = text.replace(marker, '')
                for bad in (missing, text.replace(marker, marker*2),
                            missing.replace('MPI eos=', marker+'MPI eos='),
                            missing.replace(boundary, boundary+marker)):
                    self.assertRaises(ValueError, check, bad)
            self.assertRaises(ValueError, check, reordered.replace(exit_ok, 'EXIT startup-renderer=1\n'))

    def test_overlay_animation_observations_never_claim_legacy_receipts(self):
        report = overlay_report()
        result = startup.inspect_overlay_animation(report)
        for name in ('owners', 'pidfd', 'fifo', 'pipeline', 'window', 'scanout', 'desktop', 'audio'):
            self.assertIs(result[name], True)
        self.assertEqual(result['issues'], ['signal-unobserved', 'legacy-residency',
                                            'legacy-stop-order', 'legacy-textures'])
        self.assertEqual(result['facts'], dict(
            logo_ms=815, wave_frame=36, wave_changes=51, movie_frames=101, movie_changes=96,
            span_ms=4128, max_gap_ms=48, textures=6, finish_ms=26000, window_margin_ms=7000,
            pcm_frames=145408))
        self.assertRaises(ValueError, startup.check_animation, report, dispatched=True, supervised=True)
        self.assertFalse(startup.inspect_overlay_animation(self.report())['desktop'])
        marker = 'MPI cell-wait=observed recorded=23000 phase=early entered=16000 checked=23001\n'
        session = report.replace(marker, '').replace(
            'UP end=session\n', 'UP end=session\n'+marker.replace('phase=early', 'phase=session'))
        self.assertTrue(startup.inspect_overlay_animation(session)['window'])
        for phase in ('early', 'early-after-post-start'):
            edge = report.replace('phase=early', 'phase='+phase).replace(
                '23000', '30000').replace('23001', '30000')
            self.assertEqual(startup.inspect_overlay_animation(edge)['facts']['window_margin_ms'], 0)
        # PID values are unique only within their own namespace.
        remapped = report.replace('outer=270 ', 'outer=7 ').replace(
            'outer=280 ', 'outer=120 ').replace('outer=290 ', 'outer=8 ')
        self.assertEqual(startup.inspect_overlay_animation(remapped), result)

    def test_overlay_first_boot_home_deadline_requires_the_observed_marker(self):
        report = overlay_report()
        first = report.replace('deadline=30000 check=30001', 'deadline=34000 check=34001')
        for marker, text in (('', report), ('first_boot=0 ', report), ('first_boot=1 ', first)):
            for candidate in (report, first):
                proof = startup.inspect_overlay_animation(candidate.replace('CELL_WAIT ', 'CELL_WAIT '+marker))
                self.assertEqual(proof['window'], candidate == text)
                self.assertEqual(proof['desktop'], candidate == text)
        first = first.replace('CELL_WAIT ', 'CELL_WAIT first_boot=1 ')
        for bad in (first.replace('first_boot=1', 'first_boot=2'), first.replace('first_boot=1', 'first_boot=01'),
                    first.replace('first_boot=1', 'first_boot=1 first_boot=1'),
                    first.replace('deadline=34000', 'deadline=33999'), first.replace('check=34001', 'check=44001')):
            self.assertFalse(startup.inspect_overlay_animation(bad)['window'])

    def test_overlay_player_lifetime_covers_the_worker_observation(self):
        report = overlay_report()
        marker = 'MPI cell-wait=observed recorded=23000 phase=early entered=16000 checked=23001\n'
        late = report.replace(marker, '').replace(
            'UP end=session\n', 'UP end=session\n'+marker.replace('phase=early', 'phase=session'))
        for text in (report, late):
            for elapsed in (1, 7000, 7001, 17500, 26000):
                with self.subTest(early=text == report, elapsed=elapsed):
                    proof = startup.inspect_overlay_animation(
                        text.replace('MPI finished ms=26000', f'MPI finished ms={elapsed}'))
                    for name in ('pidfd', 'window', 'desktop'):
                        self.assertEqual(proof[name], elapsed >= 7001)
                    self.assertEqual('finish_ms' in proof['facts'], elapsed >= 7001)
                    self.assertEqual('legacy-residency' in proof['issues'], elapsed >= 17500)
        # No successful stamp was taken on this path. The pidfd status
        # remains independently observable but it cannot justify a wait.
        failed = report.replace('observed recorded=23000', 'handoff recorded=0')
        proof = startup.inspect_overlay_animation(failed)
        self.assertTrue(proof['pidfd'])
        self.assertFalse(proof['window'])
        self.assertFalse(proof['desktop'])

    def test_overlay_audio_requires_the_first_drain_after_player_start(self):
        report = overlay_report()
        pair = 'AUDIO pcm=2 rate=48000 frames=145408 drained=1\nAUDIO gaps=0 interrupted=0\n'
        start = 'MPI start=120 renderer=119\n'
        pcm, gaps = pair.splitlines(keepends=True)
        early = report.replace(pair, '').replace(start, pair+start)
        for bad in (pair+report, early, start+early, report.replace(start, ''),
                    report.replace(start, 'MPI start=0 renderer=119\n'),
                    report.replace(start, 'MPI start=120 renderer=1\n'),
                    report.replace(start, 'MPI start=120 renderer=120\n'),
                    report.replace(pair, '').replace(start, pcm+start+gaps)):
            proof = startup.inspect_overlay_animation(bad)
            self.assertFalse(proof['audio'])
            self.assertNotIn('pcm_frames', proof['facts'])
        mixed = report.replace(pair, pair.replace('\nAUDIO gaps=', '\nSENSOR update=1\nAUDIO gaps='))
        self.assertEqual(startup.inspect_overlay_animation(mixed)['facts']['pcm_frames'], 145408)
        self.assertTrue(startup.inspect_overlay_animation(report.replace('PROCESS Startup ', ''))['audio'])

    def test_overlay_animation_rejects_wrong_or_repeated_evidence(self):
        text = overlay_report()
        for name, old, new in [
                ('owners', 'OWNER Startup pid=120 uid=1000', 'OWNER Startup pid=120 uid=0'),
                ('owners', 'outer=270 ', 'outer=1 '), ('owners', 'parent=160', 'parent=1'),
                ('owners', 'inner=120', 'inner=121'), ('owners', 'libgstpulse.so=1', 'libgstpulse.so=0'),
                ('owners', 'UP end=player', 'UP end=player\nUP end=player'),
                ('fifo', 'reader=130 pipe=1', 'reader=130 pipe=0'),
                ('fifo', 'outer=280', 'outer=270'), ('fifo', 'inner=130', 'inner=120'),
                ('fifo', 'OWNER StartupFifo pid=130 uid=0', 'OWNER StartupFifo pid=130 uid=1000'),
                ('fifo', 'start-celluid start/running', 'start-celluid start/post-start'),
                ('fifo', 'UP control=session rc=0', 'UP control=session rc=0\nxsession/celluid stop/waiting'),
                ('pidfd', 'status=0 signal=0', 'status=-1 signal=0'),
                ('pidfd', 'status=0 signal=0', 'status=0 signal=9'),
                ('pidfd', 'MPI finished', 'MPI reaped=1\nMPI finished'),
                ('pidfd', 'mprogressindicator stop/waiting', 'mprogressindicator start/running, process 120'),
                ('pidfd', 'UP owner=final job=xsession/celluid outer=290',
                 'UP owner=final job=xsession/celluid outer=291'),
                ('pipeline', 'MPI bus_return=1', 'MPI bus_return=2'),
                ('pipeline', 'MPI bus_return=1', 'MPI bus_return=1\nMPI bus_return=1'),
                ('pipeline', 'eos=1 errors=0', 'eos=1 errors=1'),
                ('pipeline', 'MPI stop=1', 'MPI animation=1\nMPI stop=1'),
                ('pipeline', 'MPI stop=1', 'FIFO VIDEO_END=130 player=120\nMPI stop=1'),
                ('pipeline', 'MPI stop=1', ''), ('pipeline', 'MPI stop=1', 'MPI stop=1\nMPI stop=1'),
                ('pipeline', 'MPI log=0 textures=0 swaps=0 errors=0', ''),
                ('pipeline', 'MPI log=0 textures=0 swaps=0 errors=0', 'MPI log=0 incomplete=1'),
                ('pipeline', 'MPI log=0 textures=0 swaps=0 errors=0', 'MPI log=0 textures=0 swaps=0 errors=1'),
                ('scanout', 'movie=101', 'movie=100'), ('scanout', 'gap=48', 'gap=126'),
                ('scanout', 'changes=96', 'changes=94'), ('scanout', 'shown=1', 'shown=0'),
                ('scanout', 'frame=1 ms=0', 'frame=1 ms=126'),
                ('scanout', 'hash=2334345223', 'hash=2334345224'),
                ('scanout', 'GPU completed=220', 'GPU completed=219'),
                ('window', 'phase=early', 'phase=session'), ('window', 'entered=16000', 'entered=24000'),
                ('window', 'root=1', 'root=0'), ('window', 'allowed=1', 'allowed=0'),
                ('window', 'stamp=23000', 'stamp=22999'), ('window', 'deadline=30000', 'deadline=30001'),
                ('window', 'check=30001', 'check=40001'), ('window', 'check=30001', 'check=30000'),
                ('desktop', 'MODE desktop=ready', 'Home timeout\nMODE desktop=ready'),
                ('desktop', 'EXIT bridge=0', 'EXIT bridge=11'),
                ('audio', 'interrupted=0', 'interrupted=1'),
                ('audio', 'AUDIO pcm=', 'AUDIO movie_error=1\nAUDIO pcm=')]:
            with self.subTest(component=name, field=old, mutation=new):
                bad = text.replace(old, new, 1)
                self.assertNotEqual(bad, text)
                report = startup.inspect_overlay_animation(bad)
                self.assertFalse(report[name])
                self.assertIn(name, report['issues'])
                if name == 'audio':
                    self.assertRaises(ValueError, startup.check_playback, bad)
                else:
                    self.assertFalse(report['desktop'])
        for a, b in [('UP control=session rc=0', 'UP end=session'),
                     ('MPI exit status=0 signal=0', 'MODE desktop=ready')]:
            swapped = text.replace(a, '@').replace(b, a).replace('@', b)
            self.assertFalse(startup.inspect_overlay_animation(swapped)['desktop'])
        late = text.replace('MPI stop=1\n', '').replace('MPI eos=1', 'MPI stop=1\nMPI eos=1')
        self.assertFalse(startup.inspect_overlay_animation(late)['pipeline'])

    @unittest.skipIf(sys.platform == 'win32', 'requires Unix descriptors')
    def test_overlay_audio_meter_consumes_real_log_in_chunks_and_rejects_replacement(self):
        sound = (Path(toolchain.SRC)/'sound.h').read_text()
        start = sound.index('struct audio_progress {')
        abi = sound[start:sound.index('\n#endif', start)].replace('"/tmp/', '"')
        code = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int metadata(int rc, struct stat *st) {
    if (!rc) st->st_uid = st->st_gid = 0; /* Root in the RAM image. */
    return rc;
}
#define fstat(fd, st) metadata(fstat(fd, st), st)
#define lstat(path, st) metadata(lstat(path, st), st)
''' + abi + r'''
int main(void) {
    umask(0077);
    struct audio_progress progress = {0};
    FILE *log = fopen("mpi.log", "w");
    assert(log);
    for (int i = 0; i < 4096; ++i)
        fputs("padding\n", log);
    fputs("MPI upload=1 time=3 hash=45\nMPI eos=1\nMPI bus_", log);
    assert(!fflush(log));
    for (int i = 1; i <= 5; ++i) {
        struct audio_update u = movie_audio(&progress);
        assert(u.playing && !u.tested && !u.report_error);
        if (i < 5) assert(progress.offset == 8192u*i);
    }
    struct audio_progress replaced = progress;
    fputs("return=1\n", log);
    assert(!fclose(log));
    struct audio_update u = movie_audio(&progress);
    assert(!u.playing && u.tested && !u.report_error && access("mpi-done", F_OK));
    assert(!rename("mpi.log", "saved"));
    log = fopen("mpi.log", "w");
    assert(log);
    for (int i = 0; i < 4096; ++i)
        fputs("padding\n", log);
    fputs("MPI upload=1 time=3 hash=45\nMPI eos=1\nMPI bus_return=1\n", log);
    assert(!fclose(log));
    u = movie_audio(&replaced);
    assert(u.playing && !u.tested && u.report_error);
    assert(!symlink("mpi.log", "mpi-done"));
    u = movie_audio(&replaced);
    assert(u.playing && !u.tested && !u.report_error);
    assert(!unlink("mpi-done") && !close(open("mpi-done", O_CREAT|O_EXCL|O_WRONLY, 0600)));
    u = movie_audio(&replaced);
    assert(!u.playing && u.tested && !u.report_error && replaced.failed);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'meter'
            archive = toolchain.rust_library(Path(tmp), 'upstart', target=None, overlay=True, setup=True)
            gc = '-Wl,-dead_strip' if sys.platform == 'darwin' else '-Wl,--gc-sections'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-x', 'c', '-', '-x', 'none', gc,
                            archive, '-o', exe], input=code, text=True, check=True)
            subprocess.run([exe], cwd=tmp, check=True, timeout=5)

    @unittest.skipIf(sys.platform == 'win32', 'requires Unix descriptor and file mode APIs')
    def test_overlay_player_reads_real_stop_past_the_old_record_limit(self):
        source = (Path(toolchain.SRC)/'startup_session.h').read_text()
        gl = (Path(toolchain.SRC)/'compositor_log.h').read_text()

        def function(text, start):
            pos = text.index(start)
            return text[pos:text.index('\n}', pos)+2]+'\n'

        code = r'''
#define _GNU_SOURCE
#define FAJITA_LINUX_739
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int mpi_eos, mpi_error;
#define say printf
''' + function(gl, 'static int gl_log_matches(') + function(gl, 'static int gl_image_release_failure(') + r'''
#ifdef PR13_OVERLAY
''' + function(source, 'static int up_owned_log(').replace('st->st_uid != uid', 'st->st_uid != getuid()+uid') + r'''
#endif
static char *read_line(char *s, int n, FILE *f) {
    static int changed;
    if (getenv("READ_FAILURE")) return NULL;
    if (!changed && getenv("GROW")) {
        FILE *extra = fopen("mpi.log", "a");
        if (!extra || fputs("extra\n", extra) < 0 || fclose(extra)) exit(1);
        changed = 1;
    }
    return fgets(s, n, f);
}
#define fgets read_line
''' + function(source, 'static void indicator_log(').replace('"/tmp/', '"') + r'''
int main(void) {
    indicator_log(0);
    printf("MPI eos=%d errors=%d\n", mpi_eos, mpi_error);
}
'''
        # First-boot client log. EGL surface and shared_swap are not forwarded.
        rows = ['EGL surface=854x480 depth=24', 'EGL shared_swap=1', 'MPI layer=6', 'MPI decoder=1',
                'MPI audio=1', 'MPI expose=0', 'MPI events=0', 'MPI sink=1', 'MPI watch=1',
                'MPI surface=854 depth=24', 'MPI wave_frame=71', 'MPI state=3 result=2',
                *['MPI upload=0 time=1 hash=2']*905, 'MPI state=4 result=1',
                *(f'MPI upload={i} time={i} hash=3' for i in range(1, 102)),
                'MPI eos=1', 'MPI state=3 result=1', 'MPI bus_return=1', 'MPI state=1 result=1',
                'MPI movie=101 span=4132 gap=46']
        self.assertEqual(len(rows), 1024)
        body = ('\n'.join(rows)+'\n').encode()
        stop = b'MPI stop=1\n'
        complete = 'MPI log=0 textures=0 swaps=0 errors=0\n'
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/'client'

            def observe(data, **env):
                (Path(folder)/'mpi.log').write_bytes(data)
                return subprocess.check_output([exe], cwd=folder, env=env, timeout=5, text=True)

            for overlay in (False, True):
                flags = ['-DPR13_OVERLAY'] if overlay else []
                subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', *flags, '-x', 'c', '-', '-o', exe],
                               input=code, text=True, check=True)
                self.assertEqual(observe(stop).count('MPI stop=1\n'), 1)
                result = observe(body+stop)
                self.assertEqual(result.count('MPI stop=1\n'), int(overlay))
                self.assertIn(complete, result)
                self.assertIn('MPI video=0 sent=905 ', result)
                self.assertIn('MPI video=1 sent=101 ', result)
                self.assertNotIn('EGL', result)
            self.assertNotIn('MPI stop=', observe(body))
            self.assertIn('MPI eos=1 errors=1', observe(body+stop+b'MPI error=1\n'))
            self.assertIn(complete, observe((b'x'*510+b'\n')*1024))
            for bad in (b'', body+stop[:-1], body+stop+b'partial', b'x'*511+b'\n'+stop,
                        body+b'ignored\0'+stop, (b'x'*510+b'\n')*1024+b'\n'):
                result = observe(bad)
                self.assertIn('MPI log=0 incomplete=1\n', result)
                self.assertNotIn(complete, result)
            self.assertIn('MPI log=0 incomplete=1\n', observe(body+stop, READ_FAILURE='1'))
            self.assertIn('MPI log=0 incomplete=1\n', observe(body+stop, GROW='1'))

    @unittest.skipIf(sys.platform == 'win32', 'requires Unix descriptor and file mode APIs')
    def test_overlay_player_observer_uses_pinned_process_and_owned_logs(self):
        source = (Path(toolchain.SRC)/'startup_session.h').read_text()
        start = source.index('struct mpi_pidfd_info {')
        binding = source[start:source.index('#elif defined(PR13_UPSTART)', start)]
        # Inject poll and Linux PIDFD_GET_INFO results into the real binding.
        # Rust tests independently exercise the wait-status decoder.
        code = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>
static int mpi_handle, mpi_pid, events, response, reads, recorded;
static int observe(struct pollfd *p, int count, int timeout) {
    assert(p->fd == mpi_handle && count == 1 && !timeout && p->events == POLLIN);
    p->revents = events;
    return events != 0;
}
static int metadata(int fd, unsigned long command, void *buf) {
    assert(fd == mpi_handle && command == _IOWR(0xff, 11, char[64]));
    assert(*(uint64_t *)buf == 8);
    ++reads;
    if (response < 0) return -1;
    if (!response) *(uint64_t *)buf = 0;
    int status = 9 << 8;
    memcpy((char *)buf + 60, &status, 4);
    return 0;
}
static void say(const char *format, int code, int signal) {
    assert(!strcmp(format, "MPI exit status=%d signal=%d\n") && !signal);
    recorded = code;
}
#define poll observe
#define ioctl metadata
''' + binding + r'''
struct mpi_exit up_mpi_exit(int raw) { return (struct mpi_exit){raw, 0}; }
int main(void) {
    for (response = -1; response <= 1; ++response) {
        int saved = mpi_handle = dup(STDERR_FILENO);
        assert(saved >= 0);
        mpi_pid = 34;
        reads = events = 0;
        assert(!indicator_gone() && mpi_pid == 34 && mpi_handle == saved);
        events = POLLERR;
        assert(!indicator_gone() && !reads);
        int final = response;
        events = POLLIN;
        response = 0;
        recorded = -2;
        assert(!indicator_gone() && reads == 1 && recorded == -2);
        assert(mpi_pid == 34 && mpi_handle == saved && fcntl(saved, F_GETFD) >= 0);
        events = POLLIN | POLLHUP;
        response = final;
        assert(indicator_gone() && reads == 2 && recorded == (response > 0 ? 9 << 8 : -1));
        assert(mpi_pid == -1 && mpi_handle == -1 && fcntl(saved, F_GETFD) < 0 && errno == EBADF);
    }
    struct stat st;
    int fd = open("log", O_CREAT | O_EXCL | O_WRONLY, 0600);
    assert(fd >= 0 && !close(fd));
    fd = up_owned_log("log", getuid(), &st);
    assert(fd >= 0 && !close(fd));
    assert(up_owned_log("log", getuid()+1, &st) < 0);
    assert(!symlink("log", "alias") && up_owned_log("alias", getuid(), &st) < 0);
    assert(!mkfifo("fifo", 0600) && up_owned_log("fifo", getuid(), &st) < 0);
    assert(!chmod("log", 0620) && up_owned_log("log", getuid(), &st) < 0);
    assert(!chmod("log", 0600) && !link("log", "copy") && up_owned_log("log", getuid(), &st) < 0);
}
'''
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/'observe'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-x', 'c', '-', '-o', exe],
                           input=code, text=True, check=True)
            subprocess.run([exe], cwd=folder, check=True, timeout=5)

    def test_overlay_observes_the_player_without_legacy_stop_or_success_receipts(self):
        source = (Path(toolchain.SRC)/'startup_session.h').read_text()
        def preprocess(flags):
            return subprocess.check_output(['cc', '-E', '-P', '-x', 'c', '-DPR13_UPSTART',
                                            '-DFAJITA_LINUX_739', *flags, '-'],
                                           input=source, text=True)
        overlay = preprocess(['-DPR13_OVERLAY'])
        legacy = preprocess([])
        for value in ('SYS_pidfd_send_signal', '/run/mpi-result', '/run/up-video', 'MPI animation=',
                      'MPI reaped=', 'AUDIO arm32=0'):
            self.assertIn(value, legacy)
            self.assertNotIn(value, overlay)
        self.assertIn('if (!indicator_gone())', overlay)
        self.assertIn('"/tmp/mpi-done"', overlay)
        self.assertIn('MPI wave_frame=#', overlay)

    @unittest.skipIf(sys.platform == 'win32', 'requires Unix descriptor and file mode APIs')
    def test_cell_wait_uses_pinned_handoff_and_private_timestamp(self):
        def binding(name, signature):
            src = (Path(toolchain.SRC)/name).read_text()
            start = src.index(signature)
            code = src[start:src.index('\n#endif', start)]
            self.assertEqual(code.count('"/run/pr13/cell-wait"'), 1)
            return code.replace('"/run/pr13/cell-wait"', '"stamp"')

        writer = binding('startup_session.h', 'void up_mpi_cell_wait(')
        reader = binding('bridge.c', 'static void report_cell_wait(')
        bridge = (Path(toolchain.SRC)/'bridge.c').read_text()
        home = bridge[bridge.index('long home_start = start;'):bridge.index('int status = 0, pending_read')]
        home = home.replace('"/proc/1/root/var/run/first-boot"', '"guest"').replace('"/var/run/first-boot"', '"outer"')
        log = (Path(toolchain.SRC)/'compositor_log.h').read_text()
        log = log[log.index('static int gl_log_matches('):log.index('static int gl_diagnostic(')]
        panel = (Path(toolchain.SRC)/'panel_report.h').read_text()
        match, = [s.strip().removesuffix(' ||') for s in panel.splitlines()
                  if 'gl_log_matches(buf, "CELL_WAIT ' in s]
        code = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int mpi_reader = 32, mpi_pid = 31, mpi_handle = 42;
static int result, owner, clock_ms = 15500;
static int cell_first_boot;
static char buf[256];
static const char *reported;
static int ms(void) { return clock_ms; }
static long msec(void) { return 21003; }
static void say(const char *fmt, const char *message, long stamp, const char *phase, long entry, long checked) {
    assert(!strcmp(fmt, "MPI cell-wait=%s recorded=%ld phase=%s entered=%ld checked=%ld\n"));
    assert(!strcmp(phase, "early") && entry == 13900 && checked == clock_ms);
    assert(stamp == (strcmp(message, "observed") ? 0 : clock_ms));
    reported = message;
}
static int observe(struct pollfd *p, int n, int ms) {
    assert(p->fd == 42 && p->events == POLLIN && n == 1 && ms == 0);
    return result;
}
static int metadata(int fd, struct stat *st) {
    if (fstat(fd, st)) return -1;
    st->st_uid = owner;
    return 0;
}
static int marker(const char *path, struct stat *st) {
    if (lstat(path, st)) return -1;
    st->st_uid = owner;
    return 0;
}
#define lstat marker
#define PR13_FIRST_BOOT_EXTRA_MS 4000
static long legacy(long start) {
''' + home + r'''
    return home_start;
}
#define PR13_OVERLAY
static long overlay(long start) {
''' + home + r'''
    return home_start;
}
#define poll observe
#define fstat metadata
#define printf(...) snprintf(buf, sizeof buf, __VA_ARGS__)
''' + writer + reader + log + 'static int accepted(void) { return ' + match + '; }\n' + r'''
#define up_mpi_cell_wait(reader, player, error) up_mpi_cell_wait((reader), (player), (error), "early", 13900)
int main(void) {
    assert(!close(creat("outer", 0600)));
    assert(legacy(1000) == 5000 && overlay(1000) == 1000);
    assert(!symlink("outer", "guest") && overlay(1000) == 1000 && !unlink("guest"));
    assert(!close(creat("guest", 0600)) && !unlink("outer"));
    owner = 1000;
    assert(overlay(1000) == 1000);
    owner = 0;
    assert(legacy(1000) == 1000 && overlay(1000) == 5000);
    assert(!unlink("guest"));
    report_cell_wait(1000, 25000, 15500, 1);
    assert(accepted() && strstr(buf, "CELL_WAIT first_boot=1 "));
    assert(overlay(1000) == 1000);
    up_mpi_cell_wait(32, 31, "launcher");
    assert(!strcmp(reported, "launcher") && observed_cell_wait() == -ENOENT);
    report_cell_wait(1000, 21000, observed_cell_wait(), 0);
    assert(strstr(buf, "CELL_WAIT first_boot=0 "));
    assert(accepted() && strstr(buf, "check=21003 stamp=-") && strstr(buf, " allowed=0\n"));
    buf[strlen(buf)-1] = 0;
    assert(!accepted());
    strcat(buf, " private\n");
    assert(!accepted());
    up_mpi_cell_wait(27, 31, NULL);
    assert(!strcmp(reported, "handoff"));
    up_mpi_cell_wait(32, 30, NULL);
    assert(!strcmp(reported, "handoff"));
    mpi_handle = -1;
    up_mpi_cell_wait(32, 31, NULL);
    assert(!strcmp(reported, "handoff"));
    mpi_handle = 42;
    for (result = -1; result <= 1; result += 2) {
        up_mpi_cell_wait(32, 31, NULL);
        assert(!strcmp(reported, "handoff") && observed_cell_wait() == -ENOENT);
    }
    result = 0;
    up_mpi_cell_wait(32, 31, NULL);
    assert(!strcmp(reported, "observed") && observed_cell_wait() == 15500);
    report_cell_wait(1000, 21000, observed_cell_wait(), 1);
    assert(accepted() && strstr(buf, "stamp=15500 root=") && strstr(buf, " allowed=1\n"));
    clock_ms = 28000;
    up_mpi_cell_wait(32, 31, NULL);
    assert(!strcmp(reported, "record") && observed_cell_wait() == 15500);
    owner = 1000;
    assert(observed_cell_wait() == -EBADMSG);
    owner = 0;
    assert(!chmod("stamp", 0620) && observed_cell_wait() == -EBADMSG);
    assert(!chmod("stamp", 0600) && !link("stamp", "other") && observed_cell_wait() == -EBADMSG);
    assert(!unlink("other") && !truncate("stamp", 2) && observed_cell_wait() == -EBADMSG);
    assert(!unlink("stamp") && !mkfifo("stamp", 0600) && observed_cell_wait() == -EBADMSG);
    assert(!unlink("stamp") && !symlink("other", "stamp") && observed_cell_wait() == -ELOOP);
    up_mpi_cell_wait(32, 31, NULL);
    assert(!strcmp(reported, "record") && access("other", F_OK));
}
'''
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/'wait'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-x', 'c', '-', '-o', exe],
                           input=code, text=True, check=True)
            subprocess.run([exe], cwd=folder, check=True, timeout=5)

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
