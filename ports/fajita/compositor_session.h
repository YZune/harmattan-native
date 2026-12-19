/* PID 1 passes only a private socket, a fixed-size shared buffer and, to
 * the worker alone, an open render node. Neither program needs KMS access. */
#include <sys/mman.h>
#include "gles_wire.h"
#include "startup_signal.h"

#define MPI_PROGRAM "/usr/bin/MProgressIndicator"
static pid_t compositor_pid, gles_pid, mpi_pid, mpi_worker, app_hub_pid;
#ifdef PROBE_APPGL
static pid_t egl_image_pid, egl_image_worker;
#endif
static int channel_pair[2], gl_ram, render_node, hub_render_node = -1;

static void pass_gles_fd(int fd, const char *key) {
    int number = fcntl(fd, F_DUPFD, 3);
    char value[16];
    snprintf(value, sizeof value, "%d", number);
    if (number < 0 || setenv(key, value, 1))
        _exit(125);
}

static void bind_gles(const char *program) {
    int worker = !strcmp(program, "/bin/gles-worker");
    int mpi = !strcmp(program, MPI_PROGRAM);
    int hub = !strcmp(program, "/bin/app-gles-hub");
#ifdef PROBE_APPGL
    int imgtest = !strcmp(program, "/bin/egl-image-test");
#else
    int imgtest = 0;
#endif
    if (!worker && !mpi && !hub && !imgtest && strcmp(program, "/usr/bin/mcompositor"))
        return;
    if (getuid() != 1000)
        _exit(125);
    if (hub) {
        pass_gles_fd(hub_render_node, "FAJITA_RENDER_FD");
        return;
    }
    if (dup2(channel_pair[worker], 0) < 0 || fcntl(0, F_SETFD, 0))
        _exit(125);
    pass_gles_fd(gl_ram, "FAJITA_GLES_RAM");
    if (worker) {
        pass_gles_fd(render_node, "FAJITA_RENDER_FD");
        if (setenv("GBM_BACKENDS_PATH", "/xl/lib", 1) || setenv("GBM_BACKEND", "dri", 1))
            _exit(125);
    } else if (setenv("LD_LIBRARY_PATH", "/usr/lib/fajita-gl", 1) ||
               setenv("LD_PRELOAD", mpi ? "/usr/lib/fajita-gl/libGLESv2.so:/usr/lib/libfajita-mpi.so" :
                                           "/usr/lib/fajita-gl/libGLESv2.so", 1) ||
               (mpi && (!wave_mask(SIG_BLOCK) || setenv("FAJITA_MPI", "1", 1) ||
                        setenv("GST_REGISTRY", "/tmp/mpi-registry", 1) ||
                        setenv("GST_PLUGIN_PATH", "/usr/lib/fajita-mpi", 1))))
        _exit(125);
}

static pid_t launch(const char *, char *const []);

static int start_renderer(int startup) {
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
    pid_t worker = launch(startup ? "/tmp/mpi-render.log" : "/tmp/renderer.log",
                          (char *[]){"/bin/gles-worker", NULL});
    if (startup) {
        mpi_worker = worker;
        if (worker > 0)
            mpi_pid = launch("/tmp/mpi.log", (char *[]){MPI_PROGRAM, NULL});
    } else {
        gles_pid = worker;
        if (worker > 0)
            compositor_pid = launch("/tmp/wm.log", (char *[]){"/usr/bin/mcompositor", "-nohung", NULL});
    }
    close(channel_pair[0]);
    close(channel_pair[1]);
    close(gl_ram);
    close(render_node);
    if (!startup && app_hub_pid <= 0) {
        hub_render_node = open("/dev/dri/renderD128", O_RDWR | O_CLOEXEC | O_NOFOLLOW);
        if (hub_render_node >= 0 && !fstat(hub_render_node, &st) && S_ISCHR(st.st_mode) &&
            major(st.st_rdev) == 226 && minor(st.st_rdev) == 128) {
            app_hub_pid = launch("/tmp/app-gles-hub.log", (char *[]){"/bin/app-gles-hub", NULL});
        }
        if (hub_render_node >= 0)
            close(hub_render_node);
        hub_render_node = -1;
    }
    if (startup)
        return mpi_pid > 0 && mpi_worker > 0;
    say("WM start=%d renderer=%d hub=%d\n", compositor_pid, gles_pid, app_hub_pid);
    return compositor_pid > 0 && gles_pid > 0 && app_hub_pid > 0;
}

#ifdef PROBE_APPGL
static int start_egl_image_test(void) {
    gl_ram = memfd_create("fajita-eglimg", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    render_node = open("/dev/dri/renderD128", O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    struct stat st;
    if (gl_ram < 0 || render_node < 0 || fstat(render_node, &st) || !S_ISCHR(st.st_mode) ||
        major(st.st_rdev) != 226 || minor(st.st_rdev) != 128 ||
        ftruncate(gl_ram, sizeof(struct gl_channel)) ||
        fcntl(gl_ram, F_ADD_SEALS, F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_SEAL) ||
        socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, channel_pair)) {
        if (gl_ram >= 0) close(gl_ram);
        if (render_node >= 0) close(render_node);
        return 0;
    }
    egl_image_worker = launch("/tmp/egl-image-render.log",
                              (char *[]){"/bin/gles-worker", NULL});
    if (egl_image_worker > 0)
        egl_image_pid = launch("/tmp/egl-image-test.log",
                               (char *[]){"/bin/egl-image-test", NULL});
    close(channel_pair[0]);
    close(channel_pair[1]);
    close(gl_ram);
    close(render_node);
    return egl_image_worker > 0 && egl_image_pid > 0;
}
#endif

/* Only the fixed diagnostic fields from these two components are eligible
 * for the panel report. Do not send application messages or shader text. */
#include "compositor_log.h"
static struct gl_output gl_report;
struct gl_input {
    long offset;
    int continuation;
};

static void compositor_log(const char *name, struct gl_input *input, int final) {
    if (gl_report.incomplete)
        return;
    int fd = open(name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) {
        gl_report.incomplete = final;
        return;
    }
    FILE *f = fdopen(fd, "r");
    if (!f) {
        close(fd);
        gl_report.incomplete = final;
        return;
    }
#ifdef UI_CHECK
    const int replay = 1;
#else
    const int replay = 0;
#endif
    char line[512];
    if (fseek(f, input->offset, SEEK_SET))
        gl_report.incomplete = 1;
    for (int i = 0; i < (final ? 256 : 32) && !gl_report.incomplete; ++i) {
        if (!fgets(line, sizeof line, f))
            break;
        int complete = strchr(line, '\n') != NULL;
        if (!complete && feof(f))
            break; /* Reread an in-progress write on the next poll. */
        input->offset = ftell(f);
        if (input->offset < 0) {
            gl_report.incomplete = 1;
            break;
        }
        if ((complete && !input->continuation) || gl_loader_failure(line)) {
            const char *entry = gl_log_line(&gl_report, replay, line);
            if (entry)
                say("%s", entry);
        }
        input->continuation = !complete;
    }
    struct stat st;
    if (ferror(f) || (final && (input->continuation || fstat(fd, &st) || st.st_size != input->offset)))
        gl_report.incomplete = 1;
    fclose(f);
}

static void poll_compositor(int final) {
    static struct gl_input wm, gl;
    compositor_log("/tmp/renderer.log", &gl, final);
    compositor_log("/tmp/wm.log", &wm, final);
    if (final)
        say("WM gl_log lines=%u skipped=%u complete=%d\n", gl_report.lines, gl_report.skipped,
            !gl_report.incomplete);
}
