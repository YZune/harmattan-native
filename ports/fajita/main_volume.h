/* Peer used by the PR1.3 status menu, key overlay and Sound settings. No playback or
 * routing requests, bus name ownership or remote transports on this socket. */
#include <dbus/dbus-glib-lowlevel.h>

#define VOLUME_PATH "/com/meego/mainvolume1"
#define VOLUME_IFACE "com.Nokia.MainVolume1"
static const dbus_uint32_t step_count = 6;
static struct volume_peer {
    DBusConnection *conn;
    dbus_uint32_t sent;
} volume_peers[3];

static int volume_field(DBusMessageIter *array, const char *name, dbus_uint32_t n) {
    DBusMessageIter item, value;
    return dbus_message_iter_open_container(array, DBUS_TYPE_DICT_ENTRY, NULL, &item) &&
           dbus_message_iter_append_basic(&item, DBUS_TYPE_STRING, &name) &&
           dbus_message_iter_open_container(&item, DBUS_TYPE_VARIANT, "u", &value) &&
           dbus_message_iter_append_basic(&value, DBUS_TYPE_UINT32, &n) &&
           dbus_message_iter_close_container(&item, &value) &&
           dbus_message_iter_close_container(array, &item);
}

static int volume_fields(DBusMessage *msg, dbus_uint32_t step) {
    DBusMessageIter out, array;
    dbus_message_iter_init_append(msg, &out);
    return dbus_message_iter_open_container(&out, DBUS_TYPE_ARRAY, "{sv}", &array) &&
           volume_field(&array, "StepCount", step_count) &&
           volume_field(&array, "CurrentStep", step) &&
           dbus_message_iter_close_container(&out, &array);
}

/* The physical buttons and the board-specific controls change the same
 * bounded value. Never forward arbitrary DBus values to the board service. */
static void send_level(struct volume_peer *peer, dbus_uint32_t step) {
    if (!peer->conn || step == peer->sent || step >= step_count ||
        !dbus_connection_get_is_authenticated(peer->conn))
        return;
    DBusMessage *signal = dbus_message_new_signal(VOLUME_PATH, VOLUME_IFACE, "StepsUpdated");
    if (!signal)
        return;
    if (dbus_message_append_args(signal, DBUS_TYPE_UINT32, &step_count, DBUS_TYPE_UINT32, &step,
                                 DBUS_TYPE_INVALID) && dbus_connection_send(peer->conn, signal, NULL))
        peer->sent = step;
    dbus_message_unref(signal);
}

static void volume_update(dbus_uint32_t step) {
    for (unsigned i = 0; i < G_N_ELEMENTS(volume_peers); ++i)
        send_level(&volume_peers[i], step);
}

static int volume_level(DBusMessage *msg, dbus_uint32_t *step) {
    DBusMessageIter args, value;
    const char *iface, *key;
    if (!dbus_message_has_signature(msg, "ssv"))
        return 0;
    dbus_message_iter_init(msg, &args);
    dbus_message_iter_get_basic(&args, &iface);
    dbus_message_iter_next(&args);
    dbus_message_iter_get_basic(&args, &key);
    dbus_message_iter_next(&args);
    dbus_message_iter_recurse(&args, &value);
    if (strcmp(iface, VOLUME_IFACE) || strcmp(key, "CurrentStep") ||
        dbus_message_iter_get_arg_type(&value) != DBUS_TYPE_UINT32)
        return 0;
    dbus_message_iter_get_basic(&value, step);
    return *step < step_count;
}

static DBusHandlerResult volume_message(DBusConnection *conn, DBusMessage *msg, void *data) {
    struct volume_peer *peer = data;
    if (dbus_message_is_signal(msg, DBUS_INTERFACE_LOCAL, "Disconnected")) {
        peer->conn = NULL;
        dbus_connection_unref(conn);
        return DBUS_HANDLER_RESULT_HANDLED;
    }
    if (dbus_message_get_type(msg) != DBUS_MESSAGE_TYPE_METHOD_CALL)
        return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;
    DBusMessage *reply = dbus_message_new_method_return(msg);
    if (!reply)
        return DBUS_HANDLER_RESULT_NEED_MEMORY;
    dbus_uint32_t step = 0;
    const char *iface;
    int ok = 0;
    struct controls current;
    struct request req = {.version = CONTROL_VERSION, .action = READ_SETTINGS};
    if (dbus_message_has_path(msg, VOLUME_PATH)) {
        if (dbus_message_is_method_call(msg, DBUS_INTERFACE_PROPERTIES, "GetAll") &&
            dbus_message_get_args(msg, NULL, DBUS_TYPE_STRING, &iface, DBUS_TYPE_INVALID) &&
            !strcmp(iface, VOLUME_IFACE) && control(&req, &current) && current.volume < step_count) {
            ok = volume_fields(reply, current.volume);
        } else if (dbus_message_is_method_call(msg, DBUS_INTERFACE_PROPERTIES, "Set") &&
                   volume_level(msg, &step)) {
            req.action = SET_VOLUME;
            req.level = step;
            ok = control(&req, &current) && current.volume == step;
            if (ok)
                volume_update(step);
        }
    } else if (dbus_message_has_path(msg, "/org/pulseaudio/core1") &&
               dbus_message_has_member(msg, "ListenForSignal") && dbus_message_has_signature(msg, "sao")) {
        ok = 1;
    }
    if (!ok) {
        dbus_message_unref(reply);
        reply = dbus_message_new_error(msg, DBUS_ERROR_INVALID_ARGS, "Unsupported volume request");
    }
    if (reply) {
        if (!dbus_message_get_no_reply(msg))
            dbus_connection_send(conn, reply, NULL);
        dbus_message_unref(reply);
    }
    return DBUS_HANDLER_RESULT_HANDLED;
}

static void volume_connect(DBusServer *server, DBusConnection *conn, void *data) {
    (void)server;
    (void)data;
    /* libdbus defaults to authenticating only the server's own Unix uid. */
    for (unsigned i = 0; i < G_N_ELEMENTS(volume_peers); ++i) {
        struct volume_peer *peer = &volume_peers[i];
        if (peer->conn)
            continue;
        if (!dbus_connection_add_filter(conn, volume_message, peer, NULL))
            break;
        peer->conn = dbus_connection_ref(conn);
        peer->sent = step_count;
        dbus_connection_set_exit_on_disconnect(conn, FALSE);
        dbus_connection_setup_with_g_main(conn, NULL);
        return;
    }
    dbus_connection_close(conn);
}

static int volume_start(void) {
    const char *mechanisms[] = {"EXTERNAL", NULL};
    DBusServer *server = dbus_server_listen(VOLUME_ADDRESS, NULL);
    if (!server || !dbus_server_set_auth_mechanisms(server, mechanisms))
        return 0;
    /* Let the in-process PR1.3 sound applet reuse its shared libdbus
     * connection when it is reopened. Cache the local server ID only. */
    char *id = dbus_server_get_id(server);
    if (id) {
        g_file_set_contents(VOLUME_ID, id, -1, NULL);
        dbus_free(id);
    }
    dbus_server_set_new_connection_function(server, volume_connect, NULL, NULL);
    dbus_server_setup_with_g_main(server, NULL);
    return 1;
}
