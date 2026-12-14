"""Build independent reference crops from the pinned PR1.3 theme and manual."""
import struct
import zlib

from image import require, sha

CLOSE_ICON = 'usr/share/themes/blanco/meegotouch/icons/icon-m-framework-close-thumbnail.png'
PLAY = 'usr/share/themes/blanco/meegotouch/icons/icon-m-toolbar-mediacontrol-play-white.png'
PAUSE = 'usr/share/themes/blanco/meegotouch/icons/icon-m-toolbar-mediacontrol-pause-white.png'
PLAYER = {
    PLAY: '818e32bd400fecd2806d741269dd6c8d57ef0d896b4afefce6b56ba7d1281137',
    PAUSE: '624ada9e5aa3e4a128b325e88a41b5d33320649f9d39dd215f69d5f05ca4ace4',
}
MUTED = '1d927272d2d68c60d1ddc5de8304bfd9b853526f558cf479368aa2d04059af94'
MENU = 'usr/share/themes/blanco/meegotouch/images/meegotouch-status-menu/meegotouch-'
DIMMER = MENU+'statusmenu-dimmer.png'
SHADOW = MENU+'statusmenu-shadow-horizontal.png'
ICONS = 'usr/share/themes/blanco/meegotouch/icons/'
PINS = {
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


def verify_player(tree):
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
