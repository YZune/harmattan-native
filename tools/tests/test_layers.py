"""Exercise shared code in a checkout with no board directories."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class SharedLayers(unittest.TestCase):
    def test_display_and_contacts_without_any_board(self):
        local = ROOT/'local/rust-1.100.1/bin/rustc'
        compiler = os.environ.get('FAJITA_RUSTC') or (local if local.is_file() else 'rustc')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for folder in ('adapters/display', 'adapters/input'):
                shutil.copytree(ROOT/folder, root/folder)
            # A third size with exact 2x scaling and margins on both sides.
            source = root/'panel.rs'
            source.write_text("""
#![forbid(unsafe_code)]
const PANEL_SIZE: (i32, i32) = (960, 1920);
#[path = "adapters/display/geometry.rs"]
pub mod geometry;
include!("adapters/input/mod.rs");
""")
            binary = root/'panel'
            subprocess.run([compiler, '--edition=2024', '--test', '-Dwarnings', source, '-o', binary],
                           cwd=root, check=True)
            subprocess.run([binary, '--quiet'], cwd=root, check=True, stdout=subprocess.PIPE)

    def test_checkout_without_any_board(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for folder in ('tools/host', 'core/pr13'):
                shutil.copytree(ROOT/folder, root/folder, ignore=shutil.ignore_patterns('__pycache__'))
            (root/'scripts').mkdir()
            script = root/'scripts/scratch.py'
            shutil.copyfile(ROOT/'scripts/scratch.py', script)
            probe = """
import importlib, pathlib, sys
root = pathlib.Path.cwd()
sys.path.insert(0, str(root))
for path in sorted(root.glob('*/*/*.py')):
    module = importlib.import_module('.'.join(path.relative_to(root).with_suffix('').parts))
    assert pathlib.Path(module.__file__) == path
from tools.host import host_work, newc
from core.pr13.retail import Retail
assert host_work.REGISTRY == root/'.harmattan-tmp'
tree = newc.Tree()
tree.file('bin/app', b'app', 0o755)
tree.file('etc/private', b'private')
tree.link('usr/bin/app', '/bin/app', relative=True)
archive, spans = tree.pack_with_spans({'etc/private'})
assert archive == tree.pack()
assert newc.unpack(archive) == tree.rows
(start, end), = spans
assert archive[start:end].startswith(b'070701')
assert archive[start+110:end].split(b'\\0', 1)[0] == b'etc/private'
assert tree.resolve('usr/bin/app') == b'app'
assert Retail.directory_command('/usr/lib') == 'ls -p "/usr/lib"'
"""
            subprocess.run([sys.executable, '-I', '-S', '-B', '-c', probe], cwd=root, check=True)
            subprocess.run([sys.executable, '-I', '-B', script, 'check'], cwd=root, check=True,
                           stdout=subprocess.PIPE)
