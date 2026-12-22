/* Qt 4's smooth raster blitter takes a 1/16-pixel fractional step even
 * for some exact quarter-turn draws. Keep native pixel centres on the
 * rotated canvas. Leave resizes, fractional movement and easing alone. */
#include <QGraphicsView>
#include <QPaintEvent>
#include <QImage>
#include <QPainter>
#include <QPixmap>
#include <QVariant>
#include <dlfcn.h>
#include <stdlib.h>
#include <unistd.h>
#if defined(WITH_RETINA) && defined(FAJITA_LINUX_739)
#include "settings_pixmaps.h"
#endif
#ifdef PROBE_DENSITY
#include "density_view.h"
#endif

__attribute__((constructor)) static void local_only() {
    if (getenv("FAJITA_APP_GL_PRELOAD"))
        setenv("LD_PRELOAD", "/usr/lib/fajita-app-gl/libGLESv2.so", 1);
    else
        unsetenv("LD_PRELOAD");
}

/* PR1.3 MWindow sets FullViewportUpdate when it installs its QGLWidget.
 * A Qt 4 raster viewport defaults to partial updates. An image can be
 * delivered before layout gives it an extent, leaving the backing store
 * blank even on the next paint. Match the GL viewport's damage policy.
 * Leave the scene, paint events and animation clock to the application. */
void QGraphicsView::showEvent(QShowEvent *event) {
    typedef void (*Show)(QGraphicsView *, QShowEvent *);
    static Show show = reinterpret_cast<Show>(dlsym(RTLD_NEXT, "_ZN13QGraphicsView9showEventEP10QShowEvent"));
    if (!show)
        _exit(126);
    if (viewportUpdateMode() == MinimalViewportUpdate && inherits("MWindow"))
        setViewportUpdateMode(FullViewportUpdate);
    show(this, event);
#ifdef PROBE_DENSITY
    if (!property("_densityView").isValid()) {
        setProperty("_densityView", true);
        new DensityView(this);
    }
#endif
}

/* A posted model update can follow the first paint of a decoded
 * image. Qt 4 then sees two null rectangles and records no damage.
 * Request one queued repaint for that run of empty blits. A widget
 * is painted on the GUI thread only. Offscreen images on worker
 * threads do not touch this state. */
struct ViewportPaint {
    QWidget *surface;
    bool incomplete;
#if defined(WITH_RETINA) && defined(FAJITA_LINUX_739)
    SettingsImages *icons;
#endif
};
static ViewportPaint *active;
#ifdef WITH_RETINA
#include "retina_qt.h"
#elif defined(FAJITA_LINUX_739)
#include "retina.h"
#include "retina_cores.h"
#endif

void QGraphicsView::paintEvent(QPaintEvent *event) {
    typedef void (*Paint)(QGraphicsView *, QPaintEvent *);
    static Paint paint = reinterpret_cast<Paint>(dlsym(RTLD_NEXT, "_ZN13QGraphicsView10paintEventEP11QPaintEvent"));
    if (!paint)
        _exit(126);
    /* A translucent MWindow disables viewport auto-fill. Qt raster
     * retains the backing pixels across frames. Restore the transparent
     * destination in the paint region before Qt renders the next scene. */
    const bool translucent = window()->testAttribute(Qt::WA_TranslucentBackground);
    if (translucent) {
        QPainter clear(viewport());
        if (clear.isActive()) {
            clear.setCompositionMode(QPainter::CompositionMode_Source);
            clear.fillRect(event->rect(), Qt::transparent);
        }
    }
#if defined(WITH_RETINA) && defined(FAJITA_LINUX_739)
    ViewportPaint current = {viewport(), false, 0};
#else
    ViewportPaint current = {viewport(), false};
#endif
    ViewportPaint *previous = active;
    active = &current;
#if defined(WITH_RETINA) || defined(FAJITA_LINUX_739)
    unsigned restore = 0;
#endif
#ifdef WITH_RETINA
    RetinaSurface *outer = painting;
    painting = 0;
    if (!outer && viewport()->size() == QSize(RX, RY) && window()->internalWinId()) {
        RetinaSurface *surface = RetinaSurface::forView(this);
        if (surface->start(window()->internalWinId()))
            painting = surface;
    }
#endif
    {
#ifdef FAJITA_LINUX_739
        /* Only the booster knows the application's identity. Home's
         * affinity is sampled with the other four rendering processes. */
        typedef int (*Client)();
        static Client settings = reinterpret_cast<Client>(dlsym(RTLD_DEFAULT, "fajita_settings_client"));
        RasterCores::Scope scope = RasterCores::Unchanged;
        if (!previous && viewport()->size() == QSize(RX, RY) && window()->internalWinId()) {
#ifdef WITH_RETINA
            const bool doubled = painting != 0;
#else
            const bool doubled = false;
#endif
            scope = RasterCores::viewportScope(settings && settings(), doubled, translucent,
                                               viewportUpdateMode() == FullViewportUpdate);
        }
        RasterCores cores(restore, scope);
#ifdef WITH_RETINA
        // Only this outer Settings paint can use the view's snapshots.
        if (scope == RasterCores::Single) {
            if (!painting->icons)
                painting->icons.reset(new SettingsImages);
            current.icons = painting->icons.data();
            current.icons->begin();
        }
#endif
#endif
        paint(this, event);
#ifdef WITH_RETINA
        if (painting)
            painting->validate();
#endif
    }
#ifdef FAJITA_LINUX_739
    if (restore & RETINA_RESTORE_FAILED)
        fprintf(stderr, "Viewport raster affinity restore failed\n");
#endif
#ifdef WITH_RETINA
    if (painting)
        painting->publish(restore);
    painting = outer;
#endif
    active = previous;
    if (viewportUpdateMode() != FullViewportUpdate || viewport() != current.surface)
        return;
    const char *pending = "_fajitaDeferredDamage";
    if (current.incomplete != viewport()->property(pending).toBool()) {
        viewport()->setProperty(pending, current.incomplete ? QVariant(true) : QVariant());
        if (current.incomplete)
            viewport()->update();
    }
}

void QPainter::drawImage(const QRectF &dst, const QImage &image, const QRectF &src, Qt::ImageConversionFlags flags) {
    typedef void (*Draw)(QPainter *, const QRectF &, const QImage &, const QRectF &, Qt::ImageConversionFlags);
    static Draw draw = reinterpret_cast<Draw>(dlsym(RTLD_NEXT,
        "_ZN8QPainter9drawImageERK6QRectFRK6QImageS2_6QFlagsIN2Qt19ImageConversionFlagEE"));
    if (!draw)
        _exit(126);
    if (dst.isNull() && src.isNull() && !image.isNull() && device() &&
        device()->devType() == QInternal::Widget && active && active->surface == device())
        active->incomplete = true;
    draw(this, dst, image, src, flags);
}

static bool aligned_rotation(QPainter *p, const QRectF &target, const QRectF &src) {
    if (!p->testRenderHint(QPainter::SmoothPixmapTransform) || target.size() != src.size() ||
        src != QRectF(src.toRect()) || target != QRectF(target.toRect()))
        return false;
    QTransform t = p->deviceTransform();
    return t.isAffine() && t.m11() == 0 && t.m22() == 0 && t.m12() == -1 && t.m21() == 1 &&
           t.dx() == qRound(t.dx()) && t.dy() == qRound(t.dy());
}
void QPainter::drawPixmap(const QRectF &dst, const QPixmap &pixmap, const QRectF &src) {
    typedef void (*Fn)(QPainter *, const QRectF &, const QPixmap &, const QRectF &);
    static Fn native = reinterpret_cast<Fn>(dlsym(RTLD_NEXT, "_ZN8QPainter10drawPixmapERK6QRectFRK7QPixmapS2_"));
    if (!native)
        _exit(126);
    bool snap = aligned_rotation(this, dst, src);
    if (snap)
        setRenderHint(SmoothPixmapTransform, false);
    bool reused = false;
#if defined(WITH_RETINA) && defined(FAJITA_LINUX_739)
    if (device() && device()->devType() == QInternal::Widget && active &&
        active->surface == device() && active->icons)
        reused = active->icons->draw(this, dst, pixmap, src);
#endif
    if (!reused)
        native(this, dst, pixmap, src);
    if (snap)
        setRenderHint(SmoothPixmapTransform, true);
}
void QPainter::drawPixmap(const QPointF &position, const QPixmap &pixmap) {
    typedef void (*Fn)(QPainter *, const QPointF &, const QPixmap &);
    static Fn native = reinterpret_cast<Fn>(dlsym(RTLD_NEXT, "_ZN8QPainter10drawPixmapERK7QPointFRK7QPixmap"));
    if (!native)
        _exit(126);
    bool snap = aligned_rotation(this, QRectF(position, pixmap.size()), pixmap.rect());
    if (snap)
        setRenderHint(SmoothPixmapTransform, false);
    native(this, position, pixmap);
    if (snap)
        setRenderHint(SmoothPixmapTransform, true);
}
