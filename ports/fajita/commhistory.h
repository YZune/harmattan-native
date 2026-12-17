/* PR1.3 ARM EABI declarations for the isolated history replay. The locked
 * SDK subset lacks the development headers. The retail constructors use
 * one shared-data pointer per value. commhistoryd allocates 12 bytes per
 * Qt model (two base words and a private pointer). Never inspect either
 * layout or copy these objects. All methods are in libcommhistory.so.0. */
#include <QAbstractItemModel>
#include <QDateTime>
#include <QStringList>

namespace CommHistory {
struct Event {
    enum EventType { SMS = 2, Call = 3 };
    enum EventDirection { Inbound = 1 };
    Event();
    ~Event();
    int id() const;
    void setType(EventType);
    void setDirection(EventDirection);
    void setLocalUid(const QString &);
    void setRemoteUid(const QString &);
    void setStartTime(const QDateTime &);
    void setEndTime(const QDateTime &);
    void setIsMissedCall(bool);
    void setIsRead(bool);
    void setFreeText(const QString &);
    void setGroupId(int);
    void *opaque;
private:
    Q_DISABLE_COPY(Event)
};

struct Group {
    Group();
    ~Group();
    int id() const;
    int totalMessages() const;
    int unreadMessages() const;
    int lastEventId() const;
    void setLocalUid(const QString &);
    void setRemoteUids(const QStringList &);
    void *opaque;
private:
    Q_DISABLE_COPY(Group)
};

struct EventModel {
    explicit EventModel(QObject *);
    ~EventModel();
    bool addEvent(Event &, bool);
    bool deleteEvent(int);
    void *opaque[3];
private:
    Q_DISABLE_COPY(EventModel)
};

struct GroupModel {
    explicit GroupModel(QObject *);
    ~GroupModel();
    void enableContactChanges(bool);
    bool getGroups(const QString &, const QString &);
    bool isReady() const;
    int rowCount(const QModelIndex &) const;
    Group group(const QModelIndex &) const;
    bool addGroup(Group &);
    bool deleteGroups(const QList<int> &, bool);
    void *opaque[3];
private:
    Q_DISABLE_COPY(GroupModel)
};
}
