import json
from pathlib import Path
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import boost_report


PASS_BOOT = 'Verified A/B return 90 seconds\nOffline hardware counters verified.\n'


class BoostReportTests(unittest.TestCase):
    def _write_run(self, root, name, body, *, manifest=None, boot_log=PASS_BOOT, cap_log=None):
        run = root / name
        status = run / 'status'
        status.mkdir(parents=True)
        (status / 'report.txt').write_text(body)
        if manifest is not False:
            if manifest is None:
                case = name.split('-')[0]
                manifest = {}
                if case == 'desktop':
                    manifest['desktop_check'] = True
                elif case == 'motion':
                    manifest['motion_check'] = True
                elif case == 'apps':
                    manifest['apps_check'] = True
                else:
                    manifest['probe'] = case
            (run / 'manifest.json').write_text(json.dumps(manifest))
        if boot_log is not None:
            (root / (name + '.boot.log')).write_text(boot_log)
        if cap_log is not None:
            (root / (name + '.capverify.log')).write_text(cap_log)
        return run

    def test_launch_tail_uses_individual_samples_and_keeps_empty_groups_absent(self):
        def example(root, case, tail):
            flips = [100] * 18 + [240, tail, 70]
            values = ','.join(map(str, flips))
            run = self._write_run(
                root, case,
                'WM launch n=21 cold=20 resume=1 switch=0 active_p50=100 flip_p50=100 settle_p50=100 incomplete=0\n'
                f'WM launch_ms k={"c," * 20}r a={values} f={values} s={values}\n'
                'WM response n=21 p50=32 p95=65 max=80\n'
                'END status=0 updates=21\nVIEWER_EXIT=finished\n')
            data = boost_report.summarize_capture(run)
            self.assertTrue(data['valid'], data['invalid_reasons'])
            return data

        with tempfile.TemporaryDirectory() as tmp:
            a = example(Path(tmp), 'apps-a', 2320)
            b = example(Path(tmp), 'apps-b', 300)
            data = boost_report.aggregate([a])
            self.assertEqual((data['launch_flip_p50'], data['launch_flip_p95'], data['launch_flip_max']),
                             (100, 240, 2320))
            self.assertEqual(data['by_kind']['c']['flip_p95'], 240)
            self.assertEqual(data['by_kind']['r']['flip_p95'], 70)
            self.assertIsNone(data['by_kind']['w']['flip_p95'])
            self.assertIsNone(boost_report.aggregate([])['launch_flip_max'])
            self.assertIsNone(boost_report.aggregate([])['launch_flip_p95'])
            table = boost_report.format_ab([a], [b])
            worst = next(row for row in table.splitlines() if row.startswith('launch flip_max'))
            self.assertEqual([s.strip() for s in worst.split('|')[1:3]], ['2320', '300'])
            self.assertIn('cold flip_p95', table)

    def test_parse_paired_and_exclude_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a1 = self._write_run(
                root, 'desktop-a1',
                'WM launch n=2 cold=1 resume=1 switch=0 active_p50=140 flip_p50=380 settle_p50=850\n'
                'WM launch_ms k=c,r a=140,160 f=380,420 s=850,950\n'
                'WM response n=3 p50=25 p95=45 max=50\n'
                'WM key_map window=1000002 ms=10000\n'
                'WM key_paint ms=10200 keys=1\n'
                'WM key_settled ms=10600 keys=1\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            b1 = self._write_run(
                root, 'desktop-b1',
                'WM launch n=2 cold=1 resume=1 switch=0 active_p50=110 flip_p50=280 settle_p50=650\n'
                'WM launch_ms k=c,r a=110,130 f=280,320 s=650,750\n'
                'WM response n=3 p50=18 p95=32 max=40\n'
                'WM key_map window=1000002 ms=10000\n'
                'WM key_paint ms=10180 keys=1\n'
                'WM key_settled ms=10500 keys=1\n'
                'WM cpuidle cpu0=WFI:1 cpu4=WFI:1\n'
                'GOV cgroups ui=8 apps=1\n'
                'WM boost idle=5000 act=3000 launch=2000 tr=6 pro=2 dem=2 qos=1 gpu=1 err=0 off=0\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            a_bad = self._write_run(
                root, 'apps-a1',
                'WM launch n=1 cold=1 resume=0 switch=0 active_p50=100 flip_p50=900 settle_p50=999\n'
                'WM launch_ms k=c a=100 f=900 s=999\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
                boot_log='Verified A/B return 90 seconds\nStopped without retry. UI replay failed (foreground)\n',
            )
            b_ok = self._write_run(
                root, 'apps-b1',
                'WM launch n=1 cold=1 resume=0 switch=0 active_p50=100 flip_p50=200 settle_p50=300\n'
                'WM launch_ms k=c a=100 f=200 s=300\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            only_a = self._write_run(
                root, 'motion-a1',
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )

            table = boost_report.format_ab(
                [boost_report.summarize_capture(p) for p in (a1, a_bad, only_a)],
                [boost_report.summarize_capture(p) for p in (b1, b_ok)],
            )
            self.assertIn('A (n=1)', table)
            self.assertIn('B (n=1)', table)
            self.assertIn('-100 (-26.3%)', table)
            self.assertIn('cold flip_p50 (ms)', table)
            self.assertIn('resume flip_p50 (ms)', table)
            self.assertIn('Excluded:', table)
            self.assertIn('apps: A: UI replay failed (foreground)', table)
            self.assertIn('motion: unpaired', table)

            # Duplicate case in one group is rejected
            with self.assertRaises(ValueError):
                boost_report.format_ab(
                    [boost_report.summarize_capture(a1), boost_report.summarize_capture(a1)],
                    [boost_report.summarize_capture(b1)],
                )

    def test_status_subdir_resolution_and_missing_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            desk_a = self._write_run(
                root, 'desktop-a1',
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            motion_bad = self._write_run(
                root, 'motion-b1',
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
                boot_log='Verified A/B return 90 seconds\nStopped without retry. incomplete Swipe trajectory\n',
            )
            # Passing status/ subdirectories must normalize to the build directory,
            # detect motion-b1's failure log, and NEVER pair desktop with motion.
            sa = boost_report.summarize_capture(desk_a / 'status')
            sb = boost_report.summarize_capture(motion_bad / 'status')
            self.assertEqual(sa['case'], 'desktop')
            self.assertTrue(sa['valid'])
            self.assertEqual(sb['case'], 'motion')
            self.assertFalse(sb['valid'])
            self.assertIn('incomplete Swipe trajectory', sb['invalid_reasons'])
            table = boost_report.format_ab([sa], [sb])
            self.assertIn('A (n=0)', table)
            self.assertIn('B (n=0)', table)

            # A failed Motion report placed under a passing Desktop build's status-old/
            # directory must NEVER inherit Desktop's manifest, logs, or case name.
            stale = desk_a / 'status-old'
            stale.mkdir()
            (stale / 'report.txt').write_text('END status=1 updates=2\nVIEWER_EXIT=finished\n')
            stale_info = boost_report.summarize_capture(stale)
            self.assertFalse(stale_info['valid'])
            self.assertNotEqual(stale_info['case'], 'desktop')
            self.assertIn('capture directory is not build status/', stale_info['invalid_reasons'])
            self.assertIn('missing manifest.json', stale_info['invalid_reasons'])
            self.assertIn('A (n=0)', boost_report.format_ab([sa], [stale_info]))

            # Capture without .boot.log / .capverify.log is rejected.
            unverified = self._write_run(
                root, 'raster-a1',
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
                boot_log=None,
            )
            info = boost_report.summarize_capture(unverified)
            self.assertFalse(info['valid'])
            self.assertIn('missing acceptance verification log', info['invalid_reasons'])

    def test_p50_matches_nearest_rank(self):
        vals = list(range(1, 21))
        self.assertEqual(boost_report._p50(vals), 10)  # sorted[(20*50-1)//100] == sorted[9]
        self.assertEqual(boost_report._p50([70, 90]), 70)
        self.assertEqual(boost_report._p50([70, 80, 90]), 80)
        self.assertIsNone(boost_report._p50([]))

    def test_incomplete_launches_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = self._write_run(
                root, 'apps-a1',
                'WM launch n=1 cold=1 resume=0 switch=0 active_p50=100 flip_p50=120 settle_p50=300 incomplete=0\n'
                'WM launch_ms k=c a=100 f=120 s=300\n'
                'WM response n=1 p50=100 p95=100 max=100\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            b = self._write_run(
                root, 'apps-b1',
                'WM launch n=1 cold=1 resume=0 switch=0 active_p50=90 flip_p50=110 settle_p50=280 incomplete=2\n'
                'WM launch_ms k=c a=90 f=110 s=280\n'
                'WM response n=1 p50=90 p95=90 max=90\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            sa = boost_report.summarize_capture(a)
            sb = boost_report.summarize_capture(b)
            self.assertEqual(sa['launch']['incomplete'], 0)
            self.assertEqual(sb['launch']['incomplete'], 2)
            self.assertIn('inc=2', boost_report.format_single([sb]))
            table = boost_report.format_ab([sa], [sb])
            self.assertIn('launch incomplete', table)

            # Legacy report without incomplete= must stay None and never produce +1 delta.
            legacy = self._write_run(
                root, 'raster-a1',
                'WM launch n=1 cold=1 resume=0 switch=0 active_p50=100 flip_p50=120 settle_p50=300\n'
                'WM launch_ms k=c a=100 f=120 s=300\n'
                'WM response n=1 p50=100 p95=100 max=100\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            new_inc = self._write_run(
                root, 'raster-b1',
                'WM launch n=1 cold=1 resume=0 switch=0 active_p50=90 flip_p50=110 settle_p50=280 incomplete=1\n'
                'WM launch_ms k=c a=90 f=110 s=280\n'
                'WM response n=1 p50=90 p95=90 max=90\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            sl = boost_report.summarize_capture(legacy)
            sn = boost_report.summarize_capture(new_inc)
            self.assertIsNone(sl['launch']['incomplete'])
            self.assertEqual(sn['launch']['incomplete'], 1)
            cross = boost_report.format_ab([sl], [sn])
            inc_line = next(line for line in cross.splitlines() if line.startswith('launch incomplete'))
            cols = [c.strip() for c in inc_line.split('|')]
            self.assertEqual(cols[1:], ['-', '1', '-'])
            self.assertNotIn('+1', inc_line)

            # A report missing `WM launch` altogether makes aggregated incomplete unknown (None).
            a_missing = self._write_run(
                root, 'motion-a1',
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            b_ok = self._write_run(
                root, 'motion-b1',
                'WM launch n=1 cold=1 resume=0 switch=0 active_p50=90 flip_p50=110 settle_p50=280 incomplete=0\n'
                'WM launch_ms k=c a=90 f=110 s=280\n'
                'WM response n=1 p50=90 p95=90 max=90\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            a_zero = self._write_run(
                root, 'settings-a1',
                'WM launch n=1 cold=1 resume=0 switch=0 active_p50=100 flip_p50=120 settle_p50=300 incomplete=0\n'
                'WM launch_ms k=c a=100 f=120 s=300\n'
                'WM response n=1 p50=100 p95=100 max=100\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            b_one = self._write_run(
                root, 'settings-b1',
                'WM launch n=1 cold=1 resume=0 switch=0 active_p50=90 flip_p50=110 settle_p50=280 incomplete=1\n'
                'WM launch_ms k=c a=90 f=110 s=280\n'
                'WM response n=1 p50=90 p95=90 max=90\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            multi = boost_report.format_ab(
                [boost_report.summarize_capture(p) for p in (a_zero, a_missing)],
                [boost_report.summarize_capture(p) for p in (b_one, b_ok)],
            )
            multi_line = next(line for line in multi.splitlines() if line.startswith('launch incomplete'))
            self.assertEqual([c.strip() for c in multi_line.split('|')][1:], ['-', '1', '-'])
            self.assertNotIn('+1', multi_line)


if __name__ == '__main__':
    unittest.main()
