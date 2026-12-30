"""Pinned Fajita WLAN kernel for both desktops and isolated RAM diagnostics."""
import llvm739
from image import require

# Built by the same locked defconfig. Keep the original radio archive intact.
RMNET_SIZE = 38536
RMNET_SHA256 = '9c5a5e36c05681bf1c36db9e7520f4be527889f041c57129236aac93a4100810'
DATA = ('data', 'mobile', 'daily')
HANDSET = ('phone', 'incoming', 'daily')
RMNET_STAGES = ('ims', 'voice', *HANDSET, 'data', 'mobile')
ONLINE = ('online', *RMNET_STAGES)
PROVISIONING = ('activation', *ONLINE)
OBSERVERS = ('baseband', *PROVISIONING)
MODEM_ONLY = ('modem', *OBSERVERS)
STAGES = {'preflight': 120, **dict.fromkeys(MODEM_ONLY, 300), 'services': 300,
          'driver': 300, 'host-driver': 300, 'station': 600, 'incoming': 480, 'daily': 600}
WEB_SECONDS = (600, 1800)
INTERACTIVE_MIN = 300
INTERACTIVE_DEFAULT = 600
# Initial association, fixed desktop interactions and a second full
# 60 s lease window after the intentional disconnect.
SETTINGS_MIN = 420
LOCAL = ('services', 'driver')
DIRECT = ('host-driver', 'station')
DRIVERS = ('driver', *DIRECT)
# Both desktops load WLAN modules and firmware. Only daily also starts
# the PR1.3 station services and accepts local WLAN settings.
CELLULAR_WLAN = ('mobile', 'daily')
WLAN_MODULES = (*DRIVERS, *CELLULAR_WLAN)
FIRMWARE = (*LOCAL, *DIRECT, *CELLULAR_WLAN)
WITH_PREFLIGHT = ('modem', 'baseband', 'activation', *LOCAL)
POWERED = (*MODEM_ONLY, *LOCAL, *DIRECT)
POWER_LAUNCHES = tuple('wcn-'+stage for stage in POWERED)
LAUNCHES = ('wcn-preflight', *POWER_LAUNCHES)
WLAN = ('rfkill', 'cfg80211', 'mac80211', 'ath', 'ath10k_core', 'pwrseq-qcom-wcn', 'ath10k_snoc')
OVERLAY = """
&mss_pil { firmware-name = "qcom/sdm845/oneplus6/mba.mbn", "qcom/sdm845/oneplus6/modem.mbn"; status = "okay"; };
&ipa { firmware-name = "qcom/sdm845/oneplus6/ipa_fws.mbn"; status = "okay"; };
&wifi { status = "okay"; };
"""


def seed(config):
    for key in ('QCOM_Q6V5_MSS', 'QCOM_IPA', 'ATH10K'):
        token = f'# CONFIG_{key} is not set'.encode()
        require(config.count(token) == 1, 'unexpected 7.3.9 configuration for '+key)
        config = config.replace(token, f'CONFIG_{key}=m'.encode())
    return config + b'CONFIG_ATH10K_SNOC=m\n'


# Historical radio inputs remain available for archived image checks.
ARCHIVED_KERNEL = {
    'config': '9bfcb839f53864aabf0f9ab60712e9936e6c4d1090b81791fa382c30e4092579',
    'vmlinuz': '3217f473f87f7a75c7061137cd12faab5c564cf656c42e34239df267fdfaaea9',
    'dtb': '216a61bc578a03ebe77b8df6c9abe99795d3d8878ef7b6cd7920ce602af44d07',
    'panel_dtb': 'b27e61140a515f1c2ab9afa813db47e910cbce405c60e1878f400a9f620e8dd2',
    'archive': 'cbaa801268c0927ba0950888bafb959e40a5d47728787820c33fcee2fd94ae8f',
}
MODULES = {
    'reset-qcom-pdc.ko': (9768, '68ab64121ea564e3502fb9a1d7c8367c8819fc0575269b167314a6106a273f8a'),
    'qcom_q6v5_mss.ko': (73368, 'dee54b938fad4e7cf549915d7f5204aef8b0de6e0b78b6312b9ec2439c31e59e'),
    'ipa.ko': (350400, '7aa17759609addbd34a8868a3dad0e289b09b4cc895db89551fb1d68db41a4e8'),
    'rfkill.ko': (53392, '5011c11c24e9c2bdc754e6f2b5a930f39f1c4edf169692eedf547adce1f2d5d7'),
    'cfg80211.ko': (1689560, '8a32d833ea9a49f33681206eadda457c85a62a519aa0195a765f75ab67526829'),
    'mac80211.ko': (1625200, '35470483237684fb6a529291e5c13713c0d1a2b5933993e5459cb97d757f7a29'),
    'ath.ko': (46824, '381dcb01a5b9e98fac2bd11baf87dd7c65eda7f239cbcbe661625bbced9d3e0d'),
    'ath10k_core.ko': (565384, '5c2aca8fd995c7d54b067ccf734df07382147053073096677c5f649a1bd9e45c'),
    'pwrseq-qcom-wcn.ko': (22456, '8e4f86e09e4114c152eb9066a32dcfe438716205169a1e294ad71674a6bc7c8f'),
    'ath10k_snoc.ko': (70448, '304b0e873d49ae94bc2db57376a5bf9a06b81c39b965044d520518a0b1f57ee8'),
}


# The interactive and daily desktops use the WCN3990 disassociation fix.
# Keep the historical listener and other radio bundles verifiable.
ARCHIVED_SETTINGS_ARCHIVE = 'c86d36c44d5d10cf6717729f3c9a2a7068bbffad410bacb5657eea8aa1b024b8'
ARCHIVED_SETTINGS_CORE = (565384, 'd876fb711f41167a5534df7e51dfa1ab4d5c1ebf2cb5d393ed8c491ae12435f0')


KERNEL = llvm739.STATION
SETTINGS_ARCHIVE = KERNEL['archive']


def panel_for(meta):
    import upstart
    if upstart.controller(meta):
        import bluetooth739
        require(stage(meta.get('hardware') or {}) in ('online', 'daily') and
                meta.get('kernel_sha256') == KERNEL['vmlinuz'], 'unexpected Bluetooth board')
        return bluetooth739.PANEL
    return KERNEL['panel_dtb']


def board_for(meta):
    return ARCHIVED_KERNEL if meta.get('kernel_sha256') == ARCHIVED_KERNEL['vmlinuz'] else KERNEL


def pins(base, *, settings=False):
    require(not MODULES.keys() & base['modules'].keys(), 'unexpected radio modules in the offline lock')
    if base['vmlinuz'] == llvm739.OFFLINE['vmlinuz']:
        require(MODULES.keys() == llvm739.RADIO_MODULES.keys(), 'different radio module inventory')
        kernel = KERNEL
        variants = llvm739.RADIO_MODULES.copy()
        if not settings:
            kernel = kernel | {'archive': llvm739.DIAGNOSTIC_ARCHIVE}
            variants['ath10k_core.ko'] = llvm739.DIAGNOSTIC_CORE
    else:
        kernel = ARCHIVED_KERNEL
        variants = MODULES.copy()
        if settings:
            kernel = kernel | {'archive': ARCHIVED_SETTINGS_ARCHIVE}
            variants['ath10k_core.ko'] = ARCHIVED_SETTINGS_CORE
    extra = {k: dict(size=size, sha256=digest) for k, (size, digest) in variants.items()}
    return base | kernel | {'modules': base['modules'] | extra}


def mobile_live(value, seconds):
    """The 300 s proof owns the two private captures. Longer sessions never capture."""
    return (value in CELLULAR_WLAN and type(seconds) is int and
            (INTERACTIVE_MIN if value == 'daily' else 420) <= seconds <= 1800)


def duration(value, seconds, web=False, *, interactive=False):
    if mobile_live(value, seconds):
        return not web and not interactive
    if interactive:
        return (not web and value == 'station' and type(seconds) is int and
                INTERACTIVE_MIN <= seconds <= 1800)
    return (type(seconds) is int and isinstance(value, str) and value in STAGES and
            ((value == 'station' and seconds in WEB_SECONDS) if web else seconds == STAGES[value]))


def resident(info):
    return info.get('resident') is True and info.get('wcn739') in ('station', 'daily')


def legacy_station(info):
    return resident(info) and info['wcn739'] == 'station'


def rehearsal(info):
    return resident(info) and (info.get('rom') or {}).get('source') == 'usb'


def paired_stage(info):
    """ROM previews carry the same pack, with the WLAN permit disabled in PID 1."""
    value = stage(info)
    return None if rehearsal(info) else value


def stage(info):
    if 'wcn739' not in info:
        require(not {'wcn_web', 'wcn_target_check', 'wcn_interactive', 'wcn_settings',
                     'wcn_settings_check', 'baseband_causes', 'baseband_gw', 'baseband_rf'}.intersection(info), 'unexpected WCN option')
        return None
    value = info['wcn739']
    if legacy_station(info):
        # The phone supplies its own access point through conndlgs. A USB
        # rehearsal carries the identical files and no host IAP reader.
        require(info.get('wcn_settings') is True and info.get('wifi') is False
                and all(info.get(k) is True for k in ('desktop', 'mcompositor', 'retail_ui'))
                and type(info.get('seconds')) is int and 120 <= info['seconds'] <= 1800
                and isinstance(info.get('rom'), dict) and info['rom'].get('source') in ('partition', 'usb')
                and set(info) == {'resident', 'rom', 'wcn739', 'wcn_settings', 'desktop', 'mcompositor',
                                  'retail_ui', 'wifi', 'seconds', 'sha256', 'bytes'},
                'invalid resident WLAN desktop')
        return value
    extra = set()
    if 'baseband_causes' in info:
        require(value in OBSERVERS and info['baseband_causes'] is True, 'unexpected baseband status format')
        extra.add('baseband_causes')
    if 'baseband_gw' in info:
        require('baseband_causes' in extra and info['baseband_gw'] is True, 'unexpected GW status format')
        extra.add('baseband_gw')
    require(value not in PROVISIONING or 'baseband_gw' in extra, 'activation requires GW status')
    if 'baseband_rf' in info:
        require(value in PROVISIONING and info['baseband_rf'] is True, 'unexpected radio status format')
        extra.add('baseband_rf')
    require(value not in ONLINE or 'baseband_rf' in extra, 'online requires operating mode samples')
    if 'wcn_target_check' in info:
        require(value == 'station' and info['wcn_target_check'] is True, 'unexpected WLAN identity check')
        extra.add('wcn_target_check')
    if 'wcn_web' in info:
        require(info['wcn_web'] is True and 'wcn_target_check' in extra, 'missing PR1.3 web prerequisites')
        extra.add('wcn_web')
    if 'wcn_interactive' in info:
        require(info['wcn_interactive'] is True and 'wcn_target_check' in extra and 'wcn_web' not in extra,
                'interactive WLAN needs its own station and network identity checks')
        extra.add('wcn_interactive')
    for key, parent in (('wcn_settings', 'wcn_interactive'), ('wcn_settings_check', 'wcn_settings')):
        if key in info:
            require(info[key] is True and parent in extra, 'invalid stock WLAN settings mode')
            extra.add(key)
    if 'wcn_settings_check' in extra:
        require(type(info.get('seconds')) is int and info['seconds'] >= SETTINGS_MIN, 'short WLAN Settings replay')
    if resident(info):
        rom = info.get('rom')
        require(value == 'daily' and isinstance(rom, dict) and rom.get('source') in ('partition', 'usb')
                and type(info.get('seconds')) is int and 120 <= info['seconds'] <= 1800
                and info.get('wifi') is False and all(info.get(k) is True for k in ('desktop', 'mcompositor', 'retail_ui'))
                and set(info) == extra | {'resident', 'rom', 'wcn739', 'desktop', 'mcompositor', 'retail_ui',
                                          'wifi', 'seconds', 'sha256', 'bytes'}, 'invalid resident daily desktop')
        return value
    require(duration(value, info.get('seconds'), info.get('wcn_web'), interactive=info.get('wcn_interactive'))
            and info.get('wifi') is False
            and info.get('desktop') is True and info.get('mcompositor') is True
            and info.get('retail_ui') is True and info.get('startup_muted') is True
            and set(info) == extra | {'wcn739', 'desktop', 'mcompositor', 'retail_ui', 'startup_muted',
                              'wifi', 'seconds', 'sha256', 'bytes'}, 'invalid dedicated 7.3.9 RAM stage')
    return value
