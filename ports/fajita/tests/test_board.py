"""Synthetic offline checks for FDT, IKCONFIG, board nodes and module ABI/order."""
import gzip
import io
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import board
import board_fixture
import fdt
import hardware
import image
import linux739
import moduleinfo
import packages

DEFAULT = linux739.DEFAULT
RELEASE = linux739.RELEASE


def sl(*values):
    return b''.join(value.encode('ascii') + b'\0' for value in values)


def u32(*values):
    return struct.pack('>' + 'I' * len(values), *values)


def fw_name(path):
    return path.removeprefix('lib/firmware/')


BASE_CONFIG = {
    'IKCONFIG': 'y', 'IKCONFIG_PROC': 'y', 'MODVERSIONS': 'n',
    'ARM64': 'y', 'MODULES': 'y', 'QCOM_GPI_DMA': 'm',
    'ARM64_4K_PAGES': 'y', 'ARM64_16K_PAGES': 'n', 'ARM64_64K_PAGES': 'n',
    'COMPAT': 'y', 'KUSER_HELPERS': 'y', 'COMPAT_BINFMT_ELF': 'y',
    'DRM': 'y', 'DRM_MSM': 'y', 'DRM_MSM_DSI': 'y', 'DRM_MSM_DPU': 'y',
    'DRM_MSM_MDSS': 'y', 'DRM_PANEL': 'y', 'DRM_FBDEV_EMULATION': 'y',
    'USB': 'y', 'USB_DWC3': 'y', 'USB_DWC3_QCOM': 'y', 'USB_GADGET': 'y',
    'USB_CONFIGFS': 'y', 'USB_CONFIGFS_ACM': 'y', 'USB_CONFIGFS_ECM': 'y',
    'USB_CONFIGFS_ECM': 'y', 'USB_CONFIGFS_RNDIS': 'y',
    'USB_ROLE_SWITCH': 'y', 'TYPEC': 'y', 'TYPEC_QCOM_PMIC': 'm', 'EXTCON': 'y',
    'INPUT_UINPUT': 'm', 'CRYPTO_USER_API_HASH': 'm',
    'INPUT_TOUCHSCREEN': 'y', 'RMI4_CORE': 'm', 'RMI4_I2C': 'm',
    'RMI4_F12': 'y', 'RMI4_2D_SENSOR': 'y',
    'SND_SOC': 'y', 'SND_SOC_QCOM': 'm', 'SND_SOC_QCOM_COMMON': 'm',
    'SND_SOC_QCOM_SDW': 'm', 'SND_SOC_SDM845': 'm',
    'SND_SOC_QDSP6': 'm', 'SND_SOC_QDSP6_COMMON': 'm',
    'SND_SOC_QDSP6_CORE': 'm', 'SND_SOC_QDSP6_AFE': 'm',
    'SND_SOC_QDSP6_AFE_CLOCKS': 'm', 'SND_SOC_QDSP6_AFE_DAI': 'm',
    'SND_SOC_QDSP6_ASM': 'm', 'SND_SOC_QDSP6_ASM_DAI': 'm',
    'SND_SOC_QDSP6_ADM': 'm', 'SND_SOC_QDSP6_ROUTING': 'm',
    'SND_SOC_QDSP6_Q6VOICE': 'm', 'SND_SOC_QDSP6_Q6VOICE_DAI': 'm',
    'SND_SOC_WCD934X': 'm', 'SND_SOC_WCD_MBHC': 'm',
    'SND_SOC_WCD_CLASSH': 'm', 'SND_SOC_TFA98XX': 'm',
    'SND_SOC_RL6231': 'm', 'SND_SOC_RT5663': 'm',
    'SDM_LPASSCC_845': 'm', 'SLIM_QCOM_NGD_CTRL': 'm',
    'SOUNDWIRE': 'm', 'SOUNDWIRE_QCOM': 'm', 'SLIMBUS': 'y',
    'REGMAP_SLIMBUS': 'm', 'REGMAP_SOUNDWIRE': 'm',
    'MFD_WCD934X': 'm', 'GPIO_WCD934X': 'm',
    'QCOM_FASTRPC': 'm', 'QCOM_Q6V5_PAS': 'm', 'QCOM_Q6V5_COMMON': 'm',
    'QCOM_Q6V5_ADSP': 'm', 'QCOM_RPROC_COMMON': 'm', 'REMOTEPROC': 'y',
    'QCOM_SYSMON': 'm', 'QCOM_PIL_INFO': 'm',
    'QRTR': 'm', 'QRTR_SMD': 'm', 'RPMSG_QCOM_GLINK_SMEM': 'm',
    'QCOM_PMIC_GLINK': 'm', 'POWER_SUPPLY': 'y', 'BATTERY_BQ27XXX': 'm',
    'BATTERY_BQ27XXX_I2C': 'm', 'CHARGER_QCOM_SMB2': 'm',
    'QCOM_SPMI_RRADC': 'm', 'REGULATOR_QCOM_RPMH': 'y',
}


def config_values(release):
    values = dict(BASE_CONFIG)
    if release == DEFAULT:
        values.update({
            'DRM_PANEL_SAMSUNG_S6E3FC2X01': 'y',
            'REGULATOR_QCOM_REFGEN': 'm', 'INPUT_QCOM_SPMI_HAPTICS': 'm',
            'QCOM_IPA': 'm', 'QCOM_Q6V5_MSS': 'm', 'RESET_QCOM_PDC': 'm',
            'CFG80211': 'm', 'MAC80211': 'm', 'ATH_COMMON': 'm',
            'CRYPTO_LIB_ARC4': 'm', 'ATH10K': 'm', 'ATH10K_SNOC': 'm', 'RFKILL': 'm',
        })
    else:
        values.update({
            'DRM_PANEL_SAMSUNG_S6E3FC2X01': 'n',
            'SND_SOC_WCD_COMMON': 'm', 'CRYPTO_LIB_ARC4': 'y',
            'REGULATOR_QCOM_REFGEN': 'y', 'INPUT_QCOM_PMI8998_HAPTICS': 'n',
            'SCHED_INFO': 'y', 'TASK_DELAY_ACCT': 'y', 'RELR': 'y',
            'RD_XZ': 'y', 'CPU_IDLE_GOV_TEO': 'y', 'CPU_IDLE_GOV_MENU': 'n',
            'DEBUG_INFO_NONE': 'y', 'KALLSYMS_ALL': 'n', 'KVM': 'n',
            'XEN': 'n', 'WERROR': 'n', 'IPV6': 'n',
            'QCOM_IPA': 'n', 'QCOM_Q6V5_MSS': 'n',
            'ATH10K': 'n', 'ATH10K_SNOC': 'n',
            'SCSI': 'y', 'BLK_DEV_SD': 'y', 'EFI_PARTITION': 'y',
            'SCSI_UFSHCD': 'y', 'SCSI_UFSHCD_PLATFORM': 'y', 'SCSI_UFS_QCOM': 'y',
            'PHY_QCOM_QMP': 'y', 'PHY_QCOM_QMP_UFS': 'y',
            'F2FS_FS': 'y', 'FS_ENCRYPTION': 'y', 'FS_ENCRYPTION_INLINE_CRYPT': 'y',
            'BLK_INLINE_ENCRYPTION': 'y', 'SCSI_UFS_CRYPTO': 'y',
        })
    return values


def serialize_config(values):
    lines = []
    for key, value in sorted(values.items()):
        if value == 'n':
            lines.append(f'# CONFIG_{key} is not set\n')
        else:
            lines.append(f'CONFIG_{key}={value}\n')
    return ''.join(lines).encode('ascii')


def target_dtb(release=DEFAULT, *, ams=False, touch_x=None, touch_y=2339,
               root_model='OnePlus 6T',
               board_id=(8, 0, 18801, 41), panel=None, extra_props=None, omit=()):
    root = {'props': [
        ('model', sl(root_model)),
        ('compatible', sl('oneplus,fajita', 'qcom,sdm845')),
        ('qcom,board-id', u32(*board_id)),
    ], 'children': []}

    def add(path, props):
        if path.lstrip('/') in {item.lstrip('/') for item in omit}:
            return
        node = root
        for part in path.split('/'):
            if not part:
                continue
            child = next((value for name, value in node['children'] if name == part), None)
            if child is None:
                child = {'props': [], 'children': []}
                node['children'].append((part, child))
            node = child
        for key, value in props.items():
            if value is None:
                node['props'][:] = [(name, data) for name, data in node['props']
                                    if name != key]
                continue
            if isinstance(value, str):
                value = sl(value)
            for index, (existing, _) in enumerate(node['props']):
                if existing == key:
                    node['props'][index] = (key, value)
                    break
            else:
                node['props'].append((key, value))

    panel_compat = panel or ('samsung,s6e3fc2x01-ams641rw' if ams else 'samsung,s6e3fc2x01')
    add('soc@0', {})
    add('soc@0/gpu@5000000', {'status': 'okay',
        'compatible': sl('qcom,adreno-630.2', 'qcom,adreno')})
    add('soc@0/gpu@5000000/zap-shader', {'firmware-name': sl(fw_name(board.GPU_ZAP))})
    add('soc@0/gmu@506a000', {'compatible': sl('qcom,adreno-gmu-630.2', 'qcom,adreno-gmu')})
    add('soc@0/display-subsystem@ae00000', {'status': 'okay',
        'compatible': sl('qcom,sdm845-mdss')})
    add('soc@0/display-subsystem@ae00000/dsi@ae94000', {'status': 'okay',
        'compatible': sl('qcom,sdm845-dsi-ctrl', 'qcom,mdss-dsi-ctrl')})
    add('soc@0/display-subsystem@ae00000/dsi@ae94000/panel@0',
        {'status': 'okay', 'compatible': sl(panel_compat)})
    add('soc@0/geniqup@ac0000/i2c@a90000/synaptics-rmi4-i2c@20',
        {'compatible': sl('syna,rmi4-i2c')})
    range_props = {'syna,clip-y-high': u32(touch_y)}
    if release == DEFAULT:
        range_props['syna,clip-x-high'] = u32(1079 if touch_x is None else touch_x)
    elif touch_x is not None:
        range_props['syna,clip-x-high'] = u32(touch_x)
    add('soc@0/geniqup@ac0000/i2c@a90000/synaptics-rmi4-i2c@20/rmi4-f12@12',
        range_props)
    add('soc@0/geniqup@ac0000/i2c@a88000/bq27441-battery@55',
        {'status': 'okay', 'compatible': sl('ti,bq27411')})
    add('soc@0/geniqup@8c0000/i2c@890000/tfa9894@34',
        {'compatible': sl('nxp,tfa9894')})
    add('soc@0/spmi@c440000/pmic@2/adc@4500',
        {'compatible': sl('qcom,pmi8998-rradc')})
    add('soc@0/spmi@c440000/pmic@2/charger@1000',
        {'status': 'okay', 'compatible': sl('qcom,pmi8998-charger')})
    add('soc@0/spmi@c440000/pmic@3/haptics@c000',
        {'status': 'okay', 'compatible': sl('qcom,pmi8998-haptics', 'qcom,spmi-haptics')})
    add('soc@0/dma-controller@800000',
        {'status': 'disabled', 'compatible': sl('qcom,sdm845-gpi-dma')})
    add('soc@0/reset-controller@b2e0000',
        {'compatible': sl('qcom,sdm845-pdc-global')})
    add('soc@0/remoteproc@5c00000', {'status': 'okay',
        'compatible': sl('qcom,sdm845-slpi-pas'), 'firmware-name': sl(fw_name(board.SLPI))})
    add('soc@0/remoteproc@5c00000/glink-edge/fastrpc',
        {'compatible': sl('qcom,fastrpc')})
    add('remoteproc-adsp', {'status': 'okay',
        'compatible': sl('qcom,sdm845-adsp-pas'), 'firmware-name': sl(fw_name(board.ADSP))})
    add('remoteproc-cdsp', {'status': 'okay',
        'compatible': sl('qcom,sdm845-cdsp-pas'), 'firmware-name': sl(fw_name(board.CDSP))})
    add('sound', {'status': 'okay', 'compatible': sl('qcom,sdm845-sndcard'),
        'model': sl('OnePlus 6T'), 'audio-routing': sl('RX_BIAS', 'MCLK', 'AMIC1')})
    if release == DEFAULT:
        add('soc@0/ipa@1e40000', {'status': 'okay', 'compatible': sl('qcom,sdm845-ipa'),
            'firmware-name': sl(fw_name(board.IPA))})
        add('soc@0/remoteproc@4080000', {'status': 'okay',
            'compatible': sl('qcom,sdm845-mss-pil'),
            'firmware-name': sl(fw_name(board.BASEBAND[0]), fw_name(board.BASEBAND[1]))})
        add('soc@0/wifi@18800000', {'status': 'okay',
            'compatible': sl('qcom,wcn3990-wifi')})
        add('soc@0/geniqup@8c0000/serial@898000', {'status': 'okay',
            'compatible': sl('qcom,geni-uart')})
        add('soc@0/geniqup@8c0000/serial@898000/bluetooth',
            {'compatible': sl('qcom,wcn3990-bt'), 'firmware-name': sl('oneplus6/crnv21.bin')})
        add('soc@0/video-codec@aa00000', {'status': 'okay',
            'compatible': sl('qcom,sdm845-venus'), 'firmware-name': sl(board.QUALCOMM+'venus.mbn')})
    else:
        add('soc@0/ipa@1e40000', {'status': 'disabled', 'compatible': sl('qcom,sdm845-ipa'),
            'firmware-name': sl('qcom/sdm845/OnePlus/enchilada/ipa_fws.mbn')})
        add('soc@0/remoteproc@4080000', {'status': 'disabled',
            'compatible': sl('qcom,sdm845-mss-pil'),
            'firmware-name': sl('qcom/sdm845/OnePlus/enchilada/mba.mbn',
                                'qcom/sdm845/OnePlus/enchilada/modem.mbn')})
        add('soc@0/wifi@18800000', {'status': 'disabled',
            'compatible': sl('qcom,wcn3990-wifi')})
        add('soc@0/geniqup@8c0000/serial@898000', {'status': 'disabled',
            'compatible': sl('qcom,geni-uart')})
        add('soc@0/geniqup@8c0000/serial@898000/bluetooth',
            {'compatible': sl('qcom,wcn3990-bt'),
             'firmware-name': sl('OnePlus/enchilada/crnv21.bin')})
        add('soc@0/geniqup@ac0000/serial@a8c000', {'status': 'disabled',
            'compatible': sl('qcom,geni-uart')})
        add('soc@0/regulator@ff1000', {'status': 'okay',
            'compatible': sl('qcom,sdm845-refgen-regulator')})
        add('soc@0/ufshc@1d84000', {'status': 'okay',
            'compatible': sl('qcom,sdm845-ufshc', 'qcom,ufshc', 'jedec,ufs-2.0')})
        add('soc@0/phy@1d87000', {'status': 'okay',
            'compatible': sl('qcom,sdm845-qmp-ufs-phy')})
        add('soc@0/video-codec@aa00000', {'status': 'okay',
            'compatible': sl('qcom,sdm845-venus'),
            'firmware-name': sl('qcom/sdm845/OnePlus/enchilada/venus.mbn')})
    for path, props in (extra_props or {}).items():
        add(path, props)
    return board_fixture.build_fdt(root['props'], root['children'])


def info_for(release, **options):
    if release == RELEASE:
        info = {'desktop': True, 'mcompositor': True, 'wifi': False,
                'retail_ui': True, 'seconds': 150}
        if options.get('resident'):
            info['resident'] = True
        return info
    if options.get('minimal'):
        return None
    info = {'wifi': options.get('wifi', False), 'seconds': 120}
    if options.get('desktop'):
        info.update(desktop=True, mcompositor=True, retail_ui=True, seconds=150)
    if options.get('wifi'):
        info.update(manual_wifi=True)
        if not options.get('legacy_ipa'):
            info['modem_ipa'] = True
    check = options.get('check')
    if check:
        info['modem_check'] = check
        info['seconds'] = hardware.MODEM_SECONDS[check]
    if options.get('usb_network'):
        info['usb_network'] = True
    if options.get('resident'):
        info['resident'] = True
    if options.get('embedded'):
        info = {'embedded': True, 'wifi': False, 'seconds': 1800, 'seed': 1797084480}
    return info


def dependencies(release):
    wcd = ['regmap_slimbus', 'snd_soc_wcd_mbhc', 'snd_soc_wcd_classh']
    if release == RELEASE:
        wcd.append('snd_soc_wcd_common')
    return {
        'rmi_i2c': ('rmi_core',),
        'bq27xxx_battery_i2c': ('bq27xxx_battery',),
        'qcom_q6v5': ('qcom_sysmon',),
        'qcom_q6v5_pas': ('qcom_q6v5', 'qcom_common', 'qcom_sysmon', 'qcom_pil_info'),
        'q6afe': ('q6core',),
        'snd-soc-wcd-common': ('soundwire_bus',),
        'snd-soc-wcd934x': tuple(wcd),
    }


def aliases_for(logical):
    return tuple('of:N*T*C' + compatible
                 for module, _, compatible in board.OF_BINDINGS if module == logical)


def module_bytes(logical, release, *, aliases=None, depends=None):
    name = logical.replace('-', '_')
    if depends is None:
        depends = ','.join(dependencies(release).get(logical, ()))
    if aliases is None:
        aliases = aliases_for(logical)
    return board_fixture.build_module(name, release, depends, aliases=aliases)


def environment(release=DEFAULT, *, options=None, ams=False, panel_state=False,
                haptics=False, kernel_power=False, values=None, dtb=None,
                remove=(), add=None, module_overrides=None, module_removals=(),
                group_override=None):
    options = options or {}
    info = info_for(release, **options)
    mode = board.mode_for(release, info, ams=ams, panel_state=panel_state,
                          haptics=haptics, kernel_power=kernel_power)
    tree = image.Tree()
    records = []
    rec = {}
    groups = board.expected_groups(mode)
    for group, names in groups.items():
        content = ''.join('/modules/' + name + '.ko\n' for name in names).encode('ascii')
        if group_override and group in group_override:
            content = group_override[group]
        tree.file('etc/modules.' + group, content, 0o600)
    plan = board.load_plan(mode, groups)
    overrides = module_overrides or {}
    for _, path, logical in plan:
        if path in module_removals:
            continue
        data = module_bytes(logical, release)
        if path in overrides:
            data = overrides[path]
        if mode.hardware and not mode.embedded and path.startswith('modules/'):
            rec[path] = data
        else:
            tree.file(path, data, 0o600)
    firmware_base = []
    firmware_pack = []
    if mode.hardware:
        firmware_base += [board.GPU_GMU, board.GPU_SQE, board.GPU_ZAP]
        firmware_pack += [board.ADSP, board.ADSP_R, board.ADSP_UA]
        if mode.desktop:
            firmware_pack += [board.SLPI, board.SLPI_R, board.SLPI_UA]
        if mode.ipa_present:
            firmware_pack.append(board.IPA)
        if mode.baseband:
            firmware_pack += list(board.BASEBAND)
        if mode.wlanmdsp:
            firmware_pack.append(board.WLANMDSP)
        if mode.wireless_stack:
            firmware_pack += list(board.WIRELESS_FIRMWARE)
        firmware_pack.append(board.TFA_FIRMWARE)
    for path in firmware_base:
        if path not in remove:
            tree.file(path, b'firmware', 0o644)
    for path in firmware_pack:
        if path in remove:
            continue
        if mode.hardware and not mode.embedded:
            rec[path] = b'firmware'
        else:
            tree.file(path, b'firmware', 0o644)
    for path, data in (add or {}).items():
        if path in remove:
            continue
        if path in tree.rows:
            tree.rows.pop(path)
        tree.file(path, data, 0o600 if path.endswith('.ko') else 0o644)
    records = sorted(rec.items())
    values = config_values(release) if values is None else values
    unpacked = board_fixture.kernel_image(serialize_config(values))
    dtb = dtb if dtb is not None else target_dtb(release, ams=ams)
    return SimpleNamespace(
        mode=mode, tree=tree, records=records, config=values, image=unpacked,
        dtb=dtb, info=info, ams=ams, panel_state=panel_state, haptics=haptics,
        kernel_power=kernel_power, release=release)


def verify_env(env, **changes):
    values = dict(
        release=env.release, dtb=env.dtb, image=env.image, tree=env.tree,
        records=env.records, info=env.info, ams=env.ams,
        panel_state=env.panel_state, haptics=env.haptics,
        kernel_power=env.kernel_power)
    values.update(changes)
    return board.verify(**values)


class FdtTests(unittest.TestCase):
    def test_parse_blocks_alignment_padding_and_enabled_ancestors(self):
        dtb = board_fixture.build_fdt(
            [('model', sl('OnePlus 6T')), ('compatible', sl('oneplus,fajita'))],
            [('soc@0', {'props': [('status', sl('disabled'))], 'children': [
                ('gpu@5000000', {'props': [('status', sl('okay')),
                    ('compatible', sl('qcom,adreno-630.2'))], 'children': []})]})])
        parsed = fdt.parse(dtb)
        gpu = parsed.node('/soc@0/gpu@5000000')
        self.assertEqual(gpu.status, 'okay')
        self.assertFalse(gpu.enabled)
        self.assertTrue(parsed.node('/soc@0').enabled is False)
        self.assertEqual(fdt.string_list(sl('oneplus,fajita', 'qcom,sdm845')),
                         ('oneplus,fajita', 'qcom,sdm845'))
        with self.assertRaisesRegex(fdt.FdtError, 'NUL-terminated'):
            fdt.string_list(b'oneplus,fajita')
        with self.assertRaisesRegex(fdt.FdtError, 'empty entry'):
            fdt.string_list(b'oneplus\0\0qcom\0')

    def test_malformed_fdt_reports_location_and_path(self):
        good = target_dtb()
        header = struct.unpack_from('>10I', good, 0)
        with self.assertRaisesRegex(fdt.FdtError, 'bad magic'):
            fdt.parse(b'\0' * 4 + good[4:])
        bad = bytearray(good)
        struct.pack_into('>I', bad, 20, 3)
        with self.assertRaisesRegex(fdt.FdtError, 'version'):
            fdt.parse(bytes(bad))
        bad = bytearray(good)
        struct.pack_into('>I', bad, 4, header[1] - 4)
        with self.assertRaisesRegex(fdt.FdtError, 'totalsize'):
            fdt.parse(bytes(bad))
        bad = bytearray(good)
        struct.pack_into('>I', bad, 16, header[4] + 1)
        with self.assertRaisesRegex(fdt.FdtError, 'unaligned memory reservation'):
            fdt.parse(bytes(bad))
        with self.assertRaisesRegex(fdt.FdtError, 'memory reservation'):
            fdt.parse(board_fixture.build_fdt([], [], mem_rsv=b'\0' * 8))
        with self.assertRaisesRegex(fdt.FdtError, 'duplicate property'):
            fdt.parse(board_fixture.build_fdt(
                [('model', sl('OnePlus 6T')), ('model', sl('OnePlus 6T'))], []))
        with self.assertRaisesRegex(fdt.FdtError, 'duplicate node'):
            fdt.parse(board_fixture.build_fdt([('model', sl('x'))], [
                ('dup', {'props': [], 'children': []}),
                ('dup', {'props': [], 'children': []})]))
        with self.assertRaisesRegex(fdt.FdtError, 'missing FDT_END'):
            bad = bytearray(good)
            struct.pack_into('>I', bad, header[2] + header[9] - 4, 4)
            fdt.parse(bytes(bad))
        with self.assertRaisesRegex(fdt.FdtError, 'string list'):
            fdt.parse(board_fixture.build_fdt(
                [('compatible', b'oneplus,fajita')], []))
        with self.assertRaisesRegex(fdt.FdtError, 'empty entry'):
            fdt.parse(board_fixture.build_fdt(
                [('compatible', b'oneplus,fajita\0\0')], []))
        with self.assertRaisesRegex(fdt.FdtError, 'expected one string'):
            fdt.parse(board_fixture.build_fdt(
                [('status', sl('okay', 'disabled'))], []))
        with self.assertRaisesRegex(fdt.FdtError, 'last compatible version 16'):
            fdt.parse(board_fixture.build_fdt([], [], last_comp=15))
        with self.assertRaisesRegex(fdt.FdtError, 'property after child'):
            fdt.parse(board_fixture.build_fdt([], [
                ('parent', {'props': [], 'children': [
                    ('child', {'props': [], 'children': []})],
                    'post_props': [('late', sl('value'))]})]))
        with self.assertRaisesRegex(fdt.FdtError, 'memory reservations .* overlap'):
            fdt.parse(board_fixture.build_fdt(
                [], [], mem_rsv=struct.pack(
                    '>QQQQQQ', 0x1000, 0x1000, 0x1800, 0x1000, 0, 0)))
        with self.assertRaisesRegex(fdt.FdtError, 'overflows 64 bits'):
            fdt.parse(board_fixture.build_fdt(
                [], [], mem_rsv=struct.pack(
                    '>QQQQ', (1 << 64) - 1, 2, 0, 0)))
        fdt.parse(board_fixture.build_fdt(
            [], [], mem_rsv=struct.pack(
                '>QQQQQQ', 0x1000, 0x1000, 0x2000, 0x1000, 0, 0)))
        fdt.parse(board_fixture.build_fdt([], []))
        fdt.parse(board_fixture.build_fdt(
            [('model', sl('Unaligned'))], [], strings_gap=1))
        good = board_fixture.build_fdt([('model', sl('x'))], [])
        header = struct.unpack_from('>10I', good, 0)
        off_struct, off_strings, size_strings = header[2], header[3], header[8]
        prop = off_struct + 8
        self.assertEqual(struct.unpack_from('>I', good, prop)[0], fdt.FDT_PROP)
        bad = bytearray(good)
        struct.pack_into('>I', bad, prop + 8, size_strings)
        with self.assertRaisesRegex(fdt.FdtError, 'outside strings block'):
            fdt.parse(bytes(bad))
        bad = bytearray(good)
        bad[off_strings + size_strings - 1] = ord('x')
        with self.assertRaisesRegex(fdt.FdtError, 'unterminated property name'):
            fdt.parse(bytes(bad))

    def test_enabled_walks_deep_trees_iteratively(self):
        root = fdt.Node('', '/')
        node = root
        for index in range(5000):
            node = fdt.Node(f'n{index}', f'/{index}', parent=node)
        self.assertTrue(node.enabled)
        root.props['status'] = b'okay\0'
        self.assertTrue(node.enabled)
        root.props['status'] = b'disabled\0'
        self.assertFalse(node.enabled)

    def test_diff_ignores_phandles_and_shows_disabled_path_changes(self):
        left = target_dtb()
        right = board_fixture.build_fdt(
            [('model', sl('OnePlus 6T')),
             ('compatible', sl('oneplus,fajita', 'qcom,sdm845')),
             ('qcom,board-id', u32(8, 0, 18801, 41))],
            [('soc@0', {'props': [], 'children': [
                ('old-device', {'props': [
                    ('status', sl('disabled')),
                    ('firmware-name', sl('qcom/sdm845/old.mbn')),
                    ('phandle', u32(7))], 'children': []})]})])
        # A pure phandle-number difference is not reported.
        with_phandle = target_dtb(extra_props={
            'soc@0/gpu@5000000': {'phandle': u32(0x1234)}})
        self.assertEqual(fdt.compare(left, with_phandle), [])
        diff = fdt.compare(left, right)
        kinds = {(kind, path) for kind, path, _ in diff}
        self.assertIn(('removed', '/soc@0/gpu@5000000'), kinds)
        self.assertIn(('added', '/soc@0/old-device'), kinds)
        # Use two small trees to check path add/remove and stable rendering.
        a = board_fixture.build_fdt([('model', sl('A'))], [
            ('soc@0', {'props': [], 'children': [
                ('off@1', {'props': [('status', sl('disabled')),
                    ('firmware-name', sl('a/fw.bin'))], 'children': []})]})])
        b = board_fixture.build_fdt([('model', sl('A'))], [
            ('soc@0', {'props': [], 'children': [
                ('off@2', {'props': [('status', sl('disabled')),
                    ('firmware-name', sl('a/fw.bin'))], 'children': []}),
                ('on@1', {'props': [('compatible', sl('x,y')),
                    ('status', sl('okay')), ('syna,clip-y-high', u32(2339))],
                    'children': []})]})])
        rendered = fdt.render(fdt.compare(a, b))
        self.assertIn('removed /soc@0/off@1', rendered)
        self.assertIn('added /soc@0/off@2', rendered)
        self.assertIn('added /soc@0/on@1', rendered)
        self.assertLess(rendered.index('/soc@0/off@1'), rendered.index('/soc@0/off@2'))
        self.assertEqual(rendered, fdt.render(fdt.compare(a, b)))
        with tempfile.TemporaryDirectory() as tmp:
            left_path, right_path = Path(tmp) / 'left.dtb', Path(tmp) / 'right.dtb'
            left_path.write_bytes(a)
            right_path.write_bytes(b)
            output = subprocess.run(
                [sys.executable, '-B', str(SRC / 'fdt.py'), 'diff',
                 str(left_path), str(right_path)],
                check=True, text=True, stdout=subprocess.PIPE).stdout
            self.assertEqual(output.strip(), rendered)
            bad_path = Path(tmp) / 'bad.dtb'
            bad_path.write_bytes(b'bad')
            failed = subprocess.run(
                [sys.executable, '-B', str(SRC / 'fdt.py'), str(left_path),
                 str(bad_path)], text=True, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE)
            self.assertEqual(failed.returncode, 2)
            self.assertIn('truncated header', failed.stderr)

    def test_string_list_rejects_missing_terminator_and_non_ascii(self):
        with self.assertRaisesRegex(fdt.FdtError, 'empty string'):
            fdt.string_list(b'')
        with self.assertRaisesRegex(fdt.FdtError, 'NUL-terminated'):
            fdt.string_list(b'okay')
        with self.assertRaisesRegex(fdt.FdtError, 'non-ASCII'):
            fdt.string_list(b'\xff\0')


class ModuleTests(unittest.TestCase):
    def test_elf_section_modinfo_ignores_decoy_text(self):
        data = board_fixture.build_module(
            'snd_soc_example', DEFAULT, 'dep_a,dep-b',
            decoy=b'name=wrong\0vermagic=0.0.0-wrong SMP\0depends=wrong\0')
        module = moduleinfo.validate('snd-soc-example.ko', data, DEFAULT)
        self.assertEqual(module.name, 'snd_soc_example')
        self.assertEqual(module.depends, ('dep_a', 'dep_b'))
        self.assertEqual(module.release, DEFAULT)

    def test_real_elf_modinfo_required_and_errors(self):
        no_section = board_fixture.build_module('x', DEFAULT, omit_modinfo=True)
        with self.assertRaisesRegex(ValueError, 'expected one \\.modinfo'):
            moduleinfo.validate('x.ko', no_section, DEFAULT)
        raw = board_fixture.build_module('x', DEFAULT)
        with self.assertRaisesRegex(ValueError, 'not an ELF'):
            moduleinfo.validate('x.ko',
                b'name=x\0vermagic='+DEFAULT.encode()+b'\0' * 64, DEFAULT)
        bad_name = board_fixture.build_module('other', DEFAULT)
        with self.assertRaisesRegex(ValueError, 'does not match filename'):
            moduleinfo.validate('x.ko', bad_name, DEFAULT)
        bad_release = board_fixture.build_module('x', RELEASE)
        with self.assertRaisesRegex(ValueError, 'kernel mismatch'):
            moduleinfo.validate('x.ko', bad_release, DEFAULT)
        duplicate = board_fixture.build_module(
            'x', DEFAULT, extra_entries=('name=x',))
        with self.assertRaisesRegex(ValueError, 'expected one name='):
            moduleinfo.validate('x.ko', duplicate, DEFAULT)
        for payload in (b'x', ):
            with self.assertRaises(ValueError):
                moduleinfo.validate('x.ko', payload, DEFAULT)

    def test_elf64_aarch64_header_and_vermagic_checks(self):
        for kwargs, pattern in (
                ({'e_machine': 62}, 'AArch64'),
                ({'ident_version': 2}, 'identification version'),
                ({'ehsize': 52}, 'header size'),
                ({'shentsize': 32}, 'section header size')):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, pattern):
                moduleinfo.validate('x.ko', board_fixture.build_module(
                    'x', DEFAULT, **kwargs), DEFAULT)
        wrong_type = bytearray(board_fixture.build_module('x', DEFAULT))
        struct.pack_into('<H', wrong_type, 16, 2)
        with self.assertRaisesRegex(ValueError, 'relocatable'):
            moduleinfo.validate('x.ko', bytes(wrong_type), DEFAULT)
        out_of_bounds = bytearray(board_fixture.build_module('x', DEFAULT))
        struct.pack_into('<Q', out_of_bounds, 40, len(out_of_bounds))
        with self.assertRaisesRegex(ValueError, 'section table out of bounds'):
            moduleinfo.validate('x.ko', bytes(out_of_bounds), DEFAULT)
        spaces = board_fixture.build_module(
            'x', DEFAULT, raw_modinfo=b'name=x\0vermagic=   \0depends=\0')
        with self.assertRaisesRegex(ValueError, 'kernel mismatch'):
            moduleinfo.validate('x.ko', spaces, DEFAULT)

    def test_kernel_module_old_zst_filename_regression(self):
        if not shutil.which('zstd'):
            self.skipTest('needs zstd for the synthetic .ko.zst container')
        data = board_fixture.build_module('example_drv', DEFAULT)
        compressed = subprocess.run(
            ['zstd', '-q', '-c'], input=data, stdout=subprocess.PIPE,
            check=True).stdout
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'kernel.tar'
            with tarfile.open(path, 'x:') as archive:
                entry = tarfile.TarInfo(
                    'lib/modules/6.16.7-sdm845/example_drv.ko.zst')
                entry.size = len(compressed)
                archive.addfile(entry, io.BytesIO(compressed))
            pin = dict(release=DEFAULT, sha256=image.sha(path.read_bytes()))
            with tarfile.open(path, 'r:') as archive:
                self.assertEqual(
                    packages.kernel_module(
                        archive, archive.getnames(), pin, 'example_drv'),
                    data)

    def test_dependency_graph_missing_duplicate_inverted_cycle(self):
        a = board_fixture.build_module('a', DEFAULT, 'b')
        b = board_fixture.build_module('b', DEFAULT, '')
        with self.assertRaisesRegex(ValueError, 'must precede'):
            moduleinfo.check_order([('a.ko', a), ('b.ko', b)], DEFAULT)
        missing = board_fixture.build_module('a', DEFAULT, 'missing')
        with self.assertRaisesRegex(ValueError, 'missing dependency'):
            moduleinfo.check_order([('a.ko', missing)], DEFAULT)
        with self.assertRaisesRegex(ValueError, 'duplicate module'):
            moduleinfo.check_order([('a.ko', a), ('modules/a.ko', a)], DEFAULT)
        c = board_fixture.build_module('a', DEFAULT, 'b')
        d = board_fixture.build_module('b', DEFAULT, 'a')
        with self.assertRaisesRegex(ValueError, 'dependency cycle'):
            moduleinfo.check_order([('a.ko', c), ('b.ko', d)], DEFAULT)
        good = board_fixture.build_module('c', DEFAULT, '')
        self.assertEqual([m.name for m in moduleinfo.check_order(
            [('b.ko', b), ('c.ko', good)], DEFAULT)], ['b', 'c'])


class BoardTests(unittest.TestCase):
    def test_minimal_and_radio_free_6167_modes(self):
        minimal = environment(options={'minimal': True})
        verify_env(minimal)
        # A minimal image has no hardware pack or GPU/adsp firmware.
        self.assertNotIn(board.GPU_GMU, minimal.tree.rows)

        panel_hw = environment(options={}, ams=True, panel_state=True)
        verify_env(panel_hw)

        desktop = environment(options={'desktop': True}, ams=True,
                              panel_state=True, haptics=True)
        verify_env(desktop)
        # Venus is a known non-target node; its firmware is not required.
        self.assertNotIn(board.QUALCOMM + 'venus.mbn', desktop.tree.rows)
        self.assertNotIn(board.QUALCOMM + 'venus.mbn',
                         dict(desktop.records))

        resident = environment(options={'desktop': True, 'resident': True},
                               ams=True, panel_state=True)
        verify_env(resident)
        embedded = environment(options={'embedded': True}, ams=True,
                               panel_state=True)
        verify_env(embedded)
        self.assertNotIn('algif_hash.ko', embedded.tree.rows)
        self.assertIn('etc/modules.audio', embedded.tree.rows)

    def test_wifi_legacy_preflight_and_usb_modes(self):
        wifi = environment(options={'wifi': True})
        verify_env(wifi)

        legacy = environment(options={'wifi': True, 'legacy_ipa': True})
        verify_env(legacy)
        self.assertNotIn('etc/modules.ipa', legacy.tree.rows)
        self.assertNotIn(board.IPA, dict(legacy.records))
        # Adding IPA back to a legacy image is rejected.
        legacy_bad = environment(options={'wifi': True, 'legacy_ipa': True},
                                 add={board.IPA: b'firmware'})
        with self.assertRaisesRegex(ValueError, 'unexpected IPA firmware'):
            verify_env(legacy_bad)

        preflight = environment(options={'check': 'preflight'})
        verify_env(preflight)
        self.assertNotIn(board.BASEBAND[0],
                         dict(preflight.records))
        with self.assertRaisesRegex(ValueError, 'unexpected baseband firmware'):
            verify_env(environment(
                options={'check': 'preflight'},
                add={board.BASEBAND[0]: b'baseband'}))
        with self.assertRaisesRegex(ValueError, 'missing IPA firmware'):
            verify_env(environment(options={'check': 'preflight'},
                remove={board.IPA}))

        power = environment(options={'check': 'power'})
        verify_env(power)
        self.assertIn(board.BASEBAND[0], dict(power.records))
        with self.assertRaisesRegex(ValueError, 'unexpected WLAN firmware'):
            verify_env(environment(
                options={'check': 'host-power'},
                add={board.WLANMDSP: b'wlan'}))
        host_wlfw = environment(options={'check': 'host-wlfw'})
        verify_env(host_wlfw)
        self.assertIn(board.WLANMDSP, dict(host_wlfw.records))
        with self.assertRaisesRegex(ValueError, 'unexpected wireless stack firmware'):
            verify_env(environment(
                options={'check': 'host-wlfw'},
                add={board.WIRELESS_FIRMWARE[0]: b'wifi'}))

        usb = environment(options={'usb_network': True})
        verify_env(usb)
        bad_usb = environment(options={'usb_network': True},
                              values=config_values(DEFAULT) | {'USB_CONFIGFS_ECM': 'n'})
        with self.assertRaisesRegex(ValueError, 'USB_CONFIGFS_ECM'):
            verify_env(bad_usb)

    def test_739_accepts_disabled_paths_and_rejects_enabled_radio(self):
        env = environment(RELEASE, ams=True, panel_state=True)
        verify_env(env)
        self.assertNotIn(board.QUALCOMM + 'cdsp.mbn',
                         env.tree.rows)
        # Enabling a disabled diagnostic node is rejected.
        for path in ('/soc@0/ipa@1e40000', '/soc@0/remoteproc@4080000',
                     '/soc@0/wifi@18800000',
                     '/soc@0/geniqup@8c0000/serial@898000'):
            enabled = target_dtb(RELEASE, ams=True, extra_props={
                path: {'status': 'okay'}})
            with self.subTest(enabled=path), \
                    self.assertRaisesRegex(ValueError, 'must leave it disabled'):
                verify_env(env, dtb=enabled)
        bt_enabled = target_dtb(RELEASE, ams=True, extra_props={
            '/soc@0/geniqup@8c0000/serial@898000': {'status': 'okay'},
            '/soc@0/geniqup@8c0000/serial@898000/bluetooth': {'status': 'okay'}})
        with self.assertRaisesRegex(ValueError, 'must leave it disabled'):
            verify_env(env, dtb=bt_enabled)
        for path in ('/soc@0/ipa@1e40000', '/soc@0/remoteproc@4080000',
                     '/soc@0/wifi@18800000',
                     '/soc@0/geniqup@8c0000/serial@898000',
                     '/soc@0/geniqup@8c0000/serial@898000/bluetooth'):
            wrong = target_dtb(RELEASE, ams=True, extra_props={
                path: {'compatible': sl('qcom,other-device')}})
            with self.subTest(compatible=path), \
                    self.assertRaisesRegex(ValueError, 'compatible'):
                verify_env(env, dtb=wrong)
        # 7.3.9 requires external AMS and a desktop pack, with no wireless.
        with self.assertRaisesRegex(ValueError, 'offline desktop'):
            board.mode_for(RELEASE, None, ams=True)
        with self.assertRaisesRegex(ValueError, 'disable wireless'):
            board.mode_for(RELEASE, {'desktop': True, 'mcompositor': True,
                                     'wifi': True}, ams=True)
        with self.assertRaisesRegex(ValueError, 'AMS641RW'):
            board.mode_for(RELEASE, env.info, ams=False)
        resident = environment(RELEASE, options={'resident': True}, ams=True,
                               panel_state=True)
        verify_env(resident)
        self.assertIn('qcom-spmi-rradc.ko', resident.tree.rows)

    def test_board_nodes_swapped_missing_disabled_and_touch_range(self):
        env = environment(options={'desktop': True}, ams=True)
        with self.assertRaisesRegex(ValueError, 'model'):
            verify_env(env, dtb=target_dtb(root_model='OnePlus 6'))
        with self.assertRaisesRegex(ValueError, 'qcom,board-id'):
            verify_env(env, dtb=target_dtb(board_id=(8, 0, 18801, 42)))
        with self.assertRaisesRegex(ValueError, 'firmware-name'):
            verify_env(env, dtb=target_dtb(ams=True, extra_props={
                'remoteproc-adsp': {'firmware-name': sl(fw_name(board.SLPI))}}))
        # Swapping two remoteproc paths/firmware combinations is rejected.
        swapped = target_dtb(ams=True, extra_props={
            'remoteproc-adsp': {'compatible': sl('qcom,sdm845-adsp-pas'),
                                'firmware-name': sl(fw_name(board.CDSP))}})
        with self.assertRaisesRegex(ValueError, 'firmware-name'):
            verify_env(env, dtb=swapped)
        disabled_ancestor = target_dtb(ams=True, extra_props={
            'soc@0': {'status': 'disabled'}})
        with self.assertRaisesRegex(ValueError, 'ancestor /soc@0 is disabled'):
            verify_env(env, dtb=disabled_ancestor)
        with self.assertRaisesRegex(ValueError, 'syna,clip-y-high'):
            verify_env(env, dtb=target_dtb(ams=True, touch_y=1080))
        with self.assertRaisesRegex(ValueError, 'compatible'):
            verify_env(env, dtb=target_dtb(ams=False), ams=True)
        with self.assertRaisesRegex(ValueError, 'missing required node'):
            # Build a DTB that simply omits the CDSP node.
            no_cdsp = board_fixture.build_fdt(
                [('model', sl('OnePlus 6T')),
                 ('compatible', sl('oneplus,fajita', 'qcom,sdm845')),
                 ('qcom,board-id', u32(8, 0, 18801, 41))],
                [('remoteproc-adsp', {'props': [
                    ('compatible', sl('qcom,sdm845-adsp-pas')),
                    ('firmware-name', sl(fw_name(board.ADSP)))], 'children': []})])
            verify_env(env, dtb=no_cdsp)

    def test_firmware_presence_and_forbidden_wireless(self):
        desktop = environment(options={'desktop': True}, ams=True)
        with self.assertRaisesRegex(ValueError, 'missing GPU SQE'):
            verify_env(environment(options={'desktop': True}, ams=True,
                remove={board.GPU_SQE}))
        with self.assertRaisesRegex(ValueError, 'missing ADSP'):
            verify_env(environment(options={'desktop': True}, ams=True,
                remove={board.ADSP}))
        with self.assertRaisesRegex(ValueError, 'missing SLPI'):
            verify_env(environment(options={'desktop': True}, ams=True,
                remove={board.SLPI}))
        for path in (board.WLANMDSP, board.BASEBAND[0], board.IPA,
                     board.WIRELESS_FIRMWARE[0]):
            with self.subTest(path=path), self.assertRaisesRegex(
                    ValueError, 'unexpected'):
                verify_env(environment(options={'desktop': True}, ams=True,
                    add={path: b'forbidden'}))
        # CDSP is never required in the package and does not require its file.
        verify_env(desktop)

    def test_module_alias_bindings_and_selected_power_modules(self):
        env = environment(options={'desktop': True}, ams=True, haptics=True)
        verify_env(env)
        mutations = (
            ('rmi_i2c', 'rmi_i2c.ko', 'of:N*T*Csyna,rmi4-i2c'),
            ('snd-soc-sdm845', 'modules/snd-soc-sdm845.ko',
             'of:N*T*Cqcom,sdm845-sndcard'),
            ('qcom_q6v5_pas', 'modules/qcom_q6v5_pas.ko',
             'of:N*T*Cqcom,sdm845-cdsp-pas'),
            ('fastrpc', 'modules/fastrpc.ko', 'of:N*T*Cqcom,fastrpc'),
            ('fajita_vibra', 'fajita_vibra.ko', 'of:N*T*Cqcom,spmi-haptics'),
        )
        for logical, path, alias in mutations:
            aliases = aliases_for(logical)
            self.assertIn(alias, aliases)
            mutated = module_bytes(
                logical, DEFAULT,
                aliases=tuple(item for item in aliases if item != alias))
            checked = moduleinfo.validate(path, mutated, DEFAULT)
            self.assertEqual(checked.name, logical.replace('-', '_'))
            self.assertEqual(checked.release, DEFAULT)
            self.assertEqual(
                checked.depends,
                tuple(item.replace('-', '_')
                      for item in dependencies(DEFAULT).get(logical, ())))
            bad = environment(options={'desktop': True}, ams=True,
                              haptics=True, module_overrides={path: mutated})
            with self.subTest(logical=logical), self.assertRaises(ValueError) as caught:
                verify_env(bad)
            message = str(caught.exception)
            self.assertIn(path, message)
            self.assertIn(alias, message)
        plain = board.load_plan(env.mode, board.expected_groups(env.mode))
        self.assertNotIn('qcom-spmi-rradc', {name for _, _, name in plain})
        resident = environment(options={'desktop': True, 'resident': True},
                               ams=True)
        verify_env(resident)
        plan = board.load_plan(resident.mode, board.expected_groups(resident.mode))
        self.assertTrue({'qcom-spmi-rradc', 'qcom_smbx'} <=
                        {name for _, _, name in plan})
        aliases = aliases_for('qcom_spmi_rradc')
        mutated = module_bytes(
            'qcom-spmi-rradc', DEFAULT,
            aliases=tuple(item for item in aliases
                          if item != 'of:N*T*Cqcom,pmi8998-rradc'))
        bad_resident = environment(
            options={'desktop': True, 'resident': True}, ams=True,
            module_overrides={'qcom-spmi-rradc.ko': mutated})
        with self.assertRaises(ValueError) as caught:
            verify_env(bad_resident)
        self.assertIn('qcom-spmi-rradc.ko', str(caught.exception))
        self.assertIn('of:N*T*Cqcom,pmi8998-rradc', str(caught.exception))

    def test_dt_binding_node_properties_and_ancestors(self):
        env = environment(options={'desktop': True}, ams=True)
        gauge = '/soc@0/geniqup@ac0000/i2c@a88000/bq27441-battery@55'
        for props, pattern in (
                ({'compatible': sl('ti,bq99999')}, 'compatible missing'),
                ({'status': 'disabled'}, 'must be enabled')):
            dtb = target_dtb(DEFAULT, ams=True, extra_props={gauge: props})
            with self.subTest(props=props), \
                    self.assertRaisesRegex(ValueError, pattern) as caught:
                verify_env(env, dtb=dtb)
            message = str(caught.exception)
            self.assertIn(gauge, message)
            self.assertIn('bq27xxx_battery_i2c.ko', message)
        ancestor = '/soc@0/geniqup@ac0000/i2c@a88000'
        dtb = target_dtb(DEFAULT, ams=True,
                         extra_props={ancestor: {'status': 'disabled'}})
        with self.assertRaisesRegex(ValueError, f'ancestor {ancestor} is disabled'):
            verify_env(env, dtb=dtb)

    def test_touch_limits_reference_supply_tfa_and_wifi_mss(self):
        old = environment(options={'desktop': True}, ams=True)
        verify_env(old)
        with self.assertRaisesRegex(ValueError, 'syna,clip-x-high'):
            verify_env(old, dtb=target_dtb(DEFAULT, ams=True, touch_x=1080))
        new = environment(RELEASE, ams=True)
        verify_env(new)
        with self.assertRaisesRegex(ValueError, 'syna,clip-x-high'):
            verify_env(new, dtb=target_dtb(RELEASE, ams=True, touch_x=1079))
        with self.assertRaisesRegex(ValueError, 'syna,clip-y-high'):
            verify_env(new, dtb=target_dtb(RELEASE, ams=True, touch_y=1080))
        refgen = '/soc@0/regulator@ff1000'
        for props, pattern in (
                ({'status': 'disabled'}, 'regulator@ff1000'),
                ({'compatible': sl('qcom,other-regulator')}, 'compatible')):
            dtb = target_dtb(RELEASE, ams=True, extra_props={refgen: props})
            with self.subTest(props=props), \
                    self.assertRaisesRegex(ValueError, pattern):
                verify_env(new, dtb=dtb)
        for env in (old, new):
            missing_tfa = environment(
                env.release, ams=True,
                options={'desktop': True} if env.release == DEFAULT else None,
                panel_state=env.panel_state, haptics=env.haptics,
                remove={board.TFA_FIRMWARE})
            with self.subTest(release=env.release), \
                    self.assertRaisesRegex(ValueError, 'missing TFA amplifier firmware'):
                verify_env(missing_tfa)
        wifi = environment(options={'wifi': True})
        verify_env(wifi)
        disabled_mss = target_dtb(DEFAULT, extra_props={
            'soc@0/remoteproc@4080000': {'status': 'disabled'}})
        with self.assertRaisesRegex(ValueError, 'remoteproc@4080000'):
            verify_env(wifi, dtb=disabled_mss)
        base73 = target_dtb(RELEASE, ams=True)
        for path, firmware in (
                ('/soc@0/ipa@1e40000', 'qcom/sdm845/other/ipa_fws.mbn'),
                ('/soc@0/remoteproc@4080000', 'qcom/sdm845/other/modem.mbn'),
                ('/soc@0/geniqup@8c0000/serial@898000/bluetooth',
                 'OnePlus/other/crnv21.bin')):
            changed = target_dtb(RELEASE, ams=True, extra_props={
                path: {'firmware-name': sl(firmware)}})
            with self.subTest(path=path):
                verify_env(new, dtb=changed)
            rendered = fdt.render(fdt.compare(base73, changed))
            self.assertIn(f'changed {path}', rendered)
            self.assertIn('firmware-name:', rendered)
            self.assertIn(firmware, rendered)
        for path in ('/soc@0/ipa@1e40000', '/soc@0/remoteproc@4080000',
                     '/soc@0/geniqup@8c0000/serial@898000/bluetooth'):
            missing = target_dtb(RELEASE, ams=True, extra_props={
                path: {'firmware-name': None}})
            with self.subTest(missing=path):
                verify_env(new, dtb=missing)
            rendered = fdt.render(fdt.compare(base73, missing))
            self.assertIn(f'changed {path}', rendered)
            self.assertIn('firmware-name:', rendered)
            self.assertIn('<absent>', rendered)
        with self.assertRaisesRegex(ValueError, 'empty entry'):
            verify_env(new, dtb=target_dtb(RELEASE, ams=True, extra_props={
                '/soc@0/ipa@1e40000': {'firmware-name': b'qcom/x\0\0'}}))
        verify_env(old, dtb=target_dtb(DEFAULT, ams=True, extra_props={
            '/soc@0/dma-controller@800000': {'status': 'okay'}}))

    def test_739_storage_dependencies_are_checked(self):
        env = environment(RELEASE, ams=True, panel_state=True)
        verify_env(env)
        nodes = (
            ('/soc@0/ufshc@1d84000', 'qcom,sdm845-ufshc', 'UFS host'),
            ('/soc@0/phy@1d87000', 'qcom,sdm845-qmp-ufs-phy', 'UFS PHY'),
        )
        for path, compatible, purpose in nodes:
            disabled = target_dtb(RELEASE, ams=True, extra_props={path: {'status': 'disabled'}})
            with self.subTest(node=path, state='disabled'), \
                    self.assertRaisesRegex(ValueError, 'must be enabled'):
                verify_env(env, dtb=disabled)
            wrong = target_dtb(RELEASE, ams=True, extra_props={
                path: {'compatible': sl('qcom,other-device')}})
            with self.subTest(node=path, state='compatible'), \
                    self.assertRaisesRegex(ValueError, 'compatible'):
                verify_env(env, dtb=wrong)
            missing = target_dtb(RELEASE, ams=True, omit=(path,))
            with self.subTest(node=path, state='missing'), \
                    self.assertRaisesRegex(ValueError, 'missing required node'):
                verify_env(env, dtb=missing)
        for key in (
                'SCSI', 'BLK_DEV_SD', 'EFI_PARTITION', 'SCSI_UFSHCD',
                'SCSI_UFSHCD_PLATFORM', 'SCSI_UFS_QCOM', 'PHY_QCOM_QMP',
                'PHY_QCOM_QMP_UFS', 'F2FS_FS', 'FS_ENCRYPTION',
                'FS_ENCRYPTION_INLINE_CRYPT', 'BLK_INLINE_ENCRYPTION', 'SCSI_UFS_CRYPTO'):
            values = dict(env.config)
            values[key] = 'n'
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'CONFIG_'+key):
                verify_env(env, image=board_fixture.kernel_image(
                    serialize_config(values)))

    def test_config_driver_contradictions(self):
        for release, changes, pattern in [
            (DEFAULT, {'ARM64': 'n'}, 'ARM64'),
            (DEFAULT, {'MODULES': 'n'}, 'MODULES'),
            (DEFAULT, {'QCOM_GPI_DMA': 'y'}, 'QCOM_GPI_DMA'),
            (DEFAULT, {'ARM64_4K_PAGES': 'n'}, 'ARM64_4K_PAGES'),
            (DEFAULT, {'COMPAT': 'n'}, 'COMPAT'),
            (DEFAULT, {'KUSER_HELPERS': 'n'}, 'KUSER_HELPERS'),
            (DEFAULT, {'DRM_MSM': 'n'}, 'DRM_MSM'),
            (DEFAULT, {'USB_CONFIGFS_ACM': 'n'}, 'USB_CONFIGFS_ACM'),
            (DEFAULT, {'RMI4_CORE': 'y'}, 'RMI4_CORE'),
            (DEFAULT, {'SND_SOC_WCD934X': 'n'}, 'SND_SOC_WCD934X'),
            (DEFAULT, {'QCOM_FASTRPC': 'n'}, 'QCOM_FASTRPC'),
            (DEFAULT, {'BATTERY_BQ27XXX': 'n'}, 'BATTERY_BQ27XXX'),
            (DEFAULT, {'REGULATOR_QCOM_REFGEN': 'y'}, 'REGULATOR_QCOM_REFGEN'),
            (DEFAULT, {'INPUT_QCOM_SPMI_HAPTICS': 'n'},
             'INPUT_QCOM_SPMI_HAPTICS'),
            (DEFAULT, {'CRYPTO_USER_API_HASH': 'n'}, 'CRYPTO_USER_API_HASH'),
            (RELEASE, {'ARM64': 'n'}, 'ARM64'),
            (RELEASE, {'MODULES': 'n'}, 'MODULES'),
            (RELEASE, {'QCOM_GPI_DMA': 'n'}, 'QCOM_GPI_DMA'),
            (RELEASE, {'INPUT_UINPUT': 'n'}, 'INPUT_UINPUT'),
            (RELEASE, {'CRYPTO_USER_API_HASH': 'n'}, 'CRYPTO_USER_API_HASH'),
            (RELEASE, {'INPUT_QCOM_PMI8998_HAPTICS': 'y'},
             'INPUT_QCOM_PMI8998_HAPTICS'),
        ]:
            with self.subTest(release=release, changes=changes):
                env = environment(release, ams=release == RELEASE)
                values = dict(env.config)
                values.update(changes)
                with self.assertRaisesRegex(ValueError, pattern):
                    verify_env(env, image=board_fixture.kernel_image(
                        serialize_config(values)))
        wifi_env = environment(options={'wifi': True})
        for key, value in (('ATH10K', 'n'), ('QCOM_IPA', 'n'),
                           ('QCOM_Q6V5_MSS', 'n')):
            values = dict(wifi_env.config)
            values[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                verify_env(wifi_env, image=board_fixture.kernel_image(
                    serialize_config(values)))
        env739 = environment(RELEASE, ams=True)
        for key, value in (('QCOM_IPA', 'm'), ('QCOM_Q6V5_MSS', 'm'),
                           ('ATH10K', 'm'), ('REGULATOR_QCOM_REFGEN', 'm'),
                           ('QCOM_GPI_DMA', 'n'), ('QCOM_FASTRPC', 'n'),
                           ('CPU_IDLE_GOV_TEO', 'n'), ('CPU_IDLE_GOV_MENU', 'y'),
                           ('DRM_PANEL_SAMSUNG_S6E3FC2X01', 'y'),
                           ('SND_SOC_WCD_COMMON', 'n')):
            values = dict(env739.config)
            values[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                verify_env(env739, image=board_fixture.kernel_image(
                    serialize_config(values)))
        # Module-selected config keys must fail with module and key names.
        desktop = environment(options={'desktop': True}, ams=True)
        for key, value, path in (
                ('INPUT_UINPUT', 'n', 'uinput.ko'),
                ('RMI4_CORE', 'y', 'rmi_core.ko'),
                ('BATTERY_BQ27XXX_I2C', 'n', 'bq27xxx_battery_i2c.ko')):
            values = dict(desktop.config)
            values[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError) as caught:
                verify_env(desktop, image=board_fixture.kernel_image(
                    serialize_config(values)))
            message = str(caught.exception)
            self.assertIn(path, message)
            self.assertIn('CONFIG_' + key, message)
        for release in (DEFAULT, RELEASE):
            env = environment(
                release, ams=release == RELEASE,
                options={'desktop': True} if release == DEFAULT else None)
            for key, logical in (('QCOM_RPROC_COMMON', 'qcom_common'),
                                 ('QCOM_Q6V5_COMMON', 'qcom_q6v5')):
                values = dict(env.config)
                values[key] = 'n'
                path = 'modules/' + logical + '.ko'
                with self.subTest(release=release, key=key), \
                        self.assertRaises(ValueError) as caught:
                    verify_env(env, image=board_fixture.kernel_image(
                        serialize_config(values)))
                message = str(caught.exception)
                self.assertIn(path, message)
                self.assertIn('CONFIG_' + key, message)
        minimal = environment(options={'minimal': True})
        values = dict(minimal.config)
        values.update(INPUT_UINPUT='n', CRYPTO_USER_API_HASH='n')
        verify_env(minimal, image=board_fixture.kernel_image(
            serialize_config(values)))

    def test_kernel_config_extraction_errors(self):
        good = board_fixture.kernel_image(serialize_config(config_values(DEFAULT)))
        raw = good
        self.assertEqual(board.extract_config(raw),
                         serialize_config(config_values(DEFAULT)))
        with self.assertRaisesRegex(ValueError, 'expected one start and end'):
            board.extract_config(raw + board.IKCFG_START)
        with self.assertRaisesRegex(ValueError, 'expected one start and end'):
            board.extract_config(raw.replace(board.IKCFG_END, b''))
        broken = (raw[:raw.index(board.IKCFG_START) + len(board.IKCFG_START)] +
                  b'bad' + raw[raw.index(board.IKCFG_END):])
        with self.assertRaisesRegex(ValueError, 'invalid gzip stream'):
            board.extract_config(broken)
        with self.assertRaisesRegex(ValueError, 'malformed'):
            board.parse_config(b'CONFIG_X=y\nnot a config\n')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            board.parse_config(b'CONFIG_X=y\nCONFIG_X=n\n')

    def test_module_list_order_and_wcd_dependencies(self):
        env739 = environment(RELEASE, ams=True)
        verify_env(env739)
        plan = board.load_plan(env739.mode, board.expected_groups(env739.mode))
        stages = list(dict.fromkeys(stage for stage, _, _ in plan))
        group_stages = [stage for stage in stages if stage.startswith('group:')]
        self.assertEqual(group_stages,
                         ['group:common', 'group:sensors', 'group:audio'])
        env616 = environment(options={'desktop': True}, ams=True)
        plan616 = board.load_plan(env616.mode, board.expected_groups(env616.mode))
        stages616 = list(dict.fromkeys(stage for stage, _, _ in plan616))
        self.assertEqual([stage for stage in stages616 if stage.startswith('group:')],
                         ['group:common', 'group:audio', 'group:sensors'])

        # Reordered or mismatched group files are rejected.
        audio = board.expected_groups(env739.mode)['audio']
        swapped = list(audio)
        i, j = swapped.index('soundwire-bus'), swapped.index('snd-soc-wcd-common')
        swapped[i], swapped[j] = swapped[j], swapped[i]
        bad_group = environment(RELEASE, ams=True, group_override={
            'audio': ''.join('/modules/' + n + '.ko\n' for n in swapped).encode()})
        with self.assertRaisesRegex(ValueError, 'module list or order'):
            verify_env(bad_group)
        with self.assertRaisesRegex(ValueError, 'missing module'):
            verify_env(environment(RELEASE, ams=True, module_removals={
                'modules/snd-soc-wcd-common.ko'}))
        with self.assertRaisesRegex(ValueError, 'unexpected module file'):
            verify_env(environment(RELEASE, ams=True,
                add={'modules/extra.ko': board_fixture.build_module(
                    'extra', RELEASE)}))
        # Missing/reversed/cyclic/duplicate dependencies from real .modinfo.
        depends_bad = environment(RELEASE, ams=True, module_overrides={
            'modules/snd-soc-wcd-common.ko': board_fixture.build_module(
                'snd_soc_wcd_common', RELEASE, 'missing_module')})
        with self.assertRaisesRegex(ValueError, 'missing dependency'):
            verify_env(depends_bad)
        reversed_bad = environment(RELEASE, ams=True, module_overrides={
            'modules/soundwire-bus.ko': board_fixture.build_module(
                'soundwire_bus', RELEASE, 'snd_soc_wcd_common'),
            'modules/snd-soc-wcd-common.ko': board_fixture.build_module(
                'snd_soc_wcd_common', RELEASE, '')})
        with self.assertRaisesRegex(ValueError, 'must precede'):
            verify_env(reversed_bad)
        cycle_bad = environment(RELEASE, ams=True, module_overrides={
            'modules/soundwire-bus.ko': board_fixture.build_module(
                'soundwire_bus', RELEASE, 'snd_soc_wcd_common'),
            'modules/snd-soc-wcd-common.ko': board_fixture.build_module(
                'snd_soc_wcd_common', RELEASE, 'soundwire_bus')})
        with self.assertRaisesRegex(ValueError, 'dependency cycle'):
            verify_env(cycle_bad)
        duplicate_bad = environment(options={'desktop': True}, ams=True,
            module_overrides={'gpi.ko': board_fixture.build_module(
                'rmi_core', DEFAULT)})
        with self.assertRaisesRegex(ValueError, 'does not match filename'):
            verify_env(duplicate_bad)

    def test_module_trial_slots_only_root_fajita_trial(self):
        trial = board_fixture.build_module('fajita_trial', RELEASE)
        verify_env(environment(RELEASE, ams=True, add={
            'trial-1.ko': trial, 'trial-2.ko': trial}))
        amp = board_fixture.build_module('fajita_amp', RELEASE)
        verify_env(environment(RELEASE, ams=True, add={'fajita_amp.ko': amp}))
        for path, name in (
                ('trial-1.ko', 'fajita_vibra'),
                ('trial-2.ko', 'fajita_ams641rw'),
                ('trial-1.ko', 'other')):
            bad = environment(RELEASE, ams=True, add={
                path: board_fixture.build_module(name, RELEASE)})
            with self.subTest(path=path, name=name), \
                    self.assertRaisesRegex(ValueError, 'RAM trial module name'):
                verify_env(bad)
        for path, name in (
                ('modules/trial-1.ko', 'fajita_trial'),
                ('extra/trial-2.ko', 'fajita_trial'),
                ('modules/fajita_amp.ko', 'fajita_amp'),
                ('trial-3.ko', 'fajita_trial')):
            bad = environment(RELEASE, ams=True, add={
                path: board_fixture.build_module(name, RELEASE)})
            with self.subTest(path=path), \
                    self.assertRaisesRegex(ValueError, 'unexpected module file'):
                verify_env(bad)

    def test_runtime_load_order_and_independent_modules(self):
        old = environment(options={'desktop': True, 'resident': True},
                          ams=True, panel_state=True, haptics=True)
        verify_env(old)
        new = environment(RELEASE, options={'resident': True}, ams=True,
                          panel_state=True, haptics=True)
        verify_env(new)

        def plan_details(env):
            plan = board.load_plan(env.mode, board.expected_groups(env.mode))
            positions = {logical: index for index, (_, _, logical)
                         in enumerate(plan)}
            stages = list(dict.fromkeys(stage for stage, _, _ in plan))
            group_stages = [stage for stage in stages
                            if stage.startswith('group:')]
            last_group = max(index for index, (stage, _, _) in enumerate(plan)
                             if stage.startswith('group:'))
            return plan, positions, group_stages, last_group

        _, old_pos, old_groups, old_last = plan_details(old)
        _, new_pos, new_groups, new_last = plan_details(new)
        self.assertEqual(old_groups,
                         ['group:common', 'group:audio', 'group:sensors'])
        self.assertEqual(new_groups,
                         ['group:common', 'group:sensors', 'group:audio'])
        for positions, last in ((old_pos, old_last), (new_pos, new_last)):
            self.assertLess(positions['algif_hash'], positions['qrtr'])
            self.assertLess(positions['fajita_panel_state'], positions['qrtr'])
            self.assertLess(positions['qcom-spmi-rradc'], positions['qrtr'])
            self.assertGreater(positions['uinput'], last)
            self.assertGreater(positions['fajita_vibra'], positions['uinput'])
        self.assertLess(old_pos['qcom_q6v5_pas'], old_pos['fastrpc'])
        self.assertLess(old_pos['fastrpc'], old_pos['fajita_accel'])
        self.assertLess(new_pos['qrtr'], new_pos['fastrpc'])
        self.assertLess(new_pos['fastrpc'], new_pos['qcom_q6v5_pas'])
        self.assertLess(new_pos['fajita_accel'], new_pos['qcom_q6v5_pas'])
        plain = environment(options={'desktop': True}, ams=True)
        plain_names = {name for _, _, name in board.load_plan(
            plain.mode, board.expected_groups(plain.mode))}
        self.assertNotIn('qcom-spmi-rradc', plain_names)
        self.assertNotIn('fajita_vibra', plain_names)

        # Independence is required even when the dependency is earlier.
        for logical, path in (('algif_hash', 'algif_hash.ko'),
                              ('fajita_panel_state',
                               'fajita_panel_state.ko')):
            mutated = module_bytes(logical, DEFAULT, depends='gpi')
            bad = environment(
                options={'desktop': True, 'resident': True}, ams=True,
                panel_state=True, haptics=True,
                module_overrides={path: mutated})
            with self.subTest(logical=logical), \
                    self.assertRaisesRegex(ValueError, 'independent module'):
                verify_env(bad)
        # An independent early module cannot wait for UI-stage uinput.
        for logical, path in (('algif_hash', 'algif_hash.ko'),
                              ('fajita_panel_state',
                               'fajita_panel_state.ko')):
            mutated = module_bytes(logical, DEFAULT, depends='uinput')
            bad = environment(
                options={'desktop': True, 'resident': True}, ams=True,
                panel_state=True, haptics=True,
                module_overrides={path: mutated})
            with self.subTest(logical=logical), \
                    self.assertRaisesRegex(ValueError,
                                           'independent module|must precede'):
                verify_env(bad)
        # A hardware group module cannot depend on UI-stage uinput either.
        mutated = module_bytes('qrtr', DEFAULT, depends='uinput')
        bad = environment(
            options={'desktop': True, 'resident': True}, ams=True,
            panel_state=True, haptics=True,
            module_overrides={'modules/qrtr.ko': mutated})
        with self.assertRaisesRegex(ValueError, 'uinput.*must precede'):
            verify_env(bad)
        missing = module_bytes('qrtr', DEFAULT, depends='not_loaded')
        bad = environment(
            options={'desktop': True, 'resident': True}, ams=True,
            panel_state=True, haptics=True,
            module_overrides={'modules/qrtr.ko': missing})
        with self.assertRaisesRegex(ValueError, 'missing dependency not_loaded'):
            verify_env(bad)

    def test_legacy_wifi_and_mode_specific_firmware_boundaries(self):
        legacy = environment(options={'wifi': True, 'legacy_ipa': True})
        verify_env(legacy)
        # Old wifi images omitted IPA but kept modem/baseband and WLAN files.
        for path in (board.BASEBAND[0], board.WLANMDSP,
                     board.WIRELESS_FIRMWARE[0]):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'missing'):
                verify_env(environment(options={'wifi': True, 'legacy_ipa': True},
                    remove={path}))
        # Preflight must not carry baseband firmware and may omit WLFW.
        preflight = environment(options={'check': 'preflight'})
        verify_env(preflight)
        for row in preflight.records:
            self.assertNotEqual(row[0], board.BASEBAND[0])
        # A desktop 6.16.7 image includes SLPI and sensors; non-desktop does not.
        non_desktop = environment(options={})
        verify_env(non_desktop)
        self.assertNotIn('etc/modules.sensors', non_desktop.tree.rows)
        self.assertNotIn(board.SLPI, dict(non_desktop.records))
        # Unknown/enabled Venus is ignored by firmware checks.
        self.assertTrue(any(row[0] == board.ADSP
                            for row in non_desktop.records))

    def test_entry_wiring_records_and_build_linux739_bundle(self):
        # hardware.verify passes the already verified tree and records to board.
        from unittest.mock import patch
        tree = image.Tree()
        tree.file('init', b'offline\n')
        with patch.object(board, 'verify') as verify_board:
            hardware.verify(tree, Path('/nonexistent'), None, None,
                            board_check=dict(release=DEFAULT, dtb=b'x', image=b'y'))
        verify_board.assert_called_once()
        kwargs = verify_board.call_args.kwargs
        self.assertIs(kwargs['tree'], tree)
        self.assertEqual(kwargs['records'], ())
        self.assertIsNone(kwargs['info'])

        # build_linux739.bundle checks remoteproc nodes, config and real module
        # dependencies through the explicit common -> sensors -> audio plan.
        from build_linux739 import bundle
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / 'work'
            obj = work / 'obj'
            (obj / 'arch/arm64/boot').mkdir(parents=True)
            (obj / 'modules').mkdir()
            (work / 'modules').mkdir()
            config = serialize_config(config_values(RELEASE))
            (obj / '.config').write_bytes(config)
            (obj / 'modules.builtin').write_bytes(
                b'kernel/drivers/regulator/qcom-refgen-regulator.ko\n')
            raw = b'ARMd' + b'Linux version ' + RELEASE.encode() + b' x\0' + bytes(32) + \
                b'IKCFG_ST' + gzip.compress(config, mtime=0) + b'IKCFG_ED'
            (obj / 'arch/arm64/boot/Image.gz').write_bytes(
                gzip.compress(raw, mtime=0))
            (obj / 'arch/arm64/boot/dts/qcom').mkdir(parents=True)
            (obj / 'arch/arm64/boot/dts/qcom/sdm845-oneplus-fajita.dtb').write_bytes(
                target_dtb(RELEASE, ams=False))
            modules = {}
            mode = board.mode_for(
                RELEASE, info_for(RELEASE), ams=True, panel_state=True,
                haptics=True, kernel_power=True)
            plan = board.load_plan(mode, board.expected_groups(mode))
            for _, _, logical in plan:
                modules[logical] = module_bytes(logical, RELEASE)
            for name, data in modules.items():
                if name == 'snd-soc-tfa98xx':
                    data = data + b'dsp-state\0fw-state\0Init complete\n\0'
                folder = work / 'modules' if name.startswith('fajita_') else obj / 'modules'
                (folder / (name + '.ko')).write_bytes(data)
            result = bundle(work, work / 'bundle')
            self.assertEqual(len(result['modules']), len(set(modules)))
            # A broken remoteproc node is caught by the same bundle entry.
            bad_dtb = target_dtb(RELEASE, ams=False, extra_props={
                'remoteproc-adsp': {'firmware-name': sl(fw_name(board.SLPI))}})
            (obj / 'arch/arm64/boot/dts/qcom/sdm845-oneplus-fajita.dtb').write_bytes(bad_dtb)
            with self.assertRaisesRegex(ValueError, 'remoteproc firmware'):
                bundle(work, work / 'bundle2')


if __name__ == '__main__':
    unittest.main()
