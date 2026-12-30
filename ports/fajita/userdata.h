/* The paired phone's existing, single-device F2FS only. Do not probe
 * filesystem contents or try other partitions, repairs or formats. */
#include "slot_plan.h"
#include "disk_digest.h"
#include "mydocs.h"
#include <sys/statvfs.h>

#define DATA_BYTES 118112366592ULL
#define DATA_PARENT "/run/fajita-data"
#define DATA_ROOT DATA_PARENT "/volume"
#define DATA_FLAGS (MS_NODEV | MS_NOSUID | MS_NOEXEC | MS_NOATIME)

static int data_device(char *path, char *pin) {
    const char *const labels[] = {"boot_a", "boot_b", "userdata"};
    char devices[3][8] = {{0}};
    struct boot_gpt g = {0};
    if (!find_partitions(labels, 3, devices) || !devices[2][0] ||
        boot_parent(devices, &g) || !paired_slots(&g, 7, 1))
        return -1;
    uint64_t bytes;
    int fd = open_partition(devices[2], &bytes);
    if (fd < 0)
        return -1;
    /* linux/f2fs_fs.h. Check both superblocks and reject device lists
     * before the filesystem driver can open a second block device. */
    unsigned char a[3072], b[3072];
    if (bytes != DATA_BYTES || pread(fd, a, sizeof a, 1024) != sizeof a ||
        pread(fd, b, sizeof b, 5120) != sizeof b || memcmp(a, b, sizeof a) ||
        gpt_u32(a) != 0xf2f52010 || gpt_u32(a+16) != 12 || a[2201] ||
        !gpt_u64(a+36) || gpt_u64(a+36) > bytes / 4096 ||
        !memcmp(a+108, (unsigned char[16]){0}, 16)) {
        close(fd);
        return -1;
    }
    /* Bind to this filesystem's geometry, UUID, features and boot GPT.
     * The private receipt never contains raw UUIDs or partition bytes. */
    int hash = digest_open();
    if (hash < 0 || !digest_more(hash, a, 124) || !digest_more(hash, a+2180, 4) ||
        !digest_more(hash, g.head[0]+56, 16) || !digest_end(hash, pin)) {
        close(fd);
        return -1;
    }
    snprintf(path, 32, "/dev/%s", devices[2]);
    return fd;
}

static int data_status(const char *device, const char *field, unsigned *flags) {
    char path[96], value[32], extra;
    snprintf(path, sizeof path, "/sys/fs/f2fs/%s/stat/%s_status", device+5, field);
    return !get(path, value, sizeof value) && sscanf(value, "%x%c", flags, &extra) == 1;
}

static int data_private_root(void) {
    /* /data on Android may belong to uid 1000, also the desktop user.
     * Keep its parent root-only even while attaching/detaching the mount. */
    return !mkdir(DATA_PARENT, 0700) && !mkdir(DATA_ROOT, 0700);
}

#ifdef MYDOCS_PIN
#if !defined(INSTALLED_DESKTOP) || !defined(WITH_COMPANION) || defined(MYDOCS_CHECK) || defined(WITH_USB)
#error Only a paired installed A desktop can mount MyDocs
#endif

/* The trial runs the very same binary, but the previous image still
 * occupies boot_a. Do not even open userdata during that trial. */
static int installed_mydocs(void) {
    static const char tag[] = "MYDOCS-A/" RUN_ID;
    const char *const labels[] = {"boot_a"};
    char device[1][8] = {{0}};
    if (!find_partitions(labels, 1, device))
        return -1;
    uint64_t bytes;
    unsigned char header[64];
    int fd = open_partition(device[0], &bytes);
    if (fd < 0)
        return -1;
    int ok = bytes == BOOT_BYTES && pread(fd, header, sizeof header, 0) == sizeof header &&
             !memcmp(header, "ANDROID!", 8) && gpt_u32(header+36) == 4096 && !gpt_u32(header+40);
    close(fd);
    if (!ok)
        return -1;
    /* Keep the whole marker visible to the independent image verifier. */
    say("%s\n", tag);
    char board[16] = RUN_ID;
    return !memcmp(header+48, board, sizeof board);
}
#endif

#ifdef MYDOCS_CHECK
#if !defined(WITH_BOOT_AUDIT) || !defined(WITH_STORAGE_SURVEY) || defined(WITH_STANDALONE) || defined(WITH_RESCUE_COPY)
#error Only a separate RAM storage survey can check userdata
#endif
#endif

static int check_userdata(void) {
    char device[32], pin[65];
#ifdef MYDOCS_PIN
    int installed = installed_mydocs();
    if (installed != 1)
        return installed;
#endif
    int fd = data_device(device, pin);
    if (fd < 0)
        return 1;
    /* Volatile block-level write protection for this RAM boot. The
     * pinned F2FS driver checks for pending fsync recovery and rejects
     * that case on read-only media. Do not use norecovery to skip it. */
#ifdef MYDOCS_PIN
    int original;
    if (strcmp(pin, MYDOCS_PIN) || ioctl(fd, BLKROGET, &original) || original) {
        close(fd);
        return 6;
    }
#endif
    int one = 1, protected = 0;
    int ok = !ioctl(fd, BLKROSET, &one) && !ioctl(fd, BLKROGET, &protected) && protected == 1;
    close(fd);
    if (!ok || !data_private_root())
        return 2;
    if (mount(device, DATA_ROOT, "f2fs", DATA_FLAGS | MS_RDONLY, "nodiscard,background_gc=off"))
        return 3;
    int root = open(DATA_ROOT, DIR_FLAGS), flags = 0;
    struct stat st;
    struct statvfs fs;
    unsigned cp, sb;
    ok = root >= 0 && !fstatvfs(root, &fs) && (fs.f_flag & ST_RDONLY) &&
         !ioctl(root, FS_IOC_GETFLAGS, &flags) && data_status(device, "cp", &cp) &&
         data_status(device, "sb", &sb);
    int exists = ok && !fstatat(root, DATA_NAME, &st, AT_SYMLINK_NOFOLLOW);
    ok = ok && (exists || errno == ENOENT);
    if (ok && exists) {
        int docs = mydocs_open(root, pin, 1000, 0);
        ok = docs >= 0;
        if (ok)
            close(docs);
    }
    if (root >= 0)
        close(root);
    if (umount(DATA_ROOT))
        return 4;
    if (!ok)
        return 5;
#ifdef MYDOCS_CHECK
    say("MYDOCS ro=1 cp=%u sb=%u encrypted=%d exists=%d free_mib=%llu pin=%s\n",
        cp, sb, !!(flags & FS_ENCRYPT_FL), exists,
        (unsigned long long)fs.f_bavail * fs.f_frsize >> 20, pin);
#else
    /* Only accept normal checkpoints. The RO kernel mount also checked
     * for pending fsync records even if CP_UMOUNT_FLAG was absent. */
    say(MYDOCS_CREATE ? "MYDOCS create=1\n" : "MYDOCS create=0\n");
    if (!cp || (cp & ~0x5c5U) || sb || (flags & FS_ENCRYPT_FL) ||
        (!exists && !MYDOCS_CREATE) || !fs.f_bavail)
        return 7;
    char current[65], path[32];
    fd = data_device(path, current);
    if (fd < 0)
        return 8;
    int zero = 0;
    ok = !strcmp(current, pin) && !strcmp(path, device) &&
         !ioctl(fd, BLKROSET, &zero) && !ioctl(fd, BLKROGET, &protected) && !protected;
    close(fd);
    if (!ok || mount(device, DATA_ROOT, "f2fs", DATA_FLAGS,
                     "nodiscard,disable_roll_forward,fsync_mode=strict,errors=remount-ro"))
        return 9;
    root = open(DATA_ROOT, DIR_FLAGS);
    int docs = root < 0 ? -1 : mydocs_open(root, pin, 1000, MYDOCS_CREATE);
    int attached = 0;
    if (docs >= 0) {
        snprintf(path, sizeof path, "/proc/self/fd/%d", docs);
        attached = !mount(path, MYDOCS_PATH, NULL, MS_BIND, NULL);
        close(docs);
    }
    if (root >= 0)
        close(root);
    if (umount(DATA_ROOT) || !attached)
        return 10;
#ifdef PR13_UPSTART
    /* Do not announce persistence if the services still see the RAM
     * directory instead of the authenticated subtree. */
    struct stat guest;
    if (stat(MYDOCS_PATH, &st) || stat("/proc/1/root" MYDOCS_PATH, &guest) ||
        st.st_dev != guest.st_dev || st.st_ino != guest.st_ino)
        return 12;
#endif
    int marker = open("/run/mydocs-persistent", O_CREAT | O_EXCL | O_CLOEXEC | O_WRONLY, 0444);
    if (marker < 0 || close(marker))
        return 11;
#endif
    return 0;
}
