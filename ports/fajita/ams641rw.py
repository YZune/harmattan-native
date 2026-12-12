#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Prepare a pinned Linux panel driver out of tree, without touching a device."""
import argparse
import json
from pathlib import Path

from image import change_property, require, sha

SRC = Path(__file__).resolve().parent
LEGACY = b'samsung,s6e3fc2x01\0'
PANEL = b'samsung,s6e3fc2x01-ams641rw\0'


def change_panel(dtb, old, new):
    return change_property(dtb, b'compatible', old, new)


def bind(dtb, lock):
    require(sha(dtb) == lock['dtb'], 'wrong base DTB')
    result = change_panel(dtb, LEGACY, PANEL)
    require(sha(result) == lock['ams641rw']['dtb_sha256'] and
            change_panel(result, PANEL, LEGACY) == dtb, 'unexpected derived DTB')
    return result


def prepare(raw, lock, out):
    """Retain Linux's DSI commands, delays, regulators, reset and mode unchanged."""
    require(sha(raw) == lock['ams641rw']['source_sha256'], 'wrong Linux v6.19 panel source')
    source = raw.decode()

    def replace(before, after):
        nonlocal source
        require(source.count(before) == 1, 'unexpected panel source shape')
        source = source.replace(before, after)

    # The 6.16.7 kernel has a built-in driver with the original bus name.
    replace('.name = "panel-samsung-s6e3fc2x01"', '.name = "fajita-ams641rw"')
    alloc = '\tctx = devm_drm_panel_alloc('
    replace(alloc, '\tif (!of_machine_is_compatible("oneplus,fajita") || dsi->channel ||\n'
            '\t    strcmp(dev_name(dev), "ae94000.dsi.0"))\n\t\treturn -ENODEV;\n\n'+alloc)
    # These counters are incremented only after the respective operation succeeds.
    marker = 'struct samsung_s6e3fc2x01 {'
    replace(marker, 'static unsigned int prepared, enabled;\n'
            'module_param(prepared, uint, 0400);\nmodule_param(enabled, uint, 0400);\n\n'+marker)
    end = '\treturn 0;\n}\n\nstatic int s6e3fc2x01_unprepare'
    replace(end, '\tprepared++;\n'+end)
    end = '\treturn dsi_ctx.accum_err;\n}\n\nstatic int s6e3fc2x01_off'
    replace(end, '\tif (!dsi_ctx.accum_err)\n\t\tenabled++;\n'+end)
    # Restore the link flags on a failed brightness transfer as well.
    replace('\tif (err < 0)\n\t\treturn err;\n\n\tdsi->mode_flags |= MIPI_DSI_MODE_LPM;\n\n\treturn 0;',
            '\tdsi->mode_flags |= MIPI_DSI_MODE_LPM;\n\n\treturn err;')
    probe = (SRC/'panel-state/fajita_panel_state.c').read_bytes()
    require(sha(source.encode()) == lock['ams641rw']['adapted_sha256'], 'unexpected adapted driver')
    require(sha(probe) == lock['panel_state']['sources']['fajita_panel_state.c'], 'wrong DCS source')
    out.mkdir(mode=0o700, exist_ok=False)
    (out/'fajita_ams641rw.c').write_text(source)
    (out/'fajita_panel_state.c').write_bytes(probe)
    (out/'Kbuild').write_text('# SPDX-License-Identifier: GPL-2.0-only\n'
                              'ccflags-y += -DFAJITA_AMS641RW\n'
                              'obj-m := fajita_ams641rw.o fajita_panel_state.o\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('driver', type=Path, help='Linux v6.19 panel-samsung-s6e3fc2x01.c')
    parser.add_argument('out', type=Path, help='new external Kbuild directory')
    args = parser.parse_args()
    prepare(args.driver.read_bytes(), json.loads((SRC/'inputs.json').read_bytes()), args.out)
