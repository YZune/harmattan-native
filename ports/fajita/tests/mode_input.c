/* Use a real pipe and GLib. Only the private mount and its ownership are
 * simulated, so this test never needs root, a touchscreen or a phone. */
#define _GNU_SOURCE
#include <assert.h>
#include <dlfcn.h>
#include <glib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>

enum identity { TOUCH, REGULAR, PERMISSIONS, USER, GROUP, MISSING, POWER, INODE, DEVICE };
static enum identity fixture;
static int reader;

static int stream_info(int fd, struct stat *st) {
    int status = fstat(fd, st);
    if (!status && fd == reader) {
        st->st_mode = (fixture == REGULAR ? S_IFREG : S_IFIFO) | (fixture == PERMISSIONS ? 0600 : 0640);
        st->st_uid = fixture == USER ? 1000 : 0;
        st->st_gid = fixture == GROUP ? 0 : 1000;
    }
    return status;
}

static int input_path(const char *path, struct stat *st) {
    if (fixture == MISSING || strcmp(path, fixture == POWER ? "/dev/input/event0" : "/dev/input/event1"))
        return -1;
    assert(!stream_info(reader, st));
    if (fixture == INODE)
        ++st->st_ino;
    if (fixture == DEVICE)
        ++st->st_dev;
    return 0;
}

#define fstat stream_info
#define lstat input_path
#define ioctl adapter_ioctl
#include "../mode-input.c"
#undef ioctl
#undef fstat
#undef lstat

static void read_events(enum identity which) {
    int fds[2];
    assert(!pipe(fds));
    fixture = which;
    reader = fds[0];
    if (which == TOUCH || which == POWER) {
        char name[32];
        const char *expected = which == TOUCH ? "TSC2005 touchscreen" : "retu-pwrbutton";
        assert(adapter_ioctl(reader, (sizeof name << 16) | 0x4506, (void *)name) == (int)strlen(expected) + 1);
        assert(!strcmp(name, expected));
    }
    GIOChannel *io = g_io_channel_unix_new(reader);
    assert(io && g_io_channel_get_buffered(io));
    assert(g_io_channel_set_encoding(io, "UTF-8", NULL) == G_IO_STATUS_NORMAL);
    assert(g_io_channel_get_buffered(io));
    assert(g_io_channel_set_encoding(io, NULL, NULL) == G_IO_STATUS_NORMAL);
    assert(!!g_io_channel_get_buffered(io) == (which != TOUCH));

    /* Four atomic event + SYN_REPORT pairs. MCE may pause after any
     * 16-byte record. Every remaining touch record must still be pollable. */
    char bytes[128], copy[128];
    for (int i = 0; i < 128; ++i)
        bytes[i] = (char)i;
    for (int i = 0; i < 128; i += 32)
        assert(write(fds[1], bytes + i, 32) == 32);
    for (int i = 0; i < 128; i += 16) {
        gsize used = 0;
        assert(g_io_channel_read_chars(io, copy + i, 16, &used, NULL) == G_IO_STATUS_NORMAL && used == 16);
        if (which == TOUCH) {
            int pending = -1;
            assert(!ioctl(reader, FIONREAD, &pending) && pending == 112 - i);
        }
    }
    assert(!memcmp(bytes, copy, sizeof bytes));
    g_io_channel_unref(io);
    assert(!close(fds[0]) && !close(fds[1]));
}

int main(void) {
    for (int i = TOUCH; i <= DEVICE; ++i)
        read_events(i);
    return 0;
}
