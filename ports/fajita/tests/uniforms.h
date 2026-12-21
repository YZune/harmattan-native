// SPDX-License-Identifier: GPL-2.0-or-later
/* Program locations are opaque, even for successive matrix elements. */
static const struct {
    const char *name;
    int32_t size;
    uint32_t kind;
    int32_t location, expected;
} uniform_cases[] = {
    {"u", 1, 0x1406, 3, 1},
    {"u", 1, 0x1406, 4, 0},
    {"v", 1, 0x8b52, 7, 4},
    {"b", 1, 0x8b56, 8, 1},
    {"one[0]", 1, 0x1406, 9, 1},
    {"arr[0]", 3, 0x1406, 10, 1},
    {"arr[0]", 3, 0x1406, 11, 1},
    {"arr[0]", 3, 0x1406, 12, 1},
    {"arr[0]", 3, 0x1406, 13, 0},
    {"varr[0]", 2, 0x8b52, 20, 4},
    {"varr[0]", 2, 0x8b52, 21, 4},
    {"m[0]", 1, 0x8b5a, 30, 4},
    {"mat[0]", 2, 0x8b5c, 30, 0},
    {"mat[0]", 2, 0x8b5c, 38, 16},
    {"mat[0]", 2, 0x8b5c, 34, 16},
    {"mat[0]", 2, 0x8b5c, 35, 0},
    {"scalar", 1, 0x1406, 50, 1},
    {"scalar", 1, 0x1406, -1, 0},
    {"missing", 1, 0x1406, 1, 0},
    {"s.a", 1, 0x1406, 60, 1},
    {"lights[0].pos", 2, 0x8b52, 71, 4},
    {"s[0].member", 2, 0x8b52, 81, 4},
    {"s[0].arr[0]", 2, 0x8b52, 91, 4},
    {"s[0].arr[0]", 2, 0x8b52, 93, 4},
    {"nested[0].inner[0]", 2, 0x8b52, 111, 4},
    {"nested[0].inner[0]", 2, 0x8b52, 113, 4},
    {"long_uniform_name________________________", 1, 0x1406, 100, 1},
    {"long_uniform_name________________________[0]", 2, 0x1406, 101, 1},
    {"u", 1, 0x9999, 3, UNIFORM_INVALID},
    {"u", 0, 0x1406, 3, UNIFORM_INVALID},
    {"u", 1, 0x1406, 0x7fffffff, 0},
};
static unsigned uniform_case;

static struct active_uniform active_uniform(uint32_t program, uint32_t index,
                                             uint32_t capacity, char *name) {
    assert(program == 17 && !index);
    const char *key = uniform_cases[uniform_case].name;
    size_t length = strlen(key);
    assert(length < capacity);
    memcpy(name, key, length + 1);
    return (struct active_uniform){(int32_t)length, uniform_cases[uniform_case].size,
                                   uniform_cases[uniform_case].kind};
}

static int32_t resolve_uniform(uint32_t program, const char *name) {
    assert(program == 17);
    static const struct { const char *key; int32_t location; } table[] = {
        {"u", 3}, {"v", 7}, {"b", 8},
        {"one[0]", 9}, {"arr[0]", 10}, {"arr[1]", 11},
        {"arr[2]", 12}, {"varr[0]", 20}, {"varr[1]", 21},
        {"m[0]", 30}, {"mat[0]", 34}, {"mat[1]", 38},
        {"scalar", 50}, {"scalar[0]", 50}, {"s.a", 60},
        {"s.member", 61}, {"lights[0].pos", 70}, {"lights[1].pos", 71},
        {"s[0].member", 80}, {"s[1].member", 81}, {"s[0].arr[0]", 90},
        {"s[0].arr[1]", 91}, {"s[1].arr[0]", 92}, {"s[1].arr[1]", 93},
        {"long_uniform_name________________________", 100},
        {"long_uniform_name________________________[0]", 100},
        {"long_uniform_name________________________[1]", 101},
        {"nested[0].inner[0]", 110}, {"nested[1].inner[0]", 111}, {"nested[0].inner[1]", 112},
        {"nested[1].inner[1]", 113},
    };
    for (unsigned i = 0; i < sizeof table / sizeof *table; ++i)
        if (!strcmp(table[i].key, name))
            return table[i].location;
    return -1;
}

static void uniforms(void) {
    for (uniform_case = 0; uniform_case < sizeof uniform_cases / sizeof *uniform_cases; ++uniform_case) {
        int32_t location = uniform_cases[uniform_case].location;
        assert(gles_uniform_words(17, location, 1, 128, active_uniform, resolve_uniform, false) ==
               uniform_cases[uniform_case].expected);
        if (!strcmp(uniform_cases[uniform_case].name, "mat[0]"))
            assert(gles_uniform_words(17, location, 1, 128, active_uniform, resolve_uniform, true) ==
                   UNIFORM_NO_MEMORY);
    }
}
