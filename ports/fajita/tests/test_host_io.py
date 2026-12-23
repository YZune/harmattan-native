"""Process counters are optional, local and independent of acceptance."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import host_io


class HostIO(unittest.TestCase):
    def test_default_does_not_sample_or_print(self):
        with patch.dict(os.environ, HARMATTAN_IO_STATS='0'), patch.object(host_io, 'sample') as sample, \
                contextlib.redirect_stderr(io.StringIO()) as log, host_io.measure('assemble'):
            pass
        sample.assert_not_called()
        self.assertEqual(log.getvalue(), '')

    def test_deltas_and_lifetime_peak(self):
        with patch.dict(os.environ, HARMATTAN_IO_STATS='1', PANEL_USB_ID='private-value'), \
                patch.object(host_io, 'sample', side_effect=[(100, 200, 300), (130, 211, 305)]), \
                contextlib.redirect_stderr(io.StringIO()) as log, host_io.measure('assemble'):
            pass
        self.assertNotIn('private-value', log.getvalue())
        row = json.loads(log.getvalue().removeprefix('Host I/O '))
        self.assertEqual((row['read_bytes'], row['write_bytes'], row['process_peak_bytes']), (30, 11, 305))

    def test_missing_counters_do_not_mask_a_failed_check(self):
        with patch.dict(os.environ, HARMATTAN_IO_STATS='1'), patch.object(host_io, 'counters', side_effect=OSError), \
                contextlib.redirect_stderr(io.StringIO()) as log, self.assertRaisesRegex(ValueError, 'bad input'):
            with host_io.measure('reference'):
                raise ValueError('bad input')
        self.assertIn('unavailable', log.getvalue())
        self.assertNotIn('bad input', log.getvalue())
