/* PR1.3 xsession/group-desktop starts the three jobs after Home. */
#define VIBRA_NODE "/dev/input/vibra"
#define IMM_RUN "/var/run/immvibed"
#define FEEDBACK_RUN "/tmp/mfeedbackd"

static pid_t imm_pid, ngf_pid, feedback_pid;
static char vibra_stats[112];
static int vibra_ready;

static void send_frame(void);
static void feedback_checkpoint(void) {
    if (port >= 0)
        send_frame();
}

static int vibra_node(void) {
    struct stat st;
    int slots = 0;
    unsigned char effects[(FF_MAX + 8) / 8] = {0};
    int fd = key_device("spmi_haptics");
    if (fd < 0)
        return 0;
    int ok = !fstat(fd, &st) && S_ISCHR(st.st_mode) &&
             ioctl(fd, EVIOCGEFFECTS, &slots) == 0 && slots == 32 &&
             ioctl(fd, EVIOCGBIT(EV_FF, sizeof effects), effects) > 0 &&
             (effects[FF_CUSTOM / 8] & (1u << (FF_CUSTOM % 8))) &&
             (effects[FF_PERIODIC / 8] & (1u << (FF_PERIODIC % 8)));
    close(fd);
    if (!ok)
        return 0;
    snprintf(vibra_stats, sizeof vibra_stats, "/sys/dev/char/%u:%u/device/device/feedback",
             major(st.st_rdev), minor(st.st_rdev));
    return !access(vibra_stats, R_OK) && !mknod(VIBRA_NODE, S_IFCHR | 0600, st.st_rdev) &&
           !chown(VIBRA_NODE, 0, 1000) && !chmod(VIBRA_NODE, 0660);
}

static void prepare_feedback(void) {
    say("VIBRA preparing\n");
    feedback_checkpoint();
    /* The profile plug-in also reads xsession/dbus's address file.
     * Reaction maps share Xorg's translated panel, never the raw RMI. */
    vibra_ready = !module("/fajita_vibra.ko") && vibra_node() &&
                  !symlink("/dev/input/pr13-touch", "/dev/input/ts") &&
                  mode_property("/tmp/session_bus_address.user",
                                "export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\n", 0) &&
                  !mkdir(IMM_RUN, 0755) && !chown(IMM_RUN, 0, 1000) && !chmod(IMM_RUN, 0770);
    say("VIBRA device=%d\n", vibra_ready);
    feedback_checkpoint();
}

static void feedback_counts(const char *phase) {
    char buf[192];
    say("VIBRA %s %s\n", phase, !get(vibra_stats, buf, sizeof buf) ? buf : "unavailable");
}

static int feedback_file(const char *path, mode_t type) {
    struct stat st;
    return !lstat(path, &st) && (st.st_mode & S_IFMT) == type && st.st_uid == 1000;
}

static void start_feedback(void) {
    if (!vibra_ready || cpid <= 1)
        return;
    imm_pid = launch("/tmp/imm.log", (char *[]){"/usr/sbin/immvibed", "--no-fork", NULL});
    char buf[192], expected[48];
    snprintf(expected, sizeof expected, "pid=%d slots=32 ", imm_pid);
    for (int i = 0; i < 100 && imm_pid > 1; ++i) {
        child_status(&imm_pid, "immvibed");
        if (feedback_file(IMM_RUN "/tspreq", S_IFIFO) && feedback_file(IMM_RUN "/tsprsp", S_IFIFO) &&
            !get(vibra_stats, buf, sizeof buf) && !strncmp(buf, expected, strlen(expected)))
            break;
        usleep(10000);
    }
    feedback_counts("initial");
    feedback_checkpoint();
    ngf_pid = launch("/tmp/ngf.log", (char *[]){"/usr/bin/ngfd", NULL});
    feedback_pid = launch("/tmp/mfd.log",
                          (char *[]){"/usr/bin/meegofeedbackd", "--log", "--syslog", NULL});
}

static void poll_feedback(void) {
    child_status(&imm_pid, "immvibed");
    child_status(&ngf_pid, "ngfd");
    child_status(&feedback_pid, "meegofeedbackd");
    static pid_t probe;
    if (!probe && !unlink("/run/ui-vibra-unlocked")) {
        feedback_counts("unlocked");
        probe = launch("/dev/null", (char *[]){"/bin/ngf-check", NULL});
    }
    if (child_status(&probe, "ngf-check"))
        feedback_counts("notification");
    if (!unlink("/run/ui-vibra-note"))
        feedback_counts("note");
    if (!unlink("/run/ui-vibra-text"))
        feedback_counts("text");
}

static void report_feedback(void) {
    process_report(policy_pid, "NotificationPolicy", "libohm_notification.so");
    process_report(policy_pid, "VibraPolicy", "libohm_vibra.so");
    process_report(policy_pid, "PolicyImmVibe", "libimmvibe.so.0");
    process_report(ngf_pid, "Notification", "libngfd_dbus.so");
    process_report(ngf_pid, "NotificationTransform", "libngfd_transform.so");
    process_report(ngf_pid, "NotificationVibra", "libngfd_immvibe.so");
    process_report(ngf_pid, "NotificationImmVibe", "libimmvibe.so.0");
    process_report(ngf_pid, "NotificationProfile", "libngfd_profile.so");
    process_report(ngf_pid, "NotificationResource", "libngfd_resource.so");
    process_report(imm_pid, "TouchSense", "pparam_Maemo_RM-696.so");
    process_report(feedback_pid, "Feedback", "libmeegofeedback-vibra.so");
    process_report(feedback_pid, "FeedbackImmVibe", "libimmvibe.so.0");
    process_report(feedback_pid, "ReactionMap", "libmeegofeedback-reactionmap.so");
    say("FEEDBACK request=%d reply=%d player=%d maps=%d\n",
        feedback_file(IMM_RUN "/tspreq", S_IFIFO), feedback_file(IMM_RUN "/tsprsp", S_IFIFO),
        feedback_file(FEEDBACK_RUN "/player.sock", S_IFSOCK),
        feedback_file(FEEDBACK_RUN "/reactionmaps.sock", S_IFSOCK));
    feedback_counts("final");
}
