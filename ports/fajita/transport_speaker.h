/* SPDX-License-Identifier: GPL-2.0-only */
/* sample_reader holds the device lock. Obtain its public regmap on every
 * call. No codec-private objects, additional I2C client, or re-probe. */
static bool check_device(struct i2c_client *client)
{
	struct device *dev = &client->dev;
	struct regmap *map = dev_get_regmap(dev, NULL);
	unsigned int revision = 0;
	bool ok;

	if (!map || strcmp(dev_driver_string(dev), "tfa98xx"))
		return false;
	mutex_lock(&reader_lock);
	ok = !readers[active_id]->read(map, &revision) &&
		revision <= U16_MAX && (revision & 0xff) == 0x94;
	reader_done(!ok);
	return ok;
}
