"""Retained images are independent of eviction and of device authorization."""
import errno
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import image
import image_store as store
from paired_fixture import evidence_directory


class ImageStore(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(evidence_directory()))
        self.objects = self.root/store.DIRECTORY

    def test_private_linux_clone_never_links_or_overwrites_on_fallback(self):
        source, dest = self.root/'input', self.root/'output'
        source.write_bytes(b'keep')
        source.chmod(0o400)
        with patch.object(sys, 'platform', 'linux'):
            for number in (errno.EXDEV, errno.ENOTTY, errno.ENOTSUP, errno.EINVAL):
                with patch.object(store.fcntl, 'ioctl', side_effect=OSError(number, 'unsupported')):
                    self.assertFalse(store.clone_private(source, dest))
                    self.assertFalse(dest.exists())
            with patch.object(store.fcntl, 'ioctl', side_effect=OSError(errno.ENOSPC, 'full')):
                with self.assertRaises(OSError):
                    store.clone_private(source, dest)
            self.assertFalse(dest.exists())
            dest.symlink_to(source)
            with self.assertRaises(FileExistsError):
                store.clone_private(source, dest)
        self.assertEqual(source.read_bytes(), b'keep')
        self.assertEqual(source.stat().st_mode & 0o777, 0o400)

    def publish(self, name='first', *, power=False, reuse=False):
        stage = self.root/(name+'-stage')
        run = self.root/name
        stage.mkdir()
        run.mkdir(mode=0o700)
        boot = name.encode()
        payload = b'pack'
        package = 'system_b.img' if power else 'hardware.gz'
        hw = dict(sha256=image.sha(payload))
        if power:
            hw = dict(rom=hw | dict(source='usb'))
        meta = dict(sha256=image.sha(boot), hardware=hw, power_check=power)
        files = {'boot.img': boot, package: payload, 'manifest.json': json.dumps(meta).encode()}
        for key, data in files.items():
            if reuse and key == package:
                store.write_product(stage/key, data, store=self.objects)
                self.assertTrue((stage/key).samefile(self.objects/image.sha(data)))
            else:
                (stage/key).write_bytes(data)
                (stage/key).chmod(0o600)
        store.publish(stage, run, self.objects, files)
        for key in files:
            (stage/key).unlink()
        return run

    def test_staged_ram_and_power_share_only_matching_sealed_payloads(self):
        self.publish()
        for power in (False, True):
            run = self.publish('reuse-'+str(power), power=power, reuse=True)
            self.assertEqual(store.recover(run, self.objects), 0)
            self.assertEqual((self.objects/image.sha(b'pack')).stat().st_mode & 0o777, 0o400)
        payload = self.root/'hardware.gz'
        store.write_product(payload, b'new', store=self.objects)
        self.assertEqual(payload.read_bytes(), b'new')
        self.assertEqual(payload.stat().st_nlink, 1)
        payload.unlink()
        bad = self.objects/image.sha(b'pack')
        bad.unlink()
        bad.write_bytes(b'fake')
        bad.chmod(0o400)
        with self.assertRaisesRegex(ValueError, 'corrupt'):
            store.write_product(payload, b'pack', store=self.objects)
        self.assertFalse(payload.exists())

    def test_unrelated_read_only_link_is_not_a_stored_payload(self):
        self.publish()
        stage = self.root/'staged'
        stage.mkdir()
        outside = self.root/'keep'
        outside.write_bytes(b'pack')
        outside.chmod(0o400)
        (stage/'hardware.gz').hardlink_to(outside)
        run = self.root/'new'
        run.mkdir(mode=0o700)
        with self.assertRaisesRegex(ValueError, 'unexpected shared'):
            store.publish(stage, run, self.objects, ['hardware.gz'])
        self.assertEqual(outside.stat().st_mode & 0o777, 0o400)
        self.assertFalse((run/store.RECEIPT).exists())

    def test_comparison_keeps_real_mismatch_and_checks_cloned_bytes(self):
        source = self.root/'reference'
        source.write_bytes(b'right')
        target = self.root/'boot.img'
        def save(data):
            store.write_product(target, data, reference={target.name: (source, image.sha(b'right'))})
        with patch.object(store, 'clone_private', side_effect=AssertionError):
            save(b'wrong')
        self.assertEqual(target.read_bytes(), b'wrong')
        target.unlink()
        with patch.object(store, 'clone_private', return_value=False):
            save(b'right')
        self.assertFalse(source.samefile(target))
        self.assertEqual(target.read_bytes(), b'right')
        target.unlink()
        with patch.object(store, 'clone_private', side_effect=lambda src, dst: dst.write_bytes(b'wrong')):
            with self.assertRaisesRegex(ValueError, 'changed comparison'):
                save(b'right')
        self.assertEqual(source.read_bytes(), b'right')

    def test_deduplicate_and_restore_missing_files_without_changing_evidence(self):
        run = self.publish()
        other = self.publish('second')
        self.assertEqual(len(list(self.objects.iterdir())), 5)
        self.assertEqual((run/'hardware.gz').stat().st_mode & 0o777, 0o400)
        for name in ('ui-check-requested', 'profile.json', 'return.json'):
            (run/name).write_bytes(b'keep')
        for name in ('boot.img', 'hardware.gz', 'manifest.json'):
            (run/name).unlink()
        with self.assertRaisesRegex(ValueError, 'missing'):
            store.recover(run, self.objects)
        self.assertEqual(store.recover(run, self.objects, restore=True), 3)
        self.assertEqual(store.recover(other, self.objects), 0)
        self.assertEqual((run/'boot.img').read_bytes(), b'first')
        for name in ('ui-check-requested', 'profile.json', 'return.json'):
            self.assertEqual((run/name).read_bytes(), b'keep')

    def test_read_only_fallback_and_power_envelope(self):
        with patch.object(sys, 'platform', 'other'):
            run = self.publish(power=True)
        pack = run/'system_b.img'
        self.assertTrue(pack.samefile(self.objects/image.sha(b'pack')))
        pack.unlink()
        self.assertEqual(store.recover(run, self.objects, restore=True), 1)
        self.assertEqual(pack.read_bytes(), b'pack')

    def test_recovery_finds_wrapped_desktops_and_the_original_sibling_store(self):
        for name in ('manual/desktop', 'quick/image/desktop'):
            desktop = self.root/name
            desktop.parent.mkdir(parents=True)
            run = self.publish(name.split('/')[0]+'-source')
            run.rename(desktop)
            (desktop/'boot.img').unlink()
            self.assertEqual(store.recover(desktop, restore=True), 1)
            self.assertTrue((desktop/'hardware.gz').samefile(self.objects/image.sha(b'pack')))
        run = self.publish('old')
        with patch.object(store, 'default_store', return_value=self.root/'new-store'):
            self.assertEqual(store.recover(run), 0)

    def test_corrupt_or_linked_object_cannot_supply_a_recovery(self):
        run = self.publish()
        (run/'boot.img').unlink()
        obj = self.objects/image.sha(b'pack')
        obj.unlink()
        obj.write_bytes(b'bad!')
        obj.chmod(0o400)
        with self.assertRaisesRegex(ValueError, 'corrupt'):
            store.recover(run, self.objects, restore=True)
        self.assertFalse((run/'boot.img').exists())
        obj.unlink()
        obj.symlink_to(run/'hardware.gz')
        with self.assertRaises(OSError):
            store.recover(run, self.objects, restore=True)

    def test_no_overwrite_on_conflict_and_no_path_from_receipt(self):
        run = self.publish()
        dest = run/'boot.img'
        dest.unlink()
        dest.write_bytes(b'different')
        dest.chmod(0o400)
        with self.assertRaisesRegex(ValueError, 'overwrite'):
            store.recover(run, self.objects, restore=True)
        self.assertEqual(dest.read_bytes(), b'different')
        (run/store.RECEIPT).write_text(json.dumps({'../elsewhere': 'a'*64}))
        with self.assertRaisesRegex(ValueError, 'unexpected'):
            store.recover(run, self.objects, restore=True)
        self.assertFalse((self.root/'elsewhere').exists())

    def test_public_or_linked_store_cannot_be_used(self):
        self.objects.mkdir(mode=0o755)
        self.objects.chmod(0o755)
        with self.assertRaises(ValueError):
            self.publish()
        self.objects.rmdir()
        self.objects.symlink_to(self.root)
        with self.assertRaises(ValueError):
            self.publish('another')
