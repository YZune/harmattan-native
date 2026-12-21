#include "retina.h"
#include "retina_quality.h"
#include "retina_cores.h"
#include <QStaticText>
#include <QPaintEngine>
#include <fcntl.h>
#include <sys/mman.h>
#include <stdio.h>
#include <string.h>

typedef void (*DrawStatic)(QPainter *, const QPointF &, const QStaticText &);

class RetinaSurface : public QObject {
    unsigned long window;
    char path[64];
    retina_buffer *buffer;
    retina_page *page;
    QImage *image;
    unsigned used;
    RetinaSurface *next;
    static RetinaSurface *views;

public:
#ifdef FAJITA_LINUX_739
    QScopedPointer<SettingsImages> icons;
#endif
    explicit RetinaSurface(QGraphicsView *view) : QObject(view), window(0), buffer(0), page(0), image(0), used(0) {
        next = views;
        views = this;
    }
    static RetinaSurface *forView(QGraphicsView *view) {
        for (RetinaSurface *s = views; s; s = s->next)
            if (s->parent() == view)
                return s;
        return new RetinaSurface(view);
    }
    ~RetinaSurface() {
        RetinaSurface **link = &views;
        while (*link != this)
            link = &(*link)->next;
        *link = next;
        if (buffer) {
            munmap(buffer, sizeof *buffer);
            unlink(path);
        }
    }
    bool start(unsigned long id) {
        if (!buffer) {
            snprintf(path, sizeof path, "/tmp/qt-raster-%lu", id);
            int fd = open(path, O_RDWR | O_NOFOLLOW | O_CLOEXEC | O_CREAT | O_EXCL, 0600);
            if (fd < 0)
                return false;
            void *ptr = MAP_FAILED;
            if (!ftruncate(fd, sizeof *buffer))
                ptr = mmap(0, sizeof *buffer, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
            close(fd);
            if (ptr == MAP_FAILED) {
                unlink(path);
                return false;
            }
            buffer = static_cast<retina_buffer *>(ptr);
            window = id;
        }
        if (window != id)
            return false;
        page = &buffer->pages[(buffer->published+1) & 1];
        __atomic_add_fetch(&page->serial, 1, __ATOMIC_SEQ_CST);
        page->owner = getpid();
        page->width = page->height = page->type = 0;
        page->count = page->calls = page->flags = used = 0;
        image = 0;
        return true;
    }

    bool take(QPainter *p, const QPointF &origin, const QStaticText &text, DrawStatic native) {
        ++page->calls;
        if (!p->isActive() || p->compositionMode() != QPainter::CompositionMode_SourceOver ||
            p->pen().brush().style() != Qt::SolidPattern)
            return false;
        QPaintDevice *device = p->paintEngine()->paintDevice();
        if (!device)
            return false;
        page->type = device->devType();
        page->width = device->width();
        page->height = device->height();
        if (device->devType() != QInternal::Image || device->width() != RX || device->height() != RY)
            return false;
        QImage *surface = static_cast<QImage *>(device);
        if ((image && image != surface) || surface->depth() != 32 || surface->bytesPerLine() != RX*4 || page->count == MAX_RUNS)
            return false;
        image = surface;
        QTransform matrix = p->deviceTransform();
        if (!matrix.isAffine() || matrix.m11() != 0 || matrix.m22() != 0 ||
            matrix.m12() != -1 || matrix.m21() != 1)
            return false;
        page->flags |= 1;
        // Never prepare or resize the application's QStaticText. Its
        // layout and cache belong exclusively to the normal Qt draw.
        QStaticText scratch(text.text());
        scratch.setTextFormat(text.textFormat());
        scratch.setTextOption(text.textOption());
        scratch.setTextWidth(text.textWidth());
        scratch.prepare(matrix * QTransform::fromScale(2, 2), p->font());
        QRect r = matrix.mapRect(QRectF(origin, scratch.size())).toAlignedRect()
            .adjusted(-2, -2, 2, 2).intersected(surface->rect());
        if (r.isEmpty() || r.width() * r.height() > int(MAX_PIXELS-used))
            return false;
        page->flags |= 2;
        // Preserve the original background before Qt paints exactly once.
        // After this point even an unavailable 2x target is a handled draw.
        uint32_t *base = page->base + r.y()*RX + r.x();
        const int stride = RX*4;
        const int bytes = r.width()*4;
        const uchar *before = surface->constScanLine(r.y()) + 4*r.x();
        for (int y = 0; y < r.height(); ++y)
            memcpy(base+y*RX, before+y*stride, bytes);
        native(p, origin, text);
        page->flags |= 4;

        RasterCores cores(page->flags);
        // Qt's text width often spans a whole row. In X orientation the
        // unpainted left/right margins are contiguous runs of scanlines.
        const uchar *after = surface->constScanLine(r.y()) + 4*r.x();
        int first, end;
        if (!ink_rows(reinterpret_cast<const uchar *>(base), after, bytes, r.height(), stride, first, end))
            return true;
        r = QRect(r.x(), r.y()+first, r.width(), end-first);
        base += first*RX;
        after += first*stride;
        uint32_t *pixels = page->pixels + 4*used;
        QImage high(reinterpret_cast<uchar *>(pixels), r.width()*2, r.height()*2, surface->format());
        if (high.isNull())
            return true;
        for (int y = 0; y < r.height(); ++y) {
            uint32_t *dst = pixels + y*4*r.width();
            for (int x = 0; x < r.width(); ++x)
                dst[2*x] = dst[2*x+1] = base[y*RX+x];
            memcpy(dst+r.width()*2, dst, r.width()*8);
        }
        QPainter target(&high);
        if (!target.isActive())
            return true;
        target.setRenderHints(p->renderHints());
        target.setFont(p->font());
        target.setPen(p->pen());
        target.setOpacity(p->opacity());
        target.setWorldTransform(matrix * QTransform::fromTranslate(-r.x(),-r.y()) *
                                 QTransform::fromScale(2,2));
        if (p->hasClipping())
            target.setClipRegion(p->clipRegion());
        native(&target, origin, scratch);
        target.end();
        if (!matches_ink(reinterpret_cast<const uchar *>(base), after, high.constBits(),
                         r.width(), r.height(), stride))
            return true;
        retina_run &run = page->runs[page->count++];
        run.x = r.x();
        run.y = r.y();
        run.w = r.width();
        run.h = r.height();
        run.valid = 1;
        used += r.width()*r.height();
        for (int y = 0; y < r.height(); ++y)
            memcpy(base+y*RX, after+y*stride, bytes);
        return true;
    }

    void validate() {
        if (image && page->count) {
            for (unsigned i=0; i<page->count; ++i) {
                retina_run &r = page->runs[i];
                for (unsigned y=r.y; y<r.y+r.h; ++y)
                    if (memcmp(page->base+y*RX+r.x, image->constScanLine(y)+4*r.x, r.w*4)) {
                        r.valid = 0;
                        page->flags |= 8;
                        break;
                    }
            }
            memcpy(page->base, image->constBits(), RX*RY*4);
        }
    }

    // Keep the page private until the paint thread's mask is restored.
    void publish(unsigned restore) {
        page->flags |= restore;
        __atomic_add_fetch(&page->serial, 1, __ATOMIC_RELEASE);
        __atomic_add_fetch(&buffer->published, 1, __ATOMIC_RELEASE);
    }
};
RetinaSurface *RetinaSurface::views;
static RetinaSurface *painting;
void QPainter::drawStaticText(const QPointF &pos, const QStaticText &text) {
    static DrawStatic draw = reinterpret_cast<DrawStatic>(dlsym(RTLD_NEXT,
        "_ZN8QPainter14drawStaticTextERK7QPointFRK11QStaticText"));
    if (!draw)
        _exit(126);
    if (device() && device()->devType() == QInternal::Widget && painting && active &&
        device() == active->surface && painting->take(this, pos, text, draw))
        return;
    draw(this, pos, text);
}
