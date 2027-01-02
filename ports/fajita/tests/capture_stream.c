/* Short writes and back pressure must not duplicate or splice records. */
#include <assert.h>
#include <errno.h>
#include <string.h>
#include <sys/types.h>
#include "../capture_limits.h"

static long now;
static int calls, fault, fault_after;
static size_t total;
static unsigned char received[FRAME_BYTES_LIMIT], sent_data[FRAME_BYTES_LIMIT];
static long ms(void) { return now; }
static size_t drained;
static void pause_us(int delay) {
#ifdef POWER_CHECK
    if (total > drained)
        assert(total - drained <= 16384);
#endif
    drained = total;
    now += (delay+999)/1000;
}
static ssize_t transmit(int fd, const void *part, size_t n) {
    assert(fd == 3 && n && n <= 4096);
    ++calls;
    if (fault && calls > fault_after) {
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
    /* The first announcement can precede ACM enumeration. Only when
     * no prefix has escaped is a later complete report still possible. */
    fault = EIO;
    assert(send_fragmented(3, sent_data, 5119, 250, 1) == -1);
    assert(!stream_failed && !total);
    fault = EAGAIN;
    assert(!send_fragmented(3, sent_data, 5119, 250, 1));
    assert(!stream_failed && !total);
    fault = calls = now = 0;
    assert(send_fragmented(3, sent_data, 5119, 250, 1));
    assert(total == 5119 && !memcmp(received, sent_data, total));
    calls = total = 0;
#ifdef PR13_UPSTART
    polls = 0;
#endif
    assert(send_record(3, sent_data, 39, 1700));
    assert(send_record(3, sent_data+39, sizeof sent_data-39, 1700));
    assert(total == sizeof received && !memcmp(received, sent_data, total));
#ifdef PR13_UPSTART
    assert(polls > 0 && polls * 2 == now);
#endif
    fault_after = 1;
    for (int i = 0; i < 4; ++i) {
        stream_failed = calls = total = now = 0;
        fault = i % 2 ? EPIPE : EAGAIN;
        assert(!send_fragmented(3, sent_data, 34, 250, i / 2));
        assert(stream_failed && total == 17 && now <= 251);
        int before = calls;
        assert(!send_fragmented(3, sent_data, 5119, 500, 1));
        assert(!send_record(3, sent_data, 36, 500));
        assert(calls == before && total == 17);
    }
    /* A PNG/trace header already reached the host. Even a zero-byte
     * payload failure must not allow a report to occupy those bytes. */
    stream_failed = calls = total = now = fault = 0;
    assert(send_record(3, sent_data, 34, 250));
    fault_after = calls;
    fault = EAGAIN;
    assert(!send_record(3, sent_data, 1024, 500));
    assert(!send_fragmented(3, sent_data, 5119, 750, 1));
    assert(stream_failed && total == 34);
}
