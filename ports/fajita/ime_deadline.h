/* Bound input repaints independently of Xlib and the scanout worker.
 * X11 timestamps are in milliseconds. The reader and last flip use us. */
#ifndef FAJITA_IME_DEADLINE_H
#define FAJITA_IME_DEADLINE_H
#include <stdint.h>

struct ime_deadlines {
    int pending;
    unsigned long changed, following;
};

static inline void ime_update(struct ime_deadlines *q, unsigned long stamp) {
    /* Two paints can arrive before the first scanout slot is free. Keep
     * the first deadline for each of the two reads. Further damage is
     * coalesced, never allowed to postpone either read. */
    if (!q->pending) {
        q->changed = stamp;
        q->pending = 1;
    } else if (q->pending == 1 && stamp != q->changed) {
        q->following = stamp;
        q->pending = 2;
    }
}

static inline long ime_budget(struct ime_deadlines *q, long now, long last, unsigned redraw_ms) {
    if (!q->pending)
        return 0;
    /* Xorg timestamps use the low 32 bits of monotonic milliseconds.
     * Ignore an old or future event, including across a clock wrap. */
    uint32_t age = (uint32_t)(now / 1000) - (uint32_t)q->changed;
    if (--q->pending)
        q->changed = q->following;
    const long limit = redraw_ms * 1000L;
    if (age >= redraw_ms || last <= 0 || now < last || now - last >= limit)
        return 0;
    long since_damage = age * 1000 + now % 1000;
    long since_write = now - last;
    return limit - (since_damage > since_write ? since_damage : since_write);
}
#endif
