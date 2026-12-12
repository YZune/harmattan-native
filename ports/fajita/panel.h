/* Select only the 6T's known internal framebuffer and DSI mode. */
#define DSI "/sys/class/drm/card0-DSI-1"
static int field_is(const char *path, const char *text) {
    char buf[96];
    return get(path, buf, sizeof buf) == 0 && strcmp(buf, text) == 0;
}

static int is_fajita_panel(void) {
    return field_is("/proc/device-tree/model", "OnePlus 6T") &&
           field_is("/sys/class/graphics/fb0/name", "msmdrmfb") &&
           field_is("/sys/class/graphics/fb0/virtual_size", "1080,2340") &&
           field_is(DSI "/status", "connected") && field_is(DSI "/modes", "1080x2340");
}

static int display_active(void) {
    return field_is(DSI "/dpms", "On") && field_is(DSI "/enabled", "enabled");
}
