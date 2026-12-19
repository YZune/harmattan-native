"""Generate both ends of the fixed GLES2 call table for PR1.3 Qt and Swipe.

Only the value-only calls are mechanical. All pointer-bearing API entry
points are handwritten or carry a single array with a checked element count.
"""
from pathlib import Path

SCALARS = """
ActiveTexture u
AttachShader uu
BindBuffer uu
BindFramebuffer uu
BindRenderbuffer uu
BindTexture uu
BlendColor ffff
BlendFunc uu
BlendFuncSeparate uuuu
BlendEquation u
BlendEquationSeparate uu
CheckFramebufferStatus u u
Clear u
ClearColor ffff
ClearDepthf f
ClearStencil i
ColorMask bbbb
CompileShader u
CopyTexImage2D uiuiiiii
CopyTexSubImage2D uiiiiiii
CreateProgram - u
CreateShader u u
DeleteProgram u
DeleteShader u
DepthFunc u
DepthMask b
DetachShader uu
Disable u
DisableVertexAttribArray u
Enable u
EnableVertexAttribArray u
Finish -
Flush -
FramebufferRenderbuffer uuuu
FramebufferTexture2D uuuui
GenerateMipmap u
GetError - u
Hint uu
IsEnabled u b
IsTexture u b
LinkProgram u
PixelStorei ui
RenderbufferStorage uuii
Scissor iiii
StencilFunc uiu
StencilMask u
StencilOp uuu
StencilOpSeparate uuuu
TexParameterf uuf
TexParameteri uui
Uniform1f if
Uniform1i ii
Uniform2f iff
Uniform3f ifff
Uniform4f iffff
UseProgram u
Viewport iiii
CullFace u
FrontFace u
DepthRangef ff
LineWidth f
PolygonOffset ff
SampleCoverage fb
StencilFuncSeparate uuiu
StencilMaskSeparate uu
ValidateProgram u
ReleaseShaderCompiler -
Uniform2i iii
Uniform3i iiii
Uniform4i iiiii
VertexAttrib1f uf
VertexAttrib2f uff
VertexAttrib3f ufff
VertexAttrib4f uffff
IsBuffer u b
IsFramebuffer u b
IsProgram u b
IsRenderbuffer u b
IsShader u b
"""

# Non-scalar operations have independent validation in the renderer.
SPECIAL = """
BindAttribLocation BufferData BufferSubData CompressedTexImage2D CompressedTexSubImage2D
DrawArrays DrawElements GetActiveAttrib GetActiveUniform GetAttachedShaders
GetAttribLocation GetBooleanv GetBufferParameteriv GetFloatv
GetFramebufferAttachmentParameteriv GetIntegerv GetProgramInfoLog GetProgramiv
GetRenderbufferParameteriv GetShaderInfoLog GetShaderPrecisionFormat GetShaderSource
GetShaderiv GetString GetTexParameterfv GetTexParameteriv GetUniformLocation
GetUniformfv GetUniformiv GetVertexAttribfv GetVertexAttribiv GetVertexAttribPointerv
ReadPixels ShaderBinary ShaderSource TexImage2D TexParameterfv TexParameteriv
TexSubImage2D VertexAttribPointer
"""
OBJECTS = ('Textures', 'Framebuffers', 'Renderbuffers', 'Buffers')
VECTORS = {f'Uniform{i}fv': ('float', i) for i in range(1, 5)}
VECTORS.update({f'VertexAttrib{i}fv': ('float', i) for i in range(1, 5)})
VECTORS.update({f'UniformMatrix{i}fv': ('float', i*i) for i in range(2, 5)})
for i in (2, 3, 4):
    VECTORS[f'Uniform{i}iv'] = ('int', i)
VECTORS['Uniform1iv'] = ('int', 1)
TYPES = {'u': 'unsigned', 'i': 'int', 'b': 'unsigned char', 'f': 'float', 'v': 'void'}
STATE = {'ActiveTexture': 'pixmap_unit(v0)', 'BindTexture': 'pixmap_bind(v0, v1)',
         'CopyTexImage2D': 'pixmap_replace(v0)',
         'LinkProgram': 'forget_locations(v0)', 'DeleteProgram': 'forget_locations(v0)',
         'BindBuffer': 'remember_buffer(v0, v1)', 'DisableVertexAttribArray': 'enable_array(v0, 0)',
         'EnableVertexAttribArray': 'enable_array(v0, 1)', 'PixelStorei': 'pixel_store(v0, v1)'}


def calls():
    for row in SCALARS.strip().splitlines():
        name, args, *result = row.split()
        yield name, args.strip('-'), result[0] if result else 'v'


def generate(folder):
    folder = Path(folder)
    names = [name for name, _, _ in calls()] + SPECIAL.split() + list(VECTORS)
    names += [prefix + kind for kind in OBJECTS for prefix in ('Gen', 'Delete')]
    ops = (['Start', 'Swap', 'Terminate', 'CreateContext', 'DestroyContext',
        'CreateSurface', 'DestroySurface', 'MakeCurrent',
        'ImageCreate', 'ImageDestroy', 'ImageTarget'] + names + ['ProbeStats'])
    (folder/'gles_ops.h').write_text('enum gles_op {\n'+''.join(f'    OP_{n},\n' for n in ops)+'};\n')
    client, server = [], []
    for name, args, result in calls():
        params = ', '.join(f'{TYPES[t]} v{i}' for i, t in enumerate(args)) or 'void'
        put = ''.join(f'    p->arg[{i}] = '+(f'gl_word(v{i})' if t == 'f' else f'v{i}')+';\n'
                      for i, t in enumerate(args))
        get = ', '.join(f'gl_real(a[{i}])' if t == 'f' else f'a[{i}]' for i, t in enumerate(args))
        client.append(f'{TYPES[result]} gl{name}({params}) {{\n    GL_GUARD;\n')
        if name == 'Enable':
            client.append('    if (v0 == GL_TEXTURE_2D) return;\n')
        if name == 'BindFramebuffer':
            client.append('    v0 = framebuffer_target(v0, __builtin_return_address(0));\n')
        if name in STATE:
            client.append(f'    {STATE[name]};\n')
        var = 'struct gl_packet *p = ' if args else ''
        client.append(f'    {var}record(OP_{name}, 0);\n'+put)
        if result != 'v':
            client.append('    return submit();\n')
        elif name in ('Finish', 'Flush'):
            client.append('    submit();\n')
        client.append('}\n')
        dest = 'channel->result = ' if result != 'v' else ''
        server.append(f'case OP_{name}: {dest}gl{name}({get}); return 1;\n')
    for kind in OBJECTS:
        forget = (' pixmap_deleted(n, v);' if kind == 'Textures' else
                  ' deleted_buffers(n, v);' if kind == 'Buffers' else '')
        after = ' forget_buffers(a[0], (const unsigned *)data);' if kind == 'Buffers' else ''
        client.append(f'void glGen{kind}(int n, unsigned *v) {{\n    GL_GUARD;\n    receive_ids(OP_Gen{kind}, n, v);\n}}\n'
                      f'void glDelete{kind}(int n, const unsigned *v) {{\n    GL_GUARD;\n    send_ids(OP_Delete{kind}, n, v);{forget}\n}}\n')
        server.append(f'case OP_Gen{kind}:\n'
                      '    if (a[0] > GL_VECTOR) return 0;\n'
                      f'    glGen{kind}(a[0], (unsigned *)channel->reply);\n'
                      '    channel->length = a[0]*4; return 1;\n'
                      f'case OP_Delete{kind}:\n'
                      '    if (a[0] > GL_VECTOR || bytes != 4*a[0]) return 0;\n'
                      f'    glDelete{kind}(a[0], data);{after} return 1;\n')
    for name, (ctype, count) in VECTORS.items():
        vertex, matrix = name.startswith('Vertex'), name.startswith('UniformMatrix')
        pos = 'unsigned loc' if vertex else 'int loc, int n'
        flag = ', unsigned char transpose' if matrix else ''
        client.append(f'void gl{name}({pos}{flag}, const {ctype} *v) {{\n'
                      f'    GL_GUARD;\n'
                      f'    send_vector(OP_{name}, loc, {"1" if vertex else "n"}, {count}, '
                      f'{"transpose" if matrix else "0"}, v);\n}}\n')
        params = 'a[0]' if vertex else 'a[0], a[1]'
        if matrix:
            params += ', a[2]'
        server.append(f'case OP_{name}:\n'
                      f'    if ({"a[1] != 1" if vertex else "a[1] > GL_VECTOR"} || '
                      f'bytes != {4*count} * a[1]) return 0;\n'
                      f'    gl{name}({params}, data); return 1;\n')
    (folder/'gles_client.h').write_text(''.join(client))
    (folder/'gles_dispatch.h').write_text(''.join(server))
