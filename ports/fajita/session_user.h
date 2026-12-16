/* Shared checks for the booster and the contacts daemon. */
static int trusted_file(const struct stat *s) {
    return S_ISREG(s->st_mode) && !s->st_uid && !s->st_gid && (s->st_mode & 07777) == 0755;
}

/* Only the private tmpfs store belongs to this session. Direct metadata
 * group membership and all device services remain outside this mapping. */
static int tracker_label(const char *name) {
    return name && (!strcmp(name, "TrackerReadAccess") || !strcmp(name, "TrackerWriteAccess"));
}

static inline int as_user(void) {
    return getuid() == 1000 && geteuid() == 1000 && getgid() == 1000 && getegid() == 1000 &&
           !getgroups(0, NULL);
}
