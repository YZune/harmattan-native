/* Minimal com.nokia.time wall-clock interface for PR1.3 libtimed.
 * The kernel clock runs in RAM. There is no alarm queue, RTC, GPS, NTP or
 * network time. Source order follows the SDK's timed/wall-declarations.h. */
#include "civil.h"
#define TIME_SERVICE "com.nokia.time"
#define TIME_PATH "/com/nokia/time"
#define HOUR_FORMAT "/meegotouch/i18n/lc_timeformat24h"

static int use_24_hours(void) {
    char *value = gconf_client_get_string(config, HOUR_FORMAT, NULL);
    int result = !value || strcmp(value, "12");
    g_free(value);
    return result;
}

static void put(DBusMessageIter *it, int type, const void *value) {
    if (!dbus_message_iter_append_basic(it, type, value))
        _exit(4);
}

static void begin(DBusMessageIter *it, DBusMessageIter *child, const char *signature) {
    if (!dbus_message_iter_open_container(it, signature ? DBUS_TYPE_ARRAY : DBUS_TYPE_STRUCT,
                                          signature, child))
        _exit(4);
}

static void end(DBusMessageIter *it, DBusMessageIter *child) {
    if (!dbus_message_iter_close_container(it, child))
        _exit(4);
}

static void nanotime(DBusMessageIter *it, dbus_int32_t seconds, dbus_uint32_t nanos) {
    DBusMessageIter stamp;
    begin(it, &stamp, NULL);
    put(&stamp, DBUS_TYPE_INT32, &seconds);
    put(&stamp, DBUS_TYPE_UINT32, &nanos);
    end(it, &stamp);
}

static void clock_info(DBusMessage *reply, int changed, int delta) {
    DBusMessageIter root, info, array;
    dbus_bool_t no = FALSE, yes = TRUE, hours = use_24_hours();
    dbus_int32_t east = 8 * 3600, missing = -1, manual = 0;
    const char *zone = "Asia/Shanghai", *path = "/usr/share/zoneinfo/Asia/Shanghai";
    const char *abbr = "CST", *blank = "";
    gint64 base = g_get_real_time() - g_get_monotonic_time();
    dbus_message_iter_init_append(reply, &root);
    begin(&root, &info, NULL);
    put(&info, DBUS_TYPE_BOOLEAN, &no);
    put(&info, DBUS_TYPE_BOOLEAN, &no);
    put(&info, DBUS_TYPE_BOOLEAN, &yes);
    put(&info, DBUS_TYPE_BOOLEAN, &hours);
    begin(&info, &array, "(iu)");
    nanotime(&array, base / 1000000, (base % 1000000) * 1000);
    for (int i = 1; i < 4; i++)
        nanotime(&array, 0, 0);
    end(&info, &array);
    begin(&info, &array, "s");
    put(&array, DBUS_TYPE_STRING, &zone);
    put(&array, DBUS_TYPE_STRING, &blank);
    end(&info, &array);
    begin(&info, &array, "i");
    put(&array, DBUS_TYPE_INT32, &east);
    put(&array, DBUS_TYPE_INT32, &missing);
    end(&info, &array);
    begin(&info, &array, "i");
    for (int i = 0; i < 3; i++)
        put(&array, DBUS_TYPE_INT32, &manual);
    end(&info, &array);
    nanotime(&info, delta, 0);
    put(&info, DBUS_TYPE_STRING, &path);
    put(&info, DBUS_TYPE_STRING, &zone);
    put(&info, DBUS_TYPE_INT32, &east);
    put(&info, DBUS_TYPE_STRING, &abbr);
    put(&info, DBUS_TYPE_BOOLEAN, &no);
    put(&info, DBUS_TYPE_STRING, &zone);
    end(&root, &info);
    if (changed)
        put(&root, DBUS_TYPE_BOOLEAN, delta ? &yes : &no);
}

static int apply_clock(DBusMessage *msg, int *delta) {
    if (!dbus_message_has_signature(msg, "(u(iu)is)"))
        return 0;
    DBusMessageIter container, info, stamp;
    dbus_message_iter_init(msg, &container);
    dbus_message_iter_recurse(&container, &info);
    dbus_uint32_t flags;
    dbus_message_iter_get_basic(&info, &flags);
    if (flags == 512 || flags == 1024) {
        return gconf_client_set_string(config, HOUR_FORMAT, flags == 512 ? "24" : "12", NULL);
    }
    if (flags != 4)
        return 0;
    dbus_message_iter_next(&info);
    dbus_message_iter_recurse(&info, &stamp);
    dbus_int32_t base;
    dbus_uint32_t nanos;
    dbus_message_iter_get_basic(&stamp, &base);
    dbus_message_iter_next(&stamp);
    dbus_message_iter_get_basic(&stamp, &nanos);
    gint64 utc = base + (g_get_monotonic_time() + nanos / 1000) / 1000000;
    if (base < 0 || nanos >= 1000000000 || utc > INT32_MAX || !session_time(utc))
        return 0;
    time_t previous = time(NULL);
    struct request req = {.version = CONTROL_VERSION, .action = SET_CLOCK, .utc = utc};
    struct controls state;
    if (!control(&req, &state) || state.clock_mode != CONFIRMED)
        return 0;
    *delta = utc - previous;
    return 1;
}

static DBusMessage *clock_query(DBusMessage *msg) {
    DBusMessage *reply = dbus_message_new_method_return(msg);
    if (!reply)
        _exit(4);
    if (dbus_message_has_member(msg, "get_wall_clock_info") && dbus_message_has_signature(msg, "")) {
        clock_info(reply, 0, 0);
    } else if (dbus_message_has_member(msg, "wall_clock_settings")) {
        int delta = 0;
        dbus_bool_t accepted = apply_clock(msg, &delta);
        if (!dbus_message_append_args(reply, DBUS_TYPE_BOOLEAN, &accepted, DBUS_TYPE_INVALID))
            _exit(4);
        if (accepted) {
            DBusMessage *update = dbus_message_new_signal(TIME_PATH, TIME_SERVICE, "settings_changed");
            if (!update)
                _exit(4);
            clock_info(update, 1, delta);
            emit(update);
        }
    } else {
        dbus_message_unref(reply);
        return NULL;
    }
    return reply;
}
