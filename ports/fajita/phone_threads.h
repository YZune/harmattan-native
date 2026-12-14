/* Before starting Phone, narrow only the current booster's threads.
 * The desktop replay uses the same walk read-only after opening Messaging. */
static int phone_threads(pid_t pid, int cpu, int bind_self) {
    if (cpu < 0 || cpu >= 8 || (bind_self && pid != getpid()))
        return 0;
    cpu_set_t target;
    CPU_ZERO(&target);
    CPU_SET(cpu, &target);
    char path[64];
    snprintf(path, sizeof path, "/proc/%d/task", (int)pid);
    DIR *dir = opendir(path);
    if (!dir)
        return 0;
    int count = 0, leader = 0;
    int verified = 0;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(dir);
        if (!entry) {
            verified = !errno && leader;
            break;
        }
        char *end;
        long tid = strtol(entry->d_name, &end, 10);
        if (tid <= 0 || *end)
            continue;
        cpu_set_t current;
        if (sched_getaffinity((pid_t)tid, sizeof current, &current)) {
            if (errno == ESRCH)
                continue;
            break;
        }
        if (!CPU_EQUAL(&current, &target)) {
            if (!bind_self || !CPU_ISSET(cpu, &current))
                break;
            if (sched_setaffinity((pid_t)tid, sizeof target, &target)) {
                if (errno == ESRCH)
                    continue;
                break;
            }
        }
        leader |= tid == pid;
        ++count;
    }
    closedir(dir);
    return verified ? count : 0;
}
