/* CDC ECM shares only the USB cable with the paired serial channel. The
 * interface stays down until the user explicitly requests an IPv4 lease.
 * No retries after an error, lost link, lease withdrawal or disconnection. */
#ifndef FAJITA_USB_NETWORK_H
#define FAJITA_USB_NETWORK_H
#define USB_ONLINE NET_ROOT "/run/usb-online"
#define USB_CARRIER NET_ROOT "/sys/class/net/usb0/carrier"
#define USB_IFNAME NET_ROOT "/config/usb_gadget/h/functions/ecm.usb0/ifname"

static pid_t usb_client;
static long usb_timeout, usb_check;

static int expected_usb_interface(void) {
    char name[32];
    return !get(USB_IFNAME, name, sizeof name) && !strcmp(name, NET_INTERFACE);
}

static void init_usb_network(void) {
    int ready = expected_usb_interface() && usb_interface(0);
    state.link = ready ? DISCONNECTED : UNAVAILABLE;
    dprintf(1, "USB_NET ready=%d\n", ready);
}

static void end_usb_network(int reason) {
    unlink(USB_ONLINE);
    stop_client(usb_client);
    usb_client = 0;
    withdraw_lease();
    memset(state.ipv4, 0, sizeof state.ipv4);
    if (!expected_usb_interface() || !usb_interface(0))
        reason = UNAVAILABLE;
    state.link = reason;
    dprintf(1, "USB_NET stopped=%s\n", reason == DISCONNECTED ? "manual" : "error");
}

static void start_usb_network(long now) {
    if ((state.link != DISCONNECTED && state.link != DHCP_FAILED) || state.seconds_left < 35)
        return;
    dprintf(1, "USB_NET requested=manual\n");
    if (!expected_usb_interface() || !usb_interface(1)) {
        end_usb_network(UNAVAILABLE);
        return;
    }
    state.link = DHCP;
    usb_timeout = now + 25000;
    usb_check = now;
}

static void usb_network_tick(long now) {
    if ((state.link != DHCP && state.link != CONNECTED) || now < usb_check)
        return;
    usb_check = now + 250;
    char carrier[8], address[INET_ADDRSTRLEN];
    int linked = !get(USB_CARRIER, carrier, sizeof carrier) && !strcmp(carrier, "1");
    if (!expected_usb_interface() || (!linked && usb_client) ||
        (state.link == DHCP && now >= usb_timeout)) {
        end_usb_network(DHCP_FAILED);
        return;
    }
    if (!linked)
        return;
    if (!usb_client) {
        usb_client = request_lease();
        if (usb_client <= 1) {
            usb_client = 0;
            end_usb_network(DHCP_FAILED);
            return;
        }
        dprintf(1, "USB_NET dhcp=started\n");
    }
    if (!running(usb_client)) {
        usb_client = 0;
        end_usb_network(DHCP_FAILED);
        return;
    }
    struct in_addr ip;
    if (!get(ADDRESS_FILE, address, sizeof address) &&
        inet_pton(AF_INET, address, &ip) == 1 && unicast(ip)) {
        if (state.link != CONNECTED) {
            if (!replace_text(USB_ONLINE, USB_ONLINE ".new", "connected", 0644)) {
                end_usb_network(DHCP_FAILED);
                return;
            }
            dprintf(1, "USB_NET lease=ipv4\n");
        }
        memcpy(state.ipv4, &ip, sizeof state.ipv4);
        state.link = CONNECTED;
    } else if (state.link == CONNECTED)
        end_usb_network(DHCP_FAILED);
}
#endif
