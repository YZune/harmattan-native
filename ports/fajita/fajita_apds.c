// SPDX-License-Identifier: GPL-2.0-only
/* Present the RM-696 read/poll interface over the SDM845 SSC transport.
 * Each open sees its own initial sample and pending channel flags. */
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/poll.h>
#include <linux/slab.h>
#include <linux/uaccess.h>
#include "apds_sample.h"

static DEFINE_MUTEX(lock);
static DECLARE_WAIT_QUEUE_HEAD(samples);
static struct apds_state state;
static bool connected, stopped;

static int apds_open(struct inode *inode, struct file *f)
{
	if (f->f_mode & FMODE_WRITE) {
		if ((f->f_mode & FMODE_READ) || !uid_eq(current_euid(), GLOBAL_ROOT_UID))
			return -EACCES;
		guard(mutex)(&lock);
		if (connected || stopped)
			return -EBUSY;
		connected = true;
	} else {
		f->private_data = kzalloc(sizeof(struct apds_cursor), GFP_KERNEL);
		if (!f->private_data)
			return -ENOMEM;
	}
	return stream_open(inode, f);
}

static int apds_release(struct inode *inode, struct file *f)
{
	if (f->f_mode & FMODE_WRITE) {
		mutex_lock(&lock);
		stopped = true;
		mutex_unlock(&lock);
		wake_up_interruptible(&samples);
	} else {
		kfree(f->private_data);
	}
	return 0;
}

static ssize_t apds_write(struct file *f, const char __user *buf, size_t len, loff_t *off)
{
	struct ssc_event event;
	int ok;

	if (len != sizeof(event))
		return -EINVAL;
	if (copy_from_user(&event, buf, sizeof(event)))
		return -EFAULT;
	mutex_lock(&lock);
	ok = apds_update(&state, event);
	mutex_unlock(&lock);
	if (!ok)
		return -EINVAL;
	wake_up_interruptible(&samples);
	return sizeof(event);
}

static __poll_t apds_ready(struct file *f)
{
	guard(mutex)(&lock);
	if (stopped)
		return EPOLLERR | EPOLLHUP;
	return apds_pending(&state, f->private_data) ? EPOLLIN | EPOLLRDNORM : 0;
}

static __poll_t apds_poll(struct file *f, poll_table *wait)
{
	if (f->f_mode & FMODE_WRITE)
		return EPOLLOUT | EPOLLWRNORM;
	poll_wait(f, &samples, wait);
	return apds_ready(f);
}

static ssize_t apds_read(struct file *f, char __user *buf, size_t len, loff_t *off)
{
	struct apds_cursor *cursor = f->private_data;
	struct apds_sample sample;
	int ret;

	if (len < sizeof(sample))
		return -EINVAL;
	for (;;) {
		mutex_lock(&lock);
		if (stopped) {
			mutex_unlock(&lock);
			return -ENODEV;
		}
		sample = state.latest;
		sample.status = apds_pending(&state, cursor);
		if (sample.status)
			break;
		mutex_unlock(&lock);
		if (f->f_flags & O_NONBLOCK)
			return -EAGAIN;
		ret = wait_event_interruptible(samples, apds_ready(f));
		if (ret)
			return ret;
	}
	ret = -EFAULT;
	if (!copy_to_user(buf, &sample, sizeof(sample))) {
		cursor->light_seq = state.light_seq;
		cursor->prox_seq = state.prox_seq;
		ret = sizeof(sample);
	}
	mutex_unlock(&lock);
	return ret;
}

static const struct file_operations apds_ops = {
	.owner = THIS_MODULE,
	.open = apds_open,
	.release = apds_release,
	.read = apds_read,
	.write = apds_write,
	.poll = apds_poll,
};

static struct miscdevice apds = {
	.name = "apds990x0",
	.minor = MISC_DYNAMIC_MINOR,
	.fops = &apds_ops,
	.mode = 0600,
};

static int __init apds_init(void)
{
	if (!of_machine_is_compatible("oneplus,fajita"))
		return -ENODEV;
	return misc_register(&apds);
}

static void __exit apds_exit(void)
{
	misc_deregister(&apds);
}

module_init(apds_init);
module_exit(apds_exit);
MODULE_LICENSE("GPL v2");
MODULE_DESCRIPTION("OnePlus 6T SSC light and proximity interface for Harmattan");
