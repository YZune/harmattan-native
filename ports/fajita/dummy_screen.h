// SPDX-License-Identifier: GPL-2.0-or-later
/* Xorg 1.9.5 has no DRI3. Preserve both the ARGB32 window backing and
 * the RGB24 screen. Never alias them across a redirect or a raster write. */
#include <dixstruct.h>
#include <extnsionst.h>
#include <windowstr.h>
#include <damage.h>
#include <picturestr.h>
#include <poll.h>
#include <sys/stat.h>
#include <time.h>
#include "screen_fd.h"

struct screen_target {
    int32_t x, y;
    uint32_t width, height, depth, bits, viewable, backing, boxes;
    int32_t clip[4];
};
struct screen_scene { uint32_t published, copies, current; struct screen_ticket ticket; };
_Bool screen_lend(struct screen_scene *, uint32_t low, uint32_t high);
_Bool screen_recall(struct screen_scene *, struct screen_ticket *);
uint32_t screen_layout(uint32_t pitch, int64_t bytes);
_Bool screen_covers(const struct screen_target *);
int screen_remaining(unsigned start, unsigned now);
void screen_changed(struct screen_scene *);
void screen_published(struct screen_scene *);
void screen_copied(struct screen_scene *, const struct screen_target *, _Bool exact);

struct ddx_mapping {
    uint64_t device, inode;
    unsigned length;
    int fd;
    void *pixels;
};
struct ddx_mappings {
    struct ddx_mapping idle[3];
    unsigned next, reused;
};
_Static_assert(sizeof(struct ddx_mapping) == 32 && sizeof(struct ddx_mappings) == 104,
               "Rust Xorg mappings");
int screen_reuse(struct ddx_mappings *, struct ddx_mapping *);
void screen_retire(struct ddx_mappings *, struct ddx_mapping *);

struct ddx_buffer {
    PixmapPtr pixmap;
    void *heap;
    int stride;
    struct ddx_mapping view;
    DamagePtr damage;
};
static struct {
    ScreenPtr screen;
    struct ddx_buffer root, overlay;
    struct ddx_mappings mappings;
    CompositeProcPtr composite;
    struct screen_scene scene;
    int render, scan;
    unsigned declined, reason;
} ddx;

static void ddx_resume(void);

static void ddx_damage(DamagePtr damage, RegionPtr region, void *closure) {
    (void)damage;
    (void)region;
    (void)closure;
    /* Internal RawRegion damage, with reportAfter unset. Xorg's fb GC,
     * CopyWindow and Render wrappers call us before modifying pixels. */
    ddx_resume();
    screen_changed(&ddx.scene);
}

static struct screen_target ddx_target(int x, int y, unsigned w, unsigned h, DrawablePtr src,
                                       int visible, int backing, RegionPtr region) {
    BoxPtr b = RegionExtents(region);
    return (struct screen_target){x, y, w, h, src->depth, src->bitsPerPixel, visible, backing,
            RegionNumRects(region), {b->x1, b->y1, b->x2, b->y2}};
}

/* Observe the actual automatic Src update after Xorg has applied its
 * clipping. The server still performs the complete original XRender call.
 * Root readers and screenshots therefore require no special handling. */
static void ddx_composite(CARD8 op, PicturePtr src, PicturePtr mask, PicturePtr dst,
                          INT16 sx, INT16 sy, INT16 mx, INT16 my, INT16 dx, INT16 dy,
                          CARD16 width, CARD16 height) {
    PictureScreenPtr ps = GetPictureScreen(ddx.screen);
    ps->Composite = ddx.composite;
    ps->Composite(op, src, mask, dst, sx, sy, mx, my, dx, dy, width, height);
    ddx.composite = ps->Composite;
    ps->Composite = ddx_composite;
    if (ddx.scan < 0 || !ddx.overlay.pixmap || src->pDrawable != &ddx.overlay.pixmap->drawable ||
        !dst->pDrawable || !dst->pCompositeClip || !ddx.root.damage || !ddx.overlay.damage)
        return;
    DrawablePtr d = dst->pDrawable;
    PixmapPtr p = d->type == DRAWABLE_WINDOW ? ddx.screen->GetWindowPixmap((WindowPtr)d) : (PixmapPtr)d;
    struct screen_target target = ddx_target(dx + d->x, dy + d->y, width, height, src->pDrawable,
                                              1, p == ddx.root.pixmap, dst->pCompositeClip);
    /* compWindowUpdateAutomatic creates two server pictures with ID
     * zero. A client's Render request may also clip its source. */
    screen_copied(&ddx.scene, &target, op == PictOpSrc && !mask && !sx && !sy &&
                  !src->id && !dst->id && dst->subWindowMode == IncludeInferiors &&
                  !src->clientClipType && !src->repeat && !src->transform &&
                  !src->alphaMap && !dst->alphaMap && src->format == PICT_a8r8g8b8 &&
                  dst->format == PICT_x8r8g8b8);
}

static void ddx_copy(void *dst, int stride, const void *src, int pitch) {
    for (int y = 0; y < 480; ++y)
        memcpy((char *)dst + stride*y, (const char *)src + pitch*y, 854 * 4);
}

static void ddx_dispose(struct ddx_mapping *view) {
    if (view->length) {
        munmap(view->pixels, view->length);
        close(view->fd);
        *view = (struct ddx_mapping){0};
    }
}

static void ddx_detach(struct ddx_buffer *b, int save, int writable) {
    PixmapPtr p = b->pixmap;
    if (save)
        ddx_copy(b->heap, b->stride, p->devPrivate.ptr, p->devKind);
    if (!screen_sync(b->view.fd, 1, writable))
        FatalError("screen release failed\n");
    /* Only an ordinary, acknowledged overlay replacement can enter the
     * idle set. Teardown and quarantine always release the mapping. */
    if (!save && writable && b == &ddx.overlay)
        screen_retire(&ddx.mappings, &b->view);
    ddx_dispose(&b->view);
    p->devPrivate.ptr = b->heap;
    p->devKind = b->stride;
}

static void ddx_release(struct ddx_buffer *b) {
    PixmapPtr p = b->pixmap;
    if (!p)
        return;
    if (b->damage) {
        DamageUnregister(&p->drawable, b->damage);
        DamageDestroy(b->damage);
    }
    if (b->view.length)
        ddx_detach(b, 1, 1);
    *b = (struct ddx_buffer){0};
    ddx.screen->DestroyPixmap(p);
    screen_changed(&ddx.scene);
}

static int ddx_attach(struct ddx_buffer *b, PixmapPtr p, int fd, unsigned pitch, int keep) {
    unsigned length = screen_layout(pitch, lseek(fd, 0, SEEK_END));
    if (!length)
        return 0;
    struct ddx_mapping view = {.fd = fd, .length = length};
    struct stat st;
    if (b == &ddx.overlay && !fstat(fd, &st)) {
        view.device = st.st_dev;
        view.inode = st.st_ino;
        int pin = screen_reuse(&ddx.mappings, &view);
        if (pin >= 0)
            close(pin);
    }
    void *pixels = view.pixels;
    if (!pixels)
        pixels = mmap(NULL, length, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (pixels == MAP_FAILED)
        return 0;
    if (!screen_sync(fd, 0, 1)) {
        munmap(pixels, length);
        return 0;
    }
    if (b->pixmap == p) {
        ddx_detach(b, 0, 1);
    } else {
        DamagePtr damage = DamageCreate(ddx_damage, NULL, DamageReportRawRegion, TRUE, ddx.screen, NULL);
        if (!damage) {
            screen_sync(fd, 1, 1);
            munmap(pixels, length);
            return 0;
        }
        ddx_release(b);
        ++p->refcnt;
        b->pixmap = p;
        b->heap = p->devPrivate.ptr;
        b->stride = p->devKind;
        b->damage = damage;
        DamageRegister(&p->drawable, b->damage);
    }
    if (keep)
        ddx_copy(pixels, pitch, b->heap, b->stride);
    view.pixels = pixels;
    b->view = view;
    p->devPrivate.ptr = pixels;
    p->devKind = pitch;
    return 1;
}

static int ddx_present(ClientPtr client, XID id, int fd, unsigned pitch) {
    WindowPtr w;
    ddx_resume();
    ddx.reason = 1;
    if (ddx.scan < 0 || dixLookupWindow(&w, id, client, DixWriteAccess) != Success)
        return 0;
    DrawablePtr d = &w->drawable;
    PixmapPtr p = ddx.screen->GetWindowPixmap(w);
    ddx.reason = 2;
    if (!p || d->pScreen != ddx.screen || p == ddx.root.pixmap ||
        p->drawable.width != 854 || p->drawable.height != 480 ||
        p->drawable.depth != 32 || p->drawable.bitsPerPixel != 32 ||
        p->screen_x || p->screen_y || p->devKind < 854 * 4 || !p->devPrivate.ptr)
        return 0;
    struct screen_target target = ddx_target(d->x, d->y, d->width, d->height, d, w->viewable,
                                              w->redirectDraw == RedirectDrawAutomatic, &w->clipList);
    ddx.reason = w->viewable ? (target.backing ? 3 : 4) : 5;
    if (!screen_covers(&target))
        return 0;
    ddx.reason = 6;
    if (!ddx_attach(&ddx.overlay, p, fd, pitch, 0))
        return 0;
    ddx.reason = 0;
    screen_published(&ddx.scene);
    RegionRec full = {.extents = *RegionExtents(&w->clipList)};
    DamageDamageRegion(&w->drawable, &full);
    return 1;
}

/* Do not dequeue an offer for a different client. A peek without ancillary
 * storage installs no descriptor. Both sockets have a single producer. */
static int ddx_matches(int fd, const struct screen_ticket *ticket) {
    struct screen_ticket pending;
    return fd >= 0 && (ticket->low || ticket->high) &&
           screen_recv(fd, &pending, sizeof pending, MSG_PEEK) == sizeof pending &&
           !memcmp(ticket, &pending, sizeof pending);
}

static int ddx_publish(ClientPtr client, const struct screen_request *request) {
    if (!ddx_matches(ddx.render, &request->ticket))
        return 0;
    struct screen_record record;
    int fd = screen_receive_fd(ddx.render, request->ticket, &record);
    int ok = fd >= 0 && ddx_present(client, request->window, fd, record.pitch);
    if (!ok) {
        ++ddx.declined;
        if (fd >= 0)
            close(fd);
    }
    struct screen_receipt receipt = {request->ticket, ok};
    if (!screen_send(ddx.render, &receipt, sizeof receipt))
        FatalError("screen ownership receipt failed\n");
    return ok;
}

static unsigned ddx_ms(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        FatalError("screen clock unavailable\n");
    return (unsigned)t.tv_sec * 1000u + t.tv_nsec / 1000000u;
}

static int ddx_wait(int fd, unsigned start) {
    struct pollfd event = {.fd = fd, .events = POLLIN};
    int rc;
    do {
        int left = screen_remaining(start, ddx_ms());
        if (!left)
            return 0;
        rc = poll(&event, 1, left);
    } while (rc < 0 && errno == EINTR);
    return rc == 1 && (event.revents & POLLIN) && !(event.revents & (POLLERR | POLLNVAL));
}

/* A discarded sample returns just the ticket. A submitted sample returns
 * a sync_file signalled by the compute dispatch, independent of KMS. */
static int ddx_completed(struct screen_ticket ticket) {
    unsigned start = ddx_ms();
    struct screen_record record;
    if (!ddx_wait(ddx.scan, start))
        return 0;
    ssize_t n = screen_recv(ddx.scan, &record, sizeof record, MSG_PEEK);
    if (n == sizeof ticket)
        return screen_recv(ddx.scan, &record, sizeof record, 0) == sizeof ticket &&
               !memcmp(&ticket, &record.ticket, sizeof ticket);
    int fd = screen_receive_fd(ddx.scan, ticket, &record);
    if (fd < 0)
        return 0;
    int ok = record.generation == ddx.scene.current && ddx_wait(fd, start);
    close(fd);
    return ok;
}

static struct ddx_buffer *ddx_source(void) {
    return ddx.scene.current ? &ddx.overlay : &ddx.root;
}

static void ddx_resume(void) {
    struct screen_ticket ticket;
    if (!screen_recall(&ddx.scene, &ticket))
        return;
    struct ddx_buffer *b = ddx_source();
    if (ddx_completed(ticket)) {
        if (!screen_sync(b->view.fd, 1, 0) || !screen_sync(b->view.fd, 0, 1))
            FatalError("screen access failed\n");
        return;
    }
    /* Quarantine a missing completion. Keep the Damage record valid
     * inside its callback. Restore the heap before allowing any write. */
    close(ddx.scan);
    ddx.scan = -1;
    ddx_detach(b, 1, 0);
    screen_changed(&ddx.scene);
}

static int ddx_sample(struct screen_ticket ticket) {
    ddx_resume();
    struct ddx_buffer *b = ddx_source();
    if (!ddx_matches(ddx.scan, &ticket) ||
        screen_recv(ddx.scan, &ticket, sizeof ticket, MSG_TRUNC) != sizeof ticket ||
        !b->pixmap || !screen_sync(b->view.fd, 1, 1))
        return 0;
    /* One read-only CPU interval covers Xorg and xbridge. The bridge
     * returns its ticket only after its last access to this mapping. */
    if (!screen_sync(b->view.fd, 0, 0))
        FatalError("screen read unavailable\n");
    struct screen_record record = {ticket, b->pixmap->devKind, ddx.scene.current};
    if (screen_send_fd(ddx.scan, &record, b->view.fd)) {
        if (!screen_lend(&ddx.scene, ticket.low, ticket.high))
            FatalError("overlapping screen loan\n");
        return 1;
    }
    if (!screen_sync(b->view.fd, 1, 0) || !screen_sync(b->view.fd, 0, 1))
        FatalError("screen access failed\n");
    return 0;
}

static int ddx_request(ClientPtr client) {
    if (client->swapped)
        return BadRequest;
    if (client->req_len != sizeof(struct screen_request) / 4)
        return BadLength;
    struct screen_request request;
    memcpy(&request, client->requestBuffer, sizeof request);
    int sample = request.action == SCREEN_SAMPLE;
    if (!sample && request.action != SCREEN_PUBLISH)
        return BadRequest;
    int ok = sample ? ddx_sample(request.ticket) : ddx_publish(client, &request);
    struct screen_reply reply = {.type = X_Reply, .sequence = client->sequence, .success = ok,
                                 .changes = ddx.scene.published, .declined = ddx.declined,
                                 .copies = ddx.scene.copies, .reason = ddx.reason, .raster = !!ddx.root.pixmap,
                                 .reused = ddx.mappings.reused};
    WriteToClient(client, sizeof reply, &reply);
    if (sample && ok)
        FlushAllOutput();
    return Success;
}

static void ddx_shutdown(ExtensionEntry *extension) {
    (void)extension;
    GetPictureScreen(ddx.screen)->Composite = ddx.composite;
    ddx_resume();
    ddx_release(&ddx.overlay);
    ddx_release(&ddx.root);
    for (unsigned i = 0; i < sizeof ddx.mappings.idle / sizeof *ddx.mappings.idle; ++i)
        ddx_dispose(&ddx.mappings.idle[i]);
    close(ddx.render);
    if (ddx.scan >= 0)
        close(ddx.scan);
}

static void dummy_screen_init(ScreenPtr screen) {
    ddx.render = screen_endpoint(SCREEN_RENDER_FD);
    ddx.scan = screen_endpoint(SCREEN_SCAN_FD);
    ddx.screen = screen;
    int fd = screen_endpoint(SCREEN_RASTER_FD);
    PixmapPtr root = screen->GetScreenPixmap(screen);
    PictureScreenPtr ps = GetPictureScreen(screen);
    /* Advertise the extension only after the CPU reference and the
     * destination of XRender agree. An ordinary X11 session needs
     * neither channel if this allocation cannot be mapped. */
    if (fd < 0 || ddx.render < 0 || ddx.scan < 0 || !root || !ps || !ps->Composite ||
        root->drawable.width != 854 || root->drawable.height != 480 ||
        root->drawable.depth != 24 || root->drawable.bitsPerPixel != 32 ||
        root->devKind < 854 * 4 || !root->devPrivate.ptr ||
        !ddx_attach(&ddx.root, root, fd, SCREEN_RASTER_PITCH, 1)) {
        if (fd >= 0)
            close(fd);
    } else if (AddExtension(SCREEN_EXTENSION, 0, 0, ddx_request, ddx_request, ddx_shutdown, StandardMinorOpcode)) {
        ddx.composite = ps->Composite;
        ps->Composite = ddx_composite;
        return;
    } else {
        ddx_release(&ddx.root);
    }
    if (ddx.render >= 0)
        close(ddx.render);
    if (ddx.scan >= 0)
        close(ddx.scan);
}
