// SPDX-License-Identifier: GPL-2.0-or-later
// Desktop replay only, loaded into the original input server. Observe
// MKeyboardHost::SlideUpAnimation through Qt 4, without driving the clock.
#include <QPropertyAnimation>
#include <QEasingCurve>
#include <dlfcn.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>

static long long nowUs() {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        return -1;
    return t.tv_sec * 1000000LL + t.tv_nsec / 1000;
}

// Qt 4's QSignalSpy uses the same direct, indexed connection. Own the
// receiver on the animation so a destroyed animation cannot report a finish.
class SlideObserver : public QObject {
    long long started;
public:
    SlideObserver(QAbstractAnimation *a) : QObject(a), started(nowUs()) {}

    int qt_metacall(QMetaObject::Call call, int id, void **args) {
        id = QObject::qt_metacall(call, id, args);
        if (call != QMetaObject::InvokeMetaMethod || id != 0)
            return id;
        QAbstractAnimation *a = static_cast<QAbstractAnimation *>(parent());
        if (a->direction() == QAbstractAnimation::Forward)
            fprintf(stderr, "IME_SLIDE %lld %lld %d %d %d %d\n",
                    started, nowUs(), a->duration(), a->currentTime(), a->loopCount(), a->state());
        return -1;
    }
};

void QAbstractAnimation::start(DeletionPolicy policy) {
    typedef void (*Start)(QAbstractAnimation *, DeletionPolicy);
    static Start run = reinterpret_cast<Start>(dlsym(RTLD_NEXT, "_ZN18QAbstractAnimation5startENS_14DeletionPolicyE"));
    if (!run)
        _exit(126);
    QPropertyAnimation *a = qobject_cast<QPropertyAnimation *>(this);
    if (a && direction() == Forward && a->propertyName() == "pos" &&
        a->easingCurve().type() == QEasingCurve::InOutQuint) {
        QMetaObject::connect(this, metaObject()->indexOfSignal("finished()"),
                             new SlideObserver(this), QObject::staticMetaObject.methodCount(),
                             Qt::DirectConnection, 0);
    }
    run(this, policy);
}
