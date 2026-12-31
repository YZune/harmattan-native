"""Compile and run the Rust aegis-exec argument/user-mapping unit tests."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import toolchain


class AegisExecTests(unittest.TestCase):
    @unittest.skipIf(sys.platform == 'win32', 'requires Unix processes and local sockets')
    def test_session_relay_processes_and_retail_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            lib = toolchain.rust_library(root, 'aegis_exec', target=None)
            binary = root/'activation'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2',
                            Path(__file__).with_name('aegis_activation.c'), lib, '-o', binary], check=True)
            subprocess.run([binary], cwd=root, check=True, timeout=10)

    def test_rust_unit_tests(self):
        source = Path(toolchain.SRC)/'aegis_exec'/'lib.rs'
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder)/'aegis_exec_tests'
            subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test',
                            source, '-o', binary], check=True)
            subprocess.run([binary], check=True, capture_output=True)


if __name__ == '__main__':
    unittest.main()
