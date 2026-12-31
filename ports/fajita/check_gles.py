#!/usr/bin/env python3
"""Fast, offline checks for the 6T EGL clients, GLES worker and display bridge. Never accesses a device."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from shared import host_resources
import toolchain

SRC = Path(__file__).resolve().parent
SCANOUT = {
    'Bilinear pixels': ('test_bilinear',),
    'Governor ABI': ('test_port.SourceOnly.test_governor_abi',),
    'Rust scanout': ('test_port.SourceOnly.test_scanout_model',),
    'Display pages': ('test_port.SourceOnly.test_scanout_pages',),
    'Scanout ABI': ('test_port.SourceOnly.test_async_scanout', 'test_port.SourceOnly.test_linux739_scanout'),
    'Replay timing': ('test_replay_trace',),
}
TOUCH = {
    'Rust touch': ('test_port.SourceOnly.test_touch_model',),
    'Touch ABI': ('test_port.SourceOnly.test_touch_abi', 'test_companion.Companion.test_contact_reports'),
}
EGL = {
    'Rust EGL': ('test_egl_objects.EglObjects.test_rust_model',),
    'EGL ABI': ('test_egl_objects.EglObjects.test_client_abi',),
}
QUICK = {
    'Rust model': ('test_gles_objects.GlesObjects.test_rust_model',),
    'Worker ABI': ('test_gles_objects.GlesObjects.test_worker_abi',),
    'Host regression': ('test_appgles', 'test_build_cache', 'test_check_gles', 'test_linux739', 'test_paired_boot',
                        'test_public_tree', 'test_port.SourceOnly.test_gles_wire'),
    '7.3.9 display': ('test_desktop', 'test_retail_ui'),
} | EGL | SCANOUT | TOUCH
# Start the pixel comparisons and C helpers first. The launcher button cases
# check every exposed channel, so run independent feedback states in parallel.
# Each unittest process still owns its test doubles and local fixtures.
EXTENDED = {
    'Maps and Drive': ('test_maps', 'test_drive'),
    'Native helpers': ('test_port.SourceOnly.test_local_c',),
    'Motion': ('test_motion.Motion',),
    'Launcher caption': ('test_motion.LauncherBackdrop.test_full_and_caption_only',
                         'test_motion.LauncherBackdrop.test_stale_layout'),
    'Launcher dimming': ('test_motion.LauncherBackdrop.test_half_and_quarter',),
    'Original apps': ('test_accounts', 'test_history', 'test_mail', 'test_message_bus',
                      'test_probes', 'test_share', 'test_sync', 'test_terminal', 'test_transfer', 'test_video'),
    'Device services': ('test_display', 'test_feedback', 'test_pulse_service', 'test_sensors',
                        'test_startup_audio', 'test_xserver', 'test_xsession'),
    'Replay and transport': ('test_desktop_boot', 'test_thread_metrics',
                             'test_workload', 'test_port.Transport'),
    'Image inputs': ('test_original_media', 'test_port.SourceOnly.test_compiler_input_ids',
                     'test_port.SourceOnly.test_compare_retail_rejects_invalid_source_and_changed_extraction',
                     'test_port.SourceOnly.test_parallel_xz_multiblock', 'test_port.SourceOnly.test_boot_geometry'),
}


def host(label, *names):
    # Keep the groups in separate processes: several tests patch subprocess.
    paths = [str(SRC/'tests'), *filter(None, [os.environ.get('PYTHONPATH')])]
    env = os.environ | {'PYTHONPATH': os.pathsep.join(paths)}
    if 'test_build_cache' in names and not shutil.which('ld.lld'):
        # The compile-only cache test also fingerprints LLD. Rust toolchains
        # can include a host LLD driver. Only expose it to this test group.
        lib = subprocess.check_output([toolchain.rustc(), '--print', 'target-libdir'], text=True)
        drivers = Path(lib.strip()).parent/'bin/gcc-ld'
        if drivers.is_absolute() and shutil.which('ld.lld', path=str(drivers)):
            env['PATH'] = os.pathsep.join([*os.get_exec_path(), str(drivers)])
            label += ' (Rust LLD)'
    result = subprocess.run([sys.executable, '-B', '-m', 'unittest', '-q', *names],
                            env=env, capture_output=True, text=True)
    if result.returncode:
        raise ValueError(f'{label} failed\n' + result.stdout + result.stderr)
    # The pairing tests print simulated handset events to stdout. Only show
    # those diagnostics when a test fails.
    lines = [s for s in result.stdout.splitlines() if s.startswith('test result: ')]
    if not lines:
        lines = [s for s in result.stderr.splitlines() if s and s.strip('-')]
    return label + '  ' + '  '.join(lines)


def target(name):
    with tempfile.TemporaryDirectory() as tmp:
        triple = toolchain.EGL_TARGET if name == 'egl' else toolchain.RUST_TARGET
        library = toolchain.rust_library(Path(tmp), name, target=triple)
        return f'{triple} {name} static library ({library.stat().st_size} bytes)'


def replay(captures):
    """Feed the current host queue from the original ring and report, never trace.json."""
    import replay_trace

    rows = []
    for capture in captures:
        info = replay_trace.index(capture)
        if info['faults'] or not info.get('scanout'):
            raise ValueError(f'{capture}: expected a complete version 2 trace without faults')
        events = info['events']
        for glide in info['scanout']:
            for i, page in enumerate(events):
                if page.get('glide') == glide:
                    source, submit, flip = events[i-3:i]
                    rows.append(f"{source['scaling_us']} {submit['published_us']} {submit['claimed_us']} "
                                f"{page['us']} {flip['checked']}\n")
            rows.append('end\n')
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp)/'replay'
        subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings',
                        SRC/'scanout/replay.rs', '-o', exe], check=True)
        result = subprocess.run([exe], input=''.join(rows), capture_output=True, text=True)
        if result.returncode:
            raise ValueError('scanout replay failed\n'+result.stderr)
        return result.stdout.strip()


STAGES = ('quick', 'graphics', 'core', 'full')


def replay_cases(through='full'):
    """Prefixes of one candidate's matrix. Never schedule a grouped member twice."""
    import probe_groups
    from retail_ui import REPLAY_739

    priority = ('appgl', 'motion', 'raster', 'retina')
    if through in ('quick', 'graphics'):
        return priority[:2] if through == 'quick' else priority
    if through == 'core':
        from retail_ui import CORE_REPLAYS
        return tuple(case for case in replay_cases() if case in CORE_REPLAYS)
    if through != 'full':
        raise ValueError('unknown replay stage')
    covered = set(priority)
    cases = list(priority)
    # Prefer the longest compatible chain. Keep the two shorter pairs
    # available for independent troubleshooting.
    for name, members in sorted(probe_groups.GROUPS.items(), key=lambda item: -len(item[1])):
        if covered.isdisjoint(members):
            covered.update(members)
            cases.append(name)
    for name in REPLAY_739:
        # Camera needs its separate hardware pack. Keep targeted replays out of the default matrix.
        if name in probe_groups.OFFLINE_ICD or name in ('angrybirds', 'terminal', 'camera', 'media'):
            continue
        if name not in covered and name not in probe_groups.GROUPS:
            cases.extend([name] * (4 if name == 'desktop' else 1))
    return tuple(cases)


def replay_plan(through):
    """Print one checklist without scheduling any boots or reusing a receipt."""
    import probe_groups
    from itertools import groupby

    from retail_ui import CORE_REPLAYS
    cases = replay_cases(through)
    print(f'Linux 7.3.9 RAM checklist ({len(cases)} boots). No device access.')
    core = list(dict.fromkeys(c for c in cases if c in CORE_REPLAYS))
    print('Offline configured Upstart through INIT_DONE: '+', '.join(core)+'. Other cases are isolated diagnostics.')
    plan = ((case, len(list(group))) for case, group in groupby(cases))
    for name, runs in plan:
        members = probe_groups.GROUPS.get(name)
        suffix = ' (' + ', '.join(members) + ')' if members else ''
        print(f'{runs} x --replay-739 {name}{suffix}')
    if through == 'full':
        print('Also run the separate USB-only Power rehearsal before L4 acceptance.')
    else:
        print('Development feedback only. L4 requires the full matrix and Power.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument('--scanout', nargs='*', type=Path, metavar='CAPTURE',
                       help='check the display queue, C integration and timing, optionally replay v2 captures')
    scope.add_argument('--egl', action='store_true',
                       help='check ARMv7 EGL lifetimes, C integration, adapter links and AppGL receipts')
    scope.add_argument('--touch', action='store_true',
                       help='check touch tracking, type B slots, mtev, lock and standby, and companion input')
    scope.add_argument('--extended', action='store_true',
                       help='include motion, app, service, transport and image input regression tests')
    parser.add_argument('--index', action='store_true',
                        help='also check the staged public tree after the tests pass')
    parser.add_argument('--plan-739', nargs='?', const='full', choices=STAGES,
                        help='only list 7.3.9 RAM replays through the selected stage (default full)')
    args = parser.parse_args(argv)
    focused = args.scanout is not None or args.touch or args.egl
    if args.plan_739:
        if args.extended or args.index or focused:
            parser.error('--plan-739 only lists replays and cannot run checks')
        replay_plan(args.plan_739)
        return
    os.umask(0o077)
    start = time.monotonic()
    groups = EXTENDED | QUICK if args.extended else QUICK
    label = 'EGL, GLES and display bridge'
    libraries = ('gles', 'egl', 'scanout')
    if args.egl:
        groups = EGL | {'Adapter links and AppGL': ('test_build_cache', 'test_appgles')}
        label, libraries = 'EGL', ('egl',)
    elif args.touch:
        groups, label, libraries = TOUCH, 'Touch', ('scanout',)
    elif args.scanout is not None:
        groups, label, libraries = SCANOUT, 'Scanout', ('scanout',)
    with ThreadPoolExecutor(max_workers=host_resources.detect().jobs(5)) as pool:
        jobs = [pool.submit(target, name) for name in libraries]
        if args.scanout:
            jobs.append(pool.submit(replay, args.scanout))
        jobs.extend(pool.submit(host, label, *names) for label, names in groups.items())
        for job in jobs:
            print(job.result(), flush=True)
    if args.index:
        checker = SRC.parents[1]/'scripts/check-public-tree.py'
        subprocess.run([sys.executable, '-B', checker, '--index'], check=True)
    print(f'{label} host checks passed in {time.monotonic()-start:.2f}s. No image or device was tested.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))
