"""Select original PR1.3 programs, their ARM32 imports and resources from read-only ext4."""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import hashlib
from pathlib import PurePosixPath
import os
import posixpath
import re
import stat
import subprocess

from tools.host.elf import elf_reports
from tools.host.checks import file_sha, require, sha
from tools.host.newc import valid_name


CHINESE_IME = 'usr/lib/meego-imengines/drivers/words/libmeegosogou.so'
CHINESE_IME_PIN = dict(size=3_980_208, sha256='f15332eab15490b2daf40d68795dc09c91e40f599564b891eb4cabe3e95b82b5')
CHINESE_FONT = 'usr/share/fonts/nokia/MHei18030C5.ttf'
CHINESE_FONT_SIZE = 1_887_456
CHINESE_FONT_SHA256 = '5514cb7f3c8b88419eca1a3de78aa06a07234182fd6705e622e8403967764fb5'


# PR1.3 clock.css explicitly names these Blanco images, independently of
# the desktop accent. Keep the original directory used by images.cache.
CLOCK_ACCENT = 'usr/share/themes/blanco/meegotouch/images/theme/color16/color16-meegotouch-'
CLOCK_IMAGES = {
    CLOCK_ACCENT+'button-background-pressed.png': '799e645526ec450d48b155bc1b374f116a385a6170137f03a37f70c4807fd9ee',
    CLOCK_ACCENT+'button-background-selected.png': '8eda61e8c3928e04643770e639b2563e5869e6211aa00fb91337c3d99e455ac3',
    CLOCK_ACCENT+'button-inverted-background-pressed.png':
        '144c5d2bba90f3800dfdfa2b5fece053c4b6b256e7f1b4ab00c85fe7a215a9e4',
    CLOCK_ACCENT+'sheet-button-accent-background.png':
        'f9b16b801058b4f7517ac424dbf9c59ba51c9f5373fab84b0f64bca5b31bd948',
    CLOCK_ACCENT+'sheet-button-accent-background-pressed.png':
        'ad3703e7d6b9785d7f3450f980852c21951ecf9a449955d41984e7c5b20dc243',
    CLOCK_ACCENT+'sheet-button-accent-background-disabled.png':
        '5eaa1caec3e7bc81c35e69ac0779be8dd6e81c9b48e563048877fc2d8c2f1030',
    CLOCK_ACCENT+'switch-on-inverted.png': '68a6862a68dae83c347893f8a5234d07060ff6e757b882a8298a51a0e9a80296',
    CLOCK_ACCENT+'textedit-background-selected.png':
        '6049664e34a81f823870068c18f19d07ffce654c2817b3d5859cf97512def0cf',
}


# PR1.3 video.css names this selected sheet-button state, but the image
# is absent from the original theme. The original MTheme falls back.
THEME_ABSENT = {
    'usr/share/themes/blanco/meegotouch/images/theme/color11/'
    'color11-meegotouch-sheet-button-accent-inverted-background-selected.png',
}


def accent_images(names, read):
    """Resolve explicit PR1.3 colour IDs independently of the active theme."""
    paths = set()
    root = 'usr/share/themes/blanco/meegotouch/images/theme/'
    for name in names:
        # Gallery also requests two button backgrounds directly from C++.
        if name == 'lib/libgallerycore.so.1' or (name.startswith('usr/share/themes/') and name.endswith('.css')):
            for image in re.findall(rb'\bcolor[0-9]+-meegotouch-[a-z0-9-]+', read(name)):
                stem = image.decode('ascii')
                paths.add(root+stem.partition('-')[0]+'/'+stem+'.png')
    return paths - THEME_ABSENT


def _chunks(stream, size):
    while size:
        data = stream.read(min(size, 256 * 1024))
        require(data, 'factory contents truncated')
        size -= len(data)
        yield data


def read_originals(rootfs, requests, *, hashes=False):
    """Read locked files by inode for a build or independently by path for verification."""
    commands = []
    for source, size in requests:
        require(type(size) is int and size >= 0, 'invalid original size')
        if type(source) is int:
            require(source > 0, 'invalid original inode')
            commands.append(f'cat <{source}>\n'.encode('ascii'))
        else:
            require(source.startswith('/') and valid_name(source[1:]), 'invalid original path')
            commands.append(f'cat "{source}"\n'.encode('ascii'))

    def receive(stream):
        # Close the read end on a malformed record so a full pipe cannot stall debugfs.
        with stream:
            result = []
            for command, (_, size) in zip(commands, requests, strict=True):
                echo = b'debugfs: '+command
                require(stream.read(len(echo)) == echo, 'factory contents out of order')
                chunks = _chunks(stream, size)
                if hashes:
                    digest = hashlib.sha256()
                    for block in chunks:
                        digest.update(block)
                    result.append(digest.hexdigest())
                else:
                    result.append(b''.join(chunks))
            require(not stream.read(1), 'trailing factory contents')
            return result

    # Drain stdout concurrently with the command input and stderr. Both pipes can
    # fill within one batch. Binary data may itself contain a command echo.
    debugfs = os.environ.get('HARMATTAN_DEBUGFS', 'debugfs')
    r, w = os.pipe()
    with os.fdopen(r, 'rb') as reader, ThreadPoolExecutor(max_workers=1) as pool:
        with os.fdopen(w, 'wb') as writer:
            output = pool.submit(receive, reader)
            proc = subprocess.run([debugfs, '-f', '-', rootfs], input=b''.join(commands),
                                  stdout=writer, stderr=subprocess.PIPE, timeout=180, check=True)
        # A failed lookup of an empty file can still have a successful exit status.
        require(re.fullmatch(rb'debugfs [0-9][^\r\n]*\n', proc.stderr), 'factory extraction failed')
        return output.result()


class Retail:
    def __init__(self, fs, expected):
        self.fs = fs.resolve()
        require(file_sha(self.fs) == expected, 'unexpected original rootfs SHA-256')
        self.index = {}
        self.origins = {}
        self.debugfs = os.environ.get('HARMATTAN_DEBUGFS', 'debugfs')
        self.pending = {}

    def prefetch(self, commands):
        """Read sibling directories or library links from the same locked volume."""
        commands = list(dict.fromkeys(commands))
        if len(commands) < 2:
            return
        data = ''.join(cmd+'\n' for cmd in commands).encode()
        raw = subprocess.check_output([self.debugfs, '-f', '-', self.fs], input=data, stderr=subprocess.PIPE)
        parts = re.split(r'^debugfs: (.+)\n', raw.decode('utf-8'), flags=re.M)
        # If this debugfs uses different delimiters, read singly as before.
        if not parts[0].strip() and parts[1::2] == commands:
            self.pending.update(zip(commands, parts[2::2], strict=True))

    def read(self, command):
        if command in self.pending:
            return self.pending.pop(command)
        return subprocess.check_output([self.debugfs, '-R', command, self.fs],
                                       stderr=subprocess.PIPE).decode('utf-8')

    @staticmethod
    def directory_command(directory):
        require(directory == '/' or valid_name(directory.lstrip('/')), directory)
        return f'ls -p "{directory}"'

    @lru_cache(maxsize=None)
    def listing(self, directory):
        result = {}
        for line in self.read(self.directory_command(directory)).splitlines():
            row = line.split('/')
            if len(row) >= 8 and row[5] not in ('.', '..', ''):
                result[row[5]] = int(row[1]), int(row[2], 8), int(row[6] or 0)
        return result

    def lookup(self, source):
        directory, name = posixpath.split(source)
        return self.listing(directory).get(name)

    @lru_cache(maxsize=None)
    def resolve(self, path):
        for _ in range(12):
            require(path.startswith('/') and valid_name(path[1:]), 'invalid source ' + path)
            item = self.lookup(path)
            require(item is not None, 'missing retail path ' + path)
            inode, mode, size = item
            if not stat.S_ISLNK(mode):
                require(stat.S_ISREG(mode), 'expected a regular file ' + path)
                return path, inode, size
            m = re.search(r'Fast link dest: "([^"]+)"', self.read(f'stat <{inode}>'))
            require(m is not None, 'cannot resolve ' + path)
            path = posixpath.normpath(posixpath.join(posixpath.dirname(path), m[1]))
        raise ValueError('symbolic link loop ' + path)

    def include(self, source, target=None, executable=False):
        path, inode, size = self.resolve(source)
        name = target or source[1:]
        require(valid_name(name), name)
        value = (path, inode, size, executable)
        require(name not in self.index or self.index[name] == value, 'duplicate destination ' + name)
        self.index[name] = value

    def subtree(self, directory, keep=lambda _: True, executable=False):
        entries = [(directory+'/'+name, mode) for name, (_, mode, _) in sorted(self.listing(directory).items())
                   if keep(name)]
        self.prefetch(self.directory_command(path) for path, mode in entries if stat.S_ISDIR(mode))
        for path, mode in entries:
            if stat.S_ISDIR(mode):
                self.subtree(path, executable=executable)
            elif stat.S_ISREG(mode):
                self.include(path, executable=executable)

    def extract(self, contents):
        # Only this install owns the payloads. Share aliases by inode, even when
        # later rounds add another path to a previously selected library.
        pending = {}
        for _, inode, size, _ in self.index.values():
            if inode not in contents:
                pending[inode] = size
        if pending:
            batch = sorted(pending.items())
            data = read_originals(self.fs, batch)
            contents.update((inode, blob) for (inode, _), blob in zip(batch, data, strict=True))

    def link_dependencies(self, contents):
        queue = {name for name, (_, _, _, executable) in self.index.items() if executable}
        done = set()
        while queue:
            self.extract(contents)
            files = {}
            for path in sorted(queue):
                src, ino, _, _ = self.index[path]
                done.add(path)
                data = contents[ino]
                if data.startswith(b'#!'):
                    # Original shell wrappers keep their execute bit without
                    # ELF dependency or architecture checks.
                    continue
                require(data[:6] == b'\x7fELF\x01\x01' and data[18:20] == b'\x28\0', src)
                files[path] = data
            targets = {}
            links = []
            for path, text in zip(files, elf_reports(files.values(), '-d'), strict=True):
                for name in re.findall(r'\(NEEDED\).*Shared library: \[([^\]]+)\]', text):
                    require('/' not in name and valid_name(name), name)
                    if 'lib/'+name in self.index or name in targets:
                        continue
                    for prefix in ('/lib/', '/usr/lib/'):
                        item = self.lookup(prefix+name)
                        if item:
                            targets[name] = prefix+name
                            if stat.S_ISLNK(item[1]):
                                links.append(f'stat <{item[0]}>')
                            break
                    else:
                        raise ValueError(f'{path} needs {name}')
            self.prefetch(links)
            for name, source in targets.items():
                self.include(source, 'lib/'+name, True)
            queue = {name for name, (_, _, _, ex) in self.index.items() if ex} - done

    def install(self, tree, *, late=(), omit_aliases=()):
        contents = {}
        self.link_dependencies(contents)
        self.extract(contents)
        # Keep the firmware caches intact. Some app-specific IDs are absent
        # from images.cache and the selected desktop colour directories.
        def read(name):
            return contents[self.index[name][1]]

        missing = accent_images(self.index, read) - self.index.keys()
        if missing:
            for path in sorted(missing):
                self.include('/'+path)
            self.extract(contents)
        aliases = {}
        for name, (source, inode, size, ex) in sorted(self.index.items()):
            data = contents[inode]
            require(len(data) == size, 'truncated ' + source)
            tree.file(name, data, 0o755 if ex else 0o644)
            self.origins[name] = dict(source=source, sha256=sha(data))
            # A library delivered later is resolved by its SONAME in /lib.
            # Do not leave dangling /usr aliases in the initial archive.
            # Some plugin paths are occupied by a loader that links the
            # unmodified original via its /lib SONAME.
            if name.startswith('lib/') and name not in late and name not in omit_aliases:
                aliases[source[1:]] = name
                if source.startswith('/usr/lib/'):
                    aliases['usr/'+name] = name
        for link, name in sorted(aliases.items()):
            if link not in tree.rows:
                tree.link(link, '/'+name)
        tree.link('usr/share/meegotouch/icu', '/usr/share/mlocale/icu')

    def programs(self, keyboard, system_ui=False, organiser=False, *, clock=False):
        for path in ('/bin/busybox', '/usr/bin/qdbus', '/usr/bin/meegotouchhome', '/usr/bin/invoker',
                     '/usr/bin/calc', '/usr/bin/notes', '/usr/bin/mservicemapper',
                     '/usr/lib/gconf2/gconfd-2',
                     '/usr/bin/gconftool-2', '/usr/lib/qt4/plugins/sqldrivers/libqsqlite.so',
                     '/usr/lib/qt4/plugins/imageformats/libqjpeg.so',
                     '/usr/lib/qt4/plugins/graphicssystems/libqmeegographicssystem.so',
                     '/usr/lib/qt4/plugins/graphicssystems/libqglgraphicssystem.so',
                     '/usr/lib/libgconf2/2/libgconfbackend-xml.so'):
            self.include(path, executable=True)
        self.include('/usr/bin/dbus-daemon', 'bin/dbus-daemon', True)
        for path in ('/lib/ld-linux.so.3', '/lib/libnss_files.so.2',
                     '/usr/lib/libQtSql.so.4', '/usr/lib/libQtDeclarative.so.4',
                     '/usr/lib/libQtScript.so.4', '/usr/lib/libQtXmlPatterns.so.4'):
            self.include(path, 'lib/'+PurePosixPath(path).name, True)
        if keyboard:
            for path in ('/usr/bin/meego-im-uiserver', '/usr/lib/meego-im-plugins/libmeego-keyboard.so',
                         '/usr/lib/qt4/plugins/inputmethods/libqimsw-multi.so',
                         '/usr/lib/qt4/plugins/inputmethods/libminputcontext.so'):
                self.include(path, executable=True)
        if system_ui:
            self.include('/usr/bin/sysuid', executable=True)
        if clock or organiser:
            self.include('/usr/bin/clock', executable=True)
        if organiser:
            for path in ('/usr/bin/organiser', '/usr/lib/maemo-meegotouch-services/libcom.nokia.Calendar.so'):
                self.include(path, executable=True)

    def chinese(self):
        self.include('/'+CHINESE_FONT)
        self.include('/'+CHINESE_IME, executable=True)
        self.subtree('/usr/share/l10n/meegotouch', lambda n: re.fullmatch(
            r'(common|essentials|home|notes|calendar|clock|date-time|region|synchronization|theme|'
            r'virtual-keyboard|chinese-input|text-input-settings|notification|status|volume)_zh\.qm', n))

    def power_context(self):
        self.include('/usr/bin/update-contextkit-providers', executable=True)
        self.include('/usr/share/contextkit/core.context')
        self.include('/usr/share/contextkit/types/core.types')
        for name in ('libcontextprovider.so.0','libcontextsubscriber.so.0'):
            self.include('/usr/lib/'+name, 'lib/'+name, True)

    def resources(self, keyboard, system_ui=False, organiser=False, *, clock=False, calendar_override=False):
        modules = {'calc', 'notes', 'meegotouchhome', 'liborganiser', 'libcolorpicker',
                   'libdatepicker2', 'libtimepicker', 'organiser', 'locale', 'constants.ini',
                   'images.cache', 'icons.cache', 'ids.txt', 'font-preloading.conf'}
        if keyboard:
            modules.update(('libmeego-keyboard', 'meego-im-uiserver'))
            self.subtree('/usr/share/meegotouch/virtual-keyboard')
            self.subtree('/etc/meego-input-method-configuration')
            self.subtree('/usr/share/meegotouch/imtoolbars')
        if system_ui:
            modules.add('sysuid')
            self.subtree('/usr/share/meegotouch/notifications/eventtypes')
            self.include('/usr/share/themes/base/meegotouch/icons/icon-m-content-push-notification.svg')
            for name in ('notification-low-memory', 'notification-temperature', 'service-facebook-event',
                         'service-facebook-message', 'service-facebook-notification', 'service-facebook-request',
                         'service-twitter-mention', 'service-twitter-message'):
                self.include('/usr/share/themes/blanco/meegotouch/icons/icon-m-'+name+'.png')
            self.subtree('/usr/share/themes/blanco/meegotouch/images/meegotouch-status-menu')
            self.subtree('/usr/share/l10n/meegotouch', lambda n: re.fullmatch(
                r'(notification|clock|volume|status)(_en(_US)?)?\.qm', n))
        if clock or organiser:
            modules.update(('clock', 'libclockwidgets', 'libclockalarm'))
            self.include('/usr/share/gconf/schemas/clock.schemas')
            for path in CLOCK_IMAGES:
                self.include('/'+path)
        if organiser:
            modules.update(('liblocationpicker', 'libcalendarsettings', 'libCalendarReminder', 'synchronization'))
            self.subtree('/usr/share/themes/blanco/meegotouch/images/accounts-ui',
                         lambda s: s.startswith('meegotouch-accounts-') and 'background' in s)
            self.subtree('/usr/share/themes/blanco/meegotouch/images/synchronization-ui')
            self.include('/usr/lib/maemo-meegotouch-services/com.nokia.Calendar.xml')
        if clock or organiser:
            apps = ('clock', 'calendar') if organiser else ('clock',)
            for app in apps:
                original = 'etc/calendar.desktop' if app == 'calendar' and calendar_override else None
                self.include('/usr/share/applications/'+app+'.desktop', original)
                self.include('/usr/share/dbus-1/services/com.nokia.'+app+'.service')
                self.subtree('/usr/share/themes/blanco/meegotouch/images/'+app)
            splashes = tuple('meegotouch-'+app+'-' for app in apps)
            icons = ('icon-l-clock', 'icon-m-clock', 'icon-m-alarm')
            if organiser:
                icons += ('icon-l-calendar', 'icon-s-calendar')
            self.subtree('/usr/share/themes/blanco/meegotouch/images/splash', lambda s: s.startswith(splashes))
            self.subtree('/usr/share/themes/blanco/meegotouch/icons', lambda s: s.startswith(icons))
        for theme in ('base', 'blanco'):
            root = '/usr/share/themes/'+theme
            self.include(root+'/index.theme')
            self.subtree(root+'/meegotouch', lambda n: n.startswith('libmeegotouch') or n in modules)
        self.subtree('/usr/share/themes/base/meegotouch/images')
        blanco = '/usr/share/themes/blanco/meegotouch/'
        for name in ('default-application', 'downloading', 'error', 'folder', 'folder-empty',
                     'installing', 'meegotouchtheme-blanco'):
            self.include(blanco+'icons/icon-l-'+name+'.png')
        self.subtree(blanco+'images', lambda s: s in ('calc', 'backgrounds', 'notes', 'meegotouch-home',
                                                     'empty-state-background', 'datepicker'))
        accents = {'basement', 'color2', 'color19'}
        if clock or organiser:
            accents.add('color14')
        self.subtree(blanco+'images/theme', lambda s: s in accents)
        self.subtree(blanco+'images/splash', lambda s: s.startswith(('meegotouch-notes-',
                                                                    'meegotouch-calculator-')))
        self.subtree(blanco+'icons', lambda n: n.endswith('.png') and n.startswith((
            'icon-m-toolbar-', 'icon-m-common-', 'icon-m-telephony-', 'icon-m-framework-',
            'icon-s-unselected-page', 'icon-s-selected-page', 'icon-s-current-page',
            'icon-m-notification-sim-services', 'icon-l-calculator', 'icon-l-notes', 'icon-s-status-',
            'icon-m-input-', 'icon-m-home', 'icon-s-home', 'icon-m-content-', 'icon-s-common',
            'icon-m-status-', 'icon-m-energy-management-battery', 'icon-s-framework',
            'icon-m-calendar', 'icon-m-notes', 'icon-m-text',
            'icon-m-keyboard', 'icon-s-input', 'icon-m-editor', 'icon-m-empty', 'icon-l-empty')))
        self.subtree('/usr/share/l10n/meegotouch', lambda n: re.fullmatch(
            r'(essentials|common|libmeegotouch|meegotouch|theme|locale|qt|numbers|region|dui|calc|'
            r'calculator|home|meegotouchhome|notes|calendar|date-time|text-input|keyboard|inputmethods)'
            r'(_en(_US)?)?\.qm', n))
        for path in ('/usr/share/meegotouch/targets', '/etc/meegotouch', '/usr/share/mlocale/icu',
                     '/usr/share/meegotouch/locationdatabase', '/etc/gconf/gconf.xml.defaults/meegotouch',
                     '/etc/gconf/gconf.xml.defaults/schemas/meegotouch', '/usr/share/tzdata-calendar',
                     '/etc/gconf/gconf.xml.defaults/desktop/meego', '/etc/osso-af-init/gconf-dir/meegotouch'):
            self.subtree(path)
        # Even empty %gconf.xml files mark a directory for the XML backend.
        # Missing ancestors make valid embedded schema defaults disappear.
        for base in ('schemas', 'desktop', 'schemas/desktop'):
            self.include('/etc/gconf/gconf.xml.defaults/'+base+'/%gconf.xml')
        self.subtree('/etc/gconf/gconf.xml.defaults/schemas/desktop/meego')
        if clock or organiser:
            self.include('/etc/gconf/gconf.xml.defaults/schemas/apps/%gconf.xml')
            self.subtree('/etc/gconf/gconf.xml.defaults/schemas/apps/clock')
        self.subtree('/usr/share/fonts/nokia/Nokia Pure/Proportional', lambda s: s.endswith('.ttf'))
        self.include('/usr/share/fonts/dejavu/DejaVuSans.ttf')
        for name in ('UTF-16.so', 'gconv-modules', 'gconv-modules.cache'):
            self.include('/usr/lib/gconv/'+name)
        for path in ('/usr/lib/locale/locale-archive', '/etc/gconf/2/path',
                     '/etc/xdg/meegotouchhome-nokia/launcherbuttons.data',
                     '/usr/share/dbus-1/services/com.nokia.mservicefw.service',
                     '/usr/share/zoneinfo/UTC',
                     '/usr/share/zoneinfo/Asia/Shanghai', '/usr/share/zoneinfo/zone.tab'):
            self.include(path)
        for app in ('calc', 'notes'):
            self.include('/usr/share/applications/'+app+'.desktop')
            self.include('/usr/share/dbus-1/services/com.nokia.'+app+'.service')
        self.include('/etc/skel/.calendar/db', 'home/user/.calendar/db')
