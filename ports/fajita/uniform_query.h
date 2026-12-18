/* GLES2 uniform element resolution shared by the renderer and host tests.
 * GLES2 reports an array element's components for a location; location
 * numbers are driver assigned, so resolve each candidate element name. */
#ifndef FAJITA_UNIFORM_QUERY_H
#define FAJITA_UNIFORM_QUERY_H
#include <stdio.h>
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

/* Resolve one active uniform entry against a queried location. Returns the
 * number of scalar words written for one element, or zero if the location
 * does not name this uniform (including -1). */
static inline unsigned uniform_element(const char *name, int size, unsigned type, int location,
                                       int (*resolve)(void *, const char *), void *context) {
    if (location < 0 || !name || size < 1)
        return 0;
    unsigned comp = uniform_components(type);
    if (!comp || (unsigned)size > 65536u / comp)
        return 0;
    char base[256];
    size_t length = strlen(name);
    if (length == 0 || length >= sizeof base)
        return 0;
    if (length >= 4 && !strcmp(name + length - 3, "[0]"))
        length -= 3;
    memcpy(base, name, length);
    base[length] = 0;
    if (size == 1) {
        if (resolve(context, name) == location)
            return comp;
        if (length != strlen(name) && resolve(context, base) == location)
            return comp;
        return 0;
    }
    char element[320];
    for (int i = 0; i < size; ++i) {
        int n = snprintf(element, sizeof element, "%s[%d]", base, i);
        if (n < 0 || (size_t)n >= sizeof element)
            return 0;
        if (resolve(context, element) == location)
            return comp;
    }
    return 0;
}
#endif
