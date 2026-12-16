// SPDX-License-Identifier: GPL-2.0-only
/* The SSC transport updates a three-axis register. Linux input polling
 * supplies sensorfw's poll attribute, evdev timestamps and ARM32 ABI. */
#include <linux/input.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/uaccess.h>
#include "accel_sample.h"

static DEFINE_MUTEX(lock);
static struct input_dev *accel;
static struct accel_sample latest;
static unsigned int sequence;
static bool claimed, fresh;

static int accel_open(struct inode *inode, struct file *file)
{
	guard(mutex)(&lock);
	if ((file->f_mode & FMODE_READ) || !uid_eq(current_euid(), GLOBAL_ROOT_UID))
		return -EACCES;
	if (claimed)
		return -EBUSY;
	claimed = true;
	return stream_open(inode, file);
}

static ssize_t accel_write(struct file *file, const char __user *buf, size_t len, loff_t *off)
{
	struct accel_sample sample;

	if (len != sizeof(sample))
		return -EINVAL;
	if (copy_from_user(&sample, buf, len))
		return -EFAULT;
	if (!accel_valid(sample.x) || !accel_valid(sample.y) || !accel_valid(sample.z))
		return -EINVAL;
	guard(mutex)(&lock);
	latest = sample;
	sequence = (sequence + 1) & INT_MAX;
	fresh = true;
	return len;
}

static void accel_poll(struct input_dev *dev)
{
	guard(mutex)(&lock);
	if (!fresh)
		return;
	fresh = false;
	input_report_abs(dev, ABS_X, latest.x);
	input_report_abs(dev, ABS_Y, latest.y);
	input_report_abs(dev, ABS_Z, latest.z);
	/* A stationary sensor still produces new measurements. Preserve
	 * SYN_REPORT even when all three rounded values are unchanged. */
	input_report_abs(dev, ABS_MISC, sequence);
	input_sync(dev);
}

static void accel_close(struct input_dev *dev)
{
	/* The poller is stopped and the last reader has gone away. Discard
	 * the input core's duplicate filter state. The PR1.3 adaptor builds
	 * its first vector from EV_ABS events without querying EVIOCGABS. */
	input_abs_set_val(dev, ABS_X, INT_MIN);
	input_abs_set_val(dev, ABS_Y, INT_MIN);
	input_abs_set_val(dev, ABS_Z, INT_MIN);
}

static int accel_release(struct inode *inode, struct file *file)
{
	/* No reconnect or stale samples after loss of the single writer. */
	input_unregister_device(accel);
	accel = NULL;
	return 0;
}

static const struct file_operations accel_ops = {
	.owner = THIS_MODULE,
	.open = accel_open,
	.write = accel_write,
	.release = accel_release,
};

static struct miscdevice transport = {
	.name = "fajita-accel",
	.minor = MISC_DYNAMIC_MINOR,
	.fops = &accel_ops,
	.mode = 0200,
};

static int __init accel_init(void)
{
	int err;

	if (!of_machine_is_compatible("oneplus,fajita"))
		return -ENODEV;
	accel = input_allocate_device();
	if (!accel)
		return -ENOMEM;
	accel->name = ACCEL_NAME;
	accel->id.bustype = BUS_VIRTUAL;
	accel->close = accel_close;
	__set_bit(INPUT_PROP_ACCELEROMETER, accel->propbit);
	input_set_abs_params(accel, ABS_X, -ACCEL_LIMIT, ACCEL_LIMIT, 0, 0);
	input_set_abs_params(accel, ABS_Y, -ACCEL_LIMIT, ACCEL_LIMIT, 0, 0);
	input_set_abs_params(accel, ABS_Z, -ACCEL_LIMIT, ACCEL_LIMIT, 0, 0);
	input_set_abs_params(accel, ABS_MISC, 0, INT_MAX, 0, 0);
	err = input_setup_polling(accel, accel_poll);
	if (err)
		goto fail;
	input_set_min_poll_interval(accel, 1);
	input_set_max_poll_interval(accel, 1000);
	input_set_poll_interval(accel, 100);
	err = input_register_device(accel);
	if (err)
		goto fail;
	err = misc_register(&transport);
	if (err)
		input_unregister_device(accel);
	return err;

fail:
	input_free_device(accel);
	return err;
}

static void __exit accel_exit(void)
{
	misc_deregister(&transport);
	if (accel)
		input_unregister_device(accel);
}

module_init(accel_init);
module_exit(accel_exit);
MODULE_LICENSE("GPL v2");
MODULE_DESCRIPTION("OnePlus 6T SSC accelerometer input for Harmattan");
