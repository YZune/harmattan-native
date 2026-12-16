/* Only the SDSP node is assigned to the sensor transport account. */
#include <grp.h>
#include "apds_sample.h"
#define SDSP "/dev/fastrpc-sdsp"
static pid_t sensor_child(char *const args[], int events) {
    pid_t pid = fork();
    if (!pid) {
        if (events) {
            int fd = open(APDS_NODE, O_WRONLY | O_NOFOLLOW);
            if (fd < 0 || dup2(fd, 3) < 0)
                _exit(125);
            if (fd != 3)
                close(fd);
        }
        if ((!events && dup2(2, 1) < 0) || setgroups(0, NULL) || setgid(1001) || setuid(1001))
            _exit(126);
        execv(args[0], args);
        _exit(127);
    }
    return pid;
}

static pid_t sensor_rpc, sensor_reader;

static void start_sensors(void) {
    if (!modules("sensors"))
        return;
    for (int i = 0; i < 100; ++i) {
        if (remote_is(FW "slpi.mbn", "running") && !access(SDSP, F_OK)) {
            if (chown(SDSP, 0, 1001) || chmod(SDSP, 0660) ||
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
