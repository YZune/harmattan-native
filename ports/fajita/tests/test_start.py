"""Exercise the public one-command path without the network, installers or USB."""
from contextlib import redirect_stdout
from email.message import Message
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.request import ProxyHandler, Request

from paired_fixture import evidence_directory

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'scripts'))
import start
import start_host
import start_network as network
import start_phone as phone
from image import sha
import linux739
import pr13_layer
import packages


class QuickStart(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(evidence_directory())).resolve()
        self.work = self.root/'workspace'
        self.out = self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch.dict(os.environ, {'HARMATTAN_WORKSPACE': str(self.work),
                                                'GUEST_INPUTS': str(self.root/'media')}, clear=True))
        self.enterContext(patch.object(start.host_work, 'REGISTRY', self.root/'.harmattan-tmp'))
        self.enterContext(patch('shutil.disk_usage')).return_value.free = 40 << 30
        self.enterContext(patch('platform.system', return_value='Darwin'))
        self.enterContext(patch('platform.machine', return_value='arm64'))
        self.item = dict(kind='firmware', filename='guest.bin', bytes=4, sha256=sha(b'data'),
                         url='https://example.invalid/input')
        self.enterContext(patch.object(start, 'MEDIA', [self.item]))

    def test_entry_plan_does_not_write_or_open_usb(self):
        # The shell must work without an active venv, even outside the checkout.
        env = dict(os.environ, PATH=str(Path(sys.executable).parent)+os.pathsep+os.defpath)
        proc = subprocess.run(['sh', ROOT/'start'], cwd=self.root, env=env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout.splitlines()[-1])['status'], 'PLAN')
        self.assertFalse(list(self.root.iterdir()))

    def test_unsupported_usb_and_missing_media_stop_before_host_changes(self):
        with patch.object(start_host, 'prepare') as host, patch.object(phone, 'launch') as usb, \
                patch.object(start.fajita.dep, 'download') as network:
            with patch('platform.system', return_value='Linux'):
                self.assertEqual(start.main(['run', '--setup', '--fetch-media']), 2)
            for target in ('run', 'build'):
                self.assertEqual(start.main([target, '--setup']), 2)
            self.assertIn('NEED_MEDIA', self.out.getvalue())
            self.assertNotIn(str(self.root), self.out.getvalue())
            self.assertFalse(list(self.root.iterdir()))
            host.assert_not_called()
            network.assert_not_called()
            usb.assert_not_called()

    def test_optional_media_use_only_locked_urls_fail_closed_and_never_overwrite(self):
        folder = self.root/'media'
        for data in (b'bad', b'fake', b'oversize', b'data'):
            with patch.object(start.fajita.dep, 'download', return_value=io.BytesIO(data)) as get:
                if data != b'data':
                    with self.assertRaises(ValueError):
                        start.media_files(folder, True)
                    self.assertFalse(list(folder.iterdir()))
                else:
                    self.assertEqual(start.media_files(folder, True), [])
                    self.assertEqual(start.media_files(folder, True), [])
                get.assert_called_once_with(self.item['url'])
            self.assertFalse(start.host_work.REGISTRY.exists())
        (folder/'guest.bin').write_bytes(b'wrong')
        with patch.object(start.fajita.dep, 'download') as network, self.assertRaises(ValueError):
            start.media_files(folder, True)
        network.assert_not_called()
        self.assertEqual((folder/'guest.bin').read_bytes(), b'wrong')

    def test_sources_list_flat_unique_names_without_downloading(self):
        with patch.object(network, 'probe') as probe, patch.object(start.fajita.dep, 'download') as get:
            self.assertEqual(start.main(['sources', '--china']), 0)
            probe.assert_not_called()
            get.assert_not_called()
        listing = self.out.getvalue().splitlines()
        self.assertIn('downloads/guest-media/guest.bin', listing[0])
        self.assertTrue(any('downloads/public/glslang-11.0.0.tar.gz' in line for line in listing))
        config = start.fajita.dep.mirrors({'HARMATTAN_CHINA': '1'})
        for host in start.fajita.HOSTS:
            rows = network.archives(host)
            self.assertEqual(len({r.filename for r in rows}), len(rows))
            for row in rows:
                self.assertEqual(row.urls({}), (row.url,))
                self.assertEqual(row.urls(config)[-1], row.url)
                self.assertTrue(all(url.startswith('https://') for url in row.urls(config)))
                if row.origin.startswith('llvm/'):
                    self.assertIn('/llvmorg-'+start.fajita.cross.VERSION+'/'+row.filename, row.urls(config)[0])
                    self.assertEqual(len(row.urls(config)), 2)
        self.assertFalse(list(self.root.iterdir()))

    def test_overrides_keep_the_upstream_and_do_not_change_which_inputs_are_authorized(self):
        dep = start.fajita.dep
        file = self.root/'sources.json'
        file.write_text(json.dumps({'firmware': ['https://one.invalid/{file}', 'https://two.invalid/main'],
                                    'llvm': ['https://local.invalid/releases/{file}'], 'gnu': []}))
        env = {'HARMATTAN_MIRRORS': str(file), 'HARMATTAN_CHINA': '1'}
        config = dep.mirrors(env)
        self.assertIn('alpine', config)
        self.assertNotIn('alpine', dep.mirrors({'HARMATTAN_MIRRORS': str(file)}))
        original = network.archives(('Darwin', 'arm64'))
        llvm, make = original[:2]
        self.assertEqual(llvm.urls(config), ('https://local.invalid/releases/'+llvm.filename, llvm.url))
        self.assertEqual(make.urls(config), (make.url,))
        urls = network.media_urls(self.item, config)
        self.assertEqual(urls, ('https://one.invalid/guest.bin', 'https://two.invalid/main', self.item['url']))
        folder = self.root/'media'
        with patch.object(dep, 'download', side_effect=[TimeoutError(), io.BytesIO(b'data')]) as get:
            self.assertEqual(start.media_files(folder, False, config), ['guest.bin'])
            get.assert_not_called()
            self.assertEqual(start.media_files(folder, True, config), [])
            self.assertEqual([c.args[0] for c in get.call_args_list], list(urls[:2]))
        with patch.object(dep, 'download', return_value=io.BytesIO(b'fake')) as get:
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                start.media_files(self.root/'bad', True, config)
            get.assert_called_once_with(urls[0])
            self.assertFalse(list((self.root/'bad').iterdir()))

    def test_mirror_config_cannot_override_hashes_or_use_insecure_urls(self):
        invalid = [{'sha256': []}, {'llvm': 'https://example.invalid/'}, {'sdk': [False]}, []]
        invalid += [{'sdk': [url]} for url in ('http://example.invalid/qt', 'file:///qt', 'https://x:y@host/',
                                               'https://example.invalid/{hash}', 'https://example.invalid/?token=x',
                                               'https://{file}.invalid/path', 'https://host:bad/')]
        for n, value in enumerate(invalid):
            file = self.root/str(n)
            file.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, 'HARMATTAN_MIRRORS'):
                start.fajita.dep.mirrors({'HARMATTAN_MIRRORS': str(file)})

    def test_custom_package_servers_survive_china_mode(self):
        env = {'PIP_INDEX_URL': 'https://local.invalid/simple', 'RUSTUP_DIST_SERVER': 'https://local.invalid/rust'}
        with patch.dict(os.environ, env):
            self.assertEqual(start.main(['build', '--china', '--setup']), 2)
            self.assertEqual({k: os.environ[k] for k in env}, env)

    def test_mirror_falls_back_only_when_open_fails_and_keeps_the_lock(self):
        dep = start.fajita.dep
        source = dep.Source('packages/a.apk', 'alpine/a.apk', sha(b'valid'), 'APK_SOURCE')
        env = {'HARMATTAN_CHINA': '1', 'HARMATTAN_PUBLIC': str(self.root)}
        config = dep.mirrors(env)
        with patch.object(dep, 'download', side_effect=[TimeoutError(), io.BytesIO(b'valid')]) as get:
            dep.acquire(source, self.root/'one', None, True, env)
            self.assertEqual([c.args[0] for c in get.call_args_list], list(source.urls(config)))
        with patch.object(dep, 'download', return_value=io.BytesIO(b'bad')) as get:
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                dep.acquire(source, self.root/'two', None, True, env)
            get.assert_called_once_with(source.urls(config)[0])
        with patch.object(dep, 'download') as get:
            (self.root/'a.apk').write_bytes(b'valid')
            dep.acquire(source, self.root/'offline', None, False, env)
            (self.root/'a.apk').write_bytes(b'wrong')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                dep.acquire(source, self.root/'wrong', None, True, env)
            get.assert_not_called()

    def test_probe_keeps_media_head_only_and_rejects_html_and_downgrades(self):
        url = self.item['url']
        with patch.object(network, 'build_opener') as opener:
            reply = opener.return_value.open.return_value.__enter__.return_value
            reply.status = 200
            reply.headers = Message()
            reply.headers['Content-Length'] = '4'
            self.assertEqual(network.probe(('guest.bin', url, 4), direct=True), 'OK')
            handler = opener.call_args.args[1]
            self.assertIsInstance(handler, ProxyHandler)
            self.assertEqual(handler.proxies, {})
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.get_method(), 'HEAD')
            reply.read.assert_not_called()
            redirect = start.fajita.dep.SecureRedirect()
            following = redirect.redirect_request(request, None, 302, '', {}, url+'/file')
            self.assertEqual(following.get_method(), 'HEAD')
            with self.assertRaisesRegex(ValueError, 'non-HTTPS'):
                redirect.redirect_request(Request(url), None, 302, '', {}, 'http://example.invalid/file')
            reply.read.return_value = b'<html>blocked</html>'
            self.assertEqual(network.probe(('test.apk', url, None)), 'unexpected file')
            reply.read.assert_called_once_with(64)

    def test_network_and_unavailable_guest_stop_without_host_or_device_work(self):
        with patch.object(network, 'probe', side_effect=lambda s, direct: 'timeout' if s[2] else 'OK'), \
                patch.object(start_host, 'prepare') as host, patch.object(phone, 'launch') as usb, \
                patch.object(start.fajita.dep, 'download', side_effect=TimeoutError('secret')) as get:
            self.assertEqual(start.main(['network', '--china']), 1)
            self.assertEqual(json.loads(self.out.getvalue().splitlines()[-1])['unavailable'], ['guest.bin'])
            self.assertFalse(list(self.root.iterdir()))
            get.assert_not_called()
            self.assertEqual(start.main(['run', '--setup', '--china', '--fetch-media']), 2)
            self.assertIn('NEED_MEDIA', self.out.getvalue())
            self.assertNotIn('secret', self.out.getvalue())
            self.assertEqual(get.call_args.args[0], self.item['url'])
            host.assert_not_called()
            usb.assert_not_called()
            self.assertEqual(os.environ['PIP_INDEX_URL'], network.PYPI)
            self.assertEqual(os.environ['RUSTUP_DIST_SERVER'], network.RUST)

    def test_slow_transfer_reports_progress_without_private_paths_or_premature_success(self):
        data = b'a' * (256*1024)
        with patch.object(start.fajita.dep.time, 'monotonic', side_effect=[0, 21, 21, 22]), \
                self.assertRaisesRegex(ValueError, 'wrong SHA-256'):
            start.fajita.dep.verified_copy(io.BytesIO(data), self.root/'private', sha(b'other'),
                                         'public.tar.gz', len(data), downloading=True)
        progress = self.out.getvalue()
        self.assertIn('public.tar.gz 128 KiB', progress)
        self.assertNotIn('private', progress)
        self.assertNotIn('VERIFIED', progress)

    def test_dry_build_reuses_only_a_completed_base_and_has_no_device_commands(self):
        self.work.mkdir()
        commands = []
        def run(argv, **kwargs):
            step = argv[4]
            commands.append(argv[4:])
            if '--out' in argv:
                out = Path(argv[argv.index('--out')+1])
                out.mkdir()
                if step == 'prepare':
                    item, = (r for r in start.fajita.dep.plan('offline') if r.variable == 'TERMINAL_INPUTS')
                    (out/item.target).parent.mkdir()
                    (out/item.target).touch()
            return int(fail and step == 'verify')

        with patch.object(start.host_work, 'execute', side_effect=run), \
                patch.object(subprocess, 'run', return_value=SimpleNamespace(returncode=0)):
            for i, fail in enumerate((True, False, False)):
                folder = self.work/('run-'+str(i))
                folder.mkdir()
                if fail:
                    with self.assertRaisesRegex(ValueError, 'verify'):
                        start.build('python', self.work, folder, self.root, 'private', True)
                    self.assertIsNone(start.previous_image(self.work))
                else:
                    _, original, _ = start.build('python', self.work, folder, self.root, 'private', False)
                    self.assertEqual(original, self.work/'run-1/image/retail/retail-rootfs.ext4')
        self.assertNotIn('PANEL_USB_ID', os.environ)
        self.assertEqual([row[0] for row in commands if '--fetch' in row], ['prepare', 'tools'])
        self.assertEqual([row[0] for row in commands if '--reuse-from' in row], ['desktop', 'verify'])
        self.assertFalse(any('--boot' in row or '--check-phone' in row for row in commands))

    def test_old_bundles_get_one_cached_protocol_export_and_custom_paths_win(self):
        bundle = self.work/'kernel/build/bundle'
        bundle.mkdir(parents=True)
        (self.work/'tools').mkdir()
        (self.work/'inputs').mkdir()
        original = bundle/'kernel.tar'
        original.write_bytes(b'original')
        stacks, overlays, exports = [], [], []

        def run(cmd, env, **kwargs):
            if cmd[4] == 'kernel':
                exports.append(cmd)
                path = Path(cmd[cmd.index('--out')+1])/'build/bluetooth'
                path.mkdir(parents=True)
                (path/'bluetooth.ko').touch()
                (path.parent/'overlay.ko').touch()
            if cmd[4] == 'desktop':
                stacks.append(Path(env['HARMATTAN_BT_739']))
                overlays.append(Path(env['HARMATTAN_OVERLAY_739']))
                self.assertEqual(env['HARMATTAN_PR13_CACHE'], str(self.work/'.harmattan-pr13'))
            return 0

        with patch.object(start.host_work, 'execute', side_effect=run), patch.object(start, 'add_terminal'), \
                patch.object(subprocess, 'run', return_value=SimpleNamespace(returncode=0)):
            for n in range(4):
                folder = self.work/('run-'+str(n))
                folder.mkdir()
                if n == 2:
                    (bundle.parent/'bluetooth').mkdir()
                    (bundle.parent/'overlay.ko').touch()
                if n == 3:
                    os.environ['HARMATTAN_BT_739'] = str(self.root/'custom')
                    os.environ['HARMATTAN_OVERLAY_739'] = str(self.root/'custom.ko')
                start.build('python', self.work, folder, self.root, 'private', False)
        self.assertEqual(len(exports), 1)
        cached = self.work/'bluetooth-739'
        self.assertEqual(stacks, [cached, cached, bundle.parent/'bluetooth', self.root/'custom'])
        self.assertEqual(overlays, [self.work/'overlay-739.ko']*2 + [bundle.parent/'overlay.ko', self.root/'custom.ko'])
        self.assertTrue((cached/'bluetooth.ko').exists())
        self.assertEqual(original.read_bytes(), b'original')
        self.assertEqual(list(bundle.iterdir()), [original])

    def test_upgrade_adds_only_the_missing_terminal_and_never_replaces_an_input(self):
        dep = start.fajita.dep
        source = dep.Source('hw-cache/terminal.deb', 'n9/terminal.deb', sha(b'package'), 'TERMINAL_INPUTS')
        folder = self.root/'inputs'
        cache = self.root/'cache'
        target = folder/source.target
        target.parent.mkdir(mode=0o700, parents=True)
        with patch.object(dep, 'plan', return_value=[source]), patch.object(dep, 'download') as get:
            with self.assertRaisesRegex(ValueError, 'missing'):
                start.add_terminal(folder, cache, False)
            get.assert_not_called()
            get.return_value = io.BytesIO(b'wrong')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                start.add_terminal(folder, cache, True)
            self.assertFalse(target.exists())
            get.return_value = io.BytesIO(b'package')
            start.add_terminal(folder, cache, True)
            self.assertEqual(target.read_bytes(), b'package')
            target.write_bytes(b'corrupt')
            start.add_terminal(folder, cache, True)
            self.assertEqual(target.read_bytes(), b'corrupt')
            self.assertEqual(get.call_count, 2)
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                dep.check([source], folder)

    def test_no_setup_cannot_install_packages_or_run_pip(self):
        with patch.object(start_host, 'MAC', False), patch.object(start_host, 'packages', return_value=['xz']), \
                patch.object(start_host, 'install') as install, patch.object(start.fajita, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'xz'):
                start_host.prepare(self.work, self.root, setup=False, phone=False)
            install.assert_not_called()
            run.assert_not_called()

    def test_isolated_rust_install_finishes_both_targets_after_interruption(self):
        partial = SimpleNamespace(returncode=0, stdout='private-compiler\n')
        with patch.object(start_host, 'rust_ready', side_effect=[False, False, True]), \
                patch.object(start_host, 'rustup', return_value='rustup'), \
                patch.object(subprocess, 'run', return_value=partial), patch.object(start.fajita, 'run') as install:
            start_host.prepare_rust(self.work, self.root, {}, setup=True)
        install.assert_called_once()
        command, env, _ = install.call_args.args
        self.assertEqual(command[:3], ['rustup', 'toolchain', 'install'])
        self.assertEqual(set(command[command.index('--target')+1].split(',')), set(start_host.TARGETS))
        self.assertEqual(env['RUSTUP_HOME'], str(self.work/'rustup'))
        self.assertEqual(env['CARGO_HOME'], str(self.work/'cargo'))
        self.assertEqual(os.environ['FAJITA_RUSTC'], 'private-compiler')
        self.assertNotIn('RUSTUP_HOME', os.environ)

    def test_setup_installs_only_missing_packages_and_keeps_fastboot_out_of_builds(self):
        with patch.object(start_host, 'MAC', True), patch('shutil.which', return_value=None), \
                patch.object(start_host, 'locate', return_value=False), \
                patch.object(start_host, 'rust_ready', return_value=True):
            self.assertNotIn('android-platform-tools', set(start_host.packages(False)))
            self.assertIn('android-platform-tools', set(start_host.packages(True)))
        with patch.object(start_host, 'MAC', True), patch('shutil.which', return_value='brew'), \
                patch.object(start.fajita, 'run') as run:
            start_host.install(['lzo', 'android-platform-tools'], self.root)
            self.assertEqual([c.args[0] for c in run.call_args_list],
                             [['brew', 'install', 'lzo'], ['brew', 'install', '--cask', 'android-platform-tools']])
        with patch.object(start_host, 'MAC', False), patch('shutil.which', return_value='apt-get'), \
                patch.object(os, 'geteuid', return_value=1000), patch.object(start.host_work, 'checked') as apt:
            start_host.install(['liblzo2-2'], self.root)
            self.assertEqual(apt.call_args.args[0], ['sudo', 'apt-get', 'install', '-y', '--no-remove', 'liblzo2-2'])

    def test_success_status_matches_requested_action(self):
        for action, expected in [('build', 'IMAGE_VERIFIED'), ('run', 'RAM_VERIFIED')]:
            with patch.object(start_host, 'prepare'), patch.object(start, 'media_files', return_value=[]), \
                    patch.object(start, 'build', return_value=(None, None, None)), \
                    patch.object(phone, 'launch') as launch:
                self.assertEqual(start.main([action, '--setup']), 0)
                self.assertEqual(json.loads(self.out.getvalue().splitlines()[-1])['status'], expected)
                self.assertEqual(launch.call_count, int(action == 'run'))

    def test_capture_failure_never_becomes_success_or_a_second_attempt(self):
        with patch.object(start_host, 'prepare'), patch.object(start, 'media_files', return_value=[]), \
                patch.object(start, 'build', return_value=(None, None, None)), \
                patch.object(phone, 'launch', side_effect=ValueError('secret')) as launch:
            self.assertEqual(start.main(['run', '--setup']), 1)
            launch.assert_called_once()
        self.assertIn('DEVICE_STOP', self.out.getvalue())
        self.assertNotIn('secret', self.out.getvalue())
        self.assertNotIn('RAM_VERIFIED', self.out.getvalue())


def linux_status_port(parents, expected):
    """Offline model of the receiver's selection rule, using invented Linux attributes."""
    ports = {name for attributes, children in parents
             if all(attributes.get(key) == value for key, value in expected.items())
             for subsystem, name in children if subsystem == 'tty'}
    if len(ports) > 1:
        raise ValueError('ambiguous USB status interface')
    return next(iter(ports), None)


class LinuxUSBSelection(unittest.TestCase):
    """A synthetic USB parent and its (subsystem, name) children. No host discovery."""

    expected = dict(idVendor='demo-vendor', idProduct='demo-product', product='demo-status', serial='demo-a')
    unrelated = (dict(expected, serial='demo-b'), [('tty', 'ttyOther')])

    def test_one_tty_under_the_matching_parent_in_either_order(self):
        target = (self.expected, [('input', 'eventDemo'), ('tty', 'ttyStatus')])
        for tree in ([self.unrelated, target], [target, self.unrelated]):
            self.assertEqual(linux_status_port(tree, self.expected), 'ttyStatus')

    def test_wrong_parent(self):
        for field in self.expected:
            with self.subTest(field=field):
                wrong = dict(self.expected, **{field: 'different'})
                self.assertIsNone(linux_status_port([(wrong, [('tty', 'ttyStatus')])], self.expected))

    def test_matching_parent_without_tty_cannot_borrow_one(self):
        for children in ([], [('input', 'eventDemo')]):
            tree = [(self.expected, children), self.unrelated]
            self.assertIsNone(linux_status_port(tree, self.expected))

    def test_two_matching_ports_are_ambiguous(self):
        tree = [(self.expected, [('tty', 'ttyStatus'), ('tty', 'ttySecond')])]
        with self.assertRaisesRegex(ValueError, 'ambiguous USB'):
            linux_status_port(tree, self.expected)


class Phone(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(evidence_directory())).resolve()
        self.out = self.enterContext(redirect_stdout(io.StringIO()))
        self.fastboot = self.root/'test-only'
        self.fastboot.touch()
        self.enterContext(patch.dict(os.environ, {'FASTBOOT': str(self.fastboot)}, clear=True))
        self.serial = 'FixtureOnly'
        self.panel = 'HT6'+'B'*10
        ab = {'current-slot': 'b'}
        for slot in ('a', 'b'):
            ab.update({'slot-unbootable:'+slot: 'no', 'slot-successful:'+slot: 'yes', 'slot-retry-count:'+slot: '7'})
        self.state = phone.paired.FIXED | ab | {'battery-voltage': '3890'}
        self.owner = dict(model='oneplus,fajita', serial_sha256=sha(self.serial.encode()),
                          panel_usb_id=self.panel, ab=ab)
        self.image = self.root/'desktop'
        self.image.mkdir()
        self.meta = dict(hardware=dict(wifi=False, seconds=180, retail_ui=True, desktop=True, bytes=4,
                         mcompositor=True, sha256=sha(b'pack')), mode='panel', usb_id=self.panel,
                         kernel_release=linux739.RELEASE, sha256=sha(b'image'), system_ui=True,
                         display_cycle=False, ams641rw=True, panel_state=True, display_recovery=True,
                         display_recommit=False, heartbeat=True, compression='xz', page_flip=True,
                         card_cache=True, card_filter=True, card_worker=True, keyboard=True,
                         chinese=True, organiser=True, upstart='networks', pr13_setup='configured', feedback=True)
        whiteouts = pr13_layer.exclusions.whiteout_paths()
        self.meta.update(retail_sha256=pr13_layer.PIN, pr13_layer=dict(
            retail_sha256=pr13_layer.PIN, bytes=5, sha256=sha(b'layer'), plan_sha256='a'*64,
            raw_bytes=pr13_layer.retail_layer.SIZE, page_bytes=pr13_layer.retail_layer.PAGE,
            nonempty_page_bytes=pr13_layer.retail_layer.PAGE), pr13_overlay=dict(
                overlay_module_sha256=packages.OVERLAY_SHA256, excluded_games=[], offline=True,
                whiteouts=len(whiteouts), whiteouts_sha256=sha(pr13_layer._whiteouts()),
                dbus_translated=pr13_layer.DBUS_TRANSLATED, dbus_overrides=pr13_layer.DBUS_TRANSLATED+4,
                upstart_overrides=len(pr13_layer.overlay_jobs.INPUTS), boot_files=1, lifecycle=1))
        (self.image/'retail.z').write_bytes(b'layer')
        (self.image/'boot.img').write_bytes(b'image')
        (self.image/'hardware.gz').write_bytes(b'pack')
        (self.image/'manifest.json').write_text(json.dumps(self.meta))

    def test_owner_must_supply_matching_identity_and_confirm_both_slots(self):
        def read(cmd, **kwargs):
            self.assertIn(cmd[-1], ['devices', *self.state])
            self.assertTrue(cmd[1:] == ['devices'] or cmd[1:-1] == ['-s', self.serial, 'getvar'])
            data = listing if cmd[-1]=='devices' else cmd[-1]+': '+self.state[cmd[-1]]
            return SimpleNamespace(stdout=data, returncode=0)
        with patch.object(phone, 'dialog', return_value=self.serial) as owner, \
                patch.object(phone.subprocess, 'run', side_effect=read):
            for listing in ('Different fastboot', self.serial+' fastboot\nOther fastboot'):
                with self.assertRaises(ValueError):
                    phone.enroll(self.fastboot, self.panel)
            listing = self.serial+' fastboot'
            for key, value in (('unlocked', 'no'), ('slot-unbootable:a', 'yes'), ('battery-voltage', '3100')):
                with patch.dict(self.state, {key:value}), self.assertRaises(ValueError):
                    phone.enroll(self.fastboot, self.panel)
            owner.reset_mock()
            self.assertEqual(phone.enroll(self.fastboot, self.panel), self.owner)
            self.assertEqual(owner.call_count, 2)
            self.assertNotIn(self.serial, self.out.getvalue())

    def launch(self):
        phone.launch(self.root, self.root, self.image, self.root/'original', self.root/'tools', self.owner, self.panel)

    def test_reference_carries_only_identity_and_slot_pins(self):
        source = self.root/'ref'
        os.environ['HARMATTAN_PAIRING'] = str(source)
        phone.record(source, self.owner | dict(image_sha256='a'*64, ui_check=True, manual_wifi=True))
        self.assertEqual(phone.load_pairing(self.root), self.owner)
        source.write_text('{}')
        with self.assertRaises((KeyError, ValueError)):
            phone.load_pairing(self.root)

    def test_rejected_preflight_does_not_enroll_or_boot(self):
        with patch.object(phone, 'enroll', return_value=self.owner), \
                patch.object(phone.fajita, 'run', side_effect=ValueError('check failed')) as run:
            with self.assertRaisesRegex(ValueError, 'check failed'):
                phone.launch(self.root, self.root, self.image, self.root/'original', self.root/'tools', None, self.panel)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][-1], '--check-phone')
        self.assertFalse((self.root/'phone.json').exists())
        self.assertTrue((self.image/'profile.json').exists())

    def test_checks_before_one_boot_and_full_verification_afterwards(self):
        with patch.object(phone.fajita, 'run') as run:
            self.launch()
            before, boot, verification = [call.args[0] for call in run.call_args_list]
            self.assertEqual(before[-1], '--check-phone')
            self.assertEqual(boot, [*before[:-1], '--boot'])
            self.assertTrue({'--capture', '--require-hardware', '--rootfs', '--check-shader'} <= set(verification))
            self.assertIn(self.image/'status', verification)
            self.assertIn(self.root/'original', verification)
            with self.assertRaises(FileExistsError):
                self.launch()
            self.assertEqual(run.call_count, 3)
        profile = json.loads((self.image/'profile.json').read_bytes())
        self.assertEqual(profile, self.owner | dict(image_sha256=sha(b'image'), hardware_sha256=sha(b'pack'),
                                                    pr13_sha256=sha(b'layer'), wifi_calibration_readonly=False, upstart='networks'))

    def test_invalid_payload_radio_or_wrong_mode_stops_before_usb(self):
        with patch.object(phone.fajita, 'run') as run:
            for change in (dict(upstart=None), dict(upstart='hal'), dict(pr13_setup='fresh')):
                with patch.dict(self.meta, change), self.assertRaises(ValueError):
                    (self.image/'manifest.json').write_text(json.dumps(self.meta))
                    self.launch()
            for key, value in [('wifi', True), ('resident', True), ('modem_check','station'), ('seconds', 600)]:
                with patch.dict(self.meta['hardware'], {key:value}), self.assertRaises(ValueError):
                    (self.image/'manifest.json').write_text(json.dumps(self.meta))
                    self.launch()
            (self.image/'manifest.json').write_text(json.dumps(self.meta))
            (self.image/'retail.z').write_bytes(b'other')
            with self.assertRaisesRegex(ValueError, 'changed'):
                self.launch()
            (self.image/'retail.z').write_bytes(b'layer')
            (self.image/'boot.img').write_bytes(b'changed')
            with self.assertRaises(ValueError):
                self.launch()
            run.assert_not_called()
