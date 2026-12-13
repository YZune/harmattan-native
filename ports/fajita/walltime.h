/* The temporary kernel has no RTC module and no network time service.
 * Set CLOCK_REALTIME in this kernel only. Do not open or program the RTC. */
#ifdef WITH_PERFORMANCE
static long performance_utc;
#endif
static int sample_time(void) {
#ifdef WITH_STANDALONE
#define AS_TEXT_(x) #x
#define AS_TEXT(x) AS_TEXT_(x)
    struct timespec sample = {CLOCK_SEED, 0};
    if (!access("/sys/class/rtc/rtc0", F_OK) || clock_settime(CLOCK_REALTIME, &sample))
        return 0;
    say("CLOCK source=seed value=" AS_TEXT(CLOCK_SEED) "\n");
    return 1;
#else
    char cmdline[4096];
    const char key[] = " HARMATTAN_UTC=";
    if (get("/proc/cmdline", cmdline, sizeof cmdline) || !access("/sys/class/rtc/rtc0", F_OK))
        return 0;
    char *value = strstr(cmdline, key);
    if (!value)
        return 0;
    value += sizeof key - 1;
    if (strspn(value, "0123456789") != 10 || (value[10] && value[10] != ' ') || strstr(value, key))
        return 0;
    long utc = strtol(value, NULL, 10);
    if (utc < 1325376000L || utc > 2147480000L)
        return 0;
    struct timespec sample = {utc, 0};
    if (clock_settime(CLOCK_REALTIME, &sample) != 0)
        return 0;
#ifdef WITH_PERFORMANCE
    performance_utc = utc;
#endif
    say("CLOCK source=host sample=%ld realtime=%ld\n", utc, (long)time(NULL));
    return 1;
#endif
}
