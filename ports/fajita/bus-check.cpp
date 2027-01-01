/* One-shot ARM32 observer. Use the same Qt 4 connections as retail clients.
 * Address the miner by its unique name so a probe cannot activate it. */
#include <QCoreApplication>
#include <QDBusConnectionInterface>
#include <QDBusReply>
#include <stdio.h>
#include <unistd.h>
#include "session_bus.h"
#ifdef PR13_UPSTART
#include <QPluginLoader>
#include <QLibrary>

#ifdef WCN739_ONLINE
#include <contextsubscriber/contextproperty.h>
#include <QCryptographicHash>
#include <QMetaEnum>

// The SDK subset has no libcellular headers. Use the same opaque PR1.3
// QObject layout as cellular.cpp and the original enum table at runtime.
namespace Cellular {
class NetworkRegistration : public QObject {
    void *d;
public:
    static const QMetaObject staticMetaObject;
    explicit NetworkRegistration(QObject *);
    virtual ~NetworkRegistration();
    int status() const;
};
}
extern "C" {
void *XOpenDisplay(const char *);
unsigned long XDefaultRootWindow(void *);
void *XGetImage(void *, unsigned long, int, int, unsigned, unsigned, unsigned long, int);
unsigned long XGetPixel(void *, int, int);
int XDestroyImage(void *);
int XCloseDisplay(void *);
}

// Hash only the 20 x 20 Blanco antenna tile at (39,5). Portrait x maps
// to X row 479-x. Never include the clock, operator name or notifications.
static QByteArray antenna() {
    void *display = XOpenDisplay(":0");
    if (!display)
        return "no-display";
    void *tile = XGetImage(display, XDefaultRootWindow(display), 5, 421, 20, 20, ~0UL, 2);
    QByteArray rgb;
    if (tile) {
        for (int y=0; y<20; ++y)
            for (int x=0; x<20; ++x) {
                unsigned long pixel = XGetPixel(tile, y, 19-x);
                rgb.append(char(pixel >> 16));
                rgb.append(char(pixel >> 8));
                rgb.append(char(pixel));
            }
        XDestroyImage(tile);
    }
    XCloseDisplay(display);
    return tile ? QCryptographicHash::hash(rgb, QCryptographicHash::Sha1).toHex() : QByteArray("no-image");
}

#ifdef PR13_SETUP
// MStartup covers the status area. Observe the actual X focus together
// with Sysuid's shared pixmap. Do not activate a missing status service.
extern "C" {
unsigned long XInternAtom(void *, const char *, int);
int XGetWindowProperty(void *, unsigned long, unsigned long, long, long, int, unsigned long,
                       unsigned long *, int *, unsigned long *, unsigned long *, unsigned char **);
int XGetGeometry(void *, unsigned long, unsigned long *, int *, int *, unsigned *, unsigned *, unsigned *, unsigned *);
int XGetInputFocus(void *, unsigned long *, int *);
int XFree(void *);
}

static unsigned long xvalue(void *d, unsigned long w, const char *key) {
    unsigned long atom = XInternAtom(d, key, 1), type, n, after, result = 0;
    unsigned char *value = NULL;
    int format;
    if (w && atom && !XGetWindowProperty(d, w, atom, 0, 1, 0, 0, &type, &format, &n, &after, &value)
        && format == 32 && n == 1 && !after && value)
        result = *(unsigned long *)value;
    if (value)
        XFree(value);
    return result;
}

static QByteArray source_tile(void *d, unsigned long pixmap, int y0) {
    void *tile = XGetImage(d, pixmap, 39, y0+5, 20, 20, ~0UL, 2);
    if (!tile)
        return "no-image";
    QByteArray rgb;
    for (int y=0; y<20; ++y)
        for (int x=0; x<20; ++x) {
            unsigned long pixel = XGetPixel(tile, x, y);
            rgb.append(char(pixel >> 16));
            rgb.append(char(pixel >> 8));
            rgb.append(char(pixel));
        }
    XDestroyImage(tile);
    return QCryptographicHash::hash(rgb, QCryptographicHash::Sha1).toHex();
}

static void wizard_surface(const char *phase) {
    QDBusConnection session = QDBusConnection::sessionBus();
    if (!session.interface())
        return;
    const QString service = QLatin1String("com.meego.core.MStatusBar");
    QString peer = session.interface()->serviceOwner(service).value();
    uint pixmap = 0;
    if (!peer.isEmpty()) {
        QDBusMessage call = QDBusMessage::createMethodCall(peer, QLatin1String("/statusbar"),
                service, QLatin1String("sharedPixmapHandle"));
        QDBusReply<uint> result = session.call(call, QDBus::Block, 1000);
        if (result.isValid() && session.interface()->serviceOwner(service).value() == peer)
            pixmap = result.value();
    }
    void *d = XOpenDisplay(":0");
    if (!d)
        return;
    unsigned long root = XDefaultRootWindow(d), focus = 0, parent;
    unsigned long active = xvalue(d, root, "_NET_ACTIVE_WINDOW");
    int x, y, revert;
    unsigned w=0, h=0, b, depth, pw=0, ph=0;
    XGetInputFocus(d, &focus, &revert);
    if (active)
        XGetGeometry(d, active, &parent, &x, &y, &w, &h, &b, &depth);
    unsigned long status = xvalue(d, root, "_MEEGOTOUCH_STATUSBAR_PROPERTY_WINDOW");
    unsigned long property = xvalue(d, status, "_MEEGOTOUCH_STATUSBAR_PIXMAP");
    if (pixmap && property == pixmap)
        XGetGeometry(d, pixmap, &parent, &x, &y, &pw, &ph, &b, &depth);
    const bool strips = pw == 854 && ph == 72;
    printf("WIZARD phase=%s active=%lu focus=%lu size=%ux%u status=%u equal=%d pixmap=%ux%u a=%s b=%s\n",
           phase, xvalue(d, active, "_NET_WM_PID"), focus > 1 ? xvalue(d, focus, "_NET_WM_PID") : 0,
           w, h, peer.isEmpty() ? 0 : session.interface()->servicePid(peer).value(), pixmap && property == pixmap, pw, ph,
           strips ? source_tile(d, pixmap, 0).constData() : "-",
           strips ? source_tile(d, pixmap, 36).constData() : "-");
    XCloseDisplay(d);
}
#endif

static void observe_cell(const char *phase, QDBusConnectionInterface *info) {
    Cellular::NetworkRegistration network(0);
    ContextProperty reg("Cellular.RegistrationStatus"), service("Cellular.ServiceStatus"), bars("Cellular.SignalBars");
    reg.subscribe();
    service.subscribe();
    bars.subscribe();
    for (int i=0; i<20; ++i) {
        QCoreApplication::processEvents();
        usleep(10000);
    }
    const QMetaObject &meta = Cellular::NetworkRegistration::staticMetaObject;
    const char *key = meta.enumerator(meta.indexOfEnumerator("Status")).valueToKey(network.status());
    const QString context = QLatin1String("com.nokia.csd.ContextProvider");
    uint owner = info->servicePid(info->serviceOwner(context).value()).value();
    bool pixel = !strcmp(phase, "home") || !strcmp(phase, "lost") || !strcmp(phase, "back");
    printf("CELLULAR phase=%s provider=%u client=%s registration=%s service=%s bars=%d tile=%s\n",
           phase, owner, key ? key : "invalid", qPrintable(reg.value().toString()),
           qPrintable(service.value().toString()), bars.value().isValid() ? bars.value().toInt() : -1,
           pixel ? antenna().constData() : "unused");
#ifdef PR13_SETUP
    if (pixel)
        wizard_surface(phase);
#endif
}
#endif

static int lock_plugin() {
    QLibrary bridge(QLatin1String("/usr/lib/libfajita-lock-orientation.so"));
    bridge.setLoadHints(QLibrary::ResolveAllSymbolsHint | QLibrary::ExportExternalSymbolsHint);
    if (!bridge.load())
        return 31;
    QPluginLoader plugin(QLatin1String("/usr/lib/devicelock/liblockui.so"));
    plugin.setLoadHints(QLibrary::ResolveAllSymbolsHint);
    if (!plugin.load())
        return 32;
    QObject *object = plugin.instance();
    if (!object || !object->qt_metacast("com.nokia.devicelock.lockui.PluginInterface/1.0"))
        return 33;
    printf("HAL plugin=%s interface=1 bound=1\n", object->metaObject()->className());
    return 0;
}

/* Query status only. No subscriber identifiers, auto-activation or writes. */
static int hal_services(const char *phase) {
    QDBusConnection bus = QDBusConnection::systemBus();
    QDBusConnectionInterface *info = bus.interface();
    if (!info)
        return 34;
    const char *names[] = {"com.nokia.csd.SIM", "com.nokia.SSC.Modem", "com.nokia.phone.SSC", "com.nokia.mce"};
    uint pids[4];
    for (int i = 0; i < 4; ++i) {
        QDBusReply<QString> owner = info->serviceOwner(QLatin1String(names[i]));
        const char *failure = NULL;
        if (!owner.isValid())
            failure = "owner-unavailable";
        else if (info->serviceUid(owner.value()).value() != 1000)
            failure = "uid";
        else if ((pids[i] = info->servicePid(owner.value()).value()) <= 1)
            failure = "pid";
        else {
            QDBusReply<QString> current = info->serviceOwner(QLatin1String(names[i]));
            if (current.value() != owner.value())
                failure = current.isValid() ? "owner-changed" : "owner-recheck";
        }
        if (failure) {
#ifdef PR13_OVERLAY
            static const char *const roles[] = {"csd-sim", "ssc-modem", "phone-ssc", "mce"};
            printf("HAL owner-check=%s reason=%s\n", roles[i], failure);
#endif
            return 35;
        }
    }
    QDBusReply<bool> net = info->isServiceRegistered(QLatin1String("com.nokia.csd.CSNet"));
#if defined(WCN739_ONLINE) || defined(WCN739_DAILY)
    const QString csnet = QLatin1String("com.nokia.csd.CSNet");
    uint owner = 0;
    QString registration = QLatin1String("none"), service = registration;
    if (!net.isValid())
        return 36;
    if (net.value()) {
        QDBusReply<QString> name = info->serviceOwner(csnet);
        if (!name.isValid() || (owner=info->servicePid(name.value()).value()) != pids[0])
            return 42;
        for (unsigned i=0; i<2; ++i) {
            QDBusMessage get = QDBusMessage::createMethodCall(csnet, QLatin1String("/com/nokia/csd/csnet"),
                QLatin1String("org.freedesktop.DBus.Properties"), QLatin1String("Get"));
            get.setAutoStartService(false);
            get << (i ? csnet : csnet+QLatin1String(".NetworkRegistration"))
                << QString::fromLatin1(i ? "Status" : "RegistrationStatus");
            QDBusReply<QDBusVariant> read = bus.call(get, QDBus::Block, 1500);
            (i ? service : registration) = read.isValid() ? read.value().variant().toString() :
                QLatin1String("unavailable");
        }
#if defined(PR13_SETUP) && !defined(PR13_FRESH)
        // Exercise both aggregate reads used by the network applications.
        // Do not log the returned cell information.
        for (int i=0; i<2; ++i) {
            const char *field = i ? "CellNameDisplayEnabled" : "DataTechnology";
            QDBusMessage all = QDBusMessage::createMethodCall(csnet, QLatin1String("/com/nokia/csd/csnet"),
                QLatin1String("org.freedesktop.DBus.Properties"), QLatin1String("GetAll"));
            all.setAutoStartService(false);
            all << csnet+QLatin1String(i ? ".NetworkCell" : ".RadioAccess");
            QDBusReply<QVariantMap> result = bus.call(all, QDBus::Block, 1500);
            const QVariant value = result.value().value(QLatin1String(field));
            if (!result.isValid() || result.value().size()!=(i ? 6 : 7) ||
                (i ? value.type()!=QVariant::Bool : value.toString()!=QLatin1String("Unknown"))) {
                printf("HAL property-error=%s phase=%s dbus=%d count=%d\n",
                       field, phase, int(result.error().type()), result.value().size());
                return 44+i;
            }
        }
#endif
        if (info->serviceOwner(csnet).value()!=name.value())
            return 43;
    }
#else
    if (!net.isValid() || net.value())
        return 36;
#endif
    QDBusMessage query = QDBusMessage::createMethodCall(QLatin1String("com.nokia.SSC.Modem"),
        QLatin1String("/com/nokia/ssc/modem"), QLatin1String("com.nokia.SSC.Modem"), QLatin1String("GetProperties"));
    query.setAutoStartService(false);
    QDBusReply<QVariantMap> properties = bus.call(query, QDBus::Block, 1500);
    if (!properties.isValid())
        return 37;
    const QVariantMap fields = properties.value();
    QDBusMessage sim = QDBusMessage::createMethodCall(QLatin1String("com.nokia.csd.SIM"),
        QLatin1String("/com/nokia/csd/sim"), QLatin1String("com.nokia.csd.SIM"), QLatin1String("GetSIMStatus"));
    sim.setAutoStartService(false);
    QDBusMessage reply = bus.call(sim, QDBus::Block, 1500);
    const char *status = "ModemNotReady";
#if defined(WCN739_ONLINE) || defined(WCN739_DAILY)
    if (reply.type() == QDBusMessage::ReplyMessage) {
        QDBusReply<QString> state = reply;
        if (!state.isValid())
            return 40;
        if (state.value() == QLatin1String("Ok"))
            status = "Ok";
#ifdef WCN739_DAILY
        else if (state.value() == QLatin1String("PINRequired"))
            status = "PINRequired";
        else if (state.value() == QLatin1String("PUKRequired"))
            status = "PUKRequired";
#endif
        else
            return 40;
    } else
#endif
    if (reply.type() != QDBusMessage::ErrorMessage ||
        reply.errorName() != QLatin1String("com.nokia.csd.SIM.Error.ModemNotReady")) {
#if defined(PR13_SETUP) && !defined(PR13_FRESH) && defined(WCN739_ONLINE)
        // Keep the failed call. Record only protocol categories and the
        // existing service PIDs. No reply bodies or subscriber details.
        const char *category = "other";
        const char *errors[] = {"ServiceBusy", "DataNotAvailable", "NotReady", "NotAllowed",
                                "Restricted", "NoSIM", "ModemError", "Failed", NULL};
        for (int i=0; errors[i]; ++i)
            if (reply.errorName() == QLatin1String("com.nokia.csd.SIM.Error.") + QString::fromLatin1(errors[i]))
                category = errors[i];
        printf("HAL sim-error=%s phase=%s dbus=%d sim=%u csnet=%u properties=%d/%d\n", category, phase,
               int(QDBusError(reply).type()), pids[0], owner, registration != QLatin1String("unavailable"),
               service != QLatin1String("unavailable"));
#endif
        return 38;
    }
    QDBusMessage radio = QDBusMessage::createMethodCall(QLatin1String("com.nokia.mce"),
        QLatin1String("/com/nokia/mce/request"), QLatin1String("com.nokia.mce.request"),
        QLatin1String("get_radio_states"));
    radio.setAutoStartService(false);
    QDBusReply<uint> radios = bus.call(radio, QDBus::Block, 1500);
#if defined(WCN739_RESIDENT) && defined(PR13_OVERLAY)
    const uint expected = 7; // locked retail defaults, master, cellular and WLAN
#elif defined(WCN739_RESIDENT)
    const uint expected = 1; // boot and USB rehearsal, before any local grant
#elif defined(PR13_BLUETOOTH) && defined(WCN739_DAILY)
    const uint expected = 15; // master, cellular, WLAN and Bluetooth
#elif defined(PR13_BLUETOOTH)
    const uint expected = 11; // master, cellular, Bluetooth
#elif defined(WCN739_DAILY)
    const uint expected = 7; // original master, cellular and WLAN
#elif defined(PR13_LIVE_ICD)
    const uint expected = 5; // master and WLAN
#elif defined(WCN739_ONLINE)
    const uint expected = 3; // master and cellular, no WLAN
#elif defined(PR13_OFFLINE_DESKTOP)
    const uint expected = 1; // master only, no individual radios
#else
    const uint expected = 0;
#endif
    if (!radios.isValid())
        return 39;
#if defined(WCN739_ONLINE) || defined(WCN739_DAILY)
    printf("HAL phase=%s sim=%u ssc=%u phone=%u mce=%u csnet=%u status=%s "
           "modem=%s power=%s phonet=%s radios=%u card=%s net=%s service=%s registration=%s coverage=%s\n",
           phase,pids[0],pids[1],pids[2],pids[3],owner,status,
           qPrintable(fields.value(QLatin1String("ModemState")).toString()),
           qPrintable(fields.value(QLatin1String("PowerState")).toString()),
           qPrintable(fields.value(QLatin1String("PhonetState")).toString()),radios.value(),
           qPrintable(fields.value(QLatin1String("SimState")).toString()),
           qPrintable(fields.value(QLatin1String("NetState")).toString()),
           qPrintable(fields.value(QLatin1String("ServiceState")).toString()),
           qPrintable(registration),qPrintable(service));
#ifdef WCN739_ONLINE
    observe_cell(phase, info);
#endif
#else
    printf("HAL phase=%s sim=%u ssc=%u phone=%u mce=%u csnet=0 status=%s "
           "modem=%s power=%s phonet=%s radios=%u\n", phase, pids[0], pids[1], pids[2], pids[3], status,
           qPrintable(fields.value(QLatin1String("ModemState")).toString()),
           qPrintable(fields.value(QLatin1String("PowerState")).toString()),
           qPrintable(fields.value(QLatin1String("PhonetState")).toString()), radios.value());
#endif
    return radios.value() == expected ? 0 : 41;
}
#endif

static SessionState state = {-1, -1, -1, 0, 0};

#if defined(PROBE_CONNECTIVITY) || defined(WCN739_SETTINGS_CHECK) || defined(PR13_UPSTART)
#include <contextsubscriber/contextproperty.h>
#endif
#ifdef PROBE_CONNECTIVITY

// Use the PR1.3 libnl ABI used by wlancond. Enumerate existing families
// only. A directed GETFAMILY by name could request a module autoload.
extern "C" {
struct nl_handle *nl_handle_alloc(void);
void nl_handle_destroy(struct nl_handle *);
int genl_connect(struct nl_handle *);
struct nl_cache *genl_ctrl_alloc_cache(struct nl_handle *);
void nl_cache_free(struct nl_cache *);
struct genl_family *genl_ctrl_search_by_name(struct nl_cache *, const char *);
void genl_family_put(struct genl_family *);
}

static bool offline_kernel() {
    nl_handle *handle = nl_handle_alloc();
    if (!handle)
        return false;
    nl_cache *cache = genl_connect(handle) == 0 ? genl_ctrl_alloc_cache(handle) : NULL;
    bool ok = false;
    if (cache) {
        genl_family *ctrl = genl_ctrl_search_by_name(cache, "nlctrl");
        genl_family *wifi = genl_ctrl_search_by_name(cache, "nl80211");
#ifdef PROBE_WLANCOND
        ok = ctrl && wifi;
#else
        ok = ctrl && !wifi;
#endif
        printf("ICD_NETLINK nlctrl=%d nl80211=%d\n", !!ctrl, !!wifi);
        if (wifi)
            genl_family_put(wifi);
        if (ctrl)
            genl_family_put(ctrl);
        nl_cache_free(cache);
    }
    nl_handle_destroy(handle);
    return ok;
}

#endif

#if defined(PROBE_CONNECTIVITY) || defined(PR13_NETWORKS) || defined(PR13_LIVE_ICD)
static int connectivity(QDBusConnection system, QDBusConnection session, const char *stage) {
#ifdef PROBE_CONNECTIVITY
    if (strcmp(stage, "before") && strcmp(stage, "after"))
        return 5;
    if (!offline_kernel())
        return 6;
#endif
    QDBusConnectionInterface *bus = system.interface();
    QDBusConnectionInterface *other = session.interface();
    if (!bus || !other)
        return 6;
    const char *names[] = {"com.nokia.icd", "com.nokia.icd2", "com.nokia.icd2.context",
                           "org.freedesktop.NetworkManager"};
#ifdef PR13_OVERLAY
    // The fixed diagnostic below covers exactly these four names.
    enum { roles = sizeof names / sizeof names[0] };
    const char *status[roles == 4 ? roles : -1];
    char shadows[roles];
#endif
    QString target;
#ifdef PR13_UPSTART
    uint icd = 0;
#endif
    bool ok = true;
    for (unsigned i = 0; i < sizeof names / sizeof names[0]; ++i) {
        const char *name = names[i];
        QDBusReply<QString> owner = bus->serviceOwner(QLatin1String(name));
        QDBusReply<bool> shadow = other->isServiceRegistered(QLatin1String(name));
        uint pid = 0;
        const bool unique = owner.isValid() && owner.value().startsWith(QLatin1Char(':'));
        bool user = false;
        if (unique) {
            QDBusReply<uint> uid = bus->serviceUid(owner.value());
            user = uid.isValid() && uid.value() == 1000;
            if (user)
                pid = bus->servicePid(owner.value()).value();
            if (!strcmp(name, "com.nokia.icd2"))
                target = owner.value();
        }
#ifdef PR13_UPSTART
        if (!i)
            icd = pid;
        ok &= icd == pid;
#ifdef PR13_OVERLAY
        // Classify the original replies without a recheck or activation.
        // Never copy a bus name, a peer identifier or raw error text.
        if (!owner.isValid())
            status[i] = owner.error().name() == QLatin1String("org.freedesktop.DBus.Error.NameHasNoOwner")
                ? "unregistered" : "owner-error";
        else
            status[i] = !unique ? "owner-format" : !user ? "uid" : pid <= 1 ? "pid" :
                        icd > 1 && icd != pid ? "pid-mismatch" : "owned";
        shadows[i] = !shadow.isValid() ? '?' : shadow.value() ? '1' : '0';
#endif
#else
        printf("ICD_BUS %s pid=%u other=%d\n", name, pid, shadow.isValid() ? int(shadow.value()) : -1);
#endif
        ok &= pid > 1 && shadow.isValid() && !shadow.value();
    }
    QDBusReply<bool> wlan = bus->isServiceRegistered(QLatin1String("com.nokia.wlancond"));
#if defined(PR13_LIVE_ICD) && !defined(WCN739_RESIDENT)
    if (!ok || !wlan.isValid() || !wlan.value() ||
        bus->serviceOwner(QLatin1String("com.nokia.icd2")).value() != target)
        return 7;
#ifdef WCN739_DAILY
    const QString name = QLatin1String("com.nokia.wlancond");
    QDBusReply<QString> owner = bus->serviceOwner(name);
    QDBusReply<bool> wlanShadow = other->isServiceRegistered(name);
    if (!owner.isValid() || !owner.value().startsWith(QLatin1Char(':')) ||
        !wlanShadow.isValid() || wlanShadow.value() || bus->serviceUid(owner.value()).value() != 1000)
        return 7;
    const uint wlanPid = bus->servicePid(owner.value()).value();
    if (wlanPid <= 1 || bus->serviceOwner(name).value() != owner.value())
        return 7;
#endif
#ifndef PR13_BLUETOOTH
    printf("NETWORK phase=%s icd=%u names=4 other=0 wlancond=1\n", stage, icd);
#endif
#else
    if (!ok || !wlan.isValid() || wlan.value()) {
#ifdef PR13_OVERLAY
        printf("ICD owner-check legacy=%s api=%s context=%s manager=%s other=%c%c%c%c wlancond=%s\n",
               status[0], status[1], status[2], status[3], shadows[0], shadows[1], shadows[2], shadows[3],
               !wlan.isValid() ? "error" : wlan.value() ? "present" : "absent");
#endif
        return 7;
    }
    QDBusMessage query = QDBusMessage::createMethodCall(target, QLatin1String("/com/nokia/icd2"),
        QLatin1String("com.nokia.icd2"), QLatin1String("state_req"));
    QDBusMessage response = system.call(query, QDBus::Block, 1500);
    QDBusReply<uint> reply = response;
    if (!reply.isValid() || response.service() != target)
        return 8;
    if (reply.value() != 0)
        return 9;
    // Check the public property through the unmodified subscriber library.
    // Do not log arbitrary property values such as access point names.
    ContextProperty link("Internet.NetworkState");
    link.subscribe();
    for (int i = 0; i < 60 && !link.value().isValid(); ++i) {
        QCoreApplication::processEvents();
        usleep(20000);
    }
    if (link.value().toString() != QLatin1String("disconnected"))
        return link.value().isValid() ? 10 : 11;
    if (bus->serviceOwner(QLatin1String("com.nokia.icd2")).value() != target)
        return 12;
#endif
#if defined(PR13_UPSTART) && (!defined(PR13_LIVE_ICD) || defined(PR13_BLUETOOTH))
    const QString bluez = QLatin1String("org.bluez");
    const QString peer = bus->serviceOwner(bluez).value();
    const QDBusReply<bool> shadow = other->isServiceRegistered(bluez);
    if (!peer.startsWith(QLatin1Char(':')) || !shadow.isValid() || shadow.value() ||
        bus->serviceUid(peer).value() != 1000)
        return 13;
    QDBusMessage list = QDBusMessage::createMethodCall(peer, QLatin1String("/"),
        QLatin1String("org.bluez.Manager"), QLatin1String("ListAdapters"));
    list.setAutoStartService(false);
    QDBusMessage result = system.call(list, QDBus::Block, 1500);
    QDBusReply<QList<QDBusObjectPath> > adapters = result;
    if (!adapters.isValid() || result.service() != peer || bus->serviceOwner(bluez).value() != peer)
        return 14;
    bool powered = false;
#ifdef PR13_BLUETOOTH
    if (adapters.value().size() == 1 && adapters.value().first().path().endsWith(QLatin1String("/hci0"))) {
        QDBusMessage get = QDBusMessage::createMethodCall(peer, adapters.value().first().path(),
            QLatin1String("org.bluez.Adapter"), QLatin1String("GetProperties"));
        get.setAutoStartService(false);
        QDBusMessage got = system.call(get, QDBus::Block, 1500);
        QDBusReply<QVariantMap> properties = got;
        if (!properties.isValid() || got.service() != peer || bus->serviceOwner(bluez).value() != peer)
            return 15;
        const QVariant value = properties.value().value(QLatin1String("Powered"));
        powered = value.type() == QVariant::Bool && value.toBool();
    }
#endif
#if defined(PR13_LIVE_ICD) && !defined(WCN739_RESIDENT)
    printf("NETWORK phase=%s bluetooth=%u adapters=%d powered=%d icd=%u names=4 other=0 wlancond=1 wlan_pid=%u\n",
           stage, bus->servicePid(peer).value(), adapters.value().size(), int(powered), icd, wlanPid);
#else
    printf("NETWORK phase=%s bluetooth=%u adapters=%d powered=%d icd=%u names=4 other=0 active=0 wlancond=0 context=disconnected\n",
           stage, bus->servicePid(peer).value(), adapters.value().size(), int(powered), icd);
#endif
#elif !defined(PR13_UPSTART)
    printf("ICD %s active=%u wlancond=0 context=disconnected\n", stage, reply.value());
#endif
    return 0;
}
#endif

#ifdef PR13_SETUP
// The normal snapshots address only the daemon. Looking up the registered
// owner of an absent name must never cause a cold service to start.
static bool activation(QDBusConnection session, QDBusConnection system, const char *phase) {
    QDBusConnectionInterface *bus = session.interface();
    if (!bus || !system.interface())
        return false;
    const char *names[] = {"com.nokia.MServiceFw", "org.freedesktop.Tracker1"};
    QDBusMessage query = QDBusMessage::createMethodCall(QLatin1String("org.freedesktop.DBus"),
        QLatin1String("/org/freedesktop/DBus"), QLatin1String("org.freedesktop.DBus"),
        QLatin1String("ListActivatableNames"));
    QDBusReply<QStringList> available = session.call(query, QDBus::Block, 1500);
    for (int i = 0; i < 2; ++i) {
        const QString name = QLatin1String(names[i]);
        QDBusReply<bool> registered = bus->isServiceRegistered(name);
        QDBusReply<bool> shadow = system.interface()->isServiceRegistered(name);
        if (!available.isValid() || available.value().count(name) != 1 ||
            !registered.isValid() || !shadow.isValid() || shadow.value())
            return false;
        uint pid = 0;
        if (registered.value()) {
            QDBusReply<QString> owner = bus->serviceOwner(name);
            if (!owner.isValid() || !owner.value().startsWith(QLatin1Char(':')))
                return false;
            pid = bus->servicePid(owner.value()).value();
            if (pid < 2 || bus->serviceUid(owner.value()).value() != 1000 ||
                bus->serviceOwner(name).value() != owner.value())
                return false;
        }
        printf("SESSION_ACTIVATION %s %s pid=%u available=1 other=0\n", phase, names[i], pid);
    }
    return true;
}
#ifdef SESSION_RESOLVE
// Offline Desktop only. Resolve two real interfaces after the UI replay.
// Neither lookup launches the mapped application.
static bool resolve_services(QDBusConnection session) {
    const QString mapper = QLatin1String("com.nokia.MServiceFw");
    const char *services[] = {"com.nokia.maemo.meegotouch.Contacts",
                              "com.nokia.maemo.meegotouch.ContentSearch"};
    if (!session.interface())
        return false;
    for (int i = 0; i < 2; ++i) {
        QDBusMessage request = QDBusMessage::createMethodCall(mapper, QLatin1String("/"),
            QLatin1String("com.nokia.MServiceFwIf"), QLatin1String("serviceName"));
        const QString service = QLatin1String(services[i]);
        request << (service + QLatin1String("Interface"));
        QDBusMessage answer = session.call(request, QDBus::Block, 2500);
        QDBusReply<QString> reply = answer;
        if (!reply.isValid() || reply.value() != service ||
            !answer.service().startsWith(QLatin1Char(':')) ||
            session.interface()->serviceOwner(mapper).value() != answer.service())
            return false;
        printf("SESSION_RESOLVE %s pid=%u\n", services[i],
               session.interface()->servicePid(answer.service()).value());
    }
    return true;
}
#endif
#endif

static bool owners(QDBusConnection connection, QDBusConnectionInterface *other,
                   const char *side, const char *const *names) {
    QDBusConnectionInterface *bus = connection.interface();
    bool good = true;
    for (; *names; ++names) {
        const QString name = QLatin1String(*names);
        QDBusReply<QString> owner = bus->serviceOwner(name);
        QDBusReply<bool> shadow = other->isServiceRegistered(name);
        uint pid = 0;
        if (owner.isValid() && owner.value().startsWith(QLatin1Char(':'))) {
            QDBusReply<uint> id = bus->servicePid(owner.value());
            QDBusReply<uint> uid = bus->serviceUid(owner.value());
            if (name == QLatin1String(playback))
                state.mute = playback_mute(connection, owner.value());
            if (name == QLatin1String(contacts)) {
                QDBusMessage query = QDBusMessage::createMethodCall(owner.value(), QLatin1String("/"),
                    QLatin1String("com.nokia.contacts.importprogress"), QLatin1String("hasActiveImports"));
                QDBusReply<QStringList> reply = connection.call(query, QDBus::Block, 800);
                if (reply.isValid())
                    state.imports = reply.value().size();
            }
            if (name == QLatin1String(observer))
                good &= channel_filters(connection, owner.value(), state);
            if (name == QLatin1String("com.nokia.mce")) {
                QDBusMessage query = QDBusMessage::createMethodCall(owner.value(),
                    QLatin1String("/com/nokia/mce/request"), QLatin1String("com.nokia.mce.request"),
                    QLatin1String("get_psm_state"));
                QDBusReply<bool> reply = connection.call(query, QDBus::Block, 1500);
                good &= reply.isValid();
                if (reply.isValid())
                    printf("MCE psm=%d\n", int(reply.value()));
            }
            if (name == QLatin1String("org.freedesktop.Tracker1.Miner.Files")) {
                QDBusMessage query = QDBusMessage::createMethodCall(owner.value(),
                    QLatin1String("/org/freedesktop/Tracker1/Miner/Files"),
                    QLatin1String("org.freedesktop.Tracker1.Miner"), QLatin1String("GetStatus"));
                QDBusReply<QString> reply = connection.call(query, QDBus::Block, 2000);
                good &= reply.isValid() && !reply.value().isEmpty();
            }
            uint expected = name == QLatin1String("org.pulseaudio.Server") ? 1002 : 1000;
            if (id.isValid() && uid.isValid() && uid.value() == expected &&
                bus->serviceOwner(name).value() == owner.value())
                pid = id.value();
        }
        printf("BUS %s %s pid=%u other=%d\n", side, *names, pid,
               shadow.isValid() ? int(shadow.value()) : -1);
        good &= pid > 1 && shadow.isValid() && !shadow.value();
    }
    return good;
}

#ifdef GALLERY_TRACE
#include "gallery_trace.h"

/* Subscribe before even asking lca-tool for a default. Only the bus
 * daemon's public ownership signals for these two fixed names qualify. */
static int gallery_watch() {
    const char *names[] = {"com.nokia.maemo.meegotouch.GalleryInterface", "com.nokia.Gallery"};
    DBusConnection *bus = dbus_bus_get_private(DBUS_BUS_SESSION, NULL);
    QDBusConnectionInterface *info = QDBusConnection::sessionBus().interface();
    if (!bus || !info)
        return 1;
    DBusError error = DBUS_ERROR_INIT;
    for (int i = 0; i < 2; i++) {
        QByteArray rule("type='signal',sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',"
                        "path='/org/freedesktop/DBus',member='NameOwnerChanged',arg0='");
        dbus_bus_add_match(bus, (rule+names[i]+"'").constData(), &error);
        if (dbus_error_is_set(&error) || dbus_bus_name_has_owner(bus, names[i], &error) || dbus_error_is_set(&error))
            return 2;
    }
    puts("observing");
    fflush(stdout);
    bool done = false;
    do {
        done = access("/run/gallery-done", F_OK) == 0;
        /* A synchronous query on the listener orders the last signal
         * ahead of the final drain, even if it is still on the wire. */
        if (done && (!dbus_bus_name_has_owner(bus, names[0], &error) || dbus_error_is_set(&error)))
            return 3;
        if (!dbus_connection_read_write(bus, done ? 0 : 20))
            return 4;
        while (DBusMessage *m = dbus_connection_pop_message(bus)) {
            if (dbus_message_is_signal(m, DBUS_INTERFACE_DBUS, "NameOwnerChanged") &&
                dbus_message_has_sender(m, DBUS_SERVICE_DBUS)) {
                const char *name, *old, *owner;
                if (!dbus_message_get_args(m, NULL, DBUS_TYPE_STRING, &name, DBUS_TYPE_STRING, &old,
                                            DBUS_TYPE_STRING, &owner, DBUS_TYPE_INVALID))
                    return 5;
                for (int i = 0; i < 2; ++i)
                    if (!strcmp(name, names[i])) {
                        uint pid = *owner ? info->servicePid(QLatin1String(owner)).value() : 0;
                        gallery_trace("name", pid, i+1, (*old ? 2 : 0) + (*owner ? 1 : 0));
                    }
            }
            dbus_message_unref(m);
        }
    } while (!done);
    dbus_connection_close(bus);
    dbus_connection_unref(bus);
    return 0;
}
#endif

#ifdef PR13_SETUP
#include <dbus/dbus.h>
#include <signal.h>

/* Subscribe before Upstart releases xsession/dbus. Record the wire order,
 * unique sender and payload. The host checks them against the job receipts. */
static int startup_signals() {
    DBusConnection *bus = dbus_bus_get_private(DBUS_BUS_SYSTEM, NULL);
    if (!bus)
        return 1;
    DBusError error;
    dbus_error_init(&error);
    dbus_bus_add_match(bus, "type='signal',path='/com/nokia/startup/signal',"
                       "interface='com.nokia.startup.signal'", &error);
    if (dbus_error_is_set(&error))
        return 2;
    if (printf("pid=%d", (int)getpid()) < 0 || fflush(stdout) || raise(SIGSTOP))
        return 3;
    while (dbus_connection_read_write(bus, -1)) {
        while (DBusMessage *m = dbus_connection_pop_message(bus)) {
            if (dbus_message_get_type(m) == DBUS_MESSAGE_TYPE_SIGNAL &&
                    dbus_message_has_interface(m, "com.nokia.startup.signal") &&
                    dbus_message_has_path(m, "/com/nokia/startup/signal")) {
                const char *sender = dbus_message_get_sender(m);
                if (!sender || printf(" %s=%s/", dbus_message_get_member(m), sender) < 0)
                    return 4;
                dbus_int32_t level;
                if (dbus_message_has_signature(m, ""))
                    putchar('-');
                else if (dbus_message_has_signature(m, "i") &&
                         dbus_message_get_args(m, NULL, DBUS_TYPE_INT32, &level, DBUS_TYPE_INVALID))
                    printf("%d", level);
                else
                    return 5;
                if (fflush(stdout))
                    return 6;
            }
            dbus_message_unref(m);
        }
    }
    return 7;
}
#endif

int main(int argc, char **argv) {
#ifdef PR13_SETUP
    if (argc == 2 && getuid() == 1000 && !strcmp(argv[1], "startup-signals"))
        return startup_signals();
#endif
    QCoreApplication app(argc, argv);
#ifdef PR13_SETUP
    if (argc == 3 && getuid() == 1000 && !strcmp(argv[1], "activation") &&
        (!strcmp(argv[2], "cold") || !strcmp(argv[2], "final"))) {
        QDBusConnection session = QDBusConnection::sessionBus();
#ifdef SESSION_RESOLVE
        if (!strcmp(argv[2], "final") && !resolve_services(session))
            return 5;
#endif
        return activation(session, QDBusConnection::systemBus(), argv[2]) ? 0 : 6;
    }
    if (argc == 2 && getuid() == 1000 && !strcmp(argv[1], "first-use")) {
        QDBusConnection system = QDBusConnection::systemBus();
        QDBusConnection session = QDBusConnection::sessionBus();
        if (!system.interface() || !session.interface())
            return 2;
        const char *names[] = {"com.nokia.icd_ui", "com.nokia.mstartup", "com.meego.msyncd",
            "com.nokia.conndlgs.launch", "org.freedesktop.Telepathy.MissionControl5",
            "org.freedesktop.Telepathy.AccountManager", "com.ovi.mb.notifications",
            "com.nokia.FeedEngine", "com.nokia.omb", "com.nokia.asdbus",
            "com.nokia.cherry", "com.nokia.OviStartup", "com.nokia.swipe-tutorial", NULL};
        for (int i = 0; names[i]; ++i) {
            QDBusConnectionInterface *bus = (i ? session : system).interface();
            QDBusConnectionInterface *other = (i ? system : session).interface();
            QDBusReply<QString> owner = bus->serviceOwner(names[i]);
            QDBusReply<bool> shadow = other->isServiceRegistered(names[i]);
            uint pid = owner.isValid() ? bus->servicePid(owner.value()).value() : 0;
            printf("SETUP bus=%s pid=%u other=%d\n", names[i], pid, shadow.isValid() ? int(shadow.value()) : -1);
        }
#ifndef PR13_FRESH
        const char *feed[] = {"com.nokia.FeedEngine", NULL};
        if (!owners(session, system.interface(), "session", feed))
            return 3;
#endif
        return 0;
    }
#endif
#if defined(PR13_LIVE_ICD) && !defined(WCN739_DAILY)
    if (argc == 3 && getuid() == 1000 && !strcmp(argv[1], "networks") && !strcmp(argv[2], "wait")) {
        // This pre-start runs only for ICD2. The group is released by the
        // real device-lock event. No network activity is requested here.
        alarm(60);
        QDBusConnection system = QDBusConnection::systemBus();
        QDBusConnectionInterface *info = system.interface();
        if (!info)
            return 34;
        for (;;) {
            if (info->isServiceRegistered(QLatin1String("com.nokia.wlancond")).value() &&
                info->isServiceRegistered(QLatin1String("com.nokia.eap")).value())
                return 0;
            usleep(100000);
        }
    }
#endif
#if defined(PR13_NETWORKS) || defined(PR13_LIVE_ICD)
    if (argc == 3 && getuid() == 1000 && !strcmp(argv[1], "networks") &&
        (!strcmp(argv[2], "started") || !strcmp(argv[2], "final"))) {
        alarm(6);
        return connectivity(QDBusConnection::systemBus(), QDBusConnection::sessionBus(), argv[2]);
    }
#endif
#ifdef PR13_UPSTART
    if (argc == 2 && getuid() == 1000 && QLatin1String("lock-plugin") == QString::fromLatin1(argv[1]))
        return lock_plugin();
    if (argc == 3 && getuid() == 1000 && QLatin1String("hal") == QString::fromLatin1(argv[1]) &&
        (!strcmp(argv[2], "session") || !strcmp(argv[2], "final")
#if defined(WCN739_DAILY) || defined(WCN739_ONLINE)
         || !strcmp(argv[2], "snapshot") || !strcmp(argv[2], "refresh")
         || !strcmp(argv[2], "home") || !strcmp(argv[2], "lost") || !strcmp(argv[2], "back")
#endif
        ))
        return hal_services(argv[2]);
#endif
#ifdef GALLERY_TRACE
    if (argc == 2 && getuid() == 1000 && !strcmp(argv[1], "gallery")) {
        alarm(40);
        return gallery_watch();
    }
#endif
#ifdef WCN739_SETTINGS_CHECK
    if (argc == 3 && getuid() == 1000 && QLatin1String("wcn-status") == QString::fromLatin1(argv[1])) {
        ContextProperty state("Internet.NetworkState"), type("Internet.NetworkType"), radio("System.WlanEnabled");
        state.subscribe();
        type.subscribe();
        radio.subscribe();
        for (int i = 0; i < 80; ++i) {
            QCoreApplication::processEvents();
            usleep(20000);
        }
        // Never read the IAP, display name or any credentials.
        const QString value = state.value().toString();
        const int phase = value == QLatin1String("connected") ? 1 :
                          value == QLatin1String("disconnected") ? 2 : state.value().isValid() ? 3 : 0;
        QDBusConnectionInterface *bus = QDBusConnection::systemBus().interface();
        bool ok = false;
        uint wanted = QString::fromLatin1(argv[2]).toUInt(&ok);
        if (!bus || !ok || wanted <= 1)
            return 0;
        const QString name = QLatin1String("com.nokia.icd_ui");
        const QDBusReply<QString> owner = bus->serviceOwner(name);
        if (!owner.isValid() || bus->serviceUid(owner.value()).value() != 1000 ||
            bus->servicePid(owner.value()).value() != wanted || bus->serviceOwner(name).value() != owner.value())
            return 0;
        return 32 | phase | (type.value().toString() == QLatin1String("WLAN") ? 4 : 0)
                     | (radio.value().isValid() ? 8 : 0) | (radio.value().toBool() ? 16 : 0);
    }
#endif
#ifdef WCN739_STATION
    bool reactivate = false;
#ifdef WCN739_SETTINGS
    reactivate = argc == 5 && QLatin1String("wcn-reactivate") == QString::fromLatin1(argv[1]) &&
                 access("/run/wcn-user", F_OK) == 0 && access("/run/wcn-connected", F_OK) == 0;
#endif
    if (argc == 5 && getuid() == 1000 &&
        (reactivate || QLatin1String("wcn-services") == QString::fromLatin1(argv[1]))) {
        QDBusConnection system = QDBusConnection::systemBus();
        QDBusConnectionInterface *bus = system.interface();
        if (!bus)
            return 10;
        const char *const names[] = {"com.nokia.wlancond", "com.nokia.eap", "com.nokia.icd2",
                                     "com.nokia.icd", "org.freedesktop.NetworkManager"};
#ifdef WCN739_SETTINGS
        // ICD can still be loading its policy modules. Observe registration
        // on the bus without activating or restarting any service. Leave the
        // entire owner/uid/pid comparison and the PID 1 deadline in force.
        for (int n = 0; n < 30; ++n) {
            QDBusReply<bool> registered = bus->isServiceRegistered(QLatin1String(names[2]));
            if (!registered.isValid())
                return 18;
            if (registered.value())
                break;
            usleep(100000);
        }
#endif
        for (int i = 0; i < 5; ++i) {
            bool ok = false;
            uint child = QString::fromLatin1(argv[i < 2 ? i + 2 : 4]).toUInt(&ok);
            QDBusReply<QString> owner = bus->serviceOwner(QLatin1String(names[i]));
#ifdef WCN739_SETTINGS
            if (!owner.isValid())
                return 30 + i;
#endif
            if (!ok || child <= 1 || !owner.isValid() || !owner.value().startsWith(QLatin1Char(':')) ||
                bus->serviceUid(owner.value()).value() != 1000 || bus->servicePid(owner.value()).value() != child ||
                bus->serviceOwner(QLatin1String(names[i])).value() != owner.value())
                return 11 + i;
        }
        QDBusMessage query = QDBusMessage::createMethodCall(QLatin1String("com.nokia.mce"),
            QLatin1String("/com/nokia/mce/request"), QLatin1String("com.nokia.mce.request"),
            QLatin1String("get_radio_states"));
        query.setAutoStartService(false);
        QDBusReply<uint> radios = system.call(query, QDBus::Block, 2000);
        if (!radios.isValid())
            return 16;
        // A clean EAP exit can follow the user turning Internet off.
        // Never allow any additional radio, even during reactivation.
        return radios.value() == 5 || (reactivate && !(radios.value() & ~5u)) ? 0 : 17;
    }
#endif
#ifdef WCN739_DRIVER
    // Query the bus itself. Do not activate the service or call its scan methods.
    if (argc == 3 && getuid() == 1000 && QLatin1String("wcn-owner") == QString::fromLatin1(argv[1])) {
        bool valid = false;
        uint child = QString::fromLatin1(argv[2]).toUInt(&valid);
        QDBusConnectionInterface *bus = QDBusConnection::systemBus().interface();
        QDBusConnectionInterface *session = QDBusConnection::sessionBus().interface();
        if (!valid || child <= 1 || !bus || !session)
            return 1;
        const QString name = QLatin1String("com.nokia.wlancond");
        QDBusReply<QString> owner = bus->serviceOwner(name);
        QDBusReply<bool> shadow = session->isServiceRegistered(name);
        if (!owner.isValid() || !owner.value().startsWith(QLatin1Char(':')) ||
            !shadow.isValid() || shadow.value())
            return 1;
        return bus->serviceUid(owner.value()).value() == 1000 &&
               bus->servicePid(owner.value()).value() == child &&
               bus->serviceOwner(name).value() == owner.value() ? 0 : 1;
    }
#endif
#ifdef PROBE_CONNECTIVITY
    if (argc == 2 && getuid() == 1000)
        return connectivity(QDBusConnection::systemBus(), QDBusConnection::sessionBus(), argv[1]);
#endif
    if (argc != 1 || getuid() != 1000)
        return 1;
    QDBusConnection system = QDBusConnection::systemBus();
    QDBusConnection session = QDBusConnection::sessionBus();
    if (!system.interface() || !session.interface())
        return 2;
    QDBusReply<QString> a = system.interface()->call(QLatin1String("GetId"));
    QDBusReply<QString> b = session.interface()->call(QLatin1String("GetId"));
    if (!a.isValid() || !b.isValid() || a.value().size() != 32 || b.value().size() != 32 ||
        a.value() == b.value())
        return 3;
    puts("BUSES distinct=1");
    const char *const services[] = {
        "org.gnome.GConf", "com.nokia.dsme", "com.nokia.mce", "com.nokia.time",
        "com.nokia.system_ui", "org.freedesktop.ohm", "org.maemo.resource.manager",
        "com.nokia.policy.pcfd", "com.nokia.SensorService", "com.nokia.bme",
        "org.pulseaudio.Server",
#ifdef PR13_UPSTART
        "com.Nokia.Telephony.Tones",
#endif
#ifdef WITH_FEEDBACK
        "com.nokia.NonGraphicFeedback1", "com.nokia.NonGraphicFeedback1.Backend",
#endif
        NULL
    };
    const char *const clients[] = {
#ifndef PR13_SETUP
        "com.nokia.MServiceFw", "org.freedesktop.Tracker1",
#endif
        "org.freedesktop.Tracker1.Miner.Files",
        "org.freedesktop.Tracker1.Miner.Files.Index", "org.freedesktop.Tracker1.Miner.Applications",
        "org.freedesktop.Tracker1.Miner.Userguides", "com.nokia.systemui.ScreenLock",
        "org.maemo.mcompositor.context", "org.freedesktop.ohm_session_agent", playback, contacts,
        "com.nokia.CommHistory", observer,
#ifndef PR13_SETUP
        "com.nokia.FeedEngine",
#endif
        NULL
    };
    bool ok = owners(system, session.interface(), "system", services);
    bool ready = session_ready(session.interface());
    ok &= owners(session, system.interface(), "session", clients);
#ifdef PR13_SETUP
    ok &= activation(session, system, "ready");
#endif
    printf("XSESSION ready=%d mute=%d imports=%d recover=%d text=%u media=%u\n",
           int(ready), state.mute, state.imports, state.recover, state.text, state.media);
    return ok && ready && state.mute >= 0 && state.imports == 0 ? 0 : 4;
}
