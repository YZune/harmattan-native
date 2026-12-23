/* The only client interface is a fixed-size message from the local desktop.
 * Root owns /run. Never take paths, device numbers or shell commands here. */
#if defined(WITH_ROM) || defined(WITH_RETAIL_UI)
#include "civil.h"
static void set_clock(uint32_t utc) {
    state.clock_mode = NEEDS_TIME;
    unlink("/run/clock-set");
    if (!session_time(utc) || !access("/sys/class/rtc/rtc0", F_OK) || errno != ENOENT)
        return;
    struct timespec sample = {utc, 0};
    int out = open("/run/clock-set.new", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC | O_NOFOLLOW, 0644);
    if (out < 0)
        return;
    if (!close(out) && !clock_settime(CLOCK_REALTIME, &sample) &&
        !rename("/run/clock-set.new", "/run/clock-set")) {
        state.clock_mode = CONFIRMED;
        dprintf(1, "CONTROLS clock=confirmed\n");
    } else {
        unlink("/run/clock-set.new");
    }
}
#endif

static int start_controls(void) {
#ifdef WITH_ROM
    state.clock_mode = NEEDS_TIME;
#endif
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = CONTROL_PATH};
    if (fd < 0)
        return -1;
    if (bind(fd, (struct sockaddr *)&addr, sizeof addr) ||
        chown(CONTROL_PATH, 1000, 1000) || chmod(CONTROL_PATH, 0600) || listen(fd, 4)) {
        close(fd);
        return -1;
    }
    return fd;
}

static long sound_focus_until;
static void control_command(const struct request *request) {
    switch (request->action) {
#ifdef WITH_RETAIL_UI
    case READ_SETTINGS:
        /* Unlike the Sounds page, background synchronization never takes focus. */
        break;
#endif
    case QUERY:
        sound_focus_until = request->level == 1 ? now_ms() + 1700 : 0;
        break;
#if defined(WITH_ROM) || defined(WITH_RETAIL_UI)
    case SET_CLOCK:
        set_clock(request->utc);
        break;
#endif
#ifdef WITH_USB_NET
    case CONNECT_USB:
        start_usb_network(now_ms());
        break;
    case DISCONNECT_USB:
        if (state.link == CONNECTED || state.link == DHCP)
            end_usb_network(DISCONNECTED);
        break;
#endif
#if defined(WITH_WLAN_TRIAL) && !defined(WCN739_WLAN)
#ifdef WITH_WIFI_SCAN
    case TEST_WIFI_SCAN:
#elif defined(WITH_WIFI_JOIN)
    case TEST_WIFI_JOIN:
#else
    case TEST_WLAN_DRIVER:
#endif
        arm_driver(now_ms());
        break;
#elif defined(WITH_MODEM_POWER) && !defined(WITH_HOST_POWER) && !defined(WCN739_SERVICES)
    case TEST_MODEM:
        if (state.link == RADIO_OFF && radio_request(&radio_state, now_ms(), state.seconds_left)) {
            dprintf(1, "MODEM requested=button\n");
            state.link = RADIO_STARTING;
        }
        break;
#endif
#ifdef WITH_WIFI
    case ENABLE_WIFI:
        if (state.link == RADIO_OFF && radio_request(&radio_state, now_ms(), state.seconds_left)) {
            dprintf(1, "MODEM requested=manual\n");
            state.link = RADIO_STARTING;
        }
        break;
    case SCAN:
        if (wpa > 0 && !state.scanning)
            next_scan = 0;
        break;
#endif
#if defined(WITH_WIFI) || defined(WITH_WIFI_JOIN)
    case JOIN:
        join_network(request);
        break;
    case FORGET:
#ifdef WITH_WIFI_JOIN
        if (radio_state.stage == RADIO_RUNNING && selected_id >= 0) {
            disconnect_wifi(RADIO_OFF);
            dprintf(1, "WIFI stopped=manual\n");
        }
#else
        if (radio_state.stage == RADIO_RUNNING)
            disconnect_wifi(DISCONNECTED);
#endif
        break;
#endif
    case SET_VOLUME:
        if (request->level <= 5) {
            state.volume = request->level;
            if (!state.volume)
                stop_tone();
        }
        break;
#ifndef WITH_RETAIL_UI
    case CHIME:
        if (state.volume && state.audio && state.link != RADIO_STARTING)
            play_tone(request->level);
        break;
    case STOP_TONE:
        stop_tone();
        break;
#endif
    case SET_BRIGHTNESS:
        if (request->level >= 1 && request->level <= 5) {
            int out = open("/run/brightness", O_CREAT | O_WRONLY | O_CLOEXEC | O_NOFOLLOW, 0600);
            char value = '0' + request->level;
            if (out >= 0) {
                if (write(out, &value, 1) == 1)
                    state.brightness = request->level;
                close(out);
            }
        }
        break;
    }
}

static void poll_controls(int fd) {
    struct pollfd event = {fd, POLLIN, 0};
    if (poll(&event, 1, 100) != 1)
        return;
    int client = accept4(fd, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
    if (client < 0)
        return;
    struct ucred creds;
    socklen_t len = sizeof creds;
    struct request req = {0};
    event.fd = client;
    if (!getsockopt(client, SOL_SOCKET, SO_PEERCRED, &creds, &len) &&
        len == sizeof creds && creds.uid == 1000 && poll(&event, 1, 100) == 1 &&
        recv(client, &req, sizeof req, MSG_TRUNC) == sizeof req && req.version == CONTROL_VERSION) {
        char end[32];
        state.seconds_left = 0;
        state.gpu = !access("/run/turnip", F_OK);
        if (!get("/run/ui-until", end, sizeof end)) {
            long left = strtol(end, NULL, 10) - now_ms();
            if (left > 0 && left <= UI_SECONDS * 1000L)
                state.seconds_left = (left + 999) / 1000;
        }
        control_command(&req);
        send(client, &state, sizeof state, MSG_NOSIGNAL);
    }
    erase_secret(&req, sizeof req);
    close(client);
}
