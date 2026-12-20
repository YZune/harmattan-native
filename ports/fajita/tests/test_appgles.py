import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import appgles
import compositor
import gles_api
import probes
import retail_ui


class AppGLTests(unittest.TestCase):
    @staticmethod
    def flow_text():
        lines = [
            'PROCESS AppGLTest /bin/appgl-test pid=41 QtGui=0 libGLESv2.so=1 emulation=0',
            'OWNER AppGLTest pid=41 uid=1000 gid=1000',
            'WM appgl=appgl pid=41',
            'APPGLAPP EGL surface=854x480 depth=24',
            'APPGLAPP EGL shared_swap=1',
            'APPGLAPP APPGLTEST extensions=ok egl=0 gles=0 image=0 core=1',
            'APPGLAPP APPGLTEST uniform_locations scalar=0 vec=1 ivec=2 arr=3 varr=6 m2=8 marr=9 flag=11',
            'APPGLAPP APPGLTEST uniform=ok',
            'APPGLAPP APPGLTEST buffers=ok',
            'APPGLAPP APPGLTEST lifecycle=ok',
            'APPGLAPP APPGLTEST contexts=ok',
            'APPGLAPP APPGLTEST alloc_recovery=ok',
            'APPGLAPP APPGLTEST object_gc=ok tex=0/0/0 rb=0/0/0 fbo=0/0/0 '
            'peaks=16/16/16 tex_us=1000/1100 rb_us=900/950 fbo_us=1200/1250',
            'APPGLAPP APPGLTEST pbuffer_destroy_fail=ok',
            'APPGLAPP APPGLTEST surfaces=ok',
            'APPGLAPP APPGLTEST hub=ok clients=61,62',
            'APPGLAPP APPGLTEST reinit=ok rounds=2',
            'APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24',
            'EGLIMG EGLIMGTEST result=ok same=1 shared=1 cross=1 no_current=1 invalid=1 slots=63 restore=1',
            'APPGLHUB APPGLES hub=1',
        ]
        def worker(pid, app, counters, swaps=0, draws=0, uploads=0, programs=0):
            rows = [
                f'APPGLHUB APPGLES worker={pid} app={app}',
                f'APPGLHUB APPGLES start worker={pid} app={app}',
                f'APPGLHUB GLES worker={pid} texture_image=1',
                f'APPGLHUB GLES worker={pid} linear=1 bgra=1',
                f'APPGLHUB GLES worker={pid} renderer=FD630 size=854x480 pixel=ok',
            ]
            for sw, dr, up, pr in counters:
                rows.append(f'APPGLHUB GLES worker={pid} swaps={sw} draws={dr} '
                            f'uploads={up} programs={pr} errors=0')
            rows += [
                f'APPGLHUB GLES worker={pid} swaps={swaps} draws={draws} uploads={uploads} '
                f'programs={programs} errors=0 final=1',
                f'APPGLHUB APPGLES disconnect worker={pid} app={app}',
                f'APPGLHUB APPGLES exit worker={pid} app={app} status=0',
            ]
            return rows
        lines += worker(50, 41, [(1, 2, 2, 1), (2, 23, 2, 8), (3, 25, 2, 8),
                                 (10, 29, 2, 8)], swaps=20, draws=75, uploads=6, programs=16)
        lines += worker(51, 61, [(1, 0, 0, 0)], swaps=1)
        lines += worker(52, 62, [(1, 0, 0, 0)], swaps=1)
        lines += worker(53, 41, [], swaps=0, programs=1)
        lines += worker(54, 41, [], swaps=0, programs=1)
        lines += worker(55, 41, [(1, 2, 2, 1)], swaps=1, draws=2, uploads=2, programs=1)
        return '\n'.join(lines) + '\n'

    def test_appgl_page_pin_and_flow(self):
        self.assertEqual(set(appgles.PAGES), set(appgles.APPGL_SHOTS))
        page = bytes(480*854*3)
        with self.assertRaises(ValueError):
            appgles.check_frame('appgl', page)
        text = self.flow_text()
        self.assertEqual(appgles.check_flow(text), dict(appgl=41))
        # The review's counterexamples must all fail.
        bad_appended_failure = text.replace(
            'APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24\n',
            'APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24\n'
            'APPGLAPP APPGLTEST result=failed stage=19\n')
        bad_extra_result = text.replace(
            'APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24\n',
            'APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24\n'
            'APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24\n')
        bad_second_swap = text.replace(
            'APPGLHUB GLES worker=50 swaps=2 draws=23 uploads=2 programs=8 errors=0\n', '')
        bad_third_swap = text.replace(
            'APPGLHUB GLES worker=50 swaps=3 draws=25 uploads=2 programs=8 errors=0\n', '')
        bad_zero_uploads = '\n'.join(
            line.replace('uploads=2 ', 'uploads=0 ').replace('uploads=2\n', 'uploads=0\n')
            if line.startswith('APPGLHUB GLES worker=50') else line
            for line in text.splitlines()) + '\n'
        bad_final_uploads = text.replace(
            'APPGLHUB GLES worker=55 swaps=1 draws=2 uploads=2 programs=1 errors=0 final=1',
            'APPGLHUB GLES worker=55 swaps=1 draws=2 uploads=0 programs=1 errors=0 final=1')
        cases = (
            bad_appended_failure, bad_extra_result, bad_second_swap, bad_third_swap,
            bad_zero_uploads, bad_final_uploads,
            text.replace('APPGLAPP APPGLTEST buffers=ok\n', ''),
            text.replace('APPGLAPP APPGLTEST surfaces=ok\n', 'APPGLAPP APPGLTEST surfaces=failed\n'),
            text.replace('APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24\n', ''),
            text.replace('APPGLHUB APPGLES disconnect worker=50 app=41\n', ''),
            text.replace('APPGLHUB APPGLES exit worker=55 app=41 status=0\n', ''),
            text.replace('APPGLHUB APPGLES exit worker=55 app=41 status=0\n',
                         'APPGLHUB APPGLES exit worker=55 app=41 status=1\n'),
            text.replace('APPGLHUB APPGLES worker=52 app=62\n', ''),
            text.replace('APPGLHUB APPGLES exit worker=51 app=61 status=0\n', '')
                .replace('APPGLHUB APPGLES start worker=53 app=41\n',
                         'APPGLHUB APPGLES start worker=53 app=41\n'
                         'APPGLHUB APPGLES exit worker=51 app=61 status=0\n'),
            text.replace('APPGLHUB APPGLES start worker=53 app=41\n', ''),
            text.replace('APPGLHUB GLES worker=54 texture_image=1\n', ''),
            text.replace('APPGLHUB GLES worker=50 swaps=1 draws=2 uploads=2 programs=1 errors=0\n',
                         'APPGLHUB GLES worker=50 swaps=5 draws=2 uploads=2 programs=1 errors=0\n'),
            text.replace('APPGLHUB GLES worker=50 swaps=10 draws=29 uploads=2 programs=8 errors=0\n',
                         'APPGLHUB GLES worker=50 swaps=10 draws=29 uploads=2 programs=8 errors=0\n'
                         'APPGLHUB GLES worker=50 swaps=11 draws=29 uploads=2 programs=8 errors=0\n'),
            text.replace('APPGLHUB GLES worker=50 swaps=10 draws=29 uploads=2 programs=8 errors=0\n', '')
                .replace('APPGLHUB GLES worker=50 swaps=20 draws=75 uploads=6 programs=16 errors=0 final=1\n',
                         'APPGLHUB GLES worker=50 swaps=4 draws=21 uploads=2 programs=7 errors=0 final=1\n'),
            text.replace('APPGLAPP APPGLTEST alloc_recovery=ok\n', ''),
            text.replace('APPGLAPP APPGLTEST pbuffer_destroy_fail=ok\n', ''),
            text.replace('tex=0/0/0 rb=0/0/0 fbo=0/0/0', 'tex=0/1/16 rb=0/0/0 fbo=0/0/0'),
            text.replace('peaks=16/16/16', 'peaks=32/16/16'),
            text.replace('peaks=16/16/16', 'peaks=0/16/16'),
            text.replace('EGLIMG EGLIMGTEST result=ok same=1 shared=1 cross=1 no_current=1 invalid=1 slots=63 restore=1\n', ''),
            text.replace('cross=1 no_current=1', 'cross=0 no_current=1'),
            text.replace('APPGLHUB GLES worker=55 swaps=1 draws=2 uploads=2 programs=1 errors=0 final=1\n',
                         'APPGLHUB GLES worker=55 swaps=1 draws=2 uploads=2 programs=1 errors=0 final=1\n'
                         'APPGLHUB GLES worker=55 swaps=1 draws=0 uploads=0 programs=0 errors=0 final=1\n'),
            text.replace('APPGLHUB APPGLES hub=1\n', 'APPGLHUB APPGLES hub=1\nAPPGLHUB APPGLES hub=1\n'),
            text.replace('APPGLAPP APPGLTEST hub=ok clients=61,62\n',
                         'APPGLAPP APPGLTEST hub=ok clients=61,63\n'),
            text.replace('APPGLHUB APPGLES disconnect worker=50 app=41\n'
                         'APPGLHUB APPGLES exit worker=50 app=41 status=0\n',
                         'APPGLHUB APPGLES exit worker=50 app=41 status=0\n'
                         'APPGLHUB APPGLES disconnect worker=50 app=41\n'),
            text + 'APPGLHUB GLES worker=50 error=1282 swap=3\n',
            text + 'APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24\n',
            text.replace('APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24\n',
                         'APPGLAPP APPGLTEST result=failed stage=12\n'),
            text.replace('APPGLAPP APPGLTEST uniform_locations scalar=0 vec=1 ivec=2 arr=3 varr=6 m2=8 marr=9 flag=11\n', ''),
            text.replace('APPGLAPP APPGLTEST uniform_locations scalar=0 vec=1 ivec=2 arr=3 varr=6 m2=8 marr=9 flag=11\n',
                         'APPGLAPP APPGLTEST uniform_locations scalar=0 vec=1 ivec=2 arr=3 varr=6 m2=8 marr=9 flag=11\n'
                         'APPGLAPP APPGLTEST uniform_locations scalar=0 vec=1 ivec=2 arr=3 varr=6 m2=8 marr=9 flag=11\n'),
            text.replace('scalar=0 vec=1 ivec=2 arr=3 varr=6 m2=8 marr=9 flag=11',
                         'scalar=0 vec=1 ivec=2 arr=3 varr=6 m2=8 marr=9 flag=12'),
            text + 'APPGLAPP TRUNCATED\n',
            text + 'APPGLHUB TRUNCATED\n',
        )
        for index, bad in enumerate(cases):
            with self.subTest(case=index), self.assertRaises(ValueError):
                appgles.check_flow(bad)
        # Old incomplete/contradictory fixtures are rejected as well.
        for old in ('PROCESS AppGLTest /bin/appgl-test pid=41 QtGui=0 libGLESv2.so=1 emulation=0',
                    'APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24',
                    'APPGLHUB APPGLES hub=1',
                    'APPGLHUB APPGLES disconnect worker=50 app=41',
                    'APPGLHUB APPGLES exit worker=50 app=41 status=0'):
            with self.subTest(missing=old), self.assertRaises(ValueError):
                appgles.check_flow(text.replace(old, ''))

    def test_pixel_receipt_requires_the_native_pixmap_and_completed_tests(self):
        previous = self.flow_text()
        pixmap = 'EGLIMG EGL live_pixmap=1\n'
        current = previous.replace('EGLIMG EGLIMGTEST', pixmap+'EGLIMG EGLIMGTEST').replace(
            'slots=63 restore=1', 'slots=63 restore=1 pixels=1')
        self.assertEqual(appgles.check_flow(current, pixels=True), dict(appgl=41))
        for bad in (previous, current.replace(pixmap, ''), current.replace(pixmap, pixmap*2),
                    current.replace(' pixels=1', ''), current.replace('pixels=1', 'pixels=0')):
            with self.assertRaises(ValueError):
                appgles.check_flow(bad, pixels=True)
        with self.assertRaises(ValueError):
            appgles.check_flow(current)

    def test_pixel_diagnostic_matches_both_arm32_clients(self):
        files = {'bin/xbridge': b'WM appgl=', 'init': b'/run/appgl-viewed'}
        tree = SimpleNamespace(rows=files, resolve=files.__getitem__)
        meta = dict(probe='appgl', hardware=dict(desktop=True))
        app = b'\x7fELF\x01 libGLESv2.so APPGLTEST result=ok'
        img = b'\x7fELF\x01 EGLIMGTEST result=ok restore=1'
        for app_pixels in (False, True):
            files['bin/appgl-test'] = app + (b' pvrtc' if app_pixels else b'')
            for img_pixels in (False, True):
                files['bin/egl-image-test'] = img + (b' pixels=1' if img_pixels else b'')
                for flag in ({}, {'appgl_pixels': True}):
                    if app_pixels == img_pixels == bool(flag):
                        appgles.verify(tree, meta | flag, None)
                    else:
                        with self.assertRaises(ValueError):
                            appgles.verify(tree, meta | flag, None)
        for flag in (False, 1, 'yes'):
            with self.assertRaises(ValueError):
                appgles.verify(tree, dict(meta, appgl_pixels=flag), None)

    def test_image_lifetime_matches_the_client_and_completed_receipt(self):
        files = {'bin/xbridge': b'WM appgl=', 'init': b'/run/appgl-viewed',
                 'bin/appgl-test': b'\x7fELF\x01 libGLESv2.so APPGLTEST result=ok pvrtc',
                 'bin/egl-image-test': b'\x7fELF\x01 EGLIMGTEST result=ok restore=1 pixels=1 lifetime=1'}
        tree = SimpleNamespace(rows=files, resolve=files.__getitem__)
        previous = dict(probe='appgl', hardware=dict(desktop=True), appgl_pixels=True)
        current = dict(previous, appgl_images=True)
        appgles.verify(tree, current, None)
        for bad in (previous, dict(current, appgl_images=1), dict(current, appgl_images=False),
                    dict(current, probe='raster'), {k: v for k, v in current.items() if k != 'appgl_pixels'}):
            with self.assertRaises(ValueError):
                appgles.verify(tree, bad, None)
        files['bin/egl-image-test'] = files['bin/egl-image-test'].removesuffix(b' lifetime=1')
        with self.assertRaises(ValueError):
            appgles.verify(tree, current, None)
        appgles.verify(tree, previous, None)
        old = self.flow_text().replace('EGLIMG EGLIMGTEST', 'EGLIMG EGL live_pixmap=1\nEGLIMG EGLIMGTEST')
        old = old.replace('slots=63 restore=1', 'slots=63 restore=1 pixels=1')
        new = old.replace('pixels=1', 'pixels=1 lifetime=1')
        self.assertEqual(appgles.check_flow(new, pixels=True, images=True), dict(appgl=41))
        for bad in (old, new.replace('lifetime=1', 'lifetime=0'), new.replace('slots=63', 'slots=62'),
                    new.replace(' pixels=1', ''), new.replace('lifetime=1', 'lifetime=1 lifetime=1')):
            with self.assertRaises(ValueError):
                appgles.check_flow(bad, pixels=True, images=True)
        with self.assertRaises(ValueError):
            appgles.check_flow(new, pixels=True)
        with self.assertRaises(ValueError):
            appgles.check_flow(self.flow_text(), images=True)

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
        self.assertIn('uniform_match', text)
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
        "scalar", "50", "scalar[0]", "50",
        "s.a", "60", "s.member", "61",
        "lights[0].pos", "70", "lights[1].pos", "71",
        "s[0].member", "80", "s[1].member", "81",
        "s[0].arr[0]", "90", "s[0].arr[1]", "91",
        "s[1].arr[0]", "92", "s[1].arr[1]", "93",
        "long_uniform_name________________________", "100",
        "long_uniform_name________________________[0]", "100",
        "long_uniform_name________________________[1]", "101",
        "nested[0].inner[0]", "110", "nested[1].inner[0]", "111",
        "nested[0].inner[1]", "112", "nested[1].inner[1]", "113",
        NULL };
    unsigned w = 0;
    assert(uniform_match("u", 1, 0x1406, 3, lookup, table, &w) == 1 && w == 1);
    assert(uniform_match("u", 1, 0x1406, 4, lookup, table, &w) == 0 && w == 0);
    assert(uniform_match("v", 1, 0x8b52, 7, lookup, table, &w) == 1 && w == 4);
    assert(uniform_match("b", 1, 0x8b56, 8, lookup, table, &w) == 1 && w == 1);
    assert(uniform_match("one[0]", 1, 0x1406, 9, lookup, table, &w) == 1 && w == 1);
    assert(uniform_match("arr[0]", 3, 0x1406, 10, lookup, table, &w) == 1 && w == 1);
    assert(uniform_match("arr[0]", 3, 0x1406, 11, lookup, table, &w) == 1 && w == 1);
    assert(uniform_match("arr[0]", 3, 0x1406, 12, lookup, table, &w) == 1 && w == 1);
    assert(uniform_match("arr[0]", 3, 0x1406, 13, lookup, table, &w) == 0);
    assert(uniform_match("varr[0]", 2, 0x8b52, 20, lookup, table, &w) == 1 && w == 4);
    assert(uniform_match("varr[0]", 2, 0x8b52, 21, lookup, table, &w) == 1 && w == 4);
    assert(uniform_match("m[0]", 1, 0x8b5a, 30, lookup, table, &w) == 1 && w == 4);
    assert(uniform_match("mat[0]", 2, 0x8b5c, 30, lookup, table, &w) == 0);
    assert(uniform_match("mat[0]", 2, 0x8b5c, 38, lookup, table, &w) == 1 && w == 16);
    assert(uniform_match("mat[0]", 2, 0x8b5c, 34, lookup, table, &w) == 1 && w == 16);
    assert(uniform_match("mat[0]", 2, 0x8b5c, 35, lookup, table, &w) == 0);
    assert(uniform_match("scalar", 1, 0x1406, 50, lookup, table, &w) == 1 && w == 1);
    assert(uniform_match("scalar", 1, 0x1406, -1, lookup, table, &w) == 0);
    assert(uniform_match("missing", 1, 0x1406, 1, lookup, table, &w) == 0);
    assert(uniform_match("s.a", 1, 0x1406, 60, lookup, table, &w) == 1 && w == 1);
    assert(uniform_match("lights[0].pos", 2, 0x8b52, 71, lookup, table, &w) == 1 && w == 4);
    assert(uniform_match("s[0].member", 2, 0x8b52, 81, lookup, table, &w) == 1 && w == 4);
    assert(uniform_match("s[0].arr[0]", 2, 0x8b52, 91, lookup, table, &w) == 1 && w == 4);
    assert(uniform_match("s[0].arr[0]", 2, 0x8b52, 93, lookup, table, &w) == 1 && w == 4);
    assert(uniform_match("nested[0].inner[0]", 2, 0x8b52, 111, lookup, table, &w) == 1 && w == 4);
    assert(uniform_match("nested[0].inner[0]", 2, 0x8b52, 113, lookup, table, &w) == 1 && w == 4);
    assert(uniform_match("long_uniform_name________________________", 1, 0x1406, 100, lookup, table, &w) == 1);
    assert(uniform_match("long_uniform_name________________________[0]", 2, 0x1406, 101, lookup, table, &w) == 1);
    /* Internal failures are distinct from a missing location. */
    assert(uniform_match("u", 1, 0x9999, 3, lookup, table, &w) == -1);
    assert(uniform_match("u", 0, 0x1406, 3, lookup, table, &w) == -1);
    assert(uniform_match(NULL, 1, 0x1406, 3, lookup, table, &w) == -1);
    assert(uniform_match("u", 1, 0x1406, 0x7fffffff, lookup, table, &w) == 0);
    assert(uniform_match("u", 1, 0x1406, 3, lookup, table, NULL) == -1);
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
