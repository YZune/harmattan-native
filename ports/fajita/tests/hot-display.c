/* Exercise the real trial dispatch and payload with a fake DSI device.
 * The two compilation units are included together only for this host test. */
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
#include <arpa/inet.h>

typedef unsigned short u16, __be16;
typedef unsigned long long u64;
struct mipi_dsi_device {
    int attached, channel, lanes, format, mode_flags;
    const char *dev;
};
struct kernel_param { int dummy; };
struct kernel_param_ops { int (*get)(char *, const struct kernel_param *); };
#define DEFINE_MUTEX(x) int x
#define mutex_lock(p) do { assert(!*(p)); ++*(p); } while (0)
#define mutex_unlock(p) do { assert(*(p) == 1); --*(p); } while (0)
#define dev_name(p) (*(p))
#define __init
#define __exit
#define MODULE_LICENSE(s)
#define MODULE_DESCRIPTION(s)
#define EXPORT_SYMBOL_GPL(x)
#define module_init(x)
#define module_exit(x)
#define module_param_cb(a, b, c, d)
#define MIPI_DSI_FMT_RGB888 0
#define MIPI_DSI_MODE_LPM 2
#define MIPI_DCS_SET_DISPLAY_BRIGHTNESS 0x51
#define cpu_to_be16(x) htons(x)
#define sysfs_emit(buf, ...) snprintf(buf, 128, __VA_ARGS__)

static int present, refs, error, writes, last;
static u64 now;
static u64 ktime_get_ns(void) { return now += 1000; }
static int of_machine_is_compatible(const char *s) { return !strcmp(s, "oneplus,fajita"); }
#define symbol_get(x) (present ? (++refs, x) : NULL)
#define symbol_put(x) do { assert(refs == 1); --refs; } while (0)

static int mipi_dsi_dcs_set_display_brightness_large(struct mipi_dsi_device *dsi, u16 level) {
    (void)dsi;
    writes++;
    last = level;
    return error;
}
#if defined(FAJITA_PACKET) || defined(FAJITA_BACKLIGHT)
static ssize_t mipi_dsi_dcs_write(struct mipi_dsi_device *dsi, int cmd, const void *p, size_t n) {
    const unsigned char *bytes = p;
    assert(cmd == 0x51 && n == 2 && refs == 1);
    int rc = mipi_dsi_dcs_set_display_brightness_large(dsi, bytes[0]*256+bytes[1]);
    return rc ? rc : 3;
}
#endif
#ifdef FAJITA_BACKLIGHT
typedef unsigned char u8;
#define noinline __attribute__((noinline))
static struct task { int pid; } task, *current = &task;
#include "../live-display/fajita_trial.c"
#include "route.h"

int main(void) {
    struct mipi_dsi_device panel = {.attached=1, .lanes=4, .dev="ae94000.dsi.0"};
    char buf[128];
    assert(!trial_init());
    present = 1;
    assert(!trial_brightness(&panel, 384) && !calls && !refs);
    task.pid = 1;
    assert(!trial_brightness(&panel, 480) && !calls && !refs);
    assert(fajita_trial_write(&panel, 512) == -EINVAL && writes == 2);
    assert(ops.get(buf, NULL) > 0 && strstr(buf, "calls=0"));
    assert(!trial_brightness(&panel, 384) && calls == 1 && last == 384 && !refs);
    assert(ops.get(buf, NULL) > 0 && strstr(buf, "level=384 status=0"));
    assert(ops.get(buf, NULL) == -EOVERFLOW);
    assert(trial_brightness(&panel, 384) == -EBUSY && writes == 3 && !refs);
    assert(route_ops.get(buf, NULL) > 0 && strstr(buf, "trials=2 failed=1"));
    assert(!trial_brightness(&panel, 384) && writes == 4 && calls == 1);
    trial_exit();
    return 0;
}
#else
#include "../hot-display/fajita_trial.c"
#include "../hot-display/route.h"
#include "../hot_display_check.h"

int main(void) {
    struct mipi_dsi_device panel = {.attached=1, .lanes=4, .dev="ae94000.dsi.0"};
    char buf[128];
    const char *first = "seq=3 mode=159 control=32 level=480\n";
    const char *second = "seq=4 mode=159 control=32 level=512\n";
    assert(trial_transfer("packet seq=2 us=3 calls=1 at=1 level=512 status=0", 2, second));
    assert(!trial_transfer("packet seq=2 us=3 calls=1 at=1 level=512 status=-5", 2, second));
    assert(trial_restored("trials=2 failed=0 normal_us=12 level=384"));
    assert(!trial_restored("trials=2 failed=0 normal_us=12 level=512"));
    assert(!trial_init());
    assert(!trial_brightness(&panel, 512) && !calls && writes == 1 && last == 512);
    present = 1;
    assert(ops.get(buf, NULL) > 0 && strstr(buf, "calls=0"));
    buf[strcspn(buf, "\n")] = 0;
    assert(trial_transfer(buf, 0, NULL) && !trial_transfer(buf, 1, first));
    assert(!trial_brightness(&panel, 480) && last == 480 && calls == 1 && !refs);
    assert(ops.get(buf, NULL) > 0 && strstr(buf, "level=480 status=0"));
    buf[strcspn(buf, "\n")] = 0;
    assert(trial_transfer(buf, 1, first) && !trial_transfer(buf, 1, second));
    assert(!trial_transfer(buf, 1, "unavailable\n"));
    assert(!trial_transfer(buf, 1, "seq=3 mode=159 control=-22 level=480\n"));
    assert(!trial_transfer(buf, 1, "seq=3 mode=0 control=32 level=480\n"));
    assert(!trial_transfer(buf, 1, "seq=3 mode=159 control=32 level=480"));
    assert(ops.get(buf, NULL) == -EOVERFLOW);
    panel.mode_flags = MIPI_DSI_MODE_LPM;
    assert(fajita_trial_write(&panel, 512) == -EINVAL && writes == 2);
    panel.mode_flags = 0;
    assert(fajita_trial_write(&panel, 384) == -EINVAL && writes == 2);
    error = -EIO;
    assert(trial_brightness(&panel, 512) == -EIO && !refs && calls == 2);
    assert(writes == 3 && last == 512 && failed == 1);
    error = 0;
    assert(!trial_brightness(&panel, 480) && calls == 2 && !refs);
    present = 0;
    assert(!trial_brightness(&panel, 384) && last == 384 && writes == 5);
    assert(route_ops.get(buf, NULL) > 0 && strstr(buf, "trials=2 failed=1") && strstr(buf, "level=384"));
    assert(!trial_restored(buf));
    trial_exit();
    return 0;
}
#endif
