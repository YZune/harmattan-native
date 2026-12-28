/* Optional host Vulkan test. Load a local driver instead of the handset ICD.
 * The device predicate in gpu_init remains exclusive to the phone. */
#include <assert.h>
#include <stdio.h>
#define WITH_HARDWARE 1
#define WITH_RETAIL_UI 1
#include "../../../adapters/graphics/canvas.h"
#include "../presentation.h"
#ifdef WITH_BILINEAR
#include "bilinear_reference.h"
#endif

static int stride;
#include "../adreno.h"

_Alignas(16) static unsigned char shadow[SURFACE_BYTES], reference[FRAME_SLOTS][SURFACE_BYTES];
static unsigned source[HEIGHT][WIDTH];

/* Independent channel interpolation using the fixed steps and tie samples
 * measured with the original ARM Qt painter in both switcher rows. */
static void verify_card(int mode) {
    assert(filters[mode]);
    static unsigned input[CANVAS_H][CANVAS_W];
    memcpy(input, source, sizeof input);
    memcpy(thumbnail.input.data, input, sizeof input);
    assert(enqueue_gpu(&thumbnail, filters[mode]) == VK_SUCCESS);
    assert(gpu_finish(&thumbnail) == VK_SUCCESS);
    const unsigned *pixels = thumbnail.output.data;
    for (int y = 0; y < CARD_ROWS; ++y) {
        int crop = card_crop(mode);
#ifdef WITH_MCOMPOSITOR
        int v = (int)((y+.5)*CANVAS_H*16/CARD_ROWS) - 8;
        if ((y-4)%9 == 0 && (card_origin(mode) == 466 ? y <= 202 : y <= 157 && y != 94))
            --v;
#else
        int v = (int)((y+.5)*(HEIGHT-crop)*16/CARD_HEIGHT) + crop*16 - 8;
        if (mode == 0)
            v = (76043 + y*152086) / 4096 - 8;
        else if (mode == CARD_CROPPED)
            v -= y == 11 || y == 34;
#endif
        for (int x = 0; x < CARD_PITCH; ++x) {
#ifdef WITH_MCOMPOSITOR
            int u = (crop ? 2432133 + x*145675 : 76043 + x*152086) / 4096 - 8;
#else
            int u = (72817 + x*145635) / 4096 - 8;
#endif
            unsigned color = 0xff000000u;
            for (int shift = 0; shift < 24; shift += 8) {
                unsigned sum = 0;
                for (int j = 0; j < 2; ++j)
                    for (int i = 0; i < 2; ++i) {
                        int weight = (i ? u%16 : 16-u%16) * (j ? v%16 : 16-v%16);
                        sum += ((input[v/16+j][u/16+i] >> shift) & 255) * weight;
                    }
                color |= (sum/256) << shift;
            }
            assert(pixels[y*CARD_PITCH+x] == color);
        }
    }
}

enum { CARD_ROUNDS = 3 };

static void *filter_cards(void *unused) {
    (void)unused;
    for (int round = 0; round < CARD_ROUNDS; ++round)
        for (int mode = 0; mode < CARD_LAYOUTS; ++mode)
            verify_card(mode);
    return NULL;
}

static void dispatch(int i, struct rows part) {
    /* Alternate the normal upload and rotation directly into the mapped
     * input. Keep both slots in flight against independent references. */
    static int turns[FRAME_SLOTS];
    const unsigned char *image = shadow;
    if ((turns[i]++ + i) % 2)
        image = memcpy(slots[i].input.data, shadow, SURFACE_BYTES);
    assert(gpu_submit(slots + i, image, part));
    memcpy(reference[i], shadow, SURFACE_BYTES);
}

static void verify(int i, struct rows part) {
    struct gpu_slot *s = &slots[i];
    assert(gpu_finish(s) == VK_SUCCESS);
    const unsigned *p = s->output.data;
    assert(s->groups.begin*8 <= part.begin && s->groups.end*8 >= part.end);
    /* Check every dispatched row, including both ends of the rounded
     * groups, padding and the pairs straddling the black margins. */
    for (int y = s->groups.begin*8; y < s->groups.end*8 && y < H; ++y)
        for (int x = 0; x < stride/4; ++x) {
#ifdef WITH_BILINEAR
            unsigned ref = in_view(x,y) ? filtered_rgb(reference[i], WIDTH*4,
                sample_axis(x, WIDTH, W), sample_axis(y-TOP, HEIGHT, VIEW)) : 0;
#else
            const unsigned *expected = (const unsigned *)reference[i];
            unsigned ref = in_view(x,y) ? expected[ui_y(y)*WIDTH + ui_x(x)] | 0xff000000u : 0;
#endif
            assert(p[y*stride/4 + x] == ref);
        }
    ++gpu_frames;
    partial_frames += s->groups.begin > 0;
}

int main(int argc, char **argv) {
    (void)gpu_init;
    assert(argc == 4);
    stride = atoi(argv[2]);
    assert(stride >= W*4 && stride <= 4608 && stride % 4 == 0);
    void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib) {
        fprintf(stderr, "%s\n", dlerror());
        return 1;
    }
    vk_proc = (PFN_vkGetInstanceProcAddr)dlsym(lib, "vkGetInstanceProcAddr");
    assert(vk_proc);
    VkApplicationInfo app = {.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO, .apiVersion = VK_API_VERSION_1_1};
    VkInstanceCreateInfo info = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &app};
    PFN_vkCreateInstance create = (PFN_vkCreateInstance)vk_proc(NULL, "vkCreateInstance");
    assert(create(&info, NULL, &instance) == VK_SUCCESS);
    PFN_vkEnumeratePhysicalDevices enumerate = (PFN_vkEnumeratePhysicalDevices)vk_proc(instance, "vkEnumeratePhysicalDevices");
    VkPhysicalDevice gpu;
    uint32_t count = 1;
    VkResult result = enumerate(instance, &count, &gpu);
    assert(count && (result == VK_SUCCESS || result == VK_INCOMPLETE));
    VkPhysicalDeviceProperties props;
    ((PFN_vkGetPhysicalDeviceProperties)vk_proc(instance, "vkGetPhysicalDeviceProperties"))(gpu, &props);
    assert(create_scaler(gpu, atoi(argv[3]) && props.apiVersion >= VK_API_VERSION_1_1));
    long phase = 0;
    assert(frame_deadline(&phase, 0, 0, 0, 0) > 0);
    for (int y = 0; y < HEIGHT; ++y)
        for (int x = 0; x < WIDTH; ++x)
            source[y][x] = (unsigned)rand();
    struct rows full = {0, H};
    /* Different consecutive updates. Poison the alternate slot so missing
     * uploads on a boundary row cannot be hidden by full-frame warm-up. */
    for (int j = 0; j < 32; ++j) {
        struct rows part[2];
        for (int i = 0; i < FRAME_SLOTS; ++i) {
            int y = i ? HEIGHT - 1 - j : j;
            source[y][0] ^= 0x112233;
            part[i] = update_rows(shadow, (void *)source, WIDTH*4, j%10 == 0);
            memset(slots[i].input.data, 0x55, SURFACE_BYTES);
            dispatch(i, part[i]);
        }
        verify(0, part[0]);
        verify(1, part[1]);
    }
    /* The source stays immutable from now on. Exercise card submissions
     * from a second thread while both frame slots use the same queue. */
    pthread_t cards;
    assert(!pthread_create(&cards, NULL, filter_cards, NULL));
    for (int j = 0; j < 34; ++j) {
        int y = j * (HEIGHT - 13) / 33;
        struct rows band = {row_boundary(y), row_boundary(y+13)};
        dispatch(0, band);
        dispatch(1, full);
        verify(0, band);
        verify(1, full);
    }
    assert(!pthread_join(cards, NULL));
#ifdef SHARED_SCREEN
    /* Supply a padded landscape buffer without relying on a Linux DRM
     * device. Switch sources with identical dispatch bounds and poison
     * both the padding and the ordinary portrait input. */
    struct surface landscape[3] = {0};
    const unsigned pitch[] = {854, 864, 896};
    for (unsigned i = 0; i < 3; ++i) {
        assert(create_surface(landscape+i, pitch[i]*WIDTH*4, 0));
        memset(landscape[i].data, 0xa5, pitch[i]*WIDTH*4);
    }
    for (unsigned j = 0; j < 16; ++j) {
        unsigned i = j % 4;
        struct rows band = j < 8 ? full : (struct rows){TOP-1, TOP+111};
        if (i == 3) {
            selected_input = (struct screen_input){0};
            dispatch(0, band);
        } else {
            unsigned *pixels = landscape[i].data;
            unsigned *expected = (unsigned *)reference[0];
            for (int y = 0; y < HEIGHT; ++y)
                for (int x = 0; x < WIDTH; ++x)
                    pixels[(WIDTH-1-x)*pitch[i]+y] = expected[y*WIDTH+x] = source[y][x] ^ (j << 15);
            selected_input = (struct screen_input){landscape[i].buffer, pitch[i]*4, i+1};
            memset(slots[0].input.data, 0xcc, SURFACE_BYTES);
            assert(gpu_submit(slots, NULL, band));
            for (unsigned k = 0; k < SURFACE_BYTES / 4; ++k)
                assert(((unsigned *)slots[0].input.data)[k] == 0xccccccccu);
        }
        verify(0, band);
    }
#endif
    printf("%s pitch=%d base=%d verified=%d partial=%u cards=%d\n",
           props.deviceName, stride, !!dispatch_base, gpu_frames, partial_frames, CARD_ROUNDS * CARD_LAYOUTS);
    assert(!gpu_elapsed && !gpu_off);
}
