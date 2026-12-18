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

static int ok;

int main(void) {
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
    static const GLfloat quad[] = {
        -1.0f, -1.0f, 0.0f, 1.0f,
         1.0f, -1.0f, 1.0f, 1.0f,
        -1.0f,  1.0f, 0.0f, 0.0f,
         1.0f,  1.0f, 1.0f, 0.0f,
    };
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
    glDeleteBuffers(1, &vbo);
    glDeleteTextures(1, &color);
    glDeleteTextures(1, &tex);
    glDeleteProgram(prog);
    glDeleteShader(vs);
    glDeleteShader(fs);
    printf("APPGLTEST result=ok width=%d height=%d alpha=%d depth=%d\n", sw, sh, cfg_alpha, cfg_depth);
    fflush(stdout);
    for (int i = 0; i < 200; ++i) {
        while (XPending(dpy)) {
            XEvent event;
            XNextEvent(dpy, &event);
        }
        usleep(100000);
    }
    eglMakeCurrent(egld, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroySurface(egld, surface);
    eglDestroyContext(egld, ctx);
    eglTerminate(egld);
    XDestroyWindow(dpy, win);
    XCloseDisplay(dpy);
    return 0;
}
