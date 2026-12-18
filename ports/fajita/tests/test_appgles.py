import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import appgles
import compositor
import gles_api
import probes
import retail_ui


class AppGLTests(unittest.TestCase):
    def test_appgl_page_pin_and_flow(self):
        self.assertEqual(set(appgles.PAGES), set(appgles.APPGL_SHOTS))
        page = bytes(480*854*3)
        with self.assertRaises(ValueError):
            appgles.check_frame('appgl', page)
        text = ('PROCESS AppGLTest /bin/appgl-test pid=41 QtGui=0 libGLESv2.so=1 emulation=0\n'
                'OWNER AppGLTest pid=41 uid=1000 gid=1000\n'
                'WM appgl=appgl pid=41\n'
                'APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24\n'
                'APPGLAPP APPGLTEST extensions=ok egl=0 gles=0 image=0 core=1\n'
                'APPGLAPP APPGLTEST uniform=ok\n'
                'APPGLAPP APPGLTEST buffers=ok\n'
                'APPGLAPP APPGLTEST lifecycle=ok\n'
                'APPGLHUB APPGLES hub=1\n'
                'APPGLHUB APPGLES worker=50 app=41\n'
                'APPGLHUB APPGLES start worker=50 app=41\n'
                'APPGLHUB GLES texture_image=1\n'
                'APPGLHUB GLES linear=1 bgra=1\n'
                'APPGLHUB GLES renderer=FD630 size=854x480 pixel=ok\n'
                'APPGLHUB GLES swaps=1 draws=2 uploads=2 programs=1 errors=0\n'
                'APPGLHUB GLES swaps=2 draws=12 uploads=2 programs=2 errors=0\n'
                'APPGLHUB APPGLES disconnect worker=50 app=41\n'
                'APPGLHUB APPGLES exit worker=50 app=41 status=0\n')
        self.assertEqual(appgles.check_flow(text), dict(appgl=41))
        for old, new in (
                ('OWNER AppGLTest pid=41', 'OWNER AppGLTest pid=42'),
                ('pid=41 QtGui=0', 'pid=52 QtGui=0'),
                ('/bin/appgl-test', '/bin/other'),
                ('WM appgl=appgl pid=41', 'WM appgl=appgl pid=52'),
                ('result=ok width=854', 'result=ok width=480'),
                ('renderer=FD630', 'renderer=SW'),
                ('programs=1 errors=0', 'programs=1 errors=1'),
                ('APPGLAPP APPGLTEST uniform=ok\n', 'APPGLAPP APPGLTEST uniform=fail\n'),
                ('APPGLAPP APPGLTEST buffers=ok\n', ''),
                ('APPGLAPP APPGLTEST lifecycle=ok\n', 'APPGLAPP APPGLTEST lifecycle=failed\n'),
                ('APPGLAPP APPGLTEST extensions=ok egl=0 gles=0 image=0 core=1', 'APPGLAPP APPGLTEST extensions=ok egl=1 gles=0 image=0 core=1'),
                ('APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24\n',
                 ''),
                ('worker=50 app=41\nAPPGLHUB APPGLES start', 'worker=51 app=41\nAPPGLHUB APPGLES start'),
                ('APPGLES start worker=50 app=41', 'APPGLES start worker=50 app=42'),
                ('APPGLES exit worker=50 app=41 status=0', 'APPGLES exit worker=50 app=41 status=1'),
                ('APPGLHUB APPGLES worker=50 app=41\n', ''),
                ('programs=1 errors=0', 'programs=3 errors=0'),
                ('programs=2 errors=0', 'programs=2 errors=1'),
                ('APPGLHUB APPGLES disconnect worker=50 app=41\n', ''),
                ('APPGLHUB APPGLES hub=1\n', 'APPGLHUB APPGLES hub=1\nAPPGLHUB APPGLES hub=1\n')):
            with self.subTest(change=old):
                with self.assertRaises(ValueError):
                    appgles.check_flow(text.replace(old, new, 1))
        for line in ('PROCESS AppGLTest /bin/appgl-test pid=41 QtGui=0 libGLESv2.so=1 emulation=0\n',
                     'APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24\n',
                     'APPGLHUB APPGLES hub=1\n',
                     'APPGLHUB GLES swaps=1 draws=2 uploads=2 programs=1 errors=0\n'
                     'APPGLHUB GLES swaps=2 draws=12 uploads=2 programs=2 errors=0\n',
                     'APPGLHUB APPGLES disconnect worker=50 app=41\n',
                     'APPGLHUB APPGLES exit worker=50 app=41 status=0\n'):
            with self.subTest(missing=line), self.assertRaises(ValueError):
                appgles.check_flow(text.replace(line, ''))
        for extra in ('APPGLHUB GLES failed=2 egl=12288 errno=2\n',
                      'APPGLHUB GLES error=1282 swap=2\n',
                      'APPGLHUB GLES rejected=12 bytes=40\n',
                      'APPGLHUB APPGLES reject peer errno=1\n',
                      'APPGLHUB APPGLES listen errno=98\n',
                      'APPGLHUB APPGLES exit worker=50 app=41 status=1\n',
                      'EXIT app-gles-hub=1\n',
                      'APPGLHUB APPGLES worker=51 app=41\n'):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                appgles.check_flow(text+extra)

    def test_gles_api_covers_application_entry_points(self):
        with tempfile.TemporaryDirectory() as tmp:
            gles_api.generate(tmp)
            client = (Path(tmp)/'gles_client.h').read_text()
            dispatch = (Path(tmp)/'gles_dispatch.h').read_text()
            ops = (Path(tmp)/'gles_ops.h').read_text()
        source = (Path(__file__).resolve().parents[1]/'gles-client.c').read_text()
        worker = (Path(__file__).resolve().parents[1]/'gles-worker.c').read_text()
        for name in ('glGetActiveUniform', 'glGetActiveAttrib', 'glGetAttachedShaders',
                     'glGetBooleanv', 'glGetFloatv', 'glGetUniformfv', 'glGetUniformiv',
                     'glGetVertexAttribfv', 'glGetVertexAttribiv', 'glGetTexParameterfv',
                     'glGetFramebufferAttachmentParameteriv', 'glGetShaderPrecisionFormat',
                     'glCompressedTexSubImage2D', 'glShaderBinary', 'glValidateProgram',
                     'glCullFace', 'glFrontFace', 'glDepthRangef', 'glPolygonOffset',
                     'glSampleCoverage', 'glStencilFuncSeparate', 'glStencilMaskSeparate',
                     'glIsBuffer', 'glIsFramebuffer', 'glIsProgram', 'glIsRenderbuffer',
                     'glIsShader', 'glUniform2i', 'glUniform4iv', 'glVertexAttrib4f'):
            op = 'OP_'+name[2:]
            self.assertIn(op, ops)
            self.assertTrue(name in client or name in source, name)
        for op in ('OP_IsBuffer', 'OP_GetActiveUniform', 'OP_GetUniformfv',
                   'OP_GetFramebufferAttachmentParameteriv', 'OP_ShaderBinary'):
            self.assertIn(op, ops)
            self.assertTrue(('case '+op+':') in dispatch or ('case '+op+':') in worker)

    def test_app_adapter_declares_only_implemented_extensions(self):
        exports = {'eglQueryString', 'eglGetProcAddress', 'eglCreateWindowSurface',
                   'eglCreatePbufferSurface', 'eglDestroySurface', 'eglMakeCurrent',
                   'eglCreateContext', 'eglDestroyContext', 'eglTerminate',
                   'eglGetCurrentContext', 'eglGetCurrentSurface', 'eglReleaseThread', 'eglSwapBuffers'}
        elf = b'\x7fELF\x01' + b'fajita-app-gles.sock'
        compositor.verify_app_adapter(elf, exports)
        for bad in (b'', b'\x7fELF\x01', b'\x7fELF\x02fajita-app-gles.sock',
                    elf + b'EGL_KHR_image', elf + b'GL_OES_EGL_image'):
            with self.subTest(adapter=bad), self.assertRaises(ValueError):
                compositor.verify_app_adapter(bad, exports)
        for name in ('eglCreateImageKHR', 'eglDestroyImageKHR', 'glEGLImageTargetTexture2DOES'):
            with self.subTest(exported=name), self.assertRaises(ValueError):
                compositor.verify_app_adapter(elf, exports | {name})
        for name in exports:
            with self.subTest(missing=name), self.assertRaises(ValueError):
                compositor.verify_app_adapter(elf, exports - {name})
        with tempfile.TemporaryDirectory() as tmp:
            gles_api.generate(tmp)
            server = (Path(tmp)/'gles_dispatch.h').read_text()
            client = (Path(tmp)/'gles_client.h').read_text()
        self.assertIn('forget_buffers(a[0]', server)
        self.assertIn('deleted_buffers(n, v)', client)

    def test_uniform_element_semantics(self):
        text = (Path(__file__).resolve().parents[1]/'uniform_query.h').read_text()
        self.assertIn('uniform_element', text)
        import subprocess, tempfile as tf
        source = r"""
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "uniform_query.h"
static int lookup(void *ctx, const char *name) {
    const char *const *table = ctx;
    for (int i = 0; table[i]; i += 2)
        if (!strcmp(table[i], name))
            return atoi(table[i+1]);
    return -1;
}
int main(void) {
    const char *table[] = {
        "u", "3", "v", "7", "b", "8", "one[0]", "9",
        "arr[0]", "10", "arr[1]", "11", "arr[2]", "12",
        "varr[0]", "20", "varr[1]", "21",
        "m[0]", "30", "mat[0]", "34", "mat[1]", "38",
        "scalar", "50", "scalar[0]", "50", NULL };
    assert(uniform_element("u", 1, 0x1406, 3, lookup, table) == 1);
    assert(uniform_element("u", 1, 0x1406, 4, lookup, table) == 0);
    assert(uniform_element("v", 1, 0x8b52, 7, lookup, table) == 4);
    assert(uniform_element("b", 1, 0x8b56, 8, lookup, table) == 1);
    assert(uniform_element("one[0]", 1, 0x1406, 9, lookup, table) == 1);
    assert(uniform_element("arr[0]", 3, 0x1406, 10, lookup, table) == 1);
    assert(uniform_element("arr[0]", 3, 0x1406, 11, lookup, table) == 1);
    assert(uniform_element("arr[0]", 3, 0x1406, 12, lookup, table) == 1);
    assert(uniform_element("arr[0]", 3, 0x1406, 13, lookup, table) == 0);
    assert(uniform_element("varr[0]", 2, 0x8b52, 20, lookup, table) == 4);
    assert(uniform_element("varr[0]", 2, 0x8b52, 21, lookup, table) == 4);
    assert(uniform_element("m[0]", 1, 0x8b5a, 30, lookup, table) == 4);
    assert(uniform_element("mat[0]", 2, 0x8b5c, 30, lookup, table) == 0);
    assert(uniform_element("mat[0]", 2, 0x8b5c, 38, lookup, table) == 16);
    assert(uniform_element("mat[0]", 2, 0x8b5c, 34, lookup, table) == 16);
    assert(uniform_element("mat[0]", 2, 0x8b5c, 35, lookup, table) == 0);
    assert(uniform_element("scalar", 1, 0x1406, 50, lookup, table) == 1);
    assert(uniform_element("scalar", 1, 0x1406, -1, lookup, table) == 0);
    assert(uniform_element("missing", 1, 0x1406, 1, lookup, table) == 0);
    assert(uniform_element("u", 1, 0x9999, 3, lookup, table) == 0);
    assert(uniform_element("u", 1, 0x1406, 0x7fffffff, lookup, table) == 0);
    return 0;
}
"""
        with tf.TemporaryDirectory() as tmp:
            src = Path(tmp)/'t.c'; src.write_text(source)
            subprocess.run([__import__('os').environ.get('CC','cc'), '-std=c11', '-Wall', '-Wextra',
                            '-Werror', '-I', str(Path(__file__).resolve().parents[1]), str(src),
                            '-o', str(Path(tmp)/'t')], check=True)
            subprocess.run([str(Path(tmp)/'t')], check=True)

    def test_appgl_probe_isolation(self):
        self.assertIn('appgl', retail_ui.PROBES)
        self.assertEqual(probes.CASES['appgl'][3], ())
        self.assertEqual(probes.APPGL_ROLES, {'appgl': 'appgl-test'})
        self.assertEqual(retail_ui.CLASSES['appgl-test'], 'appgl-test/Appgl-test')


if __name__ == '__main__':
    unittest.main()
