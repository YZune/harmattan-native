/* Local packets shared by the PR1.3 ARM32 Qt client and the ARM64 service.
 * No pointers, machine words, path arguments, shell text or generic ioctls. */
#ifndef FAJITA_CONTROLS_H
#define FAJITA_CONTROLS_H
#include <stdint.h>

#define CONTROL_PATH "/run/fajita"
#define NETWORK_LIMIT 24
#ifdef WITH_MCOMPOSITOR
/* The driver pack, initial sensor reads, display and WM precede the UI
 * timer. Keep the sound children alive for that same bounded session. */
#define COMPOSITOR_LIFETIME (UI_SECONDS + 22 + SENSOR_START_SECONDS)
#endif
#ifdef WITH_WIFI_JOIN
#define CONTROL_VERSION 5
#define JOIN_MIN_SECONDS 135
#elif defined(WITH_WIFI_SCAN)
#define CONTROL_VERSION 4
#else
#define CONTROL_VERSION 3
#endif

#if defined(WITH_RETAIL_UI) && (defined(WITH_MODEM_POWER) || defined(WITH_MODEM_PREFLIGHT) || \
    defined(WITH_WIFI) || defined(WITH_WIFI_SCAN) || defined(WITH_WIFI_JOIN) || defined(WITH_WLAN_DRIVER) || \
    defined(WITH_WEB) || defined(WITH_USB_NET) || \
    (!defined(WITH_RESIDENT) && (defined(WITH_ROM) || defined(WITH_STANDALONE))) || \
    (defined(WITH_STORAGE_SURVEY) && (!defined(WITH_BOOT_AUDIT) || defined(WITH_RESCUE_COPY) || \
    defined(WITH_RESIDENT) || defined(WITH_PERFORMANCE) || defined(UI_CHECK) || UI_SECONDS != 120)) || \
    defined(WITH_ACOUSTIC) || defined(DIAGNOSTIC))
#error The PR1.3 UI requires a dedicated offline panel build
#endif
#if defined(WITH_RESIDENT) && (!defined(WITH_RETAIL_UI) || !defined(WITH_ROM) || defined(WITH_EMBEDDED) || \
    defined(WITH_PERFORMANCE) || (defined(UI_CHECK) && !defined(POWER_CHECK)))
#error The installed desktop and its paired rehearsal require the dedicated ROM build
#endif
#if defined(POWER_CHECK) && (!defined(WITH_RESIDENT) || !defined(UI_CHECK) || defined(WITH_STANDALONE))
#error Only a paired desktop rehearsal may run the power replay
#endif
#if defined(UI_CHECK) && !defined(WITH_RETAIL_UI)
#error The fixed UI replay requires the PR1.3 panel and screen service
#endif

#if defined(WITH_HOST_POWER) && (!defined(WITH_MODEM_POWER) || defined(WITH_MODEM_PREFLIGHT) || \
    defined(WITH_WIFI) || defined(WITH_WIFI_SCAN) || defined(WITH_WEB) || defined(WITH_USB_NET) || \
    defined(WITH_ROM) || defined(WITH_STORAGE_SURVEY) || defined(WITH_ACOUSTIC))
#error Host authorization is only for a dedicated modem-only RAM test
#endif
#if defined(WITH_WLFW_CHECK) && !defined(WITH_HOST_POWER)
#error The isolated WLFW check needs its own host authorization
#endif

#if defined(WITH_WIFI_SCAN) || defined(WITH_WLAN_DRIVER) || defined(WITH_WIFI_JOIN)
#if defined(WITH_WIFI_SCAN) + defined(WITH_WLAN_DRIVER) + defined(WITH_WIFI_JOIN) != 1 || \
    defined(WITH_WIFI) || defined(WITH_WEB) || \
    defined(WITH_MODEM_POWER) || defined(WITH_MODEM_PREFLIGHT) || defined(WITH_ROM) || defined(WITH_USB_NET) || \
    defined(WITH_STORAGE_SURVEY) || defined(WITH_ACOUSTIC) || defined(WITH_STANDALONE)
#error Use a single dedicated manual WLAN test without web tools
#endif
#define WITH_WLAN_TRIAL 1
#endif
#if defined(WITH_HOST_POWER) || defined(WITH_WLAN_TRIAL)
#define WITH_RADIO_GUARD 1
#endif
#if defined(WITH_MODEM_POWER) || defined(WITH_WLAN_TRIAL)
#define WITH_RADIO_TEST 1
#endif
#ifdef WITH_WLAN_DRIVER
#define TEST_MIN_SECONDS 120
#elif defined(WITH_WIFI_SCAN)
#define TEST_MIN_SECONDS 150
#elif defined(WITH_WIFI_JOIN)
#define TEST_MIN_SECONDS 240
#else
#define TEST_MIN_SECONDS 60
#endif

enum command { QUERY, SCAN, JOIN, FORGET, SET_VOLUME, CHIME, SET_BRIGHTNESS, STOP_TONE, SET_CLOCK,
               ENABLE_WIFI, CONNECT_USB, DISCONNECT_USB, TEST_MODEM, TEST_WIFI_SCAN, TEST_WLAN_DRIVER,
               TEST_WIFI_JOIN, READ_SETTINGS };
enum session_clock { FROM_HOST, NEEDS_TIME, CONFIRMED };
enum wifi_state { UNAVAILABLE, SEARCHING, DISCONNECTED, ASSOCIATING, DHCP, CONNECTED,
                  AUTH_FAILED, DHCP_FAILED, RADIO_ERROR, RADIO_OFF, RADIO_STARTING, MODEM_READY, SCAN_COMPLETE,
                  DRIVER_READY };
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
#ifdef WITH_WIFI_SCAN
    uint32_t scan_bss;
#endif
};
typedef char check_request[sizeof(struct request) == 108 ? 1 : -1];
#ifdef WITH_WIFI_SCAN
typedef char check_controls[sizeof(struct controls) == 924 ? 1 : -1];
#else
typedef char check_controls[sizeof(struct controls) == 920 ? 1 : -1];
#endif

static inline void erase_secret(void *p, unsigned length) {
    volatile uint8_t *v = (volatile uint8_t *)p;
    while (length--)
        *v++ = 0;
}
#endif
