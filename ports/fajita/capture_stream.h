/* A nonblocking ACM write may be short, even
 * for the image header. Keep one cursor across all fragments and bound
 * each burst so the host can drain its TTY while checking a previous PNG.
 * After a broken record there must be no new header or repeated image. */
static int stream_failed;

static int send_fragmented(int fd, const void *data, size_t n, long deadline, int connecting) {
    const unsigned char *cursor = data;
    if (stream_failed)
        return 0;
#ifdef WITH_BILINEAR
    /* A filtered PNG plus its X source can exceed 3 MiB. At one 4 KiB
     * fragment per sleep the sender alone can run out of time. Keep the
     * same deadline and short writes. Power drains queued frames after
     * the timed holds. Limit those bursts to one 16 KiB host read. */
#ifdef POWER_CHECK
    const unsigned burst_limit = 4;
#else
    const unsigned burst_limit = 8;
#endif
    unsigned burst = 0;
#endif
    while (n && ms() < deadline) {
        size_t chunk = n < 4096 ? n : 4096;
        ssize_t sent = write(fd, cursor, chunk);
        if (sent > 0) {
            cursor += sent;
            n -= sent;
            if (!n)
                return 1;
#ifdef WITH_BILINEAR
            if (++burst < burst_limit)
                continue;
#endif
        } else if (sent < 0 && errno != EAGAIN && errno != EINTR) {
            if (connecting && cursor == data)
                return -1;
            break;
        }
#ifdef WITH_BILINEAR
        burst = 0;
#endif
#ifdef PR13_UPSTART
        up_heartbeat_poll();
#endif
        usleep(1800);
    }
    /* The boot supervisor starts advertising before ACM is connected.
     * Only an entirely unwritten announcement may wait for enumeration.
     * Any partial BEGIN locks the same stream as a broken PNG or trace. */
    stream_failed = !connecting || cursor != data;
    return 0;
}

static int send_record(int fd, const void *data, size_t n, long deadline) {
    return send_fragmented(fd, data, n, deadline, 0);
}
