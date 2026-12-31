"""Host checks for the subtractive PR1.3 exclusion and whiteout registries."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit_pr13 as audit
from core.pr13 import exclusions


class ExclusionsTests(unittest.TestCase):
    def test_all_excluded_jobs_belong_to_retail_inventory(self):
        retail_jobs = set(audit.review_queues())
        self.assertEqual(len(retail_jobs), 147)
        included, excluded = exclusions.partition_jobs(retail_jobs)
        self.assertEqual(len(included) + len(excluded), 147)
        self.assertEqual(set(included) & set(excluded), set())
        self.assertGreater(len(included), len(excluded))

    def test_rejects_unknown_excluded_job_or_whiteout(self):
        with self.assertRaises(ValueError):
            exclusions.partition_jobs({'etc/init/dbus.conf'})
        with self.assertRaises(ValueError):
            exclusions.whiteout_paths({'etc/init/dbus.conf'})

    def test_metadata_and_whiteout_uniqueness(self):
        all_entries = (
            *exclusions.OPTIONAL_GAMES,
            *exclusions.EXCLUDED_JOBS.values(),
            *exclusions.EXCLUDED_DBUS_SYSTEM_CONFS.values(),
            *exclusions.MASKED_PATHS.values(),
        )
        for item in all_entries:
            self.assertIn(item.category, exclusions.CATEGORIES)
            self.assertFalse(item.path.startswith('/'))
            self.assertTrue(item.reason.strip())
            self.assertTrue(item.reopen.strip())
        whiteouts = exclusions.whiteout_paths()
        self.assertEqual(whiteouts, sorted(set(whiteouts)))
        self.assertEqual(
            len(whiteouts),
            len(exclusions.EXCLUDED_JOBS)
            + len(exclusions.EXCLUDED_DBUS_SYSTEM_CONFS)
            + len(exclusions.MASKED_PATHS),
        )
        info = exclusions.summary()
        self.assertEqual(info['optional_games'], 3)
        self.assertEqual(info['whiteouts'], len(whiteouts))


if __name__ == '__main__':
    unittest.main()
