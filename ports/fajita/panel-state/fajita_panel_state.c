// SPDX-License-Identifier: GPL-2.0-only
/*
 * Read the state of the already-bound Samsung panel on the OnePlus 6T.
 * The backlight class caches a requested level when the panel driver
 * has no get_brightness() operation. Ask the display itself via DCS.
 * No device binding, userspace commands, mode changes or register writes.
 */
#include <linux/device.h>
#include <linux/errno.h>
#include <linux/init.h>
#include <linux/module.h>
#include <linux/moduleparam.h>
#include <linux/of.h>
#include <linux/sysfs.h>
#include <drm/drm_mipi_dsi.h>
#include <video/mipi_display.h>

#ifdef FAJITA_AMS641RW
#define FAJITA_DISPLAY "samsung,s6e3fc2x01-ams641rw"
#else
#define FAJITA_DISPLAY "samsung,s6e3fc2x01"
#endif

static struct mipi_dsi_device *panel;
static unsigned int reads;

static bool matches_panel(struct mipi_dsi_device *dsi)
{
	return !strcmp(dev_name(&dsi->dev), "ae94000.dsi.0") &&
	       dsi->dev.driver && dsi->attached && !dsi->channel &&
	       dsi->lanes == 4 && dsi->format == MIPI_DSI_FMT_RGB888;
}

static int read_control(struct mipi_dsi_device *dsi)
{
	u8 value = 0;
	ssize_t n = mipi_dsi_dcs_read(dsi, MIPI_DCS_GET_CONTROL_DISPLAY,
				      &value, sizeof(value));

	if (n < 0)
		return n;
	return n == sizeof(value) ? value : -EMSGSIZE;
}

static int read_level(struct mipi_dsi_device *dsi)
{
	u8 data[2] = { 0 };
	ssize_t n = mipi_dsi_dcs_read(dsi, MIPI_DCS_GET_DISPLAY_BRIGHTNESS,
				      data, sizeof(data));

	if (n < 0)
		return n;
	if (n != sizeof(data))
		return -EMSGSIZE;
	return (data[0] << 8) | data[1];
}

/* Module parameter reads are serialized. Only root can sample, at most
 * 32 times in a RAM session. Preserve per-command errors as negative errno. */
static int get_status(char *buf, const struct kernel_param *kp)
{
	struct mipi_dsi_device *dsi = panel;
	int rc, control = -ENODATA, level = -ENODATA;
	u8 mode = 0;

	if (!dsi)
		return -ENODEV;
	if (reads >= 32)
		return -EOVERFLOW;
	reads++;
	device_lock(&dsi->dev);
	if (!matches_panel(dsi)) {
		device_unlock(&dsi->dev);
		return -ENODEV;
	}
	rc = mipi_dsi_dcs_get_power_mode(dsi, &mode);
	if (!rc) {
		control = read_control(dsi);
		level = read_level(dsi);
	}
	device_unlock(&dsi->dev);
	return sysfs_emit(buf, "seq=%u mode=%d control=%d level=%d\n",
			  reads, rc < 0 ? rc : (int)mode, control, level);
}

static const struct kernel_param_ops status_ops = {
	.get = get_status,
};
module_param_cb(status, &status_ops, NULL, 0400);
MODULE_PARM_DESC(status, "Read-only DCS power mode, display control and brightness");

static int __init fajita_state_init(void)
{
	struct mipi_dsi_device *dsi;
	struct device_node *np;
	bool valid;

	if (!of_machine_is_compatible("oneplus,fajita"))
		return -ENODEV;
	np = of_find_compatible_node(NULL, NULL, FAJITA_DISPLAY);
	if (!np)
		return -ENODEV;
	dsi = of_device_is_available(np) ? of_find_mipi_dsi_device_by_node(np) : NULL;
	of_node_put(np);
	if (!dsi)
		return -ENODEV;
	device_lock(&dsi->dev);
	valid = matches_panel(dsi);
	device_unlock(&dsi->dev);
	if (!valid) {
		put_device(&dsi->dev);
		return -ENODEV;
	}
	panel = dsi;
	return 0;
}

static void __exit fajita_state_exit(void)
{
	put_device(&panel->dev);
}

module_init(fajita_state_init);
module_exit(fajita_state_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Read-only OnePlus 6T DSI display state");
