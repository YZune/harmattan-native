# SPDX-License-Identifier: GPL-2.0-only
"""Time the handoffs and reject repeated code or a missing middle callback."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import driver_benchmark as bench
from image import sha


class DriverBenchmark(unittest.TestCase):
    def test_revision_needs_locked_original_and_window(self):
        for n, seq in ((16, 0), (16, 9), (15, 3), (16, 3)):
            with self.assertRaises(ValueError):
                bench.revision(b'changed', bytes(n), seq, True)

    def test_eight_edits(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(bench, 'revision') as make:
            root = Path(tmp)
            work = root/'driver-run'
            work.mkdir()
            (work/'original.c').write_bytes(b'base')
            make.side_effect = lambda body, token, seq, cycle: body + token + bytes([seq])
            rows = []
            result = dict(live_session=rows, hardware=dict(presentation=dict(checks=27)),
                          panel_driver=[{}]*10)

            def put(path, **obj):
                path.write_text(json.dumps(obj))

            put(root/'window.json', token='00'*16, opened=5)
            for i in range(1, 9):
                folder = root/f'update-{i}'
                build = folder/'build'
                build.mkdir(parents=True)
                start = i*100
                data = make(b'base', bytes(16), i, True)
                (build/'driver.c').write_bytes(data)
                put(build/'revision.json', methods=str(i), module='m'+str(i))
                put(work/f'edit-{i}.json', begin=start, saved=start+2, returned=start+77)
                put(folder/'host.json', start=start+3, queued=start+54)
                put(root/f'ack-{i}.json', start=start+55, sent=start+57, received=start+75)
                rows.append(dict(seq=i, target='driver', source=sha(data), module='m'+str(i),
                                 external=3, done=40, middle_us=60, held_us=90, selected_us=22,
                                 resident_us=80, build_us=50, exchange_us=20, cycle_us=12,
                                 verify_us=2, insert_us=1, commit_us=14))
            (work/'driver.c').write_bytes(data)
            put(root/'ack-9.json', start=900, received=930)
            stats = bench.check(root, result, True)
            self.assertEqual((stats['first_edit_to_last_return_us'], stats['first_edit_to_last_ack_us'],
                              stats['median_us'], stats['first_edit_to_close_ack_us']), (777, 775, 75, 830))
            for key, bad in [('source', ''), ('external', 2), ('middle_us', 100), ('exchange_us', 22)]:
                with patch.dict(rows[1], {key: bad}), self.assertRaises(ValueError):
                    bench.check(root, result, True)
            with self.assertRaises(ValueError):
                bench.check(root, result, False)
            put(build/'revision.json', methods='1', module='m8')
            with self.assertRaises(ValueError):
                bench.check(root, result, True)
