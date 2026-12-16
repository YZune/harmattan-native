/* Shared transport for separate, single-purpose RAM images. No partition
 * name, offset, length or operation is selected by a USB message. */
#if (!defined(INSTALL_STAGE) && (!defined(WITH_BOOT_AUDIT) || !defined(WITH_STORAGE_SURVEY))) || \
    (defined(INSTALL_STAGE) && (defined(WITH_RESCUE_COPY) || defined(WITH_STORAGE_SURVEY))) || !defined(WITH_USB) || \
    !defined(SYSTEM_UI) || defined(WITH_STANDALONE) || defined(WITH_WIFI)
#error Rescue copies require their own offline paired survey build
#endif
#include <linux/if_alg.h>
#include <poll.h>
#include "boot_gpt.h"

enum { COPY_BLOCK = 32768 };
static int digest_open(void) {
    struct sockaddr_alg sa = {.salg_family = AF_ALG, .salg_type = "hash", .salg_name = "sha256"};
    int fd = socket(AF_ALG, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return -1;
    int op = bind(fd, (struct sockaddr *)&sa, sizeof sa) ? -1 : accept(fd, NULL, NULL);
    close(fd);
    return op;
}
static int digest_more(int op, const unsigned char *p, size_t n) {
    while (n) {
        size_t part = n > 32768 ? 32768 : n;
        if (send(op, p, part, MSG_MORE) != (ssize_t)part)
            return 0;
        n -= part;
        p += part;
    }
    return 1;
}
static int digest_end(int op, char *value) {
    unsigned char binary[32];
    int ok = read(op, binary, sizeof binary) == sizeof binary;
    close(op);
    if (!ok)
        return 0;
    for (unsigned i = 0; i < sizeof binary; ++i)
        snprintf(value + 2*i, 3, "%02x", binary[i]);
    return 1;
}

/* The experiment must still have comfortable reserve and a working
 * gauge. Consult it during long transfers too. No charger writes. */
static int rescue_power(int force) {
    static long due;
    if (!force && ms() < due)
        return 1;
    struct reading r;
    due = ms() + 2000;
    return gauge(&r, 0) && decide(&r, 0) == ALLOW_SESSION && r.capacity >= 30 &&
           r.voltage_uv >= 3700000 && r.voltage_uv <= 4400000 && r.decicelsius < 380;
}

static int rescue_io(int sending, void *data, size_t n) {
    struct pollfd p = {port, sending ? POLLOUT : POLLIN, 0};
    unsigned char *b = data;
    long end = ms() + 15000;
    while (n && ms() < end && rescue_power(0)) {
        ssize_t done = sending ? write(port, b, n) : read(port, b, n);
        if (done < 0 && (errno == EINTR || errno == EAGAIN)) {
            int rc = poll(&p, 1, 500);
            if (rc < 0 || (p.revents & (POLLHUP | POLLERR | POLLNVAL)))
                break;
            continue;
        }
        if (done <= 0)
            break;
        b += done;
        n -= done;
    }
    return n == 0;
}

static int authorize_rescue(void) {
    char expected[70], value[65], cmdline[4096];
    if (get("/etc/rescue", expected, sizeof expected) || strlen(expected) != 64 ||
        get("/proc/cmdline", cmdline, sizeof cmdline) || strlen(cmdline) >= sizeof cmdline-1 ||
        !strstr(cmdline, " HARMATTAN_UTC=") || module("/algif_hash.ko"))
        return 0;
    int slot = 0;
    char *save = NULL;
    for (char *t = strtok_r(cmdline, " \t", &save); t; t = strtok_r(NULL, " \t", &save)) {
        if (!strncmp(t, "androidboot.slot_suffix=", 24)) {
            if (slot || strcmp(t+24, "_a"))
                return 0;
            slot = 1;
        } else if (!strncmp(t, "androidboot.slot=", 17)) {
            return 0;
        }
    }
    if (!slot)
        return 0;
    long end = ms() + 50000;
    while (ms() < end) {
        bind_usb();
        char path[360], state[40];
        snprintf(path, sizeof path, "/sys/class/udc/%s/state", controller);
        if (port >= 0 && *controller && !get(path, state, sizeof state) &&
            !strcmp(state, "configured")) {
            struct pollfd p = {port, POLLIN, 0};
            if (poll(&p, 1, 300) > 0 && (p.revents & POLLIN)) {
                unsigned char secret[32];
                int op = digest_open();
                return op >= 0 && rescue_io(0, secret, sizeof secret) &&
                       digest_more(op, secret, sizeof secret) && digest_end(op, value) && !strcmp(value, expected);
            }
        }
        usleep(150000);
    }
    return 0;
}

#ifdef WITH_RESCUE_COPY
static int rescue_partitions(char devices[][8], struct boot_gpt *g) {
    const char *const names[] = {"boot_a", "boot_b", "system_b"};
    if (!find_partitions(names, 3, devices) || boot_parent(devices, g) ||
        g->page != GPT_PAGE || g->count != 96 || !partition_name(devices[2]))
        return 0;
    /* The host checks the exact paired state before acknowledging the
     * table. Only a first installation or an accepted A can be backed up. */
    unsigned a = gpt_entry(g, g->boot[0])[GPT_ATTR];
    return (a == 63 || a == 127) && gpt_entry(g, g->boot[1])[GPT_ATTR] == 58;
}

/* A whole 32 KiB write can overflow an ACM receiver before it is
 * scheduled. Keep each emission below one 512-byte HS packet, even
 * when the 12-byte frame header coalesces with the first payload. */
static int copy_block(unsigned char *data, unsigned length) {
    for (unsigned i = 0; i < length; i += 480) {
        unsigned n = length-i < 480 ? length-i : 480;
        unsigned char ack;
        if (!rescue_io(1, data+i, n) || !rescue_io(0, &ack, 1) || ack != 3)
            return 0;
    }
    return 1;
}

static int copy_image(const char *device, uint64_t size) {
    uint64_t bytes;
    int fd = open_partition(device, &bytes), op = digest_open();
    if (fd < 0 || op < 0 || size != bytes)
        return 0;
    static unsigned char data[COPY_BLOCK], zero[COPY_BLOCK], ff[COPY_BLOCK];
    memset(ff, 0xff, sizeof ff);
    for (uint64_t off = 0; off < size; off += COPY_BLOCK) {
        if (pread(fd, data, COPY_BLOCK, off) != COPY_BLOCK || !digest_more(op, data, COPY_BLOCK))
            return 0;
        /* One numbered frame in flight. Never resend, skip or repair a
         * mismatching frame. Whole-device digests are checked separately. */
        uint32_t kind = !memcmp(data, zero, COPY_BLOCK) ? 0 : !memcmp(data, ff, COPY_BLOCK) ? 2 : 1;
        uint32_t header[3] = {off / COPY_BLOCK, kind, kind == 1 ? gpt_crc(data, COPY_BLOCK) : 0};
        uint32_t ack = 0;
        if (!rescue_io(1, header, sizeof header) || (kind == 1 && !copy_block(data, COPY_BLOCK)) ||
            !rescue_io(0, &ack, sizeof ack) || ack != header[0]+1)
            return 0;
    }
    close(fd);
    char value[65];
    return digest_end(op, value) && rescue_io(1, value, 64);
}

static int rescue_copy(void) {
    if (!authorize_rescue() || !rescue_power(1))
        return 0;
    char devices[3][8] = {{0}};
    struct boot_gpt g;
    if (!rescue_partitions(devices, &g))
        return 0;
    char hello[160], digest[65];
    /* Only the two validated GPT headers and the identical entries,
     * not neighbouring sectors or any other LUN. */
    int op = digest_open();
    if (op < 0 || !digest_more(op, g.head[0], sizeof g.head) ||
        !digest_more(op, g.entries, g.count*GPT_ENTRY) || !digest_end(op, digest))
        return 0;
    int n = snprintf(hello, sizeof hello, "RESCUE/4 " RUN_ID " %ld %s\n", (long)time(NULL), digest);
    unsigned char ready;
    if (!rescue_io(1, hello, n) || !copy_block(g.head[0], sizeof g.head) ||
        !copy_block(g.entries, g.count*GPT_ENTRY) || !rescue_io(0, &ready, 1) || ready != 2 ||
        !copy_image(devices[0], 67108864ULL) || !copy_image(devices[2], 2998927360ULL) ||
        !rescue_power(1))
        return 0;
    char end[] = "COPY COMPLETE\n";
    unsigned char ack;
    return rescue_io(1, end, sizeof end-1) && rescue_io(0, &ack, 1) && ack == 1;
}
#endif
