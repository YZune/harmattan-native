/* GLES2 uniform element resolution shared by the renderer and host tests.
 * GLES2 reports an array element's components for a location; location
 * numbers are driver assigned, so resolve each candidate element name.
 * Return 1 on a matched element (writing its component count), 0 when the
 * location does not name this uniform, and -1 for internal query failure
 * (unsupported type, size overflow or allocation failure). */
#ifndef FAJITA_UNIFORM_QUERY_H
#define FAJITA_UNIFORM_QUERY_H
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef GL_FLOAT
#define GL_FLOAT 0x1406
#define GL_INT 0x1404
#define GL_BOOL 0x8b56
#define GL_SAMPLER_2D 0x8b5e
#define GL_SAMPLER_CUBE 0x8b60
#define GL_FLOAT_VEC2 0x8b50
#define GL_FLOAT_VEC3 0x8b51
#define GL_FLOAT_VEC4 0x8b52
#define GL_INT_VEC2 0x8b53
#define GL_INT_VEC3 0x8b54
#define GL_INT_VEC4 0x8b55
#define GL_BOOL_VEC2 0x8b57
#define GL_BOOL_VEC3 0x8b58
#define GL_BOOL_VEC4 0x8b59
#define GL_FLOAT_MAT2 0x8b5a
#define GL_FLOAT_MAT3 0x8b5b
#define GL_FLOAT_MAT4 0x8b5c
#endif

static inline unsigned uniform_components(unsigned type) {
    switch (type) {
    case GL_FLOAT: case GL_INT: case GL_BOOL:
    case GL_SAMPLER_2D: case GL_SAMPLER_CUBE: return 1;
    case GL_FLOAT_VEC2: case GL_INT_VEC2: case GL_BOOL_VEC2: return 2;
    case GL_FLOAT_VEC3: case GL_INT_VEC3: case GL_BOOL_VEC3: return 3;
    case GL_FLOAT_VEC4: case GL_INT_VEC4: case GL_BOOL_VEC4: return 4;
    case GL_FLOAT_MAT2: return 4;
    case GL_FLOAT_MAT3: return 9;
    case GL_FLOAT_MAT4: return 16;
    default: return 0;
    }
}

/* Build prefix + "[" + index + "]" + suffix. Prefix and suffix come from
 * the active uniform name, with the selected "[0]" removed. */
static inline char *uniform_name(char *buffer, size_t capacity, size_t prefix,
                                 const char *suffix, int index) {
    int n = snprintf(buffer + prefix, capacity - prefix, "[%d]%s", index, suffix);
    return n >= 0 && (size_t)n < capacity - prefix ? buffer : NULL;
}

static inline int uniform_resolve_match(int (*resolve)(void *, const char *), void *context,
                                        const char *name, int location, unsigned words,
                                        unsigned *result) {
    if (resolve(context, name) == location) {
        *result = words;
        return 1;
    }
    return 0;
}

static inline int uniform_match(const char *name, int size, unsigned type, int location,
                                int (*resolve)(void *, const char *), void *context,
                                unsigned *words) {
    if (!words || !name || !resolve)
        return -1;
    *words = 0;
    if (location < 0)
        return 0;
    if (size < 1)
        return -1;
    unsigned comp = uniform_components(type);
    if (!comp || (unsigned)size > 65536u / comp)
        return -1;
    size_t length = strlen(name);
    if (!length)
        return -1;

    /* Collect the first and last "[0]" positions. Structure arrays and
     * member arrays use different dimensions; resolve both variants. */
    const char *first = strstr(name, "[0]");
    const char *last = NULL;
    if (first) {
        const char *scan = first;
        while ((scan = strstr(scan, "[0]"))) {
            last = scan;
            scan += 3;
        }
    }
    if (size == 1) {
        int matched = uniform_resolve_match(resolve, context, name, location, comp, words);
        if (matched)
            return matched;
        if (first) {
            size_t pre = (size_t)(first - name);
            const char *suffix = first + 3;
            size_t suf = strlen(suffix);
            char *base = malloc(pre + suf + 1);
            if (!base)
                return -1;
            memcpy(base, name, pre);
            memcpy(base + pre, suffix, suf + 1);
            matched = uniform_resolve_match(resolve, context, base, location, comp, words);
            free(base);
            if (matched)
                return matched;
        }
        return 0;
    }

    /* One storage for all candidate names. The longest variant keeps the
     * whole active name and replaces one three-byte token with an index. */
    size_t cap = length + 32;
    char *buffer = malloc(cap);
    if (!buffer)
        return -1;
    if (first) {
        const char *token_offsets[8];
        unsigned tokens = 0;
        for (const char *scan = first; scan && tokens < 8;
             scan = strstr(scan + 3, "[0]"))
            token_offsets[tokens++] = scan;
        if (tokens > 1) {
            uint64_t total = 1;
            int overflow = 0;
            for (unsigned d = 0; d < tokens; ++d) {
                if ((uint64_t)size > 4096 / total) {
                    overflow = 1;
                    break;
                }
                total *= (uint64_t)size;
            }
            if (!overflow) {
                for (uint64_t combo = 0; combo < total; ++combo) {
                    uint64_t digit = combo;
                    size_t out = 0;
                    size_t last_end = 0;
                    int failed = 0;
                    for (unsigned d = 0; d < tokens; ++d) {
                        size_t pos = (size_t)(token_offsets[d] - name);
                        size_t seg = pos + 3 - last_end;
                        if (out + seg + 12 >= cap) {
                            failed = 1;
                            break;
                        }
                        memcpy(buffer + out, name + last_end, seg - 3);
                        out += seg - 3;
                        int n = snprintf(buffer + out, cap - out, "[%d]", (int)(digit % (uint64_t)size));
                        if (n < 0 || (size_t)n >= cap - out) {
                            failed = 1;
                            break;
                        }
                        out += (size_t)n;
                        digit /= (uint64_t)size;
                        last_end = pos + 3;
                    }
                    if (failed)
                        continue;
                    size_t tail = length - last_end;
                    if (out + tail + 1 >= cap)
                        continue;
                    memcpy(buffer + out, name + last_end, tail);
                    buffer[out + tail] = 0;
                    if (uniform_resolve_match(resolve, context, buffer, location, comp, words)) {
                        free(buffer);
                        return 1;
                    }
                }
            }
        }
        size_t pre = (size_t)(first - name);
        const char *suffix = first + 3;
        memcpy(buffer, name, pre);
        for (int i = 0; i < size; ++i) {
            if (!uniform_name(buffer, cap, pre, suffix, i)) {
                free(buffer);
                return -1;
            }
            if (uniform_resolve_match(resolve, context, buffer, location, comp, words)) {
                free(buffer);
                return 1;
            }
        }
        if (last != first) {
            pre = (size_t)(last - name);
            suffix = last + 3;
            memcpy(buffer, name, pre);
            for (int i = 0; i < size; ++i) {
                if (!uniform_name(buffer, cap, pre, suffix, i)) {
                    free(buffer);
                    return -1;
                }
                if (uniform_resolve_match(resolve, context, buffer, location, comp, words)) {
                    free(buffer);
                    return 1;
                }
            }
        }
    } else {
        /* Be tolerant of drivers that omit the [0] suffix. */
        memcpy(buffer, name, length);
        for (int i = 0; i < size; ++i) {
            if (!uniform_name(buffer, cap, length, "", i)) {
                free(buffer);
                return -1;
            }
            if (uniform_resolve_match(resolve, context, buffer, location, comp, words)) {
                free(buffer);
                return 1;
            }
        }
    }
    free(buffer);
    return 0;
}
#endif
