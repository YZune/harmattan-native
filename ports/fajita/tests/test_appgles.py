import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import appgles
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
                'APPGLHUB APPGLES hub=1\n'
                'APPGLHUB GLES renderer=FD630 size=854x480 pixel=ok\n'
                'APPGLHUB GLES swaps=1 draws=2 uploads=2 programs=1 errors=0\n')
        self.assertEqual(appgles.check_flow(text), dict(appgl=41))
        for old, new in (
                ('OWNER AppGLTest pid=41', 'OWNER AppGLTest pid=42'),
                ('pid=41 QtGui=0', 'pid=52 QtGui=0'),
                ('/bin/appgl-test', '/bin/other'),
                ('WM appgl=appgl pid=41', 'WM appgl=appgl pid=52'),
                ('result=ok width=854', 'result=ok width=480'),
                ('renderer=FD630', 'renderer=SW'),
                ('programs=1 errors=0', 'programs=1 errors=1'),
                ('SAMPLES', 'SAMPLES')):
            with self.subTest(change=old):
                if old == 'SAMPLES':
                    continue
                with self.assertRaises(ValueError):
                    appgles.check_flow(text.replace(old, new, 1))
        for line in ('PROCESS AppGLTest /bin/appgl-test pid=41 QtGui=0 libGLESv2.so=1 emulation=0\n',
                     'APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24\n',
                     'APPGLHUB GLES swaps=1 draws=2 uploads=2 programs=1 errors=0\n'):
            with self.subTest(missing=line), self.assertRaises(ValueError):
                appgles.check_flow(text.replace(line, ''))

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

    def test_appgl_probe_isolation(self):
        self.assertIn('appgl', retail_ui.PROBES)
        self.assertEqual(probes.CASES['appgl'][3], ())
        self.assertEqual(probes.APPGL_ROLES, {'appgl': 'appgl-test'})
        self.assertEqual(retail_ui.CLASSES['appgl-test'], 'appgl-test/Appgl-test')


if __name__ == '__main__':
    unittest.main()
