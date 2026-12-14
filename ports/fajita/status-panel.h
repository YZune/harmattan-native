/* Supplement the two PR1.3 controls in the portrait sysuid menu.
 * GConf uses the five Display steps. The service applies the limits. */
#include <QApplication>
#include <QElapsedTimer>
#include <QGraphicsView>
#include <QGraphicsProxyWidget>
#include <QMouseEvent>
#include <QPointer>
#include <QPainter>
#include <QWidget>
#include "screen.h"
#include "qm-gauge.h"
#include "menu-player.h"

class PanelLevels : public QWidget {
    GConfClient *client;
    int step, charge, timer;
    bool charging, sliding;
    bool chinese;
    qint64 deadline;
    MenuPlayer player;

    QString title(const char *en, const char *zh) const {
        return QString::fromUtf8(chinese ? zh : en);
    }

    void readLevels() {
        step = gconf_client_get_int(client, BRIGHTNESS, NULL);
        if (!gauge(charge, charging))
            charge = -1;
        update();
    }

    void setLevel(int x) {
        int level = qBound(1, (x - 6) * 5 / 468 + 1, 5);
        if (level != step && gconf_client_set_int(client, BRIGHTNESS, level, NULL)) {
            step = level;
            update();
        }
    }

    void mousePressEvent(QMouseEvent *e) {
        sliding = e->y() < 82 && e->button() == Qt::LeftButton;
        if (sliding)
            setLevel(e->x());
        else
            e->ignore();
    }
    void mouseMoveEvent(QMouseEvent *e) {
        if (sliding)
            setLevel(e->x());
    }
    void mouseReleaseEvent(QMouseEvent *e) {
        if (sliding)
            setLevel(e->x());
        sliding = false;
    }
    void showEvent(QShowEvent *) {
        sliding = false;
        // xbridge and QElapsedTimer both use CLOCK_MONOTONIC on the 6T.
        // Suppress the countdown if either the clock or the deadline is missing.
        QFile end(QLatin1String("/run/ui-until"));
        bool valid = false;
        deadline = 0;
        if (QElapsedTimer::clockType() == QElapsedTimer::MonotonicClock && end.open(QIODevice::ReadOnly)) {
            qint64 value = end.read(32).trimmed().toLongLong(&valid);
            if (valid && value > 0)
                deadline = value;
        }
        if (!timer)
            timer = startTimer(1000);
        player.refresh();
        readLevels();
    }
    void hideEvent(QHideEvent *) {
        player.reset();
        if (timer)
            killTimer(timer);
        timer = 0;
        sliding = false;
    }
    void timerEvent(QTimerEvent *) {
        if (isVisible() && !sliding)
            readLevels();
    }
    void paintEvent(QPaintEvent *) {
        QPainter p(this);
        p.fillRect(rect(), Qt::black);
        QFont f = font();
        f.setPixelSize(22);
        p.setFont(f);
        p.setPen(Qt::white);
        const int left = Qt::AlignLeft | Qt::AlignVCenter;
        const int right = Qt::AlignRight | Qt::AlignVCenter;
        p.drawText(6, 9, 468, 34, left, title("Brightness", "亮度"));
        p.setRenderHint(QPainter::Antialiasing);
        p.setPen(Qt::NoPen);
        p.setBrush(QColor(50, 50, 50));
        p.drawRoundedRect(QRect(6, 46, 468, 24), 2, 2);
        if (valid_brightness(step)) {
            p.setBrush(QColor(255, 178, 26));
            p.drawRoundedRect(QRect(6, 46, (468 * step + 2) / 5, 24), 2, 2);
        }
        if (charge >= 0) {
            p.setPen(Qt::white);
            p.drawText(6, 94, 468, 34, left, title("Battery", "电池"));
            QString state = charging ? title("Charging", "正在充电") : QString();
            p.drawText(6, 94, 468, 34, right, state + "  " + QString::number(charge) + "%");
        }
        if (deadline) {
            QElapsedTimer now;
            now.start();
            qint64 remaining = deadline - now.msecsSinceReference();
            if (remaining > 0 && remaining <= 1800000) {
                int seconds = (remaining + 999) / 1000;
                p.setPen(Qt::white);
                p.drawText(6, 141, 468, 34, left, title("Session time left", "本轮剩余时间"));
                p.drawText(6, 141, 468, 34, right, QString("%1:%2").arg(seconds/60)
                           .arg(seconds%60, 2, 10, QLatin1Char('0')));
            }
        }
    }

public:
    explicit PanelLevels(GConfClient *settings) : client(settings),
        step(0), charge(-1), timer(0), charging(false), sliding(false), chinese(qgetenv("LANG").startsWith("zh")),
        deadline(0), player(this, chinese) {
        setFocusPolicy(Qt::NoFocus);
        resize(480, 186);
    }
    ~PanelLevels() { g_object_unref(client); }
};

class MenuWatcher : public QObject {
    QPointer<PanelLevels> panel;

    void attach(QGraphicsView *menu) {
        // Redraw the black area exposed when the menu slides out, even
        // when the software viewport retains the preceding frame.
        menu->setViewportUpdateMode(QGraphicsView::FullViewportUpdate);
        menu->setBackgroundBrush(Qt::black);
        foreach (QGraphicsItem *item, menu->scene()->items()) {
            QGraphicsObject *object = item->toGraphicsObject();
            if (!object || !object->inherits("StatusIndicatorMenu"))
                continue;
            GConfClient *settings = gconf_client_get_default();
            if (settings) {
                // Follow the actual PR1.3 slide, including cancellation.
                // The menu's origin is below the 36-pixel status area.
                QGraphicsProxyWidget *proxy = new QGraphicsProxyWidget(item);
                proxy->setZValue(10);
                panel = new PanelLevels(settings);
                proxy->setWidget(panel);
                proxy->setPos(0, 202 - 36);
            }
            return;
        }
    }

    bool eventFilter(QObject *obj, QEvent *event) {
        if ((event->type() == QEvent::Show || event->type() == QEvent::Hide) &&
            obj->isWidgetType() && obj->inherits("StatusIndicatorMenuWindow")) {
            QGraphicsView *menu = qobject_cast<QGraphicsView *>(obj);
            bool show = event->type() == QEvent::Show;
            if (!panel && show && menu && menu->scene() && (menu->size() == QSize(480, 854) || menu->size() == QSize(854, 480)))
                attach(menu);
            // Hiding a view does not hide an embedded widget. Stop the
            // battery, countdown and media timers when sysuid unmaps.
            if (panel)
                panel->setVisible(show);
        }
        return false;
    }
public:
    explicit MenuWatcher(QObject *owner) : QObject(owner) { owner->installEventFilter(this); }
};
