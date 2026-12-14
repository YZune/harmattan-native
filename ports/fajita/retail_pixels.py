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
PINS = {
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


def verify_player(tree):
    for path, digest in PLAYER.items():
        rgba = blanco_icon(tree.resolve(path), path, 40)
        if path == PLAY:
            # Preserve the old damage-only result as a decoder check.
            require(sha(player_control(rgba, False)) ==
                    '07db62bbae03705913d2cfdf0f5e2b83d6c98a989fe1c9c8ce5cdacb6dcb4de4',
                    'changed integer play reference')
        require(sha(player_control(rgba, True)) == digest, 'changed player sampling')
