/* Only in a separately paired test image. The microphone child has a
 * three-second lifetime. It keeps one block of samples and has no output
 * channel except a ready byte before playback and its numeric exit status. */
#include "tone_check.h"

/* The WCD and ADSP expose separate DAPM widgets. Only report whether
 * each fixed stage of the test path was active, never any signal data. */
static void check_capture_path(void) {
    const char *names[] = {"MIC BIAS4", "AMIC3", "ADC3", "AMIC MUX6", "ADC MUX6",
                           "CDC_IF TX6 MUX", "SLIM TX6", "AIF2_CAP Mixer", "AIF2 CAP",
                           "SLIMBUS_1_TX", "MultiMedia4 Mixer", "MultiMedia4 Capture",
                           "MCLK", "RX_BIAS"};
    const char *base = "/sys/kernel/debug/asoc/OnePlus 6T";
    unsigned found = 0, on = 0;
    DIR *dir = opendir(base);
    struct dirent *e;
    while (dir && (e = readdir(dir))) {
        if (e->d_name[0] == '.' && e->d_name[1] != 0)
            continue;
        for (unsigned i = 0; i < sizeof names / sizeof names[0]; ++i) {
            char path[400], status[120];
            snprintf(path, sizeof path, "%s/%s/dapm/%s", base, e->d_name, names[i]);
            if (get(path, status, sizeof status))
                continue;
            found |= 1u << i;
            if (strstr(status, ": On"))
                on |= 1u << i;
        }
    }
    if (dir)
        closedir(dir);
    dprintf(1, "AUDIO test_route found=%x active=%x\n", found, on);
}

static int listen_once(int notify) {
    close(0);
    close(1);
    close(2);
    alarm(3);
    struct pcm_config config = {.channels = 2, .rate = 48000, .format = PCM_FORMAT_S16_LE,
                                .period_size = BLOCK, .period_count = 4};
    struct pcm *mic = pcm_open(0, 3, PCM_IN | PCM_NORESTART, &config);
    if (!mic || !pcm_is_ready(mic) || ioctl(pcm_get_file_descriptor(mic), SNDRV_PCM_IOCTL_PREPARE))
        return 2;
    int16_t input[BLOCK*2], channel[BLOCK];
    struct detector check[2] = {0};
    int count = 0;
    while (count < BLOCKS) {
        if (!transfer_period(mic, SNDRV_PCM_IOCTL_READI_FRAMES, input))
            break;
        for (int side = 0; side < 2; ++side) {
            for (int i = 0; i < BLOCK; ++i)
                channel[i] = input[i*2 + side];
            observe(&check[side], count, channel);
        }
        ++count;
        erase_secret(channel, sizeof channel);
        erase_secret(input, sizeof input);
        if (count == BASELINE && write(notify, "1", 1) != 1)
            break;
    }
    struct snd_pcm_status status = {0};
    int moving = !ioctl(pcm_get_file_descriptor(mic), SNDRV_PCM_IOCTL_STATUS, &status) &&
                 status.state == SNDRV_PCM_STATE_RUNNING && status.hw_ptr >= status.appl_ptr &&
                 status.appl_ptr == BLOCK * BLOCKS;
    pcm_close(mic);
    erase_secret(input, sizeof input);
    if (!moving)
        return 5;
    if (count < BLOCKS)
        return 3;
    return heard(&check[0]) || heard(&check[1]) ? 0 :
           (check[0].signal || check[1].signal) ? 1 : 4;
}

static int play_reference(void) {
    if (!state.pulse || !meter || !state.volume)
        return 1;
    meter->volume = 1;
    meter->playing = 1;
    pid_t child = desktop_process((char *[]){"/bin/music", "--reference", NULL});
    int status;
    int ok = child > 0 && waitpid(child, &status, 0) == child && WIFEXITED(status) &&
             WEXITSTATUS(status) == 0;
    meter->playing = 0;
    return ok ? 0 : 2;
}

static void acoustic_check(void) {
    static const struct setting top[] = {
        {"ADC3 Volume", NULL, 16}, {"DEC6 Volume", NULL, 75},
        {"MultiMedia4 Mixer SLIMBUS_1_TX", NULL, 1},
        {"AIF2_CAP Mixer SLIM TX6", NULL, 1}, {"CDC_IF TX6 MUX", "DEC6", 0},
        {"ADC MUX6", "AMIC", 0}, {"AMIC MUX6", "ADC3", 0}
    };
    struct route input = {0};
    int rc = apply_route(&input, top, sizeof top / sizeof top[0]);
    int capture = -1, play = -1, pipefd[2];
    if (!rc && !pipe2(pipefd, O_CLOEXEC)) {
        pid_t child = fork();
        if (!child) {
            close(pipefd[0]);
            _exit(listen_once(pipefd[1]));
        }
        close(pipefd[1]);
        if (child > 0) {
            int status;
            char ready;
            if (read(pipefd[0], &ready, 1) == 1 && ready == '1') {
                check_capture_path();
                play = play_reference();
            }
            if (waitpid(child, &status, 0) == child)
                capture = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
        }
        close(pipefd[0]);
    }
    int restored = release_route(&input);
    dprintf(1, "AUDIO acoustic=speaker route=%d playback=%d result=%d restored=%d\n",
            rc, play, capture, restored);
}
