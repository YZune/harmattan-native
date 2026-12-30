/* Expose only the volume keypad under the device name used by PR1.3.
 * The kernel handles ARM32 evdev record sizes and repeat timing. Give no
 * client write access or access to touch, power or the original nodes. */
#ifdef PR13_UPSTART
/* Create the replay FIFO in the guest's private /dev, never on a physical keypad. */
#define GPIO_KEYS "/proc/1/root/dev/input/gpio-keys"
#else
#define GPIO_KEYS "/dev/input/gpio-keys"
#endif
static pid_t key_pid, policy_pid, context_pid;

static int volume_input(void) {
#ifdef UI_CHECK
    /* Isolate replay even if the physical buttons are being held. PID 1
     * keeps the pipe open so that the unmodified reader never sees EOF. */
    if (mkfifo(GPIO_KEYS, 0600) ||
        open(GPIO_KEYS, O_RDWR | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW) < 0)
        return 0;
#else
    int fd = key_device("Volume keys");
    if (fd < 0)
        return 0;
    struct stat st;
    unsigned char keys[(KEY_MAX + 8) / 8] = {0}, allowed[sizeof keys] = {0};
    allowed[KEY_VOLUMEUP / 8] |= 1u << (KEY_VOLUMEUP % 8);
    allowed[KEY_VOLUMEDOWN / 8] |= 1u << (KEY_VOLUMEDOWN % 8);
    int ok = !fstat(fd, &st) && S_ISCHR(st.st_mode) &&
             ioctl(fd, EVIOCGBIT(EV_KEY, sizeof keys), keys) > 0 && !memcmp(keys, allowed, sizeof keys);
    close(fd);
    if (!ok || mknod(GPIO_KEYS, S_IFCHR | 0600, st.st_rdev))
        return 0;
#endif
    return !chown(GPIO_KEYS, 0, 1000) && !chmod(GPIO_KEYS, 0640);
}

/* Check the opened inode once, not just the existence of the node.
 * No input data, descriptor names or key timestamps leave the phone. */
static int key_reader_ready(void) {
    struct stat device, current;
    if (key_pid < 2 || lstat(GPIO_KEYS, &device) || device.st_uid != 0 ||
        device.st_gid != 1000 || (device.st_mode & 0777) != 0640)
        return 0;
    char path[64];
    snprintf(path, sizeof path, "/proc/%d/fd", key_pid);
    DIR *fds = opendir(path);
    if (!fds)
        return 0;
    struct dirent *entry;
    int ok = 0;
    while ((entry = readdir(fds))) {
        if (entry->d_name[0] != '.' && !fstatat(dirfd(fds), entry->d_name, &current, 0) &&
            current.st_dev == device.st_dev && current.st_ino == device.st_ino) {
            ok = 1;
            break;
        }
    }
    closedir(fds);
    return ok;
}

static void poll_policy(void) {
#ifndef PR13_UPSTART
    child_status(&key_pid, "qmkeyd2");
    child_status(&policy_pid, "ohmd");
    child_status(&context_pid, "pcfd");
#endif
}

#ifndef PR13_UPSTART
static void start_policy(void) {
    if (volume_input())
        key_pid = launch("/tmp/qmkey.log", (char *[]){"/usr/sbin/qmkeyd2", NULL});
    policy_pid = launch("/tmp/ohm.log", (char *[]){"/usr/sbin/ohmd", "--no-daemon", NULL});
    usleep(150000);
    context_pid = launch("/tmp/pcfd.log", (char *[]){"/usr/sbin/pcfd", NULL});
}
#endif

static void sysuid_check(void) {
    process_report(system_ui, "BatteryPlugin", "battery-1.so");
    process_report(system_ui, "BatteryIPC", "libbmeipc.so.0");
    process_report(system_ui, "ScreenLock", "libsysuid-screenlock-nokia.so");
#ifdef PR13_UPSTART
    process_report(system_ui, "KeyTransport", "libfajita-qmkeys.so");
    process_report(system_ui, "KeyClient", "libqmsystem2.so.1");
#endif
    process_report(system_ui, "VolumeBar", "libsysuid-volume-nokia.so");
    process_report(key_pid, "KeyService", "libQtNetwork.so.4");
    process_report(policy_pid, "Policy", "libohm_resource.so");
    process_report(context_pid, "PolicyContext", "libcontextprovider.so.0");
#ifdef DESKTOP_CHECK
    process_report(system_ui, "MenuBluetooth", "libstatusindicatormenu-bluetooth.so");
    process_report(system_ui, "MenuCall", "libstatusindicatormenu-call.so");
    process_report(system_ui, "MenuDlna", "libstatusindicatormenu-dlna.so");
    process_report(system_ui, "MenuInternet", "libstatusindicatormenu-internetconnection.so");
    process_report(system_ui, "MenuPresence", "libstatusindicatormenu-presence.so");
    process_report(system_ui, "MenuTransfer", "libtransfereventextension.so");
    process_report(system_ui, "MenuMedia", "libstatusindicatormenu-volume-nokia.so");
#endif
    process_report(screen_service, "ScreenService", "libgconf-2.so");
}
