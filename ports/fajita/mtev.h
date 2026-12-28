/* The display thread owns one zero-initialized type A frame across all
 * input sources. Rust selects the events. Only C uses Linux input_event. */
#include "contacts.h"

enum { MTEV_EVENTS = 3 + MTEV_LIMIT * 5 + 1 + 2 };
struct mtev_event { uint32_t field; int32_t value; };
struct mtev_frame { struct mtev_event events[MTEV_EVENTS]; uint32_t count; };
struct mtev_span { uint32_t first, len; };
_Static_assert(sizeof(struct mtev_frame) == 292 && _Alignof(struct mtev_frame) == 4 &&
               sizeof(struct mtev_span) == 8, "Rust mtev layout");

struct mtev_span mtev_report(struct mtev_frame *, const struct contacts *, struct action);

static int panel_contact(const struct contacts *c, struct action a) {
    /* Field order matches adapters/input/mtev.rs. Leave timestamps zero. */
    static const struct input_event codes[] = {
        {.type = EV_KEY, .code = BTN_TOUCH},
        {.type = EV_ABS, .code = ABS_X},
        {.type = EV_ABS, .code = ABS_Y},
        {.type = EV_ABS, .code = ABS_MT_POSITION_X},
        {.type = EV_ABS, .code = ABS_MT_POSITION_Y},
        {.type = EV_ABS, .code = ABS_MT_TOUCH_MAJOR},
        {.type = EV_ABS, .code = ABS_MT_TRACKING_ID},
        {.type = EV_SYN, .code = SYN_MT_REPORT},
        {.type = EV_SYN, .code = SYN_REPORT},
    };
    static struct mtev_frame frame;
    struct mtev_span span = mtev_report(&frame, c, a);
    if (!span.len || span.first >= MTEV_EVENTS || span.len > MTEV_EVENTS - span.first)
        return 0;
    struct input_event events[MTEV_EVENTS];
    for (uint32_t i = 0; i < span.len; ++i) {
        struct mtev_event e = frame.events[span.first + i];
        if (e.field >= sizeof codes / sizeof *codes)
            return 0;
        events[i] = codes[e.field];
        events[i].value = e.value;
    }
    ssize_t len = span.len * sizeof *events;
    return write(PANEL_FD, events, len) == len;
}
