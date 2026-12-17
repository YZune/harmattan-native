/* Only the fixed offline replay can request one comparison per window.
 * Keep the real viewport, item geometry, orientation and input untouched.
 * Render both sizes from the same PR1.3 scene on its owning GUI thread. */
#include <fcntl.h>
#include <stdio.h>
#include <QPicture>
#include <QTimerEvent>

class DensityView : public QObject {
    QGraphicsView *view;
    int tick;

    bool sample(int fd, int scale) {
        const QRect area = view->viewport()->rect();
        QSize size = area.size() * scale;
        if (scale == 2)
            size.transpose();
        QImage output(size, QImage::Format_RGB32);
        if (output.isNull())
            return false;
        output.fill(0xff000000);
        output.setDotsPerMeterX(qRound(view->viewport()->logicalDpiX() / 0.0254));
        output.setDotsPerMeterY(qRound(view->viewport()->logicalDpiY() / 0.0254));
        QPainter painter(&output);
        if (!painter.isActive())
            return false;
        painter.setRenderHints(view->renderHints());
        if (scale == 1) {
            view->render(&painter, QRectF(area), area, Qt::IgnoreAspectRatio);
        } else {
            // Record Qt drawing commands at the original logical size.
            // Scaling the view itself can drop large labels and stretch
            // cached text. Replay into a portrait raster at panel density.
            QPicture picture;
            QPainter record(&picture);
            if (!record.isActive())
                return false;
            record.setRenderHints(view->renderHints());
            view->render(&record, QRectF(area), area, Qt::IgnoreAspectRatio);
            if (!record.end())
                return false;
            painter.setWorldTransform(QTransform(0, 2, -2, 0, size.width(), 0));
            if (!picture.play(&painter))
                return false;
        }
        painter.end();
        return write(fd, output.constBits(), output.byteCount()) == output.byteCount();
    }

    void timerEvent(QTimerEvent *event) {
        if (event->timerId() != tick || !view->isVisible() || !view->scene() ||
            view->viewport()->size() != QSize(854, 480))
            return;
        unsigned long id = view->window()->internalWinId();
        char request[64], staging[64], result[64];
        snprintf(request, sizeof request, "/run/density-%lu", id);
        if (!id || access(request, F_OK))
            return;
        killTimer(tick);
        snprintf(staging, sizeof staging, "/tmp/density-%lu.part", id);
        snprintf(result, sizeof result, "/tmp/density-%lu.ready", id);
        int fd = open(staging, O_CREAT | O_EXCL | O_WRONLY | O_NOFOLLOW | O_CLOEXEC, 0600);
        if (fd < 0)
            return;
        bool ok = sample(fd, 1) && sample(fd, 2);
        if (!close(fd) && ok)
            rename(staging, result);
    }

public:
    explicit DensityView(QGraphicsView *v) : QObject(v), view(v), tick(startTimer(80)) {}
};
