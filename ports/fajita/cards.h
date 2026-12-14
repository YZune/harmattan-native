/* A single fixed-size task preview, on demand. Home remains the owner of
 * all XIDs. This worker can only read a canvas-sized drawable on the same server.
 * It has a separate X connection, SHM transfer, command buffers and fence. */
static struct {
    pthread_t thread;
    int fd, started, running;
    unsigned completed, refused;
} card_server = {.fd = -1};

static int fetch_card(Display *connection, const struct card_request *request) {
    Window parent;
    int x, y;
    unsigned w, h, border, depth;
    shm_failed = 0;
    if (request->layout >= CARD_LAYOUTS || !request->ticket || !request->pixmap ||
        !XGetGeometry(connection, request->pixmap, &parent, &x, &y, &w, &h, &border, &depth) ||
        border || w != CANVAS_W || h != CANVAS_H || depth != 24 || shm_failed ||
        !shared_image(request->pixmap))
        return 0;
    /* The GUI is the only producer and issues its next request only after
     * releasing this snapshot. No other X request uses this SHM segment. */
    struct card_snapshot notice = {request->ticket, segment.shmid};
    if (send(card_server.fd, &notice, sizeof notice, MSG_NOSIGNAL | MSG_DONTWAIT) != sizeof notice)
        return 0;
    memcpy(thumbnail.input.data, shared_surface->data, SURFACE_BYTES);
    if (enqueue_gpu(&thumbnail, filters[request->layout]) != VK_SUCCESS ||
        gpu_finish(&thumbnail) != VK_SUCCESS)
        return -1; /* Never reuse the buffer after a fence failure. */
    return 1;
}

static void *serve_cards(void *unused) {
    (void)unused;
    thumbnail_reader = 1;
    Display *connection = XOpenDisplay(":0");
    struct pollfd p = {card_server.fd, POLLIN, 0};
    if (!connection || !attach_image(connection, 1000) || shared_surface->byte_order != LSBFirst ||
        shared_surface->red_mask != 0xff0000 || shared_surface->green_mask != 0xff00 ||
        shared_surface->blue_mask != 255)
        goto done;
    while (poll(&p, 1, -1) > 0 && p.revents == POLLIN) {
        struct card_request request;
        if (recv(p.fd, &request, sizeof request, MSG_TRUNC) != sizeof request)
            break;
        int status = fetch_card(connection, &request);
        struct iovec parts[] = {{&request.ticket, sizeof request.ticket}, {thumbnail.output.data, CARD_BYTES}};
        struct msghdr reply = {.msg_iov = parts, .msg_iovlen = status == 1 ? 2 : 1};
        ssize_t sent = sendmsg(p.fd, &reply, MSG_NOSIGNAL | MSG_DONTWAIT);
        if (sent == (ssize_t)(sizeof request.ticket + CARD_BYTES))
            ++card_server.completed;
        else
            ++card_server.refused;
        if (status < 0 || (sent < 0 && errno != EAGAIN))
            break;
    }
done:
    detach_surface();
    if (connection)
        XCloseDisplay(connection);
    shutdown(p.fd, SHUT_RDWR);
    return NULL;
}

static void start_cards(void) {
    card_server.started = 1;
    int fd = card_server.fd;
    if (fd < 0)
        return;
    int size = CARD_BYTES + 4096;
    if (filters[0] && !setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &size, sizeof size) &&
        !pthread_create(&card_server.thread, NULL, serve_cards, NULL))
        card_server.running = 1;
    else
        shutdown(fd, SHUT_RDWR);
}

static void stop_cards(void) {
    if (card_server.fd < 0)
        return;
    shutdown(card_server.fd, SHUT_RDWR);
    if (card_server.running)
        pthread_join(card_server.thread, NULL);
    close(card_server.fd);
    card_server.fd = -1;
}
