#define WITH_RESIDENT 1
#include <assert.h>
#include "../power_menu.h"
#include "../screen.h"
#include "../rom.h"

int main(void) {
    struct power_prompt p = {0};
    for (int i = P_OFF; i <= P_FASTBOOT; ++i) {
        for (int c = 0; c <= 255; ++c) {
            p = (struct power_prompt){0};
            assert(!power_command(&p, i, 100));
            assert(power_command(&p, c, 100+POWER_MIN_MS) == (c == (P_ACCEPT | i) ? i : 0));
        }
        for (int delta = -1; delta <= POWER_TIMEOUT_MS; ++delta) {
            assert(!power_command(&p, i, 100));
            int result = power_command(&p, P_ACCEPT | i, 100+delta);
            assert(result == (delta >= POWER_MIN_MS && delta < POWER_TIMEOUT_MS ? i : 0));
            assert(!power_command(&p, P_ACCEPT | i, 100+delta+600));
        }
        assert(!power_command(&p, i, 10));
        assert(!power_command(&p, P_CANCEL, 600));
        assert(!power_command(&p, P_ACCEPT | i, 800));
    }
    struct screen_button b = {0};
    assert(!screen_key(&b, 0, 1000));
    for (long ms = 0; ms < 5100; ms++) {
        assert(screen_key(&b, 1, 500) == KEY_PRESSED);
        assert(!screen_key(&b, 2, 500 + ms/2));
        assert(screen_key(&b, 0, 500 + ms) == KEY_RELEASED);
        assert(matching_hold((struct power_hold){500, 0}, 500+ms) == (ms >= 1500));
        assert(matching_hold((struct power_hold){500, 500+ms}, 700+ms) == (ms >= 1500));
        assert(!matching_hold((struct power_hold){500, 500+ms}, 2001+ms));
    }
    assert(screen_key(&b, 1, 500) == KEY_PRESSED && screen_key(&b, 0, 499) < 0);
    assert(!matching_hold((struct power_hold){0, 0}, 4096));
    assert(!matching_hold((struct power_hold){100, 2000}, 1999));
    assert(rom_slot("test androidboot.slot_suffix=_a quiet"));
    assert(!rom_slot("androidboot.slot_suffix=_b"));
    assert(!rom_slot("androidboot.slot_suffix=_a androidboot.slot_suffix=_a"));
    assert(!rom_slot("androidboot.slot=a androidboot.slot_suffix=_a"));
    return 0;
}
