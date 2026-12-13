/* The PR1.3 QmBattery backend requires Nokia's battery management daemon.
 * Supply just the read methods used by the original battery applet in DCP.
 * Do not infer battery health, charger current or duration from percentage. */
#include <qmsystem2/qmbattery.h>
#include <QtSystemInfo/qsystemdeviceinfo.h>
#include <unistd.h>
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>
#include "battery_gauge.h"

__attribute__((constructor)) static void local_only() { unsetenv("LD_PRELOAD"); }

/* Nokia sysinfo does not describe this board. Only use the public model
 * already checked by init. Do not query or manufacture radio identifiers. */
QString QtMobility::QSystemDeviceInfo::model() {
    QFile file(QLatin1String("/proc/device-tree/model"));
    if (file.open(QIODevice::ReadOnly) && file.read(64) == QByteArray("OnePlus 6T\0", 11))
        return QLatin1String("OnePlus 6T");
    return QString();
}

QString QtMobility::QSystemDeviceInfo::manufacturer() {
    return model().isEmpty() ? QString() : QString::fromLatin1("OnePlus");
}

/* The applet has two descriptions for battery wear. Its default when
 * ConditionUnknown is returned is "good". Use PR1.3's own unknown label. */
QString qtTrId(const char *id, int n) {
    typedef QString (*Translate)(const char *, int);
    static Translate translate = reinterpret_cast<Translate>(dlsym(RTLD_NEXT, "_Z6qtTrIdPKci"));
    if (!translate)
        _exit(126);
    if (id && !strcmp(id, "qtn_ener_condition_good"))
        id = "qtn_comm_content_unknown";
    return translate(id, n);
}

using MeeGo::QmBattery;

int QmBattery::getRemainingCapacityPct() const {
    int level;
    bool charging;
    return gauge(level, charging) ? level : -1;
}

QmBattery::BatteryState QmBattery::getBatteryState() const {
    int level = getRemainingCapacityPct();
    if (level < 0)
        return StateError;
    if (level == 100)
        return StateFull;
    if (level == 0)
        return StateEmpty;
    return level <= 15 ? StateLow : StateOK;
}

QmBattery::ChargingState QmBattery::getChargingState() const {
    int level;
    bool charging;
    return gauge(level, charging) && charging ? StateCharging : StateNotCharging;
}

QmBattery::ChargerType QmBattery::getChargerType() const { return Unknown; }
QmBattery::BatteryCondition QmBattery::getBatteryCondition() const { return ConditionUnknown; }
int QmBattery::getRemainingChargingTime() const { return -1; }
int QmBattery::getRemainingIdleTime(RemainingTimeMode) const { return -1; }
int QmBattery::getRemainingTalkTime(RemainingTimeMode) const { return -1; }
