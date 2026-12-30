/* Exercise the actual Rust MCE filter with synthetic libdbus calls. */
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>

extern int wcn_radio_init(void);
typedef int (*filter)(void *, void *, void *);
static filter receive;
static int contact, permit, sent, fail_write, wrong_signature;
static uint32_t states, mask;

int access(const char *name, int mode) {
    assert(mode == F_OK);
    if (!strcmp(name, "/run/host-power-once"))
        return permit ? 0 : -1;
    assert(!strcmp(name, "/run/wcn-contact") || !strcmp(name, "/run/wcn-local"));
    return contact ? 0 : -1;
}
int fcntl(int fd, int op, ...) {
    assert(fd == 73 && op == 2);
    return 0;
}
ssize_t write(int fd, const void *data, size_t n) {
    assert(fd == 73 && n == 1 && !sent);
    if (fail_write)
        return -1;
    sent = *(const uint8_t *)data;
    return 1;
}
void *dbus_bus_get(int kind, void *error) {
    assert(kind == 1 && !error);
    return &receive;
}
int dbus_connection_add_filter(void *bus, filter cb, void *data, void *free_data) {
    assert(bus == &receive && !data && !free_data);
    receive = cb;
    return 1;
}
int dbus_message_get_type(void *m) { assert(m == &states); return 1; }
int dbus_message_has_member(void *m, const char *name) {
    assert(m == &states);
    return !strcmp(name, "req_radio_states_change");
}
int dbus_message_has_signature(void *m, const char *sig) {
    assert(m == &states && !strcmp(sig, "uu"));
    return !wrong_signature;
}
int dbus_message_get_args(void *m, void *error, int type, ...) {
    assert(m == &states && !error && type == 'u');
    va_list args;
    va_start(args, type);
    *va_arg(args, uint32_t *) = states;
    assert(va_arg(args, int) == 'u');
    *va_arg(args, uint32_t *) = mask;
    assert(!va_arg(args, int));
    va_end(args);
    return 1;
}
int dbus_message_get_no_reply(void *m) { assert(m == &states); return 1; }
void *dbus_message_new_error(void *m, const char *name, const char *text) {
    (void)m; (void)name; (void)text; assert(0); return NULL;
}
int dbus_connection_send(void *bus, void *m, uint32_t *serial) {
    (void)bus; (void)m; (void)serial; assert(0); return 0;
}
void dbus_message_unref(void *m) { (void)m; assert(0); }

static void check(uint32_t value, uint32_t bits, int accepted, int expected) {
    states = value;
    mask = bits;
    sent = 0;
    assert(receive(&receive, &states, NULL) == accepted && sent == expected);
}

int main(void) {
    assert(wcn_radio_init() == 1 && receive);
    for (unsigned bit = 2; bit <= 8; bit *= 2) {
        contact = permit = 0;
        check(bit, bit, 0, 0);
#ifdef RESIDENT
        permit = 1;
        check(bit, bit, 0, 0);
        permit = 0;
        contact = 1;
        check(bit, bit, 1, bit * 17);
        check(0, bit, 1, bit * 16);
        fail_write = 1;
        check(bit, bit, 0, 0);
        fail_write = 0;
#else
        contact = 1;
        check(bit, bit, 0, 0);
        permit = 1;
        contact = 0;
        check(bit, bit, 1, 0);
        check(0, bit, 1, 0);
#endif
        wrong_signature = 1;
        check(bit, bit, 0, 0);
        wrong_signature = 0;
        check(7, 7, 0, 0);
        check(2, 8, 0, 0);
        check(8, 2, 0, 0);
        check(16, 16, 0, 0);
    }
}
