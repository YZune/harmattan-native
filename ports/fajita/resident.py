"""OnePlus 6T desktop launcher and build invariants. No device I/O."""
import functools
import math
import struct
import zlib

from image import require

PROGRAM = 'usr/bin/fajita-power'
ENTRY = 'usr/share/applications/fajita-power.desktop'
ICON = 'usr/share/themes/blanco/meegotouch/icons/icon-l-fajita-power.png'


def launcher(chinese):
    name = '电源管理' if chinese else 'Power'
    return (f'[Desktop Entry]\nType=Application\nName={name}\nIcon=icon-l-fajita-power\n'
            f'Exec=/{PROGRAM} --show\nOnlyShowIn=X-MeeGo;\n').encode()


@functools.lru_cache(maxsize=1)
def icon():
    """Original 80 px squircle and standby glyph, supersampled at 4x."""
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag+data))

    def glyph(x, y):
        return (x*x + (y - min(0, max(-22, y)))**2 <= 9 or
                (17 <= math.hypot(x, y-1) <= 23 and (y >= 0 or abs(x) >= 9)))

    pixels = bytearray()
    for row in range(80):
        pixels.append(0)
        for col in range(80):
            r = g = b = count = 0
            for j in range(4):
                y = row - 40 + (j + .5)/4
                for i in range(4):
                    x = col - 40 + (i + .5)/4
                    edge = abs(x/38)**2.8 + abs(y/38)**2.8
                    if edge > 1:
                        continue
                    count += 1
                    if glyph(x, y):
                        r, g, b = r + 255, g + 255, b + 255
                        continue
                    shade = 37 if glyph(x, y-2) else 28 if edge > .93 else 0
                    r += min(255, int(234 - y*.95) - shade)
                    g += max(0, int(65 - y*1.22) - shade)
                    b += max(0, int(37 - y*.21) - shade)
            n = count or 1
            pixels.extend((r//n, g//n, b//n, count*255//16))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 80, 80, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(pixels, 9)) + chunk(b'IEND', b''))


def install_overlay(tree, chinese, *, program=None):
    from pr13_layer import BOARD_DIR
    tree.file(BOARD_DIR+'/'+PROGRAM, tree.resolve(PROGRAM) if program is None else program, 0o755)
    tree.file(BOARD_DIR+'/'+ENTRY, launcher(chinese))
    tree.file(BOARD_DIR+'/'+ICON, icon())


def verify(tree, meta):
    info = meta.get('hardware') or {}
    active = info.get('resident', False)
    overlay = 'pr13_overlay' in meta
    require(type(active) is bool and (PROGRAM in tree.rows) == active and
            not {ENTRY, ICON}.intersection(tree.rows) and (not active or overlay),
            'unexpected power application')
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    require('mydocs' not in meta and b'MYDOCS-A/' not in init and
            b'/run/mydocs-persistent' not in init and
            (not active or b'/run/mydocs-persistent' not in tree.resolve(PROGRAM)),
            'unexpected MyDocs mount')
    require((b'/tmp/fajita-show-power' in init) == (b'/run/power-active' in bridge) == active
            and (not active or b'/tmp/fajita-show-power' in tree.resolve(PROGRAM)),
            'unexpected power channel')
    if not active:
        return
    installed = meta['mode'] == 'standalone'
    prefix = 'pr13-board/'
    require(info['rom']['source'] == ('partition' if installed else 'usb')
            and tree.resolve(prefix+ENTRY) == launcher(meta['chinese']) and tree.resolve(prefix+ICON) == icon()
            and tree.rows[PROGRAM].mode == 0o100755 and b'libQtGui.so.4' in tree.resolve(PROGRAM)
            and (b'/run/resident' in init) == (b'/run/ui-alive' in init) == installed
            and b'/run/resident' in bridge and b'/run/ui-alive' in bridge
            and (b'POWER_MENU preview=' in init) != installed
            and (b'PowerMenu' in init) == meta.get('power_check', False)
            and b'/usr/bin/fajita-power' in init and b'--show' in tree.resolve(PROGRAM),
            'wrong installed desktop or rehearsal')
