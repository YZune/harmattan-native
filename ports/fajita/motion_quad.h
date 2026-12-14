/* Diagnostic only. A shadow strip can have a valid world transform,
 * including x=480 or x=-22, even when the window is almost stationary.
 * Measure the draw of the full upright window, never the strip. Keep
 * subpixel precision until the host measures the end of the easing. */
struct motion_quad {
    int world, distance;
};

static void motion_matrix(struct motion_quad *quad, const void *values) {
    float m[16];
    memcpy(m, values, sizeof m);
    quad->world = 0;
    if (m[0] == 1.f && m[5] == 1.f && m[1] == 0.f && m[4] == 0.f &&
        m[12] == 0.f && m[13] >= -GL_HEIGHT && m[13] <= GL_HEIGHT)
        quad->world = (int)(-m[13] * 1000);
}

static void motion_vertices(struct motion_quad *quad, const void *vertices) {
    const float body[] = {36, 0, 36, GL_HEIGHT, GL_WIDTH, GL_HEIGHT, GL_WIDTH, 0};
    const float full[] = {0, 0, 0, GL_HEIGHT, GL_WIDTH, GL_HEIGHT, GL_WIDTH, 0};
    if (quad->world && (!memcmp(vertices, body, sizeof body) || !memcmp(vertices, full, sizeof full)) &&
        (!quad->distance || abs(quad->world) < abs(quad->distance)))
        quad->distance = quad->world;
}
