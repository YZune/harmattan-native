"""Check every RGB sample of a bilinear KMS readback."""
from functools import lru_cache

from image import require
from receiver import decode


def axis(p, count, span):
    first, remainder = divmod((2*p+1)*count - span, 2*span)
    return first, (remainder*256 + span)//(2*span)


def rows(source):
    """Compute channels in independent 32-bit lanes, without extra packages.

    Nine output columns advance four source pixels. Group equal horizontal
    phases, padding both edges by one texel. Even after vertical weighting
    and rounding the largest lane is 255*65536+32768, so carries cannot leak.
    """
    @lru_cache(maxsize=2)
    def horizontal(y):
        line = source[1440*y:1440*(y+1)]
        padded = line[:3] + line + line[-3:]
        phases = []
        for start in range(6):
            lanes = bytearray(120*3*4)
            for c in range(3):
                lanes[c*4::12] = padded[start*3+c::12][:120]
            phases.append(int.from_bytes(lanes, 'little'))
        wide = bytearray(1080*3*4)
        for column in range(9):
            i, w = axis(column, 4, 9)
            mixed = phases[i+1]*(256-w) + phases[i+2]*w
            group = mixed.to_bytes(120*3*4, 'little')
            for byte in (0, 1, 4, 5, 8, 9):
                wide[column*12+byte::108] = group[byte::12]
        return int.from_bytes(wide, 'little')

    rounding = int.from_bytes(b'\x00\x80\x00\x00'*(1080*3), 'little')
    for row in range(1922):
        i, w = axis(row, 854, 1922)
        value = horizontal(max(i, 0))*(256-w) + horizontal(min(i+1, 853))*w
        yield (value+rounding).to_bytes(1080*3*4, 'little')[2::4]


def checked_source(png):
    panel, source = decode(png, bilinear=True)
    require(not any(panel[:209*3241]) and not any(panel[2131*3241:]), 'pixels outside viewport')
    for row, expected in enumerate(rows(source), 209):
        require(panel[row*3241+1:(row+1)*3241] == expected, f'bilinear panel mismatch at row {row}')
    return source
