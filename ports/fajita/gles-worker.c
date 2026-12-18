/* Each PR1.3 GL client has a separate worker. Execute its own GLES2
 * programs on Freedreno. Xorg supplies pixmaps and has no EGL window API. */
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <gbm.h>
#include "gles_channel.h"
#include "gles_ops.h"
#include "pvrtc.h"
#include "uniform_query.h"

#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK) || defined(UI_TRACE)
#include <time.h>
static unsigned clock_us(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (unsigned)t.tv_sec * 1000000u + t.tv_nsec / 1000u;
}
#endif
#ifdef MOTION_CHECK
static unsigned finish_us, read_us;
#endif
static unsigned draws, swaps, uploads, programs, failures;
static unsigned unpack = 4, pack = 4;
static struct gbm_surface *target;
static EGLDisplay dpy;
static EGLSurface surface;

/* PR1.3 checks both EGL_KHR_image_pixmap and EGL_KHR_gl_texture_2D_image.
 * Native pixmaps are owned by X11. GL images stay in Mesa's share group. */
static EGLImage gl_images[64];
static void (*image_target)(GLenum, void *);

static unsigned create_image(unsigned texture, unsigned level, unsigned preserve) {
    if (!texture || level > 31 || preserve > 1)
        return 0;
    for (unsigned slot = 1; slot < sizeof gl_images / sizeof *gl_images; ++slot) {
        if (gl_images[slot])
            continue;
        const EGLAttrib attributes[] = {EGL_GL_TEXTURE_LEVEL, level, EGL_IMAGE_PRESERVED, preserve, EGL_NONE};
        gl_images[slot] = eglCreateImage(dpy, eglGetCurrentContext(), EGL_GL_TEXTURE_2D,
                                         (EGLClientBuffer)(uintptr_t)texture, attributes);
        return gl_images[slot] ? slot : 0;
    }
    return 0;
}

static int image_call(unsigned op, unsigned slot) {
    if (!slot || slot >= sizeof gl_images / sizeof *gl_images || !gl_images[slot])
        return 0;
    if (op == OP_ImageTarget)
        image_target(GL_TEXTURE_2D, gl_images[slot]);
    else {
        if (!eglDestroyImage(dpy, gl_images[slot]))
            return 0;
        gl_images[slot] = NULL;
    }
    return 1;
}

static int check_texture_image(void) {
    image_target = (void (*)(GLenum, void *))eglGetProcAddress("glEGLImageTargetTexture2DOES");
    if (!image_target)
        return 0;
    GLuint textures[2], fb;
    unsigned char pixel[] = {0x17, 0x53, 0x97, 0xff}, output[4] = {0};
    glGenTextures(2, textures);
    glBindTexture(GL_TEXTURE_2D, textures[0]);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 1, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, pixel);
    unsigned slot = create_image(textures[0], 0, 1);
    glBindTexture(GL_TEXTURE_2D, textures[1]);
    if (!image_call(OP_ImageTarget, slot) || !image_call(OP_ImageDestroy, slot))
        return 0;
    glGenFramebuffers(1, &fb);
    glBindFramebuffer(GL_FRAMEBUFFER, fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, textures[1], 0);
    glReadPixels(0, 0, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, output);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glDeleteFramebuffers(1, &fb);
    glDeleteTextures(2, textures);
    return glGetError() == GL_NO_ERROR && !memcmp(output, pixel, sizeof pixel);
}

/* Export only the completed linear buffer. Honour both EGL ownership and
 * the dma-buf CPU access protocol. No descriptor reaches the X client. */
#include <linux/dma-buf.h>
#include <sys/ipc.h>
#include <sys/shm.h>
#include <sys/ioctl.h>
#include <arm_neon.h>

/* Copy the linear render target a cache line at a time. Do not copy
 * padding, which is not part of the X image. */
static void copy_row(unsigned char *restrict dst, const unsigned char *restrict src) {
    unsigned x = 0;
    for (; x + 192 <= GL_WIDTH * 4; x += 192) {
        uint8x16x4_t a = vld1q_u8_x4(src + x);
        uint8x16x4_t b = vld1q_u8_x4(src + x + 64);
        uint8x16x4_t c = vld1q_u8_x4(src + x + 128);
        vst1q_u8_x4(dst + x, a);
        vst1q_u8_x4(dst + x + 64, b);
        vst1q_u8_x4(dst + x + 128, c);
    }
    memcpy(dst + x, src + x, GL_WIDTH * 4 - x);
}

/* One X11 swap surface for the private renderer. Mark it for removal
 * immediately. Linux keeps it attachable while this mapping is alive.
 * No GBM mapping, descriptor or address crosses the process boundary. */
static unsigned char *swap_pixels;
static int swap_segment;

static int open_swap(void) {
    swap_segment = shmget(IPC_PRIVATE, GL_BYTES, IPC_CREAT | 0600);
    if (swap_segment < 0)
        return 0;
    swap_pixels = shmat(swap_segment, NULL, 0);
    return !shmctl(swap_segment, IPC_RMID, NULL) && swap_pixels != (void *)-1;
}

#include "frame_map.h"

static int copy_frame(void) {
    if (!eglSwapBuffers(dpy, surface))
        return 0;
    struct gbm_bo *bo = gbm_surface_lock_front_buffer(target);
    if (!bo)
        return 0;
    unsigned pitch = gbm_bo_get_stride(bo);
    int ok = 0;
    if (gbm_bo_get_width(bo) == GL_WIDTH && gbm_bo_get_height(bo) == GL_HEIGHT &&
        gbm_bo_get_format(bo) == GBM_FORMAT_ARGB8888 && gbm_bo_get_plane_count(bo) == 1 &&
        !gbm_bo_get_offset(bo, 0))
        ok = read_frame(bo, pitch, swap_pixels);
    gbm_surface_release_buffer(target, bo);
    return ok;
}

static int start_gl(void) {
    int fd = channel_fd("FAJITA_RENDER_FD");
    if (fd < 0)
        return 1;
    struct gbm_device *gbm = gbm_create_device(fd);
    if (!gbm)
        return 2;
    dpy = eglGetPlatformDisplay(EGL_PLATFORM_GBM_KHR, gbm, NULL);
    if (dpy == EGL_NO_DISPLAY || !eglInitialize(dpy, NULL, NULL) || !eglBindAPI(EGL_OPENGL_ES_API))
        return 3;
    const EGLint config[] = {EGL_SURFACE_TYPE, EGL_WINDOW_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
                             EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
                             EGL_STENCIL_SIZE, 8, EGL_DEPTH_SIZE, 16, EGL_NONE};
    EGLint n = 0;
    EGLConfig configs[64], cfg = NULL;
    if (!eglChooseConfig(dpy, config, configs, 64, &n))
        return 4;
    for (int i = 0; i < n; ++i) {
        EGLint format;
        if (eglGetConfigAttrib(dpy, configs[i], EGL_NATIVE_VISUAL_ID, &format) &&
            format == GBM_FORMAT_ARGB8888) {
            cfg = configs[i];
            break;
        }
    }
    if (!cfg)
        return 4;
    const EGLint attrs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    EGLContext ctx = eglCreateContext(dpy, cfg, EGL_NO_CONTEXT, attrs);
    if (ctx == EGL_NO_CONTEXT)
        return 5;
    target = gbm_surface_create(gbm, GL_WIDTH, GL_HEIGHT,
                                GBM_FORMAT_ARGB8888, GBM_BO_USE_RENDERING | GBM_BO_USE_LINEAR);
    if (!target)
        return 6;
    surface = eglCreatePlatformWindowSurface(dpy, cfg, target, NULL);
    if (surface == EGL_NO_SURFACE || !eglMakeCurrent(dpy, surface, surface, ctx))
        return 6;
    if (!check_texture_image())
        return 11;
    fprintf(stderr, "GLES texture_image=1\n");
    const char *renderer = (const char *)glGetString(GL_RENDERER);
    if (!renderer || !strstr(renderer, "630") || !strstr(renderer, "FD"))
        return 7;
    glClearColor(1, 0.5, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    unsigned char color[4] = {0};
    glReadPixels(0, 0, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, color);
    if (color[0] != 255 || (color[1] != 127 && color[1] != 128) || color[2] != 0 ||
        color[3] != 255 || glGetError() != GL_NO_ERROR)
        return 8;
    /* Check byte order, pitch and vertical orientation through the same
     * buffer mapping as every real swap, before accepting any draw calls. */
    glEnable(GL_SCISSOR_TEST);
    glScissor(0, 0, GL_WIDTH, 1);
    glClearColor(0, 0, 1, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    glDisable(GL_SCISSOR_TEST);
    glScissor(0, 0, GL_WIDTH, GL_HEIGHT);
    glFinish();
    if (!open_swap() || !copy_frame())
        return 9;
    if (!gl_swap_pattern(swap_pixels))
        return 10;
    fprintf(stderr, "GLES linear=1 bgra=1\n");
    glClearColor(0, 0, 0, 0);
    glClear(GL_COLOR_BUFFER_BIT);
    fprintf(stderr, "GLES renderer=FD630 size=%dx%d pixel=ok\n", GL_WIDTH, GL_HEIGHT);
    return 0;
}

/* Pointers set by glVertexAttribPointer outlive the call and possibly the
 * submitted batch. Keep client arrays separate from buffer-object offsets. */
static struct {
    unsigned buffer, stride, element, length, enabled;
    uint32_t words[GL_VECTOR];
} attrib[GL_ATTRS];
static unsigned vertex_buffer, index_buffer;

static void forget_buffers(unsigned count, const unsigned *ids) {
    for (unsigned i = 0; i < count; ++i) {
        unsigned id = ids[i];
        if (!id)
            continue;
        if (vertex_buffer == id)
            vertex_buffer = 0;
        if (index_buffer == id)
            index_buffer = 0;
        for (unsigned j = 0; j < GL_ATTRS; ++j)
            if (attrib[j].buffer == id)
                attrib[j].buffer = 0;
    }
}

static int vertices(unsigned count) {
    for (int i = 0; i < GL_ATTRS; ++i) {
        if (!attrib[i].enabled || attrib[i].buffer || !count)
            continue;
        uint64_t last = (uint64_t)(count - 1) * attrib[i].stride + attrib[i].element;
        if (!attrib[i].element || last > attrib[i].length)
            return 0;
    }
    return 1;
}

static int texture_size(unsigned width, unsigned height, unsigned format, unsigned type,
                        unsigned bytes) {
    int size = gl_pitch_size(width, height, format, type, unpack);
    return size >= 0 && (unsigned)size == bytes;
}

static int resolve_uniform(void *context, const char *name) {
    return glGetUniformLocation(*(const GLuint *)context, name);
}

static unsigned uniform_words(unsigned program, int location) {
    if (location < 0)
        return 0;
    GLint count = 0;
    glGetProgramiv(program, GL_ACTIVE_UNIFORMS, &count);
    if (count < 0 || count > 1024)
        return 0;
    for (int i = 0; i < count; ++i) {
        char name[128];
        GLsizei length = 0;
        GLint size = 0;
        GLenum type = 0;
        glGetActiveUniform(program, (GLuint)i, sizeof name, &length, &size, &type, name);
        if (length < 0 || length >= (GLsizei)sizeof name)
            continue;
        name[length] = 0;
        GLuint target = program;
        unsigned words = uniform_element(name, size, type, location, resolve_uniform, &target);
        if (words)
            return words;
    }
    return 0;
}

static int dispatch(const struct gl_packet *p, const void *data) {
    unsigned bytes = p->bytes;
    const uint32_t *a = p->arg;
    int text = bytes && !((const char *)data)[bytes - 1];
    switch (p->op) {
    case OP_BindBuffer:
        if (a[0] == GL_ARRAY_BUFFER)
            vertex_buffer = a[1];
        else if (a[0] == GL_ELEMENT_ARRAY_BUFFER)
            index_buffer = a[1];
        break;
    case OP_EnableVertexAttribArray:
    case OP_DisableVertexAttribArray:
        if (a[0] >= GL_ATTRS)
            return 0;
        attrib[a[0]].enabled = p->op == OP_EnableVertexAttribArray;
        break;
    case OP_PixelStorei:
        if (a[0] == GL_PACK_ALIGNMENT)
            pack = a[1];
        if (a[0] == GL_UNPACK_ALIGNMENT)
            unpack = a[1];
        break;
    case OP_LinkProgram:
        ++programs;
        break;
    }
    switch (p->op) {
#include "gles_dispatch.h"
    case OP_ImageCreate:
        if (bytes)
            return 0;
        channel->result = create_image(a[0], a[1], a[2]);
        return 1;
    case OP_ImageDestroy:
    case OP_ImageTarget:
        return !bytes && image_call(p->op, a[0]);
    case OP_Start:
        channel->result = (unsigned)swap_segment + 1;
        return 1;
    case OP_Swap: {
        GLint fb;
        glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
        if (fb)
            glBindFramebuffer(GL_FRAMEBUFFER, 0);
#ifdef MOTION_CHECK
        unsigned before = clock_us();
#endif
        glFinish();
#ifdef MOTION_CHECK
        unsigned flushed = clock_us();
#endif
        if (!copy_frame())
            return 0;
#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK) || defined(UI_TRACE)
        unsigned now = clock_us();
        channel->result = now;
#endif
#ifdef MOTION_CHECK
        finish_us += flushed - before;
        read_us += now - flushed;
        if (swaps % 100 == 99) {
            fprintf(stderr, "GLES frames=100 finish_us=%u read_us=%u\n", finish_us, read_us);
            finish_us = read_us = 0;
        }
#endif
        if (fb)
            glBindFramebuffer(GL_FRAMEBUFFER, fb);
        channel->length = GL_BYTES;
        unsigned error = glGetError();
        if (error && !failures++)
            fprintf(stderr, "GLES error=%u swap=%u\n", error, swaps);
        ++swaps;
        if (swaps <= 3 || swaps == 10 || swaps % 100 == 0)
            fprintf(stderr, "GLES swaps=%u draws=%u uploads=%u programs=%u errors=%u\n",
                    swaps, draws, uploads, programs, failures);
        return 1;
    }
    case OP_VertexAttribPointer: {
        unsigned i = a[0], elem = a[1] * gl_component(a[2]);
        if (i >= GL_ATTRS || a[1] < 1 || a[1] > 4 || !elem || a[4] > GL_VECTOR ||
            bytes > sizeof attrib[i].words || (bytes && a[5]) || (!bytes && !a[5]))
            return 0;
        attrib[i].buffer = a[5];
        attrib[i].stride = a[4] ? a[4] : elem;
        attrib[i].element = elem;
        attrib[i].length = bytes;
        if (bytes)
            memcpy(attrib[i].words, data, bytes);
        if (a[5] != vertex_buffer)
            glBindBuffer(GL_ARRAY_BUFFER, a[5]);
        glVertexAttribPointer(i, a[1], a[2], a[3], a[4],
                              a[5] ? (void *)(uintptr_t)a[6] : attrib[i].words);
        if (a[5] != vertex_buffer)
            glBindBuffer(GL_ARRAY_BUFFER, vertex_buffer);
        return 1;
    }
    case OP_DrawArrays:
        if (a[1] > GL_VECTOR || a[2] > GL_VECTOR || !vertices(a[1] + a[2]))
            return 0;
        glDrawArrays(a[0], a[1], a[2]);
        ++draws;
        return 1;
    case OP_DrawElements: {
        if (a[1] > GL_VECTOR || (a[2] != GL_UNSIGNED_BYTE && a[2] != GL_UNSIGNED_SHORT))
            return 0;
        if (!index_buffer) {
            if (bytes != a[1] * gl_component(a[2]))
                return 0;
            unsigned required = 0;
            for (unsigned i = 0; i < a[1]; ++i) {
                unsigned idx = a[2] == GL_UNSIGNED_SHORT ? ((const uint16_t *)data)[i] :
                                                            ((const uint8_t *)data)[i];
                if (idx >= required)
                    required = idx + 1;
            }
            if (!vertices(required))
                return 0;
        } else if (bytes || !vertices(UINT32_MAX))
            return 0;
        glDrawElements(a[0], a[1], a[2], index_buffer ? (void *)(uintptr_t)a[3] : data);
        ++draws;
        return 1;
    }
    case OP_BufferData:
        if ((bytes && bytes != a[1]) || a[1] > GL_BATCH)
            return 0;
        glBufferData(a[0], a[1], bytes ? data : NULL, a[2]);
        return 1;
    case OP_BufferSubData:
        if (a[2] != bytes || a[1] > GL_BATCH)
            return 0;
        glBufferSubData(a[0], a[1], a[2], data);
        return 1;
    case OP_ShaderSource: {
        if (!text || bytes > GL_VECTOR)
            return 0;
        const char *source = data;
        glShaderSource(a[0], 1, &source, NULL);
        return 1;
    }
    case OP_GetUniformLocation:
    case OP_GetAttribLocation:
    case OP_BindAttribLocation:
        if (!text || bytes > GL_VECTOR)
            return 0;
        if (p->op == OP_BindAttribLocation)
            glBindAttribLocation(a[0], a[1], data);
        else if (p->op == OP_GetAttribLocation)
            channel->result = glGetAttribLocation(a[0], data);
        else
            channel->result = glGetUniformLocation(a[0], data);
        return 1;
    case OP_TexImage2D:
        if (a[3] > 4096 || a[4] > 4096 ||
            (bytes && !texture_size(a[3], a[4], a[6], a[7], bytes)))
            return 0;
        glTexImage2D(a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7], bytes ? data : NULL);
        uploads += !!bytes;
        return 1;
    case OP_TexSubImage2D:
        if (!texture_size(a[4], a[5], a[6], a[7], bytes))
            return 0;
        glTexSubImage2D(a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7], data);
        ++uploads;
        return 1;
    case OP_CompressedTexImage2D:
        if (bytes != a[6])
            return 0;
        /* Freedreno lacks the PVR texture format of the N9 OpenGL theme.
         * Accept only square base levels of the two 4bpp PVRTC1 formats. */
        if (a[2] == 0x8c00 || a[2] == 0x8c02) {
            if (a[0] != GL_TEXTURE_2D || a[1] || a[5] || a[3] != a[4] || a[3] > 2048)
                return 0;
            uint8_t *rgba = malloc(a[3]*a[4]*4);
            if (!pv_decode(rgba, data, a[3], bytes, a[2] == 0x8c02)) {
                free(rgba);
                return 0;
            }
            glTexImage2D(a[0], 0, GL_RGBA, a[3], a[4], 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
            free(rgba);
            fprintf(stderr, "MPI texture=%u bytes=%u\n", a[3], bytes);
            ++uploads;
            return 1;
        }
        glCompressedTexImage2D(a[0], a[1], a[2], a[3], a[4], a[5], a[6], data);
        return 1;
    case OP_ReadPixels: {
        int size = gl_pitch_size(a[2], a[3], a[4], a[5], pack);
        if (size < 0 || size > GL_BYTES)
            return 0;
        glReadPixels(a[0], a[1], a[2], a[3], a[4], a[5], channel->reply);
        channel->length = size;
        return 1;
    }
    case OP_GetString: {
        const char *value = (const char *)glGetString(a[0]);
        if (value) {
            if (strlen(value) >= GL_VECTOR)
                return 0;
            channel->length = strlen(value) + 1;
            memcpy(channel->reply, value, channel->length);
        }
        return 1;
    }
    case OP_GetProgramInfoLog:
    case OP_GetShaderInfoLog:
    case OP_GetShaderSource: {
        if (a[1] > GL_VECTOR)
            return 0;
        char *out = (char *)channel->reply;
        GLsizei length = 0;
        if (p->op == OP_GetProgramInfoLog)
            glGetProgramInfoLog(a[0], a[1], &length, out);
        else if (p->op == OP_GetShaderInfoLog)
            glGetShaderInfoLog(a[0], a[1], &length, out);
        else
            glGetShaderSource(a[0], a[1], &length, out);
        channel->length = length;
        return 1;
    }
    case OP_GetIntegerv:
    case OP_GetProgramiv:
    case OP_GetShaderiv:
    case OP_GetRenderbufferParameteriv:
    case OP_GetBufferParameteriv: {
        if (!a[2] || a[2] > GL_VECTOR)
            return 0;
        int *result = (int *)channel->reply;
        channel->length = a[2] * 4;
        memset(result, 0, channel->length);
        switch (p->op) {
        case OP_GetIntegerv: glGetIntegerv(a[0], result); break;
        case OP_GetProgramiv: glGetProgramiv(a[0], a[1], result); break;
        case OP_GetShaderiv: glGetShaderiv(a[0], a[1], result); break;
        case OP_GetRenderbufferParameteriv: glGetRenderbufferParameteriv(a[0], a[1], result); break;
        case OP_GetBufferParameteriv: glGetBufferParameteriv(a[0], a[1], result); break;
        }
        return 1;
    }
    case OP_GetBooleanv:
        if (bytes || !a[1] || a[1] > GL_VECTOR)
            return 0;
        glGetBooleanv(a[0], (GLboolean *)channel->reply);
        channel->length = a[1];
        return 1;
    case OP_GetFloatv:
        if (bytes || !a[1] || a[1] > GL_VECTOR)
            return 0;
        glGetFloatv(a[0], (GLfloat *)channel->reply);
        channel->length = a[1] * 4;
        return 1;
    case OP_GetUniformfv:
    case OP_GetUniformiv: {
        if (bytes)
            return 0;
        unsigned words = uniform_words(a[0], (int)a[1]);
        if (words > 16)
            return 0;
        if (words) {
            if (p->op == OP_GetUniformfv)
                glGetUniformfv(a[0], (int)a[1], (GLfloat *)channel->reply);
            else
                glGetUniformiv(a[0], (int)a[1], (GLint *)channel->reply);
            channel->length = words * 4;
        } else {
            /* Keep the GL_INVALID_OPERATION from the original driver, but
             * never expose or rely on a write for an invalid location. */
            GLfloat scratch[4] = {0};
            if (p->op == OP_GetUniformfv)
                glGetUniformfv(a[0], (int)a[1], scratch);
            else
                glGetUniformiv(a[0], (int)a[1], (GLint *)scratch);
            channel->length = 0;
        }
        return 1;
    }
    case OP_GetVertexAttribfv:
    case OP_GetVertexAttribiv:
        if (bytes || a[2] < 1 || a[2] > 4)
            return 0;
        if (p->op == OP_GetVertexAttribfv)
            glGetVertexAttribfv(a[0], a[1], (GLfloat *)channel->reply);
        else
            glGetVertexAttribiv(a[0], a[1], (GLint *)channel->reply);
        channel->length = a[2] * 4;
        return 1;
    case OP_GetTexParameterfv:
        if (bytes)
            return 0;
        glGetTexParameterfv(a[0], a[1], (GLfloat *)channel->reply);
        channel->length = 4;
        return 1;
    case OP_GetTexParameteriv:
        if (bytes)
            return 0;
        glGetTexParameteriv(a[0], a[1], (GLint *)channel->reply);
        channel->length = 4;
        return 1;
    case OP_GetFramebufferAttachmentParameteriv:
        if (bytes)
            return 0;
        glGetFramebufferAttachmentParameteriv(a[0], a[1], a[2], (GLint *)channel->reply);
        channel->length = 4;
        return 1;
    case OP_TexParameterfv: {
        if (bytes)
            return 0;
        float value = gl_real(a[2]);
        glTexParameterfv(a[0], a[1], &value);
        return 1;
    }
    case OP_TexParameteriv: {
        if (bytes)
            return 0;
        GLint value = (GLint)a[2];
        glTexParameteriv(a[0], a[1], &value);
        return 1;
    }
    case OP_GetActiveUniform:
    case OP_GetActiveAttrib: {
        if (bytes || a[2] > 4096)
            return 0;
        char name[4096];
        GLsizei length = 0;
        GLint size = 0;
        GLenum type = 0;
        if (p->op == OP_GetActiveUniform)
            glGetActiveUniform(a[0], a[1], (GLsizei)a[2], &length, &size, &type, name);
        else
            glGetActiveAttrib(a[0], a[1], (GLsizei)a[2], &length, &size, &type, name);
        if (length < 0 || length >= (int)sizeof name)
            return 0;
        memcpy(channel->reply, &length, 4);
        memcpy(channel->reply + 4, &size, 4);
        memcpy(channel->reply + 8, &type, 4);
        if (length)
            memcpy(channel->reply + 12, name, length);
        channel->reply[12 + length] = 0;
        channel->length = 12 + length + 1;
        return 1;
    }
    case OP_GetAttachedShaders: {
        if (bytes || a[1] > GL_VECTOR)
            return 0;
        GLsizei count = 0;
        glGetAttachedShaders(a[0], (GLsizei)a[1], &count, (GLuint *)channel->reply);
        if (count < 0 || (unsigned)count > a[1])
            return 0;
        channel->length = (unsigned)count * 4;
        return 1;
    }
    case OP_GetShaderPrecisionFormat: {
        if (bytes)
            return 0;
        GLint range[2] = {0, 0}, precision = 0;
        glGetShaderPrecisionFormat(a[0], a[1], range, &precision);
        memcpy(channel->reply, range, 8);
        memcpy(channel->reply + 8, &precision, 4);
        channel->length = 12;
        return 1;
    }
    case OP_CompressedTexSubImage2D:
        if (bytes != a[7])
            return 0;
        glCompressedTexSubImage2D(a[0], (GLint)a[1], (GLint)a[2], (GLint)a[3],
                                  (GLsizei)a[4], (GLsizei)a[5], a[6],
                                  (GLsizei)a[7], data);
        ++uploads;
        return 1;
    case OP_ShaderBinary:
        if (a[0] > GL_VECTOR || a[2] > GL_BATCH || bytes != a[0] * 4 + a[2])
            return 0;
        glShaderBinary((GLsizei)a[0], (const GLuint *)data, a[1],
                       (const char *)data + a[0] * 4, (GLsizei)a[2]);
        return 1;
    }
    return 0;
}

int main(void) {
    const char *app = getenv("FAJITA_APP_PID");
    if (!app)
        app = "0";
    if (!channel_open())
        return 2;
    fprintf(stderr, "APPGLES start worker=%d app=%s\n", (int)getpid(), app);
    int stage = start_gl();
    if (stage) {
        fprintf(stderr, "GLES failed=%d egl=%d errno=%d\n", stage, eglGetError(), errno);
        return 3;
    }
    unsigned used;
    while (channel_read(0, &used, -1)) {
        if (used > GL_BATCH || !used)
            return 4;
        channel->result = channel->length = 0;
        unsigned offset = 0;
        while (offset < used) {
            struct gl_packet p;
            if (used - offset < sizeof p)
                return 5;
            memcpy(&p, channel->batch + offset, sizeof p);
            unsigned step = gl_record_size(p.bytes);
            if (!step || step > used - offset || !dispatch(&p, channel->batch + offset + sizeof p)) {
                fprintf(stderr, "GLES rejected=%u bytes=%u\n", p.op, p.bytes);
                return 6;
            }
            offset += step;
        }
        if (!channel_write(used))
            return 7;
    }
    fprintf(stderr, "APPGLES disconnect worker=%d app=%s\n", (int)getpid(), app);
    return 0;
}
