/* ARM32 Qt 4 client and provider on the isolated RAM session bus.
 * Supply live gauge values and optionally the Wi-Fi link state for sysuid.
 * Do not extrapolate time, signal strength or other unavailable properties. */
#include <QCoreApplication>
#include <QFile>
#include <QTimerEvent>
#include <QVariant>
#include <contextprovider/context/service.h>
#include <contextprovider/context/property.h>
#include <contextsubscriber/contextproperty.h>
#include <stdio.h>
#include <unistd.h>

static const char *const percentage = "Battery.ChargePercentage";
static const char *const bars = "Battery.ChargeBars";
static const char *const charging = "Battery.IsCharging";

#ifdef WITH_WIFI
static const char *const network_state = "Internet.NetworkState";
static const char *const network_type = "Internet.NetworkType";
static const char *const wlan = "System.WlanEnabled";
#endif

static QByteArray read_value(const char *key) {
    QFile input(QString::fromLatin1("/sys/class/power_supply/bq27411-0/") + key);
    return input.open(QIODevice::ReadOnly) ? input.read(48).trimmed() : QByteArray();
}

static bool gauge(int &level, bool &is_charging) {
    bool valid = false;
    QByteArray state = read_value("status");
    level = read_value("capacity").toInt(&valid);
    if (!valid || level < 0 || level > 100 ||
        !(state == "Charging" || state == "Full" || state == "Discharging" ||
          state == "Not charging"))
        return false;
    is_charging = state == "Charging";
    return true;
}

class Power : public QObject {
    ContextProvider::Service service;
    ContextProvider::Property percent, pair, plugged;
#ifdef WITH_WIFI
    ContextProvider::Property link, transport, adhoc, enabled;
    QByteArray last_link;

    void update_link() {
        QFile input("/run/wifi-state");
        QByteArray value = input.open(QIODevice::ReadOnly) ? input.read(16).trimmed() : QByteArray();
        if (value != "connected" && value != "connecting" && value != "disconnected")
            value = "off";
        if (last_link == value)
            return;
        last_link = value;
        bool on = value != "off";
        enabled.setValue(on);
        adhoc.setValue(false);
        if (value == "connecting" || value == "connected")
            transport.setValue(QString::fromLatin1("WLAN"));
        else
            transport.unsetValue();
        link.setValue(QString::fromLatin1(on ? value.constData() : "disconnected"));
    }
#endif
    int previous;
    bool last_state;

    bool read_gauge() {
#ifdef WITH_WIFI
        update_link();
#endif
        int level;
        bool state;
        if (!gauge(level, state)) {
            percent.unsetValue();
            pair.unsetValue();
            plugged.unsetValue();
            return false;
        }
        if (level != previous || state != last_state) {
            QVariantList charge;
            charge << level << 100;
            percent.setValue(level);
            pair.setValue(charge);
            plugged.setValue(state);
            previous = level;
            last_state = state;
            printf("PROVIDER capacity=%d charging=%d\n", level, state ? 1 : 0);
            fflush(stdout);
        }
        return true;
    }
    void timerEvent(QTimerEvent *) {
        if (!read_gauge())
            QCoreApplication::exit(2);
    }

  public:
    Power()
        : service(QDBusConnection::SessionBus, "org.harmattan.Fajita.Power", false),
          percent(service, percentage), pair(service, bars), plugged(service, charging),
#ifdef WITH_WIFI
          link(service, network_state), transport(service, network_type),
          adhoc(service, "Internet.NetworkWlanAdhoc"), enabled(service, wlan),
#endif
          previous(-1), last_state(false) {}
    bool begin() {
        if (!service.start() || !read_gauge())
            return false;
        return startTimer(1500) > 0;
    }
};

/* A separate process must recover the actual gauge values through the
 * unmodified subscriber library, without direct access to the provider. */
static int check() {
    ContextProperty percent(percentage), pair(bars), plugged(charging);
#ifdef WITH_WIFI
    ContextProperty radio(wlan), link(network_state);
    radio.subscribe();
    link.subscribe();
#endif
    percent.subscribe();
    pair.subscribe();
    plugged.subscribe();
    for (int i = 0; i < 65; ++i) {
        QCoreApplication::processEvents();
        int level;
        bool state;
        const QVariantList charge = pair.value().toList();
        if (
#ifdef WITH_WIFI
            radio.value().isValid() && !radio.value().toBool() &&
            link.value().toString() == "disconnected" &&
#endif
            percent.value().isValid() && charge.size() == 2 && plugged.value().isValid() &&
            gauge(level, state) && percent.value().toInt() == level &&
            charge.at(0).toInt() == level && charge.at(1).toInt() == 100 &&
            plugged.value().toBool() == state) {
            printf("CONTEXT verified capacity=%d charging=%d\n", level, state ? 1 : 0);
            return 0;
        }
        usleep(50000);
    }
    fprintf(stderr, "ContextKit did not return the live power properties\n");
    return 3;
}

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    if (app.arguments().size() == 2 && app.arguments().at(1) == "--check")
        return check();
    if (app.arguments().size() != 1)
        return 1;
    Power power;
    return power.begin() ? app.exec() : 2;
}
