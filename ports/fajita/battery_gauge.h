/* Shared read-only view of the 6T fuel gauge for ARM32 clients. */
#include <QFile>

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
