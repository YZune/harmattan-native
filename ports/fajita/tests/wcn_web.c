/* Exercise the real curl callbacks and Rust validators without opening a socket. */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <assert.h>
#include <curl/curl.h>
#include <net/if.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

/* Mock Linux creation flags on hosts that supply neither. */
#ifndef SOCK_CLOEXEC
#define SOCK_CLOEXEC 0x80000
#endif
#ifndef SOCK_NONBLOCK
#define SOCK_NONBLOCK 0x800
#endif

static int expected_type, created, closed, failure;

static int create_socket(int domain, int type, int protocol) {
    assert(domain == AF_INET && type == (expected_type | SOCK_CLOEXEC) && protocol == IPPROTO_TCP);
    created++;
    return failure == 20 ? -1 : 73;
}

static int get_address(int fd, unsigned long operation, struct ifreq *req) {
    assert(fd == 73 && operation == SIOCGIFADDR && !strcmp(req->ifr_name, "wlan0"));
    if (failure == 21)
        return -1;
    struct sockaddr_in source = {.sin_family = AF_INET, .sin_port = htons(88),
                                 .sin_addr.s_addr = htonl(0xc000020a)};
    memcpy(&req->ifr_addr, &source, sizeof source);
    return 0;
}

static int bind_source(int fd, const struct sockaddr *addr, socklen_t size) {
    struct sockaddr_in source;
    assert(fd == 73 && size == sizeof source);
    memcpy(&source, addr, size);
    assert(source.sin_family == AF_INET && source.sin_port == 0 && ntohl(source.sin_addr.s_addr) == 0xc000020a);
    return failure == 22 ? -1 : 0;
}

static int close_socket(int fd) {
    assert(fd == 73);
    closed++;
    return 0;
}

#define socket create_socket
#define ioctl get_address
#define bind bind_source
#define close close_socket
#define main phone_main
#include "../wcn-web.c"
#undef main

int main(void) {
    struct curl_sockaddr peer = {.family = AF_INET, .protocol = IPPROTO_TCP, .addrlen = sizeof(struct sockaddr_in)};
    struct sockaddr_in remote = {.sin_family = AF_INET, .sin_port = htons(443), .sin_addr.s_addr = htonl(0x5db8d822)};
    memcpy(&peer.addr, &remote, sizeof remote);
    int stage = -1;
    const int flags[] = {0, SOCK_CLOEXEC, SOCK_NONBLOCK, SOCK_CLOEXEC | SOCK_NONBLOCK};
    for (size_t i = 0; i < sizeof flags / sizeof flags[0]; i++) {
        expected_type = peer.socktype = SOCK_STREAM | flags[i];
        assert(wlan_socket(&stage, CURLSOCKTYPE_IPCXN, &peer) == 73 && !stage);
    }
    assert(created == 4 && !closed);
    peer.socktype = SOCK_DGRAM;
    assert(wlan_socket(&stage, CURLSOCKTYPE_IPCXN, &peer) == CURL_SOCKET_BAD && stage == 16);
    peer.socktype = expected_type;
    remote.sin_port = htons(80);
    memcpy(&peer.addr, &remote, sizeof remote);
    assert(wlan_socket(&stage, CURLSOCKTYPE_IPCXN, &peer) == CURL_SOCKET_BAD && stage == 17);
    remote.sin_port = htons(443);
    remote.sin_addr.s_addr = htonl(0x0a020304);
    memcpy(&peer.addr, &remote, sizeof remote);
    assert(wlan_socket(&stage, CURLSOCKTYPE_IPCXN, &peer) == CURL_SOCKET_BAD && stage == 18);
    assert(created == 4);
    remote.sin_addr.s_addr = htonl(0x5db8d822);
    memcpy(&peer.addr, &remote, sizeof remote);
    for (failure = 20; failure <= 22; failure++)
        assert(wlan_socket(&stage, CURLSOCKTYPE_IPCXN, &peer) == CURL_SOCKET_BAD && stage == failure);
    assert(created == 7 && closed == 2);

    struct reply body = {0};
    char page[] = "<title>Success</title><body>Success</body>";
    const size_t prefix = 12, rest = sizeof page - 1 - prefix;
    assert(!receive_body(page, 2, SIZE_MAX, &body) && !body.used);
    assert(receive_body(page, 1, prefix, &body) == prefix && !wcn_expected(1, &body));
    assert(receive_body(page+prefix, 1, rest, &body) == rest);
    assert(wcn_expected(1, &body) && !wcn_expected(2, &body));
    body.used = sizeof body.body - 1;
    assert(receive_body(page, 1, 1, &body) == 1);
    assert(!receive_body(page, 1, 1, &body) && body.used == sizeof body.body);
    return 0;
}
