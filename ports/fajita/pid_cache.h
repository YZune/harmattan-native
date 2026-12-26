// SPDX-License-Identifier: GPL-2.0-or-later
/* Private scanout/governor/pid_cache.rs ABI for foreground `_NET_WM_PID`
 * caching and PropertyChange watch tracking. Owned by the display thread. */
#ifndef FAJITA_PID_CACHE_H
#define FAJITA_PID_CACHE_H

#include <stdint.h>

enum { PID_CACHE_CAP = 32 };

/* One bottom-to-top scan. Rust calls lookup only for eligible clients. */
struct foreground {
    uint64_t window, pid;
    int32_t canvas_width, canvas_height;
};
struct window_info {
    uint64_t window;
    int32_t width, height, depth, input_output, override_redirect;
    int32_t home, keyboard, lock_surface;
};
_Static_assert(sizeof(struct foreground) == 24 && _Alignof(struct foreground) == 8,
               "Rust foreground layout");
_Static_assert(sizeof(struct window_info) == 40 && _Alignof(struct window_info) == 8,
               "Rust window info layout");
void foreground_observe(struct foreground *, const struct window_info *, uint64_t (*lookup)(uint64_t));

struct pid_cache_entry {
    uint64_t window;
    uint64_t pid;
    int32_t seen;
    int32_t pad;
};

struct pid_watch_entry {
    uint64_t window;
    int32_t seen;
    int32_t pad;
};

struct pid_cache {
    struct pid_cache_entry entries[PID_CACHE_CAP];
    struct pid_watch_entry watched[PID_CACHE_CAP];
};

struct pid_lookup {
    uint64_t pid;
    int32_t need_watch;
    int32_t cacheable;
};

_Static_assert(sizeof(struct pid_cache_entry) == 24 && _Alignof(struct pid_cache_entry) == 8,
               "Rust pid_cache_entry layout");
_Static_assert(sizeof(struct pid_watch_entry) == 16 && _Alignof(struct pid_watch_entry) == 8,
               "Rust pid_watch_entry layout");
_Static_assert(sizeof(struct pid_cache) == 1280 && _Alignof(struct pid_cache) == 8,
               "Rust pid_cache layout");
_Static_assert(sizeof(struct pid_lookup) == 16 && _Alignof(struct pid_lookup) == 8,
               "Rust pid_lookup layout");

void pid_cache_begin_scan(struct pid_cache *c);
void pid_cache_invalidate_property(struct pid_cache *c, uint64_t window);
void pid_cache_invalidate_window(struct pid_cache *c, uint64_t window);
struct pid_lookup pid_cache_prepare(struct pid_cache *c, uint64_t window);
void pid_cache_store(struct pid_cache *c, uint64_t window, uint64_t pid);
void pid_cache_end_scan(struct pid_cache *c);

#endif
