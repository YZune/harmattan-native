"""Offline USB framing, isolated image and MyDocs operations."""
import hmac
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zlib

PORT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT))
import companion_link as link
import image
import paired_boot
import toolchain


class Companion(unittest.TestCase):
    def test_hmac_interop(self):
        if not shutil.which('pkg-config') or subprocess.run(
                ['pkg-config', '--exists', 'glib-2.0']).returncode:
            self.skipTest('needs host GLib and pkg-config for the companion auth test')
        flags = shlex.split(subprocess.check_output(
            ['pkg-config', '--cflags', '--libs', 'glib-2.0'], text=True))
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/'auth'
            subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                            PORT/'tests/companion_auth.c', *flags, '-o', exe], check=True)
            actual = subprocess.check_output([exe], text=True, timeout=5).splitlines()
        key, nonce = bytes(range(32)), bytes(range(16))
        touch = bytes([2, 0, 0x2c, 0x01, 0x37, 0x04, 0x23, 0x09])
        payload = bytes((i * 37 + 11) & 0xff for i in range(100003))
        vectors = [
            (link.HEADER.pack(b'HC01', nonce, 1, 11, 0, 0), b''),
            (link.HEADER.pack(b'HT01', nonce, 1, 2, 2, len(touch)), touch),
            (link.HEADER.pack(b'HA01', nonce, 1, 0, 0, 0), b''),
            (link.HEADER.pack(b'HC01', nonce, 3, 3, 17, len(payload)), payload),
        ]
        expected = []
        for head, body in vectors:
            mac = hmac.new(key, head, 'sha256')
            mac.update(body)
            expected.append(mac.hexdigest())
        self.assertEqual(actual, expected)

    def test_media_published_with_original_name_and_no_overwrite(self):
        client = link.Link(None, None, None, resident=True)
        with patch.object(client, '_exchange') as send:
            for path in ('Pictures/照片.JPG', 'Music/音频.mp3', 'a.jpeg'):
                send.reset_mock()
                send.side_effect = [({}, b''), ({'free': 17}, b'')]
                self.assertEqual(client.request('put', path, b'media'), ({'free': 17}, b''))
                upload, publish = send.call_args_list
                pending = upload.args[1]
                self.assertEqual(pending.rpartition('/')[:2], path.rpartition('/')[:2])
                self.assertTrue(pending.endswith('.part'))
                self.assertEqual(upload.args, ('put', pending, b'media'))
                self.assertEqual(publish.args, ('rename', pending, path.split('/')[-1].encode()))
            for failure, steps in (([link.FileError(17)], ['put']),
                                   ([None, link.FileError(17), None], ['put', 'rename', 'delete']),
                                   ([None, link.FileError(5)], ['put', 'rename']),
                                   ([None, TimeoutError()], ['put', 'rename'])):
                send.reset_mock()
                send.side_effect = failure
                with self.assertRaises((link.FileError, TimeoutError)):
                    client.request('put', 'Music/原件.mp3', b'media')
                self.assertEqual([c.args[0] for c in send.call_args_list], steps)
                self.assertEqual(len({c.args[1] for c in send.call_args_list}), 1)
            send.reset_mock()
            for path in ('Pictures/.jpeg', 'Music/a\\b.mp3', 'a\0.jpg', '中'*85+'.jpg'):
                with self.assertRaises(link.FileError):
                    client.request('put', path, b'media')
            send.assert_not_called()

    def test_negotiated_disk_capacity_and_legacy_units(self):
        key, nonce = bytes(range(32)), bytes(range(16))
        client = link.Link(key, None, None, resident=True)
        client.nonce = nonce
        client.write = lambda b: None

        def response(op, arg, status=0):
            head = link.HEADER.pack(b'HR01', nonce, client.seq+1, status, arg, 0)
            client.read = unittest.mock.Mock(side_effect=[head, b'', hmac.digest(key, head, 'sha256')])
            return client.request(op)[0]

        response('storage', 1)
        self.assertTrue(client.persistent)
        for op in ('list', 'put', 'get', 'delete', 'rename', 'mkdir'):
            self.assertEqual(response(op, 110 << 20)['free'], 110 << 30)
        self.assertEqual(response('tracks', 7)['count'], 7)
        for status in (0, 22):
            response('storage', 0, status)
            self.assertFalse(client.persistent)
            self.assertEqual(response('list', 123456)['free'], 123456)
        for status, arg in ((0, 2), (22, 1), (5, 0)):
            with self.assertRaisesRegex(ValueError, 'storage mode'):
                response('storage', arg, status)

    def test_touch_during_pending_preview(self):
        from mac import session
        waiting, received = threading.Event(), threading.Event()
        channel = unittest.mock.Mock()

        def preview(*args):
            waiting.set()
            if not received.wait(2):
                raise TimeoutError('touch blocked behind preview')
            return {}, b''

        def touch(*args):
            self.assertTrue(waiting.wait(2))
            received.set()

        channel.request.side_effect = preview
        channel.touch.send.side_effect = touch
        with tempfile.TemporaryFile() as source, patch.object(sys, 'stdin', source), patch.object(session, 'emit'):
            source.write(b'{"op":"next","length":0,"path":""}\n'
                         b'{"op":"touch","phase":"down","points":[2,300],"length":0}\n')
            source.seek(0)
            session.serve(channel)
        channel.failure.assert_not_called()
        channel.touch.send.assert_called_once_with('down', [2, 300])

    def test_contact_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/'contacts'
            bridge = toolchain.rust_library(Path(folder), 'scanout', target=None)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', PORT/'tests/companion_touch.c',
                            bridge, '-o', exe], check=True)
            subprocess.run([exe], check=True, timeout=5)

    def test_pointer_wire(self):
        key, nonce = bytes(range(32)), bytes(range(16))
        client = link.TouchChannel(None, key, nonce)
        sent = bytearray()
        client.write = sent.extend

        def reply(seq, status=0, magic=b'HA01', corrupt=False):
            head = link.HEADER.pack(magic, nonce, seq, status, 0, 0)
            tag = hmac.digest(key, head, 'sha256')
            client.read = unittest.mock.Mock(return_value=head + (bytes(32) if corrupt else tag))

        for phase, points in (('down', []), ('down', [1080, 1]), ('move', [0, -1]), ('up', [1, 2]),
                              ('move', [2, 1, 0, 2340]), ('hold', [1]), ('shell', [])):
            with self.assertRaises(ValueError):
                client.send(phase, points)
        self.assertFalse(sent)
        reply(1)
        client.send('down', [1, 2, 1079, 2339])
        self.assertEqual(link.HEADER.unpack_from(sent), (b'HT01', nonce, 1, 2, 2, 8))
        self.assertEqual(sent[-32:], hmac.digest(key, sent[:-32], 'sha256'))
        reply(2, status=16)
        with self.assertRaises(link.FileError):
            client.send('up')
        for seq, options in [(3, dict(corrupt=True)), (4, dict(magic=b'HR01')), (4, {})]:
            reply(seq, **options)
            with self.assertRaises(ValueError):
                client.send('hold')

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

    def test_usb_channels_and_empty_registry(self):
        def interface(n):
            return dict(IOObjectClass='IOUSBHostInterface', bInterfaceNumber=n,
                        IORegistryEntryChildren=[dict(IOCalloutDevice='/dev/cu.usbmodem'+str(n))])
        device = {'USB Product Name': 'Fajita Harmattan RAM', 'idVendor': 7531, 'idProduct': 260,
                  'USB Serial Number': 'demo', 'IORegistryEntryChildren': [interface(5), interface(3), interface(1)]}
        self.assertEqual(link.channels([device], 'demo'),
                         ('/dev/cu.usbmodem1', '/dev/cu.usbmodem3', '/dev/cu.usbmodem5'))
        self.assertIsNone(link.channels([dict(device, IORegistryEntryChildren=[interface(1), interface(3)])],
                                        'demo'))
        self.assertIsNone(link.channels([device], 'other'))
        direct = dict(device, IORegistryEntryChildren=[interface(3), interface(1)])
        direct['USB Product Name'] = link.RESIDENT_PRODUCT
        self.assertIsNone(link.channels([direct], 'demo'))
        self.assertIsNone(link.channels([device], 'demo', installed=True))
        self.assertEqual(link.channels([device, direct], 'demo', installed=True),
                         ('/dev/cu.usbmodem1', '/dev/cu.usbmodem3'))
        with self.assertRaises(ValueError):
            link.channels([direct, direct], 'demo', installed=True)
        with self.assertRaises(ValueError):
            link.channels([dict(direct, IORegistryEntryChildren=[interface(1), interface(3), interface(5)])],
                          'demo', installed=True)
        with patch('subprocess.check_output', return_value=b''):
            self.assertFalse(link.Link(None, None, None).find_status('demo'))
        with self.assertRaises(ValueError):
            link.channels([device, device], 'demo')
        device['IORegistryEntryChildren'].append(interface(0))
        with self.assertRaises(ValueError):
            link.channels([device], 'demo')

    def test_resident_challenge(self):
        key = bytes(range(32))
        client = link.Link(key, None, None, resident=True)
        client.nonce = bytes(range(16))
        sent = bytearray()
        client.write = sent.extend
        challenge = b'x' * 16
        for seq, payload in enumerate((challenge, b'y' * 16), 1):
            head = link.HEADER.pack(b'HR01', client.nonce, seq, 0, 0, 16)
            tag = hmac.digest(key, head + payload, 'sha256')
            client.read = unittest.mock.Mock(side_effect=[head, payload, tag])
            with patch.object(link.secrets, 'token_bytes', return_value=challenge):
                if seq == 1:
                    self.assertEqual(client.request('ping'), ({}, b''))
                    self.assertEqual(link.HEADER.unpack_from(sent)[3:], (11, 0, 16))
                else:
                    with self.assertRaisesRegex(ValueError, 'challenge'):
                        client.request('ping')
        with self.assertRaises(ValueError):
            link.Link(key, None, None).request('ping')

    def test_direct_connection_never_boots(self):
        from mac import session
        with tempfile.TemporaryDirectory() as temp:
            digest = link.stage(image.Tree(), Path(temp))
            config = dict(resident=dict(build=temp, device='demo', companion=digest))
            with patch.object(paired_boot.PairedPhone, 'boot_once') as boot, \
                    patch.object(link.Link, 'discover', return_value=('data', 'touch')) as find, \
                    patch.object(link.Link, 'run', autospec=True) as start:
                session.attach(config)
                boot.assert_not_called()
                find.assert_called_once_with('demo', installed=True)
                channel, = start.call_args.args
                self.assertEqual((channel.path, channel.input_path), ('data', 'touch'))
                with self.assertRaises(ValueError):
                    channel.attach('demo')
                config['resident']['companion'] = '0' * 64
                with self.assertRaises(ValueError):
                    session.attach(config)
                start.assert_called_once()

    def test_fresh_key_and_image_isolation(self):
        with tempfile.TemporaryDirectory() as temp:
            folder, tree = Path(temp), image.Tree()
            digest = link.stage(tree, folder)
            tree.file('init', b'/functions/acm.usb1')
            tree.file('bin/xbridge', b'/dev/ttyGS1 /etc/companion-auth')
            meta = dict(mode='panel', chinese=True, ams641rw=True, companion=digest,
                        hardware=dict(mcompositor=True, wifi=False))
            link.verify_image(tree, meta, folder)
            for change in [dict(companion_touch=True), dict(mode='ui-check'), dict(live_session={}), dict(performance=True),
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

    def test_installed_isolation(self):
        with tempfile.TemporaryDirectory() as temp:
            folder, tree = Path(temp), image.Tree()
            device = 'HT6' + 'A'*10
            digest = link.stage(tree, folder, bytes(range(32)))
            init = (device+' '+link.RESIDENT_PRODUCT+' /functions/acm.usb1 /functions/acm.usb2').encode()
            tree.file('init', init)
            tree.file('bin/xbridge', b'/dev/ttyGS0 /dev/ttyGS1 /dev/ttyGS2 /etc/companion-auth')
            hw = dict(mcompositor=True, resident=True, wifi=False, rom=dict(source='partition'))
            meta = dict(mode='standalone', usb_id=None, run_id='other', companion_id=device, companion=digest,
                        ams641rw=True, chinese=True, companion_touch=True, hardware=hw)
            link.verify_image(tree, meta, folder)
            for change in [dict(mode='panel'), dict(companion_id='HT6'+'B'*10), dict(usb_id=device),
                           dict(hardware=hw | dict(wifi=True)), dict(hardware=hw | dict(rom=dict(source='usb'))),
                           dict(hardware=hw | dict(resident=False)), dict(companion_touch=False)]:
                with self.assertRaises(ValueError):
                    link.verify_image(tree, meta | change, folder)
            del tree.rows['init']
            tree.file('init', init + b' /functions/acm.usb0')
            with self.assertRaisesRegex(ValueError, 'diagnostic'):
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
