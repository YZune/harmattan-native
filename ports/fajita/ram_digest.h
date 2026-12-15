/* Shared by the one-shot extension loader and the isolated time trials.
 * The caller terminates its session immediately on authentication failure. */
#include <linux/if_alg.h>
#include <sys/socket.h>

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
