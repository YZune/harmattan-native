/* A boosted app is a DSO in an applauncherd child. Use its real executable
 * and executable mappings for replay and profiling. Never read argv. */
#ifndef FAJITA_LAUNCH_PROCESS_H
#define FAJITA_LAUNCH_PROCESS_H
#include <dirent.h>
#define LAUNCHER "/usr/bin/applauncherd.bin"
#ifdef PR13_OVERLAY
extern const char *up_guest_program(const char *, int);
extern int up_guest_mapping(const char *, const char *);
static int up_guest_root(int, int);
#endif

/* Settings can have several live copies of the same launch binary.
 * Resolve an individual window owner without guessing between children. */
static int app_role(const char *root, int pid, const char *const *apps, int count) {
    char path[160], exe[128] = {0};
    snprintf(path, sizeof path, "%s/proc/%d/exe", root, pid);
    ssize_t n = readlink(path, exe, sizeof exe - 1);
    if (n <= 0 || n >= (ssize_t)sizeof exe - 1)
        return -1;
    const char *program = exe;
#ifdef PR13_OVERLAY
    /* Same namespace and executable checks as the first-use observer. */
    struct stat actual, expected;
    program = up_guest_program(exe, 0);
    if (*root || !program || !up_guest_root(AT_FDCWD, pid) || stat(path, &actual) ||
        lstat(exe, &expected) || !S_ISREG(expected.st_mode) ||
        actual.st_dev != expected.st_dev || actual.st_ino != expected.st_ino)
        return -1;
#endif
    int role = -1;
    if (!strcmp(program, LAUNCHER)) {
        snprintf(path, sizeof path, "%s/proc/%d/maps", root, pid);
        FILE *f = fopen(path, "r");
        if (!f)
            return -1;
        char line[512];
        int booster = 0;
        while (fgets(line, sizeof line, f)) {
#ifdef PR13_OVERLAY
            booster |= up_guest_mapping(line, "/usr/lib/applauncherd/libmbooster.so");
            for (int i = 0; i < count; i++)
                if (up_guest_mapping(line, apps[i]))
                    role = i;
#else
            char *file = strchr(line, '/');
            if (!file || !strstr(line, " r-xp "))
                continue;
            file[strcspn(file, "\n")] = 0;
            booster |= !strcmp(file, "/usr/lib/applauncherd/libmbooster.so");
            if (strncmp(file, "/usr/", 5))
                continue;
            for (int i = 0; i < count; i++)
                if (!strcmp(file, apps[i]))
                    role = i;
#endif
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
