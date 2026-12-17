// SPDX-License-Identifier: GPL-2.0-only
/* PMI8998 checks shared by the threaded short-circuit IRQ and FF worker.
 * The SDM845 board specifies eight debounce cycles. Field values 1, 2
 * and 3 encode 8, 16 and 32 cycles respectively. */
#define VIBRA_SC_DEB_8_CYCLES 1

/* First failed PMIC operation only. No input samples or client data. */
struct vibra_fault {
	const char *step;
	int rc, shutdown, observed, status;
	unsigned int requested;
	bool play_clear, busy_stop, drained;
};

static int vibra_read_field(struct spmi_haptics *hw, struct vibra_fault *fault,
			    const char *step, u16 reg, u8 mask)
{
	u8 val;
	int ret = spmi_haptics_read(hw, hw->base + reg, &val, 1);

	fault->step = step;
	fault->observed = ret ? -1 : (val & mask) >> __ffs(mask);
	return ret;
}

static int vibra_expect(struct spmi_haptics *hw, struct vibra_fault *fault,
			const char *step, u16 reg, u8 mask, int expected)
{
	int ret = vibra_read_field(hw, fault, step, reg, mask);

	if (ret)
		return ret;
	return fault->observed == expected ? 0 : -EIO;
}

/* PLAY is a command. Check the idle state before issuing it and sample
 * STATUS independently of the command register, including on shutdown. */
static int vibra_status(struct spmi_haptics *hw, struct vibra_fault *fault,
			const char *step, bool busy)
{
	u8 status;
	int ret = spmi_haptics_read(hw, hw->base + HAP_STATUS_1_REG, &status, 1);

	fault->step = step;
	fault->status = ret ? -1 : status & (HAP_BUSY_BIT | SC_FLAG_BIT | AUTO_RES_ERROR_BIT);
	fault->observed = ret ? -1 : !!(status & HAP_BUSY_BIT);
	if (ret)
		return ret;
	return fault->status == (busy ? HAP_BUSY_BIT : 0) ? 0 : -EIO;
}

/* OnePlus issues PLAY once and checks the write result. During drive the
 * command bit is diagnostic. Require BUSY after a verified idle baseline
 * even if PLAY reads high. A bus error or stale PLAY after STOP still fails. */
static int vibra_output(struct spmi_haptics *hw, struct vibra_fault *fault, bool active)
{
	int ret = vibra_status(hw, fault, active ? "read-status" : "idle-status", active);

	if (ret)
		return ret;
	ret = vibra_read_field(hw, fault, "read-play", HAP_PLAY_REG, HAP_PLAY_BIT);
	if (ret)
		return ret;
	fault->play_clear = !fault->observed;
	return active || fault->play_clear ? 0 : -EIO;
}

/* The IRQ acknowledges SC in hardware. Preserve its first cause separately
 * so an intervening clear cannot make the next status read look healthy. */
static void vibra_trip(struct spmi_haptics *hw, int cause)
{
	atomic_cmpxchg(&hw->sc_fault, 0, cause);
	guard(mutex)(&hw->play_lock);
	spmi_haptics_module_enable(hw, false);
}

static int vibra_irq_fault(struct spmi_haptics *hw, struct vibra_fault *fault)
{
	int cause = atomic_read(&hw->sc_fault);

	if (!cause)
		return 0;
	fault->step = "irq-status";
	fault->observed = -1;
	fault->status = cause < 0 ? -1 : cause;
	return cause < 0 ? cause : -EIO;
}

static int vibra_prepare(struct spmi_haptics *hw, struct vibra_fault *fault)
{
	int ret = vibra_irq_fault(hw, fault);

	if (!ret)
		ret = vibra_status(hw, fault, "pre-status", false);
	if (!ret)
		ret = vibra_expect(hw, fault, "pre-enable", HAP_EN_CTL_REG, HAP_EN_BIT, 0);
	if (!ret)
		ret = vibra_expect(hw, fault, "pre-play", HAP_PLAY_REG, HAP_PLAY_BIT, 0);
	if (!ret)
		ret = vibra_expect(hw, fault, "read-mode", HAP_SEL_REG, HAP_WF_SOURCE_MASK,
				   HAP_PLAY_BUFFER);
	if (!ret)
		ret = vibra_expect(hw, fault, "read-debounce", HAP_SC_DEB_REG, HAP_SC_DEB_MASK,
				   VIBRA_SC_DEB_8_CYCLES);
	if (!ret)
		ret = vibra_expect(hw, fault, "read-limit", HAP_ILIM_CFG_REG, HAP_ILIM_SEL_MASK,
				   HAP_ILIM_400_MA);
	if (!ret)
		ret = vibra_expect(hw, fault, "read-vmax", HAP_VMAX_CFG_REG, HAP_VMAX_MASK,
				   fault->requested);
	if (ret)
		return ret;

	/* A 6 ms TouchSense sample is shorter than the back-EMF settling
	 * interval. Use the fixed 4255 us LRA carrier. */
	fault->step = "enable";
	fault->observed = -1;
	ret = spmi_haptics_set_auto_res(hw, false);
	if (!ret)
		ret = vibra_irq_fault(hw, fault);
	if (!ret)
		ret = spmi_haptics_module_enable(hw, true);
	if (!ret)
		ret = vibra_status(hw, fault, "armed-status", false);
	if (!ret)
		ret = vibra_irq_fault(hw, fault);
	return ret;
}

static int vibra_disable(struct spmi_haptics *hw)
{
	int ret = spmi_haptics_write_play_control(hw, HAP_STOP);
	int off;

	/* Always cut drive, even when STOP itself failed. */
	off = spmi_haptics_module_enable(hw, false);
	return ret ?: off;
}
