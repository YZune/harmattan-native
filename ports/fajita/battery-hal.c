/* PR1.3 libhal normally commits this add-on's properties directly to
 * hald. The RAM desktop has no hardware enumeration or hotplug daemon.
 * Accept one battery object only. The original add-on owns com.nokia.bme,
 * reads BME events and sends the signals used by MCE. */
#define _GNU_SOURCE
#include <dbus/dbus.h>
#include <dbus/dbus-glib-lowlevel.h>
#include <glib.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>
#include "battery-hal.h"

#define DEVICE "org.freedesktop.Hal.Device"
static int ready, peer_pid, percentage = -1, bars = -1, maximum = -1, voltage = -1;
static unsigned int signal_level = 101;
static int reported;

static void report(void) {
    if (!reported && ready && percentage >= 0 && percentage <= 100 &&
        bars == percentage && maximum == 100 && voltage > 0 && signal_level == (unsigned)percentage) {
        printf("BATTERY_HAL pid=%d capacity=%d bars=%d/%d mv=%d signal=%u\n",
               peer_pid, percentage, bars, maximum, voltage, signal_level);
        fflush(stdout);
        reported = 1;
    }
}

static DBusHandlerResult observe(DBusConnection *bus, DBusMessage *msg, void *data) {
    (void)bus;
    (void)data;
    dbus_uint32_t current, full, level;
    if (!dbus_message_get_destination(msg) &&
        dbus_message_is_signal(msg, "com.nokia.bme.signal", "battery_state_changed") &&
        dbus_message_has_path(msg, "/com/nokia/bme/signal") &&
        dbus_message_get_args(msg, NULL, DBUS_TYPE_UINT32, &current, DBUS_TYPE_UINT32, &full,
                              DBUS_TYPE_UINT32, &level, DBUS_TYPE_INVALID) &&
        current == level && full == 100 && level <= 100) {
        signal_level = level;
        report();
    }
    return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;
}

/* Only keep the measured values. In particular a HAL zero for an
 * unavailable capacity in mAh or time estimate is not a measurement. */
static int commit(DBusMessage *msg) {
    DBusMessageIter args, array, item, value;
    if (!dbus_message_has_signature(msg, "a{sv}") || !dbus_message_iter_init(msg, &args))
        return 0;
    dbus_message_iter_recurse(&args, &array);
    while (dbus_message_iter_get_arg_type(&array) != DBUS_TYPE_INVALID) {
        const char *key;
        dbus_message_iter_recurse(&array, &item);
        dbus_message_iter_get_basic(&item, &key);
        dbus_message_iter_next(&item);
        dbus_message_iter_recurse(&item, &value);
        if (strncmp(key, "battery.", 8) && strncmp(key, "maemo.", 6))
            return 0;
        if (dbus_message_iter_get_arg_type(&value) == DBUS_TYPE_INT32) {
            dbus_int32_t number;
            dbus_message_iter_get_basic(&value, &number);
            if (!strcmp(key, "battery.charge_level.percentage"))
                percentage = number;
            else if (!strcmp(key, "battery.charge_level.current"))
                bars = number;
            /* PR1.3 publishes the bar scale as design. The last_full
             * history field can still be zero when the charger is on. */
            else if (!strcmp(key, "battery.charge_level.design"))
                maximum = number;
            else if (!strcmp(key, "battery.voltage.current"))
                voltage = number;
        }
        dbus_message_iter_next(&array);
    }
    return 1;
}

static DBusHandlerResult device(DBusConnection *conn, DBusMessage *msg, void *data) {
    (void)data;
    if (dbus_message_is_signal(msg, DBUS_INTERFACE_LOCAL, "Disconnected"))
        _exit(4);
    if (dbus_message_get_type(msg) != DBUS_MESSAGE_TYPE_METHOD_CALL)
        return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;
    const char *udi;
    if (!dbus_message_has_path(msg, BATTERY_UDI))
        _exit(5);
    if (!ready && dbus_message_is_method_call(msg, DEVICE, "AddonIsReady") &&
        dbus_message_get_args(msg, NULL, DBUS_TYPE_STRING, &udi, DBUS_TYPE_INVALID) &&
        !strcmp(udi, BATTERY_UDI))
        ready = 1;
    else if (!dbus_message_is_method_call(msg, DEVICE, "SetMultipleProperties") || !commit(msg))
        _exit(6);
    DBusMessage *reply = dbus_message_new_method_return(msg);
    if (!reply || !dbus_connection_send(conn, reply, NULL))
        _exit(7);
    dbus_message_unref(reply);
    report();
    return DBUS_HANDLER_RESULT_HANDLED;
}

static void attach(DBusServer *server, DBusConnection *conn, void *data) {
    (void)data;
    struct ucred peer;
    socklen_t length = sizeof peer;
    int fd;
    char file[64], program[128] = {0};
    if (peer_pid || !dbus_connection_get_unix_fd(conn, &fd) ||
        getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &length) || length != sizeof peer ||
        peer.uid != 1000 || peer.gid != 1000 || peer.pid <= 1)
        _exit(8);
    snprintf(file, sizeof file, "/proc/%d/exe", peer.pid);
    if (readlink(file, program, sizeof program-1) <= 0 || strcmp(program, BATTERY_ADDON) ||
        !dbus_connection_add_filter(conn, device, NULL, NULL))
        _exit(9);
    peer_pid = peer.pid;
    dbus_connection_ref(conn);
    dbus_connection_set_exit_on_disconnect(conn, FALSE);
    dbus_connection_setup_with_g_main(conn, NULL);
    dbus_server_disconnect(server);
}

int main(void) {
    if (getuid() != 1000)
        return 1;
    umask(0077);
    DBusConnection *bus = dbus_bus_get_private(DBUS_BUS_SYSTEM, NULL);
    if (!bus || !dbus_connection_add_filter(bus, observe, NULL, NULL))
        return 2;
    dbus_connection_setup_with_g_main(bus, NULL);
    DBusError error = DBUS_ERROR_INIT;
    dbus_bus_add_match(bus, "type='signal',sender='com.nokia.bme',interface='com.nokia.bme.signal',"
                       "member='battery_state_changed',path='/com/nokia/bme/signal'", &error);
    if (dbus_error_is_set(&error))
        return 2;
    DBusServer *server = dbus_server_listen(BATTERY_ADDRESS, NULL);
    const char *methods[] = {"EXTERNAL", NULL};
    if (!server || !dbus_server_set_auth_mechanisms(server, methods))
        return 3;
    dbus_server_set_new_connection_function(server, attach, NULL, NULL);
    dbus_server_setup_with_g_main(server, NULL);
    g_main_loop_run(g_main_loop_new(NULL, FALSE));
    return 10;
}
