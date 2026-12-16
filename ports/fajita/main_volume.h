/* The server is PR1.3 module-meego-mainvolume. This ARM32 client sets
 * the initial board volume once, then follows its StepsUpdated signals. */
#include <dbus/dbus-glib-lowlevel.h>

#define VOLUME_PATH "/com/meego/mainvolume1"
#define VOLUME_IFACE "com.Nokia.MainVolume1"
#define CORE_PATH "/org/pulseaudio/core1"
#define CORE_IFACE "org.PulseAudio.Core1"
static DBusConnection *volume_peer;
enum { STEP_COUNT = 6 };

static DBusHandlerResult volume_signal(DBusConnection *conn, DBusMessage *msg, void *data) {
    (void)conn;
    (void)data;
    if (dbus_message_is_signal(msg, DBUS_INTERFACE_LOCAL, "Disconnected"))
        _exit(31);
    if (!dbus_message_is_signal(msg, VOLUME_IFACE, "StepsUpdated") ||
        !dbus_message_has_path(msg, VOLUME_PATH))
        return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;
    dbus_uint32_t count, level;
    if (!dbus_message_get_args(msg, NULL, DBUS_TYPE_UINT32, &count, DBUS_TYPE_UINT32, &level,
                               DBUS_TYPE_INVALID) || count != STEP_COUNT || level >= STEP_COUNT)
        _exit(32);
    struct controls state;
    struct request req = {.version = CONTROL_VERSION, .action = SET_VOLUME, .level = level};
    if (!control(&req, &state) || state.volume != level)
        _exit(33);
    return DBUS_HANDLER_RESULT_HANDLED;
}

static DBusMessage *volume_call(DBusMessage *msg) {
    DBusError error = DBUS_ERROR_INIT;
    DBusMessage *reply = dbus_connection_send_with_reply_and_block(volume_peer, msg, 1000, &error);
    if (!reply) {
        int code = 0;
        const char *errors[] = {DBUS_ERROR_NO_REPLY, DBUS_ERROR_ACCESS_DENIED, DBUS_ERROR_DISCONNECTED,
            DBUS_ERROR_INVALID_ARGS, DBUS_ERROR_UNKNOWN_METHOD, DBUS_ERROR_AUTH_FAILED,
            DBUS_ERROR_FAILED, "org.PulseAudio.Core1.NoSuchPropertyError", NULL};
        for (int i = 0; errors[i]; ++i)
            if (dbus_error_has_name(&error, errors[i]))
                code = i + 1;
        printf("PULSE protocol=%d\n", code);
        dbus_error_free(&error);
    }
    dbus_message_unref(msg);
    return reply;
}

static int volume_listen(void) {
    DBusMessage *msg = dbus_message_new_method_call(NULL, CORE_PATH, CORE_IFACE, "ListenForSignal");
    DBusMessageIter args, paths;
    const char *signal = VOLUME_IFACE ".StepsUpdated";
    const char *path = VOLUME_PATH;
    if (!msg)
        return 0;
    dbus_message_iter_init_append(msg, &args);
    if (!dbus_message_iter_append_basic(&args, DBUS_TYPE_STRING, &signal) ||
        !dbus_message_iter_open_container(&args, DBUS_TYPE_ARRAY, "o", &paths) ||
        !dbus_message_iter_append_basic(&paths, DBUS_TYPE_OBJECT_PATH, &path) ||
        !dbus_message_iter_close_container(&args, &paths))
        return 0;
    DBusMessage *reply = volume_call(msg);
    if (!reply)
        return 0;
    dbus_message_unref(reply);
    return 1;
}

static int volume_initial(dbus_uint32_t level) {
    const char *iface = VOLUME_IFACE, *key = "CurrentStep";
    DBusMessage *msg = dbus_message_new_method_call(NULL, VOLUME_PATH, DBUS_INTERFACE_PROPERTIES, "Set");
    DBusMessageIter args, value;
    if (!msg || level >= STEP_COUNT)
        return 0;
    dbus_message_iter_init_append(msg, &args);
    if (!dbus_message_iter_append_basic(&args, DBUS_TYPE_STRING, &iface) ||
        !dbus_message_iter_append_basic(&args, DBUS_TYPE_STRING, &key) ||
        !dbus_message_iter_open_container(&args, DBUS_TYPE_VARIANT, "u", &value) ||
        !dbus_message_iter_append_basic(&value, DBUS_TYPE_UINT32, &level) ||
        !dbus_message_iter_close_container(&args, &value))
        return 0;
    DBusMessage *reply = volume_call(msg);
    if (!reply)
        return 0;
    dbus_message_unref(reply);
    return 1;
}

static int volume_read(const char *key, dbus_uint32_t *result) {
    const char *iface = VOLUME_IFACE;
    DBusMessage *msg = dbus_message_new_method_call(NULL, VOLUME_PATH, DBUS_INTERFACE_PROPERTIES, "Get");
    if (!msg || !dbus_message_append_args(msg, DBUS_TYPE_STRING, &iface, DBUS_TYPE_STRING, &key, DBUS_TYPE_INVALID))
        return 0;
    DBusMessage *reply = volume_call(msg);
    DBusMessageIter args, value;
    if (!reply || !dbus_message_has_signature(reply, "v") || !dbus_message_iter_init(reply, &args))
        return 0;
    dbus_message_iter_recurse(&args, &value);
    if (dbus_message_iter_get_arg_type(&value) != DBUS_TYPE_UINT32)
        return 0;
    dbus_message_iter_get_basic(&value, result);
    dbus_message_unref(reply);
    return 1;
}

static int volume_start(void) {
    int fd;
    struct ucred peer;
    socklen_t len = sizeof peer;
    volume_peer = dbus_connection_open_private(VOLUME_ADDRESS, NULL);
    if (!volume_peer || !dbus_connection_get_unix_fd(volume_peer, &fd) ||
        getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &len) || len != sizeof peer ||
        peer.pid <= 1 || peer.uid != 1002 || peer.gid != 1002)
        return 21;
    dbus_connection_set_exit_on_disconnect(volume_peer, FALSE);
    struct request req = {.version = CONTROL_VERSION, .action = READ_SETTINGS};
    struct controls current;
    if (!control(&req, &current) || !current.pulse || current.volume >= STEP_COUNT)
        return 22;
    dbus_uint32_t count, step;
    if (!volume_read("StepCount", &count))
        return 23;
    if (count != STEP_COUNT) {
        printf("PULSE count=%u\n", count);
        return 27;
    }
    if (!volume_initial(current.volume) || !volume_read("CurrentStep", &step) || step != current.volume)
        return 24;
    if (!dbus_connection_add_filter(volume_peer, volume_signal, NULL, NULL) || !volume_listen())
        return 25;
    char *id = dbus_connection_get_server_id(volume_peer);
    if (!id || !g_file_set_contents(VOLUME_ID, id, -1, NULL))
        return 26;
    dbus_free(id);
    dbus_connection_setup_with_g_main(volume_peer, NULL);
    printf("PULSE peer=%d steps=%u current=%u\n", peer.pid, count, step);
    return 0;
}
