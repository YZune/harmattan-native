/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef FAJITA_SCANOUT_QUEUE_H
#define FAJITA_SCANOUT_QUEUE_H
#include <stdbool.h>
#include <stdint.h>

/* Private scanout/lib.rs ABI. Zero-initialize once. Only Rust touches
 * the contents, under output.mutex. No storage is borrowed across calls. */
struct scanout_queue { uint32_t opaque[3]; };
struct page_ring { uint32_t opaque[6]; };
uint32_t page_next(const struct page_ring *);
uint32_t page_target(struct page_ring *, struct rows *change);
enum { SCAN_IDLE, SCAN_WAIT, SCAN_PRESENTED, SCAN_REPAINT, SCAN_STOP };
struct scanout_decision { uint32_t action, slot; };
_Static_assert(FRAME_SLOTS == 2 && sizeof(struct scanout_queue) == 12 &&
               _Alignof(struct scanout_queue) == 4 && sizeof(struct scanout_decision) == 8,
               "Rust scanout queue layout");

uint32_t scanout_depth(const struct scanout_queue *);
uint32_t scanout_pending(const struct scanout_queue *);
/* Reserve and claim return FRAME_SLOTS if no slot is available. */
uint32_t scanout_reserve(struct scanout_queue *);
bool scanout_submit(struct scanout_queue *, uint32_t slot, bool ok);
uint32_t scanout_claim(struct scanout_queue *);
/* Fence status is resolved by the writer outside the queue lock.
 * Publish it together with the write result under the lock. */
struct gpu_completion { int32_t result, failure_step; };
_Static_assert(sizeof(struct gpu_completion) == 8, "Rust GPU completion layout");
struct gpu_completion scanout_finish(int32_t result, int32_t fence_step, uint32_t slot,
                                     bool check, bool (*matches)(uint32_t));
bool scanout_complete(struct scanout_queue *, uint32_t slot, struct gpu_completion, bool written);
bool scanout_ready(const struct scanout_queue *);
void scanout_stop(struct scanout_queue *);
struct scanout_decision scanout_retire(struct scanout_queue *, uint32_t keep);
#endif
