/* A failed DCS read must stay distinguishable from a zero register value.
 * This is a root-only status attribute from the optional pinned module. */
#define PANEL_STATUS "/sys/module/fajita_panel_state/parameters/status"
static void report_dcs(const char *phase, void (*log_line)(const char *, ...)) {
    char buf[112];
    if (!is_fajita_panel() || !display_active()) {
        log_line("DCS phase=%s inactive\n", phase);
        return;
    }
    if (get(PANEL_STATUS, buf, sizeof buf)) {
        log_line("DCS phase=%s unavailable\n", phase);
        return;
    }
    log_line("DCS phase=%s %s\n", phase, buf);
}
