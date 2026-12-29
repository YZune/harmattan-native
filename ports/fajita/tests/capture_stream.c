/* Short writes and back pressure must not duplicate or splice records. */
#include <assert.h>
#include <errno.h>
#include <string.h>
#include <sys/types.h>
#include "../capture_limits.h"

static long now;
static int calls, fault;
static size_t total;
static unsigned char received[FRAME_BYTES_LIMIT], sent_data[FRAME_BYTES_LIMIT];
static long ms(void) { return now; }
static void pause_us(int delay) { now += (delay+999)/1000; }
static ssize_t transmit(int fd, const void *part, size_t n) {
    assert(fd == 3 && n && n <= 4096);
    ++calls;
    if (fault && calls > 1) {
        errno = fault;
        return -1;
    }
    if (calls % 19 == 0 || calls % 23 == 0) {
        errno = calls % 19 ? EAGAIN : EINTR;
        return -1;
    }
    if (calls % 3 == 1 && n > 1)
        n /= 2;
    assert(total + n <= sizeof received);
    memcpy(received+total, part, n);
    total += n;
    return n;
}
#ifdef WITH_BILINEAR
#define PR13_UPSTART 1
static int polls;
static void up_heartbeat_poll(void) { ++polls; }
#endif
#define write transmit
#define usleep pause_us
#include "../capture_stream.h"

int main(void) {
    for (size_t i = 0; i < sizeof sent_data; ++i)
        sent_data[i] = (unsigned char)(i*7 + i/97);
    assert(send_record(3, sent_data, 39, 1700));
    assert(send_record(3, sent_data+39, sizeof sent_data-39, 1700));
    assert(total == sizeof received && !memcmp(received, sent_data, total));
#ifdef PR13_UPSTART
    assert(polls > 0 && polls * 2 == now);
#endif
    for (int i = 0; i < 2; ++i) {
        stream_failed = calls = total = now = 0;
        fault = i ? EPIPE : EAGAIN;
        assert(!send_record(3, sent_data, 34, 250));
        assert(stream_failed && total == 17 && now <= 251);
        int before = calls;
        assert(!send_record(3, sent_data, 36, 500));
        assert(calls == before && total == 17);
    }
}
