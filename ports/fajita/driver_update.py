# SPDX-License-Identifier: GPL-2.0-only
"""Historical AMS641RW revision review and validation."""
import json
import re

import panel_dev
from image import sha, require
from live_benchmark import text_section


def review(data):
    require(0 < len(data) <= 65536 and b'\0' not in data and
            data.startswith(b'#include "panel_context.h"\n') and
            re.findall(rb'(?m)^[ \t]*#[ \t]*include\b.*', data) == [b'#include "panel_context.h"'] and
            all(x not in data for x in (b'module_init(', b'module_exit(', b'EXPORT_SYMBOL',
                                        b'mipi_dsi_attach(', b'mipi_dsi_detach(', b'drm_panel_add(')) and
            all(data.count(b'static const '+table) == 1 for table in panel_dev.TABLES),
            'review the driver implementation, leaving device ownership and the two tables intact')


def name(seq):
    require(1 <= seq <= 8, 'bad driver version')
    return 'fajita_rev'+str(seq)


def validate(session, seq, data, source):
    folder = session/f'update-{seq}'/'build'
    src = (folder/'driver.c').read_bytes()
    review(src)
    r = json.loads((folder/'revision.json').read_bytes())
    section = text_section((folder/'methods.o').read_bytes())
    require(sha(src) == r['source'] == source.hex() and r['module'] == sha(data) and
            r['target'] == 'driver' and r['seq'] == seq and r['build_us'] > 0 and
            (folder/'checked.ko').read_bytes() == data and
            ('name='+name(seq)+'\0').encode() in data and b'depends=fajita_ams641rw\0' in data and
            (folder/'methods.c').read_text() == panel_dev.link_tables(src.decode()) and
            r['methods'] == sha(section) and text_section(data).startswith(section),
            'mismatched driver build')
    return r


if __name__ == '__main__':
    raise SystemExit('driver_update.py: the legacy 6.16.7 driver update build is retired; '
                     'use build_linux739.py for the 7.3.9 kernel bundle')
