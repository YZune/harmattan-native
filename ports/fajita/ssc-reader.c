/* AArch64 transport for SDM845's Qualcomm Sensor Core. */
#define _GNU_SOURCE
#include <libssc-sensor-light.h>
#include <libssc-sensor-proximity.h>
#include <math.h>
#include <stdio.h>
#include <unistd.h>
#include "apds_sample.h"

static unsigned lights, proximities, changes, edges;
static unsigned lux, covered;

static void publish(unsigned channel, unsigned value) {
    struct ssc_event event = {channel, value};
    if (write(3, &event, sizeof event) != sizeof event)
        _exit(21);
    if ((channel == APDS_ALS && lights == 1 && proximities) ||
        (channel == APDS_PROX && proximities == 1 && lights))
        alarm(0);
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
    static unsigned last_light, last_ps;
    if (lights && proximities && (lights != last_light || proximities != last_ps)) {
        dprintf(1, "DSP ssc light=%u changes=%u proximity=%u edges=%u\n",
                lights, changes, proximities, edges);
        last_light = lights;
        last_ps = proximities;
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
        gpointer sensor = channel == APDS_ALS ? (gpointer)ssc_sensor_light_new_sync(NULL, &error)
                                              : (gpointer)ssc_sensor_proximity_new_sync(NULL, &error);
        if (error) {
            int pending = g_error_matches(error, ssc_sensor_error_quark(), SSC_SENSOR_ERROR_NO_SERVICE);
            dprintf(1, "DSP registry channel=%u pending=%d code=%d\n", channel, pending, error->code);
            g_error_free(error);
            if (!pending)
                return 0;
        } else if (sensor) {
            g_signal_connect(sensor, "measurement",
                             channel == APDS_ALS ? G_CALLBACK(light) : G_CALLBACK(proximity), NULL);
            int opened = channel == APDS_ALS ? ssc_sensor_light_open_sync(sensor, NULL, &error)
                                             : ssc_sensor_proximity_open_sync(sensor, NULL, &error);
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
    /* Bound discovery and the first pair of callbacks together. */
    alarm(15);
    if (!subscribe(APDS_ALS))
        return 2;
    if (!subscribe(APDS_PROX))
        return 3;
    report(NULL);
    g_timeout_add_seconds(5, report, NULL);
    g_main_loop_run(g_main_loop_new(NULL, FALSE));
    return 6;
}
