/* ARM32 application-level GLES2 diagnostic. Compiled only for --probe appgl. */
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <GLES2/gl2.h>
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/wait.h>
#include <pthread.h>
#include <sys/time.h>

#define W 854
#define H 480

static int stage;
static void screen_ready(int ok) {
    if (!ok) {
        printf("APPGLTEST result=failed stage=%d\n", stage);
        fflush(stdout);
        sleep(21);
        exit(1);
    }
}

static GLuint make_shader(GLenum kind, const char *source) {
    GLuint shader = glCreateShader(kind);
    glShaderSource(shader, 1, &source, NULL);
    glCompileShader(shader);
    GLint ok = 0;
    glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[512];
        GLint n = 0;
        glGetShaderInfoLog(shader, sizeof log, &n, log);
        printf("APPGLTEST shader_error=%s\n", log);
        fflush(stdout);
        screen_ready(0);
    }
    return shader;
}

static unsigned char pixels[64*64*4];

static void fill_texture(int seed) {
    for (int y = 0; y < 64; ++y)
        for (int x = 0; x < 64; ++x) {
            unsigned char *p = pixels + (y*64 + x)*4;
            int check = ((x ^ y) & 8) != 0;
            p[0] = (unsigned char)(check ? 240 : 30 + seed);
            p[1] = (unsigned char)((x * 4 + seed) & 255);
            p[2] = (unsigned char)(check ? 60 : 200 - seed);
            p[3] = 255;
        }
}


static const GLfloat quad[] = {
    -1.0f, -1.0f, 0.0f, 1.0f,
     1.0f, -1.0f, 1.0f, 1.0f,
    -1.0f,  1.0f, 0.0f, 0.0f,
     1.0f,  1.0f, 1.0f, 0.0f,
};

static int nearf(float a, float b) {
    float d = a - b;
    return d < 0.001f && d > -0.001f;
}

static int guards_ok(const GLfloat *values, int used, int total) {
    for (int i = used; i < total; ++i)
        if (values[i] != -777.0f)
            return 0;
    return 1;
}

static int guards_ok_int(const GLint *values, int used, int total) {
    for (int i = used; i < total; ++i)
        if (values[i] != -777)
            return 0;
    return 1;
}

#define REQUIRE(c, label) do { if (!(c)) { \
    printf("APPGLTEST uniform_failed_check=%s\n", label); fflush(stdout); return 0; \
} } while (0)

static void fault_file(const char *name, int present);

/* Exercise variable replies and a recoverable failure in the same worker.
 * The first shader starts with "attribute" and the program has two shaders. */
static int test_protocol(GLuint program, GLuint vertex) {
    char text[8] = ".......";
    GLsizei n = -1;
    glGetShaderSource(vertex, 5, &n, text);
    if (n != 4 || memcmp(text, "attr\0..", sizeof text))
        return 0;
    glGetShaderSource(vertex, 0, &n, text);
    if (n || memcmp(text, "attr\0..", sizeof text))
        return 0;
    GLuint ids[2] = {0, 0x12345678};
    glGetAttachedShaders(program, 1, &n, ids);
    if (n != 1 || !ids[0] || ids[1] != 0x12345678 || glGetError() != GL_NO_ERROR)
        return 0;

    /* Queue a native GL error before failing both a blob and a scalar
     * query. No client output may be published, and OOM is reported once. */
    GLint size = -1;
    GLenum type = 0;
    n = -1;
    fault_file("query-target", 1);
    glEnable(0x7fffffff);
    glGetActiveUniform(program, 0, sizeof text, &n, &size, &type, text);
    GLint location = glGetUniformLocation(program, "tint");
    fault_file("query-target", 0);
    if (n != -1 || size != -1 || type || memcmp(text, "attr\0..", sizeof text) || location != -1 ||
        glGetError() != GL_INVALID_ENUM || glGetError() != GL_OUT_OF_MEMORY || glGetError() != GL_NO_ERROR)
        return 0;
    glGetActiveUniform(program, 0, 1, &n, &size, &type, text);
    return !n && size > 0 && type && !text[0] && text[1] == 't' &&
           glGetUniformLocation(program, "tint") >= 0 && glGetError() == GL_NO_ERROR;
}

static int test_uniforms(void) {
    static const char uvs[] =
        "attribute vec2 pos;\n"
        "uniform float u_scalar;\n"
        "uniform vec4 u_vec;\n"
        "uniform ivec2 u_ivec;\n"
        "uniform float u_arr[3];\n"
        "uniform vec4 u_varr[2];\n"
        "uniform mat2 u_m2;\n"
        "uniform mat4 u_marr[2];\n"
        "uniform bool u_flag;\n"
        "varying vec4 v;\n"
        "void main() {\n"
        "  v = vec4(u_scalar, u_vec.x, u_vec.y, u_vec.z);\n"
        "  v += vec4(float(u_ivec.x), float(u_ivec.y), u_arr[1], u_arr[2]);\n"
        "  v += vec4(u_varr[0].x, u_varr[1].y, u_m2[0][0], u_marr[0][0][0]);\n"
        "  v += vec4(u_marr[1][1][1], u_flag ? 1.0 : 0.0, u_vec.w, u_arr[0]);\n"
        "  gl_Position = vec4(pos + v.xy * 0.00001, 0.0, 1.0);\n"
        "}\n";
    static const char ufs[] =
        "precision mediump float;\nvarying vec4 v;\nvoid main() { gl_FragColor = v; }\n";
    GLuint vs = make_shader(GL_VERTEX_SHADER, uvs);
    GLuint fs = make_shader(GL_FRAGMENT_SHADER, ufs);
    GLuint program = glCreateProgram();
    glAttachShader(program, vs);
    glAttachShader(program, fs);
    glBindAttribLocation(program, 0, "pos");
    glLinkProgram(program);
    GLint linked = 0;
    glGetProgramiv(program, GL_LINK_STATUS, &linked);
    if (!linked) {
        char log[512];
        GLint n = 0;
        glGetProgramInfoLog(program, sizeof log, &n, log);
        printf("APPGLTEST uniform_link_error=%s\n", log);
        fflush(stdout);
        return 0;
    }
    glUseProgram(program);
    int ok = 1;
    GLint scalar = glGetUniformLocation(program, "u_scalar");
    GLint vec = glGetUniformLocation(program, "u_vec");
    GLint ivec = glGetUniformLocation(program, "u_ivec");
    GLint arr = glGetUniformLocation(program, "u_arr");
    GLint varr = glGetUniformLocation(program, "u_varr");
    GLint m2 = glGetUniformLocation(program, "u_m2");
    GLint marr = glGetUniformLocation(program, "u_marr");
    GLint flag = glGetUniformLocation(program, "u_flag");
    printf("APPGLTEST uniform_locations scalar=%d vec=%d ivec=%d arr=%d varr=%d m2=%d marr=%d flag=%d\n",
           scalar, vec, ivec, arr, varr, m2, marr, flag);
    fflush(stdout);
    REQUIRE(scalar >= 0 && vec >= 0 && ivec >= 0 && arr >= 0 && varr >= 0 &&
            m2 >= 0 && marr >= 0 && flag >= 0, "locations");
    GLfloat arr_values[3] = {7.0f, 8.0f, 9.0f};
    GLfloat varr_values[8] = {10, 11, 12, 13, 14, 15, 16, 17};
    GLfloat m2_values[4] = {1, 2, 3, 4};
    GLfloat marr_values[32];
    for (int i = 0; i < 32; ++i)
        marr_values[i] = (GLfloat)(i+1);
    glUniform1f(scalar, 2.5f);
    glUniform4f(vec, 1.0f, 2.0f, 3.0f, 4.0f);
    GLint ints[2] = {5, 6};
    glUniform2iv(ivec, 1, ints);
    glUniform1fv(arr, 3, arr_values);
    glUniform4fv(varr, 2, varr_values);
    glUniformMatrix2fv(m2, 1, GL_FALSE, m2_values);
    glUniformMatrix4fv(marr, 2, GL_FALSE, marr_values);
    glUniform1i(flag, 1);
    GLenum initial_error = glGetError();
    REQUIRE(initial_error == GL_NO_ERROR, "upload_error");
    GLfloat out[20];
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(program, scalar, out);
    REQUIRE(nearf(out[0], 2.5f), "scalar_value");
    REQUIRE(guards_ok(out, 1, 20), "scalar_guard");
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(program, vec, out);
    REQUIRE(nearf(out[0], 1.0f) && nearf(out[1], 2.0f) && nearf(out[2], 3.0f) &&
            nearf(out[3], 4.0f), "vec_value");
    REQUIRE(guards_ok(out, 4, 20), "vec_guard");
    GLint iout[4];
    for (int i = 0; i < 4; ++i) iout[i] = -777;
    glGetUniformiv(program, ivec, iout);
    REQUIRE(iout[0] == 5 && iout[1] == 6, "ivec_value");
    REQUIRE(guards_ok_int(iout, 2, 4), "ivec_guard");
    for (int i = 0; i < 4; ++i) iout[i] = -777;
    glGetUniformiv(program, flag, iout);
    REQUIRE(iout[0] == 1, "bool_value");
    REQUIRE(guards_ok_int(iout, 1, 4), "bool_guard");
    /* Fail while constructing an element name, after active-uniform
     * enumeration has started. Each query must recover on the same worker. */
    GLint element = glGetUniformLocation(program, "u_arr[2]");
    REQUIRE(element >= 0 && glGetError() == GL_NO_ERROR, "candidate_location");
    for (int j = 0; j < 20; ++j) out[j] = -777.0f;
    fault_file("uniform-candidate", 1);
    glGetUniformfv(program, element, out);
    fault_file("uniform-candidate", 0);
    REQUIRE(glGetError() == GL_OUT_OF_MEMORY && guards_ok(out, 0, 20), "candidate_float_oom");
    glGetUniformfv(program, element, out);
    REQUIRE(glGetError() == GL_NO_ERROR && nearf(out[0], 9.0f) && guards_ok(out, 1, 20),
            "candidate_float_recover");
    for (int j = 0; j < 4; ++j) iout[j] = -777;
    fault_file("uniform-candidate", 1);
    glGetUniformiv(program, element, iout);
    fault_file("uniform-candidate", 0);
    REQUIRE(glGetError() == GL_OUT_OF_MEMORY && guards_ok_int(iout, 0, 4), "candidate_int_oom");
    glGetUniformiv(program, element, iout);
    REQUIRE(glGetError() == GL_NO_ERROR && iout[0] == 9 && guards_ok_int(iout, 1, 4),
            "candidate_int_recover");
    /* Arrays: each location returns its own element only. */
    const char *arr_names[3] = {"u_arr[0]", "u_arr[1]", "u_arr[2]"};
    for (int i = 0; i < 3; ++i) {
        GLint loc = glGetUniformLocation(program, arr_names[i]);
        REQUIRE(loc >= 0, "arr_element_location");
        for (int j = 0; j < 20; ++j) out[j] = -777.0f;
        glGetUniformfv(program, loc, out);
        if (!nearf(out[0], arr_values[i]) || !guards_ok(out, 1, 20)) {
            printf("APPGLTEST uniform_failed_check=arr_element_%d loc=%d got=%g guard_ok=%d\n",
                   i, loc, out[0], guards_ok(out, 1, 20));
            fflush(stdout);
            return 0;
        }
    }
    const char *varr_names[2] = {"u_varr[0]", "u_varr[1]"};
    for (int i = 0; i < 2; ++i) {
        GLint loc = glGetUniformLocation(program, varr_names[i]);
        REQUIRE(loc >= 0, "varr_element_location");
        for (int j = 0; j < 20; ++j) out[j] = -777.0f;
        glGetUniformfv(program, loc, out);
        int values_ok = 1;
        for (int c = 0; c < 4; ++c)
            values_ok = values_ok && nearf(out[c], varr_values[i*4+c]);
        if (!values_ok || !guards_ok(out, 4, 20)) {
            printf("APPGLTEST uniform_failed_check=varr_element_%d loc=%d got=%g,%g,%g,%g guard_ok=%d\n",
                   i, loc, out[0], out[1], out[2], out[3], guards_ok(out, 4, 20));
            fflush(stdout);
            return 0;
        }
    }
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(program, m2, out);
    int m2_ok = 1;
    for (int c = 0; c < 4; ++c)
        m2_ok = m2_ok && nearf(out[c], m2_values[c]);
    if (!m2_ok || !guards_ok(out, 4, 20)) {
        printf("APPGLTEST uniform_failed_check=m2 loc=%d got=%g,%g,%g,%g guard_ok=%d\n",
               m2, out[0], out[1], out[2], out[3], guards_ok(out, 4, 20));
        fflush(stdout);
        return 0;
    }
    const char *marr_names[2] = {"u_marr[0]", "u_marr[1]"};
    for (int i = 0; i < 2; ++i) {
        GLint loc = glGetUniformLocation(program, marr_names[i]);
        REQUIRE(loc >= 0, "marr_element_location");
        for (int j = 0; j < 20; ++j) out[j] = -777.0f;
        glGetUniformfv(program, loc, out);
        int values_ok = 1;
        for (int c = 0; c < 16; ++c)
            values_ok = values_ok && nearf(out[c], marr_values[i*16+c]);
        if (!values_ok || !guards_ok(out, 16, 20)) {
            printf("APPGLTEST uniform_failed_check=marr_element_%d loc=%d got=%g,%g guard_ok=%d\n",
                   i, loc, out[0], out[1], guards_ok(out, 16, 20));
            fflush(stdout);
            return 0;
        }
    }
    GLint bad = glGetUniformLocation(program, "missing_uniform");
    REQUIRE(bad == -1, "missing_location");
    for (int j = 0; j < 20; ++j) out[j] = -777.0f;
    glGetUniformfv(program, bad, out);
    REQUIRE(guards_ok(out, 0, 20), "missing_guard");
    GLenum invalid_error = glGetError();
    REQUIRE(invalid_error == GL_INVALID_OPERATION, "missing_error");
    for (int j = 0; j < 20; ++j) out[j] = -777.0f;
    glGetUniformfv(program, 9999, out);
    REQUIRE(guards_ok(out, 0, 20), "out_of_range_guard");
    GLenum range_error = glGetError();
    REQUIRE(range_error == GL_INVALID_OPERATION, "out_of_range_error");
    glUseProgram(0);
    glDeleteProgram(program);
    glDeleteShader(vs);
    glDeleteShader(fs);
    GLenum final_error = glGetError();
    REQUIRE(final_error == GL_NO_ERROR, "final_error");
    return ok;
}

static int read_target_nonempty(int x, int y) {
    unsigned char px[4] = {0, 0, 0, 0};
    glReadPixels(x, y, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, px);
    return (int)px[0] + (int)px[1] + (int)px[2] > 20;
}

static int test_buffers(GLuint prog, GLuint tex, GLint tint_loc, GLint tex_loc) {
    int ok = 1;
    GLuint fbo = 0, target = 0;
    glGenTextures(1, &target);
    glBindTexture(GL_TEXTURE_2D, target);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 64, 64, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, target, 0);
    ok = ok && glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    glViewport(0, 0, 64, 64);
    glUseProgram(prog);
    glUniform4f(tint_loc, 1.0f, 1.0f, 1.0f, 1.0f);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tex);
    glUniform1i(tex_loc, 0);
    glEnableVertexAttribArray(0);
    glEnableVertexAttribArray(1);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);

    /* VBO draw, delete the bound VBO, and continue with client arrays. */
    GLuint vbo = 0;
    glGenBuffers(1, &vbo);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBufferData(GL_ARRAY_BUFFER, (GLsizeiptr)sizeof quad, quad, GL_STATIC_DRAW);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 16, (const void *)0);
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 16, (const void *)8);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    ok = ok && read_target_nonempty(32, 32);
    glDeleteBuffers(1, &vbo);
    GLint binding = -1;
    glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &binding);
    ok = ok && binding == 0 && !glIsBuffer(vbo);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 16, quad);
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 16, quad + 2);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    ok = ok && read_target_nonempty(32, 32);

    /* Mixed VBO and client arrays, then delete the referenced VBO. */
    GLuint v2 = 0;
    glGenBuffers(1, &v2);
    glBindBuffer(GL_ARRAY_BUFFER, v2);
    glBufferData(GL_ARRAY_BUFFER, (GLsizeiptr)sizeof quad, quad, GL_STATIC_DRAW);
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 16, (const void *)8);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 16, quad);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    ok = ok && read_target_nonempty(32, 32);
    glBindBuffer(GL_ARRAY_BUFFER, v2);
    glDeleteBuffers(1, &v2);
    binding = -1;
    glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &binding);
    ok = ok && binding == 0 && !glIsBuffer(v2);
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 16, quad + 2);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    ok = ok && read_target_nonempty(32, 32);

    /* Buffer name reuse after deletion. */
    GLuint v3 = 0;
    glGenBuffers(1, &v3);
    glBindBuffer(GL_ARRAY_BUFFER, v3);
    glBufferData(GL_ARRAY_BUFFER, (GLsizeiptr)sizeof quad, quad, GL_STATIC_DRAW);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 16, (const void *)0);
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 16, (const void *)8);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    ok = ok && read_target_nonempty(32, 32);

    /* Index buffer deletion and client index arrays, then name reuse. */
    static const GLubyte indices[4] = {0, 1, 2, 3};
    GLuint ibo = 0;
    glGenBuffers(1, &ibo);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ibo);
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, 4, indices, GL_STATIC_DRAW);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)0);
    ok = ok && read_target_nonempty(32, 32);
    glDeleteBuffers(1, &ibo);
    GLint ebinding = -1;
    glGetIntegerv(GL_ELEMENT_ARRAY_BUFFER_BINDING, &ebinding);
    ok = ok && ebinding == 0 && !glIsBuffer(ibo);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, indices);
    ok = ok && read_target_nonempty(32, 32);
    GLuint ibo2 = 0;
    glGenBuffers(1, &ibo2);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ibo2);
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, 4, indices, GL_STATIC_DRAW);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)0);
    ok = ok && read_target_nonempty(32, 32);
    glDeleteBuffers(1, &ibo2);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, 0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glDisableVertexAttribArray(0);
    glDisableVertexAttribArray(1);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glViewport(0, 0, W, H);
    glDeleteFramebuffers(1, &fbo);
    glDeleteTextures(1, &target);
    ok = ok && glGetError() == GL_NO_ERROR;
    return ok;
}

static void draw_final(GLuint prog, GLuint vbo, GLuint tex, GLuint color,
                       GLint tint_loc, GLint tex_loc) {
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glEnableVertexAttribArray(0);
    glEnableVertexAttribArray(1);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 16, (const void *)0);
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 16, (const void *)8);
    glUseProgram(prog);
    glUniform4f(tint_loc, 0.9f, 0.8f, 1.0f, 1.0f);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tex);
    glUniform1i(tex_loc, 0);
    glViewport(0, 0, W, H);
    glClearColor(0.05f, 0.07f, 0.09f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glBindTexture(GL_TEXTURE_2D, color);
    glViewport(32, 32, 240, 240);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glViewport(0, 0, W, H);
    glDisableVertexAttribArray(0);
    glDisableVertexAttribArray(1);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glUseProgram(0);
}

static Window make_window(Display *dpy, Window root, Window *out) {
    Window win = XCreateSimpleWindow(dpy, root, 0, 0, W, H, 0, 0, 0);
    XClassHint hint = { .res_name = "appgl-test", .res_class = "Appgl-test" };
    XSetClassHint(dpy, win, &hint);
    XStoreName(dpy, win, "appgl-test");
    XSelectInput(dpy, win, ExposureMask | StructureNotifyMask | KeyPressMask);
    Atom pid_atom = XInternAtom(dpy, "_NET_WM_PID", False);
    unsigned long pid_value = (unsigned long)getpid();
    XChangeProperty(dpy, win, pid_atom, XA_CARDINAL, 32, PropModeReplace,
                    (unsigned char *)&pid_value, 1);
    XMapWindow(dpy, win);
    XSync(dpy, False);
    /* Let mcompositor observe and name this transient test window before
     * the test moves on; otherwise a mapped window can disappear before
     * its first compositor frame. */
    usleep(300000);
    if (out)
        *out = win;
    return win;
}

static int test_lifecycle(Display *dpy, Window root, EGLDisplay egld, EGLConfig config,
                          EGLContext ctx, EGLSurface *surface_io, Window win,
                          GLuint prog, GLuint vbo, GLuint tex, GLuint color,
                          GLint tint_loc, GLint tex_loc) {
    int ok = 1;
    EGLSurface surface = *surface_io;
    /* Destroy the first surface; stale handles must fail safely. */
    ok = ok && eglMakeCurrent(egld, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(egld, surface);
    ok = ok && !eglMakeCurrent(egld, surface, surface, ctx);
    ok = ok && !eglSwapBuffers(egld, surface);
    (void)eglGetError();
    surface = eglCreateWindowSurface(egld, config, (EGLNativeWindowType)win, NULL);
    ok = ok && surface != EGL_NO_SURFACE &&
         eglMakeCurrent(egld, surface, surface, ctx);
    draw_final(prog, vbo, tex, color, tint_loc, tex_loc);
    ok = ok && eglSwapBuffers(egld, surface);

    /* A second context handle (sharing the worker context) can be bound. */
    static const EGLint ctx_attrs[] = { EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE };
    EGLContext second = eglCreateContext(egld, config, ctx, ctx_attrs);
    ok = ok && second != EGL_NO_CONTEXT &&
         eglMakeCurrent(egld, surface, surface, second) &&
         eglGetCurrentContext() == second &&
         eglMakeCurrent(egld, surface, surface, ctx) &&
         eglGetCurrentContext() == ctx &&
         eglDestroyContext(egld, second) &&
         !eglMakeCurrent(egld, surface, surface, second) &&
         !eglQueryContext(egld, second, EGL_CONFIG_ID, &(EGLint){0});
    (void)eglGetError();

    /* Pbuffer lifetime and unsupported swap. */
    const EGLint pb_attrs[] = { EGL_WIDTH, 64, EGL_HEIGHT, 64, EGL_NONE };
    EGLSurface pbuf = eglCreatePbufferSurface(egld, config, pb_attrs);
    EGLint pw = 0, ph = 0;
    ok = ok && pbuf != EGL_NO_SURFACE &&
         eglQuerySurface(egld, pbuf, EGL_WIDTH, &pw) &&
         eglQuerySurface(egld, pbuf, EGL_HEIGHT, &ph) && pw == 64 && ph == 64 &&
         eglMakeCurrent(egld, pbuf, pbuf, ctx) &&
         !eglSwapBuffers(egld, pbuf) && eglGetError() == EGL_BAD_SURFACE &&
         eglMakeCurrent(egld, surface, surface, ctx) &&
         eglDestroySurface(egld, pbuf) && !eglQuerySurface(egld, pbuf, EGL_WIDTH, &pw);
    (void)eglGetError();

    /* Release and rebind the current thread state. */
    ok = ok && eglReleaseThread() && eglGetCurrentContext() == EGL_NO_CONTEXT &&
         eglGetCurrentSurface(EGL_DRAW) == EGL_NO_SURFACE &&
         eglMakeCurrent(egld, surface, surface, ctx);
    draw_final(prog, vbo, tex, color, tint_loc, tex_loc);
    ok = ok && eglSwapBuffers(egld, surface);

    /* A second X window uses a fresh surface while the first remains alive. */
    Window win2 = make_window(dpy, root, NULL);
    EGLSurface surface2 = eglCreateWindowSurface(egld, config, (EGLNativeWindowType)win2, NULL);
    ok = ok && surface2 != EGL_NO_SURFACE &&
         eglMakeCurrent(egld, surface2, surface2, ctx);
    draw_final(prog, vbo, tex, color, tint_loc, tex_loc);
    ok = ok && eglSwapBuffers(egld, surface2);
    ok = ok && eglMakeCurrent(egld, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT) &&
         eglDestroySurface(egld, surface2);
    XDestroyWindow(dpy, win2);
    XSync(dpy, False);
    ok = ok && eglMakeCurrent(egld, surface, surface, ctx);
    draw_final(prog, vbo, tex, color, tint_loc, tex_loc);
    ok = ok && eglSwapBuffers(egld, surface);
    *surface_io = surface;
    return ok && glGetError() == GL_NO_ERROR;
}


static EGLContext make_context(EGLDisplay d, EGLConfig config, EGLContext share) {
    static const EGLint attrs[] = { EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE };
    return eglCreateContext(d, config, share, attrs);
}

static EGLSurface make_pbuffer(EGLDisplay d, EGLConfig config, int w, int h) {
    const EGLint attrs[] = { EGL_WIDTH, w, EGL_HEIGHT, h, EGL_NONE };
    return eglCreatePbufferSurface(d, config, attrs);
}

static int read_rgba(int x, int y, unsigned char out[4]) {
    memset(out, 0, 4);
    glReadPixels(x, y, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, out);
    return out[0] || out[1] || out[2] || out[3];
}

static int pixel_eq(const unsigned char p[4], int r, int g, int b, int a) {
    return p[0] == r && p[1] == g && p[2] == b && p[3] == a;
}

static GLuint make_color_program(GLint *loc) {
    static const char vs_src[] =
        "attribute vec2 pos;\nvoid main() { gl_Position = vec4(pos, 0.0, 1.0); }\n";
    static const char fs_src[] =
        "precision mediump float;\nuniform vec4 color;\n"
        "void main() { gl_FragColor = color; }\n";
    GLuint vs = make_shader(GL_VERTEX_SHADER, vs_src);
    GLuint fs = make_shader(GL_FRAGMENT_SHADER, fs_src);
    GLuint prog = glCreateProgram();
    glAttachShader(prog, vs);
    glAttachShader(prog, fs);
    glBindAttribLocation(prog, 0, "pos");
    glLinkProgram(prog);
    GLint linked = 0;
    glGetProgramiv(prog, GL_LINK_STATUS, &linked);
    if (!linked) {
        char log[512];
        GLint n = 0;
        glGetProgramInfoLog(prog, sizeof log, &n, log);
        printf("APPGLTEST color_link_error=%s\n", log);
        fflush(stdout);
        return 0;
    }
    if (loc)
        *loc = glGetUniformLocation(prog, "color");
    glDeleteShader(vs);
    glDeleteShader(fs);
    return prog;
}

static int test_uniforms_extended(void) {
    char longname[200];
    const char *prefix = "u_long_name_";
    strcpy(longname, prefix);
    size_t len = strlen(longname);
    while (len < 160)
        longname[len++] = 'x';
    longname[len] = 0;
    char vs_src[2048];
    snprintf(vs_src, sizeof vs_src,
        "attribute vec2 pos;\n"
        "uniform float %s;\n"
        "uniform bool u_bool;\n"
        "struct Inner { float a; vec2 b; };\n"
        "struct Outer { float f; Inner inner; vec4 arr[2]; };\n"
        "uniform Outer u_struct;\n"
        "uniform Outer u_struct_arr[2];\n"
        "varying vec4 v;\n"
        "void main() {\n"
        "  v = vec4(%s, u_bool ? 1.0 : 0.0, u_struct.f, u_struct.inner.a);\n"
        "  v += vec4(u_struct.inner.b, u_struct.arr[0].x, u_struct.arr[1].y);\n"
        "  v += vec4(u_struct_arr[0].f, u_struct_arr[1].f, u_struct_arr[0].inner.a, u_struct_arr[0].inner.b.x);\n"
        "  v += vec4(u_struct_arr[0].arr[1].w, u_struct_arr[1].arr[0].z, 0.0, 0.0);\n"
        "  gl_Position = vec4(pos + v.xy * 0.00001, 0.0, 1.0);\n"
        "}\n", longname, longname);
    static const char fs_src[] =
        "precision mediump float;\nvarying vec4 v;\nuniform sampler2D u_sampler;\n"
        "void main() { vec4 t = texture2D(u_sampler, vec2(0.5)); gl_FragColor = v + t; }\n";
    GLuint vs = make_shader(GL_VERTEX_SHADER, vs_src);
    GLuint fs = make_shader(GL_FRAGMENT_SHADER, fs_src);
    GLuint prog = glCreateProgram();
    glAttachShader(prog, vs);
    glAttachShader(prog, fs);
    glBindAttribLocation(prog, 0, "pos");
    glLinkProgram(prog);
    GLint linked = 0;
    glGetProgramiv(prog, GL_LINK_STATUS, &linked);
    if (!linked) {
        char log[1024];
        GLint n = 0;
        glGetProgramInfoLog(prog, sizeof log, &n, log);
        printf("APPGLTEST uniform_ext_link_error=%s\n", log);
        fflush(stdout);
        return 0;
    }
    glUseProgram(prog);
    int ok = 1;
    GLfloat out[20];
    GLint iout[4];
    GLint loc = glGetUniformLocation(prog, longname);
    REQUIRE(loc >= 0, "long_location");
    glUniform1f(loc, 3.25f);
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(prog, loc, out);
    REQUIRE(nearf(out[0], 3.25f) && guards_ok(out, 1, 20), "long_value");
    GLint bl = glGetUniformLocation(prog, "u_bool");
    REQUIRE(bl >= 0, "bool_location");
    glUniform1i(bl, 1);
    for (int i = 0; i < 4; ++i) iout[i] = -777;
    glGetUniformiv(prog, bl, iout);
    REQUIRE(iout[0] == 1 && guards_ok_int(iout, 1, 4), "bool_value_ext");
    GLint sl = glGetUniformLocation(prog, "u_sampler");
    REQUIRE(sl >= 0, "sampler_location");
    glUniform1i(sl, 3);
    for (int i = 0; i < 4; ++i) iout[i] = -777;
    glGetUniformiv(prog, sl, iout);
    REQUIRE(iout[0] == 3 && guards_ok_int(iout, 1, 4), "sampler_value");
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(prog, sl, out);
    REQUIRE(nearf(out[0], 3.0f) && guards_ok(out, 1, 20), "sampler_float_value");
    GLint sf = glGetUniformLocation(prog, "u_struct.f");
    GLint si = glGetUniformLocation(prog, "u_struct.inner.a");
    GLint sb = glGetUniformLocation(prog, "u_struct.inner.b");
    GLint sa0 = glGetUniformLocation(prog, "u_struct.arr[0]");
    GLint sa1 = glGetUniformLocation(prog, "u_struct.arr[1]");
    REQUIRE(sf >= 0 && si >= 0 && sb >= 0 && sa0 >= 0 && sa1 >= 0, "struct_locations");
    glUniform1f(sf, 4.5f);
    glUniform1f(si, 5.5f);
    glUniform2f(sb, 6.5f, 7.5f);
    glUniform4f(sa0, 8.0f, 9.0f, 10.0f, 11.0f);
    glUniform4f(sa1, 12.0f, 13.0f, 14.0f, 15.0f);
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(prog, sf, out);
    REQUIRE(nearf(out[0], 4.5f) && guards_ok(out, 1, 20), "struct_member_f");
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(prog, sb, out);
    REQUIRE(nearf(out[0], 6.5f) && nearf(out[1], 7.5f) && guards_ok(out, 2, 20), "struct_member_vec2");
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(prog, sa1, out);
    REQUIRE(nearf(out[0], 12.0f) && nearf(out[3], 15.0f) && guards_ok(out, 4, 20), "struct_member_array_last");
    static const char *const sa_names[4] = {
        "u_struct_arr[0].f", "u_struct_arr[1].f",
        "u_struct_arr[0].inner.b", "u_struct_arr[1].inner.b"
    };
    GLint sal[4];
    for (int i = 0; i < 4; ++i) {
        sal[i] = glGetUniformLocation(prog, sa_names[i]);
        REQUIRE(sal[i] >= 0, "struct_array_member_location");
    }
    glUniform1f(sal[0], 21.0f);
    glUniform1f(sal[1], 22.0f);
    glUniform2f(sal[2], 23.0f, 24.0f);
    glUniform2f(sal[3], 25.0f, 26.0f);
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(prog, sal[3], out);
    REQUIRE(nearf(out[0], 25.0f) && nearf(out[1], 26.0f) && guards_ok(out, 2, 20),
            "struct_array_member_value");
    GLint sar0 = glGetUniformLocation(prog, "u_struct_arr[0].arr[1]");
    GLint sar1 = glGetUniformLocation(prog, "u_struct_arr[1].arr[0]");
    REQUIRE(sar0 >= 0 && sar1 >= 0, "nested_array_location");
    glUniform4f(sar0, 30.0f, 31.0f, 32.0f, 33.0f);
    glUniform4f(sar1, 34.0f, 35.0f, 36.0f, 37.0f);
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(prog, sar0, out);
    REQUIRE(nearf(out[3], 33.0f) && guards_ok(out, 4, 20), "nested_array_value");
    /* Relink the program with a different uniform set. */
    static const char fs_old[] =
        "precision mediump float;\nuniform float old_one;\n"
        "void main() { gl_FragColor = vec4(old_one); }\n";
    static const char fs_new[] =
        "precision mediump float;\nuniform float new_one;\n"
        "void main() { gl_FragColor = vec4(new_one); }\n";
    GLuint fso = make_shader(GL_FRAGMENT_SHADER, fs_old);
    GLuint fsn = make_shader(GL_FRAGMENT_SHADER, fs_new);
    GLuint prog2 = glCreateProgram();
    glAttachShader(prog2, vs);
    glAttachShader(prog2, fso);
    glBindAttribLocation(prog2, 0, "pos");
    glLinkProgram(prog2);
    GLint ll = 0;
    glGetProgramiv(prog2, GL_LINK_STATUS, &ll);
    REQUIRE(ll, "relink_initial");
    GLint old_loc = glGetUniformLocation(prog2, "old_one");
    REQUIRE(old_loc >= 0, "old_one_location");
    glDetachShader(prog2, fso);
    glAttachShader(prog2, fsn);
    glLinkProgram(prog2);
    glGetProgramiv(prog2, GL_LINK_STATUS, &ll);
    REQUIRE(ll, "relink_second");
    REQUIRE(glGetUniformLocation(prog2, "old_one") == -1, "relink_stale_name");
    GLint new_loc = glGetUniformLocation(prog2, "new_one");
    REQUIRE(new_loc >= 0, "new_one_location");
    glUseProgram(prog2);
    glUniform1f(new_loc, 7.25f);
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(prog2, new_loc, out);
    REQUIRE(nearf(out[0], 7.25f) && guards_ok(out, 1, 20), "new_one_value");
    glDeleteProgram(prog2);
    /* Reusing the deleted program name must not resurrect cached locations. */
    GLuint prog3 = glCreateProgram();
    glAttachShader(prog3, make_shader(GL_VERTEX_SHADER,
        "attribute vec2 pos;\nvoid main(){ gl_Position=vec4(pos,0.0,1.0); }\n"));
    glAttachShader(prog3, make_shader(GL_FRAGMENT_SHADER,
        "precision mediump float;\nuniform float reuse_one;\n"
        "void main(){ gl_FragColor=vec4(reuse_one); }\n"));
    glLinkProgram(prog3);
    glGetProgramiv(prog3, GL_LINK_STATUS, &ll);
    REQUIRE(ll, "reuse_link");
    REQUIRE(glGetUniformLocation(prog3, "new_one") == -1, "reuse_stale_name");
    GLint reuse_loc = glGetUniformLocation(prog3, "reuse_one");
    REQUIRE(reuse_loc >= 0, "reuse_location");
    glUseProgram(prog3);
    glUniform1f(reuse_loc, 9.5f);
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(prog3, reuse_loc, out);
    REQUIRE(nearf(out[0], 9.5f) && guards_ok(out, 1, 20), "reuse_value");
    GLint bad = glGetUniformLocation(prog3, "no_such_uniform");
    REQUIRE(bad == -1, "ext_missing_location");
    for (int i = 0; i < 20; ++i) out[i] = -777.0f;
    glGetUniformfv(prog3, bad, out);
    REQUIRE(guards_ok(out, 0, 20), "ext_missing_guard");
    REQUIRE(glGetError() == GL_INVALID_OPERATION, "ext_missing_error");
    glUseProgram(0);
    glDeleteProgram(prog3);
    glDeleteProgram(prog);
    glDeleteShader(vs);
    glDeleteShader(fs);
    glDeleteShader(fso);
    glDeleteShader(fsn);
    REQUIRE(glGetError() == GL_NO_ERROR, "uniform_ext_final_error");
    return ok;
}

struct vertex_col {
    float x, y;
    float r, g, b;
};

static int test_buffers_more(void) {
    static const char vs_src[] =
        "attribute vec2 pos;\nattribute vec3 col;\nvarying vec3 v;\n"
        "void main() { v = col; gl_Position = vec4(pos, 0.0, 1.0); }\n";
    static const char fs_src[] =
        "precision mediump float;\nvarying vec3 v;\n"
        "void main() { gl_FragColor = vec4(v, 1.0); }\n";
    GLuint vs = make_shader(GL_VERTEX_SHADER, vs_src);
    GLuint fs = make_shader(GL_FRAGMENT_SHADER, fs_src);
    GLuint prog = glCreateProgram();
    glAttachShader(prog, vs);
    glAttachShader(prog, fs);
    glBindAttribLocation(prog, 0, "pos");
    glBindAttribLocation(prog, 1, "col");
    glLinkProgram(prog);
    GLint linked = 0;
    glGetProgramiv(prog, GL_LINK_STATUS, &linked);
    if (!linked) {
        char log[512];
        GLint n = 0;
        glGetProgramInfoLog(prog, sizeof log, &n, log);
        printf("APPGLTEST buffers_more_link_error=%s\n", log);
        fflush(stdout);
        return 0;
    }
    GLuint target = 0, fbo = 0;
    glGenTextures(1, &target);
    glBindTexture(GL_TEXTURE_2D, target);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 64, 64, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, target, 0);
    int ok = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    glViewport(0, 0, 64, 64);
    glUseProgram(prog);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glEnableVertexAttribArray(0);
    glEnableVertexAttribArray(1);
    struct vertex_col verts[16];
    memset(verts, 0, sizeof verts);
    verts[0] = (struct vertex_col){-1, -1, 1, 0, 0};
    verts[1] = (struct vertex_col){ 0, -1, 1, 0, 0};
    verts[2] = (struct vertex_col){-1,  1, 1, 0, 0};
    verts[3] = (struct vertex_col){ 0,  1, 1, 0, 0};
    verts[12] = (struct vertex_col){0, -1, 0, 1, 0};
    verts[13] = (struct vertex_col){1, -1, 0, 1, 0};
    verts[14] = (struct vertex_col){0,  1, 0, 1, 0};
    verts[15] = (struct vertex_col){1,  1, 0, 1, 0};
    float pos[16 * 2];
    float col[16 * 3];
    for (int i = 0; i < 16; ++i) {
        pos[i*2] = verts[i].x;
        pos[i*2+1] = verts[i].y;
        col[i*3] = verts[i].r;
        col[i*3+1] = verts[i].g;
        col[i*3+2] = verts[i].b;
    }
    unsigned char px[4];
    GLuint ebo = 0;
    glGenBuffers(1, &ebo);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ebo);
    static const GLubyte left_idx[4] = {0, 1, 2, 3};
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, 4, left_idx, GL_STATIC_DRAW);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, sizeof(struct vertex_col), (const void *)verts);
    glVertexAttribPointer(1, 3, GL_FLOAT, GL_FALSE, sizeof(struct vertex_col),
                          (const void *)((const char *)verts + 8));
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)0);
    ok = ok && read_rgba(16, 32, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && read_rgba(48, 32, px) && pixel_eq(px, 0, 0, 0, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    static const GLubyte right_offset[8] = {0, 0, 0, 0, 12, 13, 14, 15};
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, 8, right_offset, GL_STATIC_DRAW);
    glClear(GL_COLOR_BUFFER_BIT);
    /* A failed larger client-array copy must skip the entire draw. Keep
     * the same context and EBO, then exercise the same draw again. */
    fault_file("vertex-copy", 1);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)4);
    GLenum copy_error = glGetError();
    fault_file("vertex-copy", 0);
    ok = ok && copy_error == GL_OUT_OF_MEMORY && glGetError() == GL_NO_ERROR;
    ok = ok && read_rgba(16, 32, px) && pixel_eq(px, 0, 0, 0, 255);
    ok = ok && read_rgba(48, 32, px) && pixel_eq(px, 0, 0, 0, 255);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)4);
    ok = ok && read_rgba(48, 32, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && read_rgba(16, 32, px) && pixel_eq(px, 0, 0, 0, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    GLuint vbo = 0;
    glGenBuffers(1, &vbo);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    /* Leave the final position one float short, while the client colors
     * remain valid. A full replacement must repair the same binding. */
    glBufferData(GL_ARRAY_BUFFER, sizeof pos - sizeof(float), pos, GL_STATIC_DRAW);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 8, (const void *)0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glVertexAttribPointer(1, 3, GL_FLOAT, GL_FALSE, 12, col);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawArrays(GL_TRIANGLE_STRIP, 12, 4);
    ok = ok && glGetError() == GL_INVALID_OPERATION;
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)4);
    ok = ok && glGetError() == GL_INVALID_OPERATION && glGetError() == GL_NO_ERROR;
    ok = ok && read_rgba(48, 32, px) && pixel_eq(px, 0, 0, 0, 255);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof pos, pos, GL_STATIC_DRAW);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)4);
    ok = ok && read_rgba(48, 32, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && read_rgba(16, 32, px) && pixel_eq(px, 0, 0, 0, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    unsigned char short_buf[12] = {0};
    static const GLushort left_order[4] = {3, 2, 1, 0};
    memcpy(short_buf + 4, left_order, sizeof left_order);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ebo);
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, sizeof short_buf, short_buf, GL_STATIC_DRAW);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 8, (const void *)0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glVertexAttribPointer(1, 3, GL_FLOAT, GL_FALSE, 12, col);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_SHORT, (const void *)4);
    ok = ok && read_rgba(16, 32, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && read_rgba(48, 32, px) && pixel_eq(px, 0, 0, 0, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    /* Delete bound objects and continue with client index arrays. */
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ebo);
    glDeleteBuffers(1, &vbo);
    glDeleteBuffers(1, &ebo);
    GLint binding = -1;
    glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &binding);
    ok = ok && binding == 0 && !glIsBuffer(vbo);
    glGetIntegerv(GL_ELEMENT_ARRAY_BUFFER_BINDING, &binding);
    ok = ok && binding == 0 && !glIsBuffer(ebo);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, sizeof(struct vertex_col), (const void *)verts);
    glVertexAttribPointer(1, 3, GL_FLOAT, GL_FALSE, sizeof(struct vertex_col),
                          (const void *)((const char *)verts + 8));
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, left_idx);
    ok = ok && read_rgba(16, 32, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && read_rgba(48, 32, px) && pixel_eq(px, 0, 0, 0, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    /* Recreate names, upload new EBO contents and update them dynamically. */
    GLuint vbo2 = 0, ebo2 = 0;
    glGenBuffers(1, &vbo2);
    glGenBuffers(1, &ebo2);
    ok = ok && vbo2 && ebo2;
    glBindBuffer(GL_ARRAY_BUFFER, vbo2);
    glBufferData(GL_ARRAY_BUFFER, sizeof pos, pos, GL_STATIC_DRAW);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 8, (const void *)0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glVertexAttribPointer(1, 3, GL_FLOAT, GL_FALSE, 12, col);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ebo2);
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, 8, right_offset, GL_STATIC_DRAW);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)4);
    ok = ok && read_rgba(48, 32, px) && pixel_eq(px, 0, 255, 0, 255);
    glBufferSubData(GL_ELEMENT_ARRAY_BUFFER, 4, 4, left_idx);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)4);
    ok = ok && read_rgba(16, 32, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && read_rgba(48, 32, px) && pixel_eq(px, 0, 0, 0, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, 0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glDisableVertexAttribArray(0);
    glDisableVertexAttribArray(1);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glViewport(0, 0, W, H);
    glDeleteBuffers(1, &vbo2);
    glDeleteBuffers(1, &ebo2);
    glDeleteFramebuffers(1, &fbo);
    glDeleteTextures(1, &target);
    glUseProgram(0);
    glDeleteProgram(prog);
    glDeleteShader(vs);
    glDeleteShader(fs);
    ok = ok && glGetError() == GL_NO_ERROR;
    return ok;
}


static int test_contexts_advanced(EGLDisplay d, EGLConfig config) {
    int ok = 1;
    EGLContext a = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext b = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext c = a != EGL_NO_CONTEXT ? make_context(d, config, a) : EGL_NO_CONTEXT;
    EGLSurface pa = make_pbuffer(d, config, 32, 32);
    EGLSurface pb = make_pbuffer(d, config, 32, 32);
    EGLSurface pc = make_pbuffer(d, config, 32, 32);
    if (a == EGL_NO_CONTEXT || b == EGL_NO_CONTEXT || c == EGL_NO_CONTEXT ||
        pa == EGL_NO_SURFACE || pb == EGL_NO_SURFACE || pc == EGL_NO_SURFACE)
        return 0;
    static const float q[8] = {-1, -1, 1, -1, -1, 1, 1, 1};
    GLuint vbo = 0, tex = 0;
    GLint color_loc = -1;
    GLuint prog = 0;
    ok = ok && eglMakeCurrent(d, pa, pa, a);
    prog = make_color_program(&color_loc);
    ok = ok && prog && color_loc >= 0;
    glGenBuffers(1, &vbo);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof q, q, GL_STATIC_DRAW);
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    static const unsigned char magenta[4] = {255, 0, 255, 255};
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 1, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, magenta);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    unsigned char px[4];
    ok = ok && read_rgba(16, 16, px) && pixel_eq(px, 255, 0, 0, 255);
    /* Shared context sees the same objects but starts with fresh state. */
    ok = ok && eglMakeCurrent(d, pc, pc, c);
    ok = ok && glIsProgram(prog) && glIsBuffer(vbo) && glIsTexture(tex);
    GLfloat cc[4] = {-1, -1, -1, -1};
    glGetFloatv(GL_COLOR_CLEAR_VALUE, cc);
    ok = ok && nearf(cc[0], 0) && nearf(cc[1], 0) && nearf(cc[2], 0) && nearf(cc[3], 0);
    GLint iv = -1;
    glGetIntegerv(GL_CURRENT_PROGRAM, &iv);
    ok = ok && iv == 0;
    glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    glGetVertexAttribiv(0, GL_VERTEX_ATTRIB_ARRAY_ENABLED, &iv);
    ok = ok && iv == 0;
    glViewport(0, 0, 32, 32);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(16, 16, px) && pixel_eq(px, 0, 255, 0, 255);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glUseProgram(prog);
    glUniform4f(color_loc, 0.0f, 0.0f, 1.0f, 1.0f);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, (const void *)0);
    glEnableVertexAttribArray(0);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glDisableVertexAttribArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glUseProgram(0);
    ok = ok && read_rgba(16, 16, px) && pixel_eq(px, 0, 0, 255, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    /* A binding in the shared context did not alter A's state. */
    ok = ok && eglMakeCurrent(d, pa, pa, a);
    glGetFloatv(GL_COLOR_CLEAR_VALUE, cc);
    ok = ok && nearf(cc[0], 1.0f) && nearf(cc[1], 0.0f);
    glGetIntegerv(GL_CURRENT_PROGRAM, &iv);
    ok = ok && iv == 0;
    ok = ok && read_rgba(16, 16, px) && pixel_eq(px, 255, 0, 0, 255);
    /* Independent context cannot see A's objects and keeps its own state. */
    ok = ok && eglMakeCurrent(d, pb, pb, b);
    ok = ok && !glIsProgram(prog) && !glIsBuffer(vbo) && !glIsTexture(tex);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(16, 16, px) && pixel_eq(px, 0, 0, 255, 255);
    ok = ok && eglMakeCurrent(d, pa, pa, a);
    ok = ok && read_rgba(16, 16, px) && pixel_eq(px, 255, 0, 0, 255);
    glGetFloatv(GL_COLOR_CLEAR_VALUE, cc);
    ok = ok && nearf(cc[0], 1.0f) && nearf(cc[2], 0.0f);
    /* Destroying the shared context leaves A's shared resources alive. */
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, pc) && eglDestroyContext(d, c);
    (void)eglGetError();
    ok = ok && eglMakeCurrent(d, pa, pa, a);
    ok = ok && glIsProgram(prog) && glIsBuffer(vbo) && glIsTexture(tex);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(16, 16, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, pa) && eglDestroySurface(d, pb) &&
         eglDestroyContext(d, a) && eglDestroyContext(d, b);
    (void)eglGetError();
    return ok;
}

static int test_surfaces_advanced(Display *dpy, Window root, EGLDisplay d, EGLConfig config) {
    int ok = 1;
    EGLContext ctx = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface p1 = make_pbuffer(d, config, 64, 64);
    EGLSurface p2 = make_pbuffer(d, config, 37, 23);
    Window wa = make_window(dpy, root, NULL);
    Window wb = make_window(dpy, root, NULL);
    EGLSurface sa = eglCreateWindowSurface(d, config, (EGLNativeWindowType)wa, NULL);
    EGLSurface sb = eglCreateWindowSurface(d, config, (EGLNativeWindowType)wb, NULL);
    if (ctx == EGL_NO_CONTEXT || p1 == EGL_NO_SURFACE || p2 == EGL_NO_SURFACE ||
        sa == EGL_NO_SURFACE || sb == EGL_NO_SURFACE)
        return 0;
    unsigned char px[4];
    /* Different sized pbuffers have their own real drawable extents. */
    ok = ok && eglMakeCurrent(d, p1, p1, ctx);
    glViewport(0, 0, 64, 64);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(63, 63, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && read_rgba(0, 0, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && eglMakeCurrent(d, p2, p2, ctx);
    glViewport(0, 0, 128, 128);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    static unsigned char whole[37*23*4];
    memset(whole, 0, sizeof whole);
    glReadPixels(0, 0, 37, 23, GL_RGBA, GL_UNSIGNED_BYTE, whole);
    int all_green = 1;
    for (int i = 0; i < 37*23; ++i)
        all_green = all_green && pixel_eq(whole + i*4, 0, 255, 0, 255);
    ok = ok && all_green;
    ok = ok && read_rgba(36, 22, px) && pixel_eq(px, 0, 255, 0, 255);
    /* Separate draw and read surfaces select their own framebuffers. */
    ok = ok && eglMakeCurrent(d, p1, p2, ctx);
    ok = ok && read_rgba(10, 10, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, p2, p1, ctx);
    ok = ok && read_rgba(50, 50, px) && pixel_eq(px, 255, 0, 0, 255);
    /* Alternating window surfaces retain their own content across swaps. */
    ok = ok && eglMakeCurrent(d, sa, sa, ctx);
    glViewport(0, 0, W, H);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(400, 200, px) && pixel_eq(px, 0, 0, 255, 255);
    ok = ok && eglSwapBuffers(d, sa);
    ok = ok && eglMakeCurrent(d, sb, sb, ctx);
    glViewport(0, 0, W, H);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglSwapBuffers(d, sb);
    ok = ok && eglMakeCurrent(d, sa, sa, ctx);
    ok = ok && read_rgba(400, 200, px) && pixel_eq(px, 0, 0, 255, 255);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglSwapBuffers(d, sa);
    ok = ok && eglMakeCurrent(d, sb, sb, ctx);
    ok = ok && read_rgba(400, 200, px) && pixel_eq(px, 0, 255, 0, 255);
    /* Window and pbuffer draw/read surfaces stay independent. */
    ok = ok && eglMakeCurrent(d, sa, p2, ctx);
    ok = ok && read_rgba(10, 10, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, p2, sa, ctx);
    ok = ok && read_rgba(400, 200, px) && pixel_eq(px, 255, 0, 0, 255);
    /* Check the presented X window pixels themselves. */
    XImage *image = XGetImage(dpy, wb, 427, 240, 1, 1, AllPlanes, ZPixmap);
    if (image) {
        unsigned long pixel = XGetPixel(image, 0, 0);
        int r = (pixel >> 16) & 255, g = (pixel >> 8) & 255, b = pixel & 255;
        ok = ok && g > 220 && r < 40 && b < 40;
        XDestroyImage(image);
    } else {
        ok = 0;
    }
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, sa) && eglDestroySurface(d, sb) &&
         eglDestroySurface(d, p1) && eglDestroySurface(d, p2) &&
         eglDestroyContext(d, ctx);
    (void)eglGetError();
    XDestroyWindow(dpy, wa);
    XDestroyWindow(dpy, wb);
    XSync(dpy, False);
    return ok;
}

static int test_lifecycle_advanced(EGLDisplay d, EGLConfig config, EGLContext base_ctx,
                                   EGLSurface base_surf, Window win) {
    int ok = 1;
    unsigned char px[4];
    /* Repeated context and pbuffer creation must reuse handle pools. */
    for (int round = 0; round < 20; ++round) {
        EGLSurface pb = make_pbuffer(d, config, 16, 16);
        EGLContext c = make_context(d, config, (round & 1) ? base_ctx : EGL_NO_CONTEXT);
        ok = ok && pb != EGL_NO_SURFACE && c != EGL_NO_CONTEXT &&
             eglMakeCurrent(d, pb, pb, c);
        float r = (round & 1) ? 1.0f : 0.0f;
        float g = (round & 1) ? 0.0f : 1.0f;
        glViewport(0, 0, 16, 16);
        glClearColor(r, g, 0.0f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
        ok = ok && read_rgba(8, 8, px) &&
             pixel_eq(px, (round & 1) ? 255 : 0, (round & 1) ? 0 : 255, 0, 255);
        ok = ok && glGetError() == GL_NO_ERROR;
        ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        ok = ok && eglDestroySurface(d, pb) && eglDestroyContext(d, c);
        EGLint q = 0;
        ok = ok && !eglQuerySurface(d, pb, EGL_WIDTH, &q) && !eglQueryContext(d, c, EGL_CONFIG_ID, &q);
        (void)eglGetError();
    }
    /* Recreate a window surface repeatedly while keeping the original. */
    for (int round = 0; round < 6; ++round) {
        EGLSurface temp = eglCreateWindowSurface(d, config, (EGLNativeWindowType)win, NULL);
        ok = ok && temp != EGL_NO_SURFACE && eglMakeCurrent(d, temp, temp, base_ctx);
        glViewport(0, 0, W, H);
        glClearColor(0.2f * (round + 1), 0.1f, 0.3f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
        ok = ok && eglSwapBuffers(d, temp);
        ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        ok = ok && eglDestroySurface(d, temp) && !eglSwapBuffers(d, temp);
        (void)eglGetError();
    }
    /* Destroying a current surface invalidates its handle immediately
     * but keeps the current binding and context state until it is unbound. */
    EGLSurface current_pb = make_pbuffer(d, config, 16, 16);
    ok = ok && current_pb != EGL_NO_SURFACE &&
         eglMakeCurrent(d, current_pb, current_pb, base_ctx);
    ok = ok && eglDestroySurface(d, current_pb);
    ok = ok && eglGetCurrentContext() == base_ctx &&
         eglGetCurrentSurface(EGL_DRAW) == current_pb &&
         eglGetCurrentSurface(EGL_READ) == current_pb;
    EGLint qv = 0;
    ok = ok && !eglQuerySurface(d, current_pb, EGL_WIDTH, &qv) &&
         eglGetError() == EGL_BAD_SURFACE;
    ok = ok && !eglMakeCurrent(d, current_pb, current_pb, base_ctx) &&
         eglGetError() == EGL_BAD_SURFACE &&
         eglGetCurrentContext() == base_ctx;
    GLfloat cv[4] = {-1, -1, -1, -1};
    glClearColor(0.25f, 0.5f, 0.75f, 1.0f);
    glGetFloatv(GL_COLOR_CLEAR_VALUE, cv);
    ok = ok && nearf(cv[0], 0.25f) && nearf(cv[1], 0.5f) &&
         nearf(cv[2], 0.75f) && nearf(cv[3], 1.0f) && glGetError() == GL_NO_ERROR;
    /* The original surface and context remain usable after all of this. */
    ok = ok && eglMakeCurrent(d, base_surf, base_surf, base_ctx);
    glViewport(0, 0, W, H);
    glClearColor(0.1f, 0.2f, 0.3f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(10, 10, px) &&
         pixel_eq(px, 26, 51, 77, 255) && glGetError() == GL_NO_ERROR;
    return ok;
}

static int test_pbuffer_groups_advanced(EGLDisplay d, EGLConfig config) {
    int ok = 1;
    unsigned char px[4];
    EGLContext a1 = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext a2 = a1 != EGL_NO_CONTEXT ? make_context(d, config, a1) : EGL_NO_CONTEXT;
    EGLContext b = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext c = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface s = make_pbuffer(d, config, 64, 64);
    EGLSurface s2 = make_pbuffer(d, config, 37, 23);
    EGLSurface s3 = make_pbuffer(d, config, 32, 32);
    if (a1 == EGL_NO_CONTEXT || a2 == EGL_NO_CONTEXT || b == EGL_NO_CONTEXT ||
        c == EGL_NO_CONTEXT || s == EGL_NO_SURFACE || s2 == EGL_NO_SURFACE ||
        s3 == EGL_NO_SURFACE)
        return 0;
    static const unsigned char colors[][4] = {
        {255, 0, 0, 255}, {0, 255, 0, 255}, {0, 0, 255, 255}, {255, 255, 0, 255},
        {255, 0, 255, 255}, {0, 255, 255, 255}, {255, 255, 255, 255}, {0, 0, 0, 255},
    };
    ok = ok && eglMakeCurrent(d, s, s, a1);
    glViewport(0, 0, 64, 64);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(32, 32, px) && pixel_eq(px, 255, 0, 0, 255);
    /* A different share group must see A's latest pixels and its own
     * subsequent drawing must overwrite the backing in A as well. */
    ok = ok && eglMakeCurrent(d, s, s, b);
    ok = ok && read_rgba(32, 32, px) && pixel_eq(px, 255, 0, 0, 255);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(32, 32, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, s, s, a1);
    ok = ok && read_rgba(32, 32, px) && pixel_eq(px, 0, 255, 0, 255);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(32, 32, px) && pixel_eq(px, 0, 0, 255, 255);
    ok = ok && eglMakeCurrent(d, s, s, c);
    ok = ok && read_rgba(32, 32, px) && pixel_eq(px, 0, 0, 255, 255);
    glClearColor(1.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(32, 32, px) && pixel_eq(px, 255, 255, 0, 255);
    EGLContext groups[3] = {a1, b, c};
    int current = 3;
    for (int i = 0; i < 12; ++i) {
        int next = (current + 1) % 8;
        const unsigned char *expected = colors[current];
        ok = ok && eglMakeCurrent(d, s, s, groups[i % 3]);
        ok = ok && read_rgba(16, 16, px) &&
             pixel_eq(px, expected[0], expected[1], expected[2], expected[3]);
        const unsigned char *want = colors[next];
        glClearColor(want[0] / 255.0f, want[1] / 255.0f, want[2] / 255.0f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
        ok = ok && read_rgba(48, 48, px) &&
             pixel_eq(px, want[0], want[1], want[2], want[3]);
        current = next;
    }
    /* Two contexts of one share group observe the same backing. */
    const unsigned char *last = colors[current];
    ok = ok && eglMakeCurrent(d, s, s, a1);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, last[0], last[1], last[2], last[3]);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglMakeCurrent(d, s, s, a2);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglMakeCurrent(d, s, s, a1);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    /* Different sized surfaces keep separate extents across groups. */
    ok = ok && eglMakeCurrent(d, s2, s2, b);
    glViewport(0, 0, 37, 23);
    glClearColor(1.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(36, 22, px) && pixel_eq(px, 255, 0, 255, 255);
    ok = ok && eglMakeCurrent(d, s, s, a1);
    glViewport(0, 0, 64, 64);
    ok = ok && read_rgba(63, 63, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, s2, s2, c);
    ok = ok && read_rgba(36, 22, px) && pixel_eq(px, 255, 0, 255, 255);
    /* Separate draw and read surfaces keep independent contents. */
    ok = ok && eglMakeCurrent(d, s, s2, a1);
    glViewport(0, 0, 64, 64);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(20, 10, px) && pixel_eq(px, 255, 0, 255, 255);
    ok = ok && eglMakeCurrent(d, s2, s, a1);
    glViewport(0, 0, 37, 23);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(20, 10, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, s, s, a1);
    glViewport(0, 0, 64, 64);
    ok = ok && read_rgba(20, 10, px) && pixel_eq(px, 0, 255, 0, 255);
    /* Destroying the last context of a group preserves live surfaces. */
    EGLContext d1 = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext e1 = make_context(d, config, EGL_NO_CONTEXT);
    ok = ok && d1 != EGL_NO_CONTEXT && e1 != EGL_NO_CONTEXT &&
         eglMakeCurrent(d, s3, s3, d1);
    glViewport(0, 0, 32, 32);
    glClearColor(1.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(16, 16, px) && pixel_eq(px, 255, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT) &&
         eglDestroyContext(d, d1);
    ok = ok && eglMakeCurrent(d, s3, s3, e1);
    ok = ok && read_rgba(16, 16, px) && pixel_eq(px, 255, 255, 0, 255);
    /* Partial updates survive a handover between groups. */
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    glEnable(GL_SCISSOR_TEST);
    glScissor(0, 0, 8, 8);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    glDisable(GL_SCISSOR_TEST);
    ok = ok && read_rgba(2, 2, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && read_rgba(20, 20, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && eglMakeCurrent(d, s3, s3, b);
    glViewport(0, 0, 32, 32);
    ok = ok && read_rgba(2, 2, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && read_rgba(20, 20, px) && pixel_eq(px, 255, 0, 0, 255);
    /* An application FBO binding survives internal group synchronisation. */
    GLuint atex = 0, afbo = 0;
    glGenTextures(1, &atex);
    glBindTexture(GL_TEXTURE_2D, atex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 8, 8, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &afbo);
    glBindFramebuffer(GL_FRAMEBUFFER, afbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, atex, 0);
    ok = ok && glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    glViewport(0, 0, 8, 8);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    GLint binding = -1;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &binding);
    ok = ok && binding == 0;
    glViewport(0, 0, 32, 32);
    ok = ok && read_rgba(20, 20, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && eglMakeCurrent(d, s3, s3, e1);
    ok = ok && read_rgba(2, 2, px) && pixel_eq(px, 0, 255, 0, 255);
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &binding);
    ok = ok && binding == 0;
    ok = ok && eglMakeCurrent(d, s3, s3, b);
    glBindFramebuffer(GL_FRAMEBUFFER, afbo);
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &binding);
    ok = ok && binding == (GLint)afbo;
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glDeleteFramebuffers(1, &afbo);
    glDeleteTextures(1, &atex);
    ok = ok && glGetError() == GL_NO_ERROR;
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, s) && eglDestroySurface(d, s2) &&
         eglDestroySurface(d, s3) && eglDestroyContext(d, a1) &&
         eglDestroyContext(d, a2) && eglDestroyContext(d, b) &&
         eglDestroyContext(d, c) && eglDestroyContext(d, e1);
    (void)eglGetError();
    return ok;
}

static int test_shared_buffers_advanced(EGLDisplay d, EGLConfig config) {
    int ok = 1;
    unsigned char px[4];
    EGLContext a = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext shared = a != EGL_NO_CONTEXT ? make_context(d, config, a) : EGL_NO_CONTEXT;
    EGLContext b = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface pa = make_pbuffer(d, config, 32, 32);
    EGLSurface ps = make_pbuffer(d, config, 32, 32);
    EGLSurface pb = make_pbuffer(d, config, 32, 32);
    if (a == EGL_NO_CONTEXT || shared == EGL_NO_CONTEXT || b == EGL_NO_CONTEXT ||
        pa == EGL_NO_SURFACE || ps == EGL_NO_SURFACE || pb == EGL_NO_SURFACE)
        return 0;
    ok = ok && eglMakeCurrent(d, pa, pa, a);
    GLint cloc = -1;
    GLuint prog = make_color_program(&cloc);
    ok = ok && prog && cloc >= 0;
    static const GLfloat full[] = {-1, -1, 1, -1, -1, 1, 1, 1};
    GLuint vbo = 0, ebo = 0;
    glGenBuffers(1, &vbo);
    glGenBuffers(1, &ebo);
    ok = ok && vbo && ebo && !glGetError();
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    ok = ok && glIsBuffer(vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof full, full, GL_STATIC_DRAW);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ebo);
    static const GLubyte indices[4] = {0, 1, 2, 3};
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, 4, indices, GL_STATIC_DRAW);
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 8, (const void *)0);
    glUseProgram(prog);
    glViewport(0, 0, 32, 32);
    glUniform4f(cloc, 1.0f, 0.0f, 0.0f, 1.0f);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)0);
    ok = ok && read_rgba(16, 16, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    /* A shared context sees the objects but starts with fresh bindings. */
    ok = ok && eglMakeCurrent(d, ps, ps, shared);
    GLint iv = -1;
    glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    glGetIntegerv(GL_ELEMENT_ARRAY_BUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    glGetVertexAttribiv(0, GL_VERTEX_ATTRIB_ARRAY_BUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    ok = ok && glIsBuffer(vbo) && glIsBuffer(ebo);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ebo);
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 8, (const void *)0);
    glUseProgram(prog);
    glUniform4f(cloc, 0.0f, 1.0f, 0.0f, 1.0f);
    glViewport(0, 0, 32, 32);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)0);
    ok = ok && read_rgba(16, 16, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    /* Delete both bound buffers in A. Its bindings clear, C's stay. */
    ok = ok && eglMakeCurrent(d, pa, pa, a);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ebo);
    GLuint dead[2] = {vbo, ebo};
    glDeleteBuffers(2, dead);
    glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    glGetIntegerv(GL_ELEMENT_ARRAY_BUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    glGetVertexAttribiv(0, GL_VERTEX_ATTRIB_ARRAY_BUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    ok = ok && !glIsBuffer(vbo) && !glIsBuffer(ebo) && glGetError() == GL_NO_ERROR;
    ok = ok && eglMakeCurrent(d, ps, ps, shared);
    glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &iv);
    ok = ok && iv == (GLint)vbo;
    glGetIntegerv(GL_ELEMENT_ARRAY_BUFFER_BINDING, &iv);
    ok = ok && iv == (GLint)ebo;
    glGetVertexAttribiv(0, GL_VERTEX_ATTRIB_ARRAY_BUFFER_BINDING, &iv);
    ok = ok && iv == (GLint)vbo;
    ok = ok && !glIsBuffer(vbo) && !glIsBuffer(ebo);
    GLint old_size = 0;
    glGetBufferParameteriv(GL_ARRAY_BUFFER, GL_BUFFER_SIZE, &old_size);
    ok = ok && old_size == (GLint)sizeof full;
    /* Reusing the old name creates a new object in A. */
    ok = ok && eglMakeCurrent(d, pa, pa, a);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ebo);
    ok = ok && glIsBuffer(vbo) && glIsBuffer(ebo);
    glBufferData(GL_ARRAY_BUFFER, 64, NULL, GL_STATIC_DRAW);
    static const GLfloat right[] = {0, -1, 1, -1, 0, 1, 1, 1};
    glBufferSubData(GL_ARRAY_BUFFER, 0, sizeof right, right);
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, 4, indices, GL_STATIC_DRAW);
    GLint new_size = 0;
    glGetBufferParameteriv(GL_ARRAY_BUFFER, GL_BUFFER_SIZE, &new_size);
    ok = ok && new_size == 64 && new_size != old_size;
    /* C's old binding still observes the original storage size. */
    ok = ok && eglMakeCurrent(d, ps, ps, shared);
    glGetBufferParameteriv(GL_ARRAY_BUFFER, GL_BUFFER_SIZE, &iv);
    ok = ok && iv == old_size;
    /* Using the stale binding must not terminate the process. */
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)0);
    (void)glGetError();
    /* Re-binding the same name in C resolves the new object. */
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ebo);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 8, (const void *)0);
    glUseProgram(prog);
    glUniform4f(cloc, 0.0f, 1.0f, 0.0f, 1.0f);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)0);
    ok = ok && read_rgba(8, 16, px) && pixel_eq(px, 0, 0, 0, 255);
    ok = ok && read_rgba(24, 16, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    /* Independent context cannot see the group's names. */
    ok = ok && eglMakeCurrent(d, pb, pb, b);
    ok = ok && !glIsBuffer(vbo) && !glIsBuffer(ebo);
    glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, pa) && eglDestroySurface(d, ps) &&
         eglDestroySurface(d, pb) && eglDestroyContext(d, a) &&
         eglDestroyContext(d, shared) && eglDestroyContext(d, b);
    (void)eglGetError();
    return ok;
}

static int test_default_framebuffer(EGLDisplay d, EGLConfig config, Window win) {
    int ok = 1;
    unsigned char px[4];
    EGLContext ctx = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext ctx2 = ctx != EGL_NO_CONTEXT ? make_context(d, config, ctx) : EGL_NO_CONTEXT;
    EGLSurface pb = make_pbuffer(d, config, 64, 64);
    EGLSurface ws = eglCreateWindowSurface(d, config, (EGLNativeWindowType)win, NULL);
    if (ctx == EGL_NO_CONTEXT || ctx2 == EGL_NO_CONTEXT ||
        pb == EGL_NO_SURFACE || ws == EGL_NO_SURFACE)
        return 0;
    ok = ok && eglMakeCurrent(d, pb, pb, ctx);
    GLint iv = 7;
    GLboolean bv = GL_TRUE;
    GLfloat fv = 1.0f;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    glGetBooleanv(GL_FRAMEBUFFER_BINDING, &bv);
    ok = ok && bv == GL_FALSE;
    glGetFloatv(GL_FRAMEBUFFER_BINDING, &fv);
    ok = ok && fv == 0.0f;
    glGetIntegerv(GL_RENDERBUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    GLint vpi[6] = {-9, -9, -9, -9, 0x13579, -0x2468};
    GLfloat vpf[6] = {-9, -9, -9, -9, 77.5f, -33.25f};
    GLboolean vpb[6] = {1, 1, 1, 1, 1, 0};
    glGetIntegerv(GL_VIEWPORT, vpi);
    glGetFloatv(GL_VIEWPORT, vpf);
    glGetBooleanv(GL_VIEWPORT, vpb);
    ok = ok && vpi[0] == 0 && vpi[1] == 0 && vpi[2] == 64 && vpi[3] == 64 &&
         vpi[4] == 0x13579 && vpi[5] == -0x2468;
    ok = ok && vpf[0] == 0.0f && vpf[1] == 0.0f && vpf[2] == 64.0f && vpf[3] == 64.0f &&
         vpf[4] == 77.5f && vpf[5] == -33.25f;
    ok = ok && !vpb[0] && !vpb[1] && vpb[2] && vpb[3] && vpb[4] && !vpb[5];
    GLint sci[6] = {-9, -9, -9, -9, 0x2468, -0x1357};
    GLfloat scf[6] = {-9, -9, -9, -9, 61.5f, -17.25f};
    GLboolean scb[6] = {0, 0, 0, 0, 0, 1};
    glGetIntegerv(GL_SCISSOR_BOX, sci);
    glGetFloatv(GL_SCISSOR_BOX, scf);
    glGetBooleanv(GL_SCISSOR_BOX, scb);
    ok = ok && sci[0] == 0 && sci[1] == 0 && sci[2] == 64 && sci[3] == 64 &&
         sci[4] == 0x2468 && sci[5] == -0x1357;
    ok = ok && scf[0] == 0.0f && scf[1] == 0.0f && scf[2] == 64.0f && scf[3] == 64.0f &&
         scf[4] == 61.5f && scf[5] == -17.25f;
    ok = ok && !scb[0] && !scb[1] && scb[2] && scb[3] && !scb[4] && scb[5];
    GLfloat ccf[6] = {-9, -9, -9, -9, 12.5f, -8.5f};
    glClearColor(0.25f, 0.5f, 0.75f, 1.0f);
    glGetFloatv(GL_COLOR_CLEAR_VALUE, ccf);
    ok = ok && nearf(ccf[0], 0.25f) && nearf(ccf[1], 0.5f) && nearf(ccf[2], 0.75f) &&
         nearf(ccf[3], 1.0f) && ccf[4] == 12.5f && ccf[5] == -8.5f;
    GLboolean cmask[6] = {0, 0, 0, 0, 1, 0};
    glGetBooleanv(GL_COLOR_WRITEMASK, cmask);
    ok = ok && cmask[0] && cmask[1] && cmask[2] && cmask[3] &&
         cmask[4] && !cmask[5];
    ok = ok && glGetError() == GL_NO_ERROR;
    ok = ok && !glIsFramebuffer(0) && glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    for (GLuint name = 1; name <= 128; ++name)
        ok = ok && !glIsFramebuffer(name) && !glIsRenderbuffer(name) && !glIsTexture(name);
    GLint attach = -1;
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                          GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, &attach);
    int attach_err = (int)glGetError();
    ok = ok && attach_err == GL_INVALID_OPERATION && attach == -1;
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, 0, 0);
    attach_err = (int)glGetError();
    ok = ok && attach_err == GL_INVALID_OPERATION;
    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_RENDERBUFFER, 0);
    attach_err = (int)glGetError();
    ok = ok && attach_err == GL_INVALID_OPERATION;
    glViewport(0, 0, 64, 64);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255) &&
         glGetError() == GL_NO_ERROR;
    GLuint tex = 0, rb = 0, fbo = 0;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 16, 16, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenRenderbuffers(1, &rb);
    glBindRenderbuffer(GL_RENDERBUFFER, rb);
    glRenderbufferStorage(GL_RENDERBUFFER, GL_DEPTH_COMPONENT16, 16, 16);
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &iv);
    ok = ok && iv == (GLint)fbo;
    glGetBooleanv(GL_FRAMEBUFFER_BINDING, &bv);
    ok = ok && bv == GL_TRUE;
    glGetFloatv(GL_FRAMEBUFFER_BINDING, &fv);
    ok = ok && fv == (GLfloat)fbo;
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_RENDERBUFFER, rb);
    ok = ok && glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    GLint type = 0, name = 0;
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                          GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, &type);
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                          GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &name);
    ok = ok && type == GL_TEXTURE && name == (GLint)tex;
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT,
                                          GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, &type);
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT,
                                          GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &name);
    ok = ok && type == GL_RENDERBUFFER && name == (GLint)rb;
    glViewport(0, 0, 16, 16);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255) &&
         glGetError() == GL_NO_ERROR;
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    glGetBooleanv(GL_FRAMEBUFFER_BINDING, &bv);
    ok = ok && bv == GL_FALSE;
    glGetFloatv(GL_FRAMEBUFFER_BINDING, &fv);
    ok = ok && fv == 0.0f;
    glViewport(0, 0, 64, 64);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
    name = -77;
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                          GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &name);
    ok = ok && glGetError() == GL_INVALID_OPERATION && name == -77;
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glDeleteFramebuffers(1, &fbo);
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &iv);
    ok = ok && iv == 0 && !glIsFramebuffer(fbo);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
    glDeleteRenderbuffers(1, &rb);
    glDeleteTextures(1, &tex);
    ok = ok && glGetError() == GL_NO_ERROR;
    /* Shared context has its own framebuffer binding. */
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    ok = ok && eglMakeCurrent(d, pb, pb, ctx2);
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    ok = ok && eglMakeCurrent(d, pb, pb, ctx);
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &iv);
    ok = ok && iv == (GLint)fbo;
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glDeleteFramebuffers(1, &fbo);
    /* Window default framebuffer exposes the same logical binding. */
    ok = ok && eglMakeCurrent(d, ws, ws, ctx);
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    glGetBooleanv(GL_FRAMEBUFFER_BINDING, &bv);
    ok = ok && bv == GL_FALSE;
    glGetFloatv(GL_FRAMEBUFFER_BINDING, &fv);
    ok = ok && fv == 0.0f;
    ok = ok && glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                          GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, &attach);
    ok = ok && glGetError() == GL_INVALID_OPERATION;
    glViewport(0, 0, W, H);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(10, 10, px) && pixel_eq(px, 0, 0, 255, 255);
    ok = ok && eglSwapBuffers(d, ws) && glGetError() == GL_NO_ERROR;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &iv);
    ok = ok && iv == 0;
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, pb) && eglDestroySurface(d, ws) &&
         eglDestroyContext(d, ctx) && eglDestroyContext(d, ctx2);
    (void)eglGetError();
    return ok;
}

struct test_barrier {
    pthread_mutex_t mutex;
    pthread_cond_t cond;
    unsigned count, waiting, generation;
};

static void barrier_init(struct test_barrier *b, unsigned count) {
    pthread_mutex_init(&b->mutex, NULL);
    pthread_cond_init(&b->cond, NULL);
    b->count = count;
    b->waiting = 0;
    b->generation = 0;
}

static void barrier_wait(struct test_barrier *b) {
    pthread_mutex_lock(&b->mutex);
    unsigned gen = b->generation;
    if (++b->waiting == b->count) {
        b->waiting = 0;
        ++b->generation;
        pthread_cond_broadcast(&b->cond);
    } else {
        while (gen == b->generation)
            pthread_cond_wait(&b->cond, &b->mutex);
    }
    pthread_mutex_unlock(&b->mutex);
}

static void barrier_destroy(struct test_barrier *b) {
    pthread_cond_destroy(&b->cond);
    pthread_mutex_destroy(&b->mutex);
}

struct render_job {
    EGLDisplay d;
    EGLConfig config;
    struct test_barrier *barrier;
    int index;
    int ok;
    int error_case;
};

static void *render_thread(void *arg) {
    struct render_job *job = arg;
    EGLContext ctx = make_context(job->d, job->config, EGL_NO_CONTEXT);
    EGLSurface pb = make_pbuffer(job->d, job->config, 32, 32);
    int ok = ctx != EGL_NO_CONTEXT && pb != EGL_NO_SURFACE &&
             eglMakeCurrent(job->d, pb, pb, ctx) &&
             eglGetCurrentContext() == ctx &&
             eglGetCurrentSurface(EGL_DRAW) == pb &&
             eglGetCurrentSurface(EGL_READ) == pb;
    static const unsigned char colors[][4] = {
        {255, 0, 0, 255}, {0, 255, 0, 255}, {0, 0, 255, 255}, {255, 255, 0, 255},
    };
    if (ok && job->error_case) {
        int got = -1;
        if (job->index == 0) {
            eglQueryString(job->d, 0x7fffffff);
            barrier_wait(job->barrier);
            got = eglGetError();
            ok = got == EGL_BAD_PARAMETER;
        } else {
            barrier_wait(job->barrier);
            got = eglGetError();
            ok = got == EGL_SUCCESS;
        }
    } else if (ok) {
        barrier_wait(job->barrier);
        glViewport(0, 0, 32, 32);
        for (int i = 0; i < 60 && ok; ++i) {
            const unsigned char *c = colors[(job->index + i) % 4];
            unsigned char px[4] = {0, 0, 0, 0};
            glClearColor(c[0] / 255.0f, c[1] / 255.0f, c[2] / 255.0f, 1.0f);
            glClear(GL_COLOR_BUFFER_BIT);
            glReadPixels(16, 16, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, px);
            ok = pixel_eq(px, c[0], c[1], c[2], c[3]) && glGetError() == GL_NO_ERROR &&
                 eglGetCurrentContext() == ctx &&
                 eglGetCurrentSurface(EGL_DRAW) == pb;
        }
    }
    if (ctx != EGL_NO_CONTEXT && pb != EGL_NO_SURFACE) {
        eglMakeCurrent(job->d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        eglDestroySurface(job->d, pb);
        eglDestroyContext(job->d, ctx);
        eglReleaseThread();
    }
    job->ok = ok;
    return NULL;
}

struct handoff_job {
    EGLDisplay d;
    EGLConfig config;
    EGLContext ctx;
    EGLSurface surf;
    struct test_barrier *barrier;
    int ok;
};

static void *handoff_thread(void *arg) {
    struct handoff_job *j = arg;
    int ok = 1;
    ok = ok && !eglMakeCurrent(j->d, j->surf, j->surf, j->ctx) &&
         eglGetError() == EGL_BAD_ACCESS;
    ok = ok && eglGetCurrentContext() == EGL_NO_CONTEXT;
    barrier_wait(j->barrier);
    barrier_wait(j->barrier);
    ok = ok && eglMakeCurrent(j->d, j->surf, j->surf, j->ctx) &&
         eglGetCurrentContext() == j->ctx &&
         eglGetCurrentSurface(EGL_DRAW) == j->surf;
    if (ok) {
        unsigned char px[4];
        glViewport(0, 0, 32, 32);
        glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
        glReadPixels(8, 8, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, px);
        ok = pixel_eq(px, 0, 255, 0, 255) && glGetError() == GL_NO_ERROR;
    }
    barrier_wait(j->barrier);
    ok = ok && eglReleaseThread() && eglGetCurrentContext() == EGL_NO_CONTEXT;
    j->ok = ok;
    return NULL;
}

static void *surface_conflict_thread(void *arg) {
    struct handoff_job *j = arg;
    int ok = 1;
    ok = ok && !eglMakeCurrent(j->d, j->surf, j->surf, j->ctx) &&
         eglGetError() == EGL_BAD_ACCESS;
    ok = ok && eglGetCurrentContext() == EGL_NO_CONTEXT;
    barrier_wait(j->barrier);
    barrier_wait(j->barrier);
    j->ok = ok;
    return NULL;
}

static void *thread_exit_job(void *arg) {
    struct handoff_job *j = arg;
    int ok = 1;
    ok = ok && eglMakeCurrent(j->d, j->surf, j->surf, j->ctx) &&
         eglGetCurrentContext() == j->ctx;
    if (ok) {
        unsigned char px[4];
        glViewport(0, 0, 32, 32);
        glClearColor(0.2f, 0.4f, 0.6f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
        glReadPixels(8, 8, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, px);
        ok = pixel_eq(px, 51, 102, 153, 255) && glGetError() == GL_NO_ERROR;
        /* Leave the last clear queued. The destructor must submit this
         * thread's batch before another thread can reclaim the context. */
        glClearColor(0.6f, 0.4f, 0.2f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
    }
    /* Intentionally return without eglReleaseThread/destroy. */
    j->ok = ok;
    return NULL;
}

static int test_threads_advanced(EGLDisplay d, EGLConfig config) {
    int ok = 1;
    struct test_barrier barrier;
    barrier_init(&barrier, 4);
    struct render_job jobs[4];
    pthread_t threads[4];
    for (int i = 0; i < 4; ++i)
        jobs[i] = (struct render_job){ .d = d, .config = config, .barrier = &barrier,
                                       .index = i, .ok = 0, .error_case = 0 };
    int created = 1;
    for (int i = 0; i < 4; ++i) {
        if (pthread_create(&threads[i], NULL, render_thread, &jobs[i])) {
            created = 0;
            break;
        }
        /* Barrier expects four participants; if creation fails later, the
         * already started threads cannot wait forever. Creation in this
         * single-threaded process succeeds deterministically. */
    }
    if (created) {
        for (int i = 0; i < 4; ++i)
            pthread_join(threads[i], NULL);
        for (int i = 0; i < 4; ++i)
            ok = ok && jobs[i].ok;
    } else {
        ok = 0;
    }
    barrier_destroy(&barrier);
    /* Per-thread EGL error state. */
    barrier_init(&barrier, 2);
    struct render_job errors[2];
    pthread_t et[2];
    for (int i = 0; i < 2; ++i) {
        errors[i] = (struct render_job){ .d = d, .config = config, .barrier = &barrier,
                                         .index = i, .ok = 0, .error_case = 1 };
        ok = ok && pthread_create(&et[i], NULL, render_thread, &errors[i]) == 0;
    }
    for (int i = 0; i < 2; ++i)
        pthread_join(et[i], NULL);
    for (int i = 0; i < 2; ++i)
        ok = ok && errors[i].ok;
    barrier_destroy(&barrier);
    if (!ok)
        return 0;
    /* Context and surface ownership follows threads, not the process. */
    EGLContext main_ctx = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext other_ctx = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface main_pb = make_pbuffer(d, config, 32, 32);
    EGLSurface other_pb = make_pbuffer(d, config, 32, 32);
    ok = main_ctx != EGL_NO_CONTEXT && other_ctx != EGL_NO_CONTEXT &&
         main_pb != EGL_NO_SURFACE && other_pb != EGL_NO_SURFACE &&
         eglMakeCurrent(d, main_pb, main_pb, main_ctx);
    if (!ok)
        return 0;
    struct test_barrier handoff_barrier;
    barrier_init(&handoff_barrier, 2);
    struct handoff_job conflict = { .d = d, .config = config, .ctx = other_ctx,
                                    .surf = main_pb, .barrier = &handoff_barrier, .ok = 0 };
    pthread_t ct;
    if (pthread_create(&ct, NULL, surface_conflict_thread, &conflict))
        return 0;
    barrier_wait(&handoff_barrier);
    /* Main still owns its context while the other thread owns its own. */
    ok = ok && eglGetCurrentContext() == main_ctx;
    unsigned char px[4];
    glViewport(0, 0, 32, 32);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
    barrier_wait(&handoff_barrier);
    pthread_join(ct, NULL);
    ok = ok && conflict.ok;
    barrier_destroy(&handoff_barrier);
    /* Legal handoff to another thread and back. */
    barrier_init(&handoff_barrier, 2);
    struct handoff_job handoff = { .d = d, .config = config, .ctx = main_ctx,
                                   .surf = main_pb, .barrier = &handoff_barrier, .ok = 0 };
    pthread_t ht;
    if (pthread_create(&ht, NULL, handoff_thread, &handoff))
        return 0;
    barrier_wait(&handoff_barrier);
    ok = ok && eglGetCurrentContext() == main_ctx;
    ok = ok && eglReleaseThread() && eglGetCurrentContext() == EGL_NO_CONTEXT;
    barrier_wait(&handoff_barrier);
    barrier_wait(&handoff_barrier);
    pthread_join(ht, NULL);
    ok = ok && handoff.ok;
    barrier_destroy(&handoff_barrier);
    ok = ok && eglMakeCurrent(d, main_pb, main_pb, main_ctx);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255);
    /* Thread exit releases its binding but keeps valid objects usable. */
    EGLContext exit_ctx = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface exit_pb = make_pbuffer(d, config, 32, 32);
    ok = ok && exit_ctx != EGL_NO_CONTEXT && exit_pb != EGL_NO_SURFACE;
    struct handoff_job exit_job = { .d = d, .config = config, .ctx = exit_ctx,
                                     .surf = exit_pb, .barrier = NULL, .ok = 0 };
    pthread_t xt;
    if (pthread_create(&xt, NULL, thread_exit_job, &exit_job))
        return 0;
    pthread_join(xt, NULL);
    ok = ok && exit_job.ok;
    ok = ok && eglMakeCurrent(d, exit_pb, exit_pb, exit_ctx);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 153, 102, 51, 255);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && eglReleaseThread() && eglGetCurrentContext() == EGL_NO_CONTEXT;
    ok = ok && eglMakeCurrent(d, main_pb, main_pb, main_ctx);
    /* The handoff thread cleared green into this same surface. */
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255);
    glViewport(0, 0, 32, 32);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, main_pb) && eglDestroySurface(d, other_pb) &&
         eglDestroySurface(d, exit_pb) && eglDestroyContext(d, main_ctx) &&
         eglDestroyContext(d, other_ctx) && eglDestroyContext(d, exit_ctx);
    (void)eglGetError();
    return ok;
}


struct swap_peer_job {
    EGLDisplay d;
    EGLContext ctx;
    EGLSurface own, peer;
    struct test_barrier *barrier;
    int ok;
};

static void *swap_peer_thread(void *arg) {
    struct swap_peer_job *j = arg;
    int ok = eglMakeCurrent(j->d, j->own, j->own, j->ctx) &&
             eglGetCurrentContext() == j->ctx &&
             eglGetCurrentSurface(EGL_DRAW) == j->own;
    unsigned char px[4];
    if (ok) {
        glViewport(0, 0, 32, 32);
        glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
        ok = read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255);
    }
    barrier_wait(j->barrier);
    ok = ok && !eglSwapBuffers(j->d, j->peer) &&
         eglGetError() == EGL_BAD_SURFACE &&
         eglGetCurrentContext() == j->ctx &&
         eglGetCurrentSurface(EGL_DRAW) == j->own &&
         read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255);
    barrier_wait(j->barrier);
    ok = ok && eglSwapBuffers(j->d, j->own) &&
         eglGetCurrentContext() == j->ctx &&
         eglGetCurrentSurface(EGL_DRAW) == j->own;
    j->ok = ok;
    return NULL;
}

static int test_swap_validation(Display *dpy, Window root, EGLDisplay d, EGLConfig config) {
    int ok = 1;
    unsigned char px[4];
    Window wa = make_window(dpy, root, NULL);
    Window wb = make_window(dpy, root, NULL);
    Window wt = make_window(dpy, root, NULL);
    EGLSurface sa = eglCreateWindowSurface(d, config, (EGLNativeWindowType)wa, NULL);
    EGLSurface sb = eglCreateWindowSurface(d, config, (EGLNativeWindowType)wb, NULL);
    EGLSurface st = eglCreateWindowSurface(d, config, (EGLNativeWindowType)wt, NULL);
    EGLContext ca = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext cb = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface pb = make_pbuffer(d, config, 16, 16);
    if (sa == EGL_NO_SURFACE || sb == EGL_NO_SURFACE || st == EGL_NO_SURFACE ||
        ca == EGL_NO_CONTEXT || cb == EGL_NO_CONTEXT || pb == EGL_NO_SURFACE)
        return 0;

    /* No current context: swapping a valid window is BAD_SURFACE. */
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && !eglSwapBuffers(d, sa) && eglGetError() == EGL_BAD_SURFACE &&
         eglGetCurrentContext() == EGL_NO_CONTEXT;

    ok = ok && eglMakeCurrent(d, sa, sa, ca);
    glViewport(0, 0, W, H);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);

    /* Another thread's current draw surface cannot be swapped. */
    struct test_barrier barrier;
    barrier_init(&barrier, 2);
    struct swap_peer_job peer = { .d = d, .ctx = cb, .own = sb, .peer = sa,
                                  .barrier = &barrier, .ok = 0 };
    pthread_t thread;
    int created = pthread_create(&thread, NULL, swap_peer_thread, &peer) == 0;
    ok = ok && created;
    if (created) {
        barrier_wait(&barrier);
        ok = ok && eglGetCurrentContext() == ca &&
             eglGetCurrentSurface(EGL_DRAW) == sa &&
             !eglSwapBuffers(d, sb) && eglGetError() == EGL_BAD_SURFACE &&
             eglGetCurrentContext() == ca &&
             eglGetCurrentSurface(EGL_DRAW) == sa &&
             read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
        barrier_wait(&barrier);
        ok = ok && eglSwapBuffers(d, sa) && eglGetError() == EGL_SUCCESS &&
             read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
        pthread_join(thread, NULL);
        ok = ok && peer.ok;
    }
    barrier_destroy(&barrier);

    /* A read surface is not a valid swap argument even in draw/read split. */
    ok = ok && eglMakeCurrent(d, sa, sb, ca);
    glViewport(0, 0, W, H);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && !eglSwapBuffers(d, sb) && eglGetError() == EGL_BAD_SURFACE &&
         eglGetCurrentContext() == ca &&
         eglGetCurrentSurface(EGL_DRAW) == sa &&
         eglGetCurrentSurface(EGL_READ) == sb;
    ok = ok && eglSwapBuffers(d, sa) && eglGetError() == EGL_SUCCESS &&
         read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255);

    /* The draw surface of a different context in the same thread is rejected. */
    ok = ok && !eglSwapBuffers(d, sb) && eglGetError() == EGL_BAD_SURFACE;
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);

    /* Destroyed or already invalid surfaces are rejected without affecting state. */
    ok = ok && eglMakeCurrent(d, st, st, ca);
    glViewport(0, 0, W, H);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglDestroySurface(d, st);
    ok = ok && !eglSwapBuffers(d, st) && eglGetError() == EGL_BAD_SURFACE &&
         eglGetCurrentContext() == ca && eglGetCurrentSurface(EGL_DRAW) == st;
    ok = ok && eglMakeCurrent(d, sa, sa, ca) &&
         read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255) &&
         !eglSwapBuffers(d, st) && eglGetError() == EGL_BAD_SURFACE &&
         !eglSwapBuffers(d, EGL_NO_SURFACE) && eglGetError() == EGL_BAD_SURFACE &&
         !eglSwapBuffers(d, pb) && eglGetError() == EGL_BAD_SURFACE &&
         eglGetCurrentContext() == ca && eglGetCurrentSurface(EGL_DRAW) == sa;

    /* Valid draws still render and present after the rejected calls. */
    glViewport(0, 0, W, H);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglSwapBuffers(d, sa) && eglGetError() == EGL_SUCCESS &&
         read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255);
    XSync(dpy, False);
    XImage *image = XGetImage(dpy, wa, W / 2, H / 2, 1, 1, AllPlanes, ZPixmap);
    if (image) {
        unsigned long pixel = XGetPixel(image, 0, 0);
        int r = (pixel >> 16) & 255, g = (pixel >> 8) & 255, b = pixel & 255;
        ok = ok && g > 220 && r < 40 && b < 40;
        XDestroyImage(image);
    } else {
        ok = 0;
    }
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, sa) && eglDestroySurface(d, sb) &&
         eglDestroySurface(d, pb) && eglDestroyContext(d, ca) && eglDestroyContext(d, cb);
    (void)eglGetError();
    XDestroyWindow(dpy, wa);
    XDestroyWindow(dpy, wb);
    XDestroyWindow(dpy, wt);
    XSync(dpy, False);
    return ok;
}

static int texture_pixel(GLuint tex, int x, int y, unsigned char out[4]) {
    GLuint fbo = 0;
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
    int ok = fbo != 0 && glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    if (ok) {
        memset(out, 0, 4);
        glReadPixels(x, y, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, out);
    }
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glDeleteFramebuffers(1, &fbo);
    return ok;
}

static int test_framebuffer_cache(Display *dpy, Window root, EGLDisplay d, EGLConfig config) {
    int ok = 1;
    unsigned char px[4];
    Window win = make_window(dpy, root, NULL);
    EGLContext c1 = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext c2 = c1 != EGL_NO_CONTEXT ? make_context(d, config, c1) : EGL_NO_CONTEXT;
    EGLSurface ws = eglCreateWindowSurface(d, config, (EGLNativeWindowType)win, NULL);
    EGLSurface p1 = make_pbuffer(d, config, 16, 16);
    EGLSurface p2 = make_pbuffer(d, config, 24, 24);
    EGLSurface p3 = make_pbuffer(d, config, 32, 32);
    if (c1 == EGL_NO_CONTEXT || c2 == EGL_NO_CONTEXT || ws == EGL_NO_SURFACE ||
        p1 == EGL_NO_SURFACE || p2 == EGL_NO_SURFACE || p3 == EGL_NO_SURFACE)
        return 0;

    /* Window draw + pbuffer read: ReadPixels binds the pbuffer FBO. */
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    glViewport(0, 0, 16, 16);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, p2, p2, c1);
    glViewport(0, 0, 24, 24);
    glClearColor(1.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, ws, ws, c1);
    glViewport(0, 0, W, H);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);

    GLuint dummy = 0;
    ok = ok && eglMakeCurrent(d, ws, p1, c1);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    glGenFramebuffers(1, &dummy);
    glDeleteFramebuffers(1, &dummy);
    glViewport(0, 0, W, H);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, ws, ws, c1);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 0, 0, 255, 255);

    /* CopyTexImage2D/SubImage2D read the split read surface, not the draw surface. */
    GLuint tex = 0;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 16, 16, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    ok = ok && eglMakeCurrent(d, ws, p1, c1);
    glViewport(0, 0, W, H);
    glBindTexture(GL_TEXTURE_2D, tex);
    glCopyTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 0, 0, 16, 16, 0);
    glGenFramebuffers(1, &dummy);
    glDeleteFramebuffers(1, &dummy);
    glClearColor(1.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && texture_pixel(tex, 4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, ws, ws, c1);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 255, 255);
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);

    /* Pbuffer draw + different pbuffer read, then CopyTexSubImage2D. */
    ok = ok && eglMakeCurrent(d, p1, p2, c1);
    glViewport(0, 0, 16, 16);
    glBindTexture(GL_TEXTURE_2D, tex);
    glCopyTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, 0, 0, 8, 8);
    glGenFramebuffers(1, &dummy);
    glDeleteFramebuffers(1, &dummy);
    glClearColor(0.0f, 1.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 255, 0, 255);
    ok = ok && texture_pixel(tex, 4, 4, px) && pixel_eq(px, 255, 255, 0, 255);
    ok = ok && texture_pixel(tex, 12, 12, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, p2, p2, c1);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 255, 255);

    /* Pbuffer draw + window read. */
    ok = ok && eglMakeCurrent(d, ws, ws, c1);
    glViewport(0, 0, W, H);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglMakeCurrent(d, p1, ws, c1);
    glViewport(0, 0, 16, 16);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
    glGenFramebuffers(1, &dummy);
    glDeleteFramebuffers(1, &dummy);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && eglMakeCurrent(d, ws, ws, c1);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);

    /* Deleting the bound application FBO returns to the draw surface target. */
    GLuint t2 = 0, fbo2 = 0;
    glGenTextures(1, &t2);
    glBindTexture(GL_TEXTURE_2D, t2);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 8, 8, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &fbo2);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo2);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, t2, 0);
    ok = ok && eglMakeCurrent(d, ws, p1, c1);
    glViewport(0, 0, 8, 8);
    glClearColor(1.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 255, 255);
    glDeleteFramebuffers(1, &fbo2);
    GLint binding = -1;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &binding);
    glViewport(0, 0, W, H);
    glClearColor(0.0f, 1.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && binding == 0 && glGetError() == GL_NO_ERROR;
    ok = ok && eglMakeCurrent(d, ws, ws, c1);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 255, 255);
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);

    /* Context and surface switching keep cached bindings and contents. */
    ok = ok && eglMakeCurrent(d, p3, p3, c2);
    glViewport(0, 0, 32, 32);
    glClearColor(1.0f, 1.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 255, 255, 255);
    ok = ok && eglMakeCurrent(d, ws, p1, c1);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    glGenFramebuffers(1, &dummy);
    glDeleteFramebuffers(1, &dummy);
    glViewport(0, 0, W, H);
    glClearColor(1.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglMakeCurrent(d, p3, p3, c2);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 255, 255, 255);
    ok = ok && eglMakeCurrent(d, ws, ws, c1);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);

    ok = ok && glGetError() == GL_NO_ERROR;
    glDeleteTextures(1, &tex);
    glDeleteTextures(1, &t2);
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, ws) && eglDestroySurface(d, p1) &&
         eglDestroySurface(d, p2) && eglDestroySurface(d, p3) &&
         eglDestroyContext(d, c1) && eglDestroyContext(d, c2);
    (void)eglGetError();
    XDestroyWindow(dpy, win);
    XSync(dpy, False);
    return ok;
}

static void fault_file(const char *name, int present) {
    char path[80];
    snprintf(path, sizeof path, "/tmp/fajita-fault-%s", name);
    if (present) {
        int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        if (fd >= 0)
            close(fd);
    } else {
        unlink(path);
    }
}

static int test_resource_failures(Display *dpy, Window root, EGLDisplay d, EGLConfig config) {
    static const char *const points[] = {
        "context", "window-gbm", "window-egl", "pbuffer-backing", "pbuffer-fbo",
        "make-current",
    };
    for (unsigned i = 0; i < sizeof points / sizeof *points; ++i)
        fault_file(points[i], 0);
    fault_file("pbuffer-restore-context", 0);
    int ok = 1;
    unsigned char px[4];
    EGLContext keep = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface keep_pb = make_pbuffer(d, config, 32, 32);
    Window win = make_window(dpy, root, NULL);
    if (keep == EGL_NO_CONTEXT || keep_pb == EGL_NO_SURFACE)
        return 0;
    ok = ok && eglMakeCurrent(d, keep_pb, keep_pb, keep);
    glViewport(0, 0, 32, 32);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);

    /* Context allocation failure is EGL_BAD_ALLOC and preserves the binding. */
    for (int round = 0; round < 2; ++round) {
        fault_file("context", 1);
        EGLContext bad = make_context(d, config, round ? keep : EGL_NO_CONTEXT);
        EGLint err = eglGetError();
        fault_file("context", 0);
        ok = ok && bad == EGL_NO_CONTEXT && err == EGL_BAD_ALLOC &&
             eglGetCurrentContext() == keep &&
             eglGetCurrentSurface(EGL_DRAW) == keep_pb &&
             read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
    }
    if (!ok) printf("APPGLTEST resource_failures_block=context\n");
    EGLContext extra = make_context(d, config, EGL_NO_CONTEXT);
    ok = ok && extra != EGL_NO_CONTEXT && eglDestroyContext(d, extra);
    extra = make_context(d, config, keep);
    ok = ok && extra != EGL_NO_CONTEXT && eglDestroyContext(d, extra);
    if (!ok) printf("APPGLTEST resource_failures_block=context_extra\n");

    /* Window surface GBM and EGL surface allocation failures clean up. */
    for (int round = 0; round < 2; ++round) {
        for (int stage = 0; stage < 2; ++stage) {
            const char *point = stage ? "window-egl" : "window-gbm";
            fault_file(point, 1);
            EGLSurface bad = eglCreateWindowSurface(d, config, (EGLNativeWindowType)win, NULL);
            EGLint err = eglGetError();
            fault_file(point, 0);
            ok = ok && bad == EGL_NO_SURFACE && err == EGL_BAD_ALLOC &&
                 eglGetCurrentContext() == keep &&
                 eglGetCurrentSurface(EGL_DRAW) == keep_pb &&
                 read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
        }
    }
    EGLSurface ws = eglCreateWindowSurface(d, config, (EGLNativeWindowType)win, NULL);
    ok = ok && ws != EGL_NO_SURFACE && eglGetError() == EGL_SUCCESS;
    if (!ok) printf("APPGLTEST resource_failures_block=window\n");

    /* Pbuffer backing/FBO creation failures report BAD_ALLOC and roll back. */
    for (int stage = 0; stage < 2; ++stage) {
        const char *point = stage ? "pbuffer-fbo" : "pbuffer-backing";
        EGLSurface target = make_pbuffer(d, config, 16, 16);
        ok = ok && target != EGL_NO_SURFACE;
        fault_file(point, 1);
        int made = eglMakeCurrent(d, target, target, keep);
        EGLint err = eglGetError();
        fault_file(point, 0);
        ok = ok && !made && err == EGL_BAD_ALLOC &&
             eglGetCurrentContext() == keep &&
             eglGetCurrentSurface(EGL_DRAW) == keep_pb &&
             read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
        ok = ok && eglMakeCurrent(d, target, target, keep);
        glViewport(0, 0, 16, 16);
        glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
        ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
        ok = ok && eglMakeCurrent(d, keep_pb, keep_pb, keep);
        ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
        ok = ok && eglDestroySurface(d, target);
    }
    EGLSurface pbf = make_pbuffer(d, config, 16, 16);
    ok = ok && pbf != EGL_NO_SURFACE;
    if (!ok) printf("APPGLTEST resource_failures_block=pbuffer\n");

    /* Switching failure keeps the old context, surfaces and pixels. */
    fault_file("make-current", 1);
    int made = eglMakeCurrent(d, pbf, pbf, keep);
    EGLint err = eglGetError();
    fault_file("make-current", 0);
    ok = ok && !made && err == EGL_BAD_ALLOC &&
         eglGetCurrentContext() == keep &&
         eglGetCurrentSurface(EGL_DRAW) == keep_pb &&
         read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && eglMakeCurrent(d, pbf, pbf, keep);
    if (!ok) printf("APPGLTEST resource_failures_block=make_current\n");

    EGLContext other = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface other_pb = make_pbuffer(d, config, 16, 16);
    ok = ok && other != EGL_NO_CONTEXT && other_pb != EGL_NO_SURFACE &&
         eglMakeCurrent(d, other_pb, other_pb, other);
    glViewport(0, 0, 16, 16);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    fault_file("make-current", 1);
    made = eglMakeCurrent(d, keep_pb, keep_pb, keep);
    err = eglGetError();
    fault_file("make-current", 0);
    ok = ok && !made && err == EGL_BAD_ALLOC &&
         eglGetCurrentContext() == other &&
         eglGetCurrentSurface(EGL_DRAW) == other_pb &&
         read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    ok = ok && eglMakeCurrent(d, keep_pb, keep_pb, keep);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
    if (!ok) printf("APPGLTEST resource_failures_block=cross_group\n");

    /* The window surface created after failures renders normally. */
    ok = ok && eglMakeCurrent(d, ws, ws, keep);
    glViewport(0, 0, W, H);
    glClearColor(0.0f, 1.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 255, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    if (!ok) printf("APPGLTEST resource_failures_block=window_render\n");
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, ws) && eglDestroySurface(d, pbf) &&
         eglDestroySurface(d, other_pb) && eglDestroySurface(d, keep_pb) &&
         eglDestroyContext(d, other) && eglDestroyContext(d, keep);
    if (!ok) printf("APPGLTEST resource_failures_block=cleanup\n");
    (void)eglGetError();
    for (unsigned i = 0; i < sizeof points / sizeof *points; ++i)
        fault_file(points[i], 0);
    fault_file("pbuffer-restore-context", 0);
    XDestroyWindow(dpy, win);
    XSync(dpy, False);
    return ok;
}

extern int gles_probe_stats(unsigned *client_objects, unsigned *client_bytes,
                            unsigned *worker_objects, unsigned *worker_bytes,
                            unsigned *worker_real);
extern unsigned gles_probe_internal_cursor(void);
extern int gles_probe_object_stats(unsigned kind, unsigned *live, unsigned *entries,
                                   unsigned *capacity, unsigned *bytes,
                                   unsigned *bind_count, unsigned *bind_cap);

static int buffer_stats(unsigned *co, unsigned *cb, unsigned *wo, unsigned *wb, unsigned *wr) {
    *co = *cb = *wo = *wb = *wr = 0xffffffffu;
    return gles_probe_stats(co, cb, wo, wb, wr);
}

static int stats_are(unsigned co, unsigned cb, unsigned wo, unsigned wb, unsigned wr,
                     unsigned eco, unsigned ecb, unsigned ewo, unsigned ewb, unsigned ewr) {
    return co == eco && cb == ecb && wo == ewo && wb == ewb && wr == ewr;
}

static int test_buffer_gc(EGLDisplay d, EGLConfig config) {
    int ok = 1;
    static unsigned char payload[64 * 1024];
    for (unsigned i = 0; i < sizeof payload; ++i)
        payload[i] = (unsigned char)(i * 37 + 11);
    EGLContext c1 = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext c2 = c1 != EGL_NO_CONTEXT ? make_context(d, config, c1) : EGL_NO_CONTEXT;
    EGLSurface p1 = make_pbuffer(d, config, 32, 32);
    EGLSurface p2 = make_pbuffer(d, config, 32, 32);
    if (c1 == EGL_NO_CONTEXT || c2 == EGL_NO_CONTEXT ||
        p1 == EGL_NO_SURFACE || p2 == EGL_NO_SURFACE)
        return 0;
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    unsigned co = 0, cb = 0, wo = 0, wb = 0, wr = 0;
    ok = ok && buffer_stats(&co, &cb, &wo, &wb, &wr);
    const unsigned base_co = co, base_cb = cb, base_wo = wo, base_wb = wb, base_wr = wr;
    const GLsizeiptr size = (GLsizeiptr)sizeof payload;
    /* Binding zero releases a deleted shared ARRAY_BUFFER's last reference. */
    for (int round = 0; round < 32 && ok; ++round) {
        GLuint name = 0;
        glGenBuffers(1, &name);
        glBindBuffer(GL_ARRAY_BUFFER, name);
        glBufferData(GL_ARRAY_BUFFER, size, payload, GL_STATIC_DRAW);
        GLint binding = -1, stored = 0;
        glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &binding);
        glGetBufferParameteriv(GL_ARRAY_BUFFER, GL_BUFFER_SIZE, &stored);
        ok = ok && name && binding == (GLint)name && stored == size;
        ok = ok && buffer_stats(&co, &cb, &wo, &wb, &wr) &&
             stats_are(co, cb, wo, wb, wr, base_co + 1, base_cb + (unsigned)size,
                       base_wo + 1, base_wb + (unsigned)size, base_wr + 1);
        ok = ok && eglMakeCurrent(d, p2, p2, c2);
        glBindBuffer(GL_ARRAY_BUFFER, name);
        glGetBufferParameteriv(GL_ARRAY_BUFFER, GL_BUFFER_SIZE, &stored);
        ok = ok && stored == size;
        ok = ok && eglMakeCurrent(d, p1, p1, c1);
        glDeleteBuffers(1, &name);
        glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &binding);
        ok = ok && !glIsBuffer(name) && binding == 0;
        ok = ok && buffer_stats(&co, &cb, &wo, &wb, &wr) &&
             stats_are(co, cb, wo, wb, wr, base_co + 1, base_cb + (unsigned)size,
                       base_wo + 1, base_wb + (unsigned)size, base_wr + 1);
        ok = ok && eglMakeCurrent(d, p2, p2, c2);
        glBindBuffer(GL_ARRAY_BUFFER, 0);
        ok = ok && buffer_stats(&co, &cb, &wo, &wb, &wr) &&
             stats_are(co, cb, wo, wb, wr, base_co, base_cb, base_wo, base_wb, base_wr);
    }
    /* Replacing ARRAY_BUFFER releases the old deleted object immediately. */
    for (int round = 0; round < 32 && ok; ++round) {
        GLuint old = 0, next = 0;
        ok = ok && eglMakeCurrent(d, p1, p1, c1);
        glGenBuffers(1, &old);
        glBindBuffer(GL_ARRAY_BUFFER, old);
        glBufferData(GL_ARRAY_BUFFER, size, payload, GL_STATIC_DRAW);
        ok = ok && eglMakeCurrent(d, p2, p2, c2) && old;
        glBindBuffer(GL_ARRAY_BUFFER, old);
        ok = ok && eglMakeCurrent(d, p1, p1, c1);
        glDeleteBuffers(1, &old);
        ok = ok && eglMakeCurrent(d, p2, p2, c2);
        glGenBuffers(1, &next);
        glBindBuffer(GL_ARRAY_BUFFER, next);
        glBufferData(GL_ARRAY_BUFFER, size / 2, payload, GL_STATIC_DRAW);
        GLint stored = 0;
        glGetBufferParameteriv(GL_ARRAY_BUFFER, GL_BUFFER_SIZE, &stored);
        ok = ok && next && stored == size / 2;
        ok = ok && buffer_stats(&co, &cb, &wo, &wb, &wr) &&
             stats_are(co, cb, wo, wb, wr, base_co + 1, base_cb + (unsigned)(size / 2),
                       base_wo + 1, base_wb + (unsigned)(size / 2), base_wr + 1);
        glDeleteBuffers(1, &next);
        ok = ok && buffer_stats(&co, &cb, &wo, &wb, &wr) &&
             stats_are(co, cb, wo, wb, wr, base_co, base_cb, base_wo, base_wb, base_wr);
    }
    /* ELEMENT_ARRAY_BUFFER bind zero and replacement release the object. */
    for (int round = 0; round < 32 && ok; ++round) {
        GLuint first = 0, second = 0;
        ok = ok && eglMakeCurrent(d, p1, p1, c1);
        glGenBuffers(1, &first);
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, first);
        glBufferData(GL_ELEMENT_ARRAY_BUFFER, size, payload, GL_STATIC_DRAW);
        ok = ok && eglMakeCurrent(d, p2, p2, c2) && first;
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, first);
        ok = ok && eglMakeCurrent(d, p1, p1, c1);
        glDeleteBuffers(1, &first);
        ok = ok && eglMakeCurrent(d, p2, p2, c2);
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, 0);
        ok = ok && buffer_stats(&co, &cb, &wo, &wb, &wr) &&
             stats_are(co, cb, wo, wb, wr, base_co, base_cb, base_wo, base_wb, base_wr);
        ok = ok && eglMakeCurrent(d, p1, p1, c1);
        glGenBuffers(1, &first);
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, first);
        glBufferData(GL_ELEMENT_ARRAY_BUFFER, size, payload, GL_STATIC_DRAW);
        ok = ok && eglMakeCurrent(d, p2, p2, c2) && first;
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, first);
        ok = ok && eglMakeCurrent(d, p1, p1, c1);
        glDeleteBuffers(1, &first);
        ok = ok && eglMakeCurrent(d, p2, p2, c2);
        glGenBuffers(1, &second);
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, second);
        glBufferData(GL_ELEMENT_ARRAY_BUFFER, size / 4, payload, GL_STATIC_DRAW);
        glDeleteBuffers(1, &second);
        ok = ok && buffer_stats(&co, &cb, &wo, &wb, &wr) &&
             stats_are(co, cb, wo, wb, wr, base_co, base_cb, base_wo, base_wb, base_wr);
    }
    /* Replacing the vertex attribute reference releases the last holder. */
    for (int round = 0; round < 32 && ok; ++round) {
        GLuint name = 0;
        ok = ok && eglMakeCurrent(d, p1, p1, c1);
        glGenBuffers(1, &name);
        glBindBuffer(GL_ARRAY_BUFFER, name);
        glBufferData(GL_ARRAY_BUFFER, size, payload, GL_STATIC_DRAW);
        ok = ok && eglMakeCurrent(d, p2, p2, c2) && name;
        glBindBuffer(GL_ARRAY_BUFFER, name);
        glVertexAttribPointer(0, 4, GL_FLOAT, GL_FALSE, 16, (const void *)0);
        glBindBuffer(GL_ARRAY_BUFFER, 0);
        GLint binding = -1;
        glGetVertexAttribiv(0, GL_VERTEX_ATTRIB_ARRAY_BUFFER_BINDING, &binding);
        ok = ok && binding == (GLint)name;
        ok = ok && eglMakeCurrent(d, p1, p1, c1);
        glDeleteBuffers(1, &name);
        ok = ok && buffer_stats(&co, &cb, &wo, &wb, &wr) &&
             stats_are(co, cb, wo, wb, wr, base_co + 1, base_cb + (unsigned)size,
                       base_wo + 1, base_wb + (unsigned)size, base_wr + 1);
        ok = ok && eglMakeCurrent(d, p2, p2, c2);
        glVertexAttribPointer(0, 4, GL_FLOAT, GL_FALSE, 16, (const void *)0);
        ok = ok && buffer_stats(&co, &cb, &wo, &wb, &wr) &&
             stats_are(co, cb, wo, wb, wr, base_co, base_cb, base_wo, base_wb, base_wr);
    }
    /* Destroying a context holding the last reference reclaims all storage. */
    for (int round = 0; round < 16 && ok; ++round) {
        EGLContext extra = make_context(d, config, c1);
        EGLSurface surface = make_pbuffer(d, config, 32, 32);
        GLuint name = 0;
        ok = ok && extra != EGL_NO_CONTEXT && surface != EGL_NO_SURFACE &&
             eglMakeCurrent(d, p1, p1, c1);
        glGenBuffers(1, &name);
        glBindBuffer(GL_ARRAY_BUFFER, name);
        glBufferData(GL_ARRAY_BUFFER, size, payload, GL_STATIC_DRAW);
        ok = ok && eglMakeCurrent(d, surface, surface, extra) && name;
        glBindBuffer(GL_ARRAY_BUFFER, name);
        ok = ok && eglMakeCurrent(d, p1, p1, c1);
        glDeleteBuffers(1, &name);
        ok = ok && buffer_stats(&co, &cb, &wo, &wb, &wr) &&
             stats_are(co, cb, wo, wb, wr, base_co + 1, base_cb + (unsigned)size,
                       base_wo + 1, base_wb + (unsigned)size, base_wr + 1);
        ok = ok && eglDestroyContext(d, extra) && eglDestroySurface(d, surface);
        ok = ok && buffer_stats(&co, &cb, &wo, &wb, &wr) &&
             stats_are(co, cb, wo, wb, wr, base_co, base_cb, base_wo, base_wb, base_wr);
    }
    ok = ok && glGetError() == GL_NO_ERROR;
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, p1) && eglDestroySurface(d, p2) &&
         eglDestroyContext(d, c2) && eglDestroyContext(d, c1);
    (void)eglGetError();
    return ok;
}

static GLuint probe_internal_name(unsigned tag, unsigned n) {
    return 0x7f000000u | (tag << 22) | (n & 0x3fffffu);
}

static int test_namespace_isolation(EGLDisplay d, EGLConfig config) {
    int ok = 1;
    unsigned char px[4];
    EGLContext c1 = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext c2 = c1 != EGL_NO_CONTEXT ? make_context(d, config, c1) : EGL_NO_CONTEXT;
    EGLSurface p1 = make_pbuffer(d, config, 32, 32);
    EGLSurface p2 = make_pbuffer(d, config, 16, 16);
    if (c1 == EGL_NO_CONTEXT || c2 == EGL_NO_CONTEXT ||
        p1 == EGL_NO_SURFACE || p2 == EGL_NO_SURFACE)
        return 0;
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    glViewport(0, 0, 32, 32);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
    unsigned cursor = gles_probe_internal_cursor();
    ok = ok && cursor > 1;
    GLuint tex = 0, rb = 0, fbo = 0;
    glGenTextures(1, &tex);
    glGenRenderbuffers(1, &rb);
    glGenFramebuffers(1, &fbo);
    ok = ok && tex && rb && fbo &&
         !glIsTexture(tex) && !glIsRenderbuffer(rb) && !glIsFramebuffer(fbo);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 16, 16, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    ok = ok && glIsTexture(tex);
    glBindRenderbuffer(GL_RENDERBUFFER, rb);
    glRenderbufferStorage(GL_RENDERBUFFER, GL_DEPTH_COMPONENT16, 16, 16);
    ok = ok && glIsRenderbuffer(rb);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_RENDERBUFFER, rb);
    ok = ok && glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    GLint type = -1, name = -1;
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                          GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, &type);
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                          GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &name);
    ok = ok && type == GL_TEXTURE && name == (GLint)tex;
    type = name = -1;
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT,
                                          GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, &type);
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT,
                                          GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &name);
    ok = ok && type == GL_RENDERBUFFER && name == (GLint)rb;
    glViewport(0, 0, 16, 16);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    if (!ok) printf("APPGLTEST ns_block=setup\n");
    /* Names inside the adapter's internal ranges remain usable by the
     * application and must never alias pbuffer/FBO backing objects. */
    unsigned first = cursor > 12 ? cursor - 12 : 1;
    for (unsigned n = first; n < cursor; ++n) {
        for (unsigned tag = 1; tag <= 3; ++tag) {
            GLuint candidate = probe_internal_name(tag, n);
            glBindTexture(GL_TEXTURE_2D, candidate);
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 4, 4, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
            GLint binding = -1;
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &binding);
            ok = ok && binding == (GLint)candidate && glIsTexture(candidate);
            if (!ok) printf("APPGLTEST ns_block=cand_tex n=%u tag=%u\n", n, tag);
            GLboolean bv = GL_FALSE;
            GLfloat fv = -1.0f;
            glGetBooleanv(GL_TEXTURE_BINDING_2D, &bv);
            glGetFloatv(GL_TEXTURE_BINDING_2D, &fv);
            ok = ok && bv == GL_TRUE && fv == (GLfloat)candidate;
            glBindRenderbuffer(GL_RENDERBUFFER, candidate);
            glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA4, 4, 4);
            glGetIntegerv(GL_RENDERBUFFER_BINDING, &binding);
            ok = ok && binding == (GLint)candidate && glIsRenderbuffer(candidate);
            if (!ok) printf("APPGLTEST ns_block=cand_rb n=%u tag=%u\n", n, tag);
            glBindFramebuffer(GL_FRAMEBUFFER, candidate);
            glGetIntegerv(GL_FRAMEBUFFER_BINDING, &binding);
            ok = ok && binding == (GLint)candidate && glIsFramebuffer(candidate);
            if (!ok) printf("APPGLTEST ns_block=cand_fbo n=%u tag=%u\n", n, tag);
            glBindFramebuffer(GL_FRAMEBUFFER, fbo);
            glDeleteFramebuffers(1, &candidate);
            glDeleteRenderbuffers(1, &candidate);
            glDeleteTextures(1, &candidate);
            ok = ok && !glIsFramebuffer(candidate) &&
                 !glIsRenderbuffer(candidate) && !glIsTexture(candidate);
        }
    }
    ok = ok && glGetError() == GL_NO_ERROR;
    if (!ok) printf("APPGLTEST ns_block=cand_end\n");
    /* The pbuffer's own internal backing and FBO are still intact. */
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glViewport(0, 0, 32, 32);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255);
    if (!ok) printf("APPGLTEST ns_block=pbuffer_green\n");
    /* Attaching names of the freshly created pbuffer internals fails
     * without changing the existing application FBO attachments. */
    unsigned before = gles_probe_internal_cursor();
    ok = ok && eglMakeCurrent(d, p2, p2, c1);
    glViewport(0, 0, 16, 16);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    for (unsigned n = before; n < before + 6; ++n) {
        for (unsigned tag = 1; tag <= 3; ++tag) {
            GLuint candidate = probe_internal_name(tag, n);
            glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                   GL_TEXTURE_2D, candidate, 0);
            ok = ok && glGetError() == GL_INVALID_OPERATION;
            if (!ok) printf("APPGLTEST ns_block=reject_tex n=%u tag=%u\n", n, tag);
            glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT,
                                      GL_RENDERBUFFER, candidate);
            ok = ok && glGetError() == GL_INVALID_OPERATION;
            if (!ok) printf("APPGLTEST ns_block=reject_rb n=%u tag=%u\n", n, tag);
            name = -1;
            glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                                  GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &name);
            ok = ok && name == (GLint)tex;
            name = -1;
            glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT,
                                                  GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &name);
            ok = ok && name == (GLint)rb;
            ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
            if (!ok) printf("APPGLTEST ns_block=reject_state n=%u tag=%u\n", n, tag);
        }
    }
    ok = ok && glGetError() == GL_NO_ERROR;
    if (!ok) printf("APPGLTEST ns_block=reject_end\n");
    /* Shared textures and renderbuffers use one name space per share
     * group, while framebuffer names stay private to each context. */
    GLint binding = -1;
    ok = ok && eglMakeCurrent(d, p2, p2, c2);
    glBindTexture(GL_TEXTURE_2D, tex);
    glBindRenderbuffer(GL_RENDERBUFFER, rb);
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &binding);
    ok = ok && binding == (GLint)tex;
    glGetIntegerv(GL_RENDERBUFFER_BINDING, &binding);
    ok = ok && binding == (GLint)rb;
    /* The same framebuffer name in the shared context is a distinct
     * object with its own attachments. */
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &binding);
    ok = ok && binding == (GLint)fbo && glIsFramebuffer(fbo) &&
         glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_INCOMPLETE_MISSING_ATTACHMENT;
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
    ok = ok && glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    glViewport(0, 0, 16, 16);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    if (!ok) printf("APPGLTEST ns_block=shared_c2\n");
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    ok = ok && glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    if (!ok) printf("APPGLTEST ns_block=shared_c1\n");
    /* Deleting a shared name keeps existing storage alive and permits
     * immediate name reuse as a new object. */
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glBindTexture(GL_TEXTURE_2D, tex);
    glDeleteTextures(1, &tex);
    ok = ok && !glIsTexture(tex);
    ok = ok && eglMakeCurrent(d, p2, p2, c2);
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &binding);
    ok = ok && binding == (GLint)tex && !glIsTexture(tex);
    if (!ok) printf("APPGLTEST ns_block=delete_shared\n");
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    glBindTexture(GL_TEXTURE_2D, tex);
    ok = ok && glIsTexture(tex);
    if (!ok) printf("APPGLTEST ns_block=reuse_is\n");
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &binding);
    ok = ok && binding == (GLint)tex;
    if (!ok) printf("APPGLTEST ns_block=reuse_bind=%d %d\n", (int)binding, (int)tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 8, 8, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    GLenum reuse_err = glGetError();
    ok = ok && reuse_err == GL_NO_ERROR;
    if (!ok) printf("APPGLTEST ns_block=reuse_gl=%d\n", (int)reuse_err);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    GLenum reuse_status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
    ok = ok && reuse_status == GL_FRAMEBUFFER_COMPLETE;
    if (!ok) printf("APPGLTEST ns_block=reuse_fbo=%x\n", (unsigned)reuse_status);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    if (!ok) printf("APPGLTEST ns_block=reuse_px=%u,%u,%u,%u\n", px[0], px[1], px[2], px[3]);
    if (!ok) printf("APPGLTEST ns_block=reuse\n");
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glBindTexture(GL_TEXTURE_2D, 0);
    glDeleteTextures(1, &tex);
    glDeleteRenderbuffers(1, &rb);
    glDeleteFramebuffers(1, &fbo);
    ok = ok && glGetError() == GL_NO_ERROR;
    ok = ok && eglMakeCurrent(d, p2, p2, c2) && glIsFramebuffer(fbo);
    glDeleteFramebuffers(1, &fbo);
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, p1) && eglDestroySurface(d, p2) &&
         eglDestroyContext(d, c2) && eglDestroyContext(d, c1);
    (void)eglGetError();
    return ok;
}

static GLuint make_depth_program(GLint *color_loc, GLint *z_loc) {
    static const char vs_src[] =
        "attribute vec2 pos;\nuniform float depth;\n"
        "void main() { gl_Position = vec4(pos, depth * 2.0 - 1.0, 1.0); }\n";
    static const char fs_src[] =
        "precision mediump float;\nuniform vec4 color;\n"
        "void main() { gl_FragColor = color; }\n";
    GLuint vs = make_shader(GL_VERTEX_SHADER, vs_src);
    GLuint fs = make_shader(GL_FRAGMENT_SHADER, fs_src);
    GLuint prog = glCreateProgram();
    glAttachShader(prog, vs);
    glAttachShader(prog, fs);
    glBindAttribLocation(prog, 0, "pos");
    glLinkProgram(prog);
    GLint linked = 0;
    glGetProgramiv(prog, GL_LINK_STATUS, &linked);
    if (!linked)
        return 0;
    *color_loc = glGetUniformLocation(prog, "color");
    *z_loc = glGetUniformLocation(prog, "depth");
    glDeleteShader(vs);
    glDeleteShader(fs);
    return (*color_loc >= 0 && *z_loc >= 0) ? prog : 0;
}

static void draw_depth_quad(GLuint prog, GLint color_loc, GLint z_loc,
                            float r, float g, float b, float z) {
    static const GLfloat quad[] = {-1, -1, 1, -1, -1, 1, 1, 1};
    glUseProgram(prog);
    glUniform4f(color_loc, r, g, b, 1.0f);
    glUniform1f(z_loc, z);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, quad);
    glEnableVertexAttribArray(0);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}

static int test_pbuffer_depth_stencil(EGLDisplay d, EGLConfig config) {
    int ok = 1;
    unsigned char px[4];
    EGLint depth_bits = 0, stencil_bits = 0;
    ok = ok && eglGetConfigAttrib(d, config, EGL_DEPTH_SIZE, &depth_bits) &&
         eglGetConfigAttrib(d, config, EGL_STENCIL_SIZE, &stencil_bits) &&
         depth_bits == 24 && stencil_bits == 8;
    if (!ok) printf("APPGLTEST depth_block=config\n");
    EGLContext a1 = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext a2 = a1 != EGL_NO_CONTEXT ? make_context(d, config, a1) : EGL_NO_CONTEXT;
    EGLContext b = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface ps = make_pbuffer(d, config, 32, 32);
    EGLSurface pd = make_pbuffer(d, config, 16, 16);
    EGLSurface pm = make_pbuffer(d, config, 24, 24);
    EGLSurface psmall = make_pbuffer(d, config, 8, 8);
    if (a1 == EGL_NO_CONTEXT || a2 == EGL_NO_CONTEXT || b == EGL_NO_CONTEXT ||
        ps == EGL_NO_SURFACE || pd == EGL_NO_SURFACE || pm == EGL_NO_SURFACE ||
        psmall == EGL_NO_SURFACE)
        return 0;
    ok = ok && eglMakeCurrent(d, ps, ps, a1);
    GLint ca = -1, za = -1;
    GLuint progA = make_depth_program(&ca, &za);
    ok = ok && progA != 0;
    if (!ok)
        return 0;
    /* 24-bit depth resolution: two depths within one 16-bit LSB remain
     * distinct, while equal depths fail the LESS test. */
    glViewport(0, 0, 32, 32);
    glDisable(GL_SCISSOR_TEST);
    glDisable(GL_STENCIL_TEST);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    glDepthMask(GL_TRUE);
    glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE);
    const float z_hi = 16384.4f / 65535.0f;
    const float z_lo = 16384.2f / 65535.0f;
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClearDepthf(z_hi);
    glClearStencil(0);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT);
    draw_depth_quad(progA, ca, za, 1.0f, 0.0f, 0.0f, z_hi);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    draw_depth_quad(progA, ca, za, 0.0f, 1.0f, 0.0f, z_lo);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    if (!ok) printf("APPGLTEST depth_block=precision px=%u,%u,%u,%u\n", px[0], px[1], px[2], px[3]);
    /* Same share group: depth and stencil persist across contexts. */
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClearDepthf(1.0f);
    glClearStencil(0);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT);
    draw_depth_quad(progA, ca, za, 1.0f, 0.0f, 0.0f, 0.5f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && eglMakeCurrent(d, ps, ps, a2);
    glViewport(0, 0, 32, 32);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    glDepthMask(GL_TRUE);
    glDisable(GL_STENCIL_TEST);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    draw_depth_quad(progA, ca, za, 0.0f, 1.0f, 0.0f, 0.4f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    glClear(GL_COLOR_BUFFER_BIT);
    draw_depth_quad(progA, ca, za, 0.0f, 0.0f, 1.0f, 0.55f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    if (!ok) printf("APPGLTEST depth_block=shared_depth\n");
    ok = ok && eglMakeCurrent(d, ps, ps, a1);
    glViewport(0, 0, 32, 32);
    glDisable(GL_DEPTH_TEST);
    glEnable(GL_STENCIL_TEST);
    glStencilMask(0xFF);
    glStencilFunc(GL_ALWAYS, 0xA5, 0xFF);
    glStencilOp(GL_KEEP, GL_KEEP, GL_REPLACE);
    glClear(GL_COLOR_BUFFER_BIT);
    draw_depth_quad(progA, ca, za, 1.0f, 0.0f, 0.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && eglMakeCurrent(d, ps, ps, a2);
    glViewport(0, 0, 32, 32);
    glDisable(GL_DEPTH_TEST);
    glEnable(GL_STENCIL_TEST);
    glStencilOp(GL_KEEP, GL_KEEP, GL_KEEP);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA5, 0xFF);
    draw_depth_quad(progA, ca, za, 0.0f, 1.0f, 0.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA4, 0xFF);
    draw_depth_quad(progA, ca, za, 0.0f, 0.0f, 1.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    if (!ok) printf("APPGLTEST depth_block=shared_stencil\n");
    /* Different share group: the same pbuffer keeps its depth and stencil. */
    ok = ok && eglMakeCurrent(d, ps, ps, b);
    if (!ok) printf("APPGLTEST depth_block=make_b err=%x\n", (unsigned)eglGetError());
    GLint cb = -1, zb = -1;
    GLuint progB = make_depth_program(&cb, &zb);
    ok = ok && progB != 0;
    if (!ok) printf("APPGLTEST depth_block=prog_b\n");
    glViewport(0, 0, 32, 32);
    glDisable(GL_STENCIL_TEST);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    glDepthMask(GL_TRUE);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    draw_depth_quad(progB, cb, zb, 0.0f, 1.0f, 0.0f, 0.4f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    draw_depth_quad(progB, cb, zb, 1.0f, 0.0f, 0.0f, 0.3f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);
    if (!ok) printf("APPGLTEST depth_block=group_b_depth px=%u,%u,%u,%u\n", px[0], px[1], px[2], px[3]);
    glDisable(GL_DEPTH_TEST);
    glEnable(GL_STENCIL_TEST);
    glStencilOp(GL_KEEP, GL_KEEP, GL_KEEP);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA5, 0xFF);
    draw_depth_quad(progB, cb, zb, 0.0f, 0.0f, 1.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    if (!ok) printf("APPGLTEST depth_block=group_b_stencil_pass px=%u,%u,%u,%u\n", px[0], px[1], px[2], px[3]);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA4, 0xFF);
    draw_depth_quad(progB, cb, zb, 0.0f, 1.0f, 0.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    if (!ok) printf("APPGLTEST depth_block=group_b_stencil_fail px=%u,%u,%u,%u\n", px[0], px[1], px[2], px[3]);
    if (!ok) printf("APPGLTEST depth_block=group_b\n");
    /* A -> B -> A cycle keeps both buffers. */
    ok = ok && eglMakeCurrent(d, ps, ps, a1);
    glViewport(0, 0, 32, 32);
    glDisable(GL_STENCIL_TEST);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    glDepthMask(GL_TRUE);
    glClear(GL_COLOR_BUFFER_BIT);
    draw_depth_quad(progA, ca, za, 1.0f, 0.0f, 0.0f, 0.3f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    draw_depth_quad(progA, ca, za, 0.0f, 1.0f, 0.0f, 0.2f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    glDisable(GL_DEPTH_TEST);
    glEnable(GL_STENCIL_TEST);
    glStencilOp(GL_KEEP, GL_KEEP, GL_KEEP);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA5, 0xFF);
    draw_depth_quad(progA, ca, za, 0.0f, 0.0f, 1.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA4, 0xFF);
    draw_depth_quad(progA, ca, za, 1.0f, 0.0f, 0.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    if (!ok) printf("APPGLTEST depth_block=cycle\n");
    /* Destroying the original context preserves the surface buffers. */
    EGLContext dctx = make_context(d, config, b);
    ok = ok && dctx != EGL_NO_CONTEXT && eglMakeCurrent(d, pd, pd, dctx);
    glViewport(0, 0, 16, 16);
    glDisable(GL_STENCIL_TEST);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    glDepthMask(GL_TRUE);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClearDepthf(1.0f);
    glClearStencil(0);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT);
    draw_depth_quad(progB, cb, zb, 1.0f, 0.0f, 0.0f, 0.5f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);
    glDisable(GL_DEPTH_TEST);
    glEnable(GL_STENCIL_TEST);
    glStencilMask(0xFF);
    glStencilFunc(GL_ALWAYS, 0xA5, 0xFF);
    glStencilOp(GL_KEEP, GL_KEEP, GL_REPLACE);
    glClear(GL_COLOR_BUFFER_BIT);
    draw_depth_quad(progB, cb, zb, 0.0f, 0.0f, 1.0f, 0.0f);
    ok = ok && eglMakeCurrent(d, ps, ps, b) && eglDestroyContext(d, dctx);
    ok = ok && eglMakeCurrent(d, pd, pd, b);
    glViewport(0, 0, 16, 16);
    glDisable(GL_STENCIL_TEST);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    glDepthMask(GL_TRUE);
    glClear(GL_COLOR_BUFFER_BIT);
    draw_depth_quad(progB, cb, zb, 0.0f, 1.0f, 0.0f, 0.5f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    draw_depth_quad(progB, cb, zb, 1.0f, 0.0f, 0.0f, 0.4f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);
    glDisable(GL_DEPTH_TEST);
    glEnable(GL_STENCIL_TEST);
    glStencilOp(GL_KEEP, GL_KEEP, GL_KEEP);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA5, 0xFF);
    draw_depth_quad(progB, cb, zb, 0.0f, 0.0f, 1.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA4, 0xFF);
    draw_depth_quad(progB, cb, zb, 0.0f, 1.0f, 0.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    if (!ok) printf("APPGLTEST depth_block=destroy\n");
    /* Partial updates and different-sized surfaces stay independent. */
    ok = ok && eglMakeCurrent(d, pm, pm, a1);
    glViewport(0, 0, 24, 24);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClearDepthf(1.0f);
    glClearStencil(0);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT);
    glEnable(GL_SCISSOR_TEST);
    glScissor(0, 0, 12, 24);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    glDepthMask(GL_TRUE);
    glEnable(GL_STENCIL_TEST);
    glStencilMask(0xFF);
    glStencilFunc(GL_ALWAYS, 0xA5, 0xFF);
    glStencilOp(GL_KEEP, GL_KEEP, GL_REPLACE);
    draw_depth_quad(progA, ca, za, 1.0f, 0.0f, 0.0f, 0.5f);
    glDisable(GL_SCISSOR_TEST);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && read_rgba(18, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    ok = ok && eglMakeCurrent(d, pm, pm, b);
    glViewport(0, 0, 24, 24);
    glDisable(GL_SCISSOR_TEST);
    glDisable(GL_STENCIL_TEST);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    glDepthMask(GL_TRUE);
    glClear(GL_COLOR_BUFFER_BIT);
    draw_depth_quad(progB, cb, zb, 0.0f, 1.0f, 0.0f, 0.75f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    ok = ok && read_rgba(18, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    glDisable(GL_DEPTH_TEST);
    glEnable(GL_STENCIL_TEST);
    glStencilOp(GL_KEEP, GL_KEEP, GL_KEEP);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA5, 0xFF);
    draw_depth_quad(progB, cb, zb, 0.0f, 0.0f, 1.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    ok = ok && read_rgba(18, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    if (!ok) printf("APPGLTEST depth_block=partial\n");
    ok = ok && eglMakeCurrent(d, psmall, psmall, a1);
    glViewport(0, 0, 8, 8);
    glDisable(GL_SCISSOR_TEST);
    glDisable(GL_STENCIL_TEST);
    glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE);
    glDepthMask(GL_TRUE);
    glStencilMask(0xFF);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClearDepthf(0.25f);
    glClearStencil(0);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT);
    glDisable(GL_DEPTH_TEST);
    glEnable(GL_STENCIL_TEST);
    glStencilFunc(GL_ALWAYS, 0x5A, 0xFF);
    glStencilOp(GL_KEEP, GL_KEEP, GL_REPLACE);
    draw_depth_quad(progA, ca, za, 1.0f, 0.0f, 0.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);
    ok = ok && eglMakeCurrent(d, ps, ps, a1);
    glViewport(0, 0, 32, 32);
    glDisable(GL_STENCIL_TEST);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    glDepthMask(GL_TRUE);
    glClear(GL_COLOR_BUFFER_BIT);
    draw_depth_quad(progA, ca, za, 0.0f, 1.0f, 0.0f, 0.23f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    draw_depth_quad(progA, ca, za, 1.0f, 0.0f, 0.0f, 0.1f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);
    glDisable(GL_DEPTH_TEST);
    glEnable(GL_STENCIL_TEST);
    glStencilOp(GL_KEEP, GL_KEEP, GL_KEEP);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA5, 0xFF);
    draw_depth_quad(progA, ca, za, 0.0f, 0.0f, 1.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA4, 0xFF);
    draw_depth_quad(progA, ca, za, 0.0f, 1.0f, 0.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    if (!ok) printf("APPGLTEST depth_block=sizes\n");
    GLenum final_err = glGetError();
    ok = ok && final_err == GL_NO_ERROR;
    if (!ok) printf("APPGLTEST depth_block=final err=%d\n", (int)final_err);
    glDeleteProgram(progA);
    ok = ok && eglMakeCurrent(d, ps, ps, b);
    glDeleteProgram(progB);
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, ps) && eglDestroySurface(d, pd) &&
         eglDestroySurface(d, pm) && eglDestroySurface(d, psmall) &&
         eglDestroyContext(d, a2) && eglDestroyContext(d, a1) &&
         eglDestroyContext(d, b);
    (void)eglGetError();
    return ok;
}

static int viewport_is(int w, int h) {
    GLint vp[6] = {0, 0, 0, 0, 0x13579, -0x2468};
    glGetIntegerv(GL_VIEWPORT, vp);
    return vp[0] == 0 && vp[1] == 0 && vp[2] == w && vp[3] == h &&
           vp[4] == 0x13579 && vp[5] == -0x2468;
}

static long long now_us(void) {
    struct timeval tv = {0, 0};
    gettimeofday(&tv, NULL);
    return (long long)tv.tv_sec * 1000000LL + tv.tv_usec;
}

static GLuint make_tex_program(GLint *tex_loc) {
    static const char vs_src[] =
        "attribute vec2 pos;\nattribute vec2 uv;\nvarying vec2 vuv;\n"
        "void main() { vuv = uv; gl_Position = vec4(pos, 0.0, 1.0); }\n";
    static const char fs_src[] =
        "precision mediump float;\nvarying vec2 vuv;\nuniform sampler2D tex;\n"
        "void main() { gl_FragColor = texture2D(tex, vuv); }\n";
    GLuint vs = make_shader(GL_VERTEX_SHADER, vs_src);
    GLuint fs = make_shader(GL_FRAGMENT_SHADER, fs_src);
    GLuint prog = glCreateProgram();
    glAttachShader(prog, vs);
    glAttachShader(prog, fs);
    glBindAttribLocation(prog, 0, "pos");
    glBindAttribLocation(prog, 1, "uv");
    glLinkProgram(prog);
    GLint linked = 0;
    glGetProgramiv(prog, GL_LINK_STATUS, &linked);
    glDeleteShader(vs);
    glDeleteShader(fs);
    if (!linked) {
        glDeleteProgram(prog);
        return 0;
    }
    *tex_loc = glGetUniformLocation(prog, "tex");
    return *tex_loc >= 0 ? prog : 0;
}

static void draw_tex_quad(GLuint prog, GLint tex_loc) {
    static const GLfloat verts[] = {
        -1, -1, 0, 0,
         1, -1, 1, 0,
        -1,  1, 0, 1,
         1,  1, 1, 1,
    };
    glUseProgram(prog);
    glUniform1i(tex_loc, 0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 16, verts);
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 16, verts + 2);
    glEnableVertexAttribArray(0);
    glEnableVertexAttribArray(1);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}

static int test_alloc_recovery(Display *dpy, Window root, EGLDisplay d, EGLConfig config) {
    static const char *const points[] = {
        "gen-textures", "gen-renderbuffers", "gen-framebuffers",
        "worker-buffer-data", "client-buffer-data",
        "bind-buffer", "client-bind-buffer",
        "bind-texture", "bind-texture-slot", "bind-renderbuffer", "bind-framebuffer",
        "uniform-words", "make-current-lost", "make-current-access",
    };
    for (unsigned i = 0; i < sizeof points / sizeof *points; ++i)
        fault_file(points[i], 0);
    fault_file("pbuffer-restore-context", 0);
    (void)dpy;
    (void)root;
    int ok = 1;
    unsigned char px[4];
    EGLContext ctxA = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext ctxB = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface pbA = make_pbuffer(d, config, 32, 32);
    EGLSurface pbB = make_pbuffer(d, config, 32, 32);
    if (ctxA == EGL_NO_CONTEXT || ctxB == EGL_NO_CONTEXT ||
        pbA == EGL_NO_SURFACE || pbB == EGL_NO_SURFACE)
        return 0;
    ok = ok && eglMakeCurrent(d, pbA, pbA, ctxA);
    glViewport(0, 0, 32, 32);
    glDisable(GL_SCISSOR_TEST);
    glDisable(GL_DEPTH_TEST);
    glDisable(GL_STENCIL_TEST);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255) &&
         glGetError() == GL_NO_ERROR;
    if (!ok) printf("APPGLTEST alloc_block=setup\n");

    /* 1. Batch glGen* transactional rollback for tex/rb/fbo. */
    for (unsigned kind = 0; kind < 3; ++kind) {
        const char *pt = kind == 0 ? "gen-textures" :
                         kind == 1 ? "gen-renderbuffers" : "gen-framebuffers";
        unsigned l0 = 0, e0 = 0, c0 = 0, b0 = 0, bc0 = 0, bcap0 = 0;
        unsigned l1 = 0, e1 = 0, c1 = 0, b1 = 0, bc1 = 0, bcap1 = 0;
        ok = ok && gles_probe_object_stats(kind, &l0, &e0, &c0, &b0, &bc0, &bcap0);
        GLuint ids[4] = {0x1111u, 0x2222u, 0x3333u, 0x4444u};
        fault_file(pt, 1);
        if (kind == 0) glGenTextures(4, ids);
        else if (kind == 1) glGenRenderbuffers(4, ids);
        else glGenFramebuffers(4, ids);
        GLenum err = glGetError();
        fault_file(pt, 0);
        ok = ok && err == GL_OUT_OF_MEMORY &&
             ids[0] == 0x1111u && ids[1] == 0x2222u &&
             ids[2] == 0x3333u && ids[3] == 0x4444u &&
             gles_probe_object_stats(kind, &l1, &e1, &c1, &b1, &bc1, &bcap1) &&
             l0 == l1 && e0 == e1 && c0 == c1;
        if (kind == 0) glGenTextures(4, ids);
        else if (kind == 1) glGenRenderbuffers(4, ids);
        else glGenFramebuffers(4, ids);
        ok = ok && glGetError() == GL_NO_ERROR &&
             ids[0] && ids[1] && ids[2] && ids[3] &&
             ids[0] != ids[1] && ids[1] != ids[2] && ids[2] != ids[3];
        if (kind == 0) glDeleteTextures(4, ids);
        else if (kind == 1) glDeleteRenderbuffers(4, ids);
        else glDeleteFramebuffers(4, ids);
        ok = ok && glGetError() == GL_NO_ERROR;
    }
    if (!ok) printf("APPGLTEST alloc_block=gen\n");

    /* 2. glBindTexture / slot expansion / glBindRenderbuffer / glBindFramebuffer OOM. */
    GLuint t0 = 0, r0 = 0, f0 = 0, t_uncreated = 0;
    glGenTextures(1, &t0);
    glGenTextures(1, &t_uncreated);
    glGenRenderbuffers(1, &r0);
    glGenFramebuffers(1, &f0);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, t0);
    glBindRenderbuffer(GL_RENDERBUFFER, r0);
    glBindFramebuffer(GL_FRAMEBUFFER, f0);
    GLint bound = 0;
    fault_file("bind-texture", 1);
    glBindTexture(GL_TEXTURE_2D, 9999);
    ok = ok && glGetError() == GL_OUT_OF_MEMORY && !glIsTexture(9999);
    fault_file("bind-texture", 0);
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &bound);
    ok = ok && (GLuint)bound == t0;
    GLint max_units = 0;
    glGetIntegerv(GL_MAX_COMBINED_TEXTURE_IMAGE_UNITS, &max_units);
    ok = ok && max_units >= 9;
    if (max_units >= 9) {
        for (int u = 1; u < 8; ++u) {
            glActiveTexture((GLenum)(GL_TEXTURE0 + u));
            glBindTexture(GL_TEXTURE_2D, t0);
        }
        glActiveTexture((GLenum)(GL_TEXTURE0 + 8));
        fault_file("bind-texture-slot", 1);
        glBindTexture(GL_TEXTURE_2D, 9998);
        GLenum err_new = glGetError();
        glBindTexture(GL_TEXTURE_2D, t_uncreated);
        GLenum err_gen = glGetError();
        fault_file("bind-texture-slot", 0);
        glGetIntegerv(GL_TEXTURE_BINDING_2D, &bound);
        ok = ok && err_new == GL_OUT_OF_MEMORY && err_gen == GL_OUT_OF_MEMORY &&
             !glIsTexture(9998) && !glIsTexture(t_uncreated) && bound == 0;
        for (int u = 1; u < 8; ++u) {
            glActiveTexture((GLenum)(GL_TEXTURE0 + u));
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &bound);
            ok = ok && (GLuint)bound == t0;
            glBindTexture(GL_TEXTURE_2D, 0);
        }
        glActiveTexture(GL_TEXTURE0);
    }
    fault_file("bind-renderbuffer", 1);
    glBindRenderbuffer(GL_RENDERBUFFER, 9997);
    ok = ok && glGetError() == GL_OUT_OF_MEMORY && !glIsRenderbuffer(9997);
    fault_file("bind-renderbuffer", 0);
    glGetIntegerv(GL_RENDERBUFFER_BINDING, &bound);
    ok = ok && (GLuint)bound == r0;
    fault_file("bind-framebuffer", 1);
    glBindFramebuffer(GL_FRAMEBUFFER, 9996);
    ok = ok && glGetError() == GL_OUT_OF_MEMORY && !glIsFramebuffer(9996);
    fault_file("bind-framebuffer", 0);
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &bound);
    ok = ok && (GLuint)bound == f0;
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glBindRenderbuffer(GL_RENDERBUFFER, 0);
    glBindTexture(GL_TEXTURE_2D, 0);
    glDeleteFramebuffers(1, &f0);
    glDeleteRenderbuffers(1, &r0);
    glDeleteTextures(1, &t_uncreated);
    glDeleteTextures(1, &t0);
    ok = ok && glGetError() == GL_NO_ERROR;
    if (!ok) printf("APPGLTEST alloc_block=bind\n");

    /* 3. Buffer bind & shadow copy failures preserve old data on client and worker. */
    static const GLfloat tri_quad[] = {-1, -1, 1, -1, -1, 1, 1, 1};
    static const unsigned char big_buf[64] = {0x5a};
    unsigned base_co = 0, base_cb = 0, base_wo = 0, base_wb = 0, base_wr = 0;
    ok = ok && buffer_stats(&base_co, &base_cb, &base_wo, &base_wb, &base_wr);
    GLuint vbo = 0;
    glGenBuffers(1, &vbo);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBufferData(GL_ARRAY_BUFFER, (GLsizeiptr)sizeof tri_quad, tri_quad, GL_STATIC_DRAW);
    GLint bsize = 0;
    glGetBufferParameteriv(GL_ARRAY_BUFFER, GL_BUFFER_SIZE, &bsize);
    unsigned co0 = 0, cb0 = 0, wo0 = 0, wb0 = 0, wr0 = 0;
    if (!(bsize == (GLint)sizeof tri_quad && buffer_stats(&co0, &cb0, &wo0, &wb0, &wr0) &&
          stats_are(co0, cb0, wo0, wb0, wr0, base_co + 1, base_cb + sizeof tri_quad,
                    base_wo + 1, base_wb + sizeof tri_quad, base_wr + 1))) {
        printf("APPGLTEST alloc_buf=init bsize=%d stats=%u,%u,%u,%u,%u base=%u,%u,%u,%u,%u\n",
               bsize, co0, cb0, wo0, wb0, wr0, base_co, base_cb, base_wo, base_wb, base_wr);
        ok = 0;
    }
    for (int i = 0; i < 2; ++i) {
        const char *pt = i ? "bind-buffer" : "client-bind-buffer";
        unsigned co = 0, cb = 0, wo = 0, wb = 0, wr = 0;
        fault_file(pt, 1);
        glBindBuffer(GL_ARRAY_BUFFER, 7777u + (unsigned)i);
        GLenum err = glGetError();
        fault_file(pt, 0);
        glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &bound);
        glGetBufferParameteriv(GL_ARRAY_BUFFER, GL_BUFFER_SIZE, &bsize);
        if (!(err == GL_OUT_OF_MEMORY && (GLuint)bound == vbo &&
              !glIsBuffer(7777u + (unsigned)i) && bsize == (GLint)sizeof tri_quad &&
              buffer_stats(&co, &cb, &wo, &wb, &wr) &&
              stats_are(co, cb, wo, wb, wr, co0, cb0, wo0, wb0, wr0))) {
            printf("APPGLTEST alloc_buf=%s err=%x bound=%d vbo=%u bsize=%d stats=%u,%u,%u,%u,%u\n",
                   pt, (unsigned)err, bound, vbo, bsize, co, cb, wo, wb, wr);
            ok = 0;
        }
    }
    for (int i = 0; i < 2; ++i) {
        const char *pt = i ? "worker-buffer-data" : "client-buffer-data";
        unsigned co = 0, cb = 0, wo = 0, wb = 0, wr = 0;
        fault_file(pt, 1);
        glBufferData(GL_ARRAY_BUFFER, (GLsizeiptr)sizeof big_buf, big_buf, GL_STATIC_DRAW);
        GLenum err = glGetError();
        fault_file(pt, 0);
        glGetBufferParameteriv(GL_ARRAY_BUFFER, GL_BUFFER_SIZE, &bsize);
        if (!(err == GL_OUT_OF_MEMORY && bsize == (GLint)sizeof tri_quad &&
              buffer_stats(&co, &cb, &wo, &wb, &wr) &&
              stats_are(co, cb, wo, wb, wr, co0, cb0, wo0, wb0, wr0))) {
            printf("APPGLTEST alloc_buf=%s err=%x bsize=%d stats=%u,%u,%u,%u,%u\n",
                   pt, (unsigned)err, bsize, co, cb, wo, wb, wr);
            ok = 0;
        }
    }
    glBufferData(GL_ARRAY_BUFFER, 9 * 1024 * 1024, NULL, GL_STATIC_DRAW);
    GLenum ov_err = glGetError();
    glGetBufferParameteriv(GL_ARRAY_BUFFER, GL_BUFFER_SIZE, &bsize);
    if (!(ov_err == GL_OUT_OF_MEMORY && bsize == (GLint)sizeof tri_quad)) {
        printf("APPGLTEST alloc_buf=oversize err=%x bsize=%d\n", (unsigned)ov_err, bsize);
        ok = 0;
    }

    /* Draw using the preserved VBO, and test uniform-words OOM reply handling. */
    GLint color_loc = -1, z_loc = -1;
    GLuint prog = make_depth_program(&color_loc, &z_loc);
    ok = ok && prog != 0;
    glUseProgram(prog);
    glUniform4f(color_loc, 0.0f, 1.0f, 0.0f, 1.0f);
    glUniform1f(z_loc, 0.5f);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, (const void *)0);
    glEnableVertexAttribArray(0);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    if (!(read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255))) {
        printf("APPGLTEST alloc_buf=draw px=%u,%u,%u,%u\n", px[0], px[1], px[2], px[3]);
        ok = 0;
    }
    GLfloat uread[4] = {-9.0f, -9.0f, -9.0f, -9.0f};
    fault_file("uniform-words", 1);
    glGetUniformfv(prog, color_loc, uread);
    GLenum uerr = glGetError();
    fault_file("uniform-words", 0);
    if (!(uerr == GL_OUT_OF_MEMORY &&
          uread[0] == -9.0f && uread[1] == -9.0f && uread[2] == -9.0f && uread[3] == -9.0f)) {
        printf("APPGLTEST alloc_buf=uword err=%x u=%f,%f,%f,%f\n",
               (unsigned)uerr, uread[0], uread[1], uread[2], uread[3]);
        ok = 0;
    }
    glGetUniformfv(prog, color_loc, uread);
    GLenum uerr2 = glGetError();
    if (!(uerr2 == GL_NO_ERROR &&
          nearf(uread[0], 0.0f) && nearf(uread[1], 1.0f) &&
          nearf(uread[2], 0.0f) && nearf(uread[3], 1.0f))) {
        printf("APPGLTEST alloc_buf=uread err=%x u=%f,%f,%f,%f\n",
               (unsigned)uerr2, uread[0], uread[1], uread[2], uread[3]);
        ok = 0;
    }
    glBufferData(GL_ARRAY_BUFFER, (GLsizeiptr)sizeof big_buf, big_buf, GL_STATIC_DRAW);
    glGetBufferParameteriv(GL_ARRAY_BUFFER, GL_BUFFER_SIZE, &bsize);
    GLenum fin_err = glGetError();
    if (!(bsize == (GLint)sizeof big_buf && fin_err == GL_NO_ERROR)) {
        printf("APPGLTEST alloc_buf=reupload err=%x bsize=%d\n", (unsigned)fin_err, bsize);
        ok = 0;
    }
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glDeleteBuffers(1, &vbo);
    glDeleteProgram(prog);
    if (!ok) printf("APPGLTEST alloc_block=buffer_uniform\n");

    /* 4. eglMakeCurrent preserves real EGL errors and current state/pixels. */
    fault_file("make-current-lost", 1);
    int made = eglMakeCurrent(d, pbB, pbB, ctxA);
    EGLint eerr = eglGetError();
    fault_file("make-current-lost", 0);
    ok = ok && !made && eerr == EGL_CONTEXT_LOST &&
         eglGetCurrentContext() == ctxA && eglGetCurrentSurface(EGL_DRAW) == pbA &&
         read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255);
    fault_file("make-current-access", 1);
    made = eglMakeCurrent(d, pbB, pbB, ctxA);
    eerr = eglGetError();
    fault_file("make-current-access", 0);
    ok = ok && !made && eerr == EGL_BAD_ACCESS &&
         eglGetCurrentContext() == ctxA && eglGetCurrentSurface(EGL_DRAW) == pbA &&
         read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255);
    if (!ok) printf("APPGLTEST alloc_block=make_current\n");

    /* 5. Per-context GL error isolation: OOM on ctxA never bleeds into ctxB. */
    GLuint bad_ids[2] = {0, 0};
    fault_file("gen-textures", 1);
    glGenTextures(2, bad_ids);
    fault_file("gen-textures", 0);
    ok = ok && eglMakeCurrent(d, pbB, pbB, ctxB);
    ok = ok && glGetError() == GL_NO_ERROR;
    glViewport(0, 0, 32, 32);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 0, 0, 255, 255) &&
         glGetError() == GL_NO_ERROR;
    ok = ok && eglMakeCurrent(d, pbA, pbA, ctxA);
    ok = ok && glGetError() == GL_OUT_OF_MEMORY && glGetError() == GL_NO_ERROR;
    if (!ok) printf("APPGLTEST alloc_block=isolation\n");

    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, pbA) && eglDestroySurface(d, pbB) &&
         eglDestroyContext(d, ctxA) && eglDestroyContext(d, ctxB);
    (void)eglGetError();
    for (unsigned i = 0; i < sizeof points / sizeof *points; ++i)
        fault_file(points[i], 0);
    fault_file("pbuffer-restore-context", 0);
    if (ok) {
        printf("APPGLTEST alloc_recovery=ok\n");
        fflush(stdout);
    }
    return ok;
}

static int test_object_gc(EGLDisplay d, EGLConfig config) {
    int ok = 1;
    unsigned char px[4];
    unsigned char tex_red[4 * 4 * 4], tex_blue[4 * 4 * 4], tex_green[4 * 4 * 4];
    for (int i = 0; i < 16; ++i) {
        tex_red[i * 4 + 0] = 255; tex_red[i * 4 + 1] = 0;   tex_red[i * 4 + 2] = 0;   tex_red[i * 4 + 3] = 255;
        tex_blue[i * 4 + 0] = 0;  tex_blue[i * 4 + 1] = 0;  tex_blue[i * 4 + 2] = 255; tex_blue[i * 4 + 3] = 255;
        tex_green[i * 4 + 0] = 0; tex_green[i * 4 + 1] = 255; tex_green[i * 4 + 2] = 0; tex_green[i * 4 + 3] = 255;
    }
    EGLContext c1 = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext c2 = c1 != EGL_NO_CONTEXT ? make_context(d, config, c1) : EGL_NO_CONTEXT;
    EGLContext c3 = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface p1 = make_pbuffer(d, config, 32, 32);
    EGLSurface p2 = make_pbuffer(d, config, 32, 32);
    if (c1 == EGL_NO_CONTEXT || c2 == EGL_NO_CONTEXT || c3 == EGL_NO_CONTEXT ||
        p1 == EGL_NO_SURFACE || p2 == EGL_NO_SURFACE)
        return 0;
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    glViewport(0, 0, 32, 32);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    GLint tloc1 = -1, tloc3 = -1;
    GLuint prog1 = make_tex_program(&tloc1);
    ok = ok && prog1 != 0;

    /* Texture cross-context lingering ref + immediate name reuse + non-shared isolation. */
    GLuint tname = 0;
    glGenTextures(1, &tname);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tname);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 4, 4, 0, GL_RGBA, GL_UNSIGNED_BYTE, tex_red);
    ok = ok && eglMakeCurrent(d, p1, p1, c2);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tname);
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    glDeleteTextures(1, &tname);
    GLint bound = -1;
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &bound);
    ok = ok && !glIsTexture(tname) && bound == 0;
    /* Reuse the deleted app name immediately for a brand-new blue texture. */
    glBindTexture(GL_TEXTURE_2D, tname);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 4, 4, 0, GL_RGBA, GL_UNSIGNED_BYTE, tex_blue);
    /* A failed PVRTC expansion must leave this instance blue. The draws
     * below also verify the original red instance held by the other context. */
    static const unsigned char compressed[32] = {0};
    fault_file("pvrtc", 1);
    glCompressedTexImage2D(GL_TEXTURE_2D, 0, 0x8c02, 8, 8, 0, sizeof compressed, compressed);
    GLenum decode_error = glGetError();
    fault_file("pvrtc", 0);
    ok = ok && decode_error == GL_OUT_OF_MEMORY && glGetError() == GL_NO_ERROR;
    unsigned l = 0, e = 0, cap = 0, bytes = 0, bc = 0, bcap = 0;
    ok = ok && gles_probe_object_stats(0, &l, &e, &cap, &bytes, &bc, &bcap) &&
         l == 1 && e == 2;
    /* c2 still binds old deleted instance (name==tname, pixels==red). */
    ok = ok && eglMakeCurrent(d, p1, p1, c2);
    glViewport(0, 0, 32, 32);
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &bound);
    ok = ok && (GLuint)bound == tname;
    draw_tex_quad(prog1, tloc1);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255);
    /* c1 binds new instance (pixels==blue). */
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    draw_tex_quad(prog1, tloc1);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 0, 0, 255, 255);
    /* c3 (separate share group) has independent namespace and green texture. */
    ok = ok && eglMakeCurrent(d, p2, p2, c3);
    glViewport(0, 0, 32, 32);
    GLuint prog3 = make_tex_program(&tloc3);
    ok = ok && prog3 != 0 && !glIsTexture(tname);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tname);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 4, 4, 0, GL_RGBA, GL_UNSIGNED_BYTE, tex_green);
    draw_tex_quad(prog3, tloc3);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255) &&
         gles_probe_object_stats(0, &l, &e, &cap, &bytes, &bc, &bcap) && l == 1 && e == 1;
    glBindTexture(GL_TEXTURE_2D, 0);
    glDeleteTextures(1, &tname);
    glDeleteProgram(prog3);
    /* Releasing c2's lingering ref immediately reclaims the dead entry. */
    ok = ok && eglMakeCurrent(d, p1, p1, c2);
    glBindTexture(GL_TEXTURE_2D, 0);
    ok = ok && gles_probe_object_stats(0, &l, &e, &cap, &bytes, &bc, &bcap) && l == 1 && e == 1;
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    glBindTexture(GL_TEXTURE_2D, 0);
    glDeleteTextures(1, &tname);
    ok = ok && gles_probe_object_stats(0, &l, &e, &cap, &bytes, &bc, &bcap) &&
         l == 0 && e == 0 && cap == 0 && bytes == 0;
    if (!ok) printf("APPGLTEST object_gc_block=tex_reuse\n");

    /* Renderbuffer cross-context + non-current FBO attachment release + name reuse. */
    GLuint rb = 0, fbo_hold = 0;
    glGenRenderbuffers(1, &rb);
    glBindRenderbuffer(GL_RENDERBUFFER, rb);
    glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA4, 8, 8);
    glGenFramebuffers(1, &fbo_hold);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo_hold);
    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, rb);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    ok = ok && eglMakeCurrent(d, p1, p1, c2);
    glBindRenderbuffer(GL_RENDERBUFFER, rb);
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    glDeleteRenderbuffers(1, &rb);
    glGetIntegerv(GL_RENDERBUFFER_BINDING, &bound);
    ok = ok && !glIsRenderbuffer(rb) && bound == 0;
    glBindRenderbuffer(GL_RENDERBUFFER, rb);
    glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA4, 16, 16);
    ok = ok && gles_probe_object_stats(1, &l, &e, &cap, &bytes, &bc, &bcap) && l == 1 && e == 2;
    ok = ok && eglMakeCurrent(d, p1, p1, c2);
    GLint rbw = 0;
    glGetIntegerv(GL_RENDERBUFFER_BINDING, &bound);
    glGetRenderbufferParameteriv(GL_RENDERBUFFER, GL_RENDERBUFFER_WIDTH, &rbw);
    ok = ok && (GLuint)bound == rb && rbw == 8;
    glBindRenderbuffer(GL_RENDERBUFFER, 0);
    /* Still retained by non-current fbo_hold in c1! */
    ok = ok && gles_probe_object_stats(1, &l, &e, &cap, &bytes, &bc, &bcap) && l == 1 && e == 2;
    ok = ok && eglMakeCurrent(d, p1, p1, c1);
    glDeleteFramebuffers(1, &fbo_hold);
    ok = ok && gles_probe_object_stats(1, &l, &e, &cap, &bytes, &bc, &bcap) && l == 1 && e == 1;
    glBindRenderbuffer(GL_RENDERBUFFER, 0);
    glDeleteRenderbuffers(1, &rb);
    ok = ok && gles_probe_object_stats(1, &l, &e, &cap, &bytes, &bc, &bcap) &&
         l == 0 && e == 0 && cap == 0 && bytes == 0;
    if (!ok) printf("APPGLTEST object_gc_block=rb_reuse\n");

    /* Texture retained by non-current FBO until FBO deletion. */
    GLuint tex_att = 0, fbo_tex = 0;
    glGenTextures(1, &tex_att);
    glBindTexture(GL_TEXTURE_2D, tex_att);
    glGenFramebuffers(1, &fbo_tex);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo_tex);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex_att, 0);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glDeleteTextures(1, &tex_att);
    ok = ok && gles_probe_object_stats(0, &l, &e, &cap, &bytes, &bc, &bcap) && l == 0 && e == 1;
    glDeleteFramebuffers(1, &fbo_tex);
    ok = ok && gles_probe_object_stats(0, &l, &e, &cap, &bytes, &bc, &bcap) &&
         l == 0 && e == 0 && cap == 0 && bytes == 0 &&
         gles_probe_object_stats(2, &l, &e, &cap, &bytes, &bc, &bcap) &&
         l == 0 && e == 0 && cap == 0 && bytes == 0;
    glDeleteProgram(prog1);
    if (!ok) printf("APPGLTEST object_gc_block=fbo_tex_attach\n");

    /* 1000-iteration create/bind/delete/reuse loops verifying bounded memory and latency. */
    unsigned peak_cap[3] = {0, 0, 0};
    long long first_us[3] = {0, 0, 0}, last_us[3] = {0, 0, 0};
    unsigned final_stats[3][3] = {{0}};
    for (unsigned kind = 0; kind < 3; ++kind) {
        long long t0 = 0, t1 = 0;
        for (int i = 0; i < 1000; ++i) {
            if (i == 0) t0 = now_us();
            if (i == 800) t0 = now_us();
            GLuint id = 0;
            if (kind == 0) {
                if (i & 1) {
                    id = 1;
                } else {
                    glGenTextures(1, &id);
                }
                glBindTexture(GL_TEXTURE_2D, id);
                if (i == 99 || i == 999) {
                    ok = ok && gles_probe_object_stats(kind, &l, &e, &cap, &bytes, &bc, &bcap);
                    if (cap > peak_cap[kind]) peak_cap[kind] = cap;
                    if (kind == 0 && bcap > peak_cap[kind]) peak_cap[kind] = bcap;
                    ok = ok && l == 1 && e == 1 && cap > 0 && cap <= 16 && bc == 1;
                }
                glDeleteTextures(1, &id);
            } else if (kind == 1) {
                if (i & 1) {
                    id = 1;
                } else {
                    glGenRenderbuffers(1, &id);
                }
                glBindRenderbuffer(GL_RENDERBUFFER, id);
                if (i == 99 || i == 999) {
                    ok = ok && gles_probe_object_stats(kind, &l, &e, &cap, &bytes, &bc, &bcap);
                    if (cap > peak_cap[kind]) peak_cap[kind] = cap;
                    ok = ok && l == 1 && e == 1 && cap > 0 && cap <= 16 && bc == 1;
                }
                glDeleteRenderbuffers(1, &id);
            } else {
                if (i & 1) {
                    id = 1;
                } else {
                    glGenFramebuffers(1, &id);
                }
                glBindFramebuffer(GL_FRAMEBUFFER, id);
                if (i % 10 == 0) {
                    GLuint tmp_t = 0, tmp_r = 0;
                    glGenTextures(1, &tmp_t);
                    glBindTexture(GL_TEXTURE_2D, tmp_t);
                    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                           GL_TEXTURE_2D, tmp_t, 0);
                    glGenRenderbuffers(1, &tmp_r);
                    glBindRenderbuffer(GL_RENDERBUFFER, tmp_r);
                    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT,
                                              GL_RENDERBUFFER, tmp_r);
                    glDeleteTextures(1, &tmp_t);
                    glDeleteRenderbuffers(1, &tmp_r);
                }
                if (i == 99 || i == 999) {
                    ok = ok && gles_probe_object_stats(kind, &l, &e, &cap, &bytes, &bc, &bcap);
                    if (cap > peak_cap[kind]) peak_cap[kind] = cap;
                    ok = ok && l == 1 && e == 1 && cap > 0 && cap <= 16 && bc == 1;
                }
                glDeleteFramebuffers(1, &id);
            }
            if (i == 199) {
                t1 = now_us();
                first_us[kind] = t1 - t0;
            }
            if (i == 999) {
                t1 = now_us();
                last_us[kind] = t1 - t0;
            }
            if (i == 99 || i == 999) {
                ok = ok && gles_probe_object_stats(kind, &l, &e, &cap, &bytes, &bc, &bcap);
                ok = ok && l == 0 && e == 0 && cap == 0 && bytes == 0 && bc == 0;
                if (i == 999) {
                    final_stats[kind][0] = l;
                    final_stats[kind][1] = e;
                    final_stats[kind][2] = cap;
                }
            }
        }
        ok = ok && peak_cap[kind] > 0 && peak_cap[kind] <= 16 &&
             last_us[kind] <= first_us[kind] * 3 + 20000;
    }
    if (!ok) {
        printf("APPGLTEST object_gc_block=loop peaks=%u/%u/%u us=%lld/%lld,%lld/%lld,%lld/%lld\n",
               peak_cap[0], peak_cap[1], peak_cap[2],
               first_us[0], last_us[0], first_us[1], last_us[1], first_us[2], last_us[2]);
    }
    ok = ok && glGetError() == GL_NO_ERROR;
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, p1) && eglDestroySurface(d, p2) &&
         eglDestroyContext(d, c3) && eglDestroyContext(d, c2) && eglDestroyContext(d, c1);
    (void)eglGetError();
    if (ok) {
        printf("APPGLTEST object_gc=ok tex=%u/%u/%u rb=%u/%u/%u fbo=%u/%u/%u "
               "peaks=%u/%u/%u tex_us=%lld/%lld rb_us=%lld/%lld fbo_us=%lld/%lld\n",
               final_stats[0][0], final_stats[0][1], final_stats[0][2],
               final_stats[1][0], final_stats[1][1], final_stats[1][2],
               final_stats[2][0], final_stats[2][1], final_stats[2][2],
               peak_cap[0], peak_cap[1], peak_cap[2],
               first_us[0], last_us[0], first_us[1], last_us[1], first_us[2], last_us[2]);
        fflush(stdout);
    }
    return ok;
}

static int test_pbuffer_destroy_fail(EGLDisplay d, EGLConfig config) {
    static const char *const points[] = {
        "pbuffer-shadow-color", "pbuffer-shadow-depth",
        "pbuffer-read-color", "pbuffer-read-depth",
        "pbuffer-capture-activate", "pbuffer-fbo",
    };
    for (unsigned i = 0; i < sizeof points / sizeof *points; ++i)
        fault_file(points[i], 0);
    fault_file("pbuffer-restore-context", 0);
    int ok = 1;
    unsigned char px[4];
    EGLint q = 0;
    EGLContext a = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext a_mate = a != EGL_NO_CONTEXT ? make_context(d, config, a) : EGL_NO_CONTEXT;
    EGLContext b = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface pb = make_pbuffer(d, config, 32, 32);
    EGLSurface pb_tmp = make_pbuffer(d, config, 16, 16);
    EGLSurface pb2 = make_pbuffer(d, config, 8, 8);
    if (a == EGL_NO_CONTEXT || a_mate == EGL_NO_CONTEXT || b == EGL_NO_CONTEXT ||
        pb == EGL_NO_SURFACE || pb_tmp == EGL_NO_SURFACE || pb2 == EGL_NO_SURFACE)
        return 0;

    /* Prepare pb (red, z=0.5, stencil=0xA5) on a. */
    ok = ok && eglMakeCurrent(d, pb, pb, a);
    GLint ca = -1, za = -1;
    GLuint progA = make_depth_program(&ca, &za);
    ok = ok && progA != 0;
    glViewport(0, 0, 32, 32);
    glDisable(GL_SCISSOR_TEST);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    glDepthMask(GL_TRUE);
    glEnable(GL_STENCIL_TEST);
    glStencilMask(0xFF);
    glStencilFunc(GL_ALWAYS, 0xA5, 0xFF);
    glStencilOp(GL_KEEP, GL_KEEP, GL_REPLACE);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClearDepthf(1.0f);
    glClearStencil(0);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT);
    draw_depth_quad(progA, ca, za, 1.0f, 0.0f, 0.0f, 0.5f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);

    /* Prepare pb_tmp (green, z=0.5, stencil=0x5A) on a_mate so a lacks pb_tmp's FBO. */
    ok = ok && eglMakeCurrent(d, pb_tmp, pb_tmp, a_mate);
    glViewport(0, 0, 16, 16);
    glDisable(GL_SCISSOR_TEST);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    glDepthMask(GL_TRUE);
    glEnable(GL_STENCIL_TEST);
    glStencilMask(0xFF);
    glStencilFunc(GL_ALWAYS, 0x5A, 0xFF);
    glStencilOp(GL_KEEP, GL_KEEP, GL_REPLACE);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClearDepthf(1.0f);
    glClearStencil(0);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT);
    draw_depth_quad(progA, ca, za, 0.0f, 1.0f, 0.0f, 0.5f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroyContext(d, a_mate);
    if (!ok) printf("APPGLTEST pbuffer_destroy_block=setup\n");

    /* Each failure aborts destroy, keeps client+worker alive, and preserves pixels. */
    for (unsigned i = 0; i < sizeof points / sizeof *points; ++i) {
        if (!strcmp(points[i], "pbuffer-capture-activate")) {
            ok = ok && eglMakeCurrent(d, pb2, pb2, b);
            glViewport(0, 0, 8, 8);
            glClearColor(0.2f, 0.3f, 0.4f, 1.0f);
            glClear(GL_COLOR_BUFFER_BIT);
        }
        fault_file(points[i], 1);
        EGLBoolean destroyed = eglDestroyContext(d, a);
        EGLint err = eglGetError();
        fault_file(points[i], 0);
        ok = ok && !destroyed && err == EGL_BAD_ALLOC &&
             eglQueryContext(d, a, EGL_CONFIG_ID, &q);
        if (!strcmp(points[i], "pbuffer-capture-activate"))
            ok = ok && eglGetCurrentContext() == b;
        ok = ok && eglMakeCurrent(d, pb, pb, a) &&
             read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);
        ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        if (!ok) {
            printf("APPGLTEST pbuffer_destroy_block=%s\n", points[i]);
            break;
        }
    }

    /* Clean last-context destroy succeeds and preserves color/depth/stencil on BOTH pbuffers. */
    ok = ok && eglDestroyContext(d, a) && !eglQueryContext(d, a, EGL_CONFIG_ID, &q);
    (void)eglGetError();
    /* Fail each plane on a newly allocated destination. Keep the original
     * draw/read pair and use the depth and stencil checks below on retry. */
    const char *const uploads[] = {"pbuffer-upload-color", "pbuffer-upload-depth"};
    ok = ok && eglMakeCurrent(d, pb2, pb2, b);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 8);
    for (unsigned i = 0; i < 2; ++i) {
        fault_file(uploads[i], 1);
        EGLBoolean made = eglMakeCurrent(d, pb, pb, b);
        EGLint err = eglGetError();
        fault_file(uploads[i], 0);
        GLint align = 0;
        glGetIntegerv(GL_UNPACK_ALIGNMENT, &align);
        ok = ok && !made && err == EGL_BAD_ALLOC && align == 8 &&
             eglGetCurrentContext() == b && eglGetCurrentSurface(EGL_DRAW) == pb2 &&
             eglGetCurrentSurface(EGL_READ) == pb2 && glGetError() == GL_NO_ERROR &&
             read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    }
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    if (!ok) printf("APPGLTEST pbuffer_destroy_block=new_upload\n");
    ok = ok && eglMakeCurrent(d, pb, pb, b);
    GLint cb = -1, zb = -1;
    GLuint progB = make_depth_program(&cb, &zb);
    ok = ok && progB != 0;
    glViewport(0, 0, 32, 32);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 0, 255);
    glDisable(GL_STENCIL_TEST);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LESS);
    glDepthMask(GL_TRUE);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    draw_depth_quad(progB, cb, zb, 0.0f, 1.0f, 0.0f, 0.6f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    draw_depth_quad(progB, cb, zb, 0.0f, 0.0f, 1.0f, 0.4f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    glDisable(GL_DEPTH_TEST);
    glEnable(GL_STENCIL_TEST);
    glStencilOp(GL_KEEP, GL_KEEP, GL_KEEP);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA5, 0xFF);
    draw_depth_quad(progB, cb, zb, 0.0f, 1.0f, 0.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0xA4, 0xFF);
    draw_depth_quad(progB, cb, zb, 1.0f, 0.0f, 0.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    if (!ok) printf("APPGLTEST pbuffer_destroy_block=verify_pb\n");

    ok = ok && eglMakeCurrent(d, pb_tmp, pb_tmp, b);
    glViewport(0, 0, 16, 16);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    glDisable(GL_STENCIL_TEST);
    glEnable(GL_DEPTH_TEST);
    glClear(GL_COLOR_BUFFER_BIT);
    draw_depth_quad(progB, cb, zb, 1.0f, 0.0f, 0.0f, 0.6f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 0, 255);
    draw_depth_quad(progB, cb, zb, 0.0f, 0.0f, 1.0f, 0.4f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 0, 255, 255);
    glDisable(GL_DEPTH_TEST);
    glEnable(GL_STENCIL_TEST);
    glClear(GL_COLOR_BUFFER_BIT);
    glStencilFunc(GL_EQUAL, 0x5A, 0xFF);
    draw_depth_quad(progB, cb, zb, 0.0f, 1.0f, 0.0f, 0.0f);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 0, 255);
    glDeleteProgram(progB);
    if (!ok) printf("APPGLTEST pbuffer_destroy_block=verify_pb_tmp\n");

    /* Deferred last-context destroy while fault active keeps worker copy intact until cleared. */
    EGLContext a_def = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface pb_def = make_pbuffer(d, config, 16, 16);
    ok = ok && a_def != EGL_NO_CONTEXT && pb_def != EGL_NO_SURFACE &&
         eglMakeCurrent(d, pb_def, pb_def, a_def);
    glViewport(0, 0, 16, 16);
    glDisable(GL_STENCIL_TEST);
    glDisable(GL_DEPTH_TEST);
    glClearColor(0.0f, 1.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 255, 255);
    ok = ok && eglDestroyContext(d, a_def);
    fault_file("pbuffer-shadow-color", 1);
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    int cross = eglMakeCurrent(d, pb_def, pb_def, b);
    EGLint cross_err = eglGetError();
    fault_file("pbuffer-shadow-color", 0);
    ok = ok && !cross && cross_err == EGL_BAD_ALLOC;
    ok = ok && eglMakeCurrent(d, pb_def, pb_def, b) &&
         read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 255, 255);
    if (!ok) printf("APPGLTEST pbuffer_destroy_block=deferred\n");

    /* Cross-group A -> B -> A switch failure (and restore-context failure)
     * preserves b's surface and pixels. */
    EGLContext a2 = make_context(d, config, EGL_NO_CONTEXT);
    ok = ok && a2 != EGL_NO_CONTEXT;
    fault_file("pbuffer-shadow-color", 1);
    cross = eglMakeCurrent(d, pb_def, pb_def, a2);
    cross_err = eglGetError();
    fault_file("pbuffer-shadow-color", 0);
    ok = ok && !cross && cross_err == EGL_BAD_ALLOC &&
         eglGetCurrentContext() == b && eglGetCurrentSurface(EGL_DRAW) == pb_def &&
         read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 255, 255);
    /* Trigger pbuffer-restore-context: b is current on pb2, pb_def belongs to a2,
     * and c_other pulls pb_def across share groups. Save succeeds before restore
     * fails, so pb_def's pixels stay completely intact after retry. */
    EGLContext c_other = make_context(d, config, EGL_NO_CONTEXT);
    ok = ok && c_other != EGL_NO_CONTEXT && eglMakeCurrent(d, pb_def, pb_def, a2) &&
         eglMakeCurrent(d, pb2, pb2, b);
    fault_file("pbuffer-restore-context", 1);
    cross = eglMakeCurrent(d, pb_def, pb_def, c_other);
    cross_err = eglGetError();
    fault_file("pbuffer-restore-context", 0);
    ok = ok && !cross && cross_err == EGL_BAD_ALLOC &&
         eglMakeCurrent(d, pb_def, pb_def, c_other) &&
         read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 255, 255);
    ok = ok && eglMakeCurrent(d, pb_def, pb_def, a2) &&
         read_rgba(4, 4, px) && pixel_eq(px, 0, 255, 255, 255);
    if (!ok) printf("APPGLTEST pbuffer_destroy_block=cross_switch\n");

    /* Reuse the destination textures. A failed depth upload has already
     * changed the color texture. Neither partially updated plane is current. */
    glClearColor(1.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglMakeCurrent(d, pb2, pb2, b);
    fault_file("pbuffer-upload-depth", 1);
    cross = eglMakeCurrent(d, pb_def, pb_def, c_other);
    cross_err = eglGetError();
    fault_file("pbuffer-upload-depth", 0);
    ok = ok && !cross && cross_err == EGL_BAD_ALLOC &&
         eglGetCurrentContext() == b && eglGetCurrentSurface(EGL_DRAW) == pb2 &&
         eglMakeCurrent(d, pb_def, pb_def, c_other) &&
         read_rgba(4, 4, px) && pixel_eq(px, 255, 0, 255, 255);
    if (!ok) printf("APPGLTEST pbuffer_destroy_block=cached_upload\n");

    ok = ok && glGetError() == GL_NO_ERROR;
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    ok = ok && eglDestroySurface(d, pb) && eglDestroySurface(d, pb_tmp) &&
         eglDestroySurface(d, pb2) && eglDestroySurface(d, pb_def) &&
         eglDestroyContext(d, c_other) && eglDestroyContext(d, a2) && eglDestroyContext(d, b);
    (void)eglGetError();
    for (unsigned i = 0; i < sizeof points / sizeof *points; ++i)
        fault_file(points[i], 0);
    fault_file("pbuffer-restore-context", 0);
    if (ok) {
        printf("APPGLTEST pbuffer_destroy_fail=ok\n");
        fflush(stdout);
    }
    return ok;
}

/* Two independent contexts, two different live targets. A failed switch
 * must leave both sides writable by their old owner until a real commit. */
static int test_binding_rollback(EGLDisplay d, EGLConfig config) {
    EGLContext a = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext b = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface p = make_pbuffer(d, config, 13, 9);
    EGLSurface q = make_pbuffer(d, config, 8, 6);
    EGLSurface empty = make_pbuffer(d, config, 5, 4);
    unsigned char px[4];
    if (!a || !b || !p || !q || !empty || !eglMakeCurrent(d, p, p, a))
        return 0;
    glClearColor(1, 0, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    if (!read_rgba(2, 2, px) || !pixel_eq(px, 255, 0, 0, 255) ||
        !eglMakeCurrent(d, q, q, a))
        return 0;
    glClearColor(0, 1, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    glScissor(1, 2, 3, 4);
    if (!eglMakeCurrent(d, p, q, a) || eglGetError() != EGL_SUCCESS)
        return 0;
    for (int i = 0; i < 2; ++i) {
        /* The empty draw side needs no upload. Fail during the read upload,
         * then after both foreign targets have been prepared. */
        const char *point = i ? "make-current-targets" : "pbuffer-upload-depth";
        fault_file(point, 1);
        EGLBoolean made = i ? eglMakeCurrent(d, q, p, b) : eglMakeCurrent(d, empty, q, b);
        EGLint error = eglGetError();
        fault_file(point, 0);
        GLint box[4] = {0};
        glGetIntegerv(GL_SCISSOR_BOX, box);
        if (made || error != EGL_BAD_ALLOC || eglGetCurrentContext() != a ||
            eglGetCurrentSurface(EGL_DRAW) != p || eglGetCurrentSurface(EGL_READ) != q ||
            !viewport_is(13, 9) || box[0] != 1 || box[1] != 2 || box[2] != 3 || box[3] != 4 ||
            !read_rgba(2, 2, px) || !pixel_eq(px, 0, 255, 0, 255) || glGetError() != GL_NO_ERROR)
            return 0;
    }
    /* A snapshot taken before this write must not win on retry. */
    glClearColor(0, 0, 1, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    fault_file("pbuffer-shadow-color", 1);
    EGLBoolean reversed = eglMakeCurrent(d, q, p, a);
    fault_file("pbuffer-shadow-color", 0);
    if (!reversed || !read_rgba(2, 2, px) || !pixel_eq(px, 0, 0, 255, 255) ||
        !eglMakeCurrent(d, p, q, b) || !viewport_is(13, 9) ||
        !read_rgba(2, 2, px) || !pixel_eq(px, 0, 255, 0, 255) ||
        !eglMakeCurrent(d, q, p, b) || !read_rgba(2, 2, px) || !pixel_eq(px, 0, 0, 255, 255) ||
        glGetError() != GL_NO_ERROR || eglGetError() != EGL_SUCCESS)
        return 0;
    return eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT) &&
           eglDestroySurface(d, p) && eglDestroySurface(d, q) && eglDestroySurface(d, empty) &&
           eglDestroyContext(d, a) && eglDestroyContext(d, b);
}

static int test_delayed_lifecycle(EGLDisplay d, EGLConfig config) {
    int ok = 1;
    unsigned char px[4];
    EGLint q = 0;
    EGLContext ctx = make_context(d, config, EGL_NO_CONTEXT);
    EGLContext ctx2 = ctx != EGL_NO_CONTEXT ? make_context(d, config, ctx) : EGL_NO_CONTEXT;
    EGLSurface pd = make_pbuffer(d, config, 32, 32);
    EGLSurface pr = make_pbuffer(d, config, 32, 32);
    EGLSurface ps = make_pbuffer(d, config, 32, 32);
    if (ctx == EGL_NO_CONTEXT || ctx2 == EGL_NO_CONTEXT ||
        pd == EGL_NO_SURFACE || pr == EGL_NO_SURFACE || ps == EGL_NO_SURFACE)
        return 0;
    /* Destroying only the current draw surface leaves draw/read/context
     * handles in place and client API commands continue to execute. */
    ok = ok && eglMakeCurrent(d, pd, pr, ctx);
    if (!ok) return 0;
    glViewport(0, 0, 32, 32);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglDestroySurface(d, pd);
    if (!ok) return 0;
    ok = ok && !eglQuerySurface(d, pd, EGL_WIDTH, &q) && eglGetError() == EGL_BAD_SURFACE;
    if (!ok) return 0;
    ok = ok && eglGetCurrentContext() == ctx &&
         eglGetCurrentSurface(EGL_DRAW) == pd &&
         eglGetCurrentSurface(EGL_READ) == pr;
    if (!ok) return 0;
    glClearColor(0.25f, 0.5f, 0.75f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && viewport_is(32, 32) && glGetError() == GL_NO_ERROR;
    if (!ok) return 0;
    ok = ok && !eglMakeCurrent(d, pd, pr, ctx) && eglGetError() == EGL_BAD_SURFACE &&
         eglGetCurrentContext() == ctx;
    if (!ok) return 0;
    ok = ok && eglReleaseThread();
    if (!ok) return 0;
    ok = ok && !eglQuerySurface(d, pd, EGL_WIDTH, &q) &&
         eglGetCurrentContext() == EGL_NO_CONTEXT;
    (void)eglGetError();
    if (!ok) return 0;
    /* Destroying only the current read surface. */
    ok = ok && eglMakeCurrent(d, ps, pr, ctx);
    glViewport(0, 0, 32, 32);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglDestroySurface(d, pr) && !eglQuerySurface(d, pr, EGL_HEIGHT, &q);
    ok = ok && eglGetCurrentContext() == ctx &&
         eglGetCurrentSurface(EGL_DRAW) == ps &&
         eglGetCurrentSurface(EGL_READ) == pr;
    (void)glGetError();
    glReadPixels(4, 4, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, px);
    ok = ok && viewport_is(32, 32);
    ok = ok && eglMakeCurrent(d, ps, ps, ctx);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 0, 255, 0, 255) &&
         !eglQuerySurface(d, pr, EGL_WIDTH, &q);
    (void)eglGetError();
    if (!ok) return 0;
    /* Destroying a surface used for both draw and read. */
    EGLSurface both = make_pbuffer(d, config, 24, 24);
    ok = ok && both != EGL_NO_SURFACE && eglMakeCurrent(d, both, both, ctx);
    glViewport(0, 0, 24, 24);
    glClearColor(1.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglDestroySurface(d, both) &&
         eglGetCurrentContext() == ctx &&
         eglGetCurrentSurface(EGL_DRAW) == both &&
         eglGetCurrentSurface(EGL_READ) == both;
    glClearColor(0.0f, 1.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && viewport_is(24, 24) && glGetError() == GL_NO_ERROR;
    ok = ok && eglMakeCurrent(d, ps, ps, ctx) && !eglQuerySurface(d, both, EGL_WIDTH, &q);
    (void)eglGetError();
    if (!ok) return 0;
    /* Destroying the current context keeps it current until it is unbound. */
    EGLContext ctxb = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface pb = make_pbuffer(d, config, 32, 32);
    ok = ok && ctxb != EGL_NO_CONTEXT && pb != EGL_NO_SURFACE &&
         eglMakeCurrent(d, pb, pb, ctxb);
    glViewport(0, 0, 32, 32);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglDestroyContext(d, ctxb);
    ok = ok && eglGetCurrentContext() == ctxb &&
         eglGetCurrentSurface(EGL_DRAW) == pb &&
         eglGetCurrentSurface(EGL_READ) == pb;
    ok = ok && !eglQueryContext(d, ctxb, EGL_CONFIG_ID, &q) &&
         eglGetError() == EGL_BAD_CONTEXT;
    ok = ok && !eglMakeCurrent(d, pb, pb, ctxb) && eglGetError() == EGL_BAD_CONTEXT &&
         eglGetCurrentContext() == ctxb;
    ok = ok && viewport_is(32, 32) && glGetError() == GL_NO_ERROR;
    ok = ok && eglMakeCurrent(d, ps, ps, ctx) &&
         !eglQueryContext(d, ctxb, EGL_CONFIG_ID, &q) &&
         !eglMakeCurrent(d, pb, pb, ctxb);
    (void)eglGetError();
    ok = ok && eglDestroySurface(d, pb);
    if (!ok) return 0;
    /* Destroying both current context and surface then releasing the thread. */
    EGLContext ctxc = make_context(d, config, EGL_NO_CONTEXT);
    EGLSurface pc = make_pbuffer(d, config, 16, 16);
    ok = ok && ctxc != EGL_NO_CONTEXT && pc != EGL_NO_SURFACE &&
         eglMakeCurrent(d, pc, pc, ctxc);
    glViewport(0, 0, 16, 16);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglDestroySurface(d, pc) && eglDestroyContext(d, ctxc) &&
         eglGetCurrentContext() == ctxc &&
         eglGetCurrentSurface(EGL_DRAW) == pc;
    ok = ok && viewport_is(16, 16) && glGetError() == GL_NO_ERROR;
    ok = ok && eglReleaseThread() && eglGetCurrentContext() == EGL_NO_CONTEXT &&
         eglGetCurrentSurface(EGL_DRAW) == EGL_NO_SURFACE;
    ok = ok && !eglQuerySurface(d, pc, EGL_WIDTH, &q) &&
         !eglQueryContext(d, ctxc, EGL_CONFIG_ID, &q) &&
         !eglMakeCurrent(d, pc, pc, ctxc);
    (void)eglGetError();
    if (!ok) return 0;
    /* Handle generations never alias objects reusing the same slot. */
    EGLContext stale_ctx = EGL_NO_CONTEXT;
    EGLSurface stale_surf = EGL_NO_SURFACE;
    for (int round = 0; round < 24; ++round) {
        EGLContext c = make_context(d, config, EGL_NO_CONTEXT);
        EGLSurface s = make_pbuffer(d, config, 16, 16);
        ok = ok && c != EGL_NO_CONTEXT && s != EGL_NO_SURFACE;
        if (!ok) return 0;
        if (stale_ctx != EGL_NO_CONTEXT) {
            ok = ok && !eglQueryContext(d, stale_ctx, EGL_CONFIG_ID, &q) &&
                 !eglQuerySurface(d, stale_surf, EGL_WIDTH, &q) &&
                 !eglMakeCurrent(d, stale_surf, stale_surf, stale_ctx);
            (void)eglGetError();
        }
        if (!ok) return 0;
        ok = ok && eglMakeCurrent(d, s, s, c);
        if (!ok) return 0;
        glViewport(0, 0, 16, 16);
        glClearColor((round & 1) ? 1.0f : 0.0f, (round & 1) ? 0.0f : 1.0f, 0.0f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
        ok = ok && read_rgba(8, 8, px) &&
             pixel_eq(px, (round & 1) ? 255 : 0, (round & 1) ? 0 : 255, 0, 255);
        if (!ok) return 0;
        ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT) &&
             eglDestroySurface(d, s) && eglDestroyContext(d, c);
        (void)eglGetError();
        if (!ok) return 0;
        stale_ctx = c;
        stale_surf = s;
    }
    ok = ok && eglMakeCurrent(d, ps, ps, ctx);
    if (!ok) return 0;
    glViewport(0, 0, 32, 32);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(8, 8, px) && pixel_eq(px, 255, 0, 0, 255) &&
         glGetError() == GL_NO_ERROR;
    if (!ok) return 0;
    ok = ok && eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    if (!ok) return 0;
    ok = ok && eglDestroySurface(d, ps);
    if (!ok) return 0;
    ok = ok && eglDestroyContext(d, ctx);
    if (!ok) return 0;
    ok = ok && eglDestroyContext(d, ctx2);
    (void)eglGetError();
    return ok;
}

/* A second thread may request destruction, but cannot take either
 * endpoint or invalidate the owner's current binding before release. */
struct owner_test {
    EGLDisplay d;
    EGLContext owner, peer;
    EGLSurface draw, read, spare;
    int ok;
};

static void *retire_owner(void *arg) {
    struct owner_test *t = arg;
    EGLDisplay d = t->d;
    t->ok = eglMakeCurrent(d, t->spare, t->spare, t->peer) &&
            !eglMakeCurrent(d, t->spare, t->spare, t->owner) && eglGetError() == EGL_BAD_ACCESS &&
            !eglMakeCurrent(d, t->read, t->spare, t->peer) && eglGetError() == EGL_BAD_ACCESS &&
            !eglMakeCurrent(d, t->spare, t->draw, t->peer) && eglGetError() == EGL_BAD_ACCESS &&
            eglDestroyContext(d, t->owner) && eglDestroySurface(d, t->draw) &&
            eglDestroySurface(d, t->read) && eglGetCurrentContext() == t->peer &&
            eglGetCurrentSurface(EGL_DRAW) == t->spare && eglGetCurrentSurface(EGL_READ) == t->spare;
    /* Also exercise the pthread destructor with the peer still current. */
    return NULL;
}

static int test_cross_thread_retirement(EGLDisplay d, EGLConfig config) {
    struct owner_test t = {.d = d};
    t.owner = make_context(d, config, EGL_NO_CONTEXT);
    t.peer = make_context(d, config, t.owner);
    t.draw = make_pbuffer(d, config, 8, 8);
    t.read = make_pbuffer(d, config, 8, 8);
    t.spare = make_pbuffer(d, config, 8, 8);
    if (!t.owner || !t.peer || !t.draw || !t.read || !t.spare ||
        !eglMakeCurrent(d, t.read, t.read, t.owner))
        return 0;
    glClearColor(0, 1, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    pthread_t thread;
    if (!eglMakeCurrent(d, t.draw, t.read, t.owner) ||
        pthread_create(&thread, NULL, retire_owner, &t) || pthread_join(thread, NULL) || !t.ok)
        return 0;
    unsigned char px[4];
    EGLint value;
    glClearColor(1, 0, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    return eglGetCurrentContext() == t.owner && eglGetCurrentSurface(EGL_DRAW) == t.draw &&
           eglGetCurrentSurface(EGL_READ) == t.read && read_rgba(2, 2, px) &&
           pixel_eq(px, 0, 255, 0, 255) && glGetError() == GL_NO_ERROR &&
           !eglQueryContext(d, t.owner, EGL_CONFIG_ID, &value) && eglGetError() == EGL_BAD_CONTEXT &&
           !eglQuerySurface(d, t.read, EGL_WIDTH, &value) && eglGetError() == EGL_BAD_SURFACE &&
           eglMakeCurrent(d, t.spare, t.spare, t.peer) &&
           !eglMakeCurrent(d, t.spare, t.spare, t.owner) && eglGetError() == EGL_BAD_CONTEXT &&
           !eglMakeCurrent(d, t.draw, t.read, t.peer) && eglGetError() == EGL_BAD_SURFACE &&
           eglGetCurrentContext() == t.peer && eglReleaseThread() &&
           eglDestroySurface(d, t.spare) && eglDestroyContext(d, t.peer);
}

static int test_reinit_rounds(Display *dpy, EGLDisplay old_display, EGLSurface old_surface,
                              EGLContext old_context) {
    int ok = 1;
    EGLint q = 0;
    unsigned char px[4];
    ok = ok && eglGetCurrentContext() == old_context;
    /* Terminating with current objects invalidates their handles at once
     * but leaves the bindings until this thread releases them. */
    ok = ok && eglTerminate(old_display);
    ok = ok && !eglQuerySurface(old_display, old_surface, EGL_WIDTH, &q) &&
         !eglQueryContext(old_display, old_context, EGL_CONFIG_ID, &q) &&
         !eglSwapBuffers(old_display, old_surface) &&
         !eglMakeCurrent(old_display, old_surface, old_surface, old_context);
    ok = ok && eglGetCurrentContext() == old_context &&
         eglGetCurrentSurface(EGL_DRAW) == old_surface &&
         eglGetCurrentSurface(EGL_READ) == old_surface;
    ok = ok && viewport_is(W, H) && glGetError() == GL_NO_ERROR;
    (void)eglGetError();
    ok = ok && eglReleaseThread() && eglGetCurrentContext() == EGL_NO_CONTEXT &&
         eglGetCurrentSurface(EGL_DRAW) == EGL_NO_SURFACE;
    ok = ok && !eglQuerySurface(old_display, old_surface, EGL_WIDTH, &q) &&
         !eglQueryContext(old_display, old_context, EGL_CONFIG_ID, &q) &&
         !eglMakeCurrent(old_display, old_surface, old_surface, old_context);
    (void)eglGetError();
    ok = ok && eglGetDisplay((EGLNativeDisplayType)dpy) == old_display;
    EGLDisplay d = old_display;
    GLint cached_old_loc = -1;
    EGLContext round0_ctx = EGL_NO_CONTEXT;
    EGLSurface round0_pb = EGL_NO_SURFACE;
    for (int round = 0; round < 2; ++round) {
        EGLint major = 0, minor = 0;
        ok = ok && eglInitialize(d, &major, &minor) && major == 1 && minor == 4 &&
             eglBindAPI(EGL_OPENGL_ES_API);
        EGLint m2 = 0, n2 = 0;
        ok = ok && eglInitialize(d, &m2, &n2) && m2 == 1 && n2 == 4 &&
             eglGetError() == EGL_SUCCESS;
        static const EGLint cfg_attrs[] = {
            EGL_SURFACE_TYPE, EGL_WINDOW_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
            EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
            EGL_DEPTH_SIZE, 16, EGL_NONE
        };
        EGLConfig config = NULL;
        EGLint count = 0;
        ok = ok && eglChooseConfig(d, cfg_attrs, &config, 1, &count) && count >= 1 && config;
        EGLContext c = make_context(d, config, EGL_NO_CONTEXT);
        EGLSurface pb = make_pbuffer(d, config, 32, 32);
        ok = ok && c != EGL_NO_CONTEXT && pb != EGL_NO_SURFACE &&
             eglMakeCurrent(d, pb, pb, c);
        if (round == 1) {
            ok = ok && !eglQuerySurface(d, round0_pb, EGL_WIDTH, &q) &&
                 !eglQueryContext(d, round0_ctx, EGL_CONFIG_ID, &q) &&
                 !eglMakeCurrent(d, round0_pb, round0_pb, round0_ctx);
            (void)eglGetError();
        }
        GLfloat cc[4] = {-1, -1, -1, -1};
        glGetFloatv(GL_COLOR_CLEAR_VALUE, cc);
        ok = ok && nearf(cc[0], 0) && nearf(cc[1], 0) && nearf(cc[2], 0) && nearf(cc[3], 0);
        GLint v = -1;
        glGetIntegerv(GL_CURRENT_PROGRAM, &v);
        ok = ok && v == 0;
        glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &v);
        ok = ok && v == 0;
        glGetIntegerv(GL_ELEMENT_ARRAY_BUFFER_BINDING, &v);
        ok = ok && v == 0;
        glGetIntegerv(GL_PACK_ALIGNMENT, &v);
        ok = ok && v == 4;
        glGetIntegerv(GL_UNPACK_ALIGNMENT, &v);
        ok = ok && v == 4;
        glGetVertexAttribiv(0, GL_VERTEX_ATTRIB_ARRAY_ENABLED, &v);
        ok = ok && v == 0;
        if (round == 1) {
            static const char vs_src[] =
                "attribute vec2 pos;\nvoid main(){ gl_Position=vec4(pos,0.0,1.0); }\n";
            static const char fs_src[] =
                "precision mediump float;\nuniform float life_b;\n"
                "void main(){ gl_FragColor=vec4(life_b); }\n";
            GLuint vs = make_shader(GL_VERTEX_SHADER, vs_src);
            GLuint fs = make_shader(GL_FRAGMENT_SHADER, fs_src);
            GLuint p = glCreateProgram();
            glAttachShader(p, vs);
            glAttachShader(p, fs);
            glLinkProgram(p);
            GLint linked = 0;
            glGetProgramiv(p, GL_LINK_STATUS, &linked);
            ok = ok && linked;
            ok = ok && glGetUniformLocation(p, "life_a") == -1;
            GLint loc = glGetUniformLocation(p, "life_b");
            ok = ok && loc >= 0;
            glUseProgram(p);
            glUniform1f(loc, 1.25f);
            GLfloat out[4] = {-777, -777, -777, -777};
            glGetUniformfv(p, loc, out);
            ok = ok && nearf(out[0], 1.25f) && guards_ok(out, 1, 4);
            glUseProgram(0);
            glDeleteProgram(p);
            glDeleteShader(vs);
            glDeleteShader(fs);
        } else {
            static const char vs_src[] =
                "attribute vec2 pos;\nvoid main(){ gl_Position=vec4(pos,0.0,1.0); }\n";
            static const char fs_src[] =
                "precision mediump float;\nuniform float life_a;\n"
                "void main(){ gl_FragColor=vec4(life_a); }\n";
            GLuint vs = make_shader(GL_VERTEX_SHADER, vs_src);
            GLuint fs = make_shader(GL_FRAGMENT_SHADER, fs_src);
            GLuint p = glCreateProgram();
            glAttachShader(p, vs);
            glAttachShader(p, fs);
            glLinkProgram(p);
            GLint linked = 0;
            glGetProgramiv(p, GL_LINK_STATUS, &linked);
            ok = ok && linked;
            cached_old_loc = glGetUniformLocation(p, "life_a");
            ok = ok && cached_old_loc >= 0;
            glDeleteShader(vs);
            glDeleteShader(fs);
        }
        glViewport(0, 0, 32, 32);
        glClearColor(0.25f, 0.5f, 0.75f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
        ok = ok && read_rgba(5, 5, px) && pixel_eq(px, 64, 128, 191, 255);
        glPixelStorei(GL_PACK_ALIGNMENT, 1);
        glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
        ok = ok && glGetError() == GL_NO_ERROR;
        if (round == 0) {
            ok = ok && eglReleaseThread() && eglGetCurrentContext() == EGL_NO_CONTEXT;
            ok = ok && eglDestroySurface(d, pb) && eglDestroyContext(d, c);
            ok = ok && !eglQuerySurface(d, pb, EGL_WIDTH, &q) &&
                 !eglQueryContext(d, c, EGL_CONFIG_ID, &q) &&
                 !eglMakeCurrent(d, pb, pb, c);
            (void)eglGetError();
            ok = ok && eglTerminate(d);
            ok = ok && !eglQuerySurface(d, pb, EGL_WIDTH, &q) &&
                 !eglQueryContext(d, c, EGL_CONFIG_ID, &q);
            (void)eglGetError();
            round0_ctx = c;
            round0_pb = pb;
        } else {
            ok = ok && eglTerminate(d);
            ok = ok && !eglQuerySurface(d, pb, EGL_WIDTH, &q) &&
                 !eglQueryContext(d, c, EGL_CONFIG_ID, &q) &&
                 !eglMakeCurrent(d, pb, pb, c);
            ok = ok && eglGetCurrentContext() == c &&
                 eglGetCurrentSurface(EGL_DRAW) == pb &&
                 eglGetCurrentSurface(EGL_READ) == pb;
            ok = ok && viewport_is(32, 32) && glGetError() == GL_NO_ERROR;
            (void)eglGetError();
            ok = ok && eglReleaseThread() && eglGetCurrentContext() == EGL_NO_CONTEXT;
            ok = ok && !eglQuerySurface(d, pb, EGL_WIDTH, &q) &&
                 !eglQueryContext(d, c, EGL_CONFIG_ID, &q);
            ok = ok && eglTerminate(d);
            (void)eglGetError();
        }
    }
    return ok;
}

static int draw_final_scene_fresh(EGLDisplay d, EGLContext ctx, EGLSurface surface) {
    if (!eglMakeCurrent(d, surface, surface, ctx))
        return 0;
    static const char vs_src[] =
        "attribute vec2 pos;\nattribute vec2 uv;\nvarying vec2 vuv;\n"
        "void main() { vuv = uv; gl_Position = vec4(pos, 0.0, 1.0); }\n";
    static const char fs_src[] =
        "precision mediump float;\nvarying vec2 vuv;\nuniform vec4 tint;\nuniform sampler2D tex;\n"
        "void main() { gl_FragColor = texture2D(tex, vuv) * tint; }\n";
    GLuint vs = make_shader(GL_VERTEX_SHADER, vs_src);
    GLuint fs = make_shader(GL_FRAGMENT_SHADER, fs_src);
    GLuint prog = glCreateProgram();
    glAttachShader(prog, vs);
    glAttachShader(prog, fs);
    glBindAttribLocation(prog, 0, "pos");
    glBindAttribLocation(prog, 1, "uv");
    glLinkProgram(prog);
    GLint linked = 0;
    glGetProgramiv(prog, GL_LINK_STATUS, &linked);
    if (!linked)
        return 0;
    glValidateProgram(prog);
    GLint tint_loc = glGetUniformLocation(prog, "tint");
    GLint tex_loc = glGetUniformLocation(prog, "tex");
    GLuint vbo = 0;
    glGenBuffers(1, &vbo);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBufferData(GL_ARRAY_BUFFER, (GLsizeiptr)sizeof quad, quad, GL_STATIC_DRAW);
    GLuint tex = 0, color = 0;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    fill_texture(0);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 64, 64, 0, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    glGenTextures(1, &color);
    glBindTexture(GL_TEXTURE_2D, color);
    fill_texture(17);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 64, 64, 0, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    /* Match the reference scene: the FBO test clears this texture to blue. */
    GLuint clear_fbo = 0;
    glGenFramebuffers(1, &clear_fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, clear_fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, color, 0);
    glViewport(0, 0, 64, 64);
    glClearColor(0.25f, 0.5f, 0.75f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glDeleteFramebuffers(1, &clear_fbo);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tex);
    draw_final(prog, vbo, tex, color, tint_loc, tex_loc);
    int ok = eglSwapBuffers(d, surface) && glGetError() == GL_NO_ERROR;
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glDeleteBuffers(1, &vbo);
    glDeleteTextures(1, &color);
    glDeleteTextures(1, &tex);
    glDeleteProgram(prog);
    glDeleteShader(vs);
    glDeleteShader(fs);
    eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    return ok;
}

static int hub_child_client(int abrupt) {
    Display *dpy = XOpenDisplay(NULL);
    if (!dpy)
        return 1;
    Window root = DefaultRootWindow(dpy);
    Window win = XCreateSimpleWindow(dpy, root, 0, 0, W, H, 0, 0, 0);
    XStoreName(dpy, win, "appgl-hubclient");
    XMapWindow(dpy, win);
    XSync(dpy, False);
    usleep(300000);
    EGLDisplay d = eglGetDisplay((EGLNativeDisplayType)dpy);
    EGLint major = 0, minor = 0;
    static const EGLint cfg_attrs[] = {
        EGL_SURFACE_TYPE, EGL_WINDOW_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
        EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
        EGL_DEPTH_SIZE, 16, EGL_NONE
    };
    EGLConfig cfg = NULL;
    EGLint count = 0;
    static const EGLint ctx_attrs[] = { EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE };
    int ok = d != EGL_NO_DISPLAY && eglInitialize(d, &major, &minor) &&
             eglBindAPI(EGL_OPENGL_ES_API) &&
             eglChooseConfig(d, cfg_attrs, &cfg, 1, &count) && count >= 1 && cfg;
    EGLSurface surf = ok ? eglCreateWindowSurface(d, cfg, (EGLNativeWindowType)win, NULL) : EGL_NO_SURFACE;
    EGLContext ctx = ok ? eglCreateContext(d, cfg, EGL_NO_CONTEXT, ctx_attrs) : EGL_NO_CONTEXT;
    ok = ok && surf != EGL_NO_SURFACE && ctx != EGL_NO_CONTEXT &&
         eglMakeCurrent(d, surf, surf, ctx);
    if (ok) {
        glClearColor(0.2f, 0.4f, 0.6f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
        unsigned char px[4] = {0, 0, 0, 0};
        glReadPixels(4, 4, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, px);
        ok = pixel_eq(px, 51, 102, 153, 255) && eglSwapBuffers(d, surf);
    }
    if (abrupt)
        _exit(ok ? 0 : 1);
    if (surf != EGL_NO_SURFACE || ctx != EGL_NO_CONTEXT) {
        eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        if (surf != EGL_NO_SURFACE)
            eglDestroySurface(d, surf);
        if (ctx != EGL_NO_CONTEXT)
            eglDestroyContext(d, ctx);
    }
    eglTerminate(d);
    XDestroyWindow(dpy, win);
    XCloseDisplay(dpy);
    return ok ? 0 : 1;
}

static int spawn_hub_clients(void) {
    int pids[2] = {0, 0};
    fflush(stdout);
    int devnull = open("/dev/null", O_WRONLY);
    for (int i = 0; i < 2; ++i) {
        pid_t pid = fork();
        if (pid == 0) {
            if (devnull >= 0) {
                dup2(devnull, 1);
                dup2(devnull, 2);
            }
            execl("/bin/appgl-test", "/bin/appgl-test",
                  i ? "--hub-client-abrupt" : "--hub-client", (char *)NULL);
            _exit(127);
        }
        if (pid < 0)
            return 0;
        pids[i] = pid;
    }
    if (devnull >= 0)
        close(devnull);
    int ok = 1;
    for (int i = 0; i < 2; ++i) {
        int status = 0;
        if (waitpid(pids[i], &status, 0) != pids[i] || !WIFEXITED(status) || WEXITSTATUS(status))
            ok = 0;
    }
    if (!ok)
        return 0;
    /* Leave an idle interval after the last client exits so the hub must
     * reap the final worker without waiting for another connection. */
    usleep(1000000);
    printf("APPGLTEST hub=ok clients=%d,%d\n", pids[0], pids[1]);
    fflush(stdout);
    return 1;
}

static int ok;


int main(int argc, char **argv) {
    if (argc > 1 && (!strcmp(argv[1], "--hub-client") ||
                     !strcmp(argv[1], "--hub-client-abrupt")))
        return hub_child_client(!strcmp(argv[1], "--hub-client-abrupt"));
    Display *dpy = XOpenDisplay(NULL);
    if (!dpy) {
        printf("APPGLTEST result=failed stage=1\n");
        return 1;
    }
    Window root = DefaultRootWindow(dpy);
    Window win = XCreateSimpleWindow(dpy, root, 0, 0, W, H, 0, 0, 0);
    XClassHint hint = { .res_name = "appgl-test", .res_class = "Appgl-test" };
    XSetClassHint(dpy, win, &hint);
    XStoreName(dpy, win, "appgl-test");
    XSelectInput(dpy, win, ExposureMask | StructureNotifyMask | KeyPressMask);
    Atom pid_atom = XInternAtom(dpy, "_NET_WM_PID", False);
    unsigned long pid_value = (unsigned long)getpid();
    XChangeProperty(dpy, win, pid_atom, XA_CARDINAL, 32, PropModeReplace,
                    (unsigned char *)&pid_value, 1);
    XMapWindow(dpy, win);
    XSync(dpy, False);
    stage = 2;
    EGLDisplay egld = eglGetDisplay((EGLNativeDisplayType)dpy);
    EGLint major = 0, minor = 0;
    ok = egld != EGL_NO_DISPLAY && eglInitialize(egld, &major, &minor) && eglBindAPI(EGL_OPENGL_ES_API);
    screen_ready(ok);
    static const EGLint cfg_attrs[] = {
        EGL_SURFACE_TYPE, EGL_WINDOW_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
        EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
        EGL_DEPTH_SIZE, 16, EGL_NONE
    };
    EGLConfig config = NULL;
    EGLint count = 0;
    ok = eglChooseConfig(egld, cfg_attrs, &config, 1, &count) && count >= 1 && config;
    screen_ready(ok);
    EGLint cfg_alpha = 0, cfg_depth = 0;
    ok = eglGetConfigAttrib(egld, config, EGL_ALPHA_SIZE, &cfg_alpha) &&
         eglGetConfigAttrib(egld, config, EGL_DEPTH_SIZE, &cfg_depth);
    screen_ready(ok);
    stage = 3;
    EGLSurface surface = eglCreateWindowSurface(egld, config, (EGLNativeWindowType)win, NULL);
    static const EGLint ctx_attrs[] = { EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE };
    EGLContext ctx = eglCreateContext(egld, config, EGL_NO_CONTEXT, ctx_attrs);
    ok = surface != EGL_NO_SURFACE && ctx != EGL_NO_CONTEXT &&
         eglMakeCurrent(egld, surface, surface, ctx);
    screen_ready(ok);
    EGLint sw = 0, sh = 0;
    ok = eglQuerySurface(egld, surface, EGL_WIDTH, &sw) &&
         eglQuerySurface(egld, surface, EGL_HEIGHT, &sh) && sw == W && sh == H &&
         eglSwapInterval(egld, 1);
    screen_ready(ok);
    stage = 4;
    const char *renderer = (const char *)glGetString(GL_RENDERER);
    ok = renderer && strstr(renderer, "630");
    screen_ready(ok);
    const char *egl_ext = eglQueryString(egld, EGL_EXTENSIONS);
    const char *gl_ext = (const char *)glGetString(GL_EXTENSIONS);
    ok = egl_ext && gl_ext && !strstr(egl_ext, "EGL_KHR_image") &&
         !strstr(gl_ext, "GL_OES_EGL_image") &&
         !eglGetProcAddress("eglCreateImageKHR") &&
         !eglGetProcAddress("eglDestroyImageKHR") &&
         !eglGetProcAddress("glEGLImageTargetTexture2DOES") &&
         eglGetProcAddress("glActiveTexture") != NULL;
    screen_ready(ok);
    printf("APPGLTEST extensions=ok egl=0 gles=0 image=0 core=1\n");
    fflush(stdout);
    stage = 5;
    static const char vs_src[] =
        "attribute vec2 pos;\nattribute vec2 uv;\nvarying vec2 vuv;\n"
        "void main() { vuv = uv; gl_Position = vec4(pos, 0.0, 1.0); }\n";
    static const char fs_src[] =
        "precision mediump float;\nvarying vec2 vuv;\nuniform vec4 tint;\nuniform sampler2D tex;\n"
        "void main() { gl_FragColor = texture2D(tex, vuv) * tint; }\n";
    GLuint vs = make_shader(GL_VERTEX_SHADER, vs_src);
    GLuint fs = make_shader(GL_FRAGMENT_SHADER, fs_src);
    GLuint prog = glCreateProgram();
    glAttachShader(prog, vs);
    glAttachShader(prog, fs);
    glBindAttribLocation(prog, 0, "pos");
    glBindAttribLocation(prog, 1, "uv");
    glLinkProgram(prog);
    GLint linked = 0;
    glGetProgramiv(prog, GL_LINK_STATUS, &linked);
    if (!linked) {
        char log[512];
        GLint n = 0;
        glGetProgramInfoLog(prog, sizeof log, &n, log);
        printf("APPGLTEST program_error=%s\n", log);
        fflush(stdout);
    }
    screen_ready(linked);
    glValidateProgram(prog);
    stage = 6;
    GLint active_uniforms = 0, active_attrs = 0;
    glGetProgramiv(prog, GL_ACTIVE_UNIFORMS, &active_uniforms);
    glGetProgramiv(prog, GL_ACTIVE_ATTRIBUTES, &active_attrs);
    ok = active_uniforms >= 2 && active_attrs >= 2;
    screen_ready(ok);
    screen_ready(test_protocol(prog, vs));
    printf("APPGLTEST protocol=ok queries=4 recovery=2\n");
    fflush(stdout);
    char name[128];
    GLint length = 0, size = 0;
    GLenum type = 0;
    glGetActiveUniform(prog, 0, sizeof name, &length, &size, &type, name);
    ok = length > 0 && size >= 1 && type;
    screen_ready(ok);
    int any_tint = 0;
    for (GLint i = 0; i < active_uniforms && !any_tint; ++i) {
        glGetActiveUniform(prog, (GLuint)i, sizeof name, &length, &size, &type, name);
        any_tint = !strcmp(name, "tint");
    }
    ok = any_tint;
    screen_ready(ok);
    glGetActiveAttrib(prog, 0, sizeof name, &length, &size, &type, name);
    ok = length > 0 && size >= 1 && type;
    screen_ready(ok);
    GLuint attached[2] = {0, 0};
    GLsizei attached_count = 0;
    glGetAttachedShaders(prog, 2, &attached_count, attached);
    ok = attached_count == 2;
    screen_ready(ok);
    GLint pos_loc = glGetAttribLocation(prog, "pos");
    GLint uv_loc = glGetAttribLocation(prog, "uv");
    GLint tint_loc = glGetUniformLocation(prog, "tint");
    GLint tex_loc = glGetUniformLocation(prog, "tex");
    ok = pos_loc == 0 && uv_loc == 1 && tint_loc >= 0 && tex_loc >= 0;
    screen_ready(ok);
    glUseProgram(prog);
    glUniform4f(tint_loc, 0.9f, 0.8f, 1.0f, 1.0f);
    GLfloat tint_read[4] = {0, 0, 0, 0};
    glGetUniformfv(prog, tint_loc, tint_read);
    float d0 = tint_read[0] - 0.9f, d2 = tint_read[2] - 1.0f;
    if (d0 < 0) d0 = -d0;
    if (d2 < 0) d2 = -d2;
    ok = d0 < 0.01f && d2 < 0.01f;
    screen_ready(ok);
    stage = 7;
    GLint precision[2] = {0, 0}, prec_precision = 0;
    glGetShaderPrecisionFormat(GL_FRAGMENT_SHADER, GL_MEDIUM_FLOAT, precision, &prec_precision);
    ok = precision[0] > 0 && prec_precision > 0;
    screen_ready(ok);
    glViewport(0, 0, W, H);
    GLint viewport[4] = {0, 0, 0, 0};
    glGetIntegerv(GL_VIEWPORT, viewport);
    ok = viewport[0] == 0 && viewport[1] == 0 && viewport[2] == W && viewport[3] == H;
    screen_ready(ok);
    GLfloat viewportf[4] = {0, 0, 0, 0};
    glGetFloatv(GL_VIEWPORT, viewportf);
    ok = viewportf[2] == (GLfloat)W && viewportf[3] == (GLfloat)H;
    screen_ready(ok);
    GLboolean mask[4] = {0, 0, 0, 0};
    glGetBooleanv(GL_COLOR_WRITEMASK, mask);
    ok = mask[0] && mask[1] && mask[2] && mask[3];
    screen_ready(ok);
    GLboolean depth_test = 1;
    glGetBooleanv(GL_DEPTH_TEST, &depth_test);
    ok = !depth_test;
    screen_ready(ok);
    stage = 8;
    glCullFace(GL_BACK);
    glFrontFace(GL_CCW);
    glDepthRangef(0.0f, 1.0f);
    glLineWidth(1.0f);
    glPolygonOffset(1.0f, 1.0f);
    glSampleCoverage(1.0f, GL_FALSE);
    glStencilFuncSeparate(GL_FRONT_AND_BACK, GL_ALWAYS, 0, 0xff);
    glStencilMaskSeparate(GL_FRONT_AND_BACK, 0xff);
    glStencilOpSeparate(GL_FRONT_AND_BACK, GL_KEEP, GL_KEEP, GL_KEEP);
    glDisable(GL_STENCIL_TEST);
    glDisable(GL_CULL_FACE);
    ok = glGetError() == GL_NO_ERROR;
    screen_ready(ok);
    stage = 9;
    GLuint tex = 0;
    glGenTextures(1, &tex);
    ok = tex && glIsTexture(tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    fill_texture(0);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 64, 64, 0, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    GLint minfilter = 0;
    glGetTexParameteriv(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, &minfilter);
    ok = minfilter == GL_NEAREST;
    screen_ready(ok);
    stage = 10;
    GLuint fbo = 0, color = 0, rb = 0, fbo2 = 0;
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    ok = glIsFramebuffer(fbo) && glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE;
    glGenTextures(1, &color);
    glBindTexture(GL_TEXTURE_2D, color);
    fill_texture(17);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 64, 64, 0, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, color, 0);
    ok = ok && glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    GLint obj_type = 0;
    glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                          GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, &obj_type);
    ok = ok && obj_type == GL_TEXTURE;
    glGenRenderbuffers(1, &rb);
    glBindRenderbuffer(GL_RENDERBUFFER, rb);
    glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA4, 64, 64);
    GLint rb_width = 0;
    glGetRenderbufferParameteriv(GL_RENDERBUFFER, GL_RENDERBUFFER_WIDTH, &rb_width);
    ok = ok && glIsRenderbuffer(rb) && rb_width == 64;
    glGenFramebuffers(1, &fbo2);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo2);
    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, rb);
    ok = ok && glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glViewport(0, 0, 64, 64);
    glClearColor(0.25f, 0.5f, 0.75f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    unsigned char probe_px[4] = {0, 0, 0, 0};
    glReadPixels(32, 32, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, probe_px);
    ok = ok && pixel_eq(probe_px, 64, 128, 191, 255);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glDeleteFramebuffers(1, &fbo);
    glDeleteFramebuffers(1, &fbo2);
    glDeleteRenderbuffers(1, &rb);
    glBindTexture(GL_TEXTURE_2D, tex);
    screen_ready(ok);
    stage = 11;
    GLuint vbo = 0;
    glGenBuffers(1, &vbo);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    ok = glIsBuffer(vbo);
    glBufferData(GL_ARRAY_BUFFER, (GLsizeiptr)sizeof quad, quad, GL_STATIC_DRAW);
    glEnableVertexAttribArray(0);
    glEnableVertexAttribArray(1);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 16, (const void *)0);
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 16, (const void *)8);
    GLint enabled = 0;
    glGetVertexAttribiv(0, GL_VERTEX_ATTRIB_ARRAY_ENABLED, &enabled);
    ok = ok && enabled == 1;
    void *ptr = NULL;
    glGetVertexAttribPointerv(1, GL_VERTEX_ATTRIB_ARRAY_POINTER, &ptr);
    ok = ok && (unsigned long)ptr == 8;
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tex);
    glUniform1i(tex_loc, 0);
    draw_final(prog, vbo, tex, color, tint_loc, tex_loc);
    int err11 = glGetError();
    int swap11 = eglSwapBuffers(egld, surface);
    if (!ok || err11 || !swap11) {
        printf("APPGLTEST stage11 ok=%d glerr=%d swap=%d enabled=%d ptr=%lu\n",
               ok, err11, swap11, enabled, (unsigned long)ptr);
        fflush(stdout);
    }
    ok = ok && err11 == GL_NO_ERROR && swap11;
    screen_ready(ok);
    stage = 12;
    ok = test_uniforms() && test_uniforms_extended();
    if (!ok)
        printf("APPGLTEST uniform_failed\n");
    screen_ready(ok);
    printf("APPGLTEST uniform=ok candidate_oom=2\n");
    fflush(stdout);
    stage = 13;
    ok = test_buffers(prog, tex, tint_loc, tex_loc) && test_buffers_more() &&
         test_shared_buffers_advanced(egld, config);
    if (!ok)
        printf("APPGLTEST buffers_failed\n");
    screen_ready(ok);
    printf("APPGLTEST buffers=ok\n");
    fflush(stdout);
    stage = 14;
    ok = test_lifecycle(dpy, root, egld, config, ctx, &surface, win,
                        prog, vbo, tex, color, tint_loc, tex_loc) &&
         test_lifecycle_advanced(egld, config, ctx, surface, win) &&
         test_delayed_lifecycle(egld, config) && test_cross_thread_retirement(egld, config);
    if (!ok)
        printf("APPGLTEST lifecycle_failed\n");
    screen_ready(ok);
    printf("APPGLTEST lifecycle=ok cross_thread=1 split=1\n");
    fflush(stdout);
    stage = 15;
    ok = test_contexts_advanced(egld, config) && test_threads_advanced(egld, config);
    if (!ok)
        printf("APPGLTEST contexts_failed\n");
    screen_ready(ok);
    ok = eglMakeCurrent(egld, surface, surface, ctx);
    screen_ready(ok);
    printf("APPGLTEST contexts=ok exit_flush=1\n");
    fflush(stdout);
    stage = 16;
    ok = test_surfaces_advanced(dpy, root, egld, config) &&
         test_pbuffer_groups_advanced(egld, config) &&
         test_default_framebuffer(egld, config, win) &&
         test_framebuffer_cache(dpy, root, egld, config) &&
         test_swap_validation(dpy, root, egld, config) &&
         test_resource_failures(dpy, root, egld, config) &&
         test_buffer_gc(egld, config) &&
         test_namespace_isolation(egld, config) &&
         test_pbuffer_depth_stencil(egld, config) &&
         test_alloc_recovery(dpy, root, egld, config) &&
         test_object_gc(egld, config) &&
         test_pbuffer_destroy_fail(egld, config) &&
         test_binding_rollback(egld, config);
    if (!ok)
        printf("APPGLTEST surfaces_failed\n");
    screen_ready(ok);
    ok = eglMakeCurrent(egld, surface, surface, ctx);
    screen_ready(ok);
    printf("APPGLTEST surfaces=ok pair_rollback=2\n");
    fflush(stdout);
    /* Refresh the final frame before closing the private renderer. */
    draw_final(prog, vbo, tex, color, tint_loc, tex_loc);
    ok = eglSwapBuffers(egld, surface) && glGetError() == GL_NO_ERROR;
    screen_ready(ok);
    glDeleteBuffers(1, &vbo);
    glDeleteTextures(1, &color);
    glDeleteTextures(1, &tex);
    glDeleteProgram(prog);
    glDeleteShader(vs);
    glDeleteShader(fs);
    stage = 17;
    ok = spawn_hub_clients();
    if (!ok)
        printf("APPGLTEST hub_failed\n");
    screen_ready(ok);
    stage = 18;
    ok = test_reinit_rounds(dpy, egld, surface, ctx);
    if (!ok)
        printf("APPGLTEST reinit_failed\n");
    screen_ready(ok);
    printf("APPGLTEST reinit=ok rounds=2\n");
    fflush(stdout);
    stage = 19;
    egld = eglGetDisplay((EGLNativeDisplayType)dpy);
    ok = egld != EGL_NO_DISPLAY && eglInitialize(egld, &major, &minor) &&
         eglBindAPI(EGL_OPENGL_ES_API);
    config = NULL;
    count = 0;
    ok = ok && eglChooseConfig(egld, cfg_attrs, &config, 1, &count) && count >= 1 && config;
    EGLContext final_ctx = ok ? eglCreateContext(egld, config, EGL_NO_CONTEXT, ctx_attrs) : EGL_NO_CONTEXT;
    EGLSurface final_surface = ok ?
        eglCreateWindowSurface(egld, config, (EGLNativeWindowType)win, NULL) : EGL_NO_SURFACE;
    ok = ok && final_ctx != EGL_NO_CONTEXT && final_surface != EGL_NO_SURFACE &&
         draw_final_scene_fresh(egld, final_ctx, final_surface);
    if (ok) {
        ok = eglDestroySurface(egld, final_surface) && eglDestroyContext(egld, final_ctx) &&
             eglTerminate(egld);
        (void)eglGetError();
    }
    screen_ready(ok);
    printf("APPGLTEST result=ok width=%d height=%d alpha=%d depth=%d\n", sw, sh, cfg_alpha, cfg_depth);
    fflush(stdout);
    /* Keep the diagnostic window mapped until the paired UI has saved
     * its AppGL image, then close promptly so the later Home capture is
     * taken after the original desktop has repainted. */
    for (int i = 0; i < 800 && access("/run/appgl-captured", F_OK); ++i) {
        while (XPending(dpy)) {
            XEvent event;
            XNextEvent(dpy, &event);
        }
        usleep(50000);
    }
    usleep(200000);
    XDestroyWindow(dpy, win);
    XCloseDisplay(dpy);
    return 0;
}
