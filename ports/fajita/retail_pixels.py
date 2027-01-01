"""Build independent reference crops from the pinned PR1.3 theme and manual."""
from itertools import groupby
import re
import struct
import zlib

from image import require, sha

CLOSE_ICON = 'usr/share/themes/blanco/meegotouch/icons/icon-m-framework-close-thumbnail.png'
PLAY = 'usr/share/themes/blanco/meegotouch/icons/icon-m-toolbar-mediacontrol-play-white.png'
PAUSE = 'usr/share/themes/blanco/meegotouch/icons/icon-m-toolbar-mediacontrol-pause-white.png'
ELAPSED = ('usr/share/themes/blanco/meegotouch/images/theme/color12/'
           'color12-meegotouch-slider-elapsed-inverted-background-horizontal.png')
TRACK_TOP = bytes.fromhex('a32e97')
TRACK_END = bytes.fromhex('ac0d9d')
TRACK_CENTRE = bytes.fromhex('c30ab2')
# SHA-256 of the two complete straight edges, excluding the rounded corners.
# verify_player rebuilds each pair from the locked Blanco texture.
TRACK_EDGES = {
    27: '7244d02bb577a183a1281e6a457a5854195268dd945b2760e3380ff9cc4bfd8c',
    50: 'd75e0562abdd2b2dbc5ad97c958c977018fa1f2e76153e95f0a3220e644d6fa7',
    73: '704f1c796335529dbdf25b35a253a5682223d4f37dcab5afca4a6c252f25c2d6',
    96: '0a492e409113ec4f18f3be51ce2560446dcec209455c2a333051f3e9838ce554',
    120: '3ed87d1c608d4629ef9c0eabf0d12a928966fc988c884321314d98e81764aaac',
    143: '7dbff32d57475c6b455a14250c5b8b6a0b20b7470332e5afa73752b5a07190db',
    189: 'a2fe7966ae174e97eb648ff4ad6b861edf90b9926b3200694087dd0fe6ea8cd0',
    212: '687f2df68bc925d2257eefad1620213f7d3abf5e07504badf2dd52c0c1d0273f',
    235: '8c628ca387c282681668226459517d8da169da2308e6fffcc580f48f4fd32153',
}
PLAYER = {
    PLAY: '818e32bd400fecd2806d741269dd6c8d57ef0d896b4afefce6b56ba7d1281137',
    PAUSE: '624ada9e5aa3e4a128b325e88a41b5d33320649f9d39dd215f69d5f05ca4ace4',
}
MUTED = '1d927272d2d68c60d1ddc5de8304bfd9b853526f558cf479368aa2d04059af94'
MENU = 'usr/share/themes/blanco/meegotouch/images/meegotouch-status-menu/meegotouch-'
DIMMER = MENU+'statusmenu-dimmer.png'
SHADOW = MENU+'statusmenu-shadow-horizontal.png'
ICONS = 'usr/share/themes/blanco/meegotouch/icons/'
BASEMENT = 'usr/share/themes/blanco/meegotouch/images/theme/basement/'
KEYBOARD = BASEMENT+'meegotouch-virtual-keyboard/meegotouch-keyboard-background.png'
KEY_SHADOW = BASEMENT+'meegotouch-virtual-keyboard/meegotouch-keyboard-border-top.png'
KEY_RIBBON = BASEMENT+'meegotouch-virtual-keyboard/meegotouch-keyboard-word-ribbon.png'
KEY_STYLE = 'usr/share/themes/base/meegotouch/libmeego-keyboard/style/libmeego-keyboard.css'
# Row 536 over the two different original client backgrounds, rebuilt
# from the packaged keyboard image during verification.
CONTACT_EDGE = 'c11b8a7433c36a35a70d98f78272b883f71e36d53f101e6eacbce5beb44e7627'
NOTES_EDGE = '8e22afb8e223fa9764e69aeb2c0ce2b66dbcc4adc0ea6916032fd83ca82bcfee'
EDIT_SHADOW = BASEMENT+'meegotouch-actionmenu/meegotouch-menu-shadow-top.png'
NAVIGATION = 'usr/share/themes/blanco/meegotouch/libmeegotouchviews/style/mnavigationbarstyle.css'
# SwipeSwitcherEditModeToolbar docks at the bottom, leaving 782 rows
# above the 72 px bar. Its shadow is black with uniform alpha across x.
EDIT_TOP = 854-72
EDIT_ALPHA = bytes((0, 0, 0, 1, 2, 5, 8, 15, 25, 38, 57, 83))
PINS = {
    'usr/share/themes/base/meegotouch/libmeegotouchviews/style/mbuttoniconstyle.css':
        '807d19bc460b615cfa0dfeeb03ce91abda95cc4f53b9017a80889efd23323b93',
    'usr/share/themes/base/meegotouch/meegotouchhome/style/meegotouchhome.css':
        '3bdc0949df92e23848f557d033a40c433e7cd9289e26115758f0986a17c60cc8',
    KEYBOARD: '1364859fb1e78bfc3bf924794de5c124a0b5cd3d4533bde8fc5fbc6edee7b13a',
    KEY_SHADOW: '597c2f5dab8da524731233958f23853aa2a3a76f34a828b31a9694fb8e1801ee',
    KEY_RIBBON: 'bdabaea0e96065737288ca339d4fac637c1fcd6db096c094d4912ec8041a595b',
    KEY_STYLE: '7a22a103d62a24bbd759400fd9e5cef3f1b94b8a438d2b14159d0fe61493056d',
    EDIT_SHADOW: 'e20f94bb7217c6e89acf300db1f37e589909efe7f528f0be9de2e37e0f72e3c4',
    NAVIGATION: '8827ab35963a27a853011bd19f063c2c949797ed9d2238be9d1681b960bcfe48',
    ICONS+'icon-s-voicemail.png': '9837557d55bb10b944f2d0f926ae5667d5b77d0e9e4ea1f8bc0adf0d048ec661',
    ICONS+'icon-l-content-voicemail.png': '0c4fbbb045d0723cb7dfea865f69f05c2dac92886cd9d2938097d06d0a2d4959',
    ICONS+'icon-s-facebook-card-chat.png': '0d43d031c46b5ceea4727885381bee6d80d82a438e74952b9887d913af24d7c5',
    ICONS+'icon-l-telephony.png': 'd68ba4245df6cdc231f8deb67f4b2947c71c83360fe15fc2ae12f1846cc4a586',
    ICONS+'icon-l-conversation.png': '87e8bdb739ef7ba56bbf9c2b83e49af7bb7116677a2bbb1e0743717140406837',
    ICONS+'icon-l-camera.png': '1b7af24a8d7b90069ec76682cd77b3c832412bd1f74cf44acb8453c673d263b4',
    ICONS+'icon-l-browser.png': '28d1b23d708a81e0ea99c0c7b7bfa67c25293e7ee72c9d820cdf967735ca17a2',
    DIMMER: 'e1a01c6e7c2196e901976fdcd3f7a8ac597e0142d6d24c61970af7934cfeeb43',
    SHADOW: '89ef686a63c750923c3f9875f107eedf0d09b860a521f0f6a02f6e523a06d176',
    MENU+'ringer-active.png': 'aa73ea96c1e50572a299df8cf50fece2c7eb4c14a4d287f88379c347fe434f01',
    MENU+'ringer-inactive.png': '84a8c91313edbf54a58d72971c04323a990664309c2af8129e5b3ee897213145',
    MENU+'volume-background.png': '61ca772d322884467d4386350752deceab11ab4fbb59ddccb3e37a9b2d4d81c2',
    MENU+'mediavolume.png': 'd805c868bebcfab1a7c03633e1c81caa041d577fb103f36a5d58f06e97ad6298',
    PLAY: '1bb390e4c27c9cc65a45c61ca95136c9eead30b32cba666ac2d1b6da195e8ea7',
    PAUSE: '9beb7e9aad6f400e8debda3a7adf613e7b31d563d0d4cdda4a8bd72a12af6492',
    ELAPSED: '08fd95b189cdad45336fc263b749f031a6a8e4b2f1a2499b5dcda36864116a00',
    CLOSE_ICON: '2969b00432b89497fdd7e2736de08883a2a3267ee955e12f530b8f5303b6581e',
}

# Portrait origin, SHA-256 of the PR1.3 PNG and of the whole displayed tile.
GUIDE = {
    'nfc-picture-sharing': (16, 112,
        '907598cc94614bd92f1acc9a96f80006b85916c43a879f3041e34ba898ff7339',
        '5fef1b26d7ce3a7497af3c545c5c18ca536e024e7ea9d2372165315462e90afc'),
    'close-application': (256, 112,
        'c7792716698273cc9b7c255a63410f1d13a1674db7dfc7167970d350b11ce978',
        '06996e234bc8b6611ee04865835b269c827afe5607970ce1b0d0bc5e5c058fd3'),
    'quick-launch-bar': (16, 250,
        'b3dd806f2f440410e3f6b5fc3ee4b5cf9e0af38161737d02f3b98b74cd101aad',
        'c66045f6761df3a39dd8563f009bc7e9a6f168872b2a9522f3eeca53ae4de8b9'),
}


def unfilter(packed, width, height, channels):
    """Reconstruct the RGB or straight-alpha RGBA rows of a pinned PNG."""
    pitch = channels*width+1
    require(channels in (3, 4) and len(packed) == height*pitch, 'bad PNG rows')
    pixels = bytearray()
    above = bytes(pitch-1)
    for i in range(0, len(packed), pitch):
        kind = packed[i]
        require(kind <= 4, 'bad PNG row filter')
        row = bytearray(packed[i+1:i+pitch])
        for j, v in enumerate(row):
            left = row[j-channels] if j >= channels else 0
            up = above[j]
            if kind == 4:
                corner = above[j-channels] if j >= channels else 0
                target = left+up-corner
                pred = min((left, up, corner), key=lambda a: abs(target-a))
            else:
                pred = (0, left, up, (left+up)//2)[kind]
            row[j] = (v+pred) & 255
        pixels.extend(row)
        above = row
    return bytes(pixels)


def decode(png, digest, width, height, channels, name='PR1.3 picture'):
    # Verify the complete input before reading any chunk lengths.
    require(sha(png) == digest, 'changed '+name)
    require(struct.unpack_from('>IIBBBBB', png, 16) ==
            (width, height, 8, 6 if channels == 4 else 2, 0, 0, 0), 'unexpected PNG format')
    stream = bytearray()
    i = 8
    while i < len(png):
        n, tag = struct.unpack_from('>I4s', png, i)
        if tag == b'IDAT':
            stream.extend(png[i+8:i+8+n])
        i += n+12
    return unfilter(zlib.decompress(stream), width, height, channels)


# PR1.3 sysuid on black. The ten digits in numerical order, then the colon.
_STATUS_TIME = (
    '953e2a268c7bffbf69d07f83779e7e260e8f76a481be7ed1b887c717bc3f13aa',
    'c83241509884a1a2934d5fac460661dd3092bc58d5419f7f86793b43162c33ba',
    '223929094ccb5c9c919dde133a8500c600d2a08ea558122bfc87fc5fd1401aef',
    '4f82710fd5a1931226bc9993a805674dce8e40ce0a8ffc033da985ea941d5928',
    '118a815022ba21b765620775f6d0190b5ed5bdf9dd0c22260ed7b3247e8572f6',
    '545e0a5d621395280fb1b6f54aa73bdb06b2b121ea0ea375716e726a3d338bd3',
    'a0db780395191bee3d74e1265a1a8d48de29c770adb9f6dbccf41981660e03a6',
    'cf81f90d8243ff26d0633dc0cbf5421d985593a81fb41cdd5ab6456c15ba6033',
    'bc1904446ab64bfa376f25b936920a19ffc561797e95a11745f097092326e36c',
    '33189b6b0eda7a85cc3455a60b160c087ecf628f90cf6ae073e7927d4f7a5cf7',
    'e1680f057ed5c9efc9e108a16a3f8e1fcbbeb93aaf413a7c0801833c13e7da04',
)


# The original Nokia Pure Text Regular 20 px face with the factory
# fontconfig light hinting. Pins cover the same 36 rows as above.
_RETAIL_STATUS_TIME = (
    'db9627177d333d3255d1e3982b06909c5e7acece10e92a960780a7f9544c86c1',
    '581ea99255b353c56de05da1376c54ddf46fe9f7a83221b4c3cca27dc50fc731',
    '0febd294cb64aade2209138c41a65f8a7b29ea5d0f932c43daed60a19f3c97ec',
    'bbde788e5e41579904cb2924ef02c29e468e7a2f4cbc9cc38663799bf63350b2',
    '90aa7dae14e14c8644300d60304fc7eec079a0d0cdeb589b8ba9f9b3d27758ab',
    '54894d91904ffbfb9b50a7158de7eb89ba7ec536ff4b983d1510d3f18c475123',
    '71cec3a305f22ef52210d52ca1aa63e2f08a720e573cc83333f808ba7c3a332e',
    '0b5464eaf465cfd3e6630a29e7f7f073d6c15d3719924c5aebd69a3a195aaabb',
    '96a6c8a657fbfc73e22685234b3798ec6f697c7080833219b99c13567f9a2bd4',
    '0c21b732e0c156daae210b65021ef96f5047df0832a9ca92dd13f5ed0948a096',
    'dc63b83496c15f78c9345153886bdb348d21f182b7b97179bff9b055e743dea0',
)


def status_time(rgb, *, overlay=False):
    """Read sysuid's 24-hour clock on the black launcher status bar.

    Hash each complete 36-row glyph. The stock font is proportional and
    sysuid leaves off a leading zero in the hour.
    """
    pins = _RETAIL_STATUS_TIME if overlay else _STATUS_TIME
    text = ''

    def ink(x):
        return any(any(rgb[x*3+c:36*1440:1440]) for c in range(3))

    for lit, run in groupby(range(395, 480), ink):
        if not lit:
            continue
        columns = list(run)
        start, stop = columns[0], columns[-1]+1
        # Consecutive digits such as 41 can touch. Consume only complete
        # pinned glyphs, with no skipped columns even inside a joined run.
        while start < stop:
            for end in range(stop, start, -1):
                glyph = b''.join(rgb[y*1440+start*3:y*1440+end*3] for y in range(36))
                digest = sha(glyph)
                if digest in pins:
                    text += '0123456789:'[pins.index(digest)]
                    start = end
                    break
            else:
                raise ValueError('unexpected status clock glyph')
    require(re.fullmatch(r'(?:[0-9]|1[0-9]|2[0-3]):[0-5][0-9]', text), 'invalid status clock')
    return text


def keyboard_edge(alpha, background):
    # libmeego-keyboard.css sets all four ROUNDED_CORNERS to 15 px.
    # Preserve each end and sample the centres of the 450 middle pixels.
    require(len(alpha) == 256 and len(background) == 3, 'wrong keyboard edge inputs')
    samples = (alpha[15+(2*x+1)*226//900] for x in range(450))
    row = alpha[:15]+bytes(samples)+alpha[-15:]
    return bytes(((255-opacity)*c+127)//255 for opacity in row for c in background)


def keyboard_shadow(background):
    # KeyboardShadowStyle fills 100% of the width and is 13 px high.
    # The first 12 rows match Blanco's menu gradient. The last is opaque.
    return b''.join(bytes(((255-a)*c+127)//255 for c in background)*480
                    for a in EDIT_ALPHA) + bytes((64, 64, 65))*480


def pinyin_shadow():
    # With the ribbon present, the original GL_LINEAR sample at (456,470)
    # reads back one level higher on Adreno 630. Pin the exact result, not
    # a tolerance. check_shadow_sources still requires the original ARGB.
    reference = bytearray(keyboard_shadow((255, 255, 255)))
    offset = 3*(12*480+456)
    reference[offset:offset+3] = bytes((65, 65, 66))
    return bytes(reference)


def check_shadow_sources(text, labels):
    # The server exposes 480 scanlines of 13 BGRA texels in landscape.
    column = b''.join(bytes((0, 0, 0, a)) for a in EDIT_ALPHA) + bytes((65, 64, 64, 255))
    crc = zlib.crc32(column*480)
    pids = re.findall(r'^OWNER Keyboard pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    windows = set(re.findall(r'^X_WINDOW ([1-9a-f][0-9a-f]*) meego-im-uiserver/Meego-im-uiserver '
                             r'xy=0,0 wh=854x480 depth=32 override=0 class=1$', text, re.M))
    rows = re.findall(r'^WM key_shadow=(.*)$', text, re.M)
    require(len(pids) == 1 and int(pids[0]) > 1 and len(rows) == len(labels),
            'missing Maliit owner or shadow')
    for row, (label, top) in zip(rows, labels, strict=True):
        source = re.fullmatch(rf'{label} top={top} crc={crc:08x} window=([0-9a-f]+) pid={pids[0]}', row)
        require(source and source[1] in windows, 'wrong original Maliit shadow or window owner')


def verify_keyboard(tree):
    shadow = decode(tree.resolve(KEY_SHADOW), PINS[KEY_SHADOW], 13, 13, 4)
    require(shadow == b''.join(bytes((0, 0, 0, a))*13 for a in EDIT_ALPHA)
            + bytes((64, 64, 65, 255))*13, 'wrong original keyboard shadow')
    rgba = decode(tree.resolve(KEYBOARD), PINS[KEYBOARD], 256, 256, 4)
    row = rgba[:256*4]
    alpha = row[3::4]
    require(not any(any(row[c::4]) for c in range(3)) and
            sha(keyboard_edge(alpha, (224, 225, 226))) == CONTACT_EDGE and
            sha(keyboard_edge(alpha, (255, 255, 255))) == NOTES_EDGE, 'wrong original keyboard gradient')


def verify_edit_shadow(tree):
    shadow = decode(tree.resolve(EDIT_SHADOW), PINS[EDIT_SHADOW], 32, 12, 4)
    require(shadow == b''.join(bytes((0, 0, 0, a))*32 for a in EDIT_ALPHA),
            'unexpected Blanco navigation bar shadow')


def menu_masks(tree):
    shade = decode(tree.resolve(DIMMER), PINS[DIMMER], 256, 256, 4)
    shadow = decode(tree.resolve(SHADOW), PINS[SHADOW], 12, 12, 4)
    require(not any(any(pixels[i::4]) for pixels in (shade, shadow) for i in range(3)) and
            all(shadow[3::48] == shadow[i::48] for i in range(7, 48, 4)), 'changed menu mask')
    return shade[3::4], shadow[3::48]


def blanco_icon(png, path, size):
    return decode(png, PINS[path], size, size, 4, 'Blanco button reference')


def thumbnail(rgb, left, top):
    # PR1.3 fits 427 x 240 into 216 x 122. Nearest samples advance in
    # 16.16 from the native 854 x 480 origin. Rotating first and rounding
    # locally instead changes column 86 on the two left-hand tiles.
    require(len(rgb) == 427*240*3, 'wrong guide source size')
    unit = 1 << 16
    scale = 427*unit/216
    step = int(scale)
    x0 = int((480-left-0.5)*scale)
    y0 = int(120*unit-(top+61-0.5)*scale)
    columns = [(x0-(479-left-x)*step)//unit for x in range(216)]
    rows = [(y0+(top+y)*step)//unit for y in range(121)]
    offsets = (3*(427*y+x) for y in rows for x in columns)
    return b''.join(rgb[i:i+3] for i in offsets)


def verify_guide(tree, late):
    for name, (x, y, digest, expected) in GUIDE.items():
        path = 'usr/share/userguide/contents/images/'+name+'-video-thumbnail.png'
        png = late[path] if path in late else tree.resolve(path)
        image = decode(png, digest, 427, 240, 3)
        require(sha(thumbnail(image, x, y)) == expected, 'changed guide sampling '+name)


def player_control(rgba, half_row):
    # PlayerControlsButton at (220, 634.5) on black. Premultiply before
    # the half-row interpolation. The first and last rows are transparent.
    require(len(rgba) == 40*40*4 and not any(rgba[3:160:4]+rgba[-157::4]), 'bad player icon')
    pixels = bytes((v*rgba[i//4*4+3]+127)//255 for i, v in enumerate(rgba) if i%4 != 3)
    if half_row:
        pixels = bytes((a+b)//2 for a, b in zip(pixels, pixels[120:]+bytes(120), strict=True))
    margin = bytes(22*3)
    rows = b''.join(margin+pixels[i:i+120]+margin for i in range(0, len(pixels), 120))
    return bytes(84*8*3)+rows+bytes(84*14*3)


def muted_track(rgba):
    # PR1.3 VolumeBarStyle uses a 3 px border and a 2.4 mm groove in
    # a 3.6 mm black overlay at 10 px/mm. Step zero leaves the base.
    out = bytearray(480*36*3)
    for y in range(24):
        src_y = y if y < 3 else (y-4 if y >= 21 else 3+(y-3)*14//18)
        for x in range(480):
            src_x = x if x < 3 else (x-460 if x >= 477 else 3+(x-3)*14//474)
            i = (20*src_y+src_x)*4
            for channel in range(3):
                out[(480*y+x)*3+channel] = (rgba[i+channel]*rgba[i+3]+127)//255
    return bytes(out)


def player_edges(rgba, width):
    """Qt 4 smooth sampling of the two visible edges of the elapsed track."""
    require(len(rgba) == 24*10*4 and width > 2, 'bad Music slider dimensions')
    # One opaque column from each fixed 4 px border remains after the crop.
    # At 4 and 6 seconds Qt samples 1/16 row above the centre.
    # The transparent row above the top edge exposes the underlying groove.
    stretch = width-2
    dy = int(stretch in (94, 141))
    stride = 24*4

    def sample(i, dx):
        # Keep both interpolation weights until the final division.
        current = (16-dx)*rgba[i]+dx*rgba[i+4]
        above = (16-dx)*rgba[i-stride]+dx*rgba[i-stride+4]
        return (dy*above+(16-dy)*current)//256

    out = bytearray()
    for y, background in ((1, (31, 30, 30)), (8, (43, 43, 43))):
        start = y*stride
        out.extend(rgba[start+12:start+15])
        for x in range(stretch):
            # Map destination pixel centres to the inner 16 source columns.
            # At 2 seconds the scale is exactly 1/3. Qt's truncated
            # fixed-point increment lands just below each integer boundary.
            u = max(0, min(15*16, ((2*x+1)*128 - int(stretch == 48))//stretch-8))
            col, dx = divmod(u, 16)
            pos = start+(4+col)*4
            r, g, b, a = (sample(i, dx) for i in range(pos, pos+4))
            out.extend(v+(bg*(255-a)+127)//255 for v, bg in zip((r, g, b), background, strict=True))
        out.extend(rgba[start+80:start+83])
    return bytes(out)


def verify_player(tree):
    # The 24 × 10 elapsed texture has transparent corners. Rows 1 and 8
    # span the opaque track except for three pixels at either end.
    rgba = decode(tree.resolve(ELAPSED), PINS[ELAPSED], 24, 10, 4)
    stride = 24*4
    top = rgba[stride+3*4:2*stride-3*4]
    bottom = rgba[8*stride+3*4:9*stride-3*4]
    require(top == (TRACK_TOP+b'\xff')*18 and
            bottom[:4] == bottom[-4:] == TRACK_END+b'\xff' and
            bottom[9*4:10*4] == TRACK_CENTRE+b'\xff', 'changed Music slider samples')
    for width, digest in TRACK_EDGES.items():
        require(sha(player_edges(rgba, width)) == digest, 'changed Music slider edges')
    path = MENU+'volume-background.png'
    require(sha(muted_track(blanco_icon(tree.resolve(path), path, 20))) == MUTED,
            'changed media volume track')
    for path, digest in PLAYER.items():
        rgba = blanco_icon(tree.resolve(path), path, 40)
        if path == PLAY:
            # Preserve the old damage-only result as a decoder check.
            require(sha(player_control(rgba, False)) ==
                    '07db62bbae03705913d2cfdf0f5e2b83d6c98a989fe1c9c8ce5cdacb6dcb4de4',
                    'changed integer play reference')
        require(sha(player_control(rgba, True)) == digest, 'changed player sampling')
