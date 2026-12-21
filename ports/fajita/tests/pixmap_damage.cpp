// Exercise the ARM32 adapter's checked DAMAGE messages without a display.
#include "../pixmap_damage.h"
#include <cassert>
#include <cstring>

namespace PixmapDamage {
struct Connection {
    bool broken;
    unsigned seq, tracked, syncs;
    uint32_t notice[3];
};
static Connection server;
static ExtensionReply ext;
static bool refuse, wrong_version, lose_reply;
static unsigned closes;

extern "C" {
Connection *xcb_connect(const char *name, int *screen) {
    assert(!name && !screen);
    memset(&server, 0, sizeof server);
    return &server;
}
void xcb_disconnect(Connection *c) {
    assert(c == &server);
    ++closes;
}
int xcb_connection_has_error(Connection *c) { return c->broken; }
const ExtensionReply *xcb_get_extension_data(Connection *, Extension *e) {
    assert(!strcmp(e->name, "DAMAGE"));
    return &ext;
}
unsigned xcb_generate_id(Connection *c) { return 100 + c->tracked; }
unsigned xcb_send_request(Connection *c, int flags, iovec *parts, const Request *spec) {
    assert(flags == 1 && spec->count == 1 && !strcmp(spec->extension->name, "DAMAGE"));
    assert(!parts[-2].iov_base && !parts[-1].iov_base);
    const uint32_t *words = static_cast<const uint32_t *>(parts->iov_base);
    if (!spec->opcode) {
        assert(!spec->noReply && parts->iov_len == 12 && words[1] == 1 && !words[2]);
    } else {
        assert(spec->opcode == 1 && spec->noReply && parts->iov_len == 16);
        assert(words[1] == 100 + c->tracked && words[2] == 50 + c->tracked && words[3] == 3);
        ++c->tracked;
    }
    return ++c->seq;
}
void *xcb_wait_for_reply(Connection *c, unsigned seq, void **error) {
    assert(seq == c->seq && !*error);
    uint32_t *reply = static_cast<uint32_t *>(calloc(8, sizeof *reply));
    reply[2] = wrong_version ? 2 : 1;
    return reply;
}
void *xcb_request_check(Connection *c, Cookie sent) {
    assert(sent.sequence == c->seq);
    return refuse ? malloc(32) : 0;
}
void *xcb_poll_for_event(Connection *c) {
    if (!c->notice[0])
        return 0;
    void *result = memcpy(malloc(32), c->notice, sizeof c->notice);
    c->notice[0] = 0;
    return result;
}
Cookie xcb_get_input_focus(Connection *c) {
    ++c->syncs;
    Cookie sent = {++c->seq};
    return sent;
}
void *xcb_get_input_focus_reply(Connection *c, Cookie sent, void **error) {
    assert(sent.sequence == c->seq && !error);
    return lose_reply ? 0 : malloc(32);
}
}
}

int main() {
    using namespace PixmapDamage;
    {
        Watch absent;
        assert(!absent.open() && !server.seq);
    }
    ext.present = 1;
    ext.event = 91;
    {
        wrong_version = true;
        Watch old;
        assert(!old.open());
        wrong_version = false;
    }
    {
        Watch watch;
        assert(watch.open() && watch.track(50) == 100 && watch.track(51) == 101);
        refuse = true;
        assert(!watch.track(52));
        assert(watch.sync() && server.syncs == 1);
        uint32_t id;
        assert(watch.next(id) && !id);
        server.notice[0] = ext.event;
        server.notice[1] = 51;
        server.notice[2] = 101;
        assert(watch.next(id) && id == 101);
        assert(watch.next(id) && !id);
        server.notice[0] = ext.event | 128;
        assert(!watch.next(id));
        server.notice[0] = ext.event + 1;
        assert(!watch.next(id));
        lose_reply = true;
        assert(!watch.sync());
        server.broken = true;
        assert(!watch.next(id));
    }
    assert(closes == 3);
}
