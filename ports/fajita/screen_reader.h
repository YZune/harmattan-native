// SPDX-License-Identifier: GPL-2.0-or-later
/* One ordered sample on the damage connection. While Xorg has lent us
 * its pixmap, do not start another X request or wait for a page flip. */
#include <sys/random.h>
#include "../../adapters/graphics/screen_x11.h"
#include "screen_rotation.h"

static struct {
    int fd, opcode;
    struct screen_ticket ticket;
    unsigned changes, declined, generation, copies, reason, backing, reused;
    unsigned reads, composite, raster, errors, checks;
    unsigned fences, verified;
    const uint32_t *root;
} screen_source = {.fd = -1, .opcode = -1};

static unsigned source_bit(void) {
    return screen_source.generation ? 2 : 1;
}

static void open_screen(void) {
    screen_source.opcode = 0;
    screen_source.fd = screen_endpoint(SCREEN_SCAN_FD);
    int raster = screen_endpoint(SCREEN_RASTER_FD);
    if (raster < 0)
        return;
    if (screen_source.fd >= 0 && lseek(raster, 0, SEEK_END) == SCREEN_RASTER_PITCH * CANVAS_H) {
        void *p = mmap(NULL, SCREEN_RASTER_PITCH * CANVAS_H, PROT_READ, MAP_SHARED, raster, 0);
        if (p != MAP_FAILED) {
            screen_source.root = p;
            screen_source.opcode = screen_opcode(screen_reader());
            if (screen_source.opcode)
                open_rotation(&copy_pool, screen_source.root);
        }
    }
    close(raster);
}

static void return_screen(int exported_fd) {
    if (!(screen_source.ticket.low || screen_source.ticket.high))
        return;
    selected_input = (struct screen_input){0};
    struct screen_record done = {.ticket = screen_source.ticket, .generation = screen_source.generation};
    int ok = exported_fd >= 0 ? screen_send_fd(screen_source.fd, &done, exported_fd) :
        exported_fd == -1 && screen_send(screen_source.fd, &done.ticket, sizeof done.ticket);
    if (!screen_release(&imports, ok)) {
        share_source = 0;
        ++screen_source.errors;
        close(screen_source.fd);
        screen_source.fd = -1;
    }
    screen_source.ticket = (struct screen_ticket){0};
}

static void release_screen(void) {
    return_screen(-1);
}

static void submit_screen(struct gpu_slot *slot, int check) {
    int fd = export_release(slot);
    /* A failure after submission must not look like an unused lease.
     * Closing the channel makes the DDX quarantine this source. */
    return_screen(fd >= 0 ? fd : -2);
    if (fd >= 0) {
        ++screen_source.fences;
        close(fd);
    }
    if (!screen_source.generation)
        ++screen_source.raster;
    else
        ++screen_source.composite;
    screen_source.checks += !!check;
    if (check)
        screen_source.verified |= source_bit();
}

static XImage *read_screen(uint32_t *audit) {
    if (screen_source.opcode < 0)
        open_screen();
    if (!screen_source.opcode || screen_source.fd < 0)
        return NULL;
    struct screen_ticket ticket;
    if (getrandom(&ticket, sizeof ticket, 0) != sizeof ticket || !(ticket.low || ticket.high) ||
        !screen_send(screen_source.fd, &ticket, sizeof ticket))
        goto failed;
    struct screen_reply reply = screen_request(screen_reader(), screen_source.opcode, SCREEN_SAMPLE, 0, ticket);
    screen_source.changes = reply.changes;
    screen_source.declined = reply.declined;
    screen_source.copies = reply.copies;
    screen_source.reason = reply.reason;
    screen_source.backing = reply.raster;
    screen_source.reused = reply.reused;
    if (!reply.success)
        goto failed;
    screen_source.ticket = ticket;
    struct screen_record record;
    int fd = screen_receive_fd(screen_source.fd, ticket, &record);
    if (fd < 0)
        goto failed;
    struct stat st;
    unsigned slot = 0;
    if (reply.raster == 1 && (!record.generation || record.generation == reply.changes) &&
        !fstat(fd, &st)) {
        struct screen_key key = {st.st_dev, st.st_ino, lseek(fd, 0, SEEK_END), record.pitch};
        slot = screen_import(&imports, &key, fd, bind_screen);
        if (slot) {
            struct imported_screen *s = &imported[slot-1];
            /* Sample the actual X root for damage, recovery and independent
             * readback. Even on a GBM frame the reference must see what
             * XRender painted. Only the GPU consumes the imported input. */
            rotate_root(&copy_pool, audit);
            selected_input = (struct screen_input){s->view.buffer, record.pitch, s->id};
        }
    }
    close(fd);
    if (!slot)
        goto failed;
    ++screen_source.reads;
    screen_source.generation = record.generation;
    portrait = *shared_surface;
    portrait.width = WIDTH;
    portrait.height = HEIGHT;
    portrait.bytes_per_line = WIDTH * 4;
    portrait.data = (char *)audit;
    return &portrait;
failed:
    release_screen();
    /* A broken transport or an incompatible import must not keep
     * stalling subsequent frames. Leave the X11 reader available. */
    share_source = 0;
    ++screen_source.errors;
    return NULL;
}

static void report_screen(void) {
    printf("GPU dma published=%u declined=%u imports=%llu reads=%u composite=%u raster=%u "
           "checked=%u errors=%u step=%u fences=%u copies=%u reason=%u backing=%u support=%u verified=%u reused=%u\n",
           screen_source.changes, screen_source.declined, (unsigned long long)import_serial,
           screen_source.reads, screen_source.composite, screen_source.raster,
           screen_source.checks, screen_source.errors, import_step, screen_source.fences,
           screen_source.copies, screen_source.reason, screen_source.backing, share_source, screen_source.verified,
           screen_source.reused);
    close_rotation(&copy_pool);
    if (screen_source.root)
        munmap((void *)screen_source.root, SCREEN_RASTER_PITCH * CANVAS_H);
    if (!gpu_off && !imports.active)
        for (unsigned i = 0; i < sizeof imported / sizeof *imported; ++i)
            close_import(&imported[i]);
    if (screen_source.fd >= 0)
        close(screen_source.fd);
}
