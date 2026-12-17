#ifdef WITH_RETAIL_UI
/* The deterministic archive stores zero timestamps. libcontentaction
 * skips an association table whose mtime is still zero. Restore the two
 * factory mtimes on the RAM copies before any PR1.3 client starts. */
static int association_time(const char *path, time_t mtime) {
    const struct timespec stamp[2] = {{0, UTIME_OMIT}, {mtime, 0}};
    return !utimensat(AT_FDCWD, path, stamp, AT_SYMLINK_NOFOLLOW);
}
#endif

/* SmartSearch checks statvfs("/home") before opening its index. Mount
 * the session filesystem there so that it sees the same free space as
 * Tracker and Home. Keep /home root-owned and /home/user private. */
static int make_home(void) {
#ifdef WITH_RETAIL_UI
    if (!association_time("/usr/share/applications/defaults.list", 0x4f7082b2) ||
        !association_time("/usr/share/applications/mimeinfo.cache", 0x4fc11740))
        return 0;
#endif
    const char *name = "/home/user/.calendar/db";
    int from = open(name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    struct stat st;
    if (from < 0 || fstat(from, &st) || !S_ISREG(st.st_mode) || st.st_size != 2315264)
        return 0;
    if (mount("tmpfs", "/home", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
              "mode=0755,size=96m") || mkdir("/home/user", 0700))
        return 0;
    const char *dirs[] = {"/home/user/.config",      "/home/user/.gconf",
                          "/home/user/.cache",       "/home/user/.local",
                          "/home/user/.local/share", "/home/user/.local/share/applications",
#ifdef WITH_RETAIL_UI
                          "/home/user/MyDocs",       "/home/user/MyDocs/.wallpapers",
                          "/home/user/.wallpapers",
#endif
                          "/home/user/.calendar",    NULL};
    for (int i = 0; dirs[i]; ++i)
        if (mkdir(dirs[i], 0700))
            return 0;
    int to = open(name, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (to < 0)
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

#ifdef DESKTOP_CHECK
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
    struct dirent *entry;
    while ((entry = readdir(src))) {
        const char *file = entry->d_name;
        const char *suffix = strrchr(file, '.');
        if (!suffix || strcmp(suffix, ".jpg"))
            continue;
        int from = openat(dirfd(src), file, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
        int to = openat(dst, file, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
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
    return count == 30;
}
#endif
