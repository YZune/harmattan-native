// SPDX-License-Identifier: GPL-2.0-or-later
#define _GNU_SOURCE
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../boost_sys.h"
#include "../boost_group.h"

struct fake_hw {
    int uclamp_calls;
    int qos_calls;
    int gpu_calls;
    int fail_uclamp_nonidle;
    int fail_qos;
    int fail_gpu_enable;
    int fail_gpu_disable_once;
    const char *last_uclamp[3];
    int last_qos_on;
    int32_t last_qos_us;
    int last_gpu_on;
    uint64_t usage_us;
    int usage_reads;
    int fail_usage;
};

static int32_t fake_uclamp(void *ctx, const char *path, const char *value) {
    struct fake_hw *hw = ctx;
    ++hw->uclamp_calls;
    if (hw->fail_uclamp_nonidle && strcmp(value, "0"))
        return -1;
    if (!strcmp(path, "/sys/fs/cgroup/ui/cpu.uclamp.min"))
        hw->last_uclamp[0] = value;
    else if (!strcmp(path, "/sys/fs/cgroup/fg/cpu.uclamp.min"))
        hw->last_uclamp[1] = value;
    else {
        assert(!strcmp(path, "/sys/fs/cgroup/apps/cpu.uclamp.min"));
        hw->last_uclamp[2] = value;
    }
    return 0;
}

static int32_t fake_qos(void *ctx, int32_t enable, int32_t latency_us) {
    struct fake_hw *hw = ctx;
    ++hw->qos_calls;
    if (enable && hw->fail_qos)
        return -1;
    hw->last_qos_on = enable;
    hw->last_qos_us = latency_us;
    return 0;
}

static int32_t fake_gpu(void *ctx, int32_t enable) {
    struct fake_hw *hw = ctx;
    ++hw->gpu_calls;
    if (enable && hw->fail_gpu_enable)
        return -1;
    if (!enable && hw->fail_gpu_disable_once) {
        hw->fail_gpu_disable_once = 0;
        return -1;
    }
    hw->last_gpu_on = enable;
    return 0;
}

static int32_t fake_usage(void *ctx, uint64_t *out) {
    struct fake_hw *hw = ctx;
    ++hw->usage_reads;
    if (hw->fail_usage)
        return 0;
    *out = hw->usage_us;
    return 1;
}

static int32_t missing_fg(const char *path) {
    return strcmp(path, "/sys/fs/cgroup/fg/cpu.uclamp.min") != 0;
}

static int32_t read_idle(const char *cpu, uint32_t index, char *name, char *latency, size_t size) {
    if (strcmp(cpu, "cpu0") || index >= 2)
        return 0;
    snprintf(name, size, "%s", index ? "retention extra" : "WFI\n");
    snprintf(latency, size, "%s", index ? "42\r\n" : "1\t");
    return 1;
}

static void write_file(const char *path, const char *text) {
    FILE *f = fopen(path, "w");
    assert(f);
    assert(fputs(text, f) >= 0);
    assert(fclose(f) == 0);
}

static void read_file_str(const char *path, char *buf, size_t size) {
    FILE *f = fopen(path, "r");
    assert(f);
    size_t n = fread(buf, 1, size - 1, f);
    buf[n] = '\0';
    assert(fclose(f) == 0);
}

int main(void) {
    /* boost_group mapping */
    assert(!strcmp(boost_group("/usr/bin/Xorg"), "ui"));
    assert(!strcmp(boost_group("/usr/bin/mcompositor"), "ui"));
    assert(!strcmp(boost_group("/usr/bin/meegotouchhome"), "ui"));
    assert(!strcmp(boost_group("/usr/bin/sysuid"), "ui"));
    assert(!strcmp(boost_group("/usr/bin/meego-im-uiserver"), "ui"));
    assert(!strcmp(boost_group("/bin/xbridge"), "ui"));
    assert(!strcmp(boost_group("/bin/gles-worker"), "ui"));
    assert(!strcmp(boost_group("/bin/app-gles-hub"), "ui"));
    assert(!strcmp(boost_group("/usr/bin/applauncherd.bin"), "apps"));
    assert(boost_group("/usr/bin/dbus-daemon") == NULL);
    assert(boost_group(NULL) == NULL);

    /* devfreq freq picker (A630 example) */
    const char *a630 = "257000000 342000000 414000000 520000000 596000000 675000000 710000000\n";
    assert(boost_pick_gpu_freq(a630, 710000000UL) == 710000000UL);
    struct gpu_frequencies rates;
    assert(boost_is_gpu("../../5000000.gpu") && !boost_is_gpu("gpu/device"));
    assert(boost_gpu_frequencies(&rates, "257000000\n", a630, "710000000\n"));
    assert(!strcmp(rates.original, "257000000") && !strcmp(rates.boosted, "710000000"));
    assert(!boost_gpu_frequencies(&rates, "bad", a630, "710000000"));
    assert(!boost_gpu_frequencies(&rates, NULL, a630, "710000000"));
    char idle[64];
    assert(boost_format_idle("cpu0", idle, sizeof idle, read_idle) == 18);
    assert(!strcmp(idle, "WFI:1,retention:42"));
    assert(boost_format_idle("cpu4", idle, sizeof idle, read_idle) == 1 && !strcmp(idle, "-"));
    assert(boost_format_idle("cpu0", idle, 15, read_idle) == 18 && !strcmp(idle, "WFI:1,retentio"));
    assert(boost_format_idle("cpu0", NULL, 0, read_idle) == 0);
    assert(boost_pick_gpu_freq("", 710000000UL) == 0);
    assert(boost_parse_cgroup_kind("0::/ui\n") == 1);
    assert(boost_parse_cgroup_kind("0::/apps\n") == 2);
    assert(boost_parse_cgroup_kind("0::/fg\n") == 2);
    assert(boost_parse_cgroup_kind("0::/\n") == 0);
    assert(boost_parse_cgroup_is_apps("0::/apps\n") == 1);
    assert(boost_parse_cgroup_is_apps("0::/fg\n") == 0);
    uint64_t usage = 0;
    assert(boost_parse_cpu_stat_usage("usage_usec 123456\nuser_usec 100\n", &usage) && usage == 123456);

    const char *names[] = {"ui", "fg", "apps"};
    const char *weights[] = {"1000", "1000", "100"};
    for (unsigned i = 0; i < 3; ++i) {
        struct boost_group_config group = boost_group_at(i);
        assert(!strcmp(group.name, names[i]) && !strcmp(group.weight, weights[i]));
    }
    assert(!boost_group_at(3).name && !boost_group_at(UINT32_MAX).weight);
    assert(boost_latency_us() == 200);

    /* Touch down -> INTERACT, no writes without transition */
    struct fake_hw hw = {0};
    struct boost_ops ops = {
        .ctx = &hw, .set_uclamp = fake_uclamp, .set_qos = fake_qos,
        .set_gpu = fake_gpu, .read_apps_usage_us = fake_usage,
    };
    struct boost_state s = {0};
    struct boost_inputs in = {0};

    struct boost_state limited = {0};
    assert(!boost_configure(&limited, 0, missing_fg));
    assert(limited.off == (BOOST_OFF_CGROUP | BOOST_OFF_UCLAMP | BOOST_OFF_GPU));
    struct boost_inputs release = {.has_release = 1, .last_release_ms = 100};
    boost_step(&limited, 100, &release, &ops);
    assert(!hw.usage_reads && !hw.uclamp_calls && !hw.gpu_calls && hw.qos_calls == 1);
    hw = (struct fake_hw){0};
    assert(boost_step(&s, 100, &in, &ops) == 0);
    assert(s.level == BOOST_IDLE && !hw.uclamp_calls && !hw.qos_calls && !hw.gpu_calls);

    in.touching = 1;
    assert(boost_step(&s, 200, &in, &ops) == 0);
    assert(s.level == BOOST_INTERACT && s.uclamp_applied == BOOST_INTERACT);
    assert(!strcmp(hw.last_uclamp[0], "100.00"));
    assert(!strcmp(hw.last_uclamp[1], "100.00"));
    assert(!strcmp(hw.last_uclamp[2], "0"));
    assert(hw.last_qos_on == 1 && hw.last_qos_us == boost_latency_us() && hw.last_gpu_on == 1);
    assert(hw.uclamp_calls == 3 && hw.qos_calls == 1 && hw.gpu_calls == 1);

    /* Staying INTERACT emits no writes */
    assert(boost_step(&s, 300, &in, &ops) == 0);
    assert(hw.uclamp_calls == 3 && hw.qos_calls == 1 && hw.gpu_calls == 1);

    /* A release alone does not boost every background process. */
    in.touching = 0;
    in.has_release = 1;
    in.last_release_ms = 500;
    hw.usage_us = 100000;
    assert(boost_step(&s, 500, &in, &ops) == 600);
    assert(s.level == BOOST_INTERACT && !strcmp(hw.last_uclamp[2], "0"));
    hw.usage_us = 120000;
    assert(boost_step(&s, 600, &in, &ops) == 700);
    assert(s.level == BOOST_LAUNCH && s.uclamp_applied == BOOST_LAUNCH);
    assert(!strcmp(hw.last_uclamp[0], "100.00"));
    assert(!strcmp(hw.last_uclamp[1], "100.00"));
    assert(!strcmp(hw.last_uclamp[2], "60.00"));
    /* UI and foreground keep the same floor across the release. */
    assert(hw.uclamp_calls == 4 && hw.qos_calls == 1 && hw.gpu_calls == 1);

    /* Sample at release+400 sets baseline for the last 100 ms window */
    hw.usage_us = 180000;
    assert(boost_step(&s, 900, &in, &ops) == 1000);
    assert(s.level == BOOST_LAUNCH);

    /* Busy poll at 1000 ms with >=20% CPU over 100 ms (30 ms) keeps LAUNCH alive */
    hw.usage_us = 210000;
    int64_t dl = boost_step(&s, 1000, &in, &ops);
    assert(s.level == BOOST_LAUNCH && dl == 1100);

    /* Elapsed-time normalization: 25 ms over 500 ms (5%) must NOT stay busy */
    hw.usage_us = 235000;
    assert(boost_step(&s, 1500, &in, &ops) == 0);
    assert(!s.apps_busy && s.level == BOOST_IDLE);
    assert(s.uclamp_applied == BOOST_IDLE && !s.qos_applied && !s.gpu_applied);

    /* Elapsed-time normalization: 100 ms over 500 ms (20%) IS busy */
    hw.usage_us = 335000;
    dl = boost_step(&s, 2000, &in, &ops);
    assert(s.apps_busy && s.level == BOOST_LAUNCH && dl == 2100);

    /* At 4500 cap expires -> falls to IDLE */
    assert(boost_step(&s, 4500, &in, &ops) == 0);
    assert(s.level == BOOST_IDLE);
    assert(!strcmp(hw.last_uclamp[0], "0"));
    assert(!strcmp(hw.last_uclamp[1], "0"));
    assert(!strcmp(hw.last_uclamp[2], "0"));
    assert(hw.last_qos_on == 0 && hw.last_gpu_on == 0);

    /* Partial uclamp failure during INTERACT -> LAUNCH rolls back to IDLE immediately */
    s = (struct boost_state){0};
    hw = (struct fake_hw){0};
    in = (struct boost_inputs){.touching = 1};
    boost_step(&s, 100, &in, &ops);
    assert(s.uclamp_applied == BOOST_INTERACT && !strcmp(hw.last_uclamp[0], "100.00"));
    hw.fail_uclamp_nonidle = 1;
    in.touching = 0;
    in.has_release = 1;
    in.last_release_ms = 200;
    boost_step(&s, 200, &in, &ops);
    hw.usage_us = 20000;
    boost_step(&s, 300, &in, &ops);
    assert(s.off == BOOST_OFF_UCLAMP && s.errors == 1);
    assert(s.uclamp_applied == BOOST_IDLE && !strcmp(hw.last_uclamp[0], "0"));
    assert(!strcmp(hw.last_uclamp[1], "0") && !strcmp(hw.last_uclamp[2], "0"));

    /* Failed GPU disable at IDLE keeps gpu_applied=-1 and is retried by boost_restore_idle */
    s = (struct boost_state){0};
    hw = (struct fake_hw){.fail_gpu_disable_once = 1};
    in = (struct boost_inputs){.touching = 1};
    boost_step(&s, 100, &in, &ops);
    assert(s.gpu_applied == 1 && hw.last_gpu_on == 1);
    in.touching = 0;
    boost_step(&s, 200, &in, &ops);
    assert(s.level == BOOST_IDLE && s.gpu_applied == -1 && s.errors == 1 && hw.last_gpu_on == 1);
    boost_restore_idle(&s, 300, &ops);
    assert(s.gpu_applied == 0 && hw.last_gpu_on == 0);

    /* Frame extension gated by 5 s recency rule */
    in = (struct boost_inputs){.has_release = 1, .last_release_ms = 1000,
                               .has_frame = 1, .last_frame_ms = 5950};
    s = (struct boost_state){0};
    hw = (struct fake_hw){0};
    dl = boost_step(&s, 5980, &in, &ops);
    assert(s.level == BOOST_INTERACT && dl == 6000);
    assert(boost_step(&s, 6000, &in, &ops) == 0);
    assert(s.level == BOOST_IDLE);

    /* Read failure during busy sampling must reset baseline so steady 12% CPU
     * cannot look like >=20% on the following successful read. */
    s = (struct boost_state){0};
    hw = (struct fake_hw){.usage_us = 0};
    in = (struct boost_inputs){.has_release = 1, .last_release_ms = 0};
    boost_step(&s, 100, &in, &ops);
    assert(!s.apps_busy && s.busy_primed && s.errors == 0);
    hw.fail_usage = 1;
    hw.usage_us = 12000;
    boost_step(&s, 200, &in, &ops);
    assert(!s.apps_busy && !s.busy_primed && s.errors == 1);
    hw.fail_usage = 0;
    hw.usage_us = 36000;
    boost_step(&s, 300, &in, &ops);
    assert(!s.apps_busy && s.busy_primed && s.errors == 1);
    hw.usage_us = 48000;
    boost_step(&s, 400, &in, &ops);
    assert(!s.apps_busy && s.errors == 1);
    assert(boost_step(&s, 2000, &in, &ops) == 0 && s.level == BOOST_IDLE);

    /* Failure to enable GPU disables ONLY GPU */
    s = (struct boost_state){0};
    hw = (struct fake_hw){.fail_gpu_enable = 1};
    in = (struct boost_inputs){.touching = 1};
    boost_step(&s, 100, &in, &ops);
    assert(s.off == BOOST_OFF_GPU && s.errors == 1);
    assert(s.qos_applied == 1 && s.uclamp_applied == BOOST_INTERACT);
    in.touching = 0;
    boost_step(&s, 200, &in, &ops);
    assert(s.qos_applied == 0 && s.uclamp_applied == BOOST_IDLE && s.gpu_applied == 0);

    /* Promotion / demotion against a fake cgroup tree */
    char tmpl[] = "/tmp/fajita-boost-XXXXXX";
    char *root = mkdtemp(tmpl);
    assert(root);
    char p[256], buf[128];
    snprintf(p, sizeof p, "%s/fg", root); assert(mkdir(p, 0755) == 0);
    snprintf(p, sizeof p, "%s/apps", root); assert(mkdir(p, 0755) == 0);
    snprintf(p, sizeof p, "%s/proc", root); assert(mkdir(p, 0755) == 0);
    snprintf(p, sizeof p, "%s/proc/200", root); assert(mkdir(p, 0755) == 0);
    snprintf(p, sizeof p, "%s/proc/200/cgroup", root); write_file(p, "0::/apps\n");
    snprintf(p, sizeof p, "%s/fg/cgroup.procs", root); write_file(p, "100\n");
    snprintf(p, sizeof p, "%s/apps/cgroup.procs", root); write_file(p, "");
    char proc_dir[256];
    snprintf(proc_dir, sizeof proc_dir, "%s/proc", root);
    s = (struct boost_state){0};
    assert(boost_sys_apply_focus(root, proc_dir, 200, &s) == 1);
    assert(s.promotions == 1 && s.demotions == 1 && s.errors == 0);
    snprintf(p, sizeof p, "%s/fg/cgroup.procs", root);
    read_file_str(p, buf, sizeof buf);
    assert(strstr(buf, "200") != NULL);
    snprintf(p, sizeof p, "%s/apps/cgroup.procs", root);
    read_file_str(p, buf, sizeof buf);
    assert(strstr(buf, "100") != NULL);

    /* Demote all on Home (pid == 0) */
    snprintf(p, sizeof p, "%s/fg/cgroup.procs", root); write_file(p, "200\n");
    snprintf(p, sizeof p, "%s/apps/cgroup.procs", root); write_file(p, "");
    assert(boost_sys_apply_focus(root, proc_dir, 0, &s) == 1);
    assert(s.promotions == 1 && s.demotions == 2 && s.errors == 0);
    read_file_str(p, buf, sizeof buf);
    assert(strstr(buf, "200") != NULL);

    /* Missing fg/cgroup.procs must record an error and request bounded retry. */
    snprintf(p, sizeof p, "%s/fg/cgroup.procs", root); unlink(p);
    struct boost_state rs = {0};
    assert(boost_sys_apply_focus(root, proc_dir, 0, &rs) == 0);
    assert(rs.errors == 1 && rs.demotions == 0);
    assert(boost_sys_apply_focus(root, proc_dir, 200, &rs) == 0);
    /* Both read_fg_procs and move_to_fg hit ENOENT (missing fg/cgroup.procs). */
    assert(rs.errors == 3);
    snprintf(p, sizeof p, "%s/fg/cgroup.procs", root); write_file(p, "100\n");
    snprintf(p, sizeof p, "%s/apps/cgroup.procs", root); write_file(p, "");
    assert(boost_sys_apply_focus(root, proc_dir, 200, &rs) == 1);
    assert(rs.demotions == 1 && rs.promotions == 1 && rs.errors == 3);

    /* Non-existent /proc/<pid>/cgroup (ENOENT) is a clean exit: no error, no retry. */
    struct boost_state gs = {0};
    snprintf(p, sizeof p, "%s/fg/cgroup.procs", root); write_file(p, "100\n");
    assert(boost_sys_apply_focus(root, proc_dir, 999, &gs) == 1);
    assert(gs.demotions == 1 && gs.promotions == 0 && gs.errors == 0);

    /* Unreadable /proc/<pid>/cgroup (EACCES) records an error and stays incomplete. */
    if (geteuid() != 0) {
        struct boost_state es = {0};
        snprintf(p, sizeof p, "%s/fg/cgroup.procs", root); write_file(p, "100\n");
        snprintf(p, sizeof p, "%s/proc/200/cgroup", root);
        assert(chmod(p, 0000) == 0);
        assert(boost_sys_apply_focus(root, proc_dir, 200, &es) == 0);
        assert(es.demotions == 1 && es.promotions == 0 && es.errors == 1);
        assert(chmod(p, 0644) == 0);
        assert(boost_sys_apply_focus(root, proc_dir, 200, &es) == 1);
        assert(es.promotions == 1 && es.errors == 1);
    }

    /* Bounded retry state machine strictly uses injected fake paths (never /sys or /proc). */
    const int32_t max_retries = boost_focus_retries();
    assert(max_retries == 3);
    snprintf(p, sizeof p, "%s/fg/cgroup.procs", root); unlink(p);
    struct boost_sys bsys = {
        .qos_fd = -1,
        .cgroup_ok = 1,
        .cgroup_root = root,
        .proc_root = proc_dir,
    };
    boost_sys_request_focus(&bsys, 0);
    assert(bsys.focus.retries == max_retries);
    int attempts = 0;
    for (int i = 0; i < max_retries + 2; ++i)
        attempts += boost_sys_service_focus(&bsys);
    assert(attempts == max_retries);
    assert(bsys.focus.retries == 0);
    assert(bsys.state.errors == (uint32_t)max_retries);

    /* Recovery on retry #2 clears remaining retries and completes demote + promote. */
    bsys.state = (struct boost_state){0};
    boost_sys_request_focus(&bsys, 200);
    assert(boost_sys_service_focus(&bsys) == 1);
    assert(bsys.focus.retries == max_retries - 1);
    snprintf(p, sizeof p, "%s/fg/cgroup.procs", root); write_file(p, "100\n");
    snprintf(p, sizeof p, "%s/apps/cgroup.procs", root); write_file(p, "");
    assert(boost_sys_service_focus(&bsys) == 1);
    assert(bsys.focus.retries == 0 && bsys.state.demotions == 1 && bsys.state.promotions == 1);
    assert(boost_sys_service_focus(&bsys) == 0);

    /* Cleanup fake tree */
    snprintf(p, sizeof p, "%s/proc/200/cgroup", root); unlink(p);
    snprintf(p, sizeof p, "%s/proc/200", root); rmdir(p);
    snprintf(p, sizeof p, "%s/proc", root); rmdir(p);
    snprintf(p, sizeof p, "%s/fg/cgroup.procs", root); unlink(p);
    snprintf(p, sizeof p, "%s/apps/cgroup.procs", root); unlink(p);
    snprintf(p, sizeof p, "%s/fg", root); rmdir(p);
    snprintf(p, sizeof p, "%s/apps", root); rmdir(p);
    rmdir(root);

    /* Format summary */
    char out[256] = {0};
    int len = boost_format_summary(&s, out, sizeof out);
    assert(len > 0 && (size_t)len < sizeof out);
    assert(strstr(out, "WM boost idle="));

    puts("boost ok");
    return 0;
}
