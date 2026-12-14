/* PR1.3 Home passes explicitly shared XComposite pixmaps to a textured
 * fillPath. A cacheKey alone cannot detect a draw by the owning application.
 * Watch each named pixmap independently and keep only the filtered texture.
 * Qt still draws the real path, clip, opacity and press feedback. */
#include "card_wire.h"
#include "canvas.h"
#include <poll.h>
#include <string.h>
#include <QBrush>
#include <QApplication>
#include <QGraphicsView>
#include <QCoreApplication>
#include <QElapsedTimer>
#include <QImage>
#include <QPainter>
#include <QPainterPath>
#include <QPaintEngine>
#include <QPixmap>
#include <QThread>
#include <QThreadPool>
#include <QRunnable>
#include <QAtomicInt>
#include <QX11Info>
#include <dlfcn.h>
#include <stdlib.h>
#include <unistd.h>

/* The locked Qt SDK provides the opaque display type but no X headers. */
extern "C" {
Display *XOpenDisplay(const char *);
int XCloseDisplay(Display *);
int XSync(Display *, int);
int XPending(Display *);
int XDamageQueryExtension(Display *, int *, int *);
int XDamageQueryVersion(Display *, int *, int *);
unsigned long XDamageCreate(Display *, unsigned long, int);
void XDamageSubtract(Display *, unsigned long, unsigned long, unsigned long);
#ifdef UI_CHECK
unsigned long XInternAtom(Display *, const char *, int);
int XChangeProperty(Display *, unsigned long, unsigned long, unsigned long,
                    int, int, const unsigned char *, int);
#endif
}

static int channel = -1;
__attribute__((constructor)) static void local_only() {
    unsetenv("LD_PRELOAD");
    channel = card_endpoint();
}

namespace {
/* The original GL switcher assumes a clean viewport at each opacity
 * change. On the X11 raster path a small dirty rect can leave an old dimmed
 * thumbnail behind the shrinking close button. Set up the real portrait
 * scene when Home first names an application pixmap, after its own setup. */
static void repaint_cards() {
    foreach (QWidget *w, QApplication::allWidgets()) {
        if (!w->isWindow() || w->size() != QSize(CANVAS_W, CANVAS_H))
            continue;
        QGraphicsView *view = qobject_cast<QGraphicsView *>(w);
        if (view && view->viewportUpdateMode() != QGraphicsView::FullViewportUpdate) {
            view->setViewportUpdateMode(QGraphicsView::FullViewportUpdate);
            view->setBackgroundBrush(Qt::black);
        }
    }
}

/* Only the GUI issues requests. It either reads both replies or hands
 * them to the background layout check before issuing another request. */
static uint32_t sequence;
#ifdef UI_CHECK
static unsigned long accepted, missed, shared_inputs, native_paints;
#endif
static uint32_t request_preview(unsigned long id, int layout) {
    uint32_t discarded;
    for (int i = 0; i < 2; ++i)
        if (recv(channel, &discarded, sizeof discarded, MSG_DONTWAIT | MSG_TRUNC) <= 0)
            break;
    if (!++sequence)
        ++sequence;
    card_request request = {sequence, id, static_cast<uint32_t>(layout)};
    if (send(channel, &request, sizeof request, MSG_NOSIGNAL | MSG_DONTWAIT) != sizeof request)
        return 0;
    return request.ticket;
}

static bool receive_part(void *data, size_t size, uint32_t ticket, const QElapsedTimer &timer,
                         int deadline) {
    pollfd p = {channel, POLLIN, 0};
    if (!ticket)
        return false;
    /* A late reply may arrive between draining the socket and sending
     * the next request. Never give it a second polling budget. */
    for (int i = 0; i < 3; ++i) {
        int remaining = qMax<qint64>(0, deadline - timer.elapsed());
        if (poll(&p, 1, remaining) <= 0 || p.revents != POLLIN)
            return false;
        int part = card_part(channel, ticket, data, size);
        if (part)
            return part > 0;
    }
    return false;
}

static int layout_for(const QSize &size, const QTransform &transform, int flags, int y) {
    if (size != QSize(CARD_WIDTH, CARD_HEIGHT) || !(flags & QPainter::SmoothPixmapTransform))
        return -1;
    int layout = (transform.dy() == 0 ? 0 : CARD_CROPPED) | (y == card_origin(0) ? 0 : CARD_SECOND);
    if (y != card_origin(layout))
        return -1;
    int crop = card_crop(layout);
    QTransform expected;
    expected.scale(qreal(CARD_WIDTH)/480, qreal(CARD_HEIGHT)/(854 - crop));
#ifdef WITH_MCOMPOSITOR
    expected.rotate(90);
    expected.translate(-crop, 0);
#else
    expected.translate(0, -crop);
#endif
    return transform == expected ? layout : -1;
}

static QImage filter_image(const QImage &image, const QTransform &mapping, int flags, int y) {
    if (image.format() != QImage::Format_RGB32)
        return QImage();
    /* The ARM Qt painter samples in device coordinates. Moving the paint
     * to y=0 changes fractional ties even for an integer translation. */
#ifdef WITH_MCOMPOSITOR
    // X advances in fixed point from the first texel for both rows.
    // The Y origin controls rounding of the tiled texture in each column.
    QImage preview(CARD_PITCH, y, QImage::Format_RGB32);
#else
    QImage preview(CARD_PITCH, y + CARD_ROWS, QImage::Format_RGB32);
#endif
    if (preview.isNull())
        return QImage();
    QPainter painter(&preview);
    if (!painter.isActive())
        return QImage();
    QBrush pattern(image);
    pattern.setTransform(mapping);
    painter.setRenderHints(QPainter::RenderHints(flags));
#ifdef WITH_MCOMPOSITOR
    painter.translate(0, y);
    painter.rotate(-90);
#else
    painter.translate(0, y);
#endif
    painter.fillRect(0, 0, CARD_WIDTH, CARD_HEIGHT, pattern);
    painter.end();
#ifdef WITH_MCOMPOSITOR
    return preview.copy(0, y-CARD_ROWS, CARD_PITCH, CARD_ROWS);
#else
    return preview.copy(0, y, CARD_PITCH, CARD_ROWS);
#endif
}

/* The copied X11 image is immutable until this paint finishes. Use the
 * renderer's owner-only segment on Linux. The cached brush owns a separate
 * filtered copy. If attachment fails, the original Qt transfer still works. */
static QImage raster_preview(const QPixmap &source, const QTransform &mapping, int flags, int y,
                             int segment) {
    const uchar *bytes = static_cast<const uchar *>(card_pixels(segment));
    if (bytes) {
        QImage result = filter_image(QImage(bytes, CANVAS_W, CANVAS_H, QImage::Format_RGB32), mapping, flags, y);
        shmdt(bytes);
        if (!result.isNull()) {
#ifdef UI_CHECK
            ++shared_inputs;
#endif
            return result;
        }
    }
    return filter_image(source.toImage(), mapping, flags, y);
}

bool on_gui_thread() {
    return QCoreApplication::instance() && QCoreApplication::instance()->thread() == QThread::currentThread();
}

/* When a layout first enters the viewport, let the original painter
 * draw the clipped path. One pool task compares the whole GPU preview
 * with the original raster engine on the same immutable snapshot. Only
 * QImage paints here. No X connection, pixmap or widget crosses threads. */
struct LayoutCheck : public QRunnable {
    enum Result { Pending, Unavailable, Exact, Different };
    static QAtomicInt result;
    uint32_t ticket;
    QTransform mapping;
    int flags, y;

    LayoutCheck(uint32_t t, const QTransform &m, int f, int origin)
        : ticket(t), mapping(m), flags(f), y(origin) {}

    Result compare() const {
        QElapsedTimer timer;
        timer.start();
        int32_t segment;
        if (!receive_part(&segment, sizeof segment, ticket, timer, 16))
            return Unavailable;
        const uchar *bytes = static_cast<const uchar *>(card_pixels(segment));
        if (!bytes)
            return Unavailable;
        QImage qt = filter_image(QImage(bytes, CANVAS_W, CANVAS_H, QImage::Format_RGB32), mapping, flags, y);
        shmdt(bytes);
        QImage gpu(CARD_PITCH, CARD_ROWS, QImage::Format_RGB32);
        if (qt.isNull() || gpu.isNull() || !receive_part(gpu.bits(), CARD_BYTES, ticket, timer, 32))
            return Unavailable;
        return memcmp(qt.constBits(), gpu.constBits(), CARD_BYTES) ? Different : Exact;
    }

    void run() {
        result.fetchAndStoreRelease(compare());
    }
};

QAtomicInt LayoutCheck::result(LayoutCheck::Pending);
static int checking = -1;
static LayoutCheck::Result verdict[CARD_LAYOUTS];

/* GUI only. The worker releases the socket and the snapshot together.
 * Cache hits remain available while another layout is being checked. */
static void collect_check() {
    if (checking < 0)
        return;
    int outcome = LayoutCheck::result.fetchAndAddAcquire(0);
    if (outcome != LayoutCheck::Pending) {
        verdict[checking] = static_cast<LayoutCheck::Result>(outcome);
        checking = -1;
    }
}

static bool defer_filter(int mode, unsigned long id, const QTransform &mapping, int flags, int y) {
    if (checking >= 0)
        return true;
    if (channel < 0 || verdict[mode] != LayoutCheck::Pending)
        return false;
    uint32_t ticket = request_preview(id, mode);
    if (!ticket) {
        verdict[mode] = LayoutCheck::Unavailable;
        return false;
    }
    checking = mode;
    LayoutCheck::result.fetchAndStoreRelaxed(LayoutCheck::Pending);
    QThreadPool::globalInstance()->start(new LayoutCheck(ticket, mapping, flags, y));
    return true;
}

#ifdef UI_CHECK
enum Paint { Cached, Filtered, Native };
static void count(Paint kind, bool changed) {
    static unsigned long hits, builds, invalidated;
    hits += kind == Cached;
    builds += kind == Filtered;
    invalidated += kind == Filtered && changed;
    native_paints += kind == Native;
    unsigned long exact = 0, different = 0, unavailable = 0;
    for (int i = 0; i < CARD_LAYOUTS; ++i) {
        exact += verdict[i] == LayoutCheck::Exact;
        different += verdict[i] == LayoutCheck::Different;
        unavailable += verdict[i] == LayoutCheck::Unavailable;
    }
    unsigned long totals[] = {hits, builds, invalidated, accepted, missed, different,
                              shared_inputs + exact + different, exact, unavailable, native_paints};
    Display *d = QX11Info::display();
    static unsigned long prop = XInternAtom(d, "_FAJITA_CARD_COUNTS", false);
    XChangeProperty(d, QX11Info::appRootWindow(), prop, 6 /* CARDINAL */, 32, 0,
                    reinterpret_cast<const unsigned char *>(totals), 10);
}
#endif

struct Card {
    qint64 key;
    Display *display;
    unsigned long damage, id;
    int layout;
    QBrush texture;
    int hints;

    Card(qint64 k, unsigned long pixmap)
        : key(k), display(XOpenDisplay(NULL)), damage(0), id(pixmap), layout(-1), hints(0) {
        int first, error, major, minor;
        if (display && XDamageQueryExtension(display, &first, &error) &&
            XDamageQueryVersion(display, &major, &minor) && major >= 1)
            damage = XDamageCreate(display, pixmap, 3 /* XDamageReportNonEmpty */);
    }

    ~Card() {
        if (display)
            XCloseDisplay(display);
    }

    const QBrush *filtered(const QPixmap &source, int mode, const QTransform &mapping, int flags) {
        if (!damage)
            return NULL;
        int y = card_origin(mode);
        collect_check();
        bool changed = layout >= 0 && XPending(display);
        if (!changed && layout == mode && hints == flags) {
#ifdef UI_CHECK
            count(Cached, false);
#endif
            return &texture;
        }
        if (defer_filter(mode, id, mapping, flags, y)) {
#ifdef UI_CHECK
            count(Native, false);
#endif
            return NULL;
        }
        /* This connection receives only damage for one pixmap. Drop old
         * notices before clearing, then order the clear before Qt's read on
         * the other connection. Keep any new notice arriving during the read. */
        layout = -1;
        XSync(display, true);
        XDamageSubtract(display, damage, 0, 0);
        XSync(display, false);
        QImage preview;
        int32_t segment = -1;
        if (verdict[mode] == LayoutCheck::Exact) {
            QElapsedTimer timer;
            timer.start();
            uint32_t ticket = request_preview(id, mode);
            if (!receive_part(&segment, sizeof segment, ticket, timer, 4))
                segment = -1;
            preview = QImage(CARD_PITCH, CARD_ROWS, QImage::Format_RGB32);
            /* The two waits share one budget. Late work cannot supply
             * pixels for a newer request, even after a cache eviction. */
            if (segment < 0 || preview.isNull() ||
                !receive_part(preview.bits(), CARD_BYTES, ticket, timer, 8))
                preview = QImage();
#ifdef UI_CHECK
            if (preview.isNull())
                ++missed;
            else
                ++accepted;
#endif
        }
        if (preview.isNull())
            preview = raster_preview(source, mapping, flags, y, segment);
        if (preview.isNull())
            return NULL;
        texture = QBrush(preview);
#ifdef WITH_MCOMPOSITOR
        // Inverse of the device turn. Only integer translation remains.
        texture.setTransform(QTransform(0, 1, -1, 0, CARD_WIDTH, 0));
#endif
        layout = mode;
        hints = flags;
#ifdef UI_CHECK
        count(Filtered, changed);
#endif
        return &texture;
    }
};

/* Bounded independently of the number or lifetime of applications. Qt's
 * private library is loaded only in Home. It never owns the source pixmap. */
Card *cards[6];

const QBrush *preview(QPainter *painter, const QPainterPath &path, const QBrush &brush) {
    if (brush.style() != Qt::TexturePattern || !painter->isActive() || !on_gui_thread() ||
        painter->paintEngine()->type() != QPaintEngine::Raster || !painter->brushOrigin().isNull())
        return NULL;
    const QTransform &device = painter->deviceTransform();
    if (device.dx() != qRound(device.dx()) || device.dy() != qRound(device.dy()))
        return NULL;
#ifdef WITH_MCOMPOSITOR
    if (!device.isAffine() || device.m11() != 0 || device.m12() != -1 ||
        device.m21() != 1 || device.m22() != 0)
        return NULL;
    if (device.dx() != 60 && device.dx() != 448)
        return NULL;
#else
    if (device.type() > QTransform::TxTranslate)
        return NULL;
#endif
    int origin = qRound(device.dy());
    QRectF rect = path.boundingRect();
    if (!rect.topLeft().isNull() || rect.width() <= 0 || rect.width() > 240 ||
        rect.height() <= 0 || rect.height() > 400 || rect.size() != QSizeF(rect.size().toSize()))
        return NULL;
    QTransform mapping = brush.transform();
    int mode = layout_for(rect.size().toSize(), mapping, painter->renderHints(), origin);
    if (mode < 0)
        return NULL;
    QPixmap pix = brush.texture();
    for (unsigned i = 0; i < sizeof cards / sizeof *cards; ++i)
        if (cards[i] && cards[i]->key == pix.cacheKey())
            return cards[i]->filtered(pix, mode, mapping, painter->renderHints());
    return NULL;
}
}

QPixmap QPixmap::fromX11Pixmap(Qt::HANDLE id, ShareMode mode) {
    typedef QPixmap (*Native)(Qt::HANDLE, ShareMode);
    static Native native = reinterpret_cast<Native>(dlsym(RTLD_NEXT, "_ZN7QPixmap13fromX11PixmapEmNS_9ShareModeE"));
    if (!native)
        _exit(126);
    QPixmap pix = native(id, mode);
    if (mode == ExplicitlyShared && pix.width() == CANVAS_W && pix.height() == CANVAS_H &&
        !pix.hasAlphaChannel() && on_gui_thread()) {
        repaint_cards();
        static unsigned next;
        Card *&slot = cards[next++ % (sizeof cards / sizeof *cards)];
        delete slot;
        slot = new Card(pix.cacheKey(), id);
    }
    return pix;
}

void QPainter::fillPath(const QPainterPath &path, const QBrush &brush) {
    typedef void (*Native)(QPainter *, const QPainterPath &, const QBrush &);
    static Native native = reinterpret_cast<Native>(dlsym(RTLD_NEXT,
        "_ZN8QPainter8fillPathERK12QPainterPathRK6QBrush"));
    if (!native)
        _exit(126);
    const QBrush *cached = preview(this, path, brush);
    native(this, path, cached ? *cached : brush);
}
