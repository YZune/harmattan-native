#include <string.h>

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
        "EGL live_pixmap=1", "EGL backed_window=1",
        "EGL shared_swap=1", "EGL window_damage=1", "EGL transfer=24", "EGL transfer=32",
        "EGL bar_width=854", "EGL status_refresh=1",
        "EGL retired=unmapped window=#", "EGL retired=absent window=#",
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

enum { GL_DIAGNOSTICS = 96 };
struct gl_output {
    unsigned lines, skipped;
    int incomplete;
};

static int gl_loader_failure(const char *line) {
    return strstr(line, "symbol lookup error") || strstr(line, "undefined symbol") ||
           strstr(line, "not found") || strstr(line, "Error loading shared library");
}

static int gl_image_release_failure(const char *line) {
    static const char prefix[] = "GLES image_release_failed=";
    return !strncmp(line, prefix, sizeof prefix - 1);
}

/* Renderer and WM share one text budget. Filling it must never turn a
 * later error into a pass. A long interactive session may omit subsequent
 * error-free periodic counters. Replays require the full series. */
static const char *gl_log_line(struct gl_output *out, int replay, const char *line) {
    if (out->incomplete)
        return NULL;
    /* The worker prints a hexadecimal EGL status. Report only the failure. */
    if (gl_image_release_failure(line))
        line = "GLES failed=image_release\n";
    else if (!gl_diagnostic(line)) {
        if (!gl_loader_failure(line))
            return NULL;
        line = "WM loader-error=1\n";
    }
    if (out->lines == GL_DIAGNOSTICS) {
        if (!replay && !strchr(line, '-') &&
            gl_log_matches(line, "GLES swaps=# draws=# uploads=# programs=# errors=0"))
            ++out->skipped;
        else
            out->incomplete = 1;
        return NULL;
    }
    ++out->lines;
    return line;
}
