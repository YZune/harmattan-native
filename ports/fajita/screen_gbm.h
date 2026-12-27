// SPDX-License-Identifier: GPL-2.0-or-later
/* Native handles live only in the worker. PID 1 gives this endpoint to
 * mcompositor's renderer, never the startup or application workers. */
#include <sys/random.h>
#include "screen_fd.h"
#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK) || defined(UI_TRACE)
#include "motion_tag.h"
#endif

struct screen_front {
    uint32_t displayed, pending;
    struct screen_ticket ticket;
};
_Static_assert(sizeof(struct screen_front) == 16, "Rust GBM ownership");
uint32_t gles_screen_layout(uint32_t pitch, int64_t bytes);
unsigned screen_offer(struct screen_front *, unsigned low, unsigned high);
int screen_ack(struct screen_front *, unsigned low, unsigned high, unsigned installed);
_Bool screen_destroy(struct screen_front *, unsigned slot);

static struct screen_front front_buffers;
static struct held_frame {
    struct gbm_surface *surface;
    struct gbm_bo *bo;
} held[2];
static int publish_fd = -1;

static void unlock_front(unsigned slot) {
    struct held_frame *f = &held[slot - 1];
    gbm_surface_release_buffer(f->surface, f->bo);
    *f = (struct held_frame){0};
}

/* Xorg sends its receipt before replying to the synchronous X request.
 * Do not trust a client asking us to recycle a still displayed buffer. */
static int collect_front(struct gbm_surface *recover) {
    if (!front_buffers.pending)
        return !recover;
    struct screen_receipt a;
    if (screen_recv(publish_fd, &a, sizeof a, MSG_TRUNC) != sizeof a)
        return 0;
    int drop = screen_ack(&front_buffers, a.ticket.low, a.ticket.high, a.installed);
    if (drop < 0)
        return 0;
    int ok = !recover;
    if (drop) {
        struct held_frame f = held[drop - 1];
        if (!a.installed && recover == f.surface)
            ok = read_frame(f.bo, gbm_bo_get_stride(f.bo), swap_pixels);
        unlock_front(drop);
    }
    return ok;
}

static void destroy_front(struct gbm_surface *gbm) {
    if (!collect_front(NULL))
        _exit(75);
    for (unsigned i = 0; i < 2; ++i)
        if (held[i].surface == gbm && screen_destroy(&front_buffers, i + 1))
            unlock_front(i + 1);
}

static int publish_front(struct gbm_surface *gbm, struct gbm_bo *bo, unsigned pitch,
                         struct screen_offer *offer) {
    if (publish_fd < 0 || gbm_bo_get_modifier(bo) != 0)
        return 0;
    struct frame_map *map = map_frame(bo, pitch);
    if (!map || !gles_screen_layout(pitch, lseek(map->fd, 0, SEEK_END)))
        return 0;
    struct screen_record record = {.pitch = pitch};
    if (getrandom(&record.ticket, sizeof record.ticket, 0) != sizeof record.ticket)
        return 0;
#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK) || defined(UI_TRACE)
    if (!screen_sync(map->fd, 0, 0))
        return 0;
    offer->tag = motion_grid(map->pixels, pitch, TAG_X11, &offer->sum);
    if (!screen_sync(map->fd, 1, 0))
        return 0;
#endif
    struct screen_ticket t = record.ticket;
    unsigned slot = screen_offer(&front_buffers, t.low, t.high);
    if (!slot)
        return 0;
    if (!screen_send_fd(publish_fd, &record, map->fd)) {
        screen_ack(&front_buffers, t.low, t.high, 0);
        return 0;
    }
    held[slot - 1] = (struct held_frame){gbm, bo};
    offer->ticket = t;
    return 1;
}
