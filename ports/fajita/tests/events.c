#include <assert.h>
#include "../controls.h"
#include "../hardware_events.h"

static const char *feed(struct event_reader *r, const char *text) {
    const char *result = NULL;
    while (*text) {
        assert(!result);
        result = event_byte(r, *text++);
    }
    return result;
}

int main(void) {
    struct event_reader r = {0};
    assert(!feed(&r, "AUDIO pcm=2 rate=48"));
    assert(!feed(&r, "000 frames=8192"));
    assert(!strcmp(feed(&r, " drained=1\n"), "AUDIO pcm=2 rate=48000 frames=8192 drained=1"));
    assert(!feed(&r, "unexpected\n"));
    assert(!feed(&r, "PACK ready\n"));
    const char *merged = feed(&r, "PR13 overlay=1 pages=300 whiteouts=81 merged=1 ms=900 first_us=24\n");
#ifdef PR13_OVERLAY
    assert(merged && !strcmp(merged, "PR13 overlay=1 pages=300 whiteouts=81 merged=1 ms=900 first_us=24"));
#else
    assert(!merged);
#endif
    assert(!feed(&r, "PR13 unrelated=1\n"));
#ifdef WCN739_BASEBAND
    assert(feed(&r, "BASEBAND snapshot=1\n"));
#else
    assert(!feed(&r, "BASEBAND snapshot=1\n"));
#endif
    assert(!feed(&r, "STORAGE count=1\n"));
#ifdef WITH_USB_NET
    assert(!strcmp(feed(&r, "USB_NET lease=ipv4\n"), "USB_NET lease=ipv4"));
#else
    assert(!feed(&r, "USB_NET lease=ipv4\n"));
#endif
    assert(!feed(&r, "USB_NET lease=ipv4 other\n"));
    assert(!feed(&r, "USB_NET address=private\n"));
#ifdef WITH_WIFI_JOIN
    assert(feed(&r, "WIFI scan=complete networks=12\n"));
    assert(feed(&r, "WIFI association=completed\n"));
    assert(feed(&r, "WIFI monitor carrier=1 ipv4=1 ms=405042\n"));
    assert(feed(&r, "WIFI failed=4\n"));
    assert(feed(&r, "WIFI failed=17\n"));
    assert(feed(&r, "WIFI scan=no_profile\n"));
    assert(!feed(&r, "WIFI scan=no_profile private\n"));
    assert(!feed(&r, "WIFI scan=complete networks=12 private\n"));
    assert(!feed(&r, "WIFI association=completed private\n"));
    assert(!feed(&r, "WIFI listed=1 private\n"));
    assert(!feed(&r, "WIFI monitor carrier=1 ipv4=1 ms=1000000\n"));
    assert(!feed(&r, "WIFI lease=192.0.2.13\n"));
    assert(!feed(&r, "WIFI name=private\n"));
#else
    assert(!feed(&r, "WIFI scan=complete networks=12\n"));
    assert(!feed(&r, "WIFI association=completed\n"));
#endif
#ifdef WCN739_STATION
    assert(feed(&r, "WCN_LINK state=lease ms=1000000\n"));
    assert(feed(&r, "WCN_LINK state=lease ms=1760640\n"));
    assert(!feed(&r, "WCN_LINK state=lease ms=10000000\n"));
    assert(!feed(&r, "WCN_LINK state=lease ms=1000000 private\n"));
#else
    assert(!feed(&r, "WCN_LINK state=lease ms=1000000\n"));
#endif
    assert(!feed(&r, "WIFI_TEST passive=1\n"));
    assert(!feed(&r, "WIFI scan=complete bss=5 name=private\n"));
    assert(!feed(&r, "WIFI monitor carrier=0 ms=1234567\n"));
    assert(!feed(&r, "WLAN monitor down=1 ms=13 private\n"));
    assert(!feed(&r, "WLAN inserting=8\n"));
    assert(!feed(&r, "WLAN inserted=12\n"));
    assert(!feed(&r, "WLAN permit=1\n"));
#ifdef WITH_WLAN_TRIAL
    assert(feed(&r, "WLAN armed=button\n"));
    assert(feed(&r, "WLAN inserting=7\n"));
    assert(feed(&r, "WLAN inserted=7\n"));
    assert(feed(&r, "WLAN monitor down=1 ms=243456\n"));
#ifndef WITH_WIFI_SCAN
    assert(!feed(&r, "WIFI scan=passive api=nl80211\n"));
#endif
#else
    assert(!feed(&r, "WLAN armed=button\n"));
#endif
#if defined(WITH_RADIO_TEST)
    assert(feed(&r, "RADIO_WINDOW ms=4021 samples=41 max_gap_ms=101\n"));
#else
    assert(!feed(&r, "RADIO_WINDOW ms=4021 samples=41 max_gap_ms=101\n"));
#endif
#ifdef WITH_WIFI_SCAN
    assert(feed(&r, "WIFI scan=opening\n"));
    assert(feed(&r, "WIFI scan=up carrier=0\n"));
    assert(!feed(&r, "WIFI scan=up carrier=1\n"));
    assert(feed(&r, "WIFI scan=ack\n"));
    assert(feed(&r, "WIFI scan=results\n"));
    assert(!feed(&r, "WIFI scan=results private\n"));
    assert(feed(&r, "WIFI scan=passive api=nl80211\n"));
    assert(feed(&r, "WIFI scan=complete bss=42\n"));
    assert(feed(&r, "WIFI monitor carrier=0 ms=210129\n"));
    assert(feed(&r, "WIFI failed=2\n"));
#endif
#if defined(WITH_MODEM_PREFLIGHT) || defined(WITH_RADIO_TEST)
    assert(!feed(&r, "MODE"));
    assert(!strcmp(feed(&r, "M failed=3\n"), "MODEM failed=3"));
    assert(!feed(&r, "MODEM_TEST mode=power\n"));
#else
    assert(!feed(&r, "MODEM running=1 rmtfs=1 interface=1\n"));
#endif
    assert(!feed(&r, "AUDIO invalid\r\n"));
    assert(!feed(&r, "DRIVER "));
    for (int i = 0; i < 8000; ++i)
        assert(!event_byte(&r, 'x'));
    assert(!feed(&r, "AUDIO mp3=0\n"));
    assert(!strcmp(feed(&r, "DSP running=1\n"), "DSP running=1"));
}
