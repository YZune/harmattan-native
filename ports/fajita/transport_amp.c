// SPDX-License-Identifier: GPL-2.0-only
/* Read the same uncached revision word as the TFA9894 codec probe.
 * Keep the existing ASoC codec and its firmware attached. */
#include <linux/i2c.h>
#include <linux/of.h>
#include <linux/regmap.h>

#define FAJITA_STATUS_CLIENT

static int tfa9894_revision(struct regmap *map, unsigned int *revision)
{
	return regmap_read(map, 0x03, revision);
}

static int match_amp(struct device *dev, const void *data)
{
	struct i2c_client *client = i2c_verify_client(dev);

	return client && client->addr == 0x34 &&
		of_device_is_compatible(dev->of_node, "nxp,tfa9894");
}

static int __init amp_status_init(void)
{
	struct device *dev = bus_find_device(&i2c_bus_type, NULL, NULL, match_amp);

	if (!dev)
		return -ENODEV;
	bound_client = i2c_verify_client(dev);
	return 0;
}

static void __exit amp_status_exit(void)
{
	put_device(&bound_client->dev);
}

module_init(amp_status_init);
module_exit(amp_status_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Paired 6T speaker status reader");
