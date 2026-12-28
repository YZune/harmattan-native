# SPDX-License-Identifier: GPL-2.0-only
"""Decode original desktop observations. No USB access or gesture synthesis."""
import re

from tools.host.checks import require, sha

EMPTY = '0'*16
HOME = 'b771d911353f311d'
CALC = '264e894bfde05d82'
# PIDs, active page counters, XRGB signatures, physical input and KMS
# timings for distinct translations of the full application quad.
GROUPS = {
    'Z': ('stage', 'error', 'swipe'),
    'M': ('manager', 'renderer', 'launcher', 'calculator', 'theme', 'system', 'session', 'settings'),
    'F': ('reads', 'swaps', 'flips', 'matches', 'blocked'),
    'H': ('home', 'app', 'returned', 'last'),
    'Q': ('reports', 'presses', 'moves', 'releases', 'interrupts'),
    'N': ('points', 'min_dx', 'max_dx', 'elapsed_us', 'gap_us'),
}


def fields(stats):
    return [prefix+'.'.join(str(stats[k]) for k in keys) for prefix, keys in GROUPS.items()]


def summary(text):
    parts = text.split(' ')
    require(len(parts) == len(GROUPS), 'wrong desktop field count')
    s = {}
    for (prefix, keys), part in zip(GROUPS.items(), parts):
        cells = part[1:].split('.')
        require(part.startswith(prefix) and len(cells) == len(keys), 'bad desktop group')
        for key, value in zip(keys, cells):
            if prefix == 'H':
                require(re.fullmatch('[0-9a-f]{16}', value), 'bad desktop fingerprint')
                s[key] = value
            else:
                require(re.fullmatch('0|[1-9][0-9]{0,8}', value), 'bad desktop counter')
                s[key] = int(value)
    stage = s['stage']
    require(stage in (*range(12), 20, 35, 36, 37, 39, *range(41, 47), 49)
            and (s['error'] == 0) == (stage in (0, 20)) and s['error'] <= 4095
            and s['swipe'] in (0, 1, 2), 'bad desktop stage')
    replay = s['swipe'] == 2
    require(not replay or s['interrupts'] == 0, 'physical input in an isolated replay')
    if stage == 1:
        require(s['error'] in (*range(1, 8), *range(11, 16)), 'unexpected RAM transfer failure')
    if stage <= 3:
        require(all(s[k] == (EMPTY if p == 'H' else 0) for p in 'MFHQN' for k in GROUPS[p]),
                'desktop observations before launch')
    require(s['points'] <= s['matches'] <= min(s['swaps'], s['flips'])
            and s['flips'] <= s['reads'] and s['min_dx'] <= s['max_dx'] < 480000
            and s['gap_us'] <= s['elapsed_us'] <= 60000000
            and (s['points'] > 0) == (s['min_dx'] > 0)
            and (s['points'] > 1) == (s['min_dx'] < s['max_dx'])
            == bool(s['gap_us']) == bool(s['elapsed_us']), 'inconsistent page samples')
    require(s['home'] in (EMPTY, HOME) and s['app'] in (EMPTY, CALC) and s['returned'] in (EMPTY, HOME)
            and (s['app'] == EMPTY or (s['home'] == HOME and s['calculator']))
            and (not s['points'] or s['app'] == CALC)
            and (s['returned'] == EMPTY or s['points'] >= 2)
            and (s['swipe'] or not s['calculator']), 'unexpected desktop endpoints')
    if stage == 20:
        pids = [s[k] for k in GROUPS['M'] if s['swipe'] or k != 'calculator']
        require(len(set(pids)) == len(pids) and min(pids) > 1 and max(pids) < 4194304
                and s['home'] == HOME and s['matches'] and s['swaps'] >= 3
                and (replay or not s['reports'] or s['interrupts']), 'incomplete desktop evidence')
        if s['swipe']:
            require(s['returned'] == HOME and s['app'] == CALC and s['points'] >= 2
                    and s['presses'] == s['releases'] > 0 and s['moves'] > 0
                    and s['reports'] > 0 and (s['presses'] == 1 if replay else s['interrupts'] > 0),
                    'unconfirmed edge swipe')
    return s


def request(tag, data):
    """Only this exact tag, size and digest can request the verified supplement."""
    require(re.fullmatch('[0-9a-f]{16}', tag), 'invalid session')
    return f'ASTONC-PACK {tag} {len(data)} {sha(data)}'.encode('ascii')


# Independent full-size RGB888 readback under the ARM 7.3.9 virtual board.
# The panel-side hash is over the differently oriented, 32-bit X11 format.
HOME_RGB = 'ce2b693abf21006ee93e30eb6496841f07c4962f99ffb67fd5d20ecf458cb836'


def check_picture(rgb):
    require(len(rgb) == 480*854*3 and sha(rgb) == HOME_RGB, 'different PR1.3 launcher pixels')


class Transfer:
    """One response, then a bounded capture of the known Home page only."""
    def __init__(self, tag, data):
        self.request = request(tag, data)
        self.prefix = f'ASTONC-RGB {tag} '.encode()
        self.sent = False
        self.rgb = bytearray()

    def line(self, row):
        if row.startswith(b'ASTONC-PACK '):
            require(row == self.request and not self.rgb, 'unexpected desktop transfer request')
            if not self.sent:
                self.sent = True
                return True
        elif row.startswith(b'ASTONC-RGB '):
            index = len(self.rgb)//1440
            prefix = self.prefix+str(index).encode()+b' '
            require(self.sent and index < 854 and row.startswith(prefix)
                    and re.fullmatch(b'[0-9a-f]{2880}', row[len(prefix):]), 'bad desktop scanline')
            self.rgb.extend(bytes.fromhex(row[len(prefix):].decode()))
        return False
