/* Fixed offline replay operations. lca-tool (UID 1000) chooses and triggers
 * the default. No fallback to an explicit application, handler or method. */
static void media_tracks(void) {
    static int last;
    static long next;
    long now = ms();
    if (renderer < 2 || now < next)
        return;
    next = now + 100;
    char directory[64];
    snprintf(directory, sizeof directory, "/proc/%d/fd", renderer);
    DIR *handles = opendir(directory);
    if (!handles)
        return;
    struct dirent *entry;
    while ((entry = readdir(handles))) {
        char file[96];
        ssize_t n = readlinkat(dirfd(handles), entry->d_name, file, sizeof file - 1);
        if (n <= 0 || n >= (ssize_t)sizeof file - 1)
            continue;
        file[n] = 0;
        int id = !strcmp(file, "/etc/tone1.mp3") ? 1 :
                 !strcmp(file, "/home/user/MyDocs/Music/tone3.mp3") ? 3 :
                 !strcmp(file, "/home/user/MyDocs/Music/tone4.mp3") ? 4 : 0;
        if (id && id != last) {
            say("MEDIA track=%d renderer=%d\n", id, renderer);
            last = id;
        }
    }
    closedir(handles);
}

static void poll_media(void) {
    media_tracks();
    static const struct {
        char *marker, *path, *service;
    } items[] = {
        {"/run/action-photo", "/home/user/MyDocs/Pictures/Autumn.jpg", "GalleryInterface"},
        {"/run/action-next", "/home/user/MyDocs/Pictures/Blue-Bird.jpg", "GalleryInterface"},
        {"/run/action-song", "/etc/tone1.mp3", "MusicSuiteService"},
        {"/run/action-list", "/home/user/MyDocs/Music/MediaTest.m3u", "MusicSuiteService"},
        {"/run/action-again", "/etc/tone1.mp3", "MusicSuiteService"}
    };
    static size_t i;
    if (i < sizeof(items)/sizeof(*items) && !unlink(items[i].marker)) {
        char service[96];
        snprintf(service, sizeof service, "com.nokia.maemo.meegotouch.%s", items[i].service);
        say("MEDIA action=%zu\n", i);
        run("Media default", (char *[]){"/usr/bin/lca-tool", "--file", "--printdefault", items[i].path, NULL}, NULL);
        run("Media open", (char *[]){"/usr/bin/lca-tool", "--file", "--triggerdefault", items[i].path, NULL}, NULL);
        run("Media owner", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID", service, NULL}, NULL);
        if (i == 1)
            boosted("/usr/bin/gallery", "Gallery", "libgallerycore.so");
        if (i == 3) {
            boosted("/usr/bin/music-suite", "Music", "libqmafw");
            process_report(renderer, "MediaPlayer", "libqmafw-gst-renderer-plugin.so");
            process_report(renderer, "Parser", "libtotem-plparser.so.17");
            run("Media files", (char *[]){"/usr/bin/tracker-sparql", "--query",
                "SELECT nie:url(?m) nie:mimeType(?m) WHERE { ?m a nfo:FileDataObject ; nie:url ?u . "
                "FILTER regex(?u, '^file:///home/user/MyDocs/Music/') }", NULL}, NULL);
        }
        ++i;
    }
}
