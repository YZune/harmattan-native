#if defined(WITH_RETAIL_UI) && !defined(PR13_OVERLAY)
/* The deterministic archive stores zero timestamps. libcontentaction
 * skips an association table whose mtime is still zero. Restore the two
 * factory mtimes on the RAM copies before any PR1.3 client starts. */
static int association_time(const char *path, time_t mtime) {
    const struct timespec stamp[2] = {{0, UTIME_OMIT}, {mtime, 0}};
    return !utimensat(AT_FDCWD, path, stamp, AT_SYMLINK_NOFOLLOW);
}
#endif

static int copy_calendar(int from) {
    struct stat st;
    if (from < 0 || fstat(from, &st) || !S_ISREG(st.st_mode) || st.st_size != 2315264)
        return 0;
    int to = open("/home/user/.calendar/db", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (to < 0 || fchown(to, 1000, 1000))
        return 0;
    char data[16384];
    off_t count = 0;
    while (count < st.st_size) {
        ssize_t n = read(from, data, sizeof data);
        if (n <= 0 || write(to, data, n) != n)
            return 0;
        count += n;
    }
    return count == st.st_size && !close(from) && !close(to);
}

/* SmartSearch checks statvfs("/home") before opening its index. Mount
 * the session filesystem there so that it sees the same free space as
 * Tracker and Home. Keep /home root-owned and /home/user private. */
static int make_home(void) {
#if defined(WITH_RETAIL_UI) && !defined(PR13_OVERLAY)
    if (!association_time("/usr/share/applications/defaults.list", 0x4f7082b2) ||
        !association_time("/usr/share/applications/mimeinfo.cache", 0x4fc11740))
        return 0;
#endif
#ifndef PR13_OVERLAY
    int from = open("/home/user/.calendar/db", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
#endif
    if (mount("tmpfs", "/home", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
              "mode=0755,size=96m") || mkdir("/home/user", 0700))
        return 0;
    const char *dirs[] = {"/home/user/.config",      "/home/user/.gconf",
                          "/home/user/.cache",       "/home/user/.local",
                          "/home/user/.local/share", "/home/user/.local/share/applications",
#ifdef WITH_RETAIL_UI
                          "/home/user/MyDocs",
                          "/home/user/.wallpapers",
#endif
                          "/home/user/.calendar",    NULL};
    for (int i = 0; dirs[i]; ++i)
        if (mkdir(dirs[i], 0700))
            return 0;
#ifdef WITH_RETAIL_UI
    /* On PR1.3 MyDocs is its own filesystem. GIO-based clients, notably
     * the MAFW renderer's MafwMmcMonitor, reject local playback unless the
     * volume monitor reports file:///home/user/MyDocs as a mount root. */
#ifdef WITH_CAMERA
    /* QCamDiskCalculator needs free blocks from statvfs before capture. */
    if (mount("tmpfs", "/home/user/MyDocs", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, "size=256m") ||
#else
    if (mount("ramfs", "/home/user/MyDocs", "ramfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) ||
#endif
        mkdir("/home/user/MyDocs/.wallpapers", 0700))
        return 0;
#endif
#ifdef PR13_OVERLAY
    return 1; /* The Calendar seed arrives with the verified PR1.3 layer. */
#else
    return copy_calendar(from);
#endif
}

#ifdef PROBE_MEDIA
/* Install the two unmodified local sounds next to a relative M3U, before
 * Tracker's first pass, in this replay's disposable user volume only. */
static int seed_playlist(void) {
    const char *names[] = {"tone3.mp3", "tone4.mp3", "MediaTest.m3u"};
    if (getuid() != 1000 || mkdir("/home/user/MyDocs/Music", 0700))
        return 0;
    int src = open("/etc", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    int dst = open("/home/user/MyDocs/Music", O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    for (unsigned i = 0; i < sizeof names / sizeof *names; ++i) {
        int from = openat(src, names[i], O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        int to = openat(dst, names[i], O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
        if (from < 0 || to < 0)
            return 0;
        char data[16384];
        ssize_t n;
        while ((n = read(from, data, sizeof data)) > 0)
            if (write(to, data, n) != n)
                return 0;
        if (n < 0 || close(from) || close(to))
            return 0;
    }
    return !close(src) && !close(dst);
}
#endif

#ifdef PROBE_VIDEO
/* Leave discovery and metadata extraction to PR1.3. The silent local
 * sample is copied into the session movie directory before the miner. */
static int seed_videos(void) {
    if (getuid() != 1000 || mkdir("/home/user/MyDocs/Movies", 0700))
        return 0;
    int from = open("/etc/Sample.avi", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    int to = open("/home/user/MyDocs/Movies/Sample.avi", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (from < 0 || to < 0)
        return 0;
    char data[16384];
    ssize_t n;
    int ok = 1;
    while (ok && (n = read(from, data, sizeof data)) > 0)
        ok = write(to, data, n) == n;
    if (n < 0 || (n == 0 && ok))
        ok = n == 0;
    if (close(from) || close(to))
        ok = 0;
    return ok;
}
#endif

#ifdef PROBE_OFFICE
/* Leave indexing and access times to PR1.3. The miner runs as the
 * desktop user and sees the two files before its initial discovery. */
static int seed_documents(void) {
    if (getuid() != 1000 || mkdir("/home/user/MyDocs/Documents", 0700))
        return 0;
    const char *src[] = {"/etc/Alpha.odt", "/etc/Beta.pdf"};
    const char *dst[] = {"/home/user/MyDocs/Documents/Alpha.odt", "/home/user/MyDocs/Documents/Beta.pdf"};
    for (int i = 0; i < 2; ++i) {
        int from = open(src[i], O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        int to = open(dst[i], O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
        char data[4096];
        ssize_t n;
        if (from < 0 || to < 0 || (n = read(from, data, sizeof data)) <= 0 || n == sizeof data ||
            write(to, data, n) != n || close(from) || close(to))
            return 0;
    }
    return 1;
}
#endif

#if defined(FAJITA_LINUX_739) && defined(DESKTOP_CHECK)
#include "gallery_seed.h"
#endif
#if defined(DESKTOP_CHECK) || defined(PROBE_SHARE) || defined(PROBE_MEDIA)
/* The Gallery may edit and delete its pictures. Copy the stock JPEGs into
 * the session tmpfs as the desktop user, keeping the lock assets intact. */
static int seed_pictures(void) {
    if (getuid() != 1000 || mkdir("/home/user/MyDocs/Pictures", 0700))
        return 0;
    DIR *src = opendir("/usr/share/backgrounds");
    int dst = open("/home/user/MyDocs/Pictures", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (!src || dst < 0)
        return 0;
    int count = 0;
#if defined(FAJITA_LINUX_739) && defined(DESKTOP_CHECK)
    char files[GALLERY_COUNT][GALLERY_NAME];
    if (!gallery_seed_order(src, files))
        return 0;
#ifdef PR13_OVERLAY
    /* A private sibling on the same RAM volume. Only Autumn from the
     * tied group enters Pictures before the miner's initial discovery. */
    if (mkdir(GALLERY_WAITING, 0700))
        return 0;
    int pending = open(GALLERY_WAITING, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (pending < 0)
        return 0;
#endif
    while (count < GALLERY_COUNT) {
        const char *file = files[count];
#else
    struct dirent *entry;
    while ((entry = readdir(src))) {
        const char *file = entry->d_name;
        const char *suffix = strrchr(file, '.');
        if (!suffix || strcmp(suffix, ".jpg"))
            continue;
#endif
        int from = openat(dirfd(src), file, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
        int target = dst;
#if defined(PR13_OVERLAY) && defined(DESKTOP_CHECK)
        int tie = gallery_tie(file);
        if (tie > 0 && tie < GALLERY_TIED)
            target = pending;
#endif
        int to = openat(target, file, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
        if (from < 0 || to < 0)
            return 0;
        char data[16384];
        ssize_t n;
        while ((n = read(from, data, sizeof data)) > 0)
            if (write(to, data, n) != n)
                return 0;
        /* Factory mtime in the PR1.3 filesystem, also used for ordering. */
        const struct timespec stamp[2] = {{0x4eba8b19, 0}, {0x4eba8b19, 0}};
        if (n || futimens(to, stamp) || close(from) || close(to))
            return 0;
        ++count;
    }
    closedir(src);
    close(dst);
#if defined(PR13_OVERLAY) && defined(DESKTOP_CHECK)
    if (close(pending))
        return 0;
#endif
    return count == 30;
}
#endif
