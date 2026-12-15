/* ARM32 Qt 4 client and provider on the isolated RAM session bus.
 * PR1.3 reads the desktop gauge via BME. Driver probes without the
 * desktop still expose the direct ContextKit properties.
 * On the fixed portrait X server, report the logical top edge to Swipe.
 * Do not extrapolate time, signal strength or other unavailable properties. */
#include <QCoreApplication>
#include "battery_gauge.h"
#include <QTimerEvent>
#include <QVariant>
#include <contextprovider/context/service.h>
#include <contextprovider/context/property.h>
#include <contextsubscriber/contextproperty.h>
#include <stdio.h>
#include <unistd.h>
#ifdef WITH_MCOMPOSITOR
#include <qmsystem2/qmbattery.h>
#include <QDBusConnectionInterface>
#include <QDBusReply>
#include "bme-socket.h"
#endif

static const char *const percentage = "Battery.ChargePercentage";
static const char *const bars = "Battery.ChargeBars";
static const char *const charging = "Battery.IsCharging";
#ifdef WITH_MCOMPOSITOR
static const char *const top = "Screen.TopEdge";
#endif

#ifdef WITH_WIFI
static const char *const network_state = "Internet.NetworkState";
static const char *const network_type = "Internet.NetworkType";
static const char *const wlan = "System.WlanEnabled";
#endif

class Power : public QObject {
    ContextProvider::Service service;
#ifdef WITH_MCOMPOSITOR
    ContextProvider::Property orientation;
    bme_events events;
    bme_status previous;
#else
    ContextProvider::Property percent, pair, plugged;
    int previous;
    bool last_state;
#endif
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
    bool read_gauge() {
#ifdef WITH_MCOMPOSITOR
        bme_status current;
        if (!battery_stat(current))
            return false;
        if (bme_changed(&events, &previous, &current)) {
            if (!report_battery(events, false))
                return false;
            previous = current;
        }
#else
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
#endif
        return true;
    }
    void timerEvent(QTimerEvent *) {
        if (!read_gauge())
            QCoreApplication::exit(2);
    }

  public:
    Power()
        : service(QDBusConnection::SessionBus, "org.harmattan.Fajita.Power", false),
#ifdef WITH_MCOMPOSITOR
          orientation(service, top), events(), previous() {}
#else
          percent(service, percentage), pair(service, bars), plugged(service, charging),
#ifdef WITH_WIFI
          link(service, network_state), transport(service, network_type),
          adhoc(service, "Internet.NetworkWlanAdhoc"), enabled(service, wlan),
#endif
          previous(-1), last_state(false) {}
#endif
    bool begin() {
        if (!service.start())
            return false;
#ifdef WITH_MCOMPOSITOR
        if (!battery_stat(previous) || !report_battery(events, true))
            return false;
        orientation.setValue(QString::fromLatin1("left"));
#else
        if (!read_gauge())
            return false;
#endif
        return startTimer(1500) > 0;
    }
};

#ifdef WITH_MCOMPOSITOR
/* Only the one-shot subscriber runs this check. QtSystemInfo reads the
 * same single public key from PR1.3 sysinfo_service on the private bus. */
static bool check_board() {
    const QString service = QLatin1String("com.nokia.SystemInfo");
    const QString path = QLatin1String("/com/nokia/SystemInfo");
    const QString product = QLatin1String("/component/product-name");
    QDBusConnection bus = QDBusConnection::systemBus();
    if (!bus.interface())
        return false;
    QDBusMessage request = QDBusMessage::createMethodCall(service, path, service,
                                                         QLatin1String("GetConfigValue"));
    request << product;
    QDBusMessage response = bus.call(request, QDBus::Block, 1500);
    QDBusReply<QByteArray> model = response;
    QDBusMessage list = bus.call(QDBusMessage::createMethodCall(service, path, service,
                                 QLatin1String("GetConfigKeys")), QDBus::Block, 1500);
    QDBusReply<QStringList> keys = list;
    QDBusReply<QString> owner = bus.interface()->serviceOwner(service);
    if (!model.isValid() || model.value() != QByteArray("OnePlus 6T") ||
        !keys.isValid() || keys.value() != (QStringList() << product) ||
        !owner.isValid() || !owner.value().startsWith(QLatin1Char(':')) ||
        response.service() != owner.value() || list.service() != owner.value())
        return false;
    QDBusReply<uint> pid = bus.interface()->servicePid(owner.value());
    QDBusReply<uint> uid = bus.interface()->serviceUid(owner.value());
    if (!pid.isValid() || pid.value() < 2 || !uid.isValid() || uid.value() != 1000 ||
        QFile::symLinkTarget(QString::fromLatin1("/proc/%1/exe").arg(pid.value())) !=
            QLatin1String("/usr/bin/sysinfo_service"))
        return false;
    printf("SYSTEM_INFO /usr/bin/sysinfo_service pid=%u uid=%u keys=1 model_bytes=%d\n",
           pid.value(), uid.value(), model.value().size());
    return true;
}

/* Verify the stock Settings API separately from the ContextKit plugin.
 * A successful return requires the live gauge and both PR1.3 readers. */
static bool check_battery(const bme_status &raw) {
    using MeeGo::QmBattery;
    QmBattery battery;
    int level = battery.getRemainingCapacityPct();
    int state = battery.getBatteryState();
    int charging = battery.getChargingState();
    if (level != raw.value[BME_PERCENT] || state != raw.value[BME_STATE] ||
        charging != raw.value[BME_CHARGING] || battery.getChargerType() != QmBattery::Unknown ||
        battery.getBatteryCondition() != QmBattery::ConditionUnknown ||
        battery.getRemainingChargingTime() >= 0 ||
        battery.getRemainingIdleTime(QmBattery::NormalMode) >= 0 ||
        battery.getRemainingTalkTime(QmBattery::NormalMode) >= 0)
        return false;
    printf("BME verified capacity=%d charging=%d state=%d wear=unknown estimates=unknown\n",
           level, charging, state);
    return true;
}
#endif

/* A separate process must recover the actual gauge values through the
 * unmodified subscriber library, without direct access to the provider. */
static int check() {
#ifdef WITH_MCOMPOSITOR
    if (!check_board())
        return 6;
#endif
    ContextProperty percent(percentage), pair(bars), plugged(charging);
#ifdef WITH_MCOMPOSITOR
    ContextProperty low("Battery.LowBattery");
    low.subscribe();
    ContextProperty orientation(top);
    orientation.subscribe();
#endif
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
        const QVariantList charge = pair.value().toList();
        int level;
        bool state;
#ifdef WITH_MCOMPOSITOR
        bme_status raw;
        if (!battery_stat(raw))
            return 4;
        level = raw.value[BME_PERCENT];
        state = raw.value[BME_CHARGING];
        // battery-1 suppresses the charging animation at full capacity.
        bool indicator = state && raw.value[BME_STATE] != BME_FULL;
#else
        if (!gauge(level, state)) {
            usleep(50000);
            continue;
        }
        bool indicator = state;
#endif
        if (
#ifdef WITH_WIFI
            radio.value().isValid() && !radio.value().toBool() &&
            link.value().toString() == "disconnected" &&
#endif
#ifdef WITH_MCOMPOSITOR
            orientation.value().toString() == "left" && low.value().isValid() &&
            low.value().toBool() == (raw.value[BME_STATE] == BME_LOW) &&
#endif
            percent.value().isValid() && charge.size() == 2 && plugged.value().isValid() &&
            percent.value().toInt() == level && charge.at(0).toInt() == level &&
            charge.at(1).toInt() == 100 && plugged.value().toBool() == indicator) {
#ifdef WITH_MCOMPOSITOR
            if (!check_battery(raw))
                return 5;
#endif
            printf("CONTEXT verified capacity=%d charging=%d\n", level, indicator ? 1 : 0);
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
#ifdef WITH_MCOMPOSITOR
    signal(SIGPIPE, SIG_IGN);
    int endpoint = BatterySocket::listen_local();
    if (endpoint < 0)
        return 8;
    BatterySocket battery(endpoint);
#endif
    Power power;
    return power.begin() ? app.exec() : 2;
}
