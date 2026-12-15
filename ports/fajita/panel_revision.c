/* SPDX-License-Identifier: GPL-2.0-only */
/* No device registration. The real callbacks and the helpers they call
 * are compiled together from the developer's reviewed driver.c. */
#include "panel_version.h"
#include "panel_context.h"
extern const struct drm_panel_funcs samsung_s6e3fc2x01_panel_funcs;
extern const struct backlight_ops s6e3fc2x01_panel_bl_ops;
#include <linux/timekeeping.h>

static DEFINE_MUTEX(evidence_lock);
static u64 first_us, last_us, client_us, middle_us;
static unsigned int writes, errors, from_client, last_level;

static int measured_light(struct backlight_device *bl)
{
	int ret = s6e3fc2x01_panel_bl_ops.update_status(bl);

	mutex_lock(&evidence_lock);
	last_us = ktime_get_ns() / 1000;
	if (!writes++)
		first_us = last_us;
	if (current->pid != 1) {
		if (!from_client++)
			client_us = last_us;
		else if (!middle_us && last_us - client_us >= 250000)
			middle_us = last_us;
	}
	errors += ret != 0;
	last_level = backlight_get_brightness(bl);
	mutex_unlock(&evidence_lock);
	return ret;
}

static int evidence(char *buf, const struct kernel_param *kp)
{
	int n;

	mutex_lock(&evidence_lock);
	n = sysfs_emit(buf, "%u,%llu,%llu,%u,%u,%u,%u,%llu\n", PANEL_REVISION,
		       first_us, last_us, writes, from_client, errors, last_level, middle_us);
	mutex_unlock(&evidence_lock);
	return n;
}

static const struct kernel_param_ops read_ops = { .get = evidence };
module_param_cb(evidence, &read_ops, NULL, 0400);

static const struct backlight_ops revision_light = {
	.update_status = measured_light,
};

static const struct fajita_version revision = {
	.id = PANEL_REVISION,
	.owner = THIS_MODULE,
	.panel = &samsung_s6e3fc2x01_panel_funcs,
	.light = &revision_light,
};

static int __init offer(void)
{
	return fajita_offer(&revision);
}

static void __exit withdraw(void)
{
	fajita_withdraw(&revision);
}

module_init(offer);
module_exit(withdraw);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("One reviewed synchronous 6T panel revision");
