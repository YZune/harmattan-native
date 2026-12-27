// SPDX-License-Identifier: GPL-2.0-or-later
/* Linux / Turnip bindings. A successful vkAllocateMemory consumes only
 * the duplicate. The cache key stays pinned by an independent fd. */
#include <sys/stat.h>
#include "screen_fd.h"

struct screen_key {
    uint64_t device, inode;
    int64_t size;
    uint32_t pitch;
};
struct import_cache {
    struct screen_key keys[4];
    uint32_t next, active;
};
_Static_assert(sizeof(struct import_cache) == 136, "Rust screen cache");
unsigned screen_import(struct import_cache *, const struct screen_key *, int,
                       _Bool (*bind)(unsigned, int, unsigned, int64_t));
_Bool screen_release(struct import_cache *, _Bool completed);
unsigned screen_memory_type(unsigned available, unsigned required, unsigned count);
static struct import_cache imports;
static struct imported_screen {
    struct surface view;
    uint64_t id;
    unsigned length;
    int fd;
} imported[4];
static uint64_t import_serial;
static unsigned import_step;

static void close_import(struct imported_screen *s) {
    if (s->view.buffer)
        GPU_FN(DestroyBuffer)(device, s->view.buffer, NULL);
    if (s->view.allocation)
        GPU_FN(FreeMemory)(device, s->view.allocation, NULL);
    if (s->length && s->fd >= 0)
        close(s->fd);
    *s = (struct imported_screen){0};
}

static int bind_external(struct imported_screen *s, int fd, unsigned length, int64_t bytes) {
    import_step = 1;
    PFN_vkGetMemoryFdPropertiesKHR properties = GPU_FN(GetMemoryFdPropertiesKHR);
    VkMemoryFdPropertiesKHR types = {.sType = VK_STRUCTURE_TYPE_MEMORY_FD_PROPERTIES_KHR};
    const VkExternalMemoryHandleTypeFlagBits dma = VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT;
    if (!properties || properties(device, dma, fd, &types) != VK_SUCCESS)
        return 0;
    s->length = length;
    s->fd = fcntl(fd, F_DUPFD_CLOEXEC, 3);
    if (s->fd < 0)
        return 0;
    import_step = 2;
    VkExternalMemoryBufferCreateInfo external = {
        .sType = VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_BUFFER_CREATE_INFO, .handleTypes = dma};
    VkBufferCreateInfo buffer = {.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
        .pNext = &external, .size = bytes, .usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT};
    if (GPU_FN(CreateBuffer)(device, &buffer, NULL, &s->view.buffer) != VK_SUCCESS)
        return 0;
    VkMemoryRequirements req;
    GPU_FN(GetBufferMemoryRequirements)(device, s->view.buffer, &req);
    unsigned type = screen_memory_type(types.memoryTypeBits, req.memoryTypeBits, memory.memoryTypeCount);
    import_step = 3;
    if (type >= memory.memoryTypeCount || req.size > (VkDeviceSize)bytes)
        return 0;
    VkMemoryDedicatedAllocateInfo dedicated = {.sType = VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO,
        .buffer = s->view.buffer};
    VkImportMemoryFdInfoKHR input = {.sType = VK_STRUCTURE_TYPE_IMPORT_MEMORY_FD_INFO_KHR,
        .pNext = &dedicated, .handleType = dma, .fd = fcntl(fd, F_DUPFD_CLOEXEC, 3)};
    if (input.fd < 0)
        return 0;
    VkMemoryAllocateInfo alloc = {.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, .pNext = &input,
        .allocationSize = bytes, .memoryTypeIndex = type};
    import_step = 4;
    if (GPU_FN(AllocateMemory)(device, &alloc, NULL, &s->view.allocation) != VK_SUCCESS) {
        close(input.fd);
        return 0;
    }
    import_step = 5;
    if (GPU_FN(BindBufferMemory)(device, s->view.buffer, s->view.allocation, 0) != VK_SUCCESS)
        return 0;
    s->id = ++import_serial;
    import_step = 0;
    return 1;
}

static _Bool bind_screen(unsigned index, int fd, unsigned length, int64_t bytes) {
    struct imported_screen *s = &imported[index];
    close_import(s);
    if (bind_external(s, fd, length, bytes))
        return 1;
    close_import(s);
    return 0;
}
