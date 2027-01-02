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

#ifdef MYDOCS_CHECK
#if !defined(WITH_BOOT_AUDIT) || !defined(WITH_STORAGE_SURVEY) || defined(WITH_STANDALONE) || defined(WITH_RESCUE_COPY)
#error Only a separate RAM storage survey can check userdata
#endif
#endif

static int check_userdata(void) {
    char device[32], pin[65];
    int fd = data_device(device, pin);
    if (fd < 0)
        return 1;
    /* Volatile block-level write protection for this RAM boot. The
     * pinned F2FS driver checks for pending fsync recovery and rejects
     * that case on read-only media. Do not use norecovery to skip it. */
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
        int docs = mydocs_open(root, pin, 1000);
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
    say("MYDOCS ro=1 cp=%u sb=%u encrypted=%d exists=%d free_mib=%llu pin=%s\n",
        cp, sb, !!(flags & FS_ENCRYPT_FL), exists,
        (unsigned long long)fs.f_bavail * fs.f_frsize >> 20, pin);
    return 0;
}
