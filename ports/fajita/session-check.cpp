/* Desktop replay only. No real input, user records or external accounts.
 * Tracker owns the write path, the calendar is always opened read-only. */
#include <QApplication>
#include <QClipboard>
#include <QCommonStyle>
#include <QElapsedTimer>
#include <QProcess>
#include <sqlite3.h>
#include <string.h>
#include <unistd.h>
#if defined(PR13_OVERLAY) && defined(DESKTOP_CHECK)
#include <QDBusConnection>
#include <QDBusMessage>
#include <errno.h>
#include <stdio.h>
#include <sys/stat.h>
#include "gallery_seed.h"
#endif

static bool transfer(int &argc, char **argv, bool put) {
    QApplication::setStyle(new QCommonStyle);
    QApplication app(argc, argv);
    QClipboard *board = QApplication::clipboard();
    const QString sample = QString::fromLatin1("Harmattan PR1.3 clipboard");
    if (!put) {
        if (board->ownsClipboard() || board->text() != sample)
            return false;
        board->clear();
        return true;
    }
    board->setText(sample);
    if (!board->ownsClipboard())
        return false;
    QElapsedTimer timer;
    timer.start();
    while (board->ownsClipboard() && timer.elapsed() < 2000) {
        app.processEvents();
        usleep(5000);
    }
    return !board->ownsClipboard();
}

static bool tracker(const char *query, QByteArray *answer = NULL) {
    QProcess task;
    QStringList args;
    if (!answer)
        args << QLatin1String("--update");
    args << QLatin1String("--query") << QLatin1String(query);
    task.start(QLatin1String("/usr/bin/tracker-sparql"), args);
    if (!task.waitForFinished(2000) || task.exitStatus() != QProcess::NormalExit || task.exitCode())
        return false;
    if (answer)
        *answer = task.readAllStandardOutput();
    return true;
}

static unsigned number(const char *query) {
    QByteArray answer;
    return tracker(query, &answer) ? answer.trimmed().split('\n').last().trimmed().toUInt() : 0;
}

/* The two replays share one Tracker store. Let the original file miner
 * finish the 30 factory JPEGs before adding and removing a resource. */
#define PHOTO_FIELDS "SELECT COUNT(?photo) WHERE { ?photo a nmm:Photo ; tracker:available true ; " \
                     "nfo:width 480 ; nfo:height 854 ; nie:contentCreated ?date"
enum { PhotoDeadline = 5000, PhotoPoll = 200000 };

#if defined(PR13_OVERLAY) && defined(DESKTOP_CHECK)
extern "C" int gallery_ordered(void *, unsigned, unsigned);

static int photo_count(const char *query) {
    QByteArray answer;
    bool ok = false;
    if (!tracker(query, &answer))
        return -2;
    int rows = answer.trimmed().split('\n').last().trimmed().toInt(&ok);
    return ok && rows >= 0 ? rows : -2;
}

extern "C" int gallery_count(void *clock, bool wait) {
    QElapsedTimer *timer = static_cast<QElapsedTimer *>(clock);
    if (wait)
        usleep(PhotoPoll);
    if (timer->elapsed() >= PhotoDeadline)
        return -1;
    return photo_count(PHOTO_FIELDS " }");
}

extern "C" int gallery_present(unsigned i) {
    if (i >= GALLERY_TIED)
        return 0;
    const QByteArray query = QByteArray(PHOTO_FIELDS " ; nfo:fileName \"") + undated[i] + "\" }";
    int rows = photo_count(query.constData());
    return rows < 0 ? -1 : rows;
}

/* The same unprivileged session user owns both directories. A rename
 * inside MyDocs preserves the bytes and factory time. Ask the active
 * Files.Index owner to enqueue the path, without activating a new miner. */
extern "C" int gallery_publish(unsigned i) {
    if (!i || i >= GALLERY_TIED)
        return 30;
    const QByteArray from = QByteArray(GALLERY_WAITING "/") + undated[i];
    const QByteArray to = QByteArray(GALLERY_PICTURES "/") + undated[i];
    struct stat src, dst;
    if (__lxstat(_STAT_VER, from.constData(), &src) || !S_ISREG(src.st_mode) || src.st_uid != 1000 ||
        src.st_nlink != 1 || (src.st_mode & 07777) != 0600 ||
        !__lxstat(_STAT_VER, to.constData(), &dst) || errno != ENOENT)
        return 30;
    if (rename(from.constData(), to.constData()))
        return 31;
    if (__lxstat(_STAT_VER, to.constData(), &dst) || dst.st_dev != src.st_dev || dst.st_ino != src.st_ino ||
        dst.st_mtime != src.st_mtime)
        return 32;
    const QString service = QLatin1String("org.freedesktop.Tracker1.Miner.Files.Index");
    QDBusMessage input = QDBusMessage::createMethodCall(
        service, QLatin1String("/org/freedesktop/Tracker1/Miner/Files/Index"), service, QLatin1String("IndexFile"));
    input.setAutoStartService(false);
    input << (QLatin1String("file://") + QString::fromLatin1(to.constData()));
    QDBusMessage reply = QDBusConnection::sessionBus().call(input, QDBus::Block, 1000);
    return reply.type() == QDBusMessage::ReplyMessage && reply.arguments().isEmpty() ? 0 : 33;
}
#endif

static int photo_status() {
    QElapsedTimer timer;
    timer.start();
#if defined(PR13_OVERLAY) && defined(DESKTOP_CHECK)
    int status = gallery_ordered(&timer, GALLERY_COUNT, GALLERY_TIED);
    if (status)
        return status;
    if (timer.elapsed() >= PhotoDeadline)
        return 26;
    return rmdir(GALLERY_WAITING) ? 34 : 0;
#else
    do {
        if (number(PHOTO_FIELDS " }") == 30)
            return 0;
        usleep(PhotoPoll);
    } while (timer.elapsed() < PhotoDeadline);
    return 8;
#endif
}

/* The birthday plugin uses the Tracker numeric ID as the event suffix.
 * PR1.3 mKCal retains a tombstone for a deleted event. */
static bool observed(unsigned id, bool removed) {
    const char query[] =
        "SELECT DateDeleted FROM Components JOIN Calendars ON Notebook=CalendarId "
        "WHERE pluginName='Birthday-Nokia' AND Type='Event' AND Summary='SessionCheck' "
        "AND DateStartLocal=934675200 AND UID='com.nokia.birthday/' || ?1";
    sqlite3 *db = NULL;
    sqlite3_stmt *statement = NULL;
    bool match = false;
    if (sqlite3_open_v2("/home/user/.calendar/db", &db, SQLITE_OPEN_READONLY, NULL) == SQLITE_OK &&
        sqlite3_prepare_v2(db, query, -1, &statement, NULL) == SQLITE_OK &&
        sqlite3_bind_int64(statement, 1, id) == SQLITE_OK) {
        QElapsedTimer timer;
        timer.start();
        do {
            int rc = sqlite3_step(statement);
            if (rc == SQLITE_ROW && sqlite3_column_type(statement, 0) == SQLITE_INTEGER) {
                sqlite3_int64 stamp = sqlite3_column_int64(statement, 0);
                if ((removed ? stamp > 0 : stamp == 0) && sqlite3_step(statement) == SQLITE_DONE) {
                    match = true;
                    break;
                }
            }
            sqlite3_reset(statement);
            usleep(30000);
        } while (timer.elapsed() < 3000);
    }
    sqlite3_finalize(statement);
    sqlite3_close(db);
    return match;
}

static int birthday() {
    int status = photo_status();
    if (status)
        return status;
    if (!tracker("INSERT { <urn:fajita:session-check> a nco:PersonContact ; "
                 "nco:fullname \"SessionCheck\" ; nco:nameGiven \"SessionCheck\" ; "
                 "nco:birthDate \"1999-08-15T00:00:00Z\"^^xsd:dateTime . }"))
        return 4;
    unsigned id = number("SELECT tracker:id(?c) WHERE { ?c a nco:PersonContact . "
                         "FILTER (?c = <urn:fajita:session-check>) }");
    bool added = id && observed(id, false);
    if (!tracker("DELETE { <urn:fajita:session-check> a rdfs:Resource }"))
        return 5;
    if (!added)
        return 6;
    return observed(id, true) ? 0 : 7;
}

int main(int argc, char **argv) {
    if (getuid() != 1000 || argc != 2)
        return 1;
    alarm(20);
    if (!strcmp(argv[1], "--birthday")) {
        QCoreApplication app(argc, argv);
        return birthday();
    }
    if (!strcmp(argv[1], "--put") || !strcmp(argv[1], "--get"))
        return transfer(argc, argv, !strcmp(argv[1], "--put")) ? 0 : 2;
    return 3;
}
