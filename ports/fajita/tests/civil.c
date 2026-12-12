#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include "../civil.h"

int main(void) {
    struct civil_time t = {{2025, 1, 1, 0, 0}};
    assert(civil_to_utc(&t) == 1735660800);
    civil_step(&t, MINUTE, -1);
    assert(t.field[MINUTE] == 59);
    civil_step(&t, MONTH, -1);
    assert(t.field[MONTH] == 12);
    civil_step(&t, YEAR, -1);
    assert(t.field[YEAR] == 2037);
    civil_step(&t, DAY, -1);
    civil_step(&t, HOUR, -1);
    assert(civil_to_utc(&t) == 2145887940);
    assert(!session_time(1735660799) && !session_time(2145888000));
    assert(session_time(1735660800) && session_time(2145887999));
    for (uint32_t utc = 1735660800U; utc < 2145888000U; utc += 3600) {
        civil_from_utc(&t, utc + 3599);
        assert(civil_to_utc(&t) == utc + 3540);
    }
    t = (struct civil_time){{2028, 1, 31, 8, 30}};
    civil_step(&t, MONTH, 1);
    assert(t.field[DAY] == 29);
    civil_step(&t, YEAR, 1);
    assert(t.field[DAY] == 28 && t.field[YEAR] == 2029);
    ++t.field[DAY];
    assert(!civil_to_utc(&t));
    t.field[MONTH] = 13;
    assert(!civil_to_utc(&t));
    t.field[MONTH] = -1;
    assert(!civil_to_utc(&t));
}
