"""Synthetic checks for the subtractive RAM archive and its host references."""
import io
import json
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from image import Tree, sha
import overlay_boot as boot
import overlay_references as refs
from tools.host import retail_layer


class BootFiles(unittest.TestCase):
    def test_qt_must_complete_after_the_overlay_and_before_upstart(self):
        version = 'retail libc=2.10.1 Qt=4.7.4 pointer=4\n'
        probes = ('[OK] Qt version rc=0\n'+version+'\n[OK] Qt threads + timer rc=0\n'+version+
                  'thread=ok\nqt_event_loop rc=0 elapsed_ms=120\nHARMATTAN_QTCORE_OK\n')
        mounted = 'boot\nPACK result=0\nPR13 overlay=1 pages=345\n'
        start = '\nUP control=before rc=0\n'
        boot.check_qt(mounted+probes+start)
        for invalid in (probes+mounted+start, mounted+start+probes, mounted+probes*2+start,
                        mounted+probes.replace('120', '89')+start, mounted+probes.replace('120', '5001')+start,
                        mounted+probes.replace('thread=ok', 'thread=ok\nQIconvCodec::convertToUnicode')+start,
                        mounted+probes.replace('[OK] Qt version', '[FAIL] Qt version')+start,
                        mounted+probes.replace('timer rc=0', 'timer rc=1')+start,
                        mounted+probes.replace('HARMATTAN_QTCORE_OK', '')+start):
            with self.assertRaisesRegex(ValueError, 'Qt bootstrap'):
                boot.check_qt(invalid)

    def test_qt_sensor_client_has_its_settings_and_plugin(self):
        inputs = set(boot.DATA) | set(boot.CLIENTS)
        self.assertEqual(inputs & boot.sensors.PINS.keys(), {
            'etc/xdg/Nokia/Sensors.conf', 'usr/lib/qt4/plugins/sensors/libqtsensors_meego.so'})

    @unittest.skipUnless(os.environ.get('HARMATTAN_TEST_ROOTFS'), 'needs the locked retail ext4')
    def test_qt_client_mounts_and_permissions_against_retail(self):
        from core.pr13.retail import Retail
        from pr13_layer import PIN
        retail = Retail(Path(os.environ['HARMATTAN_TEST_ROOTFS']), PIN)
        for profile in boot.TABLES:
            retail.index.clear()
            retail.origins.clear()
            t = Tree()
            inputs = boot.Inputs(retail, t, daily=profile == 'daily', music=profile == 'apps',
                                 photos=profile == 'desktop')
            boot.verify_sources(t, retail.origins)
            self.assertEqual(set(retail.origins), {'bin/busybox', 'lib/ld-linux.so.3', 'lib/libc.so.6',
                                                   'lib/libgcc_s.so.1', 'lib/libjpeg.so.62', boot.LOGO})
            self.assertEqual(sha(inputs.table), boot.TABLES[profile])
            for i, tone in enumerate(boot.hardware.TONES, 1):
                original = 'usr/share/sounds/ring-tones/'+tone
                self.assertEqual(inputs.mounts[f'etc/tone{i}.mp3'], '/'+original)
                self.assertNotIn(original, inputs.mounts)
                self.assertNotIn(original, t.rows)
                self.assertTrue(retail.lookup('/'+original)[1] & 0o004)
            self.assertFalse(any('qmafw' in path or 'libgst' in path or 'gstreamer' in path
                                 for path in inputs.mounts))
            for path in ('usr/bin/qmafw-dbus-wrapper', 'lib/libgstreamer-0.10.so.0',
                         'usr/lib/qt4/plugins/sparqldrivers/libqsparqltracker.so'):
                self.assertIn(path, inputs.libraries)
                self.assertNotIn(path, t.rows)
            self.assertLess({'lib/libQtCore.so.4', 'usr/lib/gconv/UTF-16.so', 'usr/lib/gconv/gconv-modules',
                             'usr/lib/gconv/gconv-modules.cache', 'usr/lib/locale/locale-archive'},
                            inputs.mounts.keys())
            self.assertEqual(inputs.mounts['etc/localtime'], '/usr/share/zoneinfo/Asia/Shanghai')
            for path in ('etc/xdg/Nokia/Sensors.conf', 'usr/lib/qt4/plugins/sensors/libqtsensors_meego.so',
                         'lib/libsensorclient.so.1', 'lib/libsensordatatypes.so.1'):
                with self.subTest(profile=profile, path=path):
                    self.assertNotIn(path, t.rows)
                    source = inputs.mounts[path]
                    self.assertTrue(retail.lookup(source)[1] & 0o004)
                    self.assertEqual(sha(inputs.libraries[path]), boot.sensors.PINS[path]['sha256'])

    def test_gallery_mount_order_matches_the_early_wallpaper_then_the_old_pack(self):
        import retail_ui
        prefix = 'usr/share/backgrounds/'
        gallery = [path for path in (*retail_ui.PINS, *retail_ui.LATE) if path.startswith(prefix)]
        self.assertEqual(len(gallery), 30)
        self.assertEqual(gallery[0], prefix+'Blue lights.jpg')
        before, after = 'lib/client.so', 'usr/share/contextkit/core.context'
        paths = [before, *gallery, after]
        mounts = {path: '/'+path for path in reversed(paths)}
        expected = b''.join((boot.LOWER+'/'+p+'\0/'+p+'\0').encode() for p in paths)
        self.assertEqual(boot._table(mounts), expected)
        # Other profiles keep their original order and contain no pictures.
        other = {k: v for k, v in mounts.items() if not k.startswith(prefix)}
        self.assertEqual(boot._table(other), boot._table({before: '/'+before})+boot._table({after: '/'+after}))

    def test_archive_requires_explicit_layout(self):
        for field in (None, {}, {'boot_files': True}, {'boot_files': '1'}, {'boot_files': 1.0}):
            self.assertFalse(boot.compact(dict(pr13_overlay=field)))
        self.assertTrue(boot.compact(dict(pr13_overlay={'boot_files': 1})))

    def test_early_contents_modes_and_resolved_source_are_all_locked(self):
        t = Tree()
        t.file('bin/demo', b'program', 0o755)
        source = dict(source='/usr/bin/demo', sha256=sha(b'program'))
        sources = {'bin/demo': source}
        pin = sha(json.dumps({'bin/demo': (source, '0o100755')}, sort_keys=True).encode())
        with patch.object(boot, 'BOOT_SHA256', pin):
            boot.verify_sources(t, sources)
            for wrong in (sources | {'usr/bin/demo': source},
                          {'bin/demo': source | {'source': '/other'}}, {}):
                with self.assertRaises(ValueError):
                    boot.verify_sources(t, wrong)
            for data, mode in ((b'program', 0o644), (b'modified', 0o755)):
                other = Tree()
                other.file('bin/demo', data, mode)
                with self.assertRaises(ValueError):
                    boot.verify_sources(other, sources)

    def test_mount_plan_cannot_duplicate_or_redirect_the_original(self):
        paths = {'lib/client.so': '/usr/lib/client.so.1'}
        table = boot._table(paths)
        t = Tree()
        t.directory('lib')
        t.file('bin/load-pack', table+b'\0')
        with patch.dict(boot.TABLES, offline=sha(table)):
            boot.verify_mounts(t, paths, 'offline')
            t.file('lib/client.so', b'duplicate')
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                boot.verify_mounts(t, paths, 'offline')
            del t.rows['lib/client.so']
            del t.rows['lib']
            t.link('lib', '/bin')
            with self.assertRaisesRegex(ValueError, 'parent'):
                boot.verify_mounts(t, paths, 'offline')
            for source in ('/usr/lib/other.so', '/opt/game/file', '/lib/../other', 'lib/client.so'):
                with self.assertRaises(ValueError):
                    boot.verify_mounts(t, {'lib/client.so': source}, 'offline')
            del t.rows['bin/load-pack']
            t.file('bin/load-pack', b'wrong')
            with self.assertRaisesRegex(ValueError, 'table'):
                boot.verify_mounts(t, paths, 'offline')

    def test_archive_rejects_originals_even_when_unlisted_in_sources(self):
        t = Tree()
        t.file('bin/busybox', b'test', 0o755)
        for cmd in ('date', 'sh', 'sleep', 'mv', 'rm'):
            t.link('bin/'+cmd, '/bin/busybox')
        expected = {name for name in t.rows if '/' in name}
        with patch.object(boot, 'PACKAGE_TREES', {}), patch.object(boot, 'PROVIDERS', {}), \
                patch.object(boot, 'inventory', return_value=expected):
            boot.verify_inventory(t, {}, daily=False)
            for name in ('usr/bin/meegotouchhome', 'etc/init/xsession.conf', 'lib/libQtGui.so.4',
                         'usr/share/themes/theme.png', 'opt/app', 'tmp/copy'):
                with self.subTest(path=name), patch.dict(t.rows), self.assertRaisesRegex(ValueError, 'outer files'):
                    t.file(name, b'original')
                    boot.verify_inventory(t, {}, daily=False)

    def test_profile_only_adds_the_relevant_board_clients(self):
        base = dict(sources={})
        plain = boot.inventory(base, False)
        apps = boot.inventory(base | dict(apps_check=True), False)
        desktop = boot.inventory(base | dict(desktop_check=True, keyboard_slide=True), False)
        daily = boot.inventory(base, True)
        self.assertEqual(apps-plain, {'etc/media.rq', 'bin/music-audio'})
        self.assertEqual(desktop-plain, {boot.xsession.CHECK, boot.xsession.SLIDE})
        self.assertLess({'bin/mobile', 'bin/telephony', boot.wcn_station.HOOK}, daily-plain)
        for inventory in (plain, apps, desktop, daily):
            self.assertFalse(inventory & (boot.startup_audio.DECODER.keys() |
                {boot.wcn_station.MCE_ORIGINAL, boot.wcn_station.ORIGINAL, 'usr/bin/Xorg',
                 'usr/bin/sysuid', 'usr/bin/tracker-sparql', boot.CALENDAR}))

    def test_hardware_pack_refuses_even_empty_additive_resources(self):
        for options in ({'resources': {}}, {'game': True}):
            with self.assertRaisesRegex(ValueError, 'unnecessary retail'):
                boot.hardware.verify(Tree(), None, {}, {}, board_check=dict(overlay=True),
                                     overlay=True, **options)

    def test_daily_phone_clients_use_the_mounted_guest(self):
        import pr13_layer
        daily = dict(boot.upstart.overlay_bindings(daily=True))
        offline = dict(boot.upstart.overlay_bindings())
        for name in ('bin/mobile', 'bin/telephony', 'usr/lib/libfajita-call-pixmap.so'):
            self.assertEqual(daily[name], name)
            self.assertNotIn(name, offline)
        self.assertFalse({'usr/bin/call-ui', 'usr/lib/telepathy/telepathy-ring'} & daily.keys())
        common = (b'/proc/1/root', b'/bin/mobile', b'/bin/telephony',
                  b'DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus',
                  b'DBUS_SYSTEM_BUS_ADDRESS=unix:path=/var/run/dbus/system_bus_socket')
        manual_args = common + (b'/usr/bin/call-ui', b'PULSE_SERVER=unix:/run/pulse/native',
                                b'LD_PRELOAD=/usr/lib/libfajita-call-pixmap.so')
        ring = (b'/usr/lib/telepathy/telepathy-ring', b'org.freedesktop.Telepathy.ConnectionManager.ring',
                b'/proc/%d/exe', b'dbus_bus_start_service_by_name', b'dbus_bus_get_unix_user',
                b'dbus_message_has_sender', b'/bin/telephony', b'--activate-ring', b'AddMatch', b'NameHasOwner',
                b'NameOwnerChanged', b'DBUS_STARTER_BUS_TYPE', b'DBUS_STARTER_ADDRESS', b'GetConnectionUnixUser',
                b"arg0='com.nokia.csd.SMS'", b'execv')
        boosted_ring = ring + (b'/usr/bin/applauncherd.bin', b'/usr/bin/call-ui\n',
                               b'/usr/lib/applauncherd/libmbooster.so\n')
        session_boosted = (b'/usr/bin/call-ui', b'/usr/lib/libfajita-call-pixmap.so', b'fajita_call_pixmap_create')
        peer_boosted = (b'/usr/bin/call-ui\n',)
        pixmap_boosted = (b'fajita_call_pixmap_create',)
        login = (b'export LD_PRELOAD=/usr/lib/libfajita-call-peer.so\n'
                 b'exec dbus-daemon --session --nofork --print-address=5 --print-pid=6\0')

        def check(fields, *, daily=True, client=ring, command=None, session=(), peer=(), pixmap=(), prestart=None):
            tree = Tree()
            if command is None:
                command = login if daily else b''
            tree.file('pr13-board/usr/bin/aegis-exec', command)
            tree.file('bin/hardware', b'\0'.join(fields)+b'\0')
            if daily:
                tree.file('bin/telephony', b'\0'.join(client)+b'\0')
                tree.file('usr/lib/libfajita-session.so', b'\0'.join(session)+b'\0')
                tree.file('usr/lib/libfajita-call-peer.so', b'\0'.join(peer)+b'\0')
                tree.file('usr/lib/libfajita-call-pixmap.so', b'\0'.join(pixmap)+b'\0')
                if prestart is not None:
                    tree.file(pr13_layer.BOARD_DIR+'/'+boot.upstart.PRESTART, prestart)
            boot.upstart.verify_overlay_phone(tree, daily=daily)

        # Boosted CallUi (current daily/resident OverlayFS).
        check(common, client=boosted_ring, session=session_boosted, peer=peer_boosted,
              pixmap=pixmap_boosted, prestart=pr13_layer.CALL_UI_ENTRY)
        self.assertRaises(ValueError, check, manual_args, client=ring, prestart=b'<applifed/>\n')
        check((), daily=False)
        self.assertRaises(ValueError, check, manual_args, daily=False)
        self.assertRaises(ValueError, check, (), daily=False, command=login)
        self.assertRaises(ValueError, check, manual_args, command=b'')
        self.assertRaises(ValueError, check, manual_args, command=login.replace(b'--session', b'--system'))
        self.assertRaises(ValueError, check, manual_args, client=ring+(b'setenv',))
        # Cross-generation mixes must all be rejected.
        self.assertRaises(ValueError, check, manual_args, client=boosted_ring, session=session_boosted,
                          peer=peer_boosted, pixmap=pixmap_boosted, prestart=pr13_layer.CALL_UI_ENTRY)
        self.assertRaises(ValueError, check, common, client=ring, session=session_boosted,
                          peer=peer_boosted, pixmap=pixmap_boosted, prestart=pr13_layer.CALL_UI_ENTRY)
        self.assertRaises(ValueError, check, common, client=boosted_ring, session=(),
                          peer=peer_boosted, pixmap=pixmap_boosted, prestart=pr13_layer.CALL_UI_ENTRY)
        self.assertRaises(ValueError, check, common, client=boosted_ring, session=session_boosted,
                          peer=(), pixmap=pixmap_boosted, prestart=pr13_layer.CALL_UI_ENTRY)
        self.assertRaises(ValueError, check, common, client=boosted_ring, session=session_boosted,
                          peer=peer_boosted, pixmap=(), prestart=pr13_layer.CALL_UI_ENTRY)
        self.assertRaises(ValueError, check, common, client=boosted_ring, session=session_boosted,
                          peer=peer_boosted, pixmap=pixmap_boosted, prestart=b'<applifed/>\n')
        self.assertRaises(ValueError, check, common+(b'PHONE stage=ui-restart\n',), client=boosted_ring,
                          session=session_boosted, peer=peer_boosted, pixmap=pixmap_boosted,
                          prestart=pr13_layer.CALL_UI_ENTRY)
        self.assertRaises(ValueError, check, manual_args, client=ring, peer=peer_boosted, prestart=b'<applifed/>\n')
        valid = dict(session=session_boosted, peer=peer_boosted, pixmap=pixmap_boosted)
        self.assertRaises(ValueError, check, common, client=boosted_ring, **valid)
        valid['prestart'] = pr13_layer.CALL_UI_ENTRY
        for i in range(len(boosted_ring)):
            with self.subTest(activation=boosted_ring[i]), self.assertRaises(ValueError):
                check(common, client=boosted_ring[:i]+boosted_ring[i+1:], **valid)
        for i in range(len(common)):
            with self.subTest(binding=common[i]), self.assertRaises(ValueError):
                check(common[:i]+common[i+1:], client=boosted_ring, **valid)


class References(unittest.TestCase):
    def test_reference_uses_authenticated_pages_in_logical_file_order(self):
        page = retail_layer.PAGE
        # A whole block and a short tail, physically reversed by the trim.
        first = b'a'*refs.BLOCK
        tail = b'tail'
        contents = first+tail
        data = tail+bytes(page-len(tail))+first+bytes(page-len(first))
        wire = bytearray()
        for offset in range(0, len(data), page):
            packed = zlib.compress(data[offset:offset+page])
            wire += struct.pack('<I', len(packed))+packed
        pins = {'image': sha(contents)}

        class Retail:
            fs = None

            def resolve(self, name):
                return name, 1, len(contents)

        with patch('core.pr13.retail.read_originals', return_value=[contents]):
            locate = refs.Locate(Retail(), pins)
        retail_layer.inspect(io.BytesIO(wire), sha(data), size=len(data), observe=locate.page)
        index = locate.finish()
        self.assertEqual(index, {'image': [len(contents), [page, 0]]})
        read = refs.Read(index, pins, len(data))
        retail_layer.inspect(io.BytesIO(wire), sha(data), size=len(data), observe=read.page)
        self.assertEqual(read.finish().resolve('image'), contents)
        read = refs.Read(index, pins, len(data))
        with self.assertRaisesRegex(ValueError, 'identity'):
            retail_layer.inspect(io.BytesIO(wire), '0'*64, size=len(data), observe=read.page)
        read = refs.Read({'image': [len(contents), [0, page]]}, pins, len(data))
        retail_layer.inspect(io.BytesIO(wire), sha(data), size=len(data), observe=read.page)
        with self.assertRaisesRegex(ValueError, 'reference'):
            read.finish()

    def test_invalid_reference_index_cannot_select_other_files_or_unbounded_data(self):
        for value in (None, {}, {'other': [1, [0]]}, {'image': [1, [0]], 'extra': [1, [0]]},
                      {'image': [True, [0]]}, {'image': [1, [-1]]}, {'image': [refs.MAX_FILE+1, [0]]},
                      {'image': [1, [4]]}, {'image': [1, [retail_layer.PAGE]]}, {'image': [1, [0, 0]]}):
            with self.subTest(index=value), self.assertRaises(ValueError):
                refs.Read(value, {'image': '0'*64}, retail_layer.PAGE)


if __name__ == '__main__':
    unittest.main()
