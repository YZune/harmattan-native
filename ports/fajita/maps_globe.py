"""Pinned PR1.3 globe reference derived from verified paired captures.
The chroma map is invariant to the original UTC lighting; the luminance
grid supplies the multiplicative base under the original fixed-pipeline
day/night model, which saturates at full daylight:
    light = min(1, AMBIENT + max(0, N . sun))
The bit mask pins the sphere silhouette and the locked overlay is checked
with its own page pin and 50% illumination bounds.
"""
import base64
import math
import zlib

GLOBE_WIDTH = 290
GLOBE_HEIGHT = 290
GRID = 16
GRID_COLS = 19
GRID_ROWS = 19
AMBIENT = 0.38137
DECLINATION = math.radians(-13.19)
TILT = math.radians(44.45)
PHASE = 0.52011
PHASE_UTC = 1797583976.0
RATE = 2.0 * math.pi / 86400.0
CENTER_X = 144.5
CENTER_Y = 145.0
RADIUS = 139.0

CHROMA_B64 = (
    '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'
    'zVMbtbXO0SDPCfwPoXKO1z8U/l1/5/V/7il1/g=='
)
LUMA_B64 = (
    'eNp1kMt2gjAURe///0ZB5U2MNMRIwsNkBZCHQKjDDvsZ1dqudtI93KOzD8CDEGV714Vf8gOjGPP8EP4YyUtOHDeojow/jWKEkTLaRM0x1fXDYEpYkp18hHhJ5dTdVRQiJ8bRNvJTWsjRAOxty7O90AlclBTt0DQduNaLZW99HFOp2/ai1AC+ZW09286U1jq/tKOpAVn2bufknJ1FLvv1fTkB2ni+F5QlQUSbplMzgdcgisk4jUPd96uRVKQAVZKqm5nn2Zh6OGTsvuujzcRyW4xZ36YWi6+krry3yes8rQvl1TOyKShGeSb6M5Pn7ysUT2Kh+2sx/nksxWS+iiP8xycH/r9Q'
)
MASK_B64 = (
    'eNrt2ktyozAUhWFTGjDUEliKloaWxlK0BIYMKNRdceIAepyfbpXLSZnxV+bqSHlY995u7+f0'
    'hBhHZab493HAxGiraLujCD4oxr6Cli9Uqz0+HqPfFuOg31YrfWeK7wt7NIC3Fde37VHsssYf'
    'TCHPcEROl1QKYTsho0vKn5dwRg6UlC1qS1CnS8olNaUorXxOUVr5mqIR1J1Wnqk7zXzKIavr'
    'Tk/nkkMjqDvZmKw5LW/KI1M/J7ndm/PI6sWdMyggp7Y3DSof0ymogjkE5UvI6CyPQYUSsjrL'
    'Y1BLCTmCRp3lMagtgqAiQL6MjM5yn2YoI6uz3KdZQU5nuU9zJaic5S7yinmk6f8bGR34d+Sh'
    'huwVNNfQoAP/3heE1hoar6Da1j02r446vb9fyNeRIajX+wuR1fsL0aAPAUROHwKIRn0IIIrg'
    'EFxBwtzPCkG+CTL6pEDUUxSaIEvRrNDQFC0KOYrUwfw4v09G6oh/HPJnok7/sDwdGf1j9/vR'
    '9EzUv9GPRfaN3uhFkW+E+pdE6E/ZSyL0f8ErIvlPVrw9HS1N0NgUzU2Qa4pCEzQ0RVMTZCny'
    '4JdKI2TI92CDv1FvLRC/L0A3D0sD5Pi9CrqhCQ2Q5fdP6LoLoRu5XWMI3fghtOqTAtGiT4rY'
    'YYQcufdFaCB30QhZcvVtyU17T5AhF/sdaBHEa80G1LYIBE068GqalvSAetJNMqQv1YEOV7za'
    'BpsJCjrLSpoD6Sla0p3sSZ/TgI5pJL3XkbR6HWkaD6T9bHUDPhkekAelnMG/dOBRLx9NBXiw'
    'uPzyDBlnAAMdmcGIWS8ODmt4UHdueZkpk7V+4gqV2/o0UrGktCgysuPI8I8lY0SGDCSR0aZB'
    'j2RVhsDA2w6hl6e7vFzbYZNHMrtmyRRcV0Mz+KDPQJ2a31tjfeTu/tjfNNb4B9d8bW0='
)
CHROMA_REF = zlib.decompress(base64.b64decode(CHROMA_B64))
LUMA_REF = zlib.decompress(base64.b64decode(LUMA_B64))
MASK_REF = zlib.decompress(base64.b64decode(MASK_B64))


def sun_at(utc):
    lam = PHASE - RATE * (float(utc) - PHASE_UTC)
    xe = math.cos(DECLINATION) * math.sin(lam)
    ye = math.sin(DECLINATION)
    ze = math.cos(DECLINATION) * math.cos(lam)
    return (xe,
            ye * math.cos(TILT) - ze * math.sin(TILT),
            ye * math.sin(TILT) + ze * math.cos(TILT))


def lighting(xx, yy, sun):
    lx = xx - CENTER_X
    ly = yy - CENTER_Y
    r2 = (lx * lx + ly * ly) / (RADIUS * RADIUS)
    if r2 >= 0.98:
        return None
    nx = lx / RADIUS
    ny = -ly / RADIUS
    nz = math.sqrt(1.0 - r2)
    return min(1.0, AMBIENT + max(0.0, nx * sun[0] + ny * sun[1] + nz * sun[2]))


def reference_mask():
    result = []
    row_bytes = (GLOBE_WIDTH + 7) // 8
    for yy in range(GLOBE_HEIGHT):
        base = yy * row_bytes
        result.append([(MASK_REF[base + xx // 8] >> (xx % 8)) & 1
                       for xx in range(GLOBE_WIDTH)])
    return result
