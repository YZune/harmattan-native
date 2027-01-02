"""Cross-link Linux helpers for the ARM32 desktop and AArch64 musl adapters."""
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

from shared import cross
from adapters.graphics import bridge
from adapters.graphics.bridge import EGL_TARGET, RUST_TARGET, gles_env
from image import require, sha
from tools.host.elf import elf_reports

SRC = Path(__file__).resolve().parent
HELPERS = SRC.parents[1]/'common'/'armel'


def rustc():
    local = SRC.parents[1]/'local/rust-1.100.1/bin/rustc'
    compiler = os.environ.get('FAJITA_RUSTC') or (str(local) if local.is_file() else 'rustc')
    require(shutil.which(compiler), f'set FAJITA_RUSTC to an offline Rust compiler with {RUST_TARGET} and {EGL_TARGET}')
    return compiler


def rust_library(scratch, name, *, target=RUST_TARGET, upstart=False, wireless=False, networks=False, bluetooth=False, setup=False, fresh=False, activation=False, online=False, data=False, voice=False, ims=False, phone=False, inbound=False, mobile=False, live_ms=0, daily=False, resident=False, overlay=False, storage=False):
    """Build from scratch. The link cache hashes this archive like any other input."""
    if daily and name in ('baseband', 'cellular'):
        require(overlay, 'daily telephony requires PR1.3 OverlayFS')
    if name in ('egl', 'gles'):
        return bridge.library(scratch, rustc(), name, target)
    output = scratch/f'libfajita_{name}.a'
    env = None
    if live_ms or daily and mobile:
        require(mobile and name in ('baseband', 'cellular'), 'wrong mobile adapter')
        env = dict(os.environ, FAJITA_MOBILE_EXTRA_MS=str(live_ms))
    subprocess.run([rustc(), '--edition=2024', f'--crate-name=fajita_{name}', '--crate-type=staticlib',
                    '-Dwarnings', '-Cpanic=abort', '-Copt-level=2', '-Ccodegen-units=1', '-Clto=fat',
                    '--remap-path-prefix='+str(SRC)+'=ports/fajita',
                    *(['--target', target] if target else []),
                    *(['--cfg', 'pr13_upstart'] if upstart else []),
                    *(['--cfg', 'pr13_overlay'] if overlay else []),
                    *(['--cfg', 'pr13_data', '--cfg', 'storage_'+storage] if storage else []),
                    *(['--cfg', 'pr13_wireless'] if wireless else []),
                    *(['--cfg', 'pr13_networks'] if networks else []),
                    *(['--cfg', 'pr13_bluetooth'] if bluetooth else []),
                    *(['--cfg', 'pr13_setup'] if setup else []),
                    *(['--cfg', 'pr13_fresh'] if fresh else []),
                    *(['--cfg', 'activation'] if activation or online else []),
                    *(['--cfg', 'online'] if online else []),
                    *(['--cfg', 'voice'] if voice else []),
                    *(['--cfg', 'phone'] if phone else []),
                    *(['--cfg', 'inbound'] if inbound else []),
                    *(['--cfg', 'ims'] if ims else []),
                    *(['--cfg', 'data'] if data else []),
                    *(['--cfg', 'mobile'] if mobile else []),
                    *(['--cfg', 'daily'] if daily else []),
                    *(['--cfg', 'resident'] if resident else []),
                    *(['--cfg', 'mobile_live'] if live_ms or (daily and mobile) else []),
                    *(['-Crelocation-model=pic'] if name in ('camera', 'qmkeys', 'uim', 'player_pcm') else []),
                    SRC/name/'lib.rs', '-o', output], check=True,
                   env=env)
    return output


def gles_library(scratch, *, target=RUST_TARGET):
    return rust_library(scratch, 'gles', target=target)


def build_tools(tree, scratch, flags, context_sysroot=None, touch_sysroot=None, *, cache=None, init_flags=(), overlay_inputs=None):
    daily = '-DWCN739_DAILY=1' in flags
    resident = daily and '-DWCN739_RESIDENT=1' in flags
    wireless = '-DPR13_LIVE_ICD=1' in flags
    live_ms = 0
    if '-DWCN739_MOBILE_LIVE=1' in flags and not resident:
        import wcn739
        seconds, = (int(f.split('=')[1]) for f in flags if str(f).startswith('-DUI_SECONDS='))
        require(wcn739.mobile_live('daily' if daily else 'mobile', seconds), 'invalid mobile desktop duration')
        live_ms = (seconds - wcn739.STAGES['mobile']) * 1000
    compiler = os.environ.get('HARMATTAN_ARMEL_CLANG', 'clang')
    resource = Path(subprocess.check_output([compiler, '-print-resource-dir'], text=True).strip())
    musl = scratch/'musl'/'usr'
    start, init, fini = (musl/'lib'/obj for obj in ('crt1.o', 'crti.o', 'crtn.o'))
    builtins = cross.builtins()
    cflags = [compiler, '-fuse-ld=lld', '-nostdlib', '-Wall', '-Wextra', '-Werror', '-O2',
              '-fno-stack-protector', '-fno-pie', '-Wl,--build-id=none,-z,max-page-size=4096']
    arm64 = ['--target=aarch64-linux-musl', '-nostdinc', '-isystem', musl/'include']
    arm32 = [*bridge.ARM32,
             '-ffreestanding', '-fno-builtin', '-Wl,--hash-style=sysv,--allow-shlib-undefined',
             '-Wl,-no-pie,--dynamic-linker=/lib/ld-linux.so.3', HELPERS/'start-armel-libc.S']

    from build_cache import Library, link_command

    def link_library(name):
        data = (overlay_inputs.libraries[name] if overlay_inputs and name in overlay_inputs.libraries
                else tree.resolve(name))
        if name == 'lib/libQtGui.so.4':
            data = cross.qtgui_link_input(data)
        return Library(scratch/Path(name).name, data)

    def libraries(*names):
        return [link_library(name) for name in names]

    def compile_file(out, command):
        if cache and out.name not in ('init', 'load-pack', 'hardware'):
            cache.compile(command, out, scratch)
        else:
            subprocess.run([*link_command(command, write=True), '-o', out], check=True)

    def compile_one(output, *args):
        # The compositor and application adapters have the same SONAME.
        # A cache hit must not see an earlier link's output at the same path.
        out = scratch/'linked'/output
        out.parent.mkdir(parents=True, exist_ok=True)
        compile_file(out, [*cflags, *args])
        tree.file(output, out.read_bytes(), 0o755)
        return out

    for target, source in (('arm-linux-gnueabihf', 'armv7'), ('aarch64-linux-musl', 'arm64')):
        compile_one('bin/'+source, '--target='+target, '-static', SRC/(source+'.S'))
    compile_one('bin/qt-smoke', *arm32, SRC/'qt-smoke.c',
                *libraries('lib/libQtCore.so.4', 'lib/libpthread.so.0', 'lib/libc.so.6'))
    def qt_object(sysroot, name, *options):
        inc = sysroot.resolve()/'usr'/'include'
        cxx, qt = inc/'c++'/'4.4.1', inc/'qt4'
        includes = [cxx, cxx/'arm-linux-gnueabi', resource/'include', inc, qt, qt/'QtCore',
                    qt/'QtDBus', qt/'QtGui']
        obj = scratch/(name+'.o')
        source = name+'.cpp'
        directory = bridge.SRC if source in bridge.QT_SOURCES else SRC
        compile_file(obj, [compiler, *arm32[:4], '--sysroot='+str(sysroot.resolve()),
                        '-fno-stack-protector', '-fno-exceptions', '-fno-rtti',
                        *options, '-nostdinc', '-std=gnu++98',
                        *[arg for p in includes for arg in ('-isystem',p)],
                        '-DQT_NO_DEBUG', '-DQT_NO_EXCEPTIONS', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-c', directory/source])
        return obj

    if context_sysroot:
        opts = [x for x in flags if x in ('-DWITH_WIFI=1', '-DWITH_MCOMPOSITOR=1', '-DPR13_OVERLAY=1')]
        power = ['lib/libbmeipc.so.0', 'lib/libqmsystem2.so.1'] if '-DWITH_MCOMPOSITOR=1' in opts else []
        obj = qt_object(context_sysroot, 'power-context', '-fno-pie', '-fno-use-cxa-atexit', *opts)
        compile_one('bin/power-context', *arm32, obj,
                    *libraries(*power, 'lib/libcontextprovider.so.0', 'lib/libcontextsubscriber.so.0',
                               'lib/libQtDBus.so.4', 'lib/libQtCore.so.4', 'lib/libstdc++.so.6',
                               'lib/libgcc_s.so.1', 'lib/libc.so.6'))
    if '-DTOUCH_CONTEXT=1' in flags:
        obj = qt_object(touch_sysroot, 'touch-context', '-fPIC', '-DQT_PLUGIN', '-DQT_SHARED')
        compile_one('usr/lib/qt4/plugins/inputmethods/libfajitatouch.so', *arm32[:4],
                    '-shared', '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs',
                    '-Wl,-soname,libfajitatouch.so', obj,
                    *libraries('lib/libQtGui.so.4', 'lib/libQtCore.so.4', 'lib/libstdc++.so.6',
                               'lib/libgcc_s.so.1', 'lib/libc.so.6'))
    if '-DWITH_MCOMPOSITOR=1' in flags:
        import compositor
        inc = ['-isystem', scratch/'gles']
        # Both adapters use the PR1.3 hard-float ABI. Localize the archive
        # so its private functions cannot interpose across the two DSOs.
        egl = rust_library(scratch, 'egl', target=EGL_TARGET)

        def client_libraries(*names):
            return libraries(*('lib/'+name for name in names))

        def client(target, *options):
            return compile_one(target, *bridge.ARM32, '--sysroot='+str(touch_sysroot.resolve()),
                               *inc, *options, *bridge.client_args(target, egl, client_libraries))

        rendering = [x for x in flags if x in ('-DMOTION_CHECK=1', '-DSETTINGS_CHECK=1', '-DUI_TRACE=1',
                                               '-DSHARED_SCREEN=1')]
        compositor_lib = client(compositor.ADAPTER, *rendering)
        tree.link(compositor.EGL, '/'+compositor.ADAPTER)
        renderer = bridge.Renderer.FD630
        shared = '-DSHARED_SCREEN=1' in rendering
        worker = compile_one(compositor.WORKER, *arm64, *inc, '-iquote', SRC,
                    *renderer.flags(shared=shared), *[x for x in rendering if x != '-DSHARED_SCREEN=1'],
                    *[x for x in flags if x == '-DPROBE_APPGL=1'],
                    '-isystem', resource/'include',
                    '-Wl,-no-pie,--allow-shlib-undefined,--gc-sections',
                    '-Wl,--dynamic-linker=/lib/ld-musl-aarch64.so.1', start, init, bridge.SRC/'gles-worker.c',
                    gles_library(scratch),
                    *libraries(*('xl/lib/'+lib for lib in renderer.libraries),
                               'lib/ld-musl-aarch64.so.1'), builtins, fini)
        bridge.inspect_worker(worker.read_bytes(), renderer)
        app_lib = client(compositor.APP_ADAPTER, *[x for x in flags if x == '-DPROBE_APPGL=1'])
        tree.link(compositor.APP_EGL, '/'+compositor.APP_ADAPTER)
        compile_one(compositor.HUB, *arm64, '-isystem', resource/'include',
                    '-Wl,-no-pie,--allow-shlib-undefined',
                    '-Wl,--dynamic-linker=/lib/ld-musl-aarch64.so.1', start, init, SRC/'app-gles-hub.c',
                    *libraries('lib/ld-musl-aarch64.so.1'), builtins, fini)
        if '-DPROBE_APPGL=1' in flags:
            compile_one('bin/appgl-test', *arm32, '--sysroot='+str(touch_sysroot.resolve()),
                        *inc, SRC/'tests'/'appgl.c', app_lib,
                        *libraries('lib/libX11.so.6', 'lib/libdl.so.2', 'lib/libpthread.so.0', 'lib/libgcc_s.so.1',
                                   'lib/libc.so.6'))
            compile_one('bin/egl-image-test', *arm32, '--sysroot='+str(touch_sysroot.resolve()),
                        *inc, SRC/'tests'/'egl_image_test.c', compositor_lib,
                        *libraries('lib/libX11.so.6', 'lib/libdl.so.2', 'lib/libpthread.so.0', 'lib/libgcc_s.so.1',
                                   'lib/libc.so.6'))
    if '-DWITH_CAMERA=1' in flags:
        camera = scratch/'camss'
        subprocess.run([rustc(), '--edition=2024', '--target', RUST_TARGET, '-Dwarnings',
                        '-Cpanic=abort', '-Copt-level=3', '-Clto=fat', '-Ccodegen-units=1',
                        '-Cstrip=symbols', '-Clinker=rust-lld', '--remap-path-prefix='+str(SRC)+'=ports/fajita',
                        *(['--cfg', 'probe'] if '-DPROBE_CAMERA=1' in flags else []),
                        SRC/'camera/main.rs', '-o', camera], check=True)
        tree.file('bin/camss', camera.read_bytes(), 0o755)
        client = rust_library(scratch, 'camera', target=EGL_TARGET)
        compile_one('usr/lib/libfajita-camera.so', *arm32[:4], '-fPIC', '-shared',
                    '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs,--gc-sections,-s',
                    '-Wl,-u,camera_make,-u,gst_element_class_add_static_pad_template', client,
                    *libraries('lib/libgstapp-0.10.so.0', 'lib/libgstreamer-0.10.so.0',
                               'lib/libgstphotography-0.10.so.0',
                               'lib/libgobject-2.0.so.0', 'lib/libdl.so.2', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
    native = [('init.c', 'init')]
    if '-DWITH_RETAIL_UI=1' in flags:
        import launcher
        # The booster loads Qt before dispatch. Select the default device
        # query once from the whole image, independently of its clients.
        trace = '-DPR13_UPSTART=1' in flags and '-DPROBE_MEDIA=1' in flags
        positioning = launcher.no_position_device(tree)
        objects = []
        for name, selected in (('position', positioning), ('gallery', trace), ('memnotify', '-DPR13_SETUP=1' in flags)):
            if not selected:
                continue
            obj = scratch/(name+'.o')
            subprocess.run([rustc(), '--edition=2024', '--target', EGL_TARGET, '--crate-type=lib',
                            '--emit=obj', '-Dwarnings', '-Cpanic=abort', '-Copt-level=s', '-Crelocation-model=pic',
                            '--remap-path-prefix='+str(SRC)+'=ports/fajita',
                            SRC/(name+'.rs'), '-o', obj], check=True)
            objects.append(obj)
        compile_one(launcher.ADAPTER, *arm32[:4], '--sysroot='+str(touch_sysroot.resolve()),
                    '-fPIC', '-shared', '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs',
                    '-Wl,-soname,libfajita-session.so', *flags, SRC/'launcher-compat.c', *objects,
                    *(libraries('lib/librt.so.1') if trace else []),
                    *(libraries('lib/libpthread.so.0') if '-DPR13_SETUP=1' in flags else []),
                    *libraries('lib/libcreds.so.2', 'lib/libdl.so.2', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        require((launcher.POSITION_FACTORY in tree.resolve(launcher.ADAPTER)) == positioning,
                'unexpected Qt default positioning adapter')
        import xsession
        writers = [f for f in flags if f in ('-DPROBE_HISTORY=1', '-DPROBE_LOCAL_ACTIONS=1')]
        require(len(writers) <= 1, 'mixed session writers')
        compile_one(xsession.ADAPTER, *arm32[:4], '--sysroot='+str(touch_sysroot.resolve()),
                    '-fPIC', '-shared', '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs',
                    '-Wl,-soname,libfajita-contactsd.so', *writers,
                    SRC/'contactsd-compat.c',
                    *libraries('lib/libcreds.so.2', 'lib/libdl.so.2', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        from device_mode import ADAPTERS
        for name in ADAPTERS:
            soname = 'libfajita-'+name+'.so'
            touch_fifo = name == 'mode-input' and '-DFAJITA_LINUX_739=1' in flags
            io_flags = ['-DFAJITA_LINUX_739=1', '-isystem',
                        touch_sysroot.resolve()/'usr/include/glib-2.0'] if touch_fifo else []
            if name == 'mode-input' and ('-DWCN739_SETTINGS=1' in flags or '-DWCN739_MOBILE=1' in flags):
                radio = scratch/'wcn-radio.o'
                subprocess.run([rustc(), '--edition=2024', '--target', EGL_TARGET, '--crate-type=lib',
                                '--emit=obj', '-Dwarnings', '-Cpanic=abort', '-Copt-level=s', '-Crelocation-model=pic',
                                '-Ctarget-cpu=cortex-a8', '--remap-path-prefix='+str(SRC)+'=ports/fajita',
                                *(['--cfg', 'resident'] if '-DWCN739_RESIDENT=1' in flags else []),
                                *(['--cfg', 'mobile'] if '-DWCN739_MOBILE=1' in flags else []),
                                *(['--cfg', 'daily'] if daily else []), SRC/'wcn739/radio.rs', '-o', radio], check=True)
                io_flags += ['-DWCN739_SETTINGS=1', radio, *libraries('lib/libdbus-1.so.3')]
            compile_one('usr/lib/'+soname, *arm32[:4], '--sysroot='+str(touch_sysroot.resolve()),
                        '-fPIC', '-shared', '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs',
                        '-Wl,-soname,'+soname, *io_flags, SRC/(name+'.c'),
                        *libraries(*(['lib/libcreds.so.2'] if name == 'mode-peer' else []),
                                   *(['lib/libglib-2.0.so.0'] if touch_fifo else []),
                                   'lib/libdl.so.2', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
    elif '-DSYSTEM_UI=1' in flags:
        native.append(('heartbeat.c', 'bin/heartbeat'))
    if '-DWITH_RETAIL_UI=1' in flags:
        from desktop import PLAYLIST_STEM

        inc = touch_sysroot.resolve()/'usr'/'include'
        adapters = [('paint', 'libfajita-paint.so'), ('dcp-compat', 'libfajita-dcp.so'),
                    ('playlist', 'libfajita-playlist.so')]
        if '-DWITH_MCOMPOSITOR=1' in flags:
            adapters.append(('raster', 'libfajita-raster.so'))
        for source, name in adapters:
            extra = ()
            options = [f'-DPLAYLIST_STEM="{PLAYLIST_STEM}"'] if source == 'playlist' else []
            if source == 'raster':
                # Optional high-resolution and CPU affinity bindings belong to this port.
                options.extend(('-iquote', SRC))
                if '-DFAJITA_LINUX_739=1' in flags:
                    options.append('-DRASTER_AFFINITY=1')
                options.extend(flag for flag in ('-DWITH_RETINA=1', '-DPROBE_DENSITY=1',
                                                '-DFAJITA_LINUX_739=1') if flag in flags)
                if '-DWITH_RETINA=1' in options and '-DFAJITA_LINUX_739=1' in options:
                    extra = ('lib/libxcb.so.1',)
            if source == 'paint':
                if '-DWITH_MCOMPOSITOR=1' in flags:
                    options.append('-DWITH_MCOMPOSITOR=1')
                extra = ('lib/libXdamage.so.1', 'lib/libX11.so.6')
                if '-DUI_CHECK=1' in flags:
                    options.append('-DUI_CHECK=1')
            obj = qt_object(touch_sysroot, source, *options, '-fPIC', '-DQT_SHARED', '-D_GNU_SOURCE',
                            '-isystem', inc/'qt4/QtMobility', '-isystem', inc/'gconf/2',
                            '-isystem', inc/'glib-2.0', '-isystem', inc/'dbus-1.0')
            compile_one('usr/lib/'+name, *arm32[:4], '-shared',
                        '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs,-soname,'+name,
                        obj, *libraries(*extra, 'lib/libmeegotouchcore.so.0', 'lib/libQtGui.so.4',
                                        'lib/libgconf-2.so.4', 'lib/libgobject-2.0.so.0',
                                        'lib/libQtCore.so.4', 'lib/libstdc++.so.6', 'lib/libdl.so.2',
                                        'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        if '-DPR13_UPSTART=1' in flags:
            compile_one('usr/lib/libfajita-ohm-event.so', *arm32[:4], '--sysroot='+str(touch_sysroot.resolve()),
                        '-fPIC', '-shared', '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs',
                        '-Wl,-soname,libfajita-ohm-event.so', SRC/'ohm-event.c',
                        *libraries('lib/libdl.so.2', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
            compile_one('usr/lib/libfajita-lock-orientation.so', *arm32[:4], '-fPIC', '-shared',
                        '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs,-s',
                        '-Wl,-soname,libfajita-lock-orientation.so', SRC/'lock-orientation.c',
                        *libraries('lib/libmeegotouchcore.so.0'))
            if '-DWCN739_ONLINE=1' in flags or daily:
                uim = rust_library(scratch, 'uim', target=EGL_TARGET, daily=daily)
                # Linker arguments enter the compiler cache key verbatim.
                script = (b'GLIBC_2.4 { global: dlopen; socket; bind; };\n'
                          b'UIM_1 { global: pn_route_subscribe; pn_route_unsubscribe; '
                          b'isi_sim_*; sim_get_status; isi_csnet_init; isi_csnet_cleanup; local: *; };\n')
                if daily:
                    script = script.replace(b'sim_get_status;', b'sim_get_status; sim_query_imsi; sim_query_iccid;')
                exports = scratch/('uim-'+sha(script)+'.exports')
                exports.write_bytes(script)
                compile_one('usr/lib/libfajita-uim.so', *arm32[:4], '--sysroot='+str(touch_sysroot.resolve()),
                            '-ftls-model=initial-exec',
                            '-fPIC', '-shared', '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs,--gc-sections,-s',
                            '-Wl,-soname,libfajita-uim.so,--version-script='+str(exports), SRC/'uim.c', uim,
                            *libraries('lib/libglib-2.0.so.0', 'lib/libdl.so.2', 'lib/librt.so.1',
                                       'lib/libgcc_s.so.1', 'lib/libc.so.6'))
                script = b'SSC_1 { global: isi_poll; local: *; };\n'
                exports = scratch/('ssc-'+sha(script)+'.exports')
                exports.write_bytes(script)
                compile_one('usr/lib/libfajita-ssc.so', *arm32[:4], '--sysroot='+str(touch_sysroot.resolve()),
                            '-DFAJITA_SSC', '-fPIC', '-shared', '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs,--gc-sections,-s',
                            '-Wl,-soname,libfajita-ssc.so,--version-script='+str(exports), SRC/'uim.c', uim,
                            *libraries('lib/libdl.so.2', 'lib/librt.so.1', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
            client = rust_library(scratch, 'qmkeys', target=EGL_TARGET)
            observe_keys = ('-DPR13_POLICY_RECOVERY=1' in flags or
                            ('-DPR13_OVERLAY=1' in flags and
                             {'-DDESKTOP_CHECK=1', '-DAPPS_CHECK=1'}.intersection(flags)))
            obj = qt_object(touch_sysroot, 'qmkeys', '-fPIC', '-DQT_SHARED', '-D_GNU_SOURCE',
                            *(['-DPR13_KEY_OBSERVER=1'] if observe_keys else []))
            compile_one('usr/lib/libfajita-qmkeys.so', *arm32[:4], '-shared',
                        '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs,--gc-sections,-s',
                        '-Wl,-soname,libfajita-qmkeys.so,--exclude-libs,ALL', obj, client,
                        *libraries('lib/libQtNetwork.so.4', 'lib/libQtCore.so.4', 'lib/libstdc++.so.6',
                                   'lib/libdl.so.2', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        obj = qt_object(touch_sysroot, 'video-query', '-fPIC', '-DQT_SHARED', '-D_GNU_SOURCE')
        compile_one('usr/lib/libfajita-query.so', *arm32[:4], '-shared',
                    '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs,-soname,libfajita-query.so',
                    obj, *libraries('lib/libQtCore.so.4', 'lib/libstdc++.so.6', 'lib/libdl.so.2',
                                    'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        language = ['-DWITH_CHINESE=1'] if '-DWITH_CHINESE=1' in flags else []
        if '-DWITH_RESIDENT=1' in flags:
            language.append('-DWITH_RESIDENT=1')
            obj = qt_object(touch_sysroot, 'power-menu', '-fno-pie', '-fno-use-cxa-atexit', *language)
            compile_one('usr/bin/fajita-power', *arm32, obj,
                        *libraries('lib/libQtGui.so.4', 'lib/libQtCore.so.4', 'lib/libstdc++.so.6',
                                   'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        obj = qt_object(touch_sysroot, 'sensor-check', '-fno-pie', '-fno-use-cxa-atexit',
                        '-isystem', touch_sysroot.resolve()/'usr/include/qt4/QtMobility')
        compile_one('bin/sensor-check', *arm32, obj,
                    *libraries('lib/libQtSensors.so.1', 'lib/libcontextsubscriber.so.0',
                               'lib/libQtDBus.so.4', 'lib/libQtCore.so.4', 'lib/libstdc++.so.6',
                               'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        bus_flags = [x for x in flags if x in ('-DWITH_FEEDBACK=1', '-DPROBE_CONNECTIVITY=1',
                                               '-DPROBE_WLANCOND=1', '-DWCN739_DRIVER=1', '-DWCN739_STATION=1',
                                               '-DWCN739_SETTINGS=1', '-DWCN739_SETTINGS_CHECK=1')]
        cellular = '-DWCN739_DATA=1' in flags or '-DWCN739_MOBILE=1' in flags
        if cellular or '-DWCN739_STATION=1' in bus_flags:
            config = [rustc(), '--edition=2024', '-Dwarnings', '-Cpanic=abort', '-Copt-level=s',
                      '-Clto=fat', '-Ccodegen-units=1', '--remap-path-prefix='+str(SRC)+'=ports/fajita']
            if not resident and not daily and (cellular or '-DWCN739_WEB=1' in flags):
                web = scratch/'libwcn_web.a'
                subprocess.run([*config, '--target', RUST_TARGET, '--crate-type=staticlib',
                                SRC/'wcn739/web.rs', '-o', web], check=True)
                compile_one('bin/cmnet-web' if cellular else 'bin/wcn-web', *arm64,
                            *(['-DWCN739_DATA=1'] if cellular else []), '-Wl,-no-pie,--allow-shlib-undefined,--gc-sections,-s',
                            '-Wl,--dynamic-linker=/lib/ld-musl-aarch64.so.1', start, init, SRC/'wcn-web.c', web,
                            *libraries('xl/lib/libcurl.so.4', 'lib/ld-musl-aarch64.so.1'), builtins, fini)
        if '-DWCN739_SETTINGS=1' in flags or '-DWCN739_MOBILE=1' in flags:
            import wcn_station
            # ContextKit resolves pluginFactory from the original DT_NEEDED
            # plugin. This object supplies its two missing Qt slots.
            callbacks = scratch/'mce-callbacks.o'
            subprocess.run([*config, '--target', EGL_TARGET, '--crate-type=lib', '--emit=obj',
                            '-Ctarget-cpu=cortex-a8', '-Crelocation-model=pic',
                            SRC/'wcn739/mce.rs', '-o', callbacks], check=True)
            compile_one(wcn_station.MCE_SUBSCRIBER, *arm32[:4], '-shared',
                        '-Wl,-soname,libfajita-mce.so,--hash-style=sysv,--allow-shlib-undefined,-z,defs',
                        callbacks, *libraries(wcn_station.MCE_ORIGINAL, 'lib/libgcc_s.so.1'))
        if daily or '-DWCN739_STATION=1' in bus_flags:
            import wcn_station
            if '-DWCN739_WEB=1' in flags:
                obj = qt_object(touch_sysroot, 'wcn-qt', '-fno-pie', '-fno-use-cxa-atexit')
                compile_one('bin/wcn-qt', *arm32, obj,
                            *libraries('lib/libQtNetwork.so.4', 'lib/libQtCore.so.4', 'lib/libstdc++.so.6',
                                       'lib/libgcc_s.so.1', 'lib/libpthread.so.0', 'lib/libc.so.6'))
            lease = scratch/'wcn-lease'
            subprocess.run([*config, '--target', RUST_TARGET, '-Cstrip=symbols', '-Clinker=rust-lld',
                            *(['--cfg', 'daily'] if daily else []), SRC/'wcn739/lease.rs', '-o', lease], check=True)
            tree.file(wcn_station.HOOK, lease.read_bytes(), 0o755)
            if not daily:
                client = scratch/'libwcn_client.a'
                subprocess.run([*config, '--target', EGL_TARGET, '--crate-type=staticlib', '-Ctarget-cpu=cortex-a8',
                                *(['--cfg', 'repeat_target'] if '-DWCN739_WEB=1' in flags or
                                  '-DWCN739_INTERACTIVE=1' in flags else []),
                                *(['--cfg', 'settings'] if '-DWCN739_SETTINGS=1' in flags else []),
                                SRC/'wcn739/connect.rs', '-o', client], check=True)
                compile_one(wcn_station.CLIENT, *arm32, '-Wl,--gc-sections,-s', client,
                            *libraries('lib/libconic.so.0', 'lib/libconnsettings.so.0', 'lib/libnl.so.1', 'lib/libdbus-1.so.3',
                                       'lib/libdbus-glib-1.so.2', 'lib/libglib-2.0.so.0', 'lib/libgobject-2.0.so.0',
                                       'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        if '-DPROBE_CONNECTIVITY=1' in bus_flags:
            import connectivity
            board = scratch/'connectivity-board'
            subprocess.run([rustc(), '--edition=2024', '--target', RUST_TARGET, '-Dwarnings',
                            '-Cpanic=abort', '-Copt-level=s', '-Clto=fat', '-Ccodegen-units=1',
                            '-Cstrip=symbols', '-Clinker=rust-lld', '--remap-path-prefix='+str(SRC)+'=ports/fajita',
                            *(['--cfg', 'nl80211'] if '-DPROBE_WLANCOND=1' in bus_flags else []),
                            SRC/'connectivity.rs', '-o', board], check=True)
            tree.file(connectivity.BOARD, board.read_bytes(), 0o755)
            if '-DPROBE_WLANCOND=1' in bus_flags:
                compile_one('bin/wlancond-check', *arm64, '-Wl,-no-pie,--allow-shlib-undefined',
                            '-Wl,--dynamic-linker=/lib/ld-musl-aarch64.so.1', start, init,
                            SRC/'wlancond-check.c', *libraries('lib/ld-musl-aarch64.so.1'), builtins, fini)
        inbound = daily or '-DWCN739_INCOMING=1' in flags
        phone = inbound or '-DWCN739_PHONE=1' in flags
        if phone:
            for role in (('mc', 'peer', 'pixmap') if inbound else ('mc', 'peer')):
                permission = scratch/f'call-{role}.o'
                subprocess.run([rustc(), '--edition=2024', '--target', EGL_TARGET, '--crate-type=lib',
                                '--emit=obj', '-Dwarnings', '-Cpanic=abort', '-Copt-level=2',
                                '-Crelocation-model=pic', '-Ctarget-cpu=cortex-a8',
                                '--remap-path-prefix='+str(SRC)+'=ports/fajita',
                                *(['--cfg', 'acl_peer'] if role == 'peer' else []),
                                *(['--cfg', 'daily'] if daily and role == 'peer' else []),
                                *(['--cfg', 'early_account'] if role == 'mc' and daily and overlay_inputs
                                   and not resident else []),
                                SRC/'cellular'/('call_pixmap.rs' if role == 'pixmap' else 'permission.rs'),
                                '-o', permission], check=True)
                soname = f'libfajita-call-{role}.so'
                compile_one('usr/lib/'+soname, *arm32[:4], '-fPIC', '-shared',
                            '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs',
                            '-Wl,-soname,'+soname, permission,
                            *libraries(*(('lib/libQtGui.so.4', 'lib/libstdc++.so.6') if role == 'pixmap' else
                                         ('lib/libcreds.so.2', 'lib/libdl.so.2')), 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
            adapter = rust_library(scratch, 'cellular', target=EGL_TARGET, phone=True, inbound=inbound,
                                   daily=daily, upstart=daily, overlay=daily and bool(overlay_inputs))
            compile_one('bin/telephony', *arm32, '-Wl,--gc-sections,-s', adapter,
                        *libraries(*(['lib/libpulse-simple.so.0'] if inbound else []), 'lib/libdbus-1.so.3', 'lib/libglib-2.0.so.0', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        mobile = '-DWCN739_MOBILE=1' in flags
        if '-DPROBE_CELLULAR=1' in flags or mobile:
            obj = qt_object(touch_sysroot, 'cellular', '-fno-pie', '-fno-use-cxa-atexit',
                            '-isystem', inc/'dbus-1.0', *(['-DWCN739_MOBILE=1'] if mobile else []))
            adapter = rust_library(scratch, 'cellular', target=EGL_TARGET, upstart=daily, mobile=mobile,
                                   live_ms=live_ms, daily=daily, resident=resident, overlay=bool(overlay_inputs))
            libs = ('lib/libconnsettings.so.0', 'lib/libglib-2.0.so.0', 'lib/libgobject-2.0.so.0') if mobile else ()
            if mobile and not daily:
                libs += ('lib/libconic.so.0', 'lib/libdbus-glib-1.so.2')
            compile_one('bin/mobile' if mobile else 'bin/cellular', *arm32, '-Wl,--gc-sections,-s', obj, adapter,
                        *libraries(*libs, 'lib/libcellular-qt.so.1', 'lib/libcontextprovider.so.0',
                                   'lib/libcontextsubscriber.so.0', 'lib/libdbus-1.so.3', 'lib/libQtDBus.so.4',
                                   'lib/libQtCore.so.4', 'lib/libstdc++.so.6', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        if '-DPR13_UPSTART=1' in flags:
            bus_flags.append('-DPR13_UPSTART=1')
            if {'-DPR13_SETUP=1', '-DDESKTOP_CHECK=1', '-DPR13_OFFLINE_DESKTOP=1'} <= set(flags):
                bus_flags.append('-DSESSION_RESOLVE=1')
            bus_flags.extend(f for f in flags if f in ('-DPR13_NETWORKS=1', '-DPR13_BLUETOOTH=1',
                                                       '-DPR13_OFFLINE_DESKTOP=1', '-DPR13_SETUP=1',
                                                       '-DPR13_FRESH=1', '-DPR13_OVERLAY=1'))
            if wireless:
                bus_flags.append('-DPR13_LIVE_ICD=1')
            if daily:
                bus_flags.append('-DWCN739_DAILY=1')
                if resident:
                    bus_flags.append('-DWCN739_RESIDENT=1')
            if '-DWCN739_ONLINE=1' in flags:
                bus_flags.append('-DWCN739_ONLINE=1')
        if trace:
            bus_flags.append('-DGALLERY_TRACE=1')
        obj = qt_object(touch_sysroot, 'bus-check', '-fno-pie', '-fno-use-cxa-atexit',
                        '-isystem', inc/'dbus-1.0', *bus_flags)
        compile_one('bin/bus-check', *arm32, obj,
                    *(libraries('lib/libX11.so.6', 'lib/libcellular-qt.so.1')
                      if '-DWCN739_ONLINE=1' in bus_flags else []),
                    *(libraries('lib/librt.so.1') if trace else []),
                    *(libraries('lib/libnl.so.1', 'lib/libcontextsubscriber.so.0')
                      if '-DPROBE_CONNECTIVITY=1' in bus_flags else
                      libraries('lib/libcontextsubscriber.so.0') if '-DWCN739_SETTINGS_CHECK=1' in bus_flags or '-DPR13_UPSTART=1' in bus_flags else []),
                    *libraries('lib/libdbus-1.so.3', 'lib/libQtDBus.so.4', 'lib/libQtCore.so.4',
                               'lib/libstdc++.so.6', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        if '-DKEYBOARD_SLIDE=1' in flags:
            obj = qt_object(touch_sysroot, 'slide-check', '-fPIC', '-DQT_SHARED', '-D_GNU_SOURCE')
            compile_one(xsession.SLIDE, *arm32[:4], '-shared',
                        '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs,-soname,'+Path(xsession.SLIDE).name,
                        obj, *libraries('lib/libQtCore.so.4', 'lib/libstdc++.so.6', 'lib/libdl.so.2',
                                        'lib/librt.so.1', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        if '-DDESKTOP_CHECK=1' in flags:
            overlay = '-DPR13_OVERLAY=1' in flags
            options = ['-DDESKTOP_CHECK=1', '-DPR13_OVERLAY=1'] if overlay else []
            obj = qt_object(touch_sysroot, 'session-check', '-fno-pie', '-fno-use-cxa-atexit', *options)
            order = [rust_library(scratch, 'gallery_order', target=EGL_TARGET),
                     *libraries('lib/libQtDBus.so.4')] if overlay else []
            compile_one(xsession.CHECK, *arm32, obj, *order,
                        *libraries('lib/libsqlite3.so.0', 'lib/libQtGui.so.4', 'lib/libQtCore.so.4',
                                   'lib/libstdc++.so.6', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        if '-DPROBE_FEEDS=1' in flags:
            obj = qt_object(touch_sysroot, 'feeds-check', '-fno-pie', '-fno-use-cxa-atexit')
            compile_one(xsession.FEEDS_CHECK, *arm32, obj,
                        *libraries('lib/libQtDBus.so.4', 'lib/libQtCore.so.4', 'lib/libstdc++.so.6',
                                   'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        if '-DPROBE_SEARCH=1' in flags:
            compile_one(xsession.SEARCH_CHECK, *arm32, '--sysroot='+str(touch_sysroot.resolve()),
                        SRC/'search-check.c', *libraries('lib/libsqlite3.so.0', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        if writers:
            actions = '-DPROBE_LOCAL_ACTIONS=1' in writers
            obj = qt_object(touch_sysroot, 'history-check', '-fno-pie', '-fno-use-cxa-atexit', '-D_GNU_SOURCE',
                            *writers, '-isystem', inc/'dbus-1.0', '-isystem', inc/'qt4/QtMobility',
                            '-isystem', inc/'qt4/QtContacts')
            policy = [rust_library(scratch, 'local_actions', target=EGL_TARGET)] if actions else []
            compile_one(xsession.ACTION_CHECK if actions else xsession.HISTORY_CHECK, *arm32, obj, *policy,
                        *libraries('lib/libcommhistory.so.0', 'lib/libQtContacts.so.1',
                                   'lib/libdbus-1.so.3', 'lib/libQtDBus.so.4',
                                   'lib/libQtCore.so.4', 'lib/libstdc++.so.6', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        if '-DPROBE_FEEDBACK=1' in flags:
            compile_one('bin/ngf-check', *arm32, '--sysroot='+str(touch_sysroot.resolve()),
                        *(f for f in flags if f == '-DPR13_UPSTART=1'),
                        '-isystem', inc/'dbus-1.0', SRC/'ngf-check.c',
                        *libraries('lib/libngf0-0.1.so.0', 'lib/libdbus-1.so.3', 'lib/libgcc_s.so.1',
                                   'lib/libc.so.6'))
        compile_one('bin/battery-hal', *arm32, '--sysroot='+str(touch_sysroot.resolve()),
                    '-isystem', inc/'dbus-1.0', '-isystem', inc/'glib-2.0', SRC/'battery-hal.c',
                    *libraries('lib/libdbus-1.so.3', 'lib/libdbus-glib-1.so.2', 'lib/libglib-2.0.so.0',
                               'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        compile_one('bin/screen-service', *arm32, '--sysroot='+str(touch_sysroot.resolve()),
                    '-isystem', inc/'dbus-1.0', '-isystem', inc/'gconf/2', '-isystem', inc/'glib-2.0',
                    *flags, SRC/'screen-service.c',
                    *libraries('lib/libdbus-1.so.3', 'lib/libdbus-glib-1.so.2', 'lib/libgconf-2.so.4', 'lib/libglib-2.0.so.0',
                               'lib/libgobject-2.0.so.0', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
    # PID 1 uses the same process placement and weights as the display governor.
    # Its static link discards unrelated sections, including the display ABI.
    scanout = rust_library(scratch, 'scanout', upstart='-DPR13_UPSTART=1' in flags)

    def media_entries():
        from core.pr13.media_actions import mounts
        return '-DPR13_ENTRIES='+','.join(f'"/{path}"' for path in mounts('-DPROBE_MEDIA=1' in flags))

    for source, dest in native:
        opts = init_flags if dest == 'init' else ()
        native_libs = [scanout] if dest == 'init' else []
        if dest == 'init' and '-DPR13_UPSTART=1' in flags:
            networks = '-DPR13_NETWORKS=1' in flags
            native_libs.append(rust_library(scratch, 'upstart', networks=networks, wireless=wireless and not networks,
                                            setup='-DPR13_SETUP=1' in flags, fresh='-DPR13_FRESH=1' in flags,
                                            bluetooth='-DPR13_BLUETOOTH=1' in flags, daily=daily, resident=resident,
                                            overlay='-DPR13_OVERLAY=1' in flags,
                                            storage=next((mode for mode in ('resident', 'write', 'read', 'clean', 'recover')
                                                          if '-DPR13_DATA_'+mode.upper()+'=1' in opts), None)))
            import upstart
            if '-DPR13_MEDIA=1' in flags:
                opts = (*opts, media_entries())
            slots = upstart.AUDIO_JOBS | upstart.FEEDBACK | upstart.ANIMATION | upstart.NETWORK_JOBS
            if daily:
                slots |= upstart.WLAN_JOBS
            if '-DPR13_OVERLAY=1' in flags:
                slots |= upstart.OVERLAY_BUSES
                opts = (*opts, f'-DPR13_OVERLAY_FIFO_LIBC="{upstart.OVERLAY_FIFO_LIBC}"',
                        '-DPR13_OVERLAY_BINDS='+','.join(
                            f'{{"/{src}","{upstart.OVERLAY_ROOT}/{dst}"}}' for src, dst in
                            upstart.overlay_bindings(daily=daily, slide='-DKEYBOARD_SLIDE=1' in flags)))
                if daily:
                    opts = (*opts, '-DPR13_RADIO_BINDS='+','.join(
                        f'{{"/{src}","{upstart.OVERLAY_ROOT}/{dst}"}}'
                        for dst, (src, _) in upstart.radio_overrides().items()))
            enabled = [(n not in upstart.FEEDBACK or '-DWITH_FEEDBACK=1' in flags)
                       and (n not in upstart.NETWORK_JOBS or networks or wireless and n == upstart.ICD) for n in slots]
            opts = (*opts, '-DUPSTART_NAMES='+','.join(
                f'"{n}"' if on else '""' for n, on in zip(slots, enabled, strict=True)),
                '-DUPSTART_PROGRAMS='+','.join(
                f'"{p}"' if on else '""' for (_, p), on in zip(slots.values(), enabled, strict=True)))
        compile_one(dest, *arm64, *flags, *opts, '-static', '-Wl,--gc-sections,-s', start, init,
                    SRC/source, *native_libs, musl/'lib'/'libc.a', builtins, fini)
    if '-DWITH_HARDWARE=1' in flags:
        kernels = ['scale']
        if '-DWITH_RETAIL_UI=1' in flags:
            kernels.append('card')
        for kernel in kernels:
            subprocess.run([os.environ.get('GLSLANG_VALIDATOR', 'glslangValidator'), '-V',
                            *(flag for flag in ('-DPROBE_DENSITY=1', '-DWITH_RETINA=1', '-DWITH_BILINEAR=1',
                                                '-DSHARED_SCREEN=1')
                              if kernel == 'scale' and flag in flags),
                            '--vn', kernel+'_spv', '-o', scratch/(kernel+'_spv.h'), SRC/(kernel+'.comp')], check=True)
        opts = [flag for flag in flags if flag in ('-DWITH_CHINESE=1', '-DWITH_WIFI=1',
                                                  '-DWITH_RETAIL_UI=1', '-DWITH_RESIDENT=1', '-DWITH_MCOMPOSITOR=1',
                                                  '-DWITH_ROM=1',
                                                  '-DWITH_WEB=1', '-DWITH_USB_NET=1', '-DWITH_MODEM_POWER=1',
                                                  '-DWITH_WIFI_SCAN=1', '-DWITH_WLAN_DRIVER=1', '-DWITH_WIFI_JOIN=1',
                                                  '-DWITH_HOST_POWER=1', '-DWITH_WLFW_CHECK=1')]
        if '-DWITH_RETAIL_UI=1' not in flags:
            obj = qt_object(touch_sysroot, 'settings', '-fno-pie', '-fno-use-cxa-atexit', *opts)
            compile_one('usr/bin/fajita-settings', *arm32, obj,
                        *libraries('lib/libQtGui.so.4', 'lib/libQtCore.so.4', 'lib/libstdc++.so.6',
                                   'lib/libgcc_s.so.1', 'lib/libc.so.6'))
        pulse = ['-isystem', scratch/'pulse'/'usr'/'include']
        if '-DWITH_RETAIL_UI=1' in flags:
            compile_one('bin/startup-logo', *arm32, '--sysroot='+str(touch_sysroot.resolve()),
                        SRC/'startup-logo.c', *libraries('lib/libjpeg.so.62', 'lib/libc.so.6'))
            stop = scratch/'mpi-exit.o'
            subprocess.run([rustc(), '--edition=2024', '--target', EGL_TARGET, '--crate-type=lib',
                            '--emit=obj', '-Dwarnings', '-Cpanic=abort', '-Copt-level=s', '-Crelocation-model=pic',
                            '-Ctarget-cpu=cortex-a8', '--remap-path-prefix='+str(SRC)+'=ports/fajita',
                            SRC/'mpi_exit.rs', '-o', stop], check=True)
            compile_one('usr/lib/libfajita-mpi.so', *arm32[:4], '--sysroot='+str(touch_sysroot.resolve()),
                        '-isystem', scratch/'gles',
                        *(flag for flag in flags if flag == '-DFAJITA_LINUX_739=1'),
                        '-fPIC', '-shared', '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs',
                        SRC/'mpi-compat.c', stop, *libraries('lib/libgstreamer-0.10.so.0', 'lib/libdl.so.2',
                                                      'lib/libX11.so.6', 'lib/libglib-2.0.so.0',
                                                      'lib/librt.so.1', 'lib/libgobject-2.0.so.0',
                                                      'lib/libc.so.6'))
            meter = []
            if '-DAPPS_CHECK=1' in flags and '-DPR13_UPSTART=1' in flags:
                meter = ['-DMUSIC_PCM_CHECK=1', *pulse, rust_library(scratch, 'player_pcm', target=EGL_TARGET)]
                compile_one('bin/music-audio', *arm32, '--sysroot='+str(touch_sysroot.resolve()), *pulse,
                            '-DMUSIC_PCM_CHECK=1', SRC/'tests/game_audio.c', *libraries('lib/libpulse.so.0', 'lib/libc.so.6'))
            compile_one('usr/lib/libfajita-media.so', *arm32[:4], '--sysroot='+str(touch_sysroot.resolve()),
                        '-fPIC', '-shared', '-Wl,--hash-style=sysv,--allow-shlib-undefined,-z,defs',
                        SRC/'media-compat.c', *meter, *libraries('lib/libdl.so.2', 'lib/libgcc_s.so.1', 'lib/libc.so.6'))
            if '-DPROBE_ANGRYBIRDS=1' in flags:
                compile_one('bin/game-audio', *arm32, '--sysroot='+str(touch_sysroot.resolve()), *pulse,
                            SRC/'tests/game_audio.c', *libraries('lib/libpulse.so.0', 'lib/libc.so.6'))
            compile_one('bin/pulse-output', *arm32, '--sysroot='+str(touch_sysroot.resolve()), *pulse,
                        SRC/'pulse-output.c', *libraries('lib/libpulse-simple.so.0', 'lib/libc.so.6'))
        else:
            compile_one('bin/alert', *arm32, '--sysroot='+str(touch_sysroot.resolve()), *pulse,
                        SRC/'alert.c', *libraries('lib/libpulse-simple.so.0', 'lib/libc.so.6'))
        test = ['-DWITH_ACOUSTIC=1'] if '-DWITH_ACOUSTIC=1' in flags else []
        compile_one('bin/music', *arm64, *pulse, *test, '-Wl,-no-pie,--allow-shlib-undefined',
                    '-Wl,--dynamic-linker=/lib/ld-musl-aarch64.so.1', start, init, SRC/'music.c',
                    *libraries('xl/lib/libmpg123.so.0', 'xl/lib/libpulse-simple.so.0',
                               'lib/ld-musl-aarch64.so.1'), builtins, fini)
        hwlibs = ['xl/lib/libtinyalsa.so.2']
        if '-DWITH_WIFI=1' in flags or '-DWITH_WIFI_JOIN=1' in flags:
            hwlibs.append('xl/lib/libcrypto.so.3')
        if '-DWITH_WEB=1' in flags:
            compile_one('bin/web-read', *arm64, *opts, '-isystem', musl/'include'/'libxml2',
                        '-Wl,-no-pie,--allow-shlib-undefined', '-Wl,--dynamic-linker=/lib/ld-musl-aarch64.so.1',
                        start, init, SRC/'web-read.c', *libraries('xl/lib/libcurl.so.4', 'xl/lib/libxml2.so.2',
                                                                 'lib/ld-musl-aarch64.so.1'), builtins, fini)
        if '-DWITH_RETAIL_UI=1' in flags:
            includes = scratch/'ssc/usr'
            compile_one('bin/ssc-reader', *arm64, '-isystem', includes/'include/glib-2.0',
                        '-isystem', includes/'lib/glib-2.0/include', '-isystem', includes/'include/libssc',
                        '-Wl,-no-pie,--allow-shlib-undefined', '-Wl,--dynamic-linker=/lib/ld-musl-aarch64.so.1',
                        start, init, SRC/'ssc-reader.c', *libraries('xl/lib/libssc.so.1', 'xl/lib/libgio-2.0.so.0',
                            'xl/lib/libglib-2.0.so.0', 'xl/lib/libgobject-2.0.so.0',
                            'lib/ld-musl-aarch64.so.1'), builtins, fini)
        tools = [('hardware', hwlibs)]
        pack_lib = 'xl/lib/libz.so.1'
        if '-DWCN739_DAILY=1' in flags:
            from hardware import DAILY_DECODER
            pack_lib = DAILY_DECODER
        pack_libs = [pack_lib]
        if overlay_inputs and daily:
            # Daily uses Zstandard for the hardware pack and zlib for the retail pages.
            pack_libs.append('xl/lib/libz.so.1')
        tools.insert(0, ('load-pack', pack_libs))
        for source, libs in tools:
            opts = []
            adapter = []
            if source == 'hardware':
                if '-DMUTE_STARTUP=1' in flags and any(f.startswith('-DPR13_DATA=') for f in init_flags):
                    opts.append('-DPR13_DATA_PREROLL=1')
                activation = '-DWCN739_ACTIVATION=1' in flags
                cellular = '-DWCN739_DATA=1' in flags or '-DWCN739_MOBILE=1' in flags
                inbound = daily or '-DWCN739_INCOMING=1' in flags
                phone = inbound or '-DWCN739_PHONE=1' in flags
                voice = '-DWCN739_VOICE=1' in flags or phone
                ims = '-DWCN739_IMS=1' in flags
                online = cellular or voice or ims or '-DWCN739_ONLINE=1' in flags
                if activation or online or '-DWCN739_BASEBAND=1' in flags:
                    adapter = [rust_library(scratch, 'baseband', activation=activation, online=online, data=cellular,
                                            upstart='-DPR13_UPSTART=1' in flags,
                                            voice=voice, ims=ims or voice, phone=phone, inbound=inbound,
                                            mobile='-DWCN739_MOBILE=1' in flags, live_ms=live_ms,
                                            daily=daily, resident=resident, overlay=bool(overlay_inputs))]
                elif any(key in flags for key in ('-DWCN739_SERVICES=1', '-DWCN739_DRIVER=1')):
                    adapter = [rust_library(scratch, 'wcn739')]
                if '-DPR13_OVERLAY=1' in flags:
                    # The player log observer also runs with the daily baseband adapter.
                    adapter += ['-Wl,--gc-sections,--exclude-libs,libfajita_upstart.a',
                                scratch/'libfajita_upstart.a']
            if source == 'load-pack' and '-DWITH_RETAIL_UI=1' in flags:
                if any(f.startswith('-DPR13_LAYER_SECONDS=') for f in flags):
                    adapter = [rust_library(scratch, 'retail_layer', overlay='-DPR13_OVERLAY=1' in flags)]
                    if '-DPR13_MEDIA=1' in flags:
                        opts.append(media_entries())
                if '-DPR13_OVERLAY=1' in flags:
                    aegis_lib = rust_library(scratch, 'aegis_exec', target=EGL_TARGET, overlay=True, daily=daily)
                    compile_one('pr13-board/usr/bin/aegis-exec', *arm32, '--sysroot='+str(touch_sysroot.resolve()),
                                '-Wl,--gc-sections,-s', SRC/'aegis-exec.c', aegis_lib,
                                *libraries('lib/libgcc_s.so.1', 'lib/libc.so.6'))
                from retail_ui import desktop_files
                from startup_audio import DECODER
                daily_zh = wireless and '-DWITH_CHINESE=1' in flags
                if not overlay_inputs and '-DWCN739_MOBILE=1' in flags:
                    from hardware import DAILY_ZH_RAW, MOBILE_RAW
                    raw = DAILY_ZH_RAW if daily_zh else MOBILE_RAW
                    if daily:
                        from hardware import daily_extra
                        raw += daily_extra(sound='-DWITH_FEEDBACK=1' in flags)
                    opts.append(f'-DMOBILE_RAW={raw}')
                elif not overlay_inputs and daily_zh:
                    from core.pr13.retail import CHINESE_IME_PIN
                    opts.append(f"-DIME_EXTRA={CHINESE_IME_PIN['size']}")
                setup = '-DPR13_SETUP=1' in flags
                if setup and not overlay_inputs:
                    from core.pr13 import first_use
                    opts.append(f'-DSETUP_EXTRA={first_use.EXTRA_BYTES}')
                if overlay_inputs:
                    paths = DECODER
                    table = overlay_inputs.table.decode('ascii').replace('\x00', r'\000')
                    opts.append(f'-DPR13_BOARD_INPUTS="{table}"')
                else:
                    paths = desktop_files(setup=setup, daily_zh=daily_zh,
                                          upstart_feedback='-DPR13_UPSTART=1' in flags and
                                          ('-DWITH_FEEDBACK=1' in flags or '-DPR13_NETWORKS=1' in flags)) | DECODER
                require(all(re.fullmatch(r'[a-zA-Z0-9_./+-]+', n) for n in paths), 'unexpected pack path')
                opts.append('-DRETAIL_FILES='+','.join(f'"/{name}"' for name in paths))
            compile_one('bin/'+source, *arm64, *flags, *opts, '-Wl,-no-pie,--allow-shlib-undefined',
                        '-Wl,--dynamic-linker=/lib/ld-musl-aarch64.so.1', start, init, SRC/(source+'.c'),
                        *adapter, *libraries(*libs, 'lib/ld-musl-aarch64.so.1'), builtins, fini)
    damage = ['xl/lib/libXdamage.so.1'] if '-DWITH_HARDWARE=1' in flags else []
    neon = ['-isystem', resource/'include'] if '-DWITH_MCOMPOSITOR=1' in flags else []
    companion_inc = []
    companion_libs = []
    if '-DWITH_COMPANION=1' in flags:
        includes = scratch/'ssc/usr'
        companion_inc = ['-isystem', includes/'include/glib-2.0',
                         '-isystem', includes/'lib/glib-2.0/include']
        companion_libs = ['xl/lib/libglib-2.0.so.0']
    compile_one('bin/xbridge', *arm64, *flags, *neon, *companion_inc, '-I', scratch,
                '-Wl,-no-pie,--allow-shlib-undefined',
                '-Wl,--dynamic-linker=/lib/ld-musl-aarch64.so.1', start, init, SRC/'bridge.c', scanout,
                *libraries(*damage, 'xl/lib/libX11.so.6', 'xl/lib/libXtst.so.6',
                           *(['xl/lib/libX11-xcb.so.1', 'xl/lib/libxcb.so.1']
                             if '-DWITH_HARDWARE=1' in flags and '-DFAJITA_LINUX_739=1' in flags else []),
                           'xl/lib/libXcomposite.so.1', 'xl/lib/libXext.so.6', 'xl/lib/libz.so.1',
                           *companion_libs, 'lib/ld-musl-aarch64.so.1'), builtins, fini)


def check_elf(tree):
    """Check DT_NEEDED and symbol versions independently per executable/plugin closure."""
    defs = {}
    cache = {}
    files = {}
    for name, item in tree.rows.items():
        if not stat.S_ISREG(item.mode) or not item.data.startswith(b'\x7fELF') or name.endswith('.ko') or name.startswith('lib/firmware/'):
            continue
        b = item.data
        arch = b[4]
        require((arch, b[5], int.from_bytes(b[18:20], 'little')) in ((1, 1, 40), (2, 1, 183)), name)
        files[name] = b
    reports = elf_reports(files.values(), '-l', '-d', '--dyn-syms')
    for name, text in zip(files, reports, strict=True):
        arch = tree.rows[name].data[4]
        interp = re.findall(r'Requesting program interpreter: ([^\]]+)', text)
        if interp:
            require(interp == ['/lib/ld-linux.so.3' if arch == 1 else '/lib/ld-musl-aarch64.so.1'],
                    'unexpected loader for '+name)
            require(tree.resolve(interp[0][1:])[4] == arch, name)
        prefix = 'lib/' if arch == 1 else 'xl/lib/'
        needed = set()
        for soname in re.findall(r'\(NEEDED\).*Shared library: \[([^\]]+)\]', text):
            dep = prefix+soname
            require(tree.resolve(dep)[4] == arch, 'ABI mismatch for '+name)
            while stat.S_ISLNK(tree.rows[dep].mode):
                dep = tree.target(dep)
            needed.add(dep)
        imports, exports = set(), set()
        for line in text.splitlines():
            cols = line.split()
            if len(cols) < 8 or not cols[0].endswith(':') or cols[4] not in ('GLOBAL', 'WEAK'):
                continue
            symbol = cols[7].replace('@@', '@')
            if cols[6] == 'UND':
                if cols[4] == 'GLOBAL':
                    imports.add(symbol)
            else:
                exports.add(symbol)
                if '@@' in cols[7]:
                    exports.add(symbol.split('@')[0])
        defs[name] = arch, needed, imports, exports
    import compositor
    if compositor.APP_ADAPTER in defs:
        _, _, _, app_exports = defs[compositor.APP_ADAPTER]
        require(tree.resolve(compositor.APP_ADAPTER) == tree.resolve(compositor.APP_EGL),
                'application EGL alias changed')
        compositor.verify_app_adapter(tree.resolve(compositor.APP_ADAPTER), app_exports)
    for name, (arch, _, _, _) in defs.items():
        if not name.startswith(('bin/', 'sbin/', 'lib/dsme/', 'usr/bin/', 'usr/sbin/', 'usr/lib/', 'lib/module-', 'xl/lib/module-')) and name not in (
                'init', 'pr13-board/usr/bin/aegis-exec', 'xl/lib/libvulkan_freedreno.so', 'xl/lib/dri_gbm.so',
                'opt/rovio/angrybirdsfreemagic/bin/angrybirdsfreemagic'):
            continue
        todo, done = [name], set()
        if name == 'usr/lib/fajita-mpi/libgstxvid.so':
            todo.append('usr/lib/libfajita-mpi.so')
        if name.startswith('usr/lib/xorg/modules/'):
            todo.append('usr/bin/Xorg')
            if name.endswith('/dummy_drv.so'):
                todo.append('usr/lib/xorg/modules/libfb.so')
        if name.startswith('usr/lib/applauncherd/') or name == 'usr/bin/single-instance':
            # X11 calls are resolved from the real launcher host.
            todo.append('usr/bin/applauncherd.bin')
        # Device-mode plugins resolve the PR1.3 host API from their executable.
        # FeedEventUpdater loads this provider with Qt. Its linked
        # libFeedsCore supplies the plugin's QtSparql dependency.
        if name == 'usr/lib/feedreader/utils/plugins/libfeedseventprovider.so':
            todo.append('usr/lib/feedreader/utils/feedeventupdater')
        if name.startswith('usr/lib/contactsd-1.0/plugins/'):
            todo.append('usr/bin/contactsd')
        # Accounts UI provider plugins resolve the setup API from the
        # plugin library linked into the original accounts-ui process.
        if name.startswith('usr/lib/AccountsUI/'):
            todo.append('lib/libAccountPlugin.so.1')
        if name.startswith('usr/lib/fenixplugin/'):
            todo.append('usr/bin/fenix')
        if name.startswith('usr/lib/qmf/'):
            todo.append('usr/bin/messageserver')
        if name.startswith('usr/lib/share-ui/'):
            todo.extend(('usr/bin/share-ui', 'lib/libshare-widgets.so.0'))
        if name.startswith('usr/lib/transfer-ui/'):
            todo.append('usr/bin/transfer-ui')
        # ICD2 provides symbols to its dlopen() network and policy plugins.
        if name.startswith('usr/lib/icd2/'):
            todo.append('usr/sbin/icd2')
        if name.startswith('usr/lib/ngf/'):
            todo.append('usr/bin/ngfd')
        if name.startswith('usr/lib/meegofeedbackd/'):
            todo.append('usr/bin/meegofeedbackd')
        if name.startswith('usr/lib/sensord/'):
            todo.append('usr/sbin/sensord')
        if name.startswith('usr/lib/mce/modules/'):
            todo.append('sbin/mce')
        if name.startswith('lib/dsme/'):
            todo.extend(('sbin/dsme-server', 'lib/dsme/dbusproxy.so'))
        if name == 'usr/lib/devicelock/liblockui.so':
            # Only devicelockd has this additional object in its loader scope.
            adapter = 'usr/lib/libfajita-lock-orientation.so'
            slot = '_ZN10LockWindow19setOrientationAngleEN1M16OrientationAngleE'
            base = '_ZN7MWindow19setOrientationAngleEN1M16OrientationAngleE'
            require(adapter in defs and defs[adapter][0] == arch == 1 and
                    slot in defs[name][2] and slot in defs[adapter][3] and base in defs[adapter][2] and
                    b'/usr/lib/libfajita-lock-orientation.so' in tree.resolve('init'),
                    'missing device lock orientation binding')
            todo.append(adapter)
        if name in ('usr/lib/csd/plugins/libcsd-csnet.so', 'usr/lib/csd/plugins/libcsd-sim1.so'):
            todo.append('usr/sbin/csd')
            if name.endswith('/libcsd-csnet.so') and 'usr/lib/libfajita-ssc.so' in defs:
                ssc = defs['usr/lib/libfajita-ssc.so']
                uim = defs['usr/lib/libfajita-uim.so']
                net = {'isi_csnet_init', 'isi_csnet_cleanup'}
                require(ssc[0] == uim[0] == arch == 1 and 'isi_poll' in defs['usr/sbin/sscd'][2] and
                        'isi_poll' in ssc[3] and
                        net | {'isi_csnet_notify_ISI_CSNET_SIG_CLIENT_READY'} <= set(defs[name][2]) and
                        {'radio_reset', 'network_start'} <= set(defs[name][3]) and
                        net | {'socket@GLIBC_2.4', 'bind@GLIBC_2.4'} <= set(uim[3]), 'wrong SSC or CSNet bindings')
            if name.endswith('/libcsd-sim1.so') and 'usr/lib/libfajita-uim.so' in defs:
                uim = defs['usr/lib/libfajita-uim.so']
                hooks = {'pn_route_subscribe', 'pn_route_unsubscribe', 'isi_sim_init', 'isi_sim_get_callbacks',
                         'isi_sim_start', 'isi_sim_stop', 'isi_sim_cleanup', 'sim_get_status'}
                require(uim[0] == arch == 1 and hooks <= set(defs[name][2]) and hooks <= set(uim[3]) and
                        'cmt_route_status' in defs[name][3] and 'dlopen@GLIBC_2.4' in uim[3] and
                        'dlopen@GLIBC_2.4' in defs['usr/sbin/csd'][2], 'wrong UIM driver bindings')
        # The policy daemon exports the OHM API to its modules.
        if name.startswith('usr/lib/ohm/') or name == 'usr/lib/prolog/extensions/fact.so':
            todo.append('usr/sbin/ohmd')
        # tracker-extract supplies configuration accessors, archive parsing
        # and album art to its original image, music and document plugins.
        if name.startswith('usr/lib/tracker-0.10/extract-modules/'):
            todo.append('usr/lib/tracker/tracker-extract')
        # These two PR1.3 plugins import the Tumbler API from their host's
        # DT_NEEDED closure. Include that actual host in the symbol check.
        if name in ('usr/lib/tumbler-1/plugins/cache/tumbler-cache-plugin.so',
                    'usr/lib/tumbler-1/plugins/tumbler-quill-thumbnailer.so'):
            host = 'usr/lib/tumbler-1/tumblerd'
            require(host in defs and defs[host][0] == arch, 'missing thumbnail host')
            todo.append(host)
        replaced = set()
        appdriver = None
        if name in ('usr/bin/mcompositor', 'usr/bin/MProgressIndicator',
                    'usr/lib/mcompositor/libnokiaswipeextension.so'):
            # Each process's private loader path replaces the PR1.3 PowerVR
            # pair. They cannot satisfy any imports of this process.
            import compositor
            driver = compositor.ADAPTER
            require(driver in defs and defs[driver][0] == 1, 'missing ARM32 GLES adapter')
            for soname in ('lib/libEGL.so', 'lib/libGLESv2.so'):
                while stat.S_ISLNK(tree.rows[soname].mode):
                    soname = tree.target(soname)
                replaced.add(soname)
            todo.append(driver)
            if name == 'usr/bin/MProgressIndicator':
                todo.append('usr/lib/libfajita-mpi.so')
        elif name != 'usr/lib/fajita-app-gl/libGLESv2.so' and 'usr/lib/fajita-app-gl/libGLESv2.so' in defs:
            # Other ARM32 clients resolve the PR1.3 PowerVR pair through
            # the application adapter in /usr/lib/fajita-app-gl.
            import compositor
            appdriver = compositor.APP_ADAPTER
            require(defs[appdriver][0] == 1, 'missing application GLES adapter')
            for soname in ('lib/libEGL.so', 'lib/libGLESv2.so'):
                while stat.S_ISLNK(tree.rows[soname].mode):
                    soname = tree.target(soname)
                replaced.add(soname)
        while todo:
            member = todo.pop()
            if member in done:
                continue
            if member in replaced:
                if appdriver and appdriver not in done:
                    done.add(appdriver)
                    todo.extend(defs[appdriver][1])
                continue
            done.add(member)
            todo.extend(defs[member][1])
        imports = set().union(*(defs[n][2] for n in done))
        exports = set().union(*(defs[n][3] for n in done))
        missing = sorted(imports-exports)
        require(not missing, f'{name} missing {len(missing)} strong symbols {missing[:8]}')
        cache[name] = dict(bits=32*arch, objects=len(done), checked_strong_imports=len(imports))
    return cache
