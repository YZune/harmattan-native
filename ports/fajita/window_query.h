// SPDX-License-Identifier: GPL-2.0-or-later
/* Xlib remains the sole owner of events. Use its connection for checked
 * XCB reads, with the standard Xproto.h wire layouts for the replies. */
#if __has_include(<xcb/xcbext.h>) && __has_include(<X11/Xlib-xcb.h>)
#include <X11/Xlib-xcb.h>
#include <xcb/xcbext.h>
#else
/* The pinned AArch64 image has libxcb and libX11-xcb, but no xcb-dev. */
struct xcb_connection_t;
struct child_cookie { unsigned int sequence; };
extern struct xcb_connection_t *XGetXCBConnection(Display *);
extern struct child_cookie xcb_get_window_attributes(struct xcb_connection_t *, uint32_t);
extern struct child_cookie xcb_get_geometry(struct xcb_connection_t *, uint32_t);
extern struct child_cookie xcb_get_property(struct xcb_connection_t *, uint8_t, uint32_t, uint32_t,
                                            uint32_t, uint32_t, uint32_t);
extern void *xcb_wait_for_reply(struct xcb_connection_t *, unsigned int, void **);
#endif

static struct child_query query_child(void *wire, uint32_t id) {
    struct child_query q = {0};
    q.attributes = xcb_get_window_attributes(wire, id).sequence;
    q.geometry = xcb_get_geometry(wire, id).sequence;
    q.class_hint = xcb_get_property(wire, 0, id, XA_WM_CLASS, XA_STRING, 0, 256).sequence;
    return q;
}

static int child_attributes(void *wire, struct child_query q, Window id,
                            XWindowAttributes *attrs, xGetPropertyReply **hint) {
    xGetWindowAttributesReply *a = xcb_wait_for_reply(wire, q.attributes, NULL);
    xGetGeometryReply *g = xcb_wait_for_reply(wire, q.geometry, NULL);
    *hint = xcb_wait_for_reply(wire, q.class_hint, NULL);
    if (a && g) {
        *attrs = (XWindowAttributes){
            .x = g->x, .y = g->y, .width = g->width, .height = g->height,
            .depth = g->depth, .map_state = a->mapState, .class = a->class,
            .override_redirect = a->override,
        };
        free(a);
        free(g);
        return 1;
    }
    /* A client can disappear mid-query. Repeat the original Xlib lookup
     * and error handling. Never remember a rejection from a failed read. */
    free(a);
    free(g);
    free(*hint);
    *hint = NULL;
    return XGetWindowAttributes(d, id, attrs);
}

static int borrow_hint(xGetPropertyReply *reply, XClassHint *hint) {
    if (!reply)
        return 0;
    if (reply->propertyType == None)
        return 1;
    if (reply->propertyType != XA_STRING || reply->format != 8 || reply->bytesAfter ||
        reply->nItems > (uint64_t)reply->length * 4)
        return 0;
    unsigned char *data = (unsigned char *)(reply + 1);
    uint32_t second = child_class_offset(data, reply->nItems);
    if (!second)
        return 0;
    hint->res_name = (char *)data;
    hint->res_class = (char *)data + second;
    return 1;
}
