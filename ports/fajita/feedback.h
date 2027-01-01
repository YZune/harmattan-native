/* PR1.3 xsession/group-desktop starts the three jobs after Home. */
#define VIBRA_NODE "/dev/input/vibra"
/* The retail job owns this directory inside its private /var/run. */
#define IMM_RUN UP_GUEST("/var/run/immvibed")
#define FEEDBACK_RUN "/tmp/mfeedbackd"

static pid_t imm_pid, ngf_pid, feedback_pid;
static char vibra_stats[112];
static int vibra_ready;

#ifdef WITH_USB
static void send_frame(void);
static void feedback_checkpoint(void) {
    if (port >= 0)
        send_frame();
}
#else
static void feedback_checkpoint(void) {}
#endif

/* Keep finit_module and the first evdev open/close out of PID 1. Report
 * each result before entering the next step. Never repeat a failed step. */
static int vibra_step(const char *step, int (*run)(void)) {
    pid_t pid = fork();
    if (!pid)
        _exit(run());
    int status = 0;
    long until = ms() + 4000;
    while (pid > 0) {
        pid_t done = waitpid(pid, &status, WNOHANG);
        if (done == pid) {
            if (WIFEXITED(status) && !WEXITSTATUS(status))
                return 1;
            say("VIBRA failed=%s status=%d\n", step, status);
            return 0;
        }
        if (done < 0 && errno != EINTR)
            break;
        if (ms() >= until) {
            kill(pid, SIGKILL);
            say("VIBRA timeout=%s\n", step);
            return 0;
        }
        usleep(10000);
    }
    say("VIBRA failed=%s errno=%d\n", step, errno);
    return 0;
}

static int vibra_load(void) {
    int fd = open("/fajita_vibra.ko", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0 || syscall(SYS_finit_module, fd, "", 0))
        return errno;
    return 0;
}

static int vibra_node(void) {
    struct stat st;
    int slots = 0;
    unsigned char effects[(FF_MAX + 8) / 8] = {0};
    char path[96], name[96] = {0};
    int fd = -1;
    for (int i = 0; i < 24; ++i) {
        snprintf(path, sizeof path, "/sys/class/input/event%d/device/name", i);
        if (get(path, name, sizeof name) || strcmp(name, "spmi_haptics"))
            continue;
        snprintf(path, sizeof path, "/dev/input/event%d", i);
        fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
        break;
    }
    if (fd < 0)
        return ENODEV;
    int ok = ioctl(fd, EVIOCGNAME(sizeof name - 1), name) > 0 && !strcmp(name, "spmi_haptics") &&
             !fstat(fd, &st) && S_ISCHR(st.st_mode) &&
             ioctl(fd, EVIOCGEFFECTS, &slots) == 0 && slots == 32 &&
             ioctl(fd, EVIOCGBIT(EV_FF, sizeof effects), effects) > 0 &&
             (effects[FF_CUSTOM / 8] & (1u << (FF_CUSTOM % 8))) &&
             (effects[FF_PERIODIC / 8] & (1u << (FF_PERIODIC % 8)));
    if (close(fd) || !ok)
        return EIO;
    return mknod(VIBRA_NODE, S_IFCHR | 0600, st.st_rdev) ? errno : 0;
}

static int vibra_idle(void) {
    struct stat st;
    char buf[384];
    if (lstat(VIBRA_NODE, &st) || !S_ISCHR(st.st_mode))
        return 0;
    snprintf(vibra_stats, sizeof vibra_stats, "/sys/dev/char/%u:%u/device/device/feedback",
             major(st.st_rdev), minor(st.st_rdev));
    return !get(vibra_stats, buf, sizeof buf) &&
           !strcmp(buf, "pid=0 slots=0 requests=0 starts=0 stops=0 full=0 expired=0 "
                        "drive_us=0 step_us=0 busy_stop=0 drained=0 play_clear=0 peak=0 active=0 errors=0") &&
           !chown(VIBRA_NODE, 0, 1000) && !chmod(VIBRA_NODE, 0660);
}

static void prepare_feedback(void) {
    say("VIBRA preparing\n");
    feedback_checkpoint();
    if (!vibra_step("module", vibra_load))
        goto done;
    say("module /fajita_vibra.ko loaded\n");
    feedback_checkpoint();
    if (!vibra_step("evdev", vibra_node))
        goto done;
    say("VIBRA evdev=1\n");
    feedback_checkpoint();
#ifdef PR13_OVERLAY
    /* start_feedback exposes only the validated evdev node and translated
     * touch device in the guest. The worker needs no copy of its FIFOs. */
    vibra_ready = vibra_idle();
#else
    /* Reaction maps share Xorg's translated panel, never the raw RMI. */
    vibra_ready = vibra_idle() &&
                  !symlink("/dev/input/pr13-touch", "/dev/input/ts") &&
                  !mkdir(IMM_RUN, 0755) && !chown(IMM_RUN, 0, 1000) && !chmod(IMM_RUN, 0770);
#endif
done:
    say("VIBRA device=%d\n", vibra_ready);
    feedback_checkpoint();
    if (!vibra_ready)
        reboot_loader();
}

static void feedback_counts(const char *phase) {
    char buf[384];
    say("VIBRA %s %s\n", phase, !get(vibra_stats, buf, sizeof buf) ? buf : "unavailable");
}

static int feedback_file(const char *path, mode_t type) {
    struct stat st;
    return !lstat(path, &st) && (st.st_mode & S_IFMT) == type && st.st_uid == 1000;
}

static void start_feedback(void) {
    if (!vibra_ready || cpid <= 1)
        return;
#ifdef PR13_UPSTART
    char vibra[64];
    struct stat node;
    snprintf(vibra, sizeof vibra, "/proc/1/root%s", VIBRA_NODE);
    if (lstat(VIBRA_NODE, &node) || !S_ISCHR(node.st_mode) || node.st_gid != 1000 ||
        mknod(vibra, S_IFCHR | 0600, node.st_rdev) || chown(vibra, 0, 1000) || chmod(vibra, 0660) ||
        symlink("/dev/input/pr13-touch", "/proc/1/root/dev/input/ts"))
        return;
    imm_pid = up_graphics(UP_IMM);
#else
    imm_pid = launch("/tmp/imm.log", (char *[]){"/usr/sbin/immvibed", "--no-fork", NULL});
#endif
    /* TouchSense creates the FIFOs at startup but uploads the wave bank
     * only when an ImmVibe client opens the device. */
    for (int i = 0; i < 100 && imm_pid > 1; ++i) {
#ifndef PR13_UPSTART
        child_status(&imm_pid, "immvibed");
#endif
        if (feedback_file(IMM_RUN "/tspreq", S_IFIFO) && feedback_file(IMM_RUN "/tsprsp", S_IFIFO))
            break;
        usleep(10000);
    }
    if (imm_pid <= 1 || !feedback_file(IMM_RUN "/tspreq", S_IFIFO) ||
        !feedback_file(IMM_RUN "/tsprsp", S_IFIFO)) {
        say("VIBRA failed=fifos\n");
        feedback_checkpoint();
        return;
    }
#ifdef PR13_UPSTART
    ngf_pid = up_graphics(UP_NGF);
    feedback_pid = up_graphics(UP_MFD);
#else
    ngf_pid = launch("/tmp/ngf.log", (char *[]){"/usr/bin/ngfd", NULL});
    feedback_pid = launch("/tmp/mfd.log",
                          (char *[]){"/usr/bin/meegofeedbackd", "--log", "--syslog", NULL});
#endif
    char buf[384], expected[48];
#ifdef PR13_UPSTART
    /* The driver exports current->tgid in the initial PID namespace.
     * Bind that ID to the accepted job using the same /proc observer. */
    int driver_pid = 0;
#else
    snprintf(expected, sizeof expected, "pid=%d slots=32 ", imm_pid);
#endif
    for (int i = 0; i < 100 && imm_pid > 1; ++i) {
#ifdef PR13_UPSTART
        if (!driver_pid) {
            struct up_snapshot view = {0};
            if (!up_scan(&view) || view.rows[UP_IMM].inner != imm_pid) {
                usleep(10000);
                continue;
            }
            driver_pid = view.rows[UP_IMM].outer;
            snprintf(expected, sizeof expected, "pid=%d slots=32 ", driver_pid);
        }
#else
        child_status(&imm_pid, "immvibed");
#endif
        if (!get(vibra_stats, buf, sizeof buf) && !strncmp(buf, expected, strlen(expected)))
            break;
        usleep(10000);
    }
    feedback_counts("initial");
    feedback_checkpoint();
}

static void poll_feedback(void) {
#ifndef PR13_UPSTART
    child_status(&imm_pid, "immvibed");
    child_status(&ngf_pid, "ngfd");
    child_status(&feedback_pid, "meegofeedbackd");
#endif
#ifdef PROBE_FEEDBACK
    static pid_t probe;
    if (!probe && !unlink("/run/ui-vibra-unlocked")) {
        feedback_counts("unlocked");
        probe = launch("/dev/null", (char *[]){"/bin/ngf-check", NULL});
    }
#ifdef PR13_UPSTART
    static pid_t sound_check;
    child_status(&sound_check, "ngf-sound");
#endif
    if (child_status(&probe, "ngf-check")) {
        feedback_counts("notification");
#ifdef PR13_UPSTART
        sound_check = launch("/dev/null", (char *[]){"/bin/ngf-check", "sound", NULL});
#endif
    }
    if (!unlink("/run/ui-vibra-note"))
        feedback_counts("note");
    if (!unlink("/run/ui-vibra-text"))
        feedback_counts("text");
#elif defined(FEEDBACK_TEST)
    /* Bounded aggregate readbacks. No per-key traces on the manual desktop. */
    static long next;
    static unsigned emitted;
    static char previous[384];
    if (vibra_ready && emitted < 12 && ms() >= next) {
        char buf[384];
        next = ms() + 3000;
        if (!get(vibra_stats, buf, sizeof buf) && strstr(buf, " active=0 ") && strcmp(previous, buf)) {
            strcpy(previous, buf);
            say("VIBRA manual %s\n", buf);
            ++emitted;
        }
    }
#endif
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
#ifdef PR13_UPSTART
    process_report(ngf_pid, "NotificationGst", "libngfd_gst.so");
    process_report(ngf_pid, "NotificationTonegen", "libngfd_tonegen.so");
    process_report(ngf_pid, "NotificationStreamRestore", "libngfd_streamrestore.so");
    process_report(ngf_pid, "NotificationCallState", "libngfd_callstate.so");
    process_report(ngf_pid, "NotificationMce", "libngfd_mce.so");
#ifdef PROBE_FEEDBACK
    process_report(ngf_pid, "NotificationWave", "libgstwavparse.so");
    process_report(ngf_pid, "NotificationPulse", "libgstpulse.so");
#endif
#endif
    process_report(imm_pid, "TouchSense", "pparam_Maemo_RM-696.so");
    process_report(feedback_pid, "Feedback", "libmeegofeedback-vibra.so");
    process_report(feedback_pid, "FeedbackImmVibe", "libimmvibe.so.0");
    process_report(feedback_pid, "ReactionMap", "libmeegofeedback-reactionmap.so");
#ifdef PR13_OVERLAY
    process_report(feedback_pid, "FeedbackWakeup", "/usr/lib/meegofeedbackd/libmeegofeedback-wakeup.so");
#endif
    say("FEEDBACK request=%d reply=%d player=%d maps=%d\n",
        feedback_file(IMM_RUN "/tspreq", S_IFIFO), feedback_file(IMM_RUN "/tsprsp", S_IFIFO),
        feedback_file(FEEDBACK_RUN "/player.sock", S_IFSOCK),
        feedback_file(FEEDBACK_RUN "/reactionmaps.sock", S_IFSOCK));
    feedback_counts("final");
}
