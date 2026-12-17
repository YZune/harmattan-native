/* RAM replay only. Use the original command-line client to add one
 * offline item, and independently observe Reader's changes in Tracker. */
#include <QCoreApplication>
#include <QElapsedTimer>
#include <QProcessEnvironment>
#include <QTemporaryFile>
#include <QDBusConnectionInterface>
#include <QDBusReply>
#include <QProcess>
#include <stdio.h>
#include <unistd.h>

static bool execute(const char *path, const QStringList &args, QByteArray &out) {
    QProcess child;
    // The utility serializes its local clock with a UTC suffix. Supply
    // UTC to the writer alone so Reader displays the real local time.
    if (!strcmp(path, "/usr/bin/feed-utility")) {
        QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
        env.insert("TZ", "UTC");
        child.setProcessEnvironment(env);
    }
    child.start(QLatin1String(path), args);
    if (!child.waitForFinished(1800) || child.exitStatus() != QProcess::NormalExit || child.exitCode())
        return false;
    out = child.readAllStandardOutput().trimmed();
    return true;
}

static QByteArray query(const QByteArray &pattern) {
    QByteArray out;
    if (!execute("/usr/bin/tracker-sparql", QStringList() << "--query" << QString::fromLatin1(pattern), out))
        return QByteArray();
    int first = out.indexOf('\n');
    return first > 0 ? out.mid(first+1).trimmed() : QByteArray();
}

static QByteArray channels() {
    return query("SELECT nie:title(?c) ?link { ?c a mfo:FeedChannel ; nie:links ?link } "
                 "ORDER BY nie:title(?c)").simplified();
}

static QDBusMessage request(const char *method) {
    return QDBusMessage::createMethodCall("com.nokia.FeedEngine", "/", "com.nokia.FeedEngine",
                                          QLatin1String(method));
}

// FeedEngine owns subscription changes. Only remove the new Tracker
// resource for this private file. No Internet connection is involved.
static bool subscription(QDBusConnection &bus, const QByteArray &defaults) {
    QTemporaryFile source("/tmp/feeds-XXXXXX.xml");
    QByteArray rss("<rss version=\"2.0\"><channel><title>Offline</title>"
                   "<link>https://example.invalid/</link><description>Offline</description></channel></rss>");
    if (!source.open() || source.write(rss) != rss.size() || !source.flush())
        return false;
    QString link = "file://" + source.fileName();
    QDBusMessage add = request("subscribe");
    add << QVariant(QStringList() << link) << QString("rssatom");
    if (bus.call(add, QDBus::Block, 1000).type() != QDBusMessage::ReplyMessage)
        return false;
    QByteArray find = "SELECT ?c { ?c a mfo:FeedChannel ; nie:links <" + link.toLatin1() + "> }";
    QByteArray id;
    QElapsedTimer timer;
    timer.start();
    do {
        usleep(80000);
        id = query(find);
    } while (id.size() != 45 && timer.elapsed() < 1500);
    if (id.size() != 45 || !id.startsWith("urn:uuid:") || query("SELECT COUNT(?c) { ?c a mfo:FeedChannel }") != "3")
        return false;
    QDBusMessage remove = request("unsubscribe");
    remove << QString::fromLatin1(id);
    if (bus.call(remove, QDBus::Block, 1000).type() != QDBusMessage::ReplyMessage)
        return false;
    timer.restart();
    do {
        usleep(80000);
        if (channels() == defaults && query("SELECT COUNT(?c) { ?c a mfo:FeedChannel }") == "2")
            return true;
    } while (timer.elapsed() < 1500);
    return false;
}

static unsigned owner(QDBusConnectionInterface *bus, const char *service) {
    QDBusReply<uint> pid = bus->servicePid(QLatin1String(service));
    return pid.isValid() ? pid.value() : 0;
}

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    if (getuid() != 1000 || argc != 2 || (strcmp(argv[1], "prepare") && strcmp(argv[1], "read")))
        return 1;
    bool prepare = !strcmp(argv[1], "prepare");
    QDBusConnection bus = QDBusConnection::sessionBus();
    if (!bus.isConnected())
        return 2;
    unsigned reader = owner(bus.interface(), "com.nokia.FeedReader");
    unsigned engine = owner(bus.interface(), "com.nokia.FeedEngine");
    unsigned store = owner(bus.interface(), "org.freedesktop.Tracker1");
    QDBusReply<int> status = bus.call(request("state"), QDBus::Block, 1000);
    if (reader < 2 || engine < 2 || store < 2 || !status.isValid() || status.value() != 0)
        return 3;
    QByteArray defaults = channels();
    if (defaults != "Nokia Conversations, http://conversations.nokia.com/feed/ "
                    "Reuters: Top News, http://mobile.reuters.com/reuters/rss/TOP.xml")
        return 4;
    QByteArray channel = query("SELECT ?c { ?c a mfo:FeedChannel ; nie:title 'Nokia Conversations' }");
    if (channel.size() != 45 || !channel.startsWith("urn:uuid:"))
        return 5;
    if (prepare) {
        if (query("SELECT COUNT(?m) { ?m a mfo:FeedMessage }") != "0")
            return 6;
        QByteArray ignored;
        if (!execute("/usr/bin/feed-utility", QStringList() << "message" << "insert"
                     << ("channel-uri:" + QString::fromLatin1(channel)) << "link:https://example.invalid/one"
                     << "title:Reading offline" << "description:This article is stored on this phone."
                     << "type:rssatom", ignored))
            return 7;
    }
    QByteArray item = query("SELECT tracker:id(?m) nmo:isRead(?m) { ?m a mfo:FeedMessage ; "
                            "nie:links <https://example.invalid/one> ; nie:title 'Reading offline' ; "
                            "nie:description 'This article is stored on this phone.' ; nie:isLogicalPartOf ?c . "
                            "?c a mfo:FeedChannel ; nie:title 'Nokia Conversations' }");
    QList<QByteArray> values = item.split(',');
    if (values.size() != 2 || !values[0].toUInt())
        return 8;
    // Query the typed value directly. tracker-sparql's text rendering of
    // booleans is not part of the feed API.
    if (prepare ? values[1].trimmed() != "(null)" :
        query("SELECT tracker:id(?m) { ?m a mfo:FeedMessage ; nmo:isRead true }") != values[0])
        return 9;
    if (!prepare) {
        if (!subscription(bus, defaults) || owner(bus.interface(), "com.nokia.FeedEngine") != engine)
            return 10;
        printf("FEEDS subscriptions=2,3,2 engine=%u\n", engine);
    }
    printf("FEEDS stage=%s reader=%u engine=%u store=%u defaults=2 item=%u read=%d\n",
           argv[1], reader, engine, store, values[0].toUInt(), !prepare);
    return 0;
}
