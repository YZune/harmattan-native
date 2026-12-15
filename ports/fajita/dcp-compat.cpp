/* Restrict the wear label fallback to the original Settings process. */
#include <QString>
#include <unistd.h>
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>

__attribute__((constructor)) static void local_only() { unsetenv("LD_PRELOAD"); }

/* The applet has two descriptions for battery wear. Its default when
 * ConditionUnknown is returned is "good". Use PR1.3's own unknown label. */
QString qtTrId(const char *id, int n) {
    typedef QString (*Translate)(const char *, int);
    static Translate translate = reinterpret_cast<Translate>(dlsym(RTLD_NEXT, "_Z6qtTrIdPKci"));
    if (!translate)
        _exit(126);
    if (id && !strcmp(id, "qtn_ener_condition_good")) {
        typedef int (*Active)();
        Active settings = reinterpret_cast<Active>(dlsym(RTLD_DEFAULT, "fajita_settings_client"));
        if (settings && settings())
            id = "qtn_comm_content_unknown";
    }
    return translate(id, n);
}
