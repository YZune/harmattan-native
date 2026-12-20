/* Only the SDSP node is assigned to the sensor transport account. */
#include <grp.h>
#include "apds_sample.h"
#include "accel_sample.h"
#define SDSP "/dev/fastrpc-sdsp"

/* InputDevAdaptor scans event0..15 by EVIOCGNAME and uses the same
 * number for inputN/poll. Only grant access to this device's node and
 * interval, after proving that both names identify the same input. */
static int accel_device(void) {
    for (int i = 0; i < 16; ++i) {
        char path[96], node[64], name[64];
        snprintf(path, sizeof path, "/sys/class/input/input%d/name", i);
        if (get(path, name, sizeof name) || strcmp(name, ACCEL_NAME))
            continue;
        snprintf(path, sizeof path, "/sys/class/input/input%d/event%d", i, i);
        if (access(path, F_OK))
            return 0;
#ifdef FAJITA_LINUX_739
        dprintf(1, "DSP accelerometer=input%d/event%d\n", i, i);
#endif
        snprintf(path, sizeof path, "/sys/class/input/input%d/poll", i);
        snprintf(node, sizeof node, "/dev/input/event%d", i);
        return !chown(node, 0, 1000) && !chmod(node, 0640) &&
               !chown(path, 0, 1000) && !chmod(path, 0660) &&
               !symlink(node, ACCEL_DEVICE);
    }
    return 0;
}

static int sensor_writer(const char *node, int target) {
    int fd = open(node, O_WRONLY | O_NOFOLLOW);
    if (fd < 0 || dup2(fd, target) < 0)
        return 0;
    if (fd != target)
        close(fd);
    return 1;
}

static pid_t sensor_child(char *const args[], int events) {
    pid_t pid = fork();
    if (!pid) {
        if (events && (!sensor_writer(APDS_NODE, 3) || !sensor_writer(ACCEL_WRITER, 4)))
            _exit(125);
        if ((!events && dup2(2, 1) < 0) || setgroups(0, NULL) || setgid(1001) || setuid(1001))
            _exit(126);
        execv(args[0], args);
        _exit(127);
    }
    return pid;
}

static pid_t sensor_rpc, sensor_reader;

static void start_sensors(void) {
#ifndef FAJITA_LINUX_739
    if (!modules("sensors"))
        return;
#endif
    for (int i = 0; i < 100; ++i) {
        if (remote_is(FW "slpi.mbn", "running") && !access(SDSP, F_OK)) {
            if (!accel_device() || chown(SDSP, 0, 1001) || chmod(SDSP, 0660) ||
                chown(APDS_NODE, 0, 1000) || chmod(APDS_NODE, 0640))
                return;
            sensor_rpc = sensor_child((char *[]){"/bin/hexagonrpcd", "-f", SDSP, "-d", "sdsp",
                                     "-s", "-R", "/lib/firmware/ssc", NULL}, 0);
            if (sensor_rpc > 0)
                sensor_reader = sensor_child((char *[]){"/bin/ssc-reader", NULL}, 1);
            return;
        }
        usleep(50000);
    }
    dprintf(1, "DSP slpi_timeout running=%d node=%d\n",
            remote_is(FW "slpi.mbn", "running"), !access(SDSP, F_OK));
}

static int sensor_alive(pid_t *pid) {
    int status;
    if (*pid <= 0)
        return 0;
    int result;
    do {
        result = waitpid(*pid, &status, WNOHANG);
    } while (result < 0 && errno == EINTR);
    if (!result)
        return 1;
    if (result < 0)
        return 0;
    *pid = -1;
    return WIFEXITED(status) ? -100-WEXITSTATUS(status) : -WTERMSIG(status);
}
