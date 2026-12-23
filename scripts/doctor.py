#!/usr/bin/env python3
"""Check local prerequisites without installing packages or contacting a phone."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile

PORT = Path(__file__).resolve().parents[1] / 'ports/fajita'


def output(*args, source=None):
    # A configured path, the compiler's search paths and stderr can all be private.
    try:
        result = subprocess.run(args, input=source, text=True, capture_output=True, timeout=15,
                                env=os.environ | {'RUSTUP_AUTO_INSTALL': '0'})
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def rust_std(compiler, target=None):
    args = ['--target', target] if target else []
    folder = output(compiler, '--edition=2024', '--print', 'target-libdir', *args)
    return bool(folder and any(Path(folder).glob('libstd-*.rlib')))


def compression_libs():
    # Match the resident decoder's Homebrew fallback when pkg-config lacks liblzma.
    flags = output('pkg-config', '--libs', 'liblzma')
    options = [shlex.split(flags)] if flags else []
    for prefix in ('/opt/homebrew/opt/xz', '/usr/local/opt/xz', '/opt/homebrew', '/usr/local'):
        if Path(prefix, 'lib').is_dir():
            options.append(['-L' + prefix + '/lib', '-llzma'])
    options.append(['-llzma'])
    return any(output('cc', '-x', 'c', '-', '-o', os.devnull, '-lz', *libs,
                      source='int main(void) { return 0; }') is not None for libs in options)


def original_matches(path, expected):
    try:
        if not path.is_file():
            return False
        with path.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest() == expected
    except OSError:
        return False


def kernel_checks():
    yield 'macOS arm64', (platform.system(), platform.machine()) == ('Darwin', 'arm64')
    yield 'Apple Clang 21', 'Apple clang version 21.' in (output('/usr/bin/clang', '--version') or '')
    make = os.environ.get('GNUMAKE')
    yield 'GNUMAKE (GNU Make 4.4.1)', bool(make and 'GNU Make 4.4.1' in (output(make, '--version') or ''))
    sdk = Path(os.environ.get('NATIVE_SDK', ''))
    lock = json.loads((PORT/'inputs.json').read_bytes())
    yield 'NATIVE_SDK sysroot elf.h', original_matches(
        sdk/'sysroot/usr/include/elf.h', lock['panel_state']['elf_header_sha256'])
    tools = Path(os.environ.get('LLVM_BIN', ''))
    # The complete compiler identity is part of the locked Kconfig text.
    config = (PORT/'kernel739/fajita.config').read_text()
    identity = next(line.split('"')[1] for line in config.splitlines() if line.startswith('CONFIG_CC_VERSION_TEXT='))
    version = output(tools/'clang', '--version') if os.environ.get('LLVM_BIN') else None
    yield 'LLVM_BIN clang matching fajita.config', bool(version and version.splitlines()[0] == identity)
    for name in ('ld.lld', 'llvm-ar', 'llvm-nm', 'llvm-objcopy', 'llvm-objdump', 'llvm-readelf', 'llvm-strip'):
        yield name, any(os.access(folder/name, os.X_OK) for folder in (tools, sdk/'llvm/bin'))
    openssl = Path(os.environ.get('OPENSSL_PREFIX', '/opt/homebrew/opt/openssl@3'))
    yield 'OpenSSL 3 headers and libcrypto', ((openssl/'include/openssl/opensslv.h').is_file()
                                             and (openssl/'lib/libcrypto.3.dylib').is_file())
    for name in ('flex', 'bison', 'tar'):
        yield name, bool(shutil.which(name))


def shader_header():
    # Some working releases return status 1 for --help. Compile a minimal shader instead.
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder)/'sample.comp'
        header = source.with_suffix('.h')
        source.write_text('#version 450\nlayout(local_size_x=1) in;\nvoid main() {}\n')
        result = output(os.environ.get('GLSLANG_VALIDATOR', 'glslangValidator'),
                        '-V', '--vn', 'sample_spirv', '-o', header, source)
        return result is not None and header.is_file() and b'sample_spirv' in header.read_bytes()


def desktop_checks():
    import ctypes.util
    for name in ('llvm-readelf', 'zstd', 'cpio', 'bsdtar', 'ar', 'pkg-config', 'meson', 'ninja', 'flex', 'bison'):
        yield name, bool(shutil.which(name))
    for module in ('mako', 'ply', 'yaml', 'packaging'):
        yield 'Python ' + module, importlib.util.find_spec(module) is not None
    yield 'HARMATTAN_DEBUGFS or debugfs', bool(shutil.which(os.environ.get('HARMATTAN_DEBUGFS', 'debugfs')))
    yield 'LZO_LIBRARY', Path(os.environ.get('LZO_LIBRARY', '')).is_file()
    lib = os.environ.get('HARMATTAN_LIBDEFLATE')
    yield 'HARMATTAN_LIBDEFLATE or libdeflate', Path(lib).is_file() if lib else bool(ctypes.util.find_library('deflate'))
    yield 'GLSLANG_VALIDATOR with -V and --vn', shader_header()
    compiler = os.environ.get('HARMATTAN_ARMEL_CLANG', 'clang')
    yield 'HARMATTAN_ARMEL_CLANG (Clang 15)', 'clang version 15.' in (output(compiler, '--version') or '')
    resource = output(compiler, '-print-resource-dir')
    builtin = os.environ.get('FAJITA_BUILTINS')
    runtime = Path(resource or '')/'lib/aarch64-linux-ohos'
    yield 'ARM64 compiler-rt builtins', (Path(builtin) if builtin else runtime/'libclang_rt.builtins.a').is_file()
    llvm = Path(os.environ.get('LLVM', ''))
    yield 'LLVM for Mesa', all(os.access(llvm/'bin'/tool, os.X_OK) for tool in ('clang', 'clang++', 'ld.lld'))
    mesa = output(llvm/'bin/clang', '-print-resource-dir') if os.environ.get('LLVM') else None
    yield 'Mesa compiler-rt', bool(mesa and all((Path(mesa)/'lib/aarch64-linux-ohos'/name).is_file()
        for name in ('clang_rt.crtbegin.o', 'clang_rt.crtend.o', 'libclang_rt.builtins.a')))


def x11_checks():
    for variable, default in (('CC', 'cc'), ('CXX', 'c++')):
        yield variable + ' or ' + default, bool(shutil.which(os.environ.get(variable, default)))
    for name in ('Xvfb', 'pkg-config'):
        yield name, bool(shutil.which(name))
    for name in ('xtst', 'xcomposite', 'xdamage', 'xfixes', 'xext', 'x11', 'xcb'):
        yield name, output('pkg-config', '--exists', name) is not None


def checks(scope):
    yield 'Python 3.12+', sys.version_info >= (3, 12)
    yield 'Git', bool(shutil.which('git'))
    if sys.version_info < (3, 12):
        return
    # The package collector imports image.py even with synthetic inputs.
    for module in ('lzma', 'zlib'):
        try:
            importlib.import_module(module)
        except ImportError:
            yield 'Python ' + module, False
            return
        yield 'Python ' + module, True
    if scope == 'quick':
        return
    if scope == 'kernel':
        yield from kernel_checks()
        return
    if scope == 'desktop':
        yield from desktop_checks()
    elif scope == 'x11':
        yield from x11_checks()
    else:
        yield from host_checks()
    yield from rust_checks(scope)
    if scope == 'media':
        debugfs = Path(os.environ.get('HARMATTAN_DEBUGFS', ''))
        yield 'HARMATTAN_DEBUGFS executable', debugfs.is_file() and os.access(debugfs, os.X_OK)
        yield 'llvm-readelf', bool(shutil.which('llvm-readelf'))
        rootfs = Path(os.environ.get('HARMATTAN_TEST_ROOTFS', ''))
        expected = json.loads((PORT / 'inputs.json').read_bytes())['retail_rootfs']
        yield 'HARMATTAN_TEST_ROOTFS matches locked PR1.3 ext4', original_matches(rootfs, expected)


def host_checks():
    try:
        import sqlite3
    except ImportError:
        sqlite3 = None
    yield 'Python SQLite serialization', bool(sqlite3 and hasattr(sqlite3.Connection, 'serialize'))
    try:
        from compression import zstd
    except ImportError:
        zstd = None
    yield 'Python compression.zstd (3.14+)', zstd is not None
    for name in ('cc', 'c++', 'clang', 'ld.lld', 'xz', 'pkg-config'):
        yield name, bool(shutil.which(name))
    yield 'zlib and liblzma link', compression_libs()
    yield 'GLib headers and libraries', output('pkg-config', '--exists', 'glib-2.0') is not None
    yield 'libcurl 7.85+', output('pkg-config', '--atleast-version=7.85.0', 'libcurl') is not None


def rust_checks(scope):
    sys.path.insert(0, str(PORT))
    try:
        import toolchain
    finally:
        sys.path.pop(0)
    try:
        compiler = toolchain.rustc()
    except ValueError:
        compiler = None
    yield 'Rust 2024 and host std (FAJITA_RUSTC or rustc)', bool(compiler and rust_std(compiler))
    if scope in ('graphics', 'desktop'):
        for target in (toolchain.RUST_TARGET, toolchain.EGL_TARGET):
            yield 'Rust std for ' + target, bool(compiler and rust_std(compiler, target))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scope', nargs='?', default='quick',
                        choices=('quick', 'host', 'graphics', 'media', 'kernel', 'desktop', 'x11'),
                        help='check tools for one task, see docs/development.md')
    args = parser.parse_args()
    missing = 0
    for name, ok in checks(args.scope):
        print('[ok]' if ok else '[missing or incompatible]', name)
        missing += not ok
    if missing:
        print('See docs/development.md or docs/development.zh-CN.md')
    return int(missing > 0)


if __name__ == '__main__':
    sys.exit(main())
