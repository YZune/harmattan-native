/* Only the renderer receives the writing end. No PCM crosses this socket. */
#define PLAYER_PCM_FD 74
struct player_meter {
    unsigned stream, rate, channels, frames, pending, active, reported;
};
