/* SPDX-License-Identifier: GPL-2.0-only */
/* The DPU and the 60 Hz command-mode host stay bound and active. Use the
 * actual DRM panel helpers after draining the current atomic commit. */
#include <drm/drm_atomic.h>
#include <drm/drm_drv.h>
#include <drm/drm_modeset_lock.h>

static void forget_display(void *data)
{
	struct samsung_s6e3fc2x01 *ctx = data;

	if (ctx->display)
		drm_dev_put(ctx->display);
}

static int panel_restart(struct samsung_s6e3fc2x01 *ctx)
{
	struct drm_panel *p = &ctx->panel;
	struct drm_crtc *crtc;
	int active = 0;

	if (!p->prepared || !p->enabled || !ctx->dsi->attached ||
	    !p->backlight || backlight_get_brightness(p->backlight) <= 0)
		return -EINVAL;
	drm_for_each_crtc(crtc, ctx->display) {
		struct drm_crtc_state *s = crtc->state;

		if (!s || !s->active)
			continue;
		if (s->mode.hdisplay != 1080 || s->mode.vdisplay != 2340 ||
		    drm_mode_vrefresh(&s->mode) != 60 ||
		    (s->commit && (!completion_done(&s->commit->hw_done) ||
				   !completion_done(&s->commit->flip_done))))
			return -EBUSY;
		active++;
	}
	if (active != 1)
		return -EINVAL;

	drm_panel_disable(p);
	if (p->enabled)
		return -EIO;
	drm_panel_unprepare(p);
	if (p->prepared)
		return -EIO;
	msleep(260);
	drm_panel_prepare(p);
	if (!p->prepared)
		return -EIO;
	drm_panel_enable(p);
	return p->enabled && backlight_get_brightness(p->backlight) > 0 ? 0 : -EIO;
}

static ssize_t panel_restart_store(struct device *dev, struct device_attribute *attr,
				   const char *buf, size_t count)
{
	struct samsung_s6e3fc2x01 *ctx = dev_get_drvdata(dev);
	struct drm_device *drm;
	struct drm_modeset_acquire_ctx acquire;
	int idx, ret;

	if (current->pid != 1 || !ctx || !sysfs_streq(buf, "1") || ctx->restarts >= 8)
		return -EPERM;
	drm = smp_load_acquire(&ctx->display);
	if (!drm || !drm_dev_enter(drm, &idx))
		return -ENODEV;
	DRM_MODESET_LOCK_ALL_BEGIN(drm, acquire, 0, ret)
	ctx->restarts++;
	ret = panel_restart(ctx);
	DRM_MODESET_LOCK_ALL_END(drm, acquire, ret)
	drm_dev_exit(idx);
	return ret ? ret : count;
}

static DEVICE_ATTR_WO(panel_restart);
static struct attribute *restart_attrs[] = { &dev_attr_panel_restart.attr, NULL };
static const struct attribute_group restart_group = { .attrs = restart_attrs };
