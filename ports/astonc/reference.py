"""Public Ace 3 reference sources. The comparison never selects a boot DTB."""
import hashlib
import json
from pathlib import Path


REVISION = '7bea433ed7afb882038233bc6bc161357e9fabf8'
DEFAULT = Path('downloads/public')/('astonc-'+REVISION[:12])
DTS = 'arch/arm64/boot/dts/qcom/'
PANEL = 'drivers/gpu/drm/panel/'
TOUCH = 'drivers/input/touchscreen/'
BASE = 'sm8550-oneplus-aston'
SOURCES = {
    DTS+BASE+'.dts': '9f4b9077656a39a8826662fcb7a1901e4f3ff7594453a505cadafc6140b5b444',
    DTS+BASE+'_12G.dts': 'e8b57d6548fc5ad33b09d351c0f9e3ac62806a235f42ae101418c5aa4927ea6a',
    DTS+BASE+'_16G_A14.dts': '62a8e89f0cfb3ef64d89ee16736a8f201cce8f5f36ee2b1985a8490b241e2e66',
    PANEL+'panel-aa551-mode-commands.h': '19293ed26791098683a7d45cfe0f47a314cf9d037af171af1d542d5a1427c06c',
    PANEL+'panel-aa551-p-3-a0004-dsc.c': '4e7c8dc8d1b4d815a276974837742992c4077d33efce0c7cf7a2d4fe22cdce77',
    TOUCH+'syna_tcm2.h': 'a54a7b3060a71017a30dca1556a5df4011e2d668f47126bfea9f6e6e3f483a65',
    TOUCH+'syna_tcm2_core.c': '9c0621c9f024f1c8c1590fa8d7fc832a8cc8e728a33ab7a7d2664f1e1064d4fd',
    TOUCH+'syna_tcm2_spi.c': 'bf5b995dafc7641f20165ee6e54d58f2b63b74c1d44909f46331d68294740a24',
}

# Measured on all three original 7.2 DTBs, including the zero-size placeholder.
LAYOUTS = {
    BASE: 'ed5c9b136bbbbcded21f6f172d4e860264fa6836790a1014b409a010010004c8',
    BASE+'_12G': 'ace26eca560f0c12cceabb871902cd2cee65f1c7393d6c44334876d550058feb',
    BASE+'_16G_A14': '511de22c54f395f254c43e36db22fadfc2008d00e5da6aba91356bca5fd26a86',
}


def read_sources(root):
    files = {}
    for name, digest in SOURCES.items():
        path = root/name
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 1024**2:
            raise ValueError('missing or invalid reference file '+name)
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('wrong reference SHA-256 for '+name)
        files[path.name] = data.decode()
    return files


def layout(tree):
    memory = [n for n in tree.root.children.values() if n.props.get('device_type') == b'memory\0']
    reserved = tree.node('/reserved-memory').children.values()
    records = sorted((n.path, n.u32s('reg'), 'no-map' in n.props, n.enabled)
                     for n in [*memory, *reserved])
    return hashlib.sha256(json.dumps(records, separators=(',', ':')).encode()).hexdigest()


def check_tree(tree, variant):
    """Check the effective tree, including disabled buses and phandles."""
    if (tree.root.strings('model') != ('OnePlus Ace 3',) or
            tree.root.strings('compatible') != ('oneplus,aston', 'qcom,sm8550') or
            tree.root.u32s('qcom,msm-id') != (519, 0x20000, 519, 0x10000, 536, 0x20000, 536, 0x10000) or
            tree.root.u32s('qcom,board-id') != (0x10008, 0)):
        raise ValueError('unexpected reference board')
    if variant not in LAYOUTS or layout(tree) != LAYOUTS[variant]:
        raise ValueError('memory or reservation mismatch for '+variant)

    def active(compatible):
        nodes = [n for n in tree.nodes.values() if n.enabled and 'compatible' in n.props
                 and compatible in n.strings('compatible')]
        if len(nodes) != 1:
            raise ValueError('expected one active '+compatible)
        return nodes[0]

    tlmm, = active('qcom,sm8550-tlmm').u32s('phandle')
    panel = active('panel,aa551-p-3-a0004-dsc')
    if panel.parent.name != 'dsi@ae94000' or panel.u32s('reset-gpios') != (tlmm, 133, 1):
        raise ValueError('unexpected DSI panel wiring')
    touch = active('synaptics,tcm-spi-hbp')
    if (touch.parent.name != 'spi@a90000' or touch.u32s('reg') != (0,) or
            touch.u32s('spi-max-frequency') != (19000000,) or
            touch.u32s('touchpanel,panel-coords') != (20224, 44480) or
            touch.u32s('interrupt-parent') != (tlmm,) or touch.u32s('interrupts') != (25, 0x2008) or
            touch.u32s('synaptics,irq-gpio') != (tlmm, 25, 0x2008) or
            touch.u32s('synaptics,reset-gpio') != (tlmm, 24, 0)):
        raise ValueError('unexpected SPI touch configuration')
    for name in ('qcom,adreno-43050a01', 'qcom,sm8550-snps-eusb2-phy', 'qcom,pm8550b-eusb2-repeater'):
        active(name)
    usb = active('qcom,sm8550-dwc3')
    if (usb.strings('dr_mode') != ('peripheral',) or 'usb-role-switch' in usb.props
            or usb.strings('maximum-speed') != ('high-speed',)):
        raise ValueError('unexpected USB role or link speed')
    for node in tree.nodes.values():
        if not node.enabled:
            continue
        if node.name.startswith(('smp2p-modem', 'ufshc@', 'pcie@', 'ipa@', 'remoteproc@',
                                 'bluetooth', 'wifi@', 'wcn7850-pmu', 'sn-nci@')):
            raise ValueError('unexpected active device '+node.path)
        if node.name.startswith('rmtfs-region@') and 'compatible' in node.props:
            raise ValueError('modem service binding still present')


def comparison_dts(text):
    """Reduce only the pinned base file. Both memory overrides include this file."""
    # Restrict the experiment to SoC, power, display, SPI and USB. In particular
    # 7.3.9 has neither the reference's pcieport0 nor its cci1_i2c1 label.
    for start, end in (
        ('\twcd938x: audio-codec {', '\tgpio-keys {'),
        ('\tbat: battery {', '\treserved_memory: reserved-memory {'),
        ('\tlpi_i2c1 {', '\n};\n'),
        ('&ipa {', '&gpu {'),
        ('&remoteproc_adsp {', '&tlmm {'),
        ('&ufs_mem_hc {', '&usb_1 {'),
        ('&usb_1_dwc3_hs {', '&usb_1_hsphy {'),
        ('&usb_dp_qmpphy_out {', '&xo_board {'),
        ('&pcie0 {', '&spi4 {'),
    ):
        first = text.index(start)
        text = text[:first]+text[text.index(end, first):]
    text = text[:text.index('&videocc {')]
    # Keep the entire no-map reservation. Omit its modem service binding.
    return text+"""
&rmtfs_mem {
    /delete-property/ compatible;
    /delete-property/ qcom,client-id;
    /delete-property/ qcom,vmid;
};
&{/smp2p-modem} { status = "disabled"; };
&usb_1 {
    /delete-property/ usb-role-switch;
    dr_mode = "peripheral";
    maximum-speed = "high-speed";
};
"""


def panel_source(text):
    # drm_bridge_attach() calls atomic_create_state via the private object
    # initializer in 7.3.9. The old atomic_reset hook must be migrated.
    reset = '.atomic_reset = drm_atomic_helper_bridge_reset,'
    create = '.atomic_create_state = drm_atomic_helper_bridge_create_state,'
    # One slice per packet is already the default on this MSM DSI host.
    packet = 'ctx->dsi->dsc_slice_per_pkt = 1;'
    lines = text.splitlines(keepends=True)
    if ('MIPI_DSI_MODE_DSC_ALL_SLICES_IN_PKT' in text or '.atomic_create_state' in text or
            sum(line.strip() == reset for line in lines) != 1 or
            sum(line.strip().startswith(packet) for line in lines) != 1):
        raise ValueError('unexpected AA551 bridge or DSC interface')
    return ''.join(line.replace(reset, create) for line in lines if not line.strip().startswith(packet))
