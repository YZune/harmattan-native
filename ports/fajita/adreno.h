/* Offscreen Vulkan compute on the 6T's render node. No KMS ownership change.
 * Use Turnip directly to keep the ARM32 desktop independent of Mesa's ABI.
 * Reuse the recorded dispatch while the affected workgroups stay the same. */
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan_core.h>
#include <dlfcn.h>
#include "scale_spv.h"

static PFN_vkGetInstanceProcAddr vk_proc;
static VkInstance instance;
static VkDevice device;
static VkQueue queue;
static VkCommandBuffer commands;
static VkPipeline pipeline;
static VkPipelineLayout layout;
static VkDescriptorSet set;
static PFN_vkCmdDispatchBase dispatch_base;
static unsigned int partial_frames;
static VkFence fence;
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
static struct surface input_surface, output_surface;

#define GPU_CHECK(call) do { \
    gpu_step = __LINE__; \
    gpu_result = (call); \
    if (gpu_result != VK_SUCCESS) return 0; \
} while (0)
#define GPU_FN(name) ((PFN_vk##name)vk_proc(instance, "vk" #name))

static int create_surface(struct surface *s, size_t bytes) {
    VkBufferCreateInfo info = {.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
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
    VkMemoryAllocateInfo alloc = {.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
                                   .allocationSize = req.size, .memoryTypeIndex = (unsigned)chosen};
    GPU_CHECK(GPU_FN(AllocateMemory)(device, &alloc, NULL, &s->allocation));
    GPU_CHECK(GPU_FN(BindBufferMemory)(device, s->buffer, s->allocation, 0));
    GPU_CHECK(GPU_FN(MapMemory)(device, s->allocation, 0, VK_WHOLE_SIZE, 0, &s->data));
    return 1;
}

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
    VkQueueFamilyProperties families[16];
    count = 16;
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
    GPU_CHECK(GPU_FN(CreateDevice)(gpu, &dev, NULL, &device));
    GPU_FN(GetDeviceQueue)(device, family, 0, &queue);
    GPU_FN(GetPhysicalDeviceMemoryProperties)(gpu, &memory);
    if (!create_surface(&input_surface, WIDTH * HEIGHT * 4) ||
        !create_surface(&output_surface, stride * H))
        return 0;

    VkDescriptorSetLayoutBinding bindings[2];
    for (unsigned i = 0; i < 2; i++)
        bindings[i] = (VkDescriptorSetLayoutBinding){i, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1,
                                                     VK_SHADER_STAGE_COMPUTE_BIT, NULL};
    VkDescriptorSetLayoutCreateInfo descriptors = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, .bindingCount = 2, .pBindings = bindings};
    VkDescriptorSetLayout set_layout;
    GPU_CHECK(GPU_FN(CreateDescriptorSetLayout)(device, &descriptors, NULL, &set_layout));
    VkPushConstantRange range = {VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(uint32_t)};
    VkPipelineLayoutCreateInfo layout_info = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, .setLayoutCount = 1, .pSetLayouts = &set_layout,
        .pushConstantRangeCount = 1, .pPushConstantRanges = &range};
    GPU_CHECK(GPU_FN(CreatePipelineLayout)(device, &layout_info, NULL, &layout));
    VkShaderModuleCreateInfo shader_info = {.sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
                                             .codeSize = sizeof scale_spv, .pCode = scale_spv};
    VkShaderModule shader;
    GPU_CHECK(GPU_FN(CreateShaderModule)(device, &shader_info, NULL, &shader));
    if (app.apiVersion >= VK_API_VERSION_1_1 && properties.apiVersion >= VK_API_VERSION_1_1)
        dispatch_base = GPU_FN(CmdDispatchBase);
    VkComputePipelineCreateInfo pipeline_info = {
        .flags = dispatch_base ? VK_PIPELINE_CREATE_DISPATCH_BASE_BIT : 0,
        .sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO, .layout = layout,
        .stage = {.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
                  .stage = VK_SHADER_STAGE_COMPUTE_BIT, .module = shader, .pName = "main"}};
    GPU_CHECK(GPU_FN(CreateComputePipelines)(device, VK_NULL_HANDLE, 1, &pipeline_info, NULL, &pipeline));
    VkDescriptorPoolSize size = {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 2};
    VkDescriptorPoolCreateInfo pool_info = {.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,
                                             .maxSets = 1, .poolSizeCount = 1, .pPoolSizes = &size};
    VkDescriptorPool pool;
    GPU_CHECK(GPU_FN(CreateDescriptorPool)(device, &pool_info, NULL, &pool));
    VkDescriptorSetAllocateInfo set_info = {.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
                                             .descriptorPool = pool, .descriptorSetCount = 1,
                                             .pSetLayouts = &set_layout};
    GPU_CHECK(GPU_FN(AllocateDescriptorSets)(device, &set_info, &set));
    VkDescriptorBufferInfo buffers[] = {{input_surface.buffer, 0, VK_WHOLE_SIZE},
                                        {output_surface.buffer, 0, VK_WHOLE_SIZE}};
    VkWriteDescriptorSet writes[2];
    for (unsigned i = 0; i < 2; i++)
        writes[i] = (VkWriteDescriptorSet){.sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,
            .dstSet = set, .dstBinding = i, .descriptorCount = 1, .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
            .pBufferInfo = &buffers[i]};
    GPU_FN(UpdateDescriptorSets)(device, 2, writes, 0, NULL);
    VkCommandPoolCreateInfo cmd = {.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
                                    .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,
                                    .queueFamilyIndex = family};
    VkCommandPool cmd_pool;
    GPU_CHECK(GPU_FN(CreateCommandPool)(device, &cmd, NULL, &cmd_pool));
    VkCommandBufferAllocateInfo ai = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
                                      .commandPool = cmd_pool, .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
                                      .commandBufferCount = 1};
    GPU_CHECK(GPU_FN(AllocateCommandBuffers)(device, &ai, &commands));
    VkFenceCreateInfo f = {.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    GPU_CHECK(GPU_FN(CreateFence)(device, &f, NULL, &fence));
    submit = GPU_FN(QueueSubmit);
    wait_fences = GPU_FN(WaitForFences);
    reset_fences = GPU_FN(ResetFences);
    return submit && wait_fences && reset_fences;
}

/* The old fence is always complete before recording. The first dispatch
 * covers the full buffer, including black padding. */
static int record_groups(unsigned first, unsigned end) {
    static unsigned old_first, old_end;
    if (first == old_first && end == old_end)
        return 1;
    VkCommandBufferBeginInfo begin = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    GPU_CHECK(GPU_FN(BeginCommandBuffer)(commands, &begin));
    GPU_FN(CmdBindPipeline)(commands, VK_PIPELINE_BIND_POINT_COMPUTE, pipeline);
    GPU_FN(CmdBindDescriptorSets)(commands, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1, &set, 0, NULL);
    uint32_t pitch = stride / 4;
    GPU_FN(CmdPushConstants)(commands, layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof pitch, &pitch);
    if (first)
        dispatch_base(commands, 0, first, 0, (pitch + 15)/16, end - first, 1);
    else
        GPU_FN(CmdDispatch)(commands, (pitch + 15)/16, end, 1);
    VkMemoryBarrier barrier = {.sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER,
                                .srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT, .dstAccessMask = VK_ACCESS_HOST_READ_BIT};
    GPU_FN(CmdPipelineBarrier)(commands, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
                                0, 1, &barrier, 0, NULL, 0, NULL);
    GPU_CHECK(GPU_FN(EndCommandBuffer)(commands));
    old_first = first;
    old_end = end;
    return 1;
}

static int gpu_render(const XImage *im, struct rows rows) {
    if (!device && !gpu_init())
        return 0;
    long start = msec();
    if (!dispatch_base || !gpu_frames)
        rows = (struct rows){0, H};
    struct rows groups = row_groups(rows);
    if (!record_groups(groups.begin, groups.end))
        return 0;
    int y0 = 0, y1 = HEIGHT;
    if (rows.begin > 0) {
        y0 = ui_y(rows.begin);
        y1 = ui_y(rows.end - 1) + 1;
    }
    /* Input and output are persistent coherent allocations. The previous
     * contents also cover the extra pixels of both boundary workgroups. */
    if (im->bytes_per_line == WIDTH * 4) {
        memcpy((char *)input_surface.data + y0 * WIDTH * 4, im->data + y0 * WIDTH * 4,
               (y1 - y0) * WIDTH * 4);
    } else {
        for (int y = y0; y < y1; y++)
            memcpy((char *)input_surface.data + y * WIDTH * 4, im->data + y * im->bytes_per_line, WIDTH * 4);
    }
    VkSubmitInfo job = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
                        .commandBufferCount = 1, .pCommandBuffers = &commands};
    GPU_CHECK(submit(queue, 1, &job, fence));
#if defined(WITH_THREADS) && defined(WITH_WORKLOAD)
    long waiting = frame_us();
#endif
    GPU_CHECK(wait_fences(device, 1, &fence, VK_TRUE, 300000000));
#if defined(WITH_THREADS) && defined(WITH_WORKLOAD)
    gpu_wait_us += frame_us() - waiting;
#endif
    GPU_CHECK(reset_fences(device, 1, &fence));
    if (rows.begin > 0)
        ++partial_frames;
    gpu_elapsed += msec() - start;
    return 1;
}
#undef GPU_CHECK
#undef GPU_FN
