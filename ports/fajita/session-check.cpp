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
static bool photos_indexed() {
    QElapsedTimer timer;
    timer.start();
    do {
        if (number("SELECT COUNT(?photo) WHERE { ?photo a nmm:Photo ; tracker:available true ; "
                   "nfo:width 480 ; nfo:height 854 ; nie:contentCreated ?date }") == 30)
            return true;
        usleep(200000);
    } while (timer.elapsed() < 5000);
    return false;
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
    if (!photos_indexed())
        return 8;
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
