"""Test the safe Rust model and the worker's actual C ABI without a phone or SDK."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import toolchain
from adapters.graphics import gles_api


class GlesObjects(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def test_rust_model(self):
        out = self.work/'model'
        subprocess.run([toolchain.rustc(), '--edition=2024', '--test', '-Dwarnings', '-Copt-level=1',
                        toolchain.bridge.SRC/'gles/lib.rs', '-o', out], check=True, env=toolchain.gles_env(self.work))
        subprocess.run([out], check=True)

    def test_worker_abi(self):
        lib = toolchain.gles_library(self.work, target=None)
        gles_api.generate(self.work)
        for test in ('gles_objects', 'gles_protocol', 'screen_front', 'gles_surface'):
            with self.subTest(test=test):
                out = self.work/test
                subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-I', self.work,
                                SRC/'tests'/(test+'.c'), lib, '-o', out], check=True)
                subprocess.run([out], check=True)


if __name__ == '__main__':
    unittest.main()
