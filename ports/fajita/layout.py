"""Fixed layout and opt-in, read-only F2FS observations. No generic disk access."""
import re

from image import require

LABELS = ('boot_a', 'boot_b', 'system_a', 'system_b', 'vendor_a', 'vendor_b',
          'dtbo_a', 'dtbo_b', 'vbmeta_a', 'vbmeta_b', 'userdata', 'metadata',
          'cache', 'recovery', 'product_a', 'product_b', 'odm_a', 'odm_b', 'super', 'misc')
SIZES = LABELS[:6] + ('userdata',)


def size_ok(n):
    return type(n) is int and 4096 <= n <= 2**40 and n % 512 == 0


def formats(name):
    if name in ('misc', 'super'):
        return ('unprobed',)
    if name.startswith('boot_') or name == 'recovery':
        return ('android', 'unknown')
    if name.startswith('vbmeta_'):
        return ('avb', 'unknown')
    if name.startswith('dtbo_'):
        return ('dtbo', 'unknown')
    return ('erofs', 'ext', 'f2fs', 'unknown') + (('harmattan',) if name == 'system_b' else ())


def survey(text, enabled):
    lines = [line for line in text.splitlines() if line.startswith('STORAGE')]
    if not enabled:
        require(not lines, 'unexpected storage report')
        return {}
    require(2 <= len(lines) <= len(LABELS) + 1 and lines[-1] == f'STORAGE count={len(lines)-1}',
            'incomplete storage survey')
    result = {}
    last = -1
    for line in lines[:-1]:
        row = re.fullmatch(r'STORAGE name=([a-z_]+) bytes=([1-9][0-9]{0,12}) type=([a-z0-9]+)', line)
        require(row and row[1] in LABELS and LABELS.index(row[1]) > last and
                size_ok(int(row[2])) and row[3] in formats(row[1]), 'invalid storage metadata')
        last = LABELS.index(row[1])
        result[row[1]] = dict(bytes=int(row[2]), type=row[3])
    return result


def userdata_check(text, enabled):
    lines = [line for line in text.splitlines() if line.startswith('MYDOCS')]
    require(len(lines) == int(enabled), 'missing or unexpected userdata check')
    if enabled:
        row = re.fullmatch(r'MYDOCS ro=1 cp=(\d+) sb=(\d+) encrypted=([01]) exists=([01]) '
                           r'free_mib=(\d+) pin=([0-9a-f]{64})', lines[0])
        require(row and int(row[1]) < 2**32 and int(row[2]) < 2**32 and
                int(row[5]) <= 118112366592 >> 20, 'failed read-only userdata check')
        return dict(checkpoint=int(row[1]), superblock=int(row[2]), encrypted=row[3] == '1',
                    exists=row[4] == '1', free_mib=int(row[5]), pin=row[6])


def fastboot_size(value):
    require(re.fullmatch(r'0[xX][0-9A-Fa-f]{1,16}|[1-9][0-9]{0,12}', value),
            'invalid fastboot size')
    n = int(value, 0)
    require(size_ok(n), 'invalid partition capacity')
    return n


FIRMWARE = ('xbl', 'abl', 'tz', 'hyp', 'devcfg', 'keymaster', 'cmnlib', 'cmnlib64',
            'aop', 'xbl_config', 'qupfw', 'storsec')


def boot_audit(text, enabled):
    """Decode a read-only inventory. An audit records discrepancies, it never repairs them."""
    rows = [s for s in text.splitlines() if s.startswith('BOOT_AUDIT')]
    if not enabled:
        require(not rows, 'unexpected boot audit')
        return {}
    require(len(rows) >= 8 + len(FIRMWARE), 'incomplete boot audit')

    def fields(index, pattern):
        match = re.fullmatch(r'BOOT_AUDIT ' + pattern, rows[index])
        require(match, 'invalid boot audit row')
        return [int(s) for s in match.groups()]

    slot, suffixes, aliases = fields(0, r'slot=([012]) suffixes=(\d+) aliases=(\d+)')
    error, page, count, a, b = fields(1, r'gpt=(\d+) page=(\d+) entries=(\d+) a=(\d+) b=(\d+)')
    require(0 <= a < 256 and 0 <= b < 256 and 0 <= error <= 18 and
            (error or (page in (512, 4096) and 2 <= count <= 128)), 'invalid GPT observation')
    result = dict(slot='?ab'[slot], suffixes=suffixes, aliases=aliases, gpt_error=error,
                  page=page, entries=count, attributes=dict(a=a, b=b), firmware={})
    if error in (5, 18) and rows[2].startswith('BOOT_AUDIT geometry='):
        result['geometry'] = fields(2, r'geometry=(\d+),(\d+),(\d+)')
        del rows[2]
    require(len(rows) == 8 + len(FIRMWARE), 'extra boot audit observations')
    for i, name in enumerate('ab'):
        version, block = fields(2+i, rf'boot_{name} format=(\d+) page=(\d+)')
        flags, = fields(4+i, rf'vbmeta_{name} flags=(\d+)')
        zero, = fields(6+i, rf'dtbo_{name} zero_page=([01])')
        result[name] = dict(version=version, page=block, avb_flags=flags, dtbo_zero_page=bool(zero))
    for i, name in enumerate(FIRMWARE):
        row = re.fullmatch(rf'BOOT_AUDIT pair={name}_a result=(same|different|absent|error|empty-[ab])', rows[8+i])
        require(row, 'invalid firmware comparison')
        result['firmware'][name] = row[1]
    return result
