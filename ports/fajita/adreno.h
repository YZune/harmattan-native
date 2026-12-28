/* Vulkan compute on the 6T's render node. No KMS ownership change.
 * Use Turnip directly to keep the ARM32 desktop independent of Mesa's ABI.
 * Reuse the recorded dispatch while the affected workgroups stay the same. */
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan_core.h>
#include <dlfcn.h>
#include "scale_spv.h"
#ifdef WITH_RETAIL_UI
#include "../../adapters/graphics/card_wire.h"
#include "card_spv.h"
#include <pthread.h>
#endif

static PFN_vkGetInstanceProcAddr vk_proc;
static VkInstance instance;
static VkDevice device;
static VkQueue queue;
static VkPipeline pipeline;
static VkPipelineLayout layout;
static PFN_vkCmdDispatchBase dispatch_base;
static unsigned int partial_frames;
static VkPhysicalDeviceMemoryProperties memory;
static int gpu_frames, gpu_off, gpu_step;
static VkResult gpu_result;
static long gpu_elapsed;
static PFN_vkQueueSubmit submit;
static PFN_vkWaitForFences wait_fences;
static PFN_vkResetFences reset_fences;

struct surface {
    VkBuffer buffer;
    VkDeviceMemory allocation;
    void *data;
};
#ifdef SHARED_SCREEN
/* Only the producer changes the selection. A new import has a fresh
 * identity even if the previous Vulkan handle has been recycled. */
struct screen_input {
    VkBuffer buffer;
    unsigned pitch;
    uint64_t id;
};
static struct screen_input selected_input;
#endif
/* Two jobs may be in flight. A third target lets the display continue
 * reading the front buffer while the other two are being rendered. */
enum { FRAME_SLOTS = 2 };
#ifdef DIRECT_SCANOUT
enum { FRAME_TARGETS = DIRECT_PAGES };
static uint32_t render_family;
static int exported;
#else
enum { FRAME_TARGETS = FRAME_SLOTS };
#endif
struct gpu_slot {
    struct surface input, output;
    VkCommandBuffer commands;
    VkDescriptorSet set;
    VkFence fence;
    struct rows groups;
    struct dimensions size;
    int acquire;
#ifdef SHARED_SCREEN
    struct screen_input source;
#ifdef DIRECT_SCANOUT
    VkSemaphore release;
#endif
#endif
};
static struct gpu_slot slots[FRAME_TARGETS];
#if defined(PROBE_DENSITY) || defined(WITH_RETINA)
static int density_active;
#ifdef WITH_RETINA
#include "retina.h"
/* Each logical pixel contains either opaque XRGB or the word offset of
 * four Qt samples. No upscaled copy of the whole screen crosses the bus. */
static uint32_t qt_scanout[WIDTH*HEIGHT + 4*MAX_PIXELS];
static unsigned qt_words;
static unsigned density_texel(int x, int y) {
    unsigned value = qt_scanout[(y/2)*WIDTH + x/2];
    return value & 0xff000000 ? value : qt_scanout[value + 2*(y&1) + (x&1)];
}
enum { SCAN_BYTES = sizeof qt_scanout };
#else
/* One 1x X control followed by the same view at 2x in panel orientation. */
static uint32_t density_image[WIDTH * HEIGHT * 5];
static unsigned density_texel(int x, int y) {
    return density_image[WIDTH*HEIGHT + y*2*WIDTH + x];
}
enum { SCAN_BYTES = 4 * SURFACE_BYTES };
#endif
#else
enum { SCAN_BYTES = SURFACE_BYTES };
#endif
#ifdef WITH_RETAIL_UI
/* A thumbnail never consumes a presentation slot. All fixed commands are
 * recorded before either thread runs. Only the queue is shared. */
enum { BUFFER_SETS = FRAME_TARGETS + 1 };
static struct gpu_slot thumbnail;
static VkCommandBuffer filters[CARD_LAYOUTS];
static pthread_mutex_t queue_mutex = PTHREAD_MUTEX_INITIALIZER;
#else
enum { BUFFER_SETS = FRAME_SLOTS };
#endif

#define GPU_CHECK(call) do { \
    gpu_step = __LINE__; \
    gpu_result = (call); \
    if (gpu_result != VK_SUCCESS) return 0; \
} while (0)
#define GPU_FN(name) ((PFN_vk##name)vk_proc(instance, "vk" #name))

static int create_surface(struct surface *s, size_t bytes, int share) {
    VkExternalMemoryBufferCreateInfo external = {
        .sType = VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_BUFFER_CREATE_INFO,
        .handleTypes = VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT};
    VkBufferCreateInfo info = {.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
                               .pNext = share ? &external : NULL,
                               .size = bytes, .usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT};
    GPU_CHECK(GPU_FN(CreateBuffer)(device, &info, NULL, &s->buffer));
    VkMemoryRequirements req;
    GPU_FN(GetBufferMemoryRequirements)(device, s->buffer, &req);
    int chosen = -1;
    for (unsigned i = 0; i < memory.memoryTypeCount; i++) {
        VkMemoryPropertyFlags flags = memory.memoryTypes[i].propertyFlags;
        if ((req.memoryTypeBits & (1u << i)) && (flags & VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT) &&
            (flags & VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)) {
            chosen = i;
            if (flags & VK_MEMORY_PROPERTY_HOST_CACHED_BIT)
                break;
        }
    }
    if (chosen < 0)
        return 0;
    VkExportMemoryAllocateInfo export = {.sType = VK_STRUCTURE_TYPE_EXPORT_MEMORY_ALLOCATE_INFO,
                                         .handleTypes = external.handleTypes};
    VkMemoryAllocateInfo alloc = {.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
                                   .pNext = share ? &export : NULL,
                                   .allocationSize = req.size, .memoryTypeIndex = (unsigned)chosen};
    GPU_CHECK(GPU_FN(AllocateMemory)(device, &alloc, NULL, &s->allocation));
    GPU_CHECK(GPU_FN(BindBufferMemory)(device, s->buffer, s->allocation, 0));
    GPU_CHECK(GPU_FN(MapMemory)(device, s->allocation, 0, VK_WHOLE_SIZE, 0, &s->data));
    return 1;
}

#ifdef DIRECT_SCANOUT
static int export_pages(void) {
    PFN_vkGetMemoryFdKHR get_fd = GPU_FN(GetMemoryFdKHR);
    if (!get_fd || pages.fd < 0)
        return 0;
    for (unsigned i = 0; i < FRAME_TARGETS; ++i) {
        struct surface *s = &slots[i].output;
        VkMemoryGetFdInfoKHR info = {.sType = VK_STRUCTURE_TYPE_MEMORY_GET_FD_INFO_KHR,
            .memory = s->allocation, .handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT};
        int fd = -1;
        if (get_fd(device, &info, &fd) != VK_SUCCESS || fd < 0)
            return 0;
        int ok = import_page(i, fd, s->data);
        close(fd);
        if (!ok)
            return 0;
    }
    return 1;
}

/* The KMS event releases the previous front. The next dispatch on
 * that allocation can acquire it without polling the display thread. */
static VkBufferMemoryBarrier ownership(VkBuffer buffer, int acquire, VkAccessFlags access) {
    return (VkBufferMemoryBarrier){.sType = VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER,
        .srcAccessMask = acquire ? 0 : access,
        .dstAccessMask = acquire ? access : 0,
        .srcQueueFamilyIndex = acquire ? VK_QUEUE_FAMILY_FOREIGN_EXT : render_family,
        .dstQueueFamilyIndex = acquire ? render_family : VK_QUEUE_FAMILY_FOREIGN_EXT,
        .buffer = buffer, .size = VK_WHOLE_SIZE};
}

static void transfer_frame(VkCommandBuffer commands, struct gpu_slot *slot, int acquire) {
    VkBufferMemoryBarrier buffers[2];
    unsigned count = 0;
    if (acquire ? slot->acquire : (exported && slot != &thumbnail))
        buffers[count++] = ownership(slot->output.buffer, acquire, VK_ACCESS_SHADER_WRITE_BIT);
#ifdef SHARED_SCREEN
    if (slot->source.buffer)
        buffers[count++] = ownership(slot->source.buffer, acquire, VK_ACCESS_SHADER_READ_BIT);
#endif
    if (!count)
        return;
    GPU_FN(CmdPipelineBarrier)(commands,
        acquire ? VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT : VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
        acquire ? VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT : VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,
        0, 0, NULL, count, buffers, 0, NULL);
}
#endif

#if defined(SHARED_SCREEN) && defined(DIRECT_SCANOUT)
static int share_source;

static int supports_screen(VkPhysicalDevice gpu) {
    PFN_vkGetPhysicalDeviceExternalBufferProperties buffer_props =
        GPU_FN(GetPhysicalDeviceExternalBufferProperties);
    PFN_vkGetPhysicalDeviceExternalSemaphoreProperties semaphore_props =
        GPU_FN(GetPhysicalDeviceExternalSemaphoreProperties);
    if (!buffer_props || !semaphore_props)
        return 0;
    VkPhysicalDeviceExternalBufferInfo buffer = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_BUFFER_INFO,
        .usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,
        .handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT};
    VkExternalBufferProperties props = {.sType = VK_STRUCTURE_TYPE_EXTERNAL_BUFFER_PROPERTIES};
    buffer_props(gpu, &buffer, &props);
    VkPhysicalDeviceExternalSemaphoreInfo info = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_SEMAPHORE_INFO,
        .handleType = VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_SYNC_FD_BIT};
    VkExternalSemaphoreProperties semaphore = {.sType = VK_STRUCTURE_TYPE_EXTERNAL_SEMAPHORE_PROPERTIES};
    semaphore_props(gpu, &info, &semaphore);
    return (props.externalMemoryProperties.externalMemoryFeatures & VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT) &&
           (semaphore.externalSemaphoreFeatures & VK_EXTERNAL_SEMAPHORE_FEATURE_EXPORTABLE_BIT);
}
#endif

static int create_scaler(VkPhysicalDevice gpu, int use_base);

static int gpu_init(void) {
    gpu_step = 1;
    /* No persistent shader cache or layer discovery. */
    setenv("MESA_SHADER_CACHE_DISABLE", "true", 1);
    void *lib = dlopen("/xl/lib/libvulkan_freedreno.so", RTLD_NOW | RTLD_LOCAL);
    if (!lib)
        return 0;
    vk_proc = (PFN_vkGetInstanceProcAddr)dlsym(lib, "vk_icdGetInstanceProcAddr");
    VkResult (*negotiate)(uint32_t *) = dlsym(lib, "vk_icdNegotiateLoaderICDInterfaceVersion");
    unsigned version = 5;
    if (!vk_proc || !negotiate || negotiate(&version) != VK_SUCCESS || !GPU_FN(CreateInstance))
        return 0;
    VkApplicationInfo app = {.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
                             .pApplicationName = "Fajita", .apiVersion = VK_API_VERSION_1_0};
    PFN_vkEnumerateInstanceVersion supported = GPU_FN(EnumerateInstanceVersion);
    uint32_t api;
    if (supported && supported(&api) == VK_SUCCESS && api >= VK_API_VERSION_1_1)
        app.apiVersion = VK_API_VERSION_1_1;
    VkInstanceCreateInfo create = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
                                   .pApplicationInfo = &app};
    GPU_CHECK(GPU_FN(CreateInstance)(&create, NULL, &instance));
    VkPhysicalDevice gpu;
    uint32_t count = 1;
    GPU_CHECK(GPU_FN(EnumeratePhysicalDevices)(instance, &count, &gpu));
    if (count != 1)
        return 0;
    VkPhysicalDeviceProperties properties;
    GPU_FN(GetPhysicalDeviceProperties)(gpu, &properties);
    gpu_step = 2;
    if (properties.vendorID != 0x5143 || !strstr(properties.deviceName, "630") ||
        properties.deviceType != VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU)
        return 0;
    return create_scaler(gpu, app.apiVersion >= VK_API_VERSION_1_1 &&
                              properties.apiVersion >= VK_API_VERSION_1_1);
}

static int make_pipeline(VkPipeline *target, const uint32_t *code, size_t size) {
    VkShaderModuleCreateInfo shader_info = {.sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
                                             .codeSize = size, .pCode = code};
    VkShaderModule shader;
    GPU_CHECK(GPU_FN(CreateShaderModule)(device, &shader_info, NULL, &shader));
    VkComputePipelineCreateInfo pipeline_info = {
        .flags = dispatch_base ? VK_PIPELINE_CREATE_DISPATCH_BASE_BIT : 0,
        .sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO, .layout = layout,
        .stage = {.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
                  .stage = VK_SHADER_STAGE_COMPUTE_BIT, .module = shader, .pName = "main"}};
    GPU_CHECK(GPU_FN(CreateComputePipelines)(device, VK_NULL_HANDLE, 1, &pipeline_info, NULL, target));
    GPU_FN(DestroyShaderModule)(device, shader, NULL);
    return 1;
}

static int record_dispatch(VkCommandBuffer commands, struct gpu_slot *slot, VkPipeline selected,
                           struct rows groups, struct dimensions size) {
    VkCommandBufferBeginInfo begin = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    GPU_CHECK(GPU_FN(BeginCommandBuffer)(commands, &begin));
#ifdef DIRECT_SCANOUT
    transfer_frame(commands, slot, 1);
#endif
    GPU_FN(CmdBindPipeline)(commands, VK_PIPELINE_BIND_POINT_COMPUTE, selected);
    GPU_FN(CmdBindDescriptorSets)(commands, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1, &slot->set, 0, NULL);
    uint32_t pitch = size.pitch;
    GPU_FN(CmdPushConstants)(commands, layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof size, &size);
    if (groups.begin)
        dispatch_base(commands, 0, groups.begin, 0, (pitch + 15)/16, groups.end - groups.begin, 1);
    else
        GPU_FN(CmdDispatch)(commands, (pitch + 15)/16, groups.end, 1);
    VkMemoryBarrier barrier = {.sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER,
                                .srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT, .dstAccessMask = VK_ACCESS_HOST_READ_BIT};
    GPU_FN(CmdPipelineBarrier)(commands, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
                                0, 1, &barrier, 0, NULL, 0, NULL);
#ifdef DIRECT_SCANOUT
    transfer_frame(commands, slot, 0);
#endif
    GPU_CHECK(GPU_FN(EndCommandBuffer)(commands));
    return 1;
}

static int create_slot(struct gpu_slot *slot, int src, int dst, int share,
                       const VkCommandBufferAllocateInfo *commands,
                       const VkDescriptorSetAllocateInfo *descriptors) {
    VkFenceCreateInfo f = {.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    if (!create_surface(&slot->input, src, 0) || !create_surface(&slot->output, dst, share))
        return 0;
    GPU_CHECK(GPU_FN(AllocateCommandBuffers)(device, commands, &slot->commands));
    GPU_CHECK(GPU_FN(CreateFence)(device, &f, NULL, &slot->fence));
    GPU_CHECK(GPU_FN(AllocateDescriptorSets)(device, descriptors, &slot->set));
    VkDescriptorBufferInfo buffers[] = {{slot->input.buffer, 0, VK_WHOLE_SIZE},
                                         {slot->output.buffer, 0, VK_WHOLE_SIZE}};
    VkWriteDescriptorSet writes[2];
    for (unsigned j = 0; j < 2; ++j)
        writes[j] = (VkWriteDescriptorSet){.sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,
            .dstSet = slot->set, .dstBinding = j, .descriptorCount = 1,
            .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .pBufferInfo = &buffers[j]};
    GPU_FN(UpdateDescriptorSets)(device, 2, writes, 0, NULL);
    return 1;
}

static int create_scaler(VkPhysicalDevice gpu, int use_base) {
    VkQueueFamilyProperties families[16];
    uint32_t count = 16;
    GPU_FN(GetPhysicalDeviceQueueFamilyProperties)(gpu, &count, families);
    uint32_t family = 0;
    while (family < count && !(families[family].queueFlags & VK_QUEUE_COMPUTE_BIT))
        family++;
    if (family == count)
        return 0;
    float priority = 1.0f;
    VkDeviceQueueCreateInfo q = {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
                                 .queueFamilyIndex = family, .queueCount = 1, .pQueuePriorities = &priority};
    VkDeviceCreateInfo dev = {.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
                              .queueCreateInfoCount = 1, .pQueueCreateInfos = &q};
    int share = 0;
#ifdef DIRECT_SCANOUT
    const char *extensions[] = {VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME,
                                VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME,
                                VK_EXT_QUEUE_FAMILY_FOREIGN_EXTENSION_NAME,
                                VK_KHR_EXTERNAL_SEMAPHORE_FD_EXTENSION_NAME};
    if (use_base && pages.fd >= 0) {
        render_family = family;
        dev.enabledExtensionCount = 3;
#ifdef SHARED_SCREEN
        share_source = supports_screen(gpu);
        dev.enabledExtensionCount += share_source;
#endif
        dev.ppEnabledExtensionNames = extensions;
        share = 1;
    }
#endif
    VkResult opened = GPU_FN(CreateDevice)(gpu, &dev, NULL, &device);
#if defined(SHARED_SCREEN) && defined(DIRECT_SCANOUT)
    /* Keep the existing KMS outputs if the optional fd extension is
     * missing despite the physical device reporting sync_file support. */
    if (share_source && opened == VK_ERROR_EXTENSION_NOT_PRESENT) {
        share_source = 0;
        --dev.enabledExtensionCount;
        opened = GPU_FN(CreateDevice)(gpu, &dev, NULL, &device);
    }
#endif
    GPU_CHECK(opened);
    GPU_FN(GetDeviceQueue)(device, family, 0, &queue);
    GPU_FN(GetPhysicalDeviceMemoryProperties)(gpu, &memory);

    VkDescriptorSetLayoutBinding bindings[2];
    for (unsigned i = 0; i < 2; i++)
        bindings[i] = (VkDescriptorSetLayoutBinding){i, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1,
                                                     VK_SHADER_STAGE_COMPUTE_BIT, NULL};
    VkDescriptorSetLayoutCreateInfo descriptors = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, .bindingCount = 2, .pBindings = bindings};
    VkDescriptorSetLayout set_layout;
    GPU_CHECK(GPU_FN(CreateDescriptorSetLayout)(device, &descriptors, NULL, &set_layout));
    VkPushConstantRange range = {VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(struct dimensions)};
    VkPipelineLayoutCreateInfo layout_info = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, .setLayoutCount = 1, .pSetLayouts = &set_layout,
        .pushConstantRangeCount = 1, .pPushConstantRanges = &range};
    GPU_CHECK(GPU_FN(CreatePipelineLayout)(device, &layout_info, NULL, &layout));
    if (use_base)
        dispatch_base = GPU_FN(CmdDispatchBase);
    if (!make_pipeline(&pipeline, scale_spv, sizeof scale_spv))
        return 0;
    VkDescriptorPoolSize size = {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 2 * BUFFER_SETS};
    VkDescriptorPoolCreateInfo pool_info = {.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,
                                             .maxSets = BUFFER_SETS, .poolSizeCount = 1, .pPoolSizes = &size};
    VkDescriptorPool pool;
    GPU_CHECK(GPU_FN(CreateDescriptorPool)(device, &pool_info, NULL, &pool));
    VkDescriptorSetAllocateInfo set_info = {.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
                                             .descriptorPool = pool, .descriptorSetCount = 1,
                                             .pSetLayouts = &set_layout};
    VkCommandPoolCreateInfo cmd = {.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
                                    .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,
                                    .queueFamilyIndex = family};
    VkCommandPool cmd_pool;
    GPU_CHECK(GPU_FN(CreateCommandPool)(device, &cmd, NULL, &cmd_pool));
    VkCommandBufferAllocateInfo ai = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
                                      .commandPool = cmd_pool, .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
                                      .commandBufferCount = 1};
    for (int i = 0; i < FRAME_TARGETS; ++i)
        if (!create_slot(&slots[i], SCAN_BYTES, stride * H, share, &ai, &set_info))
            return 0;
#ifdef DIRECT_SCANOUT
    exported = share && export_pages();
#ifdef SHARED_SCREEN
    share_source = share_source && exported && GPU_FN(GetSemaphoreFdKHR);
    VkExportSemaphoreCreateInfo release = {.sType = VK_STRUCTURE_TYPE_EXPORT_SEMAPHORE_CREATE_INFO,
        .handleTypes = VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_SYNC_FD_BIT};
    VkSemaphoreCreateInfo sem = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO, .pNext = &release};
    for (unsigned i = 0; share_source && i < FRAME_TARGETS; ++i)
        share_source = GPU_FN(CreateSemaphore)(device, &sem, NULL, &slots[i].release) == VK_SUCCESS;
#endif
#endif
#ifdef WITH_RETAIL_UI
    VkPipeline card;
    /* Optional preview resources must not disable an otherwise healthy display. */
    if (make_pipeline(&card, card_spv, sizeof card_spv) &&
        create_slot(&thumbnail, SURFACE_BYTES, CARD_BYTES, 0, &ai, &set_info)) {
        filters[0] = thumbnail.commands;
        for (int i = 0; i < CARD_LAYOUTS; ++i) {
            struct dimensions args = {.pitch = CARD_PITCH, .crop = card_crop(i), .origin = card_origin(i)};
            if ((i && GPU_FN(AllocateCommandBuffers)(device, &ai, &filters[i]) != VK_SUCCESS) ||
                !record_dispatch(filters[i], &thumbnail, card, (struct rows){0, CARD_ROWS/8}, args)) {
                filters[0] = VK_NULL_HANDLE;
                break;
            }
        }
    }
#endif
    submit = GPU_FN(QueueSubmit);
    wait_fences = GPU_FN(WaitForFences);
    reset_fences = GPU_FN(ResetFences);
    return submit && wait_fences && reset_fences;
}

static int record_groups(struct gpu_slot *slot, struct rows groups, struct dimensions size) {
    int acquire = 0;
#ifdef DIRECT_SCANOUT
    acquire = exported && slot->groups.end;
#endif
    int rebind = 0;
#ifdef SHARED_SCREEN
    rebind = slot->source.id != selected_input.id;
    if (rebind) {
        /* The ring reserved this target, so no pending commands can
         * reference the descriptor. Re-record even for equal geometry. */
        slot->source = selected_input;
        VkDescriptorBufferInfo buffer = {
            selected_input.buffer ? selected_input.buffer : slot->input.buffer, 0, VK_WHOLE_SIZE};
        VkWriteDescriptorSet write = {.sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,
            .dstSet = slot->set, .dstBinding = 0, .descriptorCount = 1,
            .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .pBufferInfo = &buffer};
        GPU_FN(UpdateDescriptorSets)(device, 1, &write, 0, NULL);
    }
#endif
    if (!rebind && groups.begin == slot->groups.begin && groups.end == slot->groups.end &&
        acquire == slot->acquire && !memcmp(&size, &slot->size, sizeof size))
        return 1;
    slot->acquire = acquire;
    VkCommandBuffer commands = slot->commands;
    if (!record_dispatch(commands, slot, pipeline, groups, size))
        return 0;
    slot->groups = groups;
    slot->size = size;
    return 1;
}

static VkResult enqueue_gpu(struct gpu_slot *slot, VkCommandBuffer commands) {
    VkSubmitInfo job = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
                        .commandBufferCount = 1, .pCommandBuffers = &commands};
#if defined(SHARED_SCREEN) && defined(DIRECT_SCANOUT)
    if (slot->source.buffer) {
        job.signalSemaphoreCount = 1;
        job.pSignalSemaphores = &slot->release;
    }
#endif
#ifdef WITH_RETAIL_UI
    pthread_mutex_lock(&queue_mutex);
#endif
    VkResult result = submit(queue, 1, &job, slot->fence);
#ifdef WITH_RETAIL_UI
    pthread_mutex_unlock(&queue_mutex);
#endif
    return result;
}

/* Each target can be several changes behind. Include every source row
 * sampled by the two boundary groups, including bilinear neighbours. */
static int gpu_submit(struct gpu_slot *slot, const unsigned char *shadow, struct rows rows) {
    if (!dispatch_base)
        rows = (struct rows){0, H};
    struct rows groups = row_groups(rows);
    struct dimensions size = {.pitch = stride / 4};
#ifdef SHARED_SCREEN
    if (selected_input.buffer) {
        size.crop = selected_input.pitch / 4;
        if (!record_groups(slot, groups, size))
            return 0;
        GPU_CHECK(enqueue_gpu(slot, slot->commands));
        return 1;
    }
#endif
#if defined(PROBE_DENSITY) || defined(WITH_RETINA)
    if (density_active) {
        size.origin = 2;
#ifdef PROBE_DENSITY
        if (rows.begin || rows.end != H)
            return 0;
#endif
        if (!record_groups(slot, groups, size))
            return 0;
#ifdef WITH_RETINA
        memcpy(slot->input.data, qt_scanout, qt_words * sizeof *qt_scanout);
#else
        memcpy(slot->input.data, density_image + WIDTH*HEIGHT, SCAN_BYTES);
#endif
        GPU_CHECK(enqueue_gpu(slot, slot->commands));
        return 1;
    }
#endif
    if (!record_groups(slot, groups, size))
        return 0;
    int first = groups.begin * 8 <= TOP ? 0 : ui_y(groups.begin * 8);
    int end = groups.end * 8 >= TOP + VIEW ? HEIGHT : ui_y(groups.end * 8 - 1) + 1;
#ifdef WITH_BILINEAR
    /* Cover both vertical taps even for a stale slot at a workgroup edge. */
    first -= first > 0;
    end += end < HEIGHT;
#endif
    /* Rotation may have populated the entire coherent input in place. */
    if (slot->input.data != shadow)
        memcpy((char *)slot->input.data + first * WIDTH * 4, shadow + first * WIDTH * 4,
               (end - first) * WIDTH * 4);
    GPU_CHECK(enqueue_gpu(slot, slot->commands));
    return 1;
}

/* The writer still owns the output fence, independent of the X release. */
static VkResult gpu_finish(struct gpu_slot *slot) {
    VkResult result = wait_fences(device, 1, &slot->fence, VK_TRUE, 300000000);
    return result == VK_SUCCESS ? reset_fences(device, 1, &slot->fence) : result;
}
#if defined(SHARED_SCREEN) && defined(DIRECT_SCANOUT)
static int export_release(struct gpu_slot *slot) {
    VkSemaphoreGetFdInfoKHR info = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_GET_FD_INFO_KHR,
        .semaphore = slot->release, .handleType = VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_SYNC_FD_BIT};
    int fd = -1;
    if (GPU_FN(GetSemaphoreFdKHR)(device, &info, &fd) != VK_SUCCESS || fd < 0) {
        share_source = 0;
        return -1;
    }
    return fd;
}
#include "screen_import.h"
#endif
#undef GPU_CHECK
#undef GPU_FN
