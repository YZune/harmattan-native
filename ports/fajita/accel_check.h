/* Compare the stock MeeGo backends with an independent read-only evdev
 * subscription. This observer never supplies a pose or an input event. */
#include <linux/input.h>
#include <QtSensors/qaccelerometer.h>
#include <QtSensors/qorientationsensor.h>
#include "accel_sample.h"
#include "pose_evidence.h"

QTM_USE_NAMESPACE

class AccelCheck {
    QAccelerometer accel;
    QOrientationSensor pose;
    ContextProperty top, flat, covered, stable, shaky, desktop, window;
    int fd;
    quint64 timestamp, poseTime;
    int lastPose, lastEdge;
    unsigned matches, turns, edges;
    PoseEvidence evidence;

    static int edge(const QString &value) {
        if (value == "left") return 1;
        if (value == "right") return 2;
        if (value == "bottom") return 3;
        if (value == "top") return 4;
        return 0;
    }

    // The PR1.3 plugin uses 9.812865 m/s² per g.
    static bool same(float value, int mg) {
        return qAbs(value - mg * 0.009812865f) < 0.0001f;
    }

  public:
    AccelCheck() : top("Screen.TopEdge"), flat("Position.IsFlat"), covered("Screen.IsCovered"),
                   stable("Position.Stable"), shaky("Position.Shaky"),
                   desktop("/Screen/Desktop/OrientationAngle"), window("/Screen/CurrentWindow/OrientationAngle"),
                   fd(-1), timestamp(0), poseTime(0), lastPose(0), lastEdge(0), matches(0), turns(0), edges(0) {}
    ~AccelCheck() {
        if (fd >= 0)
            close(fd);
    }

    bool start() {
        fd = open(ACCEL_DEVICE, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
        char name[64] = {};
        if (fd < 0 || ioctl(fd, EVIOCGNAME(sizeof name), name) < 0 || strcmp(name, ACCEL_NAME))
            return false;
        top.subscribe();
        flat.subscribe();
        covered.subscribe();
        stable.subscribe();
        shaky.subscribe();
        desktop.subscribe();
        window.subscribe();
        accel.setDataRate(10);
        return accel.start() && pose.start() && accel.identifier() == "meego.accelerometer" &&
               pose.identifier() == "meego.orientationsensor";
    }

    bool sample(int elapsed) {
        QAccelerometerReading *a = accel.reading();
        QOrientationReading *p = pose.reading();
        if (!a || !p || a->timestamp() <= timestamp || !p->timestamp())
            return true;
        int axes[3];
        for (int i = 0; i < 3; ++i) {
            input_absinfo axis;
            if (ioctl(fd, EVIOCGABS(ABS_X + i), &axis))
                return false;
            axes[i] = axis.value;
        }
        int current = p->orientation(), side = edge(top.value().toString());
        if (!same(a->x(), axes[0]) || !same(a->y(), axes[1]) || !same(a->z(), axes[2]) ||
            current < 1 || current > 6 || !side || !flat.value().isValid() || !covered.value().isValid() ||
            !desktop.value().isValid() || !window.value().isValid())
            return true;
        // The two Qt channels and the context notifications arrive independently.
        // Only count matched samples and fresh orientation changes.
        if (flat.value().toBool() != (current >= QOrientationReading::FaceUp) ||
            (lastPose && current != lastPose && p->timestamp() <= poseTime))
            return true;
        if (!matches)
            printf("SENSOR desktop=%d window=%d\n", desktop.value().toInt(), window.value().toInt());
        bool change = !matches || lastPose != current || lastEdge != side;
        if (change && turns + edges < 32) {
            evidence.begin(elapsed);
            printf("SENSOR pose=%d side=%d flat=%d covered=%d mg=%d,%d,%d\n", current, side,
                   flat.value().toBool(), covered.value().toBool(), axes[0], axes[1], axes[2]);
        } else if (!change && turns + edges < 32 && evidence.held(elapsed, current, side, axes)) {
            printf("SENSOR held=%d side=%d age=%d mg=%d,%d,%d\n", current, side,
                   elapsed - evidence.since, axes[0], axes[1], axes[2]);
        }
        ++matches;
        timestamp = a->timestamp();
        if (lastPose && current != lastPose)
            ++turns;
        if (lastEdge && side != lastEdge)
            ++edges;
        lastPose = current;
        poseTime = p->timestamp();
        lastEdge = side;
        return true;
    }

    bool ready() const { return matches >= 2; }

    void report() {
        printf("SENSOR accel=%u turns=%u sides=%u stability=%u\n", matches, turns, edges,
               unsigned(stable.value().isValid() && shaky.value().isValid()));
    }
};
