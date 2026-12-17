# SPDX-License-Identifier: GPL-2.0-only
"""Build the PR1.3 input side of the pinned SDM845 SPMI haptics driver."""
import re

from image import require, sha

UPSTREAM = 'drivers/input/misc/qcom-spmi-haptics.c'


def check_ftrace(elf):
    """Check the section base and every patch location before loading on arm64."""
    sections = {name: int(align) for name, align in re.findall(
        r'^\s*\[\s*\d+\]\s+(\S+)\s+PROGBITS\s+.*?\s+AX\s+\d+\s+\d+\s+(\d+)\s*$', elf, re.M)}
    entries = re.search(r"^Relocation section '\.rela__patchable_function_entries' .*? contains (\d+) entries:\n"
                        r"([^\n]*\n(?:[^\n]+\n)+)", elf, re.M)
    require(entries, 'missing arm64 ftrace sites')
    sites = re.findall(r'R_AARCH64_ABS64\s+0+\s+(\S+) \+ ([0-9a-f]+)$', entries[2], re.M)
    require(len(sites) == int(entries[1]) > 0 and
            all(sections.get(name, 0) >= 8 and int(offset, 16) % 8 == 0 for name, offset in sites),
            'unaligned or unknown arm64 ftrace site')


def adapt(raw, pin):
    require(sha(raw) == pin['upstream'], 'wrong SDM845 haptics source')
    source = raw.decode()

    def replace(start, end, value):
        nonlocal source
        a = source.index(start)
        b = source.index(end, a)
        source = source[:a] + value + source[b:]

    # The short IRQ can run before the input device has been registered.
    replace('@active:', '\n', '@vibra: TouchSense input state.\n * @sc_fault: First short IRQ or status read error.')
    replace('atomic_t active;', '\n', 'struct vibra_state *vibra;\n\tatomic_t sc_fault;')
    replace('/*\n * Fires every ~50ms', 'static irqreturn_t spmi_haptics_sc_irq_handler',
            '#include "vibra_pmic.h"\n\n')
    replace('\tif (ret < 0)\n\t\treturn IRQ_HANDLED;', '\tif (!(val & SC_FLAG_BIT))',
            '\tif (ret || (val & SC_FLAG_BIT))\n'
            '\t\tvibra_trip(haptics, ret ? ret : SC_FLAG_BIT);\n'
            '\tif (ret < 0)\n\t\treturn IRQ_HANDLED;\n\n')
    # Upstream overwrites the resonance configuration result with the
    # play-mode result. Never expose this device if either write failed.
    replace('\t/* Configure the PLAY MODE register */', '\tret = spmi_haptics_write_play_mode(',
            '\tif (ret < 0)\n\t\treturn ret;\n\n')
    # The register takes an encoded debounce field, not a cycle count.
    replace('HAP_SC_DEB_MASK, HAP_SC_DEB_CYCLES_MAX', ');', 'HAP_SC_DEB_MASK, VIBRA_SC_DEB_8_CYCLES')
    replace('/**\n * spmi_haptics_enable -', 'static int spmi_haptics_probe', '#include "vibra_ff.h"\n\n')
    # The four brake levels are DT cells, not a byte string.
    replace('\thaptics->brake_pat[0] =', '\thaptics->current_limit =',
            '\tfor (i = 0; i < HAP_BRAKE_PAT_LEN; i++) {\n'
            '\t\tif (of_property_read_u32_index(node, "qcom,brake-pattern", i, &val) ||\n'
            '\t\t    val > HAP_BRAKE_PAT_MASK)\n\t\t\treturn -EINVAL;\n'
            '\t\thaptics->brake_pat[i] = val;\n\t}\n\n')
    replace('\thaptics->dev =', '\tret = of_property_read_u32(node, "reg"',
            '\tif (!of_machine_is_compatible("oneplus,fajita"))\n\t\treturn -ENODEV;\n'
            '\tmutex_init(&haptics->play_lock);\n\thaptics->dev = &pdev->dev;\n\n')
    replace('\tINIT_WORK(', 'static int __maybe_unused spmi_haptics_suspend',
            '\treturn vibra_register(haptics, input_dev);\n\nregister_fail:\n\treturn ret;\n}\n\n')
    replace('\tcancel_work_sync(', 'static void spmi_haptics_remove',
            '\tvibra_stop(haptics);\n\treturn 0;\n}\n\n'
            'static SIMPLE_DEV_PM_OPS(spmi_haptics_pm_ops, spmi_haptics_suspend, vibra_resume);\n\n')
    replace('\tcancel_work_sync(', 'static void spmi_haptics_shutdown',
            '\tinput_unregister_device(haptics->haptics_input_dev);\n\tvibra_stop(haptics);\n}\n\n')
    replace('\tcancel_work_sync(', '\n}', '\tvibra_stop(haptics);')
    replace('\t\t.name\t=', '\n', '\t\t.name = "spmi-haptics",\n\t\t.dev_groups = vibra_groups,')
    replace('MODULE_DESCRIPTION(', '\n', 'MODULE_DESCRIPTION("OnePlus 6T SPMI haptics for Harmattan");')
    return source.encode()
