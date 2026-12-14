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

__attribute__((constructor)) static void local_only(void) { unsetenv("LD_PRELOAD"); }

/* libproximity opens an event monitor and reads an initial APDS990x
 * sample synchronously. This kernel exposes no proximity events. Report
 * uncovered (valid proximity, no reflection) on that initial read only.
 * The FIFO stays idle. MCE handles all resulting display transitions. */
ssize_t read(int fd, void *buffer, size_t length) {
    struct stat file, node;
    if (length == 14 && !fstat(fd, &file) && S_ISFIFO(file.st_mode) &&
        !file.st_uid && file.st_gid == 1000 && !lstat("/dev/apds990x0", &node) &&
        node.st_dev == file.st_dev && node.st_ino == file.st_ino) {
        const uint8_t sample[14] = {[12] = 8};
        memcpy(buffer, sample, sizeof sample);
        return sizeof sample;
    }
    static ssize_t (*original)(int, void *, size_t);
    if (!original)
        original = dlsym(RTLD_NEXT, "read");
    if (!original) {
        errno = ENOSYS;
        return -1;
    }
    return original(fd, buffer, length);
}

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
    if ((command == 0x4506 || command == 0x451b || command == 0x4525) && !fstat(fd, &file) && S_ISFIFO(file.st_mode) &&
        !file.st_uid && file.st_gid == 1000 && (file.st_mode & 0777) == 0640) {
        static const char *paths[] = {"/dev/input/event0", "/dev/input/event1"};
        static const char *names[] = {"retu-pwrbutton", "TSC2005 touchscreen"};
        for (int i = 0; i < 2; ++i) {
            if (lstat(paths[i], &node) || node.st_dev != file.st_dev || node.st_ino != file.st_ino)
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
