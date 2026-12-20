"""Test the safe Rust model and the worker's actual C ABI without a phone or SDK."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import toolchain


class GlesObjects(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def test_rust_model(self):
        out = self.work/'model'
        subprocess.run([toolchain.rustc(), '--edition=2024', '--test', '-Dwarnings', '-Copt-level=1',
                        SRC/'gles/lib.rs', '-o', out], check=True)
        subprocess.run([out], check=True)

    def test_worker_abi(self):
        out = self.work/'abi'
        lib = toolchain.gles_library(self.work, target=None)
        subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', SRC/'tests/gles_objects.c',
                        lib, '-o', out], check=True)
        subprocess.run([out], check=True)


if __name__ == '__main__':
    unittest.main()
