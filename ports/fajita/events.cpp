/* Publish two local items to Home's own Events view after Tracker accepts
 * this session's pictures. This process has no desktop window of its own. */
#include <QApplication>
#include <QDateTime>
#include <QtDBus/QDBusConnection>
#include <QtDBus/QDBusConnectionInterface>
#include <QtDBus/QDBusMessage>
#include <QtDBus/QDBusReply>
#include <MRemoteAction>
#include <unistd.h>

#ifdef WITH_CHINESE
#define localText(en, zh) QString::fromUtf8(zh)
#else
#define localText(en, zh) QString::fromUtf8(en)
#endif
static bool add_card(const QString &stamp, const char *method, const char *icon, const QString &title,
                     const QString &body, const QString &caption) {
    MRemoteAction action(QLatin1String("com.nokia.mce"), QLatin1String("/org/harmattan/Fajita/Desktop"),
                         QLatin1String("org.harmattan.Fajita.Desktop"), QString::fromLatin1(method));
    QVariantMap params;
    params["title"] = title;
    params["body"] = body;
    params["icon"] = QString::fromLatin1(icon);
    params["footer"] = caption;
    params["timestamp"] = stamp;
    params["sourceName"] = QLatin1String("fajita");
    params["sourceDisplayName"] = QLatin1String("OnePlus 6T");
    params["action"] = action.toString();
    QDBusMessage call = QDBusMessage::createMethodCall("com.nokia.home.EventFeed", "/eventfeed",
                                                      "com.nokia.home.EventFeed", "addItem");
    call << params;
    QDBusReply<qlonglong> result = QDBusConnection::sessionBus().call(call, QDBus::Block, 1200);
    return result.isValid() && result.value() >= 0;
}

int main(int argc, char **argv) {
    if (getuid() != 1000 || argc != 1)
        return 64;
    QApplication app(argc, argv);
    /* A preloaded graphics pack lets Tracker finish before Home connects.
     * Wait for its own service, never repeat a possibly successful addItem. */
    QDBusConnectionInterface *bus = QDBusConnection::sessionBus().interface();
    for (int i = 0; i < 60 && bus; ++i) {
        QDBusReply<bool> present = bus->isServiceRegistered(QLatin1String("com.nokia.home.EventFeed"));
        if (present.isValid() && present.value())
            break;
        usleep(100000);
    }
    const QString stamp = QDateTime::currentDateTime().toString(Qt::ISODate);
    bool controls = add_card(stamp, "Controls", "icon-l-widget-gallery",
                      localText("Offline session started", "离线会话已开始"),
#ifdef WITH_RESIDENT
                      localText("Data lasts until restart. Hold Power for 2 seconds and release for the power menu.",
                                "数据仅保留至重启。按住电源键两秒后松开，打开电源管理。"),
#else
                      localText("Changes are kept in RAM until restart. Hold Power for two seconds and release to exit.",
                              "本次修改会在重启后清除。要结束会话，请按住电源键两秒后松开。"),
#endif
                      localText("6T Controls", "6T 控制"));
    bool gallery = add_card(stamp, "Pictures", "icon-l-gallery",
                      localText("30 original wallpapers", "30 张原版壁纸"),
                      localText("Browse the N9 collection. Tap a photo for more options.",
                              "轻点照片可全屏浏览，也可以把喜欢的照片加入收藏。"),
                      localText("Gallery", "多媒体资料"));
    return (!controls) + 2*(!gallery);
}
