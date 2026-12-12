#include <assert.h>
#include "../radio.h"

int main(void) {
    struct radio r = {0};
    for (long now = 0; now < 1800000; now += 100) {
        assert(radio_next(&r, now, 1, 1) == RADIO_IDLE);
        assert(!radio_busy(&r));
    }
    assert(!radio_request(&r, 0, 59));
    assert(radio_request(&r, 0, 60));
    assert(!radio_request(&r, 0, 60));
    assert(radio_busy(&r));
    assert(radio_next(&r, 499, 1, 1) == WAIT_FOR_SOUND);
    assert(radio_next(&r, 800, 0, 1) == WAIT_FOR_SOUND);
    assert(radio_next(&r, 2000, 1, 0) == LOAD_MODEM);
    assert(radio_next(&r, 2100, 1, 0) == START_MODEM);
    assert(radio_next(&r, 3099, 1, 0) == START_MODEM);
    assert(radio_next(&r, 3100, 1, 0) == LOAD_WLAN);
    assert(radio_next(&r, 7099, 1, 0) == LOAD_WLAN);
    assert(radio_next(&r, 7100, 1, 0) == WAIT_FOR_WLAN);
    assert(radio_next(&r, 8100, 1, 0) == WAIT_FOR_WLAN);
    struct radio expired = r;
    assert(radio_next(&expired, expired.deadline, 1, 1) == RADIO_STOPPED);
    assert(!radio_request(&expired, expired.deadline + 1, 600));
    assert(radio_next(&r, 8200, 1, 1) == RADIO_RUNNING);
    assert(!radio_request(&r, 8300, 1000));
    assert(!radio_busy(&r));
    r = (struct radio){0};
    assert(radio_request(&r, 10, 120));
    assert(radio_next(&r, 20010, 0, 1) == RADIO_STOPPED);
}
