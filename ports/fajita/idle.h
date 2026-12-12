/* Diagnostic only. No user-space charger writes. If explicitly included, the
 * matching kernel drivers own charging. Power cancels the bounded wait. */
#include <linux/input.h>
#include <sys/ioctl.h>
#include <poll.h>

static int configured(void) {
    char path[370], state[60];
    snprintf(path, sizeof path, "/sys/class/udc/%s/state", controller);
    return *controller && !get(path, state, sizeof state) && !strcmp(state, "configured");
}

#ifdef KERNEL_POWER
#include "supply.h"
#endif
static int wait_on_usb(void) {
    struct reading r = {0};
    for (int attempt = 0; attempt < 20; attempt++) {
        if (gauge(&r, 0))
            break;
        usleep(100000);
    }
    if (!gauge(&r, 1))
        return 0;
    if (before_session(&r, CHARGE_TARGET) == ALLOW_SESSION)
        return 1;
#ifdef KERNEL_POWER
    if (!probe_supply(&r)) {
        say("SUPPLY unable to confirm stable charging\n");
        return 0;
    }
#endif
    if (before_session(&r, CHARGE_TARGET) != WAIT_ON_USB)
        return 0;
    int button = power_key();
    if (button < 0)
        return 0;
    long begin = ms(), next = 0, notify = 0;
    int prior = r.capacity;
    long last_increase = begin;
    int terminal = vt;
    vt = -1;
    int permit = 0;
#define TARGET_STR_INNER(x) #x
#define TARGET_STR(x) TARGET_STR_INNER(x)
    say("IDLE monitoring USB power target=" TARGET_STR(CHARGE_TARGET) "\n");
#undef TARGET_STR
#undef TARGET_STR_INNER
    while (ms() - begin < MAX_IDLE_SECONDS * 1000L) {
        long elapsed = ms() - begin;
        if (ms() >= next) {
            bind_usb();
            if (!gauge(&r, 0) || r.capacity < prior ||
                before_session(&r, CHARGE_TARGET) == STOP_SESSION) {
                say("IDLE stopped on battery reading\n");
                break;
            }
            if (r.capacity > prior)
                last_increase = ms();
            if (ms() - last_increase > 900000) {
                say("IDLE no capacity increase in 15 minutes\n");
                break;
            }
            if (!configured() && elapsed >= 15000) {
                say("IDLE USB disconnected\n");
                break;
            }
            int report = ms() >= notify || prior != r.capacity;
#ifdef KERNEL_POWER
            if (!input_ok(&r) || !charge_driver_status(report)) {
                say("IDLE input unavailable\n");
                break;
            }
#endif
            if (report) {
                say("IDLE elapsed=%ld seconds\n", elapsed / 1000);
                if (!gauge(&r, 1) || r.capacity < prior ||
                    before_session(&r, CHARGE_TARGET) == STOP_SESSION)
                    break;
                if (terminal >= 0)
                    dprintf(terminal,
                            "\033[2J\033[HOnePlus 6T - Harmattan RAM\nBattery %d%% / %d%% - "
                            "%s\nPress Power "
                            "to return to fastboot.\n",
                            r.capacity, CHARGE_TARGET, r.charging ? "charging" : "checking");
                prior = r.capacity;
                notify = ms() + (elapsed < 30000 ? 10000 : 120000);
            }
            if (port >= 0 && (report || elapsed < 15000))
                send_frame();
            if (before_session(&r, CHARGE_TARGET) == ALLOW_SESSION && configured()) {
                permit = 1;
                break;
            }
            next = ms() + 3000;
        }
        struct pollfd p = {button, POLLIN, 0};
        int rc = poll(&p, 1, 1000);
        if (rc < 0 && errno == EINTR)
            continue;
        if (rc < 0 || (p.revents & (POLLERR | POLLHUP | POLLNVAL)))
            break;
        if (rc > 0) {
            struct input_event ev[16];
            int n = read(button, ev, sizeof ev);
            for (int k = 0; k < n / (int)sizeof ev[0]; k++)
                if (ev[k].type == EV_KEY && ev[k].code == KEY_POWER && ev[k].value == 1) {
                    say("IDLE Power key pressed\n");
                    goto done;
                }
        }
    }
done:
    vt = terminal;
    close(button);
    say("IDLE exit elapsed=%ld permit=%d\n", (ms() - begin) / 1000, permit);
    return permit;
}
