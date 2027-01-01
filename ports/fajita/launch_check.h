/* Fixed replay diagnostics only. Never forward a command line, path or
 * free-form application output to the paired host. */
static void launch_check(void) {
    static long cursor;
    static const char *const events[] = {
#if defined(PROBE_LOCAL_ACTIONS) || (defined(PR13_OVERLAY) && defined(UI_CHECK))
        "LAUNCH reap=# peer=# code=#", "LAUNCH signal=# peer=# code=#",
#endif
#ifdef PROBE_LOCAL_ACTIONS
        "LOCAL highlight=# ui=#", "LOCAL messaging=# ui=#",
        "LOCAL opencontactcardforphonenumber=# service=# ui=#",
        "LOCAL showmessage=# previous=# group=#",
        "LOCAL signal=# group=# sender=# uid=#",
        "LOCAL tracker=# read=# previous=# model=#",
        "LOCAL read=# service=# ui=# sender=#",
#endif
#if defined(PR13_UPSTART) && defined(PROBE_MEDIA)
        "GALLERY invoke=# peer=# code=# ms=#", "GALLERY name=# peer=# code=# ms=#",
        "GALLERY reap=# peer=# code=# ms=#", "GALLERY signal=# peer=# code=# ms=#",
#endif
        "BOOST invoker=# pid=#", "BOOST app=# pid=#", "BOOST denied=# pid=#",
        "BOOST plugin-error=# pid=#", "BOOST credential-error=# pid=#",
        "BOOST peer-error=# pid=#", "BOOST unresolved=# pid=#",
        "BOOST owner=# pid=#", "BOOST tracker=# pid=#",
        "BOOST identity=# pid=#", "BOOST affinity-error=# pid=#"
    };
    static unsigned count;
    int fd = open("/tmp/boost-check", O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW);
    if (fd < 0)
        return;
    FILE *f = fdopen(fd, "r");
    if (!f) {
        close(fd);
        return;
    }
    char line[512];
    if (!fseek(f, cursor, SEEK_SET))
        for (unsigned i = 0; i < 128 && count < 96 && fgets(line, sizeof line, f); ++i) {
            if (!strchr(line, '\n') && feof(f))
                break;
            cursor = ftell(f);
            for (unsigned j = 0; j < sizeof events / sizeof *events; ++j)
                if (gl_log_matches(line, events[j])) {
                    say("%s", line);
#ifdef PR13_REPLAY_STANDBY
                    /* Publish the real final standby dispatch to the input
                     * script. Never issue a launch from the observer. */
                    if (gl_log_matches(line, PR13_REPLAY_STANDBY)) {
                        int ready = open("/run/ui-standby-ready", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0600);
                        if (ready >= 0)
                            close(ready);
                    }
#endif
                    ++count;
                    break;
                }
        }
    fclose(f);
}
