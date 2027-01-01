#!/usr/bin/env python3
"""Offline board checks for the OnePlus 6T DTBs, IKCONFIG and modules."""
from dataclasses import dataclass, replace
import re
import stat
import zlib

from shared import fdt
import bluetooth739
import camera739
from image import sha
import hardware
import linux739
import wcn739
import moduleinfo
import packages
import sensors

IKCFG_START = b'IKCFG_ST\x1f\x8b'
IKCFG_END = b'IKCFG_ED'
IKCFG_LIMIT = 8 * 1024 * 1024
BOARD_MODEL = 'OnePlus 6T'
BOARD_COMPATIBLE = ('oneplus,fajita', 'qcom,sdm845')
BOARD_ID = (8, 0, 18801, 41)
GPU_GMU, GPU_SQE, GPU_ZAP = hardware.BASE_FW
QUALCOMM = hardware.QUALCOMM
ADSP = QUALCOMM + 'adsp.mbn'
ADSP_R = QUALCOMM + 'adspr.jsn'
ADSP_UA = QUALCOMM + 'adspua.jsn'
SLPI = QUALCOMM + 'slpi.mbn'
SLPI_R = QUALCOMM + 'slpir.jsn'
SLPI_UA = QUALCOMM + 'slpius.jsn'
CDSP = QUALCOMM + 'cdsp.mbn'
IPA = QUALCOMM + 'ipa_fws.mbn'
BASEBAND = tuple(QUALCOMM + name
                 for name in ('mba.mbn', 'modem.mbn', 'modemr.jsn', 'modemuw.jsn'))
WLANMDSP = QUALCOMM + 'wlanmdsp.mbn'
TFA_FIRMWARE = 'lib/firmware/tfa98xx.cnt'
WIRELESS_FIRMWARE = (
    hardware.WCN + 'board-2.bin.zst',
    hardware.WCN + 'firmware-5.bin.zst',
    *hardware.REGDB,
)
REMOTE_NODES = (
    ('/remoteproc-adsp', 'qcom,sdm845-adsp-pas', ADSP),
    ('/remoteproc-cdsp', 'qcom,sdm845-cdsp-pas', CDSP),
    ('/soc@0/remoteproc@5c00000', 'qcom,sdm845-slpi-pas', SLPI),
)
DISABLED_73_NODES = (
    ('/soc@0/ipa@1e40000', 'qcom,sdm845-ipa'),
    ('/soc@0/remoteproc@4080000', 'qcom,sdm845-mss-pil'),
    ('/soc@0/wifi@18800000', 'qcom,wcn3990-wifi'),
    ('/soc@0/geniqup@8c0000/serial@898000', 'qcom,geni-uart'),
    ('/soc@0/geniqup@8c0000/serial@898000/bluetooth', 'qcom,wcn3990-bt'),
)
SENSOR_MODULES = tuple(line.removeprefix('/modules/').removesuffix('.ko')
                       for line in sensors.MODULES.decode('ascii').splitlines())
POWER_MODULES = tuple(packages.POWER_MODULES)
FAJITA_MODULES = frozenset(('fajita_ams641rw', 'fajita_panel_state',
                            'fajita_vibra', 'fajita_apds', 'fajita_accel'))
INDEPENDENT_MODULES = FAJITA_MODULES | frozenset((
    'algif_hash', 'uinput', 'fastrpc', 'gpi', 'rmi_core', 'bq27xxx_battery', 'overlay',
    *POWER_MODULES,
))

# Every selected in-kernel .ko maps to the Kconfig option that builds it.
MODULE_CONFIG = {
    **camera739.CONFIG,
    'gpi': 'QCOM_GPI_DMA',
    'rmi_core': 'RMI4_CORE',
    'rmi_i2c': 'RMI4_I2C',
    'bq27xxx_battery': 'BATTERY_BQ27XXX',
    'bq27xxx_battery_i2c': 'BATTERY_BQ27XXX_I2C',
    'uinput': 'INPUT_UINPUT',
    'algif_hash': 'CRYPTO_USER_API_HASH',
    'qcom-spmi-rradc': 'QCOM_SPMI_RRADC',
    'qcom_smbx': 'CHARGER_QCOM_SMB2',
    'qrtr': 'QRTR',
    'qrtr-smd': 'QRTR_SMD',
    'qcom_glink_smem': 'RPMSG_QCOM_GLINK_SMEM',
    'qcom_sysmon': 'QCOM_SYSMON',
    'qcom_q6v5': 'QCOM_Q6V5_COMMON',
    'qcom_common': 'QCOM_RPROC_COMMON',
    'qcom_pil_info': 'QCOM_PIL_INFO',
    'qcom_q6v5_pas': 'QCOM_Q6V5_PAS',
    'lpasscc-sdm845': 'SDM_LPASSCC_845',
    'q6core': 'SND_SOC_QDSP6_CORE',
    'q6afe': 'SND_SOC_QDSP6_AFE',
    'snd-q6dsp-common': 'SND_SOC_QDSP6_COMMON',
    'q6afe-dai': 'SND_SOC_QDSP6_AFE_DAI',
    'q6afe-clocks': 'SND_SOC_QDSP6_AFE_CLOCKS',
    'q6asm': 'SND_SOC_QDSP6_ASM',
    'q6adm': 'SND_SOC_QDSP6_ADM',
    'q6routing': 'SND_SOC_QDSP6_ROUTING',
    'q6asm-dai': 'SND_SOC_QDSP6_ASM_DAI',
    'q6voice-common': 'SND_SOC_QDSP6_Q6VOICE',
    'q6cvp': 'SND_SOC_QDSP6_Q6VOICE',
    'q6mvm': 'SND_SOC_QDSP6_Q6VOICE',
    'q6cvs': 'SND_SOC_QDSP6_Q6VOICE',
    'q6voice': 'SND_SOC_QDSP6_Q6VOICE',
    'q6voice-dai': 'SND_SOC_QDSP6_Q6VOICE_DAI',
    'slim-qcom-ngd-ctrl': 'SLIM_QCOM_NGD_CTRL',
    'regmap-slimbus': 'REGMAP_SLIMBUS',
    'wcd934x': 'MFD_WCD934X',
    'gpio-wcd934x': 'GPIO_WCD934X',
    'snd-soc-wcd-mbhc': 'SND_SOC_WCD_MBHC',
    'snd-soc-wcd-classh': 'SND_SOC_WCD_CLASSH',
    'snd-soc-wcd-common': 'SND_SOC_WCD_COMMON',
    'snd-soc-wcd934x': 'SND_SOC_WCD934X',
    'snd-soc-tfa98xx': 'SND_SOC_TFA98XX',
    'snd-soc-qcom-common': 'SND_SOC_QCOM_COMMON',
    'soundwire-bus': 'SOUNDWIRE',
    'snd-soc-qcom-sdw': 'SND_SOC_QCOM_SDW',
    'snd-soc-rl6231': 'SND_SOC_RL6231',
    'snd-soc-rt5663': 'SND_SOC_RT5663',
    'snd-soc-sdm845': 'SND_SOC_SDM845',
    'reset-qcom-pdc': 'RESET_QCOM_PDC',
    'qcom_q6v5_mss': 'QCOM_Q6V5_MSS',
    'ipa': 'QCOM_IPA', 'rmnet': 'RMNET',
    'rfkill': 'RFKILL',
    'ecc': 'CRYPTO_ECC',
    'ecdh_generic': 'CRYPTO_ECDH',
    'bluetooth': 'BT',
    'btbcm': 'BT_BCM',
    'btqca': 'BT_QCA',
    'hci_uart': 'BT_HCIUART',
    'cfg80211': 'CFG80211',
    'libarc4': 'CRYPTO_LIB_ARC4',
    'mac80211': 'MAC80211',
    'ath': 'ATH_COMMON',
    'ath10k_core': 'ATH10K',
    'pwrseq-qcom-wcn': 'POWER_SEQUENCING_QCOM_WCN',
    'ath10k_snoc': 'ATH10K_SNOC',
    'fastrpc': 'QCOM_FASTRPC',
    'overlay': 'OVERLAY_FS',
}

# Selected modules that bind a concrete, enabled DT node.
OF_BINDINGS = (
    *camera739.BINDINGS,
    ('rmi_i2c', '/soc@0/geniqup@ac0000/i2c@a90000/synaptics-rmi4-i2c@20',
     'syna,rmi4-i2c'),
    ('bq27xxx_battery_i2c',
     '/soc@0/geniqup@ac0000/i2c@a88000/bq27441-battery@55', 'ti,bq27411'),
    ('qcom-spmi-rradc', '/soc@0/spmi@c440000/pmic@2/adc@4500',
     'qcom,pmi8998-rradc'),
    ('qcom_smbx', '/soc@0/spmi@c440000/pmic@2/charger@1000',
     'qcom,pmi8998-charger'),
    ('snd-soc-sdm845', '/sound', 'qcom,sdm845-sndcard'),
    ('snd-soc-tfa98xx', '/soc@0/geniqup@8c0000/i2c@890000/tfa9894@34',
     'nxp,tfa9894'),
    ('qcom_q6v5_pas', '/remoteproc-adsp', 'qcom,sdm845-adsp-pas'),
    ('qcom_q6v5_pas', '/remoteproc-cdsp', 'qcom,sdm845-cdsp-pas'),
    ('qcom_q6v5_pas', '/soc@0/remoteproc@5c00000', 'qcom,sdm845-slpi-pas'),
    ('fastrpc', '/soc@0/remoteproc@5c00000/glink-edge/fastrpc', 'qcom,fastrpc'),
    ('qcom_q6v5_mss', '/soc@0/remoteproc@4080000', 'qcom,sdm845-mss-pil'),
    ('ipa', '/soc@0/ipa@1e40000', 'qcom,sdm845-ipa'),
    ('pwrseq-qcom-wcn', '/wcn3990-pmu', 'qcom,wcn3990-pmu'),
    ('hci_uart', bluetooth739.UART+'/bluetooth', 'qcom,wcn3990-bt'),
    ('ath10k_snoc', '/soc@0/wifi@18800000', 'qcom,wcn3990-wifi'),
    ('reset-qcom-pdc', '/soc@0/reset-controller@b2e0000', 'qcom,sdm845-pdc-global'),
    ('fajita_vibra', '/soc@0/spmi@c440000/pmic@3/haptics@c000', 'qcom,spmi-haptics'),
)


def _fail(message):
    raise ValueError(message)


@dataclass(frozen=True)
class Mode:
    release: str
    info: dict | None
    ams: bool
    panel_state: bool
    haptics: bool
    kernel_power: bool
    nl80211: bool = False
    storage_board: bool = False
    bt_stack: bool = False
    bluetooth: bool = False
    overlay: bool = False

    @property
    def wcn_board(self):
        # Config and DTB describe the platform. Only the selected stage
        # below can include radio modules, firmware or an IPA group.
        return self.storage_board or bool(self.wcn)

    @property
    def hardware(self):
        return self.info is not None

    @property
    def desktop(self):
        return bool(self.info and self.info.get('desktop'))

    @property
    def embedded(self):
        return bool(self.info and self.info.get('embedded'))

    @property
    def resident(self):
        return bool(self.info and self.info.get('resident'))

    @property
    def wifi(self):
        return bool(self.info and self.info.get('wifi') is True)

    @property
    def check(self):
        return self.info.get('modem_check') if self.info else None

    @property
    def wcn(self):
        return self.info.get('wcn739') if self.info else None

    @property
    def ipa_present(self):
        return bool(self.info and (self.info.get('modem_ipa') is True or self.check or self.wcn))

    @property
    def baseband(self):
        return self.wifi or self.wcn in wcn739.POWERED or self.check in hardware.POWER_CHECKS

    @property
    def wlanmdsp(self):
        return self.wifi or self.wcn in wcn739.FIRMWARE or self.check == 'host-wlfw'

    @property
    def wireless_stack(self):
        return self.wifi or self.wcn in wcn739.WLAN_MODULES

    @property
    def usb_network(self):
        return bool(self.info and self.info.get('usb_network') is True)

    @property
    def power_modules(self):
        return self.resident or self.kernel_power

    def describe(self):
        flags = []
        if not self.hardware:
            flags.append('no hardware pack')
        else:
            for key, label in (('desktop', 'desktop'), ('embedded', 'embedded'),
                               ('resident', 'resident')):
                if self.info.get(key):
                    flags.append(label)
            if self.wifi:
                flags.append('wifi')
            if self.check:
                flags.append('modem_check=' + str(self.check))
            if self.ipa_present:
                flags.append('ipa')
            for key in ('usb_network', 'acoustic_check'):
                if self.info.get(key) is True:
                    flags.append(key.removesuffix('_check'))
        return self.release + (' [' + ', '.join(flags) + ']' if flags else '')


def mode_for(release, info=None, *, ams=False, panel_state=False, haptics=False,
             kernel_power=False, nl80211=False, overlay=False):
    if release not in (linux739.LEGACY_RELEASE, linux739.RELEASE):
        _fail(f'unsupported kernel release {release!r}')
    if info is not None and not isinstance(info, dict):
        _fail('board: hardware metadata must be a mapping or None')
    if not isinstance(ams, bool) or not isinstance(panel_state, bool) or \
            not isinstance(haptics, bool) or not isinstance(kernel_power, bool) or \
            not isinstance(overlay, bool):
        _fail('board: driver selection flags must be booleans')
    mode = Mode(release, info, ams, panel_state, haptics, kernel_power, nl80211, overlay=overlay)
    if overlay and (release != linux739.RELEASE or not mode.desktop or (mode.resident and mode.wcn != 'daily') or
                    (mode.wcn and mode.wcn != 'daily') or nl80211 or mode.info.get('camera')):
        _fail('overlay requires an offline RAM or daily 7.3.9 desktop')
    if info and 'camera_flash' in info and not (info.get('camera') is True and info['camera_flash'] is True):
        _fail('flash requires the camera module group')
    if info and 'camera' in info and not (info['camera'] is True and release == linux739.RELEASE and
            mode.desktop and not (mode.resident or mode.wcn or nl80211 or info.get('storage_survey'))):
        _fail('camera requires an isolated offline 7.3.9 RAM desktop')
    if info and 'wcn739' in info and (release != linux739.RELEASE or not mode.desktop or
            (mode.resident and not wcn739.resident(info)) or nl80211 or mode.wcn not in tuple(wcn739.STAGES)):
        _fail('invalid WCN739 board mode')
    if type(nl80211) is not bool or (nl80211 and (release != linux739.RELEASE or not mode.desktop or
            mode.resident or not panel_state or kernel_power or haptics)):
        _fail('nl80211 is limited to an isolated 7.3.9 RAM desktop')
    if release == linux739.RELEASE:
        if not isinstance(info, dict):
            _fail('7.3.9 requires the paired offline desktop or dedicated hardware pack')
        if info.get('desktop') is True:
            if info.get('mcompositor') is not True:
                _fail('7.3.9 desktop requires the paired offline compositor')
        elif info.get('mcompositor') is not None:
            _fail('7.3.9 non-desktop hardware cannot include the compositor')
        if info.get('wifi') is not False:
            _fail('7.3.9 offline RAM must disable wireless')
        if any(info.get(key) for key in
               ('modem_check', 'usb_network', 'acoustic_check', 'embedded', 'manual_wifi',
                'modem_ipa', 'host_recheck', 'wifi_scan_only', 'wifi_driver_only',
                'wifi_connection_only', 'station_events')):
            _fail('7.3.9 offline RAM forbids modem, USB network and embedded modes')
        if not ams:
            _fail('7.3.9 requires the external AMS641RW panel driver')
    elif mode.embedded and (mode.wifi or mode.check or mode.usb_network):
        _fail('embedded hardware cannot combine wireless or modem tests')
    if mode.check is not None and not isinstance(mode.check, str):
        _fail('board: invalid modem_check value')
    return mode


def extract_config(image):
    if not isinstance(image, (bytes, bytearray, memoryview)):
        _fail('kernel: expected decompressed Image.gz bytes')
    image = bytes(image)
    starts = image.count(IKCFG_START)
    ends = image.count(IKCFG_END)
    if starts != 1 or ends != 1:
        _fail(f'kernel IKCONFIG: expected one start and end marker, found {starts}/{ends}')
    start = image.index(IKCFG_START)
    end = image.index(IKCFG_END)
    if start >= end:
        _fail('kernel IKCONFIG: end marker precedes start marker')
    payload = image[start + len(b'IKCFG_ST'):end]
    stream = zlib.decompressobj(31)
    try:
        data = stream.decompress(payload, IKCFG_LIMIT + 1)
    except zlib.error as error:
        _fail(f'kernel IKCONFIG: invalid gzip stream: {error}')
    if len(data) > IKCFG_LIMIT or not stream.eof or stream.unused_data or \
            stream.unconsumed_tail:
        _fail('kernel IKCONFIG: oversized or trailing gzip data')
    if not data:
        _fail('kernel IKCONFIG: empty configuration')
    return data


def parse_config(data):
    if not isinstance(data, (bytes, bytearray, memoryview)):
        _fail('kernel config: expected bytes')
    data = bytes(data)
    values = {}
    for number, raw in enumerate(data.splitlines(), 1):
        try:
            line = raw.decode('ascii').strip()
        except UnicodeDecodeError:
            _fail(f'kernel config line {number}: non-ASCII data')
        if not line:
            continue
        if line.startswith('#'):
            match = re.fullmatch(r'# CONFIG_([A-Za-z0-9_]+) is not set', line)
            if match:
                key = match[1]
                if key in values:
                    _fail(f'kernel config line {number}: duplicate CONFIG_{key}')
                values[key] = 'n'
            continue
        match = re.fullmatch(r'CONFIG_([A-Za-z0-9_]+)=(.*)', line)
        if not match:
            _fail(f'kernel config line {number}: malformed line')
        key, value = match.groups()
        if key in values:
            _fail(f'kernel config line {number}: duplicate CONFIG_{key}')
        values[key] = value
    if not values:
        _fail('kernel config: no CONFIG_ entries')
    return values


def _expected_config(mode):
    expected = {
        'IKCONFIG': 'y', 'IKCONFIG_PROC': 'y', 'MODVERSIONS': ('n', None),
        'ARM64': 'y', 'MODULES': 'y', 'QCOM_GPI_DMA': 'm', 'QCOM_FASTRPC': 'm',
        'ARM64_4K_PAGES': 'y', 'ARM64_16K_PAGES': ('n', None),
        'ARM64_64K_PAGES': ('n', None),
        'COMPAT': 'y', 'KUSER_HELPERS': 'y', 'COMPAT_BINFMT_ELF': 'y',
        'DRM': 'y', 'DRM_MSM': 'y', 'DRM_MSM_DSI': 'y', 'DRM_MSM_DPU': 'y',
        'DRM_MSM_MDSS': 'y', 'DRM_PANEL': 'y', 'DRM_FBDEV_EMULATION': 'y',
        'USB': 'y', 'USB_DWC3': 'y', 'USB_DWC3_QCOM': 'y', 'USB_GADGET': 'y',
        'USB_CONFIGFS': 'y', 'USB_CONFIGFS_ACM': 'y',
        'USB_CONFIGFS_ECM': 'y', 'USB_CONFIGFS_RNDIS': 'y',
        'USB_ROLE_SWITCH': 'y',
        'TYPEC': 'y', 'TYPEC_QCOM_PMIC': 'm', 'EXTCON': 'y',
        'INPUT_TOUCHSCREEN': 'y', 'RMI4_F12': 'y', 'RMI4_2D_SENSOR': 'y',
        'POWER_SUPPLY': 'y', 'REGULATOR_QCOM_RPMH': 'y',
    }
    if mode.info and mode.info.get('camera_flash'):
        expected['LEDS_CLASS_FLASH'] = 'y'
    if mode.hardware:
        expected.update({'SND_SOC': 'y', 'SND_SOC_QCOM': 'm',
                         'SND_SOC_QDSP6': 'm', 'SLIMBUS': 'y'})
    if mode.release == linux739.LEGACY_RELEASE:
        expected.update({
            'DRM_PANEL_SAMSUNG_S6E3FC2X01': 'y',
            'SND_SOC_WCD_COMMON': ('n', None),
            'REGULATOR_QCOM_REFGEN': 'm',
            'INPUT_QCOM_SPMI_HAPTICS': 'm',
        })
    else:
        expected.update({
            'DRM_PANEL_SAMSUNG_S6E3FC2X01': 'n',
            'SND_SOC_WCD_COMMON': 'm',
            'REGULATOR_QCOM_REFGEN': 'y',
            'INPUT_QCOM_PMI8998_HAPTICS': 'n',
            'CPU_IDLE_GOV_TEO': 'y', 'CPU_IDLE_GOV_MENU': ('n', None),
            'QCOM_IPA': ('n', None), 'QCOM_Q6V5_MSS': ('n', None),
            'ATH10K': ('n', None), 'ATH10K_SNOC': ('n', None),
            'SCSI': 'y', 'BLK_DEV_SD': 'y', 'EFI_PARTITION': 'y',
            'SCSI_UFSHCD': 'y', 'SCSI_UFSHCD_PLATFORM': 'y', 'SCSI_UFS_QCOM': 'y',
            'PHY_QCOM_QMP': 'y', 'PHY_QCOM_QMP_UFS': 'y',
            'F2FS_FS': 'y', 'FS_ENCRYPTION': 'y', 'FS_ENCRYPTION_INLINE_CRYPT': 'y',
            'BLK_INLINE_ENCRYPTION': 'y', 'SCSI_UFS_CRYPTO': 'y',
        })
    if mode.overlay:
        expected.update({'OVERLAY_FS': 'm', 'EXT4_FS': 'y', 'BLK_DEV_LOOP': 'y', 'TMPFS': 'y'})
    if mode.wcn_board:
        expected.update({MODULE_CONFIG[name[:-3]]: 'm' for name in wcn739.MODULES})
    return expected


def verify_config_values(values, mode):
    if not isinstance(values, dict):
        _fail('kernel config: expected mapping')
    for key, wanted in sorted(_expected_config(mode).items()):
        allowed = wanted if isinstance(wanted, tuple) else (wanted,)
        actual = values.get(key)
        if actual not in allowed:
            accepted = '/'.join('<unset>' if value is None else value for value in allowed)
            _fail(f'{mode.describe()}: CONFIG_{key}='
                  f'{actual if actual is not None else "<unset>"}, expected {accepted}')


def _node(tree, path):
    node = tree.nodes.get(path)
    if node is None:
        _fail(f'DTB: missing required node {path}')
    return node


def _disabled_ancestor(node):
    current = node
    while current is not None:
        if current.status not in (None, 'okay', 'ok'):
            return current
        current = current.parent
    return None


def _require_enabled(node, purpose):
    if not node.enabled:
        blocker = _disabled_ancestor(node)
        if blocker is node:
            _fail(f'DTB node {node.path}: {purpose} must be enabled '
                  f'(status={node.status!r})')
        _fail(f'DTB node {node.path}: {purpose} must be enabled, '
              f'ancestor {blocker.path if blocker else "/"} is disabled')


def _require_compatible(node, compatible):
    values = node.strings('compatible')
    if compatible not in values:
        _fail(f'DTB node {node.path}: compatible {list(values)!r} missing {compatible!r}')
    return values


def _validate_firmware_name(node):
    values = node.strings('firmware-name')
    for value in values:
        if not value or value.startswith('/') or '..' in value.split('/'):
            _fail(f'DTB node {node.path}: invalid firmware-name {value!r}')
    return values


def _dtb_firmware(path):
    return path.removeprefix('lib/firmware/')


def _require_firmware_name(node, expected):
    values = _validate_firmware_name(node)
    if tuple(values) != tuple(expected):
        _fail(f'DTB node {node.path}: firmware-name {list(values)!r}, '
              f'expected {list(expected)!r}')
    return values


def _check_dtb_nodes(tree, mode):
    root = tree.root
    if root.strings('model') != (BOARD_MODEL,):
        _fail(f'DTB /: model {list(root.strings("model"))!r}, expected [{BOARD_MODEL!r}]')
    compatible = root.strings('compatible')
    for item in BOARD_COMPATIBLE:
        if item not in compatible:
            _fail(f'DTB /: compatible {list(compatible)!r} missing {item!r}')
    board_id = root.u32s('qcom,board-id')
    if board_id != BOARD_ID:
        _fail(f'DTB /: qcom,board-id {list(board_id)!r}, expected {list(BOARD_ID)!r}')

    gpu = _node(tree, '/soc@0/gpu@5000000')
    _require_enabled(gpu, 'Adreno GPU')
    _require_compatible(gpu, 'qcom,adreno-630.2')
    gmu = _node(tree, '/soc@0/gmu@506a000')
    _require_enabled(gmu, 'Adreno GMU')
    _require_compatible(gmu, 'qcom,adreno-gmu-630.2')
    _require_compatible(gmu, 'qcom,adreno-gmu')
    zap = _node(tree, '/soc@0/gpu@5000000/zap-shader')
    _require_enabled(zap, 'GPU ZAP shader')
    _require_firmware_name(zap, (_dtb_firmware(GPU_ZAP),))

    for path, compatible_name, firmware in REMOTE_NODES:
        node = _node(tree, path)
        _require_enabled(node, compatible_name)
        _require_compatible(node, compatible_name)
        _require_firmware_name(node, (_dtb_firmware(firmware),))

    panel_path = '/soc@0/display-subsystem@ae00000/dsi@ae94000/panel@0'
    panel = _node(tree, panel_path)
    _require_enabled(panel, 'display panel')
    expected_panel = 'samsung,s6e3fc2x01-ams641rw' if mode.ams else 'samsung,s6e3fc2x01'
    panel_compat = panel.strings('compatible')
    if panel_compat != (expected_panel,):
        _fail(f'DTB node {panel_path}: compatible {list(panel_compat)!r}, '
              f'expected [{expected_panel!r}]')

    touch = _node(tree, '/soc@0/geniqup@ac0000/i2c@a90000/synaptics-rmi4-i2c@20')
    _require_enabled(touch, 'touch controller')
    _require_compatible(touch, 'syna,rmi4-i2c')
    touch_range = _node(tree,
        '/soc@0/geniqup@ac0000/i2c@a90000/synaptics-rmi4-i2c@20/rmi4-f12@12')
    _require_enabled(touch_range, 'touch range node')
    if mode.release == linux739.LEGACY_RELEASE:
        if 'syna,clip-x-high' not in touch_range.props:
            _fail(f'DTB node {touch_range.path}: missing property syna,clip-x-high')
        if touch_range.u32s('syna,clip-x-high') != (1079,):
            _fail(f'DTB node {touch_range.path}: syna,clip-x-high must be [1079]')
    elif 'syna,clip-x-high' in touch_range.props:
        _fail(f'DTB node {touch_range.path}: unexpected 7.3.9 property syna,clip-x-high')
    if 'syna,clip-y-high' not in touch_range.props:
        _fail(f'DTB node {touch_range.path}: missing property syna,clip-y-high')
    if touch_range.u32s('syna,clip-y-high') != (2339,):
        _fail(f'DTB node {touch_range.path}: syna,clip-y-high must be [2339]')

    sound = _node(tree, '/sound')
    _require_enabled(sound, 'sound card')
    _require_compatible(sound, 'qcom,sdm845-sndcard')
    routing = sound.strings('audio-routing')
    for route in ('RX_BIAS', 'MCLK'):
        if route not in routing:
            _fail(f'DTB node /sound: audio-routing {list(routing)!r} missing {route!r}')

    if mode.release == linux739.LEGACY_RELEASE or mode.wcn_board:
        ipa_path = '/soc@0/ipa@1e40000'
        if mode.ipa_present or mode.storage_board:
            ipa = _node(tree, ipa_path)
            _require_enabled(ipa, 'IPA')
            _require_compatible(ipa, 'qcom,sdm845-ipa')
            _require_firmware_name(ipa, (_dtb_firmware(IPA),))
        mss_path = '/soc@0/remoteproc@4080000'
        if mode.check is not None or mode.wifi or mode.wcn_board:
            mss = _node(tree, mss_path)
            _require_enabled(mss, 'modem remoteproc')
            _require_compatible(mss, 'qcom,sdm845-mss-pil')
            _require_firmware_name(mss, (_dtb_firmware(BASEBAND[0]),
                                         _dtb_firmware(BASEBAND[1])))
        wifi_path = '/soc@0/wifi@18800000'
        if mode.wifi or mode.wcn_board:
            wifi = _node(tree, wifi_path)
            _require_enabled(wifi, 'WLAN')
            _require_compatible(wifi, 'qcom,wcn3990-wifi')
        if mode.wcn_board:
            if ipa.strings('qcom,gsi-loader') != ('self',):
                _fail('IPA requires the host firmware loader')
            if (wifi.strings('qcom,calibration-variant') != ('oneplus_sdm845',) or
                    wifi.props.get('qcom,snoc-host-cap-8bit-quirk') != b''):
                _fail('unexpected WCN3990 board variant or SNOC capabilities')
            pmu = _node(tree, '/wcn3990-pmu')
            _require_enabled(pmu, 'WCN3990 power sequencer')
            _require_compatible(pmu, 'qcom,wcn3990-pmu')
            xo = _node(tree, '/wcn3990-pmu/regulators/ldo1')
            if wifi.u32s('vdd-1.8-xo-supply') != xo.u32s('phandle'):
                _fail('wrong WCN3990 XO regulator')
    if mode.release == linux739.RELEASE:
        for path, compatible_name in DISABLED_73_NODES:
            if mode.wcn_board and compatible_name in ('qcom,sdm845-ipa', 'qcom,sdm845-mss-pil', 'qcom,wcn3990-wifi'):
                continue
            node = _node(tree, path)
            _require_compatible(node, compatible_name)
            if mode.bluetooth and path in (bluetooth739.UART, bluetooth739.UART+'/bluetooth'):
                _require_enabled(node, 'WCN3990 Bluetooth')
                continue
            if node.enabled:
                _fail(f'DTB node {path}: 7.3.9 offline RAM must leave it disabled')
        refgen = _node(tree, '/soc@0/regulator@ff1000')
        _require_enabled(refgen, 'SDM845 reference supply')
        _require_compatible(refgen, 'qcom,sdm845-refgen-regulator')
        for path, compatible_name, purpose in (
                ('/soc@0/ufshc@1d84000', 'qcom,sdm845-ufshc', 'UFS host'),
                ('/soc@0/phy@1d87000', 'qcom,sdm845-qmp-ufs-phy', 'UFS PHY')):
            node = _node(tree, path)
            _require_enabled(node, purpose)
            _require_compatible(node, compatible_name)


def verify_dtb(dtb, *, release, info=None, ams=False):
    tree = fdt.parse(dtb)
    _check_dtb_nodes(tree, mode_for(release, info, ams=ams))
    return tree


def check_remoteproc(dtb):
    """Check ADSP, CDSP and SLPI nodes by path, compatible and firmware list."""
    tree = fdt.parse(dtb)
    for path, compatible_name, firmware in REMOTE_NODES:
        node = _node(tree, path)
        _require_enabled(node, compatible_name)
        _require_compatible(node, compatible_name)
        _require_firmware_name(node, (_dtb_firmware(firmware),))
    return tree


def _available(tree, records):
    if tree is None:
        _fail('board: verified boot tree required')
    files = {name: entry.data for name, entry in tree.rows.items()
             if stat.S_ISREG(entry.mode)}
    for name, data in records:
        if name in files:
            _fail(f'board: duplicate verified file {name}')
        files[name] = data
    return files


def _require_firmware(files, path, mode, what):
    if path not in files:
        _fail(f'{mode.describe()}: missing {what} firmware {path}')


def _forbid_firmware(files, path, mode, what):
    if path in files:
        _fail(f'{mode.describe()}: unexpected {what} firmware {path}')


def _check_firmware(mode, files):
    if mode.hardware:
        for path, what in ((GPU_GMU, 'GPU GMU'), (GPU_SQE, 'GPU SQE'),
                           (GPU_ZAP, 'GPU ZAP'), (ADSP, 'ADSP'),
                           (ADSP_R, 'ADSP'), (ADSP_UA, 'ADSP'),
                           (TFA_FIRMWARE, 'TFA amplifier')):
            _require_firmware(files, path, mode, what)
        if mode.desktop:
            for path in (SLPI, SLPI_R, SLPI_UA):
                _require_firmware(files, path, mode, 'SLPI')
    if mode.ipa_present:
        _require_firmware(files, IPA, mode, 'IPA')
    else:
        _forbid_firmware(files, IPA, mode, 'IPA')
    if mode.baseband:
        for path in BASEBAND:
            _require_firmware(files, path, mode, 'baseband')
    else:
        for path in BASEBAND:
            _forbid_firmware(files, path, mode, 'baseband')
    if mode.wlanmdsp:
        _require_firmware(files, WLANMDSP, mode, 'WLAN firmware')
    else:
        _forbid_firmware(files, WLANMDSP, mode, 'WLAN firmware')
    for path in WIRELESS_FIRMWARE:
        if mode.wireless_stack or (mode.nl80211 and path in hardware.REGDB):
            _require_firmware(files, path, mode, 'wireless stack')
        else:
            _forbid_firmware(files, path, mode, 'wireless stack')


def expected_groups(mode):
    if not mode.hardware:
        return {}
    groups = hardware.groups(mode.wifi, mode.check or mode.wcn,
                             wcd_common=mode.release == linux739.RELEASE)
    result = {name: tuple(values) for name, values in groups.items()}
    if not mode.ipa_present:
        result.pop('ipa', None)
    if mode.desktop:
        result['sensors'] = SENSOR_MODULES
        if mode.info.get('camera'):
            result['camera'] = camera739.modules(mode.info.get('camera_flash'))
    return result


def _tree_file(tree, path):
    entry = tree.rows.get(path)
    if entry is None:
        _fail(f'boot image: missing {path}')
    if not stat.S_ISREG(entry.mode):
        _fail(f'boot image: {path} is not a regular file')
    return entry.data


def _check_group_files(mode, tree, groups):
    expected = {'etc/modules.' + name: names for name, names in groups.items()}
    present = {name for name in tree.rows if name.startswith('etc/modules.')}
    if present != set(expected):
        missing = sorted(set(expected) - present)
        extra = sorted(present - set(expected))
        _fail(f'{mode.describe()}: module groups differ '
              f'(missing={missing}, unexpected={extra})')
    for path in sorted(expected):
        names = expected[path]
        content = ''.join('/modules/' + name + '.ko\n' for name in names).encode('ascii')
        if _tree_file(tree, path) != content:
            _fail(f'{mode.describe()}: {path} module list or order differs')


def load_plan(mode, groups=None):
    """Return the explicit runtime load order as (stage, path, logical) tuples."""
    if groups is None:
        groups = expected_groups(mode)
    plan = []

    def add(stage, path, logical):
        if any(item[1] == path for item in plan):
            _fail(f'board: duplicate planned module {path}')
        plan.append((stage, path, logical))

    if mode.ams:
        add('init', 'fajita_ams641rw.ko', 'fajita_ams641rw')
    if mode.overlay:
        add('init', 'modules/overlay.ko', 'overlay')
    for name in ('gpi', 'rmi_core', 'rmi_i2c', 'bq27xxx_battery', 'bq27xxx_battery_i2c'):
        add('init', name + '.ko', name)
    if mode.hardware and not mode.embedded:
        add('early', 'algif_hash.ko', 'algif_hash')
    if mode.panel_state:
        add('early', 'fajita_panel_state.ko', 'fajita_panel_state')
    if mode.power_modules:
        for name in POWER_MODULES:
            add('power', name + '.ko', name)
    if mode.hardware:
        if mode.release == linux739.RELEASE:
            order = ['common'] + (['sensors'] if 'sensors' in groups else []) + ['audio']
        else:
            order = ['common', 'audio'] + (['sensors'] if 'sensors' in groups else [])
        order.extend(name for name in ('camera', 'modem', 'ipa', 'wifi') if name in groups)
        if set(order) != set(groups):
            _fail(f'{mode.describe()}: unexpected module groups {sorted(groups)}')
        for group in order:
            for module in groups[group]:
                add('group:' + group, 'modules/' + module + '.ko', module)
    if mode.desktop:
        add('ui', 'uinput.ko', 'uinput')
    if mode.bt_stack:
        for name in bluetooth739.extra(mode.bluetooth, wlan=mode.wcn == 'daily'):
            add('bluetooth', 'modules/'+name+'.ko', name)
    if mode.nl80211:
        for name in ('rfkill', 'cfg80211'):
            add('control', name+'.ko', name)
    if mode.haptics:
        add('late', 'fajita_vibra.ko', 'fajita_vibra')
    return plan


def verify_modules(mode, tree, values, files, groups=None):
    plan = load_plan(mode, groups)
    all_ko = {path: data for path, data in files.items() if path.endswith('.ko')}
    expected = {path: logical for _, path, logical in plan}
    for path in expected:
        if path not in all_ko:
            _fail(f'{mode.describe()}: missing module {path}')
    extras = []
    trials = []
    for path in sorted(set(all_ko) - set(expected)):
        if path in ('trial-1.ko', 'trial-2.ko'):
            trials.append((path, all_ko[path]))
        elif path == 'fajita_amp.ko':
            extras.append((path, all_ko[path]))
        else:
            _fail(f'{mode.describe()}: unexpected module file {path}')
    items = [(path, all_ko[path]) for _, path, _ in plan] + extras
    checked = [(path, moduleinfo.validate(path, data, mode.release))
               for path, data in items]
    by_path = dict(checked)
    for _, path, logical in plan:
        module = by_path[path]
        if logical in INDEPENDENT_MODULES and module.depends:
            _fail(f'{path}: independent module {logical} must have no dependencies, '
                  f'found {",".join(module.depends)}')
    loaded = moduleinfo.order_modules(checked)
    for _, path, logical in plan:
        module = by_path[path]
        if logical not in FAJITA_MODULES:
            key = MODULE_CONFIG.get(logical)
            if key is None:
                _fail(f'{path}: no Kconfig mapping for selected module {logical}')
            actual = values.get(key)
            if actual != 'm':
                _fail(f'{mode.describe()}: {path}: CONFIG_{key}='
                      f'{actual if actual is not None else "<unset>"}, expected m')
        for binding_module, node_path, compatible in OF_BINDINGS:
            if binding_module != logical:
                continue
            alias = 'of:N*T*C' + compatible
            if alias not in module.aliases:
                _fail(f'{path}: module {logical} missing OF alias {alias} '
                      f'for DT node {node_path}')
            node = tree.nodes.get(node_path)
            if node is None:
                _fail(f'DTB node {node_path}: missing for module {path} '
                      f'compatible {compatible}')
            if 'compatible' not in node.props:
                _fail(f'DTB node {node_path}: missing compatible for module {path}')
            if compatible not in node.strings('compatible'):
                _fail(f'DTB node {node_path}: compatible missing {compatible} '
                      f'for module {path}')
            _require_enabled(node, f'{path} compatible {compatible}')
    if mode.info and mode.info.get('camera_flash'):
        for i, color in enumerate((0, 6)):
            path = f'{camera739.CONTROLLER}/led-{i}'
            node = tree.nodes.get(path)
            if node is None or not node.enabled or node.strings('function') != ('flash',) or \
                    node.u32s('color') != (color,) or node.u32s('led-sources') != (i + 1,) or \
                    node.u32s('flash-max-microamp') != (1500000,) or node.u32s('flash-max-timeout-us') != (1280000,):
                _fail(f'DTB node {path}: unexpected flash channel or limits')
    loaded_names = {module.name for module in loaded}
    for path, data in trials:
        module = moduleinfo.validate(path, data, mode.release, match_filename=False)
        if module.name != 'fajita_trial':
            _fail(f'{path}: RAM trial module name {module.name!r}, '
                  f'expected fajita_trial')
        for dep in module.depends:
            if dep not in loaded_names:
                _fail(f'{path}: missing dependency {dep}')


def verify(*, release, dtb, image=None, config=None, tree, records=(),
           info=None, ams=False, panel_state=False, haptics=False, kernel_power=False, nl80211=False,
           bt_stack=False, bluetooth=False, overlay=False):
    """Run the shared L1 board check on verified image inputs."""
    mode = mode_for(release, info, ams=ams, panel_state=panel_state,
                    haptics=haptics, kernel_power=kernel_power, nl80211=nl80211, overlay=overlay)
    if bt_stack or bluetooth:
        if not (bt_stack and release == linux739.RELEASE and mode.desktop and not nl80211
                and (not mode.resident or mode.wcn in (None, 'daily'))
                and (not mode.wcn or mode.wcn == 'online' or (mode.wcn == 'daily' and bluetooth))
                and (not bluetooth or mode.wcn in ('online', 'daily'))):
            _fail('Bluetooth requires the 7.3.9 network group')
        if bluetooth:
            bluetooth739.uart(dtb, undo=True)
        mode = replace(mode, bt_stack=True, bluetooth=bluetooth)
    if release == linux739.RELEASE and not mode.wcn and dtb is not None and sha(dtb) == bluetooth739.PANEL:
        # The exact UART6 overlay matches the deployment. Validate its
        # inverse and require the same absence of driver files as a survey.
        if bt_stack or bluetooth:
            _fail('unexpected Bluetooth stack in storage check')
        dtb = bluetooth739.uart(dtb, undo=True)
    if (release == linux739.RELEASE and not mode.wcn and dtb is not None and
            sha(dtb) == wcn739.KERNEL['panel_dtb']):
        if mode.desktop and not (info.get('storage_survey') and info.get('boot_audit')):
            _fail('WCN739 board without a station or matching storage audit')
        mode = replace(mode, storage_board=True)
    if image is not None:
        values = parse_config(extract_config(image))
    elif config is not None:
        values = parse_config(config)
    else:
        _fail('board: kernel image or configuration bytes required')
    verify_config_values(values, mode)
    if dtb is None:
        _fail('board: compiled DTB required')
    tree_nodes = fdt.parse(dtb)
    _check_dtb_nodes(tree_nodes, mode)
    files = _available(tree, records)
    if mode.bluetooth and any(values.get(k) != 'y' for k in
                              ('SERIAL_QCOM_GENI', 'BT_HCIUART_SERDEV', 'BT_HCIUART_QCA')):
        _fail('missing QCA UART configuration')
    for name, _, digest in bluetooth739.FIRMWARE.values():
        if (name in files) != mode.bluetooth or (mode.bluetooth and sha(files[name]) != digest):
            _fail('unexpected Bluetooth firmware '+name)
    _check_firmware(mode, files)
    groups = expected_groups(mode)
    _check_group_files(mode, tree, groups)
    verify_modules(mode, tree_nodes, values, files, groups)
    return tree_nodes
