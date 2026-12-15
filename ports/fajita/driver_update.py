# SPDX-License-Identifier: GPL-2.0-only
"""One reviewed AMS641RW implementation, compiled for a running paired owner."""
import json
from pathlib import Path
import re
import subprocess
import time

import panel_dev
from image import sha, file_sha, require
from rebuild_module import approved, private
from live_benchmark import text_section

SRC = Path(__file__).resolve().parent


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


def rebuild(kit, owner, out, seq, data, digest):
    start = time.monotonic_ns()
    approved(data, digest)
    review(data)
    private(owner)
    module = name(seq)
    out = out.resolve()
    require(re.fullmatch(r'[A-Za-z0-9_./-]+', str(out)) and
            re.fullmatch(r'[A-Za-z0-9_./-]+', str(owner)), 'use simple Kbuild paths')
    with panel_dev.environment(kit) as (root, make, tools, lock):
        pins = lock['panel_driver']
        common, _, _ = panel_dev.split_source(panel_dev.base_source(root, lock))
        headers = (SRC/'panel_version.h').read_bytes()
        wrapper = (SRC/'panel_revision.c').read_bytes()
        symbols = owner/'Module.symvers'
        require(file_sha(owner/'checked.ko') == pins['split'] and file_sha(symbols) == pins['exports'] and
                sha(headers) == pins['version'] and sha(wrapper) == pins['revision'],
                'changed owner or registration code')
        out.mkdir(mode=0o700)
        (out/'driver.c').write_bytes(data)
        (out/'panel_context.h').write_text(common)
        (out/'panel_version.h').write_bytes(headers)
        (out/'registration.c').write_bytes(wrapper)
        (out/'methods.c').write_text(panel_dev.link_tables(data.decode()))
        (out/'Kbuild').write_text(f'obj-m := {module}.o\n{module}-y := methods.o registration.o\n'
                                  f'CFLAGS_registration.o += -DPANEL_REVISION={seq}\n')
        ko = panel_dev.compile_module(root, make, tools, out, module,
                                      'KBUILD_EXTRA_SYMBOLS='+str(symbols))
        raw = ko.read_bytes()
        require(len(raw) <= 32768 and ('name='+module+'\0').encode() in raw and
                b'depends=fajita_ams641rw\0' in raw, 'unexpected driver dependencies or size')
        refs = subprocess.check_output([tools/'llvm-nm', '-u', ko], text=True)
        used = {line.split()[-1] for line in refs.splitlines()}
        require({'fajita_offer', 'fajita_withdraw'} <= used and
                not used.intersection(('mipi_dsi_detach', 'mipi_dsi_attach', 'drm_panel_add', 'drm_panel_remove')),
                'bad binding imports')
        section = text_section((out/'methods.o').read_bytes())
        require(text_section(raw).startswith(section), 'implementation not linked first')
        code = sha(section)
        info = dict(target='driver', seq=seq, module=sha(raw), source=digest, methods=code,
                    build_us=(time.monotonic_ns()-start)//1000)
        (out/'revision.json').write_text(json.dumps(info, indent=2))
        return info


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
