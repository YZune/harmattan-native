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
#ifndef GL_DEPTH_STENCIL
#define GL_DEPTH_STENCIL 0x84F9
#endif
#ifndef GL_UNSIGNED_INT_24_8
#define GL_UNSIGNED_INT_24_8 0x84FA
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
    GLuint tex, depth;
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
    unsigned char *depth_shadow;
    int shadow_valid, depth_valid;
};
struct w_fbo {
    unsigned surface;
    GLuint fbo;
};
struct w_object {
    unsigned name;
    GLuint real;
    unsigned char live, created;
};
struct w_objects {
    struct w_object *items;
    unsigned count, next_name;
};
struct w_attrib {
    unsigned buffer, stride, element, length, enabled;
    unsigned size, type, normalized, offset;
    uint32_t words[GL_VECTOR];
};
struct w_context {
    int live;
    unsigned token, group;
    EGLContext egl;
    unsigned draw_surface, read_surface, vertex_buffer, index_buffer;
    unsigned pack, unpack, user_fbo, actual_fbo;
    GLenum synthetic_error;
    int viewport_initialized;
    struct w_attrib attrib[GL_ATTRS];
    struct w_fbo fbos[GL_SURFACES];
    unsigned nfbos;
    struct w_objects framebuffers;
};
/* Application-visible buffer instances. A deleted object may stay bound
 * in other contexts while its name is immediately reusable. Internal
 * Mesa names are allocated separately so a stale binding can always be
 * restored without being confused with a newer object of the same name. */
struct w_buffer {
    unsigned id, name, size;
    int named;
    GLuint real;
    unsigned char *data;
};
struct w_group {
    int live, users;
    unsigned id;
    struct w_buffer *buffers;
    unsigned nbuf, next_name;
    struct w_objects textures, renderbuffers;
};
static struct w_context wcontexts[GL_CONTEXTS];
static struct w_surface wsurfaces[GL_SURFACES];
static struct w_group wgroups[GL_GROUPS];
static struct w_context *current_ctx;
static unsigned next_context = 1, next_surface = 1, next_group = 1, next_buffer = 1;
static unsigned next_internal_name = 1;
#ifdef PROBE_APPGL
static int fault_point(const char *name) {
    if (!app_worker)
        return 0; /* Never affect the compositor's own renderer worker. */
    char path[80];
    snprintf(path, sizeof path, "/tmp/fajita-fault-%s", name);
    return access(path, F_OK) == 0;
}
#else
#define fault_point(name) 0
#endif
/* Reserved names are outside the sequential namespace returned by
 * Mesa's glGen* calls, so application object names stay dense while the
 * adapter's FBO, texture and depth/stencil objects cannot be observed. */
enum { INTERNAL_TAG_FBO = 1, INTERNAL_TAG_RB = 2, INTERNAL_TAG_TEX = 3 };
static GLuint internal_name(unsigned tag) {
    unsigned n = next_internal_name++;
    if (next_internal_name >= 0x003fffffu)
        next_internal_name = 1;
    return 0x7f000000u | (tag << 22) | n;
}

static unsigned next_real_texture = 1, next_real_renderbuffer = 1, next_real_framebuffer = 1;
/* Application objects live in private Mesa name ranges disjoint from the
 * adapter's internal 0x7f... objects and the dense names Mesa uses for
 * buffers. Deleted real names are never reused, so stale bindings in
 * another context still resolve to their original application name. */
static GLuint app_real_name(unsigned *counter, GLuint base) {
    unsigned n = *counter ? *counter : 1;
    *counter = n == 0x0fffffffu ? 1 : n + 1;
    return base | (n & 0x0fffffffu);
}
static struct w_object *objects_find_live(struct w_objects *set, unsigned name) {
    if (!set || !name)
        return NULL;
    for (unsigned i = 0; i < set->count; ++i)
        if (set->items[i].live && set->items[i].name == name)
            return &set->items[i];
    return NULL;
}
static struct w_object *objects_find_real(struct w_objects *set, GLuint real) {
    if (!set || !real)
        return NULL;
    for (unsigned i = 0; i < set->count; ++i)
        if (set->items[i].real == real)
            return &set->items[i];
    return NULL;
}
static unsigned objects_name_for_real(struct w_objects *set, GLuint real) {
    struct w_object *item = objects_find_real(set, real);
    return item ? item->name : 0;
}
static struct w_object *objects_append(struct w_objects *set, unsigned name, GLuint real,
                                       int live, int created) {
    if (!set)
        return NULL;
    struct w_object *items = realloc(set->items, (set->count + 1) * sizeof *items);
    if (!items)
        return NULL;
    set->items = items;
    struct w_object *item = &items[set->count++];
    item->name = name;
    item->real = real;
    item->live = live != 0;
    item->created = created != 0;
    return item;
}
static int objects_gen(struct w_objects *set, unsigned count, unsigned *out) {
    if (!set || !out)
        return 0;
    for (unsigned i = 0; i < count; ++i) {
        unsigned name;
        do {
            name = set->next_name == 0xffffffffu ? 1 : set->next_name + 1;
            if (!name)
                name = 1;
            set->next_name = name;
        } while (objects_find_live(set, name));
        if (!objects_append(set, name, 0, 1, 0))
            return 0;
        out[i] = name;
    }
    return 1;
}
static struct w_object *objects_bind(struct w_objects *set, unsigned name,
                                     unsigned *counter, GLuint base) {
    if (!set || !name)
        return NULL;
    struct w_object *item = objects_find_live(set, name);
    if (item) {
        if (!item->created) {
            item->real = app_real_name(counter, base);
            item->created = 1;
        }
        return item;
    }
    return objects_append(set, name, app_real_name(counter, base), 1, 1);
}
static void objects_clear(struct w_objects *set) {
    if (!set)
        return;
    free(set->items);
    memset(set, 0, sizeof *set);
}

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
static struct w_buffer *worker_buffer_id(struct w_group *g, unsigned id) {
    if (!g || !id)
        return NULL;
    for (unsigned i = 0; i < g->nbuf; ++i)
        if (g->buffers[i].id == id)
            return &g->buffers[i];
    return NULL;
}
static struct w_buffer *worker_buffer_name(struct w_group *g, unsigned name, int create) {
    if (!g || !name)
        return NULL;
    for (unsigned i = 0; i < g->nbuf; ++i)
        if (g->buffers[i].named && g->buffers[i].name == name)
            return &g->buffers[i];
    if (!create)
        return NULL;
    struct w_buffer *next = realloc(g->buffers, (g->nbuf + 1) * sizeof *next);
    if (!next)
        return NULL;
    g->buffers = next;
    struct w_buffer *b = &g->buffers[g->nbuf++];
    memset(b, 0, sizeof *b);
    b->id = next_buffer++;
    if (!b->id)
        b->id = next_buffer++;
    b->name = name;
    b->named = 1;
    return b;
}
static int worker_buffer_store(struct w_buffer *b, unsigned size, const void *data) {
    if (!b)
        return 1;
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
static int worker_buffer_refs(unsigned group, unsigned id) {
    if (!id)
        return 0;
    int refs = 0;
    for (unsigned i = 0; i < GL_CONTEXTS; ++i) {
        struct w_context *c = &wcontexts[i];
        if (!c->live || c->group != group)
            continue;
        refs += c->vertex_buffer == id;
        refs += c->index_buffer == id;
        for (unsigned k = 0; k < GL_ATTRS; ++k)
            refs += c->attrib[k].buffer == id;
    }
    return refs;
}
static void worker_buffer_drop(struct w_group *g, unsigned index, int destroy_real) {
    struct w_buffer *b = &g->buffers[index];
    if (destroy_real && b->real) {
        GLuint real = b->real;
        glDeleteBuffers(1, &real);
    }
    free(b->data);
    g->buffers[index] = g->buffers[--g->nbuf];
}
static void worker_buffer_gc(struct w_group *g, int destroy_real) {
    if (!g)
        return;
    for (unsigned i = 0; i < g->nbuf;) {
        struct w_buffer *b = &g->buffers[i];
        if (!b->named && !worker_buffer_refs(g->id, b->id))
            worker_buffer_drop(g, i, destroy_real);
        else
            ++i;
    }
}
static void restore_raw_array_binding(struct w_context *ctx) {
    struct w_group *g = find_group(ctx->group);
    struct w_buffer *b = worker_buffer_id(g, ctx->vertex_buffer);
    glBindBuffer(GL_ARRAY_BUFFER, b ? b->real : 0);
}
static int forget_buffers(unsigned count, const unsigned *ids);
static int worker_gen_buffers(unsigned count, unsigned *names);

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

static void upload_surface_depth_shadow(struct w_surface *s, GLuint tex) {
    if (!s->depth_valid || !s->depth_shadow)
        return;
    GLint active = 0, bound = 0, align = 4;
    glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
    glActiveTexture(GL_TEXTURE0);
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &bound);
    glGetIntegerv(GL_UNPACK_ALIGNMENT, &align);
    glBindTexture(GL_TEXTURE_2D, tex);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    if (config_stencil > 0 && packed_depth_stencil)
        glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, (GLsizei)s->width, (GLsizei)s->height,
                        GL_DEPTH_STENCIL, GL_UNSIGNED_INT_24_8, s->depth_shadow);
    else
        glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, (GLsizei)s->width, (GLsizei)s->height,
                        GL_DEPTH_COMPONENT, GL_UNSIGNED_INT, s->depth_shadow);
    glPixelStorei(GL_UNPACK_ALIGNMENT, align);
    glBindTexture(GL_TEXTURE_2D, (GLuint)bound);
    glActiveTexture((GLenum)active);
    s->depth_valid = 0;
}

static struct w_backing *surface_backing_get(struct w_surface *s, unsigned group) {
    for (unsigned i = 0; i < s->nbackings; ++i)
        if (s->backings[i].group == group)
            return &s->backings[i];
    return NULL;
}

static struct w_backing *surface_backing(struct w_surface *s, unsigned group, int create) {
    struct w_backing *found = surface_backing_get(s, group);
    if (found) {
        upload_surface_shadow(s, found->tex);
        upload_surface_depth_shadow(s, found->depth);
        return found;
    }
    if (!create || s->nbackings >= GL_GROUPS || fault_point("pbuffer-backing"))
        return NULL;
    GLint active = 0, tex = 0;
    glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
    glActiveTexture(GL_TEXTURE0);
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &tex);
    GLuint name = internal_name(INTERNAL_TAG_TEX);
    glBindTexture(GL_TEXTURE_2D, name);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, (GLsizei)s->width, (GLsizei)s->height, 0,
                 GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    GLuint depth = internal_name(INTERNAL_TAG_TEX);
    glBindTexture(GL_TEXTURE_2D, depth);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    if (config_stencil > 0 && packed_depth_stencil)
        glTexImage2D(GL_TEXTURE_2D, 0, GL_DEPTH24_STENCIL8_OES,
                     (GLsizei)s->width, (GLsizei)s->height, 0,
                     GL_DEPTH_STENCIL, GL_UNSIGNED_INT_24_8, NULL);
    else
        glTexImage2D(GL_TEXTURE_2D, 0, GL_DEPTH_COMPONENT16,
                     (GLsizei)s->width, (GLsizei)s->height, 0,
                     GL_DEPTH_COMPONENT, GL_UNSIGNED_INT, NULL);
    glBindTexture(GL_TEXTURE_2D, (GLuint)tex);
    glActiveTexture((GLenum)active);
    struct w_backing *b = &s->backings[s->nbackings++];
    b->group = group;
    b->tex = name;
    b->depth = depth;
    upload_surface_shadow(s, name);
    upload_surface_depth_shadow(s, depth);
    return b;
}

static GLuint context_surface_fbo_raw(struct w_context *ctx, struct w_surface *s, int create) {
    for (unsigned i = 0; i < ctx->nfbos; ++i)
        if (ctx->fbos[i].surface == s->token)
            return ctx->fbos[i].fbo;
    if (!create || ctx->nfbos >= GL_SURFACES || fault_point("pbuffer-fbo"))
        return 0;
    struct w_backing *b = surface_backing_get(s, ctx->group);
    if (!b)
        return 0;
    GLint prev_fbo = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev_fbo);
    GLuint fbo = internal_name(INTERNAL_TAG_FBO);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, b->tex, 0);
    if (b->depth) {
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_TEXTURE_2D, b->depth, 0);
        if (config_stencil > 0 && packed_depth_stencil)
            glFramebufferTexture2D(GL_FRAMEBUFFER, GL_STENCIL_ATTACHMENT, GL_TEXTURE_2D,
                                   b->depth, 0);
    }
    GLenum status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
    glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev_fbo);
    ctx->actual_fbo = (unsigned)prev_fbo;
    if (status != GL_FRAMEBUFFER_COMPLETE || !fbo) {
        glDeleteFramebuffers(1, &fbo);
        return 0;
    }
    struct w_fbo *slot = &ctx->fbos[ctx->nfbos++];
    slot->surface = s->token;
    slot->fbo = fbo;
    return fbo;
}

/* Capture the pixels currently living in one share group's backing into
 * CPU shadow memory. An existing context of that group has to be current
 * while glReadPixels runs; the previous worker context is restored. */
static int capture_surface_group(struct w_surface *s, unsigned group) {
    if (!s || s->window || !s->active_group || s->active_group != group)
        return 1;
    struct w_context *owner = NULL;
    for (unsigned i = 0; i < GL_CONTEXTS; ++i)
        if (wcontexts[i].live && wcontexts[i].group == group) {
            owner = &wcontexts[i];
            break;
        }
    if (!owner || !surface_backing_get(s, group))
        return 0;
    struct w_context *saved = current_ctx;
    if (owner != saved && !egl_activate(owner))
        return 0;
    GLuint fbo = context_surface_fbo_raw(owner, s, 1);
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
    if (!s->depth_shadow) {
        s->depth_shadow = malloc((size_t)s->width * s->height * 4);
        if (!s->depth_shadow) {
            if (saved && owner != saved)
                egl_activate(saved);
            return 0;
        }
    }
    GLint prev = 0, align = 4;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev);
    glGetIntegerv(GL_PACK_ALIGNMENT, &align);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glPixelStorei(GL_PACK_ALIGNMENT, 4);
    glReadPixels(0, 0, (GLsizei)s->width, (GLsizei)s->height, GL_RGBA, GL_UNSIGNED_BYTE, s->shadow);
    if (config_stencil > 0 && packed_depth_stencil)
        glReadPixels(0, 0, (GLsizei)s->width, (GLsizei)s->height,
                     GL_DEPTH_STENCIL, GL_UNSIGNED_INT_24_8, s->depth_shadow);
    else
        glReadPixels(0, 0, (GLsizei)s->width, (GLsizei)s->height,
                     GL_DEPTH_COMPONENT, GL_UNSIGNED_INT, s->depth_shadow);
    glPixelStorei(GL_PACK_ALIGNMENT, align);
    glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev);
    owner->actual_fbo = (unsigned)prev;
    s->shadow_valid = 1;
    s->depth_valid = 1;
    s->active_group = 0;
    if (saved && owner != saved && !egl_activate(saved))
        return 0;
    return 1;
}

static GLuint context_surface_fbo(struct w_context *ctx, unsigned sid, int create) {
    struct w_surface *s = find_surface(sid);
    if (!s || s->window)
        return 0;
    unsigned old_group = s->active_group;
    int old_shadow = s->shadow_valid, old_depth = s->depth_valid;
    if (s->active_group && s->active_group != ctx->group &&
        !capture_surface_group(s, s->active_group))
        return 0;
    unsigned before = s->nbackings;
    unsigned created_tex = 0, created_depth = 0;
    if (s->active_group != ctx->group) {
        if (!create) {
            if (!ctx->nfbos)
                return 0;
            int found = 0;
            for (unsigned i = 0; i < ctx->nfbos; ++i)
                found |= ctx->fbos[i].surface == sid;
            if (!found)
                return 0;
        }
        struct w_backing *b = surface_backing(s, ctx->group, create);
        if (!b) {
            s->active_group = old_group;
            s->shadow_valid = old_shadow;
            s->depth_valid = old_depth;
            return 0;
        }
        if (s->nbackings > before) {
            created_tex = b->tex;
            created_depth = b->depth;
        }
        s->active_group = ctx->group;
    }
    GLuint fbo = context_surface_fbo_raw(ctx, s, create);
    if (!fbo && create && old_group != s->active_group) {
        if (created_tex) {
            GLint active = 0, prev = 0;
            glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
            glActiveTexture(GL_TEXTURE0);
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &prev);
            glBindTexture(GL_TEXTURE_2D, 0);
            glDeleteTextures(1, &created_tex);
            if (created_depth)
                glDeleteTextures(1, &created_depth);
            glBindTexture(GL_TEXTURE_2D, (GLuint)prev);
            glActiveTexture((GLenum)active);
            s->nbackings = before;
        }
        s->active_group = old_group;
        s->shadow_valid = old_shadow;
        s->depth_valid = old_depth;
    }
    return fbo;
}

static GLuint user_fbo_real(struct w_context *ctx) {
    if (!ctx || !ctx->user_fbo)
        return 0;
    struct w_object *item = objects_find_live(&ctx->framebuffers, ctx->user_fbo);
    return item && item->created ? item->real : 0;
}

static int prepare_target(struct w_context *ctx, int read) {
    GLuint target = 0;
    if (ctx->user_fbo) {
        target = user_fbo_real(ctx);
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
    /* Mesa derives the initial ES viewport and scissor box from the real
     * EGL drawable, which is the shared worker window while pbuffers are
     * emulated as per-group FBOs. Both start at the logical surface size. */
    if (!ctx->viewport_initialized) {
        struct w_surface *ds = find_surface(ctx->draw_surface);
        if (ds && ds->width && ds->height) {
            glViewport(0, 0, (GLsizei)ds->width, (GLsizei)ds->height);
            glScissor(0, 0, (GLsizei)ds->width, (GLsizei)ds->height);
            ctx->viewport_initialized = 1;
        }
    }
    return 1;
}

/* Preserve surface pixels when the same surface is next used from a
 * different share group. */
static int retire_surface(unsigned sid, unsigned new_group) {
    struct w_surface *s = find_surface(sid);
    if (!s)
        return 0;
    if (s->window || !s->active_group || s->active_group == new_group)
        return 1;
    return capture_surface_group(s, s->active_group);
}

static void delete_context_fbos(struct w_context *ctx) {
    for (unsigned i = 0; i < ctx->nfbos; ++i)
        if (ctx->fbos[i].fbo)
            glDeleteFramebuffers(1, &ctx->fbos[i].fbo);
    ctx->nfbos = 0;
    ctx->actual_fbo = 0;
}

static void destroy_context_internal(struct w_context *ctx) {
    if (!ctx->live)
        return;
    struct w_context *saved = current_ctx;
    if (!egl_activate(ctx))
        return;
    current_ctx = ctx;
    unsigned group = ctx->group;
    for (unsigned i = 0; i < GL_SURFACES; ++i) {
        struct w_surface *s = &wsurfaces[i];
        if (s->live && !s->window && s->active_group == group)
            capture_surface_group(s, group);
    }
    delete_context_fbos(ctx);
    ctx->live = 0;
    objects_clear(&ctx->framebuffers);
    if (current_ctx == ctx)
        current_ctx = NULL;
    if (saved == ctx)
        saved = NULL;
    struct w_group *g = find_group(group);
    if (g) {
        worker_buffer_gc(g, 1);
        if (--g->users == 0) {
            for (unsigned i = 0; i < g->nbuf; ++i) {
                if (g->buffers[i].real) {
                    GLuint real = g->buffers[i].real;
                    glDeleteBuffers(1, &real);
                }
                free(g->buffers[i].data);
            }
            free(g->buffers);
            objects_clear(&g->textures);
            objects_clear(&g->renderbuffers);
            memset(g, 0, sizeof *g);
            /* The share group is gone; release its internal surface textures. */
            for (unsigned i = 0; i < GL_SURFACES; ++i)
                if (wsurfaces[i].live) {
                    struct w_surface *s = &wsurfaces[i];
                    for (unsigned j = 0; j < s->nbackings;) {
                        if (s->backings[j].group == group) {
                            GLuint tex = s->backings[j].tex, depth = s->backings[j].depth;
                            glDeleteTextures(1, &tex);
                            if (depth)
                                glDeleteTextures(1, &depth);
                            s->backings[j] = s->backings[--s->nbackings];
                        } else
                            ++j;
                    }
                    if (s->active_group == group)
                        s->active_group = 0;
                }
        }
    }
    eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(dpy, ctx->egl);
    ctx->egl = EGL_NO_CONTEXT;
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

static int worker_gen_buffers(unsigned count, unsigned *names) {
    struct w_group *g = current_ctx ? find_group(current_ctx->group) : NULL;
    if (!g || !names)
        return 0;
    for (unsigned i = 0; i < count; ++i) {
        unsigned name;
        do {
            name = g->next_name++;
            if (!name) {
                g->next_name = 2;
                name = 1;
            }
        } while (worker_buffer_name(g, name, 0));
        names[i] = name;
    }
    return 1;
}

static int forget_buffers(unsigned count, const unsigned *ids) {
    struct w_context *ctx = current_ctx;
    struct w_group *g = ctx ? find_group(ctx->group) : NULL;
    if (!ctx || !g)
        return 0;
    for (unsigned i = 0; i < count; ++i) {
        unsigned name = ids[i];
        if (!name)
            continue;
        struct w_buffer *b = worker_buffer_name(g, name, 0);
        if (!b)
            continue;
        unsigned id = b->id;
        b->named = 0;
        if (ctx->vertex_buffer == id) {
            ctx->vertex_buffer = 0;
            glBindBuffer(GL_ARRAY_BUFFER, 0);
        }
        if (ctx->index_buffer == id) {
            ctx->index_buffer = 0;
            glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, 0);
        }
        for (unsigned k = 0; k < GL_ATTRS; ++k) {
            struct w_attrib *at = &ctx->attrib[k];
            if (at->buffer != id)
                continue;
            at->buffer = 0;
            at->length = 0;
            glBindBuffer(GL_ARRAY_BUFFER, 0);
            glVertexAttribPointer(k, at->size ? (GLint)at->size : 4,
                                  at->type ? (GLenum)at->type : GL_FLOAT,
                                  (GLboolean)at->normalized, (GLsizei)at->stride,
                                  (const void *)(uintptr_t)at->offset);
            restore_raw_array_binding(ctx);
        }
    }
    worker_buffer_gc(g, 1);
    return 1;
}

static int worker_bind_buffer(struct w_context *ctx, unsigned target, unsigned name) {
    if (!ctx)
        return 0;
    if (target != GL_ARRAY_BUFFER && target != GL_ELEMENT_ARRAY_BUFFER) {
        glBindBuffer(target, name);
        return 1;
    }
    if (!name) {
        if (target == GL_ARRAY_BUFFER)
            ctx->vertex_buffer = 0;
        else
            ctx->index_buffer = 0;
        glBindBuffer(target, 0);
        worker_buffer_gc(find_group(ctx->group), 1);
        return 1;
    }
    struct w_group *g = find_group(ctx->group);
    if (!g)
        return 0;
    struct w_buffer *b = worker_buffer_name(g, name, 1);
    if (!b)
        return 0;
    if (!b->real) {
        glGenBuffers(1, &b->real);
        if (!b->real)
            return 0;
    }
    glBindBuffer(target, b->real);
    if (target == GL_ARRAY_BUFFER)
        ctx->vertex_buffer = b->id;
    else
        ctx->index_buffer = b->id;
    worker_buffer_gc(g, 1);
    return 1;
}

static int worker_is_buffer(unsigned name) {
    struct w_group *g = current_ctx ? find_group(current_ctx->group) : NULL;
    if (!g || !name)
        return 0;
    return worker_buffer_name(g, name, 0) != NULL;
}

static unsigned worker_buffer_name_of(unsigned id) {
    struct w_group *g = current_ctx ? find_group(current_ctx->group) : NULL;
    struct w_buffer *b = worker_buffer_id(g, id);
    return b ? b->name : 0;
}

static void restore_actual_fbo(struct w_context *ctx) {
    ctx->actual_fbo = 0;
    if (!prepare_target(ctx, 0))
        ctx->actual_fbo = ~0u;
}

/* Mesa keeps the ES2 entry points but can expose ES3 version state in
 * the underlying context. The adapter promises GLES2 semantics, so
 * operations whose error code changed in ES3 record the ES2 error via a
 * side-effect-free call. State and bindings stay untouched. */
static int worker_failure(uint32_t error) {
    channel->result = 0;
    channel->length = 0;
    channel->failure = error;
    return 1;
}

static void worker_force_error(GLenum error) {
    if (error == GL_OUT_OF_MEMORY) {
        if (current_ctx && !current_ctx->synthetic_error)
            current_ctx->synthetic_error = error;
        return;
    }
    if (error == GL_INVALID_OPERATION) {
        GLint rb = 0;
        glGetIntegerv(GL_RENDERBUFFER_BINDING, &rb);
        glBindRenderbuffer(GL_RENDERBUFFER, 0);
        glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA4, 1, 1);
        glBindRenderbuffer(GL_RENDERBUFFER, (GLuint)rb);
    } else if (error == GL_INVALID_ENUM) {
        glBindRenderbuffer((GLenum)0x7fffffff, 0);
    }
}

static int delete_app_textures(struct w_context *ctx, unsigned count, const unsigned *names) {
    struct w_group *g = ctx ? find_group(ctx->group) : NULL;
    if (!ctx || !g || count > GL_VECTOR)
        return 0;
    for (unsigned i = 0; i < count; ++i) {
        struct w_object *item = objects_find_live(&g->textures, names[i]);
        if (!item)
            continue;
        item->live = 0;
        if (item->created && item->real) {
            GLuint real = item->real;
            glDeleteTextures(1, &real);
        }
    }
    return 1;
}

static int delete_app_renderbuffers(struct w_context *ctx, unsigned count, const unsigned *names) {
    struct w_group *g = ctx ? find_group(ctx->group) : NULL;
    if (!ctx || !g || count > GL_VECTOR)
        return 0;
    for (unsigned i = 0; i < count; ++i) {
        struct w_object *item = objects_find_live(&g->renderbuffers, names[i]);
        if (!item)
            continue;
        item->live = 0;
        if (item->created && item->real) {
            GLuint real = item->real;
            glDeleteRenderbuffers(1, &real);
        }
    }
    return 1;
}

static int delete_app_framebuffers(struct w_context *ctx, unsigned count, const unsigned *names) {
    if (!ctx || count > GL_VECTOR)
        return 0;
    for (unsigned i = 0; i < count; ++i) {
        struct w_object *item = objects_find_live(&ctx->framebuffers, names[i]);
        if (!item)
            continue;
        item->live = 0;
        if (item->created && item->real) {
            GLuint real = item->real;
            if (ctx->user_fbo == names[i]) {
                ctx->user_fbo = 0;
                ctx->actual_fbo = 0;
            } else if (ctx->actual_fbo == real) {
                ctx->actual_fbo = 0;
            }
            glDeleteFramebuffers(1, &real);
        }
    }
    return 1;
}

static int worker_framebuffer_texture2d(struct w_context *ctx, unsigned target,
                                        unsigned attachment, unsigned textarget,
                                        unsigned texture, int level) {
    if (!ctx)
        return 0;
    if (ctx->user_fbo) {
        GLuint real = 0;
        if (texture) {
            struct w_group *g = find_group(ctx->group);
            struct w_object *item = g ? objects_find_live(&g->textures, texture) : NULL;
            if (!item || !item->created) {
                worker_force_error(GL_INVALID_OPERATION);
                return 1;
            }
            real = item->real;
        }
        glFramebufferTexture2D(target, attachment, textarget, real, level);
        return 1;
    }
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    ctx->actual_fbo = 0;
    glFramebufferTexture2D(target, attachment, textarget, 0, level);
    restore_actual_fbo(ctx);
    return 1;
}

static int worker_framebuffer_renderbuffer(struct w_context *ctx, unsigned target,
                                           unsigned attachment, unsigned rbtarget,
                                           unsigned renderbuffer) {
    if (!ctx)
        return 0;
    if (ctx->user_fbo) {
        GLuint real = 0;
        if (renderbuffer) {
            struct w_group *g = find_group(ctx->group);
            struct w_object *item = g ? objects_find_live(&g->renderbuffers, renderbuffer) : NULL;
            if (!item || !item->created) {
                worker_force_error(GL_INVALID_OPERATION);
                return 1;
            }
            real = item->real;
        }
        glFramebufferRenderbuffer(target, attachment, rbtarget, real);
        return 1;
    }
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    ctx->actual_fbo = 0;
    glFramebufferRenderbuffer(target, attachment, rbtarget, 0);
    restore_actual_fbo(ctx);
    return 1;
}

static unsigned worker_check_framebuffer_status(struct w_context *ctx, unsigned target) {
    if (!ctx)
        return 0;
    if (ctx->user_fbo)
        return glCheckFramebufferStatus(target);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    ctx->actual_fbo = 0;
    unsigned status = glCheckFramebufferStatus(target);
    restore_actual_fbo(ctx);
    return status;
}

static int dispatch(const struct gl_packet *p, const void *data) {
    unsigned bytes = p->bytes;
    const uint32_t *a = p->arg;
    int text = bytes && !((const char *)data)[bytes - 1];

    switch (p->op) {
    case OP_Start:
        channel->result = (unsigned)swap_segment + 1;
        return 1;
    case OP_ProbeStats: {
        if (bytes)
            return 0;
#ifdef PROBE_APPGL
        if (a[0] == 1) {
            unsigned cursor = next_internal_name;
            memcpy(channel->reply, &cursor, sizeof cursor);
            channel->length = sizeof cursor;
            return 1;
        }
        unsigned objects = 0, stored = 0, real = 0;
        for (unsigned i = 0; i < GL_GROUPS; ++i) {
            if (!wgroups[i].live)
                continue;
            for (unsigned j = 0; j < wgroups[i].nbuf; ++j) {
                ++objects;
                stored += wgroups[i].buffers[j].size;
                real += wgroups[i].buffers[j].real != 0;
            }
        }
        unsigned reply[3] = {objects, stored, real};
        memcpy(channel->reply, reply, sizeof reply);
        channel->length = sizeof reply;
        return 1;
#else
        return worker_failure(EGL_BAD_ACCESS);
#endif
    }
    case OP_GetError: {
        GLenum err = glGetError();
        if (!err && current_ctx && current_ctx->synthetic_error) {
            err = current_ctx->synthetic_error;
            current_ctx->synthetic_error = 0;
        }
        channel->result = err;
        return 1;
    }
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
                free(wsurfaces[i].depth_shadow);
                memset(&wsurfaces[i], 0, sizeof wsurfaces[i]);
            }
        for (unsigned i = 0; i < GL_GROUPS; ++i)
            if (wgroups[i].live) {
                for (unsigned j = 0; j < wgroups[i].nbuf; ++j)
                    free(wgroups[i].buffers[j].data);
                free(wgroups[i].buffers);
                objects_clear(&wgroups[i].textures);
                objects_clear(&wgroups[i].renderbuffers);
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
                return worker_failure(EGL_BAD_CONTEXT);
        }
        struct w_group *g = NULL;
        if (shared)
            g = find_group(shared->group);
        else
            g = alloc_group();
        if (!g)
            return worker_failure(EGL_BAD_ALLOC);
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
            return worker_failure(EGL_BAD_ALLOC);
        }
        const EGLint attrs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
        EGLContext egl = fault_point("context") ? EGL_NO_CONTEXT :
            eglCreateContext(dpy, config, shared ? shared->egl : EGL_NO_CONTEXT, attrs);
        if (egl == EGL_NO_CONTEXT) {
            if (!shared)
                memset(g, 0, sizeof *g);
            return worker_failure(EGL_BAD_ALLOC);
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
            return worker_failure(EGL_BAD_ALLOC);
        struct w_surface *slot = NULL;
        for (unsigned i = 0; i < GL_SURFACES; ++i)
            if (!wsurfaces[i].live) {
                slot = &wsurfaces[i];
                break;
            }
        if (!slot)
            return worker_failure(EGL_BAD_ALLOC);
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
                !gbm_device || fault_point("window-gbm")) {
                memset(slot, 0, sizeof *slot);
                return worker_failure(EGL_BAD_ALLOC);
            }
            slot->gbm = gbm_surface_create(gbm_device, slot->width, slot->height,
                                           GBM_FORMAT_ARGB8888,
                                           GBM_BO_USE_RENDERING | GBM_BO_USE_LINEAR);
            if (!slot->gbm) {
                memset(slot, 0, sizeof *slot);
                return worker_failure(EGL_BAD_ALLOC);
            }
            slot->egl = fault_point("window-egl") ? EGL_NO_SURFACE :
                eglCreatePlatformWindowSurface(dpy, config, slot->gbm, NULL);
            if (slot->egl == EGL_NO_SURFACE) {
                gbm_surface_destroy(slot->gbm);
                memset(slot, 0, sizeof *slot);
                return worker_failure(EGL_BAD_ALLOC);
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
                        GLuint fbo = c->fbos[j].fbo;
                        if (fbo)
                            glDeleteFramebuffers(1, &fbo);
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
                    GLuint tex = s->backings[i].tex, depth = s->backings[i].depth;
                    glDeleteTextures(1, &tex);
                    if (depth)
                        glDeleteTextures(1, &depth);
                }
            }
            s->nbackings = 0;
            free(s->shadow);
            free(s->depth_shadow);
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
            return worker_failure(EGL_BAD_SURFACE);
        if ((draw->window && draw->egl == EGL_NO_SURFACE) ||
            (read->window && read->egl == EGL_NO_SURFACE))
            return worker_failure(EGL_BAD_SURFACE);
        struct w_context *prev = current_ctx;
        unsigned old_draw = c->draw_surface, old_read = c->read_surface;
        if (fault_point("make-current"))
            return worker_failure(EGL_BAD_ALLOC);
        if (!draw->window && !retire_surface(draw->token, c->group))
            return worker_failure(EGL_BAD_ALLOC);
        if (!read->window && !retire_surface(read->token, c->group))
            return worker_failure(EGL_BAD_ALLOC);
        c->draw_surface = draw->token;
        c->read_surface = read->token;
        if (!egl_activate(c)) {
            c->draw_surface = old_draw;
            c->read_surface = old_read;
            if (prev && prev->live && prev != c) {
                if (!egl_activate(prev))
                    current_ctx = NULL;
            } else if (!prev) {
                eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
                current_ctx = NULL;
            }
            return worker_failure(EGL_BAD_ALLOC);
        }
        current_ctx = c;
        if ((!draw->window && !context_surface_fbo(c, draw->token, 1)) ||
            (!read->window && !context_surface_fbo(c, read->token, 1)) ||
            !prepare_target(c, 0)) {
            c->draw_surface = old_draw;
            c->read_surface = old_read;
            if (prev && prev->live) {
                if (!egl_activate(prev))
                    current_ctx = NULL;
                else
                    current_ctx = prev;
            } else {
                eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
                current_ctx = NULL;
            }
            return worker_failure(EGL_BAD_ALLOC);
        }
        channel->result = 1;
        return 1;
    }
    case OP_BindFramebuffer: {
        if (bytes || !current_ctx)
            return 0;
        if (a[0] != GL_FRAMEBUFFER) {
            glBindFramebuffer(a[0], 0);
            return 1;
        }
        if (!a[1]) {
            GLuint target = 0;
            struct w_surface *s = find_surface(current_ctx->draw_surface);
            if (s && !s->window) {
                target = context_surface_fbo(current_ctx, current_ctx->draw_surface, 1);
                if (!target) {
                    worker_force_error(GL_OUT_OF_MEMORY);
                    return 1;
                }
            }
            current_ctx->user_fbo = 0;
            glBindFramebuffer(GL_FRAMEBUFFER, target);
            current_ctx->actual_fbo = target;
            return 1;
        }
        struct w_object *item = objects_bind(&current_ctx->framebuffers, a[1],
                                             &next_real_framebuffer, 0x50000000u);
        if (!item) {
            worker_force_error(GL_OUT_OF_MEMORY);
            return 1;
        }
        current_ctx->user_fbo = a[1];
        glBindFramebuffer(GL_FRAMEBUFFER, item->real);
        current_ctx->actual_fbo = item->real;
        return 1;
    }
    case OP_BindTexture: {
        if (bytes || !current_ctx)
            return 0;
        if (a[0] != GL_TEXTURE_2D && a[0] != GL_TEXTURE_CUBE_MAP) {
            glBindTexture(a[0], 0);
            return 1;
        }
        if (!a[1]) {
            glBindTexture(a[0], 0);
            return 1;
        }
        struct w_group *g = find_group(current_ctx->group);
        if (!g)
            return 0;
        struct w_object *item = objects_bind(&g->textures, a[1],
                                             &next_real_texture, 0x20000000u);
        if (!item) {
            worker_force_error(GL_OUT_OF_MEMORY);
            return 1;
        }
        glBindTexture(a[0], item->real);
        return 1;
    }
    case OP_BindRenderbuffer: {
        if (bytes || !current_ctx)
            return 0;
        if (a[0] != GL_RENDERBUFFER) {
            glBindRenderbuffer(a[0], 0);
            return 1;
        }
        if (!a[1]) {
            glBindRenderbuffer(GL_RENDERBUFFER, 0);
            return 1;
        }
        struct w_group *g = find_group(current_ctx->group);
        if (!g)
            return 0;
        struct w_object *item = objects_bind(&g->renderbuffers, a[1],
                                             &next_real_renderbuffer, 0x30000000u);
        if (!item) {
            worker_force_error(GL_OUT_OF_MEMORY);
            return 1;
        }
        glBindRenderbuffer(GL_RENDERBUFFER, item->real);
        return 1;
    }
    case OP_GenTextures: {
        if (bytes || a[0] > GL_VECTOR || !current_ctx)
            return 0;
        struct w_group *g = find_group(current_ctx->group);
        if (!g || !objects_gen(&g->textures, a[0], (unsigned *)channel->reply))
            return 0;
        channel->length = a[0] * 4;
        return 1;
    }
    case OP_GenRenderbuffers: {
        if (bytes || a[0] > GL_VECTOR || !current_ctx)
            return 0;
        struct w_group *g = find_group(current_ctx->group);
        if (!g || !objects_gen(&g->renderbuffers, a[0], (unsigned *)channel->reply))
            return 0;
        channel->length = a[0] * 4;
        return 1;
    }
    case OP_GenFramebuffers: {
        if (bytes || a[0] > GL_VECTOR || !current_ctx)
            return 0;
        if (!objects_gen(&current_ctx->framebuffers, a[0], (unsigned *)channel->reply))
            return 0;
        channel->length = a[0] * 4;
        return 1;
    }
    case OP_DeleteFramebuffers:
        if (bytes != 4 * a[0])
            return 0;
        return delete_app_framebuffers(current_ctx, a[0], data);
    case OP_DeleteTextures:
        if (bytes != 4 * a[0])
            return 0;
        return delete_app_textures(current_ctx, a[0], data);
    case OP_DeleteRenderbuffers:
        if (bytes != 4 * a[0])
            return 0;
        return delete_app_renderbuffers(current_ctx, a[0], data);
    case OP_GenBuffers:
        if (a[0] > GL_VECTOR || bytes)
            return 0;
        if (!worker_gen_buffers(a[0], (unsigned *)channel->reply))
            return 0;
        channel->length = a[0] * 4;
        return 1;
    case OP_DeleteBuffers:
        if (a[0] > GL_VECTOR || bytes != 4 * a[0])
            return 0;
        if (!forget_buffers(a[0], data))
            return 0;
        return 1;
    case OP_BindBuffer: {
        if (bytes || !current_ctx)
            return 0;
        if (!worker_bind_buffer(current_ctx, a[0], a[1]))
            return 0;
        return 1;
    }
    case OP_IsBuffer:
        channel->result = worker_is_buffer(a[0]);
        return 1;
    case OP_IsFramebuffer: {
        struct w_object *item = current_ctx ?
            objects_find_live(&current_ctx->framebuffers, a[0]) : NULL;
        channel->result = item && item->created;
        return 1;
    }
    case OP_IsRenderbuffer: {
        struct w_group *g = current_ctx ? find_group(current_ctx->group) : NULL;
        struct w_object *item = g ? objects_find_live(&g->renderbuffers, a[0]) : NULL;
        channel->result = item && item->created;
        return 1;
    }
    case OP_IsTexture: {
        struct w_group *g = current_ctx ? find_group(current_ctx->group) : NULL;
        struct w_object *item = g ? objects_find_live(&g->textures, a[0]) : NULL;
        channel->result = item && item->created;
        return 1;
    }
    case OP_CheckFramebufferStatus: {
        if (bytes || !current_ctx || !prepare_target(current_ctx, 0))
            return 0;
        channel->result = worker_check_framebuffer_status(current_ctx, a[0]);
        return 1;
    }
    case OP_FramebufferTexture2D: {
        if (bytes || !current_ctx || !prepare_target(current_ctx, 0))
            return 0;
        if (!worker_framebuffer_texture2d(current_ctx, a[0], a[1], a[2], a[3], (int)a[4]))
            return 0;
        return 1;
    }
    case OP_FramebufferRenderbuffer: {
        if (bytes || !current_ctx || !prepare_target(current_ctx, 0))
            return 0;
        if (!worker_framebuffer_renderbuffer(current_ctx, a[0], a[1], a[2], a[3]))
            return 0;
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
    if (!prepare_target(ctx, read_op)) {
        worker_force_error(GL_OUT_OF_MEMORY);
        return 1;
    }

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
    case OP_ImageCreate: {
        if (bytes)
            return 0;
        struct w_group *g = current_ctx ? find_group(current_ctx->group) : NULL;
        struct w_object *item = g ? objects_find_live(&g->textures, a[0]) : NULL;
        GLuint real = item && item->created ? item->real : 0;
        channel->result = create_image(real, a[1], a[2]);
        return 1;
    }
    case OP_ImageDestroy:
    case OP_ImageTarget:
        return !bytes && image_call(p->op, a[0]);
    }
    switch (p->op) {
#include "gles_dispatch.h"
    case OP_Swap: {
        struct w_surface *s = find_surface(a[0]);
        if (!ctx || !s || !s->window || s->egl == EGL_NO_SURFACE || !s->gbm ||
            ctx->draw_surface != a[0] ||
            eglGetCurrentContext() != ctx->egl ||
            eglGetCurrentSurface(EGL_DRAW) != s->egl)
            return worker_failure(EGL_BAD_SURFACE);
#ifdef MOTION_CHECK
        unsigned before = clock_us();
#endif
        glFinish();
#ifdef MOTION_CHECK
        unsigned flushed = clock_us();
#endif
        if (!copy_frame_native(s->gbm, s->egl)) {
            EGLint err = eglGetError();
            return worker_failure(err == EGL_CONTEXT_LOST ? EGL_CONTEXT_LOST : EGL_BAD_SURFACE);
        }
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
        unsigned i = a[0], size = a[1], type = a[2], stride = a[4], mode = a[5];
        unsigned elem = size * gl_component(type);
        if (i >= GL_ATTRS || size < 1 || size > 4 || !elem || stride > GL_VECTOR ||
            (mode != GL_ATTRIB_DATA && bytes))
            return 0;
        if (mode == GL_ATTRIB_DATA && bytes > sizeof ctx->attrib[i].words)
            return 0;
        struct w_attrib *at = &ctx->attrib[i];
        at->size = size;
        at->type = type;
        at->normalized = a[3];
        at->stride = stride ? stride : elem;
        at->element = elem;
        at->offset = 0;
        if (mode == GL_ATTRIB_VBO) {
            struct w_group *g = find_group(ctx->group);
            struct w_buffer *b = worker_buffer_id(g, ctx->vertex_buffer);
            if (!b)
                return 0;
            at->buffer = b->id;
            at->length = 0;
            at->offset = a[6];
            glBindBuffer(GL_ARRAY_BUFFER, b->real);
            glVertexAttribPointer(i, (GLint)size, type, (GLboolean)a[3],
                                  (GLsizei)stride, (const void *)(uintptr_t)a[6]);
            worker_buffer_gc(g, 1);
            return 1;
        }
        at->buffer = 0;
        at->length = mode == GL_ATTRIB_DATA ? bytes : 0;
        if (mode == GL_ATTRIB_DATA && bytes)
            memcpy(at->words, data, bytes);
        glBindBuffer(GL_ARRAY_BUFFER, 0);
        glVertexAttribPointer(i, (GLint)size, type, (GLboolean)a[3], (GLsizei)stride,
                              mode == GL_ATTRIB_DATA ? (const void *)at->words : NULL);
        restore_raw_array_binding(ctx);
        worker_buffer_gc(find_group(ctx->group), 1);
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
            struct w_buffer *b = worker_buffer_id(g, ctx->index_buffer);
            if (!b || !b->data || a[3] > b->size || (uint64_t)a[1] * comp > b->size - a[3])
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
        struct w_buffer *b = worker_buffer_id(find_group(ctx->group), id);
        if (id && b && !worker_buffer_store(b, a[1], bytes ? data : NULL))
            return 0;
        return 1;
    }
    case OP_BufferSubData: {
        if (a[2] != bytes || a[1] > GL_BATCH)
            return 0;
        glBufferSubData(a[0], a[1], a[2], data);
        unsigned id = a[0] == GL_ARRAY_BUFFER ? ctx->vertex_buffer :
                      a[0] == GL_ELEMENT_ARRAY_BUFFER ? ctx->index_buffer : 0;
        struct w_buffer *b = worker_buffer_id(find_group(ctx->group), id);
        if (b && b->data && (uint64_t)a[1] + a[2] <= b->size && a[2])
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
        if (p->op == OP_GetIntegerv) {
            struct w_group *g = find_group(ctx->group);
            if (a[0] == GL_FRAMEBUFFER_BINDING)
                result[0] = (int)ctx->user_fbo;
            else if (a[0] == GL_ARRAY_BUFFER_BINDING)
                result[0] = (int)worker_buffer_name_of(ctx->vertex_buffer);
            else if (a[0] == GL_ELEMENT_ARRAY_BUFFER_BINDING)
                result[0] = (int)worker_buffer_name_of(ctx->index_buffer);
            else if (a[0] == GL_TEXTURE_BINDING_2D || a[0] == 0x8514)
                result[0] = (int)(g ? objects_name_for_real(&g->textures,
                                                           (GLuint)result[0]) : 0);
            else if (a[0] == GL_RENDERBUFFER_BINDING)
                result[0] = (int)(g ? objects_name_for_real(&g->renderbuffers,
                                                           (GLuint)result[0]) : 0);
        }
        return 1;
    }
    case OP_GetBooleanv:
        if (bytes || !a[1] || a[1] > GL_VECTOR)
            return 0;
        glGetBooleanv(a[0], (GLboolean *)channel->reply);
        if (a[0] == GL_FRAMEBUFFER_BINDING)
            ((GLboolean *)channel->reply)[0] = ctx->user_fbo != 0;
        else if (a[0] == GL_ARRAY_BUFFER_BINDING)
            ((GLboolean *)channel->reply)[0] = worker_buffer_name_of(ctx->vertex_buffer) != 0;
        else if (a[0] == GL_ELEMENT_ARRAY_BUFFER_BINDING)
            ((GLboolean *)channel->reply)[0] = worker_buffer_name_of(ctx->index_buffer) != 0;
        else if (a[0] == GL_TEXTURE_BINDING_2D || a[0] == 0x8514 ||
                 a[0] == GL_RENDERBUFFER_BINDING) {
            GLint raw = 0;
            glGetIntegerv(a[0], &raw);
            struct w_group *g = find_group(ctx->group);
            struct w_objects *set = a[0] == GL_RENDERBUFFER_BINDING ?
                (g ? &g->renderbuffers : NULL) : (g ? &g->textures : NULL);
            unsigned app = set ? objects_name_for_real(set, (GLuint)raw) : 0;
            ((GLboolean *)channel->reply)[0] = app != 0;
        }
        channel->length = a[1];
        return 1;
    case OP_GetFloatv:
        if (bytes || !a[1] || a[1] > GL_VECTOR)
            return 0;
        glGetFloatv(a[0], (GLfloat *)channel->reply);
        if (a[0] == GL_FRAMEBUFFER_BINDING)
            ((GLfloat *)channel->reply)[0] = (GLfloat)ctx->user_fbo;
        else if (a[0] == GL_ARRAY_BUFFER_BINDING)
            ((GLfloat *)channel->reply)[0] = (GLfloat)worker_buffer_name_of(ctx->vertex_buffer);
        else if (a[0] == GL_ELEMENT_ARRAY_BUFFER_BINDING)
            ((GLfloat *)channel->reply)[0] = (GLfloat)worker_buffer_name_of(ctx->index_buffer);
        else if (a[0] == GL_TEXTURE_BINDING_2D || a[0] == 0x8514 ||
                 a[0] == GL_RENDERBUFFER_BINDING) {
            GLint raw = 0;
            glGetIntegerv(a[0], &raw);
            struct w_group *g = find_group(ctx->group);
            struct w_objects *set = a[0] == GL_RENDERBUFFER_BINDING ?
                (g ? &g->renderbuffers : NULL) : (g ? &g->textures : NULL);
            unsigned app = set ? objects_name_for_real(set, (GLuint)raw) : 0;
            ((GLfloat *)channel->reply)[0] = (GLfloat)app;
        }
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
        if (a[1] == GL_VERTEX_ATTRIB_ARRAY_BUFFER_BINDING && a[0] < GL_ATTRS) {
            unsigned name = worker_buffer_name_of(ctx->attrib[a[0]].buffer);
            if (p->op == OP_GetVertexAttribfv)
                ((GLfloat *)channel->reply)[0] = (GLfloat)name;
            else
                ((GLint *)channel->reply)[0] = (GLint)name;
        }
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
        if (a[0] != GL_FRAMEBUFFER) {
            worker_force_error(GL_INVALID_ENUM);
            channel->length = 0;
            return 1;
        }
        if (!ctx->user_fbo) {
            worker_force_error(GL_INVALID_OPERATION);
            channel->length = 0;
            return 1;
        }
        glGetFramebufferAttachmentParameteriv(a[0], a[1], a[2], (GLint *)channel->reply);
        if (a[2] == 0x8cd1) {
            GLint *value = (GLint *)channel->reply;
            if (*value) {
                struct w_group *g = find_group(ctx->group);
                GLuint real = (GLuint)*value;
                unsigned app = g ? objects_name_for_real(&g->textures, real) : 0;
                if (!app && g)
                    app = objects_name_for_real(&g->renderbuffers, real);
                *value = (GLint)app;
            }
        }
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

static int select_batch_context(unsigned token, unsigned draw, unsigned read) {
    if (!token) {
        if (current_ctx || eglGetCurrentContext() != EGL_NO_CONTEXT)
            eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        current_ctx = NULL;
        return 1;
    }
    struct w_context *c = find_context(token);
    struct w_surface *d = find_surface(draw);
    struct w_surface *r = find_surface(read);
    if (!c || !d || !r)
        return 0;
    c->draw_surface = draw;
    c->read_surface = read;
    if (current_ctx != c || eglGetCurrentContext() != c->egl ||
        eglGetCurrentSurface(EGL_DRAW) != context_egl_surface(c, 0) ||
        eglGetCurrentSurface(EGL_READ) != context_egl_surface(c, 1)) {
        if (!egl_activate(c))
            return 0;
        current_ctx = c;
    }
    return 1;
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
        if (!select_batch_context(channel->context, channel->draw, channel->read)) {
            gles_log("rejected=context bytes=0");
            return 6;
        }
        channel->result = channel->length = channel->failure = 0;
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
