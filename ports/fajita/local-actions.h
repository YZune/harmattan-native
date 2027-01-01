/* Qt 4 and CommHistory ABI for the local_actions build of history-check.
 * The Rust caller owns the sequence, admissible defaults and evidence. */
#include <fcntl.h>
#include <stdio.h>

struct LocalSession {
    DBusConnection *listener;
    DBusConnection *updates;
    QByteArray reader;
    QContactManager book;
    QContact card;
    EventModel events;
    GroupModel groups;
    Group group;
    explicit LocalSession(DBusConnection *bus) :
        listener(bus), updates(NULL), book("tracker"), events(NULL), groups(NULL) {}
    ~LocalSession() {
        if (updates) {
            dbus_connection_close(updates);
            dbus_connection_unref(updates);
        }
    }
};

extern "C" {
bool local_empty() {
    return empty() && count(contactNumber(), 0);
}

int local_save(LocalSession *session, const char *name) {
    return session->book.managerName() == "tracker" && save(session->book, session->card, name)
           ? int(session->card.localId()) : 0;
}

bool local_remove(LocalSession *session, int id) {
    return session->book.removeContact(id) && count(contactNumber(), 0) &&
        count(QString("?m a nco:PersonContact . FILTER (tracker:id(?m) = %1)").arg(id), 0);
}

bool local_subscribe(LocalSession *session) {
    session->groups.enableContactChanges(false);
    return session->groups.getGroups(QString(), QString());
}

int local_group(LocalSession *session) {
    Group &group = session->group;
    group.setLocalUid(localUid);
    group.setRemoteUids(QStringList() << number);
    return session->groups.addGroup(group) && notified(session->listener, "groupsAdded", group.id())
           ? group.id() : 0;
}

int local_append(LocalSession *session, int group, const char *body, unsigned offset, bool read) {
    Event event;
    return append(session->listener, session->events, event, group, body, offset, read) ? event.id() : 0;
}

bool local_summary(LocalSession *session, int group, int last, int total, int unread) {
    return summary(session->groups, group, last, total, unread);
}

bool local_message(int group, int id, bool read) {
    return count(QString("?m a nmo:SMSMessage ; nmo:isSent false ; nmo:isRead %1 ; "
                         "nmo:communicationChannel <conversation:%2> . FILTER (?m = <message:%3>)")
                 .arg(read ? "true" : "false").arg(group).arg(id), 1);
}

bool local_delete(LocalSession *session, int id) {
    return session->groups.deleteGroups(QList<int>() << id, true) &&
           notified(session->listener, "groupsDeleted", id);
}

// A missing name is different from a failed bus query. Never auto-start it.
static int local_pid(QDBusConnectionInterface *bus, const QString &name) {
    const QDBusReply<uint> pid = bus->servicePid(name);
    return pid.isValid() && pid.value() > 1 ? int(pid.value()) : -1;
}

int local_owner(const char *name) {
    QDBusConnectionInterface *bus = QDBusConnection::sessionBus().interface();
    if (!bus)
        return -1;
    QDBusReply<bool> registered = bus->isServiceRegistered(name);
    if (!registered.isValid() || !registered.value())
        return registered.isValid() ? 0 : -1;
    return local_pid(bus, name);
}

// Arm a separate match after the fixture is committed. The connection
// consuming eventsAdded and groupsDeleted never drains this queue.
int local_watch(LocalSession *session, const char *name) {
    QDBusConnectionInterface *bus = QDBusConnection::sessionBus().interface();
    if (!bus || session->updates)
        return -1;
    const QDBusReply<QString> owner = bus->serviceOwner(name);
    if (!owner.isValid() || !owner.value().startsWith(':'))
        return -1;
    session->reader = owner.value().toLatin1();
    session->updates = dbus_bus_get_private(DBUS_BUS_SESSION, NULL);
    if (!session->updates)
        return -1;
    dbus_connection_set_exit_on_disconnect(session->updates, false);
    QByteArray match("type='signal',interface='com.nokia.commhistory',path='/CommHistoryModel',sender='");
    match += session->reader;
    match += '\'';
    DBusError error;
    dbus_error_init(&error);
    dbus_bus_add_match(session->updates, match.constData(), &error);
    bool ok = !dbus_error_is_set(&error);
    dbus_error_free(&error);
    return ok ? local_pid(bus, owner.value()) : -1;
}

int local_signal(LocalSession *session, int group, int timeout) {
    QCoreApplication::processEvents();
    if (!dbus_connection_read_write(session->updates, timeout))
        return -1;
    DBusMessage *message = dbus_connection_pop_message(session->updates);
    if (!message)
        return 0;
    int kind = 0;
    if (dbus_message_has_path(message, path) && dbus_message_has_sender(message, session->reader.constData())) {
        if (dbus_message_is_signal(message, interface, "groupsUpdated"))
            kind = 1;
        else if (dbus_message_is_signal(message, interface, "groupsUpdatedFull"))
            kind = 2;
        if (kind && !payload(message, group, 0, kind == 1))
            kind = -2;
    }
    dbus_message_unref(message);
    return kind;
}

int local_sender(LocalSession *session) {
    QDBusConnectionInterface *bus = QDBusConnection::sessionBus().interface();
    return bus ? local_pid(bus, QString::fromLatin1(session->reader.constData())) : -1;
}

int local_sender_uid(LocalSession *session) {
    QDBusConnectionInterface *bus = QDBusConnection::sessionBus().interface();
    if (!bus)
        return -1;
    const QDBusReply<uint> uid = bus->serviceUid(QString::fromLatin1(session->reader.constData()));
    return uid.isValid() ? int(uid.value()) : -1;
}

bool local_wait(const char *marker, int timeout) {
    return captured(marker, timeout);
}

bool local_tool(const char *mode, const char *command, const char *format, int event, const char *expected) {
    QProcess task;
    const QString value = QString(format).arg(event ? QString::number(event) : QString(number));
    task.start("/usr/bin/lca-tool", QStringList() << mode << command << value);
    return task.waitForFinished(6000) && task.exitStatus() == QProcess::NormalExit && !task.exitCode() &&
           (!expected || task.readAllStandardOutput().trimmed() == expected);
}

bool local_trace(const char *format, int a, int b, int c, int d) {
    char line[128];
    int n = snprintf(line, sizeof line, format, a, b, c, d);
    if (n <= 0 || n >= int(sizeof line))
        return false;
    int fd = open("/tmp/boost-check", O_WRONLY | O_APPEND | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0)
        return false;
    ssize_t written = write(fd, line, n);
    return !close(fd) && written == n;
}

int local_replay(LocalSession *);
}

static int replay(DBusConnection *listener) {
    LocalSession session(listener);
    return local_replay(&session);
}
