/* Single contact for the stock ARM Qt 4 pan recognizer.
 *
 * Xvfb forwards core pointer coordinates but lacks a physical multitouch
 * device. Feed those points to Qt's own X11 touch translator as well.
 * Leave button handling and all gesture decisions to the original widgets.
 */
#include <QApplication>
#ifdef WITH_RETAIL_UI
#include <QGraphicsView>
#endif
#include <QInputContext>
#include <QInputContextFactory>
#include <QInputContextPlugin>
#include <QMouseEvent>
#include <QPointer>
#include <QTouchEvent>
#include <QWidget>
#include <stdio.h>

// This library is linked without a host or target C runtime startup object.
// Give __cxa_atexit a per-DSO identity for the Qt plug-in's static QPointer.
extern "C" {
__attribute__((visibility("hidden"))) void *__dso_handle = &__dso_handle;
}

// Exported in the pinned Harmattan QtGui 4.7.4, not a portable Qt API.
extern void qt_translateRawTouchEvent(QWidget *, QTouchEvent::DeviceType,
                                      const QList<QTouchEvent::TouchPoint> &);

class ContactPlugin : public QInputContextPlugin {
    QPointer<QWidget> window;
    bool translating;
    int moves;
    QPoint previous;

    bool eventFilter(QObject *receiver, QEvent *event) {
#if defined(WITH_RETAIL_UI) && !defined(WITH_MCOMPOSITOR)
        // PR1.3 Home pre-rotates this view for the N9 compositor. Our X
        // root is already portrait. Keep the original scene and hit tests.
        if (!translating && receiver->isWidgetType() &&
            (event->type() == QEvent::Show || event->type() == QEvent::Resize ||
             event->type() == QEvent::WindowTitleChange)) {
            QWidget *w = static_cast<QWidget *>(receiver);
            if (w->isWindow() && w->windowTitle() == QLatin1String("Quick Launch Bar")) {
                QGraphicsView *view = qobject_cast<QGraphicsView *>(w);
                if (view) {
                    translating = true;
                    view->resetTransform();
                    view->setFixedSize(480, 160);
                    view->move(0, 854 - 160);
                    translating = false;
                }
            }
        }
#endif
        if (translating || !event->spontaneous() || !receiver->isWidgetType())
            return false;
        QEvent::Type kind = event->type();
        bool push = kind == QEvent::MouseButtonPress || kind == QEvent::MouseButtonDblClick;
        bool lift = kind == QEvent::MouseButtonRelease;
        if (!push && !lift && kind != QEvent::MouseMove)
            return false;
        QMouseEvent *mouse = static_cast<QMouseEvent *>(event);
        if ((push || lift) && mouse->button() != Qt::LeftButton)
            return false;
        if (push) {
            if (window)
                return false;
            window = static_cast<QWidget *>(receiver)->window();
            moves = 0;
        } else if (!window || (!lift && (!(mouse->buttons() & Qt::LeftButton) ||
                                         previous == mouse->globalPos()))) {
            return false;
        }
        previous = mouse->globalPos();
        Qt::TouchPointState state = push   ? Qt::TouchPointPressed
                                    : lift ? Qt::TouchPointReleased
                                           : Qt::TouchPointMoved;
        if (state == Qt::TouchPointMoved)
            ++moves;
        QTouchEvent::TouchPoint point(0);
        point.setState(state | Qt::TouchPointPrimary);
        point.setScreenPos(previous);
        point.setNormalizedPos(QPointF(previous.x() / 479.0f, previous.y() / 853.0f));
        QList<QTouchEvent::TouchPoint> points;
        points.append(point);
        translating = true;
        qt_translateRawTouchEvent(window, QTouchEvent::TouchScreen, points);
        translating = false;
        if (lift) {
#ifdef DIAGNOSTIC
            if (moves)
                fprintf(stderr, "TOUCH_BRIDGE moves=%d\n", moves);
#endif
            window = 0;
        }
        return false;
    }

  public:
    ContactPlugin() : translating(false), moves(0) {}
    QStringList keys() const { return QStringList(QLatin1String("FajitaTouch")); }
    QStringList languages(const QString &) { return QStringList(); }
    QString displayName(const QString &) { return QLatin1String("FajitaTouch"); }
    QString description(const QString &) { return QLatin1String("Harmattan single contact"); }
    QInputContext *create(const QString &key) {
        if (key.compare(QLatin1String("FajitaTouch"), Qt::CaseInsensitive))
            return 0;
        QInputContext *context = QInputContextFactory::create(QLatin1String("MInputContext"), qApp);
        if (context) {
            qApp->installEventFilter(this);
#ifdef DIAGNOSTIC
            fprintf(stderr, "TOUCH_BRIDGE ready\n");
#endif
        }
        return context;
    }
};

Q_EXPORT_PLUGIN2(fajitatouch, ContactPlugin)
