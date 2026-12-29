"""Offline PR1.3 inventory. Use tiny synthetic filesystems and no private inputs."""
import csv
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit_pr13 as audit


def file(data=b'a', mode=0o644):
    return audit.File(stat.S_IFREG | mode, len(data), audit.sha(data))


def link(target):
    return audit.File(stat.S_IFLNK | 0o777, len(target), audit.sha(target.encode()), target)


def read_rows(directory, name):
    with (directory/(name+'.tsv')).open() as stream:
        return list(csv.DictReader(stream, delimiter='\t'))


class InventoryTest(unittest.TestCase):
    def test_inode_walk_and_non_ascii_names(self):
        fs = Mock()
        fs.read.side_effect = ['/2/040755/0/0/.//\n/6/040755/0/0/系统 dir//\n',
                               '/6/040755/0/0/.//\n/7/100644/1/2/a b/4/\n/7/100644/1/2/hardlink/4/\n']
        rows = list(audit.walk(fs))
        self.assertEqual([p for p, _, _ in rows], ['系统 dir', '系统 dir/a b', '系统 dir/hardlink'])
        self.assertEqual([n for _, n, _ in rows], [6, 7, 7])
        self.assertEqual(rows[1][2].gid, 2)
        fs.read.assert_called_with('ls -p <6>')
        fs.read.side_effect = ['/2/040755/0/0/.//\n/2/040755/0/0/cycle//\n']
        with self.assertRaisesRegex(ValueError, 'repeated directory'):
            list(audit.walk(fs))
        fs.read.side_effect = ['']
        with self.assertRaisesRegex(ValueError, 'missing directory'):
            list(audit.walk(fs))

    def test_link_targets_are_not_host_paths(self):
        fs = Mock()
        fs.read.side_effect = ['Fast link dest: "abc"\n', 'EXTENTS:\n']
        items = {3: link('abc'), 4: link('../bin/foo')}
        with patch.object(audit, 'read_originals', return_value=[b'../bin/foo']) as read:
            audit.archive_links(fs, items)
            read.assert_called_once_with(fs.fs, [(4, 10)])
        self.assertEqual(items[4].digest, audit.sha(b'../bin/foo'))
        tree = {'bin/foo': file(), 'lib/abc': items[4], 'lib/alias': items[3],
                'loop': link('/loop'), 'dangling': link('/bin/sh')}
        self.assertEqual(audit.resolve(tree, 'lib/alias'), 'bin/foo')
        self.assertIsNone(audit.resolve(tree, 'loop'))
        self.assertIsNone(audit.resolve(tree, 'dangling'))

    def test_path_categories(self):
        self.assertEqual(audit.compare(None, None), '')
        self.assertEqual(audit.compare(None, file()), 'added')
        self.assertEqual(audit.compare(file(), None), 'absent')
        self.assertEqual(audit.compare(file(), link('/old')), 'type')
        self.assertEqual(audit.compare(link('a'), link('b')), 'changed')
        self.assertEqual(audit.compare(file(), file(b'b')), 'changed')
        self.assertEqual(audit.compare(file(), file(mode=0o755)), 'metadata')
        self.assertEqual(audit.compare(file(), file()), 'same')
        directory = audit.File(stat.S_IFDIR | 0o755)
        self.assertEqual(audit.compare(directory, audit.File(directory.mode, digest=audit.sha(b''))), 'same')
        self.assertEqual(audit.compare(directory, audit.File(directory.mode, uid=1)), 'metadata')

    def test_hardware_plan_rejects_truncation_and_escapes(self):
        wire = b'wire'
        plan = audit.hardware.descriptor(wire, [('lib/a b', b'hi')])
        records = list(audit.unpack_extension(plan, b'hi', wire))
        self.assertEqual((records[0][0], records[0][2]), ('lib/a b', b'hi'))
        for bad in (plan.replace(b'lib/', b'../'), plan.replace(b' 2 /', b' 1 /'),
                    plan.replace(b' 2 /', b' 5 /'), plan[1:]):
            with self.assertRaises(ValueError):
                list(audit.unpack_extension(bad, b'hi', wire))

    def test_job_chain_and_dynamic_launch(self):
        self.assertEqual(len(audit.review_queues()), 147)
        self.assertEqual(audit.job('start on A and B\nstop on C\nrespawn\nstart --no-wait xsession/p\n'
                                   '# start phantom\ninitctl emit --no-wait DONE'),
                         ['A and B', 'C', 'DONE', 'xsession/p', 'yes'])
        self.assertEqual(audit.job('/etc/init/xsession/load-launcher.sh 0 1 xsession first second')[3],
                         'xsession/first|xsession/second')
        self.assertEqual(audit.job('/etc/init/xsession/load-launcher.sh 0 1 apps `ls -1 /apps | sed x`')[3], '')

    def test_exact_activation_name_with_dos_line_endings(self):
        self.assertEqual(audit.values('Name[en]=alias\r\nName = test.name\r\nExec=/bin/run\r\n', 'Name'),
                         ['test.name'])
        self.assertEqual(audit.values('Name=\nExec=/bin/run\n', 'Name'), [])

    def test_independent_views_of_moved_elf_hidden_action_and_bus(self):
        table = 'usr/share/applications/'
        handler = table+'only.desktop'
        bus = 'usr/share/dbus-1/services/example.service'
        texts = {table+'defaults.list': 'x/a=only.desktop\nx/a=only.desktop\n',
                 table+'mimeinfo.cache': 'x/a=only.desktop;second.desktop;\n',
                 handler: 'NotShowIn=X-MeeGo;\nX-Maemo-Method=example.open\n',
                 bus: 'Name=test\nExec=/usr/bin/example\n',
                 'var/lib/dpkg/status': 'Package: sample\nStatus: install ok installed\nVersion: 1',
                 'var/lib/dpkg/info/sample.list': '/usr/bin/example\n/'+handler}
        retail = {key: file(text.encode()) for key, text in texts.items()}
        retail['usr/bin/example'] = file(mode=0o755)
        packed = {'bin/new': file(), table+'second.desktop': file(), 'lib/x': link('/lib/y'), 'lib/y': file()}
        data = {'etc/dbus-1/session.conf': '<busconfig><policy><allow own="test"/></policy></busconfig>',
                'etc/dbus-1/system.conf': '<busconfig/>'}
        names = {'bin/new': 'usr/bin/example'}
        images = {'first': (packed, names, data, {}), 'second': ({}, {}, data, {})}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            result = audit.inventory(out, retail, texts, {'usr/bin/example': ['x']}, 1, images)
            self.assertEqual(result['profiles']['first']['selected_off_path'], 1)
            self.assertEqual(result['associations']['defaults.list']['first']['no_target'], 1)
            self.assertEqual(result['associations']['mimeinfo.cache']['first']['no_target'], 0)
            self.assertEqual(result['profiles']['first']['packages']['partial'], 1)
            self.assertEqual(read_rows(out, 'needed')[0]['first'], 'lib/y')
            all_paths = {row['path']: row for row in read_rows(out, 'files')}
            self.assertEqual(all_paths['bin/new']['second'], '')
            self.assertEqual(all_paths['usr/bin/example']['first_dest'], 'bin/new')
            self.assertEqual(all_paths['usr/bin/example']['first'], 'absent')
            service, = read_rows(out, 'activation')
            self.assertEqual((service['first'], service['first_own']), ('', 'yes'))
            names['bin/new'] = handler
            with self.assertRaisesRegex(ValueError, 'original mismatch'):
                audit.inventory(out, retail, texts, {}, 1, images)


if __name__ == '__main__':
    unittest.main()
