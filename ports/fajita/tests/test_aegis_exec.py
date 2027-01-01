"""Compile and run the Rust aegis-exec argument/user-mapping unit tests."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import toolchain


class AegisExecTests(unittest.TestCase):
    @unittest.skipIf(sys.platform == 'win32', 'requires Unix exec arguments')
    def test_only_the_retail_user_bus_receives_desktop_graphics(self):
        src = (toolchain.SRC/'aegis-exec.c').read_text()
        # Use the real Rust dispatch and C login path, replacing identity
        # syscalls, the already tested relay and the final shell exec.
        code = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include "session_graphics.h"
extern int aegis_parse(int, char **, uint32_t *, uint32_t *, const char **, int *, int *);
#define aegis_environment(...) 0
#define aegis_activate(...) 125
#define aegis_prepare_relay() 0
#define setgroups(...) 0
#define setgid(...) 0
#define setuid(...) 0
static int relay_start(void) {
    assert(!getenv("QT_GRAPHICSSYSTEM") && !getenv("QT_PLUGIN_PATH") && !getenv("LD_LIBRARY_PATH"));
    return getenv("RELAY_FAIL") != NULL;
}
#define aegis_relay relay_start
#define execl(path, login, flag, cmd, end) inherited(cmd)
#define execvp(...) abort()
static void inherited(const char *command) {
    assert(!getenv("LD_PRELOAD") && !strcmp(command, getenv("EXPECTED_LOGIN")));
    const char *qt = getenv("QT_GRAPHICSSYSTEM"), *path = getenv("QT_PLUGIN_PATH"), *gl = getenv("LD_LIBRARY_PATH");
    if (getenv("GRAPHICS"))
        assert(qt && !strcmp(qt, "raster") && path && !strcmp(path, "/usr/lib/qt4/plugins") &&
               gl && !strcmp(gl, "/usr/lib/fajita-app-gl"));
    else
        assert(!qt && !path && !gl);
    exit(0);
}
''' + src[src.index('int main('):]
        for overlay, daily in ((False, False), (True, False), (True, True)):
            with self.subTest(overlay=overlay, daily=daily):
                self._check_session_command(code, overlay, daily)

    def _check_session_command(self, code, overlay, daily):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            lib = toolchain.rust_library(root, 'aegis_exec', target=None, overlay=overlay, daily=daily)
            binary = root/'exec'
            gc = '-Wl,-dead_strip' if sys.platform == 'darwin' else '-Wl,--gc-sections'
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-O2', gc, '-I', toolchain.SRC,
                            '-x', 'c', '-', '-x', 'none', lib, '-o', binary], input=code, text=True, check=True)
            login = 'exec dbus-daemon --session --nofork --print-address=5 --print-pid=6'
            for job, user, command, extra, expected in (
                    ('xsession/dbus', 'user', login, {'GRAPHICS': '1'}, 0),
                    ('xsession/dbus', 'user', login, {'RELAY_FAIL': '1'}, 126),
                    ('dbus', 'user', login, {}, 0),
                    ('xsession/dbus', 'root', login, {}, 0),
                    ('xsession/dbus', 'user', login+' --extra', {}, 0)):
                prefix = 'export LD_PRELOAD=/usr/lib/libfajita-call-peer.so\n' if daily and 'GRAPHICS' in extra else ''
                env = {'UPSTART_JOB': job, 'EXPECTED_LOGIN': prefix+command, **extra}
                result = subprocess.run(['/usr/bin/aegis-exec', '-u', user, '-l', command],
                                        executable=binary, cwd=root, env=env)
                self.assertEqual(result.returncode, expected, (job, user, command))

    @unittest.skipIf(sys.platform == 'win32', 'requires Unix file and process APIs')
    def test_private_session_environment_and_retail_consumers(self):
        import select
        src = (Path(toolchain.SRC)/'aegis-exec.c').read_text()
        # Run the actual settings and bus bindings in a fresh directory.
        # Substitute the two Unix identities and the absolute guest paths.
        code = r'''
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/uio.h>
#include <unistd.h>
uid_t getuid(void) { return getenv("AS_USER") ? 1000 : 0; }
uid_t geteuid(void) { return getenv("EFFECTIVE_USER") ? 1000 : 0; }
static int meta(int fd, struct stat *st) {
    if (fstat(fd, st)) return -1;
    st->st_uid = getenv("BAD_OWNER") ? 1000 : 0;
    st->st_gid = getenv("BAD_GROUP") ? 1000 : 0;
    return 0;
}
ssize_t write(int fd, const void *buf, size_t n) {
    if (fd > 2 && getenv("PAUSE_WRITER")) {
        struct iovec ready = {(void *)"X", 1};
        char resume;
        if (writev(1, &ready, 1) != 1 || read(0, &resume, 1) != 1) _exit(99);
    }
    struct iovec data = {(void *)buf, n - (fd > 2 && getenv("SHORT_WRITE"))};
    return writev(fd, &data, 1);
}
#define fstat meta
#define open(path, ...) open(strrchr(path, '/') + 1, __VA_ARGS__)
''' + src[src.index('int aegis_read('):src.index('int main(')] + r'''
int main(int argc, char **argv) { return aegis_environment(argc - 1, argv + 1); }
'''
        values = ['TMPDIR=/var/tmp', 'MALLOC_TRIM_THRESHOLD_=8192', 'MALLOC_MMAP_THRESHOLD_=32768',
                  'ulimit.stack_size=2048', 'ulimit.max_memory_size=180224']
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            lib = toolchain.rust_library(root, 'aegis_exec', target=None, overlay=True)
            binary = root/'session'
            gc = '-Wl,-dead_strip' if sys.platform == 'darwin' else '-Wl,--gc-sections'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2', gc,
                            '-x', 'c', '-', '-x', 'none', lib, '-o', binary], input=code, text=True, check=True)

            def run(*args, rc=0, cwd=root, **env):
                result = subprocess.run([binary, *args], cwd=cwd, env={'UPSTART_JOB': 'aegis-session', **env},
                                        check=False, timeout=5, text=True, capture_output=True)
                self.assertEqual(result.returncode, rc, args)
                if rc:
                    self.assertFalse(result.stdout)
                return result.stdout

            store = root/'aegis-session'
            read = ('--sh-syntax', '--with-ulimit')
            self.assertFalse(run(*read))
            run('--set', values[0], rc=126)
            for env in ({'UPSTART_JOB': 'xsession/dbus'}, {'AS_USER': '1'}, {'EFFECTIVE_USER': '1'}):
                run('--clear', rc=126, **env)
            self.assertFalse(store.exists())
            run('--clear')
            for wrong in (values[1], 'TMPDIR=/tmp', values[0]+'; echo 1', 'DBUS_SESSION_BUS_PID=73'):
                run('--set', wrong, rc=126)
            run('--set', values[0], rc=126, SHORT_WRITE='1')
            self.assertEqual(store.read_text(), values[0])
            run(*read, rc=126)
            run('--clear')
            for i, value in enumerate(values[:-1], 1):
                run('--set', value)
                self.assertEqual(store.read_text(), ''.join(v+'\n' for v in values[:i]))
                run('--set', value, rc=126)
                self.assertFalse(run(*read))
            # A real fifth writer holds the lock but has not appended yet.
            with subprocess.Popen([binary, '--set', values[-1]], cwd=root, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE,
                                  env={'UPSTART_JOB': 'aegis-session', 'PAUSE_WRITER': '1'}) as writer:
                try:
                    self.assertTrue(select.select([writer.stdout], [], [], 5)[0])
                    self.assertEqual(writer.stdout.read(1), b'X')
                    self.assertFalse(run(*read))
                    run('--set', values[-1], rc=126)
                finally:
                    writer.kill()
                    writer.wait(timeout=5)
            self.assertFalse(run('--sh-syntax'))
            address, pid = root/'session_bus_address.user', root/'dbus-info-pid'
            address.write_text('export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\n')
            pid.write_text('73\n')
            bus = ('export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus '
                   'DBUS_SESSION_BUS_PID=73 DBUS_SESSION_BUS_WINDOWID=12345\n')
            self.assertEqual(run(*read), bus)
            run('--set', values[-1], rc=126)
            address.unlink()
            run('--set', values[-1])
            self.assertEqual(store.read_text(), ''.join(v+'\n' for v in values))
            (root/'another-session').mkdir()
            self.assertFalse(run(*read, cwd=root/'another-session'))
            env = ''.join('export '+v+' ;\n' for v in values[:3])
            self.assertEqual(run('--sh-syntax', AS_USER='1', EFFECTIVE_USER='1'), env)
            full = env+'ulimit -s 2048 ;\nulimit -m 180224 ;\n'
            self.assertEqual(run(*read), full)
            # Darwin does not implement the Linux resident-set limit.
            check_rss = sys.platform.startswith('linux')
            script = full if check_rss else full.split('ulimit -m')[0]
            check = 'eval "$1"; printf "%s\n" "$TMPDIR" "$MALLOC_TRIM_THRESHOLD_" "$MALLOC_MMAP_THRESHOLD_"; ulimit -s'
            output = subprocess.check_output(['/bin/sh', '-ec', check+('; ulimit -m' if check_rss else ''),
                                              'consumer', script], cwd=root, text=True)
            self.assertEqual(output.splitlines(), ['/var/tmp', '8192', '32768', '2048']+(['180224'] if check_rss else []))
            address.write_text('export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\n')
            self.assertEqual(run(*read), full+bus)
            run('--clear', rc=126)
            run('--set-dbus', DBUS_SESSION_BUS_ADDRESS='unix:path=/tmp/bus', DBUS_SESSION_BUS_PID='73')
            run('--set-dbus', DBUS_SESSION_BUS_ADDRESS='unix:path=/tmp/bus', DBUS_SESSION_BUS_PID='74', rc=126)
            pid.write_text('73; echo 1\n')
            run(*read, rc=126)
            address.unlink()
            run('--remove', 'DBUS_SESSION_BUS_ADDRESS')
            self.assertEqual(run(*read), full)
            run('--clear')
            self.assertEqual(store.read_bytes(), b'')
            self.assertFalse(run(*read))
            store.write_text(values[0]+'\nHOME=/var/tmp\n')
            run(*read, rc=126)
            store.write_bytes(b'x'*16384)
            run(*read, rc=126)
            store.write_text(values[0]+'\n')
            for wrong in ({'BAD_OWNER': '1'}, {'BAD_GROUP': '1'}):
                run(*read, rc=126, **wrong)
                run('--clear', rc=126, **wrong)
            for mode in (0o600, 0o640, 0o666, 0o744):
                store.chmod(mode)
                run(*read, rc=126)
                run('--clear', rc=126)
            store.chmod(0o644)
            other = root/'other'
            other.hardlink_to(store)
            run(*read, rc=126)
            run('--clear', rc=126)
            store.unlink()
            store.symlink_to(other)
            run(*read, rc=126)
            run('--clear', rc=126)
            self.assertEqual(other.read_text(), values[0]+'\n')

    @unittest.skipIf(sys.platform == 'win32', 'requires Unix processes and local sockets')
    def test_session_relay_processes_and_retail_fallback(self):
        for daily in (False, True):
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                lib = toolchain.rust_library(root, 'aegis_exec', target=None, daily=daily)
                binary = root/'activation'
                subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2',
                                *(['-DDAILY_TEST'] if daily else []), Path(__file__).with_name('aegis_activation.c'), lib, '-o', binary], check=True)
                subprocess.run([binary], cwd=root, check=True, timeout=10)

    def test_rust_unit_tests(self):
        source = Path(toolchain.SRC)/'aegis_exec'/'lib.rs'
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder)/'aegis_exec_tests'
            for flags in ([], ['--cfg', 'pr13_overlay', '--cfg', 'daily']):
                subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test',
                                *flags, source, '-o', binary], check=True)
                subprocess.run([binary], check=True, capture_output=True)


if __name__ == '__main__':
    unittest.main()
