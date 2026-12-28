// SPDX-License-Identifier: GPL-2.0-or-later
/* Exercise the production DDX dispatch and real fd transfers. Supply only
 * Xorg's callbacks and the DMA sync ioctl, using files for the fake BOs. */
#define _GNU_SOURCE
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>
#include "../../../adapters/graphics/screen_wire.h"
#ifndef MSG_CMSG_CLOEXEC
#define MSG_CMSG_CLOEXEC 0
#endif
#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

enum { Success = 0, X_Reply = 1, DixWriteAccess = 2, BadLength = 16, BadRequest = 1 };
typedef unsigned XID;
typedef struct screen *ScreenPtr;
typedef struct { int x, y, width, height, depth, bitsPerPixel; ScreenPtr pScreen; int type; } Drawable, *DrawablePtr;
typedef struct { int x1, y1, x2, y2; } Box, *BoxPtr;
typedef struct { Box extents; int count; } RegionRec, *RegionPtr;
#define RegionExtents(r) (&(r)->extents)
#define RegionNumRects(r) ((r)->count)
typedef struct { Drawable drawable; int viewable; RegionRec clipList; int redirectDraw; } Window, *WindowPtr;
typedef struct {
    Drawable drawable;
    struct { void *ptr; } devPrivate;
    int devKind, refcnt, screen_x, screen_y;
} Pixmap, *PixmapPtr;
struct screen {
    PixmapPtr (*GetScreenPixmap)(ScreenPtr);
    PixmapPtr (*GetWindowPixmap)(WindowPtr);
    void (*DestroyPixmap)(PixmapPtr);
};
enum { DRAWABLE_WINDOW = 1, RedirectDrawAutomatic, PictOpSrc, PICT_a8r8g8b8, PICT_x8r8g8b8,
       DamageReportRawRegion, TRUE, IncludeInferiors };
typedef uint8_t CARD8;
typedef int16_t INT16;
typedef uint16_t CARD16;
typedef struct {
    DrawablePtr pDrawable;
    RegionPtr pCompositeClip;
    int format, transform, alphaMap, subWindowMode, id, clientClipType, repeat;
} Picture, *PicturePtr;
typedef void (*CompositeProcPtr)(CARD8, PicturePtr, PicturePtr, PicturePtr, INT16, INT16,
                                 INT16, INT16, INT16, INT16, CARD16, CARD16);
typedef struct { CompositeProcPtr Composite; } PictureScreen, *PictureScreenPtr;
static PictureScreen render_screen;
#define GetPictureScreen(screen) (&render_screen)
typedef void *DamagePtr;
typedef void (*Report)(DamagePtr, RegionPtr, void *);
static Report damage_event;
static DamagePtr DamageCreate(Report report, void *destroy, int level, int internal, ScreenPtr s, void *closure) {
    assert(!destroy && level == DamageReportRawRegion && internal && s && !closure);
    damage_event = report;
    return s;
}
static void DamageRegister(DrawablePtr p, DamagePtr d) { assert(p && d); }
static void DamageUnregister(DrawablePtr p, DamagePtr d) { assert(p && d); }
static void DamageDestroy(DamagePtr d) { assert(d); }
static void release_pixmap(PixmapPtr p) { assert(--p->refcnt == 1); }
typedef struct { int swapped, sequence; unsigned req_len; void *requestBuffer; } Client, *ClientPtr;
typedef int ExtensionEntry;

static int render[2], scan[2], damage_count, redirected, mismatched, reject_extension;
static int (*dispatch)(ClientPtr);
static void (*shutdown_ddx)(ExtensionEntry *);
static struct screen_reply reply;
static Pixmap fb, layer;
static Window window;
static struct screen_request request;
static Client client = {0, 7, sizeof request / 4, &request};
static unsigned char heap[480][854*4], pixels[480][854*4];

static PixmapPtr root_pixmap(ScreenPtr p) { assert(p); return &fb; }
static PixmapPtr backing(WindowPtr w) { assert(w == &window); return redirected ? &fb : &layer; }
static int dixLookupWindow(WindowPtr *w, XID xid, ClientPtr c, unsigned rights) {
    assert(c == &client && rights == DixWriteAccess);
    *w = &window;
    return xid != 5;
}
static void DamageDamageRegion(DrawablePtr d, RegionRec *r) {
    assert(d == &window.drawable && r->extents.x2 == 854 && r->extents.y2 == 480);
    ++damage_count;
}
#define FatalError(message) abort()
#define StandardMinorOpcode 0
static int AddExtension(const char *name, int events, int errors, int (*fn)(ClientPtr),
                         int (*other)(ClientPtr), void (*down)(ExtensionEntry *), int minor) {
    assert(!strcmp(name, SCREEN_EXTENSION) && !events && !errors && fn == other && !minor);
    if (reject_extension)
        return 0;
    dispatch = fn;
    shutdown_ddx = down;
    return 1;
}
static void WriteToClient(ClientPtr c, unsigned size, void *data) {
    assert(c == &client && size == sizeof reply);
    memcpy(&reply, data, size);
    assert(reply.type == X_Reply && reply.sequence == client.sequence && !reply.extra);
}
static void FlushAllOutput(void);
static int sync_count;
static int sync_ioctl(int fd, unsigned long code, const uint64_t *flags) {
    assert(fd >= 0 && code == _IOW('b', 0, uint64_t) && (*flags & 1));
    sync_count += (*flags & 4) ? -1 : 1;
    assert(sync_count >= 0);
    return 0;
}
#define ioctl sync_ioctl
#include "../dummy_screen.h"
#undef ioctl

static int expected, fenced;
static void render_src(CARD8 op, PicturePtr src, PicturePtr mask, PicturePtr dst, INT16 sx,
                       INT16 sy, INT16 mx, INT16 my, INT16 dx, INT16 dy, CARD16 w, CARD16 h) {
    assert(op == PictOpSrc && src && dst && !mask && !(sx | sy | mx | my | dx | dy) && w == 854 && h == 480);
    damage_event(NULL, NULL, NULL);
    for (int y = 0; y < 480; ++y)
        memcpy((char *)fb.devPrivate.ptr + y * fb.devKind,
               (char *)layer.devPrivate.ptr + y * layer.devKind, 854*4);
}
static void composite(int boxes, int client, int clipped) {
    RegionRec clip = {{0,0,854,480}, boxes};
    Picture src = {.pDrawable = &layer.drawable, .format = PICT_a8r8g8b8, .id = client,
                   .clientClipType = clipped};
    Picture dst = {.pDrawable = &fb.drawable, .pCompositeClip = &clip, .format = PICT_x8r8g8b8,
                   .subWindowMode = IncludeInferiors};
    render_screen.Composite(PictOpSrc, &src, NULL, &dst, 0,0,0,0,0,0,854,480);
}
static void FlushAllOutput(void) {
    assert(reply.success && sync_count == 1 + !!ddx.overlay.pixmap);
    struct screen_record record;
    int fd = screen_receive_fd(scan[1], request.ticket, &record);
    assert(fd >= 0 && record.generation == ddx.scene.current &&
           record.pitch == (unsigned)(record.generation ? layer.devKind : fb.devKind));
    unsigned char byte;
    assert(pread(fd, &byte, 1, 3*record.pitch+1) == 1 && byte == expected);
    close(fd);
    record.ticket.low += mismatched;
    if (fenced) {
        int pipefd[2];
        assert(!pipe(pipefd) && write(pipefd[1], "x", 1) == 1);
        assert(screen_send_fd(scan[1], &record, pipefd[0]));
        close(pipefd[0]);
        close(pipefd[1]);
    } else
        assert(send(scan[1], &record.ticket, sizeof record.ticket, 0) == sizeof record.ticket);
}

static void sample(int active) {
    request = (struct screen_request){128, SCREEN_SAMPLE, 4, 0, {88, 99}};
    assert(send(scan[1], &request.ticket, sizeof request.ticket, 0) == sizeof request.ticket);
    assert(dispatch(&client) == Success && reply.success == active);
}

static void publish_fd(int fd, unsigned stride, int accepted, unsigned char byte) {
    struct screen_record record = {{41, 9}, stride, 0};
    assert(screen_send_fd(render[1], &record, fd));
    request = (struct screen_request){128, SCREEN_PUBLISH, 4, 5, {44, 9}};
    assert(dispatch(&client) == Success && !reply.success);
    request.ticket = record.ticket;
    assert(dispatch(&client) == Success && reply.success == accepted);
    struct screen_receipt ack;
    assert(recv(render[1], &ack, sizeof ack, 0) == sizeof ack &&
           ack.ticket.low == 41 && ack.ticket.high == 9 && ack.installed == (unsigned)accepted);
    if (accepted) {
        expected = byte;
        assert(sync_count == 2 && layer.devKind == (int)stride && layer.devPrivate.ptr != pixels);
    }
}

static void publish(unsigned stride, int accepted) {
    FILE *f = tmpfile();
    assert(f && !ftruncate(fileno(f), stride*480));
    unsigned char byte = 23;
    assert(pwrite(fileno(f), &byte, 1, 3*stride+1) == 1);
    publish_fd(fileno(f), stride, accepted, byte);
    fclose(f);
}

static void endpoint(const char *key, int pair[2]) {
    char number[20];
#ifdef __linux__
    int type = SOCK_SEQPACKET;
#else
    int type = SOCK_DGRAM;
#endif
    assert(!socketpair(AF_UNIX, type, 0, pair));
    snprintf(number, sizeof number, "%d", pair[0]);
    assert(!setenv(key, number, 1));
}

static void configure(ScreenPtr screen, int short_buffer) {
    endpoint(SCREEN_RENDER_FD, render);
    endpoint(SCREEN_SCAN_FD, scan);
    FILE *raster = tmpfile();
    assert(raster && !ftruncate(fileno(raster), SCREEN_RASTER_PITCH*480 - short_buffer));
    char fd[16];
    snprintf(fd, sizeof fd, "%d", dup(fileno(raster)));
    fclose(raster);
    assert(!setenv(SCREEN_RASTER_FD, fd, 1));
    dummy_screen_init(screen);
    if (short_buffer || reject_extension) {
        assert(!dispatch && !shutdown_ddx && render_screen.Composite == render_src);
        assert(!sync_count && fb.devPrivate.ptr == heap && fb.refcnt == 1 && !ddx.root.pixmap);
        assert(fcntl(render[0], F_GETFD) < 0 && fcntl(scan[0], F_GETFD) < 0 && fcntl(atoi(fd), F_GETFD) < 0);
        close(render[1]);
        close(scan[1]);
    }
}

int main(void) {
    render_screen.Composite = render_src;
    struct screen screen = {root_pixmap, backing, release_pixmap};
    fb = (Pixmap){{0,0,854,480,24,32,&screen,0}, {heap}, sizeof *heap, 1,0,0};
    layer = (Pixmap){{0,0,854,480,32,32,&screen,0}, {pixels}, sizeof *pixels, 1,0,0};
    window = (Window){layer.drawable, 1, {{0,0,854,480}, 1}, RedirectDrawAutomatic};
    configure(&screen, 1);
    reject_extension = 1;
    configure(&screen, 0);
    reject_extension = 0;
    configure(&screen, 0);
    assert(dispatch && shutdown_ddx);
    client.req_len = 2;
    assert(dispatch(&client) == BadLength);
    client.req_len = 4;
    sample(1);
    publish(3584, 1);
    composite(2, 0, 0);
    assert(ddx.scene.current == 0);
    composite(1, 7, 0);
    assert(ddx.scene.current == 0);
    composite(1, 0, 1);
    assert(ddx.scene.current == 0);
    composite(1, 0, 0);
    assert(ddx.scene.current == 1);
    sample(1);
    /* Raster client updates the same pixmap between two composite swaps. */
    damage_event(NULL, NULL, NULL);
    expected = ((unsigned char *)fb.devPrivate.ptr)[3*fb.devKind+1] = 89;
    assert(ddx.scene.current == 0 && ((unsigned char *)layer.devPrivate.ptr)[3*layer.devKind+1] == 23);
    redirected = 1;
    publish(3584, 0);
    redirected = 0;
    window.clipList.count = 2;
    publish(3584, 0);
    window.clipList.count = 1;
    publish(3400, 0);
    fenced = 1;
    sample(1);
    assert(damage_count == 1 && reply.declined == 3 && reply.changes == 1);
    void *first_view = layer.devPrivate.ptr;
    int old_pin = ddx.overlay.view.fd, recycled = dup(old_pin);
    assert(recycled >= 0);
    publish(3456, 1);
    composite(1, 0, 0);
    assert(damage_count == 2 && !reply.reused && fcntl(old_pin, F_GETFD) >= 0);
    int other_pin = ddx.overlay.view.fd;
    /* A producer can draw new pixels after the first release. */
    unsigned char replacement = 67;
    assert(pwrite(recycled, &replacement, 1, 3*3584+1) == 1);
    publish_fd(recycled, 3584, 1, replacement);
    close(recycled);
    assert(layer.devPrivate.ptr == first_view && reply.reused == 1 && fcntl(old_pin, F_GETFD) < 0);
    assert(damage_count == 3 && fcntl(other_pin, F_GETFD) >= 0);
    composite(1, 0, 0);
    mismatched = 1;
    sample(1);
    assert(layer.devPrivate.ptr != pixels && ddx.scene.ticket.low);
    damage_event(NULL, NULL, NULL);
    assert(sync_count == 1 && layer.devPrivate.ptr == pixels && pixels[3][1] == expected);
    publish(3584, 0);
    shutdown_ddx(NULL);
    assert(fcntl(other_pin, F_GETFD) < 0);
    assert(!sync_count && fb.devPrivate.ptr == heap && fb.devKind == sizeof *heap && heap[3][1] == expected);
    close(render[1]);
    close(scan[1]);
}
