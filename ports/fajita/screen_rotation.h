// SPDX-License-Identifier: GPL-2.0-or-later
/* The helper can touch only the borrowed, immutable X root and a disjoint
 * span of the CPU reference. All Xlib and GPU access stays on the producer. */
#include <pthread.h>

struct rotation_state { uint32_t state; };
_Static_assert(sizeof(struct rotation_state) == 4 && _Alignof(struct rotation_state) == 4,
               "Rust rotation layout");
int rotation_offer(struct rotation_state *, _Bool available);
int rotation_take(struct rotation_state *, _Bool helper);
void rotation_done(struct rotation_state *);
void rotation_stop(struct rotation_state *);

struct rotation_pool {
    pthread_mutex_t lock;
    pthread_cond_t changed;
    pthread_t thread;
    int started;
    struct rotation_state job;
    const uint32_t *root;
    uint32_t *audit;
};

static struct rotation_pool copy_pool = {
    .lock = PTHREAD_MUTEX_INITIALIZER, .changed = PTHREAD_COND_INITIALIZER
};

static int take_rotation(struct rotation_pool *p, int helper) {
    int end;
    while ((end = rotation_take(&p->job, helper)) < 0)
        pthread_cond_wait(&p->changed, &p->lock);
    return end;
}

static void *copy_root_rows(void *arg) {
    struct rotation_pool *p = arg;
    pthread_mutex_lock(&p->lock);
    int end;
    while ((end = take_rotation(p, 1)) > 0) {
        uint32_t *audit = p->audit;
        pthread_mutex_unlock(&p->lock);
        rotate_rows(audit, p->root, SCREEN_RASTER_PITCH / 4, 0, end);
        pthread_mutex_lock(&p->lock);
        rotation_done(&p->job);
        pthread_cond_signal(&p->changed);
    }
    pthread_mutex_unlock(&p->lock);
    return NULL;
}

static void open_rotation(struct rotation_pool *p, const uint32_t *root) {
    p->root = root;
    p->started = !pthread_create(&p->thread, NULL, copy_root_rows, p);
}

static void rotate_root(struct rotation_pool *p, uint32_t *audit) {
    pthread_mutex_lock(&p->lock);
    p->audit = audit;
    int start = rotation_offer(&p->job, p->started);
    if (start)
        pthread_cond_signal(&p->changed);
    pthread_mutex_unlock(&p->lock);
    rotate_rows(audit, p->root, SCREEN_RASTER_PITCH / 4, start, HEIGHT);
    pthread_mutex_lock(&p->lock);
    int end = take_rotation(p, 0);
    p->audit = NULL;
    pthread_mutex_unlock(&p->lock);
    if (end)
        rotate_rows(audit, p->root, SCREEN_RASTER_PITCH / 4, 0, end);
}

static void close_rotation(struct rotation_pool *p) {
    if (p->started) {
        pthread_mutex_lock(&p->lock);
        rotation_stop(&p->job);
        pthread_cond_signal(&p->changed);
        pthread_mutex_unlock(&p->lock);
        pthread_join(p->thread, NULL);
        p->started = 0;
    }
    p->root = NULL;
}
