/* Axis conversion for the OnePlus 6T libssc reader only. */
#include "accel_sample.h"

static inline int ssc_acceleration(float x, float y, float z, struct accel_sample *out) {
    /* accel_mg reverses gravity. SSC already reports positive X with the
     * right edge up, but negative Y upright and negative Z face up. */
    return accel_mg(-x, &out->x) && accel_mg(y, &out->y) && accel_mg(z, &out->z);
}
