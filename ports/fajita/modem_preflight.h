/* One observation of the host side with no MSS firmware, calibration
 * files, remoteproc writes, RMTFS daemon or WLAN driver in this image. */
static void modem_preflight(long now, long begin, int quiet, pid_t pd, pid_t tftp) {
    static int phase;
    static long deadline, since, next;
    if (phase < 0 || now - begin < 12000)
        return;
    if (!phase && !quiet && now - begin < 30000)
        return;
    if (!running(pd) || !running(tftp) || !remote_is(FW "adsp.mbn", "running") ||
        ipa_link() || !access("/sys/class/net/wlan0", F_OK) || errno != ENOENT)
        goto failed;
    if (!phase) {
        int memory = rmtfs_window();
        dprintf(1, "MODEM preflight memory=%d idle=%d\n", memory, quiet);
        if (!memory || !quiet || !modules("modem"))
            goto failed;
        phase = 1;
        if (!find_offline_modem() ||
            !(mss_attr("recovery", "enabled") || mss_attr("recovery", "disabled")))
            goto failed;
        dprintf(1, "MODEM preflight offline=1\n");
        phase = 2;
        if (!modules("ipa") || !attr_is(IPA_DEVICE "/version", "3.5.1") || !watch_services())
            goto failed;
        deadline = now + 10000;
        phase = 3;
    }
    if (!mss_attr("state", "offline") || !read_services() ||
        (services.present & (RMTFS | MODEM_SERVICES)))
        goto failed;
    if (phase == 3) {
        if (now >= deadline)
            goto failed;
        if (services.listings != RADIO_LOOKUPS || services.present != HOST_PREREQS)
            return;
        since = now;
        phase = 4;
    }
    if (now >= next) {
        if (!rmtfs_window() || !attr_is(IPA_DEVICE "/version", "3.5.1"))
            goto failed;
        dprintf(1, "MODEM preflight host=1 offline=1 ms=%ld\n", now - since);
        next = now + 10000;
    }
    return;
failed:
    dprintf(1, "MODEM failed=%d services=%u listings=%u\n", phase, services.present, services.listings);
    if (qrtr_fd >= 0)
        close(qrtr_fd);
    phase = -1;
}
