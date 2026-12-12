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
    static const char *const prefixes[] = {
        "PACK received_mib=", "DRIVER ", "DSP ", "CONTROLS ready=", "AUDIO ",
        "CONTROLS volume_keys=", "CONTROLS volume_steps=",
#ifdef WITH_ROM
        "CONTROLS clock=confirmed",
#endif
#ifdef WITH_STORAGE_SURVEY
        "STORAGE ",
#endif
#ifdef WITH_WIFI
        "MODEM ", "WIFI ",
#endif
        NULL
    };
    for (int i = 0; prefixes[i]; ++i)
        if (!strncmp(input->line, prefixes[i], strlen(prefixes[i])))
            return input->line;
    return NULL;
}
#endif
