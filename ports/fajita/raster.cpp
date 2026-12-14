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

__attribute__((constructor)) static void local_only() { unsetenv("LD_PRELOAD"); }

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
}

/* A posted model update can follow the first paint of a decoded
 * image. Qt 4 then sees two null rectangles and records no damage.
 * Request one queued repaint for that run of empty blits. A widget
 * is painted on the GUI thread only. Offscreen images on worker
 * threads do not touch this state. */
struct ViewportPaint {
    QWidget *surface;
    bool incomplete;
};
static ViewportPaint *active;

void QGraphicsView::paintEvent(QPaintEvent *event) {
    typedef void (*Paint)(QGraphicsView *, QPaintEvent *);
    static Paint paint = reinterpret_cast<Paint>(dlsym(RTLD_NEXT, "_ZN13QGraphicsView10paintEventEP11QPaintEvent"));
    if (!paint)
        _exit(126);
    /* A translucent MWindow disables viewport auto-fill. Qt raster
     * retains the backing pixels across frames. Restore the transparent
     * destination in the paint region before Qt renders the next scene. */
    if (window()->testAttribute(Qt::WA_TranslucentBackground)) {
        QPainter clear(viewport());
        if (clear.isActive()) {
            clear.setCompositionMode(QPainter::CompositionMode_Source);
            clear.fillRect(event->rect(), Qt::transparent);
        }
    }
    ViewportPaint current = {viewport(), false};
    ViewportPaint *previous = active;
    active = &current;
    paint(this, event);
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

/* The PR1.3 input view repaints a background only when its host returns
 * a pixmap. The software surface keeps the previous overlay otherwise.
 * Clear just the damaged area before letting the stock method paint it. */
extern "C" void _ZN12MPlainWindow14drawBackgroundEP8QPainterRK6QRectF(
        void *window, QPainter *painter, const QRectF &region) {
    typedef void (*Background)(void *, QPainter *, const QRectF &);
    static Background background;
    if (!background) {
        void *module = dlopen("/usr/lib/meego-im-plugins/libmeego-keyboard.so", RTLD_LAZY | RTLD_NOLOAD);
        if (module)
            background = reinterpret_cast<Background>(dlsym(module,
                "_ZN12MPlainWindow14drawBackgroundEP8QPainterRK6QRectF"));
        if (!background || background == _ZN12MPlainWindow14drawBackgroundEP8QPainterRK6QRectF)
            _exit(126);
    }
    if (painter && painter->isActive() && !region.isEmpty()) {
        painter->save();
        painter->setCompositionMode(QPainter::CompositionMode_Source);
        painter->fillRect(region, Qt::transparent);
        painter->restore();
    }
    background(window, painter, region);
}
