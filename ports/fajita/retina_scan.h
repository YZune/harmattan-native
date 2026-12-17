#include "retina.h"
#include <sys/stat.h>
#include <sys/mman.h>

#ifdef PROBE_RASTER
/* The producer may already be painting into the same page by the time
 * a readback finishes. Keep its metadata under the same serial check. */
static struct qt_render_info {
    unsigned owner, serial, calls, type, width, height, flags, count;
} qt_render;
#endif
static struct retina_buffer *qt_buffer;
static Window qt_window;
static struct rows qt_ink;
static unsigned qt_frames, qt_diff, qt_misses, qt_runs;
static int qt_match(const struct retina_page *p) {
    unsigned seq = __atomic_load_n(&p->serial, __ATOMIC_ACQUIRE);
    unsigned count = p->count;
    if (!seq || (seq & 1) || count > MAX_RUNS)
        return 0;
#ifdef PROBE_RASTER
    struct qt_render_info info = {p->owner, seq, p->calls, p->type, p->width, p->height, p->flags, count};
#endif
    if (!count) {
#ifdef PROBE_RASTER
        __atomic_thread_fence(__ATOMIC_ACQUIRE);
        if (__atomic_load_n(&p->serial, __ATOMIC_RELAXED) == seq)
            qt_render = info;
#endif
        return 0;
    }
    const uint32_t *x = (const uint32_t *)shared_surface->data;
    unsigned diff = 0;
    for (int i=0; i<RX*RY; ++i)
        diff |= x[i] ^ p->base[i];
    if (diff & 0xffffff) {
        ++qt_diff;
        return 0;
    }
    for (int i = 0; i < WIDTH*HEIGHT; ++i) {
        uint32_t pixel;
        memcpy(&pixel, previous + 4*i, sizeof pixel);
        qt_scanout[i] = pixel | 0xff000000;
    }
    qt_words = WIDTH*HEIGHT;
    unsigned offset = 0, valid = 0;
    unsigned first_row = RX, last_row = 0;
    for (unsigned i=0; i<count; ++i) {
        struct retina_run r = p->runs[i];
        if (!r.w || r.w > RX || r.x > RX-r.w || !r.h || r.h > RY ||
            r.y > RY-r.h || r.w*r.h > MAX_PIXELS-offset)
            return 0;
        if (!r.valid) {
            offset += r.w*r.h;
            continue;
        }
        ++valid;
        if (r.x < first_row)
            first_row = r.x;
        if (r.x + r.w > last_row)
            last_row = r.x + r.w;
        /* Rotate the four samples together with their parent pixel. */
        for (unsigned y = 0; y < r.h; ++y) {
            const uint32_t *src = p->pixels + 4*(offset+y*r.w);
            unsigned dst = r.x*WIDTH + WIDTH-1-r.y-y;
            for (unsigned u = 0; u < r.w; ++u, src += 2, dst += WIDTH) {
                qt_scanout[dst] = qt_words;
                qt_scanout[qt_words++] = src[2*r.w];
                qt_scanout[qt_words++] = src[0];
                qt_scanout[qt_words++] = src[2*r.w+1];
                qt_scanout[qt_words++] = src[1];
            }
        }
        offset += r.w*r.h;
    }
    __atomic_thread_fence(__ATOMIC_ACQUIRE);
    if (__atomic_load_n(&p->serial, __ATOMIC_RELAXED) != seq) {
        ++qt_misses;
        return 0;
    }
    if (!valid)
        return 0;
#ifdef PROBE_RASTER
    if (info.flags & RETINA_RESTORE_FAILED)
        ++errors;
    qt_render = info;
#endif
    qt_ink = (struct rows){row_boundary(first_row), row_boundary(last_row)};
    qt_runs += valid;
    ++qt_frames;
    return 1;
}

static int qt_scan(void) {
    Window window = win[front];
    if (window != qt_window) {
        if (qt_buffer)
            munmap(qt_buffer, sizeof *qt_buffer);
        qt_buffer = NULL;
#ifdef PROBE_RASTER
        qt_render = (struct qt_render_info){0};
#endif
        qt_window = window;
    }
    if (!window || !shared_surface || blanked || locking() || guard.window || keyboard || gpu_off)
        return 0;
    if (!qt_buffer) {
        char path[64];
        snprintf(path, sizeof path, "/tmp/qt-raster-%lu", window);
        int fd = open(path, O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
        if (fd < 0)
            return 0;
        struct stat st;
        if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == 1000 && st.st_size == sizeof *qt_buffer) {
            void *ptr = mmap(NULL, sizeof *qt_buffer, PROT_READ, MAP_SHARED, fd, 0);
            if (ptr != MAP_FAILED)
                qt_buffer = ptr;
        }
        close(fd);
    }
    if (!qt_buffer)
        return 0;
    unsigned latest = __atomic_load_n(&qt_buffer->published, __ATOMIC_ACQUIRE);
    return qt_match(&qt_buffer->pages[latest & 1]) || qt_match(&qt_buffer->pages[(latest-1) & 1]);
}
