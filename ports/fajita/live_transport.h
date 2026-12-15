/* SPDX-License-Identifier: GPL-2.0-only */
/* The bound module exposes only its fixed hardware check. No protocol
 * field selects a register, a path or an operation. */
#define DRIVER_SELECT TRANSPORT_MODULE "/parameters/select"

static int driver_evidence(unsigned id, const char *label, int page) {
    char status[128], extra;
    unsigned version, generation, transfers, failures;
    unsigned long since, last;
    if (!display_active() || !is_fajita_panel() || (id && !driver_state(id, "1")) ||
        get(TRANSPORT_MODULE "/parameters/sample", status, sizeof status) ||
        sscanf(status, "%u,%u,%lu,%lu,%u,%u%c", &version, &generation, &since, &last,
               &transfers, &failures, &extra) != 6 || version != id || (id && generation != id) ||
        !since || since > last || !transfers || failures)
        return 0;
    say("TRANSPORT %s=%u page=%d us=%ld proof=%s\n", label, id, page, live_us(), status);
    return 1;
}
