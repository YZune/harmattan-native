/* Unprivileged PR1.3 Qt Mobility subscribers. Compare delivered samples
 * with an independent open of the same device, including real zeroes. */
#include <QCoreApplication>
#include <QElapsedTimer>
#include <QFile>
#include <QtSensors/qlightsensor.h>
#include <QtSensors/qproximitysensor.h>
#include <contextsubscriber/contextproperty.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "apds_sample.h"
#include "accel_check.h"

QTM_USE_NAMESPACE

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    int watch = argc == 2 && !strcmp(argv[1], "--watch") ? 90000 :
                argc == 2 && !strcmp(argv[1], "--display") ? 40000 :
                argc == 2 && !strcmp(argv[1], "--lock") ? 20000 : 0;
    if ((argc != 1 && !watch) || getuid() != 1000)
        return 1;
    setvbuf(stdout, NULL, _IOLBF, 0);
    // The MeeGo plugin queries proximity before requesting updates. A
    // steady far state emits no edge. Subscribe while the channel samples
    // so the next client can read a timestamped value even in that case.
    QProximitySensor listener;
    if (!listener.start())
        return 2;
    for (int i = 0; i < 10; ++i) {
        QCoreApplication::processEvents();
        usleep(20000);
    }
    QLightSensor als;
    QProximitySensor ps;
    ContextProperty dark("Environment.IsDark"), bright("Environment.IsBright");
    dark.subscribe();
    bright.subscribe();
    QFile maps("/proc/self/maps");
    if (!als.start() || !ps.start() || als.identifier() != "meego.lightsensor" ||
        ps.identifier() != "meego.proximitysensor" || !maps.open(QIODevice::ReadOnly))
        return 3;
    QByteArray modules = maps.readAll();
    if (!modules.contains("/libqtsensors_meego.so") || !modules.contains("/libsensorclient.so.1"))
        return 4;
    int fd = open(APDS_NODE, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    apds_sample sample = {}, last = {};
    if (fd < 0 || read(fd, &sample, sizeof sample) != sizeof sample || sample.status != APDS_BOTH)
        return 5;
    AccelCheck motion;
    if (!motion.start())
        return 8;
    unsigned changes = 0, edges = 0;
    quint64 lightTime = 0, proxTime = 0;
    QElapsedTimer timer;
    timer.start();
    do {
        QCoreApplication::processEvents();
        if (!motion.sample(timer.elapsed()))
            return 9;
        apds_sample next;
        ssize_t got = read(fd, &next, sizeof next);
        if (got == sizeof next)
            sample = next;
        else if (got >= 0 || errno != EAGAIN)
            return 6;
        if (als.reading() && ps.reading() && als.reading()->timestamp() && ps.reading()->timestamp() &&
            als.reading()->lux() == sample.lux && ps.reading()->close() == !!sample.proximity &&
            dark.value().isValid() && bright.value().isValid() &&
            dark.value().toBool() == (sample.lux < 10) && bright.value().toBool() == (sample.lux > 290)) {
            if (!last.status) {
                printf("SENSOR client=meego lux=%u near=%d dark=%d bright=%d\n", sample.lux,
                       !!sample.proximity, dark.value().toBool(), bright.value().toBool());
            } else {
                changes += last.lux != sample.lux && als.reading()->timestamp() > lightTime;
                edges += last.proximity != sample.proximity && ps.reading()->timestamp() > proxTime;
            }
            last = sample;
            lightTime = als.reading()->timestamp();
            proxTime = ps.reading()->timestamp();
        }
        if (!watch && last.status && motion.ready())
            break;
        usleep(40000);
    } while (timer.elapsed() < (watch ? watch : 5000));
    // Preserve independent motion evidence even if ALS never changes.
    motion.report();
    if (!last.status) {
        printf("SENSOR mismatch device=%u,%d qt=%d,%d context=%d,%d\n",
               sample.lux, !!sample.proximity,
               als.reading() && als.reading()->timestamp() ? int(als.reading()->lux()) : -1,
               ps.reading() && ps.reading()->timestamp() ? int(ps.reading()->close()) : -1,
               dark.value().isValid() ? int(dark.value().toBool()) : -1,
               bright.value().isValid() ? int(bright.value().toBool()) : -1);
        return 7;
    }
    if (!motion.ready())
        return 10;
    if (watch)
        printf("SENSOR observed changes=%u edges=%u\n", changes, edges);
    return 0;
}
