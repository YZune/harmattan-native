#define _GNU_SOURCE
#include <assert.h>
#include <string.h>
#include "../../../adapters/graphics/gles_channel.h"
#include "../rotate.h"
#include "gles_layout.h"
#include "../compositor_log.h"
#include "../motion_tag.h"
#include <stdlib.h>
#include "../../../adapters/graphics/motion_quad.h"

typedef struct {
    int width, height, bits_per_pixel, bytes_per_line;
    char *data;
} XImage;
#include "../startup_sample.h"

static void check_grid(void) {
    static uint32_t original[854*480], rotated[854*480];
    for (unsigned i = 0; i < 854*480; ++i)
        original[i] = 12345u*i;
    rotate_screen(rotated, original);
    XImage a = {854, 480, 32, 854*4, (char *)original};
    XImage b = {480, 854, 32, 480*4, (char *)rotated};
    assert(startup_grid(&a, 0) == startup_grid(&b, 1));
    assert(!startup_grid(&a, 1));
    rotated[479] ^= 0xff000000u;
    assert(startup_grid(&a, 0) == startup_grid(&b, 1));
    rotated[479] ^= 1;
    assert(startup_grid(&a, 0) != startup_grid(&b, 1));
}

static void compositor_diagnostics(void) {
    assert(gl_diagnostic("EGL backed_window=1\n"));
    assert(gl_diagnostic("EGL retired=unmapped window=25165930\n"));
    assert(gl_diagnostic("EGL retired=absent window=25165930\n"));
    assert(!gl_diagnostic("EGL retired=viewable window=25165930\n"));
    assert(!gl_diagnostic("EGL retired=absent window=25165930 other\n"));
    const char *stat = "GLES swaps=100 draws=400 uploads=40 programs=6 errors=0\n";
    struct gl_output log = {0};
    for (int i = 0; i < 96; ++i)
        assert(gl_log_line(&log, 1, stat) == stat);
    assert(log.lines == 96 && !log.incomplete);
    assert(!gl_log_line(&log, 1, "ordinary client message\n") && !log.incomplete);
    struct gl_output interactive = log;
    assert(!gl_log_line(&log, 1, stat) && log.incomplete && !log.skipped);
    assert(!gl_log_line(&interactive, 0, stat) && !interactive.incomplete && interactive.skipped == 1);
    const char *failure[] = {"EGL invalid=201\n", "EGL invalid=204\n", "GLES error=1282 swap=101\n",
        "GLES image_release_failed=300c\n",
        "GLES swaps=200 draws=450 uploads=41 programs=6 errors=1\n", "symbol lookup error: client\n"};
    for (unsigned i = 0; i < sizeof failure / sizeof *failure; ++i) {
        for (int replay = 0; replay < 2; ++replay) {
            struct gl_output full = interactive;
            assert(!gl_log_line(&full, replay, failure[i]) && full.incomplete);
        }
    }
    struct gl_output loader = {0};
    assert(!strcmp(gl_log_line(&loader, 1, "client: undefined symbol: name\n"), "WM loader-error=1\n"));
    const char *failure_marker = gl_log_line(&loader, 1, "GLES image_release_failed=300c extra\n");
    assert(failure_marker && !strcmp(failure_marker, "GLES failed=image_release\n"));
    assert(!gl_log_line(&loader, 1, "client GLES image_release_failed=300c\n"));
    assert(loader.lines == 2 && !loader.incomplete);
}

static void packets(void) {
    int pair[2];
    unsigned words[] = {gl_record_size(4), 0}, reply = 0;
    assert(!socketpair(AF_UNIX, SOCK_DGRAM, 0, pair));
    assert(!channel_read(pair[1], &reply, 0));
    assert(!channel_reply_timeout(-1));
    assert(channel_reply_timeout(pair[1]));
    struct timeval limit;
    socklen_t n = sizeof limit;
    assert(!getsockopt(pair[1], SOL_SOCKET, SO_RCVTIMEO, &limit, &n));
    assert(n == sizeof limit && limit.tv_sec == 5 && !limit.tv_usec);
    for (int timeout = -1; timeout <= 10; timeout += 11) {
        for (size_t size = 1; size <= sizeof words; size++) {
            assert(send(pair[0], words, size, 0) == (ssize_t)size);
            assert(channel_read(pair[1], &reply, timeout) == (size == sizeof reply));
            if (size == sizeof reply)
                assert(reply == words[0]);
        }
    }
    limit = (struct timeval){.tv_usec = 20000};
    assert(!setsockopt(pair[1], SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof limit));
    assert(!channel_read(pair[1], &reply, -1) && (errno == EAGAIN || errno == EWOULDBLOCK));
    close(pair[0]);
    close(pair[1]);
}

static void pixel_gaps(void) {
    unsigned char src[48], dst[48];
    for (unsigned i = 0; i < sizeof src; ++i)
        src[i] = i;
    for (unsigned a = 1; a <= 8; a *= 2) {
        struct gl_pixel_rows rows = gl_pixel_rows(3, 3, 0x1907, 0x1401, a);
        assert(rows.row == 9 && rows.bytes == (int)(2*rows.stride + 9));
        memset(dst, 0xa5, sizeof dst);
        gl_copy_pixels(dst, src, rows);
        for (unsigned i = 0; i < sizeof dst; ++i)
            assert(dst[i] == (i < (unsigned)rows.bytes && i % rows.stride < 9 ? i : 0xa5));
    }
    gl_copy_pixels(NULL, NULL, gl_pixel_rows(3, 0, 0x1907, 0x1401, 4));
}

int main(void) {
    check_grid();
    pixel_gaps();
    compositor_diagnostics();
    packets();
    const uint32_t argb[] = {0x00, 0xffabcdef, 0xff770033, 0xff000055};
    uint32_t rgba[4];
    texture_rows(rgba, argb, 2, 2, 0);
    assert(!rgba[0] && rgba[1] == 0xffefcdab && rgba[2] == 0xff330077 && rgba[3] == 0xff550000);
    for (unsigned a = 1; a < 255; ++a) {
        texture_rows(rgba, (uint32_t[]){a<<24 | a<<16 | 1u}, 1, 1, 0);
        assert(rgba[0] == (a<<24 | 0x10000u | a));
    }
    texture_rows(rgba, argb, 2, 2, 1);
    assert(rgba[0] == 0xff000000);
    static unsigned char test[GL_BYTES];
    for (unsigned i = 0; i < GL_BYTES; i += 4) {
        int blue = i >= GL_BYTES - GL_WIDTH*4;
        test[i] = blue ? 255 : 0;
        test[i+1] = blue ? 0 : 127 + (i/4)%2;
        test[i+2] = blue ? 0 : 255;
        test[i+3] = 255;
    }
    assert(gl_swap_pattern(test));
    for (unsigned i = 0; i < 4; ++i) {
        test[i] ^= 64;
        assert(!gl_swap_pattern(test));
        test[i] ^= 64;
        test[GL_BYTES-4+i] ^= 64;
        assert(!gl_swap_pattern(test));
        test[GL_BYTES-4+i] ^= 64;
    }
    _Static_assert(sizeof(struct gl_packet) == 48, "wire format drift");
    _Static_assert(sizeof(struct gl_channel) == 24 + GL_BYTES + GL_BATCH, "wire format drift");
    assert(gl_record_size(0) == 48 && gl_record_size(1) == 52 && gl_record_size(4) == 52);
    assert(gl_record_size(GL_BATCH-48) == GL_BATCH);
    assert(!gl_record_size(GL_BATCH-47) && !gl_record_size(UINT32_MAX));
    assert(gl_pitch_size(854, 480, 0x1908, 0x1401, 4) == GL_BYTES);
    assert(gl_pitch_size(854, 480, 0x80e1, 0x1401, 4) == GL_BYTES);
    /* RGB rows have alignment padding except after the last pixel. */
    assert(gl_pitch_size(7, 4, 0x1907, 0x1401, 8) == 3*24+21);
    assert(gl_pitch_size(5, 2, 0x1907, 0x8363, 4) == 22);
    assert(gl_pitch_size(0, 30, 0x1907, 0x1401, 4) == 0);
    assert(gl_pitch_size(50, 0, 0x1907, 0x1401, 4) == 0);
    for (int i = 0; i < 100; ++i)
        assert((gl_pitch_size(7, 2, 0x1907, 0x1401, i) >= 0) ==
               (i == 1 || i == 2 || i == 4 || i == 8));
    assert(gl_pitch_size(4097, 1, 0x1908, 0x1401, 4) == -1);
    assert(gl_pitch_size(1, UINT32_MAX, 0x1908, 0x1401, 4) == -1);
    assert(gl_pitch_size(1, 1, 0x1908, 0x1406, 4) == -1);
    assert(gl_pitch_size(1, 1, 0, 0x1401, 4) == -1);
    assert(gl_component(0x1401) == 1 && gl_component(0x1403) == 2 &&
           gl_component(0x1406) == 4 && !gl_component(0));
    assert(gl_real(gl_word(-854.25f)) == -854.25f && gl_word(-0.0f) == 0x80000000);
    const float rect[] = {36, 0, 36, 480, 854, 480, 854, 0};
    struct motion_quad q = {0};
    float matrix[16] = {[0] = 1, [5] = 1, [13] = -480};
    motion_matrix(&q, matrix);
    motion_vertices(&q, (float[8]){0, 0, 0, 22, 854, 22, 854, 0});
    assert(!q.distance);
    matrix[13] = 0.75f;
    motion_matrix(&q, matrix);
    motion_vertices(&q, rect);
    assert(q.distance == -750);
    matrix[0] = 0.875f;
    motion_matrix(&q, matrix);
    assert(!q.world);
    matrix[0] = 1;
    matrix[13] = gl_real(0x7fc00000);
    motion_matrix(&q, matrix);
    assert(!q.world);
    assert(gl_diagnostic("GLES renderer=FD630 size=854x480 pixel=ok\n"));
    assert(gl_diagnostic("GLES swaps=3 draws=4 uploads=532 programs=8 errors=0\n"));
    assert(gl_diagnostic("EGL projection=854x480 location=-1\n"));
    assert(gl_diagnostic("GLES texture_image=1\n"));
    assert(gl_diagnostic("EGL transfer=32\n"));
    assert(gl_diagnostic("EGL transfer=24\n"));
    assert(!gl_diagnostic("EGL transfer=48\n"));
    assert(!gl_diagnostic("EGL shadow_rows=22\n"));
    assert(!gl_diagnostic("EGL projection=854x480 location=\n"));
    assert(!gl_diagnostic("EGL surface=0x0 depth=12345678901\n"));
    assert(!gl_diagnostic("EGL swipe_core=1\nextra"));
    assert(!gl_diagnostic("GLES renderer=secret\n"));
    assert(!gl_diagnostic("GLES failed=1 egl=4 errno=-"));
    static uint32_t wide[GL_HEIGHT][GL_WIDTH], pixels[GL_WIDTH][GL_HEIGHT];
    for (int y = 0; y < GL_HEIGHT; ++y)
        for (int x = 0; x < GL_WIDTH; ++x)
            wide[y][x] = y * GL_WIDTH + x;
    rotate_screen(&pixels[0][0], &wide[0][0]);
    for (int y = 0; y < 854; ++y)
        for (int x = 0; x < 480; ++x)
            assert(pixels[y][x] == wide[479-x][y]);
    unsigned tag = motion_tag(pixels, sizeof pixels[0], TAG_UPRIGHT);
    assert(motion_tag(wide, sizeof wide[0], TAG_X11) == tag);
    /* The CPU audit uses the actual X root, including a padded stride.
     * Compare every pixel, especially the two columns after the NEON loop. */
    static uint32_t padded[GL_HEIGHT*896];
    for (int pitch = 864; pitch <= 896; pitch += 32) {
        memset(padded, 0xd5, sizeof padded);
        for (int i = 0; i < GL_HEIGHT; ++i)
            memcpy(padded + i*pitch, wide[i], sizeof wide[i]);
        memset(pixels, 0xff, sizeof pixels);
        rotate_pitch(&pixels[0][0], padded, pitch);
        assert(motion_tag(padded, pitch*4, TAG_X11) == tag);
        for (int y = 0; y < GL_WIDTH; ++y)
            for (int x = 0; x < GL_HEIGHT; ++x)
                assert(pixels[y][x] == wide[GL_HEIGHT-1-x][y]);
    }
    /* Exercise padded pitch, letterboxing and nonintegral scaling. */
    static uint32_t page[H][W+8];
    for (int y = TOP; y < TOP+VIEW; ++y)
        for (int x = 0; x < W; ++x)
            page[y][x] = pixels[ui_y(y)][ui_x(x)] | 0xff000000u;
    assert(motion_tag(page, sizeof page[0], TAG_PANEL) == tag);
    page[panel_y(42)][panel_x(1)] ^= 0x100;
    assert(motion_tag(page, sizeof page[0], TAG_PANEL) != tag);
    pixels[42][1] ^= 0xff000000u;
    assert(motion_tag(pixels, sizeof pixels[0], TAG_UPRIGHT) == tag);
    pixels[42][1] ^= 1;
    assert(motion_tag(pixels, sizeof pixels[0], TAG_UPRIGHT) != tag);
    return 0;
}
