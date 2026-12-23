/* ARM32 evdev identity for two private, read-only input streams.
 * MCE uses EVIOCGNAME to select its original input handlers. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef FAJITA_LINUX_739
#include <glib.h>
#endif

__attribute__((constructor)) static void local_only(void) {
    unsetenv("LD_PRELOAD");
#ifdef WCN739_SETTINGS
    extern int wcn_radio_init(void);
    if (!wcn_radio_init())
        _exit(125);
#endif
}

static int private_stream(int fd, struct stat *file) {
    return !fstat(fd, file) && S_ISFIFO(file->st_mode) && !file->st_uid &&
           file->st_gid == 1000 && (file->st_mode & 0777) == 0640;
}

static int input_node(const struct stat *file, int index) {
    static const char *paths[] = {"/dev/input/event0", "/dev/input/event1"};
    struct stat node;
    return !lstat(paths[index], &node) && node.st_dev == file->st_dev && node.st_ino == file->st_ino;
}

#ifdef FAJITA_LINUX_739
/* MCE selects binary mode before reading one ARM32 event at a time. Its
 * touchscreen monitor pauses between reads. Keep subsequent records in
 * the FIFO where poll can see them, including across a display transition. */
GIOStatus g_io_channel_set_encoding(GIOChannel *io, const gchar *encoding, GError **error) {
    GIOStatus (*original)(GIOChannel *, const gchar *, GError **) =
        dlsym(RTLD_NEXT, "g_io_channel_set_encoding");
    if (!original)
        return G_IO_STATUS_ERROR;
    GIOStatus status = original(io, encoding, error);
    if (!encoding && status == G_IO_STATUS_NORMAL) {
        int saved = errno;
        struct stat file;
        if (private_stream(g_io_channel_unix_get_fd(io), &file) && input_node(&file, 1))
            g_io_channel_set_buffered(io, FALSE);
        errno = saved;
    }
    return status;
}
#endif

int ioctl(int fd, unsigned long request, ...) {
    va_list args;
    va_start(args, request);
    void *arg = va_arg(args, void *);
    va_end(args);
    struct stat file, node;
    /* FBIOBLANK on a RAM register, never on the board framebuffer.
     * The KMS owner follows display indications on its own descriptor. */
    if (request == 0x4611 && !fstat(fd, &file) && S_ISREG(file.st_mode) &&
        file.st_uid == 1000 && !lstat("/run/mode-light/blank", &node) &&
        node.st_dev == file.st_dev && node.st_ino == file.st_ino) {
        const char value = (uintptr_t)arg ? '1' : '0';
        return pwrite(fd, &value, 1, 0) == 1 ? 0 : -1;
    }
    unsigned command = request & 0xffff;
    if ((command == 0x4506 || command == 0x451b || command == 0x4525) && private_stream(fd, &file)) {
        static const char *names[] = {"retu-pwrbutton", "TSC2005 touchscreen"};
        for (int i = 0; i < 2; ++i) {
            if (!input_node(&file, i))
                continue;
            size_t capacity = (request >> 16) & 0x3fff;
            /* EVIOCGSW and EVIOCGBIT(EV_SW). This board has no keyboard slide or cover switch. */
            if (command != 0x4506 && arg && capacity) {
                size_t n = capacity < sizeof(unsigned long) ? capacity : sizeof(unsigned long);
                memset(arg, 0, n);
                return (int)n;
            }
            size_t n = strlen(names[i]) + 1;
            if (n <= capacity && arg) {
                memcpy(arg, names[i], n);
                return (int)n;
            }
        }
        errno = EINVAL;
        return -1;
    }
    int (*original)(int, unsigned long, ...) = dlsym(RTLD_NEXT, "ioctl");
    if (!original) {
        errno = ENOSYS;
        return -1;
    }
    return original(fd, request, arg);
}
