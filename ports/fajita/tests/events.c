#include <assert.h>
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
    assert(!feed(&r, "STORAGE count=1\n"));
#ifdef WITH_USB_NET
    assert(!strcmp(feed(&r, "USB_NET lease=ipv4\n"), "USB_NET lease=ipv4"));
#else
    assert(!feed(&r, "USB_NET lease=ipv4\n"));
#endif
    assert(!feed(&r, "USB_NET lease=ipv4 other\n"));
    assert(!feed(&r, "USB_NET address=private\n"));
    assert(!feed(&r, "WIFI scan=complete networks=12\n"));
    assert(!feed(&r, "MODEM running=1 rmtfs=1 interface=1\n"));
    assert(!feed(&r, "AUDIO invalid\r\n"));
    assert(!feed(&r, "DRIVER "));
    for (int i = 0; i < 8000; ++i)
        assert(!event_byte(&r, 'x'));
    assert(!feed(&r, "AUDIO mp3=0\n"));
    assert(!strcmp(feed(&r, "DSP running=1\n"), "DSP running=1"));
}
