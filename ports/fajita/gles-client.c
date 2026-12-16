/* ARMv7 GLES2 entry points for the PR1.3 compositor. Record state until
 * the next reply, flush or swap. Copy client memory while it is valid. */
#define _GNU_SOURCE
#include <GLES2/gl2.h>
#include <dlfcn.h>
#include "gles_channel.h"
#include "gles_ops.h"
#include "texture_rows.h"

extern void pixmap_unit(unsigned);
extern void pixmap_bind(unsigned, unsigned);
extern void pixmap_deleted(unsigned, const unsigned *);
extern void pixmap_replace(unsigned);
extern int unbinding_pixmap(void);
extern int retain_window_image(void);
extern void prepare_pixmaps(void);

static unsigned used, vertex_buffer, index_buffer, pack = 4, unpack = 4;
static struct {
    unsigned enabled, buffer, size, type, normalized, stride;
    const void *pointer;
} attrib[GL_ATTRS];

static void invalid(unsigned op) __attribute__((noreturn));
static void invalid(unsigned op) {
    fprintf(stderr, "EGL invalid=%u\n", op);
    _exit(71);
}

static unsigned submit(void) {
    unsigned received;
    if (!channel_write(used) || !channel_read(0, &received, 5000) || received != used ||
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
    if (target == GL_ARRAY_BUFFER)
        vertex_buffer = id;
    if (target == GL_ELEMENT_ARRAY_BUFFER)
        index_buffer = id;
}

static void enable_array(unsigned index, int enabled) {
    if (index >= GL_ATTRS)
        invalid(OP_EnableVertexAttribArray);
    attrib[index].enabled = enabled;
}

static void pixel_store(unsigned name, unsigned alignment) {
    if (name == GL_UNPACK_ALIGNMENT)
        unpack = alignment;
    if (name == GL_PACK_ALIGNMENT)
        pack = alignment;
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

/* Locations are fixed for the lifetime of the linked executable.
 * Do not make a cross-ABI round trip for every Qt attribute lookup. */
struct shader_location {
    unsigned program, op;
    int value;
    char name[48];
};
static struct shader_location locations[128];
static void forget_locations(unsigned program) {
    for (unsigned i = 0; i < sizeof locations / sizeof locations[0]; ++i)
        if (locations[i].program == program)
            locations[i].op = 0;
}

#include "gles_client.h"

void glVertexAttribPointer(unsigned i, int size, unsigned type, GLboolean normalized,
                           int stride, const void *pointer) {
    if (i >= GL_ATTRS || size < 1 || size > 4 || !gl_component(type) ||
        stride < 0 || stride > GL_VECTOR)
        invalid(OP_VertexAttribPointer);
    attrib[i].buffer = vertex_buffer;
    attrib[i].size = size;
    attrib[i].type = type;
    attrib[i].normalized = normalized;
    attrib[i].stride = stride;
    attrib[i].pointer = pointer;
}

static void vertices(unsigned count) {
    prepare_pixmaps();
    for (unsigned i = 0; i < GL_ATTRS; ++i) {
        if (!attrib[i].enabled)
            continue;
        unsigned size = attrib[i].size * gl_component(attrib[i].type);
        unsigned step = attrib[i].stride ? attrib[i].stride : size;
        uint64_t length = attrib[i].buffer ? 0 : (uint64_t)(count - 1) * step + size;
        if (!size || length > GL_VECTOR * 4)
            invalid(OP_VertexAttribPointer);
        struct gl_packet *p = send_data(OP_VertexAttribPointer, length, attrib[i].pointer);
#ifdef MOTION_CHECK
        if (!i && count == 4 && attrib[i].type == GL_FLOAT && attrib[i].size == 2 &&
            length == 8*sizeof(float))
            motion_vertices(&quad, p + 1);
#endif
        unsigned *a = p->arg;
        a[0] = i;
        a[1] = attrib[i].size;
        a[2] = attrib[i].type;
        a[3] = attrib[i].normalized;
        a[4] = attrib[i].stride;
        a[5] = attrib[i].buffer;
        a[6] = a[5] ? (uintptr_t)attrib[i].pointer : 0;
    }
}

void glDrawArrays(unsigned mode, int first, int count) {
    if (!count)
        return;
    if ((unsigned)first > GL_VECTOR || (unsigned)count > GL_VECTOR)
        invalid(OP_DrawArrays);
    vertices(first + count);
    unsigned *a = record(OP_DrawArrays, 0)->arg;
    a[0] = mode;
    a[1] = first;
    a[2] = count;
}

void glDrawElements(unsigned mode, int count, unsigned type, const void *ptr) {
    if (!count)
        return;
    if ((unsigned)count > GL_VECTOR || (type != GL_UNSIGNED_BYTE && type != GL_UNSIGNED_SHORT))
        invalid(OP_DrawElements);
    unsigned n = 0;
    if (!index_buffer) {
        if (!ptr)
            invalid(OP_DrawElements);
        for (int i = 0; i < count; ++i) {
            unsigned idx = type == GL_UNSIGNED_SHORT ? ((const uint16_t *)ptr)[i] :
                                                       ((const uint8_t *)ptr)[i];
            if (idx >= n)
                n = idx + 1;
        }
    }
    vertices(n);
    unsigned *a = send_data(OP_DrawElements, index_buffer ? 0 : count * gl_component(type), ptr)->arg;
    a[0] = mode;
    a[1] = count;
    a[2] = type;
    a[3] = index_buffer ? (uintptr_t)ptr : 0;
}

void glBufferData(unsigned target, GLsizeiptr n, const void *data, unsigned usage) {
    unsigned *a = send_data(OP_BufferData, data ? n : 0, data)->arg;
    a[0] = target;
    a[1] = n;
    a[2] = usage;
}

void glBufferSubData(unsigned target, GLintptr offset, GLsizeiptr n, const void *data) {
    unsigned *a = send_data(OP_BufferSubData, n, data)->arg;
    a[0] = target;
    a[1] = offset;
    a[2] = n;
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
    struct shader_location *slot = NULL;
    for (unsigned i = 0; i < sizeof locations / sizeof locations[0]; ++i) {
        struct shader_location *entry = &locations[i];
        if (entry->op == op && entry->program == program && !strcmp(name, entry->name))
            return entry->value;
        if (!entry->op && !slot)
            slot = entry;
    }
    location(op, program, name);
    int value = submit();
    if (value >= 0 && slot && strlen(name) < sizeof slot->name) {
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
    int size = gl_pitch_size(w, h, GL_RGBA, GL_UNSIGNED_BYTE, unpack);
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
    int size = data ? gl_pitch_size(w, h, format, type, unpack) : 0;
    struct gl_packet *p = texture_packet(target, level, internal, w, h, border, format, type, size);
    if (size)
        memcpy(p + 1, data, size);
}

void glTexSubImage2D(unsigned target, int level, int x, int y, int w, int h,
                     unsigned format, unsigned type, const void *data) {
    int size = gl_pitch_size(w, h, format, type, unpack);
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
    get_reply(OP_ReadPixels, out, gl_pitch_size(w, h, format, type, pack));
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
    int count = 1;
    switch (key) {
    case GL_VIEWPORT: case GL_SCISSOR_BOX: case GL_COLOR_WRITEMASK:
    case GL_COLOR_CLEAR_VALUE: case GL_BLEND_COLOR: count = 4; break;
    case GL_MAX_VIEWPORT_DIMS: case GL_ALIASED_POINT_SIZE_RANGE:
    case GL_ALIASED_LINE_WIDTH_RANGE: case GL_DEPTH_RANGE: count = 2; break;
    case GL_COMPRESSED_TEXTURE_FORMATS: glGetIntegerv(GL_NUM_COMPRESSED_TEXTURE_FORMATS, &count); break;
    case GL_SHADER_BINARY_FORMATS: glGetIntegerv(GL_NUM_SHADER_BINARY_FORMATS, &count); break;
    }
    integers(OP_GetIntegerv, key, 0, v, count);
}

const GLubyte *glGetString(unsigned key) {
    static unsigned char *cache[5];
    unsigned i = key == GL_SHADING_LANGUAGE_VERSION ? 4 : key - GL_VENDOR;
    if (i > 4)
        return NULL;
    if (!cache[i]) {
        record(OP_GetString, 0)->arg[0] = key;
        submit();
        if (!channel->length || channel->length > GL_VECTOR || channel->reply[channel->length - 1])
            return NULL;
        if (key == GL_EXTENSIONS) {
            /* Only expose extensions usable without extra entry points. */
            static const char *const supported[] = {"GL_OES_rgb8_rgba8", "GL_OES_packed_depth_stencil",
                "GL_EXT_texture_format_BGRA8888", "GL_OES_texture_npot", "GL_OES_depth24"};
            char allowed[256] = "GL_OES_EGL_image ";
            for (unsigned j = 0; j < sizeof supported / sizeof *supported; ++j) {
                if (strstr((char *)channel->reply, supported[j])) {
                    strcat(allowed, supported[j]);
                    strcat(allowed, " ");
                }
            }
            cache[i] = (unsigned char *)strdup(allowed);
        } else
            cache[i] = (unsigned char *)strdup((char *)channel->reply);
    }
    return cache[i];
}

int gles_init(void) {
    static int segment = -1;
    if (channel)
        return segment;
    if (!channel_open())
        return -1;
    record(OP_Start, 0);
    unsigned value = submit();
    if (value && value - 1 <= INT32_MAX)
        segment = (int)(value - 1);
    return segment;
}

void gles_swap(long *dx, unsigned *stamp) {
    record(OP_Swap, 0);
    submit();
    if (channel->length != GL_BYTES)
        invalid(OP_Swap);
    *stamp = channel->result;
#ifdef MOTION_CHECK
    *dx = quad.distance;
    quad.distance = 0;
#else
    *dx = 0;
#endif
}
