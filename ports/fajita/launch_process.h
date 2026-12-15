/* A boosted app is a DSO in an applauncherd child. Use its real executable
 * and executable mappings for replay and profiling. Never read argv. */
#ifndef FAJITA_LAUNCH_PROCESS_H
#define FAJITA_LAUNCH_PROCESS_H
#include <dirent.h>
#define LAUNCHER "/usr/bin/applauncherd.bin"

/* Settings can have several live copies of the same launch binary.
 * Resolve an individual window owner without guessing between children. */
static int app_role(const char *root, int pid, const char *const *apps, int count) {
    char path[160], exe[128] = {0};
    snprintf(path, sizeof path, "%s/proc/%d/exe", root, pid);
    if (readlink(path, exe, sizeof exe - 1) < 0)
        return -1;
    int role = -1;
    if (!strcmp(exe, LAUNCHER)) {
        snprintf(path, sizeof path, "%s/proc/%d/maps", root, pid);
        FILE *f = fopen(path, "r");
        if (!f)
            return -1;
        char line[512];
        int booster = 0;
        while (fgets(line, sizeof line, f)) {
            char *file = strchr(line, '/');
            if (!file || !strstr(line, " r-xp "))
                continue;
            file[strcspn(file, "\n")] = 0;
            booster |= !strcmp(file, "/usr/lib/applauncherd/libmbooster.so");
            if (strncmp(file, "/usr/bin/", 9))
                continue;
            for (int i = 0; i < count; i++)
                if (!strcmp(file, apps[i]))
                    role = i;
        }
        fclose(f);
        if (!booster)
            return -1;
    }
    return role;
}

static inline void app_processes(const char *root, const char *const *apps, int *pids, int count) {
    char path[160];
    memset(pids, 0, count * sizeof *pids);
    snprintf(path, sizeof path, "%s/proc", root);
    DIR *procs = opendir(path);
    if (!procs)
        return;
    struct dirent *ent;
    while ((ent = readdir(procs))) {
        int pid;
        if (!number(ent->d_name, &pid) || pid < 2)
            continue;
        int role = app_role(root, pid, apps, count);
        if (role >= 0)
            pids[role] = pids[role] ? -1 : pid;
    }
    closedir(procs);
}
#endif
