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
#ifdef PR13_LAYER_SECONDS
#define LAYER_WAIT PR13_LAYER_SECONDS
#else
#define LAYER_WAIT 0
#endif
#ifndef PR13_REPLAY_BOOT_SECONDS
#define PR13_REPLAY_BOOT_SECONDS 0
#endif
#define COMPOSITOR_LIFETIME (UI_SECONDS + 22 + SENSOR_START_SECONDS + LAYER_WAIT + PR13_REPLAY_BOOT_SECONDS)
#endif
#ifdef WITH_WIFI_JOIN
#define CONTROL_VERSION 5
#define JOIN_MIN_SECONDS 135
#elif defined(WITH_WIFI_SCAN)
#define CONTROL_VERSION 4
#else
#define CONTROL_VERSION 3
#endif

#if defined(WCN739_PREFLIGHT) && (!defined(FAJITA_LINUX_739) || !defined(WITH_RETAIL_UI) || \
    !defined(WITH_MCOMPOSITOR) || defined(UI_CHECK) || defined(WITH_RESIDENT) || defined(WITH_STORAGE_SURVEY) || \
    defined(WITH_RADIO_TEST) || defined(WITH_HOST_POWER) || UI_SECONDS != 120)
#error WCN739 preflight requires the dedicated 7.3.9 RAM panel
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
#if defined(WCN739_RESIDENT) && defined(WCN739_DAILY) && defined(POWER_CHECK) && \
    defined(PR13_OVERLAY) && defined(PANEL_REPORT) && !defined(WITH_STANDALONE)
#define RETAIL_POWER_PREVIEW 1
#endif
#if defined(WCN739_RESIDENT) && (!defined(WITH_RESIDENT) || !defined(WITH_ROM) || \
    (!defined(WCN739_DAILY) && (!defined(WCN739_STATION) || !defined(WCN739_DRIVER) || !defined(WCN739_SETTINGS))) || \
    (defined(WCN739_DAILY) && (!defined(PR13_UPSTART) || !defined(PR13_LIVE_ICD) || \
     (defined(UI_CHECK) && !defined(RETAIL_POWER_PREVIEW)))) || \
    defined(WCN739_DIRECT) || defined(WCN739_INTERACTIVE) || defined(WCN739_SETTINGS_CHECK) || \
    defined(WCN739_WEB) || defined(WITH_PERFORMANCE))
#error The resident station uses only the on-device PR1.3 Internet settings
#endif
#if defined(WCN739_WEB) && (!defined(WCN739_STATION) || (UI_SECONDS != 600 && UI_SECONDS != 1800))
#error Public web probes require a dedicated PR1.3 station
#endif
#if defined(WCN739_INTERACTIVE) && (!defined(WCN739_STATION) || defined(WCN739_WEB) || \
    defined(WITH_COMPANION) || defined(WITH_PERFORMANCE) || UI_SECONDS < 300 || UI_SECONDS > 1800)
#error Interactive WLAN requires a plain timed PR1.3 RAM station
#endif
#if (defined(WCN739_SETTINGS) && !defined(WCN739_INTERACTIVE) && !defined(WCN739_RESIDENT)) || \
    (defined(WCN739_SETTINGS_CHECK) && (!defined(WCN739_SETTINGS) || defined(UI_CHECK)))
#error WLAN settings require a dedicated interactive station
#endif
#if defined(WCN739_STATION) && !defined(WCN739_RESIDENT) && (!defined(WCN739_DIRECT) || \
    (!defined(WCN739_WEB) && !defined(WCN739_INTERACTIVE) && UI_SECONDS != 600))
#error A PR1.3 RAM station requires its own paired direct image
#endif
#if defined(WCN739_DIRECT) && !defined(WCN739_DRIVER)
#error Direct authorization requires the separate WCN driver
#endif
/* The dedicated online observer publishes CSD samples. Capture its
 * selection before the data and voice profiles imply WCN739_ONLINE. */
#if defined(PR13_UPSTART) && defined(WCN739_ONLINE)
#define PR13_MODEM_OBSERVER 1
#endif
#if defined(PR13_MODEM_OBSERVER) || (defined(WCN739_DAILY) && !defined(WCN739_RESIDENT))
#define PR13_EARLY_RADIO 1
#endif
#ifdef WCN739_DAILY
#if !defined(WCN739_MOBILE_LIVE) || defined(WCN739_INCOMING) || defined(WCN739_PHONE) || \
    (defined(WITH_RESIDENT) != defined(WCN739_RESIDENT)) || (!defined(WCN739_RESIDENT) && UI_SECONDS < 300)
#error Daily radio requires paired RAM or the local resident desktop
#endif
#endif
#if defined(WCN739_MOBILE_LIVE) && (!defined(WCN739_MOBILE) || (!defined(WCN739_DAILY) && UI_SECONDS < 420) || UI_SECONDS > 1800)
#error Interactive cellular data needs its own bounded mobile image
#endif
#ifdef WCN739_INCOMING
#if UI_SECONDS != 480 || defined(WCN739_PHONE)
#error Incoming calls use the dedicated receive-only image
#endif
#define WCN739_PHONE 1
#endif
#ifdef WCN739_PHONE
#define WCN739_VOICE 1
#endif
#if defined(WCN739_VOICE) && defined(WCN739_IMS)
#error IMS observation cannot dial
#endif
#if defined(WCN739_VOICE) || defined(WCN739_IMS)
#define WCN739_ONLINE 1
#endif
#ifdef WCN739_MOBILE
#define WCN739_DATA 1
#endif
#if defined(WCN739_DATA) || defined(WCN739_VOICE) || defined(WCN739_IMS)
#define WCN739_RMNET 1
#endif
#ifdef WCN739_DATA
#ifdef WCN739_ONLINE
#error Select one cellular diagnostic image
#endif
#define WCN739_ONLINE 1
#endif
#ifdef WCN739_ONLINE
#ifdef WCN739_ACTIVATION
#error Select one cellular diagnostic image
#endif
#define WCN739_ACTIVATION 1
#endif
#ifdef WCN739_ACTIVATION
#ifdef WCN739_BASEBAND
#error Select either the read-only observer or the primary GW activation image
#endif
#define WCN739_BASEBAND 1
#endif
#ifdef WCN739_BASEBAND
#if defined(WCN739_MODEM) || defined(WCN739_DIRECT) || defined(WITH_MODEM_PREFLIGHT) || \
    defined(WITH_WIFI) || defined(WITH_USB_NET) || (defined(WITH_ROM) && !(defined(WCN739_DAILY) && defined(WCN739_RESIDENT))) || defined(WITH_WLFW_CHECK)
#error The baseband observer needs its own modem-only RAM image
#endif
#define WCN739_MODEM 1
#endif
#ifdef WCN739_DAILY
#define WCN739_PHONE 1
#define WCN739_VOICE 1
#endif
#if defined(WCN739_SERVICES) || defined(WCN739_DRIVER)
#define WCN739_WLAN 1
#if !defined(WCN739_DIRECT) && !defined(WCN739_RESIDENT)
#define WCN739_LOCAL 1
#endif
#endif
#if defined(WCN739_WLAN) || defined(WCN739_MODEM)
#if defined(WCN739_SERVICES) + defined(WCN739_MODEM) + defined(WCN739_DRIVER) != 1
#error Each RAM radio stage needs its own image
#endif
#if !defined(FAJITA_LINUX_739) || !defined(WITH_RETAIL_UI) || !defined(WITH_MCOMPOSITOR) || \
    defined(WCN739_PREFLIGHT) || defined(WITH_STORAGE_SURVEY) || \
    (!defined(WCN739_RESIDENT) && (defined(UI_CHECK) || defined(WITH_RESIDENT))) || \
    defined(WITH_HOST_POWER) || defined(WITH_WLAN_TRIAL) || \
    (!defined(WCN739_STATION) && !defined(WCN739_MOBILE_LIVE) && !defined(WCN739_INCOMING) && UI_SECONDS != 300)
#error Only dedicated paired WCN739 panels can use the radio
#endif
#ifdef WCN739_DRIVER
#define WITH_WLAN_TRIAL 1
#else
#define WITH_MODEM_POWER 1
#ifdef WCN739_SERVICES
#define WITH_WLFW_CHECK 1
#else
#define WITH_HOST_POWER 1
#endif
#endif
#endif
#if defined(WITH_HOST_POWER) || defined(WITH_WLAN_TRIAL) || defined(WCN739_SERVICES)
#define WITH_RADIO_GUARD 1
#endif
#if defined(WITH_MODEM_POWER) || defined(WITH_WLAN_TRIAL)
#define WITH_RADIO_TEST 1
#endif
#if defined(WITH_WLAN_DRIVER) || defined(WCN739_DRIVER)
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
