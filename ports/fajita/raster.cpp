/* Qt 4's smooth raster blitter takes a 1/16-pixel fractional step even
 * for some exact quarter-turn draws. Keep native pixel centres on the
 * rotated canvas. Leave resizes, fractional movement and easing alone. */
#include <QPainter>
#include <QPixmap>
#include <dlfcn.h>
#include <stdlib.h>
#include <unistd.h>

__attribute__((constructor)) static void local_only() { unsetenv("LD_PRELOAD"); }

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
