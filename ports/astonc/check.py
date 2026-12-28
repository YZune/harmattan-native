#!/usr/bin/env python3
"""Compile the Ace 3 comparison in disposable storage. No network or phone I/O."""
import argparse
import json
import lzma
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

import reference

ROOT = Path(__file__).resolve().parents[2]
HOST = ROOT/'ports/fajita'
sys.path[:0] = [str(ROOT), str(HOST)]
import build_linux739
import build_panel
from tools.host import cross
from tools.host import fdt, host_resources, host_work
from tools.host.checks import file_sha, require


# These options make the object checks exercise the intended paths. This is
# neither a device defconfig nor an assertion that its dependencies can boot.
ENABLE = """
ARCH_QCOM ARM64_4K_PAGES COMPAT KUSER_HELPERS BINFMT_ELF COMPAT_BINFMT_ELF SYSVIPC SYSVIPC_COMPAT
BLK_DEV_INITRD RD_XZ DEVTMPFS INPUT_EVDEV INPUT_TOUCHSCREEN
SM_GCC_8550 SM_DISPCC_8550 SM_GPUCC_8550 SM_TCSRCC_8550 PINCTRL_SM8550 QCOM_LLCC
INTERCONNECT_QCOM_SM8550 QCOM_GPI_DMA SPI_QCOM_GENI ARM_SMMU_QCOM
DRM BACKLIGHT_CLASS_DEVICE DRM_MSM DRM_MSM_DSI DRM_MIPI_DSI DRM_MSM_DPU DRM_DISPLAY_DSC_HELPER
PHY_QCOM_EUSB2_REPEATER PHY_SNPS_EUSB2 TYPEC PHY_QCOM_QMP PHY_QCOM_QMP_COMBO USB_GADGET
USB_DWC3 USB_DWC3_QCOM USB_DWC3_GADGET USB_CONFIGFS USB_CONFIGFS_ACM USB_F_ACM
""".split()
DISABLE = """
SCSI_UFSHCD SCSI_UFS_QCOM MMC WLAN WIRELESS BT NFC WWAN MHI_BUS MHI_BUS_PCI_GENERIC
PHY_QCOM_QMP_UFS PHY_QCOM_QMP_PCIE PHY_QCOM_QMP_PCIE_8996
QCOM_IPA QCOM_RMTFS_MEM QCOM_Q6V5_MSS QCOM_Q6V5_PAS QCOM_Q6V5_ADSP QCOM_PMIC_GLINK QCOM_OCMEM
USB_DWC3_HOST USB_DWC3_DUAL_ROLE USB_NET_DRIVERS USB_MASS_STORAGE USB_CONFIGFS_SERIAL
USB_CONFIGFS_OBEX USB_CONFIGFS_NCM USB_CONFIGFS_ECM USB_CONFIGFS_RNDIS
USB_CONFIGFS_ECM_SUBSET USB_CONFIGFS_EEM USB_CONFIGFS_MASS_STORAGE USB_CONFIGFS_F_FS
""".split()
OBJECTS = (
    'arch/arm64/kernel/cpufeature.o', 'arch/arm64/kernel/kuser32.o',
    'fs/binfmt_elf.o', 'fs/compat_binfmt_elf.o',
    'drivers/gpu/drm/drm_bridge.o', 'drivers/gpu/drm/msm/dsi/dsi_host.o',
    'drivers/gpu/drm/msm/adreno/a6xx_catalog.o', 'drivers/gpu/drm/msm/adreno/a6xx_gmu.o',
    'drivers/spi/spi-geni-qcom.o', 'drivers/usb/dwc3/dwc3-qcom.o',
    'drivers/phy/qualcomm/phy-qcom-eusb2-repeater.o', 'drivers/phy/phy-snps-eusb2.o',
    'drivers/phy/qualcomm/phy-qcom-qmp-combo.o', 'drivers/usb/gadget/function/f_acm.o',
)
DRIVERS = ('panel-aa551-p-3-a0004-dsc.o', 'syna_tcm2_core.o', 'syna_tcm2_spi.o')


def check_config(text):
    options = dict(re.findall(r'^CONFIG_(\w+)=(.+)$', text, re.M))
    wrong = [f'CONFIG_{key}={options.get(key, "n")} (expected {value})'
             for keys, value in ((ENABLE, 'y'), (DISABLE, 'n'))
             for key in keys if options.get(key, 'n') != value]
    require(not wrong, 'unexpected Kconfig result: '+', '.join(wrong))


def kernel(inputs, linux, env):
    # Stop at the shared 7.3.9 base, before the SDM845 display and board edits.
    pins = json.loads((HOST/'inputs.json').read_bytes())['linux739']['sources']
    for name, digest in pins.items():
        require(file_sha(inputs/name) == digest, 'wrong kernel input '+name)
    linux.mkdir()
    host_work.checked(['/usr/bin/tar', '-xzf', inputs/'linux-sdm845-7.3.7-r0.tar.gz',
                       '--strip-components=1', '-C', linux], env=env)
    for change in ('7-8', '8-9'):
        patch = linux.parent/f'patch-{change}'
        patch.write_bytes(lzma.decompress((inputs/f'patch-7.3.{change}.xz').read_bytes()))
        host_work.checked(['git', 'apply', '--whitespace=nowarn', patch], cwd=linux, env=env)
    require('VERSION = 7\nPATCHLEVEL = 3\nSUBLEVEL = 9\nEXTRAVERSION =\n' in
            (linux/'Makefile').read_text(), 'wrong kernel version')
    if sys.platform == 'darwin':
        build_linux739.darwin(linux)


def stage(files, linux, drivers):
    drivers.mkdir()
    dts = linux/reference.DTS
    for name, text in files.items():
        if name == reference.BASE+'.dts':
            text = reference.comparison_dts(text)
        if name == 'panel-aa551-p-3-a0004-dsc.c':
            text = reference.panel_source(text)
        path = dts/name if name.endswith('.dts') else drivers/name
        with path.open('x') as out:
            out.write(text)
    with (dts/'Makefile').open('a') as out:
        for name in reference.LAYOUTS:
            out.write(f'\ndtb-y += {name}.dtb\n')
    (drivers/'Kbuild').write_text('obj-m += panel-aa551-p-3-a0004-dsc.o syna_tcm2.o\n'
                                  'syna_tcm2-y := syna_tcm2_core.o syna_tcm2_spi.o\n')


def compile_checks(args, files, work):
    host_resources.check_space(work, host_resources.KERNEL)
    require(re.fullmatch(r'[A-Za-z0-9_./-]+', str(work)), 'Kbuild requires a simple scratch path')
    tools = args.tools.resolve()
    inputs = args.inputs.resolve()
    make = tools/'make-4.4.1/make'
    require('GNU Make 4.4.1' in subprocess.check_output([make, '--version'], text=True),
            'expected GNU Make 4.4.1')
    llvm = tools/'llvm/bin'
    cross.check_tools(llvm)
    env = build_panel.environment(llvm, work)
    env.update(KBUILD_BUILD_HOST='astonc', GIT_CEILING_DIRECTORIES=str(work))
    linux, obj, drivers, headers = (work/n for n in ('linux', 'obj', 'drivers', 'headers'))
    if sys.platform == 'darwin':
        build_panel.host_headers(headers, cross.host_elf(inputs))
        env['PKG_CONFIG_PATH'] = f'{args.openssl}/lib/pkgconfig'
    kernel(inputs, linux, env)
    stage(files, linux, drivers)
    jobs = host_resources.detect().jobs(cap=2)
    command = [make, '-s', '-C', linux, f'O={obj}', f'-j{jobs}', 'ARCH=arm64', 'LLVM=1',
               *cross.host_flags(platform.system(), headers, args.openssl)]

    def build(*targets):
        host_work.checked([*command, *targets], cwd=work, env=env)

    build('defconfig')
    config = obj/'.config'
    options = [flag for mode, keys in (('-e', ENABLE), ('-d', DISABLE))
               for key in keys for flag in (mode, key)]
    host_work.checked([linux/'scripts/config', '--file', config, *options], cwd=linux, env=env)
    build('olddefconfig', 'prepare')
    check_config(config.read_text())
    print('7.3.9 ARM64 configuration checked', flush=True)
    build(*(f'qcom/{name}.dtb' for name in reference.LAYOUTS))
    for name in reference.LAYOUTS:
        tree = fdt.parse((obj/reference.DTS/(name+'.dtb')).read_bytes())
        reference.check_tree(tree, name)
        print(name, 'reference layout and device nodes checked', flush=True)
    build(*OBJECTS)
    build('M='+str(drivers), DRIVERS[0], 'syna_tcm2.o')
    for folder, targets in ((obj, OBJECTS), (drivers, DRIVERS)):
        for name in targets:
            with (folder/name).open('rb') as stream:
                header = stream.read(20)
            require(header[:7] == b'\x7fELF\x02\x01\x01' and header[16:] == b'\x01\x00\xb7\x00',
                    'expected a little-endian AArch64 relocatable object for '+name)
    print(len(OBJECTS)+len(DRIVERS), 'ARM64 objects checked')
    # A selected .o target can compile even if Kconfig excluded the code of interest.
    for path, symbols in (
        (obj/'arch/arm64/kernel/cpufeature.o', ('allow_mismatched_32bit_el0', 'aarch32_el0_show')),
        (obj/'arch/arm64/kernel/kuser32.o', ('__kuser_get_tls', '__kuser_cmpxchg')),
        (obj/'fs/binfmt_elf.o', ('elf_format', 'load_elf_binary')),
        (obj/'fs/compat_binfmt_elf.o', ('compat_elf_format', 'load_elf_binary')),
        (drivers/DRIVERS[0], ('panel_aa551_p_3_a0004_dsc_probe', 'panel_aa551_p_3_a0004_dsc_prepare')),
        (drivers/'syna_tcm2.o', ('syna_dev_probe', 'syna_spi_probe', 'syna_hw_interface_init')),
    ):
        listing = subprocess.check_output([llvm/'llvm-nm', '--defined-only', path], env=env, text=True)
        names = {line.split()[-1] for line in listing.splitlines() if line.strip()}
        for symbol in symbols:
            require(symbol in names, f'{path.name} lacks {symbol}')
    print('Both ELF loaders, ARM32 helpers, panel entry points and combined touch driver checked')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=reference.DEFAULT)
    parser.add_argument('--inputs', type=Path, default=Path('extracted/quickstart/inputs/kernel'))
    parser.add_argument('--tools', type=Path, default=Path('extracted/quickstart/tools'))
    parser.add_argument('--openssl', type=Path, default=Path('/opt/homebrew/opt/openssl@3'))
    args = parser.parse_args()
    files = reference.read_sources(args.source)
    print(len(files), 'reference SHA-256 checks passed at', reference.REVISION, flush=True)
    with host_work.session() as work:
        compile_checks(args, files, work)
    print('Offline comparison complete. No boot image or device validation.')


if __name__ == '__main__':
    os.umask(0o077)
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError, lzma.LZMAError) as exc:
        raise SystemExit(f'astonc: {exc}') from None
