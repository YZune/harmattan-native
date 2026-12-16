#include <assert.h>
#include <stdio.h>
#include "../battery.h"
#include "../bme-status.h"

static void test_bme(void) {
    struct bme_status a, b;
    struct bme_events events = {0};
    assert(sizeof a == 128 && sizeof events == 16);
    assert(!bme_status_read(&a, 101, 0, 1, "Full"));
    assert(!bme_status_read(&a, -1, 1, 0, "Critical"));
    assert(!bme_status_read(&a, 50, -1, 0, "Normal"));
    assert(!bme_status_read(&a, 50, 1, 2, "Normal"));
    assert(!bme_status_read(&a, 50, 1, 1, "Unknown"));
    assert(!bme_status_read(&a, 50, 1, 1, ""));
    for (int i = 0; i <= 100; ++i) {
        assert(bme_status_read(&a, i, 0, -1, "Normal"));
        assert(a.value[1] == -1 && a.value[3] == 0 && a.value[6] == (i ? 2 : 0));
        assert(a.value[8] == 100 && a.value[9] == i && a.value[16] == i);
        for (int j = 0; j < 32; ++j)
            if (j != 3 && j != 6 && j != 8 && j != 9 && j != 16)
                assert(a.value[j] == -1);
    }
    assert(bme_status_read(&a, 16, 0, -1, "Normal"));
    assert(!bme_changed(&events, &a, &a));
    /* A different instantaneous voltage must not signal a change
     * in percentage, charging state or supply presence. */
    b = a;
    b.value[BME_VOLTAGE_MV] = 4097;
    assert(b.value[15] == 4097 && b.value[16] == 16 && !bme_changed(&events, &a, &b));
    assert(bme_status_read(&b, 16, 0, -1, "Low") && b.value[6] == 1);
    assert(bme_changed(&events, &a, &b) && events.battery == 1);
    assert(bme_status_read(&a, 15, 0, -1, "Critical") && a.value[6] == 1);
    assert(bme_changed(&events, &b, &a) && events.battery == 2);
    assert(!events.charger && !events.charging);
    assert(bme_status_read(&b, 15, 1, 1, "Low"));
    assert(bme_changed(&events, &a, &b) && events.battery == 2);
    assert(events.charger == 1 && events.charging == 1 && !events.reserved);
    assert(bme_status_read(&a, 99, 1, 1, "High") && a.value[6] == 2);
    assert(bme_status_read(&a, 100, 0, 1, "Full") && a.value[6] == 3);
    assert(bme_status_read(&a, 0, 0, 0, "Critical") && a.value[6] == 0);
}

static void test_charge_direction(void) {
    struct bme_filter filter = {0};
    struct bme_status next;
    struct bme_events events = {0};
    assert(bme_status_read(&filter.status, 94, 1, -1, "Normal"));
    /* A short discharge while the CPU and GPU are busy, followed by a
     * return to positive current, must not announce a charger connection. */
    const int ua[] = {0, 0, -158000, -21000, -6000, -7000, 3000, 3000, 3000, 3000};
    for (unsigned i = 0; i < sizeof ua / sizeof ua[0]; ++i) {
        assert(bme_status_read(&next, 94, ua[i] > 0, -1, "Normal"));
        bme_sample(&filter, &next);
        assert(!bme_changed(&events, &filter.status, &next) && next.value[BME_CHARGING]);
        filter.status = next;
    }
    assert(!filter.pending);
    for (int i = 0; i < 8; ++i) {
        assert(bme_status_read(&next, 93, 0, -1, "Normal"));
        bme_sample(&filter, &next);
        assert(bme_changed(&events, &filter.status, &next) == (i == 0 || i == 7));
        assert(events.battery == 1 && events.charging == (unsigned)(i == 7));
        filter.status = next;
    }
    assert(!filter.status.value[BME_CHARGING] && !filter.pending);
    for (int i = 0; i < 3; ++i) {
        assert(bme_status_read(&next, 93, 1, -1, "Normal"));
        bme_sample(&filter, &next);
        assert(bme_changed(&events, &filter.status, &next) == (i == 2));
        filter.status = next;
    }
    assert(filter.status.value[BME_CHARGING] && !filter.pending);
    assert(bme_status_read(&next, 93, 0, 0, "Normal"));
    bme_sample(&filter, &next);
    assert(!next.value[BME_CHARGING] && !filter.pending);
    filter.status = next;
    assert(bme_status_read(&next, 93, 1, 1, "Normal"));
    bme_sample(&filter, &next);
    assert(next.value[BME_CHARGING] && !filter.pending);
    filter.status = next;
    for (int i = 0; i < 4; ++i) {
        const char *state = i == 0 ? "Low" : i == 1 ? "Critical" : i == 2 ? "Full" : "Normal";
        assert(bme_status_read(&next, i == 3 ? 0 : 93, 0, 1, state));
        bme_sample(&filter, &next);
        assert(!next.value[BME_CHARGING] && !filter.pending);
    }
}

int main(void) {
    test_bme();
    test_charge_direction();
    struct reading b = {6, 3702000, 15000, 277, 1};
    assert(input_ok(&b));
    b.current_ua = 1800001;
    assert(!input_ok(&b));
    b.current_ua = -500001;
    assert(!input_ok(&b));
    b.current_ua = 12000;
    b.voltage_uv = 4500000;
    assert(!input_ok(&b));
    b.voltage_uv = 3702000;
    b.decicelsius = 380;
    assert(!input_ok(&b));
    b.decicelsius = 277;
    b.capacity = 5;
    assert(!input_ok(&b));
    b.capacity = 6;
    assert(input_ok(&b));
    assert(decide(NULL, 0) == STOP_SESSION);
    assert(decide(&b, 0) == STOP_SESSION);
    assert(decide(&b, 1) == WAIT_ON_USB);
    b.current_ua = -10;
    assert(decide(&b, 1) == STOP_SESSION);
    b.current_ua = 0;
    assert(decide(&b, 1) == STOP_SESSION);
    b.current_ua = 12000;
    b.charging = 0;
    assert(decide(&b, 1) == STOP_SESSION);
    b.charging = 1;
    b.capacity = 5;
    assert(decide(&b, 1) == STOP_SESSION);
    b.capacity = 7;
    b.decicelsius = 380;
    assert(decide(&b, 1) == STOP_SESSION);
    b.decicelsius = 277;
    b.voltage_uv = 3649999;
    assert(decide(&b, 1) == STOP_SESSION);
    b.voltage_uv = 3700000;
    b.capacity = 8;
    assert(decide(&b, 1) == WAIT_ON_USB);
    b.capacity = 9;
    assert(decide(&b, 0) == ALLOW_SESSION);
    assert(before_session(&b, 8) == STOP_SESSION);
    assert(before_session(&b, 41) == STOP_SESSION);
    assert(before_session(&b, 9) == ALLOW_SESSION);
    assert(before_session(&b, 20) == WAIT_ON_USB);
    b.charging = 0;
    assert(before_session(&b, 20) == STOP_SESSION);
    b.charging = 1;
    b.current_ua = 1800001;
    assert(before_session(&b, 20) == STOP_SESSION);
    b.current_ua = 1400000;
    b.capacity = 20;
    assert(before_session(&b, 20) == ALLOW_SESSION);
    assert(before_session(NULL, 20) == STOP_SESSION);
    b.capacity = 9;
    b.decicelsius = 420;
    assert(decide(&b, 0) == STOP_SESSION);
    b.decicelsius = 277;
    b.voltage_uv = 3400000;
    assert(decide(&b, 1) == STOP_SESSION);
    b.voltage_uv = 3700000;
    b.capacity = 101;
    assert(decide(&b, 0) == STOP_SESSION);
    int v;
    assert(number("6", &v) && v == 6);
    assert(number("-9500", &v) && v == -9500);
    assert(!number("?", &v) && !number("-", &v) && !number("6%", &v) && !number(NULL, &v));
    assert(!number("2000000000000000000000", &v));
    puts("PASS low battery never starts GUI, invalid, hot, low or discharging readings stop idle");
}
