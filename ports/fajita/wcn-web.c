/* One unprivileged GET to a fixed host. Bind the TCP socket to the
 * selected interface address. Only the exit code is reported to the host. */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <curl/curl.h>
#include <errno.h>
#include <net/if.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

struct reply {
    size_t used;
    unsigned char body[16384];
};
extern bool wcn_expected(int, const struct reply *);
extern bool wcn_public(uint32_t);

static size_t receive_body(char *data, size_t size, size_t count, void *user) {
    struct reply *body = user;
    if (!size || count > (sizeof body->body - body->used) / size)
        return 0;
    size_t length = size * count;
    memcpy(body->body + body->used, data, length);
    body->used += length;
    return length;
}

static curl_socket_t wlan_socket(void *ctx, curlsocktype type, struct curl_sockaddr *peer) {
    /* Keep errors categorical. A URL, DNS answer or OS error string
     * must never be copied to the report. */
    int *stage = ctx;
    *stage = 16;
    /* libcurl can request creation flags in addition to SOCK_STREAM. */
    int kind = peer->socktype & ~(SOCK_NONBLOCK | SOCK_CLOEXEC);
    if (type != CURLSOCKTYPE_IPCXN || peer->family != AF_INET || kind != SOCK_STREAM ||
        peer->addrlen != sizeof(struct sockaddr_in))
        return CURL_SOCKET_BAD;
    struct sockaddr_in remote;
    memcpy(&remote, &peer->addr, sizeof remote);
    *stage = 17;
    if (remote.sin_family != AF_INET || ntohs(remote.sin_port) != 443)
        return CURL_SOCKET_BAD;
    uint32_t peer_ip = ntohl(remote.sin_addr.s_addr);
    *stage = 18;
    if (!wcn_public(peer_ip))
        return CURL_SOCKET_BAD;
    *stage = 20;
    int fd = socket(AF_INET, peer->socktype | SOCK_CLOEXEC, peer->protocol);
    if (fd < 0)
        return CURL_SOCKET_BAD;
    *stage = 21;
#ifdef WCN739_DATA
    if (!if_nametoindex("rmnet0")) {
        close(fd);
        return CURL_SOCKET_BAD;
    }
    struct ifreq req = {.ifr_name = "rmnet0"};
#else
    struct ifreq req = {.ifr_name = "wlan0"};
#endif
    if (!ioctl(fd, SIOCGIFADDR, &req) && req.ifr_addr.sa_family == AF_INET) {
        struct sockaddr_in addr;
        memcpy(&addr, &req.ifr_addr, sizeof addr);
        addr.sin_port = 0;
        *stage = 22;
        if (addr.sin_addr.s_addr && !bind(fd, (struct sockaddr *)&addr, sizeof addr)) {
            *stage = 0;
            return fd;
        }
    }
    close(fd);
    return CURL_SOCKET_BAD;
}

int main(int argc, char **argv) {
    alarm(19);
    if (getuid() != 1000 || argc != 2 || (strcmp(argv[1], "1") && strcmp(argv[1], "2")))
        return 10;
    int site = argv[1][0] - '0';
    const char *url = site == 1 ? "https://www.apple.com/library/test/success.html" : "https://example.com/";
    if (curl_global_init(CURL_GLOBAL_DEFAULT))
        return 11;
    CURL *c = curl_easy_init();
    struct reply body = {0};
    int stage = 23;
    if (!c || curl_easy_setopt(c, CURLOPT_URL, url) ||
        curl_easy_setopt(c, CURLOPT_PROTOCOLS_STR, "https") ||
        curl_easy_setopt(c, CURLOPT_PROXY, "") ||
        curl_easy_setopt(c, CURLOPT_IPRESOLVE, CURL_IPRESOLVE_V4) ||
        curl_easy_setopt(c, CURLOPT_OPENSOCKETFUNCTION, wlan_socket) ||
        curl_easy_setopt(c, CURLOPT_OPENSOCKETDATA, &stage) ||
        curl_easy_setopt(c, CURLOPT_FOLLOWLOCATION, 0L) ||
        curl_easy_setopt(c, CURLOPT_CONNECTTIMEOUT, 8L) ||
        curl_easy_setopt(c, CURLOPT_TIMEOUT, 15L) ||
        curl_easy_setopt(c, CURLOPT_SSL_VERIFYPEER, 1L) ||
        curl_easy_setopt(c, CURLOPT_SSL_VERIFYHOST, 2L) ||
        curl_easy_setopt(c, CURLOPT_CAINFO, "/xl/lib/ca-certificates.crt") ||
        curl_easy_setopt(c, CURLOPT_MAXFILESIZE, (long)sizeof body.body) ||
        curl_easy_setopt(c, CURLOPT_WRITEDATA, &body) ||
        curl_easy_setopt(c, CURLOPT_WRITEFUNCTION, receive_body))
        return 12;
    CURLcode rc = curl_easy_perform(c);
    long status = 0, certificate = -1;
    if (rc == CURLE_COULDNT_CONNECT) {
        long err = 0;
        if (stage)
            return stage;
        if (!curl_easy_getinfo(c, CURLINFO_OS_ERRNO, &err)) {
            if (err == ENETUNREACH || err == EHOSTUNREACH)
                return 24;
            if (err == ECONNREFUSED)
                return 25;
            if (err == EPERM || err == EACCES)
                return 26;
            if (err == EADDRNOTAVAIL || err == EADDRINUSE)
                return 27;
        }
    }
    if (rc != CURLE_OK)
        return 32 + (int)rc;
    if (stage)
        return stage;
    if (curl_easy_getinfo(c, CURLINFO_RESPONSE_CODE, &status) || status != 200)
        return 13;
    if (curl_easy_getinfo(c, CURLINFO_SSL_VERIFYRESULT, &certificate) || certificate)
        return 14;
    curl_easy_cleanup(c);
    curl_global_cleanup();
    return wcn_expected(site, &body) ? 0 : 15;
}
