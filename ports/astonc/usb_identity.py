# SPDX-License-Identifier: GPL-2.0-only
"""One local USB accessory identity, separate from every RAM boot's receipt."""
import os
from pathlib import Path
import re
import secrets

from tools.host import host_work
from tools.host.checks import require, sha

DEFAULT = Path('artifacts/astonc-local')
PRODUCT = 'Harmattan Ace 3 RAM'
SERIAL = r'ha3[0-9a-f]{16}'


def profile(directory=DEFAULT, *, create=False):
    """Keep the pseudonym local. Never derive it from a phone identifier."""
    host_work.durable(directory)
    if create:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    host_work.private(directory, directory=True)
    path = directory/'usb-id'
    if create and not path.exists():
        with path.open('xb') as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(('ha3'+secrets.token_hex(8)+'\n').encode('ascii'))
    require(host_work.private(path, directory=False).st_size == 20, 'invalid Ace 3 USB profile')
    raw = path.read_bytes()
    require(re.fullmatch((SERIAL+'\n').encode(), raw), 'invalid Ace 3 USB profile')
    return raw[:-1].decode('ascii')


def check_init(data, tag):
    ids = set(re.findall(SERIAL.encode(), data))
    require(len(ids) == 1 and PRODUCT.encode() in data and b'ASTONC-STATUS' in data,
            'missing or ambiguous Ace 3 USB identity')
    serial, = ids
    require(tag.encode() not in serial, 'USB identity repeats the run tag')
    return sha(serial)
