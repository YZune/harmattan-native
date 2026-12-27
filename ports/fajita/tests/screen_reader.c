// SPDX-License-Identifier: GPL-2.0-or-later
/* Exercise the real bridge and Rust cache over local sockets. Only the X
 * request, Vulkan calls and allocator are simulated. No DRM node is used. */
#define _GNU_SOURCE
#define VK_NO_PROTOTYPES
#include <assert.h>
#include <stdio.h>
#include <unistd.h>
#include <sys/random.h>
#include <vulkan/vulkan_core.h>
#include "../rotate.h"
#ifndef MSG_CMSG_CLOEXEC
#define MSG_CMSG_CLOEXEC 0
#endif
#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

enum { WIDTH = 480, HEIGHT = 854, CANVAS_H = 480 };
static int share_source = 1, gpu_off, allocations, buffers, fail_alloc, attempt_fd;
static VkPhysicalDeviceMemoryProperties memory = {.memoryTypeCount = 3};
static VkDevice device;
struct surface { VkBuffer buffer; VkDeviceMemory allocation; };
struct screen_input { VkBuffer buffer; unsigned pitch; uint64_t id; };
static struct screen_input selected_input;
struct gpu_slot { int fd; };
static int export_release(struct gpu_slot *s) { return dup(s->fd); }

static VkResult mock_GetMemoryFdPropertiesKHR(VkDevice d, VkExternalMemoryHandleTypeFlagBits kind,
                                               int fd, VkMemoryFdPropertiesKHR *props) {
    assert(d == device && fd >= 0 && kind == VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT);
    props->memoryTypeBits = 6;
    return VK_SUCCESS;
}
static VkResult mock_CreateBuffer(VkDevice d, const VkBufferCreateInfo *info, void *a, VkBuffer *buffer) {
    const VkExternalMemoryBufferCreateInfo *ext = info->pNext;
    assert(d == device && !a && info->usage == VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);
    assert(ext->handleTypes == VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT);
    *buffer = (VkBuffer)(uintptr_t)++buffers;
    return VK_SUCCESS;
}
static void mock_GetBufferMemoryRequirements(VkDevice d, VkBuffer buffer, VkMemoryRequirements *req) {
    assert(d == device && buffer);
    *req = (VkMemoryRequirements){.memoryTypeBits = 5, .size = WIDTH*HEIGHT*4};
}
static VkResult mock_AllocateMemory(VkDevice d, const VkMemoryAllocateInfo *info, void *a, VkDeviceMemory *out) {
    const VkImportMemoryFdInfoKHR *imp = info->pNext;
    const VkMemoryDedicatedAllocateInfo *dedicated = imp->pNext;
    assert(d == device && !a && info->memoryTypeIndex == 2 && dedicated->buffer);
    assert(imp->handleType == VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT);
    attempt_fd = imp->fd;
    assert(lseek(attempt_fd, 0, SEEK_END) == (int64_t)info->allocationSize);
    if (fail_alloc)
        return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    assert(!close(attempt_fd));
    *out = (VkDeviceMemory)(uintptr_t)++allocations;
    return VK_SUCCESS;
}
static VkResult mock_BindBufferMemory(VkDevice d, VkBuffer b, VkDeviceMemory m, VkDeviceSize offset) {
    assert(d == device && b && m && !offset);
    return VK_SUCCESS;
}
static void mock_DestroyBuffer(VkDevice d, VkBuffer b, void *a) {
    assert(d == device && b && !a && buffers-- > 0);
}
static void mock_FreeMemory(VkDevice d, VkDeviceMemory m, void *a) {
    assert(d == device && m && !a && allocations-- > 0);
}
#define GPU_FN(name) mock_##name
#include "../screen_import.h"
#undef GPU_FN

#define FAJITA_SCREEN_X11_H
typedef struct { int width, height, bytes_per_line; char *data; } XImage;
static XImage portrait, image, *shared_surface = &image;
static int peer, file;
static struct screen_record sent;
static int screen_reader(void) { return peer; }
static int screen_opcode(int fd) { assert(fd == peer); return 128; }
static struct screen_reply screen_request(int fd, int op, int action, int window, struct screen_ticket ticket) {
    assert(fd == peer && op == 128 && action == SCREEN_SAMPLE && !window);
    assert(screen_recv(peer, &sent.ticket, sizeof ticket, 0) == sizeof ticket);
    assert(!memcmp(&ticket, &sent.ticket, sizeof ticket));
    assert(screen_send_fd(peer, &sent, file));
    return (struct screen_reply){.success = 1, .changes = 2, .raster = 1};
}
static ssize_t ticket_bytes(void *p, size_t n, unsigned flags) {
    static unsigned count;
    assert(n == sizeof(struct screen_ticket) && !flags);
    memset(p, ++count, n);
    return n;
}
#define getrandom ticket_bytes
#include "../screen_reader.h"
#undef getrandom

static void endpoint(const char *name, int fd) {
    char value[32];
    snprintf(value, sizeof value, "%d", fd);
    assert(fd >= 3 && !setenv(name, value, 1));
}
static void discarded(void) {
    struct screen_ticket ticket;
    assert(!selected_input.buffer && !imports.active);
    assert(screen_recv(peer, &ticket, sizeof ticket, 0) == sizeof ticket);
    assert(!memcmp(&ticket, &sent.ticket, sizeof ticket));
}

int main(int argc, char **argv) {
    int pair[2];
#ifdef __linux__
    int type = SOCK_SEQPACKET;
#else
    int type = SOCK_DGRAM;
#endif
    assert(!socketpair(AF_UNIX, type, 0, pair));
    endpoint(SCREEN_SCAN_FD, pair[0]);
    peer = pair[1];
    FILE *root = tmpfile(), *overlay = tmpfile();
    static uint32_t packed[WIDTH][HEIGHT], expected[HEIGHT][WIDTH], audit[HEIGHT][WIDTH];
    assert(root && overlay && !ftruncate(fileno(overlay), 3584*WIDTH));
    for (unsigned y = 0; y < WIDTH; ++y) {
        for (unsigned x = 0; x < HEIGHT; ++x)
            packed[y][x] = y * HEIGHT + x;
        assert(pwrite(fileno(root), packed[y], sizeof packed[y], y*SCREEN_RASTER_PITCH) == sizeof packed[y]);
    }
    assert(!ftruncate(fileno(root), SCREEN_RASTER_PITCH*WIDTH));
    endpoint(SCREEN_RASTER_FD, dup(fileno(root)));
    rotate_screen(*expected, *packed);
    file = fileno(root);
    sent.pitch = SCREEN_RASTER_PITCH;
    assert(read_screen(*audit) == &portrait && selected_input.pitch == SCREEN_RASTER_PITCH);
    assert(!memcmp(audit, expected, sizeof audit) && imports.active);
    release_screen();
    discarded();

    /* The GBM image is deliberately empty. Independent reference pixels
     * must come from the X root even on a compositor submission. */
    file = fileno(overlay);
    sent.pitch = 3584;
    sent.generation = 2;
    for (unsigned i = 0; i < 2; ++i) {
        memset(audit, 0, sizeof audit);
        assert(read_screen(*audit) == &portrait && selected_input.id == 2 && selected_input.pitch == 3584);
        assert(portrait.data == (char *)audit && !memcmp(audit, expected, sizeof audit));
        assert(allocations == 2 && buffers == 2 && import_serial == 2);
        struct gpu_slot slot = {.fd = file};
        submit_screen(&slot, !i);
        struct screen_record done;
        int fd = screen_receive_fd(peer, sent.ticket, &done);
        assert(fd >= 0 && done.generation == 2 && !selected_input.buffer && !imports.active);
        close(fd);
    }
    assert(screen_source.composite == 2 && screen_source.fences == 2 && screen_source.verified == 2);
    if (argc == 1) {
        /* Failed allocation leaves ownership of the duplicate with us.
         * Close it and return the unused loan without a fence. */
        fail_alloc = 1;
        sent.pitch = 3456;
        assert(!read_screen(*audit) && import_step == 4);
        assert(fcntl(attempt_fd, F_GETFD) < 0 && buffers == 2 && allocations == 2);
        discarded();
    } else if (!strcmp(argv[1], "stale")) {
        /* A known fd cannot authenticate a previous publication. */
        sent.generation = 1;
        assert(!read_screen(*audit) && import_serial == 2 && screen_source.reads == 3);
        discarded();
    } else {
        /* After enqueueing, a failed sync_file export cannot return an
         * unused ticket. Lock out reuse, including at bridge shutdown. */
        assert(!strcmp(argv[1], "lost-release"));
        assert(read_screen(*audit) == &portrait && imports.active);
        struct gpu_slot slot = {.fd = -1};
        submit_screen(&slot, 0);
        release_screen();
        assert(imports.active && !selected_input.buffer && screen_source.fd == -1);
        assert(screen_source.fences == 2 && screen_source.composite == 3);
        struct screen_ticket ticket;
        assert(screen_recv(peer, &ticket, sizeof ticket, 0) <= 0);
    }
    assert(!share_source && screen_source.errors == 1);
    report_screen();
    if (imports.active) {
        assert(buffers == 2 && allocations == 2);
        /* Only the simulated device teardown can release the pinned views. */
        for (unsigned i = 0; i < sizeof imported / sizeof *imported; ++i)
            close_import(&imported[i]);
    }
    assert(!buffers && !allocations);
    fclose(root);
    fclose(overlay);
    close(peer);
}
