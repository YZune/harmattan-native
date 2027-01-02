"""Private data and a handset are unnecessary for these tests."""
import gzip
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

import build
import clock_image
import collect_packages
import image
import packages
import receiver
from shared import retail
import rootfs
import sdk_headers
import toolchain
from tools.host import elf
import verify


class SourceOnly(unittest.TestCase):
    def test_accent_images_follow_selected_styles_and_gallery_code(self):
        root = 'usr/share/themes/blanco/meegotouch/images/theme/'
        inputs = {
            'usr/share/themes/base/meegotouch/contacts/style/contacts.css':
                b'background-image: color7-meegotouch-view-header-fixed $CORNER_MARGINS;',
            'usr/share/themes/base/meegotouch/music-suite/style/playerview.css':
                b'background-elapsed-image: "color12-meegotouch-slider-elapsed-inverted-background-horizontal";',
            'lib/libgallerycore.so.1': b'\0color10-meegotouch-button-accent-background\0'*2,
        }
        names = [*inputs, 'usr/share/themes/blanco/meegotouch/images.cache', 'lib/libQtCore.so.4']
        self.assertEqual(retail.accent_images(names, inputs.__getitem__), {
            root+'color7/color7-meegotouch-view-header-fixed.png',
            root+'color10/color10-meegotouch-button-accent-background.png',
            root+'color12/color12-meegotouch-slider-elapsed-inverted-background-horizontal.png',
        })

    def test_accent_verification_rejects_omissions_and_redirects_across_archives(self):
        style = 'usr/share/themes/base/meegotouch/messaging-ui/style/messaging-ui.css'
        late = {style: b'background-image: color6-meegotouch-view-header-fixed;'}
        image_path = 'usr/share/themes/blanco/meegotouch/images/theme/color6/color6-meegotouch-view-header-fixed.png'
        sources = {style: dict(source='/'+style)}
        tree = image.Tree()
        tree.file(image_path, b'test')
        for records in (sources, sources | {image_path: dict(source='/other.png')}):
            with self.assertRaisesRegex(ValueError, 'missing original accent'):
                verify.verify_accents(tree, late, records)
        with self.assertRaisesRegex(ValueError, 'changed PR1.3 app colour'):
            verify.verify_accents(tree, late, sources | {image_path: dict(source='/'+image_path)})

    def test_clock_packages_original_blanco_states(self):
        from unittest.mock import Mock

        images = {retail.CLOCK_ACCENT+name+'.png' for name in (
            'button-background-pressed', 'button-background-selected', 'button-inverted-background-pressed',
            'sheet-button-accent-background', 'sheet-button-accent-background-pressed',
            'sheet-button-accent-background-disabled', 'switch-on-inverted', 'textedit-background-selected')}
        self.assertEqual(images, set(retail.CLOCK_IMAGES))
        self.assertTrue(images <= verify.ORGANISER.keys())
        for options in ({}, {'clock': True}, {'organiser': True}):
            with self.subTest(options=options):
                source = Mock(spec=retail.Retail)
                retail.Retail.resources(source, keyboard=False, **options)
                selected = {call.args[0][1:] for call in source.include.call_args_list
                            if '/images/theme/color16/' in call.args[0]}
                self.assertEqual(selected, images if options else set())

    def test_read_only_directory_and_link_batches(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            fs = Path(tmp)/'sample'
            fs.write_bytes(b'test')
            source = retail.Retail(fs, image.sha(b'test'))
            listing = b'/99/100644/0/0/example/123/\n'
            cmds = ['ls -p "/a b"', 'ls -p "/c"']
            with patch.object(subprocess, 'check_output', return_value=(
                    b'debugfs: ls -p "/a b"\n' + listing + b'debugfs: ls -p "/c"\n')) as reader:
                source.prefetch(source.directory_command(p) for p in ('/a b', '/c', '/c'))
                self.assertEqual(reader.call_args.args[0], [source.debugfs, '-f', '-', fs.resolve()])
                self.assertEqual(reader.call_args.kwargs['input'], ('\n'.join(cmds)+'\n').encode())
                self.assertEqual(source.listing('/c'), {})
                self.assertEqual(source.lookup('/a b/example'), (99, 0o100644, 123))
                self.assertEqual(reader.call_count, 1)
                with self.assertRaises(ValueError):
                    source.prefetch(source.directory_command(p) for p in ('/ok', '/bad"\nstat <3>'))
                self.assertEqual(reader.call_count, 1)
            # An unexpected command echo cannot supply the result for another inode.
            with patch.object(subprocess, 'check_output', side_effect=[
                    b'debugfs: stat <4>\nA\ndebugfs: stat <2>\nB\n', b'correct']) as reader:
                source.prefetch(['stat <2>', 'stat <4>'])
                self.assertEqual(source.read('stat <2>'), 'correct')
                self.assertEqual(reader.call_args.args[0], [source.debugfs, '-R', 'stat <2>', fs.resolve()])

    def test_streaming_extraction_reuses_inodes_only_within_one_install(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)/'test.ext4'
            raw.write_bytes(b'locked')
            source = retail.Retail(raw, image.sha(b'locked'))
            # Include binary echo text and a file larger than the transfer buffer.
            block = b'debugfs: cat <9>\n\0\xff'*30000
            source.index = {'case': ('/case', 8, len(block), False),
                            'Case': ('/Case', 9, 0, False),
                            'other': ('/other', 8, len(block), False)}
            def extract(cmd, *, input, stdout, **kwargs):
                self.assertEqual(input, b'cat <8>\ncat <9>\n')
                self.assertFalse(stdout.seekable())
                self.assertEqual(cmd, [source.debugfs, '-f', '-', raw.resolve()])
                stdout.write(b'debugfs: cat <8>\n'+block+b'debugfs: cat <9>\n')
                return subprocess.CompletedProcess(cmd, 0, stderr=b'debugfs 1.47.4\n')
            with patch.object(subprocess, 'run', side_effect=extract) as run:
                contents = {}
                source.extract(contents)
                self.assertEqual(contents, {8: block, 9: b''})
                source.index['new'] = ('/new', 8, len(block), False)
                source.extract(contents)
                self.assertEqual(run.call_count, 1)
                source.extract({})
                self.assertEqual(run.call_count, 2)
            self.assertEqual(list(raw.parent.iterdir()), [raw])

    def test_streaming_extraction_rejects_failed_batches(self):
        from unittest.mock import patch
        from subprocess import CalledProcessError, TimeoutExpired
        for exc in (CalledProcessError(1, 'debugfs'), TimeoutExpired('debugfs', 180)):
            with patch.object(subprocess, 'run', side_effect=exc), self.assertRaises(type(exc)):
                retail.read_originals('test.ext4', [(1, 10)])
        for bad in (0, -1, '/bad"\ncat <1>', '/../etc'):
            with patch.object(subprocess, 'run') as run, self.assertRaises(ValueError):
                retail.read_originals('test.ext4', [(bad, 1)])
            run.assert_not_called()

    def test_llvm_groups_preserve_file_boundaries(self):
        from unittest.mock import patch
        files = [f'entry {i}'.encode() for i in range(33)]

        def inspect(cmd, *, input):
            self.assertEqual(cmd, ['llvm-readelf', '-d', '-'])
            if not input.startswith(b'!<arch>\n'):
                return input+b'\n'
            offset = 8
            result = []
            for i, expected in enumerate(files[:32]):
                header = input[offset:offset+60]
                self.assertEqual(header[:16].strip(), f'{i}/'.encode())
                self.assertEqual(header[58:], b'\x60\n')
                size = int(header[48:58])
                offset += 60
                self.assertEqual(input[offset:offset+size], expected)
                offset += size + size % 2
                result.append(f'\nFile: <stdin>({i})\n'.encode()+expected+b'\n')
            self.assertEqual(offset, len(input))
            return b''.join(result)

        with patch.object(subprocess, 'check_output', side_effect=inspect) as reader:
            reports = list(toolchain.elf_reports(files, '-d'))
            self.assertEqual([text.strip().encode() for text in reports], files)
            self.assertEqual(reader.call_count, 2)
        for invalid in ('other layout', 'File: <stdin>(1)\nb\nFile: <stdin>(0)\na\n',
                        'File: <stdin>(0)\na\nFile: <stdin>(1)\n',
                        'File: <stdin>(0)\na\nFile: <stdin>(2)\nb\n'):
            with patch.object(subprocess, 'check_output', side_effect=[invalid.encode(), b'first', b'second']) as reader:
                self.assertEqual(list(toolchain.elf_reports([b'a', b'b'], '-d')), ['first', 'second'])
                self.assertEqual([c.kwargs['input'] for c in reader.call_args_list[1:]], [b'a', b'b'])

    def test_unrelated_elf_export_cannot_resolve_import_in_same_batch(self):
        from unittest.mock import patch
        arm = b'\x7fELF\x01\x01' + bytes(12) + b'\x28\x00'

        def symbols(cmd, *, input):
            self.assertEqual(cmd, ['llvm-readelf', '-l', '-d', '--dyn-syms', '-'])
            self.assertEqual(input, elf._archive([arm, arm]))
            return ('File: <stdin>(0)\n' + needed + '1: 0 0 FUNC GLOBAL DEFAULT UND example@ABI\n'
                    'File: <stdin>(1)\n2: 0 0 FUNC GLOBAL DEFAULT 2 example@@ABI\n').encode()

        with patch.object(subprocess, 'check_output', side_effect=symbols):
            for name in ('bin/app', 'pr13-board/usr/bin/aegis-exec'):
                tree = image.Tree()
                tree.file(name, arm)
                tree.file('lib/other.so', arm)
                needed = ''
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'missing 1 strong symbols'):
                    toolchain.check_elf(tree)
                needed = '0x1 (NEEDED) Shared library: [other.so]\n'
                self.assertEqual(toolchain.check_elf(tree)[name],
                                 dict(bits=32, objects=2, checked_strong_imports=1))

    def test_compare_retail_rejects_invalid_source_and_changed_extraction(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)/'test.ext4'
            raw.write_bytes(b'wrong')
            digest = json.loads((SRC/'inputs.json').read_bytes())['retail_rootfs']
            banner = b'debugfs 1.47.4 (6-Mar-2025)\n'
            echo = b'debugfs: cat "/usr/bin/app"\n'
            empty = b'debugfs: cat "/usr/bin/empty"\n'
            data = b'ok\0\xff'+empty
            meta = dict(retail_sha256=digest, sources={}, entries={})
            for name, content in [('bin/app', data), ('bin/empty', b'')]:
                meta['sources'][name] = dict(source='/usr/'+name, sha256=image.sha(content))
                meta['entries'][name] = dict(sha256=image.sha(content), size=len(content))
            with self.assertRaisesRegex(ValueError, 'wrong original'):
                verify.compare_retail(meta, raw)
            entry = meta['entries']['bin/app']
            record = meta['sources']['bin/app']
            output, errors = echo+data+empty, banner
            def extract(*args,**kw):
                self.assertEqual(kw['input'],b'cat "/usr/bin/app"\ncat "/usr/bin/empty"\n')
                self.assertFalse(kw['stdout'].seekable())
                kw['stdout'].write(output)
                return subprocess.CompletedProcess(args,0,stderr=errors)
            with patch.object(image,'file_sha',return_value=digest) as hashed, \
                 patch.object(verify.subprocess,'run',side_effect=extract):
                self.assertEqual(verify.compare_retail(meta, raw),2)
                hashed.assert_called_once_with(raw.resolve())
                for output in (empty+echo+data, echo+data, echo+data+empty+b'!',
                               echo+b'X'+data[1:]+empty, echo+data[:-1], echo+data+echo):
                    with self.assertRaisesRegex(ValueError, 'factory contents'):
                        verify.compare_retail(meta,raw)
                output = echo+data+empty
                errors = banner+b'/usr/bin/empty: File not found\n'
                with self.assertRaisesRegex(ValueError, 'factory extraction'):
                    verify.compare_retail(meta,raw)
                errors = banner
                for size in (len(data)-1, len(data)+1, 2**65, -1, False):
                    entry['size'] = size
                    with self.assertRaisesRegex(ValueError, 'factory contents|original size'):
                        verify.compare_retail(meta,raw)
                entry['size'] = len(data)
                for path in ('../bad','/../bad','/a/b\ncmd','/usr/"bin"'):
                    record['source'] = path
                    with self.assertRaisesRegex(ValueError,'invalid original'):
                        verify.compare_retail(meta,raw)

    def test_offline_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base/'downloads'
            source.mkdir()
            out = base/'cache'
            name, origin = 'sub/example.apk', 'alpine/v1/main/aarch64/real-1.apk'
            table = {name: {'source': origin, 'sha256': image.sha(b'abc')}}
            with self.assertRaisesRegex(ValueError, 'missing'):
                collect_packages.collect(table, source, out)
            flat = source/Path(origin).name
            flat.write_bytes(b'wrong')
            with self.assertRaisesRegex(ValueError, 'wrong SHA-256'):
                collect_packages.collect(table, source, out)
            self.assertFalse(out.exists())
            flat.write_bytes(b'abc')
            self.assertEqual(collect_packages.collect(table, source, out), 1)
            flat.write_bytes(b'changed')
            self.assertEqual((out/name).read_bytes(), b'abc')
            with self.assertRaisesRegex(ValueError, 'fresh directory'):
                collect_packages.collect(table, source, out)
            with self.assertRaisesRegex(ValueError, 'invalid package'):
                collect_packages.collect({'../bad.apk':table[name]}, source, base/'unsafe')
            self.assertFalse((base/'unsafe').exists())

    def test_sdk_rejects_wrong_installer_without_launching_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            wrong = folder/'sdk.exe'
            wrong.write_bytes(b'unrecognized')
            with self.assertRaisesRegex(ValueError, 'Wrong size'):
                sdk_headers.restore(wrong, folder/'new', 'absent-bsdtar')
            self.assertFalse((folder/'new').exists())
            with self.assertRaisesRegex(ValueError, 'fresh directory'):
                sdk_headers.restore(wrong, folder, 'absent-bsdtar')

    def test_header_subset_and_link_safety(self):
        import io
        import tarfile
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            archive = folder/'input.tar.gz'
            def make(alias='4.4', extra=None):
                with tarfile.open(archive, 'w:gz') as tar:
                    for name in ['usr/include/c++/4.4/vector', 'usr/include/qt4/QtCore/qglobal.h',
                                 'usr/include/qt4/phonon/Phonon', 'usr/bin/unwanted']:
                        info = tarfile.TarInfo('./'+name)
                        info.size = 3
                        tar.addfile(info, io.BytesIO(b'abc'))
                    info = tarfile.TarInfo('./usr/include/c++/4.4.1')
                    info.type = tarfile.SYMTYPE
                    info.linkname = alias
                    tar.addfile(info)
                    if extra:
                        info = tarfile.TarInfo('./usr/include/'+extra)
                        info.type = tarfile.SYMTYPE
                        info.linkname = '/tmp'
                        tar.addfile(info)
            make()
            out = folder/'headers'
            digests = {'c++/4.4.1/vector': image.sha(b'abc')}
            self.assertEqual(sdk_headers.copy_headers(archive, out, digests), 2)
            self.assertEqual((out/'usr/include/c++/4.4.1/vector').read_bytes(), b'abc')
            self.assertFalse((out/'usr/bin').exists())
            self.assertFalse((out/'usr/include/qt4/phonon').exists())
            with self.assertRaisesRegex(ValueError, 'wrong SDK header'):
                sdk_headers.copy_headers(archive, folder/'tampered', {'c++/4.4/vector':'0'*64})
            for idx, (alias, extra) in enumerate((('/tmp', None), ('4.4','sys/fake.h'),
                                                  ('4.4','sys/../../../bad'))):
                make(alias, extra)
                with self.assertRaises(ValueError):
                    sdk_headers.copy_headers(archive, folder/str(idx), digests)
            self.assertFalse((folder/'bad').is_symlink())

    def test_reject_wrong_firmware_before_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            wrong = folder/'wrong'
            wrong.write_bytes(b'unrecognized')
            with self.assertRaisesRegex(ValueError,'Wrong size'):
                rootfs.restore(wrong,folder/'absent-library',folder/'new')
            self.assertFalse((folder/'new').exists())
            with self.assertRaisesRegex(ValueError,'fresh directory'):
                rootfs.restore(wrong,folder/'absent-library',folder)
            self.assertEqual(wrong.read_bytes(),b'unrecognized')

    def test_session_owns_both_notes_names(self):
        from xml.etree import ElementTree
        bus = ElementTree.parse(SRC/'session.conf')
        names = {e.get('own') for e in bus.findall('./policy/allow') if e.get('own')}
        self.assertTrue({'com.nokia.notes', 'com.nokia.Notes', 'com.nokia.calc',
                         'com.nokia.calendar', 'com.nokia.Calendar', 'com.nokia.clock',
                         'com.nokia.Calendar.Splashless', 'com.nokia.Calendar.Backup',
                         'com.nokia.clock.Backup',
                         'org.maliit.server', 'com.nokia.MServiceFw'} <= names)
        self.assertNotIn('*', names)
        self.assertEqual([e.text for e in bus.findall('./listen')], ['unix:path=/tmp/bus'])

    def test_gles_wire(self):
        self.run_c_units(('gles_wire',))

    def test_local_c(self):
        self.run_c_units(('invoker','battery','heartbeat','time_device','display','recovery',
                         'ams641rw', 'startup', 'capture_stream', 'card_wire',
                         'frame_map', 'render_cores', 'phone_threads', 'diagnostic_log', 'session_exit', 'xsession'))

    def test_governor_abi(self):
        self.run_c_units(('launch_metrics', 'boost', 'uclamp', 'render_hint'), bridge=True)

    def test_touch_abi(self):
        self.run_c_units(('touch', 'contacts', 'mtev', 'lock_state'), bridge=True)

    def run_c_units(self, units, *, bridge=False):
        with tempfile.TemporaryDirectory() as tmp:
            libs = [toolchain.rust_library(Path(tmp), 'scanout', target=None)] if bridge else []
            for unit in units:
                exe = Path(tmp)/unit
                subprocess.run(['cc','-std=c11','-O2','-Wall','-Wextra','-Werror',
                                *(['-pthread'] if unit == 'rotation' else []),
                                SRC/'tests'/(unit+'.c'), *libs, '-o',exe], check=True)
                subprocess.run([exe], check=True, cwd=tmp)

    def test_scanout_pages(self):
        self.run_c_units(('presentation', 'page_flip', 'bilinear', 'rotation'), bridge=True)

    def test_scanout_model(self):
        self.run_bridge_model('--skip', 'input::')

    def test_booster_adapters(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ('position', 'gallery'):
                exe = Path(tmp)/name
                subprocess.run([toolchain.rustc(), '--edition=2024', '--test', '-Dwarnings',
                                SRC/(name+'.rs'), '-o', exe], check=True)
                subprocess.run([exe], check=True)

    def test_touch_model(self):
        self.run_bridge_model('input::')

    def run_bridge_model(self, *filters):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'model'
            subprocess.run([toolchain.rustc(), '--edition=2024', '--test', '-Dwarnings', '-Copt-level=1',
                            SRC/'scanout/lib.rs', '-o', exe], check=True)
            subprocess.run([exe, *filters], check=True)

    def test_async_scanout(self):
        self.run_scanout([[]])

    def test_linux739_scanout(self):
        ram = ['-DFAJITA_LINUX_739=1']
        self.run_scanout([ram, ram + ['-DDIRECT_SCANOUT=1'], ram + ['-DDESKTOP_CHECK=1'],
                          ram + ['-DSETTINGS_CHECK=1', '-DWITH_BILINEAR=1'],
                          ram + ['-DMOTION_CHECK=1', '-DWITH_MCOMPOSITOR=1']])

    def run_scanout(self, configurations):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'scanout'
            lib = toolchain.rust_library(Path(tmp), 'scanout', target=None)
            for flags in configurations:
                subprocess.run(['cc', '-std=c11', '-O2', '-pthread', '-Wall', '-Wextra', '-Werror',
                                *flags, SRC/'tests/scanout.c', lib, '-o', exe], check=True)
                if '-DMOTION_CHECK=1' in flags:
                    report = subprocess.check_output([exe, 'fade-window'], cwd=tmp, text=True, timeout=10)
                    events = [line.split()[1] for line in report.splitlines() if line.startswith('WM ')]
                    self.assertEqual(events, [
                        'fade_page=1',
                        'fade_page=2',
                        'fade_page=3',
                        'shown=clock',
                    ])
                    continue
                if '-DSETTINGS_CHECK=1' in flags:
                    report = subprocess.check_output([exe, 'sheet'], cwd=tmp, text=True, timeout=10)
                    pages = [line.split()[-1] for line in report.splitlines() if line.startswith('WM sheet=')]
                    self.assertEqual(pages, ['ok=1', 'ok=0'])
                    continue
                modes = ['ok', 'cpu', 'timeout', 'mismatch', 'checked', 'submit', 'write', 'read', 'acquire',
                         'recover-read', 'submit-pending', 'submit-after-write-failure']
                if '-DDIRECT_SCANOUT=1' in flags:
                    modes.append('input')
                if '-DDESKTOP_CHECK=1' in flags:
                    modes.append('observe')
                for mode in modes:
                    with self.subTest(flags=flags, mode=mode):
                        subprocess.run([exe, mode], check=True, cwd=tmp, stdout=subprocess.PIPE, timeout=10)

    def test_safe_input_lock(self):
        lock = json.loads((SRC/'inputs.json').read_bytes())
        self.assertRegex(lock['retail_rootfs'], '^[a-f0-9]{64}$')
        self.assertTrue({'kernel.apk','musl.apk','x11pkg/xvfb.apk'} <= lock['packages'].keys())
        for name, meta in lock['packages'].items():
            self.assertTrue(image.valid_name(name))
            self.assertTrue(image.valid_name(meta['source']))
            self.assertRegex(meta['sha256'], '^[a-f0-9]{64}$')
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp)/'kernel.apk'
            f.write_bytes(b'wrong')
            with self.assertRaisesRegex(ValueError, 'checksum'):
                packages.payload(f,lock['packages']['kernel.apk'])

    def test_pinned_kernel(self):
        t = image.Tree()
        lock = {'vmlinuz':image.sha(b'kernel'), 'dtb':image.sha(b'dtb'),
                'modules':{'driver.ko':image.sha(b'driver')}}
        with self.assertRaisesRegex(ValueError, 'unexpected modules'):
            packages.verify_payload(t, lock, b'kernel', b'dtb', False)
        t.file('driver.ko', b'driver')
        packages.verify_payload(t, lock, b'kernel', b'dtb', False)
        for k, d, power in ((b'kernel',b'dtb',True), (b'bad',b'dtb',False), (b'kernel',b'bad',False)):
            with self.assertRaises(ValueError):
                packages.verify_payload(t, lock, k, d, power)
        t.rows['driver.ko'] = image.Entry(0o100600,b'changed')
        with self.assertRaisesRegex(ValueError, 'changed kernel module'):
            packages.verify_payload(t, lock, b'kernel', b'dtb', False)
        t.file('other.ko', b'other')
        with self.assertRaisesRegex(ValueError, 'unexpected modules'):
            packages.verify_payload(t, lock, b'kernel', b'dtb', False)

    def test_archive_paths_and_aliases(self):
        t = image.Tree()
        for name in ('', '../init', 'bin/../init', 'x//y', '/dev/sda', 'bad\0name',
                     'ignored\nnext', 'bad/', 'TRAILER!!!', 'lib/./a'):
            with self.assertRaises(ValueError):
                t.file(name, b'')
        t.file('bin/app', b'sample', 0o755)
        t.link('bin/alias','/bin/app')
        self.assertEqual(t.resolve('bin/alias'), b'sample')
        with self.assertRaises(ValueError):
            t.file('bin/app', b'changed')
        with self.assertRaises(ValueError):
            t.file('bin/alias/child', b'')
        with self.assertRaises(ValueError):
            t.link('symbol','/../host')
        archive = t.pack()
        self.assertEqual(t.rows, image.unpack(archive))
        for bad in (archive[:-501], archive[:-1]+b'1', archive.replace(b'bin/app',b'../init'),
                    archive.replace(b'070701',b'0707010',1),archive.replace(b'bin/app',b'bin/../')):
            with self.assertRaises(ValueError):
                image.unpack(bad)
        t.link('circle','/circle')
        with self.assertRaises(ValueError):
            t.pack()

    def test_mode_separation(self):
        rid = 'HT60000000000'
        usb = 'HT6FEED000111'
        t = image.Tree()
        t.file('init',rid.encode()+b' --interactive')
        t.file('bin/xbridge',b'local only')
        build.verify_mode(t,rid,None,False)
        with self.assertRaises(ValueError):
            build.verify_mode(t,rid,usb,False)
        with self.assertRaises(ValueError):
            build.verify_mode(t,rid,None,True)
        t.rows['bin/xbridge'] = image.Entry(0o100755,b'REPLAY')
        with self.assertRaises(ValueError):
            build.verify_mode(t,rid,None,False)

    def test_panel_status_is_interactive_without_capture_or_replay(self):
        rid, usb = 'HT60000000000', 'HT60123456789'
        init = (rid+' '+usb+' --interactive usb_gadget PANEL_REPORT phase=').encode()
        t = image.Tree()
        t.file('init', init)
        t.file('bin/xbridge', b'PRESENT updates=')
        build.verify_mode(t,rid,usb,False,True)
        for device,panel in ((None,True), (usb,False), (None,False), (rid+'F',True)):
            with self.assertRaises(ValueError):
                build.verify_mode(t,rid,device,False,panel)
        for key,extra in [('init', b'--automatic'), ('init', b'---PNG '),
                          ('init', b'/tmp/screen'), ('bin/xbridge', b'/tmp/screen'),
                          ('bin/xbridge', b'REPLAY')]:
            original = t.rows[key]
            t.rows[key] = image.Entry(0o100755,original.data+extra)
            with self.assertRaises(ValueError):
                build.verify_mode(t,rid,usb,False,True)
            t.rows[key] = original
        t.file('bin/notes-read',b'not allowed')
        with self.assertRaises(ValueError):
            build.verify_mode(t,rid,usb,False,True)

    def test_display_recovery_requires_brightness_repaint_and_complete_cycles(self):
        start = ('WAKE_KEY available=1\nPRESENT updates=1 contacts=0\n'
                 'BRIGHTNESS phase=first target=480 status=0 age=370\n'
                 'REFRESH phase=first updates=2 content=0\n'
                 'BRIGHTNESS phase=settled target=512 status=0 age=1950\n'
                 'REFRESH phase=settled updates=5 content=1\n')
        def wake(k,age,frame):
            return (f'WAKE_REQUEST n={k} age={age}\n'
                    'DISPLAY_REWAKE down=0 off=1 up=0 on=1 elapsed=1310\n'
                    f'BRIGHTNESS phase=manual target=512 status=0 age={age+1315}\n'
                    f'REFRESH phase=manual updates={frame} content=1\n')
        end = 'END status=0 updates=60 touch=0 swipes=0 cancelled=0 errors=0\n'
        for total in range(5):
            record = start+''.join(wake(i, i*7000, i*10) for i in range(1,total+1))+end
            if total < 4:
                self.assertEqual(verify.check_recovery(record,60),total)
            else:
                with self.assertRaises(ValueError):
                    verify.check_recovery(record,60)
        record = start+wake(1,7000,8)+wake(2,14000,10)+end
        for bad in (('available=1','available=0'),('target=480','target=0'),
                    ('age=370','age=100'),('age=1950','age=1750'),('status=0 age','status=5 age'),
                    ('content=1','content=0'),('off=1','off=0'),('on=1','on=0'),('up=0','up=1'),
                    ('n=2','n=4'),('age=14000','age=8400'),('elapsed=1310','elapsed=60'),
                    ('updates=10','updates=8'),('updates=10','updates=77'),('WAKE_REQUEST','OMIT'),
                    ('DISPLAY_REWAKE','DISPLAY_CYCLE'),('REFRESH phase=manual','MISSING'),
                    ('END ', 'WAKE_KEY lost\nEND ')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify.check_recovery(record.replace(*bad),60)

    def test_recommit_preserves_power_and_requires_both_repaints(self):
        record = ('WAKE_KEY available=1\nPRESENT updates=1 contacts=0\n'
                  'BRIGHTNESS phase=first target=480 status=0 age=370\n'
                  'REFRESH phase=first updates=2 content=0\n'
                  'BRIGHTNESS phase=settled target=512 status=0 age=1950\n'
                  'REFRESH phase=settled updates=5 content=1\n'
                  'WAKE_REQUEST n=1 age=3070\nDISPLAY_COMMIT status=0 age=3090\n'
                  'BRIGHTNESS phase=manual target=480 status=0 age=3093\n'
                  'REFRESH phase=manual updates=8 content=1\n'
                  'BRIGHTNESS phase=restored target=512 status=0 age=3543\n'
                  'REFRESH phase=restored updates=9 content=1\n'
                  'END status=0 updates=12 touch=0 swipes=0 cancelled=0 errors=0\n')
        self.assertEqual(verify.check_recovery(record,12,recommit=True),1)
        auto = record.split('WAKE_REQUEST')[0].split('\n', 1)[1]
        self.assertEqual(verify.check_recovery(auto+'END status=0\n', 12, desktop=True), 0)
        for bad in (record, record.split('\n', 1)[1], 'WAKE_KEY available=1\n'+auto+'END status=0\n'):
            with self.assertRaises(ValueError):
                verify.check_recovery(bad, 12, desktop=True)
        with self.assertRaises(ValueError):
            verify.check_recovery(record,12)
        for bad in (('DISPLAY_COMMIT','DISPLAY_REWAKE'),('COMMIT status=0','COMMIT status=5'),
                    ('age=3090','age=3069'),('age=3543','age=3542'),
                    ('restored target=512','restored target=480'),('updates=9','updates=8'),
                    ('REFRESH phase=restored','DISPLAY_REWAKE down=0 off=1 up=0 on=1 elapsed=995\n'
                                              'REFRESH phase=restored')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify.check_recovery(record.replace(*bad),12,recommit=True)

    def test_panel_cycle_needs_both_transitions_before_ui(self):
        prefix='fb0=1080,2340\ndisplay=msmdrmfb\n'
        cycle='DISPLAY_CYCLE down=0 off=1 up=0 on=1 elapsed=995\n'
        suffix='DEVICES_SAMPLED\nDISPLAY stride=4352 view=1080x1922 y=209\n'
        verify.check_display_cycle(prefix+cycle+suffix)
        for bad in ('', cycle*2, cycle.replace('off=1','off=0'), cycle.replace('on=1','on=0'),
                    cycle.replace('down=0','down=22'), cycle.replace('up=0','up=6'),
                    cycle.replace('995','9'), 'DISPLAY_SYS card0-DSI-1/dpms=On\n'):
            with self.assertRaises(ValueError):
                verify.check_display_cycle(prefix+bad+suffix)
        with self.assertRaises(ValueError):
            verify.check_display_cycle(prefix+suffix+cycle)

    def test_monitored_power_is_opt_in(self):
        usb = 'HT6FEED000111'
        self.assertEqual(build.power_flags(None, False, False, 9), [])
        self.assertIn('-DCHARGE_TARGET=20', build.power_flags(usb, True, True, 20))
        for opts in ((None, True, True, 20), (None, True, False, 9), (usb, False, True, 9),
                     (usb, True, False, 20), (usb, True, True, 8), (usb, True, True, 41),
                     (usb, True, True, 9.5)):
            with self.assertRaises(ValueError):
                build.power_flags(*opts)

    def test_compiler_input_ids(self):
        for token in ('HT6abcdef8912','HT6123','HT6F123400000 ','hello', 'HT6A0000000"0'):
            with self.assertRaises(build.argparse.ArgumentTypeError):
                build.checked_id(token)
        self.assertEqual(build.checked_id('HT63BCDEF0001'),'HT63BCDEF0001')

    def test_clock_header_only(self):
        raw = (image.MAGIC.ljust(64, b'\0') + image.CMDLINE.ljust(512, b'\0')
               + b'\xaa' * image.PAGE)
        live = clock_image.stamp(raw, 1797033600)
        self.assertEqual(len(raw), len(live))
        self.assertEqual(live[:64]+live[576:], raw[:64]+raw[576:])
        self.assertEqual(live[64:576].rstrip(b'\0'), image.CMDLINE+b' HARMATTAN_UTC=1797033600')
        for blob, utc in ((raw, 0), (raw, 2147483648), (live, 1797033600),
                          (raw, '1234567890'), (raw[1:], 1797033600)):
            with self.assertRaises(ValueError):
                clock_image.stamp(blob, utc)

    @unittest.skipUnless(shutil.which('xz'), 'optional xz command unavailable')
    def test_parallel_xz_multiblock(self):
        from unittest.mock import patch
        from shared import host_resources
        source = b'ARMd' * (6 * 1024 * 1024) + b'end of archive'
        with patch.dict(os.environ, XZ_DEFAULTS='--format=raw', XZ_OPT='--check=none'), \
                patch.object(host_resources, 'detect', return_value=host_resources.Host(12, 32 << 30)):
            packed = image.parallel_ramdisk(source)
        with patch.object(host_resources, 'detect', return_value=host_resources.Host(1, 3 << 30)), \
                patch.object(subprocess, 'run', wraps=subprocess.run) as run:
            self.assertEqual(image.parallel_ramdisk(source), packed)
            self.assertIn('--threads=2', run.call_args.args[0])
        self.assertEqual(image.decompress_ramdisk(packed, 'xz'), source)
        # The index starts with indicator zero and the VLI block count.
        index_size = (struct.unpack_from('<I', packed, len(packed)-8)[0] + 1) * 4
        index = len(packed) - 12 - index_size
        self.assertEqual(packed[index:index+2], b'\x00\x02')
        with patch.object(shutil, 'which', return_value=None):
            with self.assertRaisesRegex(ValueError, 'needs the xz command'):
                image.parallel_ramdisk(b'x')

    def test_boot_geometry(self):
        t = image.Tree()
        t.file('init',b'entry',0o755)
        # Minimal DT fixture, independent of any real phone or firmware.
        fields = {'model':b'OnePlus 6T\0','compatible':b'oneplus,fajita\0',
                  'qcom,board-id':struct.pack('>4I',8,0,18801,41)}
        names, props = b'', struct.pack('>II',1,0)
        for name, value in fields.items():
            props += struct.pack('>III',3,len(value),len(names))+image.padded(value,4)
            names += name.encode()+b'\0'
        props += struct.pack('>II',2,9)
        dtb = struct.pack('>IIII',0xd00dfeed,16+len(props)+len(names),16,16+len(props))+props+names
        k = gzip.compress(bytes(56)+b'ARMd'+bytes(128))
        out = image.build(t,k,dtb)
        image.verify(out,k+dtb,t)
        packed = image.build(t,k,dtb,'xz')
        with self.assertRaisesRegex(ValueError, 'requires an XZ image'):
            image.build(t, k, dtb, 'gzip', parallel_xz=True)
        if shutil.which('xz'):
            fast = image.build(t, k, dtb, 'xz', parallel_xz=True)
            image.verify(fast, k+dtb, t)
        self.assertNotEqual(out, packed)
        image.verify(packed,k+dtb,t)
        from unittest.mock import patch
        with patch.object(image, 'decompress_ramdisk', wraps=image.decompress_ramdisk) as decode:
            self.assertEqual(image.verified_tree(packed, k+dtb, 'xz').rows, t.rows)
            decode.assert_called_once()
        # An independent listing must account for each entry exactly once,
        # and a failed tool cannot validate even a complete-looking list.
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, PATH=tmp):
            tool = Path(tmp)/'cpio'
            tool.write_text('#!/bin/sh\n/bin/cat >/dev/null\necho init\necho init\n')
            tool.chmod(0o700)
            with self.assertRaisesRegex(ValueError, 'cpio listing differs'):
                image.verify(packed, k+dtb, t)
            tool.write_text('#!/bin/sh\n/bin/cat >/dev/null\necho init\necho truncated >&2\nexit 1\n')
            with self.assertRaises(subprocess.CalledProcessError) as failed:
                image.verify(packed, k+dtb, t)
            self.assertEqual(failed.exception.stderr, b'truncated\n')
        with self.assertRaisesRegex(ValueError, 'compression mismatch'):
            image.verified_tree(packed, k+dtb, 'gzip')
        with self.assertRaisesRegex(ValueError, 'contents changed'):
            image.verify(out, k+dtb, image.Tree())
        size = struct.unpack_from('<I', packed, 16)[0]
        stream = packed[8192:8192+size]
        self.assertEqual(image.decompress_ramdisk(stream, 'xz'), t.pack())
        for bad in [stream[:-1], stream+b'x', stream*2]:
            with self.assertRaises(ValueError):
                image.decompress_ramdisk(bad, 'xz')
        with self.assertRaises(ValueError):
            image.decompress_ramdisk(stream, 'gzip')
        with self.assertRaises(ValueError):
            image.build(t,k,dtb,'zstd')
        gz = gzip.compress(t.pack(), mtime=0)
        self.assertEqual(image.decompress_ramdisk(gz), t.pack())
        for bad in (gz+b'0', gz[:-1], gz+gz, b'\x28\xb5\x2f\xfd'):
            with self.assertRaises(ValueError):
                image.decompress_ramdisk(bad)
        with self.assertRaises(ValueError):
            image.build(t,k,dtb,'unknown')
        for where in (0,12,16,36,64,577,1012,4096,8202,len(out)-1):
            b=bytearray(out)
            b[where]^=1
            with self.assertRaises(ValueError):
                image.verify(bytes(b),k+dtb,t)
        for wrong in (dtb.replace(b'6T',b'6X'),dtb.replace(b'fajita',b'xxxxxx'), dtb[:-1]):
            with self.assertRaises(ValueError):
                image.build(t,k,wrong)


def chunk(kind,payload):
    return (struct.pack('>I',len(payload))+kind+payload
            +struct.pack('>I',zlib.crc32(kind+payload)))


def packet(raw):
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',1080,2340,8,2,0,0,0))
            +chunk(b'IDAT',zlib.compress(raw,1))+chunk(b'IEND',b''))


class Transport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = bytes(3241*209)+(b'\0'+b'\x29\x55\xb3'*1080)*1922+bytes(3241*209)
        cls.data = packet(cls.raw)

    def test_inverse_and_bad_png(self):
        self.assertEqual(verify.reverse_rgb(self.data), b'\x29\x55\xb3'*480*854)
        for bad in (b'',self.data[:40],self.data[:-1],self.data+b'1',self.data[:40]+b'X'+self.data[41:],
                    packet(self.raw[:-1]),packet(self.raw+b'X'),packet(b'1'+self.raw[1:])):
            with self.assertRaises((ValueError,zlib.error)):
                receiver.decode(bad)
        for offset in (12, 209*3241+1, 210*3241+9):
            b=bytearray(self.raw)
            b[offset]^=1
            with self.assertRaises(ValueError):
                verify.reverse_rgb(packet(b))

    def test_density_mapping_requires_explicit_mode_and_checks_repeats(self):
        # A 1x read would merge each of these pairs. At 2x the extra
        # horizontal sample falls on column 4, the vertical one on row 3.
        raw = bytearray(self.raw)
        for x, y in ((0, 0), (4, 3), (5, 3), (4, 4), (5, 4), (1079, 1921)):
            raw[(209+y)*3241+1+3*x] = 13
        data = packet(raw)
        logical = bytearray(b'\x29\x55\xb3'*960*1708)
        for x, y in ((0, 0), (4, 3), (959, 1707)):
            logical[(960*y+x)*3] = 13
        self.assertEqual(verify.reverse_rgb(data, double=True), logical)
        with self.assertRaises(ValueError):
            verify.reverse_rgb(data)
        for x, y in ((4, 3), (5, 4), (0, -1)):
            bad = raw.copy()
            bad[(209+y)*3241+1+3*x] ^= 1
            with self.assertRaises(ValueError):
                verify.reverse_rgb(packet(bad), double=True)

    def test_readback_hash_matches_x11_words_for_all_channels(self):
        ramp = bytes(range(256))
        for rgb in (b'', b'\x12\x34\x56', b'\xff\0\0\0\xff\0\0\0\xff', ramp*3, ramp*27):
            h = 2166136261
            for r, g, b in struct.iter_unpack('BBB', rgb):
                h = ((h ^ (r<<16 | g<<8 | b))*16777619) & 0xffffffff
            self.assertEqual(verify.fnv32(rgb), f'{h:08x}')
            self.assertEqual(verify.fnv32(bytearray(rgb)), f'{h:08x}')
        for partial in (b'\0', b'\0\0', ramp):
            with self.assertRaisesRegex(ValueError, 'incomplete RGB'):
                verify.fnv32(partial)

    def test_panel_mapping_checks_each_channel_across_the_whole_viewport(self):
        from unittest.mock import patch
        for double, width, height in ((False, 480, 854), (True, 960, 1708)):
            # Generate the panel in the forward direction, pixel by pixel in
            # x. Encode the logical column in RG and the row in B.
            colors = [struct.pack('>HB', x, 0) for x in range(width)]
            logical = bytearray(b''.join(colors))
            panel = bytearray(b''.join(colors[(2*x+1)*width//2160] for x in range(1080)))
            expected = bytearray()
            raw = bytearray(self.raw)
            for y in range(height):
                logical[2::3] = bytes([y % 251])*width
                expected.extend(logical)
            last = []
            for row in range(1922):
                y = (2*row+1)*height//3844
                panel[2::3] = bytes([y % 251])*1080
                start = (209+row)*3241+1
                raw[start:start+3240] = panel
                if y == height-1:
                    last.append(start)
            with patch.object(verify, 'decode', return_value=raw):
                self.assertEqual(verify.reverse_rgb(b'', double=double), expected)
                # Columns 1075 and 1076 repeat at both densities. Change all
                # copies of the final row to isolate the horizontal check.
                for channel in range(3):
                    for start in last:
                        raw[start+1076*3+channel] ^= 1
                    with self.assertRaisesRegex(ValueError, 'unmatched panel pixel'):
                        verify.reverse_rgb(b'', double=double)
                    for start in last:
                        raw[start+1076*3+channel] ^= 1

    def test_segmented_and_stale(self):
        rid='HT6CC00114455'
        with tempfile.TemporaryDirectory() as tmp:
            c=receiver.Capture(rid,Path(tmp))
            msg=c.begin+c.head+b'OK\n'+c.end
            png=f'---PNG {rid} 12 {len(self.data)}---\n'.encode()+self.data
            data=msg.replace(rid.encode(),b'HT60011223344')+msg+png
            for offset in range(0,len(data),17):
                c.add(data[offset:offset+17])
            self.assertEqual(c.report,c.head+b'OK\n')
            self.assertEqual(c.files,{12:image.sha(self.data)})
            with self.assertRaises(ValueError):
                c.add(png)
            with self.assertRaises(ValueError):
                c.add(msg.replace(b'OK',b'!'))

    def test_truncated_report_cannot_absorb_a_new_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            capture = receiver.Capture('HT6CC00114455', Path(tmp))
            msg = capture.begin + capture.head + b'OK\n'
            capture.add(msg)
            with self.assertRaisesRegex(ValueError, 'nested diagnostic record'):
                capture.add(msg + capture.end)
            self.assertFalse(capture.report)
            private = receiver.CaptureError(ValueError('do not relay raw content'), capture)
            self.assertNotIn('raw content', str(private))
            self.assertIn('frames=0', str(private))
            crc = receiver.CaptureError(ValueError('bad CRC'), capture)
            self.assertIn('bad CRC', str(crc))

    def test_foreign_and_nested_ui_frames_never_publish(self):
        rid = 'HT6CC00114455'
        with tempfile.TemporaryDirectory() as tmp:
            capture = receiver.Capture(rid, Path(tmp), trace=True)
            ready = capture.head + b'PACK ready\n'
            record = capture.begin + ready + capture.end
            png = f'---PNG {rid} 0 {len(self.data)}---\n'.encode()
            trace = f'---TRACE {rid} 4---\n'.encode()
            stale = png.replace(rid.encode(), b'HT60011223344')
            capture.add(stale + self.data + record)
            self.assertEqual(capture.report, ready)
            self.assertFalse(capture.files)
            for forged in (png, trace, capture.begin):
                capture = receiver.Capture(rid, Path(tmp), trace=True)
                capture.add(record + capture.begin + ready + forged[:-1])
                with self.assertRaisesRegex(ValueError, 'nested diagnostic record'):
                    capture.add(forged[-1:] + capture.end)
                self.assertEqual(capture.report, ready)
            mismatch = trace.replace(rid.encode(), b'HT60011223344')
            with self.assertRaisesRegex(ValueError, 'unexpected UI trace'):
                receiver.Capture(rid, Path(tmp), trace=True).add(record + mismatch + bytes(4))
            with self.assertRaisesRegex(ValueError, 'bad CRC'):
                receiver.Capture(rid, Path(tmp)).add(png + self.data[:-1] + record)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_full_ui_report_cannot_fit_its_exit_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            rid = 'HT6CC00114455'
            capture = receiver.Capture(rid, out)
            report = (capture.head + b'PACK result=0\n').ljust(49147, b'x') + b'\n'
            capture.add(capture.begin + report + capture.end)
            self.assertEqual(capture.report, report)
            with self.assertRaisesRegex(ValueError, 'no room') as error:
                receiver.check_ui_report_space(capture.report, capture.report_limit)
            message = str(receiver.CaptureError(error.exception, capture))
            self.assertIn('VIEWER_EXIT', message)
            self.assertIn('report=49148', message)
            self.assertNotIn(rid, message)
            self.assertEqual(receiver.report_limit(False, ui=True), 65536)
            self.assertEqual(receiver.Capture(rid, out, ui=True).report_limit, 65536)
            self.assertTrue(receiver.wide_ui_report(dict(mode='ui-check')))
            self.assertTrue(receiver.wide_ui_report(dict(mode='ui-check', probe='wallpaper')))
            self.assertFalse(receiver.wide_ui_report(dict(mode='ui-check', desktop_check=True)))
            self.assertFalse(receiver.wide_ui_report(dict(mode='ui-check', probe='phone')))
            (out/'report.txt').write_bytes(report)
            meta = dict(run_id=rid, mode='ui-check', display_cycle=True)
            marker = b'VIEWER_EXIT=finished\n'
            (out/'report.txt').write_bytes(
                (capture.head + b'PACK result=0\n').ljust(65536 - len(marker), b'x'))
            with self.assertRaisesRegex(ValueError, 'no room'):
                verify.check_panel(meta, out)
            receiver.check_ui_report_space(report, receiver.report_limit(True))

    def test_only_offline_motion_also_has_space_for_the_swap_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            rid = 'HT6CC00114455'
            reader = receiver.Capture(rid, out, motion=True)
            report = reader.head.ljust(65534, b'x') + b'\n'
            wire = reader.begin + report + reader.end
            reader.add(wire)
            self.assertEqual(reader.report, report)
            self.assertEqual(reader.report_limit, 65536)
            with self.assertRaisesRegex(ValueError, 'no room'):
                receiver.check_ui_report_space(report, reader.report_limit)
            with self.assertRaisesRegex(ValueError, 'invalid report'):
                receiver.Capture(rid, out).add(wire)
            with self.assertRaisesRegex(ValueError, 'invalid report'):
                reader.add(reader.begin + report + b'\n' + reader.end)
            for args in (dict(panel=True), dict(threads=True), dict(performance_log=object())):
                with self.assertRaisesRegex(ValueError, 'motion stream'):
                    receiver.Capture(rid, out, motion=True, **args)

    def test_ui_report_reserves_the_trailing_nul(self):
        marker = b'VIEWER_EXIT=finished\n'
        for workload in (False, True):
            limit = receiver.report_limit(workload)
            report = b'\n' * (limit - len(marker))
            with self.assertRaisesRegex(ValueError, 'no room'):
                receiver.check_ui_report_space(report, limit)
            receiver.check_ui_report_space(report[:-1], limit)
            receiver.check_ui_report_space(report[:-1] + marker, limit)
            receiver.check_ui_report_space(report[:-10] + b'Early return: power key\n', limit)

    def test_panel_receiver_refuses_screenshots(self):
        rid = 'HT6CC00114455'
        with tempfile.TemporaryDirectory() as tmp:
            c = receiver.Capture(rid,Path(tmp),panel=True)
            c.add(c.begin+c.head+b'STATUS\n'+c.end)
            self.assertEqual(c.report,c.head+b'STATUS\n')
            with self.assertRaisesRegex(ValueError,'image in panel status'):
                c.add(f'---PNG {rid} 0 {len(self.data)}---\n'.encode()+self.data)
            self.assertEqual(list(Path(tmp).iterdir()),[])

    def test_panel_receiver_rejects_a_reused_image_with_an_old_clock(self):
        rid = 'HT6FF00112233'
        with tempfile.TemporaryDirectory() as tmp:
            lines = []
            c = receiver.Capture(rid,Path(tmp),panel=True,expected_utc=1800000000,
                                 progress=lines.append)
            msg=c.begin+c.head+b'CLOCK source=host sample=1800000000 realtime=1800000000\n'+c.end
            with self.assertRaisesRegex(ValueError,'boot time'):
                c.add(msg.replace(b'1800000000',b'1799999999'))
            self.assertEqual(lines,[])
            for i in range(0,len(msg),3):
                c.add(msg[i:i+3])
            c.add(msg)
            self.assertEqual(len(lines),2)
            self.assertIn('sample=1800000000',lines[1])

    def test_panel_reports_verify_driver_and_touch_separately_from_visibility(self):
        meta = dict(run_id='HT60000000123',mode='panel',display_cycle=True)
        sample = ('POWER bq27411-0 capacity=20 voltage_uV=3870000 current_uA=11000 '
                  'temp_dC=230 status=Charging\n')
        record = ('HARMATTAN-RAM '+meta['run_id']+'\n'
                  'OnePlus 6T | Linux 6.16.7-sdm845 aarch64 | page=4096\n'
                  'CORE=PASS\nSESSION_BUS=PASS\n'+sample+
                  'fb0=1080,2340\ndisplay=msmdrmfb\nPANEL_REPORT phase=boot uptime=7000\n'
                  'First prepare!\nDISPLAY_CYCLE down=0 off=1 up=0 on=1 elapsed=980\n'
                  'DEVICES_SAMPLED\nINPUT Synaptics S3706B\nDISPLAY stride=4352 view=1080x1922 y=209\n'
                  'PRESENT updates=1 contacts=0\nPANEL_REPORT phase=home uptime=17000\n'
                  'DISPLAY_SYS card0-DSI-1/enabled=enabled\nDISPLAY_SYS card0-DSI-1/status=connected\n'
                  'DISPLAY_SYS card0-DSI-1/dpms=On\nDISPLAY_SYS card0-DSI-1/modes=1080x2340\n'
                  'DISPLAY_SYS ae94000.dsi.0/actual_brightness=512\nDISPLAY_SYS ae94000.dsi.0/bl_power=0\n'
                  'DRM0 active=1\nFirst prepare!\nsamsung_s6e3fc2x01_disable\n'
                  'samsung_s6e3fc2x01_prepare\nDISPLAY_KERNEL [drm] *ERROR* test\n'
                  'CONTACT count=1 ready=1\nEND status=0 updates=30 touch=1 swipes=1 cancelled=0 errors=0\n'
                  'EXIT bridge=0\n'+sample+'VIEWER_EXIT=finished\n')
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out/'frames.json').write_text('{}\n')
            log = out/'report.txt'
            log.write_text(record)
            self.assertEqual(verify.check_panel(meta,out),dict(updates=30,contacts=1,swipes=1,
                                                              kernel_errors=['*ERROR* test']))
            for bad in (('disable\n','unconfirmed\n'), ('dpms=On','dpms=Off'),
                        ('active=1','active=0'), ('brightness=512','brightness=0'),
                        ('touch=1','touch=11'), ('status=0','status=7'), ('off=1','off=0'),
                        ('HT60000000123','HT60000000456'), ('PRESENT ','REPLAY ')):
                with self.subTest(bad=bad):
                    log.write_text(record.replace(*bad))
                    with self.assertRaises(ValueError):
                        verify.check_panel(meta,out)
            stopped = record.replace('CONTACT count=1 ready=1\n',
                                     'UI_TEST image=18 label=contact_reopened front=contacts\n'
                                     'UI_TEST failed=foreground\n').replace('touch=1', 'touch=0')
            log.write_text(stopped)
            with self.assertRaisesRegex(ValueError, r'failed \(foreground\) after frame 18 \(contact_reopened\)'):
                verify.check_panel(dict(meta, mode='ui-check', workload=True), out)
            log.write_text(record)
            (out/'frame-00.png').touch()
            with self.assertRaisesRegex(ValueError,'screenshots'):
                verify.check_panel(meta,out)

    def test_extended_captures_cross_the_c_python_boundary(self):
        rid = 'HT6BEAF100010'
        for motion, limit in ((False, receiver.FRAME_COUNT_LIMIT), (True, receiver.MOTION_FRAME_LIMIT)):
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                flags = ['-DMOTION_CHECK'] if motion else []
                exe = folder/'capture'
                subprocess.run(['cc',*flags,'-std=c11','-Wall','-Wextra','-Werror','-O2',
                                SRC/'tests'/'capture.c','-lz','-o',exe], check=True)
                limits = subprocess.check_output([exe], cwd=folder, text=True).split()
                self.assertEqual(list(map(int,limits)), [limit, receiver.FRAME_BYTES_LIMIT])
                c = receiver.Capture(rid,folder,motion=motion)
                def put(index, png):
                    c.add(f'---PNG {rid} {index} {len(png)}---\n'.encode()+png)
                for index in (0,24,limit-1):
                    put(index,(folder/f'screen{index}').read_bytes())
                    received = (folder/f'frame-{index:02}.png').read_bytes()
                    self.assertEqual(receiver.decode(received),self.raw)
                with self.assertRaises(ValueError):
                    put(limit,self.data)

    def test_interface_selection(self):
        body = ('+-o USB\n  "USB Product Name" = "Fajita Harmattan RAM"\n  '
                '"USB Serial Number" = "HT60000112233"\n  "idVendor" = 7531\n'
                '  "idProduct" = 260\n +-o CDC\n  "IOCalloutDevice" = "/dev/cu.usbmodem6"\n')
        self.assertEqual(list(receiver.ports(body,'HT60000112233')),['/dev/cu.usbmodem6'])
        self.assertFalse(list(receiver.ports(body,'HT61000112233')))
        for value in ('7531','260','Fajita','/dev/cu.usbmodem'):
            self.assertFalse(list(receiver.ports(body.replace(value,'other'),'HT60000112233')))

    def test_power_stop_is_not_gui_success(self):
        with self.assertRaises(ValueError):
            verify.check_run({'keyboard':True}, 'CORE=PASS\nSESSION_BUS=PASS\nEarly return: power guard\n', {})

    def test_low_or_missing_samples_are_rejected(self):
        meta = dict(wait_on_usb=True, kernel_power=True, charge_to=20)
        power = 'POWER bq27411-0 capacity={} voltage_uV=4000000 current_uA=1200000 temp_dC=270 status=Charging\n'
        text = (power.format(8)+'SUPPLY pmi8998-charger online=1 status=Charging health=Good x\n'
                'IDLE exit elapsed=720 permit=1\nSESSION_BUS=PASS\n'+power.format(20)+power.format(20))
        verify.check_power(meta, text)
        for before, after in [('online=1','online=0'),('permit=1','permit=0'),
                              ('capacity=20','capacity=19'),('temp_dC=270','temp_dC=420'),
                              ('current_uA=1200000','current_uA=-65000')]:
            with self.assertRaises(ValueError):
                verify.check_power(meta,text.replace(before,after))
        with self.assertRaises(ValueError):
            verify.check_power(meta,text[:-len(power.format(20))])

    def test_overlay_power_samples_bracket_both_transfers_and_home(self):
        power = 'POWER bq27411-0 capacity=20 voltage_uV=4000000 current_uA=1200000 temp_dC=270 status=Charging\n'
        start = 'boot\nCORE=PASS\n'
        middle = 'PACK ready\nPACK result=0\nSESSION_BUS=PASS\nMODE desktop=ready\n'
        valid = start+power+middle+power
        meta = dict(pr13_overlay={}, charge_to=20)
        verify.check_power(meta, valid)
        self.assertRaises(ValueError, verify.check_power, {}, valid)
        for text in (start+power+power+middle, start+middle+power+power,
                     valid.replace('temp_dC=270', 'temp_dC=420', 1),
                     valid.replace('capacity=20', 'capacity=19', 1),
                     valid.replace('PACK ready', 'missing'), valid+'POWER no valid battery reading\n',
                     valid+'POWER bq27411-0 broken\n'):
            with self.assertRaises(ValueError):
                verify.check_power(meta, text)

    def test_process_identity(self):
        meta = dict(process_owners=True, keyboard=True)
        rows = [('Calc','calc','libmeegotouchcore'), ('Notes','notes','libminputcontext'),
                ('Home','meegotouchhome','libmeegotouchhome'),
                ('IME','meego-im-uiserver','libmeego-keyboard')]
        text = ''.join(f'PROCESS {k} /usr/bin/{app} pid={i} QtGui=1 {lib}=1 emulation=0\n'
                       f'OWNER {k} pid={i} uid=1000 gid=1000\n'
                       for i,(k,app,lib) in enumerate(rows,100))
        verify.check_processes(meta,text)
        for before, after in [('pid=100','pid=101'),('uid=1000','uid=0'),('libminputcontext=1','libminputcontext=0'),
                              ('emulation=0','emulation=1'),('QtGui=1','QtGui=0'),('/usr/bin/notes','/usr/bin/notnotes')]:
            with self.assertRaises(ValueError):
                verify.check_processes(meta,text.replace(before,after))

    def test_keyboard_needs_focused_editor_visible_keys_and_real_targets(self):
        frames = {'editor':dict(window='aa', keys_dark=24000, keys_light=1000)}
        text = ('FRAME 7 editor role=notes id=aa fnv=0aa0a0a0\nEDITOR keyboard=bb\n'
                'IME_FOCUS active=aa children=0\nIME_REGION 0 536 480 318\n'
                'REPLAY onscreen P o r t\n')
        text += ''.join(f'REPLAY tap {x} 580\nTAP_TARGET bb mask=100 keyboard=bb\n'
                        for x in (456,408,168,216))
        text += 'FRAME 8 typed role=notes id=aa fnv=21212323\n'
        verify.check_typed(text,frames)
        for before,after in (('active=aa','active=bb'),('TARGET bb','TARGET aa'),
                             ('456 580','216 580'),('onscreen','undrawn probe'),
                             ('mask=100','mask=0'),('536 480','0 480')):
            with self.assertRaises(ValueError):
                verify.check_typed(text.replace(before,after,1),frames)
        frames['editor']['keys_dark'] = 0
        with self.assertRaises(ValueError):
            verify.check_typed(text,frames)

    def test_pinyin_requires_glyphs_regions_owner_and_every_tap(self):
        text = ('[OK] Set Chinese rc=0\n[OK] GConf locale rc=0\nzh\n'
                '[OK] GConf dates rc=0\nzh_CN\n[OK] Dual layout rc=0\n[OK] GConf Pinyin rc=0\n'
                '[libmeego-keyboard.so,en_gb.xml,libmeego-keyboard.so,zh_cn_pinyin.xml]\n'
                'PROCESS IME /usr/bin/meego-im-uiserver pid=209 QtGui=1\n'
                'PROCESS Pinyin /usr/bin/meego-im-uiserver pid=209 QtGui=1 libmeegosogou=1 emulation=0\n'
                'OWNER Pinyin pid=209 uid=1000 gid=1000\n'
                '[OK] Current layout rc=0\n[libmeego-keyboard.so,zh_cn_pinyin.xml]\n'
                'LAYER keyboard aa over notes\nEDITOR keyboard=aa\nIME_REGION 0 536 480 318\n'
                'WITHDRAW id=aa keyboard=1\nLAYER keyboard aa over notes\n'
                'IME_REGION 0 536 480 318\nLAYOUT swipe keyboard=aa\nIME_REGION 0 471 480 383\n'
                'REPLAY pinyin n i h a o\n')
        for x,y in [(336,736),(360,580),(288,654),(48,654),(408,580),(46,507)]:
            if y == 507:
                text += 'IME_REGION 0 471 480 383\n'
            text += f'REPLAY tap {x} {y}\nTAP_TARGET aa mask=100 keyboard=aa\n'
        text += 'FRAME 28 committed role=notes id=bb\n'
        frames = {k:dict(role='notes',window='bb',rgb=k)
                  for k in ('saved','notes_again','layout_en','layout_zh','candidates','committed','saved_zh')}
        for name, values in verify.GLYPHS.items():
            frames[name]['glyphs'] = values[-1]
        frames['exit_home'] = frames['home'] = dict(window='cc',rgb='home')
        verify.check_chinese(text, frames, 'rgb')
        for old, bad in (('209 uid=1000','209 uid=0'), ('libmeegosogou=1','libmeegosogou=0'),
                         ('id=aa keyboard=1','id=aa keyboard=0'), ('471 480 383','536 480 318'),
                         ('TARGET aa','TARGET bb'), ('tap 46 507','tap 360 580')):
            with self.assertRaises(ValueError):
                verify.check_chinese(text.replace(old,bad,1), frames, 'rgb')
        for name in verify.GLYPHS:
            damaged = frames|{name:frames[name]|dict(glyphs='missing')}
            with self.assertRaisesRegex(ValueError,'glyphs'):
                verify.check_chinese(text,damaged,'rgb')

    def test_calculator_restarts_even_if_the_server_reuses_a_window_number(self):
        home = dict(window='11', role='home', rgb='abc')
        calc = dict(window='22', role='calc', rgb=verify.FIVE)
        frames = dict(home=home, five=calc, closed=home, cycle_home=home, before_close=calc,
                      dropping=calc|dict(rgb='partial'), cold_calc=calc|dict(rgb=verify.ZERO))
        text = ('Launch /usr/bin/calc pid=204\nLaunch /usr/bin/calc pid=239\n'
                'REPLAY tap 297 100\nFRAME 1 zero role=calc id=22\n'
                'CYCLE original pid=204 id=22\nFRAME 32 dropping role=calc id=22\n'
                'CLOSE request id=22\nDISMISS calc id=22 dy=497\n'
                'FRAME 33 closed role=home id=11\nCYCLE launcher ready elapsed=5092\n'
                'CYCLE withdrawn=1 exited=1\nREPLAY tap 297 100\nTAP_TARGET 11 mask=100 keyboard=0\n'
                'FRAME 34 cold_calc role=calc id=22\nCYCLE reopened pid=239 id=22\n'
                'FRAME 35 cycle_home role=home id=11\nPROCESS Calc /usr/bin/calc pid=239 QtGui=1\n')
        verify.check_cycle(text, frames, 'rgb')
        for old, new in [('exited=1','exited=0'), ('withdrawn=1','withdrawn=0'),
                         ('pid=239','pid=204'), ('pid=204','pid=1'),
                         ('CLOSE request id=22','CLOSE request id=11'),
                         ('TAP_TARGET 11','TAP_TARGET 22'), ('CYCLE launcher ready','pending'),
                         ('DISMISS calc','DISMISS notes'), ('reopened pid=239','reopened pid=211'),
                         ('PROCESS Calc /usr/bin/calc pid=239','PROCESS Calc /usr/bin/calc pid=204')]:
            with self.assertRaises(ValueError):
                verify.check_cycle(text.replace(old,new), frames, 'rgb')
        for key, bad in [('cold_calc',calc), ('closed',calc), ('dropping',calc),
                         ('cycle_home',calc), ('before_close',home)]:
            with self.assertRaises(ValueError):
                verify.check_cycle(text, frames|{key:bad}, 'rgb')

    def test_app_card_activates_its_own_window(self):
        text = ('CARD calc id=12 xy=250,60 wh=216x368\nCARD tap source=calc\n'
                'REPLAY tap 358 244\nTAP_TARGET 11 mask=100 keyboard=0\n'
                'ACTIVE request id=12\nFRONT calc id=12\n')
        verify.check_card(text,'11','calc','12')
        for before,after in (('source=calc','source=notes'), ('358 244','40 244'),
                             ('216x368','216x900'),('TARGET 11','TARGET 12'),
                             ('ACTIVE request id=12','ACTIVE request id=21'),
                             ('FRONT calc','FRONT notes'),('id=12 xy','id=1a xy')):
            with self.assertRaises(ValueError):
                verify.check_card(text.replace(before,after,1),'11','calc','12')

    def test_status_requires_a_real_owner_and_drawable(self):
        text = ('CLOCK source=host sample=1797033600 realtime=1797033600\nSystem UI pid=350\n'
                'STATUS window=17 pixmap=aa size=864x72 depth=24\n'
                'STATUS window=17 pixmap=aa size=864x72 depth=24\n'
                '[OK] Status bar owner rc=0\n350\n[OK] Status bar pixmap rc=0\n170\n')
        f = {'home':{'ink':300}, 'final_home':{'ink':290}}
        verify.check_status(text, f)
        for old, bad in (('pid=350','pid=4'),('aa','ba'),('170\n','0\n'),
                         ('size=864x72','size=480x40'),('realtime=1797033600','realtime=0')):
            with self.assertRaises(ValueError):
                verify.check_status(text.replace(old,bad,1),f)
        f['final_home']['ink'] = 0
        with self.assertRaises(ValueError):
            verify.check_status(text,f)

    def test_clock_pixels_and_wakeup(self):
        text = ('System UI pid=567\nTIMER ready uid=1000\nWAIT pid=567 earliest=4 latest=5\n'
                'STATUS_INK row=1 left=403 right=392 extra=0\n'
                'WAKE pid=567 elapsed_ms=5001\n'
                'STATUS_INK row=1 left=421 right=376 extra=0\n')
        f = {'home':dict(clock='original',left=403,right=392),
             'final_home':dict(clock='later',left=421,right=376)}
        verify.check_clock(text,f,True)
        for old,new in (('right=392','right=0'),('left=421','left=403'),
                        ('uid=1000','uid=0'),('WAKE pid=567','WAKE pid=568')):
            with self.assertRaises(ValueError):
                verify.check_clock(text.replace(old,new),f,True)
        f['final_home']['clock'] = 'original'
        with self.assertRaises(ValueError):
            verify.check_clock(text,f,True)
        verify.check_clock(text,f,False)


if __name__ == '__main__':
    unittest.main()
