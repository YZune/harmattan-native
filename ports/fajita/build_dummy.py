#!/usr/bin/env python3
"""Build the pinned Xorg memory display driver for the PR1.3 desktop offline."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

from shared import host_work
from image import file_sha, require
import packages

SRC = Path(__file__).resolve().parent
SERVER = 'xorg-server-1.9.5'
DRIVER = 'xf86-video-dummy-0.3.4'
INPUTS = {
    SERVER+'.tar.bz2': '3fc775097c4f0e8f731447d0183ee709ae37c44c0c286ba00a4b028274e029dc',
    DRIVER+'.tar.bz2': '7e84dff50eb3a783c0bc718a08f82f1f34583531469c98ca75a815d177871bdc',
    'pciaccess.h': '82faf55af1ac86cd101a4c91a5e37089cc242eb805c964a0b0d20584a7e58869',
    'pixman-version.h': 'eebbff4b66cbcc98b3ffa16c68a919d4a16dfcffb86cd1fb85faea4f07bcd76b',
    'pixman.h': 'af49363cee8b2340a215e1ea477761c2c867905c17abe129e5778bfc65033f53',
}
ARCHIVED_MODULE = '18f6465a21277c8ed701adcfff300bf375d5900313cb0e3973e624ab8be584e9'
MODULE = 'e9a79d34280bd74a0ed8ec38f2a2fcef46babc62d7395ddd9e065d4e6f67c6c3'
SHARED_MODULE = 'cab1804b7ae80fdd1a0cf4a6291a268209efc6f2764aa95636758176f97812e0'


def adapt(source):
    # The memory screen needs pixel-granular pitch validation and no DGA.
    # Keep RandR initialization out of both the root constructor and clients.
    report = 'xf86ShowUnusedOptions(pScrn->scrnIndex, pScrn->options);\n    }'
    changes = (
        ('DUMMYDGAInit(pScreen);', ''),
        ('i = xf86ValidateModes(', 'pScrn->xInc = 1;\n\ti = xf86ValidateModes('),
        ('#include "dummy.h"', '#include "dummy.h"\n#include "dummy_randr.h"'),
        (report, report+'\n    dummy_schedule_randr(pScreen);'),
        ('pScrn->vtSema = FALSE;', 'dummy_cancel_randr(pScreen);\n    pScrn->vtSema = FALSE;'),
    )
    for old, new in changes:
        require(source.count(old) == 1, 'unexpected dummy driver source at '+old.splitlines()[-1])
        source = source.replace(old, new)
    return source


def prepare(inputs, cache, work):
    for name, digest in INPUTS.items():
        path = inputs/name
        require(file_sha(path) == digest, 'wrong Xorg input '+name)
        if name.endswith('.h'):
            shutil.copyfile(path, work/name)
        else:
            with tarfile.open(path, 'r:bz2') as archive:
                members = [f for f in archive if f.isfile() and
                           f.name.endswith(('.h', '/dummy_driver.c', '/dummy_cursor.c'))]
                archive.extractall(work, members=members, filter='data')
    lock = json.loads((SRC/'inputs.json').read_bytes())
    with packages.payload(cache/'xorgproto.apk', lock['packages']['xorgproto.apk']) as archive:
        members = [f for f in archive if f.isfile() and f.name.startswith('usr/include/X11/')
                   and f.name.endswith('.h')]
        archive.extractall(work, members=members, filter='data')
    features = ('XFree86LOADER COMPOSITE DPMSExtension MITSHM RANDR RENDER SHAPE XV XINPUT '
                'XKB XTEST XFIXES DAMAGE XSYNC HAVE_STDINT_H HAVE_INTTYPES_H').split()
    (work/'xorg-server.h').write_text('#define XORG_VERSION_CURRENT 10905000\n' +
                                      ''.join(f'#define {flag} 1\n' for flag in features))
    shutil.copyfile(SRC/'dummy_randr.h', work/'dummy_randr.h')
    driver = work/DRIVER/'src'
    (driver/'dummy_native.c').write_text(adapt((driver/'dummy_driver.c').read_text()))


def build(inputs, cache, headers, out, *, shared=True):
    compiler = os.environ.get('HARMATTAN_ARMEL_CLANG', 'clang')
    resource = Path(subprocess.check_output([compiler, '-print-resource-dir'], text=True).strip())
    include = headers.resolve()/'usr/include'
    require(include.is_dir(), 'provide the headers restored by sdk_headers.py')
    dirs = 'include Xext mi render fb dix randr xfixes composite damageext'.split()
    dirs += ['hw/xfree86/'+d for d in ('common ramdac os-support os-support/linux os-support/bus '
                                     'modes i2c ddc parser xf1bpp xf8_32bpp vgahw loader dixmods/extmod').split()]
    out.mkdir(mode=0o700)
    with host_work.session(out) as work:
        prepare(inputs, cache, work)
        extra = []
        if shared:
            import toolchain
            egl = toolchain.rust_library(work, 'egl', target=toolchain.EGL_TARGET)
            extra = ['-D_GNU_SOURCE', '-DSHARED_SCREEN=1', '-iquote', SRC, '-I'+SERVER+'/miext/damage',
                     egl.resolve(), '-Wl,--exclude-libs='+egl.name+',--gc-sections']
        subprocess.run([compiler, '-fuse-ld=lld', '--target=arm-linux-gnueabihf', '-mcpu=cortex-a8',
                        '-mfpu=neon', '-mfloat-abi=hard', '-nostdlib', '-fPIC', '-shared', '-O2',
                        '-nostdinc', '-isystem', resource/'include', '-isystem', include,
                        '-isystem', 'usr/include', '-I.', '-include', 'xorg-server.h',
                        *(f'-I{SERVER}/{d}' for d in dirs), '-DPACKAGE_VERSION_MAJOR=0',
                        '-DPACKAGE_VERSION_MINOR=3', '-DPACKAGE_VERSION_PATCHLEVEL=4',
                        '-Wl,--hash-style=sysv', '-o', 'dummy_drv.so',
                        DRIVER+'/src/dummy_native.c', DRIVER+'/src/dummy_cursor.c', *extra], cwd=work, check=True)
        module = work/'dummy_drv.so'
        require(file_sha(module) == (SHARED_MODULE if shared else MODULE), 'module differs from the paired Xorg build')
        module.rename(out/module.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('inputs', 'packages', 'headers', 'out'):
        parser.add_argument('--'+option, type=Path, required=True)
    args = parser.parse_args()
    build(args.inputs, args.packages, args.headers, args.out)
    print('Verified the paired Xorg display driver', SHARED_MODULE)
