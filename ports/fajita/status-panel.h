/* Supplement the two PR1.3 controls in the portrait sysuid menu. This is
 * a Qt child of the menu itself, not a global overlay. GConf has the same
 * five steps as Display in DCP. The existing service applies the limits. */
#include <QApplication>
#include <QElapsedTimer>
#include <QMouseEvent>
#include <QPainter>
#include <QWidget>
#include "screen.h"
#include "battery_gauge.h"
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
    PanelLevels(QWidget *menu, GConfClient *settings) : QWidget(menu), client(settings),
        step(0), charge(-1), timer(0), charging(false), sliding(false), chinese(qgetenv("LANG").startsWith("zh")),
        deadline(0), player(this, chinese) {
        setFocusPolicy(Qt::NoFocus);
        setGeometry(0, 202, 480, 186);
        show();
        raise();
    }
    ~PanelLevels() { g_object_unref(client); }
};

class MenuWatcher : public QObject {
    bool eventFilter(QObject *obj, QEvent *event) {
        if (event->type() == QEvent::Show && obj->isWidgetType() &&
            obj->inherits("StatusIndicatorMenuWindow") && !obj->property("panelLevels").toBool()) {
            QWidget *menu = static_cast<QWidget *>(obj);
            if (menu->width() == 480 && menu->height() == 854) {
                GConfClient *settings = gconf_client_get_default();
                if (settings) {
                    menu->setProperty("panelLevels", true);
                    new PanelLevels(menu, settings);
                }
            }
        }
        return false;
    }
public:
    explicit MenuWatcher(QObject *owner) : QObject(owner) { owner->installEventFilter(this); }
};
