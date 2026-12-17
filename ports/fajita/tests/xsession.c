/* Exercise PID 1's launch order and replay handoff without a display. */
#include <assert.h>
#include <string.h>
#include <sys/types.h>

#define DESKTOP_CHECK 1
static const pid_t policy_pid = 10;
static int launched, finished, success;
static const char *const jobs[] = {
    "/usr/lib/tracker/tracker-miner-fs", "/usr/bin/ohm-session-agent",
    "/usr/bin/contactsd", "/usr/bin/commhistoryd", "/usr/bin/clipboard", "/usr/bin/smartsearch",
    "/usr/bin/feedengine"
};
enum { JOBS = sizeof jobs / sizeof jobs[0], FIRST_CHECK = 20 + JOBS };

static pid_t launch(const char *log, char *const args[]) {
    if (launched < JOBS) {
        assert(!strcmp(args[0], jobs[launched]) && !args[1]);
    } else {
        const char *actions[] = {"--put", "--get", "--birthday"};
        assert(launched < JOBS + 3 && !strcmp(log, "/dev/null"));
        assert(!strcmp(args[0], "/bin/session-check") && !args[2]);
        assert(!strcmp(args[1], actions[launched-JOBS]));
    }
    return 20 + launched++;
}

static void process_report(int pid, const char *role, const char *library) {
    assert(role && library && (pid == policy_pid || (pid >= 20 && pid < FIRST_CHECK)));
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
    for (int failed = FIRST_CHECK; failed <= FIRST_CHECK + 3; ++failed) {
        launched = finished = 0;
        start_session_jobs();
        assert(launched == JOBS);
        report_session_jobs();
        poll_session_jobs();
        assert(launched == JOBS + 1);
        for (int pid = FIRST_CHECK; pid < FIRST_CHECK + 3; ++pid) {
            finished = pid;
            success = pid != failed;
            poll_session_jobs();
            poll_session_jobs();
            assert(launched == JOBS + 1 + (failed > FIRST_CHECK) + (failed > FIRST_CHECK + 1 && pid > FIRST_CHECK));
        }
    }
    return 0;
}
