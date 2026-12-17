// SPDX-License-Identifier: GPL-2.0-only
/* Input side of qcom-spmi-haptics for the RM-696 TouchSense daemon.
 * Included after the pinned driver's PMIC and fault handling functions. */
#include <linux/delay.h>
#include <linux/hrtimer.h>
#include <linux/uaccess.h>
#include "vibra_wave.h"

struct vibra_state {
	struct spmi_haptics *hw;
	struct hrtimer timer;
	spinlock_t lock;
	ktime_t end, brake_end, changed;
	u64 drive_us, step_us;
	unsigned int full, expired, busy_stop, drained;
	unsigned int level[VIBRA_SLOTS];
	bool brake[VIBRA_SLOTS];
	u32 uploaded;
	unsigned int target, playing, peak, requests, starts, stops, play_clear, errors;
	int slot, owner;
	bool blocked;
	struct vibra_fault fault;
};

static int vibra_upload(struct input_dev *dev, struct ff_effect *effect,
			struct ff_effect *old)
{
	struct spmi_haptics *hw = input_get_drvdata(dev);
	struct vibra_state *v = hw->vibra;
	struct ff_periodic_effect *p = &effect->u.periodic;
	u8 wave[VIBRA_WORDS * 2];

	if (effect->type != FF_PERIODIC || p->waveform != FF_CUSTOM ||
	    p->custom_len != VIBRA_WORDS || p->period != VIBRA_MS ||
	    effect->replay.length != VIBRA_MS || effect->replay.delay)
		return -EINVAL;
	if (copy_from_user(wave, p->custom_data, sizeof(wave)))
		return -EFAULT;
	/* FF core stores the effect after upload. No userspace pointers
	 * or samples are needed once the envelope has been decoded. */
	p->custom_data = NULL;
	guard(spinlock_irqsave)(&v->lock);
	if (v->blocked || atomic_read(&hw->sc_fault) ||
	    (v->owner && v->owner != current->tgid))
		return -EBUSY;
	v->owner = current->tgid;
	v->level[effect->id] = vibra_steps(wave, &v->brake[effect->id]);
	v->uploaded |= BIT(effect->id);
	return 0;
}

static int vibra_erase(struct input_dev *dev, int slot)
{
	struct spmi_haptics *hw = input_get_drvdata(dev);
	struct vibra_state *v = hw->vibra;

	guard(spinlock_irqsave)(&v->lock);
	v->uploaded &= ~BIT(slot);
	if (!v->uploaded)
		v->owner = 0;
	return 0;
}

static int vibra_play(struct input_dev *dev, int slot, int value)
{
	struct spmi_haptics *hw = input_get_drvdata(dev);
	struct vibra_state *v = hw->vibra;
	ktime_t now;

	/* Called under input's event lock. Never sleep or touch SPMI here. */
	guard(spinlock_irqsave)(&v->lock);
	if (v->blocked || atomic_read(&hw->sc_fault) ||
	    (value && (value != 1 || current->tgid != v->owner || !(v->uploaded & BIT(slot)))))
		return -EINVAL;
	if (!value && slot != v->slot)
		return 0;
	now = ktime_get();
	/* Only a negative cycle following live drive can request braking.
	 * Neither repeated brakes nor a late sample can extend the window. */
	if (!value || !v->brake[slot])
		v->brake_end = 0;
	else if (v->target && ktime_before(now, v->end))
		v->brake_end = ktime_add_ms(now, VIBRA_MS);
	v->slot = slot;
	v->target = value ? v->level[slot] : 0;
	if (v->target) {
		v->requests++;
		if (v->target == VIBRA_MAX_STEPS)
			v->full++;
		v->end = ktime_add_ms(now, VIBRA_MS);
		hrtimer_start(&v->timer, v->end, HRTIMER_MODE_ABS);
	}
	schedule_work(&hw->work);
	return 0;
}

static enum hrtimer_restart vibra_timeout(struct hrtimer *timer)
{
	struct vibra_state *v = container_of(timer, struct vibra_state, timer);

	guard(spinlock_irqsave)(&v->lock);
	/* A newer sample may already have rearmed the timer. */
	if (ktime_compare(ktime_get(), v->end) >= 0) {
		if (v->target)
			v->expired++;
		v->target = 0;
		schedule_work(&v->hw->work);
	}
	return HRTIMER_NORESTART;
}

static int vibra_readback(struct spmi_haptics *hw, unsigned int level,
			  struct vibra_fault *fault)
{
	struct vibra_state *v = hw->vibra;
	int ret, i;

	ret = vibra_expect(hw, fault, "read-enable", HAP_EN_CTL_REG, HAP_EN_BIT, !!level);
	if (!ret && level)
		ret = vibra_expect(hw, fault, "read-vmax", HAP_VMAX_CFG_REG, HAP_VMAX_MASK, level);
	if (ret)
		return ret;

	/* Bounded observations only. Never repeat PLAY, accept a stale BUSY
	 * signal or extend the sample to make a late edge pass. */
	for (i = 0; ; i++) {
		if (level) {
			ret = vibra_irq_fault(hw, fault);
			if (ret)
				return ret;
		}
		ret = vibra_output(hw, fault, !!level);
		if (!ret || fault->observed < 0 || (fault->status & ~HAP_BUSY_BIT))
			return ret;
		if (i == 3 || (level && v->playing))
			return ret;
		if (level) {
			guard(spinlock_irqsave)(&v->lock);
			if (v->blocked || v->target != level ||
			    ktime_us_delta(v->end, ktime_get()) < 200)
				return -ETIMEDOUT;
		}
		usleep_range(100, 150);
		if (level) {
			guard(spinlock_irqsave)(&v->lock);
			if (v->blocked || v->target != level || !ktime_before(ktime_get(), v->end))
				return -ETIMEDOUT;
		}
	}
}

/* Send STOP immediately. Only an explicit brake sample may keep the
 * module enabled while waiting for idle, never the PLAY command. */
static int vibra_finish(struct spmi_haptics *hw, struct vibra_fault *fault, ktime_t stop)
{
	struct vibra_state *v = hw->vibra;
	ktime_t end;
	int ret, off;

	scoped_guard(spinlock_irqsave, &v->lock) {
		end = v->brake_end;
		if (v->blocked || v->target || !v->playing || !ktime_before(stop, v->end))
			end = stop;
	}
	if (!ktime_before(stop, end) || atomic_read(&hw->sc_fault))
		return vibra_disable(hw);

	ret = spmi_haptics_write_play_control(hw, HAP_STOP);
	if (!ret)
		ret = vibra_expect(hw, fault, "read-play", HAP_PLAY_REG, HAP_PLAY_BIT, 0);
	if (!ret)
		ret = vibra_expect(hw, fault, "read-brake", HAP_EN_CTL2_REG, BRAKE_EN_BIT, 1);
	while (!ret) {
		ret = vibra_irq_fault(hw, fault);
		if (ret)
			break;
		ret = vibra_status(hw, fault, "brake-status", false);
		if (!ret) {
			fault->drained = fault->busy_stop;
			break;
		}
		if (fault->status != HAP_BUSY_BIT)
			break;
		fault->busy_stop = true;
		ret = 0;
		scoped_guard(spinlock_irqsave, &v->lock) {
			if (v->blocked || v->brake_end != end || ktime_us_delta(end, ktime_get()) < 200)
				goto disable;
		}
		usleep_range(100, 150);
	}

disable:
	if (!ret)
		fault->step = "disable";
	off = spmi_haptics_module_enable(hw, false);
	return ret ?: off;
}

static int vibra_apply(struct spmi_haptics *hw, struct vibra_fault *fault,
		       unsigned int *level, ktime_t *changed)
{
	struct vibra_state *v = hw->vibra;
	int ret;
	bool live;

	if (*level) {
		hw->vmax = *level * HAP_VMAX_MIN_MV;
		fault->step = "write-vmax";
		*changed = ktime_get();
		ret = spmi_haptics_write_vmax(hw);
		if (ret || v->playing)
			return ret;
		ret = vibra_prepare(hw, fault);
		if (ret)
			return ret;

		/* Arming takes several SPMI transactions. A newer sample or the
		 * timer may have superseded this one while we were asleep. */
		scoped_guard(spinlock_irqsave, &v->lock) {
			live = !v->blocked && v->target == *level && ktime_before(ktime_get(), v->end);
		}
		if (live) {
			ret = vibra_irq_fault(hw, fault);
			if (ret)
				return ret;
			fault->step = "play";
			fault->observed = -1;
			*changed = ktime_get();
			return spmi_haptics_write_play_control(hw, HAP_PLAY);
		}
		*level = 0;
	}
	fault->step = "disable";
	*changed = ktime_get();
	return vibra_finish(hw, fault, *changed);
}

static void vibra_work(struct work_struct *work)
{
	struct spmi_haptics *hw = container_of(work, struct spmi_haptics, work);
	struct vibra_state *v = hw->vibra;
	unsigned int level;
	ktime_t changed;
	struct vibra_fault fault = { .observed = -1, .status = -1 };
	int ret;

	scoped_guard(spinlock_irqsave, &v->lock) {
		level = !v->blocked && ktime_before(ktime_get(), v->end) ? v->target : 0;
		if (level == v->playing && !v->errors && !atomic_read(&hw->sc_fault))
			return;
	}
	guard(mutex)(&hw->play_lock);
	fault.requested = level;
	ret = vibra_irq_fault(hw, &fault);
	if (!ret)
		ret = vibra_apply(hw, &fault, &level, &changed);
	if (!ret)
		ret = vibra_readback(hw, level, &fault);
	if (!ret)
		ret = vibra_irq_fault(hw, &fault);
	if (ret) {
		struct vibra_fault idle = {};

		fault.rc = ret;
		fault.shutdown = vibra_disable(hw);
		if (!fault.shutdown)
			fault.shutdown = vibra_readback(hw, 0, &idle);
	}

	guard(spinlock_irqsave)(&v->lock);
	if (ret) {
		if (!v->errors)
			v->fault = fault;
		v->errors++;
		v->blocked = true;
		v->target = 0;
		v->playing = 0;
		return;
	}
	/* Aggregate command intervals, not mechanical output. Account for
	 * in-flight VMAX changes without recording individual effects. */
	if (v->playing) {
		u64 us = ktime_us_delta(changed, v->changed);

		v->drive_us += us;
		v->step_us += us * v->playing;
	}
	v->changed = changed;
	if (level && !v->playing) {
		v->starts++;
		if (fault.play_clear)
			v->play_clear++;
	}
	if (!level && v->playing) {
		v->stops++;
		v->busy_stop += fault.busy_stop;
		v->drained += fault.drained;
	}
	v->playing = level;
	v->peak = max(v->peak, level);
}

static void vibra_stop(struct spmi_haptics *hw)
{
	struct vibra_state *v = hw->vibra;

	scoped_guard(spinlock_irqsave, &v->lock) {
		v->blocked = true;
		v->target = 0;
		v->brake_end = 0;
	}
	hrtimer_cancel(&v->timer);
	schedule_work(&hw->work);
	flush_work(&hw->work);
}

static void vibra_close(struct input_dev *dev)
{
	struct spmi_haptics *hw = input_get_drvdata(dev);
	struct vibra_state *v = hw->vibra;

	vibra_stop(hw);
	guard(spinlock_irqsave)(&v->lock);
	v->uploaded = 0;
	v->owner = 0;
	v->blocked = v->errors != 0;
}

static int __maybe_unused vibra_resume(struct device *dev)
{
	struct spmi_haptics *hw = dev_get_drvdata(dev);
	struct vibra_state *v = hw->vibra;

	guard(spinlock_irqsave)(&v->lock);
	v->blocked = v->errors != 0;
	return 0;
}

static ssize_t feedback_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct spmi_haptics *hw = dev_get_drvdata(dev);
	struct vibra_state *v = hw->vibra;

	guard(spinlock_irqsave)(&v->lock);
	const struct vibra_fault *f = &v->fault;
	/* An IRQ outside a sample must never yield a clean capture. */
	if (!v->errors && atomic_read(&hw->sc_fault))
		return -EIO;
	int n = sysfs_emit(buf, "pid=%d slots=%u requests=%u starts=%u stops=%u "
			   "full=%u expired=%u drive_us=%llu step_us=%llu "
			   "busy_stop=%u drained=%u play_clear=%u peak=%u active=%u errors=%u",
			   v->owner, hweight32(v->uploaded), v->requests, v->starts, v->stops,
			   v->full, v->expired, v->drive_us, v->step_us,
			   v->busy_stop, v->drained, v->play_clear, v->peak, v->playing, v->errors);
	if (f->step)
		n += sysfs_emit_at(buf, n, " failed=%s rc=%d target=%u observed=%d status=%d shutdown=%d",
				   f->step, f->rc, f->requested, f->observed, f->status, f->shutdown);
	return n + sysfs_emit_at(buf, n, "\n");
}
static DEVICE_ATTR_RO(feedback);
static struct attribute *vibra_attrs[] = { &dev_attr_feedback.attr, NULL };
ATTRIBUTE_GROUPS(vibra);

static int vibra_register(struct spmi_haptics *hw, struct input_dev *dev)
{
	struct vibra_state *v;
	int ret;

	v = devm_kzalloc(hw->dev, sizeof(*v), GFP_KERNEL);
	if (!v)
		return -ENOMEM;
	hw->vibra = v;
	v->hw = hw;
	spin_lock_init(&v->lock);
	hrtimer_setup(&v->timer, vibra_timeout, CLOCK_MONOTONIC, HRTIMER_MODE_ABS);
	INIT_WORK(&hw->work, vibra_work);
	hw->haptics_input_dev = dev;
	dev->name = "spmi_haptics";
	dev->close = vibra_close;
	input_set_drvdata(dev, hw);
	input_set_capability(dev, EV_FF, FF_PERIODIC);
	input_set_capability(dev, EV_FF, FF_CUSTOM);
	ret = input_ff_create(dev, VIBRA_SLOTS);
	if (ret)
		return ret;
	__clear_bit(FF_RUMBLE, dev->ffbit);
	dev->ff->upload = vibra_upload;
	dev->ff->erase = vibra_erase;
	dev->ff->playback = vibra_play;
	return input_register_device(dev);
}
