/* Exercise the display path without DRM access or a real panel. */
#define _GNU_SOURCE
#define _DARWIN_C_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#define DSI "/unused"
enum { W = 1080, H = 2340, PITCH = 4352, BYTES = H*PITCH };
struct rows { int begin, end; };
static int stride = PITCH;
static int is_fajita_panel(void) { return 1; }
static int display_active(void) { return 1; }
static int get(const char *file, char *data, int n) {
    assert(!strcmp(file, DSI "/connector_id"));
    return snprintf(data, n, "38") != 2;
}

static int open_kms(const char *, int);
static int close_kms(int);
static int control(int, unsigned long, void *);
static int wait_event(struct pollfd *, int, int);
static ssize_t receive_event(int, void *, size_t);
static void *map_buffer(void *, size_t, int, int, int, off_t);
static int unmap_buffer(void *, size_t);
#define open open_kms
#define close close_kms
#define ioctl control
#define poll wait_event
#define read receive_event
#define mmap map_buffer
#define munmap unmap_buffer
#include "../page_flip.h"

static unsigned char buffers[KMS_PAGES][BYTES], pixels[BYTES], readback[BYTES];
static int opened, handles, unmaps, commits;
static unsigned active, queued;
static struct kms_event ack;
enum failure { OK, FORMAT, DUPLICATE, INACTIVE, TIMEOUT, SHORT, LENGTH, OTHER, STALE, CRTC, REJECT, WRONG_FB };
static enum failure fail;
static int open_kms(const char *name, int flags) {
    assert(!strcmp(name, "/dev/dri/card0") && (flags & O_NONBLOCK) && !opened);
    opened = 1;
    return 7;
}

static int close_kms(int fd) {
    assert(opened && fd == 7);
    opened = 0;
    return 0;
}

static void *map_buffer(void *addr, size_t length, int prot, int flags, int fd, off_t offset) {
    assert(!addr && length == BYTES && prot == (PROT_READ|PROT_WRITE) &&
           flags == MAP_SHARED && fd == 7 && offset >= 0 && offset < KMS_PAGES * BYTES &&
           !(offset % BYTES));
    return buffers[offset / BYTES];
}

static int unmap_buffer(void *addr, size_t length) {
    assert((uintptr_t)addr >= (uintptr_t)buffers &&
           (uintptr_t)addr < (uintptr_t)(buffers + KMS_PAGES) && length == BYTES);
    ++unmaps;
    return 0;
}

static int control(int fd, unsigned long request, void *data) {
    assert(opened && fd == 7);
    switch (request) {
    case KMS_CONNECTOR: {
        struct kms_connector *p = data;
        assert(p->id == 38 && p->mode_count == 1 && p->modes);
        p->type = 16;
        p->index = p->connection = 1;
        p->encoder = 9;
        break;
    }
    case KMS_ENCODER: {
        struct kms_encoder *e = data;
        assert(e->id == 9);
        e->crtc = 6;
        break;
    }
    case KMS_GET_CRTC: {
        struct kms_crtc *c = data;
        assert(c->id == 6);
        c->fb = active;
        c->valid = fail != INACTIVE;
        c->mode = (struct kms_mode){.width=W, .height=H, .refresh=60};
        break;
    }
    case KMS_GET_FB: {
        struct kms_fb *fb = data;
        assert(fb->id == 10);
        *fb = (struct kms_fb){10, W, H, PITCH, 32, 24, 3};
        break;
    }
    case KMS_CREATE: {
        struct kms_create *p = data;
        assert(p->width == W && p->height == H && p->bpp == 32);
        p->handle = ++handles;
        p->pitch = PITCH + (fail == FORMAT);
        p->size = BYTES;
        break;
    }
    case KMS_IMPORT: {
        struct kms_prime *p = data;
        assert(!p->flags && !p->handle);
        if (p->fd == 99)
            return -1;
        p->handle = p->fd;
        break;
    }
    case KMS_MAP: {
        struct kms_map *p = data;
        p->offset = (p->handle-1) * BYTES;
        break;
    }
    case KMS_ADD_FB: {
        struct kms_fb *fb = data;
        assert(fb->width == W && fb->height == H && fb->pitch == PITCH && fb->depth == 24);
        fb->id = fail == DUPLICATE ? 11 : 10+fb->handle;
        break;
    }
    case KMS_PAGE_FLIP: {
        struct kms_flip *f = data;
        assert(f->crtc == 6 && f->flags == 1 && f->ticket && !queued);
        if (fail == REJECT)
            return -1;
        queued = f->fb;
        ack = (struct kms_event){.ticket=f->ticket, .crtc=6, .length=sizeof ack, .type=2};
        ++commits;
        break;
    }
    default:
        assert(0);
    }
    return 0;
}

static int wait_event(struct pollfd *p, int n, int timeout) {
    assert(p->fd == 7 && n == 1 && timeout > 0 && timeout <= 300 && queued);
    if (fail == TIMEOUT)
        return 0;
    p->revents = POLLIN;
    return 1;
}

static ssize_t receive_event(int fd, void *dest, size_t len) {
    assert(fd == 7 && queued && len == sizeof ack);
    if (fail == LENGTH)
        --ack.length;
    if (fail == OTHER)
        ack.type = 1;
    if (fail == STALE)
        --ack.ticket;
    if (fail == CRTC)
        ++ack.crtc;
    memcpy(dest, &ack, len);
    active = queued + (fail == WRONG_FB);
    queued = 0;
    return fail == SHORT ? (ssize_t)len-1 : (ssize_t)len;
}

static void reset(enum failure mode) {
    assert(!opened);
    memset(&pages, 0, sizeof pages);
    pages.fd = pages.front = -1;
    active = 10;
    queued = commits = unmaps = handles = 0;
    fail = mode;
}

int main(void) {
    struct rows full = {0, H};
    reset(OK);
    assert(!open_pages() && !read_page(readback));
    assert(!flip_rows(pixels, (struct rows){-1, 2}));
    assert(!flip_rows(pixels, (struct rows){2, 1}));
    assert(!flip_rows(pixels, (struct rows){H, H+1}));
    assert(!commits && restore_page() && !commits && active == 10);
    reset(OK);
    assert(!open_pages());
    memset(pixels, 0x33, BYTES);
    assert(flip_rows(pixels, full) && active == 11 && !memcmp(buffers[0], pixels, BYTES));
    memset(pixels, 0x55, BYTES);
    assert(flip_rows(pixels, full) && active == 12 && buffers[0][0] == 0x33);
    assert(front_active() && pages.checks == 0);
    assert(read_page(readback) && !memcmp(pixels, readback, BYTES));
    assert(active == 12 && pages.flips == 2 && pages.checks == 1);
    active = 11;
    assert(!front_active() && !read_page(readback));
    active = 12;
    assert(restore_page() && active == 10 && unmaps == 2 && !opened);
    reset(OK);
    assert(!open_pages());
    assert(flip_rows(pixels, (struct rows){1, H-1}));
    assert(buffers[0][PITCH-1] == 0x33 && buffers[0][(H-1)*PITCH] == 0x33);
    assert(!memcmp(buffers[0]+PITCH, pixels+PITCH, BYTES-2*PITCH));
    fail = WRONG_FB;
    assert(!restore_page() && commits == 2 && unmaps == 2);
    for (int i = FORMAT; i <= INACTIVE; ++i) {
        reset(i);
        assert(open_pages() && !commits);
        close_pages();
    }
    for (int i = TIMEOUT; i <= REJECT; ++i) {
        reset(OK);
        assert(!open_pages() && flip_rows(pixels, full));
        fail = i;
        assert(!flip_rows(pixels, full) && pages.front == 0 && pages.flips == 1);
        if (i == REJECT) {
            assert(!pages.flip.pending);
            fail = OK;
            assert(restore_page());
        } else {
            assert(pages.flip.pending && !front_active() && !read_page(readback));
            pixels[0]++;
            assert(!flip_rows(pixels, full) && buffers[1][0] != pixels[0]);
            assert(!restore_page() && commits == 2);
        }
    }
    reset(OK);
    assert(!open_pages() && !import_page(0, 99, pixels) && !import_page(0, 1, pixels));
    assert(!import_page(1, 4, pixels) && !import_page(3, 6, pixels));
    assert(import_page(0, 3, pixels) && !import_page(1, 3, pixels+1));
    /* A partial import must keep using the copy path. */
    assert(flip_rows(pixels, full) && active == 11 && !pages.direct);
    assert(restore_page() && unmaps == 3);

    reset(OK);
    assert(!open_pages());
    for (int i = 0; i < DIRECT_PAGES; ++i)
        assert(import_page(i, 3+i, pixels+i));
    for (int i = 0; i < 9; ++i) {
        int target = i % DIRECT_PAGES;
        /* Distinct KMS and Vulkan mappings. Neither copy nor readback
         * may substitute the source pointer for the active page. */
        buffers[2+target][0] = i;
        assert(flip_rows(pixels+target, full) && active == (unsigned)(13+target));
        assert(read_page(readback) && readback[0] == i && pages.direct == (unsigned)i+1);
        assert(!flip_rows(pixels+target, full) && commits == i+1);
    }
    assert(flip_rows(pixels+4, (struct rows){1, 2}) && active == 11 && pages.direct == 9);
    fail = TIMEOUT;
    assert(!flip_rows(pixels, full) && pages.flip.pending && !front_active());
    assert(!flip_rows(pixels+1, full) && !restore_page() && commits == 11 && unmaps == 5);
    return 0;
}
