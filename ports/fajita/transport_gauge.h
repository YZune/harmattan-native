/* SPDX-License-Identifier: GPL-2.0-only */
/* The bq27411 uses the bq27421 register table. Only the two-byte
 * FullChargeCapacity query participates. Preserve the power guard inputs. */
#define FAJITA_FCC 0x0e

static int bq27xxx_battery_i2c_read(struct bq27xxx_device_info *di, u8 reg,
				    bool single)
{
	int rc;

	if (di->chip != BQ27411 || single || reg != FAJITA_FCC)
		return original_read(di, reg, single);

	mutex_lock(&reader_lock);
	rc = readers[active_id]->read(di, reg, single);
	reader_done(rc <= 0 || rc >= U16_MAX);
	return rc;
}

static bool check_device(struct i2c_client *client)
{
	struct bq27xxx_device_info *di = i2c_get_clientdata(client);
	int rc = -ENODEV;

	if (!di || di->dev != &client->dev || di->chip != BQ27411 ||
	    di->bus.read != bq27xxx_battery_i2c_read)
		return false;
	mutex_lock(&di->lock);
	if (!di->removed)
		rc = di->bus.read(di, FAJITA_FCC, false);
	mutex_unlock(&di->lock);
	return rc > 0 && rc < U16_MAX;
}
