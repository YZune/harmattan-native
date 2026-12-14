/* Only PR1.3 entry points present in this image are launchable. */
enum client_id { UNKNOWN, CALC, NOTES, CLOCK, CALENDAR, SETTINGS, BOOK, GALLERY, MUSIC, GUIDE, PHONE, MESSAGING, CAMERA, BROWSER };
static int launch_target(const char *name) {
    static const char *const apps[] = {NULL, "/usr/bin/calc", "/usr/bin/notes", "/usr/bin/clock",
        "/usr/bin/organiser", "/usr/bin/duicontrolpanel.launch", "/usr/bin/contacts",
        "/usr/bin/gallery", "/usr/bin/music-suite", "/usr/bin/userguide", "/usr/bin/call-history",
        "/usr/bin/messaging-ui", "/usr/bin/camera-ui", "/usr/bin/grob"};
    if (name)
        for (unsigned i = 1; i < sizeof apps / sizeof *apps; ++i)
            if (!strcmp(name, apps[i]))
                return i;
    return UNKNOWN;
}

static int trusted_file(const struct stat *s) {
    return S_ISREG(s->st_mode) && !s->st_uid && !s->st_gid && (s->st_mode & 07777) == 0755;
}

static int launch_label(const char *name) {
    /* Connection checks this access label. The AID and SRC labels are
     * removed from inherited metadata by the booster. They grant nothing. */
    return name && !strcmp(name, "applauncherd-launcher::access");
}

/* Only the private tmpfs store belongs to this session. Direct metadata
 * group membership and all device services remain outside this mapping. */
static int tracker_label(const char *name) {
    return name && (!strcmp(name, "TrackerReadAccess") || !strcmp(name, "TrackerWriteAccess"));
}

/* A shared connection needs the server GUID when DCP recreates its
 * volume widget. The file can supply a hex ID, never a socket address. */
static int volume_env(const char *path) {
    char address[sizeof(VOLUME_ADDRESS ",guid=") + 32] = VOLUME_ADDRESS ",guid=";
    char *id = address + strlen(address);
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    int valid = 0;
    if (fd >= 0) {
        struct stat st;
        valid = !fstat(fd, &st) && S_ISREG(st.st_mode) && read(fd, id, 33) == 32 &&
                strspn(id, "0123456789abcdef") == 32;
        close(fd);
    }
    return setenv("PULSE_DBUS_SERVER", valid ? address : VOLUME_ADDRESS, 1);
}
