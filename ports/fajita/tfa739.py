# SPDX-License-Identifier: GPL-2.0-only
"""Check the adapted SDM845 TFA9894 codec status interface."""

from image import require

DIRECTORY = 'sound/soc/codecs/tfa98xx-downstream'


def check_status(text):
    require(text.count('debugfs_create_file(') == 2 and 'device_create_bin_file(' not in text and
            'tfa98xx_dbgfs_dsp_state_set' not in text and all(
                f'debugfs_create_file("{state}-state", 0400,' in text and
                f'.read = tfa98xx_dbgfs_{state}_state_get,' in text for state in ('fw', 'dsp')),
            'unexpected TFA9894 status interface')
