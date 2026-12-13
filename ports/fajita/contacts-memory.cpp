/* PR1.3 Contacts explicitly requests the N9 Tracker engine. Its required
 * Aegis services are absent here. Select Qt Mobility's own shared memory
 * store in this process instead. No changes to Tracker or its permissions. */
#include <QtContacts/qcontactmanager.h>
#include <QCoreApplication>
#include <QDataStream>
#include <QFile>
#include <QTemporaryFile>
#include <QThread>
#include <QTimer>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

__attribute__((constructor)) static void local_only() { unsetenv("LD_PRELOAD"); }

#define CONTACTS_CTOR "_ZN10QtMobility15QContactManagerC1ERK7QStringRK4QMapIS1_S1_EP7QObject"
#define FROM_URI "_ZN10QtMobility15QContactManager7fromUriERK7QStringP7QObject"
typedef QMap<QString, QString> Options;

using namespace QtMobility;

static Options session_options() {
    Options ram;
    ram.insert(QLatin1String("id"), QLatin1String("session"));
    return ram;
}

/* Keep contacts across a real WM_DELETE_WINDOW and relaunch. The only
 * copy lives in the private 96 MiB tmpfs. invoker serializes processes.
 * Use the same Qt Mobility engine and its own contact stream format. */
static const char path[] = "/home/user/.local/share/contacts.ram";
class SessionContacts : public QTimer {
    QContactManager book;
    enum { maxBytes = 4 * 1024 * 1024, maxCards = 1024 };

    void load() {
        QFile file(QString::fromLatin1(path));
        if (!file.open(QIODevice::ReadOnly) || file.size() > maxBytes)
            return;
        QDataStream in(&file);
        QList<QContact> cards;
        while (!in.atEnd() && cards.size() < maxCards) {
            QContact card;
            in >> card;
            if (in.status() != QDataStream::Ok)
                return;
            // Local IDs belong to the previous process's memory engine.
            card.setId(QContactId());
            cards.append(card);
        }
        if (in.atEnd() && !cards.isEmpty())
            book.saveContacts(&cards);
    }

    void save() {
        QList<QContact> cards = book.contacts();
        if (book.error() != QContactManager::NoError || cards.size() > maxCards)
            return;
        if (cards.isEmpty()) {
            unlink(path);
            return;
        }
        QTemporaryFile next(QLatin1String(path) + QLatin1String(".XXXXXX"));
        if (!next.open())
            return;
        QDataStream out(&next);
        foreach (const QContact &card, cards) {
            out << card;
            if (out.status() != QDataStream::Ok || next.pos() > maxBytes)
                return;
        }
        if (next.flush() && !rename(QFile::encodeName(next.fileName()).constData(), path))
            next.setAutoRemove(false);
    }

    void timerEvent(QTimerEvent *event) {
        QTimer::timerEvent(event);
        save();
    }

public:
    explicit SessionContacts(QObject *parent)
        : QTimer(parent), book(QLatin1String("memory"), session_options()) {
        load();
        // Coalesce signals and read only after the mutation returns.
        setSingleShot(true);
        connect(&book, SIGNAL(contactsAdded(QList<QContactLocalId>)), SLOT(start()));
        connect(&book, SIGNAL(contactsChanged(QList<QContactLocalId>)), SLOT(start()));
        connect(&book, SIGNAL(contactsRemoved(QList<QContactLocalId>)), SLOT(start()));
        connect(&book, SIGNAL(dataChanged()), SLOT(start()));
    }
    ~SessionContacts() {
        if (isActive())
            save();
    }
};

static void ensure_session() {
    static bool installed;
    QCoreApplication *app = QCoreApplication::instance();
    if (app && app->thread() == QThread::currentThread() && !installed) {
        installed = true;
        new SessionContacts(app);
    }
}

extern "C" void contacts_init(void *, const QString &, const Options &, void *) asm(CONTACTS_CTOR);
void contacts_init(void *self, const QString &name, const Options &options, void *parent) {
    typedef void (*Init)(void *, const QString &, const Options &, void *);
    static Init init = reinterpret_cast<Init>(dlsym(RTLD_NEXT, CONTACTS_CTOR));
    if (!init)
        _exit(126);
    if (name == QLatin1String("tracker") || name.isEmpty()) {
        ensure_session();
        init(self, QLatin1String("memory"), session_options(), parent);
    } else {
        init(self, name, options, parent);
    }
}

extern "C" void *contacts_uri(const QString &, void *) asm(FROM_URI);
void *contacts_uri(const QString &uri, void *parent) {
    typedef void *(*FromUri)(const QString &, void *);
    static FromUri from = reinterpret_cast<FromUri>(dlsym(RTLD_NEXT, FROM_URI));
    if (!from)
        _exit(126);
    if (uri.startsWith(QLatin1String("qtcontacts:tracker:"))) {
        ensure_session();
        return from(QLatin1String("qtcontacts:memory:id=session"), parent);
    }
    return from(uri, parent);
}
