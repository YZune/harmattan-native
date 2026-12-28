"""Test ARM32 EGL and GLES client state and the C ABI without a phone or SDK."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import toolchain


class EglObjects(unittest.TestCase):
    def test_rust_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'model'
            subprocess.run([toolchain.rustc(), '--edition=2024', '--test', '-Dwarnings', '-Copt-level=1',
                            toolchain.bridge.SRC/'egl/lib.rs', '-o', out], check=True)
            subprocess.run([out], check=True)

    def test_client_abi(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = toolchain.rust_library(Path(tmp), 'egl', target=None)
            for header in ('dixstruct', 'extnsionst', 'windowstr', 'damage', 'picturestr'):
                (Path(tmp)/(header+'.h')).touch()
            for name in ('egl_objects', 'gles_arrays', 'gles_transfer', 'gles_transport', 'screen'):
                with self.subTest(name=name):
                    out = Path(tmp)/name
                    subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-I', tmp,
                                    SRC/'tests'/f'{name}.c', lib, '-o', out], check=True)
                    subprocess.run([out], check=True)


if __name__ == '__main__':
    unittest.main()
