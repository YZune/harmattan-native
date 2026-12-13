/* The unmodified PR1.3 status renderer uses the second profile dimension
 * for the portrait row. Keep the original 854x480 profile for that code in
 * sysuid, and the actual 480x854 canvas in Qt, MeeGo Touch and the lock. */
#include <gconf/gconf-client.h>
#include <QSize>
#include <meegotouch/mdeviceprofile.h>
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "status-panel.h"

__attribute__((constructor)) static void local_only() { unsetenv("LD_PRELOAD"); }

QSize MDeviceProfile::resolution() const {
    static bool watching;
    if (!watching && qApp) {
        watching = true;
        new MenuWatcher(qApp);
    }
    typedef QSize (*Resolution)(const MDeviceProfile *);
    Resolution native = reinterpret_cast<Resolution>(dlsym(RTLD_NEXT, "_ZNK14MDeviceProfile10resolutionEv"));
    if (!native)
        _exit(126);
    QSize size = native(this);
    Dl_info caller;
    if (size == QSize(480, 854) && dladdr(__builtin_return_address(0), &caller) &&
        caller.dli_fname && !strcmp(caller.dli_fname, "/usr/bin/sysuid"))
        size.transpose();
    return size;
}
