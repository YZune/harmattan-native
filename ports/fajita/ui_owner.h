#ifndef FAJITA_UI_OWNER_H
#define FAJITA_UI_OWNER_H
static unsigned long owner_pid(Window window) {
    Atom key = XInternAtom(d, "_NET_WM_PID", True), type;
    unsigned char *data = NULL;
    unsigned long n, rest, pid = 0;
    int format;
    if (key && XGetWindowProperty(d, window, key, 0, 1, False, XA_CARDINAL,
                                  &type, &format, &n, &rest, &data) == Success &&
        type == XA_CARDINAL && format == 32 && n == 1 && !rest)
        pid = *(unsigned long *)data;
    if (data)
        XFree(data);
    return pid;
}
#endif
