"""Pinned Mesa inputs for the AArch64 Freedreno and softpipe renderers."""
import os
from pathlib import Path
import shutil
import tarfile

from tools.host import cross, host_work
from tools.host.apk import payload
from tools.host.checks import file_sha, require, sha

DRIVERS = {
    'xl/lib/libEGL.so.1': (225144, '39e0202b79430c3153481cc017f98bce2771347760942fbf36c0e7409bbb9911'),
    'xl/lib/libGLESv2.so.2': (66576, '904333869d96e0e4206c0a7f17f163a84208b40281531c7c84a32a3c0389a6b6'),
    'xl/lib/libgbm.so.1': (15504, '243ebcbde8cf50298312bb6592e0c9f08b801b123f6e86e367c575d7f93c280a'),
    'xl/lib/libgallium-25.2.7.so': (12604528, '1645c458930b17bd8903f006a0e84928dbc6333792c1ed219a88f21b447c647d'),
    'xl/lib/dri_gbm.so': (47304, '5b620b8ccf1e99f33f6ff5fff4ed5a8a74e5a1f61b6dd314aafdf89243f509ab'),
}
HEADERS = {
    'GLES2/gl2.h': '80f2c16d6543bc5ed3f9431c21fd4825d29af1dd82beab2edf31e377e6e70995',
    'GLES2/gl2platform.h': 'f5da0747540a50be5f44aad264aae45bdf157a192c40f17487dd9a2f99c71b6c',
    'EGL/egl.h': 'f5f41711f5d7517eb50d63726d786d471a3e84a52b94fd9aca9b6262b629347c',
    'EGL/eglext.h': 'efc117e5cbbf21fa4f2e9dbfb3899eedb3235c0152a2f6d9ca4510b7505e400f',
    'EGL/eglplatform.h': '25b5391655effcf363a38fa00c3154f356a3eab3d35dc067847875513cf1e441',
    'KHR/khrplatform.h': '7b1e01aaa7ad8f6fc34b5c7bdf79ebf5189bb09e2c4d2e79fc5d350623d11e83',
    'gbm.h': '95f3b4a6ee5175c7cc5d47368d4efb100063fe49e5a6f5b19030ac2ceed73b81',
}

RUNTIME = {
    'lib/ld-musl-aarch64.so.1': '652a04bcb0326733f762eca799887bbc9e070df0a0d6668238769f6dfcdc77c2',
    'usr/lib/libdrm.so.2': 'd1e313a701dc97b766ea17f6110125347e03cc1c5cd4a91340420382d30e5d8a',
    'usr/lib/libexpat.so.1': 'da125f8cc6bfee8140352b3ba5b9a72dff9d91f8a88c6d9901a1a5f3aea8b5ad',
    'usr/lib/libgcc_s.so.1': 'fd240181fecbb70409aa70ccb76671a96ac22be540e6398fe66d6800a16b2b18',
    'usr/lib/libstdc++.so.6': 'bafcd4d332533ba4b30d09e8e59fd305818abb633742f68151a1efcdc24be213',
    'usr/lib/libz.so.1': '5f05cb927503c68316a56a1588611cb72b7d05c160b780d92bfa6b8cfccda762',
}


MESA = 'mesa-25.2.7'
SOURCE_SHA256 = 'b40232a642011820211aab5a9cdf754e106b0bce15044bc4496b0ac9615892ad'
# Alpine v3.23 main, aarch64. These build-time headers are separate from
# the runtime package lock and never become an extra input to a base image.
PACKAGES = {
    'expat-dev-2.11.0-r0.apk': 'b3c75deb930ba70c6f125a613aa021b36a999f7dd7167ad7a702f8dfff845525',
    'libdrm-dev-2.4.131-r0.apk': '8a0d96b5bff7a790cb16158657e3b6ff7da3b461a45477128ca52a446e793134',
    'libdrm-2.4.131-r0.apk': '74f98a36698cbeaa3220b92c37ebbe0d7df5295ae6a47fd53bda02bcc9dfb41d',
    'libexpat-2.11.0-r0.apk': '9fedb90b0b9c206b0263fe3faa53860d02f2089d2edf5511406e281344d6780d',
    'libgcc-15.2.0-r2.apk': 'eaaafda78fde1c904e1741680ddea91649f051e29a343152c8a4327605704b0f',
    'libpciaccess-dev-0.18.1-r1.apk': 'bc7c016f9c5eff855d0e2b9c185f55ae288f30fcb948857a91e2b0d0c85c3bf7',
    'libpciaccess-0.18.1-r1.apk': '1272723b4ce086956b9e46a771440a372e722a9b2571a82fd82506c471afd595',
    'libstdc++-dev-15.2.0-r2.apk': '51f73e3d0f1d05ae22b634e8196750b82fd9956e0304ba58ab2d151cfedb419a',
    'libstdc++-15.2.0-r2.apk': '10d72e25f6fcc0f3d9fdd801c9bdaed81d6e836aa2b65b63f25d2d97f860a7d1',
    'linux-headers-6.16.12-r0.apk': '955f0df4b10c2bbeda03ba366bf4aef7d5113d35a943e355dc89e006d28b0d66',
    'musl-dev-1.2.5-r24.apk': '8e3a2e5b78069ebd1307cb092972de2f95deb0b21b866a788d1ac7d6972db43e',
    'musl-1.2.5-r24.apk': 'd7043c549029c98d438e9bc94213b006e5c88540eb58d1f5b0f0d1d56dbf9c98',
    'zlib-dev-1.4-r0.apk': '0a3a7a4f23f1bc853d8aad7ab892e73b9b81f103fa74b53d427966db729ff399',
    'zlib-1.4-r0.apk': 'c9bc3c75104ffba5785277b38eb83bf90ea83539e3bb26c617864fb78dcb4462',
}

OPTIONS = """
-Dplatforms=[] -Dgallium-drivers=freedreno -Dfreedreno-kmds=msm -Dvulkan-drivers=[]
-Dllvm=disabled -Degl=enabled -Dgbm=enabled -Dgles1=disabled -Dgles2=enabled -Dglx=disabled
-Dopengl=false -Dglvnd=disabled -Dlibunwind=disabled -Dzstd=disabled -Dvideo-codecs=[]
-Dbuildtype=release -Doptimization=s -Dstrip=true -Dbuild-tests=false -Dshader-cache=disabled
""".split()


def prepare(inputs, out, llvm):
    source = inputs/(MESA+'.tar.xz')
    require(file_sha(source) == SOURCE_SHA256, 'wrong Mesa source archive')
    sysroot = out/'sysroot'
    sysroot.mkdir()
    for name, digest in PACKAGES.items():
        with payload(inputs/name, {'sha256': digest}) as archive:
            for entry in archive:
                if (entry.name.startswith(('lib/', 'usr/include/', 'usr/lib/', 'usr/share/pkgconfig/'))
                        and not (entry.issym() and entry.linkname.startswith('/'))):
                    archive.extract(entry, sysroot, filter='data')
    with tarfile.open(source, 'r:xz') as archive:
        archive.extractall(out, filter='data')
    # The GBM window is linear and read back by a CPU, unlike ordinary
    # display scanout. Request the driver's coherent mapping when supported.
    # fd_bo_new already removes this bit on kernels without that capability.
    resource_file = out/MESA/'src/gallium/drivers/freedreno/freedreno_resource.c'
    source_text = resource_file.read_text()
    marker = 'COND(prsc->bind & PIPE_BIND_SHARED, FD_BO_SHARED) |'
    require(source_text.count(marker) == 1, 'unexpected Freedreno allocator')
    policy = ('COND(!rsc->layout.tile_mode && (prsc->bind & PIPE_BIND_LINEAR) &&\n'
              '           (prsc->bind & PIPE_BIND_RENDER_TARGET), FD_BO_CACHED_COHERENT) |\n      ')
    resource_file.write_text(source_text.replace(marker, policy+marker))
    lib = sysroot/'usr/lib'
    tools = llvm/'bin'
    cross.check_tools(tools)
    runtime = out/'compiler-rt'
    cross.install_runtime(inputs, runtime)
    for base, kinds in [('crtbegin', ('', 'S', 'T')), ('crtend', ('', 'S'))]:
        obj = runtime/('clang_rt.'+base+'-aarch64.o')
        require(obj.is_file(), 'missing compiler-rt '+base)
        for suffix in kinds:
            (lib/(base+suffix+'.o')).symlink_to(obj)
    (lib/'libgcc.a').symlink_to(runtime/cross.BUILTINS)
    (lib/'libgcc_s.so').symlink_to('libgcc_s.so.1')
    pkg = shutil.which('pkg-config')
    require(pkg, 'missing pkg-config')
    require(all(not set(str(value)) & set("'\\\n\r") for value in (out, tools, pkg)),
            'Meson paths must be representable as single-quoted strings')
    inc = sysroot/'usr/include/c++/15.2.0'
    args = ['--target=aarch64-linux-musl', '--sysroot='+str(sysroot), '-B'+str(lib),
            '-fuse-ld=lld', '-Qunused-arguments']
    cxx = [*args, '-isystem', str(inc), '-isystem', str(inc/'aarch64-alpine-linux-musl')]
    cflags = ['-ffile-prefix-map='+str(out)+'=.', '-fno-ident']
    ldflags = ['-Wl,--build-id=none,-z,max-page-size=4096']
    (out/'cross.ini').write_text(f"""[binaries]
c = {[str(tools/'clang'), *args]}
cpp = {[str(tools/'clang++'), *cxx]}
ar = '{tools}/llvm-ar'
# Meson adds these on Darwin. Make Linux install the same ELF symbol tables.
strip = {[str(tools/'llvm-strip'), '-S', '-x']}
pkg-config = '{pkg}'
[properties]
sys_root = '{sysroot}'
pkg_config_libdir = ['{lib}/pkgconfig']
needs_exe_wrapper = true
[host_machine]
system = 'linux'
cpu_family = 'aarch64'
cpu = 'aarch64'
endian = 'little'
[built-in options]
c_args = {cflags}
cpp_args = {cflags}
c_link_args = {ldflags}
cpp_link_args = {ldflags}
""")


def compile_driver(out, jobs, *, software=False):
    options = OPTIONS
    if software:
        options = ['-Dgallium-drivers=softpipe' if s.startswith('-Dgallium-drivers=') else s
                   for s in OPTIONS if not s.startswith('-Dfreedreno-kmds=')]
        require(options.count('-Dgallium-drivers=softpipe') == 1, 'wrong Mesa configuration')
    require(jobs > 0, 'expected a positive Mesa job count')
    env = os.environ.copy()
    env.update(host_work.environment(out))
    # The IR3 ISA generator emits fields from a Python set. Fix its order
    # before Meson, Ninja and the generator start.
    env['PYTHONHASHSEED'] = '0'
    for key in ('PKG_CONFIG_PATH', 'PKG_CONFIG_LIBDIR', 'PKG_CONFIG_SYSROOT_DIR', 'DESTDIR'):
        env.pop(key, None)
    for cmd in (['meson', 'setup', 'build', MESA, '--cross-file', 'cross.ini', '--prefix=/usr',
                 '--libdir=lib', '--wrap-mode=nodownload', *options],
                ['ninja', '-C', 'build', '-j', str(jobs)],
                ['meson', 'install', '--no-rebuild', '-C', 'build', '--destdir', str(out/'install')]):
        host_work.checked(cmd, cwd=out, env=env)


def read_freedreno(prefix):
    """Check the complete driver set before linking a hardware worker."""
    return read_driver_set(prefix, DRIVERS)


def read_driver_set(prefix, drivers):
    require(drivers.keys() == DRIVERS.keys(), 'incomplete Freedreno driver set')
    result = {}
    for key, (size, digest) in drivers.items():
        base = Path(key).name
        name = 'lib/'+('gbm/' if base == 'dri_gbm.so' else '')+base
        data = (prefix/name).read_bytes()
        require(len(data) == size and sha(data) == digest, 'wrong Adreno library '+base)
        result[name] = data
    for name, digest in HEADERS.items():
        data = (prefix/'include'/name).read_bytes()
        require(sha(data) == digest, 'wrong graphics header '+name)
        result['include/'+name] = data
    return result
