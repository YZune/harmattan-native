/* SPDX-License-Identifier: GPL-2.0-only */
/* The DSI device, regulator handles, reset line, backlight and drm_panel
 * belong to the bound driver. A version can use them only in these calls. */
#include <linux/module.h>
#include <linux/backlight.h>
#include <drm/drm_panel.h>

struct fajita_version {
	struct module *owner;
	const struct drm_panel_funcs *panel;
	const struct backlight_ops *light;
	unsigned int id;
};

int fajita_offer(const struct fajita_version *v);
void fajita_withdraw(const struct fajita_version *v);
