# SPDX-License-Identifier: GPL-2.0-only
"""Build the PR1.3 input side of the pinned SDM845 SPMI haptics driver."""
from image import require, sha

UPSTREAM = 'drivers/input/misc/qcom-spmi-haptics.c'


def adapt(raw, pin):
    require(sha(raw) == pin['upstream'], 'wrong SDM845 haptics source')
    source = raw.decode()

    def replace(start, end, value):
        nonlocal source
        a = source.index(start)
        b = source.index(end, a)
        source = source[:a] + value + source[b:]

    # Keep register I/O, fault IRQs, current limit, braking and DT setup.
    replace('@active:', '\n', '@vibra: TouchSense input state.')
    replace('atomic_t active;', '\n', 'struct vibra_state *vibra;')
    # Upstream overwrites the resonance configuration result with the
    # play-mode result. Never expose this device if either write failed.
    replace('\t/* Configure the PLAY MODE register */', '\tret = spmi_haptics_write_play_mode(',
            '\tif (ret < 0)\n\t\treturn ret;\n\n')
    replace('/*\n * Threaded function', 'static int spmi_haptics_probe', '#include "vibra_ff.h"\n\n')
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
