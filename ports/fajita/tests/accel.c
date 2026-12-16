#include <assert.h>
#include <math.h>
#include "../accel_sample.h"

int main(void) {
    assert(sizeof(struct accel_sample) == 12);
    int out = 73;
    assert(!accel_mg(NAN, &out) && !accel_mg(INFINITY, &out) &&
           !accel_mg(-INFINITY, &out) && !accel_mg(160.0f, &out) && out == 73);
    for (int i = -ACCEL_LIMIT; i <= ACCEL_LIMIT; ++i) {
        assert(accel_mg(i * (9.80665f / 1000), &out) && out == -i);
        assert(accel_valid(out));
    }
    assert(!accel_valid(ACCEL_LIMIT + 1) && !accel_valid(-ACCEL_LIMIT - 1));
    assert(accel_mg(9.80665f, &out) && out == -1000);
    assert(accel_mg(-9.80665f, &out) && out == 1000);
    assert(accel_mg(-0.006f, &out) && out == 1);
    assert(accel_mg(0.004f, &out) && out == 0);
    return 0;
}
