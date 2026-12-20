/* One FIFO writer. Xlib, event processing, submissions, counters and recovery
 * belong to the producer. A fence alone does not free a slot: fb0 may still
 * be reading from its mapping. No new frame is needed to flush a lone job. */
#include <pthread.h>

#if defined(SETTINGS_CHECK) || (defined(UI_TRACE) && !defined(MOTION_CHECK))
#include "motion_tag.h"
#endif
#ifdef UI_TRACE
static unsigned trace_read;
#endif
#ifdef SETTINGS_CHECK
static unsigned sheet_read_us;
#endif

struct frame_job {
#if defined(PROBE_RASTER) && defined(WITH_RETINA)
    int doubled;
#endif
    struct rows rows;
    int check, partial;
    long started, scaling, submitted;
    long waited, writing, finished;
    VkResult result;
    int mismatch, written;
#ifdef UI_TRACE
    unsigned read_us, grid;
#endif
#ifdef MOTION_CHECK
    long flip_request;
    int coverage, pair;
#endif
#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK)
    const char *trace;
    unsigned tag, sum, acquired;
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
    unsigned produced, completed, retired;
    int running, stop, failed;
    struct frame_job jobs[FRAME_SLOTS];
} output = {.mutex = PTHREAD_MUTEX_INITIALIZER, .changed = PTHREAD_COND_INITIALIZER};

static void *write_frames(void *unused) {
    (void)unused;
    int failed = 0;
    pthread_mutex_lock(&output.mutex);
    for (;;) {
        while (output.completed == output.produced && !output.stop)
            pthread_cond_wait(&output.changed, &output.mutex);
        if (output.completed == output.produced)
            break;
        unsigned index = output.completed % FRAME_SLOTS;
        struct frame_job *job = &output.jobs[index];
        struct gpu_slot *slot = &slots[index];
        pthread_mutex_unlock(&output.mutex);

        if (!failed) {
            long start = frame_us();
            job->result = gpu_finish(slot);
            job->waited = frame_us() - start;
            if (job->result == VK_SUCCESS) {
                const unsigned char *pixels = slot->output.data;
                job->mismatch = job->check && !same_pixels(frame, pixels, stride * H);
                job->writing = frame_us();
                job->written = !job->mismatch && write_rows(pixels, job->rows);
                job->finished = frame_us();
#ifdef MOTION_CHECK
                job->flip_request = flip_request_us;
#endif
#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK)
                /* Only the writer can flip. Inspect the active page before
                 * it can become a back buffer again, even with two jobs queued. */
                if (job->written && job->trace)
                    job->matched = front_active() &&
                        motion_tag(pages.data[pages.front], stride, TAG_PANEL) == job->tag;
#endif
            }
            /* Never apply a later delta after a failed update. Quarantine
             * both slots until process exit on any error, including timeout. */
            failed = !job->written;
        }
        pthread_mutex_lock(&output.mutex);
        ++output.completed;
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

static void completed_write(struct frame_job job) {
    long time = job.finished;
    long age = 0;
    if (job.started && !job.check) {
        age = time - job.started;
        totals.age_us += age;
        ++totals.live;
        totals.overlap += job.started < last_write;
        if (age > max_age)
            max_age = age;
    }
    last_write = time;
    totals.write_us += time - job.writing;
    totals.written += (job.rows.end - job.rows.begin) * stride;
    ++updates;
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
        age && job.flip_request >= job.writing && job.flip_request <= time)
        printf("GPU late=%s frame=%d gap=%ld read=%ld submit=%ld ready=%ld fence=%ld copy=%ld flip=%ld\n",
               motion.name, motion.count + 1, time - motion.last, job.scaling - job.started,
               job.submitted - job.scaling, job.writing - job.submitted - job.waited, job.waited,
               job.flip_request - job.writing, time - job.flip_request);
    if (job.trace) {
        if (!strcmp(job.trace, "home"))
            pan_pages += job.matched;
        else if (job.pair)
            printf("WM task_page=%s pair=%d flip=%d us=%u tag=%u ok=%d\n",
                   job.trace, job.pair, updates, (unsigned)time, job.tag, job.matched);
        else if (!strcmp(job.trace, "edge")) {
            edge_probe.pages += job.matched;
            if (job.started - edge_probe.start <= EDGE_SPAN_US) {
                ++edge_probe.checked;
                printf("WM page=%d read=%ld us=%ld tag=%u cover=%d ok=%d\n",
                       updates, job.started - edge_probe.start, time - edge_probe.start,
                       job.tag, job.coverage, job.matched);
            }
        } else if (!strcmp(job.trace, "fade"))
            printf("WM fade_page=%d us=%u tag=%u sum=%u ok=%d\n",
                   updates, (unsigned)time, job.tag, job.sum, job.matched);
        else
            printf("WM shown=%s flip=%d read=%u us=%u tag=%u ok=%d\n",
                   job.trace, updates, job.acquired, (unsigned)time, job.tag, job.matched);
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
    if (gpu_off && pages.fd >= 0)
        rows = pages.missed = (struct rows){0, H};
#endif
    long start = frame_us();
    scale_reference();
    long writing = frame_us();
    totals.scale_us += writing - start;
    if (!write_rows(frame, rows))
        return 0;
    completed_write((struct frame_job){.rows = rows,
                                       .writing = writing, .finished = frame_us()});
    return !check || readback(frame);
}

static void wait_for_slot(void);
/* Reap ready work. The newest CPU shadow survives a lost device. */
static int retire_frames(unsigned keep) {
    if (output.failed)
        return 0;
    while (output.retired != output.produced) {
        pthread_mutex_lock(&output.mutex);
        if (output.retired == output.completed) {
            if (output.produced - output.retired <= keep) {
                pthread_mutex_unlock(&output.mutex);
                break;
            }
            long start = frame_us();
            do {
                wait_for_slot();
            } while (output.retired == output.completed);
            totals.block_us += frame_us() - start;
        }
        struct frame_job job = output.jobs[output.retired++ % FRAME_SLOTS];
        pthread_mutex_unlock(&output.mutex);
        if (!job.written) {
            stop_writer();
            output.retired = output.produced;
            if (job.result == VK_SUCCESS && !job.mismatch) {
                output.failed = 1;
                return 0;
            }
            gpu_disable(job.mismatch ? -1 : __LINE__, job.result);
            output.failed = !cpu_write((struct rows){0, H}, 1);
            return !output.failed;
        }
        if (!gpu_frames++) {
            int fd = open("/run/turnip", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0600);
            if (fd >= 0)
                close(fd);
            printf("GPU device=630 backend=turnip compare=exact\n");
        }
        partial_frames += job.partial;
        gpu_elapsed += job.writing - job.scaling;
        totals.wait_us += job.waited;
        totals.scale_us += job.submitted - job.scaling + job.waited;
        completed_write(job);
        if (job.check && !readback(frame)) {
            output.failed = 1;
            return 0;
        }
    }
    return 1;
}

/* X11 has already read into an independent CPU shadow. Frame n+2 can
 * therefore be sampled while the GPU computes n+1 and fb0 consumes n.
 * Reserve a slot only now, and only when there is a change to submit. */
static int show(struct rows rows, int check, long source) {
    if (gpu_off || (!device && access("/run/loaded", R_OK)))
        return cpu_write(rows, check);
    check |= !gpu_frames;
    if (!retire_frames(check ? 0 : FRAME_SLOTS - 1))
        return 0;
    if (gpu_off)
        return 1; /* recovery already repainted the current shadow */
    unsigned index = output.produced % FRAME_SLOTS;
    long scaling = frame_us();
    if (!output.running && (device || gpu_init())) {
        gpu_step = -2;
        output.running = !pthread_create(&output.writer, NULL, write_frames, NULL);
    }
    if (!output.running || !gpu_submit(&slots[index], previous, check ? (struct rows){0, H} : rows)) {
        if (!retire_frames(0))
            return 0;
        if (gpu_off)
            return 1;
        stop_writer();
        gpu_disable(gpu_step, gpu_result);
        return cpu_write((struct rows){0, H}, 1);
    }
    if (check)
        scale_reference();
    struct frame_job job = {.rows = rows, .check = check,
                            .partial = slots[index].groups.begin > 0, .started = source,
                            .scaling = scaling, .submitted = frame_us()};
#if defined(PROBE_RASTER) && defined(WITH_RETINA)
    job.doubled = density_active;
#endif
#ifdef UI_TRACE
    job.read_us = trace_read;
#if !defined(MOTION_CHECK) && !defined(SETTINGS_CHECK)
    job.grid = motion_tag(previous, WIDTH*4, TAG_UPRIGHT);
#endif
#endif
#ifdef SETTINGS_CHECK
    job.trace = sheet;
    job.acquired = sheet_read_us;
    if (sheet)
        job.tag = motion_grid(previous, WIDTH*4, TAG_UPRIGHT, &job.sum);
#endif
#ifdef MOTION_CHECK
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
    if (job.trace) {
        job.tag = motion_grid(previous, WIDTH*4, TAG_UPRIGHT,
                              !strcmp(job.trace, "fade") ? &job.sum : NULL);
        /* A submitted frame may precede its X notification. Keep sampling
         * through the first stable swap or the next replay operation. */
        if (stream_app && !motion_path && job.tag == swap_tag)
            stream_app = NULL;
    }
#endif
#if defined(UI_TRACE) && (defined(MOTION_CHECK) || defined(SETTINGS_CHECK))
    /* These timed runs already sample the scene. Never add or repeat a
     * grid read on their presentation path. Zero elsewhere means untagged. */
    job.grid = job.tag;
#endif
    pthread_mutex_lock(&output.mutex);
    output.jobs[index] = job;
    ++output.produced;
    if (output.produced - output.completed > peak)
        peak = output.produced - output.completed;
    pthread_cond_signal(&output.changed);
    pthread_mutex_unlock(&output.mutex);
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
                if (output.retired == output.completed) {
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
