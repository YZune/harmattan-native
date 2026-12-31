/* Solid colours identify the backing desktop, direct client and overlay. */
enum { HOME_BG = 0xabcdef, APP_BG = 0x123456, OVERLAY_BG = 0x345678 };

static void check_root(unsigned color, int stable) {
    static uint32_t rotated[HEIGHT * WIDTH];
    XImage *image = desktop_image(rotated);
    assert(image && image->data == (char *)rotated && XGetPixel(image, 239, 417) == color);
    assert(overlay_ready() == stable);
    release_image(image);
}

static void mark_redirect(void) {
    XChangeProperty(client, swap_listener, swap_message, XA_CARDINAL, 32, PropModeReplace, NULL, 0);
}

#ifdef HANDOFF_STRESS
#include <stdatomic.h>

struct overlay_cycle {
    Window app, overlay;
    atomic_int done;
};

/* Let the producer and reader run independently on their own connections.
 * Vary the phase of the read and cancel one show in three before painting.
 * Bring the direct app back underneath the overlay before removing it. */
static void *cycle_overlay(void *arg) {
    struct overlay_cycle *cycle = arg;
    /* Coprime periods sweep the reader across all three stages. */
    for (int i = 1; i <= 1024; ++i) {
        mark_redirect();
        XCompositeRedirectWindow(client, cycle->app, CompositeRedirectManual);
        XSync(client, False);
        usleep(250 * (i % 10));
        if (i % 3) {
            XMapWindow(client, cycle->overlay);
            XDeleteProperty(client, swap_listener, swap_message);
            XSync(client, False);
            usleep(300 * (i % 7));
        }
        XCompositeUnredirectWindow(client, cycle->app, CompositeRedirectManual);
        XClearWindow(client, cycle->app);
        if (i % 3)
            XUnmapWindow(client, cycle->overlay);
        else
            XDeleteProperty(client, swap_listener, swap_message);
        XSync(client, False);
        usleep(200 * (i % 11));
    }
    atomic_store(&cycle->done, 1);
    return NULL;
}

static void stress_handoff(Window app, int shared) {
    struct overlay_cycle cycle = {.app = app};
    cycle.overlay = XCreateSimpleWindow(client, root, 0, 0, CANVAS_W, CANVAS_H, 0, 0, OVERLAY_BG);
    atomic_init(&cycle.done, 0);
    pthread_t producer;
    assert(!pthread_create(&producer, NULL, cycle_overlay, &cycle));
    unsigned reads = 0, exposed = 0, late = 0, accepted = 0;
    do {
        assert(need_frame(1400, 1));
        /* Read even when the first check would have skipped the frame.
         * Count exposures that only the second check could have caught. */
        int pending = overlay_pending;
        XImage *image = desktop_image(NULL);
        assert(image);
        unsigned color = XGetPixel(image, 239, 417);
        int ready = overlay_ready();
        release_image(image);
        ++reads;
        if (color == HOME_BG) {
            ++exposed;
            late += !pending;
            assert(!ready);
        } else {
            assert(color == APP_BG || color == OVERLAY_BG);
            accepted += ready;
        }
    } while (!atomic_load(&cycle.done));
    assert(!pthread_join(producer, NULL));
    assert(need_frame(1410, 1) && !overlay_pending);
    check_root(APP_BG, 1);
    XDestroyWindow(client, cycle.overlay);
    printf("Overlay handoffs 1024 shared=%d reads=%u exposed=%u late=%u accepted=%u\n",
           shared, reads, exposed, late, accepted);
    assert(exposed && accepted && !errors);
}
#endif

/* Use two real clients. The root really does expose Home before the
 * first overlay paint. The bridge must keep this out of the flip queue
 * even when redirection begins *after* the damage poll. */
static void check_handoff(void) {
    Window home = make_window("meegotouchhome", CANVAS_W, CANVAS_H, HOME_BG);
    Window app = make_window("calc", CANVAS_W, CANVAS_H, APP_BG);
    for (int shared = 0; shared < 2; ++shared) {
        if (shared && !attach_surface(getuid()))
            break;
        assert(need_frame(1330, 1));
        check_root(APP_BG, 1);
#ifdef FAJITA_LINUX_739
        /* An unmap can arrive during the root read, before the WM has
         * even requested redirection. Keep the exposed root off screen. */
        scanout_root_owner(&withdrawal, app);
        XUnmapWindow(client, app);
        XSync(client, False);
        check_root(HOME_BG, 0);
        assert(need_frame(1330, 0));
        check_root(HOME_BG, 0);
        mark_redirect();
        XSync(client, False);
        assert(need_frame(1331, 0) && overlay_pending && !withdrawal.until_ms);
        check_root(HOME_BG, 0);
        XMapWindow(client, app);
        XDeleteProperty(client, swap_listener, swap_message);
        XSync(client, False);
        assert(need_frame(1331, 0));
        check_root(APP_BG, 1);
        /* A cancelled redirect has no new shared publication. */
        assert(scanout_source_ready(&withdrawal, 0, 0));
#endif
        /* A server grab must not stop either connection on the panel
         * path. The ordinary client holds the grab until the bridge has
         * observed both a repaint and the restored surface. */
        XGrabServer(client);
        XSync(client, False);
        XSetWindowBackground(client, app, OVERLAY_BG);
        XClearWindow(client, app);
        XSync(client, False);
        XSync(d, False);
        assert(need_frame(1331, 0));
        check_root(OVERLAY_BG, 1);
        XSetWindowBackground(client, app, APP_BG);
        XClearWindow(client, app);
        XSync(client, False);
        assert(need_frame(1332, 0));
        check_root(APP_BG, 1);
        XUngrabServer(client);
        XSync(client, False);
        mark_redirect();
        XCompositeRedirectWindow(client, app, CompositeRedirectManual);
        XSync(client, False);
        check_root(HOME_BG, 0);
        assert(need_frame(1340, 0));
        check_root(HOME_BG, 0);
        Window overlay = make_window("overlay", CANVAS_W, CANVAS_H, OVERLAY_BG);
        XDeleteProperty(client, swap_listener, swap_message);
        XSync(client, False);
        assert(need_frame(1350, 0));
#ifdef FAJITA_LINUX_739
        /* Feed the actual marker pair and simulate a published GBM
         * buffer followed by Xorg's automatic copy of that buffer. */
        assert(!scanout_source_ready(&withdrawal, 1, 0));
        assert(scanout_source_ready(&withdrawal, 1, 1));
#endif
        check_root(OVERLAY_BG, 1);
        XDestroyWindow(client, overlay);
        XCompositeUnredirectWindow(client, app, CompositeRedirectManual);
        XClearWindow(client, app);
        XSync(client, False);
        assert(need_frame(1360, 1));
        check_root(APP_BG, 1);
        /* Unrelated properties cannot stall scanout. A cancelled show
         * must wake the reader even without a swap or further damage. */
        XChangeProperty(client, swap_listener, XA_WM_NAME, XA_STRING, 8, PropModeReplace, NULL, 0);
        XSync(client, False);
        check_root(APP_BG, 1);
        mark_redirect();
        XSync(client, False);
        assert(need_frame(1370, 0));
        check_root(APP_BG, 0);
        XDeleteProperty(client, swap_listener, swap_message);
        XSync(client, False);
        assert(poll_redraw(-1, 100, 1) && need_frame(1380, 0));
        check_root(APP_BG, 1);
        mark_redirect();
        XDeleteProperty(client, swap_listener, swap_message);
        XSync(client, False);
        assert(need_frame(1390, 0));
        check_root(APP_BG, 1);
#ifdef HANDOFF_STRESS
        stress_handoff(app, shared);
#endif
        detach_surface();
    }
    XDestroyWindow(client, app);
    XDestroyWindow(client, home);
    XSync(client, False);
    inspect();
    assert(!errors);
    puts("PASS direct window to overlay, including redirect during root read");
}
