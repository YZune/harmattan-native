# SPDX-License-Identifier: GPL-2.0-only
"""A bounded original ARM Xorg/QtGui session for the AA551 RAM image."""
import os
from pathlib import Path
import re
import subprocess

import pr13
import build_dummy
import cross
from tools.host import host_work
from core.pr13 import retail
import sdk_headers
import xserver
from tools.host.checks import require, sha

PORT = Path(__file__).resolve().parent
SOURCE = PORT/'qt-gui.cpp'
CONFIG = pr13.BASE/'xorg.conf'
INPUTS = (PORT/'gui.py', PORT/'gui.rs', SOURCE, CONFIG, pr13.BASE/'build_dummy.py',
          pr13.BASE/'dummy_randr.h', pr13.BASE/'sdk_headers.py', pr13.BASE/'inputs.json',
          pr13.BASE/'cross.py', pr13.BASE/'xserver.py')
PROFILE = 'PR1.3-Xorg-1.9.5-QtGui-4.7.4'
PROBE = 'bin/qt-gui'
LIBRARIES = ('lib/libQtGui.so.4', 'lib/libQtCore.so.4', 'lib/libX11.so.6',
             'lib/libstdc++.so.6', 'lib/libgcc_s.so.1', 'lib/libc.so.6')
MTEV = xserver.BASE+'input/mtev.so'
MOVIE = 'usr/share/ovi/connector/map/images/layout/calibrationAnimation.gif'
GIF = 'usr/lib/qt4/plugins/imageformats/libqgif.so'
ANIMATION = {
    MOVIE: ('/'+MOVIE, 25048, '3253f5d05843dc5041c57a2019a54496c3d7843c8a2bcf6f945cc854391e93b8'),
    GIF: ('/'+GIF, 26744, 'ad8eec3b75fc6ed40965172f6f2bbecc00b7b67b8aa9b71f6f50738b657f4e1e'),
}
FONTS = b'<fontconfig><cachedir>/tmp</cachedir></fontconfig>\n'
# Resolved regular files on the same locked ext4 as the original loader.
# Xorg needs the default XKB rule set even without any physical keyboard.
ORIGINALS = {
    'lib/libEGL.so': ('/usr/lib/libEGL_r125.so', 11516,
        'a3d4d1010403918b047c5c020a43a60a5dc90be60d2c16ea02cc4f3a2375f511'),
    'lib/libICE.so.6': ('/usr/lib/libICE.so.6.3.0', 91736,
        'eac92a4970d288da89d539251296b16ebb3f6c78c168b108cd782db8959755ba'),
    'lib/libIMGegl.so': ('/usr/lib/libIMGegl_r125.so', 76548,
        'd2d9d20082026c768ec834d99dc2ab96c58eb16a3bae530a31f0750ff9f19388'),
    'lib/libQtGui.so.4': ('/usr/lib/libQtGui.so.4.7.4', 10254120,
        'b5d9900f445eccb8d008b49fd0fa7b057f6ea7a8069ebdec5fe515e7bc27d49b'),
    'lib/libSM.so.6': ('/usr/lib/libSM.so.6.0.0', 32152,
        'befda7b4717a51de77ca2bf057ed9336db57af31893ff071989920dab00db708'),
    'lib/libX11.so.6': ('/usr/lib/libX11.so.6.3.0', 1221280,
        '4b43c17356976b75b6d05204d03bc4693aa6ffd364dfd499264ebf4760b3b4e0'),
    'lib/libXau.so.6': ('/usr/lib/libXau.so.6.0.0', 9416,
        'd28a01dcbc76122b8cd1a0e7a9a78f7326b2ba44e22c60e50bf0f9c686ebf748'),
    'lib/libXext.so.6': ('/usr/lib/libXext.so.6.4.0', 66964,
        'e586ca6b48a13f4ff95140d6d36f16834792267b76432ce51c2e80cd25e4421d'),
    'lib/libXfixes.so.3': ('/usr/lib/libXfixes.so.3.1.0', 18256,
        'c942a5f63bbe018e33be76d14daf499d745bdabb3a27e749b614f940bab69ebc'),
    'lib/libXfont.so.1': ('/usr/lib/libXfont.so.1.4.1', 232504,
        'b6d5dc678e84bc7dfde3d7a41cd0e481807b99d987a629701311eb507119faa1'),
    'lib/libXi.so.6': ('/usr/lib/libXi.so.6.1.0', 54688,
        '667e3f9507c6fd341e400a7bbb20f62e079079d6067dba2a1e497b1d829451a2'),
    'lib/libXrender.so.1': ('/usr/lib/libXrender.so.1.3.0', 38444,
        '01d979a56a63b81784fe12b5de6e78fd8fd7d731efbd1d801bcda0434ac62e22'),
    'lib/libbz2.so.1.0': ('/usr/lib/libbz2.so.1.0.5', 80256,
        'bca0155e6811e60db33754f344f54c9978f38d138b627b9cdd98696aec0aaaba'),
    'lib/libexpat.so.1': ('/usr/lib/libexpat.so.1.5.2', 148092,
        'fa3a6296a7c8498166640340f2b9e4e14a9aaf66e372f12a50af5d04340720f6'),
    'lib/libfontconfig.so.1': ('/usr/lib/libfontconfig.so.1.4.4', 206984,
        '8c6dc3320dd806cbef11eb31b1cf957073cef5ecdf83e6a58bbfa5bd0d1a2fad'),
    'lib/libfontenc.so.1': ('/usr/lib/libfontenc.so.1.0.0', 25756,
        'ec3d12f805e59436f2ad1c5969e7aeb1395b7549bef8c27a433685693a6572e1'),
    'lib/libfreetype.so.6': ('/usr/lib/libfreetype.so.6.6.1', 529100,
        'd74193b99acd00a0090b22cc5d30687ee20726152c6f5935c86466223f49d49b'),
    'lib/libjpeg.so.62': ('/usr/lib/libjpeg.so.62.0.0', 184292,
        '493aff3dd680f7307e50a86cb557ce70a9907022b4850eea63dd99cf7e63320d'),
    'lib/libpciaccess.so.0': ('/usr/lib/libpciaccess.so.0.10.8', 26464,
        '8cd6f876cea016820f6ddefdeb5127f518958db712195e19d14eea815a979305'),
    'lib/libpixman-1.so.0': ('/usr/lib/libpixman-1.so.0.18.2', 490268,
        '5ce78544847a649e2dcccfab3cc99485ad40229ad5fac1d72655723c64534468'),
    'lib/libpng12.so.0': ('/usr/lib/libpng12.so.0.42.0', 167876,
        '6e1fb07fd895143cfb8fe1cd7ae5a912ca759001ab5426e3598b166d1c185b01'),
    'lib/libsrv_um.so': ('/usr/lib/libsrv_um_r125.so', 112172,
        '68e9f48ba029d892e7f2872951f9f64c4b6b7be11abf08e6beceb0b4923c7423'),
    'lib/libudev.so.0': ('/lib/libudev.so.0.5.0', 44684,
        'f0ffe193d4d73824ddedab3d4d505d193e29aa5b261fb6d2597e0e385aacd504'),
    'lib/libxcb.so.1': ('/usr/lib/libxcb.so.1.1.0', 104760,
        'f800a22a4c183e2914cbdc43a9c6b05e955e1b3de2385d5849dea4b599a64ecf'),
    'lib/libxkbfile.so.1': ('/usr/lib/libxkbfile.so.1.0.2', 152280,
        '3b31378360775d1f567b18700336f8dd6a56af32587655b3793658075ed15063'),
}
# Files with identical source and destination paths.
for _path, _size, _digest in (
    ('usr/bin/Xorg', 1821552, '449c393f8518c619cc4cf2285a370746048dddf514ae91a186cee913758b0094'),
    ('usr/bin/xkbcomp', 187232, '0eac7bc7109b234a377520f2511475d368ed1d9811befcf62358924c4662c111'),
    ('usr/lib/qt4/plugins/imageformats/libqjpeg.so', 26896, 'ff4e2a9d9ffc60df2b434c7bff47c34395c632495005031458e9f25050ba08ec'),
    ('usr/lib/xorg/modules/extensions/libextmod.so', 51988, '05198a34420ede62217e61fcd73da9dffbb48c1f00fbbc28ba31a7e843dc0337'),
    ('usr/lib/xorg/modules/extensions/librecord.so', 29408, 'fbd4d25453fe13b3434ea4eb424972877d802b09df9e1a5c79b04047390a58ba'),
    ('usr/lib/xorg/modules/input/mtev.so', 12816, '6df3f01b5bd0c132d180f0428a0cd06d26bd9cd6a66a4a50ec93bd187f1723e5'),
    ('usr/lib/xorg/modules/libfb.so', 154440, 'ee2c453ed195bc390e013322dd8bb9fe0bcc28a40ee1801b881eb416d92626dd'),
    ('usr/share/X11/xkb/compat/accessx', 1184, 'b2f58dde4dd6d66f509417b4cca64810d8269df9dfbaf61ad0edb5dba66fb8cf'),
    ('usr/share/X11/xkb/compat/basic', 1194, 'e7b0acb2a1feb8486bd1fe8a3769fd13e3db242b3402b73703ea68ac8731d307'),
    ('usr/share/X11/xkb/compat/complete', 279, 'eba274d8218374c9ffaba7940aad189651167b2456caacccf8c97b6b655225c6'),
    ('usr/share/X11/xkb/compat/iso9995', 1877, '44de407748cbba99440f5f430ec937a91c38fd2b314107345d513cbc2052c713'),
    ('usr/share/X11/xkb/compat/ledcaps', 503, '393fde9bd47ecad0595a56fdb8339f57613783a142db77ca7159b0d9ccf31543'),
    ('usr/share/X11/xkb/compat/lednum', 501, '0687fecc3afa78da3089fb6c4538effad64f0ac29cc8828c1bed60b2a7e59a41'),
    ('usr/share/X11/xkb/compat/ledscroll', 520, '0aa3fe2c1158d60ad8f2fdad5c3f369c3112b8184b4fec7e84117af62e3aa57d'),
    ('usr/share/X11/xkb/compat/level5', 1073, '532cbe7c6cc95a5a3acc6d794b9620ba57e4fb2f2563b5788b00cdaf4d2d8be6'),
    ('usr/share/X11/xkb/compat/misc', 2571, '8f4c5726e3e00758fccc4781eab5f5a456991f070c116fd73824f31334e819bf'),
    ('usr/share/X11/xkb/compat/mousekeys', 4742, '07f49010b6e44d5fd7647e5b499243ea797778aaef29f671a2442c200f90debd'),
    ('usr/share/X11/xkb/compat/xfree86', 1626, '572cf9057a1731bfe55e7fffdef78380998e3c5915677d8916132bf7696d6e7d'),
    ('usr/share/X11/xkb/geometry/pc', 40588, '45ee132222a69d637e2235c1c39af7bab009ec499cbc332a478f4c483b4e9228'),
    ('usr/share/X11/xkb/keycodes/aliases', 2176, '85f774170fc1526e8a909a1e2952423dae3891b721abc293a27dc450818dcc6d'),
    ('usr/share/X11/xkb/keycodes/evdev', 8545, 'cc3c9265f7e27424e11ea1c16482e6a333b8b1b8d7964b74759e57d1bd68a786'),
    ('usr/share/X11/xkb/rules/evdev', 32191, '2e1fae1747358ee6f1c81f4fc0c7e20a1c435c0894c09d6c3a187a98f4d475a4'),
    ('usr/share/X11/xkb/symbols/altwin', 2604, '461b8849e4c3112c2abbfb728e74eab424cf75f21c36296257337321a68055ab'),
    ('usr/share/X11/xkb/symbols/inet', 61436, 'ac3b355ec3b4bcf04b1c028ca6debcc0b729f48cb02e94dbccd8274a4084f877'),
    ('usr/share/X11/xkb/symbols/keypad', 21961, 'a83e75838eda1383cbb50c6cb763e5f68cb6f46b5317b41584df46a791c244d4'),
    ('usr/share/X11/xkb/symbols/level3', 4214, 'd2cfbdc1452786dd9512ca0c74edef97b69051e91a0194ab9567c14d65b80870'),
    ('usr/share/X11/xkb/symbols/pc', 3739, 'edf4f54389a7284e4b48bf1e4c52c1b28deaf4096024898691b40e64dae46d88'),
    ('usr/share/X11/xkb/symbols/srvr_ctrl', 2645, 'a77f44a9b91d07d662793d8e02e7db40cab04f2c909d284137133a504c9aa1f0'),
    ('usr/share/X11/xkb/symbols/us', 46202, '87bb146c4aeef12e079214d1ef20ff8d4d809edaae89a731861baf2f5ffe2df2'),
    ('usr/share/X11/xkb/types/basic', 623, '0dfb5ec72532e4e3cb1b28fdec396db3d6813f280a58eef185f688f4c7cc0eeb'),
    ('usr/share/X11/xkb/types/caps', 4620, 'e9718e820baa9748d5e1b48501d6e1f5656c31c9c540be5938576258714b6936'),
    ('usr/share/X11/xkb/types/complete', 357, '63b20e86c77b2fd6c430fdc0e0b9e92af7cf9d229fe808861e4bfa730c444843'),
    ('usr/share/X11/xkb/types/extra', 6260, '228f9ae3e469df524554f29f95f996548ce4e88e6a8d0da3785a984fb9242e21'),
    ('usr/share/X11/xkb/types/iso9995', 505, '7b908fa07d2cd24e43a7ca3592b42e681fc1ad5e7fe236b37f0d6a030d723b66'),
    ('usr/share/X11/xkb/types/level5', 2919, '8e137caddfd57c41eb5ff5e34334b39b8c1e869555b299dd9bd3ff41dcdfaf6f'),
    ('usr/share/X11/xkb/types/mousekeys', 289, 'ac958ebb3217e5c6a29fd12cb81059ee4d5cbcc7aea7cdb36adab8b081abb91d'),
    ('usr/share/X11/xkb/types/numpad', 2075, '7f0a000eeb549f58fb995060fcd6c50819fbfc19f3ee2ca3796e1abdd4242cdb'),
    ('usr/share/X11/xkb/types/pc', 2839, '432027919e4b2fee65e6e9c2255797ef3723ae0296386c76990c69d3deda1cdf'),
    ('usr/share/backgrounds/Blue lights.jpg', 327033, '6b37d344c0e9da96bf8a6b7d56b65a4ddcf1787cb9e4073d11b11eb086ad7908'),
):
    ORIGINALS[_path] = ('/'+_path, _size, _digest)


def selected(touch, movie=False):
    files = {k: v for k, v in ORIGINALS.items() if touch or k != MTEV}
    return files | ANIMATION if movie else files


def names(touch, movie=False):
    return selected(touch, movie).keys() | {PROBE, xserver.DRIVER}


def originals(rootfs, touch, movie=False):
    # Caller already checked the root volume. Hash every file again in add().
    pins = selected(touch, movie)
    data = retail.read_originals(rootfs, [(p, n) for p, n, _ in pins.values()])
    return dict(zip(pins, data, strict=True))


def configuration(touch):
    text = CONFIG.read_bytes()
    if touch:
        return text
    pointer = b' InputDevice "Atmel mXT Touchscreen" "CorePointer"\n'
    cut = b'Section "InputDevice"\n'
    require(text.count(pointer) == text.count(cut) == 1 and text.endswith(b'EndSection\n'),
            'unexpected Xorg layout')
    return text.split(cut)[0].replace(pointer, b'')


def add(tree, files, *, touch=False, movie=False, fonts=FONTS):
    require(files.keys() == names(touch, movie), 'wrong Xorg archive members')
    for key, (_, length, digest) in selected(touch, movie).items():
        data = files[key]
        require(len(data) == length and sha(data) == digest, 'wrong original '+key)
    require(sha(files[xserver.DRIVER]) == build_dummy.MODULE, 'wrong memory display driver')
    pr13.check_probe(files[PROBE], marker=b'QTGUI %s', libraries=LIBRARIES)
    require((MOVIE.encode() in files[PROBE]) == movie, 'wrong QtGui motion probe')
    for key, data in files.items():
        tree.file(key, data, 0o755 if key == PROBE or key.startswith('usr/bin/') else 0o644)
    tree.file(xserver.CONFIG, configuration(touch))
    tree.file('etc/fonts/fonts.conf', fonts)
    tree.directory('tmp/.X11-unix', 0o1777)
    tree.directory('var/log', 0o1777)
    # The original X server uses popen for xkbcomp. PID 1's binary accepts
    # that one exact request as uid 1000 and never interprets shell syntax.
    tree.link('bin/sh', '/init')


def build(work, llvm, env, rootfs, core, headers, inputs, *, touch=False, movie=False):
    sdk_headers.verify_headers(headers)
    files = originals(rootfs, touch, movie)
    saved = os.environ.get('HARMATTAN_ARMEL_CLANG')
    try:
        os.environ['HARMATTAN_ARMEL_CLANG'] = str(llvm/'clang')
        build_dummy.build(inputs/'xorg', inputs/'packages', headers, work/'display', shared=False)
    finally:
        if saved is None:
            del os.environ['HARMATTAN_ARMEL_CLANG']
        else:
            os.environ['HARMATTAN_ARMEL_CLANG'] = saved
    files[xserver.DRIVER] = (work/'display/dummy_drv.so').read_bytes()
    resource = Path(subprocess.check_output([llvm/'clang', '-print-resource-dir'], text=True).strip())
    inc = headers.resolve()/'usr/include'
    cxx, qt = inc/'c++/4.4.1', inc/'qt4'
    includes = [cxx, cxx/'arm-linux-gnueabi', resource/'include', inc, qt, qt/'QtCore', qt/'QtGui']
    arm = [llvm/'clang', '--target=arm-linux-gnueabihf', '-mcpu=cortex-a8', '-mfpu=neon',
           '-mfloat-abi=hard', '-fno-stack-protector', '-fno-pie']
    obj = work/'gui.o'
    host_work.checked([*arm, '--sysroot='+str(headers.resolve()), '-fno-exceptions', '-fno-rtti',
                       '-fno-use-cxa-atexit', '-nostdinc', '-std=gnu++98',
                       *[a for p in includes for a in ('-isystem', p)],
                       '-DQT_NO_DEBUG', '-DQT_NO_EXCEPTIONS', '-O2', '-Wall', '-Wextra', '-Werror',
                       *(['-DASTONC_TOUCH'] if touch else []),
                       *(['-DASTONC_MOVIE'] if movie else []),
                       '-c', SOURCE, '-o', obj], env=env)
    libs = []
    for key in LIBRARIES:
        data = (core | files)[key]
        if key == 'lib/libQtGui.so.4':
            # LLD's section-header workaround is confined to a linker input.
            # The guest always receives Nokia's original, hash-checked file.
            data = cross.qtgui_link_input(data)
        lib = work/('gui-'+Path(key).name)
        lib.write_bytes(data)
        libs.append(lib)
    path = work/'qt-gui'
    host_work.checked([*arm, '-fuse-ld=lld', '-nostdlib', '-Wl,--build-id=none,-z,max-page-size=4096',
                       '-Wl,--hash-style=sysv,--allow-shlib-undefined',
                       '-Wl,-no-pie,--dynamic-linker=/lib/ld-linux.so.3',
                       pr13.START, obj, *libs, '-o', path], env=env)
    files[PROBE] = path.read_bytes()
    for name, data in files.items():
        if data.startswith(b'\x7fELF'):
            text = subprocess.check_output([llvm/'llvm-readelf', '-d', '-'], input=data, env=env).decode()
            imports = {'lib/'+n for n in re.findall(r'\(NEEDED\).*Shared library: \[([^\]]+)\]', text)}
            require(imports <= (core.keys() | files.keys()), 'missing imports for '+name)
            if name == PROBE:
                require(imports == set(LIBRARIES), 'unexpected QtGui imports')
    return files
