/* SPDX-License-Identifier: GPL-2.0-only */
/* Only the synchronous bus read moves. Probe, removal, writes and the
 * caller's private objects stay in the bound transport. */
#include "transport_version.h"
#include <linux/timekeeping.h>

static const struct fajita_reader original_reader = { .read = original_read };
static const struct fajita_reader *readers[9] = { &original_reader };
static DEFINE_MUTEX(reader_lock);
static struct i2c_client *bound_client;
static unsigned int active_id, generation, transfers, faults;
static u64 since, last_read;

int fajita_publish_reader(const struct fajita_reader *v)
{
	int rc = -EBUSY;

	if (!v || !v->owner || !v->read || !v->id || v->id >= ARRAY_SIZE(readers))
		return -EINVAL;
	mutex_lock(&reader_lock);
	if (!readers[v->id]) {
		readers[v->id] = v;
		rc = 0;
	}
	mutex_unlock(&reader_lock);
	return rc;
}
EXPORT_SYMBOL_GPL(fajita_publish_reader);

void fajita_remove_reader(const struct fajita_reader *v)
{
	mutex_lock(&reader_lock);
	if (v->id < ARRAY_SIZE(readers) && readers[v->id] == v && active_id != v->id)
		readers[v->id] = NULL;
	mutex_unlock(&reader_lock);
}
EXPORT_SYMBOL_GPL(fajita_remove_reader);

/* Called by the original transport operation, including hardware IRQ
 * threads. These I2C drivers already require a sleepable context. */
static void reader_done(int failed)
{
	last_read = ktime_get_ns() / 1000;
	if (!since)
		since = last_read;
	transfers++;
	faults += failed;
	mutex_unlock(&reader_lock);
}

#include "transport_read.h"

#ifndef FAJITA_STATUS_CLIENT
static void forget_client(void *data)
{
	mutex_lock(&reader_lock);
	if (data == bound_client)
		bound_client = NULL;
	mutex_unlock(&reader_lock);
}

static int remember_client(struct i2c_client *client)
{
	int rc = -EBUSY;

	mutex_lock(&reader_lock);
	if (!bound_client) {
		bound_client = client;
		rc = 0;
	}
	mutex_unlock(&reader_lock);
	if (rc)
		return rc;
	return devm_add_action_or_reset(&client->dev, forget_client, client);
}

#endif

static int select_reader(const char *value, const struct kernel_param *kp)
{
	struct module *old;
	unsigned int id;
	int rc = -EBUSY;

	if (current->pid != 1 || kstrtouint(value, 10, &id) || id >= ARRAY_SIZE(readers))
		return -EINVAL;
	mutex_lock(&reader_lock);
	if (bound_client && active_id != id && generation < 10 && readers[id] &&
	    (!id || try_module_get(readers[id]->owner))) {
		old = readers[active_id]->owner;
		active_id = id;
		generation++;
		since = ktime_get_ns() / 1000;
		last_read = 0;
		transfers = 0;
		if (old)
			module_put(old);
		rc = 0;
	}
	mutex_unlock(&reader_lock);
	return rc;
}

static int sample_reader(char *buf, const struct kernel_param *kp)
{
	struct i2c_client *client;
	int rc = -ENODEV;
	unsigned int before, id;

	if (current->pid != 1)
		return -EPERM;
	mutex_lock(&reader_lock);
	client = bound_client;
	if (client)
		get_device(&client->dev);
	before = transfers;
	id = active_id;
	mutex_unlock(&reader_lock);
	if (!client)
		return rc;
	if (device_trylock(&client->dev)) {
		if (device_is_bound(&client->dev) && check_device(client)) {
			mutex_lock(&reader_lock);
			if (id == active_id && bound_client == client && transfers > before)
				rc = sysfs_emit(buf, "%u,%u,%llu,%llu,%u,%u\n",
						id, generation, since, last_read, transfers, faults);
			mutex_unlock(&reader_lock);
		}
		device_unlock(&client->dev);
	}
	put_device(&client->dev);
	return rc;
}

static const struct kernel_param_ops write_reader = { .set = select_reader };
static const struct kernel_param_ops read_sample = { .get = sample_reader };
module_param_cb(select, &write_reader, NULL, 0200);
module_param_cb(sample, &read_sample, NULL, 0400);
