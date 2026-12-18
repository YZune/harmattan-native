/* ARMv7 GLES2 entry points for the PR1.3 compositor. Record state until
 * the next reply, flush or swap. Copy client memory while it is valid. */
#define _GNU_SOURCE
#include <GLES2/gl2.h>
#include <dlfcn.h>
#ifdef FAJITA_APP_GL
#include <sys/un.h>
#endif
#include "gles_channel.h"
#include "gles_ops.h"
#include "texture_rows.h"
#include "egl_client.h"
#ifdef FAJITA_APP_GL
void gles_close(void);
#endif

extern void pixmap_unit(unsigned);
extern void pixmap_bind(unsigned, unsigned);
extern void pixmap_deleted(unsigned, const unsigned *);
extern void pixmap_replace(unsigned);
extern int unbinding_pixmap(void);
extern int retain_window_image(void);
extern void prepare_pixmaps(void);

static unsigned used;

/* Per-EGL-context client state. Vertex attributes, buffer bindings and
 * pixel store modes belong to a context, never to the process. */
struct client_attrib {
    unsigned enabled, buffer, size, type, normalized, stride;
    const void *pointer;
};
struct client_context {
    int live;
    unsigned token, group;
    unsigned vertex_buffer, index_buffer, pack, unpack;
    struct client_attrib attrib[GL_ATTRS];
};
struct buffer_shadow {
    unsigned id, size;
    unsigned char *data;
};
struct client_group {
    int live, refs;
    unsigned id;
    struct buffer_shadow *buffers;
    unsigned count;
};
static struct client_context contexts[GL_CONTEXTS];
static struct client_group groups[GL_GROUPS];
static struct client_context *active_context;
static unsigned char *string_cache[5];
static void clear_caches(void);

static void invalid(unsigned op) __attribute__((noreturn));
static void invalid(unsigned op) {
    fprintf(stderr, "EGL invalid=%u\n", op);
    _exit(71);
}

static unsigned submit(void) {
    unsigned received;
    if (!channel_write(used) || !channel_read(gl_xfer_fd, &received, 5000) || received != used ||
        channel->length > GL_BYTES) {
        fprintf(stderr, "EGL disconnected=%u\n", used);
        _exit(72);
    }
    used = 0;
    return channel->result;
}

static struct gl_packet *record(unsigned op, unsigned bytes) {
    unsigned size = gl_record_size(bytes);
    if (!size || !channel)
        invalid(op);
    if (size > GL_BATCH - used)
        submit();
    struct gl_packet *p = (struct gl_packet *)(channel->batch + used);
    *p = (struct gl_packet){.op = op, .bytes = bytes};
    used += size;
    return p;
}

static struct client_group *group_of(unsigned id) {
    for (unsigned i = 0; i < GL_GROUPS; ++i)
        if (groups[i].live && groups[i].id == id)
            return &groups[i];
    return NULL;
}

static struct client_group *new_group(unsigned id) {
    struct client_group *g = group_of(id);
    if (g)
        return g;
    for (unsigned i = 0; i < GL_GROUPS; ++i)
        if (!groups[i].live) {
            memset(&groups[i], 0, sizeof groups[i]);
            groups[i].live = 1;
            groups[i].id = id;
            return &groups[i];
        }
    return NULL;
}

static void free_group(struct client_group *g) {
    if (!g)
        return;
    for (unsigned i = 0; i < g->count; ++i)
        free(g->buffers[i].data);
    free(g->buffers);
    memset(g, 0, sizeof *g);
}

static struct client_context *state_of(unsigned token) {
    for (unsigned i = 0; i < GL_CONTEXTS; ++i)
        if (contexts[i].live && contexts[i].token == token)
            return &contexts[i];
    return NULL;
}

static struct buffer_shadow *buffer_of(struct client_group *g, unsigned id) {
    if (!g || !id)
        return NULL;
    for (unsigned i = 0; i < g->count; ++i)
        if (g->buffers[i].id == id)
            return &g->buffers[i];
    return NULL;
}

static struct buffer_shadow *buffer_write(struct client_group *g, unsigned id,
                                          unsigned size, const void *data) {
    if (!g || !id)
        return NULL;
    struct buffer_shadow *b = buffer_of(g, id);
    if (!b) {
        struct buffer_shadow *next = realloc(g->buffers, (g->count + 1) * sizeof *next);
        if (!next)
            return NULL;
        g->buffers = next;
        b = &g->buffers[g->count++];
        memset(b, 0, sizeof *b);
        b->id = id;
    }
    unsigned char *copy = NULL;
    if (size) {
        copy = malloc(size);
        if (!copy)
            return NULL;
        if (data)
            memcpy(copy, data, size);
        else
            memset(copy, 0, size);
    }
    free(b->data);
    b->data = copy;
    b->size = size;
    return b;
}

static void forget_buffer(struct client_group *g, unsigned id) {
    if (!g || !id)
        return;
    for (unsigned i = 0; i < g->count; ++i)
        if (g->buffers[i].id == id) {
            free(g->buffers[i].data);
            g->buffers[i] = g->buffers[--g->count];
            return;
        }
}

static void reset_client(void) {
    for (unsigned i = 0; i < GL_CONTEXTS; ++i)
        memset(&contexts[i], 0, sizeof contexts[i]);
    for (unsigned i = 0; i < GL_GROUPS; ++i) {
        if (groups[i].live)
            free_group(&groups[i]);
        memset(&groups[i], 0, sizeof groups[i]);
    }
    active_context = NULL;
    used = 0;
}

int gles_egl_create_context(unsigned share, unsigned *token, unsigned *group) {
    if (!channel || !token || !group)
        return 0;
    record(OP_CreateContext, 0)->arg[0] = share;
    unsigned ctx = submit();
    if (!ctx || channel->length != 4)
        return 0;
    unsigned gid = 0;
    memcpy(&gid, channel->reply, 4);
    struct client_group *g = new_group(gid);
    if (!g)
        return 0;
    struct client_context *slot = NULL;
    for (unsigned i = 0; i < GL_CONTEXTS; ++i)
        if (!contexts[i].live) {
            slot = &contexts[i];
            break;
        }
    if (!slot) {
        /* The worker context exists already. Destroy it so no orphan stays. */
        record(OP_DestroyContext, 0)->arg[0] = ctx;
        submit();
        return 0;
    }
    memset(slot, 0, sizeof *slot);
    slot->live = 1;
    slot->token = ctx;
    slot->group = gid;
    slot->pack = slot->unpack = 4;
    g->refs++;
    *token = ctx;
    *group = gid;
    return 1;
}

void gles_egl_destroy_context(unsigned token) {
    if (!channel || !token)
        return;
    struct client_context *c = state_of(token);
    if (!c)
        return;
    if (active_context == c)
        active_context = NULL;
    struct client_group *g = group_of(c->group);
    c->live = 0;
    if (g && --g->refs == 0)
        free_group(g);
    record(OP_DestroyContext, 0)->arg[0] = token;
    submit();
}

int gles_egl_create_surface(unsigned width, unsigned height, unsigned window, unsigned *token) {
    if (!channel || !token || !width || !height)
        return 0;
    unsigned *a = record(OP_CreateSurface, 0)->arg;
    a[0] = width;
    a[1] = height;
    a[2] = window;
    unsigned id = submit();
    if (!id)
        return 0;
    *token = id;
    return 1;
}

void gles_egl_destroy_surface(unsigned token) {
    if (!channel || !token)
        return;
    record(OP_DestroySurface, 0)->arg[0] = token;
    submit();
}

int gles_egl_make_current(unsigned context, unsigned draw, unsigned read) {
    if (!channel)
        return 0;
    if (context) {
        struct client_context *c = state_of(context);
        if (!c) {
            invalid(OP_MakeCurrent);
        }
        unsigned *a = record(OP_MakeCurrent, 0)->arg;
        a[0] = context;
        a[1] = draw;
        a[2] = read;
        if (submit() != 1)
            invalid(OP_MakeCurrent);
        active_context = c;
    } else {
        unsigned *a = record(OP_MakeCurrent, 0)->arg;
        a[0] = 0;
        a[1] = 0;
        a[2] = 0;
        if (submit() != 1)
            invalid(OP_MakeCurrent);
        active_context = NULL;
    }
    return 1;
}

void gles_egl_release_thread(void) {
    if (!channel)
        return;
    unsigned *a = record(OP_MakeCurrent, 0)->arg;
    a[0] = a[1] = a[2] = 0;
    if (submit() != 1)
        invalid(OP_MakeCurrent);
    active_context = NULL;
}

void gles_egl_terminate(int close_channel) {
    if (channel) {
        record(OP_Terminate, 0);
        submit();
    }
    reset_client();
    clear_caches();
#ifdef FAJITA_APP_GL
    if (close_channel && channel)
        gles_close();
#else
    (void)close_channel;
#endif
}

/* Pass integer slots, never EGL handles, across the 32/64-bit boundary. */
unsigned texture_image_create(unsigned texture, unsigned level, unsigned preserve) {
    unsigned *args = record(OP_ImageCreate, 0)->arg;
    args[0] = texture;
    args[1] = level;
    args[2] = preserve;
    return submit();
}

void texture_image_destroy(unsigned slot) {
    record(OP_ImageDestroy, 0)->arg[0] = slot;
}

void texture_image_target(unsigned slot) {
    record(OP_ImageTarget, 0)->arg[0] = slot;
}

static struct gl_packet *send_data(unsigned op, unsigned bytes, const void *data) {
    struct gl_packet *p = record(op, bytes);
    if (bytes) {
        if (!data)
            invalid(op);
        memcpy(p + 1, data, bytes);
    }
    return p;
}

static void get_reply(unsigned op, void *data, unsigned bytes) {
    submit();
    if (bytes != channel->length || (bytes && !data))
        invalid(op);
    if (bytes)
        memcpy(data, channel->reply, bytes);
}

static void send_ids(unsigned op, unsigned count, const unsigned *ids) {
    if (count > GL_VECTOR)
        invalid(op);
    send_data(op, count * 4, ids)->arg[0] = count;
}

static void receive_ids(unsigned op, unsigned count, unsigned *ids) {
    if (count > GL_VECTOR)
        invalid(op);
    record(op, 0)->arg[0] = count;
    get_reply(op, ids, count * 4);
}

#ifdef MOTION_CHECK
#include "motion_quad.h"
static struct motion_quad quad;
#endif
static void send_vector(unsigned op, unsigned loc, unsigned count, unsigned size,
                        unsigned transpose, const void *values) {
    if (count > GL_VECTOR)
        invalid(op);
#ifdef MOTION_CHECK
    if (values && op == OP_UniformMatrix4fv && count == 1)
        motion_matrix(&quad, values);
#endif
    unsigned *a = send_data(op, count * size * 4, values)->arg;
    a[0] = loc;
    a[1] = count;
    a[2] = transpose;
}

static void remember_buffer(unsigned target, unsigned id) {
    if (!active_context)
        return;
    if (target == GL_ARRAY_BUFFER)
        active_context->vertex_buffer = id;
    if (target == GL_ELEMENT_ARRAY_BUFFER)
        active_context->index_buffer = id;
}

static void deleted_buffers(int count, const unsigned *ids) {
    struct client_context *active = active_context;
    unsigned gid = active ? active->group : 0;
    struct client_group *g = group_of(gid);
    for (int i = 0; i < count; ++i) {
        unsigned id = ids[i];
        if (!id)
            continue;
        for (unsigned j = 0; j < GL_CONTEXTS; ++j) {
            struct client_context *c = &contexts[j];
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
        if (g)
            forget_buffer(g, id);
    }
}

static void enable_array(unsigned index, int enabled) {
    if (index >= GL_ATTRS || !active_context)
        invalid(OP_EnableVertexAttribArray);
    active_context->attrib[index].enabled = enabled;
}

static void pixel_store(unsigned name, unsigned alignment) {
    if (!active_context)
        return;
    if (name == GL_UNPACK_ALIGNMENT)
        active_context->unpack = alignment;
    if (name == GL_PACK_ALIGNMENT)
        active_context->pack = alignment;
}

/* PR1.3 also calls glEnable(GL_TEXTURE_2D), a fixed-function switch
 * absent in GLES2. In ES2 the original fragment shader samples the texture.
 * Only the verified MCompositeWindowGroup::init call at +0x70 binds its
 * framebuffer with the renderbuffer target. Keep all other errors visible. */
static unsigned framebuffer_target(unsigned target, const void *caller) {
    if (target == GL_RENDERBUFFER) {
        const char *init = dlsym(RTLD_DEFAULT, "_ZN21MCompositeWindowGroup4initEv");
        if (init && caller == init + 0x74)
            return GL_FRAMEBUFFER;
    }
    return target;
}

/* Locations are fixed for the lifetime of the linked executable in a
 * share group. Include the group in the key so independent share groups
 * that reuse object names never share cached answers. */
struct shader_location {
    unsigned group, program, op;
    int value;
    char name[48];
};
static struct shader_location locations[128];
static void forget_locations(unsigned program) {
    unsigned gid = active_context ? active_context->group : 0;
    for (unsigned i = 0; i < sizeof locations / sizeof locations[0]; ++i)
        if (locations[i].group == gid && locations[i].program == program)
            locations[i].op = 0;
}

static void clear_caches(void) {
    for (unsigned i = 0; i < sizeof string_cache / sizeof *string_cache; ++i) {
        free(string_cache[i]);
        string_cache[i] = NULL;
    }
    memset(locations, 0, sizeof locations);
}

#include "gles_client.h"

static int pname_int_count(unsigned key) {
    int count = 1;
    switch (key) {
    case GL_VIEWPORT: case GL_SCISSOR_BOX: case GL_COLOR_WRITEMASK:
    case GL_COLOR_CLEAR_VALUE: case GL_BLEND_COLOR: count = 4; break;
    case GL_MAX_VIEWPORT_DIMS: case GL_ALIASED_POINT_SIZE_RANGE:
    case GL_ALIASED_LINE_WIDTH_RANGE: case GL_DEPTH_RANGE: count = 2; break;
    case GL_COMPRESSED_TEXTURE_FORMATS: {
        int n = 0;
        glGetIntegerv(GL_NUM_COMPRESSED_TEXTURE_FORMATS, &n);
        return n >= 0 && n <= GL_VECTOR ? n : 1;
    }
    case GL_SHADER_BINARY_FORMATS: {
        int n = 0;
        glGetIntegerv(GL_NUM_SHADER_BINARY_FORMATS, &n);
        return n >= 0 && n <= GL_VECTOR ? n : 1;
    }
    }
    return count;
}

static unsigned get_reply_blob(unsigned op, void *out, unsigned max) {
    submit();
    if (channel->length > max)
        invalid(op);
    if (channel->length && out)
        memcpy(out, channel->reply, channel->length);
    return channel->length;
}

void glGetBooleanv(unsigned key, GLboolean *v) {
    if (!v)
        invalid(OP_GetBooleanv);
    unsigned count = pname_int_count(key);
    unsigned *a = record(OP_GetBooleanv, 0)->arg;
    a[0] = key;
    a[1] = count;
    get_reply(OP_GetBooleanv, v, count);
}

void glGetFloatv(unsigned key, GLfloat *v) {
    if (!v)
        invalid(OP_GetFloatv);
    unsigned count = pname_int_count(key);
    unsigned *a = record(OP_GetFloatv, 0)->arg;
    a[0] = key;
    a[1] = count;
    get_reply(OP_GetFloatv, v, count * 4);
}

void glGetUniformfv(unsigned program, int location, GLfloat *v) {
    if (!v)
        invalid(OP_GetUniformfv);
    unsigned *a = record(OP_GetUniformfv, 0)->arg;
    a[0] = program;
    a[1] = location;
    get_reply_blob(OP_GetUniformfv, v, GL_VECTOR * 4);
}

void glGetUniformiv(unsigned program, int location, GLint *v) {
    if (!v)
        invalid(OP_GetUniformiv);
    unsigned *a = record(OP_GetUniformiv, 0)->arg;
    a[0] = program;
    a[1] = location;
    get_reply_blob(OP_GetUniformiv, v, GL_VECTOR * 4);
}

void glGetVertexAttribfv(unsigned index, unsigned pname, GLfloat *v) {
    if (!v)
        invalid(OP_GetVertexAttribfv);
    unsigned count = pname == GL_CURRENT_VERTEX_ATTRIB ? 4 : 1;
    unsigned *a = record(OP_GetVertexAttribfv, 0)->arg;
    a[0] = index;
    a[1] = pname;
    a[2] = count;
    get_reply(OP_GetVertexAttribfv, v, count * 4);
}

void glGetVertexAttribiv(unsigned index, unsigned pname, GLint *v) {
    if (!v)
        invalid(OP_GetVertexAttribiv);
    unsigned count = pname == GL_CURRENT_VERTEX_ATTRIB ? 4 : 1;
    unsigned *a = record(OP_GetVertexAttribiv, 0)->arg;
    a[0] = index;
    a[1] = pname;
    a[2] = count;
    get_reply(OP_GetVertexAttribiv, v, count * 4);
}

void glGetVertexAttribPointerv(unsigned index, unsigned pname, void **pointer) {
    if (index >= GL_ATTRS || pname != GL_VERTEX_ATTRIB_ARRAY_POINTER || !pointer || !active_context)
        invalid(OP_VertexAttribPointer);
    *pointer = (void *)active_context->attrib[index].pointer;
}

void glGetTexParameterfv(unsigned target, unsigned pname, GLfloat *params) {
    if (!params)
        invalid(OP_GetTexParameterfv);
    unsigned *a = record(OP_GetTexParameterfv, 0)->arg;
    a[0] = target;
    a[1] = pname;
    get_reply(OP_GetTexParameterfv, params, 4);
}

void glGetTexParameteriv(unsigned target, unsigned pname, GLint *params) {
    if (!params)
        invalid(OP_GetTexParameteriv);
    unsigned *a = record(OP_GetTexParameteriv, 0)->arg;
    a[0] = target;
    a[1] = pname;
    get_reply(OP_GetTexParameteriv, params, 4);
}

void glGetFramebufferAttachmentParameteriv(unsigned target, unsigned attachment, unsigned pname,
                                           GLint *params) {
    if (!params)
        invalid(OP_GetFramebufferAttachmentParameteriv);
    unsigned *a = record(OP_GetFramebufferAttachmentParameteriv, 0)->arg;
    a[0] = target;
    a[1] = attachment;
    a[2] = pname;
    get_reply(OP_GetFramebufferAttachmentParameteriv, params, 4);
}

void glTexParameterfv(unsigned target, unsigned pname, const GLfloat *params) {
    if (!params)
        invalid(OP_TexParameterfv);
    unsigned *a = record(OP_TexParameterfv, 0)->arg;
    a[0] = target;
    a[1] = pname;
    a[2] = gl_word(params[0]);
}

void glTexParameteriv(unsigned target, unsigned pname, const GLint *params) {
    if (!params)
        invalid(OP_TexParameteriv);
    unsigned *a = record(OP_TexParameteriv, 0)->arg;
    a[0] = target;
    a[1] = pname;
    a[2] = (unsigned)params[0];
}

static void active_info(unsigned op, unsigned program, unsigned index, int bufsize,
                        int *length, int *size, unsigned *type, char *name) {
    if (bufsize < 0 || bufsize > 4096 || (bufsize && !name))
        invalid(op);
    unsigned *a = record(op, 0)->arg;
    a[0] = program;
    a[1] = index;
    a[2] = (unsigned)bufsize;
    submit();
    if (channel->length < 13 || channel->length > 12 + 4096)
        invalid(op);
    int len = 0, sz = 0;
    unsigned ty = 0;
    memcpy(&len, channel->reply, 4);
    memcpy(&sz, channel->reply + 4, 4);
    memcpy(&ty, channel->reply + 8, 4);
    if (len < 0 || len >= 4096 || channel->length != (unsigned)(12 + len + 1))
        invalid(op);
    if (length)
        *length = len;
    if (size)
        *size = sz;
    if (type)
        *type = ty;
    if (bufsize) {
        unsigned take = (unsigned)len < (unsigned)(bufsize - 1) ? (unsigned)len : (unsigned)(bufsize - 1);
        memcpy(name, channel->reply + 12, take);
        name[take] = 0;
    }
}

void glGetActiveUniform(unsigned program, unsigned index, int bufsize, int *length,
                        int *size, unsigned *type, char *name) {
    active_info(OP_GetActiveUniform, program, index, bufsize, length, size, type, name);
}

void glGetActiveAttrib(unsigned program, unsigned index, int bufsize, int *length,
                       int *size, unsigned *type, char *name) {
    active_info(OP_GetActiveAttrib, program, index, bufsize, length, size, type, name);
}

void glGetAttachedShaders(unsigned program, int maxcount, int *count, unsigned *shaders) {
    if (maxcount < 0 || maxcount > GL_VECTOR || (maxcount && !shaders))
        invalid(OP_GetAttachedShaders);
    unsigned *a = record(OP_GetAttachedShaders, 0)->arg;
    a[0] = program;
    a[1] = (unsigned)maxcount;
    submit();
    if (channel->length > (unsigned)maxcount * 4 || channel->length % 4)
        invalid(OP_GetAttachedShaders);
    if (count)
        *count = (int)(channel->length / 4);
    if (channel->length)
        memcpy(shaders, channel->reply, channel->length);
}

void glGetShaderPrecisionFormat(unsigned shadertype, unsigned precisiontype,
                                GLint *range, GLint *precision) {
    unsigned *a = record(OP_GetShaderPrecisionFormat, 0)->arg;
    a[0] = shadertype;
    a[1] = precisiontype;
    submit();
    if (channel->length != 12)
        invalid(OP_GetShaderPrecisionFormat);
    int values[3];
    memcpy(values, channel->reply, sizeof values);
    if (range) {
        range[0] = values[0];
        range[1] = values[1];
    }
    if (precision)
        *precision = values[2];
}

void glCompressedTexSubImage2D(unsigned target, int level, int xoffset, int yoffset,
                               int width, int height, unsigned format, int imageSize,
                               const void *data) {
    if (imageSize < 0 || (imageSize && !data))
        invalid(OP_CompressedTexSubImage2D);
    unsigned *a = send_data(OP_CompressedTexSubImage2D, (unsigned)imageSize, data)->arg;
    a[0] = target;
    a[1] = level;
    a[2] = xoffset;
    a[3] = yoffset;
    a[4] = width;
    a[5] = height;
    a[6] = format;
    a[7] = (unsigned)imageSize;
}

void glShaderBinary(int n, const unsigned *shaders, unsigned binaryformat,
                    const void *binary, int length) {
    if (n < 0 || n > GL_VECTOR || length < 0 || !binary || (n && !shaders))
        invalid(OP_ShaderBinary);
    unsigned bytes = (unsigned)n * 4 + (unsigned)length;
    struct gl_packet *p = record(OP_ShaderBinary, bytes);
    if (bytes > GL_BATCH - sizeof *p)
        invalid(OP_ShaderBinary);
    p->arg[0] = n;
    p->arg[1] = binaryformat;
    p->arg[2] = length;
    memcpy(p + 1, shaders, n * 4);
    memcpy((char *)(p + 1) + n * 4, binary, length);
}

void glVertexAttribPointer(unsigned i, int size, unsigned type, GLboolean normalized,
                           int stride, const void *pointer) {
    if (i >= GL_ATTRS || size < 1 || size > 4 || !gl_component(type) ||
        stride < 0 || stride > GL_VECTOR || !active_context)
        invalid(OP_VertexAttribPointer);
    struct client_attrib *a = &active_context->attrib[i];
    a->buffer = active_context->vertex_buffer;
    a->size = size;
    a->type = type;
    a->normalized = normalized;
    a->stride = stride;
    a->pointer = pointer;
}

static void vertices(unsigned count) {
    prepare_pixmaps();
    if (!active_context)
        return;
    if (!count)
        return;
    for (unsigned i = 0; i < GL_ATTRS; ++i) {
        struct client_attrib *a = &active_context->attrib[i];
        if (!a->enabled)
            continue;
        unsigned size = a->size * gl_component(a->type);
        unsigned step = a->stride ? a->stride : size;
        uint64_t length = a->buffer ? 0 : (uint64_t)(count - 1) * step + size;
        if (!size || length > GL_VECTOR * 4)
            invalid(OP_VertexAttribPointer);
        struct gl_packet *p = send_data(OP_VertexAttribPointer, (unsigned)length, a->pointer);
#ifdef MOTION_CHECK
        if (!i && count == 4 && a->type == GL_FLOAT && a->size == 2 &&
            length == 8*sizeof(float))
            motion_vertices(&quad, p + 1);
#endif
        unsigned *arg = p->arg;
        arg[0] = i;
        arg[1] = a->size;
        arg[2] = a->type;
        arg[3] = a->normalized;
        arg[4] = a->stride;
        arg[5] = a->buffer;
        arg[6] = arg[5] ? (uintptr_t)a->pointer : 0;
    }
}

void glDrawArrays(unsigned mode, int first, int count) {
    if (!count)
        return;
    if (first < 0 || count < 0 || (unsigned)first > GL_VECTOR || (unsigned)count > GL_VECTOR)
        invalid(OP_DrawArrays);
    vertices((unsigned)first + (unsigned)count);
    unsigned *a = record(OP_DrawArrays, 0)->arg;
    a[0] = mode;
    a[1] = first;
    a[2] = count;
}

void glDrawElements(unsigned mode, int count, unsigned type, const void *ptr) {
    if (!count)
        return;
    if (count < 0 || (unsigned)count > GL_VECTOR ||
        (type != GL_UNSIGNED_BYTE && type != GL_UNSIGNED_SHORT) || !active_context)
        invalid(OP_DrawElements);
    unsigned comp = gl_component(type);
    if (!comp)
        invalid(OP_DrawElements);
    struct gl_packet *p;
    if (!active_context->index_buffer) {
        if (!ptr)
            invalid(OP_DrawElements);
        unsigned required = 0;
        for (int i = 0; i < count; ++i) {
            unsigned idx = type == GL_UNSIGNED_SHORT ? ((const uint16_t *)ptr)[i] :
                                                       ((const uint8_t *)ptr)[i];
            if (idx >= required)
                required = idx + 1;
        }
        if (required > GL_VECTOR)
            invalid(OP_DrawElements);
        vertices(required);
        p = send_data(OP_DrawElements, (unsigned)count * comp, ptr);
        p->arg[4] = required;
    } else {
        struct client_group *g = group_of(active_context->group);
        struct buffer_shadow *b = buffer_of(g, active_context->index_buffer);
        uintptr_t offset = (uintptr_t)ptr;
        uint64_t bytes = (uint64_t)(unsigned)count * comp;
        if (!b || !comp || offset > b->size || bytes > b->size - offset)
            invalid(OP_DrawElements);
        unsigned required = 0;
        const unsigned char *data = b->data + offset;
        for (int i = 0; i < count; ++i) {
            unsigned idx = type == GL_UNSIGNED_SHORT ? ((const uint16_t *)data)[i] :
                                                       ((const uint8_t *)data)[i];
            if (idx >= required)
                required = idx + 1;
        }
        if (!required || required > GL_VECTOR)
            invalid(OP_DrawElements);
        vertices(required);
        p = send_data(OP_DrawElements, 0, NULL);
        p->arg[3] = (unsigned)offset;
        p->arg[4] = required;
    }
    p->arg[0] = mode;
    p->arg[1] = (unsigned)count;
    p->arg[2] = type;
}

void glBufferData(unsigned target, GLsizeiptr n, const void *data, unsigned usage) {
    if (n < 0)
        invalid(OP_BufferData);
    unsigned bytes = data ? (unsigned)n : 0;
    unsigned *a = send_data(OP_BufferData, bytes, data)->arg;
    a[0] = target;
    a[1] = (unsigned)n;
    a[2] = usage;
    if (active_context && (target == GL_ARRAY_BUFFER || target == GL_ELEMENT_ARRAY_BUFFER)) {
        unsigned id = target == GL_ARRAY_BUFFER ? active_context->vertex_buffer :
                                                  active_context->index_buffer;
        if (id && !buffer_write(group_of(active_context->group), id, (unsigned)n, data))
            invalid(OP_BufferData);
    }
}

void glBufferSubData(unsigned target, GLintptr offset, GLsizeiptr n, const void *data) {
    if (n < 0 || offset < 0 || (n && !data))
        invalid(OP_BufferSubData);
    unsigned *a = send_data(OP_BufferSubData, (unsigned)n, data)->arg;
    a[0] = target;
    a[1] = (unsigned)offset;
    a[2] = (unsigned)n;
    if (active_context && (target == GL_ARRAY_BUFFER || target == GL_ELEMENT_ARRAY_BUFFER)) {
        unsigned id = target == GL_ARRAY_BUFFER ? active_context->vertex_buffer :
                                                  active_context->index_buffer;
        struct buffer_shadow *b = buffer_of(group_of(active_context->group), id);
        if (b && (uint64_t)(unsigned)offset + (uint64_t)(unsigned)n <= b->size && n)
            memcpy(b->data + offset, data, (size_t)n);
    }
}

void glShaderSource(unsigned shader, int n, const char *const *strings, const int *lengths) {
    if ((unsigned)n > 512)
        invalid(OP_ShaderSource);
    char source[GL_VECTOR];
    unsigned size = 0;
    for (int i = 0; i < n; ++i) {
        unsigned len = lengths && lengths[i] >= 0 ? (unsigned)lengths[i] : strlen(strings[i]);
        if (len >= sizeof source - size)
            invalid(OP_ShaderSource);
        memcpy(source + size, strings[i], len);
        size += len;
    }
    source[size] = 0;
    /* The PVR compiler accepted a function and uniform both called
     * wave. Keep the uniform ABI and rename just the two function tokens. */
    if (getenv("FAJITA_MPI") && strstr(source, "void wave(void)") && strstr(source, "waveHeigth"))
        for (char *p = source; (p = strstr(p, "wave(")); p += 5)
            *p = 'W';
    send_data(OP_ShaderSource, size + 1, source)->arg[0] = shader;
}

static unsigned *location(unsigned op, unsigned program, const char *name) {
    unsigned *a = send_data(op, strlen(name) + 1, name)->arg;
    a[0] = program;
    return a;
}

void glBindAttribLocation(unsigned program, unsigned index, const char *name) {
    location(OP_BindAttribLocation, program, name)[1] = index;
}

static int shader_location(unsigned op, unsigned program, const char *name) {
    unsigned gid = active_context ? active_context->group : 0;
    struct shader_location *slot = NULL;
    for (unsigned i = 0; i < sizeof locations / sizeof locations[0]; ++i) {
        struct shader_location *entry = &locations[i];
        if (entry->op == op && entry->group == gid && entry->program == program &&
            !strcmp(name, entry->name))
            return entry->value;
        if (!entry->op && !slot)
            slot = entry;
    }
    location(op, program, name);
    int value = submit();
    if (value >= 0 && slot && strlen(name) < sizeof slot->name) {
        slot->group = gid;
        slot->op = op;
        slot->program = program;
        slot->value = value;
        strcpy(slot->name, name);
    }
    return value;
}

int glGetAttribLocation(unsigned program, const char *name) {
    return shader_location(OP_GetAttribLocation, program, name);
}

int glGetUniformLocation(unsigned program, const char *name) {
    return shader_location(OP_GetUniformLocation, program, name);
}

static struct gl_packet *texture_packet(unsigned target, int level, int internal, int w, int h,
                                         int border, unsigned format, unsigned type, unsigned bytes) {
    struct gl_packet *p = record(OP_TexImage2D, bytes);
    unsigned *a = p->arg;
    a[0] = target; a[1] = level; a[2] = internal; a[3] = w; a[4] = h;
    a[5] = border; a[6] = format; a[7] = type;
    return p;
}

/* EGL native pixmaps have X scanline order and premultiplied colour.
 * Preserve the original alpha and expand 24-bit XRGB to opaque RGBA. */
void native_pixels(const uint32_t *pixels, unsigned w, unsigned h, int opaque) {
    int size = gl_pitch_size(w, h, GL_RGBA, GL_UNSIGNED_BYTE, active_context ? active_context->unpack : 4);
    if (size <= 0 || size != (int)(w*h*4))
        invalid(OP_TexImage2D);
    struct gl_packet *p = texture_packet(GL_TEXTURE_2D, 0, GL_RGBA, w, h, 0,
                                         GL_RGBA, GL_UNSIGNED_BYTE, size);
    texture_rows((uint32_t *)(p + 1), pixels, w, h, opaque);
}

void glTexImage2D(unsigned target, int level, int internal, int w, int h, int border,
                  unsigned format, unsigned type, const void *data) {
    if (target == GL_TEXTURE_2D && !level && internal == GL_RGBA && !w && !h && !border &&
        format == GL_RGBA && type == GL_UNSIGNED_BYTE && !data &&
        unbinding_pixmap() && retain_window_image())
        return;
    pixmap_replace(target);
    int size = data ? gl_pitch_size(w, h, format, type, active_context ? active_context->unpack : 4) : 0;
    struct gl_packet *p = texture_packet(target, level, internal, w, h, border, format, type, size);
    if (size)
        memcpy(p + 1, data, size);
}

void glTexSubImage2D(unsigned target, int level, int x, int y, int w, int h,
                     unsigned format, unsigned type, const void *data) {
    int size = gl_pitch_size(w, h, format, type, active_context ? active_context->unpack : 4);
    unsigned *a = send_data(OP_TexSubImage2D, size, data)->arg;
    a[0] = target; a[1] = level; a[2] = x; a[3] = y; a[4] = w;
    a[5] = h; a[6] = format; a[7] = type;
}

void glCompressedTexImage2D(unsigned target, int level, unsigned internal, int w, int h,
                            int border, int n, const void *data) {
    pixmap_replace(target);
    unsigned *a = send_data(OP_CompressedTexImage2D, n, data)->arg;
    a[0] = target; a[1] = level; a[2] = internal; a[3] = w;
    a[4] = h; a[5] = border; a[6] = n;
}

void glReadPixels(int x, int y, int w, int h, unsigned format, unsigned type, void *out) {
    unsigned *a = record(OP_ReadPixels, 0)->arg;
    a[0] = x; a[1] = y; a[2] = w; a[3] = h; a[4] = format; a[5] = type;
    get_reply(OP_ReadPixels, out, gl_pitch_size(w, h, format, type, active_context ? active_context->pack : 4));
}

static void get_info(unsigned op, unsigned id, int n, int *length, char *out) {
    unsigned *a = record(op, 0)->arg;
    a[0] = id;
    a[1] = n;
    submit();
    if (channel->length > (unsigned)n)
        invalid(op);
    if (length)
        *length = channel->length;
    if (n > 0) {
        memcpy(out, channel->reply, channel->length);
        if (channel->length < (unsigned)n)
            out[channel->length] = 0;
    }
}

void glGetProgramInfoLog(unsigned id, int n, int *len, char *out) {
    get_info(OP_GetProgramInfoLog, id, n, len, out);
}

void glGetShaderInfoLog(unsigned id, int n, int *len, char *out) {
    get_info(OP_GetShaderInfoLog, id, n, len, out);
}

void glGetShaderSource(unsigned id, int n, int *len, char *out) {
    get_info(OP_GetShaderSource, id, n, len, out);
}

static void integers(unsigned op, unsigned id, unsigned key, int *out, unsigned n) {
    if (!n)
        return;
    unsigned *a = record(op, 0)->arg;
    a[0] = id;
    a[1] = key;
    a[2] = n;
    get_reply(op, out, n * 4);
}

void glGetBufferParameteriv(unsigned obj, unsigned key, int *v) {
    integers(OP_GetBufferParameteriv, obj, key, v, 1);
}

void glGetRenderbufferParameteriv(unsigned obj, unsigned key, int *v) {
    integers(OP_GetRenderbufferParameteriv, obj, key, v, 1);
}

void glGetShaderiv(unsigned shader, unsigned key, int *v) {
    integers(OP_GetShaderiv, shader, key, v, 1);
}

void glGetProgramiv(unsigned program, unsigned key, int *v) {
    integers(OP_GetProgramiv, program, key, v, 1);
}

void glGetIntegerv(unsigned key, int *v) {
    int count = pname_int_count(key);
    integers(OP_GetIntegerv, key, 0, v, count);
}

const GLubyte *glGetString(unsigned key) {
    unsigned i = key == GL_SHADING_LANGUAGE_VERSION ? 4 : key - GL_VENDOR;
    if (i > 4)
        return NULL;
    if (!string_cache[i]) {
        record(OP_GetString, 0)->arg[0] = key;
        submit();
        if (!channel->length || channel->length > GL_VECTOR || channel->reply[channel->length - 1])
            return NULL;
        if (key == GL_EXTENSIONS) {
            /* Only expose extensions usable without extra entry points. */
            static const char *const supported[] = {"GL_OES_rgb8_rgba8", "GL_OES_packed_depth_stencil",
                "GL_EXT_texture_format_BGRA8888", "GL_OES_texture_npot", "GL_OES_depth24"};
#ifdef FAJITA_APP_GL
            char allowed[256] = "";
#else
            char allowed[256] = "GL_OES_EGL_image ";
#endif
            for (unsigned j = 0; j < sizeof supported / sizeof *supported; ++j) {
                if (strstr((char *)channel->reply, supported[j])) {
                    strcat(allowed, supported[j]);
                    strcat(allowed, " ");
                }
            }
            string_cache[i] = (unsigned char *)strdup(allowed);
        } else
            string_cache[i] = (unsigned char *)strdup((char *)channel->reply);
    }
    return string_cache[i];
}

#ifdef FAJITA_APP_GL
static int app_channel_open(void) {
    int s = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
    if (s < 0)
        return 0;
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof addr);
    addr.sun_family = AF_UNIX;
    const char *path = "/tmp/fajita-app-gles.sock";
    if (strlen(path) >= sizeof addr.sun_path)
        return 0;
    strcpy(addr.sun_path, path);
    if (connect(s, (struct sockaddr *)&addr, sizeof addr))
        return 0;
    struct ucred peer;
    socklen_t peerlen = sizeof peer;
    if (getsockopt(s, SOL_SOCKET, SO_PEERCRED, &peer, &peerlen) || peerlen != sizeof peer ||
        peer.uid != getuid() || peer.pid < 2)
        return 0;
    char byte = 0;
    struct iovec iov = { .iov_base = &byte, .iov_len = 1 };
    char cmsg[CMSG_SPACE(sizeof(int))];
    memset(cmsg, 0, sizeof cmsg);
    struct msghdr msg = { .msg_iov = &iov, .msg_iovlen = 1,
                          .msg_control = cmsg, .msg_controllen = sizeof cmsg };
    if (recvmsg(s, &msg, 0) != 1 || byte != 1 || (msg.msg_flags & MSG_CTRUNC))
        return 0;
    struct cmsghdr *head = CMSG_FIRSTHDR(&msg);
    if (!head || head->cmsg_level != SOL_SOCKET || head->cmsg_type != SCM_RIGHTS ||
        head->cmsg_len < CMSG_LEN(sizeof(int)))
        return 0;
    int fd = -1;
    memcpy(&fd, CMSG_DATA(head), sizeof fd);
    struct stat st;
    if (fd < 3 || fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size != (off_t)sizeof(*channel)) {
        if (fd >= 0)
            close(fd);
        return 0;
    }
    void *p = mmap(NULL, sizeof(*channel), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (p == MAP_FAILED)
        return 0;
    channel = p;
    gl_xfer_fd = s;
    return 1;
}
#endif

static int gles_segment = -1;

int gles_init(void) {
    if (channel)
        return gles_segment;
#ifdef FAJITA_APP_GL
    if (!app_channel_open())
        return -1;
#else
    if (!channel_open())
        return -1;
#endif
    record(OP_Start, 0);
    unsigned value = submit();
    if (value && value - 1 <= INT32_MAX)
        gles_segment = (int)(value - 1);
    if (gles_segment < 0) {
#ifdef FAJITA_APP_GL
        gles_close();
#endif
        return -1;
    }
    return gles_segment;
}

#ifdef FAJITA_APP_GL
void gles_close(void) {
    if (gl_xfer_fd >= 3)
        close(gl_xfer_fd);
    gl_xfer_fd = -1;
    if (channel)
        munmap(channel, sizeof *channel);
    channel = NULL;
    gles_segment = -1;
    reset_client();
    clear_caches();
}
#endif

void gles_swap_surface(unsigned surface, long *dx, unsigned *stamp) {
    record(OP_Swap, 0)->arg[0] = surface;
    submit();
    if (channel->length != GL_BYTES)
        invalid(OP_Swap);
    *stamp = channel->result;
#ifdef MOTION_CHECK
    *dx = quad.distance;
    quad.distance = 0;
#else
    (void)surface;
    *dx = 0;
#endif
}
