#include "thread_counters.h"

/* Retain leaders first. Total process ticks also cover workers that exit
 * between polls. Keep one bounded nonblocking serial write per sample. */
static int thread_append(char *row, int room, int dir, int role, int pid, int tid) {
    struct thread_stat s = {0}, group = {0};
    if (!thread_read(dir, tid, &s))
        return 0;
    long cpu = -1;
    if (tid == pid) {
        if (!thread_stat_read(dir, &group) || s.born != group.born)
            return 0;
        cpu = group.cpu;
    }
    return snprintf(row, room, " %d %d %d %ld %ld %ld %ld %ld %d %d",
                    role, pid, tid, s.born, cpu, s.run, s.queue, s.slices, s.core, s.sleep);
}

static int thread_samples(char *row, int room, const int known[5]) {
    if (room < 4)
        return -1;
    int pid[THREAD_ROLES], dir[THREAD_ROLES], n = 2, count = 0;
    row[0] = ' ';
    row[1] = '0';
    app_processes(PERF_ROOT, thread_exe + TH_FIRST_APP, pid + TH_FIRST_APP, THREAD_ROLES - TH_FIRST_APP);
    for (int i = 0; i < THREAD_ROLES; i++) {
        if (i < TH_FIRST_APP)
            pid[i] = thread_pid(i, known);
        dir[i] = thread_open(pid[i]);
        if (dir[i] < 0)
            continue;
        int len = thread_append(row+n, room-n, dir[i], i, pid[i], pid[i]);
        if (len <= 0 || len >= room-n) {
            close(dir[i]);
            dir[i] = -1;
            row[1] = '1';
            continue;
        }
        n += len;
        ++count;
    }
    for (int i = 0; i < THREAD_ROLES; i++) {
        if (dir[i] < 0)
            continue;
        int fd = openat(dir[i], "task", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        DIR *tasks = fd < 0 ? NULL : fdopendir(fd);
        if (tasks) {
            struct dirent *e;
            while ((e = readdir(tasks))) {
                int tid;
                if (!number(e->d_name, &tid) || tid <= 1 || tid == pid[i])
                    continue;
                if (room-n < 128 || count >= 64) {
                    row[1] = '1';
                    break;
                }
                int len = thread_append(row+n, room-n, dir[i], i, pid[i], tid);
                if (len < 0 || len >= room-n) {
                    row[1] = '1';
                    break;
                }
                n += len;
                count += len > 0;
            }
            closedir(tasks);
        } else {
            if (fd >= 0)
                close(fd);
            row[1] = '1';
        }
        close(dir[i]);
    }
    return n;
}
