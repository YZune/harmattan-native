/* An opaque still is eligible only while the same window owns every
 * pixel. Read the original desktop before and after the Qt render. */
static int density_request(Window window) {
    char request[64], result[64];
    snprintf(request, sizeof request, "/run/density-%lu", window);
    snprintf(result, sizeof result, "/tmp/density-%lu.ready", window);
    int fd = open(request, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0)
        return 0;
    close(fd);
    long until = msec() + 720;
    do {
        fd = open(result, O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
        if (fd >= 0 || errno != ENOENT)
            break;
        usleep(4000);
    } while (msec() < until);
    unlink(request);
    if (fd < 0)
        return 0;
    unlink(result);
    struct stat st;
    int ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == 1000 &&
             st.st_size == sizeof density_image &&
             read(fd, density_image, sizeof density_image) == sizeof density_image;
    close(fd);
    return ok;
}

static int density_matches(void) {
    for (int y = 0; y < HEIGHT; ++y)
        for (int x = 0; x < WIDTH; ++x) {
            unsigned pixel;
            memcpy(&pixel, previous + 4*(y*WIDTH+x), 4);
            if ((pixel ^ density_image[(WIDTH-1-x)*HEIGHT+y]) & 0xffffff)
                return 0;
        }
    return 1;
}

static void density_shot(const char *label) {
    long start = frame_us();
    Window window = win[front];
    if (!window || blanked || locking() || guard.window || pages.fd < 0 || !output.running ||
        gpu_off || !density_request(window)) {
        printf("UI_TEST failed=density-request\n");
        return;
    }
    long elapsed = frame_us() - start;
    if (!density_matches() || !need_frame(msec(), 1) || !render_frame(NULL, 1, -1) ||
        front == EMPTY || window != win[front] || blanked || locking() || guard.window ||
        !overlay_ready() || !density_matches()) {
        printf("UI_TEST failed=density-window\n");
        return;
    }
    preserve_source();
    density_active = 1;
    int ok = show((struct rows){0, H}, 1, frame_us(), previous);
    density_active = 0;
    if (!ok || gpu_off) {
        printf("UI_TEST failed=density-flip\n");
        return;
    }
    ++requested;
    density_start = frame_us();
    unsigned hash = 2166136261u;
    for (int y = 0; y < HEIGHT*2; ++y)
        for (int x = 0; x < WIDTH*2; ++x)
            hash = (hash ^ (density_texel(x, y) & 0xffffff)) * 16777619u;
    last_hash = hash;
    printf("WM density=%s window=%lx pid=%lu us=%ld matched=2\n",
           label, window, owner_pid(window), elapsed);
    ui_save(label);
}
