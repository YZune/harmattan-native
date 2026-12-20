/* The original Sysuid can map a charging preview after the first Home
 * capture. Only wait for a visible notification above Screen Lock. */
static int sysuid_preview(Window w, Atom property, Atom notification) {
    XWindowAttributes a;
    XClassHint hint = {0};
    if (!XGetWindowAttributes(d, w, &a) || a.map_state != IsViewable ||
        a.class != InputOutput || !XGetClassHint(d, w, &hint))
        return 0;
    int sysuid = (hint.res_name && !strcasecmp(hint.res_name, "sysuid")) ||
                 (hint.res_class && !strcasecmp(hint.res_class, "sysuid"));
    XFree(hint.res_name);
    XFree(hint.res_class);
    if (!sysuid)
        return 0;
    char *title = NULL;
    int preview = XFetchName(d, w, &title) && title &&
                  !strcmp(title, "MCompositorNotificationSinkWindow");
    XFree(title);
    if (preview || !property || !notification)
        return preview;
    Atom actual;
    int format;
    unsigned long count, after;
    unsigned char *data = NULL;
    if (XGetWindowProperty(d, w, property, 0, 16, False, XA_ATOM, &actual,
                           &format, &count, &after, &data) == Success &&
        actual == XA_ATOM && format == 32) {
        for (unsigned long i = 0; i < count; ++i)
            if (((Atom *)data)[i] == notification)
                preview = 1;
    }
    XFree(data);
    return preview;
}

static int lock_preview(void) {
    Window r, parent, *children;
    unsigned count;
    if (!lock_is_ready() || guard.standby ||
        !XQueryTree(d, root, &r, &parent, &children, &count))
        return 0;
    Atom property = XInternAtom(d, "_NET_WM_WINDOW_TYPE", True);
    Atom notification = XInternAtom(d, "_NET_WM_WINDOW_TYPE_NOTIFICATION", True);
    /* XQueryTree lists siblings from bottom to top. */
    int above = 0, preview = 0;
    for (unsigned i = 0; i < count; ++i) {
        if (children[i] == guard.window)
            above = 1;
        else if (above && sysuid_preview(children[i], property, notification)) {
            preview = 1;
            break;
        }
    }
    XFree(children);
    return preview;
}
