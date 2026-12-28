# SPDX-License-Identifier: GPL-2.0-only
"""A bounded Android v4 container for the self-contained Ace 3 kernel."""
import gzip
import io
from tools.host import kgzip
import re
import stat
import struct
import zlib

from tools.host.checks import require
from tools.host.newc import Entry, Tree, padded, unpack

PAGE = 4096
V4 = 1584
# Smaller than both stock boot slots. This probe needs neither partition.
LIMIT = 32 * 1024**2
EXECUTABLES = ('arm64', 'armv7', 'init')


def ramdisk(files, guest=None, *, desktop=None, touch=False, movie=False, bootstrap=None, tag=None, firmware=None):
    tree = Tree()
    for name in ('config', 'dev', 'sys'):
        tree.directory(name)
    tree.insert('dev/console', Entry(stat.S_IFCHR | 0o600, b'', 5, 1))
    tree.insert('dev/null', Entry(stat.S_IFCHR | 0o666, b'', 1, 3))
    for name in EXECUTABLES:
        tree.file(name, files[name], 0o755)
    if guest is not None:
        import pr13
        pr13.add(tree, guest)
    if desktop is not None:
        import gui
        require(guest is not None, 'missing core runtime')
        fonts = gui.FONTS
        if bootstrap is not None:
            import desktop_pack
            require(touch and not movie and tag, 'desktop needs physical input and a RAM session')
            desktop_pack.add(tree, bootstrap, tag)
            fonts = desktop_pack.originals.FONTS
        gui.add(tree, desktop, touch=touch, movie=movie, fonts=fonts)
    if firmware is not None:
        import adreno
        adreno.add(tree, firmware)
    return tree.pack()


def pack(kernel, archive):
    k, r = (gzip.compress(item, mtime=0) for item in (kernel, archive))
    header = struct.pack('<8s9I', b'ANDROID!', len(k), len(r), 0, V4, 0, 0, 0, 0, 4)
    return padded(header, PAGE) + padded(k, PAGE) + padded(r, PAGE)


def inflate(data, limit):
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        raw = decoder.decompress(data, limit + 1)
    except zlib.error as exc:
        raise ValueError('invalid gzip member') from exc
    require(0 < len(raw) <= limit and decoder.eof and not decoder.unused_data
            and not decoder.unconsumed_tail, 'empty, large, truncated or concatenated gzip')
    return raw


def split(data, *, retail=False, xorg=False):
    require(3 * PAGE <= len(data) <= LIMIT and len(data) % PAGE == 0,
            'invalid boot image size')
    require(data[:8] == b'ANDROID!' and data[16:24] == struct.pack('<II', 0, V4)
            and not any(data[24:40]) and data[40:44] == b'\4\0\0\0'
            and not any(data[44:PAGE]), 'unexpected v4 header, arguments or signature')
    at = PAGE
    parts = []
    archive_cap = (26 if xorg else 9 if retail else 2) * 1024**2
    for n, cap in zip(struct.unpack_from('<II', data, 8), (LIMIT, archive_cap)):
        end = at + n
        aligned = (end + PAGE - 1) & -PAGE
        require(n and aligned <= len(data) and not any(data[end:aligned]), 'invalid v4 component')
        parts.append(inflate(data[at:end], cap))
        at = aligned
    require(at == len(data), 'unexpected v4 trailer')
    return tuple(parts)


def elf(blob, arm32):
    kind, arch, offset, phoff, fmt = ((1, 40, 28, 42, '<8I') if arm32 else
                                      (2, 183, 32, 54, '<2I6Q'))
    require(len(blob) >= 64 and blob[:7] == b'\x7fELF' + bytes((kind, 1, 1))
            and struct.unpack_from('<HH', blob, 16) == (2, arch), 'unexpected ELF')
    addr = '<I' if arm32 else '<Q'
    entry, = struct.unpack_from(addr, blob, 24)
    base, = struct.unpack_from(addr, blob, offset)
    stride, count = struct.unpack_from('<HH', blob, phoff)
    require(stride == struct.calcsize(fmt) and 0 < count <= 64 and
            base + count*stride <= len(blob), 'invalid ELF program headers')
    executable = False
    for i in range(count):
        ph = struct.unpack_from(fmt, blob, base + stride*i)
        require(ph[0] not in (2, 3), 'external ELF dependency')
        if ph[0] != 1:
            continue
        flags, off, va, n, size = ((ph[6], *ph[1:3], *ph[4:6]) if arm32 else
                                    (ph[1], *ph[2:4], *ph[5:7]))
        require(ph[7] == PAGE and off + n <= len(blob) and n <= size and
                (off-va) % PAGE == 0 and (flags & 3) != 3, 'unexpected ELF load segment')
        executable |= bool(flags & 1) and va <= entry < va+n
    require(executable, 'missing ELF entry point')


def check_archive(archive, tag, *, retail=False, panel=False, originals=None, fastboot=False,
                  xorg=False, touch=False, refresh=False, wire=None, swipe=False, replay=False, gpu=False):
    require(not replay or (swipe and not touch), 'conflicting edge input')
    mtev = touch or replay
    require(not swipe or wire is not None, 'missing Swipe desktop')
    require(wire is None or mtev, 'desktop requires mtev')
    require(not refresh or (xorg and not mtev), 'refresh and input are separate')
    require(not mtev or xorg, 'mtev requires Xorg')
    require(not xorg or (panel and fastboot), 'Xorg needs AA551 and bootloader return')
    require(not panel or retail, "missing PR1.3 for AA551")
    require(re.fullmatch(r'[0-9a-f]{16}', tag), 'bad run tag')
    require(not gpu or wire is not None, 'Adreno requires the RAM desktop')
    rows = unpack(archive)
    firmware = None
    if gpu:
        import adreno
        firmware = {key: rows['lib/firmware/qcom/'+key].data for key in adreno.FIRMWARE
                    if 'lib/firmware/qcom/'+key in rows}
    expected = {*EXECUTABLES, 'config', 'dev', 'sys', 'dev/console', 'dev/null'}
    guest = desktop = None
    if retail:
        import pr13
        names = pr13.ORIGINALS.keys() | {pr13.PROBE}
        expected.update(names | {'proc', 'tmp', 'lib', 'bin', 'usr', 'usr/lib', 'usr/lib/gconv'})
        if xorg:
            import gui
            extra = gui.names(mtev, refresh)
            require(extra <= rows.keys(), 'missing Xorg or QtGui inputs')
            desktop = {k: rows[k].data for k in extra}
            if originals is not None:
                require(all(desktop[k] == data for k, data in gui.originals(originals, mtev, refresh).items()),
                        'different PR1.3 Xorg or QtGui inputs')
        require(expected <= rows.keys(), 'missing retail initramfs files')
        guest = {k: rows[k].data for k in names}
        if originals is not None:
            require(all(guest[k] == data for k, data in pr13.originals(originals).items()),
                    'different PR1.3 libraries')
    bootstrap = None
    if wire is not None:
        import desktop_pack
        bootstrap = desktop_pack.check(rows, wire, originals, gpu=gpu)
    # Repack from the exact selected inputs. This also checks directories,
    # file modes, generated configuration, the xkbcomp link and any extras.
    require(expected <= rows.keys() and ramdisk({k: rows[k].data for k in EXECUTABLES}, guest,
            desktop=desktop, touch=mtev, movie=refresh, bootstrap=bootstrap, tag=tag, firmware=firmware) == archive,
            'unexpected initramfs')
    for k in EXECUTABLES:
        elf(rows[k].data, k == 'armv7')
    import usb_identity
    protocol = (b'ASTONC12' if replay else b'ASTONC11' if swipe else b'ASTONC10' if wire is not None else
                b'ASTONC9' if refresh else b'ASTONC8' if touch else b'ASTONC6' if xorg else b'ASTONC5' if panel
                else b'ASTONC3' if retail else b'ASTONC2')
    if wire is not None:
        if gpu:
            protocol = b'ASTONC15' if replay else b'ASTONC14' if swipe else b'ASTONC13'
        renderer = b'FD740' if gpu else b'softpipe'
        require(b'GLES renderer='+renderer+b' size=854x480 pixel=ok' in rows['init'].data
                and all((marker in rows['init'].data) == gpu for marker in
                        (b'FAJITA_RENDER_FD', b'/dev/dri/renderD128', b'3d00000.gpu')),
                'wrong renderer startup policy')
        require(all(token in rows['init'].data for token in (
            b'ASTONC-PACK', b'/bin/astonc-inflate', b'/etc/astonc.list', b'/usr/bin/mcompositor',
            b'/usr/bin/meegotouchhome', b'libnokiaswipeextension.so', b'_FAJITA_SWAP')),
            'missing desktop launch or composition checks')
        require(all((marker in rows['init'].data) == replay for marker in (b'ASTONC-PAGE', b'ASTONC-X ')),
                'unexpected edge capture mode')
        require(not swipe or b'/usr/bin/calc' in rows['init'].data, 'missing calculator probe')
    if mtev:
        require(all(token in rows['init'].data for token in (b'/dev/uinput', b'/dev/input/pr13-touch')),
                'missing original mtev adapter')
        require(all((token in rows['init'].data) == touch
                    for token in (b'/sys/bus/spi/drivers_probe', b'/proc/interrupts')),
                'wrong physical touch path')
    if xorg:
        require(all(token in rows['init'].data for token in (
            b'/usr/bin/Xorg', b'/bin/qt-gui', b'/usr/bin/xkbcomp', b'QTGUI 4.7.4 10905000')),
            'missing Xorg launcher or frame check')
    require(tag.encode() in rows['init'].data and protocol in rows['init'].data
            and b'HARMATTAN_ARM64_EXEC_OK\n' in rows['arm64'].data
            and b'HARMATTAN_ARM32_EXEC_OK\n' in rows['armv7'].data, 'wrong run or probes')
    require((b'bootloader\0' in rows['init'].data) == fastboot, 'wrong PID 1 return target')
    return usb_identity.check_init(rows['init'].data, tag)


def check_kms(kernel, syms):
    """The 7.3.9 display-only file operations must never load Adreno."""
    for driver, opened in (('msm_driver', 'msm_open'), ('msm_kms_driver', 'context_init')):
        pos = syms.get(driver, 0) - syms['_text']
        require(0 < pos <= len(kernel)-112 and pos % 8 == 0, 'missing KMS table')
        table = struct.unpack_from('<14Q', kernel, pos)
        for slot, name in ((1, opened), (2, 'msm_postclose'), (13, 'msm_gem_dumb_create')):
            require(syms['_text'] < table[slot] < syms['_text']+len(kernel)
                    and table[slot] == syms.get(name), 'wrong KMS callback '+name)


def check_bridge(kernel, syms):
    """Compare the linked AA551 state hooks with MSM DSI in this arm64 Image."""
    def table(name):
        offset = syms.get(name, 0) - syms['_text']
        # The first 16 pointers in 7.3.9 include all three state hooks.
        require(0 < offset <= len(kernel)-128 and offset % 8 == 0, 'missing bridge table')
        return struct.unpack_from('<16Q', kernel, offset)

    dsi = table('dsi_mgr_bridge_funcs')
    panel = table('aa551_mode_bridge_funcs')
    require(abs(syms['dsi_mgr_bridge_funcs'] - syms['aa551_mode_bridge_funcs']) >= 128,
            'overlapping bridge tables')
    for op in ('create', 'duplicate', 'destroy'):
        fn = syms.get(f'drm_atomic_helper_bridge_{op}_state', 0)
        require(0 < fn-syms['_text'] < len(kernel) and dsi.count(fn) == 1
                and panel[dsi.index(fn)] == fn, 'wrong AA551 bridge '+op+' callback')


def check_image(kernel, archive, dtb, config, symbols, release, *, panel=False, xorg=False, touch=False, replay=False, gpu=False):
    require(len(kernel) >= 64 and kernel[56:60] == b'ARMd', 'invalid arm64 Image')
    offset, size, flags = struct.unpack_from('<3Q', kernel, 8)
    require(offset == 0 and flags == 0xa and len(kernel) <= size <= LIMIT
            and b'Linux version '+release.encode()+b' ' in kernel, 'wrong arm64 Image or release')
    require(kernel.count(b'IKCFG_ST') == kernel.count(b'IKCFG_ED') == 1 and
            inflate(kernel.split(b'IKCFG_ST')[1].split(b'IKCFG_ED')[0], 2**20) == config,
            'kernel configuration mismatch')
    syms = {name: int(addr, 16) for addr, name in
            re.findall(r'^([0-9a-f]{16}) \w (\w+)$', symbols, re.M)}
    required = {'_text', '_end', 'astonc_dtb', '__initramfs_start', 'astonc_select',
                'astonc_bind', 'astonc_reset', 'astonc_arm_timer', 'astonc_deadline',
                'elf_format', 'compat_elf_format', '__kuser_cmpxchg', '__kuser_get_tls',
                'aarch32_el0_show', 'ksys_shmget', 'devtmpfs_init', 'psci_cpuidle_domain_probe',
                'rpmh_rsc_probe', 'clk_rpmh_probe', 'rpmhpd_probe', 'gcc_sm8550_probe', 'dwc3_qcom_probe',
                'snps_eusb2_hsphy_probe', 'eusb2_repeater_probe', 'acm_alloc_func'}
    if b'CONFIG_NVMEM_REBOOT_MODE=y\n' in config:
        required.update({'nvmem_reboot_mode_probe', 'nvmem_reboot_mode_write', 'reboot_mode_notify'})
    if panel:
        required.update({'panel_aa551_p_3_a0004_dsc_probe', 'panel_aa551_p_3_a0004_dsc_prepare',
                         'drm_mode_setcrtc', 'msm_gem_dumb_create', 'disp_cc_sm8550_probe'})
    if gpu:
        required.update({'gpu_cc_sm8550_probe', 'adreno_probe', 'msm_gpu_driver', 'a6xx_gmu_init'})
    if touch:
        required.update({'spi_geni_probe', 'syna_spi_probe', 'syna_dev_probe', 'syna_dev_isr',
                         'evdev_connect', 'uinput_ioctl'})
    if replay:
        require(not touch and xorg and not {'syna_dev_probe', 'syna_spi_probe', 'spi_geni_probe'} & syms.keys(),
                'unexpected touch controller in replay')
        required.update({'evdev_connect', 'uinput_ioctl'})
    if xorg:
        required.update({'unix_stream_connect', 'unix_create'})
        stream = io.BytesIO()
        kgzip.compress(io.BytesIO(archive), stream)
        archive = stream.getvalue()
    require(required <= syms.keys() and syms['_end']-syms['_text'] == size,
            'missing symbols or incorrect Image span')
    if panel:
        check_bridge(kernel, syms)
        check_kms(kernel, syms)
    for name, payload in (('astonc_dtb', dtb), ('__initramfs_start', archive)):
        pos = syms[name]-syms['_text']
        require(pos > 0 and kernel[pos:pos+len(payload)] == payload
                and kernel.count(payload) == 1, 'wrong embedded '+name)
