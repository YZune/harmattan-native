/* Offline history and local_actions replays. Original Qt Contacts and CommHistory models
 * in the session tmpfs. No channel, account or send request. */
#include <QCoreApplication>
#include <QDBusConnection>
#include <QDBusConnectionInterface>
#include <QElapsedTimer>
#include <QProcess>
#include <dbus/dbus.h>
#include <qcontactmanager.h>
#include <stdlib.h>
#include <sys/vfs.h>
#include <string.h>
#include <unistd.h>
#include "commhistory.h"

using namespace CommHistory;
using namespace QtMobility;

/* The retail model uses this string as the local UID of a phone record. */
static const char localUid[] = "/org/freedesktop/Telepathy/Account/ring/tel/ring";
static const char number[] = "2025550146";
static const char path[] = "/CommHistoryModel";
static const char interface[] = "com.nokia.commhistory";

/* A second bus connection receives the stock queued notifications. Only
 * accept the library's unique sender and the ID it just allocated. */
static bool payload(DBusMessage *message, int id, int type, bool idsOnly = false) {
    DBusMessageIter arg, array, item;
    if (id <= 0 || !dbus_message_iter_init(message, &arg))
        return false;
    int actual;
    if (!strcmp(dbus_message_get_member(message), "eventDeleted"))
        return dbus_message_get_args(message, NULL, DBUS_TYPE_INT32, &actual, DBUS_TYPE_INVALID) && actual == id;
    if (dbus_message_iter_get_arg_type(&arg) != DBUS_TYPE_ARRAY)
        return false;
    dbus_message_iter_recurse(&arg, &array);
    if (idsOnly || !strcmp(dbus_message_get_member(message), "groupsDeleted")) {
        if (dbus_message_iter_get_arg_type(&array) != DBUS_TYPE_INT32)
            return false;
        dbus_message_iter_get_basic(&array, &actual);
        return actual == id && !dbus_message_iter_next(&array) && !dbus_message_iter_next(&arg);
    }
    if (dbus_message_iter_get_arg_type(&array) != DBUS_TYPE_STRUCT)
        return false;
    dbus_message_iter_recurse(&array, &item);
    if (dbus_message_iter_get_arg_type(&item) != DBUS_TYPE_INT32)
        return false;
    dbus_message_iter_get_basic(&item, &actual);
    if (actual != id)
        return false;
    if (type) {
        if (!dbus_message_iter_next(&item) || dbus_message_iter_get_arg_type(&item) != DBUS_TYPE_INT32)
            return false;
        dbus_message_iter_get_basic(&item, &actual);
        if (actual != type)
            return false;
    }
    return !dbus_message_iter_next(&array) && !dbus_message_iter_next(&arg);
}

static bool notified(DBusConnection *listener, const char *member, int id, int type = 0,
                     QByteArray sender = QDBusConnection::sessionBus().baseService().toLatin1()) {
    if (!sender.startsWith(':'))
        return false;
    QElapsedTimer timer;
    timer.start();
    while (timer.elapsed() < 2000) {
        QCoreApplication::processEvents();
        if (!dbus_connection_read_write(listener, 10))
            break;
        DBusMessage *message;
        while ((message = dbus_connection_pop_message(listener))) {
            bool match = dbus_message_is_signal(message, interface, member) &&
                         dbus_message_has_path(message, path) &&
                         dbus_message_has_sender(message, sender.constData());
            bool valid = match && payload(message, id, type);
            dbus_message_unref(message);
            if (match)
                return valid;
        }
    }
    return false;
}

/* Read through the installed Tracker tool in a different process. A failed
 * query, missing row or invalid count must never pass as an empty store. */
static bool count(const QString &pattern, int expected) {
    QProcess task;
    task.start("/usr/bin/tracker-sparql", QStringList() << "--query"
               << "SELECT COUNT(?m) WHERE { " + pattern + " }");
    if (!task.waitForFinished(2000) || task.exitStatus() != QProcess::NormalExit || task.exitCode())
        return false;
    QByteArray result = task.readAllStandardOutput().trimmed();
    return result.split('\n').last().trimmed() == QByteArray::number(expected);
}

static bool empty() {
    return count("{ ?m a nmo:Call } UNION { ?m a nmo:SMSMessage } UNION "
                 "{ GRAPH <commhistory:call-channels> { ?m a nmo:CommunicationChannel } } UNION "
                 "{ GRAPH <commhistory:message-channels> { ?m a nmo:CommunicationChannel } }", 0);
}

/* xbridge publishes each marker once, after a successful readback. Keep
 * processing Qt events while the unmodified application redraws. */
static bool captured(const char *marker, int timeout = 12000) {
    QElapsedTimer timer;
    timer.start();
    while (access(marker, F_OK)) {
        if (timer.elapsed() >= timeout)
            return false;
        QCoreApplication::processEvents();
        usleep(20000);
    }
    return true;
}

static bool append(DBusConnection *listener, EventModel &model, Event &event,
                   int group = 0, const char *body = NULL, unsigned offset = 0, bool read = true) {
    const Event::EventType type = group ? Event::SMS : Event::Call;
    const QDateTime stamp = QDateTime::fromTime_t(1357041600 + offset).toUTC();
    event.setType(type);
    event.setDirection(Event::Inbound);
    event.setLocalUid(localUid);
    event.setRemoteUid(number);
    event.setStartTime(stamp);
    event.setEndTime(stamp);
    event.setIsRead(read);
    if (group) {
        event.setGroupId(group);
        event.setFreeText(body);
    } else {
        event.setIsMissedCall(false);
    }
    if (!model.addEvent(event, false) || !notified(listener, "eventsAdded", event.id(), type))
        return false;
    QString query = QString("?m nmo:isRead %1 ; nmo:isSent false ; nmo:communicationChannel ?c . ")
                    .arg(read ? "true" : "false");
    if (group)
        query += QString("?m a nmo:SMSMessage ; nie:plainTextContent \"%1\" . "
                         "GRAPH <commhistory:message-channels> { ?c a nmo:CommunicationChannel } "
                         "FILTER (?c = <conversation:%2>) ").arg(body).arg(group);
    else
        query += "?m a nmo:Call ; nmo:isAnswered true . "
                 "GRAPH <commhistory:call-channels> { ?c a nmo:CommunicationChannel } ";
    return count(query + QString("FILTER (?m = <message:%1>)").arg(event.id()), 1);
}

static QString contactNumber() {
    return QString("?m a nco:PersonContact ; nco:hasAffiliation [ nco:hasPhoneNumber "
                   "[ nco:phoneNumber \"%1\" ] ] . ").arg(number);
}

/* Use the original engine to save the same detail on the same card.
 * saveContact alone can return success with ID zero on an unusable store. */
static bool save(QContactManager &book, QContact &card, const char *name) {
    QContactLocalId id = card.localId();
    QContactDetail given = id ? card.detail("Name") : QContactDetail("Name");
    if (!id) {
        QContactDetail phone("PhoneNumber");
        if (!phone.setValue("PhoneNumber", number) || !card.saveDetail(&phone))
            return false;
    }
    if (!given.setValue("FirstName", name) || !card.saveDetail(&given) || !book.saveContact(&card) ||
        !card.localId() || (id && card.localId() != id))
        return false;
    return count(contactNumber(), 1) &&
           count(contactNumber() + QString("?m nco:nameGiven \"%1\" . FILTER (tracker:id(?m) = %2)")
                 .arg(name).arg(card.localId()), 1);
}

/* Subscribe once, before the first group. Keep this model alive across
 * Messaging's mark-as-read operation. No refresh or second getGroups. */
static bool summary(GroupModel &groups, int group, int last, int total, int unread) {
    QElapsedTimer timer;
    timer.start();
    while (timer.elapsed() < 1500) {
        QCoreApplication::processEvents();
        if (groups.isReady() && groups.rowCount(QModelIndex()) == (group ? 1 : 0)) {
            if (!group)
                return true;
            const QModelIndex row = reinterpret_cast<QAbstractItemModel *>(&groups)->index(0, 0);
            const Group &item = groups.group(row);
            if (row.isValid() && item.id() == group && item.lastEventId() == last &&
                item.totalMessages() == total && item.unreadMessages() == unread)
                return true;
        }
        usleep(10000);
    }
    return false;
}

#ifdef PROBE_LOCAL_ACTIONS
#include "local-actions.h"
#else
static int replay(DBusConnection *listener) {
    if (!captured("/run/history-recent", 35000) || !empty() || !count(contactNumber(), 0))
        return 3;
    EventModel events(NULL);
    Event call;
    if (!append(listener, events, call))
        return 4;
    QContactManager book("tracker");
    QContact card;
    if (!captured("/run/history-call") || book.managerName() != "tracker" ||
        !save(book, card, "Mira"))
        return 12;
    if (!captured("/run/history-caller") || !save(book, card, "Nova"))
        return 13;
    if (!captured("/run/history-renamed_call") || !events.deleteEvent(call.id()) ||
        !notified(listener, "eventDeleted", call.id()) || !empty())
        return 5;
    if (!captured("/run/history-messages", 22000))
        return 6;
    GroupModel groups(NULL);
    /* Observe counts independently of the clients' address book lookups. */
    groups.enableContactChanges(false);
    if (!groups.getGroups(QString(), QString()) || !summary(groups, 0, 0, 0, 0))
        return 14;
    Group group;
    group.setLocalUid(localUid);
    group.setRemoteUids(QStringList() << number);
    if (!groups.addGroup(group) || !notified(listener, "groupsAdded", group.id()))
        return 7;
    Event first, next, last;
    if (!append(listener, events, first, group.id(), "Harmattan PR1.3"))
        return 8;
    if (!captured("/run/history-sender") || !save(book, card, "Iris"))
        return 15;
    if (!captured("/run/history-renamed_sender") || !book.removeContact(card.localId()) ||
        !count(contactNumber(), 0) || !count(QString("?m a nco:PersonContact . FILTER (tracker:id(?m) = %1)")
                                            .arg(card.localId()), 0))
        return 16;
    if (!captured("/run/history-thread") ||
        !append(listener, events, next, group.id(), "Tracker", 60, false) || next.id() == first.id() ||
        !summary(groups, group.id(), next.id(), 2, 1))
        return 9;
    const QString channel = QString("?m a nmo:SMSMessage ; nmo:communicationChannel <conversation:%1> . ")
                            .arg(group.id());
    QDBusConnectionInterface *bus = QDBusConnection::sessionBus().interface();
    if (!bus)
        return 17;
    const QString reader = bus->serviceOwner("com.nokia.messaging-ui").value();
    const uint pid = bus->servicePid(reader).value();
    if (pid < 2 || reader.isEmpty() || reader == QDBusConnection::sessionBus().baseService() ||
        !captured(QByteArray("/run/history-unread-") + QByteArray::number(pid)) || !count(channel, 2) ||
        !count(channel + QString("?m nmo:isRead false . FILTER (?m = <message:%1>)").arg(next.id()), 1))
        return 17;
    if (!captured("/run/history-opened") ||
        !notified(listener, "groupsUpdatedFull", group.id(), 0, reader.toLatin1()))
        return 18;
    if (!summary(groups, group.id(), next.id(), 2, 0) || !count(channel, 2) ||
        !count(channel + QString("?m nmo:isRead true . FILTER (?m = <message:%1> || ?m = <message:%2>)")
               .arg(first.id()).arg(next.id()), 2))
        return 19;
    if (!captured("/run/history-conversation", 11000) ||
        !append(listener, events, last, group.id(), "CommHistory", 120) ||
        last.id() == first.id() || last.id() == next.id() ||
        !count(channel, 3) || !summary(groups, group.id(), last.id(), 3, 0))
        return 10;
    if (!captured("/run/history-received") || !groups.deleteGroups(QList<int>() << group.id(), true) ||
        !notified(listener, "groupsDeleted", group.id()) || !empty() || !summary(groups, 0, 0, 0, 0))
        return 11;
    return 0;
}
#endif

int main(int argc, char **argv) {
    const long tmpfsMagic = 0x01021994;
    struct statfs home;
    if (argc != 1 || getuid() != 1000 || geteuid() != getuid() || getgid() != 1000 || getegid() != getgid() ||
        getgroups(0, NULL) || statfs("/home/user", &home) || home.f_type != tmpfsMagic)
        return 1;
    if (unsetenv("LD_PRELOAD"))
        return 1;
    alarm(125);
    QCoreApplication app(argc, argv);
    DBusConnection *listener = dbus_bus_get_private(DBUS_BUS_SESSION, NULL);
    if (!listener)
        return 2;
    dbus_connection_set_exit_on_disconnect(listener, false);
    DBusError error;
    dbus_error_init(&error);
    dbus_bus_add_match(listener, "type='signal',interface='com.nokia.commhistory',path='/CommHistoryModel'", &error);
    int result = dbus_error_is_set(&error) ? 2 : replay(listener);
    dbus_error_free(&error);
    dbus_connection_close(listener);
    dbus_connection_unref(listener);
    return result;
}
