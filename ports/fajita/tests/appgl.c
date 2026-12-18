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

static int pixel_near(const unsigned char p[4], int r, int g, int b, int a) {
    return abs((int)p[0]-r) <= 2 && abs((int)p[1]-g) <= 2 &&
           abs((int)p[2]-b) <= 2 && abs((int)p[3]-a) <= 2;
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
    ok = ok && read_rgba(16, 32, px) && pixel_near(px, 255, 0, 0, 255);
    ok = ok && read_rgba(48, 32, px) && pixel_near(px, 0, 0, 0, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    static const GLubyte right_offset[8] = {0, 0, 0, 0, 12, 13, 14, 15};
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, 8, right_offset, GL_STATIC_DRAW);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)4);
    ok = ok && read_rgba(48, 32, px) && pixel_near(px, 0, 255, 0, 255);
    ok = ok && read_rgba(16, 32, px) && pixel_near(px, 0, 0, 0, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    GLuint vbo = 0;
    glGenBuffers(1, &vbo);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof pos, pos, GL_STATIC_DRAW);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 8, (const void *)0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glVertexAttribPointer(1, 3, GL_FLOAT, GL_FALSE, 12, col);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)4);
    ok = ok && read_rgba(48, 32, px) && pixel_near(px, 0, 255, 0, 255);
    ok = ok && read_rgba(16, 32, px) && pixel_near(px, 0, 0, 0, 255);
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
    ok = ok && read_rgba(16, 32, px) && pixel_near(px, 255, 0, 0, 255);
    ok = ok && read_rgba(48, 32, px) && pixel_near(px, 0, 0, 0, 255);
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
    ok = ok && read_rgba(16, 32, px) && pixel_near(px, 255, 0, 0, 255);
    ok = ok && read_rgba(48, 32, px) && pixel_near(px, 0, 0, 0, 255);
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
    ok = ok && read_rgba(48, 32, px) && pixel_near(px, 0, 255, 0, 255);
    glBufferSubData(GL_ELEMENT_ARRAY_BUFFER, 4, 4, left_idx);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawElements(GL_TRIANGLE_STRIP, 4, GL_UNSIGNED_BYTE, (const void *)4);
    ok = ok && read_rgba(16, 32, px) && pixel_near(px, 255, 0, 0, 255);
    ok = ok && read_rgba(48, 32, px) && pixel_near(px, 0, 0, 0, 255);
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
    ok = ok && read_rgba(16, 16, px) && pixel_near(px, 255, 0, 0, 255);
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
    ok = ok && read_rgba(16, 16, px) && pixel_near(px, 0, 255, 0, 255);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glUseProgram(prog);
    glUniform4f(color_loc, 0.0f, 0.0f, 1.0f, 1.0f);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, (const void *)0);
    glEnableVertexAttribArray(0);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glDisableVertexAttribArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glUseProgram(0);
    ok = ok && read_rgba(16, 16, px) && pixel_near(px, 0, 0, 255, 255);
    ok = ok && glGetError() == GL_NO_ERROR;
    /* A binding in the shared context did not alter A's state. */
    ok = ok && eglMakeCurrent(d, pa, pa, a);
    glGetFloatv(GL_COLOR_CLEAR_VALUE, cc);
    ok = ok && nearf(cc[0], 1.0f) && nearf(cc[1], 0.0f);
    glGetIntegerv(GL_CURRENT_PROGRAM, &iv);
    ok = ok && iv == 0;
    ok = ok && read_rgba(16, 16, px) && pixel_near(px, 255, 0, 0, 255);
    /* Independent context cannot see A's objects and keeps its own state. */
    ok = ok && eglMakeCurrent(d, pb, pb, b);
    ok = ok && !glIsProgram(prog) && !glIsBuffer(vbo) && !glIsTexture(tex);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(16, 16, px) && pixel_near(px, 0, 0, 255, 255);
    ok = ok && eglMakeCurrent(d, pa, pa, a);
    ok = ok && read_rgba(16, 16, px) && pixel_near(px, 255, 0, 0, 255);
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
    ok = ok && read_rgba(16, 16, px) && pixel_near(px, 255, 0, 0, 255);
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
    ok = ok && read_rgba(63, 63, px) && pixel_near(px, 255, 0, 0, 255);
    ok = ok && read_rgba(0, 0, px) && pixel_near(px, 255, 0, 0, 255);
    ok = ok && eglMakeCurrent(d, p2, p2, ctx);
    glViewport(0, 0, 128, 128);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    static unsigned char whole[37*23*4];
    memset(whole, 0, sizeof whole);
    glReadPixels(0, 0, 37, 23, GL_RGBA, GL_UNSIGNED_BYTE, whole);
    int all_green = 1;
    for (int i = 0; i < 37*23; ++i)
        all_green = all_green && pixel_near(whole + i*4, 0, 255, 0, 255);
    ok = ok && all_green;
    ok = ok && read_rgba(36, 22, px) && pixel_near(px, 0, 255, 0, 255);
    /* Separate draw and read surfaces select their own framebuffers. */
    ok = ok && eglMakeCurrent(d, p1, p2, ctx);
    ok = ok && read_rgba(10, 10, px) && pixel_near(px, 0, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, p2, p1, ctx);
    ok = ok && read_rgba(50, 50, px) && pixel_near(px, 255, 0, 0, 255);
    /* Alternating window surfaces retain their own content across swaps. */
    ok = ok && eglMakeCurrent(d, sa, sa, ctx);
    glViewport(0, 0, W, H);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(400, 200, px) && pixel_near(px, 0, 0, 255, 255);
    ok = ok && eglSwapBuffers(d, sa);
    ok = ok && eglMakeCurrent(d, sb, sb, ctx);
    glViewport(0, 0, W, H);
    glClearColor(0.0f, 1.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglSwapBuffers(d, sb);
    ok = ok && eglMakeCurrent(d, sa, sa, ctx);
    ok = ok && read_rgba(400, 200, px) && pixel_near(px, 0, 0, 255, 255);
    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && eglSwapBuffers(d, sa);
    ok = ok && eglMakeCurrent(d, sb, sb, ctx);
    ok = ok && read_rgba(400, 200, px) && pixel_near(px, 0, 255, 0, 255);
    /* Window and pbuffer draw/read surfaces stay independent. */
    ok = ok && eglMakeCurrent(d, sa, p2, ctx);
    ok = ok && read_rgba(10, 10, px) && pixel_near(px, 0, 255, 0, 255);
    ok = ok && eglMakeCurrent(d, p2, sa, ctx);
    ok = ok && read_rgba(400, 200, px) && pixel_near(px, 255, 0, 0, 255);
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
             pixel_near(px, (round & 1) ? 255 : 0, (round & 1) ? 0 : 255, 0, 255);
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
    /* Destroying the current surface releases the current context binding. */
    EGLSurface current_pb = make_pbuffer(d, config, 16, 16);
    ok = ok && current_pb != EGL_NO_SURFACE &&
         eglMakeCurrent(d, current_pb, current_pb, base_ctx);
    ok = ok && eglDestroySurface(d, current_pb);
    ok = ok && eglGetCurrentContext() == EGL_NO_CONTEXT &&
         eglGetCurrentSurface(EGL_DRAW) == EGL_NO_SURFACE;
    ok = ok && !eglMakeCurrent(d, current_pb, current_pb, base_ctx);
    (void)eglGetError();
    /* The original surface and context remain usable after all of this. */
    ok = ok && eglMakeCurrent(d, base_surf, base_surf, base_ctx);
    glViewport(0, 0, W, H);
    glClearColor(0.1f, 0.2f, 0.3f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    ok = ok && read_rgba(10, 10, px) &&
         pixel_near(px, 26, 51, 77, 255) && glGetError() == GL_NO_ERROR;
    return ok;
}

static int test_reinit_rounds(Display *dpy, EGLDisplay old_display, EGLSurface old_surface,
                              EGLContext old_context) {
    int ok = 1;
    eglMakeCurrent(old_display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    EGLint q = 0;
    ok = ok && eglDestroySurface(old_display, old_surface) &&
         eglDestroyContext(old_display, old_context);
    ok = ok && !eglQuerySurface(old_display, old_surface, EGL_WIDTH, &q) &&
         !eglQueryContext(old_display, old_context, EGL_CONFIG_ID, &q) &&
         !eglSwapBuffers(old_display, old_surface) &&
         !eglMakeCurrent(old_display, old_surface, old_surface, old_context);
    (void)eglGetError();
    ok = ok && eglTerminate(old_display);
    unsigned char px[4];
    GLint cached_old_loc = -1;
    for (int round = 0; round < 2; ++round) {
        EGLDisplay d = eglGetDisplay((EGLNativeDisplayType)dpy);
        EGLint major = 0, minor = 0;
        ok = ok && d != EGL_NO_DISPLAY && eglInitialize(d, &major, &minor) &&
             eglBindAPI(EGL_OPENGL_ES_API);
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
        GLfloat cc[4] = {-1, -1, -1, -1};
        glGetFloatv(GL_COLOR_CLEAR_VALUE, cc);
        ok = ok && nearf(cc[0], 0) && nearf(cc[1], 0) && nearf(cc[2], 0) && nearf(cc[3], 0);
        GLint iv = -1;
        glGetIntegerv(GL_CURRENT_PROGRAM, &iv);
        ok = ok && iv == 0;
        glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &iv);
        ok = ok && iv == 0;
        glGetIntegerv(GL_ELEMENT_ARRAY_BUFFER_BINDING, &iv);
        ok = ok && iv == 0;
        glGetIntegerv(GL_PACK_ALIGNMENT, &iv);
        ok = ok && iv == 4;
        glGetIntegerv(GL_UNPACK_ALIGNMENT, &iv);
        ok = ok && iv == 4;
        glGetVertexAttribiv(0, GL_VERTEX_ATTRIB_ARRAY_ENABLED, &iv);
        ok = ok && iv == 0;
        /* A cached location from the previous worker must not survive. */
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
        ok = ok && read_rgba(5, 5, px) && pixel_near(px, 64, 128, 191, 255);
        glPixelStorei(GL_PACK_ALIGNMENT, 1);
        glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
        ok = ok && glGetError() == GL_NO_ERROR;
        ok = ok && eglReleaseThread() && eglGetCurrentContext() == EGL_NO_CONTEXT;
        ok = ok && eglMakeCurrent(d, pb, pb, c) &&
             eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        ok = ok && eglDestroySurface(d, pb) && eglDestroyContext(d, c);
        ok = ok && !eglQuerySurface(d, pb, EGL_WIDTH, &q) &&
             !eglQueryContext(d, c, EGL_CONFIG_ID, &q) &&
             !eglMakeCurrent(d, pb, pb, c);
        (void)eglGetError();
        ok = ok && eglTerminate(d);
        ok = ok && !eglMakeCurrent(d, pb, pb, c) &&
             !eglQueryContext(d, c, EGL_CONFIG_ID, &q);
        (void)eglGetError();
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
        ok = pixel_near(px, 51, 102, 153, 255) && eglSwapBuffers(d, surf);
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
    ok = ok && probe_px[0] > 60 && probe_px[0] < 68 && probe_px[1] > 125 && probe_px[1] < 131 &&
         probe_px[2] > 188 && probe_px[2] < 194 && probe_px[3] == 255;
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
    printf("APPGLTEST uniform=ok\n");
    fflush(stdout);
    stage = 13;
    ok = test_buffers(prog, tex, tint_loc, tex_loc) && test_buffers_more();
    if (!ok)
        printf("APPGLTEST buffers_failed\n");
    screen_ready(ok);
    printf("APPGLTEST buffers=ok\n");
    fflush(stdout);
    stage = 14;
    ok = test_lifecycle(dpy, root, egld, config, ctx, &surface, win,
                        prog, vbo, tex, color, tint_loc, tex_loc) &&
         test_lifecycle_advanced(egld, config, ctx, surface, win);
    if (!ok)
        printf("APPGLTEST lifecycle_failed\n");
    screen_ready(ok);
    printf("APPGLTEST lifecycle=ok\n");
    fflush(stdout);
    stage = 15;
    ok = test_contexts_advanced(egld, config);
    if (!ok)
        printf("APPGLTEST contexts_failed\n");
    screen_ready(ok);
    ok = eglMakeCurrent(egld, surface, surface, ctx);
    screen_ready(ok);
    printf("APPGLTEST contexts=ok\n");
    fflush(stdout);
    stage = 16;
    ok = test_surfaces_advanced(dpy, root, egld, config);
    if (!ok)
        printf("APPGLTEST surfaces_failed\n");
    screen_ready(ok);
    ok = eglMakeCurrent(egld, surface, surface, ctx);
    screen_ready(ok);
    printf("APPGLTEST surfaces=ok\n");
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
    for (int i = 0; i < 200; ++i) {
        while (XPending(dpy)) {
            XEvent event;
            XNextEvent(dpy, &event);
        }
        usleep(100000);
    }
    XDestroyWindow(dpy, win);
    XCloseDisplay(dpy);
    return 0;
}
