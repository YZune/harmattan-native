"""Host checks for the 7.3.9 kernel.tar archive and the read-only 6.16.7 payload."""
from contextlib import nullcontext
import gzip
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import board
import board_fixture
import build_linux739
import feedback
import hardware
import image
import linux739
import packages
import sensors

LEGACY = linux739.LEGACY_RELEASE
RELEASE = linux739.RELEASE
BASE_MODULES = ('gpi', 'rmi_core', 'rmi_i2c', 'bq27xxx_battery', 'bq27xxx_battery_i2c')

def tar_bytes(entries, mode='w:'):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=mode) as archive:
        for path, data in sorted(entries.items()):
            info = tarfile.TarInfo(path)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()

def apk_bytes(entries):
    """Build an APK v2-shaped file with signature, metadata and gzip tar streams."""
    return (gzip.compress(b'signature', mtime=0) + gzip.compress(b'metadata', mtime=0) +
            tar_bytes(entries, 'w:gz'))

def archive_file(folder, name, entries):
    data = tar_bytes(entries)
    path = folder/name
    path.write_bytes(data)
    return path, dict(release=RELEASE, sha256=image.sha(data))

def kernel_tar(modules=()):
    entries = {'boot/vmlinuz': b'kernel',
               'boot/dtbs/qcom/sdm845-oneplus-fajita.dtb': b'dtb'}
    entries.update({'modules/'+name+'.ko': board_fixture.build_module(name, RELEASE)
                    for name in modules})
    return tar_bytes(entries)

class KernelBundle(unittest.TestCase):
    def test_kernel_archive_and_module_fail_closed(self):
        good = board_fixture.build_module('example_drv', RELEASE)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path, pin = archive_file(folder, 'kernel.tar', {'modules/example_drv.ko': good})
            with packages.kernel_archive(path, pin) as archive:
                names = archive.getnames()
                self.assertEqual(names, ['modules/example_drv.ko'])
                self.assertEqual(packages.kernel_module(archive, names, pin, 'example_drv'), good)
                for bad in (None, dict(sha256=pin['sha256']),
                            dict(release=LEGACY, sha256=pin['sha256'])):
                    with self.subTest(kind='archive', pin=bad), self.assertRaisesRegex(
                            ValueError, '7.3.9 release pin'):
                        packages.kernel_archive(path, bad)
                    with self.subTest(kind='module', pin=bad), self.assertRaisesRegex(
                            ValueError, '7.3.9 release pin'):
                        packages.kernel_module(archive, names, bad, 'example_drv')
            apk = apk_bytes({'boot/vmlinuz': b'kernel'})
            apk_path = folder/'kernel.apk'
            apk_path.write_bytes(apk)
            with self.assertRaisesRegex(ValueError, 'invalid 7.3.9 kernel archive'):
                packages.kernel_archive(apk_path, dict(release=RELEASE, sha256=image.sha(apk)))
            for name, entries, message in (
                    ('zst', {'modules/example_drv.ko.zst': good},
                     r'expected one 7\.3\.9 module example_drv\.ko'),
                    ('dup', {'modules/example_drv.ko': good, 'other/example_drv.ko': good},
                     r'expected one 7\.3\.9 module example_drv\.ko'),
                    ('missing', {'modules/other.ko': good},
                     r'expected one 7\.3\.9 module example_drv\.ko')):
                bad_path, bad_pin = archive_file(folder, name+'.tar', entries)
                with self.subTest(entries=name), \
                        packages.kernel_archive(bad_path, bad_pin) as archive, \
                        self.assertRaisesRegex(ValueError, message):
                    packages.kernel_module(archive, archive.getnames(), bad_pin, 'example_drv')

    def test_locked_kernel_apk_payload_still_seeds_config(self):
        config = b'CONFIG_COMPAT=y\nCONFIG_QCOM_IPA=m\n'
        apk = apk_bytes({'boot/vmlinuz': board_fixture.kernel_image(config),
                         'boot/dtbs/qcom/sdm845-oneplus-fajita.dtb': b'dtb'})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'kernel.apk'
            path.write_bytes(apk)
            pin = dict(source='linux-postmarketos-qcom-sdm845.apk', sha256=image.sha(apk))
            with packages.payload(path, pin) as archive:
                vmlinuz = archive.extractfile('boot/vmlinuz').read()
                self.assertEqual(archive.extractfile(
                    'boot/dtbs/qcom/sdm845-oneplus-fajita.dtb').read(), b'dtb')
            extracted = board.extract_config(vmlinuz)
            self.assertEqual(extracted, config)
            seeded = build_linux739.seed_config(extracted)
            self.assertIn('CONFIG_COMPAT=y\n', seeded)
            self.assertIn('CONFIG_QCOM_IPA=n\n', seeded)
            with self.assertRaisesRegex(ValueError, 'checksum'):
                packages.payload(path, dict(sha256='0'*64))

    def test_prepare_requires_explicit_kernel_path_and_strict_pin(self):
        tar_data, musl = kernel_tar(BASE_MODULES), apk_bytes({})
        apk = apk_bytes({'boot/vmlinuz': b'kernel'})
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            cache = folder/'packages'
            (cache/'linux-739').mkdir(parents=True)
            for path, data in ((cache/'linux-739'/'kernel.tar', tar_data),
                               (cache/'musl.apk', musl), (cache/'kernel.apk', apk),
                               (folder/'kernel.tar', tar_data)):
                path.write_bytes(data)
            kernel_path, apk_path, dest = folder/'kernel.tar', cache/'kernel.apk', folder/'dest'
            dest.mkdir()
            lock = {'kernel.apk': dict(release=RELEASE, sha256=image.sha(tar_data)),
                    'musl.apk': dict(sha256=image.sha(musl))}
            # Required keyword; no cache/linux-739 fallback even when present.
            with self.assertRaises(TypeError):
                packages.prepare(cache, lock, dest, image.Tree())
            with self.assertRaisesRegex(ValueError, r'explicit 7\.3\.9 kernel\.tar path'):
                packages.prepare(cache, lock, dest, image.Tree(), kernel=None)
            tree = image.Tree()
            self.assertEqual(packages.prepare(cache, lock, dest, tree, kernel=kernel_path),
                             (b'kernel', b'dtb'))
            self.assertIn('gpi.ko', tree.rows)
            for bad_pin in (dict(sha256=lock['kernel.apk']['sha256']),
                            dict(release=LEGACY, sha256=lock['kernel.apk']['sha256'])):
                with self.subTest(pin=bad_pin), self.assertRaisesRegex(
                        ValueError, '7.3.9 release pin'):
                    packages.prepare(cache, lock | {'kernel.apk': bad_pin},
                                     dest, image.Tree(), kernel=kernel_path)
            apk_pin = dict(release=RELEASE, sha256=image.sha(apk))
            with self.assertRaisesRegex(ValueError, 'invalid 7.3.9 kernel archive'):
                packages.prepare(cache, lock | {'kernel.apk': apk_pin},
                                 dest, image.Tree(), kernel=apk_path)
            hw = {'hardware': {'packages': {name+'.apk': {} for name in hardware.HEADERS},
                               'modules': {}}}
            with patch.object(hardware, 'files', return_value={}), \
                    patch.object(hardware, 'payload', return_value=nullcontext(())):
                for kernel, pin, message, name in (
                        (kernel_path, dict(sha256=image.sha(tar_data)),
                         '7.3.9 release pin', 'scratch'),
                        (apk_path, apk_pin, 'invalid 7.3.9 kernel archive', 'scratch2')):
                    with self.subTest(kernel=kernel.name), \
                            self.assertRaisesRegex(ValueError, message):
                        hardware.prepare(image.Tree(), cache, kernel,
                                         hw | {'packages': {'kernel.apk': pin}}, folder/name, False)

    def test_retired_panel_guidance_points_to_build_linux739(self):
        with tempfile.TemporaryDirectory() as tmp:
            panel, tree = Path(tmp)/'fajita_ams641rw.ko', image.Tree()
            for select, pins in ((sensors.select, {'apds': {}, 'accel': {}}),
                                 (feedback.select, {})):
                with self.subTest(module=select.__module__), self.assertRaisesRegex(
                        ValueError, 'run build_linux739.py') as caught:
                    select(None, tree, panel, pins)
                self.assertNotIn('build_panel.py', str(caught.exception))
            panel.with_name('fajita_apds.ko').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, r'rebuild apds with build_linux739\.py'):
                sensors.select(None, tree, panel, {'apds': dict(sha256='0'*64), 'accel': {}})


if __name__ == '__main__':
    unittest.main()
