#ifndef FAJITA_SYSREAD_H
#define FAJITA_SYSREAD_H
/* Small text attributes shared by init and the local display bridge. */
static int get(const char *path, char *buf, size_t len) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    ssize_t n = read(fd, buf, len - 1);
    close(fd);
    if (n < 1)
        return -1;
    buf[n] = 0;
    buf[strcspn(buf, "\r\n")] = 0;
    return 0;
}
#endif
