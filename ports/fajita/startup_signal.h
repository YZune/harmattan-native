/* PR1.3 MPI's signal 16 handler uploads the wave texture with GLES.
 * A nested submit can consume the reply to an unfinished swap. Block
 * before exec so GStreamer threads inherit the mask. Let only the EGL
 * thread receive the original signal, between completed frames. */
#include <signal.h>

enum { MPI_WAVE = 16 };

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
