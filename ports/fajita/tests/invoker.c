#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../screen.h"
#include "../launcher_policy.h"

static void check_volume_peer(void) {
    char path[] = "volume.id.XXXXXX";
    int file = mkstemp(path);
    const char id[] = "1234567890abcdef1234567890abcdef";
    assert(file >= 0 && write(file, id, 32) == 32);
    assert(!volume_env(path));
    assert(!strcmp(getenv("PULSE_DBUS_SERVER"), VOLUME_ADDRESS ",guid=1234567890abcdef1234567890abcdef"));
    assert(!symlink(path, "volume.link") && !volume_env("volume.link"));
    assert(!strcmp(getenv("PULSE_DBUS_SERVER"), VOLUME_ADDRESS));
    assert(!unlink("volume.link"));
    assert(write(file, ",", 1) == 1 && !volume_env(path));
    assert(!strcmp(getenv("PULSE_DBUS_SERVER"), VOLUME_ADDRESS));
    assert(!ftruncate(file, 32) && pwrite(file, ";", 1, 5) == 1 && !volume_env(path));
    assert(!strcmp(getenv("PULSE_DBUS_SERVER"), VOLUME_ADDRESS));
    assert(!close(file) && !unlink(path) && !volume_env(path));
    assert(!strcmp(getenv("PULSE_DBUS_SERVER"), VOLUME_ADDRESS));
}

int main(void) {
    check_volume_peer();
#if defined(WCN739_SETTINGS) || defined(WCN739_MOBILE) || defined(PR13_SETUP)
    assert(launch_target("/usr/bin/conndlgs") == CONNECTION_DIALOGS);
#else
    assert(!launch_target("/usr/bin/conndlgs"));
#endif
    assert(!launch_target("/usr/bin/../bin/conndlgs"));
    assert(launch_target("/usr/bin/calc") == CALC);
    assert(launch_target("/usr/bin/call-history") == PHONE);
#if defined(PR13_SETUP) && defined(PR13_OVERLAY) && (defined(PR13_OFFLINE_DESKTOP) || defined(WCN739_DAILY))
    assert(launch_target("/usr/bin/call-ui") == CALL_UI && CALL_UI == 37);
#else
    assert(!launch_target("/usr/bin/call-ui"));
#endif
    assert(!launch_target("/usr/bin/call-ui -prestart") && !launch_target("/usr/bin/../bin/call-ui"));
    assert(!launch_target("/usr/bin/location-ui") && !uses_contacts(CALL_UI));
    assert(launch_target("/usr/bin/camera-ui") == CAMERA);
    assert(launch_target("/usr/bin/grob") == BROWSER);
    assert(launch_target("/usr/bin/search") == SEARCH);
    assert(launch_target("/usr/bin/office-tools") == OFFICE);
    assert(launch_target("/usr/bin/video-suite") == VIDEO);
    assert(launch_target("/usr/bin/accounts-ui") == ACCOUNTS);
    assert(launch_target("/usr/bin/fenix") == FENIX);
    assert(launch_target("/usr/bin/sync-ui") == SYNC_UI);
    assert(launch_target("/usr/bin/share-ui") == SHARE_UI);
    assert(launch_target("/usr/bin/maps") == MAPS);
    assert(launch_target("/usr/lib/AccountSetup/bin/emailplugin") == ACCOUNT_EMAIL);
    assert(launch_target("/usr/lib/AccountSetup/bin/googleplugin") == ACCOUNT_GOOGLE);
    assert(!launch_target("/usr/lib/AccountSetup/bin/picasaplugin"));
    assert(!launch_target("/usr/lib/AccountSetup/bin/../bin/emailplugin"));
    assert(launch_target("/usr/bin/feedreader") == FEEDS);
    assert(launch_target("/usr/bin/messaging-ui") == MESSAGING);
    for (int app = UNKNOWN; app <= ACCOUNT_YOUTUBE; ++app)
        assert(uses_contacts(app) == (app == BOOK || app == PHONE || app == MESSAGING));
    assert(!launch_target("/usr/bin/QtWebProcess"));
    assert(launch_target("/usr/bin/duicontrolpanel.launch") == SETTINGS);
    assert(!launch_target(NULL) && !launch_target("/usr/bin/calc --help"));
    assert(!launch_target("/usr/bin/../bin/calc") && !launch_target("/usr/bin/fajita-settings"));
    assert(launch_label("applauncherd-launcher::access"));
    assert(!launch_label(NULL) && !launch_label("applauncherd-launcher::other"));
    assert(!launch_label("AID::com.nokia.maemo.applauncherd-invoker.client"));
    assert(!launch_label("SRC::com.nokia.maemo") && !launch_label("applauncherd-invoker::applauncherd-invoker"));
    assert(!launch_label("AID::other") && !launch_label("UID::root"));
    assert(tracker_label("TrackerReadAccess") && tracker_label("TrackerWriteAccess"));
    assert(!tracker_label("GRP::metadata-users") && !tracker_label("Tracker") && !tracker_label(NULL));
    struct stat file = {.st_mode = S_IFREG | 0755};
    assert(trusted_file(&file));
    file.st_uid = 1000;
    assert(!trusted_file(&file));
    file.st_uid = 0;
    file.st_mode = S_IFREG | 04755;
    assert(!trusted_file(&file));
    file.st_mode = S_IFREG | 0775;
    assert(!trusted_file(&file));
    file.st_mode = S_IFLNK | 0755;
    assert(!trusted_file(&file));
    return 0;
}
