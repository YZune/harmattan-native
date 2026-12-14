/* Small ARM32 peer for the PR1.3 sysuid touch lock and DCP. Never start
 * Nokia's hardware-specific MCE daemon. Only local display and lock state
 * are advertised. No blanking, radio, device security or suspend calls. */
#define _GNU_SOURCE
#include <dbus/dbus.h>
#include <mce/dbus-names.h>
#include <mce/mode-names.h>
#include <gconf/gconf-client.h>
#include <errno.h>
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
#define LOCK_DIR "/system/osso/dsm/locks"
#define SYSUI "com.nokia.system_ui"
#define SYSUI_PATH "/com/nokia/system_ui/request"
#define SYSUI_IF SYSUI ".request"
static DBusConnection *bus;
static GConfClient *config;
static int locked, standby, pending;
static dbus_uint32_t waiting;
static char owner[DBUS_MAXIMUM_NAME_LENGTH + 1];
static const char *state(void) { return locked ? MCE_TK_LOCKED : MCE_TK_UNLOCKED; }

static void notify(unsigned char event) {
    if (send(0, &event, 1, MSG_NOSIGNAL) != 1)
        _exit(3);
}

static void emit(DBusMessage *msg) {
    if (!msg || !dbus_connection_send(bus, msg, NULL))
        _exit(4);
    dbus_message_unref(msg);
}

static void signal_state(const char *key, const char *value) {
    DBusMessage *msg = dbus_message_new_signal(MCE_SIGNAL_PATH, MCE_SIGNAL_IF, key);
    if (!msg || !dbus_message_append_args(msg, DBUS_TYPE_STRING, &value, DBUS_TYPE_INVALID))
        _exit(4);
    emit(msg);
}

static const char *display_state(void) {
    return standby ? MCE_DISPLAY_DIM_STRING : MCE_DISPLAY_ON_STRING;
}

static void display_lock(int command) {
    int enable = command != SCREEN_CLOSE;
    DBusMessage *message = dbus_message_new_method_call(SYSUI, SYSUI_PATH, SYSUI_IF,
                                                        enable ? "tklock_open" : "tklock_close");
    if (!message || waiting)
        _exit(4);
    dbus_bool_t silent = TRUE, flicker = FALSE;
    if (enable) {
        /* PR1.3 tklock_open modes 5 and 6 select the two original views
         * of the same lock. Never request display-off or suspend. */
        const char *service = MCE_SERVICE, *path = MCE_REQUEST_PATH;
        const char *interface = MCE_REQUEST_IF, *method = "tklock_callback";
        dbus_uint32_t mode = command == SCREEN_STANDBY ? 6 : 5;
        if (!dbus_message_append_args(message, DBUS_TYPE_STRING, &service, DBUS_TYPE_STRING, &path,
                                     DBUS_TYPE_STRING, &interface, DBUS_TYPE_STRING, &method,
                                     DBUS_TYPE_UINT32, &mode, DBUS_TYPE_BOOLEAN, &silent,
                                     DBUS_TYPE_BOOLEAN, &flicker, DBUS_TYPE_INVALID))
            _exit(4);
    } else if (!dbus_message_append_args(message, DBUS_TYPE_BOOLEAN, &silent, DBUS_TYPE_INVALID))
        _exit(4);
    /* sysuid can ask us for state while opening the first lock. Keep serving
     * those requests until its reply arrives. The WM times out independently. */
    pending = command;
    if (!dbus_connection_send(bus, message, &waiting))
        _exit(4);
    dbus_message_unref(message);
}

static void lock_reply(DBusMessage *reply) {
    dbus_int32_t status = -1;
    const char *sender = dbus_message_get_sender(reply);
    waiting = 0;
    if (!sender || sender[0] != ':' || (owner[0] && strcmp(owner, sender)) ||
        dbus_message_get_type(reply) != DBUS_MESSAGE_TYPE_METHOD_RETURN ||
        !dbus_message_get_args(reply, NULL, DBUS_TYPE_INT32, &status, DBUS_TYPE_INVALID) ||
        status != 1) {
        notify(SCREEN_ERROR);
        return;
    }
    snprintf(owner, sizeof owner, "%s", sender);
    locked = pending != SCREEN_CLOSE;
    standby = pending == SCREEN_STANDBY;
    printf("TK request=%d status=%d\n", locked, status);
    signal_state(MCE_TKLOCK_MODE_SIG, state());
    signal_state(MCE_DISPLAY_SIG, display_state());
    notify(standby ? SCREEN_DIMMED : pending == SCREEN_WAKE ? SCREEN_AWAKE :
           locked ? SCREEN_ON : SCREEN_OFF);
}

static int control(const struct request *req, struct controls *reply);
#include "screen_time.h"
#include "main_volume.h"

static void handle_message(DBusMessage *query) {
    if (waiting && dbus_message_get_reply_serial(query) == waiting) {
        lock_reply(query);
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
    else if (dbus_message_has_path(query, MCE_REQUEST_PATH) && dbus_message_has_interface(query, MCE_REQUEST_IF)) {
        const char *value = NULL;
        if (dbus_message_has_member(query, MCE_DISPLAY_STATUS_GET))
            value = display_state();
        else if (dbus_message_has_member(query, MCE_TKLOCK_MODE_GET))
            value = state();
        else if (dbus_message_has_member(query, "tklock_callback") && owner[0] &&
                 dbus_message_has_sender(query, owner)) {
            dbus_int32_t code = 0;
            if (dbus_message_get_args(query, NULL, DBUS_TYPE_INT32, &code, DBUS_TYPE_INVALID)) {
                if (code == 1 && locked && !waiting)
                    notify(SCREEN_CALLBACK);
                response = dbus_message_new_method_return(query);
            }
        }
        if (value) {
            response = dbus_message_new_method_return(query);
            if (!response || !dbus_message_append_args(response, DBUS_TYPE_STRING, &value,
                                                        DBUS_TYPE_INVALID))
                _exit(4);
        }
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
    static int common, timeout, options, checked;
    int next = SCREEN_OPTIONS;
    if (gconf_client_get_bool(config, DISPLAY_DIR "/use_low_power_mode", NULL))
        next |= SHOW_CLOCK;
    /* Mode 1 shows the full lock. Never turn a double tap into an unlock. */
    if (gconf_client_get_int(config, LOCK_DIR "/tklock_double_tap_gesture", NULL) == 1)
        next |= DOUBLE_TAP;
    if (options != next) {
        options = next;
        notify(options);
    }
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
    if (getuid() != 1000 || !access("/sys/class/backlight/display0/device/lpm", F_OK) ||
        errno != ENOENT)
        return 1;
    setvbuf(stdout, NULL, _IONBF, 0);
    g_type_init();
    bus = dbus_bus_get_private(DBUS_BUS_SESSION, NULL);
    if (!bus || dbus_bus_request_name(bus, MCE_SERVICE, DBUS_NAME_FLAG_DO_NOT_QUEUE, NULL) !=
                DBUS_REQUEST_NAME_REPLY_PRIMARY_OWNER ||
                dbus_bus_request_name(bus, "org.freedesktop.Tracker1.Miner.Files", DBUS_NAME_FLAG_DO_NOT_QUEUE, NULL) !=
                DBUS_REQUEST_NAME_REPLY_PRIMARY_OWNER ||
                dbus_bus_request_name(bus, TIME_SERVICE, DBUS_NAME_FLAG_DO_NOT_QUEUE, NULL) !=
                DBUS_REQUEST_NAME_REPLY_PRIMARY_OWNER)
        return 2;
    config = gconf_client_get_default();
    if (!config || !volume_start())
        return 2;
    gconf_client_add_dir(config, DISPLAY_DIR, GCONF_CLIENT_PRELOAD_ONELEVEL, NULL);
    gconf_client_add_dir(config, LOCK_DIR, GCONF_CLIENT_PRELOAD_ONELEVEL, NULL);
    if (!calendar_icon())
        return 5;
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
        if (n == 1 && (event == SCREEN_OPEN || event == SCREEN_CLOSE ||
                       event == SCREEN_STANDBY || event == SCREEN_WAKE)) {
            if (waiting || (event == SCREEN_OPEN) == locked ||
                (event == SCREEN_STANDBY && standby) || (event == SCREEN_WAKE && !standby))
                notify(SCREEN_ERROR);
            else
                display_lock(event);
        }
        gint64 now = g_get_monotonic_time();
        if (now >= next) {
            settings();
            next = now + 240000;
        }
    }
    return 6;
}
