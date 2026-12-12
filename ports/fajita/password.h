/* Printable ASCII only, in the settings window. No input-method history,
 * synthetic X key events, clipboard, Qt undo buffer or plaintext QString. */
#ifndef FAJITA_PASSWORD_H
#define FAJITA_PASSWORD_H
#include "controls.h"

enum { KEY_CASE = 1, KEY_ERASE, KEY_SYMBOLS, KEY_CLEAR, KEYS_Y = 446, KEY_H = 78 };
struct password {
    uint8_t bytes[64];
    unsigned length;
    int shift, symbols;
};
struct pad_key {
    int x, y, width, code;
};

static inline struct pad_key pad_at(const struct password *p, int row, int col) {
    static const char *const normal[] = {"1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"};
    static const char *const special[] = {"!@#$%^&*()", "~" "\x60" "_+-=[]{}", "\\|;:'\",.?", "<>/:-_+"};
    struct pad_key k = {0, KEYS_Y + row*KEY_H, 0, 0};
    if (row == 4 && col >= 0 && col < 5) {
        static const int left[] = {0, 94, 154, 326, 386, 480};
        static const int codes[] = {KEY_SYMBOLS, '-', ' ', '.', KEY_CLEAR};
        k.x = left[col];
        k.width = left[col+1] - k.x;
        k.code = codes[col];
    } else if (row >= 0 && row < 4 && col >= 0 && col < (row >= 2 ? 9 : 10)) {
        k.x = col * 48 + (row == 2 ? 24 : 0);
        k.width = 48;
        if (row == 3 && (col == 0 || col == 8)) {
            k.x = col ? 408 : 0;
            k.width = 72;
            k.code = col ? KEY_ERASE : KEY_CASE;
        } else {
            if (row == 3)
                k.x += 24;
            k.code = (p->symbols ? special : normal)[row][col-(row == 3)];
            if (p->shift && k.code >= 'a' && k.code <= 'z')
                k.code -= 'a' - 'A';
        }
    }
    return k;
}

static inline int key_at(const struct password *p, int x, int y) {
    if (y < KEYS_Y || y >= KEYS_Y+5*KEY_H)
        return 0;
    for (int col = 0; col < 10; col++) {
        struct pad_key k = pad_at(p, (y-KEYS_Y)/KEY_H, col);
        if (x >= k.x && x < k.x+k.width)
            return k.code;
    }
    return 0;
}

static inline void password_key(struct password *p, int code) {
    if (code == KEY_CASE) {
        p->shift = !p->shift;
        p->symbols = 0;
    } else if (code == KEY_ERASE) {
        if (p->length)
            erase_secret(p->bytes + --p->length, 1);
    } else if (code == KEY_CLEAR) {
        erase_secret(p, sizeof *p);
    } else if (code == KEY_SYMBOLS) {
        p->symbols = !p->symbols;
        p->shift = 0;
    } else if (code >= 32 && code < 127 && p->length < sizeof p->bytes) {
        p->bytes[p->length++] = code;
        p->shift = 0;
    }
}
#endif
