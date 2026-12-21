/* The PR1.3 sysroot has libxcb but lacks the ARM32 DAMAGE bindings
 * and headers. Keep the two checked DAMAGE requests on a private
 * connection. Qt owns its own X events and error handlers. */
#ifndef FAJITA_PIXMAP_DAMAGE_H
#define FAJITA_PIXMAP_DAMAGE_H
#include <stdint.h>
#include <stdlib.h>
#include <sys/uio.h>

namespace PixmapDamage {
struct Connection;
struct Extension { const char *name; int id; };
struct ExtensionReply {
    uint8_t response, pad;
    uint16_t sequence;
    uint32_t length;
    uint8_t present, opcode, event, error;
};
struct Request { size_t count; Extension *extension; uint8_t opcode, noReply; };
struct Cookie { unsigned sequence; };
extern "C" {
Connection *xcb_connect(const char *, int *);
void xcb_disconnect(Connection *);
int xcb_connection_has_error(Connection *);
const ExtensionReply *xcb_get_extension_data(Connection *, Extension *);
unsigned xcb_generate_id(Connection *);
unsigned xcb_send_request(Connection *, int, iovec *, const Request *);
void *xcb_wait_for_reply(Connection *, unsigned, void **);
void *xcb_request_check(Connection *, Cookie);
void *xcb_poll_for_event(Connection *);
Cookie xcb_get_input_focus(Connection *);
void *xcb_get_input_focus_reply(Connection *, Cookie, void **);
}

class Watch {
    Connection *link;
    uint8_t event;
    Watch(const Watch &);
    Watch &operator=(const Watch &);

    static Extension *extension() {
        static Extension damage = {"DAMAGE", 0};
        return &damage;
    }

    unsigned request(uint8_t opcode, uint32_t *data, size_t bytes) {
        Request spec = {1, extension(), opcode, opcode == 1};
        // XCB reserves two entries before the first payload vector.
        iovec parts[3] = {};
        parts[2].iov_base = data;
        parts[2].iov_len = bytes;
        return xcb_send_request(link, 1 /* checked */, parts + 2, &spec);
    }

public:
    Watch() : link(0), event(0) {}
    ~Watch() {
        if (link)
            xcb_disconnect(link);
    }

    bool open() {
        link = xcb_connect(0, 0);
        if (!link || xcb_connection_has_error(link))
            return false;
        const ExtensionReply *ext = xcb_get_extension_data(link, extension());
        if (!ext || !ext->present || !ext->event)
            return false;
        event = ext->event;
        uint32_t version[] = {0, 1, 0}; // DamageQueryVersion 1.0
        unsigned seq = request(0, version, sizeof version);
        if (!seq)
            return false;
        void *error = 0;
        uint32_t *reply = static_cast<uint32_t *>(xcb_wait_for_reply(link, seq, &error));
        bool ok = reply && !error && reply[2] == 1 && !xcb_connection_has_error(link);
        free(reply);
        free(error);
        return ok;
    }

    uint32_t track(uint32_t drawable) {
        uint32_t id = xcb_generate_id(link);
        if (!id || id == UINT32_MAX)
            return 0;
        // DamageCreate, ReportNonEmpty. The level occupies byte 12 on ARMEL.
        uint32_t create[] = {0, id, drawable, 3};
        Cookie sent = {request(1, create, sizeof create)};
        if (!sent.sequence)
            return 0;
        void *error = xcb_request_check(link, sent);
        if (error) {
            free(error);
            return 0;
        }
        return xcb_connection_has_error(link) ? 0 : id;
    }

    // One round trip orders previous damage before a new paint. The reply
    // contents are unused. Check again without waiting at each draw.
    bool sync() {
        void *reply = xcb_get_input_focus_reply(link, xcb_get_input_focus(link), 0);
        if (!reply)
            return false;
        free(reply);
        return !xcb_connection_has_error(link);
    }

    bool next(uint32_t &id) {
        uint32_t *notice = static_cast<uint32_t *>(xcb_poll_for_event(link));
        id = 0;
        if (notice) {
            if ((notice[0] & 255) == event) // DamageNotify, no synthetic events
                id = notice[2];
            free(notice);
            if (!id)
                return false;
        }
        return !xcb_connection_has_error(link);
    }
};
}
#endif
