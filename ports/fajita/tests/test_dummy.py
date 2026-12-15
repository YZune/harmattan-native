"""Source-only checks for the experimental PR1.3 display module."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import build_dummy


class DummyDriver(unittest.TestCase):
    def test_one_shot_and_screen_teardown(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # The test fixture supplies the Xorg types and callbacks.
            for name in ('globals.h', 'randrstr.h'):
                (work/name).touch()
            exe = work/'dummy'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-I', work,
                            SRC/'tests/dummy_randr.c', '-o', exe], check=True)
            subprocess.run([exe], check=True)

    def test_source_must_have_one_initialization_and_one_teardown(self):
        source = '''#include "dummy.h"
i = xf86ValidateModes();
DUMMYDGAInit(pScreen);
    if (serverGeneration == 1) {
        xf86ShowUnusedOptions(pScrn->scrnIndex, pScrn->options);
    }
    pScrn->vtSema = FALSE;'''
        changed = build_dummy.adapt(source)
        self.assertIn('}\n    dummy_schedule_randr(pScreen);', changed)
        self.assertIn('dummy_cancel_randr(pScreen);\n    pScrn->vtSema', changed)
        self.assertIn('pScrn->xInc = 1;', changed)
        self.assertNotIn('DUMMYDGAInit', changed)
        for bad in (source.replace('xf86ShowUnusedOptions', 'changed'),
                    source+'\npScrn->vtSema = FALSE;', changed):
            with self.assertRaisesRegex(ValueError, 'unexpected dummy driver source'):
                build_dummy.adapt(bad)
