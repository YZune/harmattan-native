/* Fajita TFA9894. Sample a small fixed set of status bits while PCM is
 * running. No raw dumps, I2C transfers, gain, MTP or calibration commands. */
#ifdef WITH_ACOUSTIC
static int amp_read(int fd, unsigned reg, unsigned *value) {
    /* 8-bit register numbers, 16-bit values. Refuse other regmap layouts. */
    char row[10] = {0};
    unsigned addr;
    return pread(fd, row, 9, reg * 9) == 9 && row[2] == ':' && row[8] == '\n' &&
           sscanf(row, "%2x: %4x", &addr, value) == 2 && addr == reg;
}

static int amp_probe(void) {
    for (int bus = 0; bus < 32; ++bus) {
        char file[96], compatible[48];
        snprintf(file, sizeof file, "/sys/bus/i2c/devices/%d-0034/of_node/compatible", bus);
        if (get(file, compatible, sizeof compatible) || strcmp(compatible, "nxp,tfa9894"))
            continue;
        snprintf(file, sizeof file, "/sys/kernel/debug/regmap/%d-0034/registers", bus);
        int fd = open(file, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
        if (fd < 0)
            return 1;
        unsigned revision, control, clocks, alarm, status, tdm, slots, data, slot, volume;
        int ok = amp_read(fd, 3, &revision) && (revision & 255) == 0x94 &&
                 amp_read(fd, 0, &control) && amp_read(fd, 0x10, &clocks) &&
                 amp_read(fd, 0x11, &alarm) && amp_read(fd, 0x12, &status) &&
                 amp_read(fd, 0x20, &tdm) && amp_read(fd, 0x21, &slots) &&
                 amp_read(fd, 0x22, &data) && amp_read(fd, 0x23, &slot) &&
                 amp_read(fd, 0x51, &volume);
        close(fd);
        if (!ok)
            return 2;
        dprintf(1, "AUDIO tfa power=%u amp=%u dsp=%u pll=%u clocks=%u switching=%u spks=%u "
                "operating=%u mute=%u softmute=%u attenuation=%u\n", !(control & 1),
                control >> 3 & 1, control >> 5 & 1, clocks >> 1 & 1, clocks >> 6 & 1,
                clocks >> 11 & 1, alarm >> 7 & 1, status >> 6 & 1, status >> 5 & 1,
                volume >> 3 & 1, volume >> 8);
        dprintf(1, "AUDIO tdm enabled=%u input=%u slot=%u slots=%u width=%u bits=%u error=%u "
                "no_clock=%u alarm=%u\n", tdm & 1, tdm >> 1 & 1, slot & 15,
                (slots >> 8 & 15) + 1, (data & 31) + 1, (data >> 10 & 31) + 1,
                alarm >> 10 & 1, clocks >> 8 & 1, alarm >> 9 & 1);
        return 0;
    }
    return 3;
}

#endif

static void audio_path(struct speaker *s, int volume, int peak) {
    static int reported;
    if (reported >= 4)
        return;
    ++reported;
    struct mixer_ctl *profile = mixer_get_ctl_by_name(s->mixer, "mono Profile");
    struct mixer_ctl *steps = mixer_get_ctl_by_name(s->mixer, "mono MUSIC_48000 Playback Volume");
    int id = profile ? mixer_ctl_get_value(profile, 0) : -1;
    const char *name = id >= 0 && (unsigned)id < mixer_ctl_get_num_enums(profile) ?
                       mixer_ctl_get_enum_string(profile, id) : NULL;
    struct snd_pcm_status pcm = {0};
    int ok = !ioctl(pcm_get_file_descriptor(s->pcm), SNDRV_PCM_IOCTL_STATUS, &pcm);
    int route = mixer_ctl_get_value(s->route, 0);
    dprintf(1, "AUDIO path route=%d profile=%d music=%d step=%d max=%d volume=%d peak=%d "
            "running=%d hw=%lu app=%lu\n", route, id, name && !strcmp(name, "MUSIC_48000"),
            steps ? mixer_ctl_get_value(steps, 0) : -1, steps ? mixer_ctl_get_range_max(steps) : -1,
            volume, peak, ok && pcm.state == SNDRV_PCM_STATE_RUNNING,
            (unsigned long)pcm.hw_ptr, (unsigned long)pcm.appl_ptr);
#ifdef WITH_ACOUSTIC
    int status = amp_probe();
    if (status)
        dprintf(1, "AUDIO codec_status=%d\n", status);
#endif
}
