"""Private retail RAM transport and media dependency checks with synthetic inputs."""
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit_pr13 as audit
from image import Tree, sha
import media_pack
import pr13_layer as board
import wcn_station
from tools.host import host_work, retail_layer as layer
from core.pr13 import media_actions as media


def example(fill=b'a'):
    data = fill * layer.PAGE + layer.ZERO
    wire = zlib.compress(data[:layer.PAGE])
    return data, struct.pack('<I', len(wire)) + wire + bytes(4), hashlib.sha256(data).hexdigest()


def meta(wire):
    return dict(mode='panel', kernel_release=board.linux739.RELEASE, retail_sha256=board.PIN,
                hardware=dict(desktop=True, mcompositor=True, wifi=False),
                pr13_layer=dict(retail_sha256=board.PIN, bytes=len(wire),
                                sha256=hashlib.sha256(wire).hexdigest(), plan_sha256='a'*64,
                                raw_bytes=layer.SIZE, page_bytes=layer.PAGE, nonempty_page_bytes=layer.PAGE))


class Pages(unittest.TestCase):
    def test_trim_tools_outside_user_path(self):
        with patch.dict(os.environ, HARMATTAN_E2FSPROGS='', HARMATTAN_DEBUGFS='/custom/debugfs'), \
                patch.object(layer.shutil, 'which', return_value=None) as which, \
                patch.object(Path, 'is_file', lambda p: p.parent == Path('/usr/sbin')), \
                patch.object(os, 'access', return_value=True) as executable:
            self.assertEqual(layer.find_e2fsprogs_tool('debugfs'), '/custom/debugfs')
            for name in ('e2fsck', 'resize2fs', 'e2image', 'dumpe2fs'):
                self.assertEqual(layer.find_e2fsprogs_tool(name), '/usr/sbin/'+name)
            executable.return_value = False
            with self.assertRaisesRegex(ValueError, 'missing e2fsprogs'):
                layer.find_e2fsprogs_tool('e2image')
            which.return_value = '/local/e2image'
            self.assertEqual(layer.find_e2fsprogs_tool('e2image'), '/local/e2image')
            os.environ['HARMATTAN_E2FSPROGS'] = '/missing'
            with self.assertRaisesRegex(ValueError, '/missing/e2image'):
                layer.find_e2fsprogs_tool('e2image')

    def test_loader(self):
        import toolchain
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder)/'restore'
            subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test',
                            Path(board.__file__).parent/'retail_layer/lib.rs', '-o', binary], check=True)
            subprocess.run([binary], check=True, capture_output=True)

    def test_original_round_trip(self):
        raw, _, digest = example()
        with tempfile.TemporaryDirectory() as tmp:
            original, packed = Path(tmp)/'input', Path(tmp)/'out'
            original.write_bytes(raw)
            with self.assertRaises(ValueError):
                layer.pack(original, packed, "0"*64, size=len(raw))
            self.assertFalse(packed.exists())
            layer.pack(original, packed, digest, size=len(raw))
            with packed.open('rb') as stream:
                plan, desc = layer.inspect(stream, digest, size=len(raw))
            self.assertEqual(len(plan), 2*layer.RECORD.size)
            self.assertEqual(desc['nonempty_page_bytes'], layer.PAGE)
            self.assertEqual(layer.RECORD.unpack_from(plan, layer.RECORD.size)[0], 0)
            self.assertEqual(desc['sha256'], hashlib.sha256(packed.read_bytes()).hexdigest())
            with self.assertRaises(FileExistsError):
                layer.pack(original, packed, digest, size=len(raw))

    def test_legacy_layer_verification_opens_the_path_once(self):
        raw, _, digest = example()
        with host_work.session() as tmp, patch.object(board, 'PIN', digest), \
                patch.multiple(layer, SIZE=len(raw), MAX_PAGES=2), \
                patch.object(board.host_resources, 'reserve_space') as reserve:
            original = tmp/'original.ext4'
            original.write_bytes(raw)
            source = tmp/'original.z'
            report = board.pack_layer(original, source, full=True)
            reserve.assert_called_once_with(source, board.SPACE_GIB, retained=board.SPACE_GIB)
            companion = board._layer_meta_path(source)
            self.assertFalse(companion.exists())
            for name in ('legacy', 'with_descriptor'):
                build = tmp/name
                build.mkdir()
                tree = Tree()
                tree.file('bin/load-pack', b'/etc/pr13.pages')
                value = meta(source.read_bytes())
                value['pr13_layer'] = board.stage(source, build, tree)
                self.assertNotIn('page_count', value['pr13_layer'])
                self.assertNotIn('trimmed_sha256', value['pr13_layer'])
                board.verify(build, tree, value)
                companion.write_text(json.dumps(report))
            value['pr13_layer']['excluded_games'] = sorted(board.GAME_DIRS)
            with self.assertRaises(ValueError):
                board.check_mode(value)

    def test_trimmed_identity_is_independent_of_the_descriptor_and_manifest(self):
        raw, wire, digest = example()
        expected = dict(trimmed_sha256=digest, raw_bytes=len(raw), excluded_files=3, excluded_bytes=27)
        with host_work.session() as tmp, patch.object(board, 'TRIMMED', expected):
            source = tmp/'trimmed.z'
            source.write_bytes(wire)
            companion = board._layer_meta_path(source)
            build = tmp/'build'
            build.mkdir()
            tree = Tree()
            tree.file('bin/load-pack', b'/etc/pr13.pages')
            plan, info = layer.inspect(io.BytesIO(wire), board.PIN, size=len(raw), expected_raw_sha256=digest)
            info.update(expected, excluded_games=sorted(board.GAME_DIRS))
            for bad in ([], {}, info | dict(retail_sha256='a'*64), info | dict(raw_bytes=layer.PAGE),
                        info | dict(page_count=1), info | dict(excluded_games=['opt/other']),
                        info | dict(excluded_bytes=0), info | dict(excluded_files=False),
                        info | dict(sha256='b'*64), info | dict(plan_sha256='c'*64),
                        info | dict(trimmed_sha256='d'*64)):
                companion.write_text(json.dumps(bad))
                with self.subTest(descriptor=bad), self.assertRaises(ValueError):
                    board.stage(source, build, tree)
                self.assertEqual(list(build.iterdir()), [])
            companion.write_text(json.dumps(info))
            value = meta(wire)
            value['pr13_layer'] = board.stage(source, build, tree)
            self.assertEqual(value['pr13_layer'], info)
            self.assertEqual(tree.resolve(board.PLAN), plan)
            companion.unlink()
            board.verify(build, tree, value)
            # Change all the untrusted inputs together, including the page table.
            altered = b'b'*layer.PAGE
            page = zlib.compress(altered)
            other = layer.LENGTH.pack(len(page)) + page + layer.LENGTH.pack(0)
            new_plan, forged = layer.inspect(io.BytesIO(other), board.PIN, size=len(raw),
                                             expected_raw_sha256=sha(altered+layer.ZERO))
            forged.update(excluded_games=sorted(board.GAME_DIRS), excluded_files=3, excluded_bytes=27)
            companion.write_text(json.dumps(forged))
            source.write_bytes(other)
            (build/board.NAME).write_bytes(other)
            new_tree = Tree()
            new_tree.file('bin/load-pack', b'/etc/pr13.pages')
            new_tree.file(board.PLAN, new_plan, 0o400)
            with self.assertRaises(ValueError):
                board.verify(build, new_tree, value | dict(pr13_layer=forged))
            with self.assertRaises(ValueError):
                board.verify(build, new_tree, value)
            failed = tmp/'failed'
            failed.mkdir()
            with self.assertRaises(ValueError):
                board.stage(source, failed, Tree())
            self.assertEqual(list(failed.iterdir()), [])

    def test_legacy_trim_is_for_existing_images_only(self):
        def fixture(fill, excluded):
            raw, wire, digest = example(fill)
            lock = dict(trimmed_sha256=digest, raw_bytes=len(raw), excluded_files=excluded, excluded_bytes=27)
            plan, info = layer.inspect(io.BytesIO(wire), board.PIN, size=len(raw), expected_raw_sha256=digest)
            info.update(lock, excluded_games=sorted(board.GAME_DIRS))
            tree = Tree()
            tree.file('bin/load-pack', b'/etc/pr13.pages')
            tree.file(board.PLAN, plan, 0o400)
            return lock, wire, info, tree

        current, wire, info, tree = fixture(b'a', 3)
        legacy, old_wire, old_info, old_tree = fixture(b'b', 4)
        with host_work.session() as tmp, patch.multiple(board, TRIMMED=current, LEGACY_TRIMMED=legacy):
            source = tmp/board.NAME
            target = tmp/'new'
            target.mkdir()
            for data, manifest, archive, other in ((wire, info, tree, legacy),
                                                   (old_wire, old_info, old_tree, current)):
                source.write_bytes(data)
                value = meta(data) | dict(pr13_layer=manifest)
                self.assertIs(board.check_mode(value), manifest)
                board.verify(tmp, archive, value)
                with self.assertRaises(ValueError):
                    mixed = manifest | dict(excluded_files=other['excluded_files'])
                    board.check_mode(value | dict(pr13_layer=mixed))
                # The other complete identity still cannot authenticate this transport and page table.
                with self.assertRaisesRegex(ValueError, 'wrong retail layer identity'):
                    board.verify(tmp, archive, value | dict(pr13_layer=manifest | other))
            source.write_bytes(old_wire)
            for descriptor, reason in ((old_info, 'trim identity'), (info, 'wrong retail layer identity')):
                board._layer_meta_path(source).write_text(json.dumps(descriptor))
                with self.assertRaisesRegex(ValueError, reason):
                    board.stage(source, target, Tree())
            with patch.object(board.host_resources, 'reserve_space'), \
                    patch.object(layer, 'pack_trimmed', return_value=old_info), \
                    self.assertRaisesRegex(ValueError, 'trim identity'):
                board.pack_layer(source, target/board.NAME, full=False)
            self.assertEqual(list(target.iterdir()), [])

    def test_untrusted_length_data_and_extra_stream(self):
        raw, wire, digest = example()
        bomb = zlib.compress(b'b'*(layer.PAGE+1))
        small = zlib.compress(b'bad')
        for data in [wire[:-1], wire+b'x', wire[:3], bytes(8), b'\xff'*4, wire[:10]+b'a'+wire[11:],
                     *(struct.pack('<I', len(p))+p+bytes(4) for p in (bomb, small, small+small))]:
            with self.assertRaises(ValueError):
                layer.inspect(io.BytesIO(data), digest, size=len(raw))

    def test_one_paired_request_and_fresh_descriptor(self):
        payload = b'retail'
        with tempfile.TemporaryFile() as stream, tempfile.TemporaryFile() as target:
            stream.write(payload)
            stream.flush()
            sender = board.Sender(stream, meta(payload))
            self.assertFalse(sender.pending(b'\nPR13 request=1\n'))
            marker = b'\nPACK ready\nPR13 request=1\n'
            for bad in (b'', marker*2, marker+b'PACK result=0\n', marker+b'Early return: power key\n'):
                self.assertFalse(sender.pending(bad))
            self.assertTrue(sender.pending(marker))
            sender.write(target.fileno())
            self.assertFalse(sender.pending(marker))
            self.assertEqual(os.pread(target.fileno(), len(payload), 0), payload)
            with self.assertRaises(ValueError):
                board.Sender(stream, meta(b'change'))

    def test_layer_excludes_radio_disk_and_other_probes(self):
        for key in ('rom', 'wcn739', 'camera', 'storage_survey', 'usb_network', 'wifi'):
            value = meta(b'x')
            value['hardware'][key] = True
            with self.assertRaises(ValueError):
                board.check_mode(value)
        for extra in [dict(mode='standalone'), dict(probe='video'), dict(companion=True), dict(mode='ui-check')]:
            with self.assertRaises(ValueError):
                board.check_mode(meta(b'x') | extra)

    def test_image_profile_pins_the_layer_separately(self):
        import paired_boot
        ab = {'current-slot': 'b'}
        for slot in ('a', 'b'):
            ab['slot-unbootable:'+slot] = 'no'
            ab['slot-successful:'+slot] = 'yes'
            ab['slot-retry-count:'+slot] = '0'
        profile = dict(model='oneplus,fajita', serial_sha256='1'*64, image_sha256='2'*64, ab=ab)
        with self.assertRaisesRegex(ValueError, 'unpaired PR1.3 layer'):
            paired_boot.check_target(profile, meta(b'x'), panel=True)
        profile['pr13_sha256'] = '4'*64
        with self.assertRaisesRegex(ValueError, 'wrong paired PR1.3 layer'):
            paired_boot.check_target(profile, meta(b'x'), panel=True)
        with self.assertRaisesRegex(ValueError, 'unpaired PR1.3 layer'):
            paired_boot.check_target(profile, {}, panel=True)

    def test_media_requires_all_mounts_and_a_dedicated_replay(self):
        value = meta(b'x') | dict(probe='media', mode='ui-check')
        layer = value['pr13_layer']
        layer['media'] = list(media.mounts(True))
        self.assertIs(board.check_mode(value), layer)
        for paths in [layer['media'][::-1], list(media.mounts(False)), layer['media']+['usr/bin/other']]:
            with self.assertRaises(ValueError):
                board.check_mode(value | {'pr13_layer': layer | {'media': paths}})
        with self.assertRaises(ValueError):
            board.check_mode(value | {'probe': 'video'})
        with self.assertRaises(ValueError):
            board.check_mode(value | dict(pr13_media=True))

    def test_direct_media_never_accepts_a_layer_transfer(self):
        packed = dict(probe='media', pr13_media=True)
        self.assertIsNone(board.receipt('PACK ready\n', packed))
        for line in ('mounted=11', 'request=1', 'loader_kib=400000'):
            with self.assertRaises(ValueError):
                board.receipt('PR13 '+line+'\n', packed)
        with self.assertRaises(ValueError):
            board.receipt('', dict(probe='media'))

    def test_receipt_requires_success_in_order(self):
        value = meta(b'x')
        text = ('\nPACK ready\nPR13 request=1\nPACK result=0\nPR13 loader_kib=400000\n'
                'PR13 ext4=ro pages=1024 wire=1 allocated=4096 ms=16560 first_us=23\nMODE desktop=ready\n')
        self.assertEqual(board.receipt(text, value), 16560)
        for old, new in [('wire=1', 'wire=2'), ('ro', 'rw'), ('16560', '130000'), ('1024', '1023'),
                         ('request=1', 'failure=1'), ('request=1', 'request=1\nPR13 request=1')]:
            with self.assertRaises(ValueError):
                board.receipt(text.replace(old, new), value)
        value['pr13_layer']['media'] = list(media.mounts(False))
        self.assertEqual(board.receipt(text.replace('MODE desktop', 'PR13 mounted=10\nMODE desktop'), value), 16560)
        for bad in [text, text.replace('MODE desktop', 'PR13 mounted=9\nMODE desktop'),
                    text+'PR13 mounted=10\n']:
            with self.assertRaises(ValueError):
                board.receipt(bad, value)
        with self.assertRaisesRegex(ValueError, '^duplicate PR1.3 receipt marker PR13 mounted=$'):
            board.receipt(text.replace('MODE desktop', 'PR13 mounted=10\n'*2+'MODE desktop'), value)
        with self.assertRaisesRegex(ValueError, '^out-of-order PR1.3 receipt marker MODE desktop=ready$'):
            board.receipt(text+'PR13 mounted=10\n', value)


class Dispatch(unittest.TestCase):
    def test_same_window_on_both_media_actions(self):
        text = ('UI_TEST image=4 label=photo front=gallery window=a3 lock=0\nWM leave=gallery id=a3 mapped=1\n'
                'UI_TEST image=6 label=next_photo front=gallery window=a3 lock=0\nWM leave=gallery id=a3 mapped=1\n')
        events = [dict(kind='step', action=11), dict(kind='front', role=8, window=0xa3),
                  dict(kind='map', window=0xa3), dict(kind='step', action=0, window=0xa3),
                  dict(kind='front', role=1, window=0x91), dict(kind='step', action=11),
                  dict(kind='front', role=8, window=0xa3), dict(kind='step', action=0, window=0xa3),
                  *[dict(kind='step', action=11) for _ in range(3)]]
        events = [e | dict(seq=i, us=100*i) for i, e in enumerate(events)]
        self.assertEqual(board.gallery_windows(text, events), [100, 100])
        for index, change in ((2, dict(kind='unmap')), (4, dict(kind='destroy', window=0xa3)),
                              (6, dict(window=1)), (6, dict(role=1)), (7, dict(action=7)), (7, dict(window=1))):
            with self.assertRaises(ValueError):
                board.gallery_windows(text, events[:index]+[events[index] | change]+events[index+1:])
        with self.assertRaises(ValueError):
            board.gallery_windows(text.replace('window=a3', 'window=a4', 1), events)

    def test_gallery_dispatch_and_ownership_history(self):
        text = ('LAUNCHER pid=12 ready=1\nGALLERY reap=15 peer=12 code=143 ms=15\n'
                'MEDIA action=0\nGALLERY watch=50 ms=40\n[OK] Media default rc=0\n'
                'GALLERY trigger=0 ms=50\n[OK] Media open rc=0\n'
                'BOOST invoker=51 pid=21\nBOOST app=7 pid=21\nGALLERY invoke=21 peer=51 code=1 ms=65\n'
                'GALLERY name=21 peer=2 code=1 ms=80\nGALLERY name=21 peer=1 code=1 ms=110\n'
                'WM media=photo pid=21\nMEDIA action=1\nGALLERY trigger=1 ms=900\n'
                'OWNER Gallery pid=21 uid=1000 gid=1000\nEXIT GalleryWatch=0\nGALLERY done=1 ms=950\n'
                'WM media=next_photo pid=21\nMEDIA action=2\n')
        self.assertEqual(board.gallery_dispatch(text, traced=True),
                         dict(invoker_ms=15, application_ms=30, interface_ms=60))
        for before, after in [('watch=50', 'watch=0'), ('EXIT GalleryWatch=0', 'EXIT GalleryWatch=3'),
                              ('trigger=1', 'trigger=0'), ('peer=51', 'peer=52'), ('ms=65', 'ms=49'),
                              ('code=1 ms=65', 'code=2 ms=65'), ('reap=15', 'reap=21'), ('peer=12', 'peer=2'),
                              ('name=21', 'name=22'), ('peer=2 code=1', 'peer=1 code=1'),
                              ('peer=1 code=1', 'peer=1 code=3'), ('ms=110', 'ms=940'),
                              ('done=1', 'done=0'), ('app=7', 'app=8'), ('Gallery pid=21', 'Gallery pid=22')]:
            self.assertIn(before, text)
            with self.subTest(before=before), self.assertRaises(ValueError):
                board.gallery_dispatch(text.replace(before, after, 1), traced=True)
        prefix = 'BOOST invoker=48 pid=20\nBOOST app=7 pid=20\n'
        legacy = 'BOOST invoker=51 pid=21\nBOOST app=7 pid=21\nOWNER Gallery pid=21 uid=1000 gid=1000\n'
        board.gallery_dispatch(legacy, traced=False)
        with self.assertRaisesRegex(ValueError, 'first exit unobserved'):
            board.gallery_dispatch(prefix+legacy, traced=False)
        death = 'GALLERY invoke=20 peer=48 code=1 ms=52\nGALLERY reap=20 peer=12 code=73 ms=57\n'
        with self.assertRaisesRegex(ValueError, 'first exit .-11'):
            fatal = death.replace('reap=', 'signal=').replace('code=73', 'code=11')
            board.gallery_dispatch(text.replace('BOOST invoker=51', prefix+fatal+'BOOST invoker=51'), traced=True)
        with self.assertRaisesRegex(ValueError, 'first exit .*73'):
            board.gallery_dispatch(text.replace('BOOST invoker=51', prefix+death+'BOOST invoker=51'), traced=True)

    def test_dispatch_proof(self):
        text = ''.join(f'OWNER {role} pid={pid} uid=1000 gid=1000\n' for role, pid in
                       [('Gallery', 21), ('Music', 22), ('MediaPlayer', 23), ('Parser', 23)])
        for i, (handler, frames, tracks) in enumerate([
            ('galleryserviceaction', ['photo'], []), ('galleryserviceaction', ['next_photo'], []),
            ('musicsuiteinterface', ['audio'], [1]),
            ('musicsuiteplaylistinterface', ['list_first', 'list_second'], [3, 4]),
            ('musicsuiteinterface', ['audio_again'], [1])
        ]):
            pid = 21 if i < 2 else 22
            text += (f'MEDIA action={i}\n[OK] Media default rc=0\n{handler}\n\n'
                     f'[OK] Media open rc=0\n\n[OK] Media owner rc=0\n{pid}\n\n')
            if i == 3:
                text += ('[OK] Media files rc=0\nResults:\n'
                         '  file:///home/user/MyDocs/Music/tone3.mp3, audio/mpeg\n'
                         '  file:///home/user/MyDocs/Music/MediaTest.m3u, audio/x-mpegurl\n'
                         '  file:///home/user/MyDocs/Music/tone4.mp3, audio/mpeg\n\n')
            for j, label in enumerate(frames):
                if tracks:
                    text += f'MEDIA track={tracks[j]} renderer=23\n'
                text += f'WM media={label} pid={pid}\n'
        self.assertEqual(board.check_actions(text)['calls'], 5)
        for before, after in [('pid=21', 'pid=23'), ('photo pid=21', 'photo pid=22'),
                              ('playlistinterface', 'interface'), ('track=4', 'track=3'),
                              ('audio/x-mpegurl', 'text/plain'),
                              ('Media open rc=0', 'Media open rc=1'), ('renderer=23', 'renderer=22'),
                              ('owner rc=0\n22', 'owner rc=0\n21'), ('action=4', 'action=3')]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                board.check_actions(text.replace(before, after, 1))
        with self.assertRaises(ValueError):
            board.check_actions(text+'MEDIA playlist=empty\n')


class Projection(unittest.TestCase):
    def setUp(self):
        self.retail = dict.fromkeys(media.mounts(True), audit.File(0o100644))
        self.facts = {'layer': {'media': list(media.mounts(True))}}
        self.text, self.data, self.files = {}, {}, {}
        self.image = (self.files, {}, self.data, self.facts)
        self.retail[media.ALIAS] = audit.File(0o120777, link='../file/magic.mgc')
        defaults = []
        for entry, (service, method, count) in media.ACTIONS.items():
            self.text[media.APPS+entry] = (f'X-Maemo-Service={service}\nX-Maemo-Method={method}\n'
                                           'NotShowIn=X-MeeGo;\n')
            defaults.extend(f'{entry}/{i}={entry}\n' for i in range(count))
        defaults.extend(f'extra/{i}=other{i//2}.desktop\n' for i in range(12))
        for i in range(6):
            self.text[media.APPS+f'other{i}.desktop'] = 'Other=true'
        self.data[media.DEFAULTS] = ''.join(defaults)
        self.data[media.CACHE] = 'unchanged'
        policy = ''
        for service, (program, activation) in media.SERVICES.items():
            policy += f'<allow own="{service}"/>'
            self.files['usr/bin/'+program] = audit.File(0o100755)
            self.data[media.BUS+activation] = f'Name={service}\nExec=/usr/bin/invoker /usr/bin/{program}'
            interface = next(method.rpartition('.')[0] for name, method, _ in media.ACTIONS.values()
                             if name == service)
            self.text[media.PLUGINS+service+'.xml'] = (
                f'<xml><name>{service}</name><filepath>/{media.PLUGINS}lib{service}.so</filepath>'
                f'<interface><name>{interface}</name></interface></xml>')
        self.text.update(self.data)
        self.data['etc/dbus-1/session.conf'] = '<busconfig>'+policy+'</busconfig>'
        for name in (*self.data, 'usr/bin/invoker', 'usr/bin/mservicemapper',
                     media.BUS+'com.nokia.mservicefw.service', 'usr/share/mime/mime.cache'):
            self.files[name] = audit.File(0o100644)

    def project(self, needed=None):
        audit.project_layer(self.retail, self.text, needed or {}, self.image)

    def pack(self, probe=False):
        tree, sources = Tree(), {}

        def include(path, *, executable):
            name = path[1:]
            tree.file(name, name.encode(), 0o755 if executable else 0o644)
            sources[name] = dict(source=path, sha256=sha(name.encode()))

        retail = SimpleNamespace(index=self.files, include=include,
                                 read=lambda cmd: self.text[cmd.removeprefix('cat /')],
                                 resolve=lambda path: ('/'+media.MAGIC if path == '/'+media.ALIAS else path,))
        media_pack.select(retail, tree, probe=probe)
        rows = ''.join(name+' '+sha(name.encode())+'\n' for name in media.mounts(False))
        self.enterContext(patch.multiple(media, FILES_SHA256=sha(rows.encode()), TOOL_SHA256=sha(media.TOOL.encode())))
        meta = dict(pr13_media=True, sources=sources)
        if probe:
            meta['probe'] = 'media'
        return tree, meta

    def test_packed_files_match_the_layer_and_keep_the_replay_command_separate(self):
        for probe in (False, True):
            tree, value = self.pack(probe)
            self.assertEqual(set(value['sources']), set(media.mounts(probe)))
            self.assertEqual(tree.rows[media.ALIAS].data, b'../file/magic.mgc')
            self.assertEqual(tree.resolve(media.ALIAS), tree.resolve(media.MAGIC))
            media_pack.verify(tree, value)
            for path in (*media.mounts(probe), media.ALIAS):
                with self.subTest(path=path):
                    old = tree.rows.pop(path)
                    with self.assertRaises(ValueError):
                        media_pack.verify(tree, value)
                    tree.rows[path] = old
            with self.assertRaises(ValueError):
                media_pack.verify(tree, value | dict(probe=None if probe else 'media'))

    def test_packed_media_cannot_be_hidden_by_dropping_the_marker(self):
        tree, value = self.pack()
        media_pack.verify(Tree(), {})
        media_pack.verify(Tree(), dict(pr13_layer={}, probe='media'))
        with self.assertRaises(ValueError):
            media_pack.verify(tree, {})
        with self.assertRaises(ValueError):
            media_pack.verify(tree, value | dict(pr13_layer={}))
        with self.assertRaises(ValueError):
            media_pack.verify(tree, value | dict(pr13_media=1))

    def test_local_action_replay_shares_the_original_command(self):
        tree, value = self.pack(True)
        value.update(probe='local_actions', pr13_local_actions=True)
        media_pack.verify(tree, value)
        self.assertNotIn('etc/MediaTest.m3u', tree.rows)
        with self.assertRaises(ValueError):
            media_pack.verify(tree, value | dict(probe=None))
        del tree.rows[media.TOOL]
        with self.assertRaises(ValueError):
            media_pack.verify(tree, value)

    def test_packed_database_requires_original_file_and_relative_link(self):
        tree, value = self.pack()
        link = tree.rows.pop(media.ALIAS)
        tree.link(media.ALIAS, '/'+media.MAGIC)
        with self.assertRaisesRegex(ValueError, 'lookup path'):
            media_pack.verify(tree, value)
        tree.rows[media.ALIAS] = link
        del tree.rows[media.MAGIC]
        tree.file(media.MAGIC, b'other')
        value['sources'][media.MAGIC]['sha256'] = sha(b'other')
        with self.assertRaisesRegex(ValueError, 'changed PR1.3 media'):
            media_pack.verify(tree, value)

    def test_packed_media_rejects_existing_destinations_and_missing_activation(self):
        self.files[media.ALIAS] = audit.File(0o100644)
        with self.assertRaisesRegex(ValueError, 'duplicate media input'):
            self.pack()
        del self.files[media.ALIAS]
        del self.files[media.BUS+media.SERVICES[media.MUSIC][1]]
        with self.assertRaisesRegex(ValueError, 'activation'):
            self.pack()

    def test_media_handlers_must_stay_hidden(self):
        path = media.APPS+'galleryserviceaction.desktop'
        self.text[path] = self.text[path].replace('NotShowIn=X-MeeGo;\n', '')
        with self.assertRaisesRegex(ValueError, 'unreviewed retail media entry'):
            self.pack()

    def test_complete_and_unchanged(self):
        self.project()
        self.assertEqual(self.facts['media_projection'], dict(before=(9, 60), after=(6, 12), mounts=11))
        self.assertEqual(self.image[1], {name: name for name in media.mounts(True)})
        self.assertNotIn('usr/bin/lca-tool', media.mounts(False))

    def test_unrelated_restored_handlers_are_independent(self):
        self.files[media.APPS+'other0.desktop'] = audit.File(0o100644)
        self.project()
        self.assertEqual(self.facts['media_projection'], dict(before=(8, 58), after=(5, 10), mounts=11))

    def test_equal_totals_cannot_mask_a_changed_mapping(self):
        a, b = tuple(media.ACTIONS)[:2]
        self.data[media.DEFAULTS] = self.data[media.DEFAULTS].replace(
            '='+a+'\n', '=temp\n', 1).replace('='+b+'\n', '='+a+'\n', 1).replace('=temp\n', '='+b+'\n', 1)
        with self.assertRaisesRegex(ValueError, 'changed association table'):
            self.project()

    def test_unreviewed_indirect_resolution(self):
        self.files[media.APPS+'other0.desktop'] = audit.File(0o120777, link=next(iter(media.ACTIONS)))
        with self.assertRaisesRegex(ValueError, 'unexpected default association'):
            self.project()

    def test_missing_handler(self):
        del self.retail[media.APPS+'musicsuiteinterface.desktop']
        with self.assertRaisesRegex(ValueError, 'missing or masked'):
            self.project()

    def test_missing_plugin(self):
        del self.retail[media.PLUGINS+'lib'+media.MUSIC+'.so']
        with self.assertRaisesRegex(ValueError, 'missing or masked'):
            self.project()

    def test_missing_ownership(self):
        self.data['etc/dbus-1/session.conf'] = '<busconfig/>'
        with self.assertRaisesRegex(ValueError, 'ownership'):
            self.project()

    def test_wrong_interface(self):
        self.text[media.PLUGINS+media.GALLERY+'.xml'] = '<xml/>'
        with self.assertRaisesRegex(ValueError, 'provider'):
            self.project()

    def test_missing_trigger(self):
        self.text[media.DEFAULTS] = self.text[media.DEFAULTS].split('\n', 1)[1]
        with self.assertRaisesRegex(ValueError, 'unreviewed'):
            self.project()

    def test_missing_consumer(self):
        del self.files['usr/bin/music-suite']
        with self.assertRaisesRegex(ValueError, 'activation'):
            self.project()

    def test_remove_runtime_database(self):
        del self.retail[media.ALIAS]
        with self.assertRaisesRegex(ValueError, 'libmagic'):
            self.project()

    def test_remove_library(self):
        with self.assertRaisesRegex(ValueError, 'missing media library'):
            self.project({media.EXTRACTOR: ['needed.so']})

    def test_changed_table(self):
        self.data[media.CACHE] = 'updated'
        with self.assertRaisesRegex(ValueError, 'association table'):
            self.project()


class Overlay(unittest.TestCase):
    def mce_fixture(self):
        keys = (b'Master', b'Cellular', b'WLAN', b'Bluetooth', b'NFC', b'FMTX')
        raw = b''.join(key+b'RadioState=true\n' for key in keys)
        self.enterContext(patch.dict(wcn_station.PINS, {wcn_station.RADIOS: ('/fixture', sha(raw))}))
        expected = b'MasterRadioState=true\n'+b''.join(key+b'RadioState=false\n' for key in keys[1:])
        return raw, expected

    def test_resident_masks_only_the_early_call_history_activation(self):
        from core.pr13 import exclusions
        early = 'usr/share/dbus-1/services/Com.Nokia.Telephony.CallUi.service'
        ram = set(exclusions.whiteout_paths())
        resident = set(exclusions.whiteout_paths(resident=True))
        legacy = set(exclusions.whiteout_paths(resident=True, legacy_resident=True))
        self.assertNotIn(early, ram)
        self.assertEqual(resident, ram)
        self.assertEqual(legacy, ram | {early})
        self.assertEqual(board.mask_counts(resident=True)['whiteouts'], len(ram))
        self.assertEqual(board.mask_counts(resident=True, legacy_resident=True)['whiteouts'], len(legacy))
        self.assertEqual(exclusions.summary(resident=True)['whiteouts'], len(ram))
        self.assertEqual(exclusions.summary(resident=True, legacy_resident=True)['whiteouts'], len(legacy))
        self.assertNotIn(early.encode(), board._whiteouts(resident=True).splitlines())
        self.assertIn(early.encode(), board._whiteouts(resident=True, legacy_resident=True).splitlines())
        self.assertRaises(ValueError, exclusions.whiteout_paths, ram, resident=True, legacy_resident=True)
        self.assertRaises(ValueError, exclusions.whiteout_paths, legacy_resident=True)

    def test_mce_uses_identical_offline_defaults_and_has_no_initial_state(self):
        raw, expected = self.mce_fixture()
        config = wcn_station.RADIOS
        entries = {'/'+config: (1, 0o100644, len(raw)), '/var/lib/mce': (2, 0o40755, 0)}
        contents = {}
        retail = SimpleNamespace(lookup=entries.get, read=lambda _: raw.decode(), listing=lambda _: contents)
        self.assertEqual(board._offline_mce(retail), {config: expected})
        for path in entries:
            with self.subTest(path=path), patch.dict(entries, {path: (1, 0o120777, 4)}), self.assertRaises(ValueError):
                board._offline_mce(retail)
        with patch.dict(contents, {'other': (3, 0o100600, 0)}), self.assertRaises(ValueError):
            board._offline_mce(retail)
        retail.read = lambda _: raw.decode()+'\n'
        with self.assertRaisesRegex(ValueError, 'MCE defaults'):
            board._offline_mce(retail)
        t = Tree()
        t.file(wcn_station.ORIGINAL, raw)
        prefixes = ('', board.BOARD_DIR+'/')
        for prefix in prefixes:
            t.file(prefix+config, expected)
        board._check_offline_mce(t)
        for prefix in prefixes:
            with self.subTest(prefix=prefix), patch.dict(t.rows), self.assertRaisesRegex(ValueError, 'MCE defaults'):
                del t.rows[prefix+config]
                t.file(prefix+config, raw)
                board._check_offline_mce(t)
            for state in ('online', 'offline'):
                with patch.dict(t.rows), self.assertRaisesRegex(ValueError, 'preloaded MCE state'):
                    t.file(prefix+'var/lib/mce/radio_states.'+state, b'1')
                    board._check_offline_mce(t)

    def test_resident_uses_locked_mce_ini_from_lower_only(self):
        raw = (b'MasterRadioState=true\nCellularRadioState=true\nWLANRadioState=true\n'
               b'BluetoothRadioState=false\nNFCRadioState=false\nFMTXRadioState=false\n')
        config = wcn_station.RADIOS
        entries = {'/'+config: (1, 0o100644, len(raw)), '/var/lib/mce': (2, 0o40755, 0)}
        retail = SimpleNamespace(lookup=entries.get, read=lambda _: raw.decode(), listing=lambda _: {})
        with patch.dict(wcn_station.PINS, {config: ('/fixture', sha(raw))}):
            self.assertEqual(board._offline_mce(retail, factory=True), {})
            retail.read = lambda _: raw.decode().replace('CellularRadioState=true', 'CellularRadioState=false')
            self.assertRaises(ValueError, board._offline_mce, retail, factory=True)
        board._check_offline_mce(Tree(), compact=True, factory=True)
        for prefix in ('', board.BOARD_DIR+'/'):
            for name in (config, wcn_station.ORIGINAL, 'var/lib/mce/radio_states.online',
                         'var/lib/mce/radio_states.offline'):
                tree = Tree()
                tree.file(prefix+name, raw)
                self.assertRaises(ValueError, board._check_offline_mce, tree, compact=True, factory=True)

    def test_only_locked_offline_gprs_defaults_can_change(self):
        with self.assertRaisesRegex(ValueError, 'offline RAM'):
            board.stage_overlay(None, None, Tree(), None, overlay_module=None, offline=False)
        path = '/etc/default/csd-gprs'
        original = b'# ENABLE=1\nENABLE=1\n#ARGS=""\n'
        entries = {path: (1, 0o100644, len(original))}
        retail = SimpleNamespace(lookup=entries.get, read=lambda _: original.decode())
        with self.assertRaisesRegex(ValueError, 'changed retail CSD switch'):
            board._csd_switch(retail, board.CSD_GPRS)
        with patch.object(board, 'CSD_GPRS_SHA256', sha(original)):
            self.assertEqual(board._csd_switch(retail, board.CSD_GPRS), b'# ENABLE=1\nENABLE=0\n#ARGS=""\n')
            for key in (path, '/usr/lib/csd/variant-settings/csd-gprs'):
                with self.subTest(key=key), patch.dict(entries, {key: (2, 0o120777, 4)}), self.assertRaises(ValueError):
                    board._csd_switch(retail, board.CSD_GPRS)
            with patch.dict(board.exclusions.SCRIPT_ADAPTATIONS, clear=True), self.assertRaises(ValueError):
                board._csd_switch(retail, board.CSD_GPRS)
        duplicate = original+b'ENABLE=1\n'
        retail.read = lambda _: duplicate.decode()
        with patch.object(board, 'CSD_GPRS_SHA256', sha(duplicate)), self.assertRaises(ValueError):
            board._csd_switch(retail, board.CSD_GPRS)

    def test_daily_csd_switches_use_only_the_declared_last_assignment(self):
        call, sms = 'usr/lib/csd/variant-settings/csd-call', 'etc/default/csd-sms'
        self.assertEqual(set(board.DAILY_CSD), {call, sms})
        raw = b'# fixture\nENABLE=1\nARGS="keep"\n'
        paths = {'/'+path: (1, 0o100644, len(raw)) for path in (call, sms, 'etc/default/csd-call')}
        retail = SimpleNamespace(lookup=paths.get, read=lambda _: raw.decode())
        with patch.dict(board.DAILY_CSD, {k: sha(raw) for k in (call, sms)}):
            for path in (call, sms):
                self.assertEqual(board._csd_switch(retail, path), raw.replace(b'ENABLE=1', b'ENABLE=0'))
                with patch.dict(board.exclusions.DAILY_ADAPTATIONS, clear=True), self.assertRaises(ValueError):
                    board._csd_switch(retail, path)
            with patch.dict(paths, {'/usr/lib/csd/variant-settings/csd-sms': (1, 0o100644, len(raw))}):
                self.assertRaises(ValueError, board._csd_switch, retail, sms)
            self.assertRaises(ValueError, board._csd_switch, retail, 'etc/default/csd-call')

    def test_touchsense_requires_the_existing_retail_link_and_parameter(self):
        import feedback
        link = '/'+feedback.PARAM
        target = feedback.PINS[feedback.LINKS[feedback.PARAM]]
        path, size = target['source'], target['size']
        entries = {link: (1, 0o120777, len(Path(path).name)), path: (2, 0o100644, size)}
        retail = SimpleNamespace(fs=Path('fixture'), lookup=entries.get, resolve=lambda _: (path, 2, size))
        with patch('core.pr13.retail.read_originals', return_value=[target['sha256']]) as originals:
            board._touchsense_input(retail)
            originals.assert_called_once_with(retail.fs, [(2, size)], hashes=True)
            for item, bad in ((link, None), (link, entries[path]), (path, entries[link]), (path, None)):
                with self.subTest(item=item, bad=bad), patch.dict(entries, {item: bad}), self.assertRaises(ValueError):
                    board._touchsense_input(retail)
            with patch.object(retail, 'resolve', return_value=(path, 3, size)), self.assertRaises(ValueError):
                board._touchsense_input(retail)
            originals.return_value = ['0'*64]
            with self.assertRaisesRegex(ValueError, 'changed retail TouchSense'):
                board._touchsense_input(retail)

    def test_systeminfo_requires_the_locked_declaration_program_and_fallback(self):
        import desktop
        db = board.dbus_subtractive
        executable = '/'+desktop.SYSINFO
        declaration = ('[D-BUS Service]\nName='+desktop.INFO_BUS+'\nExec='+executable+'\nUser=root\n').encode()
        entries = {desktop.INFO_SOURCE: (1, 0o100644, len(declaration)),
                   executable: (2, 0o100755, 123), db.RETAIL_HELPER: (3, 0o100755, 456)}
        retail = SimpleNamespace(lookup=entries.get, fs=Path('fixture'), read=lambda _: declaration.decode())
        hashes = [desktop.PINS[desktop.SYSINFO], board.HELPER_SHA256]
        with patch('core.pr13.retail.read_originals', return_value=hashes) as originals:
            board._system_info_inputs(retail)
            originals.assert_called_once_with(retail.fs, [(executable, 123), (db.RETAIL_HELPER, 456)], hashes=True)
            for path in (*entries, db.SYSTEM_INFO_HELPER):
                with self.subTest(path=path), patch.dict(entries, {path: (1, 0o120777, 1)}), self.assertRaises(ValueError):
                    board._system_info_inputs(retail)
            for index in range(2):
                originals.return_value = hashes.copy()
                originals.return_value[index] = '0'*64
                with self.subTest(index=index), self.assertRaisesRegex(ValueError, 'changed retail SystemInfo'):
                    board._system_info_inputs(retail)
            for key in (b'Name=', b'Exec=', b'User='):
                bad = declaration.replace(key, key+b'other')
                retail.read = lambda _: bad.decode()
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'original SystemInfo declaration'):
                    board._system_info_inputs(retail)

    def test_rcs_uses_the_locked_script_and_original_mode(self):
        original = b'#!/bin/sh\nexit 0\n'
        entries = {'/'+board.RCS: (1, 0o100740, len(original))}
        retail = SimpleNamespace(lookup=entries.get, read=lambda _: original.decode())
        with patch.object(board, 'RCS_SHA256', sha(original)), patch.object(board.overlay_jobs, 'rcs') as project:
            self.assertEqual(board._offline_rcs(retail), project.return_value)
            project.assert_called_once_with(original)
            for mode in (0o100644, 0o100755, 0o120740):
                with self.subTest(mode=mode), patch.dict(entries, {'/'+board.RCS: (1, mode, len(original))}), \
                        self.assertRaisesRegex(ValueError, 'unsafe original rcS'):
                    board._offline_rcs(retail)
            with patch.dict(board.exclusions.SCRIPT_ADAPTATIONS, clear=True), self.assertRaises(ValueError):
                board._offline_rcs(retail)
            retail.read = lambda _: original.decode()+'# unexpected\n'
            with self.assertRaisesRegex(ValueError, 'changed original rcS'):
                board._offline_rcs(retail)
            project.assert_called_once()

    def test_session_inputs_and_inactive_charging_mode(self):
        import upstart
        entries = {'/var/run': (1, 0o40755, 0), '/var/tmp': (2, 0o41777, 0),
                   '/var/lib/upstart': (4, 0o40755, 0),
                   '/'+board.ACTD_INDICATOR: (3, 0o100755, 85)}
        retail = SimpleNamespace(lookup=entries.get, fs=Path('fixture'))
        with patch('core.pr13.retail.read_originals', return_value=[board.ACTD_SHA256]) as reads:
            board._session_inputs(retail)
            reads.assert_called_once_with(retail.fs, [(3, 85)], hashes=True)
            for path in (*entries, '/'+board.AEGIS_STATE, '/var/lib/upstart/events.log', '/var/lib/upstart/log_to_file'):
                with self.subTest(path=path), patch.dict(entries, {path: (4, 0o120777, 1)}), self.assertRaises(ValueError):
                    board._session_inputs(retail)
            reads.return_value = ['0'*64]
            with self.assertRaisesRegex(ValueError, 'charging indicator'):
                board._session_inputs(retail)
        with patch.dict(board.exclusions.EXCLUDED_JOBS):
            del board.exclusions.EXCLUDED_JOBS['etc/init/runlevel-switch.conf']
            with self.assertRaisesRegex(ValueError, 'offline job isolation'):
                board._check_job_guards()
        for mount in ('tmp', 'sys'):
            with self.subTest(mount=mount), patch.object(upstart, 'OVERLAY_RUNTIME', upstart.OVERLAY_RUNTIME-{mount}):
                with self.assertRaisesRegex(ValueError, 'missing PR1.3 guest mounts'):
                    board._check_job_guards()
        for dst in ('tmp', board.ACTD_MARKER, board.ACTD_INDICATOR, 'sys/class/backlight',
                    'sys/class/backlight/display0/device/lpm', 'var/run', board.AEGIS_STATE,
                    'var/tmp', 'etc/init.d', board.RCS):
            with self.subTest(dst=dst), patch.object(upstart, 'overlay_bindings', return_value=(('init', dst),)), \
                    self.assertRaisesRegex(ValueError, 'conflicting PR1.3 session mount'):
                board._check_job_guards()

    def test_ohm_console_isolation_requires_the_original_registered_file(self):
        import sysuid
        data = b'console = 0.0.0.0:3000\nruleset = /usr/share/policy/rules/current/policy\n'
        path = sysuid.DRES
        entries = {'/'+path: (1, 0o100644, len(data))}
        retail = SimpleNamespace(lookup=entries.get, read=lambda _: data.decode())
        self.assertEqual(board._ohm_policy(retail), {path: data.split(b'\n', 1)[1]})
        with patch.dict(board.exclusions.OHM_ADAPTATIONS, clear=True), self.assertRaises(ValueError):
            board._ohm_policy(retail)
        with patch.dict(entries, {'/'+path: (1, 0o120777, 4)}), self.assertRaises(ValueError):
            board._ohm_policy(retail)
        with patch.object(retail, 'read', return_value=data.decode()+'console = 1\n'), self.assertRaises(ValueError):
            board._ohm_policy(retail)

    @unittest.skipUnless(os.environ.get('HARMATTAN_TEST_ROOTFS'), 'needs the locked retail ext4')
    def test_policy_lock_keeps_both_original_programs_and_activation_declarations(self):
        from core.pr13.retail import Retail
        from xml.etree import ElementTree as ET
        retail = Retail(Path(os.environ['HARMATTAN_TEST_ROOTFS']), board.PIN)
        files = board._policy_files(retail)
        policy = Tree()
        for path, data in files.items():
            self.assertTrue(path.startswith('etc/') or path in (board.CSD_SCRIPT, board.time_service.PROFILE))
            policy.file(path, data, {board.CSD_SCRIPT: 0o755, board.RCS: 0o740}.get(path, 0o644))
        self.assertEqual(sha(json.dumps(policy.manifest(), sort_keys=True).encode()), board.POLICY_SHA256)
        previous = policy.manifest()
        previous.pop(board.overlay_jobs.LAUNCHER_SIGNAL)
        self.assertEqual(sha(json.dumps(previous, sort_keys=True).encode()), board.PREVIOUS_POLICY_SHA256)
        self.assertIn(b'name="call-ui" service="Com.Nokia.Telephony.CallUi" priority="1"',
                      files['etc/prestart/nokia.conf'])
        self.assertNotIn(b'name="camera-ui"', files['etc/prestart/nokia.conf'])
        self.assertIn(b'/bin/ln -s /usr/share/zoneinfo/Asia/Shanghai /etc/localtime', files['etc/init/timeconfig.conf'])
        self.assertEqual(files[board.time_service.PROFILE], board.time_service.customize(
            retail.read('cat "/usr/share/timed/customization.data"').encode()))
        self.assertNotIn('etc/localtime', files)
        old = board._policy_files(retail, standby=False)
        self.assertNotIn('etc/ohm/plugins.d/dres.ini', old)
        self.assertEqual(files['etc/ohm/plugins.d/dres.ini'], b'ruleset = /usr/share/policy/rules/current/policy\n')
        self.assertNotIn(board.time_service.PROFILE, old)
        self.assertNotIn(b'/bin/ln -s', old['etc/init/timeconfig.conf'])
        self.assertEqual(sum(p.startswith('etc/dbus-1/') for p in files), board.DBUS_TRANSLATED+4)
        self.assertEqual(retail.lookup('/'+board.RCS)[1], 0o100740)
        self.assertEqual(files[board.RCS], board.overlay_jobs.rcs(retail.read('cat /'+board.RCS).encode()))
        indicator = 'etc/init/xsession/act-dead-charging-indicator.conf'
        self.assertNotIn(indicator, files)
        self.assertNotIn(board.ACTD_INDICATOR, files)
        self.assertEqual(audit.job(retail.read('cat /'+indicator))[0], '')
        group = audit.job(retail.read('cat /etc/init/xsession/group-actd-daemons.conf'))
        self.assertEqual(group[0], 'XSESSION_ACTDEAD_STARTING')
        self.assertIn('xsession/act-dead-charging-indicator', group[3].split('|'))
        self.assertIn(board.dbus_subtractive.SYSTEM_INFO_POLICY, files)
        import connectivity
        nm = ET.fromstring(files[board.dbus_subtractive.NETWORK_MANAGER_POLICY])
        self.assertEqual([p.attrib for p in nm if p.find('allow[@own]') is not None], [{'user': 'user'}])
        self.assertEqual([r.attrib for r in nm.findall('policy[@user="user"]/*')],
                         [{'own': connectivity.SERVICES[-1]}])
        self.assertNotIn('etc/dbus-1/system.d/icd2.conf', files)
        icd = ET.fromstring(retail.read('cat "/etc/dbus-1/system.d/icd2.conf"'))
        self.assertEqual({r.get('own') for r in icd.findall('policy[@context="default"]/allow[@own]')},
                         set(connectivity.SERVICES[:-1]))
        ohm = ET.fromstring(files[board.dbus_subtractive.OHM_POLICY])
        grants = ohm.findall('policy[@user="user"]/allow[@send_interface]')
        self.assertEqual([r.attrib for r in grants], [
            dict(send_type='method_call', send_interface='org.maemo.resource.client',
                 send_member='grant', send_path=f'/org/maemo/resource/client{number}') for number in (0, 1, 2)])
        for number in (1, 2):
            self.assertNotIn(f'/org/maemo/resource/client{number}'.encode(), old[board.dbus_subtractive.OHM_POLICY])
        self.assertIsNotNone(ohm.find('policy[@context="default"]/deny[@send_interface="org.freedesktop.ohm.Manager"]'))
        self.assertNotIn('etc/ohm/plugins.d/resource.ini', files)
        self.assertIn(b'post-stop exec $CSD post-stop', files['etc/init/csd.conf'])
        self.assertNotIn(b'/run/csd-exit', files['etc/init/csd.conf'])
        self.assertFalse(any(p.startswith('etc/immvibed/') for p in files))
        self.assertNotIn('etc/dbus-1/system.d/ngfd.conf', files)
        self.assertEqual({p for p in files if p.startswith(('etc/default/', 'usr/lib/csd/'))},
                         {board.CSD_SCRIPT, 'etc/default/csd-gprs'})
        original = retail.read('cat "/etc/default/csd-gprs"').encode()
        self.assertEqual(files[board.CSD_GPRS], original.replace(b'\nENABLE=1\n', b'\nENABLE=0\n'))
        self.assertEqual(sum(a != b for a, b in zip(original, files[board.CSD_GPRS], strict=True)), 1)
        self.assertIn(b'for PLUGIN in $PLUGINDIR/libcsd-*.so ', files[board.CSD_SCRIPT])
        self.assertIn(b'. "${DEFAULTS}-${PLUGIN}"', files[board.CSD_SCRIPT])
        defaults = files[wcn_station.RADIOS]
        self.assertIn(b'MasterRadioState=true\n', defaults)
        self.assertEqual(defaults.count(b'=true'), 1)
        self.assertEqual(defaults.count(b'=false'), 5)

    @unittest.skipUnless(os.environ.get('HARMATTAN_TEST_ROOTFS'), 'needs the locked retail ext4')
    def test_daily_policy_binds_original_radio_jobs_and_adapters(self):
        import upstart
        from core.pr13.retail import Retail
        from core.pr13 import first_use, overlay_jobs
        retail = Retail(Path(os.environ['HARMATTAN_TEST_ROOTFS']), board.PIN)
        upstart.check_overlay_targets(retail, daily=True)
        daily_prestart = board._standby_policy(retail, daily=True)[upstart.PRESTART]
        self.assertIn(b'name="call-ui"', daily_prestart)
        self.assertNotIn(b'<allow_lazy_shutdown binary_path="/usr/bin/call-ui"/>', daily_prestart)
        self.assertEqual(sha(daily_prestart), board.PRESTART_CALL_SHA256)
        files = board._policy_files(retail, daily=True)
        offline = board._policy_files(retail)
        self.assertEqual(daily_prestart, offline[upstart.PRESTART])
        self.assertEqual(files[board.dbus_subtractive.OHM_POLICY], offline[board.dbus_subtractive.OHM_POLICY])
        self.assertNotIn(board.RING_ACTIVATION, offline)
        self.assertNotIn(board.OHM_RESOURCE, offline)
        self.assertIn(b'\ndefault = accept\n', files[board.OHM_RESOURCE])
        self.assertNotIn(b'classes =', files[board.OHM_RESOURCE])
        self.assertNotIn(b'creds:Cellular', files[board.OHM_RESOURCE])
        self.assertEqual(files['etc/ohm/plugins.d/dres.ini'], b'ruleset = /usr/share/policy/rules/current/policy\n')
        policy = Tree()
        for path, data in files.items():
            policy.file(path, data, board._policy_mode(path))
        self.assertEqual(sha(json.dumps(policy.manifest(), sort_keys=True).encode()), board.DAILY_POLICY_SHA256)
        prior = board._policy_files(retail, daily=True, split_gprs=False)
        local = board.dbus_subtractive.SYSTEM_LOCAL
        self.assertEqual([key for key in files if files[key] != prior[key]], [local])
        self.assertEqual(sha(prior[local]), board.PRE_SPLIT_LOCAL_SHA256)
        lazy = board._standby_policy(retail, daily=True, call_mode='lazy')[upstart.PRESTART]
        previous = policy.manifest()
        previous[upstart.PRESTART] = dict(previous[upstart.PRESTART], size=len(lazy), sha256=sha(lazy))
        self.assertEqual(sha(json.dumps(previous, sort_keys=True).encode()), board.LAZY_CALL_UI_DAILY_POLICY_SHA256)
        pre_lazy = board._standby_policy(retail, daily=True, call_mode='omitted')[upstart.PRESTART]
        previous[upstart.PRESTART] = dict(previous[upstart.PRESTART], size=len(pre_lazy), sha256=sha(pre_lazy))
        self.assertEqual(sha(json.dumps(previous, sort_keys=True).encode()), board.PRE_LAZY_DAILY_POLICY_SHA256)
        previous.pop(board.OHM_RESOURCE)
        self.assertEqual(sha(json.dumps(previous, sort_keys=True).encode()), board.PRE_DIAL_DAILY_POLICY_SHA256)
        previous[local] = dict(previous[local], size=len(prior[local]), sha256=sha(prior[local]))
        self.assertEqual(sha(json.dumps(previous, sort_keys=True).encode()), board.PRE_SPLIT_DAILY_POLICY_SHA256)
        previous.pop(board.overlay_jobs.LAUNCHER_SIGNAL)
        self.assertEqual(sha(json.dumps(previous, sort_keys=True).encode()), board.PREVIOUS_DAILY_POLICY_SHA256)
        self.assertIn(b'/bin/ln -s /usr/share/zoneinfo/Asia/Shanghai /etc/localtime', files['etc/init/timeconfig.conf'])
        self.assertIn(b'Asia/Shanghai', files[board.time_service.PROFILE])
        self.assertEqual(board.overlay_counts(daily=True)['upstart_overrides'], len(overlay_jobs.DAILY_INPUTS))
        self.assertIn(b'fajita-wlan-requested and fajita-wlan-ready', files['etc/init/xsession/wlancond.conf'])
        self.assertIn(b'pre-start exec /init --configure-bt', files['etc/init/xsession/bluetoothd.conf'])
        self.assertIn(b'libfajita-uim.so', files[board.CSD_SCRIPT])
        self.assertIn(b'(umask 077 && set -C && echo "$RESULT $PROCESS $EXIT_STATUS $EXIT_SIGNAL" '
                      b'> /run/csd-exit) || true\n    exec $CSD post-stop\nend script', files['etc/init/csd.conf'])
        from xml.etree import ElementTree as ET
        for suffix, path in (('Call', board.CSD_CALL), ('SMS', 'etc/default/csd-sms'), ('GPRS', board.CSD_GPRS)):
            original = retail.read(f'cat "/{path}"').encode()
            self.assertEqual(files[path], original.replace(b'\nENABLE=1\n', b'\nENABLE=0\n'))
            policy = ET.fromstring(files['etc/dbus-1/system.d/aegis.csd-'+suffix.lower()+'.conf'])
            owners = [p.attrib for p in policy if p.find(f'allow[@own="com.nokia.csd.{suffix}"]') is not None]
            self.assertEqual(owners, [{'user': 'user'}])
        self.assertNotIn('etc/default/csd-call', files)
        sim = ET.fromstring(files['etc/dbus-1/system.d/aegis.csd-sim.conf'])
        self.assertIsNotNone(sim.find('policy[@user="user"]/allow[@own="com.nokia.csd.SIM"]'))
        for interface in ('com.nokia.csd.SIM', 'com.nokia.csd.SIM.Identity'):
            self.assertIsNotNone(sim.find(f'policy[@context="default"]/allow[@send_interface="{interface}"]'))
        from core.pr13 import dbus_subtractive as db
        from core.pr13.retail import read_originals
        plugin = '/usr/lib/csd/plugins/libcsd-sim1.so'
        data, = read_originals(retail.fs, [(plugin, retail.lookup(plugin)[2])])
        for name in (*db.UNSUPPORTED_UIM, 'GetSIMStatus', 'GetIMSI', 'GetICCID', '/com/nokia/csd/sim'):
            self.assertIn(name.encode()+b'\0', data)
        self.assertNotIn(db.SYSTEM_D+'aegis.csd-sim.conf', db.DAILY_CELLULAR)
        self.assertIn(b'GetMessageWaitingIndicationStatus', files[db.SYSTEM_LOCAL])
        self.assertFalse(any(name.startswith('usr/lib/csd/plugins/') for name in files))
        self.assertIn(b'libfajita-call-mc.so', files[first_use.ACTIVATION])
        manager = 'org.freedesktop.Telepathy.ConnectionManager.ring'
        self.assertEqual(files[board.RING_ACTIVATION], (
            f'[D-BUS Service]\nName={manager}\nExec=/bin/telephony --activate-ring '
            '/usr/lib/telepathy/telepathy-ring\n\n').encode())
        with patch.dict(board.exclusions.DAILY_ADAPTATIONS, clear=True), self.assertRaisesRegex(ValueError, 'activation'):
            board._check_ring_activation(retail)
        policy = ET.fromstring(files['etc/dbus-1/session.d/aegis.telepathy-ring.conf'])
        self.assertEqual([rule.attrib for rule in policy.findall('policy[@user="user"]/allow')],
                         [{'own': manager}, {'send_destination': manager}])
        self.assertEqual(retail.read(f'cat "/usr/share/dbus-1/services/{manager}.service"'),
                         f'[D-BUS Service]\nName={manager}\nExec=/usr/lib/telepathy/telepathy-ring\n\n')
        self.assertIn(f'\nBusName={manager}\n', retail.read('cat "/usr/share/telepathy/managers/ring.manager"'))
        with patch.object(retail, 'read', return_value='Exec=/other\n'), self.assertRaisesRegex(ValueError, 'activation'):
            board._check_ring_activation(retail)
        with patch('core.pr13.retail.read_originals', return_value=['0'*64]), self.assertRaisesRegex(ValueError, 'account input'):
            board._check_ring_activation(retail)
        group = files['etc/init/xsession/group-networks.conf']
        steps = [group.index(k) for k in (b'start xsession/bluetoothd', b'start xsession/icd2', b'sleep 1',
                                         b'emit --no-wait NETWORKS_STARTED', b'exec /init --networks')]
        self.assertEqual(steps, sorted(steps))
        with patch('upstart.radio_overrides', return_value={'etc/passwd': ('bin/mobile', '0'*64)}), \
                self.assertRaisesRegex(ValueError, 'unregistered'):
            upstart.check_overlay_targets(retail, daily=True)

    def test_original_projection_requires_exact_data_and_mode(self):
        data = {'etc/passwd': b'user', board.CSD_SCRIPT: b'#!/bin/sh\n', board.RCS: b'early'}
        t = Tree()
        for path, raw in data.items():
            t.file(board.BOARD_DIR+'/'+path, raw, {board.CSD_SCRIPT: 0o755, board.RCS: 0o740}.get(path, 0o644))
        with patch('core.pr13.retail.Retail'), patch('upstart.check_overlay_targets'), \
                patch.object(board, '_policy_files', return_value=data):
            self.assertEqual(board.verify_original(None, dict(pr13_overlay={'boot_files': 1}, entries=t.manifest())), 3)
            for name in (board.RCS, board.CSD_SCRIPT):
                for key, bad in (('sha256', '0'*64), ('size', 8), ('mode', '0o100644')):
                    entries = t.manifest()
                    entries[board.BOARD_DIR+'/'+name][key] = bad
                    with self.subTest(name=name, key=key), self.assertRaisesRegex(ValueError, 'projection'):
                        board.verify_original(None, dict(pr13_overlay={'boot_files': 1}, entries=entries))

    def test_boot_only_check_rejects_extra_file_changed_policy_or_seed(self):
        import desktop
        import pulse_service
        import upstart
        t = Tree()
        policy = Tree()
        prefix = board.BOARD_DIR+'/'
        raw, expected = self.mce_fixture()
        t.file(wcn_station.ORIGINAL, raw)
        t.file(wcn_station.RADIOS, expected)
        for name, raw, mode in [('etc/passwd', b'locked', 0o644), (board.CSD_SCRIPT, b'start', 0o755),
                                (board.RCS, b'early', 0o740), (wcn_station.RADIOS, expected, 0o644),
                                (board.CSD_GPRS, b'ENABLE=0\n', 0o644)]:
            policy.file(name, raw, mode)
            t.file(prefix+name, raw, mode)
        digest = sha(json.dumps(policy.manifest(), sort_keys=True).encode())
        self.enterContext(patch.object(board, 'POLICY_SHA256', digest))
        self.enterContext(patch.object(pulse_service, 'steps', return_value=b'steps'))
        t.file(pulse_service.REFERENCE, b'volume')
        board._pulse_files(t, b'volume')
        for path in board.MOUNTPOINTS:
            t.directory(prefix+path)
        for name, raw in upstart.setup_files('configured').items():
            t.file(prefix+name, raw)
        t.file(prefix+board.MACHINE_ID, (sha(b'test')[:32]+'\n').encode())
        t.file(prefix+desktop.MODEL, desktop.MODEL_VALUE)
        board._credential_links(t)
        self.assertEqual(t.rows[prefix+'usr/bin/aegis-dbus-launch'].data, b'aegis-exec')
        shim = prefix+'usr/bin/aegis-exec'
        tokens = [desktop.INFO_SOURCE, '/'+desktop.SYSINFO, '/usr/lib/dbus-1.0/dbus-daemon-launch-helper',
                  'aegis-dbus-launch', 'DBUS_STARTER_BUS_TYPE=system',
                  '/var/run/aegis-session', 'MALLOC_TRIM_THRESHOLD_', 'ulimit.stack_size']
        adapter = ('\0'.join(tokens)+'\0').encode()
        t.file(shim, adapter, 0o755)
        board._check_board(t, 'test')
        for token in tokens:
            with self.subTest(token=token), patch.dict(t.rows):
                del t.rows[shim]
                t.file(shim, adapter.replace(token.encode(), b'other'), 0o755)
                with self.assertRaisesRegex(ValueError, 'SystemInfo dispatch'):
                    board._check_board(t, 'test')
        with self.assertRaisesRegex(ValueError, 'overrides'):
            board._check_board(t, 'other')
        for path in (board.AEGIS_STATE, board.ACTD_MARKER):
            with self.subTest(path=path), patch.dict(t.rows), self.assertRaisesRegex(ValueError, 'preloaded'):
                t.file(path, b'')
                board._check_board(t, 'test')
        with patch.dict(t.rows), self.assertRaisesRegex(ValueError, 'policy type'):
            del t.rows[prefix+board.RCS]
            t.file(prefix+board.RCS, b'early', 0o755)
            board._check_board(t, 'test')
        for path in ('etc/passwd', board.RCS, board.CSD_SCRIPT, board.CSD_GPRS, 'etc/default/csd-future',
                     'usr/lib/csd/plugins/libcsd-gprs.so', 'usr/lib/csd/variant-settings/csd-gprs',
                     desktop.MODEL, pulse_service.PROFILE, 'usr/bin/aegis-session',
                     'usr/bin/aegis-dbus-launch', desktop.INFO_SERVICE, desktop.SYSINFO,
                     'usr/lib/dbus-1.0/dbus-daemon-launch-helper',
                     'etc/init/extra.conf', 'usr/bin/extra'):
            with self.subTest(path=path), patch.dict(t.rows):
                t.rows.pop(prefix+path, None)
                t.file(prefix+path, b'changed')
                with self.assertRaises(ValueError):
                    board._check_board(t, 'test')

    def test_daily_check_board_separates_pre_dial_and_volte_generations(self):
        import desktop
        import pulse_service
        import upstart
        t = Tree()
        policy = Tree()
        prefix = board.BOARD_DIR+'/'
        raw, expected = self.mce_fixture()
        t.file(wcn_station.ORIGINAL, raw)
        t.file(wcn_station.RADIOS, expected)
        for name, data, mode in [('etc/passwd', b'locked', 0o644), (board.CSD_SCRIPT, b'start', 0o755),
                                 (board.RCS, b'early', 0o740), (wcn_station.RADIOS, expected, 0o644),
                                 (board.CSD_GPRS, b'ENABLE=0\n', 0o644)]:
            policy.file(name, data, mode)
            t.file(prefix+name, data, mode)
        ohm_data = b'[resource]\ndefault = accept\n'
        prestart_old = b'<applifed/>\n'
        prestart_lazy = b'<applifed>\n' + board.CALL_UI_LAZY + b'</applifed>\n'
        prestart_boosted = b'<applifed>\n' + board.CALL_UI_ENTRY + b'</applifed>\n'
        policy.file(upstart.PRESTART, prestart_old, 0o644)
        t.file(prefix+upstart.PRESTART, prestart_old, 0o644)
        pre_dial_digest = sha(json.dumps(policy.manifest(), sort_keys=True).encode())
        policy.file(board.OHM_RESOURCE, ohm_data, 0o644)
        pre_lazy_digest = sha(json.dumps(policy.manifest(), sort_keys=True).encode())
        policy.rows.pop(upstart.PRESTART)
        policy.file(upstart.PRESTART, prestart_lazy, 0o644)
        lazy_digest = sha(json.dumps(policy.manifest(), sort_keys=True).encode())
        policy.rows.pop(upstart.PRESTART)
        policy.file(upstart.PRESTART, prestart_boosted, 0o644)
        boosted_digest = sha(json.dumps(policy.manifest(), sort_keys=True).encode())
        for path in board.MOUNTPOINTS:
            t.directory(prefix+path)
        for name, data in upstart.setup_files('configured').items():
            t.file(prefix+name, data)
        t.file(prefix+board.MACHINE_ID, (sha(b'test')[:32]+'\n').encode())
        t.file(prefix+desktop.MODEL, desktop.MODEL_VALUE)
        t.file(pulse_service.REFERENCE, b'volume')
        self.enterContext(patch.object(pulse_service, 'steps', return_value=b'steps'))
        board._pulse_files(t, b'volume')
        board._credential_links(t)
        tokens = [desktop.INFO_SOURCE, '/'+desktop.SYSINFO, '/usr/lib/dbus-1.0/dbus-daemon-launch-helper',
                  'aegis-dbus-launch', 'DBUS_STARTER_BUS_TYPE=system',
                  '/var/run/aegis-session', 'MALLOC_TRIM_THRESHOLD_', 'ulimit.stack_size',
                  '/usr/share/dbus-1/system-services/com.nokia.eap.service']
        t.file(prefix+'usr/bin/aegis-exec', ('\0'.join(tokens)+'\0').encode(), 0o755)
        with patch.multiple(board, PRE_DIAL_DAILY_POLICY_SHA256=pre_dial_digest,
                            PRE_LAZY_DAILY_POLICY_SHA256=pre_lazy_digest,
                            LAZY_CALL_UI_DAILY_POLICY_SHA256=lazy_digest,
                            DAILY_POLICY_SHA256=boosted_digest):
            board._check_board(t, 'test', daily=True)
            t.file(prefix+board.OHM_RESOURCE, ohm_data, 0o644)
            board._check_board(t, 'test', daily=True)
            t.rows.pop(prefix+upstart.PRESTART)
            t.file(prefix+upstart.PRESTART, prestart_lazy, 0o644)
            board._check_board(t, 'test', daily=True)
            t.rows.pop(prefix+upstart.PRESTART)
            t.file(prefix+upstart.PRESTART, prestart_boosted, 0o644)
            board._check_board(t, 'test', daily=True)
            t.rows.pop(prefix+upstart.PRESTART)
            t.file(prefix+upstart.PRESTART, prestart_boosted + b'<!--tampered-->\n', 0o644)
            with self.assertRaisesRegex(ValueError, 'wrong PR1.3 board policy files'):
                board._check_board(t, 'test', daily=True)
            t.rows.pop(prefix+upstart.PRESTART)
            t.file(prefix+upstart.PRESTART, prestart_lazy, 0o644)
            del t.rows[prefix+board.OHM_RESOURCE]
            t.file(prefix+board.OHM_RESOURCE, b'[resource]\ndefault = deny\n', 0o644)
            with self.assertRaisesRegex(ValueError, 'wrong PR1.3 board policy files'):
                board._check_board(t, 'test', daily=True)

    def test_overlay_lifecycle_is_bound_to_the_worker(self):
        from upstart import verify_overlay_lifecycle

        old = dict(pr13_overlay=dict(boot_files=1))
        current = dict(pr13_overlay=dict(boot_files=1, lifecycle=1))
        parts = (b'/run/launcher-owner', b'LAUNCHER_SIGNAL pid=', b'UP shutdown-events=%d matched=%d order=%s bus=%s\n')
        for mask in range(8):
            init = b'\0'.join(p for i, p in enumerate(parts) if mask & (1 << i))
            for image, expected in ((old, 0), (current, 7)):
                with self.subTest(image=image, mask=mask):
                    if mask == expected:
                        verify_overlay_lifecycle(init, image)
                    else:
                        self.assertRaises(ValueError, verify_overlay_lifecycle, init, image)

    def test_overlay_metadata_and_receipt(self):
        import packages
        raw, wire, digest = example()
        with tempfile.TemporaryDirectory() as tmp:
            packed = Path(tmp)/'trimmed.z'
            packed.write_bytes(wire)
            with packed.open('rb') as stream:
                plan, info = layer.inspect(stream, board.PIN, size=len(raw), expected_raw_sha256=digest)
            self.assertEqual(info['page_count'], 2)
            self.assertEqual(info['trimmed_sha256'], digest)
            trim = dict(raw_bytes=len(raw), trimmed_sha256=digest, excluded_files=3, excluded_bytes=27)
            self.enterContext(patch.object(board, 'TRIMMED', trim))
            info.update(trim, excluded_games=sorted(board.GAME_DIRS))
            value = meta(wire)
            value['pr13_layer'] = info
            value.update(upstart='networks', pr13_setup='configured', feedback=True)
            whiteouts = board.exclusions.whiteout_paths()
            count = len(whiteouts)
            value['pr13_overlay'] = dict(
                overlay_module_sha256=packages.OVERLAY_SHA256,
                upstart_overrides=board.overlay_counts(lifecycle=False)['upstart_overrides'],
                whiteouts=count,
                whiteouts_sha256=sha(('\n'.join(whiteouts)+'\n').encode('ascii')),
                dbus_translated=board.DBUS_TRANSLATED,
                dbus_overrides=board.DBUS_TRANSLATED+4,
                excluded_games=sorted(board.GAME_DIRS),
                offline=True,
            )
            self.assertIs(board.check_mode(value), info)
            mounted = f'PR13 overlay=1 pages=2 whiteouts={count} merged=1 ms=1000 first_us=20\n'
            text = ('\nPACK ready\nPR13 request=1\nPACK result=0\nPR13 loader_kib=400000\n'
                    f'PR13 ext4=ro pages=2 wire={len(wire)} allocated={layer.PAGE} ms=1000 first_us=20\n'
                    f'{mounted}SESSION_BUS=PASS\nMODE desktop=ready\n')
            self.assertEqual(board.receipt(text, value), 1000)
            replay = value | dict(mode='ui-check', apps_check=True, chinese=True, trace_version=2,
                                  hardware=value['hardware'] | dict(seconds=150, retail_ui=True),
                                  pr13_overlay=value['pr13_overlay'] | dict(boot_files=1))
            self.assertEqual(board.receipt(text, replay), 1000)
            current = replay['pr13_overlay'] | board.overlay_counts(lifecycle=True) | dict(lifecycle=1)
            self.assertEqual(board.receipt(text, replay | dict(pr13_overlay=current)), 1000)
            for x in (True, False, None, 1.0, '', '1', 0, 2, [], {}):
                with self.subTest(lifecycle=x), self.assertRaises(ValueError):
                    board.check_mode(replay | dict(pr13_overlay=current | dict(lifecycle=x)))
            # The current job count cannot be downgraded by dropping the
            # marker, or grafted onto a historical full outer filesystem.
            for invalid in ({k: v for k, v in current.items() if k != 'lifecycle'},
                            {k: v for k, v in current.items() if k != 'boot_files'},
                            replay['pr13_overlay'] | dict(lifecycle=1)):
                self.assertRaises(ValueError, board.check_mode, value | dict(pr13_overlay=invalid))
            for change in (dict(pr13_overlay=value['pr13_overlay']),
                           *(dict(pr13_overlay=value['pr13_overlay'] | dict(boot_files=x))
                             for x in (True, 1.0, 0, '1')),
                           dict(probe='history'), dict(pr13_setup='fresh'), dict(feedback=False),
                           dict(pr13_media=True), dict(upstart='hal'), dict(angry_birds=True),
                           dict(meego_terminal=True), dict(trace_version=1)):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    board.check_mode(replay | change)
            markers = ('PACK ready', 'PR13 request=1', 'PACK result=0', 'PR13 loader_kib=', 'PR13 ext4=ro',
                       'PR13 overlay=1', 'SESSION_BUS=PASS', 'MODE desktop=ready')
            for line, marker in zip(text.splitlines(keepends=True)[1:], markers, strict=True):
                for reason, replacement in (('missing', 'unrelated report line\n'), ('duplicate', line*2)):
                    with self.subTest(marker=marker, reason=reason):
                        with self.assertRaises(ValueError) as failure:
                            board.receipt(text.replace(line, replacement), value)
                        self.assertEqual(str(failure.exception), f'{reason} PR1.3 receipt marker {marker}')
            for left, right in (('SESSION_BUS=PASS\n', 'MODE desktop=ready\n'),
                                (mounted, 'SESSION_BUS=PASS\n'), ('PACK ready\n', 'PR13 request=1\n')):
                with self.subTest(first=left), self.assertRaisesRegex(ValueError, '^out-of-order PR1.3 receipt marker'):
                    board.receipt(text.replace(left+right, right+left), value)
            for bad in (
                text.replace(f'whiteouts={count}', f'whiteouts={count-1}'),
                text.replace(mounted, ''),
                text.replace('SESSION_BUS=PASS', 'SESSION_BUS=FAIL'),
                text.replace('pages=2', 'pages=1024', 1),
                text.replace('ms=1000', 'ms=2000', 1),
                text.replace('first_us=20', 'first_us=21', 1),
                text.replace('PACK result=0\n', '').replace('MODE desktop', 'PACK result=0\nMODE desktop'),
            ):
                with self.assertRaises(ValueError):
                    board.receipt(bad, value)
            for key, bad in dict(whiteouts=count-1, whiteouts_sha256='0'*64, offline=False, extra=True,
                                 upstart_overrides=0, dbus_overrides=40, dbus_translated=36,
                                 overlay_module_sha256='0'*64, excluded_games=[]).items():
                bad_value = dict(value, pr13_overlay=value['pr13_overlay'] | {key: bad})
                with self.subTest(key=key), self.assertRaises(ValueError):
                    board.check_mode(bad_value)

    def test_pack_trimmed_round_trip_with_e2fsprogs(self):
        try:
            mke2fs = layer.find_e2fsprogs_tool('mke2fs')
            debugfs = layer.find_e2fsprogs_tool('debugfs')
        except ValueError:
            self.skipTest('e2fsprogs not installed')
        with host_work.session() as tmp:
            root = tmp/'src'
            for directory in board.GAME_DIRS:
                (root/directory/'data').mkdir(parents=True)
                (root/directory/'data'/'big file.dat').write_bytes(b'G'*65536)
            (root/'usr/share/applications').mkdir(parents=True)
            (root/'usr/share/applications/defaults.list').write_bytes(b'keep=yes\n')
            (root/'opt/keep').write_bytes(b'persistent\n')
            (root/'opt/keep').chmod(0o751)
            (root/'opt/link').symlink_to('keep')
            os.link(root/'opt/keep', root/'opt/other')
            ext4 = tmp/'retail.ext4'
            subprocess.run([mke2fs, '-q', '-t', 'ext4', '-b', '4096', '-I', '256', '-d', str(root),
                            str(ext4), '16M'], check=True)
            pin = layer.file_sha(ext4)
            out = tmp/'trimmed.z'
            for exclude in (('opt/../usr',), ('opt/missing',), board.GAME_DIRS * 2):
                with self.subTest(exclude=exclude), self.assertRaises(ValueError):
                    layer.pack_trimmed(ext4, out, pin, exclude=exclude)
                self.assertFalse(out.exists())
            with self.assertRaisesRegex(ValueError, 'wrong original'):
                layer.pack_trimmed(ext4, out, '0'*64, exclude=board.GAME_DIRS)
            self.assertFalse(out.exists())
            info = layer.pack_trimmed(ext4, out, pin, exclude=board.GAME_DIRS)
            self.assertEqual(info['excluded_games'], sorted(board.GAME_DIRS))
            self.assertEqual(info['excluded_files'], 3)
            self.assertEqual(info['excluded_bytes'], 3*65536)
            self.assertEqual(info['raw_bytes'] % layer.PAGE, 0)
            trimmed = tmp/'trimmed.ext4'
            with out.open('rb') as stream, trimmed.open('xb') as disk:
                for _ in range(info['page_count']):
                    size, = layer.LENGTH.unpack(stream.read(layer.LENGTH.size))
                    disk.write(zlib.decompress(stream.read(size)) if size else layer.ZERO)

            def read(image, command):
                return subprocess.check_output([debugfs, '-R', command, image], stderr=subprocess.PIPE)

            # unlink + e2fsck -y used to reconnect the games as /lost+found/#inode.
            self.assertEqual(read(trimmed, 'ls -p /lost+found'), read(ext4, 'ls -p /lost+found'))
            before = read(ext4, 'ls -p /opt').splitlines()
            after = read(trimmed, 'ls -p /opt').splitlines()
            games = {d.split('/')[1].encode() for d in board.GAME_DIRS}
            self.assertEqual([line for line in before if line and line.split(b'/')[5] not in games],
                             [line for line in after if line])
            self.assertEqual(read(trimmed, 'cat /usr/share/applications/defaults.list'), b'keep=yes\n')
            self.assertEqual(read(trimmed, 'cat /opt/other'), b'persistent\n')
            self.assertEqual(layer.file_sha(ext4), pin)
            with out.open('rb') as stream:
                _, verified = layer.inspect(
                    stream, pin, size=info['raw_bytes'], expected_raw_sha256=info['trimmed_sha256'])
            self.assertEqual(verified['sha256'], info['sha256'])
            self.assertEqual(verified['plan_sha256'], info['plan_sha256'])
            # Rebuild independently through the CLI's publication path.
            other = tmp/'other.z'
            expected = {key: info[key] for key in board.TRIMMED}
            with patch.multiple(board, PIN=pin, TRIMMED=expected), \
                    patch.object(board.host_resources, 'reserve_space') as reserve:
                self.assertEqual(board.pack_layer(ext4, other, full=False), info)
                reserve.assert_called_once_with(other, board.SPACE_GIB + 8, retained=board.SPACE_GIB)
                self.assertEqual(json.loads(board._layer_meta_path(other).read_bytes()), info)
                with self.assertRaisesRegex(ValueError, 'fresh'):
                    board.pack_layer(ext4, other, full=False)
                other.unlink()
                with self.assertRaisesRegex(ValueError, 'fresh'):
                    board.pack_layer(ext4, other, full=True)
                rejected = tmp/'wrong.z'
                with patch.dict(board.TRIMMED, trimmed_sha256='f'*64), self.assertRaisesRegex(ValueError, '--full'):
                    board.pack_layer(ext4, rejected, full=False)
                self.assertFalse(rejected.exists())
                self.assertFalse(board._layer_meta_path(rejected).exists())


class Ext4Times(unittest.TestCase):
    # Include the high seconds bit, all epoch bits and the last valid
    # nanosecond. Compare raw stat words, independent of host time_t.
    fields = (('atime', 0x12345678, 0x22), ('mtime', 0x80000001, 0xee6b27ff),
              ('ctime', 0xada00000, 0x1000001), ('crtime', 0x5f000000, 0x13))
    kept = ('/', '/opt', '/opt/shared', '/alias')

    def setUp(self):
        try:
            self.mk = layer.find_e2fsprogs_tool('mke2fs')
            self.debug = layer.find_e2fsprogs_tool('debugfs')
        except ValueError:
            self.skipTest('e2fsprogs not installed')
        self.folder = self.enterContext(host_work.session())
        self.source = self.folder/'input.ext4'
        self.target = self.folder/'output.z'

    def edit(self, image, commands):
        result = subprocess.run([self.debug, '-w', '-f', '-', image], cwd=self.folder,
                                input='\n'.join(commands)+'\n', text=True, capture_output=True, check=True)
        self.assertRegex(result.stderr, r'^debugfs [0-9][^\n]*\n$')

    def words(self, path):
        inode = '/opt/shared' if path in ('/copy one', '/opt/game/shared') else path
        i = self.kept.index(inode)
        return [(name, seconds+i, extra-4*i) for name, seconds, extra in self.fields]

    def set_times(self, commands, path):
        for name, seconds, extra in self.words(path):
            commands += [f'sif "{path}" {name} {seconds:#x}', f'sif "{path}" {name}_extra {extra:#x}']

    def create(self, size=256):
        # Small block groups force resize2fs to relocate retained inodes
        # after the files filling groups 0 and 1 have been removed.
        subprocess.run([self.mk, '-q', '-F', '-t', 'ext4', '-b', '4096', '-I', str(size),
                        '-g', '1024', '-N', '384', self.source, '24M'], capture_output=True, check=True)
        (self.folder/'empty').touch()
        (self.folder/'data').write_bytes(b'kept\n')
        commands = ['mkdir /opt', 'mkdir /opt/game',
                    *(f'write empty /opt/game/{i}' for i in range(132)),
                    'write data /opt/shared', 'ln /opt/shared "/copy one"',
                    'ln /opt/shared /opt/game/shared', 'sif /opt/shared links_count 3',
                    'symlink /alias /opt/shared']
        if size == 256:
            for path in self.kept:
                self.set_times(commands, path)
        self.edit(self.source, commands)

    def stat(self, image, path, links=None):
        raw = subprocess.check_output([self.debug, '-R', f'stat "{path}"', image],
                                      text=True, stderr=subprocess.PIPE)
        for name, seconds, extra in self.words(path):
            self.assertRegex(raw, rf'(?m)^ *{name}: 0x{seconds:08x}:{extra:08x} -- ', path)
        if links:
            self.assertIn(f'\nLinks: {links} ', raw)
        return int(raw.split()[1])

    def test_raw_words_follow_the_path_after_inode_relocation(self):
        self.create()
        pin = layer.file_sha(self.source)
        before = self.stat(self.source, '/opt/shared', 3)
        self.assertEqual(before, self.stat(self.source, '/copy one', 3))
        self.assertEqual(before, self.stat(self.source, '/opt/game/shared', 3))
        info = layer.pack_trimmed(self.source, self.target, pin, exclude=('opt/game',))
        image = self.folder/'decoded.ext4'
        with self.target.open('rb') as stream, image.open('xb') as disk:
            for _ in range(info['page_count']):
                size, = layer.LENGTH.unpack(stream.read(layer.LENGTH.size))
                disk.write(zlib.decompress(stream.read(size)) if size else layer.ZERO)
        self.assertEqual(layer.file_sha(self.source), pin)
        self.assertEqual(layer.file_sha(image), info['trimmed_sha256'])
        self.assertEqual(self.stat(image, '/'), 2)
        self.stat(image, '/opt')
        self.stat(image, '/alias')
        after = self.stat(image, '/opt/shared', 2)
        self.assertNotEqual(before, after)
        self.assertEqual(after, self.stat(image, '/copy one', 2))

    def reject(self, reason='invalid or incomplete ext4 inode timestamps'):
        pin = layer.file_sha(self.source)
        with self.assertRaisesRegex(ValueError, reason):
            layer.pack_trimmed(self.source, self.target, pin, exclude=('opt/game',))
        self.assertFalse(self.target.exists())
        self.assertEqual(layer.file_sha(self.source), pin)

    def test_reject_missing_extra_words(self):
        self.create(128)
        self.reject()

    def test_reject_impossible_nanoseconds(self):
        self.create()
        self.edit(self.source, ['sif /opt/shared mtime_extra 0xee6b2803'])
        self.reject()

    def reject_after_cleanup(self, change):
        self.create()
        run = layer._e2fs

        def drift(tool, *args, **kwargs):
            result = run(tool, *args, **kwargs)
            if Path(tool).name == 'e2image':
                change(args[-1])
            return result

        with patch.object(layer, '_e2fs', drift):
            self.reject('changed ext4 inode metadata or timestamps')

    def test_reject_subsecond_drift_in_cleaned_output(self):
        # Change only one nanosecond, leaving the epoch unchanged.
        self.reject_after_cleanup(lambda image: self.edit(image, ['sif / mtime_extra 0xee6b27fb']))

    def test_reject_independent_copy_with_identical_timestamps(self):
        def split(image):
            commands = ['unlink "/copy one"', 'sif /opt/shared links_count 1', 'write data "/copy one"']
            for path in ('/', '/opt/shared', '/copy one'):
                self.set_times(commands, path)
            self.edit(image, commands)
            self.assertNotEqual(self.stat(image, '/opt/shared', 1), self.stat(image, '/copy one', 1))
        self.reject_after_cleanup(split)


if __name__ == '__main__':
    unittest.main()
