"""Build the PR1.3 EGL/GLES bridge with one explicitly selected native surface."""
from enum import Enum
import os
import re
from pathlib import Path
import subprocess

from tools.host import apk, cross, host_work
from tools.host.checks import require
from . import gles_api, mesa

SRC = Path(__file__).resolve().parent
RUST_TARGET = 'aarch64-unknown-linux-musl'
EGL_TARGET = 'armv7-unknown-linux-gnueabihf'
# Runtime paths are part of the existing PR1.3 launch contract.
ADAPTER = 'usr/lib/fajita-gl/libGLESv2.so'
WORKER = 'bin/gles-worker'
APP_ADAPTER = 'usr/lib/fajita-app-gl/libGLESv2.so'
ARM32 = ('--target=arm-linux-gnueabihf', '-mcpu=cortex-a8', '-mfpu=neon', '-mfloat-abi=hard')
CLIENT_SOURCES = ('gles-client.c', 'egl-window.c')
CLIENT_SHIMS = {ADAPTER: 'compositor-compat.c', APP_ADAPTER: 'app-gles-stubs.c'}
CLIENT_HEADERS = ('egl_client.h', 'egl_objects.h', 'egl_pixmap.h', 'fd_rights.h', 'gles_arrays.h',
                  'gles_connection.h', 'gles_transfer.h', 'gles_transport.h', 'motion_grid.h',
                  'motion_quad.h', 'startup_signal.h')
QT_SOURCES = ('paint.cpp', 'raster.cpp', 'canvas.h', 'card_wire.h')


class Renderer(Enum):
    FD630 = ('gbm', 'FD630', True)
    FD740 = ('gbm', 'FD740', False)
    SOFTPIPE = ('pbuffer', 'softpipe', False)

    @property
    def surface(self):
        return self.value[0]

    @property
    def label(self):
        return self.value[1]

    @property
    def supports_sharing(self):
        return self.value[2]

    def flags(self, *, shared=False):
        require(not shared or self.supports_sharing, 'profile does not support Xorg buffer sharing')
        return ['-DGLES_'+self.surface.upper()+'=1', '-DGLES_RENDERER="'+self.label+'"',
                *(['-DSHARED_SCREEN=1'] if shared else [])]

    @property
    def libraries(self):
        return ('libEGL.so.1', 'libGLESv2.so.2') + (('libgbm.so.1',) if self.surface == 'gbm' else ())


def client_args(target, egl, libraries):
    """Link the same private ARMv7 archive into the two PR1.3 clients."""
    require(target in CLIENT_SHIMS, 'unknown EGL client')
    app = target == APP_ADAPTER
    damage = () if app else ('libXdamage.so.1', 'libXfixes.so.3')
    return [*(['-DFAJITA_APP_GL=1'] if app else []), '-fPIC', '-shared',
            '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs', '-Wl,-soname,libGLESv2.so',
            *(SRC/name for name in CLIENT_SOURCES), SRC/CLIENT_SHIMS[target],
            egl, '-Wl,--exclude-libs='+egl.name+',--gc-sections',
            *libraries('libX11.so.6', 'libXext.so.6', *damage, 'libdl.so.2', 'libpthread.so.0',
                       'libgcc_s.so.1', 'libc.so.6')]


def gles_env(scratch):
    path = scratch/'gles_ops.rs'
    path.write_text(gles_api.rust_ops())
    return os.environ | {'FAJITA_GLES_OPS': str(path.resolve())}


def library(scratch, rustc, name, target):
    require(name in ('egl', 'gles'), 'unknown graphics archive')
    output = scratch/f'libfajita_{name}.a'
    subprocess.run([rustc, '--edition=2024', f'--crate-name=fajita_{name}', '--crate-type=staticlib',
                    '-Dwarnings', '-Cpanic=abort', '-Copt-level=2', '-Ccodegen-units=1', '-Clto=fat',
                    # Keep the original virtual path in Rust panic metadata. This preserves
                    # the pinned Xorg and ARM32 EGL binaries after the directory move.
                    '--remap-path-prefix='+str(SRC)+'=ports/fajita',
                    *(['--target', target] if target else []),
                    *(['-Crelocation-model=pic'] if name == 'egl' else []),
                    *(['-Ctarget-cpu=cortex-a8'] if name == 'egl' and target == EGL_TARGET else []),
                    SRC/name/'lib.rs', '-o', output], check=True,
                   env=gles_env(scratch) if name == 'gles' else None)
    return output


def prepare_worker(work, inputs, assets):
    for name, digest in mesa.PACKAGES.items():
        if name.startswith(('linux-headers-', 'musl-dev-')):
            with apk.payload(inputs/name, {'sha256': digest}) as archive:
                members = [e for e in archive if e.isfile() and
                           (e.name.startswith('usr/include/') or
                            e.name in ('usr/lib/crt1.o', 'usr/lib/crti.o', 'usr/lib/crtn.o'))]
                archive.extractall(work/'musl', members=members, filter='data')
    cross.install_runtime(inputs, work/'runtime')
    for key, data in assets.items():
        p = work/key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    gles_api.generate(work/'include')


def compiler_flags(llvm):
    compiler = llvm/'clang'
    resource = Path(subprocess.check_output([compiler, '-print-resource-dir'], text=True).strip())
    common = ['-fuse-ld=lld', '-nostdlib', '-Wall', '-Wextra', '-Werror', '-O2', '-fno-stack-protector',
              '-fno-pie', '-Wl,--build-id=none,-z,max-page-size=4096,--allow-shlib-undefined']
    return compiler, resource, common


def worker(work, llvm, rustc, env, profile):
    compiler, resource, common = compiler_flags(llvm)
    musl = work/'musl/usr'
    startup = musl/'lib'
    result = work/'gles-worker'
    host_work.checked([compiler, *common, '--target=aarch64-linux-musl', '-nostdinc',
                       '-isystem', musl/'include', '-isystem', work/'include', '-isystem', resource/'include',
                       *profile.flags(), '-DMOTION_CHECK=1',
                       '-Wl,-no-pie,--gc-sections,--dynamic-linker=/lib/ld-musl-aarch64.so.1',
                       startup/'crt1.o', startup/'crti.o', SRC/'gles-worker.c',
                       library(work, rustc, 'gles', RUST_TARGET),
                       *(work/'lib'/name for name in profile.libraries), work/'sysroot/lib/ld-musl-aarch64.so.1',
                       work/'runtime'/cross.BUILTINS, startup/'crtn.o', '-o', result], env=env)
    data = result.read_bytes()
    inspect_worker(data, profile, llvm/'llvm-readelf')
    return data


def check_worker(data, profile, dynamic):
    """Check new AArch64 executables independently of the runtime GL_RENDERER test."""
    require(data[:7] == b'\x7fELF\x02\x01\x01' and data[16:20] == b'\x02\0\xb7\0',
            'expected a little-endian AArch64 worker executable')
    needed = re.findall(r'\(NEEDED\).*?\[([^\]]+)\]', dynamic)
    require(sorted(needed) == sorted((*profile.libraries, 'libc.musl-aarch64.so.1')),
            'unexpected worker dependencies')
    banners = re.findall(rb'GLES renderer=([^ ]+) size=%dx%d pixel=ok\n', data)
    require(banners == [profile.label.encode('ascii')], 'wrong worker renderer')
    gbm = profile.surface == 'gbm'
    require(profile.supports_sharing or b'FAJITA_SCREEN_RENDER' not in data, 'unexpected Xorg screen hand-off')
    require((b'FAJITA_RENDER_FD\0' in data) == gbm, 'wrong render descriptor policy')
    symbols = {line.split()[-1].split('@')[0] for line in dynamic.splitlines() if ' UND ' in line and
               not line.rstrip().endswith(' UND')}
    require({'eglSwapBuffers', 'glReadPixels', 'glGetString'} <= symbols, 'missing swap or startup checks')
    hardware = {'eglCreatePlatformWindowSurface', 'gbm_surface_create', 'gbm_surface_destroy',
                'gbm_surface_lock_front_buffer', 'gbm_surface_release_buffer'}
    require(('eglCreatePbufferSurface' in symbols) != gbm and
            (hardware <= symbols if gbm else not hardware & symbols), 'wrong native surface operations')


def inspect_worker(data, profile, readelf='llvm-readelf'):
    output = subprocess.check_output([readelf, '--wide', '--dynamic', '--dyn-syms', '-'], input=data)
    check_worker(data, profile, output.decode('ascii'))


def sources(profile, *, shared=False):
    """Include only the selected native backend plus the two bridge archives."""
    names = [*CLIENT_SOURCES, *CLIENT_SHIMS.values(), *CLIENT_HEADERS, *QT_SOURCES,
             'bridge.py', 'gles_api.py', 'mesa.py', 'gles-worker.c', 'backend.h', 'backend.rs',
             'gles_channel.h', 'gles_io.h', 'gles_objects.h', 'gles_protocol.h', 'gles_wire.h',
             'screen_wire.h', 'dmabuf.rs', 'readback.rs', profile.surface+'_surface.h']
    if profile.surface == 'gbm':
        names.append('frame_map.h')
    if shared:
        profile.flags(shared=True)
        names.append('screen_x11.h')
    paths = [SRC/name for name in names]
    for group in ('egl', 'gles'):
        paths.extend(sorted(p for p in (SRC/group).glob('*.rs') if not p.name.endswith('tests.rs')))
    return paths
