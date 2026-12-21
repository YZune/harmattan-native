/* Only the isolated UI bridge writes here, on the X11 thread. The writer
 * thread returns its KMS timestamp through the existing job queue. PID 1
 * reads the committed prefix after the bridge has been reaped, including
 * abnormal exits. No paths, titles, touch data or pixels in the stream. */
#ifndef FAJITA_REPLAY_TRACE_H
#define FAJITA_REPLAY_TRACE_H
#include <stdint.h>
#ifdef FAJITA_LINUX_739
#define TRACE_SCANOUT
#define TRACE_VERSION "2"
#define TRACE_PATH "/run/ui-trace-v2"
#else
#define TRACE_VERSION "1"
#define TRACE_PATH "/run/ui-trace"
#endif
#define TRACE_CAP 16384u

enum trace_kind {
    TRACE_SWAP = 1, TRACE_PAGE, TRACE_MAP, TRACE_UNMAP, TRACE_DESTROY,
    TRACE_FRONT, TRACE_STEP, TRACE_IMAGE, TRACE_FINISH,
    TRACE_SOURCE, TRACE_SUBMIT, TRACE_FLIP
};

struct trace_row {
    uint32_t seq, kind, us, a, b, c;
};
struct trace_store {
    uint32_t count;
    struct trace_row rows[TRACE_CAP];
};
_Static_assert(sizeof(struct trace_row) == 24, "unexpected trace layout");

#ifdef TRACE_BRIDGE
#include <sys/mman.h>
static struct trace_store *history;

static int trace_start(void) {
    int fd = open(TRACE_PATH, O_RDWR | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0)
        return 0;
    void *ptr = MAP_FAILED;
    if (!ftruncate(fd, sizeof *history))
        ptr = mmap(NULL, sizeof *history, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (ptr == MAP_FAILED)
        return 0;
    history = ptr;
    return 1;
}

static unsigned trace_now(void) {
    struct timespec when;
    clock_gettime(CLOCK_MONOTONIC, &when);
    return (unsigned)(when.tv_sec * 1000000L + when.tv_nsec / 1000);
}

static void trace_event(unsigned kind, unsigned us, unsigned a, unsigned b, unsigned c) {
    unsigned n = history->count;
    history->rows[n % TRACE_CAP] = (struct trace_row){n+1, kind, us, a, b, c};
    __atomic_store_n(&history->count, n+1, __ATOMIC_RELEASE);
}
#else
static void send_trace(void) {
    static int sent;
    if (sent)
        return;
    sent = 1;
    static struct trace_store history;
    struct stat st;
    int fd = open(TRACE_PATH, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0)
        return;
    int ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && !st.st_uid && st.st_size == sizeof history &&
             read(fd, &history, sizeof history) == sizeof history;
    close(fd);
    if (!ok)
        return;
    unsigned n = history.count < TRACE_CAP ? history.count : TRACE_CAP;
    unsigned bytes = sizeof history.count + n * sizeof history.rows[0];
    unsigned hash = 2166136261u;
    for (unsigned i = 0; i < bytes; ++i)
        hash = (hash ^ ((unsigned char *)&history)[i]) * 16777619u;
    char header[80];
    int len = snprintf(header, sizeof header, "\n---TRACE %s %u---\n", RUN_ID, bytes);
    long deadline = ms() + 1700;
    if (send_record(port, header, len, deadline) && send_record(port, &history, bytes, deadline))
        say("UI_TRACE v=" TRACE_VERSION " count=%u hash=%08x\n", history.count, hash);
}
#endif
#endif
