#!/usr/bin/env python3
"""Check local prerequisites without installing packages or contacting a phone."""
import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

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
    if scope == 'graphics':
        for target in (toolchain.RUST_TARGET, toolchain.EGL_TARGET):
            yield 'Rust std for ' + target, bool(compiler and rust_std(compiler, target))
    if scope == 'media':
        debugfs = Path(os.environ.get('HARMATTAN_DEBUGFS', ''))
        yield 'HARMATTAN_DEBUGFS executable', debugfs.is_file() and os.access(debugfs, os.X_OK)
        yield 'llvm-readelf', bool(shutil.which('llvm-readelf'))
        rootfs = Path(os.environ.get('HARMATTAN_TEST_ROOTFS', ''))
        expected = json.loads((PORT / 'inputs.json').read_bytes())['retail_rootfs']
        yield 'HARMATTAN_TEST_ROOTFS matches locked PR1.3 ext4', original_matches(rootfs, expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scope', nargs='?', default='quick',
                        choices=('quick', 'host', 'graphics', 'media'),
                        help='quick start, full host suite, graphics tests or private media tests')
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
