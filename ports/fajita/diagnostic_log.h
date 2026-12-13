/* Bounded excerpts for the diagnostic image only. Reserve a terminator even for a full read. */
#include <sys/stat.h>

static void readlog(const char *name, int max) {
    char buf[1130];
    if (max <= 0)
        return;
    if ((size_t)max >= sizeof buf)
        max = (int)sizeof buf - 1;
    int f = open(name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (f < 0)
        return;
    struct stat st;
    if (fstat(f, &st) || !S_ISREG(st.st_mode)) {
        close(f);
        return;
    }
    ssize_t n = read(f, buf, max);
    if (n > 0) {
        buf[n] = 0;
        say("%s: %s\n", name, buf);
    }
    if (st.st_size > max && lseek(f, st.st_size > 1050 ? st.st_size - 1050 : 0, SEEK_SET) >= 0) {
        ssize_t len = read(f, buf, 1050);
        if (len > 0) {
            buf[len] = 0;
            say("tail: %s\n", buf);
        }
    }
    close(f);
}
