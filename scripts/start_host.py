"""Resolve host dependencies for the quick start. Keep compiler environments local."""
import importlib.metadata
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig

import doctor
import fajita
from tools.host import host_work
import toolchain
from image import require

MAC = sys.platform == 'darwin'
BREW = Path('/opt/homebrew/opt')
RUST = '1.100.1'
TARGETS = (toolchain.RUST_TARGET, toolchain.EGL_TARGET)
WHEELS = ['cmake==3.31.10', 'meson==1.12.1', 'ninja==1.13.2', 'Mako==1.4.3',
          'MarkupSafe==3.0.4', 'ply==3.11', 'PyYAML==6.0.4', 'packaging==26.4']
if MAC:
    WHEELS += ['bison-bin==3.8.2.3', 'flex-bin==2.6.4.2']


def locate(key, *candidates):
    """An explicit local override wins, including when it is invalid."""
    if not os.environ.get(key):
        for path in candidates:
            if path and Path(path).is_file():
                os.environ[key] = str(Path(path).absolute())
                break
    return bool(os.environ.get(key) and Path(os.environ[key]).is_file())


def packages(phone):
    android = Path.home()/'Library/Android/sdk/platform-tools/fastboot'
    if phone and not locate('FASTBOOT', shutil.which('fastboot'), android):
        yield 'android-platform-tools'
    if MAC:
        libs = [BREW/'lzo/lib/liblzo2.dylib', BREW/'libdeflate/lib/libdeflate.dylib']
        ssl = Path(os.environ.get('OPENSSL_PREFIX', BREW/'openssl@3'))
        if not (ssl/'include/openssl/opensslv.h').is_file() or not (ssl/'lib/libcrypto.3.dylib').is_file():
            yield 'openssl@3'
    else:
        lib = Path('/usr/lib')/(sysconfig.get_config_var('MULTIARCH') or '')
        libs = [lib/'liblzo2.so.2', lib/'libdeflate.so.0']
        if not Path('/usr/include/openssl/crypto.h').is_file():
            yield 'libssl-dev'
        if not Path('/usr/include/elf.h').is_file():
            yield 'libc6-dev'
        if not doctor.output(sys.executable, '-m', 'ensurepip', '--version'):
            yield 'python3-venv'
    if not locate('LZO_LIBRARY', libs[0]):
        yield 'lzo' if MAC else 'liblzo2-2'
    if not locate('HARMATTAN_LIBDEFLATE', libs[1]):
        yield 'libdeflate' if MAC else 'libdeflate0'
    if not locate('HARMATTAN_DEBUGFS', shutil.which('debugfs'),
                  BREW/'e2fsprogs/sbin/debugfs' if MAC else '/usr/sbin/debugfs'):
        yield 'e2fsprogs'
    tools = {'xz': 'xz' if MAC else 'xz-utils', 'pkg-config': 'pkgconf' if MAC else 'pkg-config',
             'zstd': 'zstd'}
    if not MAC:
        tools.update({'cc': 'build-essential', 'c++': 'build-essential', 'make': 'build-essential',
                      'ar': 'binutils', 'bsdtar': 'libarchive-tools', 'patch': 'patch',
                      'flex': 'flex', 'bison': 'bison', 'cpio': 'cpio', 'bc': 'bc', 'git': 'git'})
    for name, package in tools.items():
        if not shutil.which(name):
            yield package
    if not rust_ready() and not rustup():
        yield 'rustup'


def rustup():
    return shutil.which('rustup') or next((str(p) for p in (
        Path.home()/'.cargo/bin/rustup', BREW/'rustup/bin/rustup') if os.access(p, os.X_OK)), None)


def rust_ready():
    return all(ok for _, ok in doctor.rust_checks('desktop'))


def install(missing, folder):
    print('Installing / 安装', *missing)
    if MAC:
        require(shutil.which('brew'), 'Install Homebrew first / 请先安装 Homebrew')
        env = os.environ | {'HOMEBREW_NO_INSTALL_CLEANUP': '1', 'HOMEBREW_NO_AUTO_UPDATE': '1'}
        formulas = [p for p in missing if p != 'android-platform-tools']
        if formulas:
            fajita.run(['brew', 'install', *formulas], env, folder/'brew.log')
        if 'android-platform-tools' in missing:
            fajita.run(['brew', 'install', '--cask', 'android-platform-tools'], env, folder/'fastboot-install.log')
    else:
        require(shutil.which('apt-get'), 'Install these packages locally / 请在本机安装列出的包')
        elevate = [] if os.geteuid() == 0 else ['sudo']
        # Let sudo talk directly to the owner in their terminal.
        host_work.checked([*elevate, 'apt-get', 'update'])
        host_work.checked([*elevate, 'apt-get', 'install', '-y', '--no-remove', *missing])


def pins_ready(venv):
    lib = venv/'lib'/f'python{sys.version_info.major}.{sys.version_info.minor}'/'site-packages'
    installed = {d.name.lower(): d.version for d in importlib.metadata.distributions(path=[str(lib)])}
    pins = (p.split('==') for p in WHEELS)
    return (venv/'bin/python').is_file() and all(installed.get(name.lower()) == v for name, v in pins)


def prepare_rust(root, folder, env, setup):
    if rust_ready():
        return
    require(not os.environ.get('FAJITA_RUSTC'), 'Check FAJITA_RUSTC and both Rust targets')
    # Keep the user's default compiler and targets unchanged.
    env = env | dict(RUSTUP_HOME=str(root/'rustup'), CARGO_HOME=str(root/'cargo'))
    manager = rustup()

    def use_private_compiler():
        command = [manager, 'which', '--toolchain', RUST, 'rustc']
        result = subprocess.run(command, env=env, capture_output=True, text=True)
        if result.returncode or not result.stdout.strip():
            return False
        os.environ['FAJITA_RUSTC'] = result.stdout.strip()
        return rust_ready()

    # A previous installation could have stopped between the two target downloads.
    if not use_private_compiler():
        require(setup, 'Rust targets missing / 缺少 Rust 目标库 (use --setup)')
        fajita.run([manager, 'toolchain', 'install', RUST, '--profile', 'minimal',
                    '--no-self-update', '--target', ','.join(TARGETS)], env, folder/'rustup.log')
        require(use_private_compiler(), 'Check Rust 2024 and both target libraries')


def prepare(root, folder, *, setup, phone):
    os.environ['RUSTUP_AUTO_INSTALL'] = '0'
    if MAC:
        require('Apple clang version 21.' in (doctor.output('/usr/bin/clang', '--version') or ''),
                'Install Apple Command Line Tools with Apple Clang 21 / 请安装含 Apple Clang 21 的命令行工具')
    missing = sorted(set(packages(phone)))
    if missing and setup:
        install(missing, folder)
        missing = sorted(set(packages(phone)))
    require(not missing, 'Missing / 缺少 ' + ' '.join(missing) + ' (check --setup and local overrides)')
    if phone:
        require(os.access(os.environ['FASTBOOT'], os.X_OK), 'Check FASTBOOT / 检查 fastboot 可执行文件')
    require(all(ok for _, ok in doctor.checks('quick')), 'Check Git and Python / 请检查 Git 和 Python')
    venv = root/('venv-' + sys.implementation.cache_tag)
    with host_work.session(folder) as tmp:
        env = os.environ | host_work.environment(tmp)
        if not pins_ready(venv):
            require(setup, 'Python tools missing / 缺少 Python 工具 (use --setup)')
            fajita.run([sys.executable, '-B', '-m', 'venv', venv], env, folder/'venv.log')
            fajita.run([venv/'bin/python', '-m', 'pip', 'install', '--disable-pip-version-check',
                        '--only-binary=:all:', '--no-deps', *WHEELS], env, folder/'pip.log')
            require(pins_ready(venv), 'Check Python wheels / 请检查 Python 包版本')
        prepare_rust(root, folder, env, setup)
    os.environ['PATH'] = str(venv/'bin') + os.pathsep + os.environ['PATH']
    return venv/'bin/python'
