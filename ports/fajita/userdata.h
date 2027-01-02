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

#ifdef PR13_DATA
#if !defined(PR13_OVERLAY) || !defined(PR13_SETUP) || defined(MYDOCS_CHECK) || defined(UI_CHECK) || \
    (defined(PR13_DATA_RESIDENT) != defined(INSTALLED_DESKTOP)) || \
    (!defined(INSTALLED_DESKTOP) && (!defined(PR13_OFFLINE_DESKTOP) || !defined(WITH_USB)))
#error Only a paired offline data probe or a standalone PR1.3 resident may use the data volume
#endif
#include "data_fs.h"
#include "rom.h"
static int data_active, data_fresh;
extern int store_allowed(unsigned, unsigned, unsigned, uint64_t);
extern int store_attach(int, int, const char *, const char *, int);
extern int store_guest(void);
#ifdef PR13_DATA_RESIDENT
/* The exact candidate is also tried from RAM, while boot_a still has
 * the old tag. A trial never opens userdata or creates a profile. */
extern int store_installed(const unsigned char [64], const char [16]);
static int data_installed(void) {
    const char *const names[] = {"boot_a"};
    char dev[1][8] = {{0}};
    uint64_t size;
    unsigned char h[64];
    if (!find_partitions(names, 1, dev))
        return -1;
    int fd = open_partition(dev[0], &size);
    if (fd < 0)
        return -1;
    int valid = size == BOOT_BYTES && pread(fd, h, sizeof h, 0) == sizeof h;
    close(fd);
    say("%s\n", "PR13-DATA-A/" RUN_ID);
    return valid ? store_installed(h, (char[16]){RUN_ID}) : -1;
}
#define DATA_MODE "resident"
#elif defined(PR13_DATA_WRITE)
#define DATA_MODE "write"
#elif defined(PR13_DATA_READ)
#define DATA_MODE "read"
#elif defined(PR13_DATA_CLEAN)
#define DATA_MODE "clean"
#elif defined(PR13_DATA_RECOVER)
#define DATA_MODE "recover"
#else
#error Missing data mode
#endif

#ifdef PR13_DATA_RECOVER
/* Only the dedicated, paired recovery image has a roll-forward mount.
 * Recheck both the device and its pin at each change of block protection. */
extern int store_recover(const char *, int);
int store_recovery_mount(const char *expected, int readonly) {
    char device[32], pin[65];
    int fd = data_device(device, pin), state = -1;
    if (fd < 0)
        return 0;
    int ok = !strcmp(pin, expected) && !ioctl(fd, BLKROGET, &state) && state == !readonly &&
             !ioctl(fd, BLKROSET, &readonly) && !ioctl(fd, BLKROGET, &state) && state == readonly;
    close(fd);
    return ok && !mount(device, DATA_ROOT, "f2fs", DATA_FLAGS | (readonly ? MS_RDONLY : 0),
                        readonly ? "nodiscard,background_gc=off" :
                        "nodiscard,background_gc=off,fsync_mode=strict,errors=remount-ro");
}

int store_recovery_sync(void) {
    int fd = open(DATA_ROOT, DIR_FLAGS);
    if (fd < 0)
        return 0;
    int ok = !syncfs(fd);
    return !close(fd) && ok;
}

int store_recovery_unmount(void) {
    return !umount(DATA_ROOT);
}
#else
/* Pass only the checked, root-owned Harmattan subtree and the independent
 * MyDocs descriptor. Neither volume root is ever exposed to the guest. */
static int data_tree(int root, const char *pin, int writable) {
    int base = mydocs_directory(root, DATA_NAME, 0);
    int docs = mydocs_open(root, pin, 1000);
    int result = base < 0 || docs < 0 ? -1 :
                 store_attach(base, docs, PR13_DATA_NAME, pin, writable);
    if (docs >= 0)
        close(docs);
    if (base >= 0)
        close(base);
    return result;
}
#endif
#endif

#ifdef MYDOCS_CHECK
#if !defined(WITH_BOOT_AUDIT) || !defined(WITH_STORAGE_SURVEY) || defined(WITH_STANDALONE) || defined(WITH_RESCUE_COPY)
#error Only a separate RAM storage survey can check userdata
#endif
#endif

static int check_userdata(void) {
    char device[32], pin[65];
#ifdef PR13_DATA
#ifdef PR13_DATA_RESIDENT
    int installed = data_installed();
    if (installed != 1)
        return installed;
#endif
    say("PR13_DATA mode=" DATA_MODE "\n");
    char line[4096];
    if (get("/proc/cmdline", line, sizeof line) || strlen(line) >= sizeof line-1 || !rom_slot(line))
        return 6;
#endif
    int fd = data_device(device, pin);
    if (fd < 0)
        return 1;
    /* Volatile block-level write protection for this RAM boot. The
     * pinned F2FS driver checks for pending fsync recovery and rejects
     * that case on read-only media. Do not use norecovery to skip it. */
#ifdef PR13_DATA
    int original;
    if (strcmp(pin, PR13_DATA) || ioctl(fd, BLKROGET, &original) || original) {
        close(fd);
        return 7;
    }
#endif
    int one = 1, protected = 0;
    int ok = !ioctl(fd, BLKROSET, &one) && !ioctl(fd, BLKROGET, &protected) && protected == 1;
    close(fd);
    if (!ok || !data_private_root())
        return 2;
    int mounted = !mount(device, DATA_ROOT, "f2fs", DATA_FLAGS | MS_RDONLY, "nodiscard,background_gc=off");
#ifdef PR13_DATA_RECOVER
    if (mounted) {
        umount(DATA_ROOT);
        return 11;
    }
    if (!store_recover(pin, errno == EROFS))
        return 12;
    say("STORE_RECOVERY id=%s\n", PR13_DATA_NAME);
#else
    if (!mounted)
        return 3;
#endif
    int root = open(DATA_ROOT, DIR_FLAGS), flags = 0;
    struct stat st;
    struct statvfs fs;
    unsigned cp, sb;
    ok = root >= 0 && !fstatvfs(root, &fs) && (fs.f_flag & ST_RDONLY) &&
         !ioctl(root, FS_IOC_GETFLAGS, &flags) && data_status(device, "cp", &cp) &&
         data_status(device, "sb", &sb);
    int exists = ok && !fstatat(root, DATA_NAME, &st, AT_SYMLINK_NOFOLLOW);
    ok = ok && (exists || errno == ENOENT);
#ifdef PR13_DATA_RECOVER
    ok = ok && exists && (cp & 1) && store_allowed(cp, sb, flags & FS_ENCRYPT_FL,
                                                  (uint64_t)fs.f_bavail * fs.f_frsize);
    int docs = ok ? mydocs_open(root, pin, 1000) : -1;
    ok = docs >= 0;
    if (docs >= 0)
        close(docs);
#elif defined(PR13_DATA)
    ok = ok && exists && store_allowed(cp, sb, flags & FS_ENCRYPT_FL,
                                       (uint64_t)fs.f_bavail * fs.f_frsize) &&
         data_tree(root, pin, 0) >= 0;
#else
    if (ok && exists) {
        int docs = mydocs_open(root, pin, 1000);
        ok = docs >= 0;
        if (ok)
            close(docs);
    }
#endif
    if (root >= 0)
        close(root);
    if (umount(DATA_ROOT))
        return 4;
    if (!ok)
        return 5;
#ifdef PR13_DATA_RECOVER
    say("PR13_DATA stage=ready\nPR13_DATA recovered=1\n");
#elif defined(PR13_DATA)
    char second[32], current[65];
    fd = data_device(second, current);
    if (fd < 0)
        return 8;
    int zero = 0;
    ok = !strcmp(second, device) && !strcmp(current, pin) &&
         !ioctl(fd, BLKROSET, &zero) && !ioctl(fd, BLKROGET, &protected) && !protected;
    close(fd);
    if (!ok || mount(device, DATA_ROOT, "f2fs", DATA_FLAGS,
                     "nodiscard,disable_roll_forward,fsync_mode=strict,errors=remount-ro"))
        return 9;
    root = open(DATA_ROOT, DIR_FLAGS);
    int result = root < 0 ? -1 : data_tree(root, pin, 1);
    ok = root >= 0 && !syncfs(root);
    if (root >= 0)
        close(root);
    if (umount(DATA_ROOT) || !ok || result < 0)
        return 10;
    data_active = result > 0;
    data_fresh = result == 2;
    say("PR13_DATA stage=ready\n");
#ifdef PR13_DATA_CLEAN
    say("PR13_DATA discarded=1\n");
#endif
#else
    say("MYDOCS ro=1 cp=%u sb=%u encrypted=%d exists=%d free_mib=%llu pin=%s\n",
        cp, sb, !!(flags & FS_ENCRYPT_FL), exists,
        (unsigned long long)fs.f_bavail * fs.f_frsize >> 20, pin);
#endif
    return 0;
}

#if defined(PR13_DATA_WRITE) || defined(PR13_DATA_READ)
/* Paired diagnostics use only the original clients and session buses.
 * The second boot has no insert or settings-write operation. */
static void data_probe(void) {
#define DATA_CLOCK "/meegotouch/i18n/lc_timeformat24h"
#define DATA_TRACKER "/usr/bin/qdbus", "--literal", "org.freedesktop.Tracker1", \
                     "/org/freedesktop/Tracker1/Resources"
#ifdef PR13_DATA_WRITE
    if (!run("Data set", (char *[]){"/usr/bin/gconftool-2", "-t", "string", "-s", DATA_CLOCK, "12", NULL}, NULL) ||
        !run("Data insert", (char *[]){DATA_TRACKER, "org.freedesktop.Tracker1.Resources.SparqlUpdate",
            "INSERT { <urn:fajita:storage> a nfo:Bookmark ; nie:title 'PR13-persistent-bookmark' . }", NULL}, NULL))
        return;
#endif
    int clock = run("Data clock", (char *[]){"/usr/bin/gconftool-2", "-g", DATA_CLOCK, NULL}, "12\n");
    int tracker = run("Data bookmark", (char *[]){DATA_TRACKER, "org.freedesktop.Tracker1.Resources.SparqlQuery",
        "SELECT ?title WHERE { <urn:fajita:storage> a nfo:Bookmark ; nie:title ?title . }", NULL},
        "PR13-persistent-bookmark");
    say("PR13_DATA files=1 gconf=%d tracker=%d\n", clock, tracker);
#undef DATA_CLOCK
#undef DATA_TRACKER
}
#endif
