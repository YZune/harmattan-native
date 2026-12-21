/* Settings paints small X pixmaps onto the rotated raster surface.
 * A Qt key detects detaches, but an X11 owner can update the very same
 * drawable without changing that key. Retire such images on first damage. */
#ifndef FAJITA_SETTINGS_PIXMAPS_H
#define FAJITA_SETTINGS_PIXMAPS_H
#include "pixmap_damage.h"
#include <QScopedPointer>
#include <QPaintEngine>

class SettingsImages {
    struct Entry {
        qint64 key;
        uint32_t drawable, damage;
        QImage image;
    };
    enum { Capacity = 32, Side = 96 };
    Entry entries[Capacity];
    unsigned used;
    PixmapDamage::Watch watch;
    bool enabled;

    bool current() {
        uint32_t id;
        while (watch.next(id)) {
            if (!id)
                return true;
            unsigned i = 0;
            while (i < used && entries[i].damage != id)
                ++i;
            if (i == used)
                break;
            // NonEmpty fires once. A live drawable stays on Qt's native
            // path. The rest of this view can still use its own copies.
            entries[i].image = QImage();
        }
        enabled = false;
        return false;
    }

    Entry *lookup(const QPixmap &pixmap) {
        uint32_t handle = pixmap.handle();
        qint64 key = pixmap.cacheKey();
        if (!handle || !key)
            return 0;
        for (unsigned i = 0; i < used; ++i)
            if (entries[i].key == key && entries[i].drawable == handle)
                return entries + i;
        if (used == Capacity)
            return 0;

        // Keep at most 32 observations and 1.125 MiB of image data.
        // Start watching before reading. A failed registration or a
        // changed key must never turn into a reusable snapshot.
        Entry *e = entries + used++;
        e->key = key;
        e->drawable = handle;
        e->damage = watch.track(handle);
        if (!e->damage)
            return 0;
        QImage image = pixmap.toImage();
        if (image.size() != pixmap.size() || image.bytesPerLine() != 4 * pixmap.width() ||
            (image.format() != QImage::Format_ARGB32_Premultiplied && image.format() != QImage::Format_RGB32) ||
            pixmap.cacheKey() != key || pixmap.handle() != handle)
            return 0;
        e->image = image;
        return e;
    }

public:
    SettingsImages() : used(0), enabled(watch.open()) {}
    void begin() {
        if (enabled && used && !watch.sync())
            enabled = false;
    }

    bool draw(QPainter *p, const QRectF &dst, const QPixmap &v, const QRectF &src) {
        if (!enabled || v.width() > Side || v.height() > Side || v.isNull() || v.isQBitmap() ||
            src != QRectF(v.rect()) || dst.isEmpty() || dst != QRectF(dst.toRect()) ||
            v.paintingActive() || (v.depth() != 24 && v.depth() != 32) || p->opacity() != 1 ||
            p->compositionMode() != QPainter::CompositionMode_SourceOver)
            return false;
        QPaintEngine *engine = p->paintEngine();
        if (!engine || engine->type() != QPaintEngine::Raster || !engine->paintDevice() ||
            engine->paintDevice()->devType() != QInternal::Image)
            return false;
        QTransform x = p->deviceTransform();
        if (!x.isAffine() || x.m11() != 0 || x.m22() != 0 || x.m12() != -1 || x.m21() != 1)
            return false;
        Entry *e = lookup(v);
        if (!e || !current() || e->image.isNull() || e->image.size() != v.size())
            return false;
        p->drawImage(dst, e->image, src);
        return true;
    }
};
#endif
