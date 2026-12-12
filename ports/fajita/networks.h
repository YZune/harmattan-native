/* Parse only the station list, never pass text from a network to a shell or
 * a command interpreter. wpa_supplicant prints SSIDs using printf_encode. */
#ifndef FAJITA_NETWORKS_H
#define FAJITA_NETWORKS_H
#include "controls.h"
#include "battery.h"

static inline int nibble(uint8_t c) {
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return -1;
}

static inline void hex_bytes(char *out, const uint8_t *src, size_t size) {
    static const char hex[] = "0123456789abcdef";
    for (size_t i = 0; i < size; i++) {
        *out++ = hex[src[i] >> 4];
        *out++ = hex[src[i] & 15];
    }
    *out = 0;
}

static inline int decode_ssid(struct network *ap, const char *src) {
    ap->length = 0;
    while (*src) {
        if (ap->length >= sizeof ap->ssid)
            return 0;
        unsigned c = (unsigned char)*src++;
        if (c == '\\') {
            c = (unsigned char)*src++;
            if (c == 'x') {
                if (nibble(src[0]) < 0 || nibble(src[1]) < 0)
                    return 0;
                c = 16*nibble(src[0]) + nibble(src[1]);
                src += 2;
            } else if (c != '\\' && c != '"') {
                return 0;
            }
        }
        if (c < 32 || c == 127)
            return 0;
        ap->ssid[ap->length++] = c;
    }
    return ap->length > 0;
}

static inline int same_network(const struct network *a, const struct network *b) {
    return a->length && a->length <= sizeof a->ssid && a->length == b->length &&
           a->secure == b->secure && !memcmp(a->ssid, b->ssid, a->length);
}

static inline int add_network(struct controls *state, char *line) {
    char *field[5] = {line};
    for (int i = 1; i < 5; ++i) {
        char *tab = strchr(field[i-1], '\t');
        if (!tab)
            return 0;
        *tab = 0;
        field[i] = tab + 1;
    }
    int dbm;
    struct network ap;
    memset(&ap, 0, sizeof ap);
    if (strlen(field[0]) != 17 || !number(field[2], &dbm) || dbm < -127 || dbm > 0 ||
        !strstr(field[3], "[ESS]") || !decode_ssid(&ap, field[4]))
        return 0;
    ap.signal_dbm = dbm;
    /* WPA2-Personal CCMP only. Don't offer open or obsolete security. */
    ap.secure = strstr(field[3], "[WPA2-PSK-CCMP") || strstr(field[3], "[WPA2-PSK+SAE-CCMP") ||
                strstr(field[3], "[WPA2-PSK+PSK-SHA256-CCMP");
    int i;
    for (i = 0; i < state->count; i++)
        if (same_network(&ap, &state->networks[i]))
            break;
    if (i == NETWORK_LIMIT)
        return 1;
    if (i == state->count)
        ++state->count;
    else if (state->networks[i].signal_dbm >= dbm)
        return 1;
    state->networks[i] = ap;
    return 1;
}

static inline int valid_key(const struct request *req) {
    if (req->length < 8 || req->length > 64)
        return 0;
    for (int i = 0; i < req->length; ++i)
        if (req->length == 64 ? nibble(req->key[i]) < 0 : req->key[i] < 32 || req->key[i] > 126)
            return 0;
    return 1;
}

/* Match whole unambiguous STATUS lines. An SSID containing a state name
 * cannot establish association, nor can a reply for a different network. */
static inline int station_field(const char *text, const char *expected) {
    size_t length = strlen(expected);
    while (*text) {
        size_t n = strcspn(text, "\n");
        if (n == length && !memcmp(text, expected, length))
            return 1;
        text += n;
        if (*text)
            ++text;
    }
    return 0;
}
#endif
