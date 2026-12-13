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
#include <zlib.h>

#ifdef WITH_ROM
#include "rom.h"
#endif

static int receive(int source, unsigned char *wire, unsigned length) {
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
        if (blocks > reported) {
            reported = blocks;
            dprintf(1, "PACK received_mib=%u\n", blocks * 4);
        }
    }
    return 1;
}

static int authenticated(const unsigned char *wire, unsigned length, const char *digest) {
    struct sockaddr_alg sa = {.salg_family = AF_ALG, .salg_type = "hash", .salg_name = "sha256"};
    int hash = socket(AF_ALG, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
    if (hash < 0 || bind(hash, (struct sockaddr *)&sa, sizeof sa))
        return 0;
    int op = accept(hash, NULL, NULL);
    if (op < 0)
        return 0;
    for (unsigned i = 0; i < length;) {
        unsigned n = length - i > 32768 ? 32768 : length - i;
        if (send(op, wire + i, n, i + n < length ? MSG_MORE : 0) != n)
            return 0;
        i += n;
    }
    unsigned char bytes[32];
    if (read(op, bytes, sizeof bytes) != sizeof bytes)
        return 0;
    close(op);
    close(hash);
    char value[65];
    for (unsigned i = 0; i < sizeof bytes; i++)
        snprintf(value + 2*i, 3, "%02x", bytes[i]);
    return !strcmp(value, digest);
}

#ifdef WITH_RETAIL_UI
static int retail_file(const char *path) {
    static const char *const paths[] = {RETAIL_FILES};
    for (unsigned i = 0; i < sizeof paths / sizeof paths[0]; i++)
        if (!strcmp(path, paths[i]))
            return 1;
    return 0;
}
#endif

int main(void) {
    if (getuid() != 0)
        return 1;
    FILE *plan = fopen("/etc/hardware.list", "re");
    char digest[65];
    unsigned compressed, total;
    if (!plan || fscanf(plan, "%64[0-9a-f] %u %u\n", digest, &compressed, &total) != 3 ||
        strlen(digest) != 64 || !compressed || compressed > 64u<<20 || !total || total > 160u<<20)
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
    close(source);
    if (!authenticated(wire, compressed, digest))
        return 5;
    z_stream s = {.next_in = wire, .avail_in = compressed, .next_out = raw, .avail_out = total};
    if (inflateInit2(&s, 31) != Z_OK || inflate(&s, Z_FINISH) != Z_STREAM_END ||
        s.avail_in || s.avail_out || inflateEnd(&s) != Z_OK)
        return 6;
    free(wire);
    umask(0);
    char path[256];
    unsigned mode, length, offset = 0;
    while (fscanf(plan, "%o %u %255s\n", &mode, &length, path) == 3) {
        if (!length || length > total - offset || strstr(path, "..") ||
            (mode != 0600 && mode != 0644 && mode != 0755) ||
            (strncmp(path, "/lib/firmware/", 14) && strncmp(path, "/xl/lib/", 8) &&
             strncmp(path, "/bin/", 5) && strncmp(path, "/modules/", 9)
#ifdef WITH_RETAIL_UI
             && !retail_file(path)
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
    return 0;
}
