/* The session's original MAFW renderer owns the queue, position and state.
 * Poll asynchronously while the menu is open, with at most one status
 * request in flight. Never start Music or a renderer by opening the menu. */
#include <QBasicTimer>
#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusPendingReply>
#include <QMouseEvent>
#include <QPainter>
#include <QWidget>

class MenuPlayer : public QWidget {
    QBasicTimer timer;
    QDBusPendingReply<QString, uint, int, QString> status;
    bool reading, chinese;
    int state, pressed, gaps;
    QString track;

    static QDBusMessage request(const char *method) {
        QDBusMessage msg = QDBusMessage::createMethodCall(
            QLatin1String("com.nokia.mafw.renderer.MafwGstRendererPlugin.mafw_gst_renderer"),
            QLatin1String("/com/nokia/mafw/renderer/mafw_gst_renderer"),
            QLatin1String("com.nokia.mafw.renderer"), QLatin1String(method));
        msg.setAutoStartService(false);
        return msg;
    }

    static QString title(const QString &id) {
        static const char *const tracks[] = {TRACK_LABELS};
        for (unsigned i = 0; i < sizeof tracks / sizeof tracks[0]; ++i) {
            if (id == QString::fromLatin1("MafwTrackerSource::file:///etc/tone%1.mp3").arg(i+1))
                return QString::fromUtf8(tracks[i]);
        }
        return QString();
    }

    void timerEvent(QTimerEvent *event) {
        if (event->timerId() != timer.timerId())
            return;
        if (!reading) {
            refresh();
            return;
        }
        if (!status.isFinished())
            return;
        reading = false;
        int value = status.isValid() ? status.argumentAt<2>() : 0;
        QString name;
        if (value == 1 || value == 2)
            name = title(status.argumentAt<3>());
        if (name.isEmpty()) {
            // MAFW can report an empty item between tracks. Keep the row
            // steady through a brief transition, with its controls disabled.
            if (state && status.isValid() && gaps < 5) {
                ++gaps;
                pressed = -1;
                refresh();
                return;
            }
            reset();
        } else if (name != track || state != value || gaps) {
            gaps = 0;
            track = name;
            state = value;
            pressed = -1;
            parentWidget()->resize(width(), y() + height());
            show();
            update();
        }
        timer.start(state ? 400 : 1000, this);
    }

    int button(const QPoint &point) const {
        return rect().contains(point) && point.x() >= 240 ? (point.x() - 240) / 80 : -1;
    }
    void mousePressEvent(QMouseEvent *e) {
        pressed = !gaps && e->button() == Qt::LeftButton ? button(e->pos()) : -1;
        update();
    }
    void mouseMoveEvent(QMouseEvent *e) {
        if (pressed >= 0 && button(e->pos()) != pressed) {
            pressed = -1;
            update();
        }
    }
    void mouseReleaseEvent(QMouseEvent *e) {
        int key = pressed;
        pressed = -1;
        update();
        if (key < 0 || key != button(e->pos()) || !state || e->button() != Qt::LeftButton)
            return;
        const char *method = key == 0 ? "previous" : key == 2 ? "next" : state == 1 ? "pause" : "resume";
        QDBusConnection::sessionBus().send(request(method));
        refresh();
    }

    void paintEvent(QPaintEvent *) {
        const QString base = QLatin1String("/usr/share/themes/blanco/meegotouch/icons/");
        QPainter p(this);
        p.fillRect(rect(), Qt::black);
        p.fillRect(6, 0, 468, 1, QColor(54, 54, 54));
        p.setRenderHint(QPainter::SmoothPixmapTransform);
        p.drawPixmap(6, 17, 60, 60, QPixmap(base + "icon-l-music.png"));
        QFont f = font();
        f.setPixelSize(22);
        p.setFont(f);
        p.setPen(Qt::white);
        p.drawText(78, 13, 160, 34, Qt::AlignVCenter | Qt::AlignLeft, track);
        f.setPixelSize(18);
        p.setFont(f);
        p.setPen(QColor(182, 182, 182));
        p.drawText(78, 47, 160, 30, Qt::AlignVCenter | Qt::AlignLeft,
                   QString::fromUtf8(state == 1 ? (chinese ? "正在播放" : "Playing")
                                                : (chinese ? "已暂停" : "Paused")));
        const char *controls[] = {"previous", state == 1 ? "pause" : "play", "next"};
        for (int i = 0; i < 3; ++i) {
            if (pressed == i)
                p.fillRect(240 + i*80, 5, 80, 84, QColor(48, 48, 48));
            p.drawPixmap(260 + i*80, 27, QPixmap(base + "icon-m-toolbar-mediacontrol-" +
                                                 controls[i] + "-white.png"));
        }
    }

public:
    MenuPlayer(QWidget *panel, bool zh) : QWidget(panel), reading(false), chinese(zh),
                                         state(0), pressed(-1), gaps(0) {
        setFocusPolicy(Qt::NoFocus);
        setGeometry(0, 186, 480, 94);
        hide();
    }
    void refresh() {
        status = QDBusConnection::sessionBus().asyncCall(request("get_status"), 350);
        reading = true;
        timer.start(65, this);
    }
    void reset() {
        timer.stop();
        reading = false;
        gaps = 0;
        state = 0;
        pressed = -1;
        hide();
        parentWidget()->resize(width(), y());
    }
};
