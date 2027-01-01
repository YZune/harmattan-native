"""OnePlus 6T desktop launcher and build invariants. No device I/O."""
import functools
import math
import re
import struct
import zlib

from image import mydocs_tag, require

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


def install(tree, chinese):
    tree.file(ENTRY, launcher(chinese))
    tree.file(ICON, icon())


def install_overlay(tree, chinese, *, program=None):
    from pr13_layer import BOARD_DIR
    tree.file(BOARD_DIR+'/'+PROGRAM, tree.resolve(PROGRAM) if program is None else program, 0o755)
    tree.file(BOARD_DIR+'/'+ENTRY, launcher(chinese))
    tree.file(BOARD_DIR+'/'+ICON, icon())


def storage_policy(survey):
    data = survey.get('userdata_check')
    require(data and survey['partitions'].get('userdata') == dict(type='f2fs', bytes=118112366592)
            and not data['encrypted'] and not data['superblock'] and data['checkpoint']
            and not data['checkpoint'] & ~0x5c5 and data['free_mib'] > 24
            and re.fullmatch('[0-9a-f]{64}', data['pin']), 'unexpected F2FS state for MyDocs')
    return dict(pin=data['pin'], create=not data['exists'])


def mydocs_evidence(build, capture, device, *, release=None, lock=None, station=False):
    import check_rom
    import hardware
    import linux739
    import rescue
    meta, survey, ab = check_rom.evidence(build, capture)
    require(meta['usb_id'] == device and ab == rescue.RESIDENT and
            meta['hardware'].get('userdata_check') is True, 'wrong MyDocs survey')
    if release is not None:
        require(linux739.release_of(meta) == release, 'wrong MyDocs survey kernel')
        if release == linux739.RELEASE:
            import bluetooth739
            import wcn739
            require(lock is not None and linux739.storage_board(meta) == station, 'wrong MyDocs board')
            pins = wcn739.KERNEL if station else lock['linux739']
            require(meta.get('kernel_sha256') == pins['vmlinuz']
                    and meta.get('dtb_sha256') == (bluetooth739.PANEL if station else pins['panel_dtb']),
                    'wrong MyDocs survey kernel or board inputs')
    hardware.require_active(survey)
    return storage_policy(survey)


def verify(tree, meta):
    info = meta.get('hardware') or {}
    active = info.get('resident', False)
    overlay = 'pr13_overlay' in meta
    require(type(active) is bool and (PROGRAM in tree.rows) == active and
            all((path in tree.rows) == (active and not overlay) for path in (ENTRY, ICON)),
            'unexpected power application')
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    persistent = 'mydocs' in meta
    require(bool(mydocs_tag(init)) == (b'/run/mydocs-persistent' in init) ==
            (b'disable_roll_forward' in init) == persistent, 'unexpected MyDocs mount')
    if persistent:
        data = meta['mydocs']
        require(active and meta['mode'] == 'standalone' and meta.get('companion_id')
                and isinstance(data, dict) and set(data) == {'pin', 'create'}
                and re.fullmatch('[0-9a-f]{64}', data['pin']) and data['pin'].encode() in init
                and type(data['create']) is bool and f"MYDOCS create={int(data['create'])}\n".encode() in init
                and mydocs_tag(init) == meta['run_id'].encode() and b'/run/mydocs-persistent' in bridge,
                'invalid MyDocs binding')
    require((b'/tmp/fajita-show-power' in init) == (b'/run/power-active' in bridge) == active
            and (not active or b'/tmp/fajita-show-power' in tree.resolve(PROGRAM)),
            'unexpected power channel')
    if not active:
        return
    installed = meta['mode'] == 'standalone'
    prefix = 'pr13-board/' if overlay else ''
    require(info['rom']['source'] == ('partition' if installed else 'usb')
            and tree.resolve(prefix+ENTRY) == launcher(meta['chinese']) and tree.resolve(prefix+ICON) == icon()
            and tree.rows[PROGRAM].mode == 0o100755 and b'libQtGui.so.4' in tree.resolve(PROGRAM)
            and (b'/run/resident' in init) == (b'/run/ui-alive' in init) == installed
            and b'/run/resident' in bridge and b'/run/ui-alive' in bridge
            and (b'POWER_MENU preview=' in init) != installed
            and (b'PowerMenu' in init) == meta.get('power_check', False)
            and b'/usr/bin/fajita-power' in init and b'--show' in tree.resolve(PROGRAM),
            'wrong installed desktop or rehearsal')
