/* PID 1 passes only a private socket, a fixed-size shared buffer and, to
 * the worker alone, an open render node. Neither program needs KMS access. */
#include <sys/mman.h>
#include "../../adapters/graphics/gles_wire.h"
#include "../../adapters/graphics/startup_signal.h"

#define MPI_PROGRAM "/usr/bin/MProgressIndicator"
static pid_t compositor_pid, gles_pid, mpi_pid, mpi_worker, app_hub_pid;
#ifdef PROBE_APPGL
static pid_t egl_image_pid, egl_image_worker;
#ifdef GLES_COMPARE
#define REFERENCE_WORKER "/bin/gles-reference"
static int trial_index, client_done, worker_done;
static long trial_started;
#endif
#endif
static int channel_pair[2], gl_ram, render_node, hub_render_node = -1;

static void pass_gles_fd(int fd, const char *key) {
    int number = fcntl(fd, F_DUPFD, 3);
    char value[16];
    snprintf(value, sizeof value, "%d", number);
    if (number < 0 || setenv(key, value, 1))
        _exit(125);
}

#ifdef SHARED_SCREEN
#include <sys/ioctl.h>
#include "../../adapters/graphics/screen_wire.h"
static int render_pair[2], scan_pair[2], screen_renderer, raster_fd = -1;

/* The pinned musl sysroot omits drm/{drm,msm_drm}.h. Use only the two
 * fixed-width ioctls needed to export an A630 cached coherent GEM object.
 * Closing this private render node releases its handle before Xorg runs. */
static int raster_buffer(void) {
    int node = open("/dev/dri/renderD128", O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    if (node < 0)
        return -1;
    enum { MSM_BO_CACHED_COHERENT = 0x080000 };
    struct gem_new { uint64_t size; uint32_t flags, handle; };
    struct prime_fd { uint32_t handle, flags; int32_t fd; };
    _Static_assert(sizeof(struct gem_new) == 16 && sizeof(struct prime_fd) == 12, "MSM PRIME layout");
    struct gem_new bo = {.size = SCREEN_RASTER_PITCH * GL_HEIGHT, .flags = MSM_BO_CACHED_COHERENT};
    int fd = -1;
    if (!ioctl(node, _IOWR('d', 0x42, struct gem_new), &bo)) {
        struct prime_fd prime = {.handle = bo.handle, .flags = O_RDWR | O_CLOEXEC};
        if (!ioctl(node, _IOWR('d', 0x2d, struct prime_fd), &prime))
            fd = prime.fd;
    }
    close(node);
    return fd;
}

/* launch() assigns a fixed touch fd in the bridge child. */
static int screen_move_fd(int *fd) {
    if (*fd != PANEL_FD)
        return 1;
    int moved = fcntl(*fd, F_DUPFD_CLOEXEC, PANEL_FD + 1);
    if (moved < 0)
        return 0;
    close(*fd);
    *fd = moved;
    return 1;
}

static void prepare_screen_fds(void) {
    int flags = SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK;
    if (socketpair(AF_UNIX, flags, 0, render_pair))
        return;
    if (socketpair(AF_UNIX, flags, 0, scan_pair)) {
        close(render_pair[0]);
        close(render_pair[1]);
        return;
    }
    raster_fd = raster_buffer();
    if (raster_fd >= 0 && screen_move_fd(&scan_pair[1]) && screen_move_fd(&raster_fd))
        return;
    /* Missing GEM, socket or descriptor space leaves the unmodified
     * XShm transport available, including for the compositor. */
    if (raster_fd >= 0)
        close(raster_fd);
    raster_fd = -1;
    for (unsigned i = 0; i < 2; ++i) {
        close(render_pair[i]);
        close(scan_pair[i]);
    }
}

static void pass_screen_fds(const char *program) {
#ifdef PR13_UPSTART
    /* X startup requires the shared endpoints. The bridge has taken the
     * raster buffer by the time a replacement renderer uses its socket. */
    if (raster_fd < 0 && !screen_renderer)
        return;
#else
    if (raster_fd < 0)
        return;
#endif
    if (!strcmp(program, "/usr/bin/Xorg")) {
        pass_gles_fd(render_pair[0], SCREEN_RENDER_FD);
        pass_gles_fd(scan_pair[0], SCREEN_SCAN_FD);
        pass_gles_fd(raster_fd, SCREEN_RASTER_FD);
    } else if (!strcmp(program, "/bin/xbridge")) {
        pass_gles_fd(scan_pair[1], SCREEN_SCAN_FD);
        pass_gles_fd(raster_fd, SCREEN_RASTER_FD);
    } else if (screen_renderer && !strcmp(program, "/bin/gles-worker")) {
        pass_gles_fd(render_pair[1], SCREEN_RENDER_FD);
    }
}
#endif

static void bind_gles(const char *program) {
    int worker = !strcmp(program, "/bin/gles-worker");
#ifdef GLES_COMPARE
    worker |= !strcmp(program, REFERENCE_WORKER);
#endif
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
               (mpi && (!wave_mask(SIG_BLOCK) || !block_indicator_stop() ||
                        setenv("FAJITA_MPI", "1", 1) ||
                        setenv("GST_REGISTRY", "/tmp/mpi-registry", 1) ||
                        setenv("GST_PLUGIN_PATH", "/usr/lib/fajita-mpi", 1))))
        _exit(125);
}

static pid_t launch(const char *, char *const []);
#ifdef PR13_UPSTART
extern int up_graphics(int);
enum { UP_X = 3, UP_MCE = 5, UP_OHM, UP_SENSOR, UP_PULSE, UP_CSD, UP_SSC, UP_TIMED, UP_THEME, UP_CONTEXT, UP_LAUNCHER, UP_WM, UP_SYSUI, UP_KEYS,
       UP_IME, UP_HOME, UP_FIFO = 27, UP_DEVLOCK, UP_CELL, UP_TONE, UP_IMM, UP_NGF, UP_MFD, UP_PLAYER, UP_BLUEZ, UP_ICD, UP_WLAN };
extern int up_welcome(void);
#endif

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
#ifdef SHARED_SCREEN
    screen_renderer = !startup;
#endif
    pid_t worker = launch(startup ? "/tmp/mpi-render.log" : "/tmp/renderer.log",
                          (char *[]){"/bin/gles-worker", NULL});
#ifdef SHARED_SCREEN
    screen_renderer = 0;
#ifndef PR13_UPSTART
    if (!startup && raster_fd >= 0)
        close(render_pair[1]);
#endif
#endif
    if (startup) {
        mpi_worker = worker;
        if (worker > 0)
#ifdef PR13_UPSTART
            mpi_pid = up_graphics(UP_PLAYER);
#else
            mpi_pid = launch("/tmp/mpi.log", (char *[]){MPI_PROGRAM, NULL});
#endif
    } else {
        gles_pid = worker;
        if (worker > 0)
#ifdef PR13_UPSTART
            compositor_pid = up_graphics(UP_WM);
#else
            compositor_pid = launch("/tmp/wm.log", (char *[]){"/usr/bin/mcompositor", "-nohung", NULL});
#endif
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
    char *program = "/bin/gles-worker";
#ifdef GLES_COMPARE
    trial_started = ms();
    client_done = worker_done = 0;
    if (trial_index == 1)
        program = REFERENCE_WORKER;
#endif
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
    egl_image_worker = launch("/tmp/egl-image-render.log", (char *[]){program, NULL});
    if (egl_image_worker > 0)
        egl_image_pid = launch("/tmp/egl-image-test.log",
                               (char *[]){"/bin/egl-image-test", NULL});
    close(channel_pair[0]);
    close(channel_pair[1]);
    close(gl_ram);
    close(render_node);
    return egl_image_worker > 0 && egl_image_pid > 0;
}

static void report_egl_image_test(void) {
    FILE *ef = fopen("/tmp/egl-image-test.log", "re");
    if (ef) {
        char row[300];
        int lines = 0;
        while (lines < 16 && fgets(row, sizeof row, ef)) {
            say("EGLIMG %s", row);
            ++lines;
        }
        if (fgets(row, sizeof row, ef))
            say("EGLIMG TRUNCATED\n");
        fclose(ef);
    }
}

#ifdef GLES_COMPARE
static int trial_exited(pid_t pid, int *done) {
    if (pid <= 1)
        return 0;
    if (*done)
        return 1;
    int status;
    pid_t rc = waitpid(pid, &status, WNOHANG);
    if (!rc || (rc < 0 && errno == EINTR))
        return 1;
    *done = rc == pid && WIFEXITED(status) && !WEXITSTATUS(status);
    return *done;
}

/* Only the isolated EGLImage pair is replaced. Never restart the active
 * compositor, its worker or the AppGL hub. Use a fresh sealed buffer,
 * socket pair and render descriptor after both previous processes exit. */
static void poll_egl_trials(void) {
    if (!trial_started || trial_index == 3)
        return;
    long elapsed = ms() - trial_started;
    if (elapsed > 10000 || !trial_exited(egl_image_pid, &client_done) ||
        !trial_exited(egl_image_worker, &worker_done))
        goto failed;
    if (!client_done || !worker_done)
        return;
    say("EGLTRIAL run=%d role=%s worker=%d client=%d ms=%ld\n", trial_index,
        trial_index == 1 ? "reference" : "current", egl_image_worker, egl_image_pid, elapsed);
    report_egl_image_test();
    if (++trial_index == 3 || start_egl_image_test())
        return;
failed:
    trial_started = 0;
    say("UI_TEST failed=egl-trial\n");
}
#endif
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
#ifdef PR13_UPSTART
    if (final)
        wm = gl = (struct gl_input){0};
#endif
}
