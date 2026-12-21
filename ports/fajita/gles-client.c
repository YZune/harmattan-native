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
    unsigned token, name, size;
    int named;
    unsigned char *data;
};
struct client_group {
    int live, refs;
    unsigned id;
    struct buffer_shadow *buffers;
    unsigned count, next_buffer;
};
static struct client_context contexts[GL_CONTEXTS];
static struct client_group groups[GL_GROUPS];
static unsigned char *string_cache[5];
static void clear_caches(void);

struct gl_thread *gles_thread_list;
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
    struct gl_thread **link = &gles_thread_list;
    while (*link) {
        if (*link == t) {
            *link = t->next;
            break;
        }
        link = &(*link)->next;
    }
    t->in_list = 0;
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

int gles_connected(void) {
    return channel != NULL;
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
        t->next = gles_thread_list;
        gles_thread_list = t;
        t->in_list = 1;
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
    struct gl_thread *owner = batch_owner;
    channel->context = owner ? owner->context_token : batch_context;
    channel->draw = owner ? owner->draw_token : batch_draw;
    channel->read = owner ? owner->read_token : batch_read;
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

static struct buffer_shadow *buffer_of(struct client_group *g, unsigned token) {
    if (!g || !token)
        return NULL;
    for (unsigned i = 0; i < g->count; ++i)
        if (g->buffers[i].token == token)
            return &g->buffers[i];
    return NULL;
}

static struct buffer_shadow *buffer_by_name(struct client_group *g, unsigned name, int create) {
    if (!g || !name)
        return NULL;
    for (unsigned i = 0; i < g->count; ++i)
        if (g->buffers[i].named && g->buffers[i].name == name)
            return &g->buffers[i];
    if (!create || client_fault_point("client-bind-buffer"))
        return NULL;
    struct buffer_shadow *next = realloc(g->buffers, (g->count + 1) * sizeof *next);
    if (!next)
        return NULL;
    g->buffers = next;
    struct buffer_shadow *b = &g->buffers[g->count++];
    memset(b, 0, sizeof *b);
    b->token = ++g->next_buffer;
    if (!b->token)
        b->token = ++g->next_buffer;
    b->name = name;
    b->named = 1;
    return b;
}

static void buffer_remove_if_empty(struct client_group *g, unsigned token) {
    if (!g || !token)
        return;
    for (unsigned i = 0; i < g->count; ++i)
        if (g->buffers[i].token == token && !g->buffers[i].data && !g->buffers[i].size) {
            g->buffers[i] = g->buffers[--g->count];
            return;
        }
}

static int buffer_refs(unsigned gid, unsigned token) {
    int refs = 0;
    for (unsigned i = 0; i < GL_CONTEXTS; ++i) {
        struct client_context *c = &contexts[i];
        if (!c->live || c->group != gid)
            continue;
        refs += c->vertex_buffer == token;
        refs += c->index_buffer == token;
        for (unsigned k = 0; k < GL_ATTRS; ++k)
            refs += c->attrib[k].buffer == token;
    }
    return refs;
}

static void buffer_gc(struct client_group *g) {
    if (!g)
        return;
    for (unsigned i = 0; i < g->count;) {
        struct buffer_shadow *b = &g->buffers[i];
        if (!b->named && !buffer_refs(g->id, b->token)) {
            free(b->data);
            g->buffers[i] = g->buffers[--g->count];
        } else {
            ++i;
        }
    }
}

static void reset_client(void) {
    for (struct gl_thread *t = gles_thread_list; t; t = t->next) {
        t->active = NULL;
        t->context_token = t->draw_token = t->read_token = 0;
    }
    for (unsigned i = 0; i < GL_CONTEXTS; ++i)
        memset(&contexts[i], 0, sizeof contexts[i]);
    for (unsigned i = 0; i < GL_GROUPS; ++i) {
        if (groups[i].live)
            free_group(&groups[i]);
        memset(&groups[i], 0, sizeof groups[i]);
    }
    used = 0;
    batch_owner = NULL;
    batch_context = batch_draw = batch_read = 0;
}

int gles_egl_create_context(unsigned share, unsigned *token, unsigned *group, unsigned *failure) {
    GL_GUARD;
    if (failure)
        *failure = 0x3003; /* EGL_BAD_ALLOC */
    if (!channel || !token || !group)
        return 0;
    record(OP_CreateContext, 0)->arg[0] = share;
    unsigned ctx = submit();
    unsigned err = channel->failure;
    if (!ctx || channel->length != 4) {
        if (failure)
            *failure = err ? err : 0x3003;
        return 0;
    }
    unsigned gid = 0;
    memcpy(&gid, channel->reply, 4);
    struct client_group *g = new_group(gid);
    if (!g) {
        record(OP_DestroyContext, 0)->arg[0] = ctx;
        submit();
        return 0;
    }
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

int gles_egl_destroy_context(unsigned token, unsigned *failure) {
    GL_GUARD;
    if (failure)
        *failure = 0;
    if (!channel || !token)
        return 1;
    struct client_context *c = state_of(token);
    if (!c)
        return 1;
    record(OP_DestroyContext, 0)->arg[0] = token;
    unsigned result = submit();
    unsigned err = channel->failure;
    if (result != 1 || err) {
        if (failure)
            *failure = err ? err : 0x3003; /* EGL_BAD_ALLOC */
        return 0;
    }
    for (struct gl_thread *t = gles_thread_list; t; t = t->next)
        if (t->active == c) {
            t->active = NULL;
            t->context_token = 0;
        }
    struct client_group *g = group_of(c->group);
    c->live = 0;
    if (g) {
        buffer_gc(g);
        if (--g->refs == 0)
            free_group(g);
    }
    return 1;
}

int gles_egl_create_surface(unsigned width, unsigned height, unsigned window, unsigned *token,
                            unsigned *failure) {
    GL_GUARD;
    if (failure)
        *failure = 0x3003;
    if (!channel || !token || !width || !height)
        return 0;
    unsigned *a = record(OP_CreateSurface, 0)->arg;
    a[0] = width;
    a[1] = height;
    a[2] = window;
    unsigned id = submit();
    unsigned err = channel->failure;
    if (!id) {
        if (failure)
            *failure = err ? err : 0x3003;
        return 0;
    }
    *token = id;
    return 1;
}

void gles_egl_destroy_surface(unsigned token) {
    GL_GUARD;
    if (!channel || !token)
        return;
    record(OP_DestroySurface, 0)->arg[0] = token;
    submit();
}

int gles_egl_make_current(unsigned context, unsigned draw, unsigned read, unsigned *failure) {
    GL_GUARD;
    if (failure)
        *failure = 0x3003;
    if (!channel)
        return 0;
    struct gl_thread *t = gles_thread_state();
    if (context) {
        struct client_context *c = state_of(context);
        if (!c)
            return 0;
        unsigned *a = record(OP_MakeCurrent, 0)->arg;
        a[0] = context;
        a[1] = draw;
        a[2] = read;
        unsigned result = submit();
        unsigned err = channel->failure;
        if (result != 1) {
            if (failure)
                *failure = err ? err : 0x3003;
            return 0;
        }
        t->active = c;
        t->context_token = context;
        t->draw_token = draw;
        t->read_token = read;
    } else {
        unsigned *a = record(OP_MakeCurrent, 0)->arg;
        a[0] = 0;
        a[1] = 0;
        a[2] = 0;
        unsigned result = submit();
        unsigned err = channel->failure;
        if (result != 1) {
            if (failure)
                *failure = err ? err : 0x3003;
            return 0;
        }
        t->active = NULL;
        t->context_token = t->draw_token = t->read_token = 0;
    }
    return 1;
}

int gles_probe_stats(unsigned *client_objects, unsigned *client_bytes,
                     unsigned *worker_objects, unsigned *worker_bytes, unsigned *worker_real) {
    GL_GUARD;
    if (!channel)
        return 0;
    unsigned objects = 0, bytes = 0;
    for (unsigned i = 0; i < GL_GROUPS; ++i) {
        struct client_group *g = &groups[i];
        if (!g->live)
            continue;
        for (unsigned k = 0; k < g->count; ++k) {
            if (!g->buffers[k].named && !g->buffers[k].token)
                continue;
            ++objects;
            bytes += g->buffers[k].size;
        }
    }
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

void gles_egl_release_thread(void) {
    GL_GUARD;
    if (!channel)
        return;
    struct gl_thread *t = gles_thread_state();
    unsigned *a = record(OP_MakeCurrent, 0)->arg;
    a[0] = a[1] = a[2] = 0;
    if (submit() != 1)
        invalid(OP_MakeCurrent);
    t->active = NULL;
    t->context_token = t->draw_token = t->read_token = 0;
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

void glBindBuffer(unsigned target, unsigned id) {
    GL_GUARD;
    struct client_context *c = active_context;
    if (!c || (target != GL_ARRAY_BUFFER && target != GL_ELEMENT_ARRAY_BUFFER)) {
        unsigned *a = record(OP_BindBuffer, 0)->arg;
        a[0] = target;
        a[1] = id;
        return;
    }
    struct client_group *g = group_of(c->group);
    if (!id) {
        if (target == GL_ARRAY_BUFFER)
            c->vertex_buffer = 0;
        else
            c->index_buffer = 0;
        if (g)
            buffer_gc(g);
        unsigned *a = record(OP_BindBuffer, 0)->arg;
        a[0] = target;
        a[1] = 0;
        return;
    }
    if (!g) {
        record_client_error(GL_OUT_OF_MEMORY);
        return;
    }
    int created = 0;
    struct buffer_shadow *b = buffer_by_name(g, id, 0);
    if (!b) {
        b = buffer_by_name(g, id, 1);
        if (!b) {
            record_client_error(GL_OUT_OF_MEMORY);
            return;
        }
        created = 1;
    }
    unsigned token = b->token;
    unsigned *a = record(OP_BindBuffer, 0)->arg;
    a[0] = target;
    a[1] = id;
    submit();
    if (channel->failure) {
        if (created)
            buffer_remove_if_empty(group_of(c->group), token);
        return;
    }
    if (target == GL_ARRAY_BUFFER)
        c->vertex_buffer = token;
    else
        c->index_buffer = token;
    buffer_gc(group_of(c->group));
}

static void deleted_buffers(int count, const unsigned *ids) {
    struct client_context *c = active_context;
    if (!c)
        return;
    struct client_group *g = group_of(c->group);
    if (!g)
        return;
    for (int i = 0; i < count; ++i) {
        unsigned name = ids[i];
        if (!name)
            continue;
        struct buffer_shadow *b = buffer_by_name(g, name, 0);
        if (!b)
            continue;
        unsigned token = b->token;
        b->named = 0;
        if (c->vertex_buffer == token)
            c->vertex_buffer = 0;
        if (c->index_buffer == token)
            c->index_buffer = 0;
        for (unsigned k = 0; k < GL_ATTRS; ++k)
            if (c->attrib[k].buffer == token)
                c->attrib[k].buffer = 0;
    }
    buffer_gc(g);
}

static void enable_array(unsigned index, int enabled) {
    if (index >= GL_ATTRS || !active_context)
        invalid(OP_EnableVertexAttribArray);
    active_context->attrib[index].enabled = enabled;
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
    *pointer = (void *)active_context->attrib[index].pointer;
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

void glVertexAttribPointer(unsigned i, int size, unsigned type, GLboolean normalized,
                           int stride, const void *pointer) {
    GL_GUARD;
    if (i >= GL_ATTRS || size < 1 || size > 4 || !gl_component(type) ||
        stride < 0 || stride > GL_VECTOR || !active_context)
        invalid(OP_VertexAttribPointer);
    struct client_context *c = active_context;
    struct client_attrib *a = &c->attrib[i];
    a->buffer = c->vertex_buffer;
    a->size = size;
    a->type = type;
    a->normalized = normalized;
    a->stride = stride;
    a->pointer = pointer;
    struct client_group *g = group_of(c->group);
    if (g)
        buffer_gc(g);
    unsigned *arg = record(OP_VertexAttribPointer, 0)->arg;
    arg[0] = i;
    arg[1] = a->size;
    arg[2] = a->type;
    arg[3] = a->normalized;
    arg[4] = a->stride;
    arg[5] = a->buffer ? GL_ATTRIB_VBO : GL_ATTRIB_CLIENT_META;
    arg[6] = a->buffer ? (uintptr_t)pointer : 0;
}

static void vertices(unsigned count) {
    prepare_pixmaps();
    if (!active_context)
        return;
    if (!count)
        return;
    for (unsigned i = 0; i < GL_ATTRS; ++i) {
        struct client_attrib *a = &active_context->attrib[i];
        if (!a->enabled || a->buffer)
            continue;
        unsigned size = a->size * gl_component(a->type);
        unsigned step = a->stride ? a->stride : size;
        uint64_t length = (uint64_t)(count - 1) * step + size;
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
        arg[5] = GL_ATTRIB_DATA;
        arg[6] = 0;
    }
}

void glDrawArrays(unsigned mode, int first, int count) {
    GL_GUARD;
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
    GL_GUARD;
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
        if (!b || !b->data || !comp || offset > b->size || bytes > b->size - offset)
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
    GL_GUARD;
    if (n < 0)
        invalid(OP_BufferData);
    unsigned bytes = data ? (unsigned)n : 0;
    if ((uint64_t)(unsigned)n > GL_BATCH || (data && !gl_record_size(bytes))) {
        record_client_error(GL_OUT_OF_MEMORY);
        return;
    }
    struct client_context *c = active_context;
    unsigned token = 0;
    struct client_group *g = NULL;
    struct buffer_shadow *b = NULL;
    if (c && (target == GL_ARRAY_BUFFER || target == GL_ELEMENT_ARRAY_BUFFER)) {
        token = target == GL_ARRAY_BUFFER ? c->vertex_buffer : c->index_buffer;
        g = group_of(c->group);
        b = buffer_of(g, token);
    }
    if (token && b) {
        unsigned char *copy = NULL;
        if (n > 0) {
            copy = client_fault_point("client-buffer-data") ? NULL : malloc((size_t)n);
            if (!copy) {
                record_client_error(GL_OUT_OF_MEMORY);
                return;
            }
            if (data)
                memcpy(copy, data, (size_t)n);
            else
                memset(copy, 0, (size_t)n);
        }
        unsigned *a = send_data(OP_BufferData, bytes, data)->arg;
        a[0] = target;
        a[1] = (unsigned)n;
        a[2] = usage;
        submit();
        if (channel->failure) {
            free(copy);
            return;
        }
        b = buffer_of(group_of(c->group), token);
        if (b) {
            free(b->data);
            b->data = copy;
            b->size = (unsigned)n;
        } else {
            free(copy);
        }
        return;
    }
    unsigned *a = send_data(OP_BufferData, bytes, data)->arg;
    a[0] = target;
    a[1] = (unsigned)n;
    a[2] = usage;
}

void glBufferSubData(unsigned target, GLintptr offset, GLsizeiptr n, const void *data) {
    GL_GUARD;
    if (n < 0 || offset < 0 || (n && !data))
        invalid(OP_BufferSubData);
    unsigned *a = send_data(OP_BufferSubData, (unsigned)n, data)->arg;
    a[0] = target;
    a[1] = (unsigned)offset;
    a[2] = (unsigned)n;
    if (active_context && (target == GL_ARRAY_BUFFER || target == GL_ELEMENT_ARRAY_BUFFER)) {
        unsigned token = target == GL_ARRAY_BUFFER ? active_context->vertex_buffer :
                                                    active_context->index_buffer;
        struct buffer_shadow *b = buffer_of(group_of(active_context->group), token);
        if (b && b->data && (uint64_t)(unsigned)offset + (uint64_t)(unsigned)n <= b->size && n)
            memcpy(b->data + offset, data, (size_t)n);
    }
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
