# SPDX-License-Identifier: GPL-2.0-only
"""Cross-link the X11 clients and selected Mesa backend for the Ace 3."""
from pathlib import Path

import softpipe
import gpu as fd740
from adapters.graphics import bridge
from tools.host import apk, cross, host_work
from tools.host.checks import require

PAINT = 'usr/lib/libfajita-paint.so'
RASTER = 'usr/lib/libfajita-raster.so'
TARGETS = {bridge.ADAPTER, bridge.APP_ADAPTER, bridge.WORKER, PAINT, RASTER}


def prepare(work, inputs, assets, packages):
    bridge.prepare_worker(work, inputs/'mesa', assets)
    for name in ('xorgproto.apk', 'libx11-dev.apk', 'libxext-dev.apk', 'libxfixes-dev.apk'):
        with apk.payload(inputs/'packages'/name, packages[name]) as archive:
            members = [e for e in archive if e.isfile() and e.name.startswith('usr/include/X11/')
                       and e.name.endswith('.h')]
            archive.extractall(work/'x11', members=members, filter='data')


def build(work, llvm, rustc, env, inputs, headers, prefix, files, packages, *, gpu=False):
    work.mkdir()
    profile = fd740.PROFILE if gpu else bridge.Renderer.SOFTPIPE
    assets = fd740.assets(inputs/'mesa', prefix) if gpu else softpipe.read(prefix)
    prepare(work, inputs, assets, packages)
    out = {softpipe.runtime_path(k): assets['sysroot/'+k] for k in softpipe.RUNTIME}
    out.update({'xl/lib/'+Path(k).name: v for k, v in assets.items() if k.startswith('lib/')})
    for name, blob in files.items():
        if not name.startswith('lib/'):
            continue
        path = work/'original'/Path(name).name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(cross.qtgui_link_input(blob) if name == 'lib/libQtGui.so.4' else blob)

    def libs(*names):
        return [work/'original'/n for n in names]

    compiler, resource, common = bridge.compiler_flags(llvm)
    arm = bridge.ARM32
    sysroot = '--sysroot='+str(headers.resolve())
    includes = ['-isystem', work/'include', '-isystem', work/'x11/usr/include']

    def link(name, *args):
        result = work/'linked'/name
        result.parent.mkdir(parents=True, exist_ok=True)
        host_work.checked([compiler, *common, *args, '-o', result], env=env)
        out[name] = result.read_bytes()

    out[bridge.WORKER] = bridge.worker(work, llvm, rustc, env, profile)

    egl = bridge.library(work, rustc, 'egl', bridge.EGL_TARGET)
    link(bridge.ADAPTER, *arm, sysroot, *includes, '-DMOTION_CHECK=1',
         *bridge.client_args(bridge.ADAPTER, egl, libs))
    link(bridge.APP_ADAPTER, *arm, sysroot, *includes,
         *bridge.client_args(bridge.APP_ADAPTER, egl, libs))

    inc = headers.resolve()/'usr/include'
    qt, cxx = inc/'qt4', inc/'c++/4.4.1'
    directories = (cxx, cxx/'arm-linux-gnueabi', resource/'include', inc, qt, qt/'QtCore', qt/'QtDBus', qt/'QtGui')
    for dst, name in [(PAINT, 'paint'), (RASTER, 'raster')]:
        obj = work/(name+'.o')
        host_work.checked([compiler, *arm, sysroot, '-fno-stack-protector', '-fno-exceptions', '-fno-rtti',
                           '-fPIC', '-DQT_SHARED', '-D_GNU_SOURCE', '-DWITH_MCOMPOSITOR=1',
                           '-nostdinc', '-std=gnu++98', *[arg for d in directories for arg in ('-isystem', d)],
                           '-DQT_NO_DEBUG', '-DQT_NO_EXCEPTIONS', '-O2', '-Wall', '-Wextra', '-Werror',
                           '-c', bridge.SRC/(name+'.cpp'), '-o', obj], env=env)
        extra = ['libXdamage.so.1', 'libX11.so.6'] if dst == PAINT else []
        link(dst, *arm, '-shared', '-Wl,--hash-style=sysv,-z,defs,-soname,'+Path(dst).name, obj,
             *libs(*extra, 'libmeegotouchcore.so.0', 'libQtGui.so.4', 'libgconf-2.so.4', 'libgobject-2.0.so.0',
                   'libQtCore.so.4', 'libstdc++.so.6', 'libdl.so.2', 'libgcc_s.so.1', 'libc.so.6'))
    require(TARGETS <= out.keys(), 'incomplete renderer')
    return out
