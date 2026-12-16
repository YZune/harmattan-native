/* Private libhal transport for the single PR1.3 battery add-on. */
#define BATTERY_ADDON "/usr/lib/hal/hald-addon-bme"
#define BATTERY_UDI "/org/freedesktop/Hal/devices/bme"
#define BATTERY_SOCKET "/tmp/fajita-battery-hal"
#define BATTERY_ADDRESS "unix:path=" BATTERY_SOCKET
