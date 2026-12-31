/* ARM32 Qt 4 client and provider on the isolated RAM session bus.
 * PR1.3 reads the desktop gauge via BME. Driver probes without the
 * desktop still expose the direct ContextKit properties.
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

#ifdef WITH_WIFI
static const char *const network_state = "Internet.NetworkState";
static const char *const network_type = "Internet.NetworkType";
static const char *const wlan = "System.WlanEnabled";
#endif

class Power : public QObject {
#ifdef WITH_MCOMPOSITOR
    bme_events events;
    bme_filter filter;
#else
    ContextProvider::Service service;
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
        bme_sample(&filter, &current);
        bool changed = bme_changed(&events, &filter.status, &current);
        filter.status = current;
        if (changed && !report_battery(events, false))
            return false;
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
#ifdef WITH_MCOMPOSITOR
        : events(), filter() {}
    const bme_status &published() const { return filter.status; }
#else
        : service(QDBusConnection::SessionBus, "org.harmattan.Fajita.Power", false),
          percent(service, percentage), pair(service, bars), plugged(service, charging),
#ifdef WITH_WIFI
          link(service, network_state), transport(service, network_type),
          adhoc(service, "Internet.NetworkWlanAdhoc"), enabled(service, wlan),
#endif
          previous(-1), last_state(false) {}
#endif
    bool begin() {
#ifdef WITH_MCOMPOSITOR
        if (!battery_stat(filter.status) || !report_battery(events, true))
            return false;
#else
        if (!service.start() || !read_gauge())
            return false;
#endif
        return startTimer(1500) > 0;
    }
};

#ifdef WITH_MCOMPOSITOR
static bool info_failure(const char *step, const QDBusError &error = QDBusError()) {
#ifdef PR13_OVERLAY
    /* Qt 4 maps several spawn failures to the same error type. Do not
     * include the reply payload, an arbitrary error string or a bus ID. */
    printf("SYSTEM_INFO_ERROR step=%s type=%d permissions=%d child_exit=%d exec_failed=%d\n",
           step, int(error.type()),
           error.name() == QLatin1String("org.freedesktop.DBus.Error.Spawn.PermissionsInvalid"),
           error.name() == QLatin1String("org.freedesktop.DBus.Error.Spawn.ChildExited"),
           error.name() == QLatin1String("org.freedesktop.DBus.Error.Spawn.ExecFailed"));
#else
    (void)step;
    (void)error;
#endif
    return false;
}

/* Only the one-shot subscriber runs this check. QtSystemInfo reads the
 * same single public key from PR1.3 sysinfo_service on the private bus. */
static bool check_board() {
    const QString service = QLatin1String("com.nokia.SystemInfo");
    const QString path = QLatin1String("/com/nokia/SystemInfo");
    const QString product = QLatin1String("/component/product-name");
    QDBusConnection bus = QDBusConnection::systemBus();
    if (!bus.interface())
        return info_failure("system-bus", bus.lastError());
    QDBusMessage request = QDBusMessage::createMethodCall(service, path, service,
                                                         QLatin1String("GetConfigValue"));
    request << product;
    QDBusMessage response = bus.call(request, QDBus::Block, 1500);
    QDBusReply<QByteArray> model = response;
    QDBusMessage list = bus.call(QDBusMessage::createMethodCall(service, path, service,
                                 QLatin1String("GetConfigKeys")), QDBus::Block, 1500);
    QDBusReply<QStringList> keys = list;
    QDBusReply<QString> owner = bus.interface()->serviceOwner(service);
    if (!model.isValid())
        return info_failure("GetConfigValue", model.error());
    if (model.value() != QByteArray("OnePlus 6T"))
        return info_failure("model");
    if (!keys.isValid() || keys.value() != (QStringList() << product))
        return info_failure("GetConfigKeys", keys.error());
    if (!owner.isValid() || !owner.value().startsWith(QLatin1Char(':')) ||
        response.service() != owner.value() || list.service() != owner.value())
        return info_failure("owner", owner.error());
    QDBusReply<uint> pid = bus.interface()->servicePid(owner.value());
    QDBusReply<uint> uid = bus.interface()->serviceUid(owner.value());
    if (!pid.isValid() || pid.value() < 2)
        return info_failure("pid", pid.error());
    if (!uid.isValid() || uid.value() != 1000)
        return info_failure("uid", uid.error());
    /* The observer stays outside the retail root, in the same PID view. */
#ifdef PR13_OVERLAY
    const QLatin1String program("/run/pr13/merged/usr/bin/sysinfo_service");
#else
    const QLatin1String program("/usr/bin/sysinfo_service");
#endif
    if (QFile::symLinkTarget(QString::fromLatin1("/proc/%1/exe").arg(pid.value())) != program)
        return info_failure("program");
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
            low.value().isValid() && low.value().toBool() == (raw.value[BME_STATE] == BME_LOW) &&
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
#endif
    Power power;
    if (!power.begin())
        return 2;
#ifdef WITH_MCOMPOSITOR
    BatterySocket battery(endpoint, power.published());
#endif
    return app.exec();
}
