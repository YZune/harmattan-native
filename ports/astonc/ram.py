#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build an offline PJE110 diagnostic. No ADB or fastboot calls."""
import argparse
import json
import lzma
import os
from pathlib import Path
import platform
import re
import secrets
import shlex
import shutil
import subprocess
import sys

import check
import reference
import aa551
import adreno
import usb_identity
import ram_image
import pr13
import gui
import desktop_pack
import touch_hw
import build_panel
from tools.host import cross
from tools.host import fdt, host_resources, host_work
from adapters.graphics import bridge
from tools.host.checks import file_sha, require, sha

PORT = Path(__file__).resolve().parent
REV = '7.3.9-astonc-ram'
TARGET = 'aarch64-unknown-linux-musl'
BOARD = reference.BASE+'_12G'
CMDLINE = ('rdinit=/init panic=6 oops=panic allow_mismatched_32bit_el0 clk_ignore_unused '
           'pd_ignore_unused regulator_ignore_unused console=ttynull')
ENABLE = """
EXPERT PRINTK BUG KALLSYMS HOTPLUG_CPU SYSCTL CONFIGFS_FS SYSFS PROC_FS MULTIUSER
FUTEX EPOLL EVENTFD SIGNALFD TIMERFD POSIX_TIMERS BINFMT_ELF BINFMT_SCRIPT COMPAT COMPAT_BINFMT_ELF KUSER_HELPERS
SYSVIPC SYSVIPC_COMPAT SHMEM TMPFS TMPFS_POSIX_ACL BLK_DEV_INITRD RD_GZIP RD_XZ INITRAMFS_FORCE INITRAMFS_COMPRESSION_NONE
DEVTMPFS TTY UNIX98_PTYS HIGH_RES_TIMERS SMP ARM64_4K_PAGES ARM64_VA_BITS_48 CMDLINE_FORCE
ARCH_QCOM QCOM_SOC IRQ_DOMAIN CPU_IDLE ARM_PSCI_FW ARM_PSCI_CPUIDLE ARM_PSCI_CPUIDLE_DOMAIN DT_IDLE_GENPD ARM_GIC_V3 ARM_ARCH_TIMER ARM64_ERRATUM_1418040
ARM64_ERRATUM_2645198 ARM64_ERRATUM_2966298 ARM64_ERRATUM_3117295
ARM64_HW_AFDBM ARM64_ERRATUM_2457168
POWER_RESET PM PM_GENERIC_DOMAINS PM_GENERIC_DOMAINS_OF PM_OPP QCOM_CPR SOC_BUS
QCOM_SCM QCOM_TZMEM_MODE_SHMBRIDGE QCOM_PDC QCOM_RPMH QCOM_RPMHPD QCOM_COMMAND_DB
QCOM_AOSS_QMP RESET_CONTROLLER RESET_QCOM_AOSS QCOM_LLCC QCOM_SMEM QCOM_SOCINFO
MAILBOX QCOM_IPCC HWSPINLOCK HWSPINLOCK_QCOM
GPIOLIB PINCTRL PINCTRL_MSM PINCTRL_SM8550 PINCTRL_QCOM_SPMI_PMIC SPMI SPMI_MSM_PMIC_ARB MFD_SPMI_PMIC
REGULATOR REGULATOR_FIXED_VOLTAGE REGULATOR_QCOM_RPMH REGULATOR_QCOM_SPMI REGULATOR_QCOM_REFGEN
NVMEM NVMEM_QCOM_QFPROM NVMEM_SPMI_SDAM COMMON_CLK_QCOM SM_GCC_8550 SM_TCSRCC_8550 QCOM_CLK_RPMH
INTERCONNECT INTERCONNECT_QCOM INTERCONNECT_QCOM_SM8550 INTERCONNECT_QCOM_OSM_L3 QCOM_GDSC
IOMMU_SUPPORT ARM_SMMU ARM_SMMU_QCOM DMA_CMA CMA GENERIC_PHY PHY_QCOM_QMP PHY_QCOM_QMP_COMBO
PHY_QCOM_EUSB2_REPEATER PHY_SNPS_EUSB2 USB_SUPPORT USB_GADGET USB_DWC3 USB_DWC3_GADGET USB_DWC3_QCOM
USB_CONFIGFS USB_CONFIGFS_ACM USB_F_ACM USB_U_SERIAL NULL_TTY IKCONFIG IKCONFIG_PROC
""".split()
DISABLE = """
LOCALVERSION_AUTO VT SERIO INPUT INPUT_KEYBOARD INPUT_MOUSE QCOM_SMP2P QCOM_SMSM QCOM_OCMEM QCOM_ICC_BWMON QCOM_GENI_SE QCOM_PBS MODULES RANDOMIZE_KSTACK_OFFSET_DEFAULT BLOCK NET MTD SCSI MMC NVME_CORE PCI DRM FB BT WLAN WIRELESS NFC
USB USB_XHCI_HCD USB_CONFIGFS_F_FS USB_CONFIGFS_RNDIS USB_CONFIGFS_SERIAL USB_CONFIGFS_OBEX USB_DWC3_HOST USB_DWC3_DUAL_ROLE USB_CONFIGFS_MASS_STORAGE USB_CONFIGFS_NCM USB_CONFIGFS_ECM
BATTERY_QCOM_BATTMGR QCOM_PMIC_GLINK QCOM_RMTFS_MEM QCOM_Q6V5_MSS QCOM_Q6V5_PAS QCOM_IPA QCOM_QSEECOM
QCOM_EBI2 PHY_QCOM_QMP_PCIE PHY_QCOM_QMP_UFS CRASH_DUMP KEXEC EFI ACPI RANDOMIZE_BASE
NVMEM_SYSFS ARM64_VA_BITS_52 CPU_FREQ POWER_RESET_QCOM_PON PSTORE PM_SLEEP SUSPEND
""".split()
VALUES = dict(NR_CPUS='8', ARM64_PA_BITS='48', LOG_BUF_SHIFT='18', CMA_SIZE_MBYTES='16',
              PANIC_TIMEOUT='6', LOCALVERSION='"-astonc-ram"', CMDLINE='"'+CMDLINE+'"',
              INITRAMFS_SOURCE='"astonc.cpio"')

# Display, Adreno and SPI4 have independent gates.
OFF = ('gpu', 'gmu', 'gpucc', 'adreno_smmu', 'mdss', 'mdss_dsi0', 'mdss_dsi0_phy',
       'dispcc', 'videocc', 'camcc', 'qupv3_id_0', 'qupv3_id_1', 'spi4', 'pon_pwrkey',
       'pon_resin', 'pmk8550_rtc')


def options(panel, *, fastboot=False, xorg=False, touch=False, replay=False, gpu=False):
    enable, disable = ENABLE.copy(), DISABLE.copy()
    if panel:
        enable.extend(aa551.ENABLE)
        disable.remove('DRM')
        disable.extend(aa551.DISABLE)
    if xorg:
        require(panel and fastboot, 'Xorg needs the AA551 and Fastboot profile')
        enable.remove('INITRAMFS_COMPRESSION_NONE')
        disable.remove('NET')
        enable.extend(('INITRAMFS_COMPRESSION_GZIP', 'NET', 'UNIX', 'FILE_LOCKING'))
        disable.extend(('INITRAMFS_COMPRESSION_NONE', 'INET', 'IPV6', 'PACKET', 'NETDEVICES',
                        'RFKILL', 'NETFILTER', 'VSOCKETS', 'CAN', 'QRTR', 'NET_9P', 'NET_SCHED'))
    if gpu:
        require(xorg, 'Adreno requires the AA551 Xorg profile')
        enable.extend(adreno.ENABLE)
    if touch:
        require(xorg, 'touch requires Xorg')
        for key in ('INPUT', 'QCOM_GENI_SE'):
            disable.remove(key)
        enable.extend(touch_hw.ENABLE)
        disable.extend(touch_hw.DISABLE)
    if replay:
        require(xorg and not touch, 'edge replay excludes the physical sensor')
        disable.remove('INPUT')
        enable.extend(('INPUT', 'INPUT_EVDEV', 'INPUT_MISC', 'INPUT_UINPUT'))
        disable.extend(('SPI_QCOM_GENI', 'INPUT_TOUCHSCREEN', 'QCOM_GPI_DMA'))
        disable.extend(touch_hw.DISABLE)
    (enable if fastboot else disable).extend(('REBOOT_MODE', 'NVMEM_REBOOT_MODE'))
    disable.append('SYSCON_REBOOT_MODE')
    return enable, disable


def values(panel):
    if panel:
        return VALUES | dict(DRIVER_DEFERRED_PROBE_TIMEOUT='4', LOG_BUF_SHIFT='19',
                             CMDLINE='"'+CMDLINE+' msm.separate_gpu_kms=1"')
    return VALUES


def configure(linux, obj, build, *, panel=False, fastboot=False, xorg=False, touch=False, replay=False, gpu=False):
    enable, disable = options(panel, fastboot=fastboot, xorg=xorg, touch=touch, replay=replay, gpu=gpu)
    # Qualcomm defaults to many unrelated SoC pin and clock drivers.
    excluded = set()
    for path in ('drivers/clk/qcom/Kconfig', 'drivers/pinctrl/qcom/Kconfig.msm'):
        opts = re.findall(r'^config (\w+)', (linux/path).read_text(), re.M)
        excluded.update(k for k in opts if k not in enable and
                        (k.startswith(('PINCTRL_', 'CLK_')) or re.search(r'CC_', k)))
    seed = linux.parent/'minimal.config'
    seed.write_text(''.join(f'CONFIG_{k}=y\n' for k in enable)
                    + ''.join(f'# CONFIG_{k} is not set\n' for k in sorted(set(disable) | excluded))
                    + ''.join(f'CONFIG_{k}={v}\n' for k,v in values(panel).items()))
    build('KCONFIG_ALLCONFIG='+str(seed), 'alldefconfig')
    check_config((obj/'.config').read_text(), panel=panel, fastboot=fastboot, xorg=xorg, touch=touch, replay=replay, gpu=gpu)


def check_config(text, *, panel=False, fastboot=False, xorg=False, touch=False, replay=False, gpu=False):
    enable, disable = options(panel, fastboot=fastboot, xorg=xorg, touch=touch, replay=replay, gpu=gpu)
    cfg = dict(re.findall(r'^CONFIG_(\w+)=(.+)$', text, re.M))
    bad = [k for k, val in (dict.fromkeys(enable, 'y') | values(panel)).items() if cfg.get(k) != val]
    bad.extend(k for k in disable if cfg.get(k, 'n') != 'n')
    bad.extend(k for k, val in cfg.items() if k.startswith('USB_F_') and k != 'USB_F_ACM'
               and val in ('y','m'))
    require(not bad, 'unacceptable RAM configuration '+', '.join(bad))


def stage(linux, files, *, panel=False, fastboot=False, touch=False, gpu=False):
    src = linux/reference.DTS
    name = reference.BASE+'.dts'
    (src/name).write_text(reference.comparison_dts(files[name]))
    body = files[BOARD+'.dts']
    if panel:
        aa551.stage(linux, files, fastboot=fastboot)
    keep = set(aa551.NODES) if panel else set()
    if gpu:
        require(panel and fastboot, 'unexpected GPU profile')
        adreno.stage(linux)
        keep.update(adreno.NODES)
    if touch:
        require(panel and fastboot, 'unexpected touch profile')
        touch_hw.stage(linux, files)
        keep.update(('qupv3_id_0', 'spi4'))
        body += '\n&gpi_dma2 { status = "disabled"; };\n'
    off = (key for key in OFF if key not in keep)
    body += '\n'.join('&'+key+' { status = "disabled"; };' for key in off)+'\n'
    (src/(BOARD+'.dts')).write_text(body)
    with (src/'Makefile').open('a') as out:
        out.write('\ndtb-y += '+BOARD+'.dtb\n')

    arch = linux/'arch/arm64/kernel'
    # Remove the legacy SDM845 Image offset. The SM8550 prototype and
    # Android GKI describe the kernel at the aligned physical base.
    header = arch/'image.h'
    data = header.read_text()
    before = 'DEFINE_IMAGE_LE64(_kernel_offset_le, 0x00080000)'
    require(data.count(before) == 1, 'unknown arm64 Image offset')
    header.write_text(data.replace(before, 'DEFINE_IMAGE_LE64(_kernel_offset_le, 0)'))
    script = arch/'setup.c'
    text = script.read_text()
    for before, after in (
        ('static void __init setup_machine_fdt(phys_addr_t dt_phys)',
         '#include "astonc_platform.h"\n\nstatic void __init setup_machine_fdt(phys_addr_t dt_phys)'),
        ('if (!early_init_dt_scan(dt_virt, dt_phys)) {',
         'astonc_bind(dt_virt);\n\tif (!early_init_dt_scan(astonc_dtb, __pa_symbol(astonc_dtb))) {'),
    ):
        require(text.count(before)==1, 'unknown ARM64 boot entry')
        text = text.replace(before, after)
    script.write_text(text)
    shutil.copyfile(PORT/'platform.h', arch/'astonc_platform.h')
    shutil.copyfile(PORT/'board.S', arch/'astonc_board.S')
    with (arch/'Makefile').open('a') as out:
        out.write('\nobj-y += astonc_board.o astonc_handoff.o\n'
                  '$(obj)/astonc_board.o: $(objtree)/astonc.dtb\n')


def check_reboot(tree):
    """The stock 23801 SDAM has one seven-bit reboot reason in a single byte."""
    mode = tree.node('/reboot-mode')
    pmic = tree.node('/soc@0/spmi@c400000/pmic@0')
    sdam = tree.node(pmic.path+'/nvram@7100')
    cell = tree.node(sdam.path+'/reboot-reason@48')
    require(all(n.enabled for n in (mode, pmic, sdam, cell))
            and mode.strings('compatible') == ('nvmem-reboot-mode',)
            and mode.strings('nvmem-cell-names') == ('reboot-mode',)
            and mode.u32s('mode-bootloader') == (2,)
            and mode.u32s('mode-recovery') == (1,)
            and {p for p in mode.props if p.startswith('mode-')} == {'mode-bootloader', 'mode-recovery'}
            and pmic.strings('compatible') == ('qcom,pm8550', 'qcom,spmi-pmic')
            and pmic.u32s('reg') == (0, 0)
            and sdam.strings('compatible') == ('qcom,spmi-sdam',)
            and sdam.u32s('reg') == (0x7100,)
            and sdam.u32s('ranges') == (0, 0x7100, 0x100)
            and cell.u32s('reg') == (0x48, 1) and cell.u32s('bits') == (1, 7)
            and len(cell.u32s('phandle')) == 1 and mode.u32s('nvmem-cells') == cell.u32s('phandle'),
            'unexpected PMK8550 bootloader reboot routing')


def check_tree(tree, *, panel=False, touch=False, gpu=False):
    check_reboot(tree)
    adreno.check_tree(tree, gpu)
    require(reference.layout(tree) == reference.LAYOUTS[BOARD], 'not the pinned 12 GiB template')
    require(tree.root.strings('compatible') == ('oneplus,aston','qcom,sm8550'), 'wrong SoC')
    cluster = tree.node('/psci/power-domain-cluster')
    controller = tree.node('/soc@0/rsc@17a00000')
    require(cluster.enabled and controller.enabled and
            controller.u32s('power-domains') == cluster.u32s('phandle')
            and 'qcom,rpmh-rsc' in controller.strings('compatible'), 'RPMh CPU domain mismatch')
    usb = tree.node('/soc@0/usb@a600000')
    require(usb.enabled and usb.strings('dr_mode') == ('peripheral',)
            and usb.strings('maximum-speed') == ('high-speed',)
            and 'usb-role-switch' not in usb.props, 'not an HS peripheral')

    def endpoint(path, compatible):
        node = tree.node(path)
        require(node.enabled and compatible in node.strings('compatible'),
                'missing USB dependency '+compatible)
        return node.u32s('phandle')[0]

    gcc = endpoint('/soc@0/clock-controller@100000', 'qcom,sm8550-gcc')
    tcsr = endpoint('/soc@0/clock-controller@1fc0000', 'qcom,sm8550-tcsr')
    rpmh = endpoint(controller.path+'/clock-controller', 'qcom,sm8550-rpmh-clk')
    hs = endpoint('/soc@0/phy@88e3000', 'qcom,sm8550-snps-eusb2-phy')
    combo = endpoint('/soc@0/phy@88e8000', 'qcom,sm8550-qmp-usb3-dp-phy')
    repeater = endpoint('/soc@0/spmi@c400000/pmic@7/phy@fd00', 'qcom,pm8550b-eusb2-repeater')
    require(usb.u32s('power-domains') == (gcc, 6) and usb.u32s('phys') == (hs, combo, 0)
            and usb.u32s('clocks')[::2] == (gcc, gcc, gcc, gcc, gcc, tcsr)
            and tree.node('/soc@0/clock-controller@1fc0000').u32s('clocks') == (rpmh, 0)
            and tree.node('/soc@0/phy@88e3000').u32s('phys') == (repeater,),
            'unexpected USB power, clock or PHY routing')
    if panel:
        aa551.check_tree(tree)
    if touch:
        require(panel, 'unexpected touch tree')
        touch_hw.check_tree(tree)
    for n in tree.nodes.values():
        if gpu and n.path in (adreno.GPU, adreno.GMU):
            continue
        if touch and n.path == touch_hw.PANEL:
            continue
        if panel and n.path in (aa551.MDSS, aa551.PANEL):
            continue
        if n.enabled and (n.name.startswith(('remoteproc@','ufshc@','pcie@','smp2p-modem','ipa@',
                                             'wifi@','bluetooth','synaptics_tcm_hbp@','panel@',
                                             'display-subsystem@','gpu@','gmu@'))
                          or n.name.startswith('rmtfs-region@') and 'compatible' in n.props):
            raise ValueError('unexpected RAM hardware '+n.path)


def template(obj, build, *, panel=False, touch=False, gpu=False):
    build('qcom/'+BOARD+'.dtb')
    raw = (obj/reference.DTS/(BOARD+'.dtb')).read_bytes()
    check_tree(fdt.parse(raw), panel=panel, touch=touch, gpu=gpu)
    # libfdt edits this in place before early_init_dt_scan() or memblock allocation.
    total = len(raw)+16384
    require(int.from_bytes(raw[4:8], 'big') == len(raw) and total < 2**21, 'bad DTB size')
    (obj/'astonc.dtb').write_bytes(raw[:4]+total.to_bytes(4,'big')+raw[8:]+bytes(16384))


def early_object(linux, llvm, rustc, env, *, panel=False):
    path = linux/'arch/arm64/kernel/astonc_handoff.o_shipped'
    host_work.checked([rustc, '--edition=2024', '--target',TARGET, '--crate-type=lib',
                       *(['--cfg', 'aa551'] if panel else []),
                       '-Dwarnings', '-Cpanic=abort','-Copt-level=2', '-Cforce-frame-pointers=yes',
                       '-Cno-vectorize-loops','-Cno-vectorize-slp','-Crelocation-model=static',
                       '--emit=obj', '-o', path, PORT/'handoff.rs'], env=env)
    # The userspace target emits unwind tables even with panic=abort.
    # They have no kernel consumer and would create an orphan section.
    host_work.checked([llvm/'llvm-objcopy', '--remove-section=.eh_frame',
                       '--remove-section=.rela.eh_frame', path], env=env)
    # Only integer ABI calls to libfdt are valid before ARM64 FP/SIMD setup.
    listing = subprocess.check_output([llvm/'llvm-nm','-u',path], text=True)
    functions = {line.split()[-1] for line in listing.splitlines() if line.strip()}
    require(functions and all(n.startswith('fdt_') for n in functions), 'unexpected early Rust dependencies')
    dis = subprocess.check_output([llvm/'llvm-objdump','-d',path], text=True)
    instr = [line.split('\t')[-1] for line in dis.splitlines() if '\t' in line]
    require(instr and not any(re.search(r'\b[vqsdhbzp][0-9]+\b', args) for args in instr),
            'early Rust uses vector or floating-point registers')


def userspace(work, obj, llvm, rustc, env, rootfs=None, *, panel=False, fastboot=False, xorg=False,
              usb_dir=usb_identity.DEFAULT, headers=None, gui_inputs=None, touch=False, refresh=False,
              prefix=None, swipe=False, replay=False, firmware=None):
    gpu = firmware is not None
    mtev = touch or replay
    serial = usb_identity.profile(usb_dir, create=True)
    tag = secrets.token_hex(8)
    for name, target in [('arm64', 'aarch64-linux-musl'), ('armv7', 'arm-linux-gnueabihf')]:
        host_work.checked([llvm/'clang', '--target='+target, '-nostdlib', '-static',
                           '-fuse-ld=lld', '-Wl,--build-id=none,-z,max-page-size=4096',
                           check.HOST/(name+'.S'), '-o', work/name], env=env)
    host_work.checked([rustc, '--edition=2024', '--target='+TARGET, '-Dwarnings',
                       *(['--cfg', 'pr13'] if rootfs else []), *(['--cfg', 'aa551'] if panel else []),
                       *(['--cfg', 'touch'] if mtev else []),
                       *(['--cfg', 'xorg'] if xorg else []),
                       *(['--cfg', 'live'] if refresh or prefix else []),
                       *(['--cfg', 'movie'] if refresh else []),
                       *(['--cfg', 'desktop'] if prefix else []),
                       *(['--cfg', 'adreno'] if gpu else []),
                       *(['--cfg', 'swipe'] if swipe else []),
                       *(['--cfg', 'replay'] if replay else []),
                       *(['--cfg', 'return_fastboot'] if fastboot else []),
                       '-Cstrip=symbols', '-Cpanic=abort', '-Copt-level=s',
                       '-Clinker=rust-lld',
                       '-Ctarget-feature=+crt-static', '-Clink-arg=-zmax-page-size=4096',
                       '--remap-path-prefix='+str(Path.cwd())+'=.', PORT/'init.rs', '-o', work/'init'],
                      env=env | {'ASTONC_TAG': tag, 'ASTONC_USB': serial, 'ASTONC_PRODUCT': usb_identity.PRODUCT})
    guest = pr13.build(work, llvm, env, rootfs) if rootfs else None
    desktop = gui.build(work, llvm, env, rootfs, guest, headers, gui_inputs, touch=mtev, movie=refresh) if xorg else None
    bootstrap = wire = None
    if prefix:
        bootstrap, wire = desktop_pack.build(work, obj, llvm, rustc, env, rootfs, gui_inputs, headers,
                                             prefix, guest | desktop, gpu=gpu)
    archive = ram_image.ramdisk({k: (work/k).read_bytes() for k in ram_image.EXECUTABLES}, guest,
                                desktop=desktop, touch=mtev, movie=refresh, bootstrap=bootstrap, tag=tag,
                                firmware=adreno.firmware(firmware) if gpu else None)
    digest = ram_image.check_archive(archive, tag, retail=guest is not None, panel=panel, fastboot=fastboot,
                                     xorg=xorg, touch=touch, refresh=refresh, wire=wire, swipe=swipe, replay=replay, gpu=gpu)
    require(digest == sha(serial.encode()), 'compiled USB identity differs from profile')
    (obj/'astonc.cpio').write_bytes(archive)
    return tag


INPUTS = (PORT/'handoff.rs', PORT/'init.rs', PORT/'platform.h', PORT/'board.S',
          PORT/'ram.py', PORT/'adreno.py', PORT/'usb_identity.py', PORT/'ram_image.py', PORT/'check.py', PORT/'reference.py',
          check.HOST/'arm64.S', check.HOST/'armv7.S')
FILES = ('Image', 'astonc.cpio', 'astonc.dtb', 'System.map', '.config', 'boot.img')


def provenance(retail=False, *, panel=False, fastboot=False, xorg=False, touch=False, refresh=False,
               home=False, swipe=False, replay=False, gpu=False):
    require(not panel or retail, "AA551 requires PR1.3 checks")
    require(type(swipe) is bool and (not swipe or home), 'invalid Swipe profile')
    sources = INPUTS + (pr13.INPUTS if retail else ()) + (aa551.INPUTS if panel else ())
    if xorg:
        require(panel and fastboot, 'Xorg requires an AA551 Fastboot session')
        sources += gui.INPUTS
    require(type(replay) is bool and (not replay or (swipe and not touch)), 'conflicting replay profile')
    if touch or replay:
        require(xorg, 'touch requires Xorg')
        sources += touch_hw.INPUTS
    if refresh:
        require(xorg and not touch, 'refresh needs Xorg with input disabled')
        sources += (PORT/'live.rs', PORT/'flip.rs', PORT/'xroot.rs')
    if home:
        require((touch or replay) and not refresh, 'desktop needs mtev')
        sources += desktop_pack.INPUTS
        if gpu:
            sources += (PORT/'gpu.py', PORT/'adreno.rs')
        sources += (PORT/'tests/edge.rs', PORT/'tests/capture.rs') if replay else (PORT/'direct.rs',)
    result = dict(board=BOARD, release=REV, reference=reference.REVISION,
                  sources={p.name: file_sha(p) for p in sources})
    common = [check.ROOT/'tools/host'/name for name in (
        'checks.py', 'host_work.py', 'host_resources.py', 'newc.py', 'fdt.py', 'kgzip.py', 'cross.py', 'apk.py')]
    if retail:
        common.extend((check.ROOT/'core/pr13/retail.py', check.ROOT/'tools/host/elf.py'))
    if xorg:
        common.append(check.ROOT/'adapters/display/geometry.rs')
    if touch or replay:
        common.extend(check.ROOT/'adapters/input'/name for name in (
            'mod.rs', 'contacts.rs', 'touch.rs', 'mtev.rs'))
    if gpu:
        require(home and xorg, 'FD740 requires a desktop')
        result['firmware'] = adreno.FIRMWARE.copy()
    if home:
        renderer = bridge.Renderer.FD740 if gpu else bridge.Renderer.SOFTPIPE
        common.extend(bridge.sources(renderer))
        result['renderer'] = renderer.label
        shared = [check.HOST/name for name in desktop_pack.SHARED]
        if replay:
            result['edge_replay'] = desktop_pack.REPLAY
        result.update(desktop=desktop_pack.GPU_PROFILE if gpu else desktop_pack.PROFILE, swipe=swipe,
                      graphics={str(p.relative_to(check.HOST)): file_sha(p) for p in shared})
    result['shared'] = {p.relative_to(check.ROOT).as_posix(): file_sha(p) for p in common}
    if refresh:
        result['refresh'] = 'PR1.3-QMovie-AA551'
    if touch:
        result['touch'] = touch_hw.PROFILE
    if xorg:
        result['xorg'] = gui.PROFILE
    if fastboot:
        result['return_to'] = 'bootloader'
    if retail:
        result.update(retail_rootfs=pr13.original_digest())
    if panel:
        result.update(panel=aa551.PROFILE)
    return result


def save(obj, out, tag, *, retail=False, panel=False, fastboot=False, xorg=False, touch=False,
         refresh=False, home=False, swipe=False, replay=False, gpu=False):
    host_work.durable(out)
    require((obj/'include/config/kernel.release').read_text().strip() == REV,
            'unexpected kernel release')
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    files = FILES + ((desktop_pack.PACK,) if home else ())
    for name in files:
        if name == 'boot.img':
            continue
        src = obj/'arch/arm64/boot/Image' if name == 'Image' else obj/name
        shutil.copyfile(src, out/name)
    (out/'boot.img').write_bytes(ram_image.pack((out/'Image').read_bytes(),
                                                (out/'astonc.cpio').read_bytes()))
    features = dict(panel=panel, fastboot=fastboot, xorg=xorg, touch=touch, refresh=refresh, swipe=swipe, replay=replay, gpu=gpu)
    wire = (out/desktop_pack.PACK).read_bytes() if home else None
    usb_digest = ram_image.check_archive((out/'astonc.cpio').read_bytes(), tag, retail=retail,
                                         wire=wire, **features)
    info = provenance(retail, home=home, **features) | dict(
        tag=tag, usb_sha256=usb_digest, sha256={name: file_sha(out/name) for name in files})
    (out/'manifest.json').write_text(json.dumps(info, indent=2)+'\n')
    verify(out)


def verify(out, rootfs=None):
    """Re-read both layers and check the embedded copies, including IKCONFIG."""
    def read(name):
        path = out/name
        limit = desktop_pack.WIRE_LIMIT if name == desktop_pack.PACK else ram_image.LIMIT
        require(path.is_file() and not path.is_symlink() and path.stat().st_size <= limit,
                'missing or oversized '+name)
        return path.read_bytes()

    manifest = json.loads(read('manifest.json'))
    require(isinstance(manifest, dict) and isinstance(manifest.get('tag'), str), 'invalid manifest')
    home = 'desktop' in manifest
    gpu = 'firmware' in manifest
    swipe = manifest.get('swipe', False)
    replay = 'edge_replay' in manifest
    files = {name: read(name) for name in FILES}
    if home:
        files[desktop_pack.PACK] = read(desktop_pack.PACK)
    digests = {key: sha(data) for key, data in files.items()}
    retail = "retail_rootfs" in manifest
    panel = "panel" in manifest
    fastboot = "return_to" in manifest
    xorg = "xorg" in manifest
    touch = "touch" in manifest
    refresh = "refresh" in manifest
    require(rootfs is None or retail, "not a PR1.3 build")
    features = dict(panel=panel, fastboot=fastboot, xorg=xorg, touch=touch, refresh=refresh, swipe=swipe, replay=replay, gpu=gpu)
    require(manifest == provenance(retail, home=home, **features) | dict(
        tag=manifest['tag'], usb_sha256=manifest.get('usb_sha256'), sha256=digests),
            'manifest, source or image mismatch')
    kernel, archive = ram_image.split(files['boot.img'], retail=retail, xorg=xorg)
    require((kernel, archive) == (files['Image'], files['astonc.cpio']), 'wrong v4 payloads')
    check_config(files['.config'].decode(), panel=panel, fastboot=fastboot, xorg=xorg, touch=touch, replay=replay, gpu=gpu)
    check_tree(fdt.parse(files['astonc.dtb']), panel=panel, touch=touch, gpu=gpu)
    usb_digest = ram_image.check_archive(archive, manifest['tag'], retail=retail, originals=rootfs,
                                         wire=files.get(desktop_pack.PACK), **features)
    require(usb_digest == manifest['usb_sha256'], 'wrong Ace 3 USB identity')
    ram_image.check_image(kernel, archive, files['astonc.dtb'], files['.config'],
                          files['System.map'].decode(), REV, panel=panel, xorg=xorg, touch=touch, replay=replay, gpu=gpu)
    return manifest


def compile_probe(args, work):
    host_resources.check_space(work, 7)
    require(re.fullmatch(r'[A-Za-z0-9_./-]+', str(work)), 'Kbuild requires a simple scratch path')
    files = reference.read_sources(args.source)
    tools = args.tools.resolve()
    inputs = args.inputs.resolve()
    make = tools/'make-4.4.1/make'
    llvm = tools/'llvm/bin'
    cross.check_tools(llvm)
    require('GNU Make 4.4.1' in subprocess.check_output([make, '--version'], text=True),
            'expected GNU Make 4.4.1')
    rustc = args.rustc.resolve()
    if args.desktop:
        # The original ARM dependency resolver and both shared Rust archives
        # use the same LLVM and Rust installations as this build.
        os.environ['PATH'] = str(llvm) + os.pathsep + os.environ['PATH']
        os.environ['FAJITA_RUSTC'] = str(rustc)
    require(subprocess.check_output([rustc, '--version'], text=True).startswith('rustc 1.100.1 '),
            'expected Rust 1.100.1 with the '+TARGET+' standard library')
    env = build_panel.environment(llvm, work)
    env.update(KBUILD_BUILD_HOST='astonc', GIT_CEILING_DIRECTORIES=str(work))
    linux, obj, headers = (work/n for n in ('linux', 'obj', 'headers'))
    if sys.platform == 'darwin':
        build_panel.host_headers(headers, cross.host_elf(inputs))
        env['PKG_CONFIG_PATH'] = f'{args.openssl}/lib/pkgconfig'
    check.kernel(inputs, linux, env)
    gpu = args.adreno is not None
    stage(linux, files, panel=args.panel, fastboot=args.return_fastboot, touch=args.touch, gpu=gpu)
    jobs = host_resources.detect().jobs(cap=8)
    command = [make, '-s', '-C', linux, f'O={obj}', f'-j{jobs}', 'ARCH=arm64', 'LLVM=1',
               'KGZIP='+shlex.join([sys.executable, '-I', '-B', str(check.ROOT/'tools/host/kgzip.py')]),
               *cross.host_flags(platform.system(), headers, args.openssl),
               'LOCALVERSION=']

    def build(*targets):
        host_work.checked([*command, *targets], cwd=work, env=env)

    configure(linux, obj, build, panel=args.panel, fastboot=args.return_fastboot, xorg=args.xorg,
              touch=args.touch, replay=args.edge_replay, gpu=gpu)
    template(obj, build, panel=args.panel, touch=args.touch, gpu=gpu)
    early_object(linux, llvm, rustc, env, panel=args.panel)
    tag = userspace(work, obj, llvm, rustc, env, args.rootfs, panel=args.panel,
                    fastboot=args.return_fastboot, usb_dir=args.usb_dir, xorg=args.xorg, touch=args.touch,
                    headers=args.headers, gui_inputs=inputs.parent, refresh=args.refresh,
                    prefix=args.desktop, swipe=args.swipe_test or args.edge_replay, replay=args.edge_replay,
                    firmware=args.adreno)
    print('Building', REV, 'with', jobs, 'jobs', flush=True)
    build('Image')
    name = 'arch/arm64/kernel/astonc_handoff.o'
    require(file_sha(obj/name) == file_sha(linux/(name+'_shipped')), 'wrong handoff object')
    save(obj, args.out, tag, retail=args.rootfs is not None, panel=args.panel,
         fastboot=args.return_fastboot, xorg=args.xorg, touch=args.touch, refresh=args.refresh,
         home=args.desktop is not None, swipe=args.swipe_test or args.edge_replay, replay=args.edge_replay,
         gpu=gpu)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--out', required=True, type=Path, help='new private output directory')
    parser.add_argument('--rootfs', type=Path, help='include verified original PR1.3 libraries and QtCore test')
    parser.add_argument('--panel', action='store_true', help='request one AA551 60 Hz pattern after PR1.3')
    parser.add_argument('--xorg', action='store_true', help='show a PR1.3 QtGui window on the AA551')
    parser.add_argument('--refresh', action='store_true', help='verify continuous AA551 flips with PR1.3 QtGui')
    parser.add_argument('--touch', action='store_true', help='enable the S3910 and original mtev after GUI checks')
    parser.add_argument('--desktop', type=Path, metavar='SOFTPIPE', help='PR1.3 Home with a verified softpipe build')
    parser.add_argument('--edge-replay', action='store_true',
                        help='700 ms mtev test stroke without a physical touch driver')
    parser.add_argument('--swipe-test', action='store_true', help='start PR1.3 Calculator for a physical edge swipe')
    parser.add_argument('--headers', type=Path, help='complete restored Qt SDK headers for --xorg')
    parser.add_argument('--return-fastboot', action='store_true',
                        help='ask the PMK8550 to return to bootloader Fastboot on normal exit')
    parser.add_argument('--usb-dir', type=Path, default=usb_identity.DEFAULT,
                        help='private directory for this handset’s stable Linux USB identity')
    parser.add_argument('--source', type=Path, default=reference.DEFAULT)
    parser.add_argument('--inputs', type=Path, default=Path('extracted/quickstart/inputs/kernel'))
    parser.add_argument('--tools', type=Path, default=Path('extracted/quickstart/tools'))
    parser.add_argument('--rustc', type=Path, default=Path('local/rust-1.100.1/bin/rustc'))
    parser.add_argument('--openssl', type=Path, default=Path('/opt/homebrew/opt/openssl@3'))
    parser.add_argument('--adreno', type=Path, help='FD740 firmware directory, with --desktop pointing at Freedreno')
    args = parser.parse_args()
    if args.adreno and not args.desktop:
        parser.error("--adreno requires --desktop")
    if args.edge_replay and (not args.desktop or args.touch or args.swipe_test or not args.xorg):
        parser.error("--edge-replay requires --desktop and --xorg without --touch or --swipe-test")
    if args.swipe_test and not args.desktop:
        parser.error("--swipe-test requires --desktop")
    if args.desktop and not (args.touch or args.edge_replay):
        parser.error("--desktop requires --touch or --edge-replay")
    if args.refresh and (not args.xorg or args.touch):
        parser.error("--refresh requires --xorg without --touch")
    if args.touch and not args.xorg:
        parser.error("--touch requires --xorg")
    if args.xorg and not (args.panel and args.return_fastboot and args.headers):
        parser.error("--xorg requires --panel, --return-fastboot and --headers")
    if args.panel and not args.rootfs:
        parser.error("--panel requires --rootfs")
    host_work.durable(args.out)
    require(not args.out.exists(), 'use a fresh output directory')
    with host_work.session() as work:
        compile_probe(args, work)
    print('Ace 3 RAM image checked offline. No phone accessed.')


if __name__ == '__main__':
    os.umask(0o077)
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError, lzma.LZMAError) as exc:
        raise SystemExit(f'astonc: {exc}') from None
