#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Historical transport session verification helpers for the locked 6T."""
import json
from pathlib import Path
import re

from image import sha, require

SRC = Path(__file__).resolve().parent
MODULES = {'touch': 'rmi_i2c', 'speaker': 'fajita_amp', 'gauge': 'bq27xxx_battery_i2c'}
ENTRY = {'touch': 'static int rmi_i2c_read_block',
         'speaker': 'static int tfa9894_revision',
         'gauge': 'static int bq27xxx_battery_i2c_read'}
TYPES = {
    'touch': 'struct rmi_transport_dev;\ntypedef int live_read_fn(struct rmi_transport_dev *, u16, void *, size_t);',
    'gauge': ('struct bq27xxx_device_info;\n'
              'typedef int live_read_fn(struct bq27xxx_device_info *, u8, bool);'),
    'speaker': 'struct regmap;\ntypedef int live_read_fn(struct regmap *, unsigned int *);',
}


def version(target):
    return (SRC/'transport_version.h').read_text().replace(
        "/* Insert the target's live_read_fn type here. */", TYPES[target]).encode()


def with_driver(lock, target, tree=None, owner=None):
    require(tree is None and owner is None, 'legacy transport owner image staging is retired')
    if target not in MODULES:
        return lock
    name = MODULES[target]+'.ko'
    expected = lock['transport'][target]['checked.ko']
    return dict(lock, modules={**lock['modules'], name: expected})


def link(target, data):
    text = data.decode()
    entry = ENTRY[target]
    require(text.startswith('#include "transport_context.h"\n') and
            re.findall(r'(?m)^[ \t]*#[ \t]*include\b.*', text) == ['#include "transport_context.h"'] and
            text.count(entry+'(') == 1 and not any(k in text for k in
            ('module_init(', 'module_exit(', 'EXPORT_SYMBOL', 'i2c_add_driver', 'i2c_del_driver')),
            'keep the signed-off synchronous read interface')
    return text.replace(entry, entry.removeprefix('static ').rsplit(' ', 1)[0]+' driver_read')


def validate(session, seq, target, data, source):
    from live_benchmark import text_section
    folder = session/f'update-{seq}'/'build'
    original = (folder/'read.c').read_bytes()
    code = text_section((folder/'methods.o').read_bytes())
    r = json.loads((folder/'revision.json').read_bytes())
    deps = re.findall(rb'\x00depends=([^\x00]*)\x00', data)
    require(sha(original) == r['source'] == source.hex() and r['module'] == sha(data) and
            r['target'] == target and r['seq'] == seq and r['build_us'] > 0 and
            (folder/'checked.ko').read_bytes() == data and ('name=fajita_rev'+str(seq)+'\0').encode() in data and
            len(deps) == 1 and MODULES[target].encode() in deps[0].split(b',') and
            (folder/'methods.c').read_text() == link(target, original) and
            r['methods'] == sha(code) and text_section(data).startswith(code),
            'unpaired transport implementation')
    return r


if __name__ == '__main__':
    raise SystemExit('transport_dev.py: the legacy 6.16.7 transport owner build is retired; '
                     'use build_linux739.py for the 7.3.9 kernel bundle')
