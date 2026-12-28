"""Checks for the original PR1.3 Angry Birds selection, install and verification."""
import json
import os
from pathlib import Path
import stat
import sys
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import angrybirds
import hardware
import image
from shared import retail


class _Retail:
    def __init__(self):
        self.items = set()

    def include(self, source, target=None, executable=False):
        self.items.add(('include', source, target, executable))

    def subtree(self, directory, keep=lambda _: True, executable=False):
        self.items.add(('subtree', directory, executable))


def _synthetic():
    lua = angrybirds.DATA + '/scripts/gamelogic.lua'
    exe = (angrybirds.BINARY, angrybirds.LIB)
    origin = {angrybirds.LIB: '/usr/lib/libQtConnectivity.so.1.2.1'}
    exec_line = (b'Exec=/opt/rovio/angrybirdsfreemagic/bin/angrybirdsfreemagic '
                 b'-graphicssystem meego\n')
    data = {
        angrybirds.BINARY: b'bin',
        angrybirds.DESKTOP: b'[Desktop Entry]\nX-Maemo-Service=' +
                            angrybirds.BUS_NAME.encode() + b'\n' + exec_line,
        angrybirds.SERVICE: b'[D-BUS Service]\nName=' +
                            angrybirds.BUS_NAME.encode() + b'\n' + exec_line,
        angrybirds.ICON: b'icon', lua: b'lua', angrybirds.LIB: b'lib',
    }
    tree = image.Tree()
    for name, payload in data.items():
        tree.file(name, payload, 0o755 if name in exe else 0o644)
    angrybirds.install(tree)
    locks = {name: (0o755 if name in exe else 0o644, len(payload), image.sha(payload),
                    origin.get(name, '/' + name)) for name, payload in data.items() if name != lua}
    meta = dict(sources={name: dict(source=locks[name][3] if name in locks else '/' + name,
                                     sha256=image.sha(payload)) for name, payload in data.items()})
    count, digest = angrybirds._manifest(
        [(n, 0o755 if n in exe else 0o644, len(p), image.sha(p))
         for n, p in data.items() if n != angrybirds.LIB])
    return tree, meta, locks, count, digest


def _file(tree, meta, name, payload=b'', mode=0o644):
    tree.file(name, payload, mode)
    meta['sources'][name] = dict(source='/' + name, sha256=image.sha(payload))


def _entry(tree, name, *, payload=None, mode=None):
    old = tree.rows[name]
    tree.rows[name] = image.Entry(old.mode if mode is None else mode,
                                  old.data if payload is None else payload)


class AngryBirdsTests(unittest.TestCase):
    def test_selection_and_install_outputs(self):
        fake = _Retail()
        angrybirds.select(fake)
        self.assertEqual(fake.items, {
            ('include', '/' + angrybirds.BINARY, None, True),
            ('include', '/' + angrybirds.DESKTOP, None, False),
            ('include', '/' + angrybirds.SERVICE, None, False),
            ('include', '/' + angrybirds.ICON, None, False),
            ('subtree', '/' + angrybirds.DATA, False)})
        tree = image.Tree()
        angrybirds.install(tree)
        self.assertEqual([tree.rows[n].mode for n in ('var/opt', 'var/opt/rovio', angrybirds.DATA_DIR)],
                         [stat.S_IFDIR | 0o755, stat.S_IFDIR | 0o755, stat.S_IFDIR | 0o700])

    def test_enabled_accepts_other_software_and_rejects_changes(self):
        tree, meta, locks, count, digest = _synthetic()
        for name in ('opt/other/file', 'opt/rovio/other/file', 'var/opt/other/file',
                     'var/opt/rovio/other/file', 'lib/libother.so.1'):
            _file(tree, meta, name, b'other')
        with patch.multiple(angrybirds, ORIGINALS=locks, PAYLOAD_COUNT=count,
                            PAYLOAD_SHA256=digest):
            angrybirds.verify(tree, meta, True)
        lua = angrybirds.DATA + '/scripts/gamelogic.lua'
        cases = {
            'missing_original': lambda t,m,l: t.rows.pop(angrybirds.BINARY),
            'changed_original': lambda t,m,l: _entry(t, angrybirds.BINARY, payload=b'x'),
            'original_mode': lambda t,m,l: _entry(t, angrybirds.ICON, mode=stat.S_IFREG | 0o755),
            'missing_lib': lambda t,m,l: t.rows.pop(angrybirds.LIB),
            'changed_lib': lambda t,m,l: _entry(t, angrybirds.LIB, payload=b'x'),
            'lib_mode': lambda t,m,l: _entry(t, angrybirds.LIB, mode=stat.S_IFREG | 0o644),
            'lib_source': lambda t,m,l: m['sources'][angrybirds.LIB].update(source='/usr/lib/x'),
            'changed_resource': lambda t,m,l: _entry(t, lua, payload=b'Xua'),
            'empty_resource': lambda t,m,l: _entry(t, lua, payload=b''),
            'resource_mode': lambda t,m,l: _entry(t, lua, mode=stat.S_IFREG | 0o755),
            'resource_source': lambda t,m,l: m['sources'][lua].update(source='/tmp/lua'),
            'resource_sha': lambda t,m,l: m['sources'][lua].update(sha256='0' * 64),
            'extra_resource': lambda t,m,l: _file(t, m, angrybirds.DATA + '/extra.bin'),
            'extra_dir': lambda t,m,l: t.directory(angrybirds.DATA + '/extra'),
            'extra_source': lambda t,m,l: m['sources'].update(
                {angrybirds.DATA + '/extra': dict(source='/x', sha256='0' * 64)}),
            'data_dir_mode': lambda t,m,l: _entry(t, angrybirds.DATA_DIR, mode=stat.S_IFDIR | 0o777),
            'data_dir_child': lambda t,m,l: _file(
                t, m, angrybirds.DATA_DIR + '/save.lua', b'data', 0o600),
            'doc_row': lambda t,m,l: _file(t, m, angrybirds.DOC + '/changelog.gz', b'x'),
            'policy_row': lambda t,m,l: _file(t, m, angrybirds.SYS_POLICY, b'x'),
            'pulse_policy_row': lambda t,m,l: _file(t, m, angrybirds.PULSE_POLICY, b'x'),
            'doc_source': lambda t,m,l: m['sources'].update(
                {angrybirds.DOC + '/changelog.gz': dict(source='/x', sha256='0' * 64)})}
        for label, mutate in cases.items():
            tree, meta, locks, count, digest = _synthetic()
            mutate(tree, meta, locks)
            with self.subTest(case=label), patch.multiple(
                    angrybirds, ORIGINALS=locks, PAYLOAD_COUNT=count, PAYLOAD_SHA256=digest):
                with self.assertRaises(ValueError):
                    angrybirds.verify(tree, meta, True)

    def test_shared_desktop_and_archived_game_free_resources(self):
        tree, meta, *_ = _synthetic()
        sources = meta['sources']
        path = angrybirds.DATA + '/scripts/gamelogic.lua'
        self.assertEqual(hardware.desktop_resources(tree, sources, game=False), {})
        data = hardware.desktop_resources(tree, sources)
        self.assertEqual(set(data), {path})
        self.assertEqual(hardware.permissions(path), 0o644)
        del tree.rows[path]
        with self.assertRaises(ValueError):
            hardware.check_resources(tree, data, sources)
        hardware.check_resources(tree, data, sources, game=True)

    def test_profile_rejects_partial_install_or_probe_leak(self):
        tree, meta, locks, count, digest = _synthetic()
        tree.file('init', b'/var/opt/rovio/angrybirdsfreemagic')
        tree.file('bin/load-pack', b'/opt/rovio/angrybirdsfreemagic/data/')
        tree.file('bin/xbridge', b'angrybirdsfreemagic')
        meta['angry_birds'] = True
        with patch.multiple(angrybirds, ORIGINALS=locks, PAYLOAD_COUNT=count, PAYLOAD_SHA256=digest):
            for link, driver in angrybirds.DRIVERS.items():
                with self.assertRaises(ValueError):
                    angrybirds.verify_profile(tree, meta)
                tree.link(link, '/'+driver)
            angrybirds.verify_profile(tree, meta)
            with self.assertRaises(ValueError):
                angrybirds.verify_profile(tree, meta | dict(probe='angrybirds'))
            tree.file('bin/game-audio', b'observer', 0o755)
            with self.assertRaises(ValueError):
                angrybirds.verify_profile(tree, meta)
            for path in ('init', 'bin/xbridge'):
                _entry(tree, path, payload=tree.resolve(path)+b'\0/run/game-view')
            angrybirds.verify_profile(tree, meta | dict(probe='angrybirds'))

    def test_disabled_scope(self):
        tree, meta = image.Tree(), dict(sources={})
        for name in ('usr/bin/other', 'opt/other/file', 'var/opt/other/file',
                     'lib/libQtConnectivity.so.1'):
            _file(tree, meta, name, b'other', 0o755 if name.startswith(('usr/bin/', 'lib/')) else 0o644)
        angrybirds.verify(tree, meta, False)
        angrybirds.verify(tree, {}, False)
        for name, mode in ((angrybirds.BINARY, 0o755), (angrybirds.DESKTOP, 0o644),
                           (angrybirds.SERVICE, 0o644), (angrybirds.ICON, 0o644),
                           (angrybirds.DATA + '/scripts/gamelogic.lua', 0o644),
                           (angrybirds.DATA_DIR, stat.S_IFDIR | 0o700),
                           (angrybirds.DOC + '/changelog.gz', 0o644),
                           (angrybirds.SYS_POLICY, 0o644), (angrybirds.PULSE_POLICY, 0o644)):
            with self.subTest(path=name):
                bad = image.Tree()
                if stat.S_ISDIR(mode):
                    bad.directory(name, mode & 0o777)
                else:
                    bad.file(name, b'x', mode & 0o777)
                with self.assertRaises(ValueError):
                    angrybirds.verify(bad, {}, False)
        for path in (angrybirds.DESKTOP, angrybirds.ROOT + '/bin/a', angrybirds.DATA_DIR + '/x',
                     angrybirds.DOC + '/c'):
            with self.subTest(source=path), self.assertRaises(ValueError):
                angrybirds.verify(image.Tree(), dict(sources={
                    path: dict(source='/x', sha256='0' * 64)}), False)

    def test_real_ext4_selection_install_and_verify(self):
        rootfs = Path(os.environ.get('HARMATTAN_TEST_ROOTFS', ''))
        debugfs = os.environ.get('HARMATTAN_DEBUGFS')
        if not rootfs.is_file() or not debugfs or not Path(debugfs).is_file():
            self.skipTest('original PR1.3 ext4 or debugfs is not available')
        lock = json.loads((SRC / 'inputs.json').read_bytes())
        source = retail.Retail(rootfs, lock['retail_rootfs'])
        angrybirds.select(source)
        self.assertEqual(len(source.index), angrybirds.PAYLOAD_COUNT)
        self.assertEqual(sum(n.startswith(angrybirds.DATA + '/') for n in source.index),
                         angrybirds.DATA_COUNT)
        self.assertFalse(any(n.startswith(('usr/share/doc/', 'usr/share/policy/',
                                           'opt/gof2', 'opt/realgolf2011')) for n in source.index))
        tree = image.Tree()
        source.install(tree)
        angrybirds.install(tree)
        meta = dict(sources=source.origins, angry_birds=True, hardware={'desktop': True})
        angrybirds.verify(tree, meta, True)
        lib = source.index[angrybirds.LIB]
        self.assertEqual((lib[0], lib[3]), ('/usr/lib/libQtConnectivity.so.1.2.1', True))
        self.assertEqual(tree.rows[angrybirds.DATA_DIR].mode, stat.S_IFDIR | 0o700)
        desktop, service = tree.resolve(angrybirds.DESKTOP), tree.resolve(angrybirds.SERVICE)
        self.assertIn(b'X-Maemo-Service=' + angrybirds.BUS_NAME.encode() + b'\n', desktop)
        self.assertIn(b'Exec=/opt/rovio/angrybirdsfreemagic/bin/angrybirdsfreemagic '
                      b'-graphicssystem meego\n', desktop)
        self.assertIn(b'Name=' + angrybirds.BUS_NAME.encode() + b'\n', service)
        for name in ('lib/libEGL.so', 'lib/libGLESv2.so', 'lib/libpulse.so.0',
                     'lib/libmeegotouchcore.so.0', 'lib/libresourceqt.so.1',
                     'lib/libQtDBus.so.4', 'lib/libQtGui.so.4'):
            self.assertEqual((source.index[name][3], tree.rows[name].mode),
                             (True, stat.S_IFREG | 0o755))
            self.assertTrue(source.origins[name]['source'].startswith(('/lib/', '/usr/lib/')))
        name = angrybirds.DATA + '/scripts/gamelogic.lua'
        saved = tree.rows[name]
        tree.rows[name] = image.Entry(saved.mode, b'X' + saved.data[1:])
        forged = dict(sources={**meta['sources'], name: dict(
            source='/tmp/gamelogic.lua', sha256=meta['sources'][name]['sha256'])})
        for label, bad, flag in (('changed', meta, True), ('forged', forged, True),
                                 ('disabled', meta, False)):
            with self.subTest(case=label), self.assertRaises(ValueError):
                angrybirds.verify(tree, bad, flag)
        tree.rows[name] = saved


if __name__ == '__main__':
    unittest.main()
