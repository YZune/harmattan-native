#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include "../startup_pixels.h"
#include "../../../adapters/graphics/startup_signal.h"

struct fb_var_screeninfo {
    unsigned xres, yres, bits_per_pixel, xoffset, yoffset;
    struct { unsigned offset; } red, green, blue;
    unsigned activate;
};
struct fb_fix_screeninfo { unsigned line_length, smem_len; };
enum { FBIOGET_VSCREENINFO, FBIOGET_FSCREENINFO, FBIOPUT_VSCREENINFO };
enum { FB_ACTIVATE_NOW = 0, FB_ACTIVATE_FORCE = 128 };
static struct fb_var_screeninfo var = {W,H,32,0,0,{16},{8},{0},0};
static struct fb_fix_screeninfo fix;
static int commits, fail_commit;
static int ioctl(int fd, int request, void *buf) {
    if (fd != 3) {
        errno = EBADF;
        return -1;
    }
    if (request == FBIOGET_VSCREENINFO)
        memcpy(buf, &var, sizeof var);
    else if (request == FBIOPUT_VSCREENINFO) {
        struct fb_var_screeninfo expected = var;
        expected.activate = FB_ACTIVATE_NOW | FB_ACTIVATE_FORCE;
        assert(!memcmp(buf, &expected, sizeof expected));
        commits++;
        if (fail_commit) {
            errno = EIO;
            return -1;
        }
    }
    else {
        assert(request == FBIOGET_FSCREENINFO);
        memcpy(buf, &fix, sizeof fix);
    }
    return 0;
}
#define FAJITA_FB_ACTIVATE 1
#include "../fb_layout.h"

static unsigned char rgb[WIDTH * HEIGHT * 3];
static uint32_t page[STRIDE_MAX * H / 4];
static volatile sig_atomic_t wave, movie, busy, nested;
static void indicator(int number) {
    if (number == MPI_WAVE) {
        nested = busy;
        wave = 1;
    } else if (number == SIGUSR2)
        movie = 1;
}

static void signals(void) {
    struct sigaction action = {0};
    action.sa_handler = indicator;
    assert(!sigemptyset(&action.sa_mask));
    assert(!sigaction(MPI_WAVE, &action, NULL) && !sigaction(SIGUSR2, &action, NULL));
    assert(wave_mask(SIG_BLOCK));
    assert(block_indicator_stop());
    assert(!raise(SIGTERM));
    assert(!wave_at_frame_boundary());
    for (int i = 0; i < 256; ++i) {
        busy = 1;
        wave = movie = 0;
        assert(!raise(MPI_WAVE) && !wave);
        assert(!raise(SIGUSR2) && movie);
        busy = 0;
        assert(wave_at_frame_boundary() && wave && !nested);
        assert(!wave_at_frame_boundary());
    }
    sigset_t stop, pending;
    assert(!sigemptyset(&stop) && !sigaddset(&stop, SIGTERM));
    assert(!sigpending(&pending) && sigismember(&pending, SIGTERM) == 1);
    int signal_number = 0;
    assert(!sigwait(&stop, &signal_number) && signal_number == SIGTERM);
    assert(!sigprocmask(SIG_UNBLOCK, &stop, NULL));
}

int main(void) {
    signals();
    for (int y = 0; y < WIDTH; ++y)
        for (int x = 0; x < HEIGHT; ++x) {
            unsigned char *p = rgb + (y * HEIGHT + x)*3;
            p[0] = x >> 2;
            p[1] = y >> 1;
            p[2] = (x & 3)*2 + (y & 1);
        }
    for (int stride = W*4; stride <= STRIDE_MAX; stride += STRIDE_MAX-W*4) {
        fix.line_length = stride;
        fix.smem_len = stride*H;
        assert(fb_stride(3) == stride);
        memset(page, 0xab, sizeof page);
        logo_pixels((unsigned char *)page, stride, rgb);
        for (int y = 0; y < H; ++y)
            for (int x = 0; x < stride/4; ++x) {
                uint32_t value = page[y*stride/4+x];
                if (y < 209 || y >= 2131 || x >= 1080) {
                    assert(!value);
                    continue;
                }
                int sx = ((2*x+1)*480)/2160, sy = ((2*(y-209)+1)*854)/3844;
                assert((value >> 24) == 255 && (value & 255) < 8);
                assert(((int)(value >> 16 & 255)*4 + (int)(value & 255)/2) == sy);
                assert(((int)(value >> 8 & 255)*2 + (int)(value & 1)) == 479-sx);
            }
    }
    assert(!fb_stride(-1) && !fb_stride(4));
    assert(fb_activate_current(-1) == EBADF && !commits);
    assert(!fb_activate_current(3) && commits == 1);
    fail_commit = 1;
    assert(fb_activate_current(3) == EIO && commits == 2);
    --fix.smem_len;
    assert(!fb_stride(3));
    fix.smem_len += 1 + H*4;
    fix.line_length += 4;
    assert(!fb_stride(3));
    fix.line_length = W*4+1;
    assert(!fb_stride(3));
    fix.line_length = W*4;
    var.red.offset = 0;
    assert(!fb_stride(3));
    assert(fb_activate_current(3) == EINVAL && commits == 2);
    var.red.offset = 16;
    var.yoffset = 1;
    assert(!fb_stride(3));
    assert(fb_activate_current(3) == EINVAL && commits == 2);
    puts("PASS MPI still, rotation, scale, padding and 6T framebuffer bounds");
}
