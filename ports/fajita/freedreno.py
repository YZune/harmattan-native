#!/usr/bin/env python3
"""Offline, out-of-tree, ARM64 Freedreno build for the private GLES worker."""
import argparse
import os
from pathlib import Path
import shutil
import tarfile

import compositor
import cross
from shared import host_resources, host_work
from image import file_sha, require
from packages import payload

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--keep-work', action='store_true', help='retain compiler work trees for inspection')
    parser.add_argument('--llvm', required=True, type=Path, help='upstream LLVM 22.1.8 root containing bin/')
    parser.add_argument('-j', type=int, help='default based on CPU and available RAM')
    args = parser.parse_args()
    host_resources.check_space(args.out, 1)
    if args.j is None:
        args.j = host_resources.detect().jobs()
    os.umask(0o077)
    with host_work.compiler_tree(args.out, 'mesa', keep=args.keep_work) as target:
        build(args, target.resolve())
    print('Verified Mesa prefix', args.out/'install/usr')


def build(args, out):
    require(args.j > 0 and not out.exists(), 'choose a new output directory and a positive job count')
    out.mkdir(parents=True)
    prepare(args.inputs, out, args.llvm.resolve())
    env = os.environ.copy()
    env.update(host_work.environment(out))
    # The IR3 ISA generator emits fields from a Python set. Fix its order
    # before Meson, Ninja and the generator start.
    env['PYTHONHASHSEED'] = '0'
    for key in ('PKG_CONFIG_PATH', 'PKG_CONFIG_LIBDIR', 'PKG_CONFIG_SYSROOT_DIR', 'DESTDIR'):
        env.pop(key, None)
    for cmd in (['meson', 'setup', 'build', MESA, '--cross-file', 'cross.ini', '--prefix=/usr',
                 '--libdir=lib', '--wrap-mode=nodownload', *OPTIONS],
                ['ninja', '-C', 'build', '-j', str(args.j)],
                ['meson', 'install', '--no-rebuild', '-C', 'build', '--destdir', str(out/'install')]):
        host_work.checked(cmd, cwd=out, env=env)
    prefix = out/'install/usr'
    for name, (size, digest) in compositor.DRIVERS.items():
        base = Path(name).name
        library = prefix/'lib'/('gbm' if base == 'dri_gbm.so' else '')/base
        require(library.stat().st_size == size and file_sha(library) == digest,
                'unexpected build output '+base)
    for name, digest in compositor.HEADERS.items():
        require(file_sha(prefix/'include'/name) == digest, 'unexpected header '+name)


if __name__ == '__main__':
    main()
