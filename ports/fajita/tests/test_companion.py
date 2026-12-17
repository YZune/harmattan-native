"""Offline USB framing, isolated image and MyDocs operations."""
import hmac
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

PORT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT))
import companion_link as link
import image
import paired_boot


class Companion(unittest.TestCase):
    def test_preview_publication(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/'preview'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-pthread', '-O2',
                            PORT/'tests/companion_preview.c', '-o', exe], check=True)
            subprocess.run([exe], check=True, timeout=10)

    def test_preview_poll_and_restart(self):
        key, nonce = bytes(range(32)), bytes(range(16))
        client = link.Link(key, None, None)
        client.nonce = nonce
        frame = bytes(360*780*4)
        packed = zlib.compress(frame)

        def reply(op, body, codec=0, bad=False):
            sent = bytearray()
            client.write = sent.extend
            head = link.HEADER.pack(b'HR01', nonce, client.seq+1, 0, codec, len(body))
            tag = hmac.digest(key, head+body, 'sha256')
            client.read = unittest.mock.Mock(side_effect=[head, body, bytes(32) if bad else tag])
            result = client.request(op)
            self.assertEqual(link.HEADER.unpack_from(sent)[3:], (7, int(link.zstd is not None) |
                             (2 if op == 'next' else 0), 0))
            self.assertEqual(sent[-32:], hmac.digest(key, sent[:-32], 'sha256'))
            return result[1]

        with self.assertRaises(ValueError):
            reply('next', b'')
        with self.assertRaises(ValueError):
            reply('preview', b'')
        with patch.object(link, 'zstd', None):
            self.assertEqual(reply('preview', packed), frame)
            self.assertEqual(reply('next', b''), b'')
            self.assertEqual(reply('next', packed), b'')
            with self.assertRaises(ValueError):
                reply('next', packed, 1)
        with self.assertRaises(ValueError):
            reply('next', b'', bad=True)
        with self.assertRaises(ValueError):
            reply('next', b'', 1)
        self.assertEqual(reply('preview', packed), frame)
        changed = b'x' + frame[1:]
        self.assertEqual(reply('next', zlib.compress(changed)), changed)

    @unittest.skipUnless(link.zstd, 'requires Python with compression.zstd')
    def test_bounded_zstd(self):
        frame = bytes(360*780*4)
        data = link.zstd.compress(frame)
        self.assertEqual(link.pixels(data, 'preview', 1), frame)
        for wrong in (data[:-1], data + data, link.zstd.compress(frame+b'x')):
            with self.assertRaises(ValueError):
                link.pixels(wrong, 'preview', 1)
        with self.assertRaises(ValueError):
            link.pixels(data, 'screen', 1)

    def test_files(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/'files'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', PORT/'tests/companion_files.c',
                            '-o', exe], check=True)
            subprocess.run([exe], cwd=folder, check=True, timeout=5)

    def test_usb_pair_and_empty_registry(self):
        def interface(n):
            return dict(IOObjectClass='IOUSBHostInterface', bInterfaceNumber=n,
                        IORegistryEntryChildren=[dict(IOCalloutDevice='/dev/cu.usbmodem'+str(n))])
        device = {'USB Product Name': 'Fajita Harmattan RAM', 'idVendor': 7531, 'idProduct': 260,
                  'USB Serial Number': 'demo', 'IORegistryEntryChildren': [interface(3), interface(1)]}
        self.assertEqual(link.channels([device], 'demo'), ('/dev/cu.usbmodem1', '/dev/cu.usbmodem3'))
        self.assertIsNone(link.channels([device], 'other'))
        with patch('subprocess.check_output', return_value=b''):
            self.assertFalse(link.Link(None, None, None).find_status('demo'))
        with self.assertRaises(ValueError):
            link.channels([device, device], 'demo')
        device['IORegistryEntryChildren'].append(interface(0))
        with self.assertRaises(ValueError):
            link.channels([device], 'demo')

    def test_fresh_key_and_image_isolation(self):
        with tempfile.TemporaryDirectory() as temp:
            folder, tree = Path(temp), image.Tree()
            digest = link.stage(tree, folder)
            tree.file('init', b'/functions/acm.usb1')
            tree.file('bin/xbridge', b'/dev/ttyGS1 /etc/companion-auth')
            meta = dict(mode='panel', chinese=True, ams641rw=True, companion=digest,
                        hardware=dict(mcompositor=True, wifi=False))
            link.verify_image(tree, meta, folder)
            for change in [dict(mode='ui-check'), dict(live_session={}), dict(performance=True),
                           dict(hardware=dict(mcompositor=True, wifi=False, resident=True)), dict(probe='launch')]:
                with self.assertRaises(ValueError):
                    link.verify_image(tree, meta | change, folder)
            with self.assertRaises(ValueError):
                link.verify_image(tree, {}, folder)
            with self.assertRaisesRegex(ValueError, 'companion launcher'):
                paired_boot.PairedPhone.boot_once(None, folder, meta)
            (folder/'companion.key').chmod(0o644)
            with self.assertRaises(ValueError):
                link.verify_image(tree, meta, folder)

    def test_validate_response_before_decoding(self):
        key, nonce = bytes(range(32)), bytes(range(16))
        record = link.ENTRY.pack(0, 3, 29) + '图'.encode()

        def request(seq=1, corrupt=False, status=0, body=record):
            client = link.Link(key, None, None)
            client.nonce = nonce
            sent = bytearray()
            client.write = sent.extend
            head = link.HEADER.pack(b'HR01', nonce, seq, status, 64, len(body))
            tag = hmac.digest(key, head+body, 'sha256')
            client.read = unittest.mock.Mock(side_effect=[head, body, bytes(32) if corrupt else tag])
            result = client.request('list', 'Music')
            self.assertEqual(sent[-32:], hmac.digest(key, sent[:-32], 'sha256'))
            self.assertEqual(sent[link.HEADER.size:-32], b'Music')
            return result
        self.assertEqual(request()[0], dict(free=64, items=[dict(name='图', size=29, folder=False)]))
        for kwargs in (dict(seq=2), dict(corrupt=True), dict(body=record[:-1]), dict(body=record[:-3]+b'../')):
            with self.assertRaises(ValueError):
                request(**kwargs)
        with self.assertRaises(link.FileError):
            request(status=17, body=b'')

    def test_bounded_screen(self):
        frame = bytes(360*780*4)
        data = zlib.compress(frame)
        self.assertEqual(link.pixels(data, 'preview'), frame)
        for wrong in (data[:-1], data+b'x', zlib.compress(frame+b'x')):
            with self.assertRaises(ValueError):
                link.pixels(wrong, 'preview')
