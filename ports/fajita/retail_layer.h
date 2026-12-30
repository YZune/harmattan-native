/* Linux ABI for the offline loader. The loop is never opened through a
 * partition path. AUTOCLEAR ties the device to this RAM mount. */
#include <linux/loop.h>
#include <stdbool.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/statvfs.h>
#include <sys/resource.h>
#include <time.h>

#define LAYER_DIR "/run/pr13"
#define LAYER_FILE LAYER_DIR "/disk"
#define LAYER_ROOT LAYER_DIR "/root"
#define EXTENT (4u << 20)
static unsigned char table[1024*68], compressed_page[EXTENT + 65536], plain_page[EXTENT];
extern int restore_pr13(int, const void *, void *, void *, size_t *);

bool layer_read(unsigned char *ptr, size_t n) {
    return receive_data(STDIN_FILENO, ptr, n, 0);
}

bool layer_digest(const unsigned char *ptr, size_t n, const unsigned char *pin) {
    char hex[65];
    for (int i = 0; i < 32; ++i)
        snprintf(hex+2*i, 3, "%02x", pin[i]);
    return authenticated(ptr, n, hex);
}

bool layer_decode(const unsigned char *ptr, size_t n, unsigned char *raw) {
    unsigned long size = EXTENT, length = n;
    return uncompress2(raw, &size, ptr, &length) == Z_OK && size == EXTENT && length == n;
}

bool layer_write(int fd, const unsigned char *ptr, size_t n, size_t offset) {
    return pwrite(fd, ptr, n, offset) == (ssize_t)n;
}

bool layer_reread(int fd, unsigned char *ptr, size_t n, size_t offset) {
    return pread(fd, ptr, n, offset) == (ssize_t)n;
}

static long layer_us(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return now.tv_sec * 1000000L + now.tv_nsec / 1000;
}

static int load_layer(void) {
    int plan = open("/etc/pr13.pages", O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    struct stat st;
    if (plan < 0 || fstat(plan, &st) || st.st_size != sizeof table ||
        read(plan, table, sizeof table) != sizeof table || close(plan))
        return 30;
    if (mkdir(LAYER_DIR, 0700) ||
        mount("tmpfs", LAYER_DIR, "tmpfs", MS_NODEV|MS_NOSUID|MS_NOEXEC, "size=2048m,mode=0700") ||
        mkdir(LAYER_ROOT, 0700))
        return 31;
    int fd = open(LAYER_FILE, O_RDWR | O_EXCL | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0 || ftruncate(fd, 4LL << 30))
        return 32;
    size_t wire = 0;
    long begin = layer_us();
    alarm(PR13_LAYER_SECONDS);
    if (dprintf(1, "PR13 request=1\n") < 0)
        return 33;
    int rc = restore_pr13(fd, table, compressed_page, plain_page, &wire);
    if (rc)
        return rc;
    if (fstat(fd, &st) || close(fd))
        return 34;
    int backing = open(LAYER_FILE, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    int loop = open("/dev/loop0", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    struct loop_config cfg = {.fd = backing, .info.lo_flags = LO_FLAGS_READ_ONLY | LO_FLAGS_AUTOCLEAR};
    if (backing < 0 || loop < 0 || ioctl(loop, LOOP_CONFIGURE, &cfg) || close(backing) || unlink(LAYER_FILE))
        return 35;
    if (mount("/dev/loop0", LAYER_ROOT, "ext4", MS_RDONLY|MS_NOSUID|MS_NODEV|MS_NOATIME, "noload") ||
        close(loop))
        return 36;
    struct statvfs fs;
    if (statvfs(LAYER_ROOT, &fs) || !(fs.f_flag & ST_RDONLY))
        return 37;
    long first = layer_us();
    int test = open(LAYER_ROOT "/usr/share/applications/defaults.list", O_RDONLY | O_NOFOLLOW);
    unsigned char sample[32];
    if (test < 0 || read(test, sample, sizeof sample) != sizeof sample || close(test))
        return 38;
    long end = layer_us();
    struct rusage usage;
    if (getrusage(RUSAGE_SELF, &usage))
        return 41;
    dprintf(1, "PR13 loader_kib=%ld\n", usage.ru_maxrss);
    dprintf(1, "PR13 ext4=ro pages=1024 wire=%zu allocated=%llu ms=%ld first_us=%ld\n",
            wire, (unsigned long long)st.st_blocks*512, (end-begin)/1000, end-first);
#ifdef PR13_MEDIA
    static const char *const paths[] = {PR13_ENTRIES};
    const size_t count = sizeof(paths)/sizeof(*paths);
    for (size_t i = 0; i < count; ++i) {
        char src[256];
        int n = snprintf(src, sizeof src, LAYER_ROOT "%s", paths[i]);
        if (n <= 0 || n >= (int)sizeof src || lstat(src, &st) || !S_ISREG(st.st_mode))
            return 39;
        int dest = open(paths[i], O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0000);
        if (dest < 0 || close(dest) || mount(src, paths[i], NULL, MS_BIND, NULL) ||
            statvfs(paths[i], &fs) || !(fs.f_flag & ST_RDONLY))
            return 40;
    }
    /* The archive cannot link to a target supplied later by a bind. */
    if (symlink("../file/magic.mgc", "/usr/share/misc/magic.mgc"))
        return 42;
    dprintf(1, "PR13 mounted=%zu\n", count);
#endif
    return 0;
}
