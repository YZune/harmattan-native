/* RX-71's BME driver uses different charger and fuel gauge chips.
 * Keep PR1.3 libbmeipc on both sides of a read-only local endpoint. */
#include "bme-status.h"
#include <QSocketNotifier>
#include <QEvent>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <signal.h>
#include <poll.h>
#include <fcntl.h>
#include <errno.h>
#include <string.h>

extern "C" {
int bmeipc_getcookie(int);
int bmeipc_recv(int, void *, int);
int bmeipc_reply(int, int, const void *, int);
}

static bool battery_stat(bme_status &out) {
    int level;
    bool charging;
    QFile supply(QLatin1String("/sys/class/power_supply/pmi8998-charger/online"));
    if (!gauge(level, charging))
        return false;
    QByteArray online = supply.open(QIODevice::ReadOnly) ? supply.read(8).trimmed() : QByteArray();
    bool valid = false;
    int uv = read_value("voltage_now").toInt(&valid);
    if (!valid || uv <= 0 || !bme_status_read(&out, level, charging,
            online == "1" ? 1 : online == "0" ? 0 : -1, read_value("capacity_level").constData()))
        return false;
    out.value[BME_VOLTAGE_MV] = uv / 1000;
    return true;
}

/* The original plugin watches the event file by inode. Publish a single
 * record without replacing that inode or touching any power_supply node. */
static bool report_battery(const bme_events &events, bool create) {
    int flags = O_WRONLY | O_CLOEXEC | O_NOFOLLOW | (create ? O_CREAT | O_EXCL : 0);
    int fd = open("/tmp/.bmeevt", flags, 0600);
    if (fd < 0)
        return false;
    bool ok = write(fd, &events, sizeof events) == sizeof events;
    return !close(fd) && ok;
}

class BatterySocket : public QSocketNotifier {
    const bme_status &published;
    bool ready;

    bool receive() {
        int fd = socket();
        /* libbmeipc polls for up to five seconds. Only dispatch a complete
         * local writev packet while the reply buffer is writable. */
        struct pollfd io = {fd, POLLIN | POLLOUT, 0};
        uint32_t packet[4];
        if (poll(&io, 1, 0) != 1 || io.revents != (POLLIN | POLLOUT))
            return false;
        ssize_t n = recv(fd, packet, sizeof packet, MSG_DONTWAIT | MSG_PEEK);
        if ((n != 12 && n != 16) || packet[1] != (unsigned)n - 8)
            return false;
        if (!ready) {
            ready = n == 16 && bmeipc_getcookie(fd) == 0;
            return ready;
        }
        uint32_t request[2];
        int length = bmeipc_recv(fd, request, sizeof request);
        if (length <= 0)
            return false;
        if (length == 4 && request[0] == 0x8003) {
            /* Serve one sample to all clients, including subscribers
             * awakened by the sequence file for this exact reading. */
            return bmeipc_reply(fd, 0, &published, sizeof published) == sizeof published;
        }
        return bmeipc_reply(fd, -ENOTSUP, 0, 0) >= 0;
    }
    bool event(QEvent *ev) {
        if (ev->type() != QEvent::SockAct)
            return QSocketNotifier::event(ev);
        if (!parent()) {
            int client = ::accept(socket(), NULL, NULL);
            if (client >= 0) {
                if (children().size() >= 12 || fcntl(client, F_SETFD, FD_CLOEXEC) ||
                    fcntl(client, F_SETFL, O_NONBLOCK)) {
                    close(client);
                    return true;
                }
                new BatterySocket(client, published, this);
            }
        } else if (!receive()) {
            setEnabled(false);
            deleteLater();
        }
        return true;
    }
public:
    BatterySocket(int fd, const bme_status &status, QObject *owner = 0)
        : QSocketNotifier(fd, QSocketNotifier::Read, owner), published(status), ready(false) {}
    ~BatterySocket() {
        setEnabled(false);
        close(socket());
    }
    static int listen_local() {
        struct sockaddr_un addr = {};
        addr.sun_family = AF_UNIX;
        strcpy(addr.sun_path, "/tmp/.bmesrv");
        int fd = ::socket(AF_UNIX, SOCK_STREAM|SOCK_NONBLOCK|SOCK_CLOEXEC, 0);
        if (fd < 0)
            return -1;
        mode_t mask = umask(0077);
        bool ok = getuid() == 1000 && !bind(fd, (struct sockaddr *)&addr, sizeof addr) &&
                  !listen(fd, 8);
        umask(mask);
        if (!ok) {
            close(fd);
            return -1;
        }
        return fd;
    }
};
