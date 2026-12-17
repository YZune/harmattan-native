/* SHA-256 on the pinned kernel. No file or device access. */
#include <linux/if_alg.h>
#include <sys/socket.h>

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
