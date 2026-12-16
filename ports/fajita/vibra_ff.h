// SPDX-License-Identifier: GPL-2.0-only
/* Input side of qcom-spmi-haptics for the RM-696 TouchSense daemon.
 * Included after the pinned driver's PMIC and fault handling functions. */
#include <linux/hrtimer.h>
#include <linux/uaccess.h>
#include "vibra_wave.h"

struct vibra_state {
	struct spmi_haptics *hw;
	struct hrtimer timer;
	spinlock_t lock;
	ktime_t end;
	unsigned int level[VIBRA_SLOTS];
	u32 uploaded;
	unsigned int target, playing, peak, requests, starts, stops, errors;
	int slot, owner;
	bool blocked;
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
	if (v->blocked || (v->owner && v->owner != current->tgid))
		return -EBUSY;
	v->owner = current->tgid;
	v->level[effect->id] = vibra_steps(wave);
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

	/* Called under input's event lock. Never sleep or touch SPMI here. */
	guard(spinlock_irqsave)(&v->lock);
	if (v->blocked || (value && (value != 1 || current->tgid != v->owner ||
				       !(v->uploaded & BIT(slot)))))
		return -EINVAL;
	if (!value && slot != v->slot)
		return 0;
	v->slot = slot;
	v->target = value ? v->level[slot] : 0;
	if (v->target) {
		v->requests++;
		v->end = ktime_add_ms(ktime_get(), VIBRA_MS);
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
		v->target = 0;
		schedule_work(&v->hw->work);
	}
	return HRTIMER_NORESTART;
}

static bool vibra_readback(struct spmi_haptics *hw, unsigned int level)
{
	u8 enable, play, vmax;

	return !spmi_haptics_read(hw, hw->base + HAP_EN_CTL_REG, &enable, 1) &&
	       !spmi_haptics_read(hw, hw->base + HAP_PLAY_REG, &play, 1) &&
	       !!(enable & HAP_EN_BIT) == !!level && !!(play & HAP_PLAY_BIT) == !!level &&
	       (!level || (!spmi_haptics_read(hw, hw->base + HAP_VMAX_CFG_REG, &vmax, 1) &&
			   FIELD_GET(HAP_VMAX_MASK, vmax) == level));
}

static void vibra_work(struct work_struct *work)
{
	struct spmi_haptics *hw = container_of(work, struct spmi_haptics, work);
	struct vibra_state *v = hw->vibra;
	unsigned int level;
	bool ok;

	scoped_guard(spinlock_irqsave, &v->lock) {
		level = !v->blocked && ktime_before(ktime_get(), v->end) ? v->target : 0;
		if (level == v->playing && !v->errors)
			return;
	}
	if (level) {
		hw->vmax = level * HAP_VMAX_MIN_MV;
		ok = !spmi_haptics_write_vmax(hw) &&
		     (v->playing || !spmi_haptics_enable(hw)) && vibra_readback(hw, level);
	} else {
		ok = !spmi_haptics_disable(hw) && vibra_readback(hw, 0);
	}
	if (!ok)
		spmi_haptics_disable(hw);

	guard(spinlock_irqsave)(&v->lock);
	if (!ok) {
		v->errors++;
		v->blocked = true;
		v->target = 0;
		v->playing = 0;
		return;
	}
	if (level && !v->playing)
		v->starts++;
	if (!level && v->playing)
		v->stops++;
	v->playing = level;
	v->peak = max(v->peak, level);
}

static void vibra_stop(struct spmi_haptics *hw)
{
	struct vibra_state *v = hw->vibra;

	scoped_guard(spinlock_irqsave, &v->lock) {
		v->blocked = true;
		v->target = 0;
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
	return sysfs_emit(buf, "pid=%d slots=%u requests=%u starts=%u stops=%u peak=%u active=%u errors=%u\n",
			  v->owner, hweight32(v->uploaded), v->requests, v->starts, v->stops,
			  v->peak, v->playing, v->errors);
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
