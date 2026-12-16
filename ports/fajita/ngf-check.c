/* One original haptic-only event through the public PR1.3 client API.
 * Only built into the isolated keyboard probe. No access to evdev. */
#include <dbus/dbus.h>
#include <unistd.h>

typedef struct NgfClient NgfClient;
typedef struct NgfProplist NgfProplist;
extern NgfClient *ngf_client_create(int transport, ...);
extern void ngf_client_destroy(NgfClient *);
extern void ngf_client_set_callback(NgfClient *, void (*)(NgfClient *, unsigned, int, void *), void *);
extern unsigned ngf_client_play_event(NgfClient *, const char *, NgfProplist *);
extern NgfProplist *ngf_proplist_new(void);
extern void ngf_proplist_free(NgfProplist *);

static unsigned finished;
static int result = -1;

static void response(NgfClient *client, unsigned event, int code, void *data) {
    (void)client;
    (void)data;
    if (code > 1)
        return; /* Non-terminal status. */
    finished = event;
    result = code;
}

int main(void) {
    if (getuid() != 1000)
        return 1;
    alarm(2);
    DBusConnection *bus = dbus_bus_get(DBUS_BUS_SYSTEM, NULL);
    if (!bus)
        return 2;
    NgfClient *client = ngf_client_create(0, bus);
    NgfProplist *args = ngf_proplist_new();
    if (!client || !args)
        return 3;
    ngf_client_set_callback(client, response, NULL);
    unsigned event = ngf_client_play_event(client, "warning_tacticon", args);
    ngf_proplist_free(args);
    for (int i = 0; i < 100 && event && !finished; ++i)
        if (!dbus_connection_read_write_dispatch(bus, 25))
            break;
    ngf_client_destroy(client);
    dbus_connection_unref(bus);
    return event && finished == event && !result ? 0 : 4;
}
