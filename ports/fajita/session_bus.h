/* Read-only queries against already resolved unique owners. In particular
 * the Telepathy client must not be activated by its own test. */
#include <dbus/dbus.h>
#include <QDBusArgument>
#include <QDBusVariant>
#include <QElapsedTimer>
#include <QFileInfo>

static const char playback[] = "org.maemo.Playback.Manager";
static const char contacts[] = "com.nokia.contactsd";
static const char observer[] = "org.freedesktop.Telepathy.Client.CommHistory";
static const char observerPath[] = "/org/freedesktop/Telepathy/Client/CommHistory";

struct SessionState {
    int mute, imports, recover;
    unsigned text, media;
};

static bool contact_cache(const char *name, bool data) {
    QFileInfo file(QString::fromLatin1(name));
    return !file.isSymLink() && file.isFile() && file.ownerId() == 1000 && (file.size() > 0) == data;
}

/* Group jobs start together after Home. The first Qt Contacts fetch
 * and the collector registration can finish after name acquisition. */
static bool session_ready(QDBusConnectionInterface *bus) {
    QElapsedTimer deadline;
    deadline.start();
    do {
        if (contact_cache("/home/user/.cache/contactsd/calendar.stamp", false) &&
            contact_cache("/home/user/.cache/contactsd/queries", true) &&
            bus->isServiceRegistered(QLatin1String(observer)).value() &&
            bus->isServiceRegistered(QLatin1String(playback)).value() &&
            bus->isServiceRegistered(QLatin1String("org.freedesktop.Tracker1.Miner.Userguides")).value())
            return true;
        usleep(20000);
    } while (deadline.elapsed() < 2500);
    return false;
}

/* GetMute returns an empty method reply and broadcasts the Boolean
 * separately. Listen on a private connection before making the request. */
static int playback_mute(QDBusConnection bus, const QString &owner) {
    DBusConnection *listener = dbus_bus_get_private(DBUS_BUS_SESSION, NULL);
    if (!listener)
        return -1;
    dbus_connection_set_exit_on_disconnect(listener, false);
    const char path[] = "/org/maemo/Playback/Manager";
    QByteArray sender = owner.toLatin1();
    QByteArray rule = "type='signal',interface='org.maemo.Playback.Manager',member='Mute',sender='" + sender + "'";
    DBusError error;
    dbus_error_init(&error);
    dbus_bus_add_match(listener, rule.constData(), &error);
    int mute = -1;
    if (!dbus_error_is_set(&error)) {
        QDBusMessage call = QDBusMessage::createMethodCall(owner, QLatin1String(path),
            QLatin1String(playback), QLatin1String("GetMute"));
        QDBusMessage reply = bus.call(call, QDBus::Block, 800);
        QElapsedTimer timer;
        timer.start();
        while (reply.type() == QDBusMessage::ReplyMessage && reply.service() == owner && reply.arguments().isEmpty() &&
               mute < 0 && timer.elapsed() < 800 && dbus_connection_read_write(listener, 20)) {
            DBusMessage *signal = dbus_connection_pop_message(listener);
            if (!signal)
                continue;
            dbus_bool_t value;
            if (dbus_message_is_signal(signal, playback, "Mute") &&
                dbus_message_has_sender(signal, sender.constData()) && dbus_message_has_path(signal, path) &&
                dbus_message_has_signature(signal, "b") &&
                dbus_message_get_args(signal, NULL, DBUS_TYPE_BOOLEAN, &value, DBUS_TYPE_INVALID))
                mute = int(value);
            dbus_message_unref(signal);
        }
    }
    dbus_error_free(&error);
    dbus_connection_close(listener);
    dbus_connection_unref(listener);
    return mute;
}

static QVariant observer_property(QDBusConnection bus, const QString &owner, const char *name) {
    QDBusMessage get = QDBusMessage::createMethodCall(owner, QLatin1String(observerPath),
        QLatin1String("org.freedesktop.DBus.Properties"), QLatin1String("Get"));
    get << QString::fromLatin1("org.freedesktop.Telepathy.Client.Observer") << QString::fromLatin1(name);
    QDBusReply<QDBusVariant> reply = bus.call(get, QDBus::Block, 800);
    return reply.isValid() ? reply.value().variant() : QVariant();
}

/* CommHistory.client advertises five filters. The PR1.3 executable
 * registers four. Compare sets of handle types, independent of order. */
static bool channel_filters(QDBusConnection bus, const QString &owner, SessionState &state) {
    QVariant recover = observer_property(bus, owner, "Recover");
    QVariant value = observer_property(bus, owner, "ObserverChannelFilter");
    if (recover.type() != QVariant::Bool || value.userType() != qMetaTypeId<QDBusArgument>())
        return false;
    state.recover = int(recover.toBool());
    const QDBusArgument filters = value.value<QDBusArgument>();
    if (filters.currentSignature() != QLatin1String("aa{sv}"))
        return false;
    filters.beginArray();
    while (!filters.atEnd()) {
        QVariantMap row;
        filters >> row;
        QVariant handle = row.value(QLatin1String("org.freedesktop.Telepathy.Channel.TargetHandleType"));
        QString type = row.value(QLatin1String("org.freedesktop.Telepathy.Channel.ChannelType")).toString();
        unsigned *mask = type == QLatin1String("org.freedesktop.Telepathy.Channel.Type.Text") ? &state.text :
                         type == QLatin1String("org.freedesktop.Telepathy.Channel.Type.StreamedMedia") ? &state.media : NULL;
        if (!mask || row.size() != 2 || handle.type() != QVariant::UInt || handle.toUInt() > 2 ||
            (*mask & (1u << handle.toUInt())))
            return false;
        *mask |= 1u << handle.toUInt();
    }
    filters.endArray();
    return state.recover && state.text == 7 && state.media == 2;
}
