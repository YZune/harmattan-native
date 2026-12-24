/* Keep the bootloader's active DSI mode. Only replace the primary plane's
 * framebuffer, never blank the connector or change its timing or origin.
 * The locked musl headers omit DRM. These are the fixed-width Linux UAPI
 * layouts used here (include/uapi/drm/{drm,drm_mode}.h in the input kernel). */
#include <sys/mman.h>
#include <stdbool.h>
struct kms_mode {
    uint32_t clock;
    uint16_t width, horizontal[4], height, vertical[4];
    uint32_t refresh, flags, type;
    char name[32];
};
struct kms_connector {
    uint64_t encoders, modes, properties, values;
    uint32_t mode_count, property_count, encoder_count, encoder, id, type, index,
             connection, mm_width, mm_height, subpixel, pad;
};
struct kms_encoder { uint32_t id, type, crtc, possible, clones; };
struct kms_crtc {
    uint64_t connectors;
    uint32_t count, id, fb, x, y, gamma, valid;
    struct kms_mode mode;
};
struct kms_fb { uint32_t id, width, height, pitch, bpp, depth, handle; };
struct kms_create { uint32_t height, width, bpp, flags, handle, pitch; uint64_t size; };
struct kms_map { uint32_t handle, pad; uint64_t offset; };
struct kms_prime { uint32_t handle, flags; int32_t fd; };
struct kms_flip { uint32_t crtc, fb, flags, reserved; uint64_t ticket; };
struct kms_event { uint32_t type, length; uint64_t ticket; uint32_t seconds, us, sequence, crtc; };

#define KMS_IMPORT     _IOWR('d', 0x2e, struct kms_prime)
#define KMS_GET_CRTC   _IOWR('d', 0xa1, struct kms_crtc)
#define KMS_ENCODER    _IOWR('d', 0xa6, struct kms_encoder)
#define KMS_CONNECTOR  _IOWR('d', 0xa7, struct kms_connector)
#define KMS_GET_FB     _IOWR('d', 0xad, struct kms_fb)
#define KMS_ADD_FB     _IOWR('d', 0xae, struct kms_fb)
#define KMS_PAGE_FLIP  _IOWR('d', 0xb0, struct kms_flip)
#define KMS_CREATE     _IOWR('d', 0xb2, struct kms_create)
#define KMS_MAP        _IOWR('d', 0xb3, struct kms_map)

/* The writer exclusively lends flip to Rust. I/O callbacks use only
 * the separate fd, CRTC, page mappings and immutable framebuffer IDs. */
struct page_flip { uint64_t ticket; uint32_t pending; };
_Static_assert(sizeof(struct page_flip) == 16 && _Alignof(struct page_flip) == 8 &&
               sizeof(struct kms_event) == 32 && _Alignof(struct kms_event) == 8,
               "Rust page flip layout");
typedef int (*page_submit_fn)(uint32_t, uint64_t);
typedef int (*page_receive_fn)(struct kms_event *);
int page_present(struct page_flip *, int front, uint32_t crtc, int stride, struct rows,
                 const unsigned char *, uint32_t (*copy)(const unsigned char *, int, size_t, size_t),
                 page_submit_fn, page_receive_fn);
bool page_restore(struct page_flip *, int front, uint32_t crtc, uint32_t original,
                  page_submit_fn, page_receive_fn, int (*active)(uint32_t *));
bool page_direct(struct page_flip *, uint32_t crtc, uint32_t current, uint32_t fb,
                 page_submit_fn, page_receive_fn);

/* The two dumb buffers remain independent of every GPU job, even if a
 * timeout leaves the GPU writing to an unknown set of exported buffers. */
enum { CPU_PAGES = 2, DIRECT_PAGES = 3, KMS_PAGES = CPU_PAGES + DIRECT_PAGES };

static struct {
    int fd, front;
    uint32_t crtc, original, depth, id[KMS_PAGES], handle[KMS_PAGES];
    unsigned char *data[KMS_PAGES];
    const void *gpu[DIRECT_PAGES];
    struct page_flip flip;
    unsigned flips, checks, direct;
    struct rows missed;
} pages = {.fd = -1, .front = -1};

static int active_page(uint32_t *id) {
    struct kms_crtc c = {.id = pages.crtc};
    if (ioctl(pages.fd, KMS_GET_CRTC, &c) || !c.valid || c.id != pages.crtc || !c.fb ||
        c.x || c.y || c.mode.width != W || c.mode.height != H || c.mode.refresh != 60)
        return 0;
    *id = c.fb;
    return 1;
}

#ifdef DRIVER_CYCLE
/* The DRM master can request a fresh list with count_modes == 0.
 * Do not set a mode or change the active framebuffer. */
static int driver_modes(void) {
    struct kms_connector output = {0};
    struct kms_mode mode = {0};
    char text[32], tail;
    uint32_t fb;
    if (pages.flip.pending || pages.front < 0 || get(DSI "/connector_id", text, sizeof text) ||
        sscanf(text, "%u%c", &output.id, &tail) != 1 || !output.id ||
        ioctl(pages.fd, KMS_CONNECTOR, &output) || output.mode_count != 1 ||
        output.type != 16 || output.index != 1 || output.connection != 1 || !output.encoder)
        return 0;
    output = (struct kms_connector){.id = output.id, .mode_count = 1, .modes = (uintptr_t)&mode};
    return !ioctl(pages.fd, KMS_CONNECTOR, &output) && output.mode_count == 1 &&
        mode.width == W && mode.height == H && mode.refresh == 60 &&
        mode.horizontal[0] == 1152 && mode.horizontal[1] == 1168 && mode.horizontal[2] == 1204 &&
        mode.vertical[0] == 2372 && mode.vertical[1] == 2376 && mode.vertical[2] == 2394 &&
        mode.clock == 1204 * 2394 * 60 / 1000 && active_page(&fb) && fb == pages.id[pages.front];
}
#endif

static void close_pages(void) {
    for (int i = 0; i < KMS_PAGES; ++i)
        if (pages.data[i] && pages.data[i] != MAP_FAILED)
            munmap(pages.data[i], (size_t)stride * H);
    /* This private fd owns the dumb, PRIME and GETFB handles and all FBs. */
    if (pages.fd >= 0)
        close(pages.fd);
    pages.fd = -1;
}

static int register_page(unsigned i, uint32_t handle) {
    if (!handle || i >= KMS_PAGES || pages.id[i])
        return 0;
    for (unsigned j = 0; j < i; ++j)
        if (!pages.id[j] || handle == pages.handle[j])
            return 0;
    /* Map through KMS as well. Readbacks must still inspect the active
     * framebuffer independently of the Vulkan mapping used for comparison. */
    struct kms_map map = {.handle = handle};
    if (ioctl(pages.fd, KMS_MAP, &map))
        return 0;
    pages.data[i] = mmap(NULL, (size_t)stride * H, PROT_READ | PROT_WRITE, MAP_SHARED,
                         pages.fd, map.offset);
    if (pages.data[i] == MAP_FAILED)
        return 0;
    struct kms_fb add = {.width = W, .height = H, .pitch = stride, .bpp = 32,
                         .depth = pages.depth, .handle = handle};
    if (ioctl(pages.fd, KMS_ADD_FB, &add) || !add.id || add.id == pages.original)
        return 0;
    for (unsigned j = 0; j < i; ++j)
        if (add.id == pages.id[j])
            return 0;
    pages.handle[i] = handle;
    pages.id[i] = add.id;
    return 1;
}

/* Borrow the exported fd only for PRIME import. Activate the ring only
 * after all three imports, before starting the writer. */
static int import_page(unsigned target, int fd, const void *mapping) {
    struct kms_prime prime = {.fd = fd};
    if (target >= DIRECT_PAGES || !mapping || fd < 0 || pages.fd < 0 ||
        ioctl(pages.fd, KMS_IMPORT, &prime) || !register_page(CPU_PAGES + target, prime.handle))
        return 0;
    pages.gpu[target] = mapping;
    return 1;
}

static int open_pages(void) {
    char text[32], tail;
    struct kms_mode mode;
    /* Nonzero count requests cached modes only. Do not re-probe the panel. */
    struct kms_connector output = {.mode_count = 1, .modes = (uintptr_t)&mode};
    if (!is_fajita_panel() || !display_active() || get(DSI "/connector_id", text, sizeof text) ||
        sscanf(text, "%u%c", &output.id, &tail) != 1 || !output.id)
        return 1;
    pages.fd = open("/dev/dri/card0", O_RDWR | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW);
    if (pages.fd < 0 || ioctl(pages.fd, KMS_CONNECTOR, &output) || output.type != 16 ||
        output.index != 1 || output.connection != 1 || !output.encoder)
        return 2;
    struct kms_encoder encoder = {.id = output.encoder};
    if (ioctl(pages.fd, KMS_ENCODER, &encoder) || !encoder.crtc)
        return 3;
    pages.crtc = encoder.crtc;
    if (!active_page(&pages.original))
        return 4;
    struct kms_fb initial = {.id = pages.original};
    if (ioctl(pages.fd, KMS_GET_FB, &initial) || !initial.handle || initial.width != W ||
        initial.height != H || initial.pitch != (unsigned)stride || initial.bpp != 32 ||
        (initial.depth != 24 && initial.depth != 32))
        return 5;
    pages.depth = initial.depth;
    for (int i = 0; i < CPU_PAGES; ++i) {
        struct kms_create buffer = {.width = W, .height = H, .bpp = 32};
        size_t length = (size_t)stride * H;
        if (ioctl(pages.fd, KMS_CREATE, &buffer) || buffer.pitch != (unsigned)stride ||
            !buffer.handle || buffer.size < length)
            return 6;
        if (!register_page(i, buffer.handle))
            return 7;
    }
    pages.missed = (struct rows){0, H};
    return 0;
}

static int submit_page(uint32_t id, uint64_t ticket) {
    struct kms_flip flip = {.crtc = pages.crtc, .fb = id, .flags = 1, .ticket = ticket};
    return !ioctl(pages.fd, KMS_PAGE_FLIP, &flip);
}

static int receive_page(struct kms_event *event) {
    struct pollfd p = {pages.fd, POLLIN, 0};
    return poll(&p, 1, 300) == 1 && p.revents == POLLIN &&
        read(pages.fd, event, sizeof *event) == sizeof *event;
}

#if defined(MOTION_CHECK) || defined(TRACE_SCANOUT)
static long frame_us(void);
static long flip_request_us;
#endif

static uint32_t copy_page(const unsigned char *pixels, int dest, size_t offset, size_t length) {
    memcpy(pages.data[dest] + offset, pixels + offset, length);
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
#if defined(MOTION_CHECK) || defined(TRACE_SCANOUT)
    flip_request_us = frame_us();
#endif
    return pages.id[dest];
}

static int flip_rows(const unsigned char *pixels, struct rows rows) {
    if (pages.gpu[DIRECT_PAGES-1]) {
        for (int i = 0; i < DIRECT_PAGES; ++i) {
            if (pixels != pages.gpu[i])
                continue;
            int dest = CPU_PAGES + i;
            uint32_t current = pages.front < 0 ? pages.original : pages.id[pages.front];
#if defined(MOTION_CHECK) || defined(TRACE_SCANOUT)
            flip_request_us = frame_us();
#endif
            if (!page_direct(&pages.flip, pages.crtc, current, pages.id[dest], submit_page, receive_page))
                return 0;
            pages.front = dest;
            ++pages.direct;
            ++pages.flips;
            return 1;
        }
    }
    /* Recovery from direct scanout always repaints a separate CPU page. */
    int front = pages.front < CPU_PAGES ? pages.front : -1;
    int dest = page_present(&pages.flip, front, pages.crtc, stride, rows, pixels,
                            copy_page, submit_page, receive_page);
    if (dest < 0)
        return 0;
    pages.front = dest;
    ++pages.flips;
    return 1;
}

static int front_active(void) {
    uint32_t current;
    return !pages.flip.pending && pages.front >= 0 && active_page(&current) && current == pages.id[pages.front];
}

static int read_page(unsigned char *target) {
    if (!front_active())
        return 0;
    memcpy(target, pages.data[pages.front], stride * H);
    ++pages.checks;
    return 1;
}

/* Only after the queue has stopped. Return scanout to the original fbdev
 * buffer before giving up DRM ownership. Do not issue a second commit
 * if the last event was lost. */
static int restore_page(void) {
    int ok = page_restore(&pages.flip, pages.front, pages.crtc, pages.original,
                          submit_page, receive_page, active_page);
    printf("KMS flips=%u readbacks=%u restored=%d\n", pages.flips, pages.checks, ok);
    printf("GPU direct=%u targets=3\n", pages.direct);
    close_pages();
    return ok;
}
