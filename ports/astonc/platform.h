// SPDX-License-Identifier: GPL-2.0-only
/* Included once in the arm64 setup translation unit of the RAM probe. */
#include <linux/arm-smccc.h>
#include <linux/timer.h>
#include <uapi/linux/psci.h>

extern unsigned char astonc_dtb[];
extern const unsigned int astonc_deadline;
extern int astonc_select(const void *firmware, void *board, u64 start, u64 end);

/* Same SMC conduit as the SM8550 PSCI node. No disk or PMIC reason write. */
static void astonc_reset(struct timer_list *unused)
{
	struct arm_smccc_res result;

	arm_smccc_smc(PSCI_0_2_FN_SYSTEM_RESET, 0, 0, 0, 0, 0, 0, 0, &result);
	for (;;)
		cpu_relax();
}

static DEFINE_TIMER(astonc_timer, astonc_reset);

static int __init astonc_arm_timer(void)
{
	mod_timer(&astonc_timer, jiffies + HZ * astonc_deadline);
	return 0;
}
early_initcall(astonc_arm_timer);

static void __init astonc_bind(const void *firmware)
{
	if (!astonc_select(firmware, astonc_dtb, __pa_symbol(_text), __pa_symbol(_end)))
		astonc_reset(NULL);
}
