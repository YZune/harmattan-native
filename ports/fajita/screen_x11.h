// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_SCREEN_X11_H
#define FAJITA_SCREEN_X11_H
#include <X11/Xlibint.h>
#include "screen_wire.h"

static inline int screen_opcode(Display *display) {
    int op, first, error;
    return XQueryExtension(display, SCREEN_EXTENSION, &op, &first, &error) ? op : 0;
}

/* Use the caller's connection. The synchronous reply orders the pixmap
 * change with Qt's requests, and the root sample with PropertyNotify. */
static inline struct screen_reply screen_request(Display *dpy, int op, int action,
                                                 Window window, struct screen_ticket ticket) {
    struct screen_request req = {op, action, sizeof req / 4, window, ticket};
    struct screen_reply reply = {0};
    xReply wire;
    LockDisplay(dpy);
#ifdef __arm__
    /* PR1.3 predates _XGetRequest and the split 64-bit request counter. */
    if (dpy->bufmax - dpy->bufptr < (long)sizeof req)
        _XFlush(dpy);
    void *p = dpy->last_req = dpy->bufptr;
    dpy->bufptr += sizeof req;
    ++dpy->request;
#else
    void *p = _XGetRequest(dpy, op, sizeof req);
#endif
    if (p) {
        memcpy(p, &req, sizeof req);
        if (_XReply(dpy, &wire, 0, xTrue))
            memcpy(&reply, &wire, sizeof reply);
    }
    UnlockDisplay(dpy);
    SyncHandle();
    return reply;
}
#endif
