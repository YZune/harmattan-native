"""Upstream LLVM tools and the AArch64 Linux compiler runtime used by the port."""
import os
from pathlib import Path
import subprocess
import tarfile

from image import file_sha, sha, require
import packages

VERSION = '22.1.8'
REVISION = 'ca7933e47d3a3451d81e72ac174dcb5aa28b59d1'
CLANG = f'clang version {VERSION} (https://github.com/llvm/llvm-project {REVISION})'
TOOLS = ('clang', 'clang++', 'ld.lld', 'llvm-ar', 'llvm-nm', 'llvm-objcopy', 'llvm-objdump',
         'llvm-readelf', 'llvm-strip')
MUSL = 'musl-1.2.5.tar.gz'
MUSL_SHA = 'a9a118bbe84d8764da0ea0d28b3ab3fae8477fc7e4085d90102b8596fc7c75e4'
HEADER = 'musl-1.2.5/include/elf.h'
ELF_SHA = 'ebfb1791bae850a20dbd4ede3908365d63a38c3677f89397d36ea5a706ec6f4a'
RUNTIME = 'compiler-rt-21.1.2-r0.apk'
RUNTIME_SHA = 'c8dc9a9e98a23a30f4b5c89f44b7978e1d45db637742824304e0031aca12b200'
RUNTIME_PATH = 'usr/lib/llvm21/lib/clang/21/lib/aarch64-alpine-linux-musl/'
BUILTINS = 'libclang_rt.builtins-aarch64.a'
OBJECTS = {
    'clang_rt.crtbegin-aarch64.o': 'aebe29c4930d9611e3095e544c3d55a604bd1bb60586ad14161412f3015b4018',
    'clang_rt.crtend-aarch64.o': '9790785bbe416204815e82866f0902bcaa928aef7320f05b25e5aef043b370fa',
    BUILTINS: '2c8932cc610fcfb5ac3d95cd86ec8d58f0edd9db19c79a1243bd6ff0e10fdf8b',
}


# The retail ARM32 QtGui has two hidden local __exidx symbols at indices 3
# and 4. LLD checks sh_info even on DSOs. Correct just this field in the
# private link input for the exact retail file. Never write it to the image.
QTGUI_SHA = 'b5d9900f445eccb8d008b49fd0fa7b057f6ea7a8069ebdec5fe515e7bc27d49b'
QTGUI_SH_INFO = 0x9c730c


def qtgui_link_input(data):
    pos = QTGUI_SH_INFO
    require(sha(data) == QTGUI_SHA and data[pos:pos+4] == (3).to_bytes(4, 'little'),
            'unexpected QtGui link input')
    return data[:pos] + (5).to_bytes(4, 'little') + data[pos+4:]


def match_compiler(output):
    return bool(output and output.splitlines()[0] == CLANG)


def check_tools(tools):
    for name in TOOLS:
        require((tools/name).is_file() and os.access(tools/name, os.X_OK), 'missing LLVM tool '+name)
    require(match_compiler(subprocess.check_output([tools/'clang', '--version'], text=True)),
            'expected upstream LLVM '+VERSION)
    require(subprocess.check_output([tools/'ld.lld', '--version'], text=True).startswith('LLD '+VERSION+' '),
            'expected upstream LLD '+VERSION)


def host_elf(inputs):
    """Darwin host utilities only. Keep the host and target include paths separate."""
    path = inputs/MUSL
    require(file_sha(path) == MUSL_SHA, 'wrong musl source archive')
    with tarfile.open(path, 'r:gz') as archive:
        member = archive.getmember(HEADER)
        require(member.isfile(), 'expected regular elf.h')
        data = archive.extractfile(member).read()
    require(sha(data) == ELF_SHA, 'wrong musl elf.h')
    return data


def host_flags(system, headers, openssl):
    if system == 'Linux':
        # A native arm64 host can otherwise leak its glibc into Kconfig's
        # target userspace link probe. The kernel has no guest sysroot.
        return ['HOSTCC=cc', 'HOSTCXX=c++', 'USERCFLAGS=-nostdinc']
    require(system == 'Darwin', 'expected macOS or Linux')
    # Use the system linker for executables that load the host macOS SDK.
    return ['HOSTCC=/usr/bin/clang', 'HOSTCXX=/usr/bin/clang++',
            f'HOSTCFLAGS=-I{headers} -I{openssl}/include',
            f'HOSTLDFLAGS=-fuse-ld=/usr/bin/ld -L{openssl}/lib',
            f'HOSTCFLAGS_file2alias.o=-include {headers}/darwin-uuid.h']


def install_runtime(inputs, dest):
    """Copy the three pinned regular members only, without invoking a package manager."""
    files = {}
    with packages.payload(inputs/RUNTIME, {'sha256': RUNTIME_SHA}) as archive:
        for name, digest in OBJECTS.items():
            member = archive.getmember(RUNTIME_PATH+name)
            require(member.isfile(), 'expected regular compiler-rt object '+name)
            data = archive.extractfile(member).read()
            require(sha(data) == digest, 'wrong compiler-rt object '+name)
            files[name] = data
    dest.mkdir(mode=0o700)
    for name, data in files.items():
        (dest/name).write_bytes(data)


def builtins():
    path = Path(os.environ.get('FAJITA_BUILTINS', ''))
    require(path.is_file() and file_sha(path) == OBJECTS[BUILTINS],
            'set FAJITA_BUILTINS to the verified compiler-rt archive')
    return path.resolve()
