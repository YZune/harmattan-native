// SPDX-License-Identifier: GPL-2.0-only
/* A single AMS641RW backlight transfer. No bus registration, clock,
 * supply, reset or mode changes. The bound driver still owns link flags. */
#include <linux/module.h>
#include <linux/of.h>
#include <linux/sysfs.h>
#include <linux/timekeeping.h>
#include <drm/drm_mipi_dsi.h>
#include <video/mipi_display.h>

#ifdef FAJITA_PACKET
#define METHOD "packet"
#else
#define METHOD "helper"
#endif

static DEFINE_MUTEX(sample_lock);
static u64 written_us;
static unsigned int reads, calls, target;
static int status;

int fajita_trial_write(struct mipi_dsi_device *dsi, u16 level);
int fajita_trial_write(struct mipi_dsi_device *dsi, u16 level)
{
	int err;

	if (!dsi || !dsi->attached || dsi->channel || dsi->lanes != 4 ||
	    dsi->format != MIPI_DSI_FMT_RGB888 || dsi->mode_flags & MIPI_DSI_MODE_LPM ||
	    strcmp(dev_name(&dsi->dev), "ae94000.dsi.0") ||
	    (level != 480 && level != 512))
		return -EINVAL;

	mutex_lock(&sample_lock);
#ifdef FAJITA_PACKET
	/* Same DCS command and big-endian payload as the kernel helper. */
	__be16 payload = cpu_to_be16(level);
	ssize_t n = mipi_dsi_dcs_write(dsi, MIPI_DCS_SET_DISPLAY_BRIGHTNESS,
				       &payload, sizeof(payload));

	err = n < 0 ? (int)n : 0;
#else
	err = mipi_dsi_dcs_set_display_brightness_large(dsi, level);
#endif
	written_us = ktime_get_ns() / 1000;
	target = level;
	status = err;
	calls++;
	mutex_unlock(&sample_lock);
	return err;
}
EXPORT_SYMBOL_GPL(fajita_trial_write);

static int sample(char *buf, const struct kernel_param *kp)
{
	int size;

	if (reads >= 2)
		return -EOVERFLOW;
	mutex_lock(&sample_lock);
	size = sysfs_emit(buf, METHOD " seq=%u us=%llu calls=%u at=%llu level=%u status=%d\n",
			  ++reads, ktime_get_ns() / 1000, calls, written_us, target, status);
	mutex_unlock(&sample_lock);
	return size;
}

static const struct kernel_param_ops ops = { .get = sample };
module_param_cb(sample, &ops, NULL, 0400);

static int __init trial_init(void)
{
	return of_machine_is_compatible("oneplus,fajita") ? 0 : -ENODEV;
}

static void __exit trial_exit(void)
{
}

module_init(trial_init);
module_exit(trial_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("OnePlus 6T single backlight transfer for a paired RAM replay");
