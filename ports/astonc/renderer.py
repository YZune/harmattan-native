# SPDX-License-Identifier: GPL-2.0-only
"""Cross-link the existing X11 clients and GLES bridge for CPU-only Mesa."""
import json
from pathlib import Path
import subprocess

import compositor
import cross
import freedreno
import gles_api
from tools.host import host_work
import packages
import pr13
import softpipe
import toolchain
from tools.host.checks import require

PORT = Path(__file__).resolve().parent
BASE = pr13.BASE
PAINT = 'usr/lib/libfajita-paint.so'
RASTER = 'usr/lib/libfajita-raster.so'
HELPER = 'bin/astonc-inflate'
UNZIP = ('libcrypto.so.0.9.8', 'libz.so.1', 'libgcc_s.so.1', 'libc.so.6')
TARGETS = {compositor.ADAPTER, compositor.APP_ADAPTER, compositor.WORKER, PAINT, RASTER, HELPER}


def prepare(work, inputs, mesa):
    for name, digest in freedreno.PACKAGES.items():
        if name.startswith(('linux-headers-', 'musl-dev-')):
            with packages.payload(inputs/'mesa'/name, {'sha256': digest}) as archive:
                members = [e for e in archive if e.isfile() and
                           (e.name.startswith('usr/include/') or
                            e.name in ('usr/lib/crt1.o', 'usr/lib/crti.o', 'usr/lib/crtn.o'))]
                archive.extractall(work/'musl', members=members, filter='data')
    cross.install_runtime(inputs/'mesa', work/'runtime')
    lock = json.loads((BASE/'inputs.json').read_bytes())['packages']
    for name in ('xorgproto.apk', 'libx11-dev.apk', 'libxext-dev.apk', 'libxfixes-dev.apk'):
        with packages.payload(inputs/'packages'/name, lock[name]) as archive:
            members = [e for e in archive if e.isfile() and e.name.startswith('usr/include/X11/')
                       and e.name.endswith('.h')]
            archive.extractall(work/'x11', members=members, filter='data')
    for key, data in mesa.items():
        p = work/key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    gles_api.generate(work/'include')


def build(work, llvm, rustc, env, inputs, headers, prefix, files):
    work.mkdir()
    mesa = softpipe.read(prefix)
    prepare(work, inputs, mesa)
    out = {softpipe.runtime_path(k): mesa['sysroot/'+k] for k in softpipe.RUNTIME}
    out.update({'xl/lib/'+k: mesa['lib/'+k] for k in softpipe.DRIVERS})
    for name, blob in files.items():
        if not name.startswith('lib/'):
            continue
        path = work/'original'/Path(name).name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(cross.qtgui_link_input(blob) if name == 'lib/libQtGui.so.4' else blob)

    def libs(*names):
        return [work/'original'/n for n in names]

    def rust(name, target, pic=False):
        path = work/(name+'.o')
        host_work.checked([rustc, '--edition=2024', '--crate-type=lib', '--emit=obj', '-Dwarnings',
                           '-Cpanic=abort', '-Copt-level=3', '--target='+target,
                           *(['-Ctarget-cpu=cortex-a8'] if target == toolchain.EGL_TARGET else []),
                           '-Crelocation-model='+('pic' if pic else 'static'),
                           PORT/(name+'.rs'), '-o', path], env=env)
        return path

    compiler = llvm/'clang'
    resource = Path(subprocess.check_output([compiler, '-print-resource-dir'], text=True).strip())
    common = ['-fuse-ld=lld', '-nostdlib', '-Wall', '-Wextra', '-Werror', '-O2', '-fno-stack-protector',
              '-fno-pie', '-Wl,--build-id=none,-z,max-page-size=4096,--allow-shlib-undefined']
    arm = ['--target=arm-linux-gnueabihf', '-mcpu=cortex-a8', '-mfpu=neon', '-mfloat-abi=hard']
    sysroot = '--sysroot='+str(headers.resolve())
    includes = ['-isystem', work/'include', '-isystem', work/'x11/usr/include']

    def link(name, *args):
        result = work/'linked'/name
        result.parent.mkdir(parents=True, exist_ok=True)
        host_work.checked([compiler, *common, *args, '-o', result], env=env)
        out[name] = result.read_bytes()

    link(HELPER, *arm, '-Wl,--hash-style=sysv,-no-pie,--dynamic-linker=/lib/ld-linux.so.3',
         pr13.START, rust('inflate', toolchain.EGL_TARGET), *libs(*UNZIP))
    pr13.check_probe(out[HELPER], marker=b'uncompress', libraries=UNZIP)
    musl = work/'musl/usr'
    startup = musl/'lib'
    link(compositor.WORKER, '--target=aarch64-linux-musl', '-nostdinc', '-isystem', musl/'include',
         '-isystem', work/'include', '-isystem', resource/'include', '-DASTONC_SOFTPIPE=1', '-DMOTION_CHECK=1',
         '-Wl,-no-pie,--gc-sections,--dynamic-linker=/lib/ld-musl-aarch64.so.1',
         startup/'crt1.o', startup/'crti.o', BASE/'gles-worker.c',
         rust('pbuffer', toolchain.RUST_TARGET), toolchain.gles_library(work),
         work/'lib/libEGL.so.1', work/'lib/libGLESv2.so.2', work/'sysroot/lib/ld-musl-aarch64.so.1',
         work/'runtime'/cross.BUILTINS, startup/'crtn.o')

    egl = toolchain.rust_library(work, 'egl', target=toolchain.EGL_TARGET)
    for app, dst in [(False, compositor.ADAPTER), (True, compositor.APP_ADAPTER)]:
        extra = [] if app else ['libXdamage.so.1', 'libXfixes.so.3']
        link(dst, *arm, sysroot, *includes, *(['-DFAJITA_APP_GL=1'] if app else ['-DMOTION_CHECK=1']),
             '-fPIC', '-shared', '-Wl,--hash-style=sysv,-z,defs,-soname,libGLESv2.so',
             BASE/'gles-client.c', BASE/'egl-window.c', BASE/('app-gles-stubs.c' if app else 'compositor-compat.c'),
             egl, '-Wl,--exclude-libs='+egl.name+',--gc-sections',
             *libs('libX11.so.6', 'libXext.so.6', *extra, 'libdl.so.2', 'libpthread.so.0',
                   'libgcc_s.so.1', 'libc.so.6'))

    inc = headers.resolve()/'usr/include'
    qt, cxx = inc/'qt4', inc/'c++/4.4.1'
    directories = (cxx, cxx/'arm-linux-gnueabi', resource/'include', inc, qt, qt/'QtCore', qt/'QtDBus', qt/'QtGui')
    for dst, name in [(PAINT, 'paint'), (RASTER, 'raster')]:
        obj = work/(name+'.o')
        host_work.checked([compiler, *arm, sysroot, '-fno-stack-protector', '-fno-exceptions', '-fno-rtti',
                           '-fPIC', '-DQT_SHARED', '-D_GNU_SOURCE', '-DWITH_MCOMPOSITOR=1',
                           '-nostdinc', '-std=gnu++98', *[arg for d in directories for arg in ('-isystem', d)],
                           '-DQT_NO_DEBUG', '-DQT_NO_EXCEPTIONS', '-O2', '-Wall', '-Wextra', '-Werror',
                           '-c', BASE/(name+'.cpp'), '-o', obj], env=env)
        extra = ['libXdamage.so.1', 'libX11.so.6'] if dst == PAINT else []
        link(dst, *arm, '-shared', '-Wl,--hash-style=sysv,-z,defs,-soname,'+Path(dst).name, obj,
             *libs(*extra, 'libmeegotouchcore.so.0', 'libQtGui.so.4', 'libgconf-2.so.4', 'libgobject-2.0.so.0',
                   'libQtCore.so.4', 'libstdc++.so.6', 'libdl.so.2', 'libgcc_s.so.1', 'libc.so.6'))
    require(TARGETS <= out.keys(), 'incomplete renderer')
    return out
