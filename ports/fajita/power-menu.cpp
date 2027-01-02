/* The launcher cannot send an action. PID 1 alone can start this Qt 4
 * client with the private one-byte command socket as its standard input. */
#include <QApplication>
#include <QElapsedTimer>
#include <QMouseEvent>
#include <QPainter>
#include <QWidget>
#include <errno.h>
#include <fcntl.h>
#include <sys/socket.h>
#include <unistd.h>
#include "battery_gauge.h"
#include "power_menu.h"

#ifdef WITH_CHINESE
#define words(en, zh) QString::fromUtf8(zh)
#else
#define words(en, zh) QString::fromUtf8(en)
#endif

class PowerMenu : public QWidget {
    enum { Back = 5, Confirm, First = 225, Row = 125 };
    int mode, selection, down, level, ticks;
    bool charging, ready, sent, failed;
    QPoint origin;
    QElapsedTimer age;
    static QString title(int action) {
        switch (action) {
        case P_OFF: return words("Power off", "关机");
        case P_RESTART: return words("Restart", "重启");
        default: return words("Enter fastboot", "进入 fastboot");
        }
    }
    static QString detail(int action) {
        switch (action) {
        case P_OFF: return words("Turn off the phone", "关闭手机电源");
        case P_RESTART: return words("Start Harmattan again", "重新启动 Harmattan");
        default: return words("Open the bootloader menu", "打开引导程序菜单");
        }
    }
    QString warning(bool confirm) const {
        if (mode == P_PERSISTENT)
            return confirm ? words("Save your work before leaving.", "请先保存尚未完成的编辑。") :
                             words("Saved data is kept after restart.", "重启后保留已保存的数据。");
        return confirm ? words("All session data, including notes and settings, will be cleared.",
                               "本次会话的备忘、设置等数据都将清除。") :
                         words("Session data is lost when you leave.", "关机或重启后，本次会话数据将清除。");
    }
    void packet(int code) {
        unsigned char byte = code;
        if (send(0, &byte, 1, MSG_NOSIGNAL) != 1)
            qApp->quit();
    }
    void reset() {
        if (selection && !sent)
            packet(P_CANCEL);
        selection = down = 0;
        ready = sent = failed = false;
        update();
    }
    static void writeText(QPainter &p, QRect area, const QString &msg, int size, QColor color,
                          int align = Qt::AlignLeft) {
        QFont font = QApplication::font();
        font.setPixelSize(size);
        p.setFont(font);
        p.setPen(color);
        p.drawText(area, align | Qt::AlignVCenter | Qt::TextWordWrap, msg);
    }
    static void symbol(QPainter &p, int action, int x, int y, QColor color) {
        p.save();
        p.translate(x, y);
        p.setBrush(Qt::NoBrush);
        p.setPen(QPen(color, 4, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        if (action == P_OFF) {
            p.drawArc(-20,-20,40,40, 128*16, 284*16);
            p.drawLine(0,-23,0,-2);
        } else if (action == P_RESTART) {
            p.drawArc(-20,-20,40,40, 19*16, 307*16);
            p.drawLine(18,-6,6,-8);
            p.drawLine(18,-6,20,-18);
        } else {
            p.drawRoundedRect(-24,-19,48,38,5,5);
            p.drawLine(-13,-8,-5,0);
            p.drawLine(-13,8,-5,0);
            p.drawLine(3,8,13,8);
        }
        p.restore();
    }
    void button(QPainter &p, const QRect &r, const QString &text, QColor color, bool pressed) {
        p.setPen(Qt::NoPen);
        p.setBrush(pressed ? color.lighter(125) : color);
        p.drawRoundedRect(r, 31, 31);
        writeText(p, r, text, 26, Qt::white, Qt::AlignCenter);
    }
    bool enabled() const {
        return selection && !ready && !sent && !failed && age.elapsed() >= POWER_MIN_MS + 150 &&
               age.elapsed() < POWER_TIMEOUT_MS - 150;
    }
    int hit(QPoint pos) const {
        if (!mode || sent || pos.x() < 16 || pos.x() > 464)
            return 0;
        if (selection) {
            if (pos.y() >= 534 && pos.y() <= 609 && enabled())
                return Confirm;
        } else if (pos.y() >= First && pos.y() < First + Row*3) {
            return P_OFF + (pos.y()-First)/Row;
        }
        return pos.y() >= 725 && pos.y() <= 817 ? Back : 0;
    }
    static QPoint position(QMouseEvent *event) {
        return QPoint(479 - event->y(), event->x());
    }
    void mousePressEvent(QMouseEvent *event) {
        origin = position(event);
        down = event->button() == Qt::LeftButton ? hit(origin) : 0;
        update();
    }
    void mouseMoveEvent(QMouseEvent *event) {
        if (down && (position(event)-origin).manhattanLength() > 26) {
            down = 0;
            update();
        }
    }
    void mouseReleaseEvent(QMouseEvent *event) {
        int action = down;
        down = 0;
        update();
        if (!action || event->button() != Qt::LeftButton || hit(position(event)) != action ||
            (position(event)-origin).manhattanLength() > 26)
            return;
        if (action == Back) {
            if (selection)
                reset();
            else
                close();
        } else if (action == Confirm) {
            packet(P_ACCEPT | selection);
            sent = true;
        } else if (power_action_valid(action)) {
            selection = action;
            failed = false;
            age.start();
            packet(selection);
        }
    }
    bool event(QEvent *e) {
        if (e->type() == QEvent::WindowDeactivate || e->type() == QEvent::Hide)
            reset();
        return QWidget::event(e);
    }
    void timerEvent(QTimerEvent *) {
        unsigned char data[2];
        for (int i = 0; i < 8; ++i) {
            ssize_t n = recv(0, data, sizeof data, MSG_DONTWAIT);
            if (n < 0 && (errno == EAGAIN || errno == EINTR))
                break;
            if (n != 1) {
                qApp->quit();
                return;
            }
            int code = data[0];
            if (code == P_TRIAL || code == P_LIVE || code == P_PERSISTENT)
                mode = code;
            else if (code == P_RAISE) {
                reset();
                showFullScreen();
                raise();
                activateWindow();
            } else if (code == P_RESET)
                reset();
            else if (code == P_PREVIEW || code == P_FAILED) {
                failed = code == P_FAILED;
                sent = false;
                // Leave the result on screen until dismissed or timed out.
                ready = true;
                down = 0;
            } else if (code != P_BUSY)
                qApp->quit();
            update();
        }
        if (selection) {
            if (age.elapsed() >= POWER_TIMEOUT_MS - 150) {
                reset();
                return;
            }
            if (!(ticks % 4))
                update();
        }
        if (!(ticks++ % 80) && isVisible()) {
            if (!gauge(level, charging))
                level = -1;
            update();
        }
    }
    void paintEvent(QPaintEvent *) {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        const QColor white(Qt::white), muted(175,183,190), blue(58,193,245), red(255,105,90);
        p.fillRect(rect(), QColor(9,11,14));
        p.translate(0, 480);
        p.rotate(-90);
        writeText(p, QRect(28,40,424,82), words("Power", "电源管理"), 42, white);
        p.fillRect(30,130,420,1,QColor(60,66,73));
        if (level >= 0) {
            p.setPen(QPen(muted, 2));
            p.drawRoundedRect(31,169,43,22,4,4);
            p.fillRect(76,175,4,10,muted);
            p.fillRect(35,173,35*level/100,14,level < 16 ? red : QColor(143,205,72));
            writeText(p, QRect(96,150,345,58), QString::number(level)+"%   "+
                      (charging ? words("Charging", "正在充电") : words("Battery", "电池电量")), 24, muted);
        }
        if (!mode)
            return;
        if (!selection) {
            for (int i = P_OFF; i <= P_FASTBOOT; ++i) {
                int y = First + (i-P_OFF)*Row;
                if (down == i)
                    p.fillRect(0,y,480,Row,QColor(0,86,125));
                p.fillRect(28,y,424,1,QColor(46,51,58));
                symbol(p, i, 58, y+62, i == P_OFF ? red : blue);
                writeText(p, QRect(114,y+12,350,57), title(i), 31, white);
                writeText(p, QRect(115,y+65,355,40), detail(i), 21, muted);
            }
            p.fillRect(28,First+Row*3,424,1,QColor(46,51,58));
            writeText(p, QRect(28,615,424,94), mode != P_TRIAL ?
                      warning(false) :
                      words("RAM preview. No power action will run.", "RAM 演练模式，所有操作仅作预览。"), 22, muted);
        } else {
            bool off = selection == P_OFF;
            symbol(p, selection, 240, 275, off ? red : blue);
            writeText(p, QRect(10,306,460,80), title(selection) + words("?", "？"), 34, white, Qt::AlignCenter);
            writeText(p, QRect(38,385,404,122), mode == P_TRIAL ?
                      words("This rehearsal will keep running.", "演练会继续运行，不会执行实际操作。") :
                      warning(true), 23, muted, Qt::AlignCenter);
            if (ready || failed || sent)
                writeText(p, QRect(12,520,456,105), failed ? words("Action failed", "操作失败") :
                          ready ? words("Preview complete", "演练完成") : words("Please wait…", "请稍候…"),
                          29, failed ? red : blue, Qt::AlignCenter);
            else {
                button(p, QRect(30,536,420,70), mode == P_TRIAL ? words("Confirm preview", "确认演练") :
                       title(selection), !enabled() ? QColor(60,64,70) :
                       off ? QColor(192,52,44) : QColor(0,119,175), down == Confirm);
                p.fillRect(44,630,392*(POWER_TIMEOUT_MS-age.elapsed())/POWER_TIMEOUT_MS,3,off ? red : blue);
            }
        }
        if (!sent)
            button(p, QRect(30,736,420,68), !selection ? words("Close", "关闭菜单") :
                   ready || failed ? words("Back", "返回") : words("Cancel", "取消"),
                   QColor(54,61,68), down == Back);
    }
public:
    PowerMenu() : mode(0), selection(0), down(0), level(-1), ticks(0),
                  charging(false), ready(false), sent(false), failed(false) {
        setWindowTitle(words("Power", "电源管理"));
        setFixedSize(854,480);
        startTimer(50);
    }
};

int main(int argc, char **argv) {
    if (argc == 2 && getuid() == 1000 && !strcmp(argv[1], "--show")) {
        int fd = open(POWER_SHOW_FILE, O_WRONLY | O_CLOEXEC | O_NOFOLLOW | O_CREAT | O_EXCL, 0600);
        return fd >= 0 ? close(fd) : (errno == EEXIST ? 0 : 1);
    }
    if (argc != 1 || getuid() != 1000)
        return 64;
    QApplication app(argc, argv);
    PowerMenu menu;
    menu.showFullScreen();
    return app.exec();
}
