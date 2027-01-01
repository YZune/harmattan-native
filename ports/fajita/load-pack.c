/* Authenticate one fixed-size blob before decompression or file creation.
 * The boot image owns all lengths, destinations and expected hashes.
 * PID 1 executes this once as a separate process. On rejection we exit
 * immediately, releasing the temporary buffers and file descriptors. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/if_alg.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef WCN739_DAILY
extern size_t ZSTD_findFrameCompressedSize(const void *, size_t);
extern unsigned long long ZSTD_getFrameContentSize(const void *, size_t);
extern size_t ZSTD_decompress(void *, size_t, const void *, size_t);
#elif defined(WCN739_RESIDENT)
/* liblzma is linked without headers in the cross sysroot. */
typedef enum {
    LZMA_OK = 0,
    LZMA_STREAM_END = 1,
    LZMA_NO_CHECK = 2,
    LZMA_UNSUPPORTED_CHECK = 3,
    LZMA_GET_CHECK = 4,
    LZMA_MEM_ERROR = 5,
    LZMA_MEMLIMIT_ERROR = 6,
    LZMA_FORMAT_ERROR = 7,
    LZMA_OPTIONS_ERROR = 8,
    LZMA_DATA_ERROR = 9,
    LZMA_BUF_ERROR = 10,
    LZMA_PROG_ERROR = 11,
    LZMA_SEEK_NEEDED = 12,
} lzma_ret;
typedef struct lzma_allocator lzma_allocator;
extern lzma_ret lzma_stream_buffer_decode(uint64_t *memlimit, uint32_t flags,
                                          const lzma_allocator *allocator,
                                          const uint8_t *in, size_t *in_pos, size_t in_size,
                                          uint8_t *out, size_t *out_pos, size_t out_size);
#endif
#if defined(PR13_LAYER_SECONDS) || (!defined(WCN739_RESIDENT) && !defined(WCN739_DAILY))
#include <zlib.h>
#endif
#include "pack_limits.h"

#ifdef WITH_ROM
#include "rom.h"
#endif

static int receive_data(int source, unsigned char *wire, unsigned length, int progress) {
    size_t received = 0;
    unsigned reported = 0;
    while (received < length) {
        struct pollfd fd = {source, POLLIN, 0};
        if (poll(&fd, 1, 15000) <= 0 || !(fd.revents & POLLIN))
            return 0;
        ssize_t n = read(fd.fd, wire + received, length - received);
        if (n < 0 && (errno == EINTR || errno == EAGAIN))
            continue;
        if (n <= 0)
            return 0;
        received += n;
        unsigned blocks = received >> 22;
        if (progress && blocks > reported) {
            reported = blocks;
            dprintf(1, "PACK received_mib=%u\n", blocks * 4);
        }
    }
    return 1;
}

static int receive(int source, unsigned char *wire, unsigned length) {
    return receive_data(source, wire, length, 1);
}

#include "ram_digest.h"
#ifdef PR13_LAYER_SECONDS
#include "retail_layer.h"
#endif

#ifdef WITH_RETAIL_UI
static int retail_file(const char *path) {
    static const char *const paths[] = {RETAIL_FILES};
    for (unsigned i = 0; i < sizeof paths / sizeof paths[0]; i++)
        if (!strcmp(path, paths[i]))
            return 1;
    return 0;
}

static int resource_file(const char *path) {
#ifdef PR13_OVERLAY
    (void)path;
    return 0;
#else
    static const char *const dirs[] = {"/usr/share/fonts/", "/usr/share/l10n/", "/usr/share/mlocale/",
                                       "/usr/share/themes/", "/usr/share/userguide/",
#ifdef PR13_UPSTART
                                       "/usr/share/sounds/ui-tones/", "/usr/share/sounds/ring-tones/",
#endif
#ifdef PR13_SETUP
                                       "/usr/share/swipe-tutorial/images/",
#endif
                                       "/opt/rovio/angrybirdsfreemagic/data/"};
    for (unsigned i = 0; i < sizeof dirs / sizeof dirs[0]; ++i)
        if (!strncmp(path, dirs[i], strlen(dirs[i])))
            return 1;
    return 0;
#endif
}
#endif

int main(void) {
    if (getuid() != 0)
        return 1;
    FILE *plan = fopen("/etc/hardware.list", "re");
    char digest[65];
    unsigned compressed, total;
#ifdef WITH_RETAIL_UI
#ifdef WITH_ROM
    const unsigned max_wire = DESKTOP_WIRE;
#else
    const unsigned max_wire = RAM_DESKTOP_WIRE;
#endif
#ifdef PR13_OVERLAY
    const unsigned max_raw = DESKTOP_RAW;
#elif defined(WCN739_MOBILE)
    const unsigned max_raw = MOBILE_RAW;
#elif defined(IME_EXTRA)
    const unsigned max_raw = DESKTOP_RAW + IME_EXTRA;
#elif defined(PR13_SETUP)
    const unsigned max_raw = DESKTOP_RAW + SETUP_EXTRA;
#else
    const unsigned max_raw = DESKTOP_RAW;
#endif
#else
    const unsigned max_wire = 64u << 20, max_raw = 160u << 20;
#endif
    if (!plan || fscanf(plan, "%64[0-9a-f] %u %u\n", digest, &compressed, &total) != 3 ||
        strlen(digest) != 64 || !compressed || compressed > max_wire || !total || total > max_raw)
        return 2;
    unsigned char *wire = malloc(compressed), *raw = malloc(total);
    if (!wire || !raw)
        return 3;
#ifdef WITH_STANDALONE
    int source = open_system();
#else
    int source = STDIN_FILENO;
#endif
    if (source < 0)
        return 4;
#ifdef WITH_ROM
    unsigned char header[ROM_PAGE];
    if (!receive(source, header, sizeof header) || !rom_header(header, compressed, digest))
        return 10;
#endif
    if (!receive(source, wire, compressed))
        return 4;
#ifdef WITH_ROM
    unsigned pad = rom_padding(compressed);
    if (!receive(source, header, pad) || memcmp(header, (unsigned char[ROM_PAGE]){0}, pad))
        return 11;
#endif
#ifndef PR13_LAYER_SECONDS
    close(source);
#endif
    if (!authenticated(wire, compressed, digest))
        return 5;
#ifdef WCN739_DAILY
    if (ZSTD_findFrameCompressedSize(wire, compressed) != compressed ||
        ZSTD_getFrameContentSize(wire, compressed) != total ||
        ZSTD_decompress(raw, total, wire, compressed) != total)
        return 6;
#elif defined(WCN739_RESIDENT)
    uint64_t memlimit = (uint64_t)16 << 20;
    size_t in_pos = 0, out_pos = 0;
    if (lzma_stream_buffer_decode(&memlimit, 0, NULL, wire, &in_pos, compressed,
                                  raw, &out_pos, total) != LZMA_OK ||
        in_pos != compressed || out_pos != total)
        return 6;
#else
    z_stream s = {.next_in = wire, .avail_in = compressed, .next_out = raw, .avail_out = total};
    if (inflateInit2(&s, 31) != Z_OK || inflate(&s, Z_FINISH) != Z_STREAM_END ||
        s.avail_in || s.avail_out || inflateEnd(&s) != Z_OK)
        return 6;
#endif
    free(wire);
    umask(0);
    char path[256];
    unsigned mode, length, offset = 0;
    /* Nokia Pure uses spaces. The boot-owned descriptor has one path per line. */
    while (fscanf(plan, "%o %u %255[^\n]\n", &mode, &length, path) == 3) {
        if (!length || length > total - offset || strstr(path, "..") ||
            (mode != 0600 && mode != 0644 && mode != 0755) ||
            (strncmp(path, "/lib/firmware/", 14) && strncmp(path, "/xl/lib/", 8) &&
             strncmp(path, "/bin/", 5) && strncmp(path, "/modules/", 9)
#ifdef WITH_RETAIL_UI
             && !(mode == 0644 && resource_file(path)) && !retail_file(path)
#endif
             ))
            return 7;
        int fd = open(path, O_WRONLY | O_CLOEXEC | O_CREAT | O_EXCL | O_NOFOLLOW, mode);
        if (fd < 0 || write(fd, raw + offset, length) != length || close(fd))
            return 8;
        offset += length;
    }
    if (offset != total || !feof(plan) || ferror(plan))
        return 9;
#ifdef PR13_LAYER_SECONDS
    free(raw);
    int layer = load_layer(source);
    close(source);
    if (layer)
        dprintf(1, "PR13 failure=%d errno=%d\n", layer, errno);
    return layer;
#else
    return 0;
#endif
}
