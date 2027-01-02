"""The offline PR1.3 guest receives individual adapters, never the outer root."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compositor
from image import Tree, sha
import launcher
import pr13_layer
import startup_audio
import upstart
import xserver

GCONF = '/etc/osso-af-init/gconf-dir'
DATABASE = (GCONF, GCONF+'/meegotouch', GCONF+'/meegotouch/theme',
            GCONF+'/meegotouch/%gconf.xml', GCONF+'/meegotouch/theme/%gconf.xml')


def fixture():
    tree = Tree()
    targets = set(upstart.OVERLAY_RUNTIME)
    for source, target in upstart.overlay_bindings():
        targets.add(target)
        if source == xserver.CONFIG:
            tree.file(source, (xserver.SRC/'xorg.conf').read_bytes())
        elif source != 'init':
            tree.file(source, b'\x7fELF\x01'+source.encode(), 0o755)
    tree.file('init', b'\x7fELF\x02'+(upstart.OVERLAY_FIFO_LIBC+'\0').encode()+b''.join(
        f'/run/pr13/merged/{path}\0'.encode() for path in sorted(targets)), 0o755)
    return tree


class OverlayMounts(unittest.TestCase):
    @unittest.skipIf(sys.platform == 'win32', 'requires a Unix C compiler')
    def test_renderer_and_resident_power_enter_the_verified_guest_before_dropping_privileges(self):
        source = (Path(upstart.__file__).parent/'session.h').read_text()
        begin = source.index('        if ((!strcmp(args[0], QMAFW_PROGRAM)')
        branch = source[begin:source.index('#endif', source.index('chroot("/proc/1/root")', begin))]
        self.assertLess(begin, source.index('            as_user();', source.index('static pid_t launch(')))
        code = r'''
#include <assert.h>
#include <string.h>
#define QMAFW_PROGRAM "/usr/bin/qmafw-dbus-wrapper"
#define POWER_PROGRAM "/usr/bin/fajita-power"
#define AT_FDCWD (-1)
static int failed, step;
#define up_guest_root(base, pid) ((base)==AT_FDCWD && (pid)==1 && ++step!=failed)
#define chroot(path) (strcmp(path, "/proc/1/root") || ++step==failed)
#define chdir(path) (strcmp(path, "/") || ++step==failed)
#define _exit(code) return code
static int launch(const char *const args[]) {
''' + branch + r'''
    return 0;
}
int main(void) {
    assert(launch((const char *[]){"/bin/xbridge"})==0 && step==0);
    assert(launch((const char *[]){POWER_PROGRAM "-other"})==0 && step==0);
#ifndef WITH_RESIDENT
    assert(launch((const char *[]){POWER_PROGRAM})==0 && step==0);
#endif
    for (failed=0; failed<=3; failed++) {
        step=0;
        assert(launch((const char *[]){QMAFW_PROGRAM})==(failed ? 125 : 0));
        assert(step==(failed ? failed : 3));
#ifdef WITH_RESIDENT
        step=0;
        assert(launch((const char *[]){POWER_PROGRAM})==(failed ? 125 : 0));
        assert(step==(failed ? failed : 3));
#endif
    }
}
'''
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder)/'renderer'
            for flags in ([], ['-DWITH_RESIDENT=1']):
                subprocess.run(['cc', '-Wall', '-Werror', *flags, '-x', 'c', '-', '-o', binary],
                               input=code.encode(), check=True)
                subprocess.run([binary], check=True)

    @unittest.skipIf(sys.platform == 'win32', 'requires Unix process APIs')
    def test_setup_scan_requires_guest_root_and_running_inode_before_pinning(self):
        source = (Path(upstart.__file__).parent/'upstart.h').read_text()
        start = source.index('    static const struct', source.index('static void up_setup_report('))
        scan = source[start:source.index('    closedir(dir);', start)]
        # One proc entry. The Rust tests cover path and maps parsing. Here
        # inject their outcomes and vary the process root and stat results.
        code = r'''
#include <assert.h>
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#define LAUNCHER "/usr/bin/applauncherd.bin"
static const char *target, *failure;
static struct dirent sample;
static int seen;
#define opendir(p) ((DIR*)&sample)
#define readdir(d) (seen++ ? NULL : &sample)
#define readlink(p,b,n) snprintf(b,n,"%s",target)
#define process_report(pid,role,module) printf("process %d %s %s\n",pid,role,module)
#define up_activation_owner(pid,fd,role,module) printf("activate %d %s %s\n",pid,role,module)
#ifdef PR13_OVERLAY
#define up_guest_program(p,r) (!strcmp(failure,"program") ? NULL : argv_program)
#define up_guest_root(base,pid) ((pid)==55 && strcmp(failure,"root"))
static int examine(const char *path, struct stat *st, int running) {
    assert(!strcmp(path, running ? "/proc/55/exe" : target));
    st->st_dev = 10 + (running && !strcmp(failure, "device"));
    st->st_ino = 42 + (running && !strcmp(failure, "inode"));
    st->st_mode = !strcmp(failure, "link") ? S_IFLNK : S_IFREG;
    return !strcmp(failure, "missing");
}
#define stat(p,s) examine(p,s,1)
#define lstat(p,s) examine(p,s,0)
#define up_guest_mapping(line,path) (!strcmp(line,"match\n") && !strcmp(path,"/usr/bin/applifed.x"))
#endif
#define fopen(p,m) fopen("maps",m)
static void observe(const char *argv_program) {
''' + scan + r'''
}
int main(int argc, char **argv) {
    assert(argc == 4);
    strcpy(sample.d_name, "55");
    target = argv[1];
    failure = argv[3];
    observe(argv[2]);
}
'''
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory)/'scan'
            for overlay in (True, False):
                flags = ['-DPR13_OVERLAY', f'-DPR13_OVERLAY_FIFO_LIBC="{upstart.OVERLAY_FIFO_LIBC}"'] if overlay else []
                subprocess.run(['cc', '-Wall', '-Werror', *flags, '-x', 'c', '-', '-o', binary],
                               input=code, text=True, check=True)
                (Path(directory)/'maps').write_text('match\n' if overlay else '1-2 r-xp /usr/bin/applifed.x\n')
                def run(path, failure=''):
                    full = upstart.OVERLAY_ROOT+path if overlay else path
                    return subprocess.check_output([binary, full, path, failure], cwd=directory, text=True).strip()
                self.assertEqual(run('/usr/bin/mservicemapper'), 'activate 55 Mapper libQtDBus.so')
                self.assertEqual(run('/usr/lib/tracker/tracker-store'), 'activate 55 TrackerStore libtracker-data.so')
                self.assertEqual(run('/usr/bin/applauncherd.bin'), 'process 55 ApplicationLife /usr/bin/applifed.x')
                libc = upstart.OVERLAY_FIFO_LIBC if overlay else 'libc.so.6'
                self.assertEqual(run('/usr/bin/invoker'), 'process 55 Invoker '+libc)
                if overlay:
                    for why in ('program', 'root', 'device', 'inode', 'link', 'missing'):
                        with self.subTest(reason=why):
                            self.assertEqual(run('/usr/bin/mservicemapper', why), '')

    @unittest.skipIf(sys.platform == 'win32', 'requires Unix sockets')
    def test_session_babysitter_has_only_the_inherited_listener(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory)/'bus'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2',
                            Path(__file__).with_name('overlay_bus.c'), '-o', binary], check=True)
            work = Path(directory)/'run'
            work.mkdir()
            subprocess.run([binary], cwd=work, check=True, timeout=10)

    def test_gconf_ownership_is_once_inside_the_guest_and_aborts_on_failure(self):
        header = (Path(upstart.__file__).parent/'upstart.h').read_text()
        self.assertIn('''chroot(".") || chdir("/"))
        return 0;
    if (!data_active && (!up_gconf_database() || !up_mce_store()))
        return 0;''', header)
        self.assertEqual(header.count('up_gconf_database()'), 1)
        # Run the production syscall binding, with host doubles that cannot
        # change any ownership. A failed lookup or link stops before lchown.
        binding = header[header.index('static int up_gconf_database('):header.index('static int up_mce_store(')]
        code = r'''
#include <stdio.h>
#include <sys/stat.h>
#include <string.h>
static const char *failure, *target;
static int lookup(const char *path, struct stat *st) {
    int match = !strcmp(path, target);
    st->st_mode = match && !strcmp(failure, "link") ? S_IFLNK : S_IFREG;
    return match && !strcmp(failure, "missing");
}
static int handoff(const char *path, unsigned uid, unsigned gid) {
    if (!strcmp(path, target) && !strcmp(failure, "owner"))
        return -1;
    printf("%u:%u %s\n", uid, gid, path);
    return 0;
}
#define lstat lookup
#define lchown handoff
''' + binding + '''
int main(int argc, char **argv) {
    if (argc != 3) return 2;
    failure = argv[1];
    target = argv[2];
    return !up_gconf_database();
}
'''
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory)/'ownership'
            subprocess.run(['cc', '-Wall', '-Werror', '-x', 'c', '-', '-o', binary], input=code, text=True, check=True)
            expected = ['1000:1000 '+path for path in DATABASE]
            ok = subprocess.run([binary, '', ''], text=True, capture_output=True, check=True)
            self.assertEqual(ok.stdout.splitlines(), expected)
            for i, path in enumerate(DATABASE):
                for failure in ('missing', 'link', 'owner'):
                    with self.subTest(failure=failure, path=path):
                        failed = subprocess.run([binary, failure, path], text=True, capture_output=True)
                        self.assertEqual((failed.returncode, failed.stdout.splitlines()), (1, expected[:i]))

    def test_mce_handoff_accepts_only_an_empty_original_directory(self):
        header = (Path(upstart.__file__).parent/'upstart.h').read_text()
        self.assertIn('!up_gconf_database() || !up_mce_store()', header)
        self.assertEqual(header.count('up_mce_store()'), 1)
        binding = header[header.index('static int up_mce_store('):header.index('static int up_overlay_chroot(')]
        # Use a host directory for open/readdir and replace ownership calls.
        code = r'''
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static const char *target, *failure;
static int lookup(const char *path, int flags) {
    if (strcmp(path, "/var/lib/mce")) return -1;
    return open(target, flags);
}
static int metadata(int fd, struct stat *st) {
    if (fstat(fd, st)) return -1;
    st->st_uid = !strcmp(failure, "uid");
    st->st_gid = !strcmp(failure, "gid");
    return 0;
}
static int handoff(int fd, unsigned uid, unsigned gid) {
    printf("%u:%u", uid, gid);
    return !strcmp(failure, "chown") || fd < 0;
}
#define open lookup
#define fstat metadata
#define fchown handoff
''' + binding + '''
int main(int argc, char **argv) {
    if (argc != 3) return 2;
    target = argv[1];
    failure = argv[2];
    return !up_mce_store();
}
'''
        with tempfile.TemporaryDirectory() as directory:
            binary, store, link = (Path(directory)/n for n in ('check', 'mce', 'link'))
            subprocess.run(['cc', '-Wall', '-Werror', '-x', 'c', '-', '-o', binary], input=code, text=True, check=True)

            def check(path, failure='', code=1, output=''):
                result = subprocess.run([binary, path, failure], text=True, capture_output=True)
                self.assertEqual((result.returncode, result.stdout), (code, output))
            check(store)
            check(binary)
            store.mkdir(mode=0o700)
            check(store)
            store.chmod(0o755)
            link.symlink_to(store)
            check(link)
            check(store, 'uid')
            check(store, 'gid')
            check(store, 'chown', output='1000:1000')
            check(store, code=0, output='1000:1000')
            self.assertFalse(list(store.iterdir()))
            (store/'.existing').touch()
            check(store)

    def test_original_reader_and_launcher_keep_their_retail_paths(self):
        retail = Mock()
        upstart.select(retail, hal=False, overlay=True)
        for path in (upstart.original.FIFO, 'etc/init/xsession/load-launcher.sh'):
            retail.include.assert_any_call('/'+path, path, executable=True)
        self.assertFalse(any(arg.startswith(upstart.ROOT)
                             for call in retail.include.call_args_list for arg in call.args))

    def test_only_registered_board_jobs_and_retail_signal_publishers(self):
        from core.pr13 import overlay_jobs
        tree = Tree()
        for path in overlay_jobs.INPUTS.keys()-{overlay_jobs.LAUNCHER_SIGNAL}:
            tree.file('pr13-board/'+path, b'input\n')
        publishers = []
        for signal, job in upstart.original.STARTUP_SIGNALS.items():
            path = 'etc/init/'+job+'.conf'
            if path in overlay_jobs.INPUTS:
                path = 'pr13-board/'+path
                del tree.rows[path]
            tree.file(path, b'com.nokia.startup.signal.'+signal.encode())
            publishers.append(path)
        for path in upstart.original.TRACKER_STOP_INPUTS:
            tree.file(path, b'tracker')
        meta = dict(pr13_overlay={}, entries=tree.rows, pr13_setup='configured')
        with patch.object(upstart, 'projection', side_effect=AssertionError('legacy projection')):
            upstart.install(tree, setup='configured', networks=True, overlay=True)
            upstart.check_jobs(tree, setup='configured', overlay=True)
            tree.file('pr13-board/etc/init/extra.conf', b'unregistered')
            with self.assertRaisesRegex(ValueError, 'Upstart overrides'):
                upstart.check_jobs(tree, setup='configured', overlay=True)
            del tree.rows['pr13-board/etc/init/extra.conf']
        self.assertTrue(upstart.signal_inputs(tree, meta))
        self.assertTrue(upstart.session_activation(meta))
        for name in publishers:
            entry = tree.rows.pop(name)
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'signal publisher'):
                upstart.signal_inputs(tree, meta)
            tree.rows[name] = entry
        for name in upstart.original.TRACKER_STOP_INPUTS:
            entry = tree.rows.pop(name)
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'session activation'):
                upstart.session_activation(meta)
            tree.rows[name] = entry

    def test_only_the_data_build_has_the_five_extra_storage_mounts(self):
        tree = fixture()
        init = tree.rows.pop('init').data
        with self.assertRaisesRegex(ValueError, 'mount table'):
            upstart.verify_overlay_bindings(fixture(), data=True)
        paths = ('etc/osso-af-init/gconf-dir', 'var/lib/mce', 'var/lib/bluetooth',
                 'var/opt/rovio/angrybirdsfreemagic', 'var/cache/timed')
        tree.file('init', init+b''.join(f'/run/pr13/merged/{p}\0'.encode() for p in paths), 0o755)
        upstart.verify_overlay_bindings(tree, data=True)
        with self.assertRaisesRegex(ValueError, 'mount table'):
            upstart.verify_overlay_bindings(tree)

    def test_reuse_each_egl_inode_and_late_decoder(self):
        tree = fixture()
        upstart.verify_overlay_bindings(tree)
        targets = {dst: src for src, dst in upstart.overlay_bindings()}
        self.assertEqual(targets[compositor.EGL], compositor.ADAPTER)
        self.assertEqual(targets[compositor.APP_EGL], compositor.APP_ADAPTER)
        self.assertFalse({'bin/xbridge', 'usr', 'etc/init', 'sbin/init', 'bin/dbus-daemon'} & targets.keys())
        self.assertTrue({'init', 'bin/bus-check', upstart.OHM_EVENT, launcher.ADAPTER,
                         xserver.DRIVER, xserver.CONFIG, *startup_audio.DECODER} <= targets.keys())
        late = {k: tree.rows.pop(k).data for k in startup_audio.DECODER}
        with patch.dict(startup_audio.DECODER, {k: dict(sha256=sha(v)) for k, v in late.items()}):
            upstart.verify_overlay_bindings(tree, late)
            with self.assertRaises(ValueError):
                upstart.verify_overlay_bindings(tree, {})
            with self.assertRaises(ValueError):
                upstart.verify_overlay_bindings(tree, {k: v+b'!' for k, v in late.items()})

    def test_reject_missing_source_link_or_existing_board_target(self):
        for defect in ('missing', 'link', 'arch', 'mode', 'collision'):
            tree = fixture()
            if defect == 'collision':
                tree.file('pr13-board/'+launcher.ADAPTER, b'other')
            else:
                data = tree.rows.pop(launcher.ADAPTER).data
                if defect == 'link':
                    tree.link(launcher.ADAPTER, '/'+upstart.OHM_EVENT)
                elif defect == 'arch':
                    tree.file(launcher.ADAPTER, b'\x7fELF\x02', 0o755)
                elif defect == 'mode':
                    tree.file(launcher.ADAPTER, data, 0o644)
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                upstart.verify_overlay_bindings(tree)

    def test_fifo_reader_observes_the_locked_libc_target_only(self):
        for bad in (b'', b'libc.so.6', b'/lib/libc-2.10.1.so.old'):
            tree = fixture()
            init = tree.rows.pop('init').data
            tree.file('init', init.replace(upstart.OVERLAY_FIFO_LIBC.encode(), bad), 0o755)
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'FIFO reader libc'):
                upstart.verify_overlay_bindings(tree)

    def test_no_partial_runtime_or_additional_mounts(self):
        for path in ('run/up-input', 'run/pr13', 'var/run/dbus', 'var/run/pulse', 'home/user/MyDocs',
                     'dev/shm', 'init', 'bin/bus-check', 'var/run', 'bin/xbridge', 'etc/init', 'dev/loop0'):
            tree = fixture()
            data = tree.rows.pop('init').data
            name = f'/run/pr13/merged/{path}\0'.encode()
            tree.file('init', data.replace(name, b'') if name in data else data+name, 0o755)
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'mount table'):
                upstart.verify_overlay_bindings(tree)

    def test_live_network_files_require_both_sides_of_the_mount(self):
        import wcn_station
        tree = fixture()
        targets = set(upstart.DAILY_RUNTIME) | {'sys/class/net'}
        radio = upstart.radio_overrides()
        pairs = (*upstart.overlay_bindings(daily=True), *((s, d) for d, (s, _) in radio.items()))
        for source, target in pairs:
            if source in tree.rows:
                continue
            targets.add(target)
            if source == wcn_station.MCE_ORIGINAL:
                tree.file('bin/load-pack', f'/run/pr13/lower/{wcn_station.MCE_SUBSCRIBER}\0/{source}\0'.encode())
            else:
                tree.file(source, b'\x7fELF'+bytes([2 if source == wcn_station.HOOK else 1]), 0o755)
        targets.update(radio)
        attrs = ('wlan0/carrier', 'rmnet0/statistics/rx_bytes', 'rmnet0/statistics/tx_bytes')
        paths = [f'/run/pr13/merged/{t}' for t in sorted(targets)] + ['/run/pr13/net']
        paths.extend('/run/pr13/net/'+p for p in ('wlan0', 'rmnet0', 'rmnet0/statistics', *attrs))
        init = tree.rows.pop('init').data + ('\0'.join(paths)+'\0').encode()
        service = b''.join(f'{root}/{p}\0'.encode() for p in attrs
                           for root in ('/proc/1/root/sys/class/net', '/run/pr13/net'))
        tree.file('init', init, 0o755)
        tree.file('bin/hardware', service)
        upstart.verify_overlay_bindings(tree, daily=True)
        with patch.dict(tree.rows):
            # Reject the previous layout even when both producer and mount are absent.
            tree.rows.pop('init')
            tree.rows.pop('bin/hardware')
            tree.file('init', init.split(b'/run/pr13/net\0')[0].replace(b'/run/pr13/merged/sys/class/net\0', b''), 0o755)
            tree.file('bin/hardware', b'')
            with self.assertRaisesRegex(ValueError, 'live network attributes'):
                upstart.verify_overlay_bindings(tree, daily=True)
        for path, data in [('init', init+b'/run/pr13/net/wlan0/address\0'),
                           ('init', init.replace(b'wlan0/carrier', b'wlan0/flags')),
                           ('bin/hardware', service.replace(b'tx_bytes', b'rx_bytes'))]:
            with self.subTest(path=path), patch.dict(tree.rows):
                tree.rows.pop(path)
                tree.file(path, data, 0o755)
                with self.assertRaisesRegex(ValueError, 'live network attributes'):
                    upstart.verify_overlay_bindings(tree, daily=True)

    def test_plan_is_canonical_unique_and_cannot_hide_retail_files(self):
        for path in ('/init', 'init', 'a/../init', 'a//b', 'x"', 'var/run/dbus'):
            with self.subTest(path=path), patch.object(launcher, 'ADAPTER', path), self.assertRaises(ValueError):
                upstart.overlay_bindings()

        class Lower:
            def lookup(self, path):
                return self.entries.get(path)

        lower = Lower()
        lower.resolve = Mock(return_value=(upstart.OVERLAY_FIFO_LIBC, 20, 32))
        lower.entries = {'/'+str(parent): (1, 0o40755, 0)
                         for _, name in upstart.overlay_bindings() for parent in Path(name).parents[:-1]}
        upstart.check_overlay_targets(lower)
        lower.resolve.assert_called_once_with('/lib/libc.so.6')
        for target in (None, (), (upstart.OVERLAY_FIFO_LIBC,), ('/lib/libc.so.6', 20, 32)):
            with self.subTest(target=target), patch.object(lower, 'resolve', return_value=target), \
                    self.assertRaisesRegex(ValueError, 'FIFO reader libc'):
                upstart.check_overlay_targets(lower)
        for path, mode in (('/'+xserver.CONFIG, 0o100644), ('/usr/lib', 0o120777), ('/bin', 0o100644)):
            with self.subTest(path=path), patch.dict(lower.entries, {path: (1, mode, 0)}), \
                    self.assertRaisesRegex(ValueError, 'OverlayFS'):
                upstart.check_overlay_targets(lower)

    @unittest.skipUnless(os.environ.get('HARMATTAN_TEST_ROOTFS'), 'needs the locked retail ext4')
    def test_original_mountpoints(self):
        from core.pr13.retail import Retail
        retail = Retail(Path(os.environ['HARMATTAN_TEST_ROOTFS']), pr13_layer.PIN)
        upstart.check_overlay_targets(retail)
        self.assertIsNone(retail.lookup('/home'))
        self.assertIsNone(retail.lookup('/run'))
        self.assertIsNotNone(retail.lookup('/var/run/dbus'))
        self.assertIsNone(retail.lookup('/var/run/pulse'))
        self.assertIn('xml:readwrite:'+GCONF, retail.read('cat "/etc/gconf/2/path"').splitlines())
        for path in DATABASE:
            self.assertEqual(retail.lookup(path)[1], 0o100600 if path.endswith('.xml') else 0o40700)
            self.assertRegex(retail.read(f'stat "{path}"'), r'User:\s+0\s+Group:\s+0\s')
