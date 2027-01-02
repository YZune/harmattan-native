/* One FIFO writer. Xlib, event processing, submissions, counters and recovery
 * belong to the producer. A fence alone does not free a slot: fb0 may still
 * be reading from its mapping. No new frame is needed to flush a lone job. */
#include <pthread.h>
#include "scanout_queue.h"
#if defined(FAJITA_LINUX_739) && defined(WITH_RETAIL_UI)
#include "render_cluster.h"
#endif

#if defined(SETTINGS_CHECK) || (defined(UI_TRACE) && !defined(MOTION_CHECK))
#include "motion_tag.h"
#endif
#ifdef UI_TRACE
static unsigned trace_read;
#endif
#ifdef TRACE_SCANOUT
static unsigned trace_acquire, trace_x_begin;
#endif
#ifdef SETTINGS_CHECK
static unsigned sheet_read_us;
#endif

struct frame_job {
    unsigned target;
#if defined(PROBE_RASTER) && defined(WITH_RETINA)
    int doubled;
#endif
    struct rows rows;
    int check, partial;
    struct frame_times times;
    struct gpu_completion gpu;
    int written;
#ifdef UI_TRACE
    unsigned read_us, grid;
#endif
#ifdef TRACE_SCANOUT
    unsigned acquire, x_begin, published, claimed;
#endif
#if defined(MOTION_CHECK) || defined(TRACE_SCANOUT)
    long flip_request;
#endif
#ifdef MOTION_CHECK
    int coverage, pair;
#endif
#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK)
    const char *trace;
    unsigned tag, sum, acquired;
#ifdef WITH_BILINEAR
    unsigned panel_tag;
#endif
    int matched;
#endif
};

#ifdef MOTION_CHECK
static unsigned pan_pages, entry_read_us;
static const char *pinch_name;
static int pinch_pair;
#endif

static struct {
    pthread_mutex_t mutex;
    pthread_cond_t changed;
    pthread_t writer;
    struct scanout_queue queue;
#ifdef DIRECT_SCANOUT
    struct page_ring ring; /* producer only */
#endif
    int running, stop;
    struct frame_job jobs[FRAME_SLOTS];
} output = {.mutex = PTHREAD_MUTEX_INITIALIZER, .changed = PTHREAD_COND_INITIALIZER};

static inline unsigned occupied_slots(void) {
    pthread_mutex_lock(&output.mutex);
    unsigned depth = scanout_depth(&output.queue);
    pthread_mutex_unlock(&output.mutex);
    return depth;
}

#if defined(FAJITA_LINUX_739) && defined(DIRECT_SCANOUT)
#ifdef DESKTOP_CHECK
static long keyboard_wait_us(long now);
#endif
#include "input_wait.h"
#endif

static bool matches_reference(uint32_t index) {
    return same_pixels(frame, slots[index].output.data, stride * H);
}

static void *write_frames(void *unused) {
    (void)unused;
#if defined(FAJITA_LINUX_739) && defined(WITH_RETAIL_UI)
    /* The writer can start before init assigns the bridge main thread
     * to the render cluster. Its page copies have the same deadline. */
    cpu_set_t inherited;
    select_render_cpus(&inherited, render_cluster());
#endif
    pthread_mutex_lock(&output.mutex);
    for (;;) {
        unsigned index = scanout_claim(&output.queue);
        if (index == FRAME_SLOTS) {
            if (output.stop)
                break;
            pthread_cond_wait(&output.changed, &output.mutex);
            continue;
        }
        struct frame_job *job = &output.jobs[index];
        struct gpu_slot *slot = &slots[job->target];
        pthread_mutex_unlock(&output.mutex);

        long start = frame_us();
#ifdef TRACE_SCANOUT
        job->claimed = start;
#endif
        VkResult result = gpu_finish(slot);
        job->times.waited = frame_us() - start;
        job->gpu = scanout_finish(result, __LINE__, job->target, job->check, matches_reference);
        if (!job->gpu.failure_step) {
            job->times.writing = frame_us();
            job->written = write_rows(slot->output.data, job->rows);
            job->times.finished = frame_us();
#if defined(MOTION_CHECK) || defined(TRACE_SCANOUT)
            job->flip_request = flip_request_us;
#endif
#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK)
            /* Only the writer can flip. Inspect the active page before
             * it can become a back buffer again, even with two jobs queued. */
            if (job->written && job->trace) {
                unsigned expected = job->tag;
#ifdef WITH_BILINEAR
                expected = job->panel_tag;
#endif
                job->matched = front_active() &&
                    motion_tag(pages.data[pages.front], stride, TAG_PANEL) == expected;
            }
#endif
        }
        pthread_mutex_lock(&output.mutex);
        if (!scanout_complete(&output.queue, index, job->gpu, job->written))
            scanout_stop(&output.queue);
#if defined(FAJITA_LINUX_739) && defined(DIRECT_SCANOUT)
        input_wait_notify(&contact_wait, notify_slot);
#endif
        pthread_cond_signal(&output.changed);
    }
    pthread_mutex_unlock(&output.mutex);
    return NULL;
}

static void stop_writer(void) {
    if (!output.running)
        return;
    pthread_mutex_lock(&output.mutex);
    output.stop = 1;
    pthread_cond_signal(&output.changed);
    pthread_mutex_unlock(&output.mutex);
    pthread_join(output.writer, NULL);
#if defined(FAJITA_LINUX_739) && defined(DIRECT_SCANOUT)
    struct wait_totals waits = input_wait_close(&contact_wait, close);
    printf("WM input_wait polls=%u notifications=%u interrupted=%u failed=%u\n",
           waits.polls, waits.notifications, waits.interrupted, waits.failed);
#endif
    output.running = 0;
}

static void gpu_disable(int step, VkResult result) {
    unlink("/run/turnip");
    gpu_off = 1;
    if (result != VK_SUCCESS)
        printf("GPU fallback step=%d vk_result=%d\n", step, (int)result);
    else
        printf("GPU fallback step=%d\n", step);
}

static void completed_write(struct frame_job job, bool gpu) {
    struct frame_times t = job.times;
    long time = t.finished;
    long bytes = (long)(job.rows.end - job.rows.begin) * stride;
    long age = scanout_record(&totals, &last_write, &t, bytes, job.check, gpu);
#ifdef FAJITA_LAUNCH_METRICS_H
    bridge_completed_flip(t.started, t.finished);
#endif
    (void)time;
    (void)age;
    ++updates;
#ifdef TRACE_SCANOUT
    /* GLIDE drains at both boundaries. Emit one contiguous group per
     * completed page on the producer, without sampling any extra pixels. */
    if (motion.name) {
        trace_event(TRACE_SOURCE, job.acquire, t.started, job.x_begin, t.scaling);
        trace_event(TRACE_SUBMIT, t.submitted, job.published, job.claimed, t.waited);
        trace_event(TRACE_FLIP, t.writing, job.flip_request, updates, job.check);
    }
#endif
#ifdef UI_TRACE
    trace_event(TRACE_PAGE, time, updates, job.read_us, job.grid);
#endif
    if (updates == 1 || (updates % 50 == 0 && updates <= 1000))
        printf("PRESENT updates=%d contacts=%d\n", updates, real_events);
    unverified = 1;
#ifdef SETTINGS_CHECK
    if (job.trace)
        printf("WM sheet=%s page=%d read=%u us=%u tag=%u sum=%u ok=%d\n",
               job.trace, updates, job.acquired, (unsigned)time, job.tag, job.sum, job.matched);
#endif
#ifdef MOTION_CHECK
    /* Keep bounded diagnostics for the first slow flips. The writer
     * passes the timestamp with its own job, never the next page. */
    if (motion.name && motion.count && time - motion.last > 25000 && motion.slow < 8 &&
        age && job.flip_request >= t.writing && job.flip_request <= time)
        printf("GPU late=%s frame=%d gap=%ld read=%ld submit=%ld ready=%ld fence=%ld copy=%ld flip=%ld\n",
               motion.name, motion.count + 1, time - motion.last, t.scaling - t.started,
               t.submitted - t.scaling, t.writing - t.submitted - t.waited, t.waited,
               job.flip_request - t.writing, time - job.flip_request);
    const char *trace = job.trace;
    if (trace) {
#ifdef WITH_MCOMPOSITOR
        if (!strcmp(trace, "opening_calc") || !strcmp(trace, "clock"))
            pending_swaps();
#endif
        if (fade && !strcmp(trace, fade) &&
            scanout_entry_is_fade(&entry_end, job.tag, job.acquired) &&
            (unsigned)t.started - fade_start <= 420000)
            trace = "fade";
        if (!strcmp(trace, "home"))
            pan_pages += job.matched;
        else if (job.pair)
            printf("WM task_page=%s pair=%d flip=%d us=%u tag=%u ok=%d\n",
                   trace, job.pair, updates, (unsigned)time, job.tag, job.matched);
        else if (!strcmp(trace, "edge")) {
            edge_probe.pages += job.matched;
            if (t.started - edge_probe.start <= EDGE_SPAN_US) {
                ++edge_probe.checked;
                printf("WM page=%d read=%ld us=%ld tag=%u cover=%d ok=%d\n",
                       updates, t.started - edge_probe.start, time - edge_probe.start,
                       job.tag, job.coverage, job.matched);
            }
        } else if (!strcmp(trace, "fade"))
            printf("WM fade_page=%d us=%u tag=%u sum=%u ok=%d\n",
                   updates, (unsigned)time, job.tag, job.sum, job.matched);
        else
            printf("WM shown=%s flip=%d read=%u us=%u tag=%u ok=%d\n",
                   trace, updates, job.acquired, (unsigned)time, job.tag, job.matched);
    }
#endif
#ifdef UI_CHECK
#if defined(PROBE_RASTER) && defined(WITH_RETINA)
    if (motion.name)
        motion.doubled += job.doubled;
#endif
    sample_motion(time, age);
#endif
}

static int cpu_write(struct rows rows, int check) {
#ifdef WITH_RETAIL_UI
    /* A lost queue can skip more than one delta. Refresh both pages
     * from the full CPU shadow after a display GPU failure. */
    if (pages.fd >= 0) {
        if (gpu_off)
            rows = pages.missed = (struct rows){0, H};
        else
            rows = page_rows(&pages.missed, rows);
    }
#endif
    long start = frame_us();
    scale_reference();
    long writing = frame_us();
    totals.scale_us += writing - start;
    if (!write_rows(frame, rows))
        return 0;
    completed_write((struct frame_job){
        .rows = rows, .times = {.writing = writing, .finished = frame_us()},
    }, false);
    return !check || readback(frame);
}

static void wait_for_slot(void);
static int stop_output(void) {
    pthread_mutex_lock(&output.mutex);
    scanout_stop(&output.queue);
    pthread_mutex_unlock(&output.mutex);
    stop_writer();
    return 0;
}

/* Reserve under the same lock as the final retirement decision. An older
 * write can still fail while the producer uploads into the reserved slot. */
static int prepare_frames(unsigned keep, unsigned *reserved) {
    for (;;) {
        pthread_mutex_lock(&output.mutex);
        struct scanout_decision next = scanout_retire(&output.queue, keep);
        if (next.action == SCAN_WAIT) {
            long start = frame_us();
            do {
                wait_for_slot();
                next = scanout_retire(&output.queue, keep);
            } while (next.action == SCAN_WAIT);
            totals.block_us += frame_us() - start;
        }
        if (next.action == SCAN_IDLE || next.action == SCAN_STOP) {
            if (next.action == SCAN_IDLE && reserved)
                *reserved = scanout_reserve(&output.queue);
            pthread_mutex_unlock(&output.mutex);
            if (next.action == SCAN_STOP) {
                stop_writer();
                return 0;
            }
            if (reserved && *reserved == FRAME_SLOTS)
                return stop_output();
            return 1;
        }
        struct frame_job job = output.jobs[next.slot];
        pthread_mutex_unlock(&output.mutex);
        if (next.action == SCAN_REPAINT) {
#ifdef SHARED_SCREEN
            release_screen();
#endif
            stop_writer();
            /* No GPU target participates in the CPU recovery write. */
            preserve_source();
            gpu_disable(job.gpu.failure_step, job.gpu.result);
            if (!cpu_write((struct rows){0, H}, 1))
                return stop_output();
            return 1;
        }
        if (!gpu_frames++) {
            int fd = open("/run/turnip", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0600);
            if (fd >= 0)
                close(fd);
            printf("GPU device=630 backend=turnip compare=exact\n");
        }
        partial_frames += job.partial;
        gpu_elapsed += job.times.writing - job.times.scaling;
        completed_write(job, true);
        if (job.check && !readback(frame))
            return stop_output();
    }
}

static int retire_frames(unsigned keep) {
    return prepare_frames(keep, NULL);
}

static int publish_job(unsigned index, struct frame_job job, int submitted) {
    pthread_mutex_lock(&output.mutex);
    output.jobs[index] = job;
    int ok = scanout_submit(&output.queue, index, submitted);
#ifdef TRACE_SCANOUT
    if (motion.name)
        output.jobs[index].published = frame_us();
#endif
    unsigned pending = scanout_pending(&output.queue);
    if (pending > peak)
        peak = pending;
    pthread_cond_signal(&output.changed);
    pthread_mutex_unlock(&output.mutex);
    if (!ok)
        return stop_output();
    return 1;
}

/* After prepare_source_read on 7.3.9, at most one job is in flight.
 * Its input is distinct from the next target. Nothing advances the ring
 * between selecting a destination for rotation and submitting a change.
 * Keep the last accepted input readable for checks and recovery. */
static uint32_t *rotation_target(void) {
#if defined(DIRECT_SCANOUT) && defined(FAJITA_LINUX_739)
    if (output.running && !gpu_off)
        return slots[page_next(&output.ring)].input.data;
#endif
    return NULL;
}

static int show(struct rows rows, int check, long source, const unsigned char *packed) {
    if (gpu_off || (!device && access("/run/loaded", R_OK)))
        return cpu_write(rows, check);
    check |= !gpu_frames;
    /* Keep the reference independent before submitting a checked job. */
    if (check)
        preserve_source();
    unsigned index;
    if (!prepare_frames(check ? 0 : FRAME_SLOTS - 1, &index))
        return 0;
    if (gpu_off)
        return 1; /* recovery already repainted the current shadow */
    long scaling = frame_us();
    if (!output.running && (device || gpu_init())) {
        gpu_step = -2;
        output.running = !pthread_create(&output.writer, NULL, write_frames, NULL);
    }
    /* The queue index protects job metadata. The target index protects
     * a Vulkan allocation until the following flip has released it. */
#ifdef DIRECT_SCANOUT
    unsigned target = page_target(&output.ring, &rows);
#else
    unsigned target = index;
#endif
    if (!output.running || !gpu_submit(&slots[target], packed, check ? (struct rows){0, H} : rows)) {
#ifdef SHARED_SCREEN
        release_screen();
#endif
        struct frame_job failure = {.gpu = {.result = gpu_result, .failure_step = gpu_step}};
        return publish_job(index, failure, 0) && retire_frames(0);
    }
#ifdef SHARED_SCREEN
    if (selected_input.buffer)
        submit_screen(&slots[target], check);
#endif
    if (check)
        scale_reference();
    struct frame_job job = {
        .target = target, .rows = rows, .check = check, .partial = slots[target].groups.begin > 0,
        .times = {.started = source, .scaling = scaling, .submitted = frame_us()},
    };
#if defined(PROBE_RASTER) && defined(WITH_RETINA)
    job.doubled = density_active;
#endif
#ifdef UI_TRACE
    job.read_us = trace_read;
#ifdef TRACE_SCANOUT
    job.acquire = trace_acquire;
    job.x_begin = trace_x_begin;
#endif
#if !defined(MOTION_CHECK) && !defined(SETTINGS_CHECK)
    job.grid = motion_tag(previous, WIDTH*4, TAG_UPRIGHT);
#endif
#endif
#ifdef SETTINGS_CHECK
    job.trace = sheet;
    job.acquired = sheet_read_us;
#elif defined(MOTION_CHECK)
    job.acquired = entry_read_us;
    job.trace = motion.name && !strcmp(motion.name, "home") ? motion.name : stream_app;
    if (pinch_name) {
        job.trace = pinch_name;
        job.pair = pinch_pair;
    }
    if (!job.trace && fade && (unsigned)source - fade_start <= 420000)
        job.trace = "fade";
    if (edge_probe.start) {
        job.trace = "edge";
        if (source - edge_probe.start <= EDGE_SPAN_US)
            job.coverage = edge_coverage(&edge_probe, previous);
    }
#endif
#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK)
    if (job.trace) {
#ifdef WITH_BILINEAR
        /* Keep the original X tag for swap attribution. Compare the flipped
         * page to an independent interpolation of that same source grid. */
        job.panel_tag = motion_tag(previous, WIDTH*4, TAG_FILTERED_SOURCE);
#endif
#ifdef SETTINGS_CHECK
        job.tag = motion_grid(previous, WIDTH*4, TAG_UPRIGHT, &job.sum);
#else
        int track_entry = stream_app && job.trace == stream_app;
        job.tag = motion_grid(previous, WIDTH*4, TAG_UPRIGHT,
                              (track_entry || !strcmp(job.trace, "fade")) ? &job.sum : NULL);
        /* Keep the terminal page under its entry label. Only subsequent
         * pages belong to the fade, unless a fade swap already overwrote
         * the terminal entry before scanout read it. */
        if (track_entry) {
            unsigned action = scanout_entry_page(&entry_end, job.tag, job.acquired);
            if (action == 1)
                stream_app = NULL;
            else if (action == 2) {
                stream_app = NULL;
                if (fade && (unsigned)source - fade_start <= 420000)
                    job.trace = "fade";
            }
        }
#endif
    }
#endif
#if defined(UI_TRACE) && (defined(MOTION_CHECK) || defined(SETTINGS_CHECK))
    /* These timed runs already sample the scene. Never add or repeat a
     * grid read on their presentation path. Zero elsewhere means untagged. */
    job.grid = job.tag;
#endif
    if (!publish_job(index, job, 1))
        return 0;
    return !check || retire_frames(0);
}

/* A full FIFO can leave a third, already stale scene in the CPU shadow.
 * On 7.3.9 wait for a slot before acquiring the next X image. Keep charging
 * the wait to block_us and the entire source read to frame age. */
static int prepare_source_read(int drain) {
#ifdef FAJITA_LINUX_739
    return retire_frames(drain ? 0 : FRAME_SLOTS - 1);
#else
    return retire_frames(drain ? 0 : FRAME_SLOTS);
#endif
}

#if defined(FAJITA_LINUX_739) && defined(DESKTOP_CHECK)
static long keyboard_until, keyboard_due_us;
static void inspect_waiting_keyboard(long now);

/* The X11 read, redraw pacing, idle poll and full-queue wait all share
 * one observation interval. Only another read starts a new interval. */
static void keyboard_observed(long begin_us) {
    keyboard_due_us = begin_us + 2000;
}

static long keyboard_wait_us(long now) {
    if (now / 1000 >= keyboard_until)
        return -1;
    return keyboard_due_us > now ? keyboard_due_us - now : 0;
}
#endif

static void wait_for_slot(void) {
#if defined(FAJITA_LINUX_739) && defined(DESKTOP_CHECK)
    /* A full queue can stall the Desktop observer for an entire animation
     * tick. Keep sampling the two X clients while the writer finishes. */
    long delay = keyboard_wait_us(frame_us());
    if (delay >= 0) {
        struct timespec end;
        if (!clock_gettime(CLOCK_REALTIME, &end)) {
            end.tv_nsec += delay * 1000;
            if (end.tv_nsec >= 1000000000) {
                ++end.tv_sec;
                end.tv_nsec -= 1000000000;
            }
            int rc = pthread_cond_timedwait(&output.changed, &output.mutex, &end);
            if (!rc)
                return;
            if (rc == ETIMEDOUT) {
                if (!scanout_ready(&output.queue)) {
                    pthread_mutex_unlock(&output.mutex);
                    inspect_waiting_keyboard(frame_us() / 1000);
                    pthread_mutex_lock(&output.mutex);
                }
                return; /* retire_frames rechecks completion with the mutex held. */
            }
        }
    }
#endif
    pthread_cond_wait(&output.changed, &output.mutex);
}
