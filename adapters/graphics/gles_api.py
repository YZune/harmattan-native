"""Generate both ends of the fixed GLES2 call table for PR1.3 Qt and Swipe.

Rust validates the packet and reply sizes. The worker dispatches scalar
and vector calls here unless they need its context or error state.
"""
from pathlib import Path

SCALARS = """
AttachShader uu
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
ActiveTexture BindAttribLocation BindBuffer BufferData BufferSubData CompressedTexImage2D CompressedTexSubImage2D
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
STATE = {'BindTexture': 'pixmap_bind(v0, v1)',
         'CopyTexImage2D': 'pixmap_replace(v0)',
         'LinkProgram': 'forget_locations(v0)', 'DeleteProgram': 'forget_locations(v0)',
         'DisableVertexAttribArray': 'enable_array(v0, 0)',
         'EnableVertexAttribArray': 'enable_array(v0, 1)', 'PixelStorei': 'pixel_store(v0, v1)'}
# These calls finish in the worker before its generated dispatch switch.
WORKER_SCALARS = {'BindFramebuffer', 'BindRenderbuffer', 'BindTexture', 'CheckFramebufferStatus',
                  'FramebufferRenderbuffer', 'FramebufferTexture2D', 'GetError', 'IsBuffer',
                  'IsFramebuffer', 'IsRenderbuffer', 'IsTexture'}


def calls():
    for row in SCALARS.strip().splitlines():
        name, args, *result = row.split()
        yield name, args.strip('-'), result[0] if result else 'v'


def operations():
    names = [name for name, _, _ in calls()] + SPECIAL.split() + list(VECTORS)
    names += [prefix + kind for kind in OBJECTS for prefix in ('Gen', 'Delete')]
    return (['Start', 'Swap', 'Terminate', 'CreateContext', 'DestroyContext',
             'CreateSurface', 'DestroySurface', 'MakeCurrent',
             'ImageCreate', 'ImageDestroy', 'ImageTarget'] + names + ['ProbeStats', 'SetError'])


def rust_ops():
    """Use the same ordinal list for both ABIs. Never cast an unchecked word to an enum."""
    ops = operations()
    variants = ''.join(f'    {name},\n' for name in ops)
    values = ''.join(f'    Op::{name},\n' for name in ops)
    vectors = ''.join(f'    Op::{name} => Some(({width}, {str(name.startswith("Vertex")).lower()})),\n'
                      for name, (_, width) in VECTORS.items())
    return ('#[derive(Clone, Copy, Debug, PartialEq, Eq)]\n#[repr(u32)]\n'
            'pub enum Op {\n' + variants + '}\n'
            'pub const OPS: &[Op] = &[\n' + values + '];\n'
            'fn vector(op: Op) -> Option<(u32, bool)> { match op {\n' + vectors +
            '    _ => None,\n} }\n')


def generate(folder):
    folder = Path(folder)
    ops = operations()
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
        if name in WORKER_SCALARS:
            continue
        dest = 'out->result = ' if result != 'v' else ''
        server.append(f'case OP_{name}: {dest}gl{name}({get}); return 1;\n')
    for kind in OBJECTS:
        forget = (' pixmap_deleted(n, v);' if kind == 'Textures' else
                  ' deleted_buffers(n, v);' if kind == 'Buffers' else '')
        # The worker maps object names and handles all eight operations itself.
        client.append(f'void glGen{kind}(int n, unsigned *v) {{\n    GL_GUARD;\n    receive_ids(OP_Gen{kind}, n, v);\n}}\n'
                      f'void glDelete{kind}(int n, const unsigned *v) {{\n    GL_GUARD;\n    send_ids(OP_Delete{kind}, n, v);{forget}\n}}\n')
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
        server.append(f'case OP_{name}: gl{name}({params}, data); return 1;\n')
    (folder/'gles_client.h').write_text(''.join(client))
    (folder/'gles_dispatch.h').write_text(''.join(server))
