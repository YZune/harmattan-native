// SPDX-License-Identifier: GPL-2.0-only
/* A single same-level transfer on the awake 6T panel. The paired diagnostic
 * owns the module reference and preserves the DSI flags and panel lifetime. */
#include <linux/module.h>
#include <linux/of.h>
#include <linux/sysfs.h>
#include <linux/timekeeping.h>
#include <drm/drm_mipi_dsi.h>
#include <video/mipi_display.h>

static DEFINE_MUTEX(sample_lock);
static u64 written_us;
static unsigned int reads, calls;
static int status;

/* Only this function body is a live edit. Check both bytes before I/O. */
static noinline void encode_level(volatile u8 *out, u16 level)
{
	out[0] = level >> 8;
	out[1] = level & 255;
}

int fajita_trial_write(struct mipi_dsi_device *dsi, u16 level);
int fajita_trial_write(struct mipi_dsi_device *dsi, u16 level)
{
	__be16 data = 0;
	u8 *bytes = (u8 *)&data;
	ssize_t n;
	int err;

	if (!dsi || !dsi->attached || dsi->channel || dsi->lanes != 4 ||
	    dsi->format != MIPI_DSI_FMT_RGB888 || dsi->mode_flags & MIPI_DSI_MODE_LPM ||
	    strcmp(dev_name(&dsi->dev), "ae94000.dsi.0") || level != 384)
		return -EINVAL;

	mutex_lock(&sample_lock);
	if (calls) {
		mutex_unlock(&sample_lock);
		return -EBUSY;
	}
	encode_level(bytes, level);
	err = -EINVAL;
	if (bytes[0] == 1 && bytes[1] == 128) {
		n = mipi_dsi_dcs_write(dsi, MIPI_DCS_SET_DISPLAY_BRIGHTNESS,
				       bytes, sizeof(data));
		err = n < 0 ? (int)n : 0;
	}
	written_us = ktime_get_ns() / 1000;
	status = err;
	calls++;
	mutex_unlock(&sample_lock);
	return err;
}
EXPORT_SYMBOL_GPL(fajita_trial_write);

static int sample(char *buf, const struct kernel_param *kp)
{
	int size;

	mutex_lock(&sample_lock);
	if (reads >= 2) {
		mutex_unlock(&sample_lock);
		return -EOVERFLOW;
	}
	size = sysfs_emit(buf, "backlight seq=%u us=%llu calls=%u at=%llu level=%u status=%d\n",
			  ++reads, ktime_get_ns() / 1000, calls, written_us, calls ? 384 : 0, status);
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
MODULE_DESCRIPTION("OnePlus 6T verified current-level backlight revision");
