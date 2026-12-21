/* ARMv7 GLES2 entry points for the PR1.3 compositor. Record state until
 * the next reply, flush or swap. Copy client memory while it is valid. */
#define _GNU_SOURCE
#include <GLES2/gl2.h>
#include <dlfcn.h>
#include <pthread.h>
#ifdef FAJITA_APP_GL
#include <sys/un.h>
#endif
#include "gles_channel.h"
#include "gles_ops.h"
#include "texture_rows.h"
#include "egl_client.h"
#include "gles_arrays.h"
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
static struct gl_thread *batch_owner;
static unsigned batch_context, batch_draw, batch_read;

/* TLS keeps these slots stable. The Rust store uses the worker tokens
 * for per-context attributes and the group for shared buffer names. */
struct client_context {
    int live;
    unsigned token, group, pack, unpack;
};
static struct client_context contexts[GL_CONTEXTS];
static struct fgl_client *arrays;
static unsigned char *string_cache[5];
static void clear_caches(void);

static pthread_mutex_t gl_mutex;
static pthread_once_t gl_once = PTHREAD_ONCE_INIT;
static pthread_key_t thread_key;
static void invalid(unsigned op) __attribute__((noreturn));
#if defined(FAJITA_APP_GL) && defined(PROBE_APPGL)
static int client_fault_point(const char *name) {
    char path[80];
    snprintf(path, sizeof path, "/tmp/fajita-fault-%s", name);
    return access(path, F_OK) == 0;
}
#else
#define client_fault_point(name) 0
#endif

static void thread_destructor(void *arg) {
    struct gl_thread *t = arg;
    if (!t)
        return;
    gles_lock();
    /* pthread clears the key before running its destructor. record() and
     * pending EGL cleanup must see this thread's last context and surfaces,
     * including commands queued just before the thread returned. */
    if (pthread_setspecific(thread_key, t))
        invalid(OP_MakeCurrent);
    egl_thread_exit_hook(t);
    /* Also flush a thread that recorded calls with no current context.
     * The batch must never outlive its TLS owner. */
    gles_thread_flush(t);
    if (pthread_setspecific(thread_key, NULL))
        invalid(OP_MakeCurrent);
    gles_unlock();
    free(t);
}

static void init_lock(void) {
    pthread_mutexattr_t attr;
    pthread_mutexattr_init(&attr);
    pthread_mutexattr_settype(&attr, PTHREAD_MUTEX_RECURSIVE);
    pthread_mutex_init(&gl_mutex, &attr);
    pthread_mutexattr_destroy(&attr);
    if (pthread_key_create(&thread_key, thread_destructor))
        invalid(OP_MakeCurrent);
}

void gles_lock(void) {
    pthread_once(&gl_once, init_lock);
    pthread_mutex_lock(&gl_mutex);
}

void gles_unlock(void) {
    pthread_mutex_unlock(&gl_mutex);
}

struct gl_thread *gles_thread_state(void) {
    pthread_once(&gl_once, init_lock);
    struct gl_thread *t = pthread_getspecific(thread_key);
    if (!t) {
        t = calloc(1, sizeof *t);
        if (!t)
            invalid(0);
        t->error = 0x3000; /* EGL_SUCCESS */
        t->api = 0x30a0; /* EGL_OPENGL_ES_API */
        if (pthread_setspecific(thread_key, t))
            invalid(OP_MakeCurrent);
    }
    return t;
}

static struct client_context *active_context_get(void) {
    return gles_thread_state()->active;
}

#define active_context (active_context_get())

static void invalid(unsigned op) {
    fprintf(stderr, "EGL invalid=%u\n", op);
    _exit(71);
}

static unsigned submit_locked(void) {
    if (!used || !channel)
        return 0;
    /* A binding change always submits first, using the tokens captured
     * by record() when the first command was queued. */
    channel->context = batch_context;
    channel->draw = batch_draw;
    channel->read = batch_read;
    unsigned received;
    if (!channel_write(used) || !channel_read(gl_xfer_fd, &received, 5000) || received != used ||
        channel->length > GL_BYTES) {
        fprintf(stderr, "EGL disconnected=%u\n", used);
        _exit(72);
    }
    used = 0;
    batch_owner = NULL;
    batch_context = batch_draw = batch_read = 0;
    return channel->result;
}

static unsigned submit(void) {
    return submit_locked();
}

void gles_thread_flush(struct gl_thread *t) {
    GL_GUARD;
    if (batch_owner == t && used)
        submit_locked();
}

static struct gl_packet *record(unsigned op, unsigned bytes) {
    unsigned size = gl_record_size(bytes);
    if (!size || !channel)
        invalid(op);
    struct gl_thread *t = gles_thread_state();
    if (used && (batch_owner != t || size > GL_BATCH - used))
        submit_locked();
    if (!used) {
        batch_owner = t;
        batch_context = t->context_token;
        batch_draw = t->draw_token;
        batch_read = t->read_token;
    }
    struct gl_packet *p = (struct gl_packet *)(channel->batch + used);
    *p = (struct gl_packet){.op = op, .bytes = bytes};
    used += size;
    return p;
}

static struct client_context *state_of(unsigned token) {
    for (unsigned i = 0; i < GL_CONTEXTS; ++i)
        if (contexts[i].live && contexts[i].token == token)
            return &contexts[i];
    return NULL;
}

static void reset_client(void) {
    /* The display finishes only after all owners have unbound. */
    memset(contexts, 0, sizeof contexts);
    if (arrays) {
        fgl_free(arrays);
        arrays = NULL;
    }
    used = 0;
    batch_owner = NULL;
    batch_context = batch_draw = batch_read = 0;
}

/* Only the Rust display calls these private callbacks. It supplies all
 * output pointers, initially zero, and maps missing worker errors. */
int gles_egl_create_context(unsigned share, unsigned *token, unsigned *group, unsigned *failure) {
    GL_GUARD;
    if (!channel)
        return 0;
    record(OP_CreateContext, 0)->arg[0] = share;
    unsigned ctx = submit();
    *failure = channel->failure;
    if (!ctx)
        return 0;
    unsigned gid = 0;
    if (!*failure && channel->length == sizeof gid)
        memcpy(&gid, channel->reply, sizeof gid);
    struct client_context *slot = NULL;
    for (unsigned i = 0; i < GL_CONTEXTS; ++i)
        if (!contexts[i].live) {
            slot = &contexts[i];
            break;
        }
    if (slot && gid && !arrays)
        arrays = fgl_new();
    if (!slot || !gid || !arrays || !fgl_attach(arrays, ctx, gid)) {
        /* Never publish a token or reserve an empty client group on failure. */
        record(OP_DestroyContext, 0)->arg[0] = ctx;
        submit();
        return 0;
    }
    memset(slot, 0, sizeof *slot);
    slot->live = 1;
    slot->token = ctx;
    slot->group = gid;
    slot->pack = slot->unpack = 4;
    *token = ctx;
    *group = gid;
    return 1;
}

int gles_egl_destroy_context(unsigned token, bool last_group_member, unsigned *failure) {
    GL_GUARD;
    struct client_context *c = state_of(token);
    if (!channel || !c)
        return 0;
    record(OP_DestroyContext, 0)->arg[0] = token;
    unsigned result = submit();
    *failure = channel->failure;
    if (result != 1 || *failure)
        return 0;
    fgl_detach(arrays, token, last_group_member);
    c->live = 0;
    return 1;
}

int gles_egl_create_surface(unsigned width, unsigned height, unsigned window, unsigned *token,
                            unsigned *failure) {
    GL_GUARD;
    if (!channel || !width || !height)
        return 0;
    unsigned *a = record(OP_CreateSurface, 0)->arg;
    a[0] = width;
    a[1] = height;
    a[2] = window;
    unsigned id = submit();
    *failure = channel->failure;
    if (!id || *failure)
        return 0;
    *token = id;
    return 1;
}

int gles_egl_destroy_surface(unsigned token, unsigned *failure) {
    GL_GUARD;
    if (!channel || !token)
        return 0;
    record(OP_DestroySurface, 0)->arg[0] = token;
    unsigned result = submit();
    *failure = channel->failure;
    return result == 1 && !*failure;
}

int gles_egl_make_current(unsigned context, unsigned draw, unsigned read, unsigned *failure) {
    GL_GUARD;
    if (!channel)
        return !context;
    struct gl_thread *t = gles_thread_state();
    struct client_context *c = context ? state_of(context) : NULL;
    if (context && !c) {
        *failure = 0x3006; /* EGL_BAD_CONTEXT */
        return 0;
    }
    unsigned *a = record(OP_MakeCurrent, 0)->arg;
    a[0] = context;
    a[1] = draw;
    a[2] = read;
    unsigned result = submit();
    if (result != 1 || channel->failure) {
        *failure = channel->failure ? channel->failure : 0x3003; /* EGL_BAD_ALLOC */
        return 0;
    }
    t->active = c;
    t->context_token = context;
    t->draw_token = draw;
    t->read_token = read;
    return 1;
}

int gles_probe_stats(unsigned *client_objects, unsigned *client_bytes,
                     unsigned *worker_objects, unsigned *worker_bytes, unsigned *worker_real) {
    GL_GUARD;
    if (!channel)
        return 0;
    unsigned objects = 0, bytes = 0;
    if (arrays)
        fgl_stats(arrays, &objects, &bytes);
    record(OP_ProbeStats, 0)->arg[0] = 0;
    submit();
    if (channel->length != 12)
        return 0;
    unsigned values[3];
    memcpy(values, channel->reply, sizeof values);
    if (client_objects)
        *client_objects = objects;
    if (client_bytes)
        *client_bytes = bytes;
    if (worker_objects)
        *worker_objects = values[0];
    if (worker_bytes)
        *worker_bytes = values[1];
    if (worker_real)
        *worker_real = values[2];
    return 1;
}

unsigned gles_probe_internal_cursor(void) {
    GL_GUARD;
    if (!channel)
        return 0;
    record(OP_ProbeStats, 0)->arg[0] = 1;
    submit();
    unsigned cursor = 0;
    if (channel->length == 4)
        memcpy(&cursor, channel->reply, 4);
    return cursor;
}

int gles_probe_object_stats(unsigned kind, unsigned *live, unsigned *entries,
                            unsigned *capacity, unsigned *bytes,
                            unsigned *bind_count, unsigned *bind_cap) {
    GL_GUARD;
    if (!channel)
        return 0;
    unsigned *a = record(OP_ProbeStats, 0)->arg;
    a[0] = 2;
    a[1] = kind;
    submit();
    if (channel->failure || channel->length != 24)
        return 0;
    unsigned values[6];
    memcpy(values, channel->reply, sizeof values);
    if (live)
        *live = values[0];
    if (entries)
        *entries = values[1];
    if (capacity)
        *capacity = values[2];
    if (bytes)
        *bytes = values[3];
    if (bind_count)
        *bind_count = values[4];
    if (bind_cap)
        *bind_cap = values[5];
    return 1;
}

int gles_egl_terminate(int close_channel) {
    GL_GUARD;
    int ok = 1;
    if (channel) {
        record(OP_Terminate, 0);
        ok = submit() == 1;
    }
    reset_client();
    clear_caches();
#ifdef FAJITA_APP_GL
    if (close_channel && channel)
        gles_close();
#else
    (void)close_channel;
#endif
    return ok;
}

/* Only image and source context tokens cross the 32/64-bit boundary. */
unsigned texture_image_create(unsigned context, unsigned texture, unsigned level,
                              unsigned preserve, unsigned *failure) {
    GL_GUARD;
    if (failure)
        *failure = 0;
    unsigned *args = record(OP_ImageCreate, 0)->arg;
    args[0] = texture;
    args[1] = level;
    args[2] = preserve;
    args[3] = context;
    unsigned slot = submit();
    if (failure)
        *failure = channel->failure;
    return slot;
}

int texture_image_destroy(unsigned slot) {
    GL_GUARD;
    record(OP_ImageDestroy, 0)->arg[0] = slot;
    return submit() == 1;
}

void texture_image_target(unsigned slot) {
    GL_GUARD;
    if (active_context)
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

static const unsigned char *checked_reply(unsigned op, void *data, unsigned bytes) {
    submit();
    if (channel->failure && !channel->length)
        return NULL;
    if (bytes != channel->length || (bytes && !data))
        invalid(op);
    return bytes ? channel->reply : NULL;
}

static void get_reply(unsigned op, void *data, unsigned bytes) {
    const unsigned char *reply = checked_reply(op, data, bytes);
    if (reply)
        memcpy(data, reply, bytes);
}

static void send_ids(unsigned op, unsigned count, const unsigned *ids) {
    if (count > GL_VECTOR)
        invalid(op);
    send_data(op, count * 4, ids)->arg[0] = count;
}

static void receive_ids(unsigned op, unsigned count, unsigned *ids) {
    if (count > GL_VECTOR || (count && !ids))
        invalid(op);
    record(op, 0)->arg[0] = count;
    submit();
    if (channel->failure && !channel->length)
        return;
    if (count * 4 != channel->length)
        invalid(op);
    if (count)
        memcpy(ids, channel->reply, count * 4);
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

static void record_client_error(unsigned error) {
    if (!active_context || !channel || error != GL_OUT_OF_MEMORY)
        return;
    record(OP_SetError, 0)->arg[0] = error;
}

static int upload_fits(unsigned op, int bytes) {
    if (bytes < 0)
        invalid(op);
    if (gl_record_size((unsigned)bytes))
        return 1;
    record_client_error(GL_OUT_OF_MEMORY);
    return 0;
}

void glActiveTexture(unsigned texture) {
    GL_GUARD;
    pixmap_unit(texture);
    record(OP_ActiveTexture, 0)->arg[0] = texture;
}

static bool issue_bind(unsigned target, unsigned name, bool sync) {
    unsigned *a = record(OP_BindBuffer, 0)->arg;
    a[0] = target;
    a[1] = name;
    if (!sync)
        return true;
    submit();
    return !channel->failure;
}

void glBindBuffer(unsigned target, unsigned id) {
    GL_GUARD;
    struct client_context *c = active_context;
    if (!c)
        issue_bind(target, id, false);
    else if (!fgl_bind(arrays, c->token, target, id, client_fault_point("client-bind-buffer"), issue_bind))
        record_client_error(GL_OUT_OF_MEMORY);
}

static void deleted_buffers(int count, const unsigned *ids) {
    struct client_context *c = active_context;
    if (c)
        for (int i = 0; i < count; ++i)
            fgl_delete(arrays, c->token, ids[i]);
}

static void enable_array(unsigned index, int enabled) {
    struct client_context *c = active_context;
    if (!c || !fgl_enable(arrays, c->token, index, enabled))
        invalid(OP_EnableVertexAttribArray);
}

static void pixel_store(unsigned name, unsigned alignment) {
    /* The generated call still sends invalid values to Mesa for glGetError. */
    if (!gl_alignment(alignment) || !active_context)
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
    if (channel->failure && !channel->length)
        return 0;
    if (channel->length > max)
        invalid(op);
    if (channel->length && out)
        memcpy(out, channel->reply, channel->length);
    return channel->length;
}

void glGetBooleanv(unsigned key, GLboolean *v) {
    GL_GUARD;
    if (!v)
        invalid(OP_GetBooleanv);
    unsigned count = pname_int_count(key);
    unsigned *a = record(OP_GetBooleanv, 0)->arg;
    a[0] = key;
    a[1] = count;
    get_reply(OP_GetBooleanv, v, count);
}

void glGetFloatv(unsigned key, GLfloat *v) {
    GL_GUARD;
    if (!v)
        invalid(OP_GetFloatv);
    unsigned count = pname_int_count(key);
    unsigned *a = record(OP_GetFloatv, 0)->arg;
    a[0] = key;
    a[1] = count;
    get_reply(OP_GetFloatv, v, count * 4);
}

void glGetUniformfv(unsigned program, int location, GLfloat *v) {
    GL_GUARD;
    if (!v)
        invalid(OP_GetUniformfv);
    unsigned *a = record(OP_GetUniformfv, 0)->arg;
    a[0] = program;
    a[1] = location;
    get_reply_blob(OP_GetUniformfv, v, GL_VECTOR * 4);
}

void glGetUniformiv(unsigned program, int location, GLint *v) {
    GL_GUARD;
    if (!v)
        invalid(OP_GetUniformiv);
    unsigned *a = record(OP_GetUniformiv, 0)->arg;
    a[0] = program;
    a[1] = location;
    get_reply_blob(OP_GetUniformiv, v, GL_VECTOR * 4);
}

void glGetVertexAttribfv(unsigned index, unsigned pname, GLfloat *v) {
    GL_GUARD;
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
    GL_GUARD;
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
    GL_GUARD;
    if (index >= GL_ATTRS || pname != GL_VERTEX_ATTRIB_ARRAY_POINTER || !pointer || !active_context)
        invalid(OP_VertexAttribPointer);
    *pointer = (void *)fgl_get_pointer(arrays, active_context->token, index);
}

void glGetTexParameterfv(unsigned target, unsigned pname, GLfloat *params) {
    GL_GUARD;
    if (!params)
        invalid(OP_GetTexParameterfv);
    unsigned *a = record(OP_GetTexParameterfv, 0)->arg;
    a[0] = target;
    a[1] = pname;
    get_reply(OP_GetTexParameterfv, params, 4);
}

void glGetTexParameteriv(unsigned target, unsigned pname, GLint *params) {
    GL_GUARD;
    if (!params)
        invalid(OP_GetTexParameteriv);
    unsigned *a = record(OP_GetTexParameteriv, 0)->arg;
    a[0] = target;
    a[1] = pname;
    get_reply(OP_GetTexParameteriv, params, 4);
}

void glGetFramebufferAttachmentParameteriv(unsigned target, unsigned attachment, unsigned pname,
                                           GLint *params) {
    GL_GUARD;
    if (!params)
        invalid(OP_GetFramebufferAttachmentParameteriv);
    unsigned *a = record(OP_GetFramebufferAttachmentParameteriv, 0)->arg;
    a[0] = target;
    a[1] = attachment;
    a[2] = pname;
    submit();
    /* A GL error leaves the caller's output storage untouched. */
    if (channel->length != 0 && channel->length != 4)
        invalid(OP_GetFramebufferAttachmentParameteriv);
    if (channel->length)
        memcpy(params, channel->reply, 4);
}

void glTexParameterfv(unsigned target, unsigned pname, const GLfloat *params) {
    GL_GUARD;
    if (!params)
        invalid(OP_TexParameterfv);
    unsigned *a = record(OP_TexParameterfv, 0)->arg;
    a[0] = target;
    a[1] = pname;
    a[2] = gl_word(params[0]);
}

void glTexParameteriv(unsigned target, unsigned pname, const GLint *params) {
    GL_GUARD;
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
    if (channel->failure && !channel->length)
        return;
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
    GL_GUARD;
    active_info(OP_GetActiveUniform, program, index, bufsize, length, size, type, name);
}

void glGetActiveAttrib(unsigned program, unsigned index, int bufsize, int *length,
                       int *size, unsigned *type, char *name) {
    GL_GUARD;
    active_info(OP_GetActiveAttrib, program, index, bufsize, length, size, type, name);
}

void glGetAttachedShaders(unsigned program, int maxcount, int *count, unsigned *shaders) {
    GL_GUARD;
    if (maxcount < 0 || maxcount > GL_VECTOR || (maxcount && !shaders))
        invalid(OP_GetAttachedShaders);
    unsigned *a = record(OP_GetAttachedShaders, 0)->arg;
    a[0] = program;
    a[1] = (unsigned)maxcount;
    submit();
    if (channel->failure && !channel->length)
        return;
    if (channel->length > (unsigned)maxcount * 4 || channel->length % 4)
        invalid(OP_GetAttachedShaders);
    if (count)
        *count = (int)(channel->length / 4);
    if (channel->length)
        memcpy(shaders, channel->reply, channel->length);
}

void glGetShaderPrecisionFormat(unsigned shadertype, unsigned precisiontype,
                                GLint *range, GLint *precision) {
    GL_GUARD;
    unsigned *a = record(OP_GetShaderPrecisionFormat, 0)->arg;
    a[0] = shadertype;
    a[1] = precisiontype;
    submit();
    if (channel->failure && !channel->length)
        return;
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
    GL_GUARD;
    if (!upload_fits(OP_CompressedTexSubImage2D, imageSize))
        return;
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
    GL_GUARD;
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

static void emit_vertex(const struct fgl_vertex *v, unsigned required) {
    struct gl_packet *p = send_data(OP_VertexAttribPointer, v->bytes, v->data);
    memcpy(p->arg, v->arg, sizeof v->arg);
#ifdef MOTION_CHECK
    if (!v->arg[0] && required == 4 && v->arg[2] == GL_FLOAT && v->arg[1] == 2 &&
        v->bytes == 8*sizeof(float))
        motion_vertices(&quad, p + 1);
#else
    (void)required;
#endif
}

void glVertexAttribPointer(unsigned i, int size, unsigned type, GLboolean normalized,
                           int stride, const void *pointer) {
    GL_GUARD;
    struct client_context *c = active_context;
    struct fgl_format format = {(unsigned)size, type, normalized, (unsigned)stride};
    if (!c || !fgl_pointer(arrays, c->token, i, format, pointer, emit_vertex))
        invalid(OP_VertexAttribPointer);
}

static void vertices(unsigned required) {
    /* Pixmap uploads can call GL again. Finish them before borrowing the
     * arrays to emit the draw's client-memory copies. */
    prepare_pixmaps();
    struct client_context *c = active_context;
    if (c && !fgl_vertices(arrays, c->token, required, emit_vertex))
        invalid(OP_VertexAttribPointer);
}

void glDrawArrays(unsigned mode, int first, int count) {
    GL_GUARD;
    if (!count)
        return;
    unsigned required = fgl_arrays(first, count);
    if (!required)
        invalid(OP_DrawArrays);
    vertices(required);
    unsigned *a = record(OP_DrawArrays, 0)->arg;
    a[0] = mode;
    a[1] = first;
    a[2] = count;
}

void glDrawElements(unsigned mode, int count, unsigned type, const void *ptr) {
    GL_GUARD;
    if (!count)
        return;
    struct client_context *c = active_context;
    if (!c)
        invalid(OP_DrawElements);
    struct fgl_draw plan = fgl_elements(arrays, c->token, count, type, ptr);
    if (!plan.required)
        invalid(OP_DrawElements);
    vertices(plan.required);
    unsigned *a = send_data(OP_DrawElements, plan.bytes, ptr)->arg;
    a[0] = mode;
    a[1] = count;
    a[2] = type;
    a[3] = plan.offset;
    a[4] = plan.required;
}

static bool issue_data(unsigned target, unsigned size, const void *data, unsigned usage,
                       unsigned char *shadow) {
    struct gl_packet *p = send_data(OP_BufferData, data ? size : 0, data);
    p->arg[0] = target;
    p->arg[1] = size;
    p->arg[2] = usage;
    if (!shadow)
        return true;
    if (p->bytes)
        memcpy(shadow, p + 1, p->bytes);
    submit();
    return !channel->failure;
}

void glBufferData(unsigned target, GLsizeiptr n, const void *data, unsigned usage) {
    GL_GUARD;
    if (n < 0)
        invalid(OP_BufferData);
    struct client_context *c = active_context;
    if (!fgl_data(arrays, c ? c->token : 0, target, n, data, usage,
                  client_fault_point("client-buffer-data"), issue_data))
        record_client_error(GL_OUT_OF_MEMORY);
}

void glBufferSubData(unsigned target, GLintptr offset, GLsizeiptr n, const void *data) {
    GL_GUARD;
    if (n < 0 || offset < 0 || (n && !data))
        invalid(OP_BufferSubData);
    struct gl_packet *p = send_data(OP_BufferSubData, (unsigned)n, data);
    p->arg[0] = target;
    p->arg[1] = (unsigned)offset;
    p->arg[2] = (unsigned)n;
    struct client_context *c = active_context;
    if (c && n)
        fgl_sub_data(arrays, c->token, target, offset, n, p + 1);
}

void glShaderSource(unsigned shader, int n, const char *const *strings, const int *lengths) {
    GL_GUARD;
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
    GL_GUARD;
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
    int value = (int)submit();
    if (channel->failure)
        return -1;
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
    GL_GUARD;
    return shader_location(OP_GetAttribLocation, program, name);
}

int glGetUniformLocation(unsigned program, const char *name) {
    GL_GUARD;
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
    GL_GUARD;
    int size = gl_pitch_size(w, h, GL_RGBA, GL_UNSIGNED_BYTE, 4);
    if (size <= 0)
        invalid(OP_TexImage2D);
    /* X uses tightly packed 32-bit pixels. Preserve the EGL pixmap's
     * original transfer limit even when 8-byte row padding would exceed it. */
    int realign = (w & 1) && h > 1 && active_context && active_context->unpack == 8;
    if (realign)
        glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    struct gl_packet *p = texture_packet(GL_TEXTURE_2D, 0, GL_RGBA, w, h, 0,
                                         GL_RGBA, GL_UNSIGNED_BYTE, size);
    texture_rows((uint32_t *)(p + 1), pixels, w, h, opaque);
    if (realign)
        glPixelStorei(GL_UNPACK_ALIGNMENT, 8);
}

void glTexImage2D(unsigned target, int level, int internal, int w, int h, int border,
                  unsigned format, unsigned type, const void *data) {
    GL_GUARD;
    if (target == GL_TEXTURE_2D && !level && internal == GL_RGBA && !w && !h && !border &&
        format == GL_RGBA && type == GL_UNSIGNED_BYTE && !data &&
        unbinding_pixmap() && retain_window_image())
        return;
    struct gl_pixel_rows rows = {0};
    if (data)
        rows = gl_pixel_rows(w, h, format, type, active_context ? active_context->unpack : 4);
    if (!upload_fits(OP_TexImage2D, rows.bytes))
        return;
    pixmap_replace(target);
    struct gl_packet *p = texture_packet(target, level, internal, w, h, border, format, type, rows.bytes);
    gl_copy_pixels((unsigned char *)(p + 1), data, rows);
}

void glTexSubImage2D(unsigned target, int level, int x, int y, int w, int h,
                     unsigned format, unsigned type, const void *data) {
    GL_GUARD;
    struct gl_pixel_rows rows = gl_pixel_rows(w, h, format, type, active_context ? active_context->unpack : 4);
    if (!upload_fits(OP_TexSubImage2D, rows.bytes))
        return;
    if (rows.bytes && !data)
        invalid(OP_TexSubImage2D);
    struct gl_packet *p = record(OP_TexSubImage2D, rows.bytes);
    gl_copy_pixels((unsigned char *)(p + 1), data, rows);
    unsigned *a = p->arg;
    a[0] = target; a[1] = level; a[2] = x; a[3] = y; a[4] = w;
    a[5] = h; a[6] = format; a[7] = type;
}

void glCompressedTexImage2D(unsigned target, int level, unsigned internal, int w, int h,
                            int border, int n, const void *data) {
    GL_GUARD;
    if (!upload_fits(OP_CompressedTexImage2D, n))
        return;
    pixmap_replace(target);
    unsigned *a = send_data(OP_CompressedTexImage2D, n, data)->arg;
    a[0] = target; a[1] = level; a[2] = internal; a[3] = w;
    a[4] = h; a[5] = border; a[6] = n;
}

void glReadPixels(int x, int y, int w, int h, unsigned format, unsigned type, void *out) {
    GL_GUARD;
    struct gl_pixel_rows rows = gl_pixel_rows(w, h, format, type, active_context ? active_context->pack : 4);
    if (rows.bytes < 0)
        invalid(OP_ReadPixels);
    if (rows.bytes > GL_BYTES) {
        record_client_error(GL_OUT_OF_MEMORY);
        return;
    }
    unsigned *a = record(OP_ReadPixels, 0)->arg;
    a[0] = x; a[1] = y; a[2] = w; a[3] = h; a[4] = format; a[5] = type;
    const unsigned char *reply = checked_reply(OP_ReadPixels, out, rows.bytes);
    if (reply)
        gl_copy_pixels(out, reply, rows);
}

static void get_info(unsigned op, unsigned id, int n, int *length, char *out) {
    unsigned *a = record(op, 0)->arg;
    a[0] = id;
    a[1] = n;
    submit();
    if (channel->failure && !channel->length)
        return;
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
    GL_GUARD;
    get_info(OP_GetProgramInfoLog, id, n, len, out);
}

void glGetShaderInfoLog(unsigned id, int n, int *len, char *out) {
    GL_GUARD;
    get_info(OP_GetShaderInfoLog, id, n, len, out);
}

void glGetShaderSource(unsigned id, int n, int *len, char *out) {
    GL_GUARD;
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
    GL_GUARD;
    integers(OP_GetBufferParameteriv, obj, key, v, 1);
}

void glGetRenderbufferParameteriv(unsigned obj, unsigned key, int *v) {
    GL_GUARD;
    integers(OP_GetRenderbufferParameteriv, obj, key, v, 1);
}

void glGetShaderiv(unsigned shader, unsigned key, int *v) {
    GL_GUARD;
    integers(OP_GetShaderiv, shader, key, v, 1);
}

void glGetProgramiv(unsigned program, unsigned key, int *v) {
    GL_GUARD;
    integers(OP_GetProgramiv, program, key, v, 1);
}

void glGetIntegerv(unsigned key, int *v) {
    GL_GUARD;
    int count = pname_int_count(key);
    integers(OP_GetIntegerv, key, 0, v, count);
}

const GLubyte *glGetString(unsigned key) {
    GL_GUARD;
    unsigned i = key == GL_SHADING_LANGUAGE_VERSION ? 4 : key - GL_VENDOR;
    if (i > 4)
        return NULL;
    if (!string_cache[i]) {
        record(OP_GetString, 0)->arg[0] = key;
        submit();
        if (channel->failure && !channel->length)
            return NULL;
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
    GL_GUARD;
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
    GL_GUARD;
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

int gles_swap_surface(unsigned surface, long *dx, unsigned *stamp, unsigned *failure) {
    GL_GUARD;
    if (failure)
        *failure = 0;
    record(OP_Swap, 0)->arg[0] = surface;
    unsigned result = submit();
    unsigned err = channel->failure;
    if (err) {
        if (failure)
            *failure = err;
        return 0;
    }
    if (channel->length != GL_BYTES)
        invalid(OP_Swap);
    (void)result;
    *stamp = channel->result;
#ifdef MOTION_CHECK
    *dx = quad.distance;
    quad.distance = 0;
#else
    (void)surface;
    *dx = 0;
#endif
    return 1;
}
