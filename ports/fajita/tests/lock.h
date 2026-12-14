/* Exercise lock service ordering without installing a window manager. */
static long ready = 100;
#include "../lock_session.h"

static void lock_point(struct contacts *c, int x, int y, int id) {
    tracking_id(c, id);
    c->slot[c->current].x = x;
    c->slot[c->current].y = y;
    handle(route_contacts(c, &t, 1), &t);
    XSync(d, False);
}

static void service_event(int fd, unsigned char value) {
    assert(send(fd, &value, 1, 0) == 1);
}

static void expect_command(int fd, int expected) {
    unsigned char value = 0;
    assert(recv(fd, &value, 1, MSG_DONTWAIT) == 1 && value == expected);
}
