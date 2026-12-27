/* Exercise the actual queue with independently held fences and fb writes.
 * No Vulkan headers, display, filesystem markers or timing sleeps required. */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
#define WITH_HARDWARE 1
#include "../presentation.h"
#include "../source_cache.h"
#include "../frame_time.h"

enum { FRAME_SLOTS = 2, VK_SUCCESS = 0, VK_TIMEOUT = 2 };
#ifdef DIRECT_SCANOUT
enum { FRAME_TARGETS = 3 };
#else
enum { FRAME_TARGETS = FRAME_SLOTS };
#endif
#ifdef SETTINGS_CHECK
enum { FRAME_BYTES = W*H*4 };
#else
enum { FRAME_BYTES = H };
#endif
typedef int VkResult;
struct gpu_slot {
#ifdef DIRECT_SCANOUT
    struct { void *data; } input;
#endif
    struct { unsigned char data[FRAME_BYTES]; } output;
    struct rows groups;
};
static struct gpu_slot slots[FRAME_TARGETS];
static int stride = 1, device, gpu_frames, gpu_off, gpu_step, gpu_result, partial_frames;
static int updates, unverified, real_events;
static long gpu_elapsed;
static unsigned char frame[FRAME_BYTES], panel[H];
#ifdef SETTINGS_CHECK
static unsigned char active[W*H*4];
static const char *sheet = "cancel";
static struct {
    int front;
    unsigned char *data[1];
} pages = {0, {active}};
static int front_active(void) { return 1; }
#endif
static int submits, waits, writes, checks;
static int bad_fence, bad_pixels, bad_write, bad_submit, bad_check;
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t changed = PTHREAD_COND_INITIALIZER;
static int hold, writing;
static int gpu_init(void) { return device = 1; }
static void scale_reference(void) { memcpy(frame, previous, H); }
static int readback(const unsigned char *pixels) {
    ++checks;
    return !bad_check && !memcmp(pixels, panel, H);
}
static int gpu_submit(struct gpu_slot *s, const unsigned char *p, struct rows r) {
    assert(s == slots + submits % FRAME_TARGETS);
    ++submits;
    memcpy(s->output.data+r.begin, p+r.begin, r.end-r.begin);
    s->output.data[1] ^= bad_pixels;
    s->groups = r;
    return !bad_submit;
}
static int gpu_finish(struct gpu_slot *s) {
    assert(s == slots + waits % FRAME_TARGETS);
    ++waits;
    pthread_mutex_lock(&gate);
    while (hold == 1)
        pthread_cond_wait(&changed, &gate);
    pthread_mutex_unlock(&gate);
    return bad_fence ? VK_TIMEOUT : VK_SUCCESS;
}
static int write_rows(const unsigned char *pixels, struct rows r) {
    pthread_mutex_lock(&gate);
    writing = 1;
    pthread_cond_signal(&changed);
    while (hold == 2)
        pthread_cond_wait(&changed, &gate);
    pthread_mutex_unlock(&gate);
    ++writes;
    if (bad_write)
        return 0;
#ifdef DIRECT_SCANOUT
    if (pixels != frame)
        r = (struct rows){0, H};
#endif
    memcpy(panel + r.begin, pixels + r.begin, r.end - r.begin);
    return 1;
}
#if defined(FAJITA_LINUX_739) && defined(DIRECT_SCANOUT)
#include <fcntl.h>
#include <poll.h>
/* Simulate Linux pipe2 on hosts without it. */
static int make_test_pipe(int fds[2], int flags) {
    assert(flags == (O_NONBLOCK | O_CLOEXEC));
    if (pipe(fds))
        return -1;
    for (int i = 0; i < 2; ++i) {
        assert(!fcntl(fds[i], F_SETFL, O_NONBLOCK));
        assert(!fcntl(fds[i], F_SETFD, FD_CLOEXEC));
    }
    return 0;
}
#define pipe2 make_test_pipe
#endif
#define unlink(path) ((void)0)
#define open(...) (-1)
#define access(...) 0
/* Release a held framebuffer write only when the producer actually waits
 * for a slot. The writer signals completion under the output mutex. */
static pthread_t producer;
static int release_on_wait;
static int slot_wait(pthread_cond_t *cond, pthread_mutex_t *mutex) {
    if (pthread_equal(pthread_self(), producer) && release_on_wait) {
        pthread_mutex_lock(&gate);
        assert(writing && hold == 2);
        hold = release_on_wait = 0;
        pthread_cond_signal(&changed);
        pthread_mutex_unlock(&gate);
    }
    return pthread_cond_wait(cond, mutex);
}
#define pthread_cond_wait slot_wait
#include "../scanout.h"
#undef pthread_cond_wait

#if defined(FAJITA_LINUX_739) && defined(DESKTOP_CHECK)
static int sampled;
static void inspect_waiting_keyboard(long now) {
    assert(now < keyboard_until && pthread_equal(pthread_self(), producer));
    /* Sampling must never hold the mutex needed by the scanout writer. */
    assert(!pthread_mutex_trylock(&output.mutex));
    pthread_mutex_unlock(&output.mutex);
    ++sampled;
    pthread_mutex_lock(&gate);
    assert(hold == 2 && writing);
    hold = 0;
    keyboard_until = 0;
    pthread_cond_signal(&changed);
    pthread_mutex_unlock(&gate);
}
#endif

static int send_row(int n) {
    assert(prepare_source_read(0));
    unsigned char *dest = (unsigned char *)rotation_target();
#if defined(DIRECT_SCANOUT) && defined(FAJITA_LINUX_739)
    if (output.running && !gpu_off) {
        assert(dest && dest == slots[submits % FRAME_TARGETS].input.data);
        /* Discard a read and write a new scene into the same spare slot. */
        memset(dest, 0xaa, H);
        assert((void *)rotation_target() == dest);
        assert(previous != dest);
        memcpy(dest, previous, H);
        dest[n] = n;
        assert(remember_source(dest, WIDTH * 4, 0, dest).end && previous == dest);
    } else
#endif
    {
        assert(!dest && previous == saved_source);
        saved_source[n] = n;
    }
    return show((struct rows){n, n+1}, 0, frame_us(), dest ? dest : previous);
}

#ifdef FAJITA_LINUX_739
#include "../ime_deadline.h"

/* The same two input deadlines are exercised with real XDamage in observer.h. */
static void check_input_deadlines(void) {
    struct ime_deadlines q = {0};
    const long tick = 123456000;
    const unsigned stamp = tick / 1000;
    ime_update(&q, stamp);
    assert(ime_budget(&q, tick + 1200, tick, 12) == 10800);
    assert(!ime_budget(&q, tick + 1300, tick, 12));
    ime_update(&q, stamp);
    assert(ime_budget(&q, tick + 1200, tick - 10000, 12) == 800);
    ime_update(&q, stamp);
    assert(!ime_budget(&q, tick + 12000, tick + 7000, 12));
    ime_update(&q, stamp);
    assert(!ime_budget(&q, tick - 100, tick - 200, 12));
    ime_update(&q, stamp);
    assert(!ime_budget(&q, tick + 500, tick - 12000, 12));

    /* Two updates before the first free slot. A third at the next slot
     * may not restart either deadline. Do not re-arm on extra rectangles. */
    ime_update(&q, stamp);
    ime_update(&q, stamp + 11);
    assert(!ime_budget(&q, tick + 13500, tick + 13000, 12));
    ime_update(&q, stamp + 30);
    ime_update(&q, stamp + 31);
    assert(!ime_budget(&q, tick + 31500, tick + 31000, 12));
    assert(ime_budget(&q, tick + 32000, tick + 31000, 12) == 10000);
    assert(!ime_budget(&q, tick + 33000, tick + 31000, 12));
    ime_update(&q, stamp + 35);
    ime_update(&q, stamp + 35);
    assert(ime_budget(&q, tick + 37000, tick + 36000, 12) == 10000);
    assert(!ime_budget(&q, tick + 38000, tick + 36000, 12));

    if (sizeof(long) == 8) {
        ime_update(&q, UINT32_MAX);
        assert(ime_budget(&q, 4294967296500L, 4294967296000L, 12) == 10500);
        ime_update(&q, UINT32_MAX - 2);
        ime_update(&q, 1);
        assert(ime_budget(&q, 4294967297500L, 4294967297000L, 12) == 7500);
        assert(ime_budget(&q, 4294967300500L, 4294967299000L, 12) == 8500);
        assert(!ime_budget(&q, 4294967301000L, 4294967300000L, 12));
    }
}
#endif

static int comparisons;
static bool compare_slot(uint32_t index) {
    ++comparisons;
    return index == 1;
}

static void completion_status(void) {
    struct gpu_completion gpu = scanout_finish(VK_TIMEOUT, 51, 0, true, compare_slot);
    assert(gpu.result == VK_TIMEOUT && gpu.failure_step == 51 && !comparisons);
    gpu = scanout_finish(-4, 52, 0, true, compare_slot);
    assert(gpu.result == -4 && gpu.failure_step == 52 && !comparisons);
    gpu = scanout_finish(VK_SUCCESS, 53, 0, false, compare_slot);
    assert(!gpu.result && !gpu.failure_step && !comparisons);
    gpu = scanout_finish(VK_SUCCESS, 54, 0, true, compare_slot);
    assert(!gpu.result && gpu.failure_step == -1 && comparisons == 1);
    gpu = scanout_finish(VK_SUCCESS, 55, 1, true, compare_slot);
    assert(!gpu.result && !gpu.failure_step && comparisons == 2);
}

int main(int argc, char **argv) {
    assert(argc == 2);
    alarm(5);
    completion_status();
    producer = pthread_self();
#ifdef DIRECT_SCANOUT
    static uint32_t input[FRAME_TARGETS][WIDTH * HEIGHT];
    for (unsigned i = 0; i < FRAME_TARGETS; ++i)
        slots[i].input.data = input[i];
#endif
#ifdef FAJITA_LINUX_739
    check_input_deadlines();
#endif
#ifdef SETTINGS_CHECK
    stride = W*4;
    saved_source[(42*WIDTH + 1)*4] = 255;
    scale_bilinear(active, stride, previous, WIDTH*4);
    assert(motion_tag(active, stride, TAG_PANEL) != motion_tag(previous, WIDTH*4, TAG_UPRIGHT));
    assert(show((struct rows){0,H}, 1, frame_us(), previous));
    active[panel_y(42)*stride + 4*panel_x(1)] ^= 1;
    assert(show((struct rows){0,H}, 1, frame_us(), previous));
    stop_writer();
    return 0;
#endif
    if (!strcmp(argv[1], "cpu")) {
        gpu_off = 1;
        assert(send_row(4) && panel[4] == 4 && !submits);
        return 0;
    }
    /* First GPU update is a checked dispatch, even when the row is small. */
    assert(send_row(1) && checks == 1 && gpu_frames == 1 && updates == 1);
    if (!strcmp(argv[1], "mismatch")) {
        bad_pixels = 1;
        saved_source[2] = 2;
        assert(show((struct rows){2,3}, 1, frame_us(), previous));
        assert(gpu_off && gpu_frames == 1 && writes == 2 && checks == 2 && panel[2] == 2);
    } else if (!strcmp(argv[1], "checked")) {
        for (int i = 2; i <= 4; ++i) {
            saved_source[i] = i;
            assert(show((struct rows){i,i+1}, 1, frame_us(), previous));
            assert(checks == i && !memcmp(panel, previous, H));
        }
    } else if (!strcmp(argv[1], "submit")) {
        bad_submit = 1;
        assert(send_row(2) && gpu_off && writes == 2 && waits == 1 && panel[2] == 2);
        assert(previous == saved_source);
    } else if (!strcmp(argv[1], "recover-read")) {
        bad_submit = bad_check = 1;
        assert(!send_row(2) && gpu_off && writes == 2 && checks == 2);
        assert(!retire_frames(0) && !prepare_source_read(0) && writes == 2 && !occupied_slots());
    } else if (!strcmp(argv[1], "submit-pending") || !strcmp(argv[1], "submit-after-write-failure")) {
        bad_write = !strcmp(argv[1], "submit-after-write-failure");
        writing = 0;
        hold = 2;
        assert(send_row(2));
        pthread_mutex_lock(&gate);
        while (!writing)
            pthread_cond_wait(&changed, &gate);
        pthread_mutex_unlock(&gate);
        /* The younger submission fails before the older page is acknowledged.
         * A display failure must win, even when a CPU repaint was requested. */
        bad_submit = release_on_wait = 1;
        assert(send_row(3) == !bad_write);
        assert(!release_on_wait && !occupied_slots() && !output.running && waits == 2);
        if (bad_write)
            assert(!gpu_off && !retire_frames(0) && writes == 2 && checks == 1);
        else
            assert(gpu_off && gpu_frames == 2 && writes == 3 && checks == 2 &&
                   !memcmp(panel, previous, H));
    } else if (!strcmp(argv[1], "read")) {
        bad_check = 1;
        assert(!show((struct rows){0,H}, 1, frame_us(), previous) && !retire_frames(0));
    } else {
        bad_fence = !strcmp(argv[1], "timeout");
        bad_write = !strcmp(argv[1], "write");
        hold = 1;
        writing = 0;
        assert(send_row(2) && send_row(3));
        assert(peak == 2 && submits == 3 && occupied_slots() == 2);
        pthread_mutex_lock(&gate);
        if (!bad_fence) {
            hold = 2;
            pthread_cond_signal(&changed);
            while (!writing)
                pthread_cond_wait(&changed, &gate);
            /* Signalling a fence cannot release a slot during fb I/O. */
            assert(retire_frames(2) && occupied_slots() == 2 && panel[2] == 0);
#if defined(FAJITA_LINUX_739) && defined(DESKTOP_CHECK)
            if (!strcmp(argv[1], "observe")) {
                pthread_mutex_unlock(&gate);
                long start = frame_us();
                assert(keyboard_wait_us(start) < 0);
                keyboard_until = start / 1000 + 1000;
                keyboard_observed(start);
                /* A poll, a full queue and repaint pacing must share
                 * the original sample deadline, including the X read. */
                assert(keyboard_wait_us(start) == 2000);
                assert(keyboard_wait_us(start + 1100) == 900);
                assert(keyboard_wait_us(start + 1900) == 100);
                assert(keyboard_wait_us(start + 2200) == 0);
                assert(keyboard_wait_us(keyboard_until * 1000) < 0);
                assert(prepare_source_read(0) && sampled == 1 && totals.block_us > 0);
                assert(keyboard_wait_us(frame_us()) < 0);
                assert(prepare_source_read(1) && panel[2] == 2 && panel[3] == 3);
                stop_writer();
                return 0;
            }
#endif
#if defined(FAJITA_LINUX_739) && defined(DIRECT_SCANOUT)
            if (!strcmp(argv[1], "input")) {
                int contact[2];
                assert(!make_test_pipe(contact, O_NONBLOCK | O_CLOEXEC));
                for (int i = 0; i < 32; ++i) {
                    /* A blocked flip must not delay evdev, consume data,
                     * advance the queue or replace either pending page. */
                    assert(write(contact[1], &i, sizeof i) == sizeof i);
                    assert(input_before_slot(contact[0]));
                    int got;
                    assert(read(contact[0], &got, sizeof got) == sizeof got && got == i);
                    assert(occupied_slots() == 2 && !panel[2] && !panel[3]);
                }
                /* No input and a slow writer return us to the condition
                 * wait without reclaiming a slot. */
                assert(!input_before_slot(contact[0]) && occupied_slots() == 2);
                hold = 0;
                pthread_cond_signal(&changed);
                pthread_mutex_unlock(&gate);
                assert(!input_before_slot(contact[0]));
                assert(prepare_source_read(1));
                assert(!occupied_slots() && panel[2] == 2 && panel[3] == 3 && writes == 3);
                assert(!input_before_slot(contact[0]));
                close(contact[0]);
                close(contact[1]);
                stop_writer();
                return 0;
            }
#endif
            if (!strcmp(argv[1], "acquire")) {
                pthread_mutex_unlock(&gate);
                release_on_wait = 1;
                assert(prepare_source_read(0));
#ifdef FAJITA_LINUX_739
                assert(!release_on_wait && occupied_slots() <= 1 && panel[2] == 2);
#else
                assert(release_on_wait && occupied_slots() == 2);
#endif
                assert(prepare_source_read(1) && !release_on_wait &&
                       !occupied_slots() && panel[3] == 3);
                stop_writer();
                return 0;
            }
        }
        hold = 0;
        pthread_cond_signal(&changed);
        pthread_mutex_unlock(&gate);
        if (bad_write) {
            assert(!retire_frames(0) && !retire_frames(0) && writes == 2 && waits == 2);
        } else {
            assert(retire_frames(0) && panel[2] == 2 && panel[3] == 3);
            if (bad_fence) {
                /* One full CPU repaint from the latest shadow. */
                assert(writes == 2 && waits == 2 && checks == 2 && gpu_off);
                assert(send_row(4) && panel[4] == 4 && submits == 3);
            } else {
                assert(gpu_frames == 3 && partial_frames == (FRAME_TARGETS == 3 ? 0 : 2) && totals.overlap);
                for (int i = 4; i < 100; ++i)
                    assert(send_row(i));
                /* A final lone change reaches fb even with no further submissions. */
                stop_writer();
                assert(retire_frames(0) && writes == 99 && !memcmp(panel, previous, H));
                report_times();
            }
        }
    }
    stop_writer();
    return 0;
}
