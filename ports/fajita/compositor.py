"""Original PR1.3 compositor and private Adreno ES2 support for the desktop."""
from pathlib import Path
import re
import stat
from image import require, sha
from adapters.graphics import gles_api
from adapters.graphics.bridge import ADAPTER, APP_ADAPTER, WORKER
from adapters.graphics.mesa import DRIVERS, HEADERS, read_freedreno

FORMATS = 'usr/lib/mcompositor/imageformats'
PLUGINS = 'usr/lib/qt4/plugins/imageformats'
JPEG = PLUGINS+'/libqjpeg.so'
JPEG_HASH = 'ff4e2a9d9ffc60df2b434c7bff47c34395c632495005031458e9f25050ba08ec'
PROGRAM = 'usr/bin/mcompositor'
LIBRARY = 'lib/libmcompositor.so.1'
SWIPE = 'usr/lib/mcompositor/libnokiaswipeextension.so'
EGL = 'usr/lib/fajita-gl/libEGL.so'
HUB = 'bin/app-gles-hub'
APP_EGL = 'usr/lib/fajita-app-gl/libEGL.so'
ORIGINALS = {
    PROGRAM: '66aa76a42b5f4e176054ec2c3edecbc8663d4a535e0fbc3b8ca96d220a35eb7c',
    LIBRARY: 'e9fcdb50530076abce62aaae65f5116a71badc283c89111a0d5e38f13b4a8c1b',
    SWIPE: 'f5575a1bd935d75cf357803ad276187c4d3b05424245b3b35e38fbb7e44c903c',
}

# Freedreno only, Mesa 25.2.7. Checked separately from the original inputs.
ARCHIVED_DRIVERS = {
    'xl/lib/libEGL.so.1': (230512, '180f72c071f46f919dc594572ceb9189ed80e3772c0bef237b7113e1dbce6f6f'),
    'xl/lib/libGLESv2.so.2': (71856, 'de164afa737b37907b9be7916a26118623747f28b224147e2f166c04742bfef0'),
    'xl/lib/libgbm.so.1': (16408, '0892c69dd096eaccd790ada24b6712ab868dcdb8fbb51eba74b2f841e609035d'),
    'xl/lib/libgallium-25.2.7.so': (12858760, 'c60d59366f4eda8643e7881e28cd63ba5cd25f1f2dd13d650a7db59c9de519e4'),
    'xl/lib/dri_gbm.so': (48840, '44436bdceef6ab4547850bba6c1494622041ca771644ff7a4749041c2a001cb3'),
}


def select(retail):
    # The original main() replaces the global Qt plugin search paths.
    # Preserve the stock path to the JPEG decoder needed by MSplashScreen.
    link = retail.lookup('/'+FORMATS)
    require(link and stat.S_ISLNK(link[1]) and
            'Fast link dest: "../qt4/plugins/imageformats"' in retail.read(f'stat <{link[0]}>'),
            'unexpected mcompositor image plugin link')
    for name in (PROGRAM, SWIPE):
        retail.include('/'+name, executable=True)


def install(tree, prefix, scratch, *, overlay=False):
    if not overlay:
        tree.link(FORMATS, '/'+PLUGINS)
    assets = read_freedreno(prefix)
    for name in DRIVERS:
        file = Path(name).name
        tree.file(name, assets['lib/'+('gbm/' if file == 'dri_gbm.so' else '')+file], 0o755)
    include = scratch/'gles'
    for name in HEADERS:
        data = assets['include/'+name]
        path = include/name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)
    (include/'X11').symlink_to((scratch/'musl/usr/include/X11').resolve(), target_is_directory=True)
    gles_api.generate(include)


def verify_observer(bridge, meta):
    # Check the ELF as well as the manifest. The bridge can query XComposite
    # and send EWMH client requests, but must never manage the windows.
    forbidden = (b'GPU layers=', b'XCompositeRedirect', b'XCompositeUnredirect',
                 b'XCompositeNameWindowPixmap', b'XCompositeGetOverlayWindow',
                 b'XRaiseWindow', b'XLowerWindow', b'XRestackWindows',
                 b'XSetInputFocus', b'XMoveWindow', b'XMoveResizeWindow', b'XResizeWindow',
                 b'_NET_ACTIVE_WINDOW', b'XConfigureWindow', b'XReparentWindow', b'XIconifyWindow',
                 b'_NET_SUPPORTING_WM_CHECK', b'_NET_CLIENT_LIST_STACKING')
    require('gpu_layers' not in meta and b'WM observer=1' in bridge and
            not any(marker in bridge for marker in forbidden), 'unexpected bridge window management')


def verify_raster(driver):
    required = (b'_ZN13QGraphicsView9showEventEP10QShowEvent',
                b'_ZN13QGraphicsView21setViewportUpdateModeENS_18ViewportUpdateModeE', b'MWindow',
                b'_ZN13QGraphicsView10paintEventEP11QPaintEvent', b'_fajitaDeferredDamage',
                b'_ZN8QPainter18setCompositionModeENS_15CompositionModeE',
                b'_ZN8QPainter9drawImageERK6QRectFRK6QImageS2_6QFlagsIN2Qt19ImageConversionFlagEE')
    forbidden = (b'MPlainWindow', b'libmeego-keyboard.so',
                 b'userguide', b'MImageWidget', b'video-thumbnail', b'QImage4load',
                 b'/tmp/boost-check', b'guide_probe', b'QPropertyAnimation')
    require(all(x in driver for x in required) and not any(x in driver for x in forbidden),
            'missing GL viewport update policy or application-specific raster hook')


def verify_app_adapter(data, exports):
    require(data.startswith(b'\x7fELF\x01') and b'fajita-app-gles.sock' in data and
            b'EGL_KHR_image' not in data and b'GL_OES_EGL_image' not in data,
            'application GLES adapter declares unsupported EGLImage extensions')
    forbidden = {'eglCreateImageKHR', 'eglDestroyImageKHR', 'eglCreateImage', 'eglDestroyImage',
                 'glEGLImageTargetTexture2DOES', 'glEGLImageTargetRenderbufferStorageOES'}
    require(not (exports & forbidden), 'application GLES adapter exports undeclared EGLImage entry points')
    lifecycle = {'eglQueryString', 'eglGetProcAddress', 'eglCreateWindowSurface', 'eglCreatePbufferSurface',
                 'eglDestroySurface', 'eglMakeCurrent', 'eglCreateContext', 'eglDestroyContext',
                 'eglTerminate', 'eglGetCurrentContext', 'eglGetCurrentSurface', 'eglReleaseThread',
                 'eglSwapBuffers'}
    require(lifecycle <= exports, 'application GLES adapter misses EGL lifecycle entry points')


def verify(tree, meta):
    info = meta.get('hardware') or {}
    enabled = 'mcompositor' in info
    init = tree.resolve('init')
    require(all((s in init) == enabled for s in (b'/usr/bin/mcompositor', b'/bin/gles-worker',
                                                 b'/bin/app-gles-hub', b'FAJITA_RENDER_FD',
                                                 b'/usr/lib/fajita-gl', b'/usr/lib/fajita-app-gl',
                                                 b'WM gl_log lines=')),
            'incomplete compositor startup')
    import overlay_boot
    compact = overlay_boot.compact(meta)
    for name in (*ORIGINALS, FORMATS):
        require((name in tree.rows) == (enabled and not compact), 'unexpected compositor file '+name)
    for name in (ADAPTER, EGL, WORKER, HUB, APP_ADAPTER, APP_EGL):
        require((name in tree.rows) == enabled, 'unexpected compositor file '+name)
    raster = 'usr/lib/libfajita-raster.so'
    require((raster in tree.rows) == enabled and (raster.encode() in init) == enabled,
            'incomplete native pixel alignment')
    if not enabled:
        return
    verify_raster(tree.resolve(raster))
    require(info['mcompositor'] is True and meta.get('page_flip') and info.get('desktop')
            and not info['wifi'], 'invalid compositor profile')
    if not compact:
        require(stat.S_ISLNK(tree.rows[FORMATS].mode) and tree.rows[FORMATS].data == ('/'+PLUGINS).encode() and
                stat.S_ISDIR(tree.rows[PLUGINS].mode) and sha(tree.resolve(JPEG)) == JPEG_HASH,
                'missing mcompositor image plugins or wrong PR1.3 JPEG decoder')
        for name, digest in ORIGINALS.items():
            require(meta['sources'].get(name, {}).get('sha256') == digest and sha(tree.resolve(name)) == digest,
                    'wrong original compositor file '+name)
    require(tree.resolve(EGL) == tree.resolve(ADAPTER) and tree.resolve(ADAPTER).startswith(b'\x7fELF\x01')
            and b'EGL live_pixmap=1' in tree.resolve(ADAPTER)
            and b'glEGLImageTargetTexture2DOES' in tree.resolve(ADAPTER)
            and b'EGL_KHR_image_pixmap EGL_KHR_gl_texture_2D_image' in tree.resolve(ADAPTER)
            and b'EGL shadow_rows=' not in tree.resolve(ADAPTER)
            and b'XDamageSubtract' in tree.resolve(ADAPTER) and b'EGL window_damage=1' in tree.resolve(ADAPTER)
            and b'MTextureFromPixmap6update' not in tree.resolve(ADAPTER)
            and b'MStatusBarTexture12updatePixmap' not in tree.resolve(ADAPTER)
            and b'EGL shared_swap=1' in tree.resolve(ADAPTER) and b'shmget' in tree.resolve(WORKER)
            and b'gbm_bo_get_user_data' in tree.resolve(WORKER)
            and b'gbm_bo_set_user_data' in tree.resolve(WORKER)
            and b'GLES texture_image=1' in tree.resolve(WORKER)
            and b'EGL transfer=' in tree.resolve(ADAPTER)
            and tree.resolve(WORKER).startswith(b'\x7fELF\x02') and b'GLES renderer=FD630' in tree.resolve(WORKER)
            and tree.resolve(APP_ADAPTER) == tree.resolve(APP_EGL)
            and tree.resolve(HUB).startswith(b'\x7fELF\x02')
            and b'fajita-app-gles.sock' in tree.resolve(HUB),
            'wrong graphics ABI')
    if meta.get('probe') != 'appgl':
        for path in (WORKER, ADAPTER, APP_ADAPTER):
            require(b'fajita-fault-' not in tree.resolve(path),
                    'fault injection present outside appgl probe: '+path)
    else:
        require(b'fajita-fault-' not in tree.resolve(ADAPTER),
                'fault injection present in compositor adapter')


def check_log(text, replay):
    entries = [line for line in text.splitlines() if line.startswith(
        ('EGL ', 'GLES ', 'WM loader-error=', 'WM gl_log'))]
    fields = entries and re.fullmatch(r'WM gl_log lines=(\d+) skipped=(\d+) complete=1', entries[-1])
    require(fields, 'missing or incomplete compositor diagnostics')
    count, skipped = map(int, fields.groups())
    require(0 < count == len(entries)-1 <= 96 and
            not any(line.startswith('WM gl_log') for line in entries[:-1]) and
            (not skipped or (not replay and count == 96)),
            'inconsistent compositor diagnostic count')
    for line in entries:
        if line.startswith('EGL retired'):
            retired = re.fullmatch(r'EGL retired=(?:unmapped|absent) window=([1-9]\d{0,9})', line)
            require(retired and int(retired[1]) <= 0xffffffff, 'invalid closed X11 window')


def check_runtime(text, replay, *, recovery=False):
    import retail_ui
    lines = text.splitlines()
    retail_ui.xserver.check_runtime(text)
    require(lines.count('WM observer=1 composite=0.4') == 1, 'missing desktop observer')
    retail_ui.client_owners(text, {
        'Compositor': (PROGRAM, 'libmcompositor.so.1'), 'Swipe': (PROGRAM, Path(SWIPE).name),
        'Graphics': (PROGRAM, Path(ADAPTER).name), 'Freedreno': (WORKER, 'libgallium-25.2.7.so'),
        'AppGLHub': (HUB, 'ld-musl-aarch64.so.1'),
    })
    started = re.findall(r'^WM start=(\d+) renderer=(\d+) hub=(\d+)$', text, re.M)
    require(len(started) == text.count('WM start=') == 1 + recovery and
            all(f'OWNER {name} pid={pid} uid=1000 gid=1000' in lines
                for name, pid in zip(('Compositor', 'Freedreno', 'AppGLHub'), started[0], strict=True)) and
            int(started[0][2]) > 1 and len(set(started[0])) == 3,
            'unmatched compositor processes')
    result = {}
    if recovery:
        # The first renderer must already have presented the live desktop
        # before the fault. The replacement alone must pass the full replay.
        epochs = re.split(r'^REJOIN retired=\d+ idle=1$', text, flags=re.M)
        require(replay and len(epochs) == 2 and all(part.count('WM start=') == 1 for part in epochs),
                'missing renderer retirement')
        initial, text = epochs
        result['before_restart'] = check_epoch(initial, True, initial=True)
    return result | check_epoch(text, replay)


def check_epoch(text, replay, *, initial=False):
    lines = text.splitlines()
    check_log(text, replay)
    surfaces = [line for line in lines if line.startswith('EGL surface=')]
    require(lines.count('GLES renderer=FD630 size=854x480 pixel=ok') == 1 and
            lines.count('GLES linear=1 bgra=1') == lines.count('GLES texture_image=1') == 1 and
            'EGL shadow_rows=' not in text and
            'EGL swipe_core=' not in text and 'EGL concurrent_scanout=' not in text and
            lines.count('EGL live_pixmap=1') == 1 and
            set(surfaces) == {'EGL surface=854x480 depth=32'} and
            re.search(r'^EGL projection=854x480 location=\d+$', text, re.M) and
            not re.search(r'^(?:EGL (?:invalid|disconnected)|GLES (?:error|failed|fault|rejected)|'
                          r'APPGLES (?:reject|listen|render fd missing)|'
                          r'WM (?:loader-error|setup)|EXIT (?:mcompositor|gles-worker|app-gles-hub)=|COMPOSITE )',
                          text, re.M),
            'incomplete original compositor or GLES failure')
    transfers = [line for line in lines if line.startswith('EGL transfer=')]
    require(transfers and len(transfers) == len(set(transfers)) and
            set(transfers) <= {'EGL transfer=24', 'EGL transfer=32'} and (not replay or len(transfers) == 2),
            'missing or inconsistent full-size window transfers')
    if replay:
        require(lines.count('EGL window_damage=1') == lines.count('EGL shared_swap=1') == 1 and
                lines.count('EGL backed_window=1') == 1 and
                lines.count('EGL bar_width=854') == 1,
                'missing live presentation or incomplete portrait textures')
    last = (0, 0, 0, 0)
    for line in lines:
        if not line.startswith('GLES swaps='):
            continue
        row = re.fullmatch(r'GLES swaps=(\d+) draws=(\d+) uploads=(\d+) programs=(\d+) errors=0', line)
        require(row, 'invalid GPU statistics or GL errors')
        values = tuple(map(int, row.groups()))
        require(values[0] > last[0] and all(x >= y for x, y in zip(values, last, strict=True)),
                'inconsistent compositor counters')
        last = values
    require(all(last) and last[0] >= (3 if initial else 100 if replay else 10), 'no original GLES composition')
    return dict(renderer='FD630', pixmap_depths=sorted(int(line.split('=')[1]) for line in transfers),
                swaps_at_least=last[0], draws_at_least=last[1],
                uploads_at_least=last[2], programs=last[3])
