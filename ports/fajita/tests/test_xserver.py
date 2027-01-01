"""Keep the desktop on the original XInput path even across packaging changes."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

import build_dummy
import llvm739
from image import Tree, sha
import xserver as x


class DesktopInput(unittest.TestCase):
    def test_overlay_server_uses_the_original_xomap_logfile(self):
        # Compile the actual server call for both mount layouts. Replace
        # exec with an argv capture so the host never launches the server.
        source = (SRC/'desktop_jobs.h').read_text()
        start = source.index('execl(', source.index('pass_screen_fds(path);'))
        command = source[start:source.index(';', start)+1]
        code = '''
#include <stdio.h>
#define execl(file, ...) const char *args[] = {file, __VA_ARGS__}
int main(void) {
    const char *path = "/usr/bin/Xorg";
    '''+command+'''
    for (int i = 0; args[i]; i++) puts(args[i]);
}
'''
        common = ['/usr/bin/Xorg', '/usr/bin/Xorg', ':0', '-dpi', '254', '+bs', '-noreset', '-nocursor']
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp)/'xorg-argv'
            for flags, log in (([], []), (['-DPR13_OVERLAY=1'], ['-logfile', '/tmp/Xorg.0.log'])):
                subprocess.run(['cc', '-Wall', '-Werror', *flags, '-x', 'c', '-', '-o', binary],
                               input=code, text=True, check=True)
                output = subprocess.check_output([binary], text=True)
                self.assertEqual(output.splitlines(), common+log+['-fp', 'built-ins', '-sigstop'])

    def setUp(self):
        self.tree = Tree()
        self.late = {x.SERVER: b'PR1.3 Xorg'}
        sources = {x.SERVER: dict(source='/'+x.SERVER, sha256=sha(self.late[x.SERVER]))}
        modules = {}
        for name in x.ORIGINALS:
            self.tree.file(name, name.encode(), 0o755)
            modules[name] = sha(self.tree.resolve(name))
            sources[name] = dict(source='/'+name, sha256=modules[name])
        self.meta = dict(sources=sources, single_pointer=False, touch_context=False,
                         kernel_sha256=llvm739.OFFLINE['vmlinuz'])
        self.tree.file('init', b'/usr/bin/Xorg /dev/input/pr13-touch /uinput.ko MInputContext')
        self.tree.file('bin/xbridge', b'XORG release= XInputExtension XTestGrabControl')
        self.tree.file('usr/lib/fajita-gl/libGLESv2.so', b'EGL')
        self.tree.file(x.DRIVER, b'DDX', 0o755)
        self.tree.file(x.CONFIG, (SRC/'xorg.conf').read_bytes())
        self.enterContext(patch.object(x, 'ORIGINALS', modules))
        self.enterContext(patch.object(x, 'LATE', {x.SERVER: sources[x.SERVER]}))
        self.enterContext(patch.object(build_dummy, 'MODULE', sha(b'DDX')))

    def test_shared_driver_and_endpoints_must_match(self):
        meta = self.meta | dict(screen_dma=1)
        with self.assertRaisesRegex(ValueError, 'driver'):
            x.verify(self.tree, meta, self.late)
        self.enterContext(patch.object(build_dummy, 'SHARED_MODULE', sha(b'DDX')))
        with self.assertRaisesRegex(ValueError, 'transport'):
            x.verify(self.tree, meta, self.late)
        endpoints = {'init': b'FAJITA_SCREEN_RENDER FAJITA_SCREEN_SCAN FAJITA_SCREEN_RASTER',
                     'bin/xbridge': b'FAJITA-SCREEN GPU dma published= vkGetMemoryFdPropertiesKHR vkGetSemaphoreFdKHR',
                     'usr/lib/fajita-gl/libGLESv2.so': b'FAJITA-SCREEN',
                     'bin/gles-worker': b'FAJITA_SCREEN_RENDER'}
        self.tree.file('bin/gles-worker', b'GLES')
        for name, codes in endpoints.items():
            self.tree.file(name, self.tree.rows.pop(name).data + b' ' + codes)
        x.verify(self.tree, meta, self.late)
        with self.assertRaisesRegex(ValueError, 'transport'):
            x.verify(self.tree, self.meta, self.late)
        for name, codes in endpoints.items():
            saved = self.tree.rows.pop(name)
            self.tree.file(name, saved.data.replace(codes, b''))
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'transport'):
                x.verify(self.tree, meta, self.late)
            self.tree.rows[name] = saved

    def test_archived_driver_and_current_kernel_cannot_be_mixed(self):
        old = {k: v for k, v in self.meta.items() if k != 'kernel_sha256'}
        with self.assertRaisesRegex(ValueError, 'driver'):
            x.verify(self.tree, old, self.late)
        self.tree.rows.pop(x.DRIVER)
        self.tree.file(x.DRIVER, b'old', 0o755)
        with patch.object(build_dummy, 'ARCHIVED_MODULE', sha(b'old')):
            x.verify(self.tree, old, self.late)
            with self.assertRaisesRegex(ValueError, 'driver'):
                x.verify(self.tree, self.meta, self.late)

    def test_originals_and_display(self):
        x.verify(self.tree, self.meta, self.late)
        for name in (x.CONFIG, x.DRIVER, *x.ORIGINALS):
            before = self.tree.rows.pop(name)
            self.tree.file(name, b'other', 0o755)
            with self.subTest(name=name), self.assertRaises(ValueError):
                x.verify(self.tree, self.meta, self.late)
            self.tree.rows[name] = before
        for changes in (dict(touch_context=True), dict(single_pointer=True)):
            with self.assertRaises(ValueError):
                x.verify(self.tree, self.meta | changes, self.late)
        with self.assertRaises(ValueError):
            x.verify(self.tree, self.meta, {x.SERVER: b'wrong'})

    def test_no_second_input_path(self):
        for name, token in (('init', b'FajitaTouch'), ('init', b'/meegotouch/inputmethods/multitouch/enabled'),
                            ('bin/xbridge', b'XShapeCombineShape'), ('bin/xbridge', b'XShapeSelectInput'),
                            ('bin/xbridge', b'XTestFakeMotionEvent'), ('bin/xbridge', b'XTestFakeButtonEvent'),
                            ('usr/lib/fajita-gl/libGLESv2.so', b'XISelectEvents'),
                            ('usr/lib/fajita-gl/libGLESv2.so', b'XGrabServer'),
                            ('usr/lib/fajita-gl/libGLESv2.so', b'XUngrabServer')):
            before = self.tree.rows.pop(name)
            self.tree.file(name, before.data+token)
            with self.subTest(token=token), self.assertRaises(ValueError):
                x.verify(self.tree, self.meta, self.late)
            self.tree.rows[name] = before
        for name in ('usr/bin/Xvfb', 'usr/lib/qt4/plugins/inputmethods/libfajitatouch.so',
                     x.BASE+'input/other.so'):
            self.tree.file(name, b'other')
            with self.subTest(name=name), self.assertRaises(ValueError):
                x.verify(self.tree, self.meta, self.late)
            del self.tree.rows[name]
