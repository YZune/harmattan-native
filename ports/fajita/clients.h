/* Only publish mapped application windows. Keep original mapping order
 * separate from the changing bottom-to-top order returned by XQueryTree. */
static int application_window(Window w) {
    for (int k = CALC; k < ROLE_COUNT; ++k)
        if (w && win[k] == w)
            return 1;
    return 0;
}

static int contains(const Window *list, int n, Window w) {
    for (int i = 0; i < n; i++)
        if (list[i] == w)
            return 1;
    return 0;
}

static void publish_clients(const Window *children, unsigned count) {
    static Window mapped[ROLE_COUNT], stacking[ROLE_COUNT];
    static int previous = 0;
    Window stack[ROLE_COUNT] = {0}, sequence[ROLE_COUNT] = {0};
    int n = 0, length = 0;
    for (unsigned i = 0; i < count && n < ROLE_COUNT; ++i) {
        Window w = children[i];
        if (w && (w == win[DESKTOP] || application_window(w)))
            stack[n++] = w;
    }
    if (n == previous && !memcmp(stacking, stack, sizeof stack))
        return;
    for (int i = 0; i < previous; ++i)
        if (contains(stack, n, mapped[i]))
            sequence[length++] = mapped[i];
    for (int i = 0; i < n; ++i) {
        if (contains(sequence, length, stack[i]))
            continue;
        sequence[length++] = stack[i];
        const unsigned long state[] = {NormalState, None};
        XChangeProperty(d, stack[i], state_atom, state_atom, 32, PropModeReplace,
                        (const unsigned char *)state, 2);
    }
    if (memcmp(sequence, mapped, sizeof mapped)) {
        memcpy(mapped, sequence, sizeof mapped);
        XChangeProperty(d, root, clients_atom, XA_WINDOW, 32, PropModeReplace,
                        (const unsigned char *)mapped, length);
    }
    memcpy(stacking, stack, sizeof stacking);
    XChangeProperty(d, root, stack_atom, XA_WINDOW, 32, PropModeReplace,
                    (const unsigned char *)stacking, n);
    previous = n;
    printf("CLIENTS count=%d top=%lx\n", n, n ? stack[n - 1] : 0UL);
    XFlush(d);
}

/* Ask a client that opted in to close, allowing its own save/cancel dialog.
 * Never kill a process or force-destroy a window. */
static int close_request(Window w, long timestamp) {
    Atom *protocols = NULL;
    int n = 0, sent = 0;
    if (!application_window(w) || !XGetWMProtocols(d, w, &protocols, &n))
        return 0;
    for (int i = 0; i < n; ++i) {
        if (protocols[i] != delete_atom)
            continue;
        XEvent msg = {0};
        msg.xclient.type = ClientMessage;
        msg.xclient.window = w;
        msg.xclient.message_type = protocols_atom;
        msg.xclient.format = 32;
        msg.xclient.data.l[0] = (long)delete_atom;
        msg.xclient.data.l[1] = timestamp;
        if (XSendEvent(d, w, False, NoEventMask, &msg)) {
            XFlush(d);
            sent = 1;
            printf("CLOSE request id=%lx\n", w);
        }
        break;
    }
    XFree(protocols);
    return sent;
}
