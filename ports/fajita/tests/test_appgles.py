import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import appgles
import compositor
import gles_api
import linux739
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
        files = {'bin/xbridge': b'WM appgl=', 'init': b'/run/appgl-viewed', 'bin/gles-worker': b'worker'}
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
                 'bin/gles-worker': b'worker',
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

    def test_uniform_recovery_needs_both_programs_and_an_ordered_receipt(self):
        files = {'bin/xbridge': b'WM appgl=', 'init': b'/run/appgl-viewed',
                 'bin/appgl-test': b'\x7fELF\x01 libGLESv2.so APPGLTEST result=ok pvrtc',
                 'bin/egl-image-test': b'\x7fELF\x01 EGLIMGTEST result=ok restore=1 pixels=1 lifetime=1',
                 'bin/gles-worker': b'worker'}
        tree = SimpleNamespace(rows=files, resolve=files.__getitem__)
        meta = dict(probe='appgl', hardware=dict(desktop=True), appgl_pixels=True, appgl_images=True)
        client = files['bin/appgl-test']
        current = client + b' uniform-candidate\0APPGLTEST uniform=ok candidate_oom=2\n\0'
        for test in (False, True):
            files['bin/appgl-test'] = current if test else client
            for worker in (False, True):
                files['bin/gles-worker'] = b'worker' + (b' uniform-candidate\0' if worker else b'')
                for flag in ({}, {'appgl_uniforms': True}):
                    if test == worker == bool(flag):
                        appgles.verify(tree, meta | flag, None)
                    else:
                        with self.assertRaises(ValueError):
                            appgles.verify(tree, meta | flag, None)
        for flag in (False, 1, 'yes'):
            with self.assertRaises(ValueError):
                appgles.verify(tree, dict(meta, appgl_uniforms=flag), None)
        with self.assertRaises(ValueError):
            appgles.verify(tree, dict(meta, appgl_uniforms=True, probe='raster'), None)
        for bad in (current.replace(b'uniform-candidate', b''), current.replace(b'oom=2', b'oom=20')):
            files['bin/appgl-test'] = bad
            with self.assertRaisesRegex(ValueError, 'uniform diagnostic'):
                appgles.verify(tree, dict(meta, appgl_uniforms=True), None)

        old = self.flow_text().replace('EGLIMG EGLIMGTEST', 'EGLIMG EGL live_pixmap=1\nEGLIMG EGLIMGTEST')
        old = old.replace('slots=63 restore=1', 'slots=63 restore=1 pixels=1 lifetime=1')
        new = old.replace('uniform=ok', 'uniform=ok candidate_oom=2')
        self.assertEqual(appgles.check_flow(new, pixels=True, images=True, uniforms=True), dict(appgl=41))
        for bad in (old, new.replace('candidate_oom=2', 'candidate_oom=1'),
                    new.replace('candidate_oom=2', 'candidate_oom=2 candidate_oom=2'),
                    new.replace('uniform=ok candidate_oom=2', 'buffers=ok')):
            with self.assertRaises(ValueError):
                appgles.check_flow(bad, pixels=True, images=True, uniforms=True)
        with self.assertRaises(ValueError):
            appgles.check_flow(new, pixels=True, images=True)
        with self.assertRaises(ValueError):
            appgles.check_flow(new, pixels=True, uniforms=True)

    def test_binding_rollback_matches_both_binaries_and_the_surface_phase(self):
        files = {'bin/xbridge': b'WM appgl=', 'init': b'/run/appgl-viewed',
                 'bin/egl-image-test': b'\x7fELF\x01 EGLIMGTEST result=ok restore=1 pixels=1 lifetime=1'}
        tree = SimpleNamespace(rows=files, resolve=files.__getitem__)
        meta = dict(probe='appgl', hardware=dict(desktop=True), appgl_pixels=True,
                    appgl_images=True, appgl_uniforms=True)
        client = (b'\x7fELF\x01 libGLESv2.so APPGLTEST result=ok pvrtc uniform-candidate\0'
                  b'APPGLTEST uniform=ok candidate_oom=2\n\0')
        fault = b'make-current-targets\0'
        context = b'APPGLTEST contexts=ok exit_flush=1\n\0'
        surfaces = b'APPGLTEST surfaces=ok pair_rollback=2\0'
        receipt = context+surfaces
        for client_fault in (b'', fault):
            for proof in (b'', receipt):
                files['bin/appgl-test'] = client+client_fault+proof
                for worker_fault in (b'', fault):
                    files['bin/gles-worker'] = b'uniform-candidate\0'+worker_fault
                    for flag in ({}, {'appgl_bindings': True}):
                        if bool(proof) == bool(client_fault) == bool(worker_fault) == bool(flag):
                            appgles.verify(tree, meta | flag, None)
                        else:
                            with self.assertRaisesRegex(ValueError, 'EGL binding'):
                                appgles.verify(tree, meta | flag, None)
        for flag in (False, 1, 'true'):
            with self.assertRaises(ValueError):
                appgles.verify(tree, dict(meta, appgl_bindings=flag), None)
        with self.assertRaises(ValueError):
            appgles.verify(tree, dict(meta, appgl_bindings=True, probe='raster'), None)
        for bad in (context, surfaces, receipt.replace(b'=2', b'=20'), receipt.replace(b'=1', b'=10')):
            files['bin/appgl-test'] = client+fault+bad
            with self.assertRaisesRegex(ValueError, 'EGL binding'):
                appgles.verify(tree, dict(meta, appgl_bindings=True), None)

        old = self.flow_text().replace('EGLIMG EGLIMGTEST', 'EGLIMG EGL live_pixmap=1\nEGLIMG EGLIMGTEST')
        old = old.replace('slots=63 restore=1', 'slots=63 restore=1 pixels=1 lifetime=1')
        old = old.replace('uniform=ok', 'uniform=ok candidate_oom=2')
        new = old.replace('contexts=ok', 'contexts=ok exit_flush=1')
        new = new.replace('surfaces=ok', 'surfaces=ok pair_rollback=2')
        flags = dict(pixels=True, images=True, uniforms=True)
        self.assertEqual(appgles.check_flow(new, **flags, bindings=True), dict(appgl=41))
        for bad in (old, new.replace(' exit_flush=1', ''), new.replace('exit_flush=1', 'exit_flush=0'),
                    new.replace('pair_rollback=2', 'pair_rollback=1'),
                    new.replace('pair_rollback=2', 'pair_rollback=2 pair_rollback=2'),
                    new.replace('surfaces=ok pair_rollback=2', 'pbuffer_destroy_fail=ok')):
            with self.assertRaises(ValueError):
                appgles.check_flow(bad, **flags, bindings=True)
        with self.assertRaises(ValueError):
            appgles.check_flow(new, **flags)
        with self.assertRaises(ValueError):
            appgles.check_flow(new, pixels=True, images=True, bindings=True)

    def test_comparison_needs_three_fresh_pairs_and_complete_receipts(self):
        text = self.flow_text().replace('slots=63 restore=1', 'slots=63 restore=1 pixels=1 lifetime=1')
        line = next(row for row in text.splitlines() if row.startswith('EGLIMG '))
        rounds = [f'EGLTRIAL run={i} role={role} worker={50+i} client={60+i} ms={200+i}\n'
                  'EGLIMG EGL live_pixmap=1\n'+line for i, role in enumerate(('current', 'reference', 'current'))]
        log = text.replace(line, '\n'.join(rounds))
        self.assertEqual(appgles.check_flow(log, pixels=True, images=True, compare=True)['trial_ms'],
                         [200, 201, 202])
        with self.assertRaises(ValueError):
            appgles.check_flow(log, pixels=True, images=True)
        for bad in (log.replace('reference', 'current'), log.replace('client=62', 'client=61'),
                    log.replace('worker=52', 'worker=50'), log.replace('ms=200', 'ms=10001'),
                    log.replace('slots=63', 'slots=1', 1), log.replace(rounds[2], ''),
                    log.replace(rounds[0], rounds[1]), log+'\n'+rounds[0]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                appgles.check_flow(bad, pixels=True, images=True, compare=True)

    def test_protocol_requires_matching_probe_and_ordered_recovery(self):
        old = (self.flow_text()
               .replace('EGLIMG EGLIMGTEST', 'EGLIMG EGL live_pixmap=1\nEGLIMG EGLIMGTEST')
               .replace('restore=1', 'restore=1 pixels=1 lifetime=1')
               .replace('uniform=ok', 'uniform=ok candidate_oom=2')
               .replace('contexts=ok', 'contexts=ok exit_flush=1')
               .replace('surfaces=ok', 'surfaces=ok pair_rollback=2'))
        marker = 'APPGLAPP APPGLTEST protocol=ok queries=4 recovery=2\n'
        current = old.replace('APPGLAPP APPGLTEST uniform_locations', marker+'APPGLAPP APPGLTEST uniform_locations')
        flags = dict(pixels=True, images=True, uniforms=True, bindings=True)
        self.assertEqual(appgles.check_flow(old, **flags), dict(appgl=41))
        self.assertEqual(appgles.check_flow(current, **flags, protocol=True), dict(appgl=41))
        for bad in (old, current.replace(marker, marker*2), current.replace('recovery=2', 'recovery=1'),
                    current.replace('queries=4', 'queries=3'), old+marker):
            with self.assertRaises(ValueError):
                appgles.check_flow(bad, **flags, protocol=True)
        with self.assertRaises(ValueError):
            appgles.check_flow(current, **flags)
        with self.assertRaises(ValueError):
            appgles.check_flow(current, protocol=True)

        files = {'bin/xbridge': b'WM appgl=', 'init': b'/run/appgl-viewed',
                 'bin/egl-image-test': b'\x7fELF\x01 EGLIMGTEST result=ok restore=1 pixels=1 lifetime=1'}
        tree = SimpleNamespace(rows=files, resolve=files.__getitem__)
        meta = dict(probe='appgl', hardware=dict(desktop=True), appgl_pixels=True, appgl_images=True,
                    appgl_uniforms=True, appgl_bindings=True)
        worker = b'uniform-candidate\0make-current-targets\0'
        client = (b'\x7fELF\x01 libGLESv2.so APPGLTEST result=ok pvrtc '+worker +
                  b'APPGLTEST uniform=ok candidate_oom=2\0APPGLTEST contexts=ok exit_flush=1\0'
                  b'APPGLTEST surfaces=ok pair_rollback=2\0')
        fault = b'query-target\0'
        receipt = b'APPGLTEST protocol=ok queries=4 recovery=2\n\0'
        for c in (b'', fault, receipt, fault+receipt):
            for w in (b'', fault):
                files['bin/appgl-test'] = client+c
                files['bin/gles-worker'] = worker+w
                for flag in ({}, {'appgl_protocol': True}, {'appgl_protocol': 1}):
                    if (not c and not w and not flag) or (c == fault+receipt and w and
                                                         flag.get('appgl_protocol') is True):
                        appgles.verify(tree, meta | flag, None)
                    else:
                        with self.assertRaisesRegex(ValueError, 'protocol'):
                            appgles.verify(tree, meta | flag, None)

    def test_ownership_requires_both_arm32_clients_and_their_receipts(self):
        old = (self.flow_text()
               .replace('EGLIMG EGLIMGTEST', 'EGLIMG EGL live_pixmap=1\nEGLIMG EGLIMGTEST')
               .replace('restore=1', 'restore=1 pixels=1 lifetime=1')
               .replace('uniform=ok', 'uniform=ok candidate_oom=2')
               .replace('contexts=ok', 'contexts=ok exit_flush=1')
               .replace('surfaces=ok', 'surfaces=ok pair_rollback=2')
               .replace('APPGLAPP APPGLTEST uniform_locations',
                        'APPGLAPP APPGLTEST protocol=ok queries=4 recovery=2\nAPPGLAPP APPGLTEST uniform_locations'))
        marker = 'APPGLTEST lifecycle=ok cross_thread=1 split=1'
        current = (old.replace('APPGLTEST lifecycle=ok', marker)
                   .replace('lifetime=1', 'lifetime=1 units=1'))
        flags = dict(pixels=True, images=True, uniforms=True, bindings=True, protocol=True)
        self.assertEqual(appgles.check_flow(old, **flags), dict(appgl=41))
        self.assertEqual(appgles.check_flow(current, **flags, ownership=True), dict(appgl=41))
        for bad in (old, current.replace(' units=1', ''), current.replace('split=1', 'split=0'),
                    current.replace(marker, 'APPGLTEST lifecycle=ok'),
                    current.replace(marker, marker+'\nAPPGLAPP '+marker)):
            with self.assertRaises(ValueError):
                appgles.check_flow(bad, **flags, ownership=True)
        with self.assertRaises(ValueError):
            appgles.check_flow(current, **flags)
        with self.assertRaises(ValueError):
            appgles.check_flow(current, ownership=True)

        worker = b'uniform-candidate\0make-current-targets\0query-target\0'
        client = (b'\x7fELF\x01 libGLESv2.so APPGLTEST result=ok pvrtc '+worker +
                  b'APPGLTEST uniform=ok candidate_oom=2\0APPGLTEST contexts=ok exit_flush=1\0'
                  b'APPGLTEST surfaces=ok pair_rollback=2\0APPGLTEST protocol=ok queries=4 recovery=2\0')
        image = b'\x7fELF\x01 EGLIMGTEST result=ok restore=1 pixels=1 lifetime=1'
        files = {'bin/xbridge': b'WM appgl=', 'init': b'/run/appgl-viewed', 'bin/gles-worker': worker}
        tree = SimpleNamespace(rows=files, resolve=files.__getitem__)
        meta = dict(probe='appgl', hardware=dict(desktop=True), appgl_pixels=True, appgl_images=True,
                    appgl_uniforms=True, appgl_bindings=True, appgl_protocol=True)
        for c in (b'', marker.encode()+b'\n\0'):
            for i in (b'', b' units=1\0'):
                files.update({'bin/appgl-test': client+c, 'bin/egl-image-test': image+i})
                for flag in ({}, {'appgl_ownership': True}, {'appgl_ownership': 1}):
                    if (not flag and not c and not i) or (flag.get('appgl_ownership') is True and c and i):
                        appgles.verify(tree, meta | flag, None)
                    else:
                        with self.assertRaisesRegex(ValueError, 'ownership'):
                            appgles.verify(tree, meta | flag, None)

    def test_reference_is_limited_to_a_different_pinned_appgl_worker(self):
        base = dict(probe='appgl', mode='ui-check', kernel_release=linux739.RELEASE,
                    hardware={}, appgl_images=True, chinese=True)
        appgles.check_reference_base(base)
        ref = b'\x7fELF\x02 GLES renderer=FD630 GLES texture_image=1'
        files = {'init': b'/bin/gles-reference EGLTRIAL run=', appgles.REFERENCE: ref,
                 'bin/gles-worker': ref+b'current'}
        tree = SimpleNamespace(resolve=files.__getitem__, rows=files)
        meta = dict(base, gles_reference=appgles.sha(ref))
        appgles.verify_reference(tree, meta)
        with self.assertRaises(ValueError):
            appgles.check_reference_base(meta)
        for change in (dict(probe='launch'), dict(kernel_release='other'), dict(hardware=dict(resident=True)),
                       dict(appgl_images=False), dict(mode='panel')):
            with self.assertRaises(ValueError):
                appgles.verify_reference(tree, meta | change)
            with self.assertRaises(ValueError):
                appgles.check_reference_base(base | change)
        for bad in (base, meta | dict(gles_reference='0'*64)):
            with self.assertRaises(ValueError):
                appgles.verify_reference(tree, bad)
        files['bin/gles-worker'] = ref
        with self.assertRaises(ValueError):
            appgles.verify_reference(tree, meta)

    def test_gles_api_covers_application_entry_points(self):
        with tempfile.TemporaryDirectory() as tmp:
            gles_api.generate(tmp)
            client = (Path(tmp)/'gles_client.h').read_text()
            dispatch = (Path(tmp)/'gles_dispatch.h').read_text()
            ops = (Path(tmp)/'gles_ops.h').read_text()
        source = (Path(__file__).resolve().parents[1]/'gles-client.c').read_text()
        worker = (Path(__file__).resolve().parents[1]/'gles-worker.c').read_text()
        operations = re.findall(r'OP_(\w+),', ops)
        self.assertEqual(len(operations), len(set(operations)))
        manual = set(re.findall(r'case OP_(\w+):', worker))
        generated = set(re.findall(r'case OP_(\w+):', dispatch))
        self.assertEqual(set(operations) - {'GetVertexAttribPointerv'}, manual | generated)
        # These first update context state and then call the generated Mesa entry.
        self.assertEqual(manual & generated,
                         {'DisableVertexAttribArray', 'EnableVertexAttribArray', 'LinkProgram', 'PixelStorei'})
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
        worker = (Path(__file__).resolve().parents[1]/'gles-worker.c').read_text()
        self.assertIn('forget_buffers(a[0]', worker)
        for kind in gles_api.OBJECTS:
            for prefix in ('Gen', 'Delete'):
                case = 'case OP_'+prefix+kind+':'
                self.assertIn(case, worker)
                self.assertNotIn(case, server)
        self.assertIn('deleted_buffers(n, v)', client)

    def test_appgl_probe_isolation(self):
        self.assertIn('appgl', retail_ui.PROBES)
        self.assertEqual(probes.CASES['appgl'][3], ())
        self.assertEqual(probes.APPGL_ROLES, {'appgl': 'appgl-test'})
        self.assertEqual(retail_ui.CLASSES['appgl-test'], 'appgl-test/Appgl-test')


if __name__ == '__main__':
    unittest.main()
