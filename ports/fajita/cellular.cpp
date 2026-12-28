// SPDX-License-Identifier: GPL-2.0-or-later
// ARM32 ABI bindings for the PR1.3 libraries. No cellular policy or events here.
#include <QCoreApplication>
#include <QDBusConnectionInterface>
#include <QDBusReply>
#include <QMetaEnum>
#include <contextsubscriber/contextproperty.h>
#include <dbus/dbus.h>

// The SDK header subset omits libcellular-qt. The pinned ARM32 classes
// each contain QObject and one opaque private pointer at byte offset 8.
// All constructors, destructors, getters and Qt metadata come from PR1.3.
namespace Cellular {
class NetworkRegistration : public QObject {
    void *d;
public:
    static const QMetaObject staticMetaObject;
    explicit NetworkRegistration(QObject *);
    virtual ~NetworkRegistration();
    int status() const;
};
class SignalStrength : public QObject {
    void *d;
public:
    // The zero-option constructor reads once. Bit 0 subscribes to
    // SignalBarsChanged without requesting percent or dBm notifications.
    enum Option { Bars = 1 };
    SignalStrength(QFlags<Option>, QObject *);
    virtual ~SignalStrength();
    int bars() const;
};
namespace SIM {
class SIMStatus : public QObject {
    void *d;
public:
    static const QMetaObject staticMetaObject;
    explicit SIMStatus(QObject *);
    virtual ~SIMStatus();
    void status();
};
}
}
typedef char ArmDbusLayout[sizeof(DBusMessageIter) == 56 && __alignof__(DBusMessageIter) == 4 ? 1 : -1];
typedef char ArmQtLayout[sizeof(QObject) == 8 && sizeof(Cellular::NetworkRegistration) == 12 &&
                         sizeof(Cellular::SignalStrength) == 12 && sizeof(Cellular::SIM::SIMStatus) == 12 ? 1 : -1];

// As in Qt 4's signal spy, receive the first integer argument directly
// through the meta-object ABI without adding a generated QObject to the image.
class SimObserver : public QObject {
public:
    Cellular::SIM::SIMStatus sim;
    Cellular::NetworkRegistration registration;
    Cellular::SignalStrength signal;
    int changed, complete, error;

    SimObserver() : sim(0), registration(0), signal(Cellular::SignalStrength::Bars, 0),
                    changed(-1), complete(-1), error(-1) {}
    bool bind(const char *name, int offset) {
        int index = Cellular::SIM::SIMStatus::staticMetaObject.indexOfSignal(name);
        return index >= 0 && QMetaObject::connect(&sim, index, this,
            QObject::staticMetaObject.methodCount() + offset, Qt::DirectConnection, 0);
    }
    virtual int qt_metacall(QMetaObject::Call call, int id, void **args) {
        id = QObject::qt_metacall(call, id, args);
        if (id < 0 || call != QMetaObject::InvokeMetaMethod)
            return id;
        if (id == 0)
            memcpy(&changed, args[1], sizeof changed);
        if (id == 1) {
            memcpy(&complete, args[1], sizeof complete);
            memcpy(&error, args[2], sizeof error);
        }
        return id - 2;
    }
};

extern "C" {
int cellular_main(const char *);
#ifdef WCN739_MOBILE
int mobile_hook(int, char **);
#endif
void cellular_events() { QCoreApplication::processEvents(); }

SimObserver *cellular_open() {
    SimObserver *client = new SimObserver;
    if (client->bind("statusChanged(SIMStatus::Status)", 0) &&
        client->bind("statusComplete(SIMStatus::Status,SIMError)", 1))
        return client;
    delete client;
    return 0;
}
void cellular_close(SimObserver *client) { delete client; }
void cellular_query(SimObserver *client) {
    client->complete = client->error = -1;
    client->sim.status();
}
bool cellular_read(SimObserver *client, int *values, const char *status) {
    const QMetaObject &meta = Cellular::NetworkRegistration::staticMetaObject;
    const QMetaEnum statuses = meta.enumerator(meta.indexOfEnumerator("Status"));
    values[0] = client->changed;
    values[1] = client->complete;
    values[2] = client->error;
    values[3] = client->registration.status();
    values[4] = statuses.keyToValue(status);
    values[5] = client->signal.bars();
    // Qt 4 also returns -1 on lookup failure. UnknownStatus itself is -1.
    const char *key = statuses.valueToKey(values[4]);
    return key && !strcmp(key, status);
}

ContextProperty *cellular_subscribe(const char *key) {
    ContextProperty *p = new ContextProperty(QString::fromLatin1(key));
    p->subscribe();
    return p;
}
void cellular_unsubscribe(ContextProperty *p) { delete p; }

struct Field {
    const char *name;
    int kind;
    const char *text;
    int number;
};

static bool matches(const QVariant &v, const Field *field) {
    switch (field->kind) {
    case DBUS_TYPE_STRING: return v.type() == QVariant::String && v.toString() == QLatin1String(field->text);
    case DBUS_TYPE_INT32: return v.type() == QVariant::Int && v.toInt() == field->number;
    case DBUS_TYPE_BOOLEAN: return v.type() == QVariant::Bool && v.toBool() == bool(field->number);
    default: return !v.isValid();
    }
}

bool cellular_value(ContextProperty *p, const Field *field) {
    return matches(p->value(), field);
}

unsigned cellular_sender_pid(const char *unique) {
    QDBusConnectionInterface *bus = QDBusConnection::systemBus().interface();
    if (!bus || !unique || unique[0] != ':')
        return 0;
    const QDBusReply<uint> pid = bus->servicePid(QString::fromLatin1(unique));
    return pid.isValid() ? pid.value() : 0;
}

// Preserve the unique connection across calls. Return only the pid/uid and
// opaque bus owner, never method arguments or device data.
bool cellular_owner(const char *service, unsigned *pid, unsigned *uid, char *name, size_t capacity) {
    QDBusConnectionInterface *bus = QDBusConnection::systemBus().interface();
    QDBusConnectionInterface *other = QDBusConnection::sessionBus().interface();
    if (!bus || !other)
        return false;
    const QString s = QString::fromLatin1(service);
    const QDBusReply<bool> session = other->isServiceRegistered(s);
    const QDBusReply<QString> owner = bus->serviceOwner(s);
    if (!session.isValid() || session.value() || !owner.isValid())
        return false;
    const QByteArray address = owner.value().toLatin1();
    const QDBusReply<uint> process = bus->servicePid(owner.value());
    const QDBusReply<uint> user = bus->serviceUid(owner.value());
    if (!process.isValid() || !user.isValid() || !address.startsWith(':') || size_t(address.size()) >= capacity)
        return false;
    *pid = process.value();
    *uid = user.value();
    memcpy(name, address.constData(), address.size()+1);
    return true;
}
}

int main(int argc, char **argv) {
#ifdef WCN739_MOBILE
    int result = mobile_hook(argc, argv);
    if (result >= 0)
        return result;
#endif
    QCoreApplication app(argc, argv);
    return argc == 2 ? cellular_main(argv[1]) : 1;
}
