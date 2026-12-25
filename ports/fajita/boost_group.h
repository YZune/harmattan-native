// SPDX-License-Identifier: GPL-2.0-or-later
/* Shared cgroup2 placement rules for Linux 7.3.9 desktop processes. */
#ifndef FAJITA_BOOST_GROUP_H
#define FAJITA_BOOST_GROUP_H

#include <string.h>

static inline const char *boost_group(const char *path) {
    if (!path)
        return NULL;
    static const char *const ui_paths[] = {
        "/usr/bin/Xorg",
        "/usr/bin/mcompositor",
        "/usr/bin/meegotouchhome",
        "/usr/bin/sysuid",
        "/usr/bin/meego-im-uiserver",
        "/bin/xbridge",
        "/bin/gles-worker",
        "/bin/app-gles-hub",
        NULL,
    };
    for (unsigned i = 0; ui_paths[i]; ++i) {
        if (!strcmp(path, ui_paths[i]))
            return "ui";
    }
    if (!strcmp(path, "/usr/bin/applauncherd.bin"))
        return "apps";
    return NULL;
}

#endif
