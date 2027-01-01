/* Preserve line boundaries across short reads. Never combine a partial
 * event with a status line from init. Child processes cannot supply file
 * contents, free-form console output or extra transport markers. */
#ifndef FAJITA_HARDWARE_EVENTS_H
#define FAJITA_HARDWARE_EVENTS_H
#include <stddef.h>
#include <string.h>

struct event_reader {
    char line[256];
    size_t position;
};

static inline const char *event_byte(struct event_reader *input, unsigned char c) {
    if (c != '\n') {
        if (c < ' ' || c > '~' || input->position >= sizeof input->line - 1)
            input->position = sizeof input->line;
        else
            input->line[input->position++] = c;
        return NULL;
    }
    size_t n = input->position;
    input->position = 0;
    if (!n || n >= sizeof input->line)
        return NULL;
    input->line[n] = 0;
#ifdef WITH_USB_NET
    /* Only fixed markers. Never forward interface, address or DHCP text. */
    static const char *const usb_events[] = {
        "USB_NET ready=1", "USB_NET ready=0", "USB_NET requested=manual",
        "USB_NET dhcp=started", "USB_NET lease=ipv4", "USB_NET stopped=manual",
        "USB_NET stopped=error", NULL
    };
    for (int i = 0; usb_events[i]; ++i)
        if (!strcmp(input->line, usb_events[i]))
            return input->line;
#endif
#ifdef WCN739_STATION
    static const char *const links[] = {"WCN_LINK state=lease ms=", "WCN_LINK state=carrier ms=",
                                         "WCN_LINK state=up ms=", "WCN_LINK state=idle ms=", NULL};
    for (int i = 0; links[i]; ++i) {
        size_t len = strlen(links[i]);
        #ifdef WCN739_RESIDENT
        const size_t digits = 12; /* milliseconds since startup, no RAM session deadline */
#else
        const size_t digits = 7;
#endif
        if (n > len && n <= len + digits && !strncmp(input->line, links[i], len) &&
            strspn(input->line + len, "0123456789") == n - len)
            return input->line;
    }
#endif
#ifdef WCN739_DRIVER
    if (!strcmp(input->line, "WCN_DAEMON eligible=1") || !strcmp(input->line, "WCN_DAEMON failed=1"))
        return input->line;
#endif
#if defined(WITH_WLAN_TRIAL) || defined(WCN739_MOBILE)
    if (!strcmp(input->line, "WLAN armed=button"))
        return input->line;
    static const char *const wlan_numeric[] = {
        "WLAN inserting=", "WLAN inserted=", "WLAN monitor down=1 ms=", NULL
    };
    for (int i = 0; wlan_numeric[i]; ++i) {
        size_t len = strlen(wlan_numeric[i]);
        if (n > len && n <= len + 6 && !strncmp(input->line, wlan_numeric[i], len) &&
            strspn(input->line + len, "0123456789") == n - len &&
            (i == 2 || (n == len + 1 && input->line[len] >= '1' && input->line[len] <= '7')))
            return input->line;
    }
#endif
#if defined(WITH_WIFI_JOIN) || defined(WITH_WIFI_SCAN)
    /* Fixed milestones and bounded counts only. */
#ifdef WITH_WIFI_JOIN
    static const char *const scan_events[] = {
        "WIFI station=starting", "WIFI supplicant=1 scan=started", "WIFI scan=no_profile",
        "WIFI association=requested",
        "WIFI association=completed", "WIFI lease=ipv4", "WIFI stopped=manual",
        "WIFI association=timeout", "WIFI lease=timeout", "WIFI lease=stopped",
        "WIFI supplicant=0", NULL
    };
    static const char *const numeric[] = {
        "WIFI scan=complete networks=", "WIFI listed=", "WIFI failed=",
        "WIFI monitor carrier=1 ipv4=1 ms=", NULL
    };
#else
    static const char *const scan_events[] = {
        "WIFI scan=opening", "WIFI scan=up carrier=0", "WIFI scan=passive api=nl80211",
        "WIFI scan=ack", "WIFI scan=results", NULL
    };
    static const char *const numeric[] = {
        "WIFI scan=complete bss=", "WIFI failed=", "WIFI monitor carrier=0 ms=", NULL
    };
#endif
    for (int i = 0; scan_events[i]; ++i)
        if (!strcmp(input->line, scan_events[i]))
            return input->line;
    for (int i = 0; numeric[i]; ++i) {
        size_t len = strlen(numeric[i]);
        if (n > len && n <= len + 6 && !strncmp(input->line, numeric[i], len) &&
            strspn(input->line + len, "0123456789") == n - len)
            return input->line;
    }
#endif
    static const char *const prefixes[] = {
#ifdef PR13_LAYER_SECONDS
        "PR13 request=", "PR13 ext4=", "PR13 failure=", "PR13 mounted=", "PR13 loader_kib=",
#ifdef PR13_OVERLAY
        "PR13 overlay=",
#endif
#endif
        "PACK received_mib=", "DRIVER ", "DSP ", "CONTROLS ready=", "AUDIO ",
        "CONTROLS volume_keys=", "CONTROLS volume_steps=",
#ifdef WITH_ROM
        "CONTROLS clock=confirmed",
#endif
#ifdef WITH_STORAGE_SURVEY
        "STORAGE ",
#endif
#ifdef WITH_BOOT_AUDIT
        "BOOT_AUDIT ",
#endif
#if defined(WITH_WIFI) || defined(WITH_RADIO_TEST)
        "RADIO_WINDOW ",
#endif
#ifdef WCN739_BASEBAND
        "BASEBAND ",
#if defined(PR13_MODEM_OBSERVER) || defined(WCN739_DAILY)
        "SERVING ",
#endif
#ifdef PR13_MODEM_OBSERVER
        "TRANSITION ",
#endif
#if defined(WCN739_IMS) || defined(WCN739_VOICE)
        "IMSD ",
#endif
#ifdef WCN739_VOICE
        "VOICE ",
#ifdef WCN739_PHONE
        "PHONE ",
#endif
#endif
#ifdef WCN739_MOBILE
        "MOBILE ",
#endif
#endif
#ifdef WITH_WIFI
        "MODEM ", "WIFI ",
#elif defined(WCN739_PREFLIGHT) || defined(WITH_MODEM_PREFLIGHT) || defined(WITH_RADIO_TEST)
        "MODEM ",
#endif
        NULL
    };
    for (int i = 0; prefixes[i]; ++i)
        if (!strncmp(input->line, prefixes[i], strlen(prefixes[i])))
            return input->line;
    return NULL;
}
#endif
