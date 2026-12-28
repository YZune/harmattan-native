/* PR1.3 MPI's signal 16 handler uploads the wave texture with GLES.
 * A nested submit can consume the reply to an unfinished swap. Block
 * before exec so GStreamer threads inherit the mask. Let only the EGL
 * thread receive the original signal, between completed frames. */
#include <signal.h>

enum { MPI_WAVE = 16 };

/* Only the player inherits this mask. Its GLib loop consumes SIGTERM
 * through signalfd. Delivering the wave must never unblock it. */
static inline int block_indicator_stop(void) {
    sigset_t stop;
    return !sigemptyset(&stop) && !sigaddset(&stop, SIGTERM) &&
           !sigprocmask(SIG_BLOCK, &stop, NULL);
}

static inline int wave_mask(int how) {
    sigset_t wave;
    return !sigemptyset(&wave) && !sigaddset(&wave, MPI_WAVE) &&
           !sigprocmask(how, &wave, NULL);
}

static inline int wave_at_frame_boundary(void) {
    sigset_t pending;
    return !sigpending(&pending) && sigismember(&pending, MPI_WAVE) == 1 &&
           wave_mask(SIG_UNBLOCK) && wave_mask(SIG_BLOCK);
}
