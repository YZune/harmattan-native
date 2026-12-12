/* Local packets shared by the PR1.3 ARM32 Qt client and the ARM64 service.
 * No pointers, machine words, path arguments, shell text or generic ioctls. */
#ifndef FAJITA_CONTROLS_H
#define FAJITA_CONTROLS_H
#include <stdint.h>

#define CONTROL_PATH "/run/fajita"
#define NETWORK_LIMIT 24
#define CONTROL_VERSION 3

enum command { QUERY, SCAN, JOIN, FORGET, SET_VOLUME, CHIME, SET_BRIGHTNESS, STOP_TONE, SET_CLOCK,
               ENABLE_WIFI, CONNECT_USB, DISCONNECT_USB };
enum session_clock { FROM_HOST, NEEDS_TIME, CONFIRMED };
enum wifi_state { UNAVAILABLE, SEARCHING, DISCONNECTED, ASSOCIATING, DHCP, CONNECTED,
                  AUTH_FAILED, DHCP_FAILED, RADIO_ERROR, RADIO_OFF, RADIO_STARTING };
struct network {
    uint8_t length;
    int8_t signal_dbm;
    uint8_t secure, reserved;
    uint8_t ssid[32];
};
struct request {
    uint8_t version, action, level, length;
    struct network ap;
    uint8_t key[64];
    uint32_t utc;
};
struct controls {
    uint8_t version, volume, brightness, audio;
    uint8_t link, count, gpu, scanning;
    struct network selected;
    struct network networks[NETWORK_LIMIT];
    uint8_t ipv4[4];
    uint32_t seconds_left;
    uint8_t pulse, track, direct, clock_mode;
};
typedef char check_request[sizeof(struct request) == 108 ? 1 : -1];
typedef char check_controls[sizeof(struct controls) == 920 ? 1 : -1];

static inline void erase_secret(void *p, unsigned length) {
    volatile uint8_t *v = (volatile uint8_t *)p;
    while (length--)
        *v++ = 0;
}
#endif
