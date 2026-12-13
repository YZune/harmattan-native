/* Synthetic scan/lease data only. No wireless interface is required. */
#include <assert.h>
#include <string.h>
#include "../networks.h"
#include "../password.h"
#include "../lease.h"
#include "../brightness.h"
#include "../screen.h"
#include "../level_display.h"
enum { EV_SYN, EV_KEY, SYN_REPORT, SYN_DROPPED, KEY_VOLUMEUP, KEY_VOLUMEDOWN };
#include "../volume.h"

#define ROW "00:11:22:33:44:55\t2412\t"
#define SECURE "\t[WPA2-PSK-CCMP][ESS]\t"

static void stations(void) {
    assert(station_field("ssid=demo\nid=2\nwpa_state=COMPLETED\n", "wpa_state=COMPLETED"));
    assert(station_field("id=2", "id=2"));
    assert(!station_field("ssid=id=2\nid=20\n", "id=2"));
    assert(!station_field("ssid=wpa_state=COMPLETED\nwpa_state=SCANNING\n", "wpa_state=COMPLETED"));
    struct controls s = {0};
    char primary[] = ROW "-71" SECURE "demo\\x20\\xe7\\xbd\\x91";
    char again[] = ROW "-44" SECURE "demo 网";
    char open[] = ROW "-30\t[ESS]\tdemo 网";
    char transition[] = ROW "-39\t[WPA2-PSK+SAE-CCMP][ESS]\t\\\"Station\\\"";
    char misleading[] = ROW "-30\t[WPA-PSK-TKIP][ESS]\t[WPA2-PSK-CCMP]";
    char negative[] = ROW "-900" SECURE "other";
    char bad[] = ROW "-41" SECURE "a\\x00b";
    assert(add_network(&s, primary) && s.count == 1 && s.networks[0].secure);
    assert(add_network(&s, again) && s.count == 1 && s.networks[0].signal_dbm == -44);
    assert(add_network(&s, open) && s.count == 2 && !s.networks[1].secure);
    assert(add_network(&s, transition) && s.networks[2].secure);
    assert(add_network(&s, misleading) && !s.networks[3].secure);
    assert(!add_network(&s, negative) && !add_network(&s, bad));
    assert(!same_network(&s.networks[0], &s.networks[1]));
    struct network ap = {0};
    assert(!decode_ssid(&ap, "") && !decode_ssid(&ap, "\\x") && !decode_ssid(&ap, "\\xA"));
    assert(!decode_ssid(&ap, "abc\\") && !decode_ssid(&ap, "net\\nmore"));
    assert(!decode_ssid(&ap, "012345678901234567890123456789012"));
    assert(decode_ssid(&ap, "01234567890123456789012345678901") && ap.length == 32);
    assert(decode_ssid(&ap, "a\\\\\\\";#"));
    char hex[65];
    hex_bytes(hex, ap.ssid, ap.length);
    assert(!strcmp(hex, "615c223b23"));
    struct request req = {0};
    memset(req.key, 'a', sizeof req.key);
    for (int i = 0; i <= 255; i++) {
        req.length = i;
        assert(valid_key(&req) == (i >= 8 && i <= 64));
    }
    req.length = 64;
    req.key[9] = 'g';
    assert(!valid_key(&req));
    req.length = 63;
    assert(valid_key(&req));
    req.key[9] = 10;
    assert(!valid_key(&req));
    erase_secret(&req, sizeof req);
    for (unsigned i = 0; i < sizeof req; i++)
        assert(!((unsigned char *)&req)[i]);
}

static void leases(void) {
    struct lease l = {0};
    const char ip[] = "192.0.2.58", mask[] = "255.255.255.0", gw[] = "192.0.2.1";
    assert(parse_lease(&l, ip, mask, gw, "192.0.2.1  198.51.100.1"));
    assert(l.servers == 2 && l.ip.s_addr == inet_addr(ip));
    assert(!parse_lease(&l, ip, mask, NULL, gw));
    assert(!parse_lease(&l, ip, mask, gw, "192.0.2.1\nsearch example"));
    assert(!parse_lease(&l, ip, mask, gw, "127.0.0.1"));
    assert(!parse_lease(&l, ip, mask, "192.0.2.255", gw));
    assert(!parse_lease(&l, ip, mask, ip, gw));
    assert(!parse_lease(&l, ip, mask, "192.0.3.1", gw));
    assert(!parse_lease(&l, ip, "255.0.255.0", gw, gw));
    assert(!parse_lease(&l, ip, "0.0.0.0", gw, gw));
    assert(!parse_lease(&l, ip, "255.255.255.255", gw, gw));
    assert(!parse_lease(&l, "224.0.0.1", mask, gw, gw));
    assert(!parse_lease(&l, ip, mask, gw, NULL));
}

static void display_controls(void) {
    struct screen_button key = {0};
    assert(!screen_key(&key, 0, 9));
    assert(!screen_key(&key, 1, 10) && !screen_key(&key, 2, 60));
    assert(screen_key(&key, 0, 1509) == SCREEN_KEY && !screen_key(&key, 0, 1510));
    assert(!screen_key(&key, 1, 1800) && !screen_key(&key, 1, 2300));
    assert(screen_key(&key, 0, 3300) == 1);
    assert(!screen_key(&key, 1, 4000) && screen_key(&key, 0, 3999) == 1);
    assert(!screen_key(&key, 1, 5000) && screen_key(&key, 0, 5000) == SCREEN_KEY);
    for (int i = -1; i < 256; i++) {
        assert(valid_brightness(i) == (i >= 1 && i <= 5));
        assert(screen_delay(i) == (i == 15 || i == 30 || i == 60 || i == 120 || i == 180));
    }
    assert(lock_light(4, 1, 14999, 10000) == 4);
    assert(lock_light(4, 1, 15000, 10000) == 1);
    assert(lock_light(3, 0, 15000, 10000) == 3);
    assert(lock_light(4, 1, 60000, 3999) == 4);
}

static void brightness(void) {
    assert(known_level("128") && known_level("512") && known_level("640"));
    assert(!known_level("0") && !known_level("1023") && !known_level("512\n"));
    struct light l = {.selected = 4, .applied = 4};
    assert(target_light(&l, 10000, 200000, 0, 1, 0) == 4);
    assert(target_light(&l, 69999, 139999, 0, 0, 0) == 4);
    assert(target_light(&l, 70000, 139998, 0, 0, 0) == 1);
    assert(target_light(&l, 71000, 138998, 1, 0, 0) == 4);
    assert(target_light(&l, 72000, 137998, 0, 0, 5) == 5);
    assert(target_light(&l, 73000, 136998, 0, 0, 6) == 5);
    assert(target_light(&l, 132000, 77000, 0, 0, 5) == 1);
    assert(target_light(&l, 133000, 76000, 0, 1, 5) == 5);
    assert(target_light(&l, 206000, 3000, 0, 0, 0) == 4);
}

static void keyboard(void) {
    struct password p = {0};
    int seen[128] = {0};
    for (int mode = 0; mode < 3; ++mode) {
        p.shift = mode == 1;
        p.symbols = mode == 2;
        for (int row = 0; row < 5; ++row)
            for (int col = 0; col < 10; ++col) {
                struct pad_key k = pad_at(&p, row, col);
                if (!k.width)
                    continue;
                assert(k.code > 0 && k.code < 127 && k.x >= 0 && k.x+k.width <= 480);
                assert(k.y+KEY_H <= 854 && key_at(&p, k.x+k.width/2, k.y+KEY_H/2) == k.code);
                seen[k.code] = 1;
            }
    }
    for (int i = 32; i < 127; ++i)
        assert(seen[i]);
    assert(!key_at(&p, 100, 432) && !key_at(&p, 480, 470));
    password_key(&p, KEY_CLEAR);
    password_key(&p, KEY_CASE);
    password_key(&p, key_at(&p, 25, KEYS_Y+KEY_H+32));
    assert(p.bytes[0] == 'Q' && !p.shift);
    password_key(&p, KEY_SYMBOLS);
    password_key(&p, key_at(&p, 25, KEYS_Y+32));
    assert(p.bytes[1] == '!');
    password_key(&p, KEY_ERASE);
    assert(!p.bytes[1] && p.length == 1);
    for (int i = 0; i < 80; ++i)
        password_key(&p, '7');
    assert(p.length == 64);
    password_key(&p, KEY_CLEAR);
    assert(!memcmp(&p, &(struct password){0}, sizeof p));
}

static void volume(void) {
    struct volume_keys v = {0};
    assert(!key_step(&v, EV_KEY, KEY_VOLUMEUP, 1, 10, 1, 0));
    assert(!key_step(&v, EV_KEY, KEY_VOLUMEUP, 0, 20, 1, 0));
    assert(!key_step(&v, EV_KEY, KEY_VOLUMEDOWN, 0, 45, 1, 0));
    assert(!key_step(&v, EV_KEY, KEY_VOLUMEDOWN, 1, 50, 1, 0));
    assert(!key_step(&v, EV_KEY, KEY_VOLUMEDOWN, 2, 60, 1, 0));
    assert(key_step(&v, EV_KEY, KEY_VOLUMEDOWN, 0, 65, 1, 0) == -1);
    assert(!key_step(&v, EV_KEY, KEY_VOLUMEUP, 1, 100, 1, 0));
    assert(key_step(&v, EV_KEY, KEY_VOLUMEUP, 0, 110, 1, 0) == 1);
    assert(!key_step(&v, EV_KEY, KEY_VOLUMEUP, 1, 7000, 1, 1));
    assert(key_step(&v, EV_KEY, KEY_VOLUMEUP, 0, 7200, 1, 1) == 1);
    assert(!key_step(&v, EV_KEY, KEY_VOLUMEDOWN, 1, 7300, 1, 0));
    assert(!key_step(&v, EV_SYN, SYN_DROPPED, 0, 7310, 1, 0));
    assert(!key_step(&v, EV_SYN, SYN_REPORT, 0, 7320, 1, 0));
    assert(!key_step(&v, EV_KEY, KEY_VOLUMEDOWN, 0, 7400, 1, 0));
    assert(bounded_volume(0, -1) == 0 && bounded_volume(5, 1) == 5);
    static unsigned display[854][484];
    level_display((unsigned char *)display, sizeof display[0], 3, 255);
    assert(!display[0][0] && display[95][190] == 0xff39c5ff && display[95][311] == 0xff52646d);
    level_display((unsigned char *)display, sizeof display[0], 0, 0);
    assert(display[95][190] == 0xff39c5ff);
    level_display((unsigned char *)display, sizeof display[0], 0, 128);
    assert(display[95][190] == 0xff4694b6);
    for (int y = 0; y < 854; ++y)
        assert(!display[y][480]);
}

int main(void) {
    stations();
    leases();
    brightness();
    display_controls();
    keyboard();
    volume();
}
