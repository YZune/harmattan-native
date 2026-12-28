// SPDX-License-Identifier: GPL-2.0-or-later
// ARM Qt 4 and Xlib ABI bridge. PID 1 checks the result, maps it to the
// physical display and owns both processes. There is no window manager.
#include <QtGui/QApplication>
#include <QtGui/QDesktopWidget>
#include <QtGui/QLabel>
#include <QtGui/QX11Info>
#include <QtGui/QImage>
#include <QtGui/QPixmap>
#include <QtGui/QTransform>
#include <stdio.h>

#ifdef ASTONC_MOVIE
#include <QtGui/QGraphicsScene>
#include <QtGui/QGraphicsView>
#include <QtGui/QMovie>
#endif

#ifdef ASTONC_TOUCH
#include <QtGui/QMouseEvent>
#include <unistd.h>

// Observe Qt's own delivery without consuming, generating or interpreting
// any input. The receiver in Rust validates and counts complete contacts.
class Delivery : public QObject {
public:
    bool eventFilter(QObject *, QEvent *event) {
        switch (event->type()) {
        case QEvent::MouseButtonPress:
        case QEvent::MouseButtonDblClick:
        case QEvent::MouseMove:
        case QEvent::MouseButtonRelease: {
            QMouseEvent *e = static_cast<QMouseEvent *>(event);
            const int sample[] = { e->type(), e->spontaneous(), e->x(), e->y() };
            if (write(STDOUT_FILENO, sample, sizeof sample) != sizeof sample)
                _exit(13);
            break;
        }
        default:
            break;
        }
        return false;
    }
};
#endif

extern "C" {
int XVendorRelease(Display *);
int XQueryExtension(Display *, const char *, int *, int *, int *);
int XDefaultDepth(Display *, int);
unsigned long XDefaultRootWindow(Display *);
}

int main(int argc, char **argv)
{
    QApplication::setGraphicsSystem(QLatin1String("raster"));
    QApplication app(argc, argv);
    QPixmap image(QLatin1String("/usr/share/backgrounds/Blue lights.jpg"), "JPG");
    if (image.isNull())
        return 10;
    QLabel label(0, Qt::FramelessWindowHint);
    label.setPixmap(image.transformed(QTransform().rotate(-90)));
    label.setGeometry(app.desktop()->screenGeometry());
    label.show();
    QApplication::syncX();
    app.processEvents();
    label.repaint();
    app.processEvents();
    QApplication::syncX();

    Display *dpy = QX11Info::display();
    int op, event, error;
    const int xi = XQueryExtension(dpy, "XInputExtension", &op, &event, &error);
    const QImage frame = QPixmap::grabWindow(XDefaultRootWindow(dpy))
                             .toImage().convertToFormat(QImage::Format_RGB32);
    if (frame.isNull())
        return 11;
    fprintf(stdout, "QTGUI %s %d %d %d %d %d %d %d %d %d %d %d\n", qVersion(),
            XVendorRelease(dpy), XDefaultDepth(dpy, 0), xi, image.width(), image.height(),
            label.isVisible(), label.width(), label.height(),
            frame.width(), frame.height(), frame.bytesPerLine());
    if (fwrite(frame.bits(), 1, frame.byteCount(), stdout) != size_t(frame.byteCount())
        || fflush(stdout))
        return 12;
#ifdef ASTONC_MOVIE
    // The original Maps calibration asset supplies all frames and delays.
    // Keep its native size and compensate for the portrait scanout rotation.
    QMovie movie(QLatin1String("/usr/share/ovi/connector/map/images/layout/calibrationAnimation.gif"));
    if (!movie.isValid())
        return 14;
    QGraphicsScene scene;
    QLabel *clip = new QLabel;
    clip->setFixedSize(84, 84);
    clip->setMovie(&movie);
    scene.addWidget(clip);
    QGraphicsView view(&scene, &label);
    view.setFrameStyle(QFrame::NoFrame);
    view.setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    view.setVerticalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    view.setSceneRect(0, 0, 84, 84);
    view.rotate(-90);
    view.setGeometry((label.width() - 84) / 2, (label.height() - 84) / 2, 84, 84);
    view.show();
    movie.start();
#endif
#ifdef ASTONC_TOUCH
    Delivery delivery;
    label.installEventFilter(&delivery);
#endif
    return app.exec();
}
