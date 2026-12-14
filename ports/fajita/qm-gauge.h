/* Nokia's battery daemon is absent. Read the same live fuel gauge in
 * both the battery applet and sysuid's independent notification path. */
#include <qmsystem2/qmbattery.h>
#include "battery_gauge.h"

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
