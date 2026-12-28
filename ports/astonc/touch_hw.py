# SPDX-License-Identifier: GPL-2.0-only
"""Restrict the built-in S3910 driver to the one verified AA551 touch bus."""
from pathlib import Path

import reference
from image import require

PORT = Path(__file__).resolve().parent
SHARED = PORT.parent/'fajita/scanout/input'
INPUTS = (PORT/'touch_hw.py', PORT/'input.rs', PORT/'routing.rs', SHARED/'contacts.rs',
          SHARED/'touch.rs', SHARED/'mtev.rs')
PROFILE = 'S3910-TCM2-SPI4-PR1.3-mtev'
ENABLE = """INPUT INPUT_EVDEV INPUT_MISC INPUT_UINPUT INPUT_TOUCHSCREEN
SPI SPI_MASTER SPI_QCOM_GENI QCOM_GENI_SE DMADEVICES QCOM_GPI_DMA DMA_ENGINE""".split()
DISABLE = """SPI_SPIDEV SPI_SLAVE USB_HID HID INPUT_JOYDEV INPUT_MOUSEDEV INPUT_LEDS
INPUT_JOYSTICK INPUT_TABLET INPUT_POLLDEV INPUT_FF_MEMLESS FW_LOADER_USER_HELPER""".split()
QUP = '/soc@0/geniqup@ac0000'
SPI = QUP+'/spi@a90000'
PANEL = SPI+'/synaptics_tcm_hbp@0'
DMA = '/soc@0/dma-controller@a00000'
GPIO = '/soc@0/pinctrl@f100000'


def replace(text, old, new):
    require(text.count(old) == 1, 'unexpected Synaptics driver source')
    return text.replace(old, new)


def driver(name, text):
    # Stage from the hash-locked source only. Keep the vendor notices intact.
    if name == 'syna_tcm2.h':
        for macro in ('HAS_SYSFS_INTERFACE', 'HAS_REFLASH_FEATURE',
                      'HAS_ROMBOOT_REFLASH_FEATURE', 'HAS_TESTING_FEATURE'):
            text = replace(text, '#define '+macro+'\n', '')
    elif name == 'syna_tcm2_spi.c':
        # Match the display guard. Early bus registration may enumerate but
        # must not power or reset the sensor before a successful modeset.
        marker = 'syna_spi_device = platform_device_alloc(PLATFORM_DRIVER_NAME, 0);'
        text = replace(text, '#include <linux/spi/spi.h>',
                       '#include <linux/spi/spi.h>\n#include <linux/pid.h>')
        text = replace(text, '\t'+marker,
                       '\tif (system_state != SYSTEM_RUNNING || !is_global_init(current))\n'
                       '\t\treturn -ENODEV;\n\n\t'+marker)
        text = replace(text, '\tsyna_spi_parse_dt(&syna_spi_hw_if, &spi->dev);',
                       '\tretval = syna_spi_parse_dt(&syna_spi_hw_if, &spi->dev);\n'
                       '\tif (retval < 0) {\n\t\tplatform_device_put(syna_spi_device);\n'
                       '\t\treturn retval;\n\t}')
    elif name == 'syna_tcm2_core.c':
        # This driver contains no firmware updater. In particular there is
        # no initialized reflash work item to cancel during a warm restart.
        text = replace(text, '\tcancel_delayed_work_sync(&tcm->reflash_work);\n', '')
        text = replace(text, '\tinput_mt_init_slots(input_dev, tcm_dev->max_objects, INPUT_MT_DIRECT);',
                       '\tretval = input_mt_init_slots(input_dev, tcm_dev->max_objects, INPUT_MT_DIRECT);\n'
                       '\tif (retval < 0) {\n\t\tinput_free_device(input_dev);\n\t\treturn retval;\n\t}')
        text = replace(text, '\t\ttcm->firmware_max_x = tcm_dev->max_x;',
                       '\t\tif (!tcm_dev->max_x || !tcm_dev->max_y || !tcm_dev->max_objects ||\n'
                       '\t\t    tcm_dev->max_objects > MAX_NUM_OBJECTS)\n\t\t\treturn -EINVAL;\n'
                       '\t\ttcm->firmware_max_x = tcm_dev->max_x;')
        old = text[text.index('\tswitch (retval) {\n\tcase MODE_APPLICATION_FIRMWARE:'):
                   text.index('\tretval = syna_dev_request_irq(tcm);')]
        text = replace(text, old, '\tretval = syna_dev_set_up_app_fw(tcm);\n'
                       '\tif (retval < 0)\n\t\tgoto err_detect_dev;\n'
                       '\tretval = syna_dev_set_up_input_device(tcm);\n'
                       '\tif (retval < 0)\n\t\tgoto err_setup_input_dev;\n\n')
    else:
        raise ValueError('unexpected touch source')
    return text


def stage(linux, files):
    target = linux/reference.TOUCH
    for name in ('syna_tcm2.h', 'syna_tcm2_spi.c', 'syna_tcm2_core.c'):
        with (target/name).open('x') as out:
            out.write(driver(name, files[name]))
    with (target/'Makefile').open('a') as out:
        out.write('\nobj-y += syna_tcm2.o\nsyna_tcm2-y := syna_tcm2_core.o syna_tcm2_spi.o\n')


def check_tree(tree):
    def active(path, compatible=None):
        node = tree.node(path)
        require(node.enabled and (not compatible or compatible in node.strings('compatible')),
                'missing S3910 dependency '+path)
        return node

    def handle(path):
        value, = active(path).u32s('phandle')
        return value

    def pins(name, values, function='gpio'):
        path = GPIO+'/'+name+'-state'
        node = active(path)
        require(node.strings('pins') == tuple('gpio'+str(i) for i in values) and
                node.strings('function') == (function,), 'unexpected pin group '+path)
        return handle(path)

    gpio = handle(GPIO)
    smmu = handle('/soc@0/iommu@15000000')
    gcc = handle('/soc@0/clock-controller@100000')
    cx = handle('/soc@0/rsc@17a00000/power-controller')
    vdd = '/soc@0/rsc@17a00000/regulators-0/ldo4'
    qup = active(QUP, 'qcom,geni-se-qup')
    dma = active(DMA, 'qcom,sm8550-gpi-dma')
    spi = active(SPI, 'qcom,geni-spi')
    dev = active(PANEL, 'synaptics,tcm-spi-hbp')
    require(not tree.node('/soc@0/dma-controller@800000').enabled and
            not tree.node('/soc@0/geniqup@8c0000').enabled and
            [n.path for n in qup.children.values() if n.enabled] == [SPI] and
            [n.path for n in spi.children.values() if n.enabled] == [PANEL], 'unexpected QUP client')
    require(dma.u32s('iommus') == (smmu, 0xb6, 0) and qup.u32s('iommus') == (smmu, 0xa3, 0)
            and qup.u32s('clocks') == (gcc, 127, gcc, 128)
            and spi.u32s('reg') == (0, 0xa90000, 0, 0x4000)
            and spi.u32s('clocks') == (gcc, 101) and spi.u32s('power-domains') == (cx, 0)
            and spi.u32s('dmas') == (handle(DMA), 0, 4, 1, handle(DMA), 1, 4, 1)
            and spi.u32s('pinctrl-0') == (pins('qup-spi4-data-clk', (44, 45, 46), 'qup1_se4'),
                                           pins('qup-spi4-cs', (47,), 'qup1_se4')),
            'unexpected GENI SPI4 routing')
    require(dev.u32s('reg') == (0,) and dev.u32s('spi-max-frequency') == (19000000,)
            and dev.u32s('touchpanel,panel-coords') == (20224, 44480)
            and dev.u32s('touchpanel,tx-rx-num') == (17, 38)
            and dev.u32s('interrupt-parent') == (gpio,) and dev.u32s('interrupts') == (25, 0x2008)
            and dev.u32s('synaptics,irq-gpio') == (gpio, 25, 0x2008)
            and dev.u32s('synaptics,reset-gpio') == (gpio, 24, 0)
            and dev.u32s('synaptics,avdd-gpio') == (gpio, 10, 0)
            and dev.u32s('pinctrl-0') == (pins('ts_int_active', (25,)), pins('ts_reset_active', (24,)))
            and dev.u32s('pinctrl-1') == (pins('ts_int_suspend', (25,)), pins('ts_reset_suspend', (24,)))
            and dev.u32s('vdd-supply') == (handle(vdd),)
            and active(vdd).u32s('regulator-min-microvolt') ==
            active(vdd).u32s('regulator-max-microvolt') == (1800000,), 'wrong S3910 panel wiring')
