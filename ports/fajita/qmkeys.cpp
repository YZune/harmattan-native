// SPDX-License-Identifier: GPL-2.0-or-later
// PR1.3 Qt 4.7 ABI. The SDK subset has QtCore headers only. Keep the
// original socket, QmKeysPrivate::readyRead and the existing signal graph.
#include <QIODevice>
#include <QTimer>
#include <dlfcn.h>
#include <sys/socket.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>

#define LOCAL_CONNECT "_ZN12QLocalSocket15connectToServerERK7QString6QFlagsIN9QIODevice12OpenModeFlagEE"
typedef void (*LocalConnect)(QObject *, const QString &, QIODevice::OpenMode);
extern "C" int local_state(const QObject *) asm("_ZNK12QLocalSocket5stateEv");
extern "C" int local_fd(const QObject *) asm("_ZNK12QLocalSocket16socketDescriptorEv");
struct Retry { unsigned ticks; };
extern "C" int key_interval();
extern "C" int key_tick(Retry *, int, int, unsigned, unsigned, bool *);

#ifdef PR13_POLICY_RECOVERY
// Count only a notification on the original object, never its arguments.
// This build has an isolated FIFO and receives synthetic volume keys only.
class Delivery : public QTimer {
public:
    unsigned token;
    int peer;
    Delivery(QObject *socket) : QTimer(socket), peer(0) {
        static unsigned next;
        token = __sync_add_and_fetch(&next, 1);
        connect(socket->parent(), SIGNAL(keyEvent(MeeGo::QmKeys::Key,MeeGo::QmKeys::State)), this, SLOT(start()));
    }
    void report(const char *kind) {
        fprintf(stderr, "KEYLINK %s client=%d token=%u peer=%d\n", kind, getpid(), token, peer);
    }
    void timerEvent(QTimerEvent *) {
        stop();
        report("delivery");
    }
};
#endif

class Subscription : public QTimer {
    LocalConnect original;
    QIODevice::OpenMode mode;
    QString path;
    Retry retry;
#ifdef PR13_POLICY_RECOVERY
    Delivery *delivery;
#endif
public:
    Subscription(QObject *socket, const QString &name, QIODevice::OpenMode flags, LocalConnect dial)
        : QTimer(socket), original(dial), mode(flags), path(name) {
        retry.ticks = 0;
#ifdef PR13_POLICY_RECOVERY
        delivery = new Delivery(socket);
#endif
        // QObject owns the timers. Deleting the client cancels queued work.
        connect(socket, SIGNAL(disconnected()), this, SLOT(start()), Qt::QueuedConnection);
        start(key_interval());
    }
    void timerEvent(QTimerEvent *) {
        stop();
        QObject *socket = parent();
        struct ucred peer = {};
        socklen_t length = sizeof peer;
        int fd = local_fd(socket);
        if (fd < 0 || getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &length) || length != sizeof peer)
            peer.pid = 0;
        bool dial = false;
        int delay = key_tick(&retry, local_state(socket), peer.pid, peer.uid, peer.gid, &dial);
        if (delay > 0)
            start(delay);
        if (dial)
            original(socket, path, mode);
        if (!delay) {
            setInterval(key_interval());
#ifdef PR13_POLICY_RECOVERY
            delivery->peer = peer.pid;
            delivery->report("connected");
#endif
        }
    }
};

extern "C" void key_connect(QObject *, const QString &, QIODevice::OpenMode) asm(LOCAL_CONNECT);
extern "C" void key_connect(QObject *socket, const QString &path, QIODevice::OpenMode mode) {
    LocalConnect original = reinterpret_cast<LocalConnect>(dlsym(RTLD_NEXT, LOCAL_CONNECT));
    if (!original)
        abort();
    original(socket, path, mode);
    if (path == QLatin1String("/tmp/qmkeyd") && socket->parent() &&
        socket->parent()->inherits("MeeGo::QmKeysPrivate"))
        new Subscription(socket, path, mode, original);
}
