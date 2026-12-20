#!/usr/bin/env python3
"""Fast, offline checks for edits to the 6T GLES worker. Never accesses a device."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

import toolchain

SRC = Path(__file__).resolve().parent
QUICK = {
    'Rust model': ('test_gles_objects.GlesObjects.test_rust_model',),
    'Worker ABI': ('test_gles_objects.GlesObjects.test_worker_abi',),
    'Host regression': ('test_appgles', 'test_build_cache', 'test_check_gles', 'test_linux739', 'test_paired_boot',
                        'test_public_tree', 'test_port.SourceOnly.test_gles_wire'),
    '7.3.9 display': ('test_desktop', 'test_retail_ui', 'test_port.SourceOnly.test_linux739_scanout'),
}
# Start the three longest groups first. Keep test doubles, global state and
# local file fixtures isolated in each unittest process.
EXTENDED = {
    'Motion': ('test_motion',),
    'Maps and Drive': ('test_maps', 'test_drive'),
    'Native helpers': ('test_port.SourceOnly.test_local_c',),
    'Original apps': ('test_accounts', 'test_history', 'test_mail', 'test_message_bus',
                      'test_probes', 'test_share', 'test_sync', 'test_transfer', 'test_video'),
    'Device services': ('test_display', 'test_feedback', 'test_pulse_service', 'test_sensors',
                        'test_startup_audio', 'test_xserver', 'test_xsession'),
    'Replay and transport': ('test_desktop_boot', 'test_replay_trace', 'test_thread_metrics',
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


def target():
    with tempfile.TemporaryDirectory() as tmp:
        library = toolchain.gles_library(Path(tmp))
        return f'{toolchain.RUST_TARGET} static library ({library.stat().st_size} bytes)'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--extended', action='store_true',
                        help='include motion, app, service, transport and image input regression tests')
    parser.add_argument('--index', action='store_true',
                        help='also check the staged public tree after the tests pass')
    args = parser.parse_args(argv)
    os.umask(0o077)
    start = time.monotonic()
    groups = EXTENDED | QUICK if args.extended else QUICK
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = [pool.submit(target)]
        jobs.extend(pool.submit(host, label, *names) for label, names in groups.items())
        for job in jobs:
            print(job.result(), flush=True)
    if args.index:
        checker = SRC.parents[1]/'scripts/check-public-tree.py'
        subprocess.run([sys.executable, '-B', checker, '--index'], check=True)
    print(f'GLES host checks passed in {time.monotonic()-start:.2f}s. No image or device was tested.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))
