#!/usr/bin/env python3
"""Compile and test the real display observer against a new, local Xvfb display."""
import argparse
import os
from pathlib import Path
import secrets
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import toolchain


def field(data):
    return struct.pack('>H', len(data)) + data


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--xvfb', default=shutil.which('Xvfb'))
    ap.add_argument('--xkbdir', type=Path)
    ap.add_argument('--library-dir', type=Path, help='non-system X11 library directory for this test')
    ap.add_argument('--sanitizers', action='store_true')
    ap.add_argument('--linux-739', action='store_true',
                    help='check the 7.3.9 input surface, frame budget and Settings pixmap observer')
    ap.add_argument('--keyboard-stress', action='store_true',
                    help='exercise 2048 keyboard shape transitions without changing focus')
    ap.add_argument('--lock-stress', action='store_true',
                    help='forward 1024 lock gestures from the lower letterbox to the WM')
    ap.add_argument('--handoff-stress', action='store_true',
                    help='race 1024 overlay transitions per available root read method')
    args = ap.parse_args()
    if not args.xvfb:
        ap.error('Xvfb required')
    cc = os.environ.get('CC', 'cc')
    pkgconfig = subprocess.check_output(['pkg-config', '--cflags', '--libs',
                                         'xtst', 'xcomposite', 'xdamage', 'xfixes', 'xext', 'x11',
                                         *(['x11-xcb', 'xcb'] if args.linux_739 else [])], text=True)
    src = Path(__file__).resolve().with_name('windows.c')
    os.umask(0o077)
    env = os.environ.copy()
    env.pop('DISPLAY', None)
    if args.library_dir:
        env['DYLD_LIBRARY_PATH' if os.uname().sysname == 'Darwin' else 'LD_LIBRARY_PATH'] = str(
            args.library_dir.resolve())
    with tempfile.TemporaryDirectory(prefix='fajita-x11-') as work:
        root = Path(work)
        sanitize = ['-fsanitize=address,undefined'] if args.sanitizers else []
        options = sanitize.copy()
        if args.linux_739:
            options.append('-DFAJITA_LINUX_739=1')
        if args.keyboard_stress:
            options.append('-DKEYBOARD_STRESS=1')
        if args.lock_stress:
            options.append('-DLOCK_STRESS=1')
        if args.handoff_stress:
            options.append('-DHANDOFF_STRESS=1')
        observer = root/'observer'
        bridge = toolchain.rust_library(root, 'scanout', target=None)
        egl = toolchain.rust_library(root, 'egl', target=None)
        subprocess.run([cc, '-std=gnu11', '-pthread', '-Wall', '-Wextra', '-Werror', *options,
                        '-DWITH_MCOMPOSITOR=1', src, bridge, egl, *shlex.split(pkgconfig), '-o', observer], check=True)
        if args.linux_739:
            pixmap = root/'pixmap'
            xcb = subprocess.check_output(['pkg-config', '--cflags', '--libs', 'x11', 'xcb'], text=True)
            subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++98', '-Wall', '-Wextra', '-Werror',
                            *sanitize, src.with_name('pixmap_x11.cpp'), *shlex.split(xcb), '-o', pixmap],
                           check=True)
        auth = root/'auth'
        # FamilyWild and an empty display number cover exactly this random cookie
        # in the private file, including the display allocated by -displayfd.
        auth.write_bytes(b'\xff\xff'+field(b'')+field(b'')+field(b'MIT-MAGIC-COOKIE-1')
                         +field(secrets.token_bytes(16)))
        env.update({'XAUTHORITY': str(auth), 'HOME': str(root)})
        program, size = observer, '854x480x24'
        read_number, send_number = os.pipe()
        cmd = [str(Path(args.xvfb).resolve()), '-displayfd', str(send_number),
               '-screen', '0', size, '-nolisten', 'tcp', '-auth', str(auth),
               '+bs', '-noreset', '-nocursor', '-fp', 'built-ins']
        if args.xkbdir:
            cmd.extend(['-xkbdir', str(args.xkbdir.resolve())])
        with subprocess.Popen(cmd, pass_fds=(send_number,), env=env, cwd=work) as p:
            os.close(send_number)
            try:
                import select
                if not select.select([read_number], [], [], 15)[0]:
                    raise RuntimeError('Xvfb readiness timed out')
                number = os.read(read_number, 64).strip()
                if not number.isdigit() or p.poll() is not None:
                    raise RuntimeError('private Xvfb did not start')
                display = ':'+number.decode('ascii')
                if args.linux_739:
                    subprocess.run([pixmap], env=dict(env, DISPLAY=display), cwd=work, timeout=12, check=True)
                stress = args.keyboard_stress or args.lock_stress or args.handoff_stress
                subprocess.run([program, display], env=env, cwd=work,
                               timeout=180 if stress else 12, check=True)
            except subprocess.CalledProcessError:
                print('Private X server status', p.poll(), flush=True)
                raise
            finally:
                os.close(read_number)
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(timeout=6)
                    except subprocess.TimeoutExpired:
                        p.kill()
                        p.wait(timeout=4)


if __name__ == '__main__':
    main()
