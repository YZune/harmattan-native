/* Fixed offline replay only. A nonblocking ACM write may be short, even
 * for the image header. Keep one cursor across all fragments and bound
 * each burst so the host can drain its TTY while checking a previous PNG.
 * After a broken record there must be no new header or repeated image. */
static int stream_failed;

static int send_record(int fd, const void *data, size_t n, long deadline) {
    const unsigned char *cursor = data;
    if (stream_failed)
        return 0;
    while (n && ms() < deadline) {
        size_t chunk = n < 4096 ? n : 4096;
        ssize_t sent = write(fd, cursor, chunk);
        if (sent > 0) {
            cursor += sent;
            n -= sent;
            if (!n)
                return 1;
        } else if (sent < 0 && errno != EAGAIN && errno != EINTR)
            break;
        usleep(1800);
    }
    stream_failed = 1;
    return 0;
}
