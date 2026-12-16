#include <assert.h>
#include <math.h>
#include "../ssc_accel.h"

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

    /* SSC vectors with the earpiece up, left, right, and the screen up. */
    struct accel_sample v;
    const float g = 9.80665f;
    assert(ssc_acceleration(0, -g, 0, &v) && v.x == 0 && v.y == 1000 && v.z == 0);
    assert(ssc_acceleration(g, 0, 0, &v) && v.x == 1000 && v.y == 0 && v.z == 0);
    assert(ssc_acceleration(-g, 0, 0, &v) && v.x == -1000 && v.y == 0 && v.z == 0);
    assert(ssc_acceleration(0, 0, -g, &v) && v.x == 0 && v.y == 0 && v.z == 1000);
    assert(ssc_acceleration(.997f*g, -.035f*g, .114f*g, &v));
    assert(v.x == 997 && v.y == 35 && v.z == -114);
    assert(!ssc_acceleration(NAN, 0, 0, &v) && !ssc_acceleration(0, INFINITY, 0, &v) &&
           !ssc_acceleration(0, 0, 160.f, &v));
    return 0;
}
