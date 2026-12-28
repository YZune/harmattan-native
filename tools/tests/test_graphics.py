"""Keep the graphics recipes usable without a port and reject mixed worker profiles."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from adapters.graphics import bridge


class GraphicsProfiles(unittest.TestCase):
    def test_shared_checkout_generates_the_same_abi_without_ports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ('tools/host', 'adapters/graphics'):
                shutil.copytree(ROOT/folder, root/folder, ignore=shutil.ignore_patterns('__pycache__'))
            probe = """
import pathlib, sys
sys.path.insert(0, str(pathlib.Path.cwd()))
from adapters.graphics import bridge
for profile in bridge.Renderer:
    assert all(path.is_file() for path in bridge.sources(profile))
pathlib.Path('headers').mkdir()
bridge.gles_api.generate(pathlib.Path('headers'))
bridge.gles_env(pathlib.Path.cwd())
"""
            subprocess.run([sys.executable, '-I', '-S', '-B', '-c', probe], check=True, cwd=root)
            self.assertEqual((root/'gles_ops.rs').read_text(), bridge.gles_api.rust_ops())
            self.assertIn('OP_Swap,', (root/'headers/gles_ops.h').read_text())

    def test_ace_renderer_imports_without_fajita(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ('tools/host', 'adapters/graphics'):
                shutil.copytree(ROOT/folder, root/folder, ignore=shutil.ignore_patterns('__pycache__'))
            port = root/'ports/astonc'
            port.mkdir(parents=True)
            for name in ('renderer.py', 'gpu.py', 'softpipe.py'):
                shutil.copyfile(ROOT/'ports/astonc'/name, port/name)
            subprocess.run([sys.executable, '-I', '-S', '-B', '-c',
                            "import sys; sys.path.insert(0, 'ports/astonc'); import renderer"],
                           cwd=root, check=True)

    def test_client_roles_and_isolated_x11_headers(self):
        archive = Path('libfajita_egl.a')
        with self.assertRaises(ValueError):
            bridge.client_args(bridge.WORKER, archive, list)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in bridge.sources(bridge.Renderer.FD740):
                if path.suffix in ('.c', '.h', '.cpp'):
                    shutil.copyfile(path, root/path.name)
            bridge.gles_api.generate(root)
            for target, shim in [(bridge.ADAPTER, 'compositor-compat.c'),
                                 (bridge.APP_ADAPTER, 'app-gles-stubs.c')]:
                args = bridge.client_args(target, archive, lambda *names: names)
                self.assertEqual([x.name for x in args if isinstance(x, Path)],
                                 ['gles-client.c', 'egl-window.c', shim, archive.name])
                self.assertIn('-Wl,--exclude-libs='+archive.name+',--gc-sections', args)
                self.assertIn('-Wl,-soname,libGLESv2.so', args)
                self.assertEqual('-DFAJITA_APP_GL=1' in args, target == bridge.APP_ADAPTER)
                for lib in ('libXfixes.so.3', 'libXdamage.so.1'):
                    self.assertEqual(lib in args, target == bridge.ADAPTER)
            # Resolve quoted includes without a 6T tree or installed SDK headers.
            # -MM -MG reports missing dependencies, including nested ones.
            for name, flags in [('gles-client.c', ['-DMOTION_CHECK=1']),
                                ('egl-window.c', ['-DMOTION_CHECK=1']),
                                ('paint.cpp', ['-DWITH_MCOMPOSITOR=1']), ('raster.cpp', [])]:
                deps = subprocess.check_output(['cc', '-MM', '-MG', '-nostdinc', *flags, name],
                                               cwd=root, text=True)
                self.assertNotIn('touch.h', deps)
                self.assertNotIn('ports/', deps)
                if name == 'egl-window.c':
                    self.assertIn('motion_grid.h', deps)
                for token in deps.split():
                    if token.startswith(('gles_', 'egl_', 'motion_', 'card_', 'startup_', 'fd_rights')):
                        self.assertTrue((root/token).is_file(), token)

    def test_native_surface_selection_is_exclusive(self):
        for renderer in (bridge.Renderer.FD630, bridge.Renderer.FD740):
            self.assertEqual(renderer.surface, 'gbm')
            self.assertIn('libgbm.so.1', renderer.libraries)
            self.assertIn('-DGLES_GBM=1', renderer.flags())
            self.assertNotIn('-DSHARED_SCREEN=1', renderer.flags())
        self.assertIn('-DSHARED_SCREEN=1', bridge.Renderer.FD630.flags(shared=True))
        self.assertIn('-DGLES_PBUFFER=1', bridge.Renderer.SOFTPIPE.flags())
        for renderer in (bridge.Renderer.SOFTPIPE, bridge.Renderer.FD740):
            with self.assertRaises(ValueError):
                renderer.flags(shared=True)
            with self.assertRaises(ValueError):
                bridge.sources(renderer, shared=True)
            self.assertNotIn(bridge.SRC/'screen_x11.h', bridge.sources(renderer))
        self.assertIn(bridge.SRC/'screen_x11.h', bridge.sources(bridge.Renderer.FD630, shared=True))
        for defines, reason in [
            ([], 'Select exactly one'),
            (['-DGLES_GBM=1', '-DGLES_PBUFFER=1'], 'Select exactly one'),
            (['-DGLES_PBUFFER=1', '-DSHARED_SCREEN=1'], 'cannot export DMA-BUFs'),
        ]:
            result = subprocess.run(['cc', '-E', '-x', 'c', '-DGLES_RENDERER="softpipe"', *defines,
                                     bridge.SRC/'backend.h'], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(reason, result.stderr)

    def test_renderer_surface_and_dependencies_must_agree(self):
        header = b'\x7fELF\x02\x01\x01' + bytes(9) + b'\x02\0\xb7\0'
        banner = b'GLES renderer=FD740 size=%dx%d pixel=ok\n'
        gpu = header + banner + b'FAJITA_RENDER_FD\0'
        cpu = header + banner.replace(b'FD740', b'softpipe')
        base = ('(NEEDED) [libc.musl-aarch64.so.1]\n(NEEDED) [libEGL.so.1]\n'
                '(NEEDED) [libGLESv2.so.2]\n UND eglSwapBuffers\n UND glReadPixels\n UND glGetString\n')
        hw = (base + '(NEEDED) [libgbm.so.1]\n UND eglCreatePlatformWindowSurface\n'
              ' UND gbm_surface_create\n UND gbm_surface_destroy\n UND gbm_surface_lock_front_buffer\n'
              ' UND gbm_surface_release_buffer\n')
        sw = base + ' UND eglCreatePbufferSurface\n'
        bridge.check_worker(gpu, bridge.Renderer.FD740, hw)
        bridge.check_worker(cpu, bridge.Renderer.SOFTPIPE, sw)
        for data, profile, report in (
            (gpu, bridge.Renderer.FD630, hw),
            (gpu + b'FAJITA_SCREEN_RENDER', bridge.Renderer.FD740, hw),
            (cpu, bridge.Renderer.FD740, sw),
            (gpu, bridge.Renderer.FD740, hw + ' UND eglCreatePbufferSurface\n'),
            (gpu, bridge.Renderer.FD740, hw.replace('gbm_surface_release_buffer', 'other')),
            (gpu, bridge.Renderer.FD740, hw.replace('libgbm.so.1', 'other')),
            (gpu.replace(b'FD740', b'FD740-extra'), bridge.Renderer.FD740, hw),
            (cpu + b'FAJITA_RENDER_FD\0', bridge.Renderer.SOFTPIPE, sw),
            (cpu, bridge.Renderer.SOFTPIPE, sw + ' UND gbm_surface_create\n'),
            (cpu[1:], bridge.Renderer.SOFTPIPE, sw),
        ):
            with self.subTest(renderer=profile), self.assertRaises(ValueError):
                bridge.check_worker(data, profile, report)
