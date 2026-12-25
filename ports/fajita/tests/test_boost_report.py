from pathlib import Path
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import boost_report


class BoostReportTests(unittest.TestCase):
    def _write_run(self, root, name, body, boot_log=None):
        status = root / name / 'status'
        status.mkdir(parents=True)
        (status / 'report.txt').write_text(body)
        if boot_log is not None:
            (root / (name + '.boot.log')).write_text(boot_log)
        return root / name

    def test_parse_paired_and_exclude_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a1 = self._write_run(
                root, 'desktop-a1',
                'WM launch n=2 cold=1 resume=1 switch=0 active_p50=150 flip_p50=400 settle_p50=900\n'
                'WM launch_ms k=c,r a=140,160 f=380,420 s=850,950\n'
                'WM response n=3 p50=25 p95=45 max=50\n'
                'WM key_map window=1000002 ms=10000\n'
                'WM key_paint ms=10200 keys=1\n'
                'WM key_settled ms=10600 keys=1\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            b1 = self._write_run(
                root, 'desktop-b1',
                'WM launch n=2 cold=1 resume=1 switch=0 active_p50=120 flip_p50=300 settle_p50=700\n'
                'WM launch_ms k=c,r a=110,130 f=280,320 s=650,750\n'
                'WM response n=3 p50=18 p95=32 max=40\n'
                'WM key_map window=1000002 ms=10000\n'
                'WM key_paint ms=10180 keys=1\n'
                'WM key_settled ms=10500 keys=1\n'
                'WM boost idle=5000 act=3000 launch=2000 tr=6 pro=2 dem=2 qos=1 gpu=1 err=0 off=0\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
            )
            a_bad = self._write_run(
                root, 'apps-a1',
                'WM launch n=1 cold=1 resume=0 switch=0 active_p50=100 flip_p50=900 settle_p50=999\n'
                'WM launch_ms k=c a=100 f=900 s=999\n'
                'END status=0 updates=10\nVIEWER_EXIT=finished\n',
                boot_log='Stopped without retry. UI replay failed (foreground)\n',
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
            self.assertIn('-100.00 (-25.0%)', table)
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


if __name__ == '__main__':
    unittest.main()
