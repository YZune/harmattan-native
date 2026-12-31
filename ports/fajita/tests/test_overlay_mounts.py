"""The offline PR1.3 guest receives individual adapters, never the outer root."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import upstart

GCONF = '/etc/osso-af-init/gconf-dir'
DATABASE = (GCONF, GCONF+'/meegotouch', GCONF+'/meegotouch/theme',
            GCONF+'/meegotouch/%gconf.xml', GCONF+'/meegotouch/theme/%gconf.xml')


class OverlayMounts(unittest.TestCase):
    def test_gconf_ownership_is_once_inside_the_guest_and_aborts_on_failure(self):
        header = (Path(upstart.__file__).parent/'upstart.h').read_text()
        self.assertIn('chroot(".") || chdir("/") || !up_gconf_database()', header)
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
