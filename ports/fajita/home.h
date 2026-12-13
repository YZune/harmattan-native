/* ramfs can report no available space to Home's event store. Give just this
 * session a bounded, writable tmpfs and seed the factory-empty calendar. */
static int make_home(void) {
    const char *name = "/home/user/.calendar/db";
    int from = open(name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    struct stat st;
    if (from < 0 || fstat(from, &st) || !S_ISREG(st.st_mode) || st.st_size != 2315264)
        return 0;
    if (mount("tmpfs", "/home/user", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
              "mode=0700,size=96m"))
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
