/* Copy only the fixed diagnostics emitted by the GL adapter and worker.
 * A number consumes at most ten digits. Never copy general client output. */
static int gl_log_matches(const char *s, const char *format) {
    for (; *format; ++format) {
        if (*format != '#') {
            if (*s++ != *format)
                return 0;
        } else {
            if (*s == '-')
                ++s;
            int n = 0;
            while (*s >= '0' && *s <= '9') {
                ++s;
                ++n;
            }
            if (!n || n > 10)
                return 0;
        }
    }
    return s[0] == '\n' && !s[1];
}

static int gl_diagnostic(const char *s) {
    static const char *const formats[] = {
        "EGL splash=# source=#x# swap=#", "EGL splash_match=# swap=#",
        "EGL splash_fade=# state=# swap=#",
        "EGL surface=#x# depth=#", "EGL projection=#x# location=#",
        "EGL swipe_core=1", "EGL concurrent_scanout=1", "EGL live_pixmap=1",
        "EGL shared_swap=1", "EGL window_damage=1", "EGL transfer=24", "EGL transfer=32",
        "EGL bar_width=854", "EGL status_refresh=1",
        "EGL geometry=# id=# size=#x# depth=#", "EGL invalid=#", "EGL disconnected=#",
        "GLES texture_image=1", "GLES renderer=FD630 size=854x480 pixel=ok", "GLES linear=1 bgra=1",
        "GLES swaps=# draws=# uploads=# programs=# errors=#",
        "GLES frames=100 finish_us=# read_us=#", "GLES error=# swap=#",
        "GLES failed=# egl=# errno=#", "GLES rejected=# bytes=#"
    };
    for (unsigned i = 0; i < sizeof formats / sizeof *formats; ++i)
        if (gl_log_matches(s, formats[i]))
            return 1;
    return 0;
}
