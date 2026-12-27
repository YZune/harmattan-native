#!/usr/bin/env python3
"""Optional exact-pixel check on an existing host Vulkan implementation."""
import argparse
from itertools import product
import os
from pathlib import Path
import subprocess
import sys
import tempfile

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import toolchain


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('drivers', type=Path, nargs='+', help='libraries exporting vkGetInstanceProcAddr')
    parser.add_argument('--include', type=Path, help='directory containing vulkan/ and vk_video/')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        options = []
        if args.include:
            # Also supports a cross sysroot without substituting its libc.
            for folder in ('vulkan', 'vk_video'):
                (root/folder).symlink_to((args.include/folder).resolve(), target_is_directory=True)
        if sys.platform.startswith('linux'):
            options.append('-ldl')
        scanout = toolchain.rust_library(root, 'scanout', target=None)
        subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                        '-O2', '-pthread', '-I', root, SRC/'tests/screen_reader.c', scanout, '-o', root/'reader',
                        *options], check=True)
        for args_reader in ((), ('stale',), ('lost-release',)):
            subprocess.run([root/'reader', *args_reader], check=True, timeout=10, stdout=subprocess.PIPE)
        print('Screen input, reference, stale source, failed import and lost release passed', flush=True)
        for mode, shared in product(('nearest', 'bilinear'), (False, True)):
            defines = ['-DWITH_BILINEAR=1'] if mode == 'bilinear' else []
            if shared:
                defines.append('-DSHARED_SCREEN=1')
            print(mode, 'DMA-BUF layout' if shared else 'packed layout', flush=True)
            for kernel in ('scale', 'card'):
                subprocess.run([os.environ.get('GLSLANG_VALIDATOR', 'glslangValidator'), '-V',
                                *(defines if kernel == 'scale' else []), '--vn', kernel+'_spv',
                                '-o', root/(kernel+'_spv.h'), SRC/(kernel+'.comp')], check=True)
            subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-pthread', '-Wall', '-Wextra',
                            '-Werror', '-O2', '-DWITH_MCOMPOSITOR=1', *defines, '-I', root,
                            SRC/'tests/gpu.c', scanout, '-o', root/mode, *options], check=True)
            for driver in args.drivers:
                for pitch, base in ((4320, 0), (4352, 1), (4608, 1)):
                    subprocess.run([root/mode, driver.resolve(strict=True), str(pitch), str(base)],
                                   check=True, timeout=90)


if __name__ == '__main__':
    main()
