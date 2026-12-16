/* Only the PR1.3 contactsd process needs the Tracker owner mapping
 * outside the M booster. Do not export the booster's dispatch hooks. */
#define _GNU_SOURCE
#include <sys/creds.h>
#include <sys/stat.h>
#include <dlfcn.h>
#include <string.h>
#include <unistd.h>
#include "session_user.h"

static int tracker_client(void) {
    struct stat actual, original;
    return !stat("/proc/self/exe", &actual) && !lstat("/usr/bin/contactsd", &original) &&
           trusted_file(&original) && actual.st_dev == original.st_dev && actual.st_ino == original.st_ino;
}

#define audit(event, code) ((void)0)
#include "tracker_owner.h"

long creds_str2creds(const char *name, creds_value_t *value) {
    return tracker_lookup(name, value);
}
