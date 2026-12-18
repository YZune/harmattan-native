/* Each PR1.3 GL client has a separate worker. Execute its own GLES2
 * programs on Freedreno inside real EGL share groups and surface-backed
 * framebuffers. Xorg supplies pixmaps and has no EGL window API. */
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#ifndef GL_DEPTH24_STENCIL8_OES
#define GL_DEPTH24_STENCIL8_OES 0x88F0
#endif
#include <gbm.h>
#include <stdarg.h>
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
static struct gbm_surface *target;
static EGLDisplay dpy;
static EGLSurface surface;
static EGLConfig config;
static EGLint config_depth = 16, config_stencil = 0;
static int packed_depth_stencil;
static struct gbm_device *gbm_device;
static int app_worker;

static void gles_log(const char *fmt, ...) {
    char body[256];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(body, sizeof body, fmt, ap);
    va_end(ap);
    if (app_worker)
        fprintf(stderr, "GLES worker=%d %s\n", (int)getpid(), body);
    else
        fprintf(stderr, "GLES %s\n", body);
}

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

static int copy_frame_native(struct gbm_surface *gbm, EGLSurface egl) {
    if (!eglSwapBuffers(dpy, egl))
        return 0;
    struct gbm_bo *bo = gbm_surface_lock_front_buffer(gbm);
    if (!bo)
        return 0;
    unsigned pitch = gbm_bo_get_stride(bo);
    int ok = 0;
    if (gbm_bo_get_width(bo) == GL_WIDTH && gbm_bo_get_height(bo) == GL_HEIGHT &&
        gbm_bo_get_format(bo) == GBM_FORMAT_ARGB8888 && gbm_bo_get_plane_count(bo) == 1 &&
        !gbm_bo_get_offset(bo, 0))
        ok = read_frame(bo, pitch, swap_pixels);
    gbm_surface_release_buffer(gbm, bo);
    return ok;
}

/* Worker contexts and surfaces. Object names never repeat: stale client
 * handles resolve to no entry after destroy or terminate. */
struct w_backing {
    unsigned group;
    GLuint tex;
};
struct w_surface {
    int live, window;
    unsigned token, width, height;
    /* Native window surfaces own a real GBM and EGL window surface, so the
     * default framebuffer keeps the PR1.3 rendering and quantisation path. */
    struct gbm_surface *gbm;
    EGLSurface egl;
    /* Pbuffer surfaces are real offscreen EGL surfaces on the app adapter;
     * the GBM backend has no pbuffer support, so each share group renders
     * into its own framebuffer backed by a private texture. */
    unsigned active_group;
    struct w_backing backings[GL_GROUPS];
    unsigned nbackings;
    unsigned char *shadow;
    int shadow_valid;
};
struct w_fbo {
    unsigned surface;
    GLuint fbo, depth;
};
struct w_attrib {
    unsigned buffer, stride, element, length, enabled;
    uint32_t words[GL_VECTOR];
};
struct w_context {
    int live;
    unsigned token, group;
    EGLContext egl;
    unsigned draw_surface, read_surface, vertex_buffer, index_buffer;
    unsigned pack, unpack, user_fbo, actual_fbo;
    struct w_attrib attrib[GL_ATTRS];
    struct w_fbo fbos[GL_SURFACES];
    unsigned nfbos;
};
struct w_buffer_shadow {
    unsigned id, size;
    unsigned char *data;
};
struct w_group {
    int live, users;
    unsigned id;
    struct w_buffer_shadow *buffers;
    unsigned nbuf;
};
static struct w_context wcontexts[GL_CONTEXTS];
static struct w_surface wsurfaces[GL_SURFACES];
static struct w_group wgroups[GL_GROUPS];
static struct w_context *current_ctx;
static unsigned next_context = 1, next_surface = 1, next_group = 1;

static struct w_context *find_context(unsigned token) {
    for (unsigned i = 0; i < GL_CONTEXTS; ++i)
        if (wcontexts[i].live && wcontexts[i].token == token)
            return &wcontexts[i];
    return NULL;
}
static struct w_surface *find_surface(unsigned token) {
    for (unsigned i = 0; i < GL_SURFACES; ++i)
        if (wsurfaces[i].live && wsurfaces[i].token == token)
            return &wsurfaces[i];
    return NULL;
}
static struct w_group *find_group(unsigned id) {
    for (unsigned i = 0; i < GL_GROUPS; ++i)
        if (wgroups[i].live && wgroups[i].id == id)
            return &wgroups[i];
    return NULL;
}
static struct w_group *alloc_group(void) {
    for (unsigned i = 0; i < GL_GROUPS; ++i)
        if (!wgroups[i].live) {
            memset(&wgroups[i], 0, sizeof wgroups[i]);
            wgroups[i].live = 1;
            wgroups[i].id = next_group++;
            return &wgroups[i];
        }
    return NULL;
}
static struct w_buffer_shadow *worker_buffer(struct w_group *g, unsigned id) {
    if (!g || !id)
        return NULL;
    for (unsigned i = 0; i < g->nbuf; ++i)
        if (g->buffers[i].id == id)
            return &g->buffers[i];
    return NULL;
}
static int worker_buffer_store(struct w_group *g, unsigned id, unsigned size, const void *data) {
    if (!g || !id)
        return 1;
    struct w_buffer_shadow *b = worker_buffer(g, id);
    if (!b) {
        struct w_buffer_shadow *next = realloc(g->buffers, (g->nbuf + 1) * sizeof *next);
        if (!next)
            return 0;
        g->buffers = next;
        b = &g->buffers[g->nbuf++];
        memset(b, 0, sizeof *b);
        b->id = id;
    }
    unsigned char *copy = NULL;
    if (size) {
        copy = malloc(size);
        if (!copy)
            return 0;
        if (data)
            memcpy(copy, data, size);
        else
            memset(copy, 0, size);
    }
    free(b->data);
    b->data = copy;
    b->size = size;
    return 1;
}
static void worker_buffer_forget(struct w_group *g, unsigned id) {
    if (!g || !id)
        return;
    for (unsigned i = 0; i < g->nbuf; ++i)
        if (g->buffers[i].id == id) {
            free(g->buffers[i].data);
            g->buffers[i] = g->buffers[--g->nbuf];
            return;
        }
}

static EGLSurface context_egl_surface(struct w_context *ctx, int read) {
    if (ctx) {
        struct w_surface *s = find_surface(read ? ctx->read_surface : ctx->draw_surface);
        if (s && s->window && s->egl != EGL_NO_SURFACE)
            return s->egl;
    }
    return surface;
}

static int egl_activate(struct w_context *ctx) {
    if (!ctx)
        return eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ctx->actual_fbo = ~0u;
    return eglMakeCurrent(dpy, context_egl_surface(ctx, 0),
                          context_egl_surface(ctx, 1), ctx->egl);
}

static void upload_surface_shadow(struct w_surface *s, GLuint tex) {
    if (!s->shadow_valid || !s->shadow)
        return;
    GLint active = 0, bound = 0, align = 4;
    glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
    glActiveTexture(GL_TEXTURE0);
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &bound);
    glGetIntegerv(GL_UNPACK_ALIGNMENT, &align);
    glBindTexture(GL_TEXTURE_2D, tex);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, (GLsizei)s->width, (GLsizei)s->height,
                    GL_RGBA, GL_UNSIGNED_BYTE, s->shadow);
    glPixelStorei(GL_UNPACK_ALIGNMENT, align);
    glBindTexture(GL_TEXTURE_2D, (GLuint)bound);
    glActiveTexture((GLenum)active);
    s->shadow_valid = 0;
}

static struct w_backing *surface_backing(struct w_surface *s, unsigned group, int create) {
    for (unsigned i = 0; i < s->nbackings; ++i)
        if (s->backings[i].group == group) {
            upload_surface_shadow(s, s->backings[i].tex);
            return &s->backings[i];
        }
    if (!create || s->nbackings >= GL_GROUPS)
        return NULL;
    GLint active = 0, tex = 0;
    glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
    glActiveTexture(GL_TEXTURE0);
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &tex);
    GLuint name = 0;
    glGenTextures(1, &name);
    if (!name) {
        glActiveTexture(active);
        return NULL;
    }
    glBindTexture(GL_TEXTURE_2D, name);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, (GLsizei)s->width, (GLsizei)s->height, 0,
                 GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glBindTexture(GL_TEXTURE_2D, (GLuint)tex);
    glActiveTexture((GLenum)active);
    struct w_backing *b = &s->backings[s->nbackings++];
    b->group = group;
    b->tex = name;
    upload_surface_shadow(s, name);
    return b;
}

static GLuint context_surface_fbo(struct w_context *ctx, unsigned sid, int create) {
    struct w_surface *s = find_surface(sid);
    if (!s || s->window)
        return 0;
    for (unsigned i = 0; i < ctx->nfbos; ++i)
        if (ctx->fbos[i].surface == sid) {
            s->active_group = ctx->group;
            return ctx->fbos[i].fbo;
        }
    if (!create || ctx->nfbos >= GL_SURFACES)
        return 0;
    struct w_backing *b = surface_backing(s, ctx->group, 1);
    if (!b)
        return 0;
    GLint prev_fbo = 0, prev_rb = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev_fbo);
    glGetIntegerv(GL_RENDERBUFFER_BINDING, &prev_rb);
    GLuint fbo = 0, depth = 0;
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, b->tex, 0);
    glGenRenderbuffers(1, &depth);
    glBindRenderbuffer(GL_RENDERBUFFER, depth);
    if (config_stencil > 0 && packed_depth_stencil)
        glRenderbufferStorage(GL_RENDERBUFFER, GL_DEPTH24_STENCIL8_OES,
                              (GLsizei)s->width, (GLsizei)s->height);
    else
        glRenderbufferStorage(GL_RENDERBUFFER, GL_DEPTH_COMPONENT16,
                              (GLsizei)s->width, (GLsizei)s->height);
    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_RENDERBUFFER, depth);
    if (config_stencil > 0 && packed_depth_stencil)
        glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_STENCIL_ATTACHMENT, GL_RENDERBUFFER, depth);
    GLenum status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
    glBindRenderbuffer(GL_RENDERBUFFER, (GLuint)prev_rb);
    glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev_fbo);
    ctx->actual_fbo = (unsigned)prev_fbo;
    if (status != GL_FRAMEBUFFER_COMPLETE || !fbo || !depth) {
        if (fbo)
            glDeleteFramebuffers(1, &fbo);
        if (depth) {
            GLint rb = 0;
            glGetIntegerv(GL_RENDERBUFFER_BINDING, &rb);
            glBindRenderbuffer(GL_RENDERBUFFER, depth);
            glDeleteRenderbuffers(1, &depth);
            glBindRenderbuffer(GL_RENDERBUFFER, (GLuint)rb);
        }
        return 0;
    }
    struct w_fbo *slot = &ctx->fbos[ctx->nfbos++];
    slot->surface = sid;
    slot->fbo = fbo;
    slot->depth = depth;
    s->active_group = ctx->group;
    return fbo;
}

static int prepare_target(struct w_context *ctx, int read) {
    GLuint target = 0;
    if (ctx->user_fbo) {
        target = ctx->user_fbo;
    } else {
        unsigned sid = read ? ctx->read_surface : ctx->draw_surface;
        struct w_surface *s = find_surface(sid);
        if (s && !s->window) {
            target = context_surface_fbo(ctx, sid, 1);
            if (!target)
                return 0;
        }
    }
    if (ctx->actual_fbo != target) {
        glBindFramebuffer(GL_FRAMEBUFFER, target);
        ctx->actual_fbo = target;
    }
    return 1;
}

/* Preserve surface pixels when the same surface is next used from a
 * different share group. Capture into CPU memory while a context of the
 * old group is current. */
static int retire_surface(unsigned sid, unsigned new_group) {
    struct w_surface *s = find_surface(sid);
    if (!s)
        return 0;
    if (s->window || !s->active_group || s->active_group == new_group)
        return 1;
    struct w_context *owner = NULL;
    for (unsigned i = 0; i < GL_CONTEXTS; ++i)
        if (wcontexts[i].live && wcontexts[i].group == s->active_group) {
            owner = &wcontexts[i];
            break;
        }
    if (!owner)
        return 1;
    struct w_context *saved = current_ctx;
    if (owner != saved && !egl_activate(owner))
        return 0;
    GLuint fbo = context_surface_fbo(owner, sid, 1);
    if (!fbo) {
        if (saved && owner != saved)
            egl_activate(saved);
        return 0;
    }
    if (!s->shadow) {
        s->shadow = malloc((size_t)s->width * s->height * 4);
        if (!s->shadow) {
            if (saved && owner != saved)
                egl_activate(saved);
            return 0;
        }
    }
    GLint prev = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev);
    GLint align = 4;
    glGetIntegerv(GL_PACK_ALIGNMENT, &align);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glPixelStorei(GL_PACK_ALIGNMENT, 4);
    glReadPixels(0, 0, (GLsizei)s->width, (GLsizei)s->height, GL_RGBA, GL_UNSIGNED_BYTE, s->shadow);
    glPixelStorei(GL_PACK_ALIGNMENT, align);
    glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev);
    owner->actual_fbo = (unsigned)prev;
    s->shadow_valid = 1;
    s->active_group = 0;
    if (saved && owner != saved && !egl_activate(saved))
        return 0;
    return 1;
}

static void delete_context_fbos(struct w_context *ctx) {
    for (unsigned i = 0; i < ctx->nfbos; ++i) {
        if (ctx->fbos[i].fbo)
            glDeleteFramebuffers(1, &ctx->fbos[i].fbo);
        if (ctx->fbos[i].depth) {
            GLint rb = 0;
            glGetIntegerv(GL_RENDERBUFFER_BINDING, &rb);
            glBindRenderbuffer(GL_RENDERBUFFER, ctx->fbos[i].depth);
            glDeleteRenderbuffers(1, &ctx->fbos[i].depth);
            glBindRenderbuffer(GL_RENDERBUFFER, (GLuint)rb);
        }
    }
    ctx->nfbos = 0;
    ctx->actual_fbo = 0;
}

static void destroy_context_internal(struct w_context *ctx) {
    if (!ctx->live)
        return;
    struct w_context *saved = current_ctx;
    if (!egl_activate(ctx))
        return;
    delete_context_fbos(ctx);
    unsigned group = ctx->group;
    ctx->live = 0;
    if (current_ctx == ctx)
        current_ctx = NULL;
    if (saved == ctx)
        saved = NULL;
    eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(dpy, ctx->egl);
    ctx->egl = EGL_NO_CONTEXT;
    struct w_group *g = find_group(group);
    if (g && --g->users == 0) {
        for (unsigned i = 0; i < g->nbuf; ++i)
            free(g->buffers[i].data);
        free(g->buffers);
        memset(g, 0, sizeof *g);
        /* The share group is gone; drop its surface backings. */
        for (unsigned i = 0; i < GL_SURFACES; ++i)
            if (wsurfaces[i].live) {
                struct w_surface *s = &wsurfaces[i];
                for (unsigned j = 0; j < s->nbackings;) {
                    if (s->backings[j].group == group)
                        s->backings[j] = s->backings[--s->nbackings];
                    else
                        ++j;
                }
                if (s->active_group == group)
                    s->active_group = 0;
            }
    }
    if (saved && saved->live && !egl_activate(saved))
        current_ctx = NULL;
    else
        current_ctx = saved;
}

static int start_gl(void) {
    int fd = channel_fd("FAJITA_RENDER_FD");
    if (fd < 0)
        return 1;
    gbm_device = gbm_create_device(fd);
    if (!gbm_device)
        return 2;
    dpy = eglGetPlatformDisplay(EGL_PLATFORM_GBM_KHR, gbm_device, NULL);
    if (dpy == EGL_NO_DISPLAY || !eglInitialize(dpy, NULL, NULL) || !eglBindAPI(EGL_OPENGL_ES_API))
        return 3;
    const EGLint cfg_attrs[] = {EGL_SURFACE_TYPE, EGL_WINDOW_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
                                EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
                                EGL_STENCIL_SIZE, 8, EGL_DEPTH_SIZE, 16, EGL_NONE};
    EGLint n = 0;
    EGLConfig configs[64];
    config = NULL;
    if (!eglChooseConfig(dpy, cfg_attrs, configs, 64, &n))
        return 4;
    for (int i = 0; i < n; ++i) {
        EGLint format;
        if (eglGetConfigAttrib(dpy, configs[i], EGL_NATIVE_VISUAL_ID, &format) &&
            format == GBM_FORMAT_ARGB8888) {
            config = configs[i];
            break;
        }
    }
    if (!config)
        return 4;
    eglGetConfigAttrib(dpy, config, EGL_DEPTH_SIZE, &config_depth);
    eglGetConfigAttrib(dpy, config, EGL_STENCIL_SIZE, &config_stencil);
    const EGLint attrs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    EGLContext boot = eglCreateContext(dpy, config, EGL_NO_CONTEXT, attrs);
    if (boot == EGL_NO_CONTEXT)
        return 5;
    target = gbm_surface_create(gbm_device, GL_WIDTH, GL_HEIGHT,
                                GBM_FORMAT_ARGB8888, GBM_BO_USE_RENDERING | GBM_BO_USE_LINEAR);
    if (!target)
        return 6;
    surface = eglCreatePlatformWindowSurface(dpy, config, target, NULL);
    if (surface == EGL_NO_SURFACE || !eglMakeCurrent(dpy, surface, surface, boot))
        return 6;
    if (!check_texture_image())
        return 11;
    {
        const char *ext = (const char *)glGetString(GL_EXTENSIONS);
        packed_depth_stencil = ext && strstr(ext, "GL_OES_packed_depth_stencil");
    }
    if (app_worker)
        gles_log("texture_image=1");
    else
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
    glEnable(GL_SCISSOR_TEST);
    glScissor(0, 0, GL_WIDTH, 1);
    glClearColor(0, 0, 1, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    glDisable(GL_SCISSOR_TEST);
    glScissor(0, 0, GL_WIDTH, GL_HEIGHT);
    glFinish();
    if (!open_swap() || !copy_frame_native(target, surface))
        return 9;
    if (!gl_swap_pattern(swap_pixels))
        return 10;
    if (app_worker)
        gles_log("linear=1 bgra=1");
    else
        fprintf(stderr, "GLES linear=1 bgra=1\n");
    glClearColor(0, 0, 0, 0);
    glClear(GL_COLOR_BUFFER_BIT);
    if (app_worker)
        gles_log("renderer=FD630 size=%dx%d pixel=ok", GL_WIDTH, GL_HEIGHT);
    else
        fprintf(stderr, "GLES renderer=FD630 size=%dx%d pixel=ok\n", GL_WIDTH, GL_HEIGHT);
    eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(dpy, boot);
    return 0;
}

/* Per-context client state shadows. */
static int vertices(unsigned count) {
    if (!current_ctx || !count)
        return current_ctx != NULL;
    for (int i = 0; i < GL_ATTRS; ++i) {
        struct w_attrib *a = &current_ctx->attrib[i];
        if (!a->enabled || a->buffer)
            continue;
        uint64_t last = (uint64_t)(count - 1) * a->stride + a->element;
        if (!a->element || last > a->length)
            return 0;
    }
    return 1;
}

static int texture_size(struct w_context *ctx, unsigned width, unsigned height,
                        unsigned format, unsigned type, unsigned bytes) {
    int size = gl_pitch_size(width, height, format, type, ctx ? ctx->unpack : 4);
    return size >= 0 && (unsigned)size == bytes;
}

static int resolve_uniform(void *context, const char *name) {
    return glGetUniformLocation(*(const GLuint *)context, name);
}

static int uniform_words(unsigned program, int location) {
    if (location < 0)
        return 0;
    GLint count = 0;
    glGetProgramiv(program, GL_ACTIVE_UNIFORMS, &count);
    if (count < 0 || count > 1024)
        return -1;
    GLint maxlen = 0;
    glGetProgramiv(program, GL_ACTIVE_UNIFORM_MAX_LENGTH, &maxlen);
    size_t cap = maxlen > 0 ? (size_t)maxlen + 2 : 128;
    if (cap < 128)
        cap = 128;
    if (cap > 65536)
        return -1;
    char *name = malloc(cap);
    if (!name)
        return -1;
    int result = 0;
    for (int i = 0; i < count && !result; ++i) {
        GLsizei length = 0;
        GLint size = 0;
        GLenum type = 0;
        glGetActiveUniform(program, (GLuint)i, (GLsizei)cap, &length, &size, &type, name);
        if (length < 0 || (size_t)length >= cap) {
            if (length > 0 && length < 65536) {
                size_t next_cap = (size_t)length + 2;
                char *next = realloc(name, next_cap);
                if (!next) {
                    result = -1;
                    break;
                }
                name = next;
                cap = next_cap;
                glGetActiveUniform(program, (GLuint)i, (GLsizei)cap, &length, &size, &type, name);
            }
            if (length < 0 || (size_t)length >= cap) {
                result = -1;
                break;
            }
        }
        name[length] = 0;
        unsigned words = 0;
        int matched = uniform_match(name, size, type, location, resolve_uniform, &program, &words);
        if (matched < 0) {
            result = -1;
            break;
        }
        if (matched > 0) {
            if (words > 16) {
                result = -1;
                break;
            }
            result = (int)words;
        }
    }
    free(name);
    return result;
}

static void forget_buffers(unsigned count, const unsigned *ids) {
    struct w_group *g = current_ctx ? find_group(current_ctx->group) : NULL;
    unsigned gid = current_ctx ? current_ctx->group : 0;
    for (unsigned i = 0; i < count; ++i) {
        unsigned id = ids[i];
        if (!id)
            continue;
        for (unsigned j = 0; j < GL_CONTEXTS; ++j) {
            struct w_context *c = &wcontexts[j];
            if (!c->live || c->group != gid)
                continue;
            if (c->vertex_buffer == id)
                c->vertex_buffer = 0;
            if (c->index_buffer == id)
                c->index_buffer = 0;
            for (unsigned k = 0; k < GL_ATTRS; ++k)
                if (c->attrib[k].buffer == id)
                    c->attrib[k].buffer = 0;
        }
        worker_buffer_forget(g, id);
    }
}

static int dispatch(const struct gl_packet *p, const void *data) {
    unsigned bytes = p->bytes;
    const uint32_t *a = p->arg;
    int text = bytes && !((const char *)data)[bytes - 1];

    switch (p->op) {
    case OP_Start:
        channel->result = (unsigned)swap_segment + 1;
        return 1;
    case OP_Terminate: {
        if (bytes)
            return 0;
        struct w_context *first = NULL;
        for (unsigned i = 0; i < GL_CONTEXTS; ++i)
            if (wcontexts[i].live) {
                first = &wcontexts[i];
                break;
            }
        if (first && egl_activate(first)) {
            current_ctx = first;
            for (unsigned i = 0; i < sizeof gl_images / sizeof *gl_images; ++i)
                if (gl_images[i] && eglDestroyImage(dpy, gl_images[i]))
                    gl_images[i] = NULL;
        }
        for (unsigned i = 0; i < GL_CONTEXTS; ++i)
            if (wcontexts[i].live)
                destroy_context_internal(&wcontexts[i]);
        eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        for (unsigned i = 0; i < GL_SURFACES; ++i)
            if (wsurfaces[i].live) {
                if (wsurfaces[i].window) {
                    if (wsurfaces[i].egl != EGL_NO_SURFACE)
                        eglDestroySurface(dpy, wsurfaces[i].egl);
                    if (wsurfaces[i].gbm)
                        gbm_surface_destroy(wsurfaces[i].gbm);
                }
                free(wsurfaces[i].shadow);
                memset(&wsurfaces[i], 0, sizeof wsurfaces[i]);
            }
        for (unsigned i = 0; i < GL_GROUPS; ++i)
            if (wgroups[i].live) {
                for (unsigned j = 0; j < wgroups[i].nbuf; ++j)
                    free(wgroups[i].buffers[j].data);
                free(wgroups[i].buffers);
                memset(&wgroups[i], 0, sizeof wgroups[i]);
            }
        eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        current_ctx = NULL;
        channel->result = 1;
        return 1;
    }
    case OP_CreateContext: {
        if (bytes)
            return 0;
        unsigned share_token = a[0];
        struct w_context *shared = NULL;
        if (share_token) {
            shared = find_context(share_token);
            if (!shared)
                return 0;
        }
        struct w_group *g = NULL;
        if (shared)
            g = find_group(shared->group);
        else
            g = alloc_group();
        if (!g)
            return 0;
        struct w_context *slot = NULL;
        for (unsigned i = 0; i < GL_CONTEXTS; ++i)
            if (!wcontexts[i].live) {
                slot = &wcontexts[i];
                break;
            }
        if (!slot) {
            if (!shared) {
                for (unsigned i = 0; i < GL_GROUPS; ++i)
                    if (&wgroups[i] == g) {
                        memset(g, 0, sizeof *g);
                        break;
                    }
            }
            return 0;
        }
        const EGLint attrs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
        EGLContext egl = eglCreateContext(dpy, config,
                                          shared ? shared->egl : EGL_NO_CONTEXT, attrs);
        if (egl == EGL_NO_CONTEXT) {
            if (!shared)
                memset(g, 0, sizeof *g);
            return 0;
        }
        memset(slot, 0, sizeof *slot);
        slot->live = 1;
        slot->token = next_context++;
        if (!slot->token)
            slot->token = next_context++;
        slot->group = g->id;
        slot->egl = egl;
        slot->pack = slot->unpack = 4;
        g->users++;
        channel->result = slot->token;
        unsigned gid = g->id;
        memcpy(channel->reply, &gid, 4);
        channel->length = 4;
        return 1;
    }
    case OP_DestroyContext: {
        if (bytes)
            return 0;
        struct w_context *c = find_context(a[0]);
        if (!c)
            return 0;
        destroy_context_internal(c);
        channel->result = 1;
        return 1;
    }
    case OP_CreateSurface: {
        if (bytes || !a[0] || !a[1] || a[0] > GL_WIDTH || a[1] > GL_HEIGHT)
            return 0;
        struct w_surface *slot = NULL;
        for (unsigned i = 0; i < GL_SURFACES; ++i)
            if (!wsurfaces[i].live) {
                slot = &wsurfaces[i];
                break;
            }
        if (!slot)
            return 0;
        memset(slot, 0, sizeof *slot);
        slot->live = 1;
        slot->token = next_surface++;
        if (!slot->token)
            slot->token = next_surface++;
        slot->width = a[0];
        slot->height = a[1];
        slot->window = a[2] != 0;
        if (slot->window) {
            if (slot->width != GL_WIDTH || slot->height != GL_HEIGHT ||
                !gbm_device) {
                slot->live = 0;
                return 0;
            }
            slot->gbm = gbm_surface_create(gbm_device, slot->width, slot->height,
                                           GBM_FORMAT_ARGB8888,
                                           GBM_BO_USE_RENDERING | GBM_BO_USE_LINEAR);
            if (!slot->gbm) {
                slot->live = 0;
                return 0;
            }
            slot->egl = eglCreatePlatformWindowSurface(dpy, config, slot->gbm, NULL);
            if (slot->egl == EGL_NO_SURFACE) {
                gbm_surface_destroy(slot->gbm);
                memset(slot, 0, sizeof *slot);
                return 0;
            }
        }
        channel->result = slot->token;
        return 1;
    }
    case OP_DestroySurface: {
        if (bytes)
            return 0;
        struct w_surface *s = find_surface(a[0]);
        if (!s)
            return 0;
        unsigned token = s->token;
        struct w_context *saved = current_ctx;
        int detach = saved && (saved->draw_surface == token || saved->read_surface == token);
        if (!s->window) {
            for (unsigned i = 0; i < GL_CONTEXTS; ++i) {
                struct w_context *c = &wcontexts[i];
                if (!c->live)
                    continue;
                for (unsigned j = 0; j < c->nfbos; ++j)
                    if (c->fbos[j].surface == token) {
                        if (!egl_activate(c))
                            continue;
                        GLuint fbo = c->fbos[j].fbo, depth = c->fbos[j].depth;
                        if (fbo)
                            glDeleteFramebuffers(1, &fbo);
                        if (depth) {
                            GLint rb = 0;
                            glGetIntegerv(GL_RENDERBUFFER_BINDING, &rb);
                            glBindRenderbuffer(GL_RENDERBUFFER, depth);
                            glDeleteRenderbuffers(1, &depth);
                            glBindRenderbuffer(GL_RENDERBUFFER, (GLuint)rb);
                        }
                        c->fbos[j] = c->fbos[--c->nfbos];
                        if (c->actual_fbo == fbo)
                            c->actual_fbo = 0;
                        break;
                    }
            }
            for (unsigned i = 0; i < s->nbackings; ++i) {
                struct w_context *owner = NULL;
                for (unsigned j = 0; j < GL_CONTEXTS; ++j)
                    if (wcontexts[j].live && wcontexts[j].group == s->backings[i].group) {
                        owner = &wcontexts[j];
                        break;
                    }
                if (owner && egl_activate(owner)) {
                    GLuint tex = s->backings[i].tex;
                    glDeleteTextures(1, &tex);
                }
            }
            s->nbackings = 0;
            free(s->shadow);
        }
        for (unsigned i = 0; i < GL_CONTEXTS; ++i) {
            struct w_context *c = &wcontexts[i];
            if (!c->live)
                continue;
            if (c->draw_surface == token)
                c->draw_surface = 0;
            if (c->read_surface == token)
                c->read_surface = 0;
        }
        if (s->window) {
            if (detach)
                eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
            if (s->egl != EGL_NO_SURFACE)
                eglDestroySurface(dpy, s->egl);
            if (s->gbm)
                gbm_surface_destroy(s->gbm);
        }
        memset(s, 0, sizeof *s);
        if (detach) {
            eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
            current_ctx = NULL;
        } else if (saved && saved->live) {
            if (egl_activate(saved)) {
                current_ctx = saved;
                prepare_target(saved, 0);
            } else {
                current_ctx = NULL;
            }
        }
        channel->result = 1;
        return 1;
    }
    case OP_MakeCurrent: {
        if (bytes)
            return 0;
        if (!a[0]) {
            if (a[1] || a[2])
                return 0;
            eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
            current_ctx = NULL;
            channel->result = 1;
            return 1;
        }
        struct w_context *c = find_context(a[0]);
        struct w_surface *draw = find_surface(a[1]);
        struct w_surface *read = find_surface(a[2]);
        if (!c || !draw || !read)
            return 0;
        if ((draw->window && draw->egl == EGL_NO_SURFACE) ||
            (read->window && read->egl == EGL_NO_SURFACE))
            return 0;
        if (!draw->window && !retire_surface(draw->token, c->group))
            return 0;
        if (!read->window && !retire_surface(read->token, c->group))
            return 0;
        c->draw_surface = draw->token;
        c->read_surface = read->token;
        if (!egl_activate(c))
            return 0;
        current_ctx = c;
        if (!draw->window && !context_surface_fbo(c, draw->token, 1))
            return 0;
        if (!read->window && !context_surface_fbo(c, read->token, 1))
            return 0;
        if (!prepare_target(c, 0))
            return 0;
        channel->result = 1;
        return 1;
    }
    case OP_BindFramebuffer:
        if (!current_ctx) return 0;
        if (a[0] == GL_FRAMEBUFFER) {
            current_ctx->user_fbo = a[1];
            GLuint target = a[1];
            if (!target) {
                struct w_surface *s = find_surface(current_ctx->draw_surface);
                if (s && !s->window) {
                    target = context_surface_fbo(current_ctx, current_ctx->draw_surface, 1);
                    if (!target)
                        return 0;
                }
            }
            glBindFramebuffer(GL_FRAMEBUFFER, target);
            current_ctx->actual_fbo = target;
            return 1;
        }
        glBindFramebuffer(a[0], a[1]);
        return 1;
    case OP_DeleteFramebuffers: {
        if (!current_ctx || a[0] > GL_VECTOR || bytes != 4 * a[0])
            return 0;
        const unsigned *ids = data;
        for (unsigned i = 0; i < a[0]; ++i)
            if (ids[i] && ids[i] == current_ctx->user_fbo)
                current_ctx->user_fbo = 0;
        glDeleteFramebuffers((GLsizei)a[0], ids);
        current_ctx->actual_fbo = 0;
        return 1;
    }
    default:
        break;
    }

    struct w_context *ctx = current_ctx;
    if (!ctx)
        return 0;
    int read_op = p->op == OP_ReadPixels || p->op == OP_CopyTexImage2D ||
                  p->op == OP_CopyTexSubImage2D;
    if (!prepare_target(ctx, read_op))
        return 0;

    switch (p->op) {
    case OP_BindBuffer:
        if (a[0] == GL_ARRAY_BUFFER)
            ctx->vertex_buffer = a[1];
        else if (a[0] == GL_ELEMENT_ARRAY_BUFFER)
            ctx->index_buffer = a[1];
        break;
    case OP_EnableVertexAttribArray:
    case OP_DisableVertexAttribArray:
        if (a[0] >= GL_ATTRS)
            return 0;
        ctx->attrib[a[0]].enabled = p->op == OP_EnableVertexAttribArray;
        break;
    case OP_PixelStorei:
        if (a[0] == GL_PACK_ALIGNMENT)
            ctx->pack = a[1];
        if (a[0] == GL_UNPACK_ALIGNMENT)
            ctx->unpack = a[1];
        break;
    case OP_LinkProgram:
        ++programs;
        break;
    case OP_ImageCreate:
        if (bytes)
            return 0;
        channel->result = create_image(a[0], a[1], a[2]);
        return 1;
    case OP_ImageDestroy:
    case OP_ImageTarget:
        return !bytes && image_call(p->op, a[0]);
    }
    switch (p->op) {
#include "gles_dispatch.h"
    case OP_Swap: {
        struct w_surface *s = find_surface(a[0]);
        if (!s || !s->window || s->egl == EGL_NO_SURFACE || !s->gbm || !ctx)
            return 0;
        int switched = 0;
        if (eglGetCurrentContext() != ctx->egl ||
            eglGetCurrentSurface(EGL_DRAW) != s->egl) {
            if (!eglMakeCurrent(dpy, s->egl, s->egl, ctx->egl))
                return 0;
            switched = 1;
            ctx->actual_fbo = ~0u;
        }
#ifdef MOTION_CHECK
        unsigned before = clock_us();
#endif
        glFinish();
#ifdef MOTION_CHECK
        unsigned flushed = clock_us();
#endif
        if (!copy_frame_native(s->gbm, s->egl))
            return 0;
#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK) || defined(UI_TRACE)
        unsigned now = clock_us();
        channel->result = now;
#endif
#ifdef MOTION_CHECK
        finish_us += flushed - before;
        read_us += now - flushed;
        if (swaps % 100 == 99) {
            gles_log("frames=100 finish_us=%u read_us=%u", finish_us, read_us);
            finish_us = read_us = 0;
        }
#endif
        if (switched) {
            if (!egl_activate(ctx))
                return 0;
            if (!prepare_target(ctx, 0))
                return 0;
        }
        channel->length = GL_BYTES;
        unsigned error = glGetError();
        if (error && !failures++)
            gles_log("error=%u swap=%u", error, swaps);
        ++swaps;
        if (swaps <= 3 || swaps == 10 || swaps % 100 == 0)
            gles_log("swaps=%u draws=%u uploads=%u programs=%u errors=%u",
                     swaps, draws, uploads, programs, failures);
        return 1;
    }
    case OP_VertexAttribPointer: {
        unsigned i = a[0], elem = a[1] * gl_component(a[2]);
        if (i >= GL_ATTRS || a[1] < 1 || a[1] > 4 || !elem || a[4] > GL_VECTOR ||
            bytes > sizeof ctx->attrib[i].words || (bytes && a[5]) || (!bytes && !a[5]))
            return 0;
        struct w_attrib *at = &ctx->attrib[i];
        at->buffer = a[5];
        at->stride = a[4] ? a[4] : elem;
        at->element = elem;
        at->length = bytes;
        if (bytes)
            memcpy(at->words, data, bytes);
        if (a[5] != ctx->vertex_buffer)
            glBindBuffer(GL_ARRAY_BUFFER, a[5]);
        glVertexAttribPointer(i, a[1], a[2], a[3], a[4],
                              a[5] ? (void *)(uintptr_t)a[6] : at->words);
        if (a[5] != ctx->vertex_buffer)
            glBindBuffer(GL_ARRAY_BUFFER, ctx->vertex_buffer);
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
        unsigned comp = gl_component(a[2]);
        unsigned required = 0;
        if (!ctx->index_buffer) {
            if (bytes != a[1] * comp)
                return 0;
            for (unsigned i = 0; i < a[1]; ++i) {
                unsigned idx = a[2] == GL_UNSIGNED_SHORT ? ((const uint16_t *)data)[i] :
                                                            ((const uint8_t *)data)[i];
                if (idx >= required)
                    required = idx + 1;
            }
            if (bytes && a[4] && a[4] != required)
                return 0;
            if (!vertices(required))
                return 0;
            glDrawElements(a[0], a[1], a[2], data);
        } else {
            if (bytes || !comp)
                return 0;
            struct w_group *g = find_group(ctx->group);
            struct w_buffer_shadow *b = worker_buffer(g, ctx->index_buffer);
            if (!b || a[3] > b->size || (uint64_t)a[1] * comp > b->size - a[3])
                return 0;
            const unsigned char *indices = b->data + a[3];
            for (unsigned i = 0; i < a[1]; ++i) {
                unsigned idx = a[2] == GL_UNSIGNED_SHORT ? ((const uint16_t *)indices)[i] :
                                                            ((const uint8_t *)indices)[i];
                if (idx >= required)
                    required = idx + 1;
            }
            if (a[4] && a[4] != required)
                return 0;
            if (!required || !vertices(required))
                return 0;
            glDrawElements(a[0], a[1], a[2], (const void *)(uintptr_t)a[3]);
        }
        ++draws;
        return 1;
    }
    case OP_BufferData: {
        if ((bytes && bytes != a[1]) || a[1] > GL_BATCH)
            return 0;
        glBufferData(a[0], a[1], bytes ? data : NULL, a[2]);
        unsigned id = a[0] == GL_ARRAY_BUFFER ? ctx->vertex_buffer :
                      a[0] == GL_ELEMENT_ARRAY_BUFFER ? ctx->index_buffer : 0;
        if (id && !worker_buffer_store(find_group(ctx->group), id, a[1], bytes ? data : NULL))
            return 0;
        return 1;
    }
    case OP_BufferSubData: {
        if (a[2] != bytes || a[1] > GL_BATCH)
            return 0;
        glBufferSubData(a[0], a[1], a[2], data);
        unsigned id = a[0] == GL_ARRAY_BUFFER ? ctx->vertex_buffer :
                      a[0] == GL_ELEMENT_ARRAY_BUFFER ? ctx->index_buffer : 0;
        struct w_buffer_shadow *b = worker_buffer(find_group(ctx->group), id);
        if (b && (uint64_t)a[1] + a[2] <= b->size && a[2])
            memcpy(b->data + a[1], data, a[2]);
        return 1;
    }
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
            (bytes && !texture_size(ctx, a[3], a[4], a[6], a[7], bytes)))
            return 0;
        glTexImage2D(a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7], bytes ? data : NULL);
        uploads += !!bytes;
        return 1;
    case OP_TexSubImage2D:
        if (!texture_size(ctx, a[4], a[5], a[6], a[7], bytes))
            return 0;
        glTexSubImage2D(a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7], data);
        ++uploads;
        return 1;
    case OP_CompressedTexImage2D:
        if (bytes != a[6])
            return 0;
        if (a[2] == 0x8c00 || a[2] == 0x8c02) {
            if (a[0] != GL_TEXTURE_2D || a[1] || a[5] || a[3] != a[4] || a[3] > 2048)
                return 0;
            uint8_t *rgba = malloc(a[3]*a[4]*4);
            if (!rgba || !pv_decode(rgba, data, a[3], bytes, a[2] == 0x8c02)) {
                free(rgba);
                return 0;
            }
            glTexImage2D(a[0], 0, GL_RGBA, a[3], a[4], 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
            free(rgba);
            if (app_worker)
                gles_log("texture=%u bytes=%u", a[3], bytes);
            else
                fprintf(stderr, "MPI texture=%u bytes=%u\n", a[3], bytes);
            ++uploads;
            return 1;
        }
        glCompressedTexImage2D(a[0], a[1], a[2], a[3], a[4], a[5], a[6], data);
        return 1;
    case OP_ReadPixels: {
        int size = gl_pitch_size(a[2], a[3], a[4], a[5], ctx->pack);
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
        if (p->op == OP_GetIntegerv && a[0] == GL_FRAMEBUFFER_BINDING)
            result[0] = (int)ctx->user_fbo;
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
        int words = uniform_words(a[0], (int)a[1]);
        if (words < 0) {
            gles_log("uniform_error program=%u location=%d", a[0], (int)a[1]);
            return 0;
        }
        if (words) {
            if (p->op == OP_GetUniformfv)
                glGetUniformfv(a[0], (int)a[1], (GLfloat *)channel->reply);
            else
                glGetUniformiv(a[0], (int)a[1], (GLint *)channel->reply);
            channel->length = (unsigned)words * 4;
        } else {
            GLfloat scratch[64];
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
    app_worker = getenv("FAJITA_APP_PID") != NULL;
    if (!channel_open())
        return 2;
    fprintf(stderr, "APPGLES start worker=%d app=%s\n", (int)getpid(), app);
    int stage = start_gl();
    if (stage) {
        gles_log("failed=%d egl=%d errno=%d", stage, eglGetError(), errno);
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
                gles_log("rejected=%u bytes=%u", p.op, p.bytes);
                return 6;
            }
            offset += step;
        }
        if (!channel_write(used))
            return 7;
    }
    if (app_worker)
        gles_log("swaps=%u draws=%u uploads=%u programs=%u errors=%u final=1",
                 swaps, draws, uploads, programs, failures);
    fprintf(stderr, "APPGLES disconnect worker=%d app=%s\n", (int)getpid(), app);
    return 0;
}
