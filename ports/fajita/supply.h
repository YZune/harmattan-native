/* Power-supply support for the unmodified, matched SDM845 kernel modules.
 * The kernel owns the charging policy. This process reads power_supply only. */
static int charge_driver_status(int verbose) {
    DIR *dir = opendir("/sys/class/power_supply");
    if (!dir)
        return 0;
    int detected = 0;
    struct dirent *e;
    while ((e = readdir(dir))) {
        if (strcmp(e->d_name, "pmi8998-charger"))
            continue;
        static const char *const keys[] = {"online", "status", "health", "voltage_now",
                                           "current_now"};
        char fields[5][64];
        for (int i = 0; i < 5; i++) {
            char file[384];
            snprintf(file, sizeof file, "/sys/class/power_supply/%s/%s", e->d_name, keys[i]);
            if (get(file, fields[i], sizeof fields[i]))
                strcpy(fields[i], "?");
        }
        if (verbose)
            say("SUPPLY %s online=%s status=%s health=%s voltage_uV=%s current_uA=%s\n", e->d_name,
                fields[0], fields[1], fields[2], fields[3], fields[4]);
        if (!strcmp(fields[0], "1") && !strcmp(fields[1], "Charging") && !strcmp(fields[2], "Good"))
            detected = 1;
    }
    closedir(dir);
    return detected;
}

#ifdef WITH_RESIDENT
/* Load only the unmodified pair pinned for the board. No D-Bus, sysfs
 * or control socket function changes current limits or gauge settings. */
static long supply_started, supply_report;
static int resident_charger(void) {
    struct reading r;
    if (!gauge(&r, 0) || decide(&r, 0) != ALLOW_SESSION ||
        r.decicelsius >= 380 || r.voltage_uv > 4400000 ||
        module("/qcom-spmi-rradc.ko") || module("/qcom_smbx.ko"))
        return 0;
    supply_started = ms();
    return 1;
}
static int resident_supply_ok(void) {
    if (!supply_started || ms()-supply_started < 10000)
        return 1;
    char health[48];
    if (ms() >= supply_report) {
        charge_driver_status(1);
        gauge(&(struct reading){0}, 1);
        supply_report = ms()+30000;
    }
    return !get("/sys/class/power_supply/pmi8998-charger/health", health, sizeof health)
           && !strcmp(health, "Good");
}
#else
static int probe_supply(struct reading *r) {
    if (!input_ok(r))
        return 0;
    int before = r->capacity;
    long end = ms() + 12000;
    while (!configured() && ms() < end) {
        bind_usb();
        usleep(240000);
    }
    if (!configured() || !gauge(r, 0) || !input_ok(r) || r->capacity < before)
        return 0;
    /* No module arguments or changes to system power settings. */
    if (module("/qcom-spmi-rradc.ko") || module("/qcom_smbx.ko"))
        return 0;
    for (int sample = 0; sample < 5; sample++) {
        if (port >= 0)
            send_frame();
        sleep(3);
        if (!configured() || !gauge(r, 1) || !input_ok(r) || r->capacity < before)
            return 0;
        int online = charge_driver_status(1);
        if (sample >= 1 && online && r->charging && r->current_ua > 0)
            return 1;
    }
    return 0;
}
#endif
