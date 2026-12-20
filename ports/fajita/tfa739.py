# SPDX-License-Identifier: GPL-2.0-only
"""Build the previously tested SDM845 TFA9894 codec against Linux 7.3."""
from pathlib import PurePosixPath

from image import require

DIRECTORY = 'sound/soc/codecs/tfa98xx-downstream'


def adapt(source):
    """Use descriptor GPIOs and current ASoC helpers. Keep only the two status readers."""
    text = source.decode()

    def section(start, end, replacement=''):
        nonlocal text
        first = text.index(start)
        last = text.index(end, first + len(start))
        text = text[:first] + replacement + text[last:]

    # speaker.h reads the actual driver state. Do not expose raw I/O, DSP
    # commands or calibration controls to userspace in this RAM build.
    section('/* OTC reporting', 'static ssize_t tfa98xx_dbgfs_dsp_state_get(')
    section('static ssize_t tfa98xx_dbgfs_dsp_state_set(', 'static ssize_t tfa98xx_dbgfs_fw_state_get(')
    section('static ssize_t tfa98xx_dbgfs_rpc_read(', 'static const struct file_operations tfa98xx_dbgfs_dsp_state_fops')
    section('static const struct file_operations tfa98xx_dbgfs_rpc_fops', 'static void tfa98xx_debug_init(')
    section('\tdebugfs_create_file("OTC",', '\tdebugfs_create_file("dsp-state",')
    section('\tdebugfs_create_file("rpc",', 'static void tfa98xx_debug_remove(', '}\n\n')
    section('static ssize_t tfa98xx_reg_write(', 'static int tfa98xx_i2c_probe(')
    section('\t/* Register the sysfs files for climax', '\tpr_info("%s Probe completed successfully!')
    section('\tdevice_remove_bin_file(&i2c->dev, &dev_attr_reg);', '#ifdef CONFIG_DEBUG_FS')
    text = text.replace('\t.write = tfa98xx_dbgfs_dsp_state_set,\n', '')
    for state in ('fw', 'dsp'):
        attr = f'debugfs_create_file("{state}-state", '
        text = text.replace(attr+'S_IRUGO | S_IWUGO,', attr+'0400,')

    # The 6T has an active-high reset line. Let devres release descriptors.
    section('\ttfa98xx->reset_gpio = of_get_named_gpio', '\tret = of_property_read_u32(np,"reset-polarity"',
            '''\ttfa98xx->reset_gpio = devm_gpiod_get_optional(dev, "reset", GPIOD_OUT_LOW);
\tif (IS_ERR(tfa98xx->reset_gpio))
\t\treturn PTR_ERR(tfa98xx->reset_gpio);
\ttfa98xx->irq_gpio = devm_gpiod_get_optional(dev, "irq", GPIOD_IN);
\tif (IS_ERR(tfa98xx->irq_gpio))
\t\treturn PTR_ERR(tfa98xx->irq_gpio);
''')
    section('\telse {\n\t\ttfa98xx->reset_gpio = -1;', '\t/* Power up! */')
    section('\tif (gpio_is_valid(tfa98xx->irq_gpio))\n\t\tdevm_gpiod_put', '\tmutex_lock(&tfa98xx_mutex);')
    for name in ('reset', 'irq'):
        pin = f'tfa98xx->{name}_gpio'
        text = text.replace(f'gpio_is_valid({pin})', pin).replace(pin+' = -1;', pin+' = NULL;')
    for old, new in (
        ('#include <linux/of_gpio.h>', '#include <linux/gpio/consumer.h>\n#include <linux/of.h>'),
        ('gpio_set_value_cansleep(', 'gpiod_set_value_cansleep('),
        ('gpio_to_irq(', 'gpiod_to_irq('),
        ('snd_soc_kcontrol_component(', 'snd_kcontrol_chip('),
        ('snd_soc_component_get_dapm(', 'snd_soc_component_to_dapm('),
    ):
        require(old in text, 'missing TFA9894 adaptation point '+old)
        text = text.replace(old, new)
    check_status(text)
    return text.encode()


def check_status(text):
    require(text.count('debugfs_create_file(') == 2 and 'device_create_bin_file(' not in text and
            'tfa98xx_dbgfs_dsp_state_set' not in text and all(
                f'debugfs_create_file("{state}-state", 0400,' in text and
                f'.read = tfa98xx_dbgfs_{state}_state_get,' in text for state in ('fw', 'dsp')),
            'unexpected TFA9894 status interface')


def prepare(archive, prefix, linux):
    """Read only the codec's C sources and headers from the verified old kernel."""
    dest = linux/DIRECTORY
    parent = PurePosixPath(prefix)/DIRECTORY
    files = {p.name: archive.extractfile(member).read() for member in archive if member.isfile()
             and (p := PurePosixPath(member.name)).parent == parent and p.suffix in ('.c', '.h')}
    require(len(files) == 36 and {p.name for p in dest.iterdir()} <= files.keys(),
            'unexpected TFA9894 source layout')
    files['tfa98xx.c'] = adapt(files['tfa98xx.c'])
    for name in ('reset', 'irq'):
        decl = f'int {name}_gpio;'.encode()
        require(files['tfa98xx.h'].count(decl) == 1, 'unexpected TFA9894 GPIO')
        files['tfa98xx.h'] = files['tfa98xx.h'].replace(decl, f'struct gpio_desc *{name}_gpio;'.encode())
    for name, data in files.items():
        (dest/name).write_bytes(data)
