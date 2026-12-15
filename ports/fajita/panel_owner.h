/* SPDX-License-Identifier: GPL-2.0-only */
/* Only in the radio-free development panel. Never replace a table visible
 * to DRM or backlight core. All six entry points may sleep. */
#include <linux/timekeeping.h>
#include "panel_version.h"
#include "panel_cycle.h"

static const struct fajita_version original = {
	.panel = &samsung_s6e3fc2x01_panel_funcs,
	.light = &s6e3fc2x01_panel_bl_ops,
};

static DEFINE_MUTEX(version_lock);
static const struct fajita_version *versions[9] = { &original };

struct activation {
	u64 start, end, first, last;
	unsigned int id, calls[6], external, failed, level;
};

static unsigned int epoch;
static struct activation history[17];

int fajita_offer(const struct fajita_version *v)
{
	int err = -EBUSY;

	if (!v || !v->owner || !v->id || v->id >= ARRAY_SIZE(versions) ||
	    !v->panel || !v->panel->prepare || !v->panel->enable ||
	    !v->panel->disable || !v->panel->unprepare || !v->panel->get_modes ||
	    !v->light || !v->light->update_status)
		return -EINVAL;

	mutex_lock(&version_lock);
	if (!versions[v->id]) {
		versions[v->id] = v;
		err = 0;
	}
	mutex_unlock(&version_lock);
	return err;
}
EXPORT_SYMBOL_GPL(fajita_offer);

void fajita_withdraw(const struct fajita_version *v)
{
	mutex_lock(&version_lock);
	if (v->id < ARRAY_SIZE(versions) && versions[v->id] == v &&
	    history[epoch].id != v->id)
		versions[v->id] = NULL;
	mutex_unlock(&version_lock);
}
EXPORT_SYMBOL_GPL(fajita_withdraw);

/* The new module has finished init before PID 1 selects it. A reference
 * covers the full activation, including idle periods. The old reference
 * is dropped only after every in-flight synchronous callback has returned. */
static int choose(const char *value, const struct kernel_param *kp)
{
	unsigned int id;
	struct module *old;
	struct activation *a;
	int err = -EBUSY;

	if (current->pid != 1 || kstrtouint(value, 10, &id) || id >= ARRAY_SIZE(versions))
		return -EINVAL;
	mutex_lock(&version_lock);
	a = &history[epoch];
	if (epoch + 1 < ARRAY_SIZE(history) && versions[id] && id != a->id &&
	    (!id || try_module_get(versions[id]->owner))) {
		old = versions[a->id]->owner;
		a->end = ktime_get_ns() / 1000;
		history[++epoch] = (struct activation){ .id = id, .start = a->end };
		if (old)
			module_put(old);
		err = 0;
	}
	mutex_unlock(&version_lock);
	return err;
}

static int epochs(char *buf, const struct kernel_param *kp)
{
	int n = 0;
	unsigned int i;

	mutex_lock(&version_lock);
	for (i = 0; i <= epoch; ++i) {
		const struct activation *a = &history[i];

		n += sysfs_emit_at(buf, n, "%s%u,%llu,%llu,%llu,%llu,%u,%u,%u,%u,%u,%u,%u,%u,%u",
				   i ? ";" : "", a->id, a->start, a->end, a->first, a->last,
				   a->calls[0], a->calls[1], a->calls[2], a->calls[3],
				   a->calls[4], a->calls[5], a->external, a->failed, a->level);
	}
	mutex_unlock(&version_lock);
	return n + sysfs_emit_at(buf, n, "\n");
}

static const struct kernel_param_ops change_ops = { .set = choose };
static const struct kernel_param_ops epoch_ops = { .get = epochs };
module_param_cb(select, &change_ops, NULL, 0200);
module_param_cb(epochs, &epoch_ops, NULL, 0400);

static const struct fajita_version *enter(void)
{
	struct activation *a;
	u64 now;

	mutex_lock(&version_lock);
	a = &history[epoch];
	now = ktime_get_ns() / 1000;
	if (!a->start)
		a->start = now;
	if (!a->first)
		a->first = now;
	return versions[a->id];
}

static int leave(unsigned int op, int rc)
{
	struct activation *a = &history[epoch];

	a->last = ktime_get_ns() / 1000;
	a->calls[op]++;
	if (op == 5 && current->pid != 1)
		a->external++;
	if (op == 4 ? rc <= 0 : rc != 0)
		a->failed++;
	mutex_unlock(&version_lock);
	return rc;
}

#define PANEL_CALL(fn, index) \
static int dispatch_##fn(struct drm_panel *p) \
{ \
	return leave(index, enter()->panel->fn(p)); \
}

PANEL_CALL(prepare, 0)
PANEL_CALL(enable, 1)
PANEL_CALL(disable, 2)
PANEL_CALL(unprepare, 3)

static int dispatch_modes(struct drm_panel *p, struct drm_connector *c)
{
	struct samsung_s6e3fc2x01 *ctx = container_of(p, struct samsung_s6e3fc2x01, panel);
	const struct fajita_version *v = enter();

	if (!ctx->display) {
		drm_dev_get(c->dev);
		smp_store_release(&ctx->display, c->dev);
	}
	return leave(4, ctx->display == c->dev ? v->panel->get_modes(p, c) : -EINVAL);
}

static int dispatch_light(struct backlight_device *bl)
{
	const struct fajita_version *v = enter();

	history[epoch].level = backlight_get_brightness(bl);
	return leave(5, v->light->update_status(bl));
}

static const struct drm_panel_funcs bound_ops = {
	.prepare = dispatch_prepare,
	.enable = dispatch_enable,
	.disable = dispatch_disable,
	.unprepare = dispatch_unprepare,
	.get_modes = dispatch_modes,
};

static const struct backlight_ops bound_light = {
	.update_status = dispatch_light,
};
