/* Board settings, time and volume. PR1.3 MCE owns lock policy and
 * talks directly to sysuid. Follow its indications on the private bus. */
#define _GNU_SOURCE
#include <dbus/dbus.h>
#include <mce/dbus-names.h>
#include <mce/mode-names.h>
#include <gconf/gconf-client.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include "controls.h"
#include "screen.h"

#define DIM_TIME DISPLAY_DIR "/display_dim_timeout"
static DBusConnection *bus;
static GConfClient *config;
static int locked, standby, asleep;

static void notify(unsigned char event) {
    if (send(0, &event, 1, MSG_NOSIGNAL) != 1)
        _exit(3);
}

static void emit(DBusMessage *msg) {
    if (!msg || !dbus_connection_send(bus, msg, NULL))
        _exit(4);
    dbus_message_unref(msg);
}

/* PR1.3 xsession, start-desktop and init-done use runlevel 2 for USER. */
static void startup(const char *member, int level) {
    DBusMessage *msg = dbus_message_new_signal("/com/nokia/startup/signal", "com.nokia.startup.signal", member);
    dbus_int32_t user = 2;
    if (!msg || (level && !dbus_message_append_args(msg, DBUS_TYPE_INT32, &user, DBUS_TYPE_INVALID)))
        _exit(4);
    emit(msg);
}

/* The bus daemon supplies the unique sender. Pass its kernel PID, not a
 * name or a shutdown command, to init for comparison with the child it owns. */
static void shutdown_signal(const char *sender) {
    DBusMessage *query = dbus_message_new_method_call(DBUS_SERVICE_DBUS, DBUS_PATH_DBUS,
                                                      DBUS_INTERFACE_DBUS, "GetConnectionUnixProcessID");
    if (!sender || sender[0] != ':' || !query ||
        !dbus_message_append_args(query, DBUS_TYPE_STRING, &sender, DBUS_TYPE_INVALID))
        _exit(4);
    DBusMessage *reply = dbus_connection_send_with_reply_and_block(bus, query, 1000, NULL);
    dbus_message_unref(query);
    dbus_uint32_t peer = 0;
    if (!reply || !dbus_message_get_args(reply, NULL, DBUS_TYPE_UINT32, &peer, DBUS_TYPE_INVALID) ||
        peer < 2 || write(MODE_STATUS_FD, &peer, sizeof peer) != sizeof peer)
        _exit(4);
    dbus_message_unref(reply);
}

static void mode_signal(DBusMessage *msg) {
    const char *state;
    if (dbus_message_get_destination(msg))
        return; /* accept broadcasts with the installed sender matches only */
    if (dbus_message_is_signal(msg, "com.nokia.dsme.signal", "shutdown_ind") &&
        dbus_message_has_path(msg, "/com/nokia/dsme/signal")) {
        shutdown_signal(dbus_message_get_sender(msg));
        return;
    }
    if (!dbus_message_has_path(msg, MCE_SIGNAL_PATH) ||
        !dbus_message_get_args(msg, NULL, DBUS_TYPE_STRING, &state, DBUS_TYPE_INVALID))
        return;
    if (dbus_message_is_signal(msg, MCE_SIGNAL_IF, MCE_TKLOCK_MODE_SIG)) {
        int on = !strcmp(state, MCE_TK_LOCKED);
        if ((on || !strcmp(state, MCE_TK_UNLOCKED)) && locked != on) {
            locked = on;
            if (!on)
                standby = 0;
            notify(on ? SCREEN_ON : SCREEN_OFF);
        }
    } else if (dbus_message_is_signal(msg, MCE_SIGNAL_IF, MCE_DISPLAY_SIG)) {
        static int low;
        int dim = strcmp(state, MCE_DISPLAY_ON_STRING) != 0;
        asleep = !strcmp(state, MCE_DISPLAY_OFF_STRING);
        if (dim != low) {
            low = dim;
            notify(dim ? SCREEN_LOW : SCREEN_BRIGHT);
        }
    }
    /* Lock and display broadcasts may arrive in either order. */
    if (locked && asleep != standby) {
        standby = asleep;
        notify(asleep ? SCREEN_DIMMED : SCREEN_AWAKE);
    }
}

static int control(const struct request *req, struct controls *reply);
#include "screen_time.h"
#include "main_volume.h"

static void handle_message(DBusMessage *query) {
    if (dbus_message_get_type(query) == DBUS_MESSAGE_TYPE_SIGNAL) {
        mode_signal(query);
        return;
    }
    if (dbus_message_get_type(query) != DBUS_MESSAGE_TYPE_METHOD_CALL)
        return;
    DBusMessage *response = NULL;
    if (dbus_message_has_path(query, TIME_PATH) && dbus_message_has_interface(query, TIME_SERVICE))
        response = clock_query(query);
    /* Tracker has no general file crawler here. Report completion only
     * after any replay fixture transaction has finished. */
    else if (dbus_message_has_path(query, "/org/freedesktop/Tracker1/Miner/Files") &&
             dbus_message_is_method_call(query, "org.freedesktop.Tracker1.Miner", "GetStatus") &&
             dbus_message_has_signature(query, "")
#if defined(DESKTOP_CHECK) || defined(APPS_CHECK)
             && !access("/run/index-ready", R_OK)
#endif
             ) {
        const char *status = "Idle";
        response = dbus_message_new_method_return(query);
        if (!response || !dbus_message_append_args(response, DBUS_TYPE_STRING, &status, DBUS_TYPE_INVALID))
            _exit(4);
    }
    if (dbus_message_get_no_reply(query)) {
        if (response)
            dbus_message_unref(response);
        return;
    }
    emit(response ? response : dbus_message_new_error(query, DBUS_ERROR_UNKNOWN_METHOD,
                                                      "Unavailable in this RAM session"));
}

/* This private socket reports the 6T panel and audio driver state. */
static int control(const struct request *req, struct controls *reply) {
    struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = CONTROL_PATH};
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return 0;
    struct pollfd wait = {fd, POLLIN, 0};
    int ok = !connect(fd, (struct sockaddr *)&addr, sizeof addr) &&
             send(fd, req, sizeof *req, MSG_NOSIGNAL) == sizeof *req &&
             poll(&wait, 1, 100) == 1 &&
             recv(fd, reply, sizeof *reply, MSG_TRUNC) == sizeof *reply &&
             reply->version == CONTROL_VERSION;
    close(fd);
    return ok;
}

/* Run the original updater as the session user. Its application directory
 * is a private mount of session RAM. Do not block input at midnight. */
static int calendar_icon(void) {
    static int day;
    static time_t minute;
    time_t now = time(NULL);
    struct tm local;
    if (now / 60 == minute || !localtime_r(&now, &local))
        return day != 0;
    minute = now / 60;
    if (day == local.tm_mday)
        return 1;
    char *argv[] = {"/bin/sh", "/usr/bin/calendar_update_icon.sh", NULL};
    if (!g_spawn_async(NULL, argv, NULL, G_SPAWN_STDOUT_TO_DEV_NULL | G_SPAWN_STDERR_TO_DEV_NULL,
                       NULL, NULL, NULL, NULL))
        return 0;
    day = local.tm_mday;
    return 1;
}

static void settings(void) {
    if (!calendar_icon())
        _exit(5);
    static int common, timeout, checked;
    int seconds = gconf_client_get_int(config, DIM_TIME, NULL);
    if (screen_delay(seconds) && seconds != timeout) {
        timeout = seconds;
        notify(seconds);
    }
    int value = gconf_client_get_int(config, BRIGHTNESS, NULL);
    if (!valid_brightness(value))
        return;
    struct request req = {.version = CONTROL_VERSION, .action = value == common ? READ_SETTINGS : SET_BRIGHTNESS,
                          .level = value};
    struct controls state;
    if (!control(&req, &state))
        return;
    if (!checked && state.brightness == value && screen_delay(seconds) &&
#ifdef WITH_ROM
        state.clock_mode != FROM_HOST &&
#endif
        (state.seconds_left || !access("/run/resident", F_OK))) {
        notify(SCREEN_CONTROLS);
        checked = 1;
    }
    volume_update(state.volume);
    int level = state.brightness;
    if (valid_brightness(level) && (level == value ||
                  (value == common && gconf_client_set_int(config, BRIGHTNESS, level, NULL)))) {
        if (common != level)
            printf("TK brightness=%d\n", level);
        common = level;
    }
}

int main(void) {
    /* This is a software clock on the already lit 6T panel. Reject a
     * device exposing the separate Nokia panel control used by sysuid. */
    if (getuid() != 1000 || fcntl(MODE_STATUS_FD, F_SETFD, FD_CLOEXEC) ||
        !access("/sys/class/backlight/display0/device/lpm", F_OK) ||
        errno != ENOENT)
        return 1;
    setvbuf(stdout, NULL, _IONBF, 0);
    g_type_init();
    bus = dbus_bus_get_private(DBUS_BUS_SESSION, NULL);
    if (!bus || dbus_bus_request_name(bus, "org.freedesktop.Tracker1.Miner.Files", DBUS_NAME_FLAG_DO_NOT_QUEUE, NULL) !=
                DBUS_REQUEST_NAME_REPLY_PRIMARY_OWNER ||
                dbus_bus_request_name(bus, TIME_SERVICE, DBUS_NAME_FLAG_DO_NOT_QUEUE, NULL) !=
                DBUS_REQUEST_NAME_REPLY_PRIMARY_OWNER)
        return 2;
    dbus_bus_add_match(bus, "type='signal',sender='" MCE_SERVICE "',interface='" MCE_SIGNAL_IF "'", NULL);
    dbus_bus_add_match(bus, "type='signal',sender='com.nokia.dsme',interface='com.nokia.dsme.signal'", NULL);
    config = gconf_client_get_default();
    if (!config || !volume_start())
        return 2;
    gconf_client_add_dir(config, DISPLAY_DIR, GCONF_CLIENT_PRELOAD_ONELEVEL, NULL);
    if (!calendar_icon())
        return 5;
    startup("runlevel_switch_done", 1);
    startup("session_started", 0);
    notify(SCREEN_READY);
    gint64 next = 0;
    while (dbus_connection_read_write(bus, 40)) {
        DBusMessage *msg;
        while ((msg = dbus_connection_pop_message(bus))) {
            handle_message(msg);
            dbus_message_unref(msg);
        }
        while (g_main_context_iteration(NULL, FALSE))
            ;
        unsigned char event;
        ssize_t n = recv(0, &event, 1, MSG_DONTWAIT);
        if (!n)
            return 0;
        if (n < 0 && errno != EAGAIN && errno != EINTR)
            return 5;
        if (n == 1 && event == SCREEN_DESKTOP) {
            startup("desktop_visible", 0);
            startup("base_boot_done", 0);
            startup("init_done", 1);
            dbus_connection_flush(bus);
        }
        gint64 now = g_get_monotonic_time();
        if (now >= next) {
            settings();
            next = now + 240000;
        }
    }
    return 6;
}
