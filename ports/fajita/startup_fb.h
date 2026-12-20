/* Before the hardware pack supplies MPI's GLES worker, the display
 * driver can already scan out the original still from the initramfs.
 * Leave the fbdev page live until the first compositor page flip. */
#include <linux/kd.h>
#include <sys/mman.h>
#include "startup_pixels.h"
#include "fb_layout.h"

static int startup_graphics(void) {
    int tty = open("/dev/tty1", O_RDWR | O_CLOEXEC | O_NOCTTY);
    if (tty < 0)
        return 0;
    int ok = !ioctl(tty, KDSETMODE, KD_GRAPHICS);
    close(tty);
    return ok;
}

static int startup_page(int fb, int stride) {
    /* Only the decoder inherits this descriptor. Never pass it fb or tty. */
    int fd = memfd_create("mpi-logo", 0);
    if (fd < 0)
        return 0;
    char arg[16];
    snprintf(arg, sizeof arg, "%d", fd);
    size_t bytes = (size_t)stride * H;
    size_t length = WIDTH * HEIGHT * 3;
    unsigned char *rgb = malloc(length), *page = malloc(bytes);
    int ok = rgb && page &&
             run("PR1.3 logo", (char *[]){"/bin/startup-logo", arg, NULL}, NULL) &&
             lseek(fd, 0, SEEK_END) == (off_t)length && pread(fd, rgb, length, 0) == (ssize_t)length;
    close(fd);
    if (ok) {
        logo_pixels(page, stride, rgb);
        ok = write(fb, page, bytes) == (ssize_t)bytes && lseek(fb, 0, SEEK_SET) == 0;
        unsigned char readback[STRIDE_MAX];
        for (int y = 0; ok && y < H; ++y)
            ok = read(fb, readback, stride) == stride && !memcmp(readback, page + y * stride, W * 4);
    }
    free(page);
    free(rgb);
    return ok;
}

static void show_startup_logo(long start) {
    static int attempted;
    if (attempted || !is_fajita_panel())
        return;
#ifdef FAJITA_FB_ACTIVATE
    /* With the VT already in graphics mode the new fbdev can be registered
     * with an idle CRTC. Put the original still on the page before enabling it. */
    int activate = !display_active();
    if (activate && !(field_is(DSI "/enabled", "disabled") && field_is(DSI "/dpms", "On") &&
                      field_is("/sys/module/fajita_ams641rw/parameters/prepared", "0") &&
                      field_is("/sys/module/fajita_ams641rw/parameters/enabled", "0")))
        return;
#else
    if (!display_active())
        return;
#endif
    attempted = 1;
    int fb = open("/dev/fb0", O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    int stride = fb_stride(fb);
    int ok = stride && startup_page(fb, stride);
#ifdef FAJITA_FB_ACTIVATE
    if (ok && activate && !display_active()) {
        int error = fb_activate_current(fb);
        ok = !error && display_active();
        say("BOOT_FB activate=%d active=%d\n", error, ok);
    } else if (ok) {
        ok = display_active();
        say("BOOT_FB already_active=%d\n", ok);
    }
#endif
    if (fb >= 0)
        close(fb);
    say("BOOT_LOGO readback=%d stride=%d ms=%ld\n", ok, stride, ms() - start);
}
