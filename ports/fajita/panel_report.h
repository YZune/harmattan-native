/* Optional one-way display probe. No images, keystrokes, touch coordinates
 * or client logs are sent. Filter the kernel messages before reporting. */
#include <sys/klog.h>

static void read_field(const char *dir, const char *name, const char *key) {
    char path[512], value[96];
    snprintf(path, sizeof path, "/sys/class/%s/%s/%s", dir, name, key);
    if (get(path, value, sizeof value) == 0)
        say("DISPLAY_SYS %s/%s=%s\n", name, key, value);
}

static void probe_class(const char *category, const char *const *fields) {
    char path[80];
    snprintf(path, sizeof path, "/sys/class/%s", category);
    DIR *dir = opendir(path);
    if (!dir)
        return;
    struct dirent *e;
    while ((e = readdir(dir))) {
        if (e->d_name[0] == '.' || (!strcmp(category, "drm") && !strstr(e->d_name, "-DSI-")))
            continue;
        for (int i = 0; fields[i]; i++)
            read_field(category, e->d_name, fields[i]);
    }
    closedir(dir);
}

static void display_messages(void) {
    static char data[262144];
    int n = klogctl(3, data, sizeof data - 1);
    if (n <= 0)
        return;
    data[n] = 0;
    int count = 0;
    char *p, *save;
    for (p = strtok_r(data, "\n", &save); p && count < 25; p = strtok_r(NULL, "\n", &save)) {
        if (strstr(p, "Command line") || strstr(p, "command line") || strstr(p, "serial"))
            continue;
        if (strstr(p, "[drm") || strstr(p, "msm_dpu") || strstr(p, "msm_dsi") ||
            strstr(p, "s6e3fc2") || strstr(p, "ams641rw") || strstr(p, "DSI-1") || strstr(p, "msmdrmfb") ||
            strstr(p, "dpu_") || strstr(p, "dsi_") || strstr(p, "mdss:")) {
            say("DISPLAY_KERNEL %.210s\n", p);
            ++count;
        }
    }
}

static void drm_active(void) {
    for (int card = 0; card < 3; ++card) {
        char path[96], buf[256];
        snprintf(path, sizeof path, "/sys/kernel/debug/dri/%d/state", card);
        FILE *f = fopen(path, "r");
        if (!f)
            continue;
        int interesting = 0;
        while (fgets(buf, sizeof buf, f)) {
            if (buf[0] != '\t' && buf[0] != ' ')
                interesting = !strncmp(buf, "crtc[", 5) || !strncmp(buf, "connector[", 10);
            char *s = buf + strspn(buf, " \t");
            if ((interesting && (s == buf || !strncmp(s, "enable=", 7) ||
                                 !strncmp(s, "active=", 7) || !strncmp(s, "mode:", 5))) ||
                (!strncmp(s, "crtc=", 5) && !strstr(s, "(null)")) ||
                (!strncmp(s, "fb=", 3) && atoi(s + 3) > 0))
                say("DRM%d %s", card, s);
        }
        fclose(f);
    }
#ifdef PANEL_STATE
    /* The SDM845 encoder's frame_done_cnt is a timeout counter. */
    for (int i = 0; i < 2; i++) {
        char path[120], buf[196];
        int intf, wb, vsync, underrun, timeout;
        snprintf(path, sizeof path, "/sys/kernel/debug/dri/0/encoder-%d/status", i);
        if (!get(path, buf, sizeof buf) &&
            sscanf(buf, "intf:%d wb:%d vsync:%d underrun:%d frame_done_cnt:%d",
                   &intf, &wb, &vsync, &underrun, &timeout) == 5 && intf >= 0 && wb < 0)
            say("DISPLAY_DPU intf=%d vsync=%d underrun=%d timeout=%d\n",
                intf, vsync, underrun, timeout);
    }
#endif
    FILE *f = fopen("/proc/interrupts", "r");
    if (f) {
        char buf[512];
        while (fgets(buf, sizeof buf, f)) {
            if (strcasestr(buf, "mdss") || strcasestr(buf, "dsi") || strcasestr(buf, "dpu"))
                say("DISPLAY_IRQ %s", buf);
        }
        fclose(f);
    }
}

static void panel_snapshot(const char *phase) {
    say("PANEL_REPORT phase=%s uptime=%ld\n", phase, ms());
    if (!strcmp(phase, "boot")) {
        if (mount("debugfs", "/sys/kernel/debug", "debugfs",
                  MS_RDONLY | MS_NOEXEC | MS_NOSUID | MS_NODEV, "mode=0700"))
            say("DISPLAY_SYS debugfs unavailable=%d\n", errno);
    }
    read_field("tty", "tty0", "active");
    read_field("graphics", "fb0", "mode");
    probe_class("drm", (const char *[]){"enabled", "status", "dpms", "modes", NULL});
    probe_class("backlight",
                (const char *[]){"brightness", "actual_brightness", "max_brightness", "bl_power", NULL});
    drm_active();
    if (strcmp(phase, "live"))
        display_messages();
#ifdef PANEL_STATE
#ifdef PANEL_DRIVER
    if (!strcmp(phase, "end")) {
        char values[1240];
        if (!get("/sys/module/fajita_ams641rw/parameters/epochs", values, sizeof values))
            say("PANEL_EPOCHS %s\n", values);
    }
#endif
    if (!strcmp(phase, "home") || !strcmp(phase, "end"))
        report_dcs(phase, say);
#endif
}

static void monitor_panel(long start) {
    static long next, offset;
    static int stage;
#ifdef DRIVER_DESK
    const int times[] = {14000, 27000, 64000, exited ? 0 : (UI_SECONDS + 40) * 1000};
#elif defined(PROBE_NAME)
    /* Same five DPU observations, with the final one during USB drain. */
    const int times[] = {14000, 19000, 24000, exited ? 0 : UI_SECONDS * 1000};
#elif defined(WITH_HARDWARE)
    static const int times[] = {14000, 27000, 64000, UI_SECONDS * 1000 - 15000};
#else
    static const int times[] = {14000, 27000, 64000, 105000};
#endif
    if (ms() < next)
        return;
    next = ms() + 340;
    if (stage < 4 && ms() - start >= times[stage]) {
        panel_snapshot(stage == 0 ? "home" : stage < 3 ? "live" : "end");
        stage++;
    }
    int fd = open("/tmp/graphics", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0)
        return;
    FILE *f = fdopen(fd, "r");
    if (!f) {
        close(fd);
        return;
    }
    /* Read a complete xbridge metrics record, including all 24 launches. */
    char buf[768];
    if (!fseek(f, offset, SEEK_SET)) {
        for (int i = 0; i < 100 && fgets(buf, sizeof buf, f); ++i) {
            if (!strchr(buf, '\n') && feof(f))
                break;
            offset = ftell(f);
#if defined(PR13_OVERLAY) && defined(UI_CHECK)
            if (gl_log_matches(buf, "WM jpeg_window=lock pid=#")) {
                process_report(system_ui, "LockDecoder", "libsysuid-screenlock-nokia.so");
                jpeg_modules(system_ui, "LockAmJpeg", "LockQtJpeg");
            }
#ifdef MOTION_CHECK
            if (!strncmp(buf, "UI_TEST image=", 14) && strstr(buf, " label=clock front=clock "))
                jpeg_modules(compositor_pid, "MotionAmJpeg", "MotionQtJpeg");
#endif
#ifdef DESKTOP_CHECK
            if (gl_log_matches(buf, "WM jpeg_window=gallery pid=#")) {
                int gallery = boosted("/usr/bin/gallery", "GalleryDecoder", "libgallerycore.so");
                jpeg_modules(gallery, "GalleryAmJpeg", "GalleryQtJpeg");
            }
#endif
#endif
#if defined(PR13_OVERLAY) && (defined(DESKTOP_CHECK) || defined(APPS_CHECK))
            if (!strncmp(buf, "UI_TEST image=", 14) && strstr(buf, " label=key_down "))
                up_key_receipt(0);
            if (!strncmp(buf, "UI_TEST image=", 14) &&
                (strstr(buf, " label=key_up ") || strstr(buf, " label=playing "))) {
                up_key_receipt(strstr(buf, " label=key_up ") != NULL);
                process_report(system_ui, "KeyProbeVolume", "libsysuid-volume-nokia.so");
                process_report(system_ui, "KeyProbeTransport", "libfajita-qmkeys.so");
                process_report(system_ui, "KeyProbeResource", "libresourceqt.so.1");
                process_report(policy_pid, "KeyProbePolicy", "libohm_resource.so");
            }
#endif
#ifdef WITH_PERFORMANCE
            performance_screen(buf);
#endif
#ifdef WITH_HARDWARE
            /* If a library aborts, retain only the error class. Never
             * forward stderr, window titles, clipboard or input text. */
            static int fault;
            if (!fault && (!strncmp(buf, "[xcb] ", 6) || !strncmp(buf, "Assertion failed:", 17) ||
                           !strncmp(buf, "X connection to ", 16) || !strncmp(buf, "X_ERROR ", 8))) {
                fault = 1;
                say("GPU display_error=%d\n", *buf == '[' ? 1 : *buf == 'A' ? 2 :
                    !strncmp(buf, "X_ERROR ", 8) ? 3 : 4);
            }
#endif
            if (
#ifdef DRIVER_DESK
                !strncmp(buf, "DRIVER_PAGE ", 12) || !strncmp(buf, "DRIVER_END ", 11) ||
#endif
#ifdef WITH_RETAIL_UI
#if defined(PR13_OVERLAY) && defined(PR13_CELL_WAIT_MS)
                gl_log_matches(buf, "CELL_WAIT first_boot=# start=# deadline=# check=# stamp=# root=# allowed=#") ||
#endif
                !strcmp(buf, "PANEL controls=ready\n") || !strcmp(buf, "MODE desktop=ready\n") ||
                !strncmp(buf, "XORG release=", 13) || !strcmp(buf, "XORG concurrent_scanout=1\n") ||
                !strncmp(buf, "WM ", 3) || !strncmp(buf, "LOCK ", 5) || !strncmp(buf, "STANDBY ", 8) ||
#endif
#ifdef UI_CHECK
                !strncmp(buf, "UI_TEST ", 8) || !strncmp(buf, "X_WINDOW ", 9) ||
                !strncmp(buf, "FRONT ", 6) || !strncmp(buf, "X_ERROR ", 8) ||
                !strncmp(buf, "MAIN_VOLUME ", 12) || !strncmp(buf, "CARDS ", 6) ||
#endif
#ifdef WITH_WORKLOAD
                !strncmp(buf, "WORKLOAD ", 9) ||
#ifdef WITH_THREADS
                !strncmp(buf, "TASK ", 5) || !strncmp(buf, "STAGES ", 7) ||
#endif
#endif
#ifdef WITH_HARDWARE
                !strncmp(buf, "GPU ", 4) || !strncmp(buf, "LIGHT ", 6) ||
#endif
                !strncmp(buf, "PRESENT ", 8) || !strncmp(buf, "CONTACT ", 8) ||
                !strncmp(buf, "END ", 4) || !strncmp(buf, "DISPLAY ", 8) ||
                !strncmp(buf, "INPUT ", 6) || !strncmp(buf, "KMS ", 4) ||
                !strncmp(buf, "SLOTS ", 6) || !strncmp(buf, "Panel ", 6) ||
                !strncmp(buf, "DISPLAY_COMMIT ", 15) || !strncmp(buf, "WAKE_REQUEST ", 13) ||
                !strncmp(buf, "WAKE_KEY ", 9) || !strncmp(buf, "BRIGHTNESS ", 11) ||
#ifdef PANEL_STATE
                !strncmp(buf, "DCS phase=", 10) ||
#endif
                !strncmp(buf, "REFRESH ", 8) ||
                !strcmp(buf, "Frame readback failed\n") || !strcmp(buf, "Home timeout\n"))
                say("%s", buf);
        }
    }
    fclose(f);
}
