/* Local PR1.3 Qt 4 client for the 6T. Its only privileged interface is
 * controls.h. No network names, typed text or key events go to a log. */
#include <QApplication>
#include <QImage>
#include <QInputContext>
#include <QLineEdit>
#include <QMouseEvent>
#include <QPainter>
#include <QTimerEvent>
#include <QWidget>
#include <errno.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include "controls.h"
#include "networks.h"
#include "password.h"
#ifdef WITH_ROM
#include "civil.h"
#endif

#ifdef WITH_CHINESE
#define label(english, chinese) QString::fromUtf8(chinese)
#else
#define label(english, chinese) QString::fromUtf8(english)
#endif
#ifdef WITH_WEB
#include "reader_ui.h"
#endif
#ifdef WITH_RETAIL_UI
#define DEVICE_TITLE label("6T Controls", "6T 控制")
#else
#define DEVICE_TITLE label("6T Settings", "6T 设置")
#endif

static QString displayName(const network &n) {
    QString text = QString::fromUtf8((const char *)n.ssid, qMin<int>(n.length, 32));
    for (int i = 0; i < text.size(); ++i)
        if (!text.at(i).isPrint() || text.at(i).category() == QChar::Other_Format)
            text[i] = QChar(0xfffd);
    return text;
}

static int submit(request &req) {
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    sockaddr_un addr;
    memset(&addr, 0, sizeof addr);
    addr.sun_family = AF_UNIX;
    strcpy(addr.sun_path, CONTROL_PATH);
    req.version = CONTROL_VERSION;
    if (fd >= 0 && (connect(fd, (sockaddr *)&addr, sizeof addr) ||
                    send(fd, &req, sizeof req, MSG_NOSIGNAL) != sizeof req)) {
        ::close(fd);
        fd = -1;
    }
    erase_secret(&req, sizeof req);
    return fd;
}

/* The minimal ARM entry point has no executable .init_array walker.
 * Construct colors on demand, like other Qt objects in this client. */
static QColor blue() { return QColor(0, 116, 178); }
static QColor ink() { return QColor(25, 38, 47); }
static QColor gray() { return QColor(73, 91, 103); }
static QColor paper() { return QColor(239, 242, 244); }
static QColor accent() { return QColor(0, 143, 199); }
static QColor pale() { return QColor(211, 222, 227); }

class Settings : public QWidget {
    enum Page { Device, Networks, Password, Sounds,
#ifdef WITH_ROM
                LocalTime,
#endif
                Address, Article };
#ifdef WITH_ROM
    civil_time local;
    bool applying;
    Page clockBack;
#endif
    Page page;
    QLineEdit edit;
    controls state;
    network chosen, pressed;
    struct password key;
    int held, repeat;
    QPoint start;
    int fd, ticks, age, offset;
    bool online, invalid, busy, expired;
    enum { PerPage = 6 };
#ifdef WITH_WEB
    Reader reader;
#endif

    bool listed(const network &item) const {
        for (int i = 0; i < state.count; ++i)
            if (same_network(&item, &state.networks[i]))
                return true;
        return false;
    }

#ifdef WITH_WIFI_JOIN
    bool canJoin() const {
        return state.link == DISCONNECTED && !state.scanning && state.seconds_left >= JOIN_MIN_SECONDS;
    }

    QString joinTime() const {
        return state.seconds_left >= JOIN_MIN_SECONDS ?
            label("Connect within %1 s", "连接还剩 %1 秒").arg(state.seconds_left - JOIN_MIN_SECONDS + 1) :
            label("Time expired", "连接已超时");
    }
#endif

    void issue(unsigned action, unsigned level = 0) {
        if (fd >= 0) {
            if (action == QUERY || busy)
                return;
            ::close(fd);
            fd = -1;
        }
        request req;
        memset(&req, 0, sizeof req);
        req.action = action;
        req.level = action == QUERY ? (page == Sounds ? 1 : 0) : level;
#ifdef WITH_ROM
        if (action == SET_CLOCK) {
            req.utc = civil_to_utc(&local);
            applying = true;
        }
#endif
#if !defined(WITH_WIFI_SCAN) && !defined(WITH_WLAN_DRIVER)
        if (action == JOIN) {
#ifdef WITH_WIFI_JOIN
            if (!canJoin())
                return;
#endif
            if (!listed(chosen)) {
                expired = true;
                update();
                return;
            }
            req.ap = chosen;
            req.length = key.length;
            memcpy(req.key, key.bytes, key.length);
            if (!valid_key(&req)) {
                erase_secret(&req, sizeof req);
                invalid = true;
                update();
                return;
            }
        }
#endif
        fd = submit(req);
        busy = fd >= 0 && action != QUERY;
        if (fd < 0) {
            online = false;
#ifdef WITH_ROM
            applying = false;
#endif
        }
#if !defined(WITH_WIFI_SCAN) && !defined(WITH_WLAN_DRIVER)
        else if (action == JOIN)
            navigate(Networks);
#endif
        age = 0;
        update();
    }

    void receive() {
        if (fd < 0)
            return;
        controls reply;
        ssize_t n = recv(fd, &reply, sizeof reply, MSG_DONTWAIT | MSG_TRUNC);
        if (n < 0 && (errno == EAGAIN || errno == EINTR) && ++age < 50)
            return;
        ::close(fd);
        fd = -1;
        busy = false;
        online = n == sizeof reply && reply.version == CONTROL_VERSION &&
                 reply.count <= NETWORK_LIMIT && reply.selected.length <= 32;
#ifdef WITH_ROM
        if (applying) {
            applying = false;
            invalid = !online || reply.clock_mode != CONFIRMED;
            if (!invalid)
                navigate(clockBack);
        }
#endif
        if (online) {
            state = reply;
            if (page == Password)
                expired = !listed(chosen);
            if (offset >= state.count)
                offset = 0;
        }
        update();
    }

    void navigate(Page to) {
        invalid = expired = false;
        erase_secret(&key, sizeof key);
        held = repeat = 0;
        if (page == Address) {
            edit.setText(QString());
            edit.clearFocus();
            edit.hide();
            QEvent closePanel(QEvent::CloseSoftwareInputPanel);
            QApplication::sendEvent(&edit, &closePanel);
        }
#ifdef WITH_ROM
        if (to == LocalTime) {
            clockBack = page;
            civil_from_utc(&local, (uint32_t)time(NULL));
        }
#endif
        bool changeAudioFocus = page == Sounds || to == Sounds;
        page = to;
        if (changeAudioFocus)
            issue(QUERY);
#ifdef WITH_WEB
        if (page != Address && page != Article)
            reader.clear();
#endif
        if (page == Address) {
#ifdef WITH_WEB
            edit.setText(reader.address);
#endif
            edit.show();
            edit.setFocus(Qt::MouseFocusReason);
            QEvent openPanel(QEvent::RequestSoftwareInputPanel);
            QApplication::sendEvent(&edit, &openPanel);
        }
        update();
    }

    static QString networkTitle() {
#ifdef WITH_WLAN_DRIVER
        return label("WLAN driver test", "WLAN 驱动测试");
#elif defined(WITH_WIFI_SCAN)
        return label("Wi-Fi scan test", "Wi-Fi 扫描测试");
#elif defined(WITH_WIFI_JOIN)
        return label("Wi-Fi connection test", "Wi-Fi 连接测试");
#elif defined(WITH_MODEM_POWER)
        return label("Modem test", "基带测试");
#elif defined(WITH_USB_NET)
        return label("USB network", "USB 网络");
#else
        return QString("Wi-Fi");
#endif
    }

    QString status() const {
        if (!online)
            return label("Waiting for hardware", "正在等待硬件服务");
        switch (state.link) {
#ifdef WITH_USB_NET
        case UNAVAILABLE: return label("USB Ethernet unavailable", "USB 以太网不可用");
        case DHCP_FAILED: return label("Check internet sharing", "请检查电脑的网络共享");
#else
        case SEARCHING: return label("Finding networks…", "正在搜索网络…");
        case DISCONNECTED: return state.scanning ? label("Scanning…", "正在扫描…") :
                                                   label("Disconnected", "未连接");
        case ASSOCIATING: return label("Connecting…", "正在连接…");
#endif
        case DHCP: return label("Obtaining address…", "正在获取地址…");
#ifdef WITH_WIFI_JOIN
        case CONNECTED: return label("Connected. IPv4 lease", "已连接，已获取 IPv4 地址");
        case AUTH_FAILED: return label("Association failed", "连接失败，已停止测试");
        case DHCP_FAILED: return label("No IPv4 lease", "未能获取 IPv4 地址");
#else
        case CONNECTED: return QString("%1.%2.%3.%4").arg(state.ipv4[0]).arg(state.ipv4[1])
                                      .arg(state.ipv4[2]).arg(state.ipv4[3]);
#endif
#ifdef WITH_RADIO_TEST
        case RADIO_OFF:
#if defined(WITH_WIFI_SCAN) || defined(WITH_WIFI_JOIN)
            if (state.seconds_left < TEST_MIN_SECONDS)
                return label("Time expired. Modem off", "确认已超时，基带未上电");
            return label("Off. %1 s to confirm", "点此查看，确认还剩 %1 秒")
                .arg(state.seconds_left - TEST_MIN_SECONDS + 1);
#else
            return label("Off. Tap for details", "未上电，轻点查看详情");
#endif
        case RADIO_STARTING: return label("Starting modem…", "正在启动基带…");
#ifdef WITH_WLAN_DRIVER
        case DRIVER_READY: return label("Driver ready. WLAN down", "驱动就绪，WLAN 接口关闭");
#elif defined(WITH_WIFI_SCAN)
        case DRIVER_READY: return label("Checking driver for 30 s", "驱动就绪，观察 30 秒后扫描");
        case SCAN_COMPLETE: return label("Scan complete. %1 BSS", "扫描完成，%1 条结果").arg(state.scan_bss);
#elif defined(WITH_WIFI_JOIN)
        case DRIVER_READY: return label("Checking driver for 30 s", "驱动就绪，观察 30 秒后搜索热点");
#else
        case MODEM_READY: return label("Modem running", "基带运行中");
#endif
        case RADIO_ERROR: return label("Test stopped", "测试异常，已停止检测");
#elif !defined(WITH_USB_NET)
        case AUTH_FAILED: return label("Connection failed", "连接失败，请检查密码");
        case DHCP_FAILED: return label("No IPv4 lease", "未能获取 IPv4 地址");
        case RADIO_ERROR: return label("Radio unavailable", "无线服务异常");
        case RADIO_OFF: return label("Off. Tap for options", "未开启，轻点查看选项");
        case RADIO_STARTING: return label("Starting radio…", "正在启动无线服务…");
#endif
        default:
#ifdef WITH_USB_NET
            return label("Disconnected", "未连接");
#elif defined(WITH_WIFI)
            return label("Starting Wi-Fi…", "正在启动无线网络…");
#else
            return label("Disabled in this build", "此版本未启用无线网络");
#endif
        }
    }

    static void text(QPainter &p, QRect r, const QString &s, int px, QColor color = ink(),
                     int align = Qt::AlignLeft) {
        QFont font("sans-serif");
        font.setPixelSize(px);
        p.setFont(font);
        p.setPen(color);
        p.drawText(r, align | Qt::AlignVCenter | Qt::TextSingleLine,
                   p.fontMetrics().elidedText(s, Qt::ElideRight, r.width()));
    }

    static void pill(QPainter &p, QRect r, const QString &s, bool enabled = true) {
        p.setPen(Qt::NoPen);
        p.setBrush(enabled ? blue() : pale());
        p.drawRoundedRect(r, r.height()/2, r.height()/2);
        text(p, r.adjusted(10, 0, -10, 0), s, 23, enabled ? QColor(Qt::white) : gray(), Qt::AlignCenter);
    }

    static void bar(QPainter &p, int y, int value, int minimum) {
        int w = 420/(6-minimum);
        for (int i = minimum; i <= 5; i++) {
            QRect r(30 + (i-minimum)*w, y, w-4, 56);
            p.fillRect(r, i <= value ? accent() : pale());
            text(p, r, QString::number(i), 23, i <= value ? QColor(Qt::white) : gray(), Qt::AlignCenter);
        }
    }

    void device(QPainter &p) {
        p.fillRect(0, 97, 480, 118, Qt::white);
#ifdef WITH_RETAIL_UI
        text(p, QRect(28, 107, 424, 46), label("Offline session", "离线会话"), 30);
#ifdef WITH_RESIDENT
        text(p, QRect(28, 155, 424, 42), label("Hold Power 2 s for the power menu",
             "按住电源键 2 秒再松开可打开电源管理"), 22, gray());
#else
        text(p, QRect(28, 155, 424, 42), label("Hold Power for 2 s and release to exit",
             "按住电源键 2 秒再松开可退出"), 22, gray());
#endif
#else
        text(p, QRect(28, 107, 384, 46), state.selected.length ?
             displayName(state.selected) : networkTitle(), 30);
        text(p, QRect(28, 155, 384, 42), status(), 23, gray());
#endif
#if defined(WITH_WEB) || defined(WITH_RADIO_TEST)
        text(p, QRect(415, 110, 54, 84), QString::fromUtf8("›"), 48, blue());
#endif
        p.fillRect(0, 232, 480, 184, Qt::white);
        text(p, QRect(28, 247, 260, 43), label("Speaker", "扬声器"), 28);
        text(p, QRect(28, 288, 265, 35), !state.volume ? label("Muted", "已静音") :
             (state.audio == 1 ? (state.pulse ? QString("PulseAudio  /  48 kHz") :
                                     state.direct ? label("Local playback", "本机播放") :
                                                    label("Local tone only", "仅本机提示音")) :
              state.audio == 2 ? label("Playback error", "播放失败") :
                                 label("Starting…", "正在启动…")), 21, gray());
        pill(p, QRect(298, 254, 152, 58), label("Sounds", "试听"),
             online && state.audio && state.link != RADIO_STARTING);
        bar(p, 337, state.volume, 0);
        p.fillRect(0, 433, 480, 173, Qt::white);
        text(p, QRect(28, 444, 415, 54), label("Brightness", "屏幕亮度"), 28);
        bar(p, 506, state.brightness, 1);
#ifdef WITH_RETAIL_UI
        text(p, QRect(28, 565, 418, 37), label("Also in the status menu", "轻点状态栏也可调整亮度和音量"), 20, gray());
#else
        text(p, QRect(28, 565, 418, 37), label("Dims after 1 minute of inactivity", "闲置 1 分钟后自动调暗"), 20, gray());
#endif
        text(p, QRect(28, 621, 430, 50), state.gpu ? QString("Adreno 630  /  Turnip") :
             label("CPU scaling", "CPU 缩放"), 26);
#ifdef WITH_ROM
        pill(p, QRect(28, 675, 424, 60), state.clock_mode == CONFIRMED ?
             label("Date and time", "日期和时间") : label("Confirm local time", "请确认日期和时间"), online);
#elif defined(WITH_RETAIL_UI)
        text(p, QRect(28, 672, 425, 70), label("Data is cleared on restart", "重启后本次会话的数据将清除"), 21, gray());
#else
        text(p, QRect(28, 672, 425, 70), label("Settings last until restart", "重启后不保留设置和密码"), 21, gray());
#endif
        pill(p, QRect(70, 761, 340, 64), label("Done", "完成"));
    }

#ifdef WITH_ROM
    void showClock(QPainter &p) {
        text(p, QRect(25, 95, 430, 48), label("Shanghai  UTC+8", "上海时间  UTC+8"), 28);
        text(p, QRect(25, 145, 430, 46), state.clock_mode == CONFIRMED ?
             label("Applies until restart", "仅本次启动有效") :
#ifdef WITH_EMBEDDED
             label("Check the date and time", "请核对日期和时间"), 22, gray());
#else
             label("Set the time before using HTTPS", "浏览网页前请先校时"), 22, gray());
#endif
        const QString labels[] = {label("Year", "年"), label("Month", "月"), label("Day", "日"),
                                  label("Hour", "时"), label("Minute", "分")};
        for (int i = 0; i < FIELDS; ++i) {
            int y = 209 + 91*i;
            p.fillRect(0, y, 480, 89, Qt::white);
            text(p, QRect(25, y, 119, 89), labels[i], 25);
            pill(p, QRect(149, y+12, 75, 65), QString("-"), !busy);
            text(p, QRect(224, y, 155, 89), QString("%1").arg(local.field[i], 2, 10, QLatin1Char('0')),
                 33, ink(), Qt::AlignCenter);
            pill(p, QRect(379, y+12, 75, 65), QString("+"), !busy);
        }
        text(p, QRect(22, 675, 436, 65), invalid ? label("Unable to set time", "校时未成功") :
             label("Hardware clock stays unchanged", "不会写入硬件时钟，重启后需重新确认"), 21, gray());
        pill(p, QRect(23, 766, 206, 60), label("Cancel", "取消"), !busy);
        pill(p, QRect(250, 766, 206, 60), label("Set time", "确认时间"), online && !busy);
    }
#endif

    void sounds(QPainter &p) {
        const QString names[] = {label("Chat alert", "聊天提示"), label("Nokia tune", "诺基亚铃声"),
            label("Message 1", "信息 1"), label("Calendar 1", "日历 1"),
            label("Clock 1", "时钟 1"), label("Marbles", "弹珠")};
        text(p, QRect(28, 96, 430, 46), !state.volume ? label("Muted", "已静音") :
             label("N9 ringtones", "N9 铃声"), 23, gray());
        bar(p, 148, state.volume, 0);
        for (int i = 0; i < 6; i++) {
            int y = 224 + 83*i;
            p.fillRect(0, y, 480, 81, Qt::white);
            text(p, QRect(26, y, 275, 81), names[i], 26);
            pill(p, QRect(314, y+13, 142, 55), state.track == i+1 ?
                 label("Stop", "停止") : label("Play", "播放"),
                 online && state.volume && (!i || state.pulse || state.direct) && !busy);
        }
        pill(p, QRect(70, 766, 340, 62), label("Back", "返回"));
    }

#ifdef WITH_RADIO_TEST
    void radioPrompt(QPainter &p) {
        const bool off = state.link == RADIO_OFF;
#ifdef WITH_HOST_POWER
        const QString question = label("Paired host test", "配对主机测试");
#else
        const bool onTime = state.seconds_left >= TEST_MIN_SECONDS;
#ifdef WITH_WLAN_DRIVER
        const QString question = label("Start modem and driver?", "启动基带并加载驱动？");
        const QString confirm = label("Confirm load", "确认加载");
        const QString late = label("Less than 120 s left", "剩余不到两分钟，无法加载");
#elif defined(WITH_WIFI_SCAN)
        const QString question = label("Start modem and scan?", "启动基带并扫描 Wi-Fi？");
        const QString confirm = label("Confirm scan", "确认扫描");
        const QString late = label("Less than 150 s left", "剩余不到 150 秒，无法扫描");
#elif defined(WITH_WIFI_JOIN)
        const QString question = label("Start modem and Wi-Fi?", "启动基带和 Wi-Fi？");
        const QString confirm = label("Confirm start", "确认开启");
        const QString late = label("Start window closed", "已超时，本次无法开启");
#else
        const QString question = label("Power on modem?", "确认给基带上电？");
        const QString confirm = label("Power on once", "确认上电");
        const QString late = label("Under a minute remains", "剩余不到一分钟，无法上电");
#endif
#endif
        text(p, QRect(26, 119, 434, 60), off ? question : status(), 30);
        p.fillRect(0, 204, 480, 383, Qt::white);
        const QString lines[] = {
#ifdef WITH_WLAN_DRIVER
            label("Driver only. No scan or connection.", "仅加载驱动，不扫描或连接热点。"),
#elif defined(WITH_WIFI_SCAN)
            label("One passive scan. No connection.", "仅被动扫描一次，不连接热点。"),
#elif defined(WITH_WIFI_JOIN)
            label("Choose one trusted WPA2 hotspot.", "仅手动连接一次可信 WPA2 热点。"),
#elif defined(WITH_WLFW_CHECK)
            label("WLAN firmware only. No scan.", "仅观察 WLAN 固件服务，不扫描。"),
#else
            label("One attempt. No Wi-Fi or data call.", "仅上电一次，不启用 Wi-Fi 或数据连接。"),
#endif
            label("Calibration is copied to RAM only.", "只读复制本机校准数据到内存。"),
            label("The modem may join a cell network.", "基带可能自行注册蜂窝网络。"),
            label("It stays on until the phone restarts.", "上电后基带会运行到自动重启。"),
            label("Keep the USB cable connected.", "请保持 USB 连接。"),
            label("Prior tests crashed the phone.", "此前测试中发生过整机崩溃。"),
        };
        for (int i = 0; i < 6; ++i)
            text(p, QRect(26, 226+56*i, 430, 51), lines[i], 22, i == 5 ? QColor(158, 53, 21) : ink());
#ifdef WITH_HOST_POWER
        text(p, QRect(26, 612, 433, 66), label("One start authorized on the host.", "已由主机授权单次上电。"), 21, gray());
#else
#if defined(WITH_WIFI_SCAN) || defined(WITH_WIFI_JOIN)
        if (off && online && onTime)
            text(p, QRect(26, 685, 430, 55), label("Confirm within %1 s", "确认还剩 %1 秒")
                 .arg(state.seconds_left - TEST_MIN_SECONDS + 1), 24, blue(), Qt::AlignRight);
#endif
        text(p, QRect(26, 612, 433, 66), !online ? status() : off ?
             (onTime ? label("Back leaves the modem off.", "点「返回」可保持基带关闭。") : late) :
#ifdef WITH_WIFI_JOIN
             label("Wait for the list. No saved keys.", "请等待热点列表，密码不会保存。"), 21, gray());
#else
             label("Wait for automatic restart.", "请等待设备自动重启。"), 21, gray());
#endif
        if (off)
            pill(p, QRect(250, 770, 206, 60), confirm, onTime && online && !busy);
#endif
        pill(p, QRect(23, 770, 206, 60), label("Back", "返回"));
    }
#endif

    void networks(QPainter &p) {
#ifdef WITH_WIFI_JOIN
        if (state.link == RADIO_OFF || state.link == RADIO_STARTING || state.link == DRIVER_READY ||
            state.link == RADIO_ERROR || state.link == AUTH_FAILED || state.link == DHCP_FAILED)
            return radioPrompt(p);
#endif
#if defined(WITH_RADIO_TEST) && !defined(WITH_WIFI_JOIN)
        radioPrompt(p);
#elif defined(WITH_USB_NET)
        const bool active = state.link == DHCP || state.link == CONNECTED;
        const bool enabled = online && !busy && state.link != UNAVAILABLE &&
                             (active || state.seconds_left >= 35);
        text(p, QRect(26, 119, 434, 60), status(), 28);
        p.fillRect(0, 204, 480, 341, Qt::white);
        const QString lines[] = {
            label("Use a trusted computer.", "只连接可信的电脑。"),
            label("Share its internet over USB Ethernet.", "电脑需将网络共享给 USB 以太网。"),
            label("The phone requests an IPv4 address.", "点「连接」后手机才会请求地址。"),
            label("The computer can see network traffic.", "电脑可看到经过的网络流量。"),
            label("Wi-Fi and the cellular modem stay off.", "不会开启手机 Wi-Fi 或蜂窝基带。"),
        };
        for (int i = 0; i < 5; ++i)
            text(p, QRect(26, 222+59*i, 430, 54), lines[i], 22, gray());
        pill(p, QRect(54, 586, 372, 65), active ? label("Disconnect", "断开连接") :
             label("Connect", "连接"), enabled);
        if (!active && online && state.seconds_left < 35)
            text(p, QRect(25, 671, 430, 61), label("Session is ending", "本轮即将结束"), 22, gray(), Qt::AlignCenter);
        pill(p, QRect(23, 770, 206, 60), label("Back", "返回"));
        pill(p, QRect(250, 770, 206, 60), label("Read web", "网页阅读"), online && state.link == CONNECTED);
#else
#ifdef WITH_WIFI
        if (state.link == RADIO_OFF || state.link == RADIO_STARTING || state.link == RADIO_ERROR) {
            bool off = state.link == RADIO_OFF;
            bool onTime = state.seconds_left >= 60;
            text(p, QRect(26, 119, 434, 60), off ? label("Enable Wi-Fi?", "开启 Wi-Fi？") : status(), 32);
            p.fillRect(0, 204, 480, 383, Qt::white);
            const QString lines[] = {
                label("Wi-Fi also starts the cellular modem.", "Wi-Fi 会同时启动蜂窝基带。"),
                label("It may register on a mobile network.", "基带可能自行注册蜂窝网络。"),
                label("Calibration is copied to RAM only.", "只读复制校准数据到内存。"),
                label("No automatic join or saved keys.", "不会自动连接或保存密码。"),
                label("The modem stays on until restart.", "断开热点后，基带会运行到重启。"),
                label("A device crash occurred during testing.", "测试中曾发生整机崩溃。"),
            };
            for (int i = 0; i < 6; ++i)
                text(p, QRect(26, 226+56*i, 430, 51), lines[i], 23, i == 5 ? QColor(158, 53, 21) : ink());
            text(p, QRect(26, 612, 433, 66), state.link == RADIO_ERROR ?
                 label("Unable to start. No retry this session.", "启动失败，本次不再重试") :
                 state.link == RADIO_STARTING ? label("Waiting for hardware", "正在等待硬件就绪") :
                 onTime ? label("Optional. You can stay offline.", "可以返回并继续离线使用") :
                 label("Under a minute remains", "剩余不到一分钟，暂不能开启"), 21, gray());
            pill(p, QRect(23, 770, 206, 60), label("Back", "返回"));
            if (off)
                pill(p, QRect(250, 770, 206, 60), label("Enable", "开启 Wi-Fi"), onTime && online && !busy);
            return;
        }
#endif
        bool selected = state.selected.length;
        text(p, QRect(24, 96, 273, 40), selected ? displayName(state.selected) : status(), 24);
        text(p, QRect(24, 137, 270, 36), selected ? status() :
             label("WPA2 Personal only", "仅支持 WPA2 个人版"), 19, gray());
#ifdef WITH_WIFI_JOIN
        if (selected)
            pill(p, QRect(304, 104, 150, 58), label("Disconnect", "断开"), online && !busy);
        else if (!state.scanning)
            text(p, QRect(260, 104, 200, 58), joinTime(), 20, blue(), Qt::AlignRight);
#else
        pill(p, QRect(304, 104, 150, 58), selected ? label("Disconnect", "断开") :
             (state.scanning ? label("Scanning", "扫描中") : label("Scan", "扫描")),
             online && !busy && (selected || !state.scanning));
#endif
        for (int i = 0; i < PerPage && i + offset < state.count; ++i) {
            const network &ap = state.networks[i+offset];
            int y = 186 + 82*i;
            p.fillRect(0, y, 480, 80, Qt::white);
            text(p, QRect(26, y+3, 343, 44), displayName(ap), 25, ap.secure ? ink() : gray());
            text(p, QRect(26, y+42, 345, 32), ap.secure ? QString("WPA2") :
                 label("Unsupported", "不支持此安全类型"), 18, gray());
            for (int j = 0; j < 4; j++)
                p.fillRect(390 + 14*j, y + 51-8*j, 9, 9+8*j,
                           ap.signal_dbm >= -88 + j*11 ? accent() : pale());
        }
        if (!state.count)
            text(p, QRect(24, 316, 432, 68), state.scanning ? status() :
                 label("No networks listed", "暂无可用网络"), 25, gray(), Qt::AlignCenter);
        pill(p, QRect(23, 694, 147, 54), label("Previous", "上一页"), offset > 0);
        text(p, QRect(170, 694, 140, 54), QString("%1 / %2").arg(1+offset/PerPage)
             .arg(qMax(1, (state.count+PerPage-1)/PerPage)), 23, gray(), Qt::AlignCenter);
        pill(p, QRect(310, 694, 147, 54), label("Next", "下一页"), offset+PerPage < state.count);
#ifdef WITH_WIFI_JOIN
        pill(p, QRect(23, 770, 206, 60), label("Back", "返回"));
        if (selected)
            text(p, QRect(232, 770, 228, 60), label("Restart in %1 s", "%1 秒后重启")
                 .arg(state.seconds_left), 21, gray(), Qt::AlignRight);
#elif defined(WITH_WIFI)
        pill(p, QRect(23, 770, 206, 60), label("Back", "返回"));
        pill(p, QRect(250, 770, 206, 60), state.clock_mode == NEEDS_TIME ?
             label("Set time", "确认时间") : label("Read web", "网页阅读"), online && state.link == CONNECTED);
#else
        pill(p, QRect(70, 770, 340, 60), label("Back", "返回"));
#endif
#endif
    }

#ifdef WITH_WEB
    void web(QPainter &p) {
        if (page == Address) {
            text(p, QRect(26, 101, 428, 58), label("Open a page", "打开网页"), 29);
            text(p, QRect(26, 165, 428, 42), label("HTTPS address", "HTTPS 网址"), 23, gray());
            text(p, QRect(26, 279, 434, 62), online && state.link == CONNECTED ?
                 label("Text only. No history or redirects.", "只显示文本，不保存历史，不跟随跳转") :
                 label("Connection lost", "网络已断开"), 20, gray());
            pill(p, QRect(24, 355, 206, 62), label("Cancel", "取消"));
            pill(p, QRect(250, 355, 206, 62), label("Open", "打开"), online && state.link == CONNECTED);
            return;
        }
        text(p, QRect(25, 93, 430, 58), reader.address, 21, gray());
        p.fillRect(0, 157, 480, 530, Qt::white);
        if (!reader.message.isEmpty())
            text(p, QRect(20, 324, 440, 70), reader.message, 22, gray(), Qt::AlignCenter);
        else
            reader.draw(p);
        pill(p, QRect(23, 694, 147, 54), label("Previous", "上一页"), reader.page() > 1);
        if (reader.pages())
            text(p, QRect(170, 694, 140, 54), QString("%1 / %2").arg(reader.page()).arg(reader.pages()),
                 23, gray(), Qt::AlignCenter);
        pill(p, QRect(310, 694, 147, 54), label("Next", "下一页"), reader.page() < reader.pages());
        pill(p, QRect(23, 770, 206, 60), reader.loading() ? label("Cancel", "取消") : label("Back", "返回"));
        pill(p, QRect(250, 770, 206, 60), label("Address", "更改网址"), !reader.loading());
    }
#endif

#if !defined(WITH_WIFI_SCAN) && !defined(WITH_WLAN_DRIVER)
    void password(QPainter &p) {
        text(p, QRect(26, 101, 428, 58), displayName(chosen), 29);
        text(p, QRect(26, 165, 330, 42), label("Wi-Fi password", "无线网络密码"), 23, gray());
        text(p, QRect(355, 165, 97, 42), QString::number(key.length), 21, gray(), Qt::AlignRight);
        p.fillRect(24, 211, 432, 66, Qt::white);
        p.fillRect(24, 274, 432, 3, accent());
        for (unsigned i = 0; i < key.length && i < 22; ++i) {
            p.setBrush(ink());
            p.setPen(Qt::NoPen);
            p.drawEllipse(QRect(37+18*i, 239, 10, 10));
        }
        text(p, QRect(26, 279, 434, 62), expired ? label("Select the network again", "网络已变化，请重新选择") :
             invalid ? label("8–63 ASCII or 64 hex digits", "请输入 8–63 位 ASCII 或 64 位十六进制") :
#ifdef WITH_WIFI_JOIN
             joinTime(), 20, invalid ? QColor(171, 36, 24) : gray());
#else
             label("For this session only", "仅用于本次临时启动"), 20, invalid ? QColor(171, 36, 24) : gray());
#endif
        pill(p, QRect(24, 355, 206, 62), label("Cancel", "取消"));
        bool active = !busy && online && !expired;
#ifdef WITH_WIFI_JOIN
        active = active && canJoin();
#endif
        pill(p, QRect(250, 355, 206, 62), label("Connect", "连接"), active);
        p.fillRect(0, KEYS_Y-8, 480, 854-KEYS_Y+8, QColor(193, 204, 211));
        for (int row = 0; row < 5; ++row)
            for (int col = 0; col < 10; ++col) {
                pad_key k = pad_at(&key, row, col);
                if (!k.code)
                    continue;
                QRect box(k.x+2, k.y+3, k.width-4, KEY_H-6);
                bool active = (held == k.code || (key.shift && k.code == KEY_CASE));
                p.setPen(Qt::NoPen);
                p.setBrush(active ? accent() : (k.code < 32 ? pale() : QColor(Qt::white)));
                p.drawRoundedRect(box, 8, 8);
                QString glyph = k.code == KEY_CASE ? (key.symbols ? QString("ABC") : QString::fromUtf8("↑")) :
                        k.code == KEY_ERASE ? QString::fromUtf8("←") :
                        k.code == KEY_CLEAR ? label("Clear", "清空") :
                        k.code == KEY_SYMBOLS ? (key.symbols ? QString("ABC") : QString("#+=")) :
                        k.code == ' ' ? label("Space", "空格") : QString(QChar(k.code));
                text(p, box, glyph, glyph.size() > 1 ? 22 : 28, active ? QColor(Qt::white) : ink(),
                     Qt::AlignCenter);
            }
    }

#endif
protected:
    void paintEvent(QPaintEvent *) {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
#ifdef WITH_MCOMPOSITOR
        // Unlike the MeeGo Touch clients, this is a plain QWidget.
        // The offscreen self-test still has a logical portrait canvas.
        if (size() == QSize(854, 480)) {
            p.translate(0, 480);
            p.rotate(-90);
        }
#endif
        p.fillRect(0, 0, 480, 854, paper());
        p.fillRect(0, 0, 480, 83, blue());
        text(p, QRect(25, 5, 263, 74), page == Device ? DEVICE_TITLE :
#ifdef WITH_ROM
             page == LocalTime ? label("Date and time", "日期和时间") :
#endif
             page == Sounds ? label("Sounds", "声音") : page == Address || page == Article ?
             label("Reader", "网页阅读") : networkTitle(), 36, Qt::white);
        int left = state.seconds_left;
        if (left)
            text(p, QRect(295, 8, 157, 72), QString("RAM  %1:%2").arg(left/60).arg(left%60, 2, 10,
                 QLatin1Char('0')), 22, Qt::white, Qt::AlignRight);
        if (page == Device)
            device(p);
        else if (page == Networks)
            networks(p);
        else if (page == Sounds)
            sounds(p);
#ifdef WITH_ROM
        else if (page == LocalTime)
            showClock(p);
#endif
#ifdef WITH_WEB
        else if (page == Address || page == Article)
            web(p);
#endif
#if !defined(WITH_WIFI_SCAN) && !defined(WITH_WLAN_DRIVER)
        else
            password(p);
#endif
    }

    static QPoint logicalPosition(QMouseEvent *e) {
#ifdef WITH_MCOMPOSITOR
        return QPoint(479 - e->y(), e->x());
#else
        return e->pos();
#endif
    }
    void mousePressEvent(QMouseEvent *e) {
        start = logicalPosition(e);
#if !defined(WITH_WIFI_SCAN) && !defined(WITH_WLAN_DRIVER)
        held = page == Password ? key_at(&key, start.x(), start.y()) : 0;
        repeat = 0;
        if (held)
            update();
        memset(&pressed, 0, sizeof pressed);
        if (page == Networks && start.y() >= 186 && start.y() < 678) {
            int index = offset + (start.y()-186)/82;
            if (index < state.count)
                pressed = state.networks[index];
        }
#endif
    }
    void mouseReleaseEvent(QMouseEvent *e) {
#ifdef WITH_MCOMPOSITOR
        QMouseEvent logical(e->type(), logicalPosition(e), e->button(), e->buttons(), e->modifiers());
        e = &logical;
#endif
        int x = e->x(), y = e->y();
#if !defined(WITH_WIFI_SCAN) && !defined(WITH_WLAN_DRIVER)
        if (page == Password && held) {
            if (held == key_at(&key, x, y) && (held != KEY_ERASE || repeat < 5)) {
                password_key(&key, held);
                invalid = false;
            }
            held = repeat = 0;
            update();
            return;
        }
#endif
#ifdef WITH_WEB
        if (page == Article && start.y() > 157 && start.y() < 687 &&
            qAbs(y-start.y()) > qMax(64, qAbs(x-start.x()))) {
            reader.move(y < start.y() ? 1 : -1);
            update();
            return;
        }
#endif
        if ((e->pos()-start).manhattanLength() > 32 || !QRect(0, 0, 480, 854).contains(e->pos()))
            return;
        if (page == Device) {
            if (QRect(70, 761, 340, 64).contains(e->pos()))
                close();
#if defined(WITH_WEB) || defined(WITH_RADIO_TEST)
            else if (y >= 97 && y < 215)
                navigate(Networks);
#endif
            else if (online && x >= 30 && x < 450) {
                if (y >= 337 && y < 393)
                    issue(SET_VOLUME, (x-30)/70);
                else if (y >= 506 && y < 562)
                    issue(SET_BRIGHTNESS, 1+(x-30)/84);
                else if (QRect(298, 254, 152, 58).contains(e->pos()) && state.audio &&
                         state.link != RADIO_STARTING)
                    navigate(Sounds);
            }
#ifdef WITH_ROM
            if (online && QRect(28, 675, 424, 60).contains(e->pos()))
                navigate(LocalTime);
        } else if (page == LocalTime) {
            if (busy)
                return;
            if (QRect(23, 766, 206, 60).contains(e->pos()))
                navigate(clockBack);
            else if (QRect(250, 766, 206, 60).contains(e->pos()) && online)
                issue(SET_CLOCK);
            else if (y >= 209 && y < 664 && (y-209)%91 >= 12 && (y-209)%91 < 77) {
                if ((x >= 149 && x < 224) || (x >= 379 && x < 454)) {
                    civil_step(&local, (y-209)/91, x < 224 ? -1 : 1);
                    invalid = false;
                    update();
                }
            }
#endif
        } else if (page == Sounds) {
            if (QRect(70, 766, 340, 62).contains(e->pos()))
                navigate(Device);
            else if (online && QRect(30, 148, 420, 56).contains(e->pos()))
                issue(SET_VOLUME, (x-30)/70);
            else if (online && state.volume && y >= 224 && y < 722) {
                int track = (y-224)/83;
                if (!track || state.pulse || state.direct)
                    issue(state.track == track+1 ? STOP_TONE : CHIME, track);
            }
#ifdef WITH_WEB
        } else if (page == Address) {
            if (QRect(24, 355, 206, 62).contains(e->pos()))
                navigate(Networks);
            else if (QRect(250, 355, 206, 62).contains(e->pos()) && online && state.link == CONNECTED) {
                reader.open(edit.text());
                navigate(Article);
            }
        } else if (page == Article) {
            if (QRect(23, 770, 206, 60).contains(e->pos()))
                navigate(Networks);
            else if (QRect(250, 770, 206, 60).contains(e->pos()) && !reader.loading())
                navigate(Address);
            else if (QRect(23, 694, 147, 54).contains(e->pos()))
                reader.move(-1);
            else if (QRect(310, 694, 147, 54).contains(e->pos()))
                reader.move(1);
            update();
#endif
        } else if (page == Networks) {
#if defined(WITH_RADIO_TEST) && !defined(WITH_WIFI_JOIN)
            if (QRect(23, 770, 206, 60).contains(e->pos()))
                navigate(Device);
#ifndef WITH_HOST_POWER
            const QRect confirm(250, 770, 206, 60);
            if (online && !busy && state.link == RADIO_OFF && state.seconds_left >= TEST_MIN_SECONDS &&
                confirm.contains(start) && confirm.contains(e->pos()))
#ifdef WITH_WLAN_DRIVER
                issue(TEST_WLAN_DRIVER);
#elif defined(WITH_WIFI_SCAN)
                issue(TEST_WIFI_SCAN);
#else
                issue(TEST_MODEM);
#endif
#endif
#elif defined(WITH_USB_NET)
            QRect toggle(54, 586, 372, 65);
            if (QRect(23, 770, 206, 60).contains(e->pos()))
                navigate(Device);
            else if (online && !busy && toggle.contains(e->pos()) && toggle.contains(start)) {
                if (state.link == DHCP || state.link == CONNECTED)
                    issue(DISCONNECT_USB);
                else if (state.link != UNAVAILABLE && state.seconds_left >= 35)
                    issue(CONNECT_USB);
            } else if (online && state.link == CONNECTED && QRect(250, 770, 206, 60).contains(e->pos()))
                navigate(Address);
#else
            int index = offset + (y-186)/82;
            if (QRect(23, 770, 206, 60).contains(e->pos()))
                navigate(Device);
#ifdef WITH_WIFI
            else if (state.link == RADIO_OFF || state.link == RADIO_STARTING || state.link == RADIO_ERROR) {
                if (state.link == RADIO_OFF && online && state.seconds_left >= 60 && !busy &&
                    QRect(250, 770, 206, 60).contains(e->pos()) &&
                    QRect(250, 770, 206, 60).contains(start))
                    issue(ENABLE_WIFI);
            } else if (QRect(250, 770, 206, 60).contains(e->pos()) && online && state.link == CONNECTED) {
#ifdef WITH_ROM
                if (state.clock_mode == NEEDS_TIME)
                    navigate(LocalTime);
                else
#endif
                    navigate(Address);
            }
#endif
#ifdef WITH_WIFI_JOIN
            else if (state.link == RADIO_OFF && online && !busy && state.seconds_left >= TEST_MIN_SECONDS &&
                     QRect(250, 770, 206, 60).contains(e->pos()) && QRect(250, 770, 206, 60).contains(start))
                issue(TEST_WIFI_JOIN);
            else if (state.selected.length && online && !busy && QRect(304, 104, 150, 58).contains(e->pos()) &&
                     QRect(304, 104, 150, 58).contains(start))
                issue(FORGET);
            else if (!canJoin())
                return;
#else
            else if (QRect(304, 104, 150, 58).contains(e->pos()) && online &&
                     (state.selected.length || !state.scanning))
                issue(state.selected.length ? FORGET : SCAN);
#endif
            else if (y >= 186 && y < 678 && index < state.count && state.networks[index].secure &&
                     online && !busy) {
                /* A scan may have replaced this row while the finger was down. */
                if (!same_network(&pressed, &state.networks[index]))
                    return;
                chosen = pressed;
                navigate(Password);
            } else if (QRect(23, 694, 147, 54).contains(e->pos()) && offset)
                offset -= PerPage;
            else if (QRect(310, 694, 147, 54).contains(e->pos()) && offset+PerPage < state.count)
                offset += PerPage;
#endif
            update();
        }
#if !defined(WITH_WIFI_SCAN) && !defined(WITH_WLAN_DRIVER)
        else if (QRect(24, 355, 206, 62).contains(e->pos()))
            navigate(Networks);
        else if (QRect(250, 355, 206, 62).contains(e->pos()) && online &&
                 QRect(250, 355, 206, 62).contains(start))
            issue(JOIN);
#endif
    }

    bool event(QEvent *e) {
        if (e->type() == QEvent::WindowDeactivate && page == Password)
            navigate(Networks);
        return QWidget::event(e);
    }

    void timerEvent(QTimerEvent *) {
#if !defined(WITH_WIFI_SCAN) && !defined(WITH_WLAN_DRIVER)
        if (page == Password && held == KEY_ERASE && ++repeat >= 5 && key.length) {
            password_key(&key, KEY_ERASE);
            invalid = false;
            update();
        }
#endif
        receive();
#ifdef WITH_WEB
        if (reader.poll())
            update();
#endif
        if (++ticks % 10 == 0 && isActiveWindow())
            issue(QUERY);
    }

public:
    Settings() : page(Device), edit(this), fd(-1), ticks(0), age(0), offset(0),
                 online(false), invalid(false), busy(false), expired(false) {
#ifdef WITH_ROM
        civil_from_utc(&local, (uint32_t)time(NULL));
        applying = false;
        clockBack = Device;
#endif
        memset(&state, 0, sizeof state);
        memset(&chosen, 0, sizeof chosen);
        memset(&pressed, 0, sizeof pressed);
        memset(&key, 0, sizeof key);
        held = repeat = 0;
        resize(480, 854);
        setWindowTitle(DEVICE_TITLE);
        edit.hide();
        edit.setGeometry(24, 211, 432, 66);
        edit.setMaxLength(1024);
        edit.setInputMethodHints(Qt::ImhUrlCharactersOnly | Qt::ImhNoPredictiveText | Qt::ImhNoAutoUppercase);
        edit.setContextMenuPolicy(Qt::NoContextMenu);
        edit.setStyleSheet("QLineEdit { font-size: 28px; color: #19262f; background: white; "
                           "border: 2px solid #008fc7; border-radius: 12px; padding: 6px; }");
        issue(QUERY);
        startTimer(100);
    }
    ~Settings() {
        erase_secret(&key, sizeof key);
        if (fd >= 0)
            ::close(fd);
        edit.setText(QString());
    }

    /* Render hidden widgets to private, disposable memory. No window mapping,
     * input injection, Wi-Fi commands, screen capture or pixel export. */
    int check() {
        for (int i = 0; i < 50 && fd >= 0; i++) {
            usleep(50000);
            receive();
        }
#ifdef WITH_RESIDENT
        if (!online || (!state.seconds_left && access("/run/resident", F_OK)))
#else
        if (!online || !state.seconds_left)
#endif
            return 2;
        QImage sample(size(), QImage::Format_RGB32);
        if (sample.isNull())
            return 3;
#ifdef WITH_ROM
        if (!session_time(civil_to_utc(&local)) || state.clock_mode == FROM_HOST)
            return 18;
#endif
#ifdef WITH_RADIO_TEST
        page = Networks;
        render(&sample);
        if (state.link != RADIO_OFF || sample.pixel(12, 355) != qRgb(255, 255, 255) ||
#ifdef WITH_HOST_POWER
            sample.pixel(285, 800) == qRgb(0, 116, 178))
#else
            sample.pixel(285, 800) != qRgb(0, 116, 178))
#endif
            return 21;
        const int last = Sounds;
#elif defined(WITH_WEB)
        if (!reader.check())
            return 16;
#ifdef WITH_USB_NET
        page = Networks;
        render(&sample);
        if (sample.pixel(12, 355) != qRgb(255, 255, 255) || state.link == UNAVAILABLE)
            return 20;
#else
        if (state.link == RADIO_OFF) {
            page = Networks;
            render(&sample);
            if (sample.pixel(12, 355) != qRgb(255, 255, 255) ||
                sample.pixel(285, 800) != qRgb(0, 116, 178))
                return 19;
        }
#endif
        const int last = Article;
#elif defined(WITH_ROM)
        const int last = LocalTime;
#else
        const int last = Sounds;
#endif
        for (int i = Device; i <= last; ++i) {
            page = Page(i);
#if defined(WITH_USB_NET) || defined(WITH_WIFI_SCAN) || defined(WITH_WLAN_DRIVER)
            if (page == Password)
                continue;
#endif
            render(&sample);
            QRgb bottom = page == Password ? qRgb(193, 204, 211) : qRgb(239, 242, 244);
            if (sample.pixel(3, 3) != qRgb(0, 116, 178) || sample.pixel(3, 851) != bottom)
                return 4 + i;
            if (page == Password && (sample.pixel(10, KEYS_Y+35) != qRgb(255, 255, 255) ||
                sample.pixel(10, KEYS_Y+4*KEY_H+35) != qRgb(211, 222, 227)))
                return 17;
            bool title = false;
            for (int y = 8; y < 75; y++)
                for (int x = 25; x < 245; x++)
                    title |= sample.pixel(x, y) == qRgb(255, 255, 255);
            if (!title)
                return 8 + i;
        }
        return qApp->inputContext() ? 0 : 12;
    }
};

int main(int argc, char **argv) {
    QApplication app(argc, argv);
    Settings settings;
    if (argc == 2 && !strcmp(argv[1], "--check"))
        return settings.check();
#ifdef WITH_MCOMPOSITOR
    settings.resize(854, 480);
#endif
    settings.showFullScreen();
    return app.exec();
}
