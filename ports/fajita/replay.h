/* Optional diagnostic only. Exercise the same mapping and swipe path as evdev.
 * No direct activation, focus changes, calculator state or database writes here. */
static int complete, shots;
static unsigned home_hash, result_hash;
static Window calc_id, notes_id;
static int calc_x, notes_x;
#ifdef WITH_ORGANISER
static int clock_x, calendar_x;
#endif

#ifdef SYSTEM_UI
#include "status.h"
#endif
#ifdef WITH_IME
#include "keyboard.h"
#endif

static int snapshot(const char *name) {
#ifdef SYSTEM_UI
    if (!strcmp(name, "home") || !strcmp(name, "final_home"))
        status_info();
#endif
    printf("FRAME %d %s role=%s id=%lx fnv=%08x\n", shots, name, name_of[front], win[front],
           last_hash);
    return capture(shots++);
}
static unsigned color(int x, int y) {
    const unsigned *pixels = (const unsigned *)(back + panel_y(y) * stride);
    return pixels[panel_x(x)] & 0xffffff;
}
#if defined(SHELL_VIEWS) || defined(APP_CYCLE)
static unsigned home_content;
static unsigned content_hash(void) {
    unsigned hash = 2166136261u;
    for (int y = 36; y < HEIGHT; ++y)
        for (int x = 0; x < WIDTH; ++x)
            hash = (hash ^ color(x, y)) * 16777619u;
    return hash;
}
#endif
static int icons(int report) {
    int orange = 0, yellow = 0;
#ifdef WITH_ORGANISER
    clock_x = calendar_x = 0;
#endif
    for (int i = 0; i < 4; i++) {
        int x = 69 + 114 * i, ca = 0, no = 0, white = 0;
        for (int yy = 72; yy < 128; yy++)
            for (int xx = x - 28; xx < x + 28; xx++) {
                unsigned c = color(xx, yy);
                int r = c >> 16, g = (c >> 8) & 255, b = c & 255;
                if (r > 175 && g > 60 && g < 174 && b < 35)
                    ca++;
                if (r > 185 && g > 178 && b > 30 && b < 160)
                    no++;
                if (r > 185 && g > 185 && b > 185)
                    white++;
            }
        if (report)
            printf("ICON x=%d orange=%d yellow=%d white=%d\n", x, ca, no, white);
#ifdef WITH_ORGANISER
        if (white > 2000 && ca < 200)
            clock_x = x;
        if (white > 850 && ca > 500)
            calendar_x = x;
#endif
        if (ca > orange) {
            orange = ca;
            calc_x = x;
        }
        if (no > yellow) {
            yellow = no;
            notes_x = x;
        }
    }
#ifdef WITH_ORGANISER
    if (!clock_x || !calendar_x || clock_x == calendar_x)
        return 0;
#endif
    return orange >= 450 && yellow >= 450 && calc_x != notes_x;
}
static void pointer(int x, int y, int down) {
    /* Run the same type-B state machine without writing an input device. */
    static struct contacts input;
    static int id;
    if (!input.count)
        init_contacts(&input, 4, 2);
    struct point *p = &input.slot[input.current];
    if (down && p->id < 0)
        tracking_id(&input, ++id);
    if (!down)
        tracking_id(&input, -1);
    p->x = x;
    p->y = y;
    handle(route_contacts(&input, &finger, 1), &finger);
    XSync(d, False);
}
static void tap(int x, int y) {
    printf("REPLAY tap %d %d\n", x, y);
    pointer(panel_x(x), panel_y(y), 1);
    Window base, child;
    int rx, ry, cx, cy;
    unsigned buttons;
    if (XQueryPointer(d, root, &base, &child, &rx, &ry, &cx, &cy, &buttons))
        printf("TAP_TARGET %lx mask=%x keyboard=%lx\n", child, buttons, keyboard);
    usleep(110000);
    pointer(panel_x(x), panel_y(y), 0);
}

static int swipe(int dir, int midway) {
    if (!can_leave())
        return 0;
    int begin = dir > 0 ? 3 : W - 4, prev = returning;
    pointer(begin, 1100, 1);
    for (int i = 1; i <= 9; i++) {
        pointer(begin + dir * i * 99, 1100, 1);
        usleep(26000);
        if (!present())
            return 0;
        if (i == 5 && midway && !snapshot("swiping"))
            return 0;
    }
    pointer(begin + dir * 891, 1100, 0);
    return returning == prev + 1;
}

static int visible_keys(void) {
    int white = 0, black = 0;
    for (int y = 555; y < 615; y++)
        for (int x = 0; x < WIDTH; x++) {
            unsigned c = color(x, y);
            if ((c & 0xf0f0f0) == 0xf0f0f0)
                white++;
            if (!(c & 0xc0c0c0))
                black++;
        }
    printf("KEY_REGION dark=%d light=%d\n", black, white);
    return black > 18000 && white > 300;
}

#ifdef SHELL_VIEWS
#include "views.h"
#endif

#ifdef APP_CYCLE
#include "cycle.h"
#endif

#ifdef WITH_CHINESE
static int language_flick(void) {
    if (front != NOTES || !keyboard || !key_hit(473, 666))
        return 0;
    printf("LAYOUT swipe keyboard=%lx\n", keyboard);
    pointer(panel_x(473), panel_y(666), 1);
    if (finger.state != FORWARD)
        return 0;
    for (int i = 1; i <= 11; ++i) {
        usleep(13000);
        pointer(panel_x(473 - i * 40), panel_y(666), 1);
    }
    pointer(panel_x(33), panel_y(666), 0);
    return finger.state == IDLE;
}
#endif

#ifdef WITH_ORGANISER
/* The fresh database shows Calendar's offline setup choice. Only dismiss
 * the third button if its dark band and centered white lettering are present. */
static int offline_choice(void) {
    int ink = 0, bg = 0;
    for (int y = 736; y < 765; ++y)
        for (int x = 100; x < 380; ++x) {
            unsigned c = color(x, y);
            if (x >= 180 && x < 300 && (c & 0xe0e0e0) == 0xe0e0e0)
                ++ink;
            if (!(c & 0xc0c0c0))
                ++bg;
        }
    printf("CALENDAR offline ink=%d background=%d\n", ink, bg);
    return ink > 170 && bg > 5900;
}
#endif

static int replay(long now) {
    static int step = 0;
    static long next = 0;
    if (now < next || now - ready < 1800)
        return 0;
#ifdef APP_CYCLE
    /* LauncherButtonStyle has a 5000 ms launch timeout. A fast close
     * can reveal a still-disabled icon. Keep the event loop running
     * until the original launcher pixels return, without a second tap. */
    static long last_launch;
    static int pending;
    if (step == 35 && front == DESKTOP && content_hash() != home_content &&
        now - last_launch < 7000) {
        if (!pending++)
            printf("CYCLE launcher pending elapsed=%ld\n", now - last_launch);
        next = now + 100;
        return 0;
    }
#endif
    /* On later visits Notes may open an editor without requesting an IME
     * until the text surface receives a tap. Allow the X loop to run while
     * waiting for the keyboard instead of blocking the window manager. */
#ifdef WITH_IME
    static int field_tapped;
    if ((step == 10 || step == 28) && field_tapped != step && front == NOTES && !keyboard) {
        tap(68, 295);
        field_tapped = step;
        next = now + 1600;
        return 0;
    }
#endif
    /* A transient Home helper may be mapped between tree inspection and
     * readback. Never tap until all the actual launchers can be seen. */
    if (!step && now - ready < 6400 && (front != DESKTOP || !icons(0))) {
        next = now + 250;
        return 0;
    }
    printf("REPLAY step=%d elapsed=%ld role=%s\n", step, now - ready, name_of[front]);
#define EXPECT(expr)                                                                               \
    do {                                                                                           \
        if (!(expr)) {                                                                             \
            printf("REPLAY failure step=%d check=%s\n", step, #expr);                              \
            return -1;                                                                             \
        }                                                                                          \
    } while (0)
    int delay = 650;
    switch (step) {
    case 0:
        EXPECT(snapshot("home"));
        EXPECT(front == DESKTOP && icons(1));
        home_hash = last_hash;
#if defined(SHELL_VIEWS) || defined(APP_CYCLE)
        home_content = content_hash();
#endif
        tap(calc_x, 100);
        delay = 1950;
        break;
    case 1:
        EXPECT(snapshot("zero"));
        EXPECT(front == CALC);
        calc_id = win[CALC];
        tap(240, 680);
        break;
    case 2:
        EXPECT(front == CALC);
        tap(380, 330);
        break;
    case 3:
        EXPECT(front == CALC);
        tap(380, 680);
        break;
    case 4:
        EXPECT(front == CALC);
        tap(380, 790);
        delay = 950;
        break;
    case 5:
        EXPECT(snapshot("five"));
        EXPECT(front == CALC);
        result_hash = last_hash;
        EXPECT(swipe(1, 1));
        delay = 1100;
        break;
    case 6:
        EXPECT(snapshot("return"));
        EXPECT(front == DESKTOP);
        printf("HOME_RESTORED same_pixels=%d\n", last_hash == home_hash);
        tap(calc_x, 100);
        delay = 1850;
        break;
    case 7:
        EXPECT(snapshot("resume"));
        printf("CALC_RESTORED same_id=%d same_pixels=%d\n", win[CALC] == calc_id,
               last_hash == result_hash);
        /* Leave a failed resume visible in the evidence but still test Notes. */
        if (front == CALC)
            EXPECT(swipe(-1, 0));
        delay = 900;
        break;
    case 8:
        EXPECT(front == DESKTOP);
        tap(notes_x, 100);
        delay = 3100;
        break;
    case 9:
        EXPECT(snapshot("notes"));
        EXPECT(front == NOTES);
        notes_id = win[NOTES];
        tap(240, 816);
        delay = 2200;
        break;
    case 10:
#ifndef WITH_IME
        if (!visible_keys()) {
            tap(150, 155);
            usleep(1100000);
            inspect();
            EXPECT(present());
        }
#endif
        EXPECT(snapshot("editor"));
        printf("EDITOR keyboard=%lx\n", keyboard);
#ifdef WITH_IME
        inspect_keyboard();
#endif
        EXPECT(front == NOTES);
#ifdef WITH_IME
        int drawn = visible_keys();
        if (key_hit(456, 580)) {
            printf("REPLAY %s P o r t\n", drawn ? "onscreen" : "undrawn probe");
            const int keys[] = {456, 408, 168, 216};
            for (int i = 0; i < 4; i++) {
                EXPECT(key_hit(keys[i], 580));
                tap(keys[i], 580);
                usleep(360000);
                EXPECT(present());
            }
        } else
#endif
        {
            printf("REPLAY hardware-key alternative p o r t\n");
            const char *letters = "port";
            for (const char *c = letters; *c; c++) {
                int k = XKeysymToKeycode(d, *c);
                EXPECT(k > 0);
                XTestFakeKeyEvent(d, k, True, 0);
                XTestFakeKeyEvent(d, k, False, 0);
                XSync(d, False);
                usleep(160000);
                EXPECT(present());
            }
        }
        delay = 900;
        break;
    case 11:
        EXPECT(snapshot("typed"));
        EXPECT(front == NOTES);
        tap(387, 55);
        delay = 2000;
        break;
    case 12:
        EXPECT(snapshot("saved"));
        EXPECT(front == NOTES);
        EXPECT(swipe(-1, 0));
        delay = 1000;
        break;
    case 13:
        EXPECT(snapshot("home_after_notes"));
        EXPECT(front == DESKTOP);
        tap(notes_x, 100);
        delay = 1600;
        break;
    case 14:
        EXPECT(snapshot("reopen_notes"));
        EXPECT(front == NOTES);
        printf("NOTES_RESTORED same_id=%d\n", win[NOTES] == notes_id);
        EXPECT(swipe(1, 0));
        delay = 2150;
        break;
    case 15:
        EXPECT(front == DESKTOP);
        tap(240, 620);
        usleep(650000);
        inspect();
        EXPECT(present());
        EXPECT(snapshot("final_home"));
        EXPECT(front == DESKTOP);
#ifdef SHELL_VIEWS
        EXPECT(flick(-1));
        delay = 1750;
        break;
    case 16:
        EXPECT(snapshot("task_view"));
        EXPECT(front == DESKTOP && content_hash() != home_content);
        choose_card();
        delay = 1800;
        break;
    case 17:
        EXPECT(snapshot("selected"));
        EXPECT(can_leave() && (win[front] == calc_id || win[front] == notes_id));
        EXPECT(swipe(-1, 0));
        delay = 1600;
        break;
    case 18:
        EXPECT(snapshot("task_return"));
        EXPECT(front == DESKTOP);
        EXPECT(flick(1));
        delay = 1800;
        break;
    case 19:
        EXPECT(snapshot("launcher"));
        EXPECT(front == DESKTOP);
        EXPECT(flick(1));
        delay = 1800;
        break;
    case 20:
        EXPECT(snapshot("events"));
        EXPECT(front == DESKTOP);
        EXPECT(flick(-1));
        delay = 1800;
        break;
    case 21:
        EXPECT(snapshot("launcher_again"));
        EXPECT(front == DESKTOP);
#endif
#ifdef WITH_ORGANISER
        EXPECT(clock_x && calendar_x && clock_x != calendar_x);
        tap(clock_x, 100);
        delay = 2800;
        step = 21;
        break;
    case 22:
        EXPECT(snapshot("clock"));
        if (front == CLOCK_APP)
            EXPECT(swipe(1, 0));
        delay = 1250;
        break;
    case 23:
        EXPECT(snapshot("after_clock"));
        EXPECT(front == DESKTOP);
        tap(calendar_x, 100);
        delay = 3300;
        break;
    case 24:
        EXPECT(snapshot("calendar_setup"));
        EXPECT(front == CALENDAR_APP && offline_choice());
        tap(240, 748);
        delay = 2700;
        break;
    case 25:
        EXPECT(snapshot("calendar"));
        EXPECT(front == CALENDAR_APP);
        EXPECT(swipe(-1, 0));
        delay = 1250;
        break;
    case 26:
        EXPECT(snapshot("after_calendar"));
        EXPECT(front == DESKTOP);
#endif
#ifdef WITH_CHINESE
        tap(notes_x, 100);
        step = 26;
        delay = 1600;
        break;
    case 27:
        EXPECT(snapshot("notes_again"));
        EXPECT(front == NOTES && win[NOTES] == notes_id);
        tap(240, 816);
        delay = 1900;
        break;
    case 28:
        EXPECT(snapshot("layout_en"));
        inspect_keyboard();
        EXPECT(front == NOTES && visible_keys());
        EXPECT(language_flick());
        delay = 1500;
        break;
    case 29: {
        EXPECT(snapshot("layout_zh"));
        EXPECT(front == NOTES);
        inspect_keyboard();
        const int keys[][2] = {{336, 736}, {360, 580}, {288, 654}, {48, 654}, {408, 580}};
        printf("REPLAY pinyin n i h a o\n");
        for (int i = 0; i < 5; ++i) {
            EXPECT(key_hit(keys[i][0], keys[i][1]));
            tap(keys[i][0], keys[i][1]);
            usleep(230000);
            EXPECT(present());
        }
        delay = 900;
        break;
    }
    case 30:
        EXPECT(snapshot("candidates"));
        EXPECT(front == NOTES);
        inspect_keyboard();
        if (key_hit(46, 507)) {
            tap(46, 507);
            delay = 900;
        }
        break;
    case 31:
        EXPECT(snapshot("committed"));
        EXPECT(front == NOTES);
        tap(387, 55);
        delay = 1750;
        break;
    case 32:
        EXPECT(snapshot("saved_zh"));
        EXPECT(front == NOTES && swipe(-1, 0));
        delay = 1300;
        break;
    case 33:
        EXPECT(snapshot("exit_home"));
        EXPECT(front == DESKTOP);
#endif
#ifdef APP_CYCLE
        tap(calc_x, 100);
        last_launch = msec();
        step = 33;
        delay = 1500;
        break;
    case 34:
        EXPECT(snapshot("before_close"));
        EXPECT(front == CALC && win[CALC] == calc_id && last_hash == result_hash);
        first_pid = calculator_pid();
        printf("CYCLE original pid=%d id=%lx\n", first_pid, win[CALC]);
        EXPECT(first_pid > 1 && drop_calculator());
        delay = 1550;
        break;
    case 35:
        EXPECT(snapshot("closed"));
        EXPECT(content_hash() == home_content);
        printf("CYCLE launcher ready elapsed=%ld\n", now - last_launch);
        printf("CYCLE withdrawn=%d exited=%d\n", !win[CALC], calculator_gone(first_pid));
        EXPECT(front == DESKTOP && !win[CALC] && calculator_gone(first_pid));
        tap(calc_x, 100);
        delay = 3000;
        break;
    case 36: {
        EXPECT(snapshot("cold_calc"));
        int pid = calculator_pid();
        printf("CYCLE reopened pid=%d id=%lx\n", pid, win[CALC]);
        EXPECT(front == CALC && pid > 1 && pid != first_pid);
        EXPECT(swipe(1, 0));
        delay = 1250;
        break;
    }
    case 37:
        EXPECT(snapshot("cycle_home"));
        EXPECT(front == DESKTOP);
#endif
        complete = 1;
        printf("REPLAY completed images=%d\n", shots);
        return 1;
    default:
        return -1;
    }
    step++;
    next = msec() + delay;
    return 0;
#undef EXPECT
}
