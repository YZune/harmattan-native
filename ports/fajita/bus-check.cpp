/* One-shot ARM32 observer. Use the same Qt 4 connections as retail clients.
 * Address the miner by its unique name so a probe cannot activate it. */
#include <QCoreApplication>
#include <QDBusConnectionInterface>
#include <QDBusReply>
#include <stdio.h>
#include <unistd.h>
#include "session_bus.h"

static SessionState state = {-1, -1, -1, 0, 0};

static bool owners(QDBusConnection connection, QDBusConnectionInterface *other,
                   const char *side, const char *const *names) {
    QDBusConnectionInterface *bus = connection.interface();
    bool good = true;
    for (; *names; ++names) {
        const QString name = QLatin1String(*names);
        QDBusReply<QString> owner = bus->serviceOwner(name);
        QDBusReply<bool> shadow = other->isServiceRegistered(name);
        uint pid = 0;
        if (owner.isValid() && owner.value().startsWith(QLatin1Char(':'))) {
            QDBusReply<uint> id = bus->servicePid(owner.value());
            QDBusReply<uint> uid = bus->serviceUid(owner.value());
            if (name == QLatin1String(playback))
                state.mute = playback_mute(connection, owner.value());
            if (name == QLatin1String(contacts)) {
                QDBusMessage query = QDBusMessage::createMethodCall(owner.value(), QLatin1String("/"),
                    QLatin1String("com.nokia.contacts.importprogress"), QLatin1String("hasActiveImports"));
                QDBusReply<QStringList> reply = connection.call(query, QDBus::Block, 800);
                if (reply.isValid())
                    state.imports = reply.value().size();
            }
            if (name == QLatin1String(observer))
                good &= channel_filters(connection, owner.value(), state);
            if (name == QLatin1String("com.nokia.mce")) {
                QDBusMessage query = QDBusMessage::createMethodCall(owner.value(),
                    QLatin1String("/com/nokia/mce/request"), QLatin1String("com.nokia.mce.request"),
                    QLatin1String("get_psm_state"));
                QDBusReply<bool> reply = connection.call(query, QDBus::Block, 1500);
                good &= reply.isValid();
                if (reply.isValid())
                    printf("MCE psm=%d\n", int(reply.value()));
            }
            if (name == QLatin1String("org.freedesktop.Tracker1.Miner.Files")) {
                QDBusMessage query = QDBusMessage::createMethodCall(owner.value(),
                    QLatin1String("/org/freedesktop/Tracker1/Miner/Files"),
                    QLatin1String("org.freedesktop.Tracker1.Miner"), QLatin1String("GetStatus"));
                QDBusReply<QString> reply = connection.call(query, QDBus::Block, 2000);
                good &= reply.isValid() && !reply.value().isEmpty();
            }
            uint expected = name == QLatin1String("org.pulseaudio.Server") ? 1002 : 1000;
            if (id.isValid() && uid.isValid() && uid.value() == expected &&
                bus->serviceOwner(name).value() == owner.value())
                pid = id.value();
        }
        printf("BUS %s %s pid=%u other=%d\n", side, *names, pid,
               shadow.isValid() ? int(shadow.value()) : -1);
        good &= pid > 1 && shadow.isValid() && !shadow.value();
    }
    return good;
}

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    if (argc != 1 || getuid() != 1000)
        return 1;
    QDBusConnection system = QDBusConnection::systemBus();
    QDBusConnection session = QDBusConnection::sessionBus();
    if (!system.interface() || !session.interface())
        return 2;
    QDBusReply<QString> a = system.interface()->call(QLatin1String("GetId"));
    QDBusReply<QString> b = session.interface()->call(QLatin1String("GetId"));
    if (!a.isValid() || !b.isValid() || a.value().size() != 32 || b.value().size() != 32 ||
        a.value() == b.value())
        return 3;
    puts("BUSES distinct=1");
    const char *const services[] = {
        "org.gnome.GConf", "com.nokia.dsme", "com.nokia.mce", "com.nokia.time",
        "com.nokia.system_ui", "org.freedesktop.ohm", "org.maemo.resource.manager",
        "com.nokia.policy.pcfd", "com.nokia.SensorService", "com.nokia.bme",
        "org.pulseaudio.Server",
#ifdef WITH_FEEDBACK
        "com.nokia.NonGraphicFeedback1", "com.nokia.NonGraphicFeedback1.Backend",
#endif
        NULL
    };
    const char *const clients[] = {
        "com.nokia.MServiceFw", "org.freedesktop.Tracker1", "org.freedesktop.Tracker1.Miner.Files",
        "org.freedesktop.Tracker1.Miner.Files.Index", "org.freedesktop.Tracker1.Miner.Applications",
        "org.freedesktop.Tracker1.Miner.Userguides", "com.nokia.systemui.ScreenLock",
        "org.maemo.mcompositor.context", "org.freedesktop.ohm_session_agent", playback, contacts,
        "com.nokia.CommHistory", observer, "com.nokia.FeedEngine", NULL
    };
    bool ok = owners(system, session.interface(), "system", services);
    bool ready = session_ready(session.interface());
    ok &= owners(session, system.interface(), "session", clients);
    printf("XSESSION ready=%d mute=%d imports=%d recover=%d text=%u media=%u\n",
           int(ready), state.mute, state.imports, state.recover, state.text, state.media);
    return ok && ready && state.mute >= 0 && state.imports == 0 ? 0 : 4;
}
