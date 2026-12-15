// SPDX-License-Identifier: GPL-2.0-only
/* Two builds of the same unloadable module. Sample only on a root read.
 * No workers, irq handlers, kernel patches or changes to the governors. */
#include <linux/cpufreq.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/sysfs.h>
#include <linux/timekeeping.h>

static unsigned int reads;

static int sample(char *buf, const struct kernel_param *kp)
{
	if (reads >= 2)
		return -EOVERFLOW;
#ifdef FAJITA_CPU
	/* Current policy requests for the two SDM845 clusters, in kHz. */
	return sysfs_emit(buf, "cpu seq=%u us=%llu little=%u big=%u\n",
			  ++reads, ktime_get_ns() / 1000,
			  cpufreq_quick_get(0), cpufreq_quick_get(4));
#else
	struct sysinfo info;

	si_meminfo(&info);
	return sysfs_emit(buf, "memory seq=%u us=%llu total=%lu free=%lu\n",
			  ++reads, ktime_get_ns() / 1000,
			  info.totalram, info.freeram);
#endif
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
MODULE_DESCRIPTION("OnePlus 6T bounded kernel counters for a paired RAM replay");
