/* Observe only the fixed, unprivileged, offline PR1.3 child. No attach,
 * memory reads, register writes, payloads, interface names or addresses. */
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/ptrace.h>
#include <sys/wait.h>
#include <unistd.h>

/* Linux uapi/linux/ptrace.h, including the ARM compat syscall ABI. */
struct call_info {
    uint8_t op, reserved;
    uint16_t flags;
    uint32_t arch;
    uint64_t pc, sp;
    union {
        struct { uint64_t nr, args[6]; } entry;
        struct { int64_t result; uint8_t error; } exit;
    };
};

int main(void) {
    if (getuid() != 1000 || geteuid() != 1000 || getgid() != 1000)
        return 2;
    pid_t pid = fork();
    if (!pid) {
        int fd = open("/dev/null", O_RDWR | O_CLOEXEC);
        if (fd < 0 || dup2(fd, 0) < 0 || dup2(fd, 1) < 0 || dup2(fd, 2) < 0 ||
            ptrace(PTRACE_TRACEME, 0, 0, 0) < 0)
            _exit(125);
        execl("/usr/sbin/wlancond", "wlancond", (char *)NULL);
        _exit(126);
    }
    if (pid < 0)
        return 2;
    int status;
    if (waitpid(pid, &status, 0) != pid || !WIFSTOPPED(status) || WSTOPSIG(status) != SIGTRAP ||
        ptrace(PTRACE_SETOPTIONS, pid, 0, PTRACE_O_EXITKILL | PTRACE_O_TRACESYSGOOD) < 0)
        goto fail;
    alarm(4);
    const char *op = NULL;
    for (unsigned i = 0; i < 20000; ++i) {
        if (ptrace(PTRACE_SYSCALL, pid, 0, 0) < 0 || waitpid(pid, &status, 0) != pid)
            goto fail;
        if (WIFEXITED(status))
            return WEXITSTATUS(status);
        if (!WIFSTOPPED(status) || WSTOPSIG(status) != (SIGTRAP | 0x80))
            goto fail;
        struct call_info info = {0};
        if (ptrace(0x420e, pid, sizeof info, &info) < 33 || info.arch != 0x40000028)
            goto fail;
        if (info.op == 1) {
            const uint64_t *a = info.entry.args;
            /* arch/arm/tools/syscall.tbl, linux/netlink.h and sockios.h */
            op = NULL;
            if (info.entry.nr == 281 && a[0] == 16 && a[2] == 16)
                op = "genl";
            if (info.entry.nr == 294 && a[1] == 270 && a[2] == 1)
                op = "join";
            if (info.entry.nr == 54 && a[1] == 0x8933)
                op = "index";
            if (info.entry.nr == 54 && a[1] == 0x8927)
                op = "address";
        } else if (info.op == 2 && op) {
            printf("%s %d\n", op, info.exit.error ? (int)-info.exit.result : 0);
            op = NULL;
        }
    }
fail:
    kill(pid, SIGKILL);
    waitpid(pid, &status, 0);
    return 2;
}
