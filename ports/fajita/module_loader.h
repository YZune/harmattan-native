/* Each finit_module can block. For dependent drivers check the live
 * prerequisites after opening each file, before handing it to the kernel. */
#ifndef FAJITA_MODULE_LOADER_H
#define FAJITA_MODULE_LOADER_H
static int load_modules(const char *group, int (*allow)(void *), void *context) {
    char path[128];
    snprintf(path, sizeof path, "/etc/modules.%s", group);
    FILE *f = fopen(path, "re");
    if (!f)
        return 0;
    int count = 0, error = 0;
    while (fgets(path, sizeof path, f)) {
        size_t end = strcspn(path, "\n");
        if (!path[end] || strncmp(path, "/modules/", 9) || strstr(path, "..")) {
            error = EINVAL;
            break;
        }
        path[end] = 0;
        int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        if (fd < 0) {
            error = errno;
            break;
        }
#if defined(WITH_WLAN_TRIAL) || defined(WCN739_MOBILE)
        if (allow)
            dprintf(1, "WLAN inserting=%d\n", count + 1);
#endif
#ifdef WCN739_DAILY
        /* VoiceMMode1 is 8 kHz while QUAT_MI2S_RX is fixed to 48 kHz in BE fixup. */
        const char *params = !strcmp(path, "/modules/snd-soc-tfa98xx.ko") ? "pcm_no_constraint=1" : "";
#else
        const char *params = "";
#endif
        if (allow && !allow(context))
            error = ECANCELED;
#ifdef BT_PROTOCOL_MODULES
        /* Only the pinned, already loaded protocol dependency is shared. */
        else if (allow && !strcmp(path, "/modules/rfkill.ko") && !access("/sys/module/rfkill", F_OK))
            error = 0;
#endif
        else if (syscall(SYS_finit_module, fd, params, 0))
            error = errno;
        close(fd);
        if (error)
            break;
        ++count;
#if defined(WITH_WLAN_TRIAL) || defined(WCN739_MOBILE)
        if (allow)
            dprintf(1, "WLAN inserted=%d\n", count);
#endif
    }
    int ok = count && feof(f) && !ferror(f) && !error;
    fclose(f);
    dprintf(1, "DRIVER group=%s count=%d errno=%d\n", group, count, error);
    return ok;
}

static int modules(const char *group) {
    return load_modules(group, NULL, NULL);
}
#endif
