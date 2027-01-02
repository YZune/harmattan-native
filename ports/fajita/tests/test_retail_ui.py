"""The original ARM clients run on the phone. These tests need no media or handset."""
from pathlib import Path
import sys
from paired_fixture import evidence_directory
import unittest
from xml.etree import ElementTree as ET
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build
import device_mode
import hardware
import image
import launcher
import linux739
import paired_boot
import receiver
import retail_ui as ui
import time_service


class RetailUI(unittest.TestCase):
    def test_missing_position_device_requires_the_known_backend_and_no_provider(self):
        tree = image.Tree()
        self.assertFalse(launcher.no_position_device(tree))
        tree.file('lib/libQtLocation.so.1', b'location')
        self.assertFalse(launcher.no_position_device(tree))
        with patch.object(launcher, 'QT_LOCATION_SHA256', image.sha(b'location')):
            self.assertTrue(launcher.no_position_device(tree))
            # Unknown clients are consumers, not an indication of a device.
            tree.file('usr/bin/new-client', launcher.POSITION_FACTORY + b'\0com.nokia.positioningd.client', 0o755)
            self.assertTrue(launcher.no_position_device(tree))
            for path, data in [
                    ('usr/sbin/positioningd', b'service'),
                    ('usr/share/dbus-1/services/com.nokia.positioningd.client.service', b'service'),
                    ('usr/share/dbus-1/services/custom.service', b'Name=com.nokia.positioningd.client'),
                    ('usr/lib/qt4/plugins/position/new.so', b'plugin'),
                    ('opt/plugin.so', b'QtMobility::QGeoPositionInfoSourceFactory'),
            ]:
                with self.subTest(path=path):
                    tree.file(path, data)
                    self.assertFalse(launcher.no_position_device(tree))
                    del tree.rows[path]

    def test_sheet_closes_on_consecutive_verified_pages(self):
        tags = dict(reopened=10, discarded=11, chosen=10, applied=12)
        chunks = []
        for action, first, last, start in (('cancel', 'reopened', 'discarded', 100),
                                           ('done', 'chosen', 'applied', 200)):
            prefix = 'WM sheet='+action
            chunks += [f'UI_TEST image=9 label={first} front=dcp', f'{prefix} begin={start} swap={start}']
            for offset in range(1, 23):
                page = start+offset
                tag = 70+offset if offset < 22 else tags[last]
                tag, total = ui.SHEET_PRESS[action] if offset == 1 else (tag, 400651)
                when = start*10000+(offset-1)*16667
                chunks.append(f'{prefix} swap={page} us={when} tag={tag} sum={total}')
                chunks.append(f'{prefix} page={page} read={when+1000} us={when+12000} tag={tag} sum={total} ok=1')
            chunks += [f'UI_TEST image=10 label={last} front=dcp', f'{prefix} end={start+22} swap={start+22}']
        text = '\n'.join(chunks)
        self.assertEqual(ui.check_sheets(text, tags)['done']['distinct'], 22)
        retail = text
        for action, (tag, total) in ui.SHEET_PRESS.items():
            new_tag, new_total = ui.RETAIL_SHEET_PRESS[action]
            retail = retail.replace(f'tag={tag} sum={total}', f'tag={new_tag} sum={new_total}')
        self.assertEqual(ui.check_sheets(retail, tags, overlay=True)['cancel']['distinct'], 22)
        for incorrect, overlay in ((retail, False), (text, True)):
            with self.assertRaisesRegex(ValueError, 'wrong sheet press'):
                ui.check_sheets(incorrect, tags, overlay=overlay)
        for tag, total in ui.RETAIL_SHEET_PRESS.values():
            for value in (tag, total):
                with self.assertRaisesRegex(ValueError, 'wrong sheet press'):
                    ui.check_sheets(retail.replace(str(value), str(value+1)), tags, overlay=True)
        for key, change in [('sum=400651', 'sum=0'), ('sum=400651', 'sum=1018980'),
                            ('sum=400651 ok=1', 'sum=0 ok=1'), ('ok=1', 'ok=0'), ('tag=12 ', 'tag=10 '),
                            ('page=202', 'page=201'), ('end=122', 'end=121'), ('swap=102', 'swap=103'),
                            ('begin=200', 'begin=122'), ('sheet=cancel', 'sheet=done'),
                            ('read=1001000', 'read=999999'), ('read=1001000', 'read=1012000'),
                            ('us=1000000', 'us=900000'), ('us=1012000', 'us=1000500'),
                            ('tag=4006519871 sum=403572 ok', 'tag=72 sum=400651 ok'),
                            ('tag=3688950174 sum=400649', 'tag=1124248204 sum=402878')]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'sheet'):
                ui.check_sheets(text.replace(key, change), tags)
        for index in range(len(chunks)):
            with self.subTest(removed=index), self.assertRaisesRegex(ValueError, 'sheet'):
                ui.check_sheets('\n'.join(chunks[:index]+chunks[index+1:]), tags)

    def test_base_image_keeps_common_files_without_a_launcher_daemon(self):
        class Base:
            rows = {name: name for name in ('usr/bin/invoker', 'etc/meegotouch/themedaemonpriorities.conf')}

            def resolve(self, name):
                return self.rows[name]

        tree = Base()
        with patch.object(launcher, 'sha', side_effect=launcher.RUNTIME.get):
            launcher.verify(tree, {})
            for name in tuple(tree.rows):
                saved = tree.rows.pop(name)
                with self.assertRaisesRegex(ValueError, 'wrong PR1.3'):
                    launcher.verify(tree, {})
                tree.rows[name] = saved
            for name in (launcher.DAEMON, launcher.THEME, launcher.ADAPTER):
                tree.rows[name] = name
                with self.assertRaisesRegex(ValueError, 'unexpected launch service'):
                    launcher.verify(tree, {})
                del tree.rows[name]

    def test_standby_client_survives_until_the_last_return(self):
        retired = 'LAUNCH signal=44 peer=42 code=15\n'
        home = 'UI_TEST image=8 label=final_home front=home window=111\n'
        stop = 'LAUNCH signal=51 peer=42 code=15\n'
        clients = {'51': 'usr/bin/fenix'}
        launcher.check_standby_exits(retired+home+stop, '42', clients)
        for bad in (home, retired, retired+stop+home, retired+home+stop.replace('peer=42', 'peer=6'),
                    retired+stop.replace('code=15', 'code=9')+home,
                    retired+home+stop.replace('signal', 'reap'), retired+home+'LAUNCH invalid\n'):
            self.assertRaises(ValueError, launcher.check_standby_exits, bad, '42', clients)

    def test_core_launcher_rejects_early_crash_even_with_replacement(self):
        unused = 'LAUNCH signal=44 peer=42 code=15\n'
        dispatch = 'BOOST app=6 pid=51\n'
        stop = 'LAUNCH reap=51 peer=42 code=0\n'
        clients = {'51': 'usr/bin/contacts'}
        launcher.check_standby_exits(unused+dispatch+stop, '42', clients, core=True)
        crash = 'LAUNCH signal=51 peer=42 code=7\n'
        for bad in (dispatch, stop+dispatch, dispatch+stop+stop, dispatch+'LAUNCH invalid\n',
                    dispatch+stop.replace('peer=42', 'peer=3'), dispatch+stop.replace('code=0', 'code=1'),
                    dispatch+crash+dispatch.replace('pid=51', 'pid=52')):
            self.assertRaises(ValueError, launcher.check_standby_exits, bad, '42', clients, core=True)

    def test_core_reports_standby_exit_before_replacement_changes_order(self):
        from test_audit_pr13 import OverlayFixture
        session, overlay = OverlayFixture().configured()
        for pid in (112, 114, 309):
            session = session.replace(f'pid={pid} QtGui=0', f'pid={pid} QtGui=1')
        session += 'THEME pid=112 ready=1\nLAUNCHER pid=114 ready=1\n'

        def dispatch(app, pid, invoker=None):
            return f'BOOST invoker={invoker or pid+200} pid={pid}\nBOOST app={app} pid={pid}\n'

        session += dispatch(35, 301, 304)+dispatch(36, 308, 307)+dispatch(37, 309, 310)
        initial = dispatch(10, 50)+dispatch(11, 51)
        session += initial
        retired = 'LAUNCH signal=44 peer=114 code=15\n'
        crash = 'LAUNCH signal=52 peer=114 code=11\n'
        contacts = dispatch(6, 53)+'BOOST owner=1 pid=53\nBOOST tracker=1 pid=53\nBOOST tracker=2 pid=53\n'
        queue = session+dispatch(19, 52)+retired+contacts+dispatch(4, 54)
        tails = dict(settings=(5,), desktop=(7, 9), apps=(1, 3, 2, 12, 8), motion=(1, 3), interaction=(1, 3, 2))
        self.assertEqual(tails.keys(), ui.CORE_REPLAYS)
        for case, tail in tails.items():
            meta = dict(overlay, mode='ui-check', **ui.REPLAY_739[case])
            end = dispatch(13, 55)+''.join(dispatch(app, pid) for pid, app in enumerate(tail, 60))
            # Fenix dies after unused boosters retire. Its replacement arrives
            # after Organiser but before the last standby app, Grob.
            repeat = queue+dispatch(19, 56)+end
            failed = repeat.replace(retired, retired+crash)
            swapped = queue.replace(initial, dispatch(11, 51)+dispatch(10, 50))
            with self.subTest(case=case):
                self.assertEqual(launcher.check_runtime(queue+end, meta)['requests'], 9+len(tail))
                for bad, error in (
                        (failed, 'unexpected standby exit usr/bin/fenix signal=11'),
                        (failed+'LAUNCH signal=54 peer=114 code=7\n', 'usr/bin/fenix signal=11'),
                        (failed.replace(crash, 'LAUNCH reap=52 peer=114 code=3\n'), 'usr/bin/fenix reap=3'),
                        (repeat, 'wrong configured startup dispatch'),
                        (swapped+end, 'wrong configured startup dispatch'),
                        (failed.replace('app=19 pid=52', 'app=38 pid=52'), 'unverified booster peer'),
                        (failed.replace(crash, crash.replace('peer=114', 'peer=115')), 'wrong launcher'),
                        (failed.replace(crash, crash.replace('signal=52', 'signal=53')), 'exited before dispatch'),
                        (failed.replace(crash, crash.replace('signal=52', 'signal=98')), 'booster signal=11')):
                    with self.subTest(reason=error), self.assertRaisesRegex(ValueError, error):
                        launcher.check_runtime(bad, meta)

        # The game is activated by D-Bus. Only the nine standby clients use
        # the launcher and none of those clients comes to the foreground.
        game = dict(overlay, mode='ui-check', probe='angrybirds')
        standby = queue+dispatch(13, 55)
        self.assertTrue(launcher.standby_only(game))
        self.assertEqual(launcher.check_runtime(standby, game)['requests'], 9)
        for bad in (queue, standby+dispatch(1, 60), standby+'BOOSTED calc /usr/bin/contacts pid=53\n'):
            with self.assertRaises(ValueError):
                launcher.check_runtime(bad, game)
        self.assertTrue(launcher.standby_only(dict(game, probe=None, power_check=True)))
        for other in (dict(game, probe='interaction'), dict(game, pr13_setup=None),
                      dict(game, pr13_overlay={}), dict(game, mode='panel')):
            self.assertFalse(launcher.standby_only(other))

    def test_stock_booster(self):
        startup = 'THEME pid=39 ready=1\nLAUNCHER pid=42 ready=1\n'
        service = ('PROCESS Theme /usr/bin/mthemedaemon pid=39 QtGui=1 libQtSvg.so.4=1 emulation=0\n'
                   'OWNER Theme pid=39 uid=1000 gid=1000\n'
                   'PROCESS Launcher /usr/bin/applauncherd.bin pid=42 QtGui=1 libapplauncherd.so=1 emulation=0\n'
                   'OWNER Launcher pid=42 uid=1000 gid=1000\n')
        request = 'BOOST invoker=245 pid=43\n'
        dispatch = 'BOOST app=1 pid=43\n'
        mapped = 'BOOSTED MotionCalc /usr/bin/calc pid=43\n'
        replay = dict(mode='ui-check')
        panel = dict(mode='panel')
        self.assertEqual(launcher.check_runtime(startup+service, panel)['service'], launcher.DAEMON)
        for invalid in (startup, startup+service.replace('libapplauncherd.so=1', 'libapplauncherd.so=0'),
                        startup.replace('pid=39', 'pid=37')+service, startup.replace('pid=42', 'pid=48')+service):
            with self.assertRaises(ValueError):
                launcher.check_runtime(invalid, panel)
        self.assertEqual(launcher.check_runtime(startup+service, dict(replay, power_check=True))['requests'], 0)
        good = startup+service+request+dispatch+mapped
        self.assertEqual(launcher.check_runtime(good, replay)['launches'], ['usr/bin/calc'])
        setup = dict(replay, probe='feedback', pr13_setup='configured')
        workers = (startup+service+request+'BOOST app=35 pid=43\n'
                   'BOOST invoker=246 pid=44\nBOOST app=36 pid=44\n'
                   'SETUP nw-conndlgs=43.24 245 0\nSETUP nw-applifed=44.31 246 0\n'
                   'OWNER Dialogs pid=43 uid=1000 gid=1000\n'
                   'OWNER ApplicationLife pid=44 uid=1000 gid=1000\n')
        self.assertEqual(launcher.check_runtime(workers, setup)['launches'],
                         ['usr/bin/conndlgs', 'usr/bin/applifed.x'])
        self.assertRaises(ValueError, launcher.check_runtime, workers, replay)
        motion = dict(replay, motion_check=True, pr13_setup='configured', upstart='networks')
        launches = workers
        for pid, code in enumerate((10, 19, 6, 4, 13, 1, 3), 50):
            launches += f'BOOST invoker={pid+200} pid={pid}\nBOOST app={code} pid={pid}\n'
        launches += ('BOOST owner=1 pid=52\nBOOST tracker=1 pid=52\nBOOST tracker=2 pid=52\n'
                     'BOOSTED MotionContacts /usr/bin/contacts pid=52\n')
        self.assertEqual(launcher.check_runtime(launches, motion)['requests'], 9)
        packed = dict(motion, pr13_media=True, pr13_local_actions=True)
        messaging = 'BOOST invoker=290 pid=90\nBOOST app=11 pid=90\n'
        standby = launches.replace('BOOST invoker=251', messaging+'BOOST invoker=251')
        self.assertEqual(launcher.check_runtime(standby, packed)['requests'], 10)
        from test_audit_pr13 import OverlayFixture
        session, overlay = OverlayFixture().configured()
        overlay.update(motion)
        session = session.replace('pid=112 QtGui=0', 'pid=112 QtGui=1').replace('pid=114 QtGui=0', 'pid=114 QtGui=1')
        standby_log = standby.replace(service, '').replace('pid=39 ready=', 'pid=112 ready=')
        standby_log = standby_log.replace('pid=42 ready=', 'pid=114 ready=')
        commands = ''.join(line for line in standby_log.splitlines(keepends=True)
                           if not line.startswith(('SETUP nw-', 'OWNER Dialogs ', 'OWNER ApplicationLife ')))
        commands = commands.replace('invoker=245 pid=43', 'invoker=304 pid=301').replace('app=35 pid=43', 'app=35 pid=301')
        commands = commands.replace('invoker=246 pid=44', 'invoker=307 pid=308').replace('app=36 pid=44', 'app=36 pid=308')
        session = session.replace('pid=309 QtGui=0', 'pid=309 QtGui=1')
        call = 'BOOST invoker=310 pid=309\nBOOST app=37 pid=309\n'
        commands = commands.replace('BOOST invoker=250', call+'BOOST invoker=250')
        commands += 'LAUNCH signal=611 peer=114 code=15\n'
        self.assertEqual(launcher.configured_start(overlay),
                         ('conndlgs', 'applifed.x', 'call-ui', 'call-history', 'messaging-ui',
                          'fenix', 'contacts', 'organiser', 'grob'))
        self.assertEqual(launcher.check_runtime(session+commands, overlay)['requests'], 11)
        for old, new in (('invoker=304', 'invoker=305'), ('process 307', 'process 309'),
                         (call, ''), (call, 'BOOST target=1 pid=309\nBOOST denied=0 pid=309\n'),
                         (call, call+call.replace('310', '311').replace('309', '312')),
                         ('pid=309 QtGui=1', 'pid=312 QtGui=1'), ('/usr/bin/call-ui=1', '/usr/bin/call-ui=0'),
                         ('libmbooster.so=1', 'libmbooster.so=0'), ('app=37', 'app=38'),
                         ('OWNER ApplicationLife pid=308', 'OWNER ApplicationLife pid=307'), (messaging, '')):
            self.assertIn(old, session+commands)
            self.assertRaises(ValueError, launcher.check_runtime, (session+commands).replace(old, new), overlay)
        swapped = commands.replace('app=37', 'app=0').replace('app=10', 'app=37').replace('app=0', 'app=10')
        self.assertRaises(ValueError, launcher.check_runtime, session+swapped, overlay)
        daily = dict(overlay, pr13_overlay=dict(offline=False, boot_files=1))
        self.assertEqual(launcher.check_runtime(session+commands, daily)['requests'], 11)
        self.assertRaises(ValueError, launcher.check_runtime, session+commands.replace(call, ''), daily)
        self.assertRaises(ValueError, launcher.check_runtime, standby, overlay)
        self.assertRaises(ValueError, launcher.check_runtime, standby, motion)
        self.assertRaises(ValueError, launcher.check_runtime, launches, packed)
        self.assertRaises(ValueError, launcher.check_runtime, launches+messaging, packed)
        self.assertRaises(ValueError, launcher.check_runtime,
                          standby+'BOOST invoker=292 pid=92\nBOOST app=19 pid=92\n', packed)
        for invalid in (launches.replace('app=19', 'app=1'), launches.replace('contacts pid=52', 'contacts pid=56'),
                        launches+'BOOST invoker=270 pid=70\nBOOST app=6 pid=70\n'):
            with self.assertRaises(ValueError):
                launcher.check_runtime(invalid, motion)
        for part, wrong in (('invoker=245', 'invoker=249'), ('pid=44 uid', 'pid=43 uid'),
                            ('246 0', '246 1'), ('app=36', 'app=35')):
            with self.assertRaises(ValueError):
                launcher.check_runtime(workers.replace(part, wrong), setup)
        book = good.replace('app=1', 'app=6').replace('MotionCalc /usr/bin/calc', 'MotionContacts /usr/bin/contacts')
        book += 'BOOST owner=1 pid=43\nBOOST tracker=1 pid=43\nBOOST tracker=2 pid=43\n'
        self.assertEqual(launcher.check_runtime(book, replay)['launches'], ['usr/bin/contacts'])
        for code, app in enumerate(launcher.APPS, 1):
            client = book.replace('app=6', f'app={code}').replace('usr/bin/contacts', app)
            if app in ('usr/bin/contacts', 'usr/bin/call-history', 'usr/bin/messaging-ui'):
                self.assertEqual(launcher.check_runtime(client, replay)['launches'], [app])
                missing = client.partition('BOOST owner=')[0]
                self.assertRaises(ValueError, launcher.check_runtime, missing, dict(replay, probe='history'))
                for line in ('owner=1', 'tracker=1', 'tracker=2'):
                    incomplete = client.replace(f'BOOST {line} pid=43\n', '')
                    self.assertRaises(ValueError, launcher.check_runtime, incomplete, replay)
            else:
                self.assertRaises(ValueError, launcher.check_runtime, client, replay)
        for invalid in ('owner=1', 'tracker=1', 'tracker=2', 'app=6'):
            with self.assertRaises(ValueError):
                launcher.check_runtime(book.replace(invalid, 'app=0'), replay)
        for before, after in ((startup, startup*2), (startup, startup+'EXIT applauncherd=0\n'),
                              ('ready=1', 'ready=0'), ('uid=1000', 'uid=0'), ('pid=39 ready', 'pid=42 ready'),
                              ('pid=42 ready', 'pid=41 ready'),
                              ('invoker=245', 'invoker=39'), ('invoker=245', 'invoker=43'),
                              (request, ''), (request, request*2), (dispatch, dispatch+
                               'BOOST invoker=43 pid=47\nBOOST app=2 pid=47\n'),
                              (dispatch, ''), (dispatch, dispatch*2), ('invoker=245', 'denied=1'),
                              ('app=1', 'app=99'), ('app=1', 'app=2'), ('/calc pid=43', '/calc pid=45')):
            with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                launcher.check_runtime(good.replace(before, after), replay)
        with self.assertRaises(ValueError):
            launcher.check_runtime(good, dict(mode='panel'))

    def test_home_cache_handles_pixmaps_without_changing_a_view(self):
        symbols = (b'XDamageCreate', b'XDamageSubtract',
                   b'_ZN8QPainter8fillPathERK12QPainterPathRK6QBrush',
                   b'_ZN7QPixmap13fromX11PixmapEmNS_9ShareModeE')
        driver = b'\0'.join(symbols)
        ui.verify_home_cache(driver)
        for symbol in symbols:
            with self.subTest(required=symbol), self.assertRaises(ValueError):
                ui.verify_home_cache(driver.replace(symbol, b''))
        for extra in (b'_ZN12QApplication10allWidgetsEv',
                      b'_ZN13QGraphicsView18setBackgroundBrushERK6QBrush',
                      b'_ZN13QGraphicsView21setViewportUpdateModeENS_18ViewportUpdateModeE'):
            with self.subTest(forbidden=extra), self.assertRaises(ValueError):
                ui.verify_home_cache(driver+b'\0'+extra)

    def test_home_cache_evidence(self):
        meta = dict(mode='ui-check', card_cache=True, desktop_check=True)
        owner = ('PROCESS HomePaint /usr/bin/meegotouchhome pid=23 QtGui=1 libfajita-paint.so=1 emulation=0\n'
                 'OWNER HomePaint pid=23 uid=1000 gid=1000\n')
        record = 'CARDS cached=429 filtered=17 invalidated=9\n'
        self.assertEqual(ui.card_counts(meta, owner+record), dict(cached=429, filtered=17, invalidated=9))
        self.assertIsNone(ui.card_counts({}, ''))
        for data in (owner, record, owner+record*2, owner.replace('uid=1000', 'uid=0')+record,
                     owner+record.replace('429', '0'), owner+record.replace('=9', '=18')):
            with self.assertRaises(ValueError):
                ui.card_counts(meta, data)
        with self.assertRaises(ValueError):
            ui.card_counts(dict(meta, mode='panel'), owner+record)
        meta['card_filter'] = True
        server = 'GPU cards=16 declined=1\n'
        data = owner+server+record.rstrip()+' gpu=15 missed=2 mismatch=0\n'
        self.assertEqual(ui.card_counts(meta, data)['gpu'], 15)
        self.assertNotIn('shared_inputs', ui.card_counts(meta, data))
        self.assertEqual(ui.card_counts(meta, data.rstrip()+' shared=5\n')['shared_inputs'], 5)
        with self.assertRaises(ValueError):
            ui.card_counts(meta, data.rstrip()+' shared=18\n')
        self.assertEqual(ui.card_counts(dict(meta, mode='panel'), server),
                         dict(delivered=16, declined=1))
        for a, b in (('cards=16', 'cards=14'), ('missed=2', 'missed=3'), ('gpu=15', 'gpu=-1'),
                     ('mismatch=0', 'mismatch=5'), (server, server*2)):
            with self.assertRaises(ValueError):
                ui.card_counts(meta, data.replace(a, b))

    def test_online_panel_inspects_home_without_ui_replay_metrics(self):
        import upstart
        meta = dict(mode='panel', card_cache=True, card_filter=True, upstart=upstart.ONLINE)
        owner = ('PROCESS HomePaint /usr/bin/meegotouchhome pid=23 QtGui=1 libfajita-paint.so=1 emulation=0\n'
                 'OWNER HomePaint pid=23 uid=1000 gid=1000\n')
        gpu = 'GPU cards=0 declined=0\n'
        self.assertEqual(ui.card_counts(meta, owner+gpu), dict(delivered=0, declined=0))
        for report in (owner, gpu, owner*2+gpu, owner+gpu*2, owner.replace('uid=1000', 'uid=0')+gpu,
                       owner.replace('so=1', 'so=0')+gpu, owner+gpu+'CARDS cached=0 filtered=0 invalidated=0\n'):
            self.assertRaises(ValueError, ui.card_counts, meta, report)
        for change in (dict(upstart='hal'), dict(upstart=None), dict(card_cache=False), dict(mode='ui-check')):
            self.assertRaises(ValueError, ui.card_counts, meta | change, owner+gpu)

    def test_card_checks_are_not_presented_textures(self):
        meta = dict(mode='ui-check', card_cache=True, card_filter=True, card_worker=True, desktop_check=True)
        start = ('PROCESS HomePaint /usr/bin/meegotouchhome pid=23 QtGui=1 libfajita-paint.so=1 emulation=0\n'
                 'OWNER HomePaint pid=23 uid=1000 gid=1000\n')
        data = (start + 'GPU cards=6 declined=0\n'
                'CARDS cached=91 filtered=4 invalidated=3 gpu=3 missed=1 mismatch=0 '
                'shared=4 checked=3 unavailable=1 native=7\n')
        counts = ui.card_counts(meta, data)
        self.assertEqual((counts['gpu'], counts['checked'], counts['unavailable'], counts['native']),
                         (3, 3, 1, 7))
        for old, new in (('cards=6', 'cards=5'), ('checked=3', 'checked=0'), ('native=7', 'native=2'),
                         ('unavailable=1', 'unavailable=2'), ('shared=4', 'shared=2'),
                         ('missed=1', 'missed=2'), ('native=7', 'native=4294967296'),
                         (' checked=3 unavailable=1 native=7', '')):
            with self.subTest(new=new), self.assertRaises(ValueError):
                ui.card_counts(meta, data.replace(old, new))
        waiting = (start + 'GPU cards=1 declined=0\n'
                   'CARDS cached=0 filtered=0 invalidated=0 gpu=0 missed=0 mismatch=0 '
                   'shared=0 checked=0 unavailable=0 native=1\n')
        self.assertEqual(ui.card_counts(dict(meta, desktop_check=False), waiting)['gpu'], 0)
        with self.assertRaises(ValueError):
            ui.card_counts(meta, waiting)

    def setUp(self):
        slots = {'current-slot': 'b'}
        for slot in ('a', 'b'):
            slots['slot-unbootable:'+slot] = 'no'
            slots['slot-successful:'+slot] = 'no'
            slots['slot-retry-count:'+slot] = '7'
        self.pack = b'test offline bytes'
        self.info = dict(bytes=len(self.pack), seconds=ui.CHECK_SECONDS, sha256=image.sha(self.pack),
                         wifi=False, desktop=True, retail_ui=True, mcompositor=True)
        self.profile = dict(model='oneplus,fajita', serial_sha256='1'*64, image_sha256='2'*64,
                            ab=slots, hardware_sha256=self.info['sha256'], wifi_calibration_readonly=False,
                            panel_usb_id='HT6ABCDEF0000', ui_check=True)
        self.meta = dict(page_flip=True, card_cache=True, card_filter=True, card_worker=True,
                         kernel_release=linux739.RELEASE, mode='ui-check',
                         run_id='HT61111111111', usb_id=self.profile['panel_usb_id'],
                         sha256=self.profile['image_sha256'], hardware=self.info, system_ui=True,
                         ams641rw=True, keyboard=True, organiser=True, chinese=True, display_cycle=False,
                         display_recovery=True, panel_state=True, display_recommit=False, heartbeat=True, compression='xz')

    def test_retail_mode_is_offline_and_disjoint(self):
        self.assertFalse(ui.mode({}))
        self.assertTrue(ui.mode(self.meta))
        self.assertEqual(hardware.launch_mode(self.meta), 'ui-check')
        ordinary = self.meta | dict(mode='panel', chinese=False, hardware=self.info | dict(seconds=1800))
        self.assertTrue(ui.mode(ordinary))
        for mode in (ordinary, self.meta):
            self.assertTrue(ui.mode(mode | dict(hardware=mode['hardware'] | dict(startup_muted=True))))
        self.assertFalse(hardware.launch_mode(ordinary))
        audit = ordinary | dict(hardware=self.info | dict(seconds=120, storage_survey=True, boot_audit=True))
        self.assertTrue(ui.mode(audit))
        for extra in (dict(performance=True), dict(rescue_copy='x'), dict(mode='ui-check'),
                      dict(hardware=audit['hardware'] | dict(seconds=150)),
                      dict(hardware=audit['hardware'] | dict(storage_survey=False))):
            with self.assertRaises(ValueError):
                ui.mode(audit | extra)
        for seconds in (True, '120', 120.0, 119, 1801):
            with self.subTest(seconds=seconds), self.assertRaises(ValueError):
                ui.mode(ordinary | dict(hardware=self.info | dict(seconds=seconds)))
        for delta in (dict(wifi=True), dict(seconds=1800), dict(retail_ui=1), dict(embedded=False),
                      dict(bytes=True), dict(bytes=0), dict(bytes=-1), dict(sha256='x'*64), dict(sha256=None),
                      dict(usb_network=True), dict(rom={}), dict(storage_survey=True), dict(acoustic_check=True),
                      dict(modem_check='host-power'), dict(wifi_scan_only=True),
                      dict(startup_muted=False), dict(startup_muted=1)):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                ui.mode(self.meta | dict(hardware=self.info | delta))
        for delta in (dict(hardware=None), dict(mode='standalone'), dict(mode='diagnostic'),
                      dict(chinese=False), dict(ams641rw=False), dict(system_ui=False),
                      dict(organiser=False), dict(keyboard=False)):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                ui.mode(self.meta | delta)

    def test_paired_ui_check_needs_separate_one_use_consent(self):
        self.meta.update(upstart='networks', pr13_setup='configured', feedback=True, trace_version=2)
        self.profile['upstart'] = 'networks'
        paired_boot.check_target(self.profile, self.meta, panel=True)
        for value in (True, None, 0):
            with self.subTest(recommit=value), self.assertRaisesRegex(ValueError, 'wake sequence'):
                paired_boot.check_target(self.profile, self.meta | dict(display_recommit=value), panel=True)
        main = self.meta | dict(mode='panel')
        del main['trace_version']
        standard = self.profile.copy()
        del standard['ui_check']
        paired_boot.check_target(standard, main, panel=True)
        for profile, meta in ((self.profile, main), (standard, self.meta),
                              (self.profile | dict(ui_check=1), self.meta),
                              (standard | dict(ui_check=False), main)):
            with self.assertRaisesRegex(ValueError, 'unpaired UI check'):
                paired_boot.check_target(profile, meta, panel=True)
        phone = paired_boot.PairedPhone(self.profile, Path(sys.executable))
        with evidence_directory() as tmp, patch.object(phone, '_transfer') as transfer:
            folder = Path(tmp)
            (folder/'boot.img').touch()
            with self.assertRaises(ValueError):
                phone.boot_once(folder, self.meta, panel_out=folder/'a')
            transfer.assert_not_called()
            phone.boot_once(folder, self.meta, panel_out=folder/'a', host_mode='ui-check')
            transfer.assert_called_once()
            with self.assertRaisesRegex(ValueError, 'already been requested'):
                phone.boot_once(folder, self.meta, panel_out=folder/'b', host_mode='ui-check')
            transfer.assert_called_once()

    def test_transfer_needs_isolated_marker(self):
        for mode in (None, 'host-power', 'passive-scan'):
            with self.assertRaises(ValueError):
                receiver.Sender(self.meta, self.pack, 1800000000, host_mode=mode)
        sender = receiver.Sender(self.meta, self.pack, 1800000000, host_mode='ui-check')
        ready = f'\nHARDWARE session={ui.CHECK_SECONDS} wifi=0\nPACK ready\n'.encode()
        mark = b'UI_CHECK isolated=1\n'
        self.assertTrue(sender.pending(ready+mark))
        self.assertFalse(sender.pending(ready))
        self.assertFalse(sender.pending(ready+mark+mark))
        self.assertFalse(sender.pending(ready+mark+b'MODEM_TEST mode=host-power\n'))
        ordinary = receiver.Sender(self.meta | dict(mode='panel'), self.pack, 1800000000)
        self.assertFalse(ordinary.pending(ready+mark))
        self.assertTrue(ordinary.pending(ready))

    def test_bus_and_pack_are_scoped(self):
        for name in ui.SERVICES:
            rule = f'<allow own="{name}"/>'.encode()
            self.assertNotIn(rule, build.session_bus(True))
            self.assertEqual(build.session_bus(True, True).count(rule), 1)
        pictures = [n for n in ui.LATE if n.endswith('.jpg')]
        self.assertEqual(len(pictures), 29)
        self.assertTrue(all(hardware.permissions(n) == 0o644 and ' ' not in n for n in pictures))
        self.assertTrue(all(n.startswith(('lib/', 'usr/share/backgrounds/')) for n in ui.LATE))
        self.assertIn('usr/share/backgrounds/Blue lights.jpg', ui.PINS)

    def test_settings_requires_original_launcher(self):
        self.assertEqual(launcher.ENTRIES[ui.MAIN], ui.PINS[ui.MAIN])
        self.assertIn('usr/share/dbus-1/services/com.nokia.duicontrolpanel.service', launcher.ENTRIES)
        self.assertIn('usr/bin/invoker', launcher.RUNTIME)
        self.assertIn('usr/bin/single-instance', launcher.RUNTIME)

    def test_retail_wallpaper_requires_sysuid_and_the_observed_arm_decoder(self):
        text = 'System UI pid=57\nUI_TEST image=1 label=lock front=home\n'
        for role, library in (('LockDecoder', 'libsysuid-screenlock-nokia.so=1'),
                              ('LockAmJpeg', '/usr/lib/qt4/plugins/imageformats/libamjpegplugin.so=1'),
                              ('LockQtJpeg', '/usr/lib/qt4/plugins/imageformats/libqjpeg.so=0')):
            text += (f'PROCESS {role} /usr/bin/sysuid pid=57 QtGui=1 {library} emulation=0\n'
                     f'OWNER {role} pid=57 uid=1000 gid=1000\n')
        text += 'WM jpeg_window=lock pid=57\nUI_TEST image=2 label=unlocked front=home\n'
        ui.check_lock_decoder(text)
        for old, new in [('pid=57 QtGui=1', 'pid=56 QtGui=1'), ('pid=57 uid=1000', 'pid=57 uid=0'),
                         ('libamjpegplugin.so=1', 'libamjpegplugin.so=0'), ('libqjpeg.so=0', 'libqjpeg.so=1'),
                         ('jpeg_window=lock pid=57', 'jpeg_window=lock pid=58'),
                         ('/usr/lib/qt4/plugins', '/tmp'), ('image=2 ', 'image=3 ')]:
            with self.assertRaises(ValueError):
                ui.check_lock_decoder(text.replace(old, new))
        rgb = b'\xff'*(480*854*3)
        with patch.object(ui, 'RETAIL_LOCK', ui.sha(rgb[240*1440:780*1440])):
            ui.check_render('lock', rgb, overlay=True)
            self.assertRaises(ValueError, ui.check_render, 'lock', rgb)
            for y in (240, 779):
                damaged = bytearray(rgb)
                damaged[y*1440+1439] -= 1
                self.assertRaises(ValueError, ui.check_render, 'lock', bytes(damaged), overlay=True)

    def test_mode_configuration_changes_only_the_hardware_list(self):
        data = (b'[Modules]\nModules=radiostates;display;inactivity\n[PowerKey]\n'
                b'PowerKeyLongDelay=1500\nPowerKeyShortAction=tklock-lock\nPowerKeyLongAction=poweroff\n')
        with patch.dict(device_mode.PIN, {device_mode.CONFIG: {'sha256': image.sha(data)}}):
            self.assertEqual(device_mode.config(data), data.replace(b'Modules=radiostates;display;inactivity',
                                                                    device_mode.MODULES))
            for wrong in (data.replace(b'1500', b'1000'), data.replace(b'poweroff', b'menu')):
                with self.assertRaises(ValueError):
                    device_mode.config(wrong)
        policy = ET.Element('policy')
        device_mode.restrict_bus(policy)
        for name in ('req_trigger_powerkey_event', 'req_powerup', 'req_shutdown', 'req_reboot'):
            path = '/com/nokia/' + ('mce' if name.startswith('req_trigger') else 'dsme') + '/request'
            self.assertEqual([rule.attrib for rule in policy if rule.get('send_member') == name],
                             [dict(send_type='method_call', send_path=path, send_member=name)])
            self.assertIsNotNone(policy.find(f'deny[@send_member="{name}"]'))

    def test_hold_announced_by_the_native_daemon_before_release(self):
        data = ('Heartbeat pid=34\nPOWER_EDGE down=1 ms=1000\nPOWER_EDGE down=0 ms=1200\n'
                'POWER_EDGE down=1 ms=4000\nMODE shutdown=dsme pid=34 ms=5540 held=1\n'
                'POWER_EDGE down=0 ms=6420\n')
        self.assertEqual(device_mode.check_keys(data, ('short', 'shutdown')), 1540)
        for wrong in (data.replace('held=1', 'held=0'), data.replace('dsme pid=34', 'dsme pid=35'),
                      data.replace('5540', '5499'), data.replace('5540', '6450'), data.replace('1200', '2501'),
                      data.replace('down=1', 'down=0'), data+'POWER_EDGE down=1 ms=6430\n'):
            with self.assertRaises(ValueError):
                device_mode.check_keys(wrong, ('short', 'shutdown'))
        with self.assertRaises(ValueError):
            device_mode.check_keys(data, ('short',)*2)

    def test_locked_hold_and_wake_cannot_request_shutdown(self):
        prior = ('Heartbeat pid=42\nPOWER_EDGE down=1 ms=2000\nPOWER_EDGE down=0 ms=4400\n'
                 'POWER_EDGE down=1 ms=6400\nPOWER_EDGE down=0 ms=6600\n')
        release = 'POWER_EDGE down=1 ms=8400\nPOWER_EDGE down=0 ms=10800\n'
        expected = ('locked', 'short', 'shutdown')
        event = 'MODE shutdown=dsme pid=42 ms=9970 held=1\n'
        data = prior + release.replace('POWER_EDGE down=0', event+'POWER_EDGE down=0')
        self.assertEqual(device_mode.check_keys(data, expected), 1570)
        for wrong in (prior+release, prior+release+event, prior+event+release,
                      data.replace('4400', '2190'), data.replace('9970', '3560'),
                      data.replace('6600', '8820'), data+event, data.replace('10800', '10600')):
            with self.assertRaises(ValueError):
                device_mode.check_keys(wrong, expected)

    def test_replay_reports_first_stop_and_last_preceding_frame(self):
        images = ('UI_TEST image=19 label=resumed_calc front=calc\n'
                  'UI_TEST image=20 label=clock front=clock\n')
        ui.check_replay_progress(images)
        with self.assertRaisesRegex(ValueError, r'failed \(foreground\) after frame 20 \(clock\)$'):
            ui.check_replay_progress(images+'UI_TEST failed=foreground\n'+images+'UI_TEST failed=editor\n')
        with self.assertRaisesRegex(ValueError, r'stopped \(contact\) before the first frame$'):
            ui.check_replay_progress('UI_TEST stopped=contact\n'+images)
        with self.assertRaisesRegex(ValueError, r'failed \(unknown\) before the first frame$'):
            ui.check_replay_progress('UI_TEST failed=unexpected extra text\n')

    def test_late_standby_is_reported_but_never_passes_the_checkpoint(self):
        frame = 'UI_TEST image=9 label=short_timeout front=duicontrolpanel.launch\n'
        stop = 'UI_TEST failed=idle-standby\n'
        lock = ('LOCK mode=locked delay=15\nLOCK request=1\n'
                'LOCK visible=1 opens=2 closes=1\n')
        standby = 'STANDBY request=1 cause=mode\nSTANDBY visible=1\n'
        with self.assertRaisesRegex(ValueError, r'failed \(idle-standby\).*standby reported after stop$'):
            ui.check_replay_progress(frame+stop+lock+'DSP accel samples=1025\n'+standby)
        for tail in (lock, standby, standby+lock, lock.replace('15', '30')+standby,
                     lock+'LOCK request=0\n'+standby, 'UI_TEST failed=other\n'+lock+standby):
            with self.assertRaisesRegex(ValueError, r'failed \(idle-standby\).* \(short_timeout\)$'):
                ui.check_replay_progress(lock+standby+frame+stop+tail)

    def test_unlock_must_clear_sysuid_before_menu_or_app_input(self):
        image = ('UI_TEST image=2 label=unlocked front=home window=1200002 '
                 'lock=0 phase=0 hash=1bab23ef\n')
        ui.check_replay_progress(image)
        for state in ('lock=8000a6 phase=2', 'lock=8000a6 phase=0', 'lock=0 phase=3'):
            failed = image.replace('lock=0 phase=0', state)
            for tail in ('', 'UI_TEST failed=unlock\n', 'UI_TEST failed=menu_early\n'):
                with self.subTest(state=state, tail=tail), self.assertRaisesRegex(
                        ValueError, r'failed \(unlock\) at frame 2 \(unlocked\)$'):
                    ui.check_replay_progress(failed + tail)
            with self.assertRaisesRegex(ValueError, r'stopped \(contact\) before the first frame$'):
                ui.check_replay_progress('UI_TEST stopped=contact\n' + failed)
        with self.assertRaisesRegex(ValueError, r'failed \(menu_early\) after frame 2 \(unlocked\)$'):
            ui.check_replay_progress(image + 'UI_TEST failed=menu_early\n')

    def test_clock_requires_two_timed_launcher_readbacks(self):
        shots = [('home',), ('lock',), ('again',)]
        record = ('CLOCK source=host sample=1704067100 realtime=1704067100\n'
                  'WM clock=home image=0 utc=1704067120\n'
                  'WM clock=again image=2 utc=1704067232\n')
        self.assertEqual(ui.clock_checks(record, shots, 'again'),
                         dict(home=1704067120, again=1704067232))
        for wrong in ('', record*2, record.replace('again', 'home'), record.replace('image=2', 'image=1'),
                      record.replace('image=0', 'image=3'), record.replace('7232', '7145'),
                      record.replace('7232', '7450'), record.replace('7120', '7099')):
            with self.assertRaises(ValueError):
                ui.clock_checks(wrong, shots, 'again')

    def test_clock_excludes_only_observed_upstart_wait(self):
        shots = [('home',), ('lock',), ('again',)]
        record = ('CLOCK source=host sample=1704067100 realtime=1704067100\n'
                  'PANEL_REPORT phase=boot uptime=9829\nPANEL_REPORT phase=home uptime=49969\n'
                  'WM clock=home image=0 utc=1704067161\n'
                  'WM clock=again image=2 utc=1704067272\n'
                  'SETUP INIT_DONE=65.37 INIT_DONE\n')
        self.assertEqual(ui.clock_checks(record, shots, 'again', configured_case='desktop'),
                         dict(home=1704067161, again=1704067272))
        with self.assertRaises(ValueError):
            ui.clock_checks(record, shots, 'again')
        overlay = (record.replace('49969', '87969').replace('65.37', '103.37')
                   .replace('7161', '7199').replace('7272', '7310'))
        stamps = ui.clock_checks(overlay, shots, 'again', configured_case='desktop', transfer_ms=38_000)
        self.assertEqual(stamps, dict(home=1704067199, again=1704067310))
        for case, transfer in (('desktop', 0), ('apps', -1), ('motion', 79_000), (None, 38_000),
                               ('media', 38_000)):
            with self.subTest(case=case, ms=transfer), self.assertRaises(ValueError):
                ui.clock_checks(overlay, shots, 'again', configured_case=case, transfer_ms=transfer)
        for change in (('INIT_DONE=', 'missing='), ('phase=home', 'phase=end'),
                       ('65.37', '80.00'), ('65.37', '50.20'), ('7161', '7154'),
                       ('7161', '7176'), ('7272', '7250'), ('7272', '7312')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                ui.clock_checks(record.replace(*change), shots, 'again', configured_case='desktop')

    def test_status_clock_reads_proportional_glyphs_and_rollover(self):
        chars = '0123456789:'
        strokes = {c: bytes([i+1])*3*(1+i%3) for i, c in enumerate(chars)}
        pins = tuple(image.sha(strokes[c]*36) for c in chars)

        def bar(text, *, joined=False):
            line = b''.join(strokes[c]+(b'' if joined and c == '4' else bytes(3)) for c in text)
            return (bytes(1440-len(line))+line)*36

        self.assertEqual(len(ui.pixels._RETAIL_STATUS_TIME), len(chars))
        self.assertEqual(len(set(ui.pixels._STATUS_TIME+ui.pixels._RETAIL_STATUS_TIME)), 2*len(chars))
        for digest in ui.pixels._RETAIL_STATUS_TIME:
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
        with patch.object(ui.pixels, '_RETAIL_STATUS_TIME', pins):
            ui.check_status_time(bar('9:41', joined=True), 1704067200+101*60, overlay=True)
            ui.check_status_time(bar('7:59'), 1704067202, overlay=True)
            with self.assertRaisesRegex(ValueError, 'stale'):
                ui.check_status_time(bar('7:59'), 1704067203, overlay=True)
            with self.assertRaisesRegex(ValueError, 'glyph'):
                ui.check_status_time(bar('8:00'), 1704067200)
            changed = bytearray(bar('8:00'))
            changed[-6] ^= 1
            with self.assertRaisesRegex(ValueError, 'glyph'):
                ui.check_status_time(changed, 1704067200, overlay=True)
        with patch.object(ui.pixels, '_STATUS_TIME', pins):
            with self.assertRaisesRegex(ValueError, 'glyph'):
                ui.check_status_time(bar('8:00'), 1704067200, overlay=True)
            ui.check_status_time(bar('8:00'), 1704067200)
            ui.check_status_time(bar('7:59'), 1704067202)
            ui.check_status_time(bar('23:59'), 1704124799)
            ui.check_status_time(bar('0:00'), 1704124800)
            adjacent = bar('9:41', joined=True)
            ui.check_status_time(adjacent, 1704067200+101*60)
            with self.assertRaisesRegex(ValueError, 'stale'):
                ui.check_status_time(adjacent, 1704067200+102*60+4)
            damaged = bytearray(adjacent)
            damaged[-3-len(strokes['1'])] ^= 1
            with self.assertRaisesRegex(ValueError, 'glyph'):
                ui.check_status_time(damaged, 1704067200+101*60)
            for text in ('', '7:59', '8:01', '8:0', '8:60', '24:00', '8::00', '8000'):
                with self.subTest(text=text), self.assertRaises(ValueError):
                    ui.check_status_time(bar(text), 1704067204)
            changed = bytearray(bar('8:00'))
            changed[-6] ^= 1
            with self.assertRaisesRegex(ValueError, 'glyph'):
                ui.check_status_time(changed, 1704067200)

    def test_timed_offline_profile_and_inputs(self):
        data = (b'# device\nformat24 = "@format24@",\nuseNitz = "true",\nautoTime = "true",\n'
                b'guessTz = "true",\ntz="Europe/Helsinki" .\n')
        tree = image.Tree()
        tree.file(time_service.ORIGINAL, data)
        tree.file('usr/share/zoneinfo/Asia/Shanghai', b'zone')
        tree.link('etc/localtime', '/usr/share/zoneinfo/Asia/Shanghai')
        tree.file('init', b'/usr/bin/timed\0/usr/lib/libfajita-time-device.so')
        tree.file('bin/screen-service', b'MCE')
        tree.file(time_service.DEVICE, b'settimeofday\0/run/fajita')
        pin = dict(sha256=image.sha(data), size=len(data))
        sources = {time_service.ORIGINAL: dict(source='/'+time_service.PROFILE, sha256=image.sha(data))}
        with patch.dict(time_service.PIN, {time_service.PROFILE: pin}, clear=True):
            time_service.install(tree)
            self.assertEqual(tree.resolve(time_service.PROFILE),
                             b'# device\nformat24 = "true",\nuseNitz = "false",\nautoTime = "false",\n'
                             b'guessTz = "false",\ntz="Asia/Shanghai" .\n')
            time_service.verify(tree, dict(sources=sources))
            with self.assertRaises(ValueError):
                time_service.customize(data+b' ')
            with self.assertRaises(ValueError):
                time_service.verify(tree, dict(sources={}))
            for name in ('usr/sbin/hwclock', 'var/cache/timed/aegis/events.data', 'var/cache/timed/DEBUG'):
                tree.file(name, b'')
                with self.assertRaises(ValueError):
                    time_service.verify(tree, dict(sources=sources))
                del tree.rows[name]
            for method in (b'com.nokia.time', b'get_wall_clock_info', b'wall_clock_settings'):
                del tree.rows['bin/screen-service']
                tree.file('bin/screen-service', method)
                with self.assertRaises(ValueError):
                    time_service.verify(tree, dict(sources=sources))

    def test_timed_bus_restricts_methods(self):
        policy = ET.Element('policy')
        device_mode.restrict_bus(policy)
        clock = dict(send_destination='com.nokia.time', send_type='method_call')
        rules = [(node.tag, node.attrib) for node in policy if node.get('send_destination') == 'com.nokia.time']
        self.assertEqual(rules, [('deny', clock)] + [
            ('allow', dict(clock, send_path='/com/nokia/time', send_interface='com.nokia.time',
                           send_member=member)) for member in ('get_wall_clock_info', 'wall_clock_settings')])
        self.assertNotIn(b'com.nokia.time', build.session_bus(True, True, extended=True))

    def test_mode_owners_and_module_placement(self):
        rows = ['Heartbeat pid=42', 'MODE desktop=ready', 'System UI pid=44',
                '[OK] PR1.3 timed owner rc=0', '45',
                'MODE pulse=12 replies=12 span=151991 ok=1']
        processes = {'sbin/dsme-server': 42, 'sbin/mce': 43, 'usr/bin/sysuid': 44, 'usr/bin/timed': 45}
        for role, (name, module) in (device_mode.CLIENTS | ui.SYSTEM_CLIENTS).items():
            pid = processes.setdefault(name, 42+len(processes))
            gui = int(name == 'usr/bin/sysuid')
            rows += [f'PROCESS {role} /{name} pid={pid} QtGui={gui} {module}=1 emulation=0',
                     f'OWNER {role} pid={pid} uid=1000 gid=1000']
        text = '\n'.join(rows)+'\n'
        ui.check_mode_services(text)
        for wrong in (text.replace('pid=43', 'pid=42'), text.replace('uid=1000', 'uid=0'),
                      text.replace('timed owner rc=0', 'timed owner rc=1'),
                      text.replace('[OK] PR1.3 timed', '[OK] PR1.3 timed owner rc=0\n[OK] PR1.3 timed'),
                      text+'[FAIL] PR1.3 timed owner rc=1\n',
                      text.replace('\n45\n', '\n44\n'), text+'EXIT timed=0\n',
                      text.replace('libtimed.so.0=1', 'libtimed.so.0=0'),
                      text.replace('TimeDevice pid=45', 'TimeDevice pid=44'),
                      text.replace('pid=45', 'pid=43'),
                      text.replace('display.so=1', 'display.so=0'), text.replace('iphb.so', 'timer.so'),
                      text.replace('heartbeat.so=1', 'heartbeat.so=0'),
                      text.replace('replies=12', 'replies=13'), text.replace('replies=12', 'replies=10'),
                      text.replace('span=151991', 'span=130000'), text.replace('span=151991', 'span=200000'),
                      text.replace('MODE pulse=', 'OTHER pulse='), text.replace('ok=1', 'ok=0'),
                      text.replace('libbattery.so', 'libmock.so'),
                      text.replace('libpowersavemode.so', 'libmock.so'),
                      text.replace('libproximity.so', 'libmock.so'),
                      text.replace('System UI pid=44', 'System UI pid=49'), text.replace('pid=44', 'pid=43'),
                      text.replace('libsysuid-screenlock-nokia.so=1', 'libsysuid-screenlock-nokia.so=0'),
                      text.replace('libsysuid-volume-nokia.so=1', 'libsysuid-volume-nokia.so=0'),
                      text.replace('PROCESS KeyService', 'PROCESS Other'),
                      text+'EXIT mce=0\n', text+'EXIT Heartbeat=1\n', text.replace('desktop=ready', '')):
            with self.assertRaises(ValueError):
                ui.check_mode_services(wrong)

    def test_lock_records_require_complete_transitions(self):
        a = 'LOCK mode=locked delay=60\nLOCK request=1\nLOCK visible=1 opens=1 closes=0\n'
        b = 'LOCK request=0\nLOCK visible=0 opens=1 closes=1\n'
        self.assertEqual(ui.check_locks(a), dict(opened=1, unlocked=0))
        self.assertEqual(ui.check_locks(a+b), dict(opened=1, unlocked=1))
        dim = 'STANDBY request=1 cause=mode\nSTANDBY visible=1\n'
        wake = 'STANDBY request=0 cause=mode\nSTANDBY visible=0\n'
        self.assertEqual(ui.check_locks(a+dim), dict(opened=1, unlocked=0))
        self.assertEqual(ui.check_locks(a+dim+b), dict(opened=1, unlocked=1))
        self.assertEqual(ui.check_locks(a+dim+wake+b), dict(opened=1, unlocked=1))
        for invalid in (dim, a+wake, a+b+dim, a+dim+dim, a+dim+wake+wake, a+dim.splitlines()[0],
                        a+dim.replace('mode', 'key'), a+dim+wake.replace('visible=0', 'visible=1')):
            with self.subTest(report=invalid), self.assertRaises(ValueError):
                ui.check_locks(invalid)
        c = a.replace('delay=60', 'delay=15').replace('opens=1 closes=0', 'opens=2 closes=1')
        self.assertEqual(ui.check_locks(a+b+c), dict(opened=2, unlocked=1))
        for invalid in ('', b, a.replace('mode=locked', 'cause=initial'), a+b+c.replace('15', '0'), a+a, a+b+a, a+'LOCK request=0\n', a+'LOCK timeout=1\n',
                        a+b+'EXIT screen-service=2\n', a+b+'LOCK service_failed=1\n'):
            with self.assertRaises(ValueError):
                ui.check_locks(invalid)

    def test_settings_full_bands_cannot_mix_selected_and_retail_fonts(self):
        # Keep the existing About scrollbar columns black, as in the reference.
        rgb = (bytes([255])*(471*3)+bytes(12)+bytes([255])*15)*854
        heading = ui.sha(bytes([255])*(468*60*3))
        for label, digest in ui.RETAIL_BANDS.items():
            first, end, old = ui.BANDS[label]
            self.assertNotEqual(old, digest)
            with self.subTest(label=label), patch.dict(ui.TITLES, {label: heading}), \
                    patch.dict(ui.RETAIL_BANDS, {label: ui.sha(rgb[first*1440:end*1440])}):
                ui.check_render(label, rgb, overlay=True)
                with self.assertRaises(ValueError):
                    ui.check_render(label, rgb)
                for pixel in (first*1440, first*1440+336*3, end*1440-1):
                    broken = bytearray(rgb)
                    broken[pixel] ^= 1
                    with self.assertRaises(ValueError):
                        ui.check_render(label, broken, overlay=True)
        self.assertNotEqual(ui.RETAIL_TIMEOUT_DIALOG, ui.TIMEOUT_DIALOG)
        full = ui.sha(rgb[249*1440:622*1440])
        with patch.dict(ui.BANDS, {'timeout': (249, 306, ui.sha(rgb[249*1440:306*1440]))}), \
                patch.object(ui, 'RETAIL_TIMEOUT_DIALOG', full):
            ui.check_render('timeout', rgb, overlay=True)
            with self.assertRaisesRegex(ValueError, 'timeout dialog'):
                ui.check_render('timeout', rgb)
            damaged = bytearray(rgb)
            damaged[622*1440-1] ^= 1
            with self.assertRaisesRegex(ValueError, 'timeout dialog'):
                ui.check_render('timeout', damaged, overlay=True)

    def test_settings_uses_four_bounded_stationary_list_drags(self):
        events = ['battery', (61500, 750), (62300, 204), 'language', 'events',
                  (100400, 124), (101400, 670), 'tones', (107900, 750), (108600, 684),
                  'about', (111200, 124), (112000, 750), 'wallpaper']
        lines = [f'UI_TEST image={ui.SHOTS.index(e)} label={e} front=dcp' if isinstance(e, str) else
                 f'WM settings_target={e[0]} y={e[1]} stable_ms=250 wait_ms=900' for e in events]
        text = '\n'.join(lines)
        ui.check_settings_scrolls(text)
        # The first drag was 437 ms late. Scheduling its tap from the
        # unadjusted clock would spend that time twice.
        trace = []
        labels = ('battery', 'events', 'tones', 'about')
        for i, (start, gap) in enumerate(((61937, 800), (100800, 1000), (108400, 700), (111600, 800))):
            trace += [dict(kind='image', index=ui.SHOTS.index(labels[i])),
                      dict(kind='step', step=2*i+1, action=3, us=start*1000),
                      dict(kind='step', step=2*i+2, action=1, us=(start+gap+250)*1000)]
        ui.check_scroll_intervals(text, trace)
        for i in range(2, len(trace), 3):
            early = trace[i] | dict(us=trace[i]['us']-437000)
            for pair in ([], [trace[i-1]], [trace[i-1], early], [trace[i], trace[i-1]],
                         [trace[i-1], trace[i] | dict(step=99)]):
                with self.subTest(tap=i, pair=pair), self.assertRaisesRegex(ValueError, 'drag'):
                    ui.check_scroll_intervals(text, trace[:i-1]+pair+trace[i+1:])
        with self.assertRaisesRegex(ValueError, 'drag'):
            ui.check_scroll_intervals(text, trace[3:6]+trace[:3]+trace[6:])
        for before, after in (('stable_ms=250', 'stable_ms=249'), ('wait_ms=900', 'wait_ms=901'),
                              ('wait_ms=900', 'wait_ms=249'), ('y=750', 'y=501'), ('y=124', 'y=750'),
                              ('y=204', 'y=205'), ('62300', '61500'), (lines[5], ''),
                              (lines[2], lines[2]+'\n'+lines[2]), ('label=about', 'label=other')):
            with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                ui.check_settings_scrolls(text.replace(before, after, 1))

    def test_standby_requires_an_idle_lock_and_a_double_tap_before_unlock(self):
        sample = 'WM idle_ms=20431 sample_ms=27197\n'
        data = ('UI_TEST image=9 label=short_timeout front=dcp\nLOCK mode=locked delay=15\n'
                'STANDBY visible=1\n'+sample+'UI_TEST image=10 label=standby front=dcp\n'
                'UI_TEST image=11 label=single front=dcp\nSTANDBY visible=0\n'
                'UI_TEST image=12 label=woken front=dcp\nUI_TEST image=13 label=battery front=dcp\n')
        self.assertEqual(ui.check_idle(data), 20431)
        for bad in (data.replace('20431', '14999'), data.replace('27197', '20300'),
                    data.replace(sample, ''), data+sample, data.replace('15\n', '30\n'),
                    data.replace(sample, sample+'POWER_EDGE down=1 ms=40000\n'),
                    data.replace('STANDBY visible=0\n', '').replace('UI_TEST image=11', 'STANDBY visible=0\nUI_TEST image=11')):
            with self.assertRaises(ValueError):
                ui.check_idle(bad)

    def test_original_system_info_and_public_model_are_required(self):
        probe = (b'com.nokia.SystemInfo GetConfigValue GetConfigKeys /component/product-name '
                 b'SYSTEM_INFO /usr/bin/sysinfo_service')
        ui.verify_system_info(probe, b'')
        guest = probe+b'\0/run/pr13/merged/usr/bin/sysinfo_service\0SYSTEM_INFO_ERROR step='
        ui.verify_system_info(guest, b'', overlay=True)
        with self.assertRaisesRegex(ValueError, 'namespace'):
            ui.verify_system_info(guest, b'')
        for bad in (probe, guest.replace(b'/run/pr13/merged', b'/tmp'), guest.replace(b'_ERROR', b'')):
            with self.assertRaisesRegex(ValueError, 'namespace'):
                ui.verify_system_info(bad, b'', overlay=True)
        for bad in (b'GetConfigKeys', b'/component/product-name', b'sysinfo_service'):
            self.assertRaises(ValueError, ui.verify_system_info, probe.replace(bad, b''), b'')
        for bad in (b'/proc/device-tree/model', b'_ZN10QtMobility17QSystemDeviceInfo5modelEv',
                    b'_ZN10QtMobility17QSystemDeviceInfo12manufacturerEv'):
            self.assertRaises(ValueError, ui.verify_system_info, probe, bad)
        proof = 'SYSTEM_INFO /usr/bin/sysinfo_service pid=200 uid=1000 keys=1 model_bytes=10\n'
        self.assertEqual(ui.check_system_info(proof), dict(pid=200, keys=1, model_bytes=10))
        for bad in ('', proof*2, proof.replace('200', '1'), proof.replace('1000', '0'),
                    proof.replace('keys=1', 'keys=2'), proof.replace('bytes=10', 'bytes=9'),
                    proof.replace('sysinfo_service', 'sysinfod')):
            self.assertRaises(ValueError, ui.check_system_info, bad)

    def test_original_battery_endpoint_and_properties(self):
        self.assertIsNone(build.context_provider(False, True))
        self.assertNotIn(b'org.harmattan.Fajita.Power', build.session_bus(True, True))
        self.assertIn(b'org.harmattan.Fajita.Power', build.session_bus(True))
        self.assertIn(b'Battery.ChargePercentage', build.context_provider(False))
        self.assertRaises(ValueError, ui.sysuid.battery_keys, b'<provider/>')
        power = (b'libbmeipc.so.0 libqmsystem2.so.1 /tmp/.bmesrv /tmp/.bmeevt bmeipc_getcookie '
                 b'bmeipc_recv bmeipc_reply capacity_level BME verified capacity= '
                 b'getRemainingCapacityPct getBatteryCondition')
        ui.verify_battery(power, b'')
        for bad in (b'libbmeipc.so.0', b'.bmeevt', b'bmeipc_recv', b'getBatteryCondition'):
            self.assertRaises(ValueError, ui.verify_battery, power.replace(bad, b''), b'')
        for bad in (b'bq27411', b'_ZNK5MeeGo9QmBattery16getChargingStateEv'):
            self.assertRaises(ValueError, ui.verify_battery, power, bad)

    def test_battery_readers_agree_and_leave_unmeasured_values_unknown(self):
        def sample(level, charging, state, indicator):
            return ('[OK] ContextKit directory rc=0\n[OK] ContextKit subscriber rc=0\n'
                    f'BME verified capacity={level} charging={charging} state={state} '
                    'wear=unknown estimates=unknown\n'
                    f'CONTEXT verified capacity={level} charging={indicator}\n'
                    f'BATTERY_HAL pid=23 capacity={level} bars={level}/100 mv=4274 signal={level}\n'
                    'MCE psm=0\nBUS system com.nokia.bme pid=23 other=0\n')

        full = sample(100, 1, 3, 0)
        self.assertEqual(ui.check_battery(full), dict(capacity=100, charging=1, state=3, mv=4274, power_saving=False))
        charging = sample(93, 1, 2, 1)
        self.assertEqual(ui.check_battery(charging)['capacity'], 93)
        for bad in ('93/0', '93/93', '100/93'):
            self.assertRaises(ValueError, ui.check_battery, charging.replace('93/100', bad))
        self.assertRaises(ValueError, ui.check_battery, charging.replace('signal=93', 'signal=100'))
        for good in (sample(0, 0, 0, 0), sample(16, 0, 1, 0), sample(15, 1, 2, 1)):
            ui.check_battery(good)
        self.assertTrue(ui.check_battery(full.replace('psm=0', 'psm=1'))['power_saving'])
        for bad in (full.replace('bars=100', 'bars=99'), full.replace('signal=100', 'signal=0'),
                    full.replace('mv=4274', 'mv=0'), full.replace('pid=23', 'pid=24', 1),
                    full.replace('mv=4274', 'mv=3499'), full.replace('mv=4274', 'mv=4501'),
                    full.replace('other=0', 'other=1'), full.replace('BUS system', 'BUS session'),
                    full.replace('psm=0', 'psm=2'), full+'MCE psm=0\n', full+'EXIT battery-hal=0\n',
                    full+'EXIT hald-addon-bme=0\n', '', full + full, full + 'EXIT Power context=2\n',
                    full.replace('wear=unknown', 'wear=good'),
                    full.replace('estimates=unknown', 'estimates=0'), full.replace('capacity=100', 'capacity=99', 1),
                    sample(101, 1, 3, 0), sample(45, 1, 2, 0), sample(0, 0, 1, 0), sample(35, 1, 0, 1),
                    sample(100, 1, 3, 1), full.replace('[OK]', '[FAIL]')):
            self.assertRaises(ValueError, ui.check_battery, bad)

    def test_match_clients_to_their_unprivileged_processes(self):
        def client(role, pid, exe, library):
            owner = ''
            if exe in launcher.APPS:
                owner = f'BOOSTED {role} /{exe} pid={pid}\n'
                exe = launcher.DAEMON
            gui = int(exe != 'bin/screen-service' and not exe.startswith('usr/sbin/'))
            return (owner + f'PROCESS {role} /{exe} pid={pid} QtGui={gui} '
                    f'{library}=1 emulation=0\nOWNER {role} pid={pid} uid=1000 gid=1000\n')
        lock = client('ScreenLock', 21, 'usr/bin/sysuid', 'libsysuid-screenlock-nokia.so')
        battery = (client('BatteryPlugin', 21, 'usr/bin/sysuid', 'battery-1.so') +
                   client('BatteryIPC', 21, 'usr/bin/sysuid', 'libbmeipc.so.0') +
                   client('Battery', 28, ui.DCP, 'libbatteryapplet.so') +
                   client('BatteryAPI', 28, ui.DCP, 'libqmsystem2.so.1') +
                   client('BatteryBackend', 28, ui.DCP, 'libbmeipc.so.0'))
        page = ('WM applet=battery window=abc pid=28\n'
                'UI_TEST image=13 label=battery front=duicontrolpanel.launch window=abc lock=0 phase=0 hash=f\n')
        volume = client('VolumeBar', 21, 'usr/bin/sysuid', 'libsysuid-volume-nokia.so')
        policy = (client('KeyService', 31, 'usr/sbin/qmkeyd2', 'libQtNetwork.so.4') +
                  client('Policy', 32, 'usr/sbin/ohmd', 'libohm_resource.so') +
                  client('PolicyContext', 33, 'usr/sbin/pcfd', 'libcontextprovider.so.0'))
        peer = client('ScreenService', 20, 'bin/screen-service', 'libgconf-2.so')
        control = client('DCP', 27, ui.DCP, 'libduicontrolpanel.so')
        light = client('Brightness', 27, ui.DCP, 'libdisplayapplet.so')
        adapter = client('ControlPanelAdapter', 27, ui.DCP, 'libfajita-dcp.so')
        about = (client('About', 29, ui.DCP, 'libaboutapplet.so') +
                 client('QtSystemInfo', 29, ui.DCP, 'libQtSystemInfo.so.1') +
                 'WM applet=about window=def pid=29\n'
                 'UI_TEST image=26 label=about front=duicontrolpanel.launch window=def lock=0 phase=0 hash=f\n')
        clock = (client('DateTime', 30, ui.DCP, 'libdatetimeapplet.so') +
                 client('TimeAPI', 30, ui.DCP, 'libqmsystem2.so.1') +
                 client('TimeClient', 30, ui.DCP, 'libtimed.so.0') +
                 'WM applet=clock window=fed pid=30\n'
                 'UI_TEST image=15 label=clock front=duicontrolpanel.launch window=fed lock=0 phase=0 hash=f\n'
                 '[OK] GConf clock format rc=0\n24\n'
                 'WM applet=twelve window=fed pid=30\n'
                 'UI_TEST image=17 label=twelve front=duicontrolpanel.launch window=fed lock=0 phase=0 hash=f\n'
                 '[OK] GConf twelve format rc=0\n12\n')
        home = ('WM applet=settings window=aaa pid=27\n'
                'UI_TEST image=4 label=settings front=duicontrolpanel.launch window=aaa lock=0 phase=0 hash=f\n')
        report = lock + volume + policy + peer + home + control + light + adapter + battery + page + clock + about
        plugins = '/usr/lib/qt4/plugins/imageformats/'
        editor = (client('Wallpaper', 38, ui.DCP, 'libwallpaperapplet2.so') +
                  client('WallpaperAmJpeg', 38, launcher.DAEMON, plugins+'libamjpegplugin.so') +
                  client('WallpaperQtJpeg', 38, launcher.DAEMON, plugins+'libqjpeg.so').replace('so=1', 'so=0') +
                  'WM applet=preview window=aab pid=38\n'
                  'UI_TEST image=28 label=preview front=duicontrolpanel.launch window=aab lock=0 phase=0 hash=f\n')
        self.assertEqual(ui.check_editor_modules(report+editor), ['Wallpaper'])
        with self.assertRaises(ValueError):
            ui.check_editor_modules(report)
        for line in editor.splitlines(keepends=True):
            for altered in ('', line*2):
                with self.subTest(line=line, replaced=bool(altered)), self.assertRaises(ValueError):
                    ui.check_editor_modules(report+editor.replace(line, altered))
        for before, after in [('libqjpeg.so=0', 'libqjpeg.so=1'), ('libamjpegplugin.so=1', 'libamjpegplugin.so=0'),
                              ('libwallpaperapplet2.so=1', 'libwallpaperapplet2.so=0'),
                              ('OWNER WallpaperAmJpeg pid=38', 'OWNER WallpaperAmJpeg pid=27'),
                              ('window=aab pid=38', 'window=aaa pid=38'),
                              ('window=aab pid=38', 'window=aab pid=27'), ('uid=1000', 'uid=0'),
                              ('/usr/lib/qt4/plugins/imageformats/', '/tmp/')]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                ui.check_editor_modules(report+editor.replace(before, after, 1))
        self.assertEqual(len(ui.check_clients(report)), 19)
        self.assertEqual(len(ui.check_clients(report.replace(home, ''), configured=False)), 19)
        # The X server can reuse the same ID for a later DCP process.
        same_id = about.replace('window=def', 'window=abc')
        for shared in (same_id, same_id.replace('pid=29', 'pid=28')):
            self.assertEqual(len(ui.check_clients(report.replace(about, shared))), 19)
        for bad in (report.replace(home, ''), report + home, report.replace(adapter, ''),
                    report.replace('window=aaa pid=27', 'window=aaa pid=28'),
                    report.replace('window=aaa lock', 'window=bbb lock'),
                    report.replace('libfajita-dcp.so=1', 'libfajita-dcp.so=0'),
                    report + light, report.replace('uid=1000', 'uid=0', 1), report.replace(peer, ''),
                    report.replace('libtimed.so.0=1', 'libtimed.so.0=0'),
                    report.replace('twelve window=fed pid=30', 'twelve window=fed pid=28'),
                    report.replace('GConf twelve', 'GConf clock'),
                    report.replace('GConf clock', 'GConf twelve'),
                    report + '[OK] GConf twelve format rc=0\n12\n',
                    report + '[OK] GConf clock format rc=0\n',
                    report + '[FAIL] GConf twelve format rc=1\n',
                    report.replace('\n12\n', '\n24\n'), report.replace('\n24\n', '\n12\n'),
                    report.replace(about, ''), report.replace('window=def pid=29', 'window=def pid=28'),
                    report.replace('libaboutapplet.so=1', 'libaboutapplet.so=0'),
                    report.replace('libQtSystemInfo.so.1=1', 'libQtSystemInfo.so.1=0'),
                    report.replace(about, about.replace('pid=29', 'pid=21')),
                    report.replace('libbatteryapplet.so=1', 'libbatteryapplet.so=0'),
                    report.replace('libqmsystem2.so.1=1', 'libqmsystem2.so.1=0'),
                    report.replace('libbmeipc.so.0=1', 'libbmeipc.so.0=0', 1),
                    report.replace('battery-1.so=1', 'battery-1.so=0'),
                    report.replace(battery, battery.replace('pid=28', 'pid=31')),
                    report.replace('window=abc pid=28', 'window=abc pid=27'),
                    report.replace('window=abc lock', 'window=def lock'), report + page,
                    report.replace(page, page.split('\n', 1)[1] + page.split('\n', 1)[0]),
                    report.replace('UI_TEST image=13', 'UI_TEST image=12 label=woken\nUI_TEST image=13'),
                    report.replace('UI_TEST image=13', 'WM applet=battery window=abc pid=28\nUI_TEST image=13'),
                    report.replace('lock=0 phase=0', 'lock=3 phase=2'),
                    report.replace(page, ''),
                    report.replace('emulation=0', 'emulation=1', 1),
                    report.replace(volume, volume.replace('pid=21', 'pid=27')), report.replace(policy, ''),
                    report.replace(adapter, adapter.replace('pid=27', 'pid=28')),
                    report.replace('libdisplayapplet.so=1', 'libdisplayapplet.so=0'),
                    report.replace('pid=20', 'pid=21'), report.replace('sysuid pid', 'other pid')):
            with self.assertRaises(ValueError):
                ui.check_clients(bad)

    @patch.object(ui, 'SHOTS', ['settings', 'over_dcp', 'standby', 'woken'])
    def test_replay_matches_the_foreground_and_lock_at_each_readback(self):
        marker = 'UI_CHECK isolated=1\nWM observer=1 composite=0.4\n'
        front = 'FRONT duicontrolpanel.launch id=abc\n'
        start = (marker + 'X_WINDOW abc duicontrolpanel.launch/Duicontrolpanel.launch xy=0,0 wh=854x480 depth=24\n'
                 + front)
        opening = 'LOCK request=1\nX_WINDOW def sysuid/Sysuid xy=0,0 wh=854x480 depth=32\n'
        visible = 'LOCK visible=1 opens=1 closes=0\n'
        dim = 'STANDBY request=1 cause=mode\nSTANDBY visible=1\n'
        wake = 'STANDBY request=0 cause=mode\nSTANDBY visible=0\n'
        shots = [f'UI_TEST image={i} label={label} front=duicontrolpanel.launch window=abc '
                 f'lock={"def" if i else "0"} phase={2 if i else 0} hash=01234567\n'
                 for i, label in enumerate(ui.SHOTS)]
        end = 'END status=0 updates=99 touch=0 swipes=2 cancelled=1 errors=0\n'
        report = start + shots[0] + opening + visible + shots[1] + dim + shots[2] + wake + shots[3] + end
        self.assertEqual([row[0] for row in ui.replay_images(report)], ui.SHOTS)
        for invalid in (marker + report, report.removeprefix(marker), report.replace(front, '') + front,
                        report.replace('wh=854x480', 'wh=480x854'), report.replace('WM observer=1', 'COMPOSITE'),
                        report.replace(visible + shots[1], shots[1] + visible),
                        report.replace(shots[2] + wake, wake + shots[2]),
                        report.replace(shots[3], 'FRONT home id=aaa\n' + shots[3] + front),
                        report.replace('xy=0,0', 'xy=0,1'), report.replace('sysuid/Sysuid', 'other/Other'),
                        report.replace('swipes=2', 'swipes=1'), report.replace('cancelled=1', 'cancelled=0'),
                        report.replace('touch=0', 'touch=1'), report + end, report.removesuffix(end)):
            with self.subTest(report=invalid), self.assertRaises(ValueError):
                ui.replay_images(invalid)

    def test_timeout_choices_must_settle_even_when_the_title_already_matches(self):
        frame = bytearray(480*854*3)
        frame[440*1440+300] = 61
        heading = (249, 306, ui.sha(frame[249*1440:306*1440]))
        with (patch.dict(ui.BANDS, timeout=heading),
              patch.object(ui, 'TIMEOUT_DIALOG', ui.sha(frame[249*1440:622*1440]))):
            ui.check_render('timeout', frame)
            frame[440*1440+300] -= 1
            with self.assertRaisesRegex(ValueError, 'incomplete timeout dialog'):
                ui.check_render('timeout', frame)

    def test_replay_and_verifier_agree_on_every_image(self):
        import re
        folder = Path(__file__).resolve().parents[1]
        cases = re.findall(r'SNAP\(\d+, (\w+)\)', (folder/'ui_check.h').read_text())
        self.assertEqual(cases, ui.SHOTS)
        self.assertEqual(len(cases), len(set(cases)))
        self.assertLessEqual(len(cases), receiver.FRAME_COUNT_LIMIT)
        self.assertTrue(set(ui.TITLES) | set(ui.BANDS) <= set(cases))
        self.assertEqual(len(set(ui.TITLES.values())), len(ui.TITLES))
        for digest in ui.TITLES.values():
            self.assertRegex(digest, '^[a-f0-9]{64}$')
        black = bytes(480*854*3)
        for label in set(ui.TITLES) | set(ui.BANDS) | {'cancel', 'standby', 'single', 'woken', 'last_lock', 'last_home'}:
            with self.subTest(label=label), self.assertRaises(ValueError):
                ui.check_render(label, black)
        with self.assertRaisesRegex(ValueError, 'portrait size'):
            ui.check_render('home', black[:-3])

    def test_standby_clock_reports_counts_without_relaxing_either_limit(self):
        def clock(pixels):
            return b'\xff' * (3*pixels) + bytes(3*(480*854-pixels))

        with self.assertRaisesRegex(ValueError, r'clock standby .*bright=0\b'):
            ui.check_render('standby', clock(0))
        with self.assertRaisesRegex(ValueError, r'clock single .*bright=1299\b'):
            ui.check_render('single', clock(1299))
        ui.check_render('standby', clock(1300))
        limit = 480*854//20
        ui.check_render('single', clock(limit))
        with self.assertRaisesRegex(ValueError, 'clock single'):
            ui.check_render('single', clock(limit+1))

    def test_untrusted_payload_cannot_select_a_different_hardware_mode(self):
        for option in ('wifi', 'usb_network', 'scan_only', 'driver_only', 'connection_only',
                       'modem_check', 'rom_source'):
            with self.subTest(option=option), self.assertRaises(ValueError):
                hardware.pack(None, None, option == 'wifi', 120, retail=True,
                              **({} if option == 'wifi' else {option: True}))
