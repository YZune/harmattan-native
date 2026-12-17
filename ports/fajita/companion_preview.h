/* SPDX-License-Identifier: GPL-2.0-only */
/* One writer, one USB reader. Each owns a slot. Exchange the third slot
 * with acquire/release so neither waits for the other or reuses a page
 * being compressed. Bit 2 marks an unread frame. */
_Static_assert(W % 3 == 0 && H % 3 == 0, "whole preview cells required");
enum { PREVIEW_ROW = W/3*4, PREVIEW_BYTES = PREVIEW_ROW*(H/3), PREVIEW_NEW = 4 };
struct preview {
    int mailbox;
    unsigned char frame[3][PREVIEW_BYTES];
};

static int preview_take(struct preview *p, int *reader) {
    if (!(__atomic_load_n(&p->mailbox, __ATOMIC_ACQUIRE) & PREVIEW_NEW))
        return 0;
    *reader = __atomic_exchange_n(&p->mailbox, *reader, __ATOMIC_ACQ_REL) & 3;
    return 1;
}

/* Sample the same centres as a full capture. Only the submitted rows of
 * a Turnip output slot are valid. Preserve all other rows from the last
 * publication, which remains immutable even if the reader has taken it. */
static void preview_publish(struct preview *p, int *writer, int *last,
                            const unsigned char *src, int pitch, struct rows rows) {
    int index = *writer;
    unsigned char *dst = p->frame[index];
    int first = (rows.begin + 1)/3, end = (rows.end + 1)/3;
    if (first)
        memcpy(dst, p->frame[*last], first * PREVIEW_ROW);
    if (end < H/3)
        memcpy(dst + end * PREVIEW_ROW, p->frame[*last] + end * PREVIEW_ROW,
               (H/3 - end) * PREVIEW_ROW);
    for (int y = first; y < end; ++y) {
        const unsigned char *row = src + (3*y + 1) * pitch;
        for (int x = 0; x < W/3; ++x)
            memcpy(dst + y * PREVIEW_ROW + x*4, row + (3*x + 1)*4, 4);
    }
    *last = index;
    *writer = __atomic_exchange_n(&p->mailbox, index | PREVIEW_NEW, __ATOMIC_ACQ_REL) & 3;
}
