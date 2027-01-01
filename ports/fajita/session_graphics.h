/* M boosters replace their environment with the invoker's. Give the
 * desktop launcher and user D-Bus activations the same Qt backend. */
#include <stdlib.h>

static int session_graphics(int app_gl) {
    int rc = setenv("QT_GRAPHICSSYSTEM", "raster", 1);
    rc |= setenv("QT_PLUGIN_PATH", "/usr/lib/qt4/plugins", 1);
    if (app_gl)
        rc |= setenv("LD_LIBRARY_PATH", "/usr/lib/fajita-app-gl", 1);
    return rc;
}
