/* Exercise PID 1's launch order and replay handoff without a display. */
#include <assert.h>
#include <string.h>
#include <sys/types.h>

#define DESKTOP_CHECK 1
static const pid_t policy_pid = 10;
static int launched, finished, success;
static const char *const jobs[] = {
    "/usr/lib/tracker/tracker-miner-fs", "/usr/bin/ohm-session-agent",
    "/usr/bin/contactsd", "/usr/bin/commhistoryd", "/usr/bin/clipboard"
};

static pid_t launch(const char *log, char *const args[]) {
    if (launched < 5) {
        assert(!strcmp(args[0], jobs[launched]) && !args[1]);
    } else {
        const char *actions[] = {"--put", "--get", "--birthday"};
        assert(launched < 8 && !strcmp(log, "/dev/null"));
        assert(!strcmp(args[0], "/bin/session-check") && !args[2]);
        assert(!strcmp(args[1], actions[launched-5]));
    }
    return 20 + launched++;
}

static void process_report(int pid, const char *role, const char *library) {
    assert(role && library && (pid == policy_pid || (pid >= 20 && pid < 25)));
}

static int child_status(pid_t *pid, const char *name) {
    if (*pid <= 0 || *pid != finished)
        return 0;
    assert(name);
    *pid = -1;
    return success;
}

#include "../xsession.h"

int main(void) {
    for (int failed = 25; failed <= 28; ++failed) {
        launched = finished = 0;
        start_session_jobs();
        assert(launched == 5);
        report_session_jobs();
        poll_session_jobs();
        assert(launched == 6);
        for (int pid = 25; pid < 28; ++pid) {
            finished = pid;
            success = pid != failed;
            poll_session_jobs();
            poll_session_jobs();
            assert(launched == 6 + (failed > 25) + (failed > 26 && pid >= 26));
        }
    }
    return 0;
}
