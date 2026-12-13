/* Exercise the actual queue with independently held fences and fb writes.
 * No Vulkan headers, display, filesystem markers or timing sleeps required. */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
#include "../presentation.h"
#include "../frame_time.h"

enum { FRAME_SLOTS = 2, VK_SUCCESS = 0, VK_TIMEOUT = 2 };
typedef int VkResult;
struct gpu_slot {
    struct { unsigned char data[H]; } output;
    struct rows groups;
};
static struct gpu_slot slots[FRAME_SLOTS];
static int stride = 1, device, gpu_frames, gpu_off, gpu_step, gpu_result, partial_frames;
static struct scene { int level, opacity, pair; } view = {.level = -1};
static int updates, level_frames, unverified, real_events;
static long gpu_elapsed;
static unsigned char frame[H], previous[H], panel[H];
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
static int gpu_submit(struct gpu_slot *s, const unsigned char *p, struct rows r, struct scene scene) {
    assert(scene.level >= -1 && scene.level <= 5);
    assert(s == slots + submits % FRAME_SLOTS);
    ++submits;
    memcpy(s->output.data, p, H);
    s->output.data[1] ^= bad_pixels;
    s->groups = r;
    return !bad_submit;
}
static int gpu_finish(struct gpu_slot *s) {
    assert(s == slots + waits % FRAME_SLOTS);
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
    memcpy(panel + r.begin, pixels + r.begin, r.end - r.begin);
    return 1;
}
#define unlink(path) ((void)0)
#define open(...) (-1)
#define access(...) 0
#include "../scanout.h"

static int send_row(int n) {
    assert(retire_frames(FRAME_SLOTS));
    previous[n] = n;
    return show((struct rows){n, n+1}, 0, frame_us());
}

int main(int argc, char **argv) {
    assert(argc == 2);
    alarm(5);
    if (!strcmp(argv[1], "cpu")) {
        gpu_off = 1;
        assert(send_row(4) && panel[4] == 4 && !submits);
        return 0;
    }
    /* First GPU update is a checked dispatch, even when the row is small. */
    assert(send_row(1) && checks == 1 && gpu_frames == 1 && updates == 1);
    if (!strcmp(argv[1], "mismatch")) {
        bad_pixels = 1;
        previous[2] = 2;
        assert(show((struct rows){2,3}, 1, frame_us()));
        assert(gpu_off && gpu_frames == 1 && writes == 2 && checks == 2 && panel[2] == 2);
    } else if (!strcmp(argv[1], "probe")) {
        view.pair = 1;
        assert(send_row(2) && probing == 1);
        view.level = 3;
        view.opacity = 255;
        assert(send_row(3) && verified == 1);
        view.opacity = 128;
        assert(send_row(4) && verified == 3);
        assert(retire_frames(0) && verified == 7 && checks == 1);
        assert(layered_frames == 3 && level_frames == 2 && faded_frames == 1);
        assert(!memcmp(panel, previous, H));
    } else if (!strcmp(argv[1], "bad-probe")) {
        /* A first-use mismatch must never reach fb, even if another
         * ordinary delta has already been submitted behind it. */
        view.pair = 1;
        hold = 1;
        bad_pixels = 1;
        assert(send_row(2) && send_row(3));
        /* Read the next change even with both slots in use. A failure
         * discovered while reserving a slot must include it in recovery. */
        assert(retire_frames(FRAME_SLOTS) && peak == 2 && output.retired == 1);
        previous[4] = 4;
        pthread_mutex_lock(&gate);
        hold = 0;
        pthread_cond_signal(&changed);
        pthread_mutex_unlock(&gate);
        assert(show((struct rows){4,5}, 0, frame_us()) && submits == 3);
        assert(retire_frames(0) && gpu_off && !verified && !layered_frames);
        assert(waits == 2 && writes == 2 && checks == 2 && !memcmp(panel, previous, H));
    } else if (!strcmp(argv[1], "submit")) {
        bad_submit = 1;
        assert(send_row(2) && gpu_off && writes == 2 && waits == 1 && panel[2] == 2);
    } else if (!strcmp(argv[1], "read")) {
        bad_check = 1;
        assert(!show((struct rows){0,H}, 1, frame_us()) && !retire_frames(0));
    } else {
        bad_fence = !strcmp(argv[1], "timeout");
        bad_write = !strcmp(argv[1], "write");
        hold = 1;
        writing = 0;
        assert(send_row(2) && send_row(3));
        assert(peak == 2 && output.produced == 3 && output.retired == 1);
        pthread_mutex_lock(&gate);
        if (!bad_fence) {
            hold = 2;
            pthread_cond_signal(&changed);
            while (!writing)
                pthread_cond_wait(&changed, &gate);
            /* Signalling a fence cannot release a slot during fb I/O. */
            assert(retire_frames(2) && output.retired == 1 && panel[2] == 0);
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
                assert(gpu_frames == 3 && partial_frames == 2 && totals.overlap);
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
