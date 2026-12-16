/* AArch64 transport for SDM845's Qualcomm Sensor Core. */
#define _GNU_SOURCE
#include <libssc-sensor-accelerometer.h>
#include <libssc-sensor-light.h>
#include <libssc-sensor-proximity.h>
#include <math.h>
#include <stdio.h>
#include <unistd.h>
#include "apds_sample.h"
#include "accel_sample.h"

enum { ACCEL = 1 };
static unsigned lights, proximities, changes, edges, vectors;
static unsigned lux, covered;

static void check_ready(void) {
    static int ready;
    if (!ready && lights && proximities && vectors) {
        ready = 1;
        alarm(0);
    }
}

static void publish(unsigned channel, unsigned value) {
    struct ssc_event event = {channel, value};
    if (write(3, &event, sizeof event) != sizeof event)
        _exit(21);
    check_ready();
}

static void acceleration(SSCSensorAccelerometer *source, gfloat x, gfloat y, gfloat z, gpointer context) {
    (void)source;
    (void)context;
    struct accel_sample sample;
    if (!accel_mg(x, &sample.x) || !accel_mg(y, &sample.y) || !accel_mg(z, &sample.z))
        _exit(22);
    if (write(4, &sample, sizeof sample) != sizeof sample)
        _exit(23);
    ++vectors;
    check_ready();
}

static void light(SSCSensorLight *source, gfloat value, gpointer context) {
    (void)source;
    (void)context;
    if (!isfinite(value) || value < 0 || value > 1000000)
        _exit(20);
    unsigned next = (unsigned)(value + 0.5f);
    changes += lights && next != lux;
    lux = next;
    ++lights;
    publish(APDS_ALS, lux);
}

static void proximity(SSCSensorProximity *source, gboolean near, gpointer context) {
    (void)source;
    (void)context;
    edges += proximities && covered != !!near;
    covered = !!near;
    ++proximities;
    publish(APDS_PROX, covered);
}

static gboolean report(gpointer data) {
    (void)data;
    static unsigned last_light, last_ps, last_vectors;
    if (lights && proximities && (lights != last_light || proximities != last_ps)) {
        dprintf(1, "DSP ssc light=%u changes=%u proximity=%u edges=%u\n",
                lights, changes, proximities, edges);
        last_light = lights;
        last_ps = proximities;
    }
    if (vectors) {
        if (vectors == last_vectors)
            _exit(24);
        if (!last_vectors || (vectors / 256 != last_vectors / 256))
            dprintf(1, "DSP accel samples=%u\n", vectors);
        last_vectors = vectors;
    }
    return G_SOURCE_CONTINUE;
}

/* libssc 0.3.0 declares its "available" property as a string but
 * populates a boolean. Use the typed open result and actual measurements.
 * On a cold SLPI the registry can take longer than libssc's initial
 * discovery window, and channel IDs can appear later still. Only wait
 * for initial discovery, never restart an established stream. */
static int subscribe(unsigned channel) {
    for (;;) {
        GError *error = NULL;
        gpointer sensor;
        GCallback callback;
        if (channel == ACCEL) {
            sensor = ssc_sensor_accelerometer_new_sync(NULL, &error);
            callback = G_CALLBACK(acceleration);
        } else if (channel == APDS_ALS) {
            sensor = ssc_sensor_light_new_sync(NULL, &error);
            callback = G_CALLBACK(light);
        } else {
            sensor = ssc_sensor_proximity_new_sync(NULL, &error);
            callback = G_CALLBACK(proximity);
        }
        if (error) {
            int pending = g_error_matches(error, ssc_sensor_error_quark(), SSC_SENSOR_ERROR_NO_SERVICE);
            dprintf(1, "DSP registry channel=%u pending=%d code=%d\n", channel, pending, error->code);
            g_error_free(error);
            if (!pending)
                return 0;
        } else if (sensor) {
            g_signal_connect(sensor, "measurement", callback, NULL);
            int opened;
            if (channel == ACCEL)
                opened = ssc_sensor_accelerometer_open_sync(sensor, NULL, &error);
            else if (channel == APDS_ALS)
                opened = ssc_sensor_light_open_sync(sensor, NULL, &error);
            else
                opened = ssc_sensor_proximity_open_sync(sensor, NULL, &error);
            if (opened)
                return 1;
            g_object_unref(sensor);
            if (error) {
                g_error_free(error);
                return 0;
            }
        }
        g_usleep(G_USEC_PER_SEC / 2);
    }
}

int main(void) {
    if (getuid() != 1001)
        return 1;
    /* Bound discovery and all three first measurements together. */
    alarm(15);
    if (!subscribe(APDS_ALS))
        return 2;
    if (!subscribe(APDS_PROX))
        return 3;
    if (!subscribe(ACCEL))
        return 4;
    report(NULL);
    g_timeout_add_seconds(5, report, NULL);
    g_main_loop_run(g_main_loop_new(NULL, FALSE));
    return 6;
}
