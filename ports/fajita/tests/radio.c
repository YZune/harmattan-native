#include <assert.h>
#include "../radio.h"

static const struct radio_services none = {0}, base = {HOST_PREREQS, RADIO_LOOKUPS},
                                   host = {AP_SERVICES, RADIO_LOOKUPS},
                                   ready = {AP_SERVICES | MODEM_SERVICES, RADIO_LOOKUPS};

static void failed(struct radio r, long now, struct radio_services s, int ipa, int wlan) {
    assert(radio_next(&r, now, 1, s, ipa, wlan) == RADIO_STOPPED);
    assert(!radio_active(&r));
    assert(!radio_request(&r, now + 10, 1800));
    assert(radio_next(&r, now + 5000, 1, ready, 1, 1) == RADIO_STOPPED);
}

static void announcements(void) {
    struct radio_services s = {0};
    assert(radio_notice(&s, 1, 1, 0x40, 0x101, 2, 1)); /* remote impostor */
    assert(radio_notice(&s, 1, 1, 0x0e, 0x101, 1, 1)); /* wrong instance */
    assert(radio_notice(&s, 1, 1, 0x45, 1, 1, 1));     /* local WLAN */
    assert(radio_notice(&s, 1, 1, 0x31, 0x201, 1, 1)); /* remote IPA on AP */
    assert(!s.present && !s.listings);
    assert(radio_notice(&s, 1, 1, 0x40, 0x101, 1, 10));
    assert(radio_notice(&s, 1, 1, 0x1000, 1, 1, 11));
    assert(radio_notice(&s, 1, 1, 0x31, 0x101, 1, 12));
    assert(!radio_notice(&s, 0, 1, 0, 0, 0, 0));
    for (int i = 0; i < RADIO_LOOKUPS; ++i)
        assert(radio_notice(&s, 1, 1, 0, 0, 0, 0));
    assert(!radio_notice(&s, 1, 1, 0, 0, 0, 0));
    assert(s.listings == RADIO_LOOKUPS && s.present == HOST_PREREQS);
    assert(!radio_notice(&s, 1, 1, 0x0e, 1, 1, 0));
    assert(!radio_notice(&s, 1, 1, 0x0e, 1, 1, 13));
    assert(radio_notice(&s, 1, 1, 0x0e, 1, 1, 14));
    assert(s.present == AP_SERVICES);
    assert(radio_notice(&s, 1, 1, 0x31, 0x201, 2, 14));
    assert(radio_notice(&s, 1, 1, 0x45, 1, 2, 15));
    assert(s.present == ready.present);
    assert(!radio_notice(&s, 1, 1, 0x31, 0x201, 2, 20));
    assert(!radio_notice(&s, 0, 1, 0x45, 1, 2, 15));
    assert(!radio_notice(&s, 0, 1, 0x0e, 1, 1, 14));
    assert(s.present == HOST_PREREQS);
}

int main(void) {
    announcements();
    struct radio r = {0};
    for (long now = 0; now < 1800000; now += 100) {
        assert(radio_next(&r, now, 1, ready, 1, 1) == RADIO_IDLE);
        assert(!radio_active(&r));
    }
    assert(!radio_request(&r, 0, 59));
    assert(radio_request(&r, 0, 60));
    assert(!radio_request(&r, 0, 60));
    assert(radio_active(&r));
    assert(radio_next(&r, 499, 1, none, 0, 0) == WAIT_FOR_SOUND);
    assert(radio_next(&r, 800, 0, none, 0, 0) == WAIT_FOR_SOUND);
    failed(r, 800, none, 1, 0);
    failed(r, 800, none, 0, 1);
    failed(r, r.deadline, none, 0, 0);
    assert(radio_next(&r, 2000, 1, none, 0, 0) == LOAD_MODEM);
    assert(radio_next(&r, 2100, 0, base, 0, 0) == LOAD_MODEM);
    failed(r, 2200, host, 0, 0);
    failed(r, 2200, ready, 0, 0);
    failed(r, 2200, base, 1, 0);
    failed(r, r.deadline, base, 0, 0);
    /* Every AP prerequisite and lookup terminator is mandatory.
     * Waiting longer cannot turn a missing service into a start permit. */
    for (unsigned mask = 0; mask <= AP_SERVICES; ++mask) {
        if (mask & RMTFS)
            continue;
        struct radio_services s = {mask, RADIO_LOOKUPS - (mask == HOST_PREREQS)};
        assert(radio_next(&r, 5000, 1, s, 0, 0) == LOAD_MODEM);
    }
    assert(radio_next(&r, 5100, 1, base, 0, 0) == START_RMTFS);
    assert(radio_next(&r, 5200, 1, base, 0, 0) == START_RMTFS);
    assert(radio_next(&r, 5300, 0, host, 0, 0) == START_RMTFS);
    assert(radio_next(&r, 5499, 1, host, 0, 0) == START_RMTFS);
    failed(r, 5400, none, 0, 0);
    failed(r, 5400, ready, 0, 0);
    failed(r, r.deadline, base, 0, 0);
    assert(radio_next(&r, 5500, 1, host, 0, 0) == START_MODEM);
    assert(radio_next(&r, 6000, 1, host, 0, 0) == START_MODEM);
    assert(radio_next(&r, 7000, 1, ready, 0, 0) == START_MODEM);
    failed(r, 6001, none, 0, 0);
    failed(r, 11000, ready, 1, 1);
    failed(r, r.deadline, ready, 1, 0);
    for (unsigned bit = 1; bit <= WLFW; bit <<= 1) {
        struct radio_services s = {ready.present & ~bit, RADIO_LOOKUPS};
        if (bit & AP_SERVICES)
            failed(r, 11000, s, 1, 0);
        else
            assert(radio_next(&r, 7100, 1, s, 1, 0) == START_MODEM);
    }
    struct radio late = r;
    assert(radio_next(&late, 22000, 1, ready, 1, 0) == START_MODEM && late.samples == 1);
    failed(late, 22050, ready, 0, 0);
    failed(late, 22050, host, 1, 0);
    failed(late, 23001, ready, 1, 0);
    failed(late, 21999, ready, 1, 0);
    for (long now = 8000; now < 12000; now += 1000)
        assert(radio_next(&r, now, 1, ready, 1, 0) == START_MODEM);
    assert(radio_next(&r, 11999, 1, ready, 1, 0) == START_MODEM);
    assert(radio_next(&r, 12000, 0, ready, 1, 0) == START_MODEM);
    assert(radio_next(&r, 12000, 1, ready, 1, 0) == LOAD_WLAN);
    assert(r.samples == 6 && r.max_gap == 1000);
    assert(radio_next(&r, 12500, 1, ready, 1, 0) == LOAD_WLAN);
    failed(r, r.deadline, ready, 1, 1);
    failed(r, 12500, ready, 0, 1);
    assert(radio_next(&r, 16499, 1, ready, 1, 1) == LOAD_WLAN);
    assert(radio_next(&r, 16500, 1, ready, 1, 1) == RADIO_RUNNING);
    assert(!radio_request(&r, 17000, 600));
    assert(radio_next(&r, 1500000, 0, ready, 1, 1) == RADIO_RUNNING);
    failed(r, 1500001, ready, 1, 0);
    failed(r, 1500001, ready, 0, 1);
    for (unsigned bit = 1; bit <= WLFW; bit <<= 1)
        failed(r, 1500001, (struct radio_services){ready.present & ~bit, RADIO_LOOKUPS}, 1, 1);

    r = (struct radio){0};
    assert(radio_request(&r, 0, 60));
    assert(radio_next(&r, 19000, 1, none, 0, 0) == LOAD_MODEM);
    assert(radio_next(&r, 24000, 1, base, 0, 0) == START_RMTFS);
    failed(r, 26000, host, 0, 0);
}
