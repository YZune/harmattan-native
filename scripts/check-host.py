#!/usr/bin/env python3
"""Run the public host suite. Only six named original-media skips are expected."""
from collections import Counter
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
MEDIA_SKIPS = Counter([
    ('test_upstart.FirstUse.test_retail_first_use_jobs', 'original PR1.3 ext4 is not available'),
    ('test_upstart.Upstart.test_retail_wireless_group', 'original PR1.3 ext4 is not available'),
    ('test_upstart.Upstart.test_retail_job_graph', 'original PR1.3 ext4 is not available'),
    ('test_angrybirds.AngryBirdsTests.test_real_ext4_selection_install_and_verify',
     'original PR1.3 ext4 or debugfs is not available'),
    ('test_wcn_settings.WCNSettings.test_real_ext4_selection', 'original PR1.3 ext4 is not available'),
    ('test_wcn_settings.WCNSettings.test_status_asset_matches_every_pixel',
     'original PR1.3 ext4 is not available'),
])


def public_result(result):
    skipped = Counter((test.id(), reason) for test, reason in result.skipped)
    for name, reason in sorted(skipped):
        print('Skipped', name, reason)
    for name, reason in (skipped - MEDIA_SKIPS).elements():
        print('Unexpected skip', name, reason, file=sys.stderr)
    for name, _ in (MEDIA_SKIPS - skipped).elements():
        print('Missing expected media skip', name, file=sys.stderr)
    return result.wasSuccessful() and skipped == MEDIA_SKIPS


def main():
    # Never let a developer's private integration-test configuration leak into this run.
    for name in ('HARMATTAN_TEST_ROOTFS', 'HARMATTAN_DEBUGFS'):
        os.environ.pop(name, None)
    tests = unittest.defaultTestLoader.discover(str(ROOT / 'ports/fajita/tests'), pattern='test_*.py')
    tests.addTests(unittest.TestLoader().discover(str(ROOT / 'tools/tests'), pattern='test_*.py'))
    return int(not public_result(unittest.TextTestRunner().run(tests)))


if __name__ == '__main__':
    sys.exit(main())
