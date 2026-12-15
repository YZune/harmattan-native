/* SPDX-License-Identifier: GPL-2.0-only */
/* Included only by the independently pinned AMS641RW diagnostic build.
 * Acquire the provider for one synchronous transfer. No stored callbacks. */
#include <linux/timekeeping.h>

extern int fajita_trial_write(struct mipi_dsi_device *dsi, u16 level);

static DEFINE_MUTEX(route_lock);
static u64 normal_us;
static unsigned int normal_level, trials, failed;

static int route_status(char *buf, const struct kernel_param *kp)
{
	int size;

	mutex_lock(&route_lock);
	size = sysfs_emit(buf, "trials=%u failed=%u normal_us=%llu level=%u\n",
			  trials, failed, normal_us, normal_level);
	mutex_unlock(&route_lock);
	return size;
}

static const struct kernel_param_ops route_ops = { .get = route_status };
module_param_cb(route, &route_ops, NULL, 0400);

static int trial_brightness(struct mipi_dsi_device *dsi, u16 level)
{
	typeof(&fajita_trial_write) send = NULL;
	int err;

	/* Only the two existing wake requests may use the trial path. */
	mutex_lock(&route_lock);
	if ((!trials && level == 480) || (trials == 1 && level == 512))
		send = symbol_get(fajita_trial_write);
	if (send) {
		err = send(dsi, level);
		symbol_put(fajita_trial_write);
		trials++;
	} else {
		err = mipi_dsi_dcs_set_display_brightness_large(dsi, level);
		normal_us = ktime_get_ns() / 1000;
		normal_level = level;
	}
	if (err)
		failed++;
	mutex_unlock(&route_lock);
	return err;
}
