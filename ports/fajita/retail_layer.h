/* Linux ABI for the offline loader. The loop is never opened through a
 * partition path. AUTOCLEAR ties the device to this RAM mount. */
#include <dirent.h>
#include <linux/loop.h>
#include <stdbool.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/statvfs.h>
#include <sys/resource.h>
#include <sys/sysmacros.h>
#include <time.h>

#define LAYER_DIR "/run/pr13"
#define LAYER_FILE LAYER_DIR "/disk"
#ifdef PR13_OVERLAY
#define LAYER_ROOT LAYER_DIR "/lower"
#define LAYER_BOARD LAYER_DIR "/board"
#define LAYER_RW LAYER_DIR "/rw"
#define LAYER_MERGED LAYER_DIR "/merged"
#else
#define LAYER_ROOT LAYER_DIR "/root"
#endif
#define EXTENT (4u << 20)
#define MAX_PAGES 1024u
#define PLAN_RECORD 68u
static unsigned char table[MAX_PAGES * PLAN_RECORD], compressed_page[EXTENT + 65536], plain_page[EXTENT];
extern int restore_pr13(int, const void *, size_t, void *, void *, size_t *);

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

#ifdef PR13_OVERLAY
static int mkdirs(const char *path, mode_t mode) {
    char tmp[512];
    size_t len = strlen(path);
    if (!len || len >= sizeof tmp)
        return -1;
    memcpy(tmp, path, len + 1);
    for (char *p = tmp + 1; *p; ++p) {
        if (*p == '/') {
            *p = '\0';
            if (mkdir(tmp, mode) && errno != EEXIST)
                return -1;
            *p = '/';
        }
    }
    return (!mkdir(tmp, mode) || errno == EEXIST) ? 0 : -1;
}

static int apply_whiteouts(const char *root, size_t *out_count, char *sample, size_t sample_size) {
    FILE *list = fopen("/etc/pr13.whiteouts", "re");
    if (!list)
        return -1;
    char line[256];
    size_t count = 0;
    while (fgets(line, sizeof line, list)) {
        size_t len = strlen(line);
        while (len && (line[len - 1] == '\n' || line[len - 1] == '\r'))
            line[--len] = '\0';
        if (!len)
            continue;
        if (line[0] == '/' || strstr(line, "..")) {
            fclose(list);
            return -1;
        }
        char full[512];
        int n = snprintf(full, sizeof full, "%s/%s", root, line);
        if (n <= 0 || n >= (int)sizeof full) {
            fclose(list);
            return -1;
        }
        char *slash = strrchr(full, '/');
        if (!slash) {
            fclose(list);
            return -1;
        }
        *slash = '\0';
        if (mkdirs(full, 0755)) {
            fclose(list);
            return -1;
        }
        *slash = '/';
        if (mknod(full, S_IFCHR | 0000, makedev(0, 0))) {
            fclose(list);
            return -1;
        }
        if (!count && sample && sample_size)
            snprintf(sample, sample_size, "/%s", line);
        ++count;
    }
    fclose(list);
    if (out_count)
        *out_count = count;
    return count > 0 ? 0 : -1;
}

static int mount_overlay_root(size_t page_count, long begin, long first, long end) {
    if (mkdir(LAYER_BOARD, 0755) || mkdir(LAYER_RW, 0755) || mkdir(LAYER_MERGED, 0755))
        return 43;
    if (mount("tmpfs", LAYER_RW, "tmpfs", MS_NODEV | MS_NOSUID, "size=512m,mode=0755") ||
        mkdir(LAYER_RW "/upper", 0755) || mkdir(LAYER_RW "/work", 0755))
        return 44;
    if (mount("/pr13-board", LAYER_BOARD, NULL, MS_BIND, NULL))
        return 45;
    size_t whiteouts = 0;
    char sample[256] = {0};
    if (apply_whiteouts(LAYER_BOARD, &whiteouts, sample, sizeof sample))
        return 46;
    if (mount(NULL, LAYER_BOARD, NULL, MS_REMOUNT | MS_BIND | MS_RDONLY | MS_NOSUID | MS_NODEV, NULL))
        return 47;
    const char *opts = "lowerdir=" LAYER_BOARD ":" LAYER_ROOT
                       ",upperdir=" LAYER_RW "/upper,workdir=" LAYER_RW "/work";
    if (mount("overlay", LAYER_MERGED, "overlay", MS_NODEV | MS_NOSUID, opts))
        return 48;
    struct statvfs fs;
    if (statvfs(LAYER_MERGED, &fs))
        return 49;
    struct stat st;
    if (!sample[0])
        return 50;
    char masked[512];
    snprintf(masked, sizeof masked, LAYER_MERGED "%s", sample);
    if (!lstat(masked, &st) || errno != ENOENT)
        return 50;
    if (stat(LAYER_MERGED "/usr/share/applications/defaults.list", &st) || !S_ISREG(st.st_mode))
        return 51;
    dprintf(1, "PR13 overlay=1 pages=%zu whiteouts=%zu merged=1 ms=%ld first_us=%ld\n",
            page_count, whiteouts, (end - begin) / 1000, end - first);
    return 0;
}
#endif

static int load_layer(void) {
    int plan = open("/etc/pr13.pages", O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    struct stat st;
    if (plan < 0 || fstat(plan, &st) || st.st_size <= 0 ||
        (size_t)st.st_size > sizeof table || (size_t)st.st_size % PLAN_RECORD != 0)
        return 30;
    size_t plan_bytes = (size_t)st.st_size;
    size_t page_count = plan_bytes / PLAN_RECORD;
    if (read(plan, table, plan_bytes) != (ssize_t)plan_bytes || close(plan))
        return 30;
    if (mkdir(LAYER_DIR, 0700) ||
        mount("tmpfs", LAYER_DIR, "tmpfs", MS_NODEV|MS_NOSUID|MS_NOEXEC, "size=2048m,mode=0700") ||
        mkdir(LAYER_ROOT, 0700))
        return 31;
    int fd = open(LAYER_FILE, O_RDWR | O_EXCL | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0 || ftruncate(fd, (off_t)page_count * EXTENT))
        return 32;
    size_t wire = 0;
    long begin = layer_us();
    alarm(PR13_LAYER_SECONDS);
    if (dprintf(1, "PR13 request=1\n") < 0)
        return 33;
    int rc = restore_pr13(fd, table, page_count, compressed_page, plain_page, &wire);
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
    dprintf(1, "PR13 ext4=ro pages=%zu wire=%zu allocated=%llu ms=%ld first_us=%ld\n",
            page_count, wire, (unsigned long long)st.st_blocks*512, (end-begin)/1000, end-first);
#ifdef PR13_OVERLAY
    int ov = mount_overlay_root(page_count, begin, first, end);
    if (ov)
        return ov;
#elif defined(PR13_MEDIA)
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
