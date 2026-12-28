/* The display server and bridge share one disposable, owner-only X image.
 * Do not expose it over USB. The ordinary XGetImage path stays available on
 * local servers without MIT-SHM or if a transfer fails. */
#include <X11/extensions/XShm.h>
#include "../../adapters/graphics/canvas.h"
#include <sys/ipc.h>
#include <sys/shm.h>

/* The optional thumbnail thread uses its own X connection and segment. */
static _Thread_local XShmSegmentInfo segment;
static _Thread_local XImage *shared_surface;
static _Thread_local Display *shm_display;
static _Thread_local int shm_opcode, shm_waiting, shm_failed, thumbnail_reader;
static int shared_frames;

static int surface_error(Display *display, XErrorEvent *event) {
    if (thumbnail_reader || (shm_waiting && display == shm_display && event->request_code == shm_opcode)) {
        shm_failed = 1;
        return 1;
    }
    return 0;
}

static void detach_surface(void) {
    if (!shared_surface)
        return;
    shm_waiting = 1;
    XShmDetach(shm_display, &segment);
    XSync(shm_display, False);
    shm_waiting = 0;
    shared_surface->data = NULL;
    XDestroyImage(shared_surface);
    shared_surface = NULL;
    shmdt(segment.shmaddr);
}

static int attach_image(Display *d, uid_t server) {
    shm_display = d;
    int first, error;
    if (!XQueryExtension(d, "MIT-SHM", &shm_opcode, &first, &error) || !XShmQueryExtension(d))
        return 0;
    XImage *im = XShmCreateImage(d, DefaultVisual(d, DefaultScreen(d)), DefaultDepth(d, DefaultScreen(d)),
                                 ZPixmap, NULL, &segment, CANVAS_W, CANVAS_H);
    if (!im)
        return 0;
    segment.shmid = -1;
    segment.shmaddr = (char *)-1;
    if (im->bits_per_pixel != 32 || im->bytes_per_line != CANVAS_W*4)
        goto fail;
    segment.shmid = shmget(IPC_PRIVATE, CANVAS_H * (size_t)im->bytes_per_line, IPC_CREAT | 0600);
    if (segment.shmid < 0)
        goto fail;
    segment.shmaddr = shmat(segment.shmid, NULL, 0);
    if (segment.shmaddr == (char *)-1)
        goto fail;
    if (server != getuid()) {
        struct shmid_ds attributes;
        if (shmctl(segment.shmid, IPC_STAT, &attributes))
            goto fail;
        attributes.shm_perm.uid = server;
        if (shmctl(segment.shmid, IPC_SET, &attributes))
            goto fail;
    }
    segment.readOnly = False;
    im->data = segment.shmaddr;
    XSync(d, False);
    shm_waiting = 1;
    shm_failed = 0;
    if (!XShmAttach(d, &segment))
        shm_failed = 1;
    XSync(d, False);
    shm_waiting = 0;
    if (shm_failed)
        goto fail;
    shared_surface = im;
    if (!shmctl(segment.shmid, IPC_RMID, NULL))
        return 1;
    detach_surface();
    shmctl(segment.shmid, IPC_RMID, NULL);
    return 0;
fail:
    if (segment.shmid >= 0)
        shmctl(segment.shmid, IPC_RMID, NULL);
    if (segment.shmaddr != (char *)-1)
        shmdt(segment.shmaddr);
    im->data = NULL;
    XDestroyImage(im);
    return 0;
}

/* Order the root read with the overlay markers, including the non-SHM
 * fallback. Keep the thumbnail worker on its independent connection. */
static Display *screen_reader(void) { return watch ? watch : d; }
static int attach_surface(uid_t server) { return attach_image(screen_reader(), server); }

static int shared_image(Drawable object) {
    if (!shared_surface)
        return 0;
    shm_waiting = 1;
    shm_failed = 0;
    int ok = XShmGetImage(shm_display, object, shared_surface, 0, 0, AllPlanes);
    shm_waiting = 0;
    return ok && !shm_failed;
}

static XImage *root_image(void) {
    if (shared_surface) {
        if (shared_image(root)) {
            ++shared_frames;
            return shared_surface;
        }
        detach_surface();
    }
    return XGetImage(screen_reader(), root, 0, 0, CANVAS_W, CANVAS_H, AllPlanes, ZPixmap);
}

#ifdef WITH_MCOMPOSITOR
#include "rotate.h"
static XImage portrait;
_Alignas(16) static uint32_t cpu_portrait[HEIGHT * WIDTH];
static XImage *desktop_image(uint32_t *logical) {
    if (!logical)
        logical = cpu_portrait;
    XImage *im = root_image();
    if (!im)
        return NULL;
    int ok = im->bits_per_pixel == 32 && im->bytes_per_line == CANVAS_W * 4;
    if (ok) {
        portrait = *im;
        portrait.width = WIDTH;
        portrait.height = HEIGHT;
        portrait.data = (char *)logical;
        portrait.bytes_per_line = WIDTH * 4;
        rotate_screen(logical, (const uint32_t *)im->data);
    }
    if (im != shared_surface)
        XDestroyImage(im);
    return ok ? &portrait : NULL;
}
#else
static XImage *desktop_image(uint32_t *unused) {
    (void)unused;
    return root_image();
}
#endif

static void release_image(XImage *im) {
#ifdef WITH_MCOMPOSITOR
    if (im == &portrait)
        return;
#endif
    if (im != shared_surface)
        XDestroyImage(im);
}
