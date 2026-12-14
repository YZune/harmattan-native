/* PID 1 passes only a private socket, a fixed-size shared buffer and, to
 * the worker alone, an open render node. Neither program needs KMS access. */
#include <sys/mman.h>
#include "gles_wire.h"

static pid_t compositor_pid, gles_pid;
static int channel_pair[2], gl_ram, render_node;

static void pass_gles_fd(int fd, const char *key) {
    int number = fcntl(fd, F_DUPFD, 3);
    char value[16];
    snprintf(value, sizeof value, "%d", number);
    if (number < 0 || setenv(key, value, 1))
        _exit(125);
}

static void bind_gles(const char *program) {
    int worker = !strcmp(program, "/bin/gles-worker");
    if (!worker && strcmp(program, "/usr/bin/mcompositor"))
        return;
    if (getuid() != 1000 || dup2(channel_pair[worker], 0) < 0 || fcntl(0, F_SETFD, 0))
        _exit(125);
    pass_gles_fd(gl_ram, "FAJITA_GLES_RAM");
    if (worker) {
        pass_gles_fd(render_node, "FAJITA_RENDER_FD");
        if (setenv("GBM_BACKENDS_PATH", "/xl/lib", 1) || setenv("GBM_BACKEND", "dri", 1))
            _exit(125);
    } else if (setenv("LD_LIBRARY_PATH", "/usr/lib/fajita-gl", 1) ||
               setenv("LD_PRELOAD", "/usr/lib/fajita-gl/libGLESv2.so", 1))
        _exit(125);
}

static pid_t launch(const char *, char *const []);

static int start_compositor(void) {
    gl_ram = memfd_create("fajita-gles", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    render_node = open("/dev/dri/renderD128", O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    struct stat st;
    if (gl_ram < 0 || render_node < 0 || fstat(render_node, &st) || !S_ISCHR(st.st_mode) ||
        major(st.st_rdev) != 226 || minor(st.st_rdev) != 128 ||
        ftruncate(gl_ram, sizeof(struct gl_channel)) ||
        fcntl(gl_ram, F_ADD_SEALS, F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_SEAL) ||
        socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, channel_pair)) {
        say("WM setup errno=%d\n", errno);
        return 0;
    }
    gles_pid = launch("/tmp/renderer.log", (char *[]){"/bin/gles-worker", NULL});
    if (gles_pid > 0)
        compositor_pid = launch("/tmp/wm.log", (char *[]){"/usr/bin/mcompositor", "-nohung", NULL});
    close(channel_pair[0]);
    close(channel_pair[1]);
    close(gl_ram);
    close(render_node);
    say("WM start=%d renderer=%d\n", compositor_pid, gles_pid);
    return compositor_pid > 0 && gles_pid > 0;
}

/* Only the fixed diagnostic fields from these two components are eligible
 * for the panel report. Do not send application messages or shader text. */
#include "compositor_log.h"
static void compositor_log(const char *name, long *offset) {
    int fd = open(name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0)
        return;
    FILE *f = fdopen(fd, "r");
    if (!f) {
        close(fd);
        return;
    }
    static int count;
    char line[512];
    if (!fseek(f, *offset, SEEK_SET)) {
        for (int i = 0; i < 32 && count < 96 && fgets(line, sizeof line, f); ++i) {
            if (!strchr(line, '\n') && feof(f))
                break;
            *offset = ftell(f);
            if (gl_diagnostic(line)) {
                say("%s", line);
                ++count;
            } else if (strstr(line, "symbol lookup error") || strstr(line, "undefined symbol") ||
                       strstr(line, "not found") || strstr(line, "Error loading shared library")) {
                say("WM loader-error=1\n");
                ++count;
            }
        }
    }
    fclose(f);
}

static void poll_compositor(void) {
    static long wm, gl;
    compositor_log("/tmp/renderer.log", &gl);
    compositor_log("/tmp/wm.log", &wm);
}
