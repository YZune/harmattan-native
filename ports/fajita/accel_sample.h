/* The 6T SSC reports gravity in m/s². PR1.3's input adaptor expects
 * acceleration in milli-g. Keep the stock sensorfw and Qt transforms. */
#ifndef FAJITA_ACCEL_SAMPLE_H
#define FAJITA_ACCEL_SAMPLE_H

#define ACCEL_NAME "fajita accelerometer"
#define ACCEL_WRITER "/dev/fajita-accel"
#define ACCEL_DEVICE "/dev/input/fajita-accel"
#define ACCEL_LIMIT 16000

struct accel_sample {
    int x, y, z;
};

static inline int accel_valid(int mg) {
    return mg >= -ACCEL_LIMIT && mg <= ACCEL_LIMIT;
}

#ifndef __KERNEL__
static inline int accel_mg(float value, int *out) {
    float mg = -value * (1000.0f / 9.80665f);
    if (!(mg >= -ACCEL_LIMIT && mg <= ACCEL_LIMIT))
        return 0;
    *out = (int)(mg < 0 ? mg - 0.5f : mg + 0.5f);
    return 1;
}
#endif
#endif
