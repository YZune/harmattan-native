/* The booster and standalone clients each check the executable before
 * consulting the private RAM home used by the Qt Contacts engine. */
static long translate(const char *name, creds_value_t *value) {
    long (*lookup)(const char *, creds_value_t *) = dlsym(RTLD_NEXT, "creds_str2creds");
    return lookup ? lookup(name, value) : CREDS_BAD;
}

/* The stock Tracker contacts engine asks MssfQt about its own task.
 * Translate to the real owner of the session-only home, without adding
 * metadata groups, system privileges or access to other tasks. */
static int own_store(void) {
    struct stat home, data;
    return tracker_client() && as_user() &&
           !lstat("/home/user", &home) && S_ISDIR(home.st_mode) &&
           home.st_uid == getuid() && (home.st_mode & 0777) == 0700 &&
           !lstat("/home/user/.cache", &data) && S_ISDIR(data.st_mode) &&
           data.st_uid == home.st_uid && data.st_dev == home.st_dev &&
           !access("/home/user/.cache", R_OK | W_OK | X_OK);
}

creds_t creds_gettask(pid_t pid) {
    creds_t (*real)(pid_t) = dlsym(RTLD_NEXT, "creds_gettask");
    creds_t task = real ? real(pid) : NULL;
    if ((pid && pid != getpid()) || !own_store())
        return task;
    creds_value_t value;
    long type = translate("UID::user", &value);
    if (type != CREDS_BAD && value == (long)getuid() && !task)
        creds_add(&task, type, value);
    audit("owner", task && type != CREDS_BAD && creds_have_p(task, type, value));
    return task;
}

static long tracker_lookup(const char *name, creds_value_t *value) {
    if (tracker_label(name) && own_store()) {
        audit("tracker", !strcmp(name, "TrackerReadAccess") ? 1 : 2);
        return translate("UID::user", value);
    }
    return translate(name, value);
}
