"""Build the optional 6T RAM extension. No USB, downloads or disk images here."""
import gzip
import re
import stat
import zlib

import angrybirds
import frame_time
import image_store
import layout
import linux739
import bluetooth739
import camera739
import moduleinfo
import retail_ui
import resident_xz
import rom
import sensors
import startup_audio
import wcn739
from core.pr13 import audio
from core.pr13.retail import CHINESE_FONT, CHINESE_FONT_SHA256, CHINESE_FONT_SIZE, CHINESE_IME_PIN
from image import PAGE, require, sha, valid_name
from packages import kernel_archive, kernel_module, payload

MAX_WIRE = 64 * 1024**2
MAX_RAW = 160 * 1024**2
# Older RAM transfers can exceed a ROM bank. New daily systems must fit one.
# The bank and its 4 KiB header remain the limit for all resident packages.
RAM_DESKTOP_WIRE = 144 << 20
DESKTOP_RAW = 320 << 20


def setup_bytes(setup):
    from core.pr13 import first_use
    return first_use.EXTRA_BYTES if setup else 0


# The combined driver image unpacks both the mobile TLS
# stack and WCN3990. Wire and resident bank limits remain unchanged.
MOBILE_RAW = DESKTOP_RAW + (4 << 20)
# Reserve exactly the locked font, IM engine and deferred face detection
# library in a Chinese daily desktop. The USB wire limit is unchanged.
DAILY_ZH_RAW = (MOBILE_RAW + CHINESE_FONT_SIZE + CHINESE_IME_PIN['size']
                + sum(pin['size'] for pin in retail_ui.RESIDENT_LATE.values()))


def daily_extra(*, sound=False):
    # The merged pack adds the startup data (including locales and tutorial
    # assets), its late binaries and only the non-shared Bluetooth drivers.
    from core.pr13 import first_use
    assets = sum(n for k, (_, n, _) in first_use.INPUTS.items()
                 if k.startswith(desktop_resource_dirs(False, 'configured')) and k not in first_use.LATE)
    drivers = sum(size for size, _ in bluetooth739.files(True, wlan=True).values())
    return assets + first_use.EXTRA_BYTES + drivers + (audio.SOUND_BYTES if sound else 0)


def daily_zh(stage, resources, upstart_feedback, live_icd=False):
    # Earlier station images still carry the IME in the boot ramdisk.
    return (stage == 'daily' or (stage == 'station' and live_icd)) and upstart_feedback and CHINESE_FONT in (resources or {})


def notification_sounds(resources):
    tones = {name for name in resources if name.startswith('usr/share/sounds/')}
    if not tones:
        return False
    require(tones == audio.SOUNDS.keys() and
            all(isinstance(resources[n], dict) and resources[n].get('sha256') == audio.SOUNDS[n] and
                type(resources[n].get('size')) is int and resources[n]['size'] > 0 for n in tones) and
            sum(resources[n]['size'] for n in tones) == audio.SOUND_BYTES, 'wrong PR1.3 notification sounds')
    return True


def raw_limit(stage, desktop, setup, resources, upstart_feedback, *, live_icd=False):
    extra = setup_bytes(setup)
    if stage == 'daily' and setup:
        extra = daily_extra(sound=notification_sounds(resources or {}))
    if daily_zh(stage, resources, upstart_feedback, live_icd):
        require(resources[CHINESE_FONT] == dict(size=CHINESE_FONT_SIZE, sha256=CHINESE_FONT_SHA256),
                'wrong PR1.3 Chinese font')
        if stage == 'daily':
            return DAILY_ZH_RAW + extra
        return DESKTOP_RAW + CHINESE_IME_PIN['size']
    size = MOBILE_RAW if stage in wcn739.CELLULAR_WLAN else DESKTOP_RAW if desktop else MAX_RAW
    return size + extra



RESOURCE_DIRS = tuple('usr/share/'+d+'/' for d in ('themes', 'fonts', 'l10n', 'mlocale', 'userguide',
                                                 'sounds/ui-tones', 'sounds/ring-tones'))
GAME_RESOURCE_DIRS = RESOURCE_DIRS + (angrybirds.DATA+'/',)
SCAN_SECONDS = 300
DRIVER_SECONDS = 300
CONNECTION_SECONDS = 600

# Three physical CrashDump incidents after starting the modem. The last
# followed a paired scan trial with IPA and WLFW present. Keep ordinary
# Wi-Fi and the old scan build blocked, including in ROM mode.
CRASHDUMP_KERNEL = 'c6ff3e49830aa21a79dd983ca4fcb06c36d4d399b65c54642d49b856e1608fd2'
RADIO_HOLD = 'Wi-Fi held after Qualcomm CrashDump Mode. Use the radio-free build.'


def radio_hold(meta):
    info = meta.get('hardware') or {}
    return ('wifi_connection_only' in info or 'station_events' in info or 'wifi_scan_only' in info or
            'scan_recheck' in info or 'wifi_driver_only' in info or
            bool(info.get('wifi') and meta.get('kernel_sha256') == CRASHDUMP_KERNEL))


NAME = 'hardware.gz'
BOOT = 'etc/hardware.list'
GPU = 'lib/firmware/qcom/'
QUALCOMM = GPU+'sdm845/oneplus6/'
WCN = 'lib/firmware/ath10k/WCN3990/hw1.0/'
REGDB = ('lib/firmware/regulatory.db', 'lib/firmware/regulatory.db.p7s')
BASE_FW = (GPU+'a630_gmu.bin', GPU+'a630_sqe.fw', QUALCOMM+'a630_zap.mbn')
# The bridge links XDamage before the pack can be received.
BASE_FILES = BASE_FW + ('xl/lib/libXdamage.so.1',)
# File names in the pinned kernel APK. Its modules.dep has empty dependency
# lists, so also check the actual modinfo dependencies, in insertion order.
COMMON = ('qrtr qrtr-smd qcom_glink_smem qcom_sysmon qcom_q6v5 qcom_common qcom_pil_info').split()
AUDIO = ('qcom_q6v5_pas lpasscc-sdm845 q6core q6afe snd-q6dsp-common q6afe-dai q6afe-clocks '
         'q6asm q6adm q6routing q6asm-dai q6voice-common q6cvp q6mvm q6cvs q6voice q6voice-dai '
         'slim-qcom-ngd-ctrl regmap-slimbus wcd934x gpio-wcd934x snd-soc-wcd-mbhc '
         'snd-soc-wcd-classh snd-soc-wcd934x snd-soc-tfa98xx snd-soc-qcom-common soundwire-bus '
         'snd-soc-qcom-sdw snd-soc-rl6231 snd-soc-rt5663 snd-soc-sdm845').split()
# The SDM845 MSS also needs its DT reset provider before probe. Unlike
# ELF symbol dependencies this cannot be derived from modinfo.depends.
MODEM = ['reset-qcom-pdc', 'qcom_q6v5_mss']
# Fajita specifies qcom,gsi-loader = "self". The AP must initialize IPA
# and register its MPSS notifier before the first modem power-up.
IPA = ['ipa']
IPA_FILES = {'modules/ipa.ko', QUALCOMM+'ipa_fws.mbn'}
HOST_CHECKS = ('host-power', 'host-wlfw')
POWER_CHECKS = ('power', *HOST_CHECKS)
MODEM_SECONDS = {'preflight': 120, **dict.fromkeys(POWER_CHECKS, 300)}
WLFW_SOAK_SECONDS = 1800
WIFI = 'rfkill cfg80211 libarc4 mac80211 ath ath10k_core ath10k_snoc'.split()


def modem_duration(mode, seconds):
    return (isinstance(mode, str) and type(seconds) is int and
            (seconds == MODEM_SECONDS.get(mode) or (mode == 'host-wlfw' and seconds == WLFW_SOAK_SECONDS)))


def launcher(chinese):
    title = '6T 设置' if chinese else '6T Settings'
    return (f'[Desktop Entry]\nType=Application\nName={title}\nIcon=icon-l-settings\n'
            'Exec=/usr/bin/fajita-settings\nOnlyShowIn=X-MeeGo;\n').encode()


def groups(wifi, modem_check=None, *, wcd_common=False):
    audio = AUDIO
    if wcd_common:
        # Since 7.3 WCD934x needs the shared WCD driver and its SoundWire bus first.
        audio = [k for k in AUDIO if k != 'soundwire-bus']
        i = audio.index('snd-soc-wcd934x')
        audio[i:i] = ['soundwire-bus', 'snd-soc-wcd-common']
    result = {'common': COMMON, 'audio': audio}
    if wifi or modem_check:
        result.update(modem=MODEM, ipa=IPA)
    if modem_check in wcn739.RMNET_STAGES:
        result['ipa'] = [*IPA, 'rmnet']
    if modem_check in wcn739.WLAN_MODULES:
        require(not wifi and wcd_common, 'WCN739 needs the 7.3.9 module order')
        result['wifi'] = wcn739.WLAN
    elif wifi:
        result['wifi'] = WIFI
    return result


def files(wifi, usb_network=False, modem_check=None, *, scan_only=False, connection_only=False, desktop=False,
          web=False, interactive=False):
    """Only regular files. Install AArch64 libraries by SONAME, separate from PR1.3."""
    require(not scan_only or (wifi and not usb_network and not modem_check), 'mixed scan mode')
    require(not connection_only or (wifi and not usb_network and not modem_check and not scan_only),
            'mixed connection mode')
    require(not (web or interactive) or (modem_check == 'station' and desktop and not wifi and not usb_network
            and not (web and interactive)), 'public transport requires the original RAM station')
    web = web or modem_check in wcn739.DATA
    station = wifi and not scan_only
    libs = {
        'mesa-vulkan-freedreno': 'libvulkan_freedreno.so',
        'libgcc': 'libgcc_s.so.1', 'libstdc++': 'libstdc++.so.6.0.34',
        'libffi': 'libffi.so.8.5.3', 'wayland-libs-client': 'libwayland-client.so.0.24.0',
        'spirv-tools': 'libSPIRV-Tools.so', 'eudev-libs': 'libudev.so.1.6.3',
        'qrtr-libs': 'libqrtr.so.1.1', 'zstd-libs': 'libzstd.so.1.6.0',
        'tinyalsa-libs': 'libtinyalsa.so.2.0.0', 'libxdamage': 'libXdamage.so.1.1.0',
        'dbus-libs': 'libdbus-1.so.3.38.5', 'libcap2': 'libcap.so.2.78',
        'libltdl': 'libltdl.so.7.3.3', 'libasyncns': 'libasyncns.so.0.3.1',
        'libgomp': 'libgomp.so.1.0.0', 'libintl': 'libintl.so.8.4.3', 'orc': 'liborc-0.4.so.0.41.0',
        'libsndfile': 'libsndfile.so.1.0.37', 'lame-libs': 'libmp3lame.so.0.0.0',
        'libflac': 'libFLAC.so.12.1.0', 'libogg': 'libogg.so.0.8.6',
        'libvorbis': 'libvorbis.so.0.4.9 libvorbisenc.so.2.0.12',
        'opus': 'libopus.so.0.10.1', 'soxr': 'libsoxr.so.0.1.2',
        'mpg123-libs': 'libmpg123.so.0.49.4', 'speexdsp': 'libspeexdsp.so.1.5.2',
        'tdb-libs': 'libtdb.so.1.4.14', 'libpulse': 'libpulse-simple.so.0.1.1 libpulse.so.0.24.3',
    }
    if station:
        libs.update({'libnl3': 'libnl-3.so.200.26.0 libnl-genl-3.so.200.26.0',
                     'pcsc-lite-libs': 'libpcsclite.so.1'})
    if station or usb_network or web:
        libs.update({'libcrypto3': 'libcrypto.so.3', 'libssl3': 'libssl.so.3'})
    if (station and not connection_only) or usb_network or web:
        libs.update({'libcurl': 'libcurl.so.4.8.0',
                     'libxml2': 'libxml2.so.2.13.9', 'xz-libs': 'liblzma.so.5.8.5',
                     'libidn2': 'libidn2.so.0.4.0', 'libunistring': 'libunistring.so.5.2.1',
                     'c-ares': 'libcares.so.2.19.8', 'nghttp2-libs': 'libnghttp2.so.14.29.4',
                     'libpsl': 'libpsl.so.5.3.5'})
    if web:
        # The fixed endpoints only need TLS and libcurl, never an HTML parser.
        del libs['libxml2'], libs['xz-libs']
    result = {pkg: {'usr/lib/'+name: 'xl/lib/'+re.sub(r'(\.so\.\d+)\..*', r'\1', name)
                    for name in names.split()} for pkg, names in libs.items()}
    # The AArch64 MP3 diagnostic client still uses libpulse 17.
    result['libpulse']['usr/lib/pulseaudio/libpulsecommon-17.0.so'] = 'xl/lib/libpulsecommon-17.0.so'
    if not desktop:
        result['libpulse']['usr/lib/pulseaudio/libpulsecore-17.0.so'] = 'xl/lib/libpulsecore-17.0.so'
        result['pulseaudio'] = {'usr/bin/pulseaudio': 'bin/pulseaudio'}
        for name in ('libprotocol-native', 'module-native-protocol-unix', 'module-pipe-sink',
                     'module-suspend-on-idle'):
            result['pulseaudio']['usr/lib/pulseaudio/modules/'+name+'.so'] = 'xl/lib/'+name+'.so'
    firmware = ['a630_zap.mbn', 'adsp.mbn', 'adspr.jsn', 'adspua.jsn']
    if wifi or modem_check:
        firmware.append('ipa_fws.mbn')
    if wifi or modem_check in POWER_CHECKS or modem_check in wcn739.POWERED:
        firmware += ['mba.mbn', 'modem.mbn', 'modemr.jsn', 'modemuw.jsn']
        result['rmtfs'] = {'usr/bin/rmtfs': 'bin/rmtfs'}
    if wifi or modem_check in ('host-wlfw', *wcn739.FIRMWARE):
        firmware.append('wlanmdsp.mbn')
    if wifi or modem_check in wcn739.WLAN_MODULES:
        result['linux-firmware-ath10k'] = {WCN+n: WCN+n for n in ('board-2.bin.zst', 'firmware-5.bin.zst')}
        result['wireless-regdb'] = {'lib/firmware/'+n: 'lib/firmware/'+n
                                    for n in ('regulatory.db', 'regulatory.db.p7s')}
    if station:
        result['wpa_supplicant'] = {'sbin/wpa_supplicant': 'bin/wpa_supplicant'}
    if station or usb_network:
        result['busybox'] = {'bin/busybox': 'bin/netbox'}
    if (station and not connection_only) or usb_network or web or interactive:
        result['ca-certificates-bundle'] = {'etc/ssl/certs/ca-certificates.crt': 'xl/lib/ca-certificates.crt'}
    result['firmware-oneplus-sdm845'] = {QUALCOMM+n: QUALCOMM+n for n in firmware}
    result['firmware-oneplus-sdm845']['lib/firmware/postmarketos/tfa98xx.cnt'] = 'lib/firmware/tfa98xx.cnt'
    result['firmware-qcom-adreno-a630'] = {n: n for n in BASE_FW[:2]}
    for name in ('pd-mapper', 'tqftpserv'):
        result[name] = {'usr/bin/'+name: 'bin/'+name}
    return result


# A per-user, local-only PulseAudio instance. No hardware source, automatic
# detection, TCP module, or runtime module loading. The RAM FIFO's only
# consumer applies the software volume limit before feeding the 6T speaker.
PULSE = (b'.fail\n'
         b'load-module module-pipe-sink sink_name=fajita file=/run/pulse/out '
         b'format=s16le rate=48000 channels=2 use_system_clock_for_timing=yes\n'
         b'set-default-sink fajita\n'
         b'load-module module-native-protocol-unix socket=/run/pulse/native auth-anonymous=no\n'
         b'load-module module-suspend-on-idle timeout=1\n')
CLIENT = b'autospawn = no\nenable-shm = no\n'
DAEMON = (b'default-sample-format = s16le\ndefault-sample-rate = 48000\n'
          b'default-sample-channels = 2\nflat-volumes = no\nresample-method = trivial\n')
TONES = ('Nokia tune.mp3', 'Message 1.mp3', 'Calendar 1.mp3', 'Clock 1.mp3', 'Marbles.mp3')
WPA = b'ctrl_interface=/run/wpa\np2p_disabled=1\nupdate_config=0\n'
HEADERS = ('zlib-dev', 'tinyalsa-dev', 'vulkan-headers', 'mpg123-dev', 'pulseaudio-dev', 'libxdamage-dev')
WEB_HEADERS = ('curl-dev', 'libxml2-dev')


def prepare(tree, cache, kernel, lock, scratch, wifi, *, embedded=False, usb_network=False,
            modem_check=None, scan_only=False, connection_only=False, desktop=False, nl80211=False, web=False,
            interactive=False, resident=False):
    pins = lock['hardware']
    selections = files(wifi, usb_network, modem_check, scan_only=scan_only, connection_only=connection_only,
                       desktop=desktop, web=web, interactive=interactive)
    if resident and modem_check == 'station':
        selections['xz-libs'] = {'usr/lib/liblzma.so.5.8.5': 'xl/lib/liblzma.so.5'}
    if nl80211:
        require(desktop and not (wifi or modem_check or usb_network or embedded), 'mixed nl80211 payload')
        selections['wireless-regdb'] = {name: name for name in REGDB}
    if desktop:
        sensors.prepare(tree, cache, pins, scratch)
        for pkg, items in sensors.files().items():
            selections.setdefault(pkg, {}).update(items)
    else:
        tree.file('etc/pulse/fajita.pa', PULSE)
        tree.file('etc/pulse/daemon.conf', DAEMON)
        tree.file('etc/pulse/client.conf', CLIENT)
    for name in HEADERS + (('curl-dev',) if web or modem_check in wcn739.DATA else WEB_HEADERS if (wifi and not scan_only and not connection_only) or usb_network else ()):
        with payload(cache/(name+'.apk'), pins['packages'][name+'.apk']) as archive:
            for member in archive:
                if not member.isfile():
                    continue
                if member.name.startswith('usr/include/pulse/'):
                    archive.extract(member, path=scratch/'pulse', filter='data')
                elif member.name.startswith(('usr/include/zlib.h', 'usr/include/zconf.h',
                                             'usr/include/tinyalsa/', 'usr/include/mpg123.h',
                                             'usr/include/fmt123.h', 'usr/include/vulkan/',
                                             'usr/include/X11/extensions/Xdamage.h',
                                             'usr/include/vk_video/', 'usr/include/curl/',
                                             'usr/include/libxml2/')):
                    archive.extract(member, path=scratch/'musl', filter='data')
    for pkg, items in selections.items():
        with payload(cache/(pkg+'.apk'), pins['packages'][pkg+'.apk']) as archive:
            for source, name in items.items():
                member = archive.getmember(source)
                require(member.isfile(), 'expected a regular file '+source)
                tree.file(name, archive.extractfile(member).read(), permissions(name))
    loaded = set()
    pin = lock['packages'].get('kernel.tar')
    require(isinstance(pin, dict), 'missing 7.3.9 kernel.tar package pin')
    with kernel_archive(kernel, pin) as archive:
        names = archive.getnames()
        release = linux739.RELEASE
        if desktop:
            data = kernel_module(archive, names, pin, 'fastrpc')
            fastrpc = moduleinfo.validate('fastrpc.ko', data, release)
            require(sha(data) == pins['sensors'][sensors.MODULE]['sha256']
                    and not fastrpc.depends,
                    'wrong FastRPC ABI')
            tree.file(sensors.MODULE, data, 0o600)
            tree.file('etc/modules.sensors', sensors.MODULES, 0o600)
        early = {} if embedded else {'boot': ['algif_hash']}
        wcd = 'snd-soc-wcd-common.ko' in pins['modules']
        for group, modules in (early | groups(wifi, modem_check, wcd_common=wcd)).items():
            paths = []
            for module in modules:
                filename = module+'.ko'
                if module == 'rmnet':
                    module_path = cache/filename
                    if modem_check == 'daily' and not module_path.exists():
                        # build_linux739 exports modules beside bundle/kernel.tar's directory.
                        module_path = kernel.parent.parent/filename
                        require(module_path.is_file(), 'Build the WCN settings bundle with --rmnet --bluetooth')
                    data = module_path.read_bytes()
                    require(len(data) == wcn739.RMNET_SIZE, 'wrong rmnet size')
                else:
                    data = kernel_module(archive, names, pin, module)
                require(sha(data) == pins['modules'][filename], 'wrong hardware module '+filename)
                info = moduleinfo.validate(filename, data, release)
                require(info.name not in loaded, 'duplicate module '+filename)
                require(all(k in loaded for k in info.depends),
                        'unsatisfied modinfo dependency '+filename)
                loaded.add(info.name)
                name = filename if group == 'boot' else 'modules/'+filename
                tree.file(name, data, 0o600)
                paths.append('/'+name+'\n')
            if group != 'boot':
                tree.file('etc/modules.'+group, ''.join(paths).encode(), 0o600)


def permissions(name):
    if name.startswith(GAME_RESOURCE_DIRS):
        return 0o644
    if name.endswith('.ko'):
        return 0o600
    if name == 'usr/share/qmafw/mafw-gst-renderer-plugin.conf':
        return 0o644
    return 0o644 if name.startswith('lib/firmware/') or name.endswith(('.crt', '.jpg', '.png', '.pvr', '.mp4')) else 0o755


def paths(wifi, usb_network=False, modem_check=None, *, scan_only=False, connection_only=False,
          desktop=False, wcd_common=False, web=False, interactive=False):
    selected = files(wifi, usb_network, modem_check, scan_only=scan_only, connection_only=connection_only,
                     desktop=desktop, web=web, interactive=interactive)
    names = {dest for values in selected.values() for dest in values.values()}
    order = groups(wifi, modem_check, wcd_common=wcd_common)
    names.update('modules/'+m+'.ko' for group in order.values() for m in group)
    return sorted(names.difference(BASE_FILES))


def descriptor(wire, records):
    # Paths are taken from this trusted initramfs file only. No path, file
    # mode or command can be supplied by the USB peer.
    data = f'{sha(wire)} {len(wire)} {sum(len(b) for _, b in records)}\n'
    for name, content in records:
        data += f'{permissions(name):o} {len(content)} /{name}\n'
    return data.encode('ascii')


def desktop_resource_dirs(game, setup):
    dirs = GAME_RESOURCE_DIRS if game else RESOURCE_DIRS
    return dirs + ('usr/share/swipe-tutorial/images/',) if setup else dirs


def desktop_resources(tree, sources, *, game=True, setup=None):
    """Move only original regular data files. Keep the pre-loader MPI logo local."""
    result = {}
    dirs = desktop_resource_dirs(game, setup)
    for name in sorted(sources):
        if name.startswith(dirs) and name not in retail_ui.DESKTOP_FILES:
            item = tree.rows[name]
            require(item.mode == stat.S_IFREG | 0o644 and sha(item.data) == sources[name]['sha256'],
                    'not an original desktop resource '+name)
            if item.data:
                result[name] = dict(size=len(item.data), sha256=sources[name]['sha256'])
    return result


def check_resources(tree, resources, sources, *, game=False, setup=None):
    """Only the initramfs supplies paths. The payload is a flat stream of file contents."""
    require(isinstance(resources, dict) and resources, 'empty resource list')
    dirs = desktop_resource_dirs(game, setup)
    notification_sounds(resources)
    for name, pin in resources.items():
        parent = name.rpartition('/')[0]
        require(name.startswith(dirs) and valid_name(name) and len(name) <= 254 and
                '..' not in name and name not in tree.rows and name not in retail_ui.DESKTOP_FILES and
                parent in tree.rows and stat.S_ISDIR(tree.rows[parent].mode) and
                set(pin) == {'size', 'sha256'} and type(pin['size']) is int and 0 < pin['size'] <= DESKTOP_RAW and
                sources.get(name) == dict(source='/'+name, sha256=pin['sha256']),
                'wrong desktop resource '+name)


DAILY_DECODER = 'xl/lib/libzstd.so.1'


def daily_pack(data, limit, *, decode=False):
    """One bounded, size-bearing Zstandard frame. The USB digest covers it all."""
    import ctypes as c
    import ctypes.util

    path = ctypes.util.find_library('zstd')
    require(path, 'install libzstd for the daily RAM desktop')
    lib = c.CDLL(path)
    src = [c.c_char_p, c.c_size_t]
    dest = [c.c_void_p, c.c_size_t]
    if decode:
        lib.ZSTD_findFrameCompressedSize.argtypes = src
        lib.ZSTD_findFrameCompressedSize.restype = c.c_size_t
        lib.ZSTD_getFrameContentSize.argtypes = src
        lib.ZSTD_getFrameContentSize.restype = c.c_uint64
        size = lib.ZSTD_getFrameContentSize(data, len(data))
        require(0 < size <= limit and lib.ZSTD_findFrameCompressedSize(data, len(data)) == len(data),
                'wrong daily frame length')
        buf = c.create_string_buffer(size)
        lib.ZSTD_decompress.argtypes = dest + src
        lib.ZSTD_decompress.restype = c.c_size_t
        require(lib.ZSTD_decompress(buf, size, data, len(data)) == size, 'bad daily frame')
        return buf.raw
    buf = c.create_string_buffer(limit)
    lib.ZSTD_compress.argtypes = dest + src + [c.c_int]
    lib.ZSTD_compress.restype = c.c_size_t
    # Fit the same frame in either ROM bank including its 4 KiB header.
    size = lib.ZSTD_compress(buf, limit, data, len(data), 18)
    require(0 < size <= limit, 'compressed daily desktop exceeds hardware limit')
    return buf[:size]


def desktop_gzip(raw, limit):
    """Compress the original PR1.3 resources within the desktop memory budget."""
    import ctypes as c
    import ctypes.util
    import os

    path = os.environ.get('HARMATTAN_LIBDEFLATE') or ctypes.util.find_library('deflate')
    require(path, 'install libdeflate or set HARMATTAN_LIBDEFLATE for desktop images')
    lib = c.CDLL(path)
    lib.libdeflate_alloc_compressor.argtypes = [c.c_int]
    lib.libdeflate_alloc_compressor.restype = c.c_void_p
    lib.libdeflate_free_compressor.argtypes = [c.c_void_p]
    lib.libdeflate_free_compressor.restype = None
    encode = lib.libdeflate_gzip_compress
    encode.argtypes = [c.c_void_p, c.c_char_p, c.c_size_t, c.c_void_p, c.c_size_t]
    encode.restype = c.c_size_t
    buf = c.create_string_buffer(limit)
    compressor = lib.libdeflate_alloc_compressor(11)
    require(compressor, 'could not allocate desktop compressor')
    try:
        size = encode(compressor, raw, len(raw), buf, limit)
        require(0 < size <= limit, 'compressed desktop exceeds hardware limit')
        return buf[:size]
    finally:
        lib.libdeflate_free_compressor(compressor)


def pack(tree, out, wifi, seconds, *, rom_source=None, seed=None, usb_network=False,
         modem_check=None, scan_only=False, driver_only=False, connection_only=False, retail=False,
         resident=False, mcompositor=False, cache=None, resources=None, wcn=None, nl80211=False, web=False,
         interactive=False, upstart_feedback=False, live_icd=False, setup=None, bt_stack=False, bluetooth=False,
         write_product=image_store.write_product, overlay=False, resident_layer=None):
    require(bool(mcompositor) == bool(retail), 'invalid compositor pack')
    require(not resident or (retail and rom_source in ('partition', 'usb')), 'invalid resident pack')
    if retail:
        require(not (wifi or modem_check or usb_network or (rom_source and not resident) or scan_only or driver_only or
                     connection_only), 'mixed retail UI pack')
    require(not connection_only or (not rom_source and seconds == CONNECTION_SECONDS),
            'invalid connection session')
    require(not driver_only or (not scan_only and not rom_source and seconds == DRIVER_SECONDS),
            'invalid driver session')
    require(not scan_only or (not rom_source and seconds == SCAN_SECONDS), 'invalid scan session')
    require(not usb_network or (not wifi and not rom_source), 'USB network needs its own image')
    require(modem_check is None or (not wifi and not rom_source and not usb_network and
            modem_duration(modem_check, seconds)), 'mixed or invalid modem check')
    if resident and wcn:
        require(wcn == 'daily' and not interactive and not web and 120 <= seconds <= 1800
                and bt_stack and bluetooth and live_icd and setup == 'configured',
                'resident requires the configured daily network stack')
    elif wcn is not None or web or interactive:
        require(wcn739.duration(wcn, seconds, web, interactive=interactive) and retail and not resident,
                'invalid WCN739 pack')
    selected = paths(wifi, usb_network, modem_check or wcn, scan_only=scan_only or driver_only,
                     connection_only=connection_only, desktop=retail, web=web, interactive=interactive,
                     wcd_common='modules/snd-soc-wcd-common.ko' in tree.rows)
    if nl80211:
        require(wcn is None and retail and not resident and not wifi and
                all(name in tree.rows for name in ('cfg80211.ko', 'rfkill.ko')), 'mixed nl80211 pack')
        selected.extend(REGDB)
    if retail:
        if 'etc/modules.camera' in tree.rows:
            selected.extend(camera739.paths(True))
        if bt_stack:
            selected.extend(bluetooth739.files(bluetooth, wlan=wcn == 'daily'))
        selected.extend(sensors.PACK)
        if not overlay:
            selected.extend(retail_ui.desktop_files(station_rom=resident and wcn == 'station',
                                                    daily_zh=daily_zh(wcn, resources, upstart_feedback, live_icd),
                                                    upstart_feedback=upstart_feedback, setup=setup))
        selected.extend(startup_audio.DECODER)
    if mcompositor:
        import compositor
        selected.extend(compositor.DRIVERS)
        selected.extend(sorted(resources or {}))
    if wcn == 'daily' and setup:
        selected.remove(DAILY_DECODER)
    records = [(name, tree.rows.pop(name).data) for name in selected]
    raw = b''.join(data for _, data in records)
    limit = rom.MAX_WIRE if resident else RAM_DESKTOP_WIRE if retail else MAX_WIRE
    maximum = DESKTOP_RAW if overlay else raw_limit(wcn, retail, setup, resources, upstart_feedback, live_icd=live_icd)
    require(0 < len(raw) <= maximum, f'hardware pack too large: {len(raw)} bytes, limit {maximum}')
    if wcn == 'daily' and setup:
        wire = daily_pack(raw, rom.MAX_WIRE)
    elif retail:
        wire = (cache.hardware(raw, limit, desktop_gzip) if cache else desktop_gzip(raw, limit))
    else:
        wire = cache.hardware(raw, MAX_WIRE) if cache else gzip.compress(raw, compresslevel=6, mtime=0)
    require(0 < len(wire) <= limit, 'hardware pack too large')
    tree.file(BOOT, descriptor(wire, records), 0o600)
    info = dict(sha256=sha(wire), bytes=len(wire), wifi=wifi, seconds=seconds)
    if wcn:
        info['wcn739'] = wcn
        if wcn in wcn739.OBSERVERS:
            info['baseband_causes'] = True
            info['baseband_gw'] = True
            if wcn in wcn739.PROVISIONING:
                info['baseband_rf'] = True
        if wcn == 'station' and not resident:
            info['wcn_target_check'] = True
            if web:
                info['wcn_web'] = True
            if interactive:
                info['wcn_interactive'] = True
    if retail:
        if 'etc/modules.camera' in tree.rows:
            info['camera'] = True
            info['camera_flash'] = True
        info['retail_ui'] = True
        info['desktop'] = True
        if mcompositor:
            info['mcompositor'] = True
        if resident:
            info['resident'] = True
    if modem_check:
        info['modem_check'] = modem_check
        if modem_check in HOST_CHECKS:
            info['host_recheck'] = True
    if wifi:
        info['manual_wifi'] = True
        info['modem_ipa'] = True
    if scan_only:
        info['wifi_scan_only'] = True
        info['scan_recheck'] = True
    if connection_only:
        info['wifi_connection_only'] = True
        info['station_events'] = True
    if driver_only:
        info['wifi_driver_only'] = True
    if usb_network:
        info['usb_network'] = True
    if rom_source:
        require(overlay == (resident_layer is not None), 'missing or unexpected resident layer')
        info['rom'] = rom.save(out, wire, info, source=rom_source, seed=seed, write_product=write_product,
                               layer=resident_layer)
    else:
        write_product(out/NAME, wire)
    return info


def transfer_bytes(folder, info):
    require('embedded' not in info, 'standalone image is not a USB transfer')
    if 'rom' in info:
        require(info['rom']['source'] == 'usb', 'standalone image is not a USB transfer')
        return rom.read(folder, info)
    return wire_bytes(folder, info)


def wire_bytes(folder, info):
    if 'rom' in info:
        return rom.read(folder, info)[PAGE:PAGE+info['bytes']]
    path = folder/NAME
    limit = RAM_DESKTOP_WIRE if info.get('desktop') else MAX_WIRE
    require(type(info['bytes']) is int and 0 < info['bytes'] <= limit and
            not path.is_symlink() and path.is_file() and path.stat().st_size == info['bytes'],
            'unexpected RAM extension length')
    wire = path.read_bytes()
    require(len(wire) == info['bytes'] and sha(wire) == info['sha256'], 'wrong RAM extension')
    return wire


def modem_mode(info):
    if 'modem_check' not in info:
        require('host_recheck' not in info, 'unexpected host power configuration')
        return None
    mode = info['modem_check']
    fields = {'modem_check', 'wifi', 'seconds', 'bytes', 'sha256'}
    if 'host_recheck' in info:
        require(mode in HOST_CHECKS and info['host_recheck'] is True, 'invalid host power configuration')
        fields.add('host_recheck')
    require(set(info) == fields and
            info['wifi'] is False and modem_duration(mode, info['seconds']),
            'invalid dedicated modem check')
    return mode


def host_check(meta, *, launch=False):
    info = meta.get('hardware') or {}
    mode = modem_mode(info)
    if launch and mode in HOST_CHECKS:
        require(info.get('host_recheck') is True, 'older host test is for offline review only')
    return mode if mode in HOST_CHECKS else None


def dedicated_wifi(info, field, seconds):
    if field not in info:
        return False
    flags = {field, 'wifi', 'manual_wifi', 'modem_ipa'}
    if field == 'wifi_scan_only' and 'scan_recheck' in info:
        flags.add('scan_recheck')
    if field == 'wifi_connection_only' and 'station_events' in info:
        flags.add('station_events')
    require(set(info) == flags | {'seconds', 'bytes', 'sha256'} and
            all(info[key] is True for key in flags) and type(info['seconds']) is int and
            info['seconds'] == seconds, 'invalid dedicated WLAN check')
    return True


def scan_mode(info):
    require('scan_recheck' not in info or 'wifi_scan_only' in info, 'missing scan mode')
    return dedicated_wifi(info, 'wifi_scan_only', SCAN_SECONDS)


def guarded_scan(info):
    return scan_mode(info) and info.get('scan_recheck') is True


def driver_mode(info):
    return dedicated_wifi(info, 'wifi_driver_only', DRIVER_SECONDS)


def connection_mode(info):
    require('station_events' not in info or 'wifi_connection_only' in info, 'unexpected station events')
    return dedicated_wifi(info, 'wifi_connection_only', CONNECTION_SECONDS)


def guarded_connection(info):
    return connection_mode(info) and info.get('station_events') is True


def launch_mode(meta):
    """Each guarded trial has a separate authorization and banner."""
    info = meta.get('hardware') or {}
    stage = wcn739.paired_stage(info)
    if stage:
        require(linux739.kernel_identity(meta) == (linux739.RELEASE, wcn739.board_for(meta)['vmlinuz'],
                wcn739.panel_for(meta)) and meta.get('mode') == 'panel', 'wrong WCN739 launch')
        return 'wcn-'+stage
    if meta.get('rescue_copy'):
        require(info.get('boot_audit') is True and info.get('storage_survey') is True and
                not info.get('wifi') and not info.get('modem_check'), 'not a rescue image')
        return 'rescue-copy'
    if meta.get('live_session', {}).get('mode') == 'desk':
        require(retail_ui.mode(meta) and meta['mode'] == 'panel' and meta.get('panel_driver') == 'split' and
                info.get('wifi') is False and not set(info).intersection(('modem_check', 'rom', 'resident',
                'usb_network', 'embedded')) and not radio_hold(meta), 'unpaired panel desktop')
        return 'driver-desk'
    if retail_ui.mode(meta) and meta['mode'] == 'ui-check':
        return 'ui-check'
    if driver_mode(info) or guarded_scan(info) or guarded_connection(info):
        require(meta.get('mode') == 'panel' and meta.get('ams641rw') is True and
                meta.get('kernel_sha256') == CRASHDUMP_KERNEL, RADIO_HOLD)
        if connection_mode(info):
            return 'wifi-connection'
        return 'wlan-driver' if driver_mode(info) else 'passive-scan'
    require(not radio_hold(meta), RADIO_HOLD)
    return host_check(meta, launch=True)


def verify(tree, folder, info, pins, *, standalone=False, resources=None, sources=None,
           board_check=None, game=False, archived_graphics=False, upstart_feedback=False, live_icd=False, setup=None,
           overlay=False):
    require(not overlay or (board_check and board_check.get('overlay') and resources is None and not game),
            'unnecessary retail payload in the OverlayFS hardware pack')
    if resources is not None:
        require(info and info.get('mcompositor') and sources, 'resources require the original desktop')
        check_resources(tree, resources, sources, game=game, setup=setup)
    init = tree.resolve('init')
    if info is None:
        require(BOOT not in tree.rows and b'/bin/load-pack' not in init and
                not any(name in tree.rows for name in BASE_FILES), 'unannounced RAM extension')
        if board_check is not None:
            import board
            board.verify(tree=tree, records=(), info=None, **board_check)
        return
    embedded = info.get('embedded', False)
    if 'embedded' in info:
        require(embedded is True and standalone and set(info) == {'embedded', 'seed', 'wifi', 'seconds'}
                and info['wifi'] is False and rom.seed_ok(info['seed']), 'invalid embedded configuration')
        require(BOOT not in tree.rows and 'bin/load-pack' not in tree.rows and
                b'ROM embedded\n' in init and b'PACK ready' not in init and
                f'CLOCK source=seed value={info["seed"]}\n'.encode() in init and
                b'/run/clock-set' in tree.resolve('bin/hardware') and
                all(s not in init and s not in tree.resolve('bin/hardware')
                    for s in (b'androidboot.slot', b'/sys/class/block', b'/dev/ttyGS0',
                              b'/dev/block/', b'HARMATTAN_UTC=', b'system_b')),
                'unexpected embedded loader or clock')
    else:
        rom.verify(tree, info, standalone)
    wifi = info['wifi']
    require(type(wifi) is bool and type(info['seconds']) is int and 120 <= info['seconds'] <= 1800,
            'invalid hardware options')
    require((b'/bin/load-pack' in init) == (not embedded) and
            (f'HARDWARE session={info["seconds"]} wifi={int(wifi)}\n').encode() in init,
            'wrong hardware mode')
    if not info.get('desktop'):
        require(tree.resolve('etc/pulse/fajita.pa') == PULSE and
                tree.resolve('etc/pulse/daemon.conf') == DAEMON and
                tree.resolve('etc/pulse/client.conf') == CLIENT,
                'wrong local sound service configuration')
    service = tree.resolve('bin/hardware')
    muted = 'startup_muted' in info
    require((b'AUDIO startup input_peak=' in service) == muted and
            (not muted or (info['startup_muted'] is True and info.get('desktop') is True
                           and not info.get('resident') and not standalone)),
            'wrong RAM startup sound policy')
    stage = wcn739.stage(info)
    check = modem_mode(info)
    powered = stage in wcn739.POWERED
    on_device = wcn739.resident(info)
    if stage in wcn739.DATA:
        require(tree.resolve('etc/nsswitch.conf') == b'passwd: files\ngroup: files\nhosts: files dns\n',
                'missing cellular DNS lookup policy')
    from core.pr13.upstart import WLAN_JOB
    managed = WLAN_JOB in tree.rows or (overlay and stage == 'daily')
    probes = stage in wcn739.DATA and not on_device and not managed
    if managed:
        require(stage == 'daily' and b'/bin/cmnet-web' not in service and
                b'/run/icd-wlan-only' not in service, 'unexpected daily probe or SIM startup gate')
    if probes:
        probe = tree.resolve('bin/cmnet-web')
        require(all(token in probe for token in (b'rmnet0', b'libcurl.so.4', b'/xl/lib/ca-certificates.crt',
                                                b'https://www.apple.com/library/test/success.html',
                                                b'https://example.com/')) and b'wlan0' not in probe,
                'wrong cellular HTTPS probe')
    local = stage in wcn739.LOCAL
    wdriver = stage in wcn739.DRIVERS
    require((b'WCN739 stage=preflight\n' in init) == (stage == 'preflight') and
            (b'WCN739 stage=modem\n' in init) == (stage == 'modem') and
            (b'WCN739 stage=baseband\n' in init) == (stage == 'baseband') and
            (b'WCN739 stage=activation\n' in init) == (stage == 'activation') and
            (b'WCN739 stage=mobile\n' in init) == (stage == 'mobile') and
            (b'MOBILE_DESK ready=1\n' in init) == (not on_device and wcn739.mobile_live(stage, info['seconds'])) and
            ('bin/mobile' in tree.rows) == (stage in wcn739.CELLULAR_WLAN) and
            (b'WCN739 stage=daily\n' in init) == (stage == 'daily') and
            (b'WCN739 stage=data\n' in init) == (stage == 'data') and
            (b'BASEBAND listing=1 causes=1 gw=1 activation=1 rf=1 online=1 data=1\n' in service) == (stage in wcn739.DATA) and
            ('bin/cmnet-web' in tree.rows) == probes and
            (b'WCN739 stage=ims\n' in init) == (stage == 'ims') and
            (b'IMSD published=1\n' in service) == (stage in ('ims', 'voice', *wcn739.HANDSET)) and
            (b'WCN739 stage=voice\n' in init) == (stage == 'voice') and
            (b'WCN739 stage=phone\n' in init) == (stage == 'phone') and
            (b'WCN739 stage=incoming\n' in init) == (stage == 'incoming') and
            (stage == 'daily' or (
                (b'VOICE dial=sent\n' in service) == (stage in ('voice', 'phone')) and
                b'PHONE audio=speaker\n' not in service and
                b'pcm_no_constraint=1' not in service)) and
            (b'WCN739 stage=online\n' in init) == (stage == 'online') and
            (b'BASEBAND listing=1 causes=1 gw=1 activation=1 rf=1 online=1\n' in service) == (stage in ('online', 'voice', 'ims', 'phone', 'incoming')) and
            (b'BASEBAND listing=1 causes=1 gw=1 activation=1 rf=1\n' in service) ==
            (stage == 'activation' and bool(info.get('baseband_rf'))) and
            (b'BASEBAND listing=1 causes=1 gw=1 activation=1\n' in service) ==
            (stage == 'activation' and 'baseband_rf' not in info) and
            (b'BASEBAND listing=1 causes=1 gw=1\n' in service) ==
            (stage == 'baseband' and bool(info.get('baseband_gw'))) and
            (b'BASEBAND listing=1 causes=1\n' in service) == (bool(info.get('baseband_causes')) and
                                                             'baseband_gw' not in info) and
            (b'BASEBAND listing=1\n' in service) == (stage == 'baseband' and 'baseband_causes' not in info) and
            all((key in service) == (stage in wcn739.OBSERVERS) for key in
                (b'BASEBAND ', b'baseband_tick')) and
            (b'WCN739 stage=services\n' in init) == (stage == 'services') and
            (b'WCN739 stage=driver\n' in init) == (stage == 'driver') and
            (b'WCN739 stage=host-driver\n' in init) == (stage == 'host-driver') and
            (b'WCN739 stage=station\n' in init) == (stage == 'station') and
            (b'WCN_DESK ready=1\n' in init) == bool(info.get('wcn_interactive')) and
            (b'MODEM confirmed=volume-keys\n' in service) == local and
            (b'WCN_DAEMON eligible=1' in service) == wdriver, 'wrong WCN739 stage executable')
    require((b'MODEM requested=settings\n' in service) == (b'WCN_DESK switch=1\n' in init) == on_device
            and (b'/run/wcn-request' in init) == (b'/run/wcn-request' in service) == on_device
            and (b'WCN_DESK preview=1\n' in init) == (on_device and not standalone),
            'wrong resident WLAN authorization')
    if stage == 'daily':
        dial_tokens = (b'VOICE dial=sent\n', b'PHONE audio=speaker\n', b'pcm_no_constraint=1')
        present = [tok in service for tok in dial_tokens]
        if overlay:
            import pr13_layer
            has_ohm = (pr13_layer.BOARD_DIR + '/' + pr13_layer.OHM_RESOURCE) in tree.rows
            present.append(has_ohm)
        if overlay or 'bin/telephony' in tree.rows:
            client = tree.resolve('bin/telephony')
            present.extend((b'PrivacyOverride\0' in client, b'Terminated\0' in client))
        require(all(present) or not any(present), 'mixed daily VoLTE generation')
    if stage == 'daily' and on_device:
        require((b'/run/wlan-request' in init) == (b'/run/wlan-request' in service) and
                all(path in init for path in (b'/run/up-radio', b'/run/wcn-local', b'/run/bluetooth-request')) and
                (b'/run/cellular-request' in init) == standalone and b'/run/cellular-request' in service and
                b'/bin/cmnet-web' not in service and b'MODEM awaiting=host' not in service and
                b'/run/wcn-contact' in tree.resolve('bin/xbridge'),
                'wrong local daily radio policy')
    if powered:
        require((not standalone or on_device) and 'boot' in tree.rows and tree.rows['boot'].mode == stat.S_IFDIR | 0o700
                and not any(name.startswith('boot/') for name in tree.rows) and
                all(key in service for key in (b'/boot/modem_fs1', b'/boot/modem_fs2', b'/boot/modem_fsg',
                    b'/boot/modem_fsc', b'/sys/class/block', b'/bin/rmtfs', b'MODEM start_errno='))
                and all((key in service) == local for key in (b'MODEM confirm=volume-keys', b'/dev/input/gpio-keys'))
                and (b'MODEM ready=1 ipa=1 link_down=1 wlfw=1' in service) == (stage in ('services', *wcn739.CELLULAR_WLAN))
                and (b'wlfw=1 wlan_down=1' in service) == (stage == 'mobile')
                and (b'MODEM requested=local' in service) == (stage == 'services')
                and (b'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1 wlfw=1' in service) == (stage == 'services')
                and ((b'WCN739 settings=1' in init) == (stage != 'daily')) and (stage == 'daily' or b'GLES swaps=10 ' in init)
                and (b'MODEM awaiting=host' in init) == (not on_device and (stage in wcn739.MODEM_ONLY or stage in wcn739.DIRECT))
                and (b'MODEM confirmed=volume-keys' in init) == local
                and b'RADIO_LOG ready=1' in init
                and not any(key in service for key in (b'/bin/wpa_supplicant', b'/bin/netbox',
                    b'MODEM requested=button', b'WIFI ', b'/run/wifi-state'))
                and (b'WLAN inserting=' in service) == (stage in wcn739.WLAN_MODULES)
                and (b'MODEM running=1 rmtfs=1 interface=1' in service) == wdriver,
                'wrong WCN739 authorization or RAM calibration policy')
    if stage == 'preflight':
        require(not standalone and 'boot' not in tree.rows and not any(name.startswith('boot/') for name in tree.rows)
                and not any(s in service for s in (b'/bin/rmtfs', b'/bin/wpa_supplicant', b'/sys/class/block',
                            b'MODEM start_errno=', b'/boot/modem_', b'WLAN inserting=')),
                'unexpected baseband or station tools in WCN739 preflight')
    scan = scan_mode(info)
    driver = driver_mode(info)
    guarded = guarded_scan(info)
    connection = connection_mode(info)
    monitored = driver or guarded or connection
    station = wifi and not (scan or driver)
    require((b'WLAN_TEST driver=1\n' in init) == driver and (b'WLAN permit=' in init) == (monitored or wdriver) and
            (b'WLAN armed=button\n' in service) == monitored, 'wrong driver test executable')
    require((b'WIFI_TEST passive=1\n' in init) == (scan and not guarded) and
            (b'WIFI_TEST passive=1 guarded=1\n' in init) == guarded and
            (b'WIFI scan=passive api=nl80211' in service) == scan, 'wrong scan executable')
    revised = guarded_connection(info)
    require((b'WIFI_TEST connection=1 guarded=1\n' in init) == (connection and not revised) and
            (b'WIFI_TEST connection=1 guarded=1 events=2\n' in init) == revised and
            (b'WIFI scan=no_profile' in service) == revised and
            (b'WIFI monitor carrier=1 ipv4=1 ms=' in service) == connection, 'wrong connection executable')
    if connection:
        settings = tree.resolve('usr/bin/fajita-settings')
        require(not standalone and 'boot' in tree.rows and tree.rows['boot'].mode == stat.S_IFDIR | 0o700
                and not any(name.startswith('boot/') for name in tree.rows)
                and not (set(paths(True)) - set(paths(True, connection_only=True))).intersection(tree.rows)
                and 'lib/libnss_dns.so.2' not in tree.rows and b'/run/wifi-state' not in service
                and all(item in service for item in (b'/bin/wpa_supplicant', b'/bin/netbox', b'/bin/rmtfs',
                    b'WIFI station=starting', b'STA_AUTOCONNECT 0', b'WIFI association=completed',
                    b'WIFI lease=ipv4', b'/sys/class/net/wlan0/carrier', b'key_mgmt=WPA2-PSK',
                    b'group_cipher=CCMP', b'pairwise_cipher=CCMP', b'CTRL-EVENT-DISCONNECTED'))
                and any(key in settings for key in (b'Confirm start', '确认开启'.encode()))
                and any(key in settings for key in (b'Wi-Fi password', '无线网络密码'.encode())),
                'incomplete or mixed connection test')
    if scan or driver:
        settings = tree.resolve('usr/bin/fajita-settings')
        require(not standalone and
                any(button in settings for button in (b'Confirm scan', '确认扫描'.encode())) == scan
                and any(button in settings for button in (b'Confirm load', '确认加载'.encode())) == driver
                and not any(key in settings for key in (b'Wi-Fi password', '无线网络密码'.encode()))
                and 'boot' in tree.rows and tree.rows['boot'].mode == stat.S_IFDIR | 0o700
                and not any(name.startswith('boot/') for name in tree.rows)
                and not (set(paths(True)) - set(paths(True, scan_only=True))).intersection(tree.rows)
                and 'lib/libnss_dns.so.2' not in tree.rows
                and not any(key in service for key in (b'/bin/wpa_supplicant', b'/bin/netbox',
                                                       b'WIFI association=', b'/run/wifi-state'))
                and all((key in service) == scan for key in (b'WIFI scan=complete bss=', b'WIFI monitor '))
                and all(key in service for key in (b'/bin/rmtfs', b'MODEM running=1 rmtfs=1 interface=1')),
                'unexpected station or missing diagnostic controls')
        if guarded:
            require(all(key in service for key in (b'WIFI scan=opening', b'WIFI scan=up carrier=0',
                        b'WIFI scan=ack', b'WIFI scan=results', b'/sys/class/net/wlan0/carrier')) and
                    any(key in settings for key in (b'Scan complete. %1 BSS', '扫描完成，%1 条结果'.encode())),
                    'missing guarded passive scan evidence')
    if monitored or wdriver:
        require(b'RADIO_LOG ready=1' in init and (not driver or b'WIFI ' not in service) and
                all(key in service for key in (b'/boot/modem_fs2', b'/boot/modem_fsg', b'/boot/modem_fsc',
                    b'/sys/class/block', b'WLAN inserting=', b'WLAN inserted=', b'WLAN monitor down=1 ',
                    b'/sys/class/net/wlan0/flags', b'/sys/class/net/wlan0/phy80211',
                    b'/sys/bus/platform/drivers/ath10k_snoc/18800000.wifi')), 'missing driver monitor')
    power = check in POWER_CHECKS or powered
    host_power = check in HOST_CHECKS
    recheck = info.get('host_recheck', False) or monitored or powered
    require((b'/config/usb_gadget/h/UDC' in service) == (recheck and not on_device) and
            (not recheck or b'RADIO_WINDOW ms=' in service), 'missing or unexpected live USB recheck')
    wlfw = check == 'host-wlfw'
    # Preserve offline inspection of the first power-only image, which
    # also waited for WLFW. Its failed report must never count as ready.
    old_power = check == 'power' and b'MODEM monitor running=1 rmtfs=1 ipa=1 wlfw=1 ' in service
    if check:
        settings = tree.resolve('usr/bin/fajita-settings')
        # The firmware-only observation has no host WLAN stack, module
        # list, station client or scan capability. Check the base too.
        require(not (set(paths(True)) - set(paths(False, modem_check=check))).intersection(tree.rows)
                and not {'bin/web-read', 'etc/modules.wifi', 'etc/wpa.conf'}.intersection(tree.rows)
                and (b'MODEM ready=1 ipa=1 link_down=1 wlfw=1' in service) == wlfw
                and (b'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1 wlfw=1 ' in service) == wlfw
                and (info['seconds'] != WLFW_SOAK_SECONDS or b'RADIO_WINDOW ms=' in service)
                and any(note in settings for note in (b'WLAN firmware only.', '仅观察 WLAN 固件服务'.encode())) == wlfw,
                'unexpected modem diagnostic inputs')
        require(any(button in settings for button in (b'Power on once', '确认上电'.encode())) == (check == 'power') and
                any(note in settings for note in (b'Paired host test', '配对主机测试'.encode())) == host_power and
                ('boot' in tree.rows) == power and
                (not power or tree.rows['boot'].mode == stat.S_IFDIR | 0o700) and
                not any(name.startswith('boot/') for name in tree.rows) and
                all((path in service) == power for path in
                    (b'/boot/modem_fs1', b'/boot/modem_fs2', b'/boot/modem_fsg', b'/boot/modem_fsc')),
                'wrong modem confirmation or calibration path')
    require((b'MODEM_TEST mode=' in init) == bool(check or stage == 'preflight') and
            (b'MODEM preflight ' in service) == ((check or stage) == 'preflight') and
            (b'MODEM requested=button' in service) == (check == 'power') and
            (b'MODEM requested=host' in service) == (not on_device and (host_power or stage in wcn739.MODEM_ONLY or stage in wcn739.DIRECT)) and
            (b'/run/host-power-once' in service) == (host_power or monitored or powered) and
            (b'/run/host-power-once' in init) == (host_power or monitored or powered) and
            (b'MODEM host_check=1' in init) == (host_power or (powered and not wdriver)) and
            (b'MODEM ready=1 ipa=1 link_down=1' in service) == (power and not old_power and not wdriver) and
            ((b'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=' +
              (b'%d ' if stage in wcn739.RMNET_STAGES else b'1 ')) in service) == (power and not old_power and not wdriver) and
            (not check or (not standalone and ('MODEM_TEST mode='+check+'\n').encode() in init and
                           b'/bin/wpa_supplicant' not in service and
                           b'MODEM running=1 rmtfs=1 interface=1' not in service and
                           (b'MODEM start_errno=' in service) == power and
                           (b'/bin/rmtfs' in service) == power and
                           (b'/sys/class/block' in service) == power)),
            'modem check executable mismatch')
    # Old manual captures remain inspectable offline. Their two missing
    # files, module list and event format cannot be mixed with the new one.
    ipa = 'modem_ipa' in info or bool(check or stage)
    require(('modem_ipa' not in info or (wifi and info['modem_ipa'] is True)) and
            ('etc/modules.ipa' in tree.rows) == ipa and
            (b'/sys/class/rmtfs/qcom_rmtfs_mem1/phys_addr' in service) == ipa and
            (b'/net/rmnet_ipa0/flags' in service) == ipa and
            (b'MODEM services=1 recovery=disabled' in service) == (ipa and (check or stage) != 'preflight') and
            (b'MODEM ready=1 ipa=1 wlfw=1' in service) == ((wifi and ipa) or old_power or wdriver) and
            not IPA_FILES.intersection(tree.rows), 'wrong modem IPA policy')
    require(info.get('manual_wifi', False) is wifi and
            (b'MODEM requested=manual' in service) == (wifi or stage == 'driver') and
            (b'MODEM deferred=1' in service) == (wifi or power) and
            (b'/boot/modem_fs1' in service) == (wifi or power) and
            ('etc/wpa.conf' in tree.rows) == station and
            ('etc/modules.modem' in tree.rows) == (wifi or bool(check or stage)) and
            ('etc/modules.wifi' in tree.rows) == (wifi or stage in wcn739.WLAN_MODULES),
            'radio does not match the calibration policy')
    mic = info.get('acoustic_check', False)
    incoming = stage in ('incoming', 'daily')
    require(type(mic) is bool and not (mic and (wifi or incoming)) and
            (b'AUDIO acoustic=speaker ' in service) == mic and
            (b'PHONE meter=started' in service) == incoming and
            all((key in service) == (mic or incoming) for key in
                (b'AMIC MUX6', b'MultiMedia4 Mixer SLIMBUS_1_TX')),
            'wrong acoustic test policy')
    survey = info.get('storage_survey', False)
    require(type(survey) is bool and not (survey and (wifi or mic or info['seconds'] != 120)),
            'wrong storage survey policy')
    audit = info.get('boot_audit', False)
    require((b'STORAGE name=' in service) == survey and
            (b'SURVEY signatures-only' in init) == (survey and not audit), 'wrong storage survey executable')
    require(type(audit) is bool and (not audit or survey and not standalone and not check)
            and (b'EFI PART' in service) == (b'SURVEY read-only boot audit' in init) == audit
            and (b'BOOT_AUDIT gpt=' in service) == (b'BOOT_AUDIT pair=' in service) == audit,
            'wrong boot audit policy')
    data_check = info.get('userdata_check', False)
    require(type(data_check) is bool and (not data_check or audit and info.get('mcompositor')
            and 'etc/rescue' not in tree.rows) and (b'MYDOCS ro=' in init) == data_check
            and (b'nodiscard,background_gc=off' in init) == (data_check or
                 (standalone and b'MYDOCS-A/' in init)),
            'wrong userdata check policy')
    if station:
        require(tree.resolve('etc/wpa.conf') == WPA, 'unexpected station configuration')
    usb_network = info.get('usb_network', False)
    require(type(usb_network) is bool and
            (not usb_network or not (standalone or survey or mic or wifi or 'rom' in info)) and
            all((key in init) == usb_network for key in (b'/functions/ecm.usb0', b'USB_NET mode=manual')) and
            all((key in service) == usb_network for key in (b'USB_NET requested=manual', b'/run/usb-online',
                                                              b'/sys/class/net/usb0/carrier')),
            'unexpected USB network policy')
    web = (station and not connection) or usb_network
    require(('bin/web-read' in tree.rows) == web, 'unexpected HTTPS reader mode')
    if web:
        reader = tree.resolve('bin/web-read')
        require((b'/run/usb-online' in reader) == usb_network and
                (b'/run/wifi-state' in reader) == wifi and
                b'libcurl.so.4' in reader and b'libxml2.so.2' in reader and
                b'/xl/lib/ca-certificates.crt' in reader, 'incomplete HTTPS reader')
    # Radio-free builds must also exclude all modem-specific inputs from the
    # root image, including files outside the transport descriptor.
    combined = stage == 'daily' and setup
    if not wifi:
        forbidden = set(paths(True)) - set(paths(False))
        if wcn739.legacy_station(info):
            # The authenticated payload is decoded before any pack file exists.
            name = 'xl/lib/liblzma.so.5'
            forbidden.remove(name)
            item = tree.rows.get(name)
            require(item and item.mode == stat.S_IFREG | 0o755 and
                    pins['files'][name]['size'] == len(item.data) and sha(item.data) == pins['files'][name]['sha256']
                    and b'lzma_stream_buffer_decode' in tree.resolve('bin/load-pack'), 'wrong XZ decoder')
        require(not forbidden.intersection(tree.rows),
                'wireless input in a radio-free image')
    if not embedded:
        wire = wire_bytes(folder, info)
        limit = DESKTOP_RAW if overlay else raw_limit(stage, info.get('desktop'), setup, resources, upstart_feedback, live_icd=live_icd)
        if wcn739.legacy_station(info):
            raw = resident_xz.decompress(wire, limit)
        elif combined:
            raw = daily_pack(wire, limit, decode=True)
        else:
            stream = zlib.decompressobj(31)
            raw = stream.decompress(wire, limit + 1)
            require(stream.eof and not stream.unused_data and 0 < len(raw) <= limit, 'bad hardware stream')
    records, offset = [], 0
    wcd = 'snd-soc-wcd-common.ko' in pins['modules']
    selected = paths(wifi, usb_network, check or stage, scan_only=scan or driver, connection_only=connection,
                     desktop=info.get('desktop', False), wcd_common=wcd, web=info.get('wcn_web', False),
                     interactive=info.get('wcn_interactive', False) or wcn739.legacy_station(info))
    if combined:
        selected.remove(DAILY_DECODER)
        decoder = tree.rows.get(DAILY_DECODER)
        require(decoder and decoder.mode == stat.S_IFREG | 0o755 and
                sha(decoder.data) == pins['files'][DAILY_DECODER]['sha256'] and
                b'ZSTD_decompress' in tree.resolve('bin/load-pack'), 'wrong daily Zstandard decoder')
    if board_check and board_check.get('nl80211'):
        selected.extend(REGDB)
    for name in selected:
        if not ipa and name in IPA_FILES:
            continue
        expected = pins['modules'][name.split('/')[-1]] if name.endswith('.ko') else pins['files'][name]['sha256']
        length = pins['lengths'][name] if name.endswith('.ko') else pins['files'][name]['size']
        if embedded:
            entry = tree.rows.get(name)
            require(entry and entry.mode == stat.S_IFREG | permissions(name) and
                    len(entry.data) == length and sha(entry.data) == expected, 'wrong embedded file '+name)
        else:
            data = raw[offset:offset+length]
            require(len(data) == length and sha(data) == expected and name not in tree.rows,
                    'wrong packed file '+name)
            offset += length
            records.append((name, data))
    enabled = info.get('camera', False)
    require(('etc/modules.camera' in tree.rows) == ('bin/camss' in tree.rows) ==
            (b'/bin/camss' in service) == ('usr/lib/libfajita-camera.so' in tree.rows) ==
            ('etc/camera.conf' in tree.rows) == enabled, 'camera mode mismatch')
    for name, digest in camera739.PLUGINS.items():
        require((name in tree.rows) == enabled and (not enabled or
                sha(tree.resolve(name)) == digest), 'wrong PR1.3 camera plugin '+name)
    if enabled:
        require(tree.resolve('etc/camera.conf') == camera739.CONFIG_FILE, 'wrong board camera profile')
        flash = info.get('camera_flash', False)
        require(tree.resolve('etc/modules.camera') == camera739.module_list(flash), 'wrong camera module order')
        for name, path in zip(camera739.modules(flash), camera739.paths(flash)):
            length, _ = camera739.MODULES[name]
            require(path not in tree.rows, 'duplicate camera driver')
            records.append((path, camera739.checked(name, raw[offset:offset+length])))
            offset += length
    if board_check and board_check.get('bt_stack'):
        require(info.get('desktop') and not embedded, 'invalid Bluetooth extension')
        for name, (size, digest) in bluetooth739.files(board_check.get('bluetooth'), wlan=stage == 'daily').items():
            data = raw[offset:offset+size]
            require(name not in tree.rows and len(data) == size and sha(data) == digest,
                    'wrong Bluetooth input '+name)
            records.append((name, data))
            offset += size
    if info.get('desktop'):
        require(not embedded and sensors.registry(tree) == pins['registry'] and
                tree.resolve('etc/modules.sensors') == sensors.MODULES and
                set(sensors.PACK) == set(pins['sensors']) | set(sensors.DRIVERS), 'incomplete sensor transport')
        for name in sensors.PACK:
            pin = pins[sensors.DRIVERS[name]] if name in sensors.DRIVERS else pins['sensors'][name]
            data = raw[offset:offset+pin['size']]
            require(len(data) == pin['size'] and sha(data) == pin['sha256'] and name not in tree.rows,
                    'changed sensor input '+name)
            records.append((name, data))
            offset += len(data)
    late = {}
    if info.get('retail_ui'):
        require(not (embedded or wifi or check or usb_network) and
                ('rom' in info) == info.get('resident', False) and (not standalone or 'rom' in info),
                'mixed retail UI extension')
        files = retail_ui.LATE
        if overlay:
            files = startup_audio.DECODER
        elif info.get('desktop'):
            # Earlier captures either omitted the game or carried its code
            # in the boot archive. Their pack order remains verifiable.
            files = (retail_ui.desktop_files(station_rom=wcn739.legacy_station(info), upstart_feedback=upstart_feedback,
                                             daily_zh=daily_zh(stage, resources, upstart_feedback, live_icd), setup=setup)
                     if game and angrybirds.BINARY not in tree.rows
                     else retail_ui.LEGACY_DESKTOP_FILES) | startup_audio.DECODER
        for name, pin in files.items():
            data = raw[offset:offset+pin['size']]
            require(len(data) == pin['size'] and sha(data) == pin['sha256'] and name not in tree.rows
                    and ('/'+name).encode() in tree.resolve('bin/load-pack'),
                    'wrong original file in extension '+name)
            offset += len(data)
            late[name] = data
            records.append((name, data))
    if 'mcompositor' in info:
        import compositor
        require(info['mcompositor'] is True and info.get('desktop') and info.get('retail_ui') and
                not embedded and (not standalone or info.get('resident')), 'unexpected ES2 driver pack')
        drivers = compositor.ARCHIVED_DRIVERS if archived_graphics else compositor.DRIVERS
        for name, (length, digest) in drivers.items():
            data = raw[offset:offset+length]
            require(len(data) == length and sha(data) == digest and name not in tree.rows,
                    'wrong Adreno library in pack '+name)
            records.append((name, data))
            offset += length
    if resources:
        for name, pin in sorted(resources.items()):
            data = raw[offset:offset+pin['size']]
            require(len(data) == pin['size'] and sha(data) == pin['sha256'], 'changed system resource '+name)
            records.append((name, data))
            late[name] = data
            offset += len(data)
    if not embedded:
        require(offset == len(raw) and tree.resolve(BOOT) == descriptor(wire, records) and
                tree.rows[BOOT].mode == stat.S_IFREG | 0o600, 'wrong RAM extension plan')
    for name in BASE_FILES:
        require(sha(tree.resolve(name)) == pins['files'][name]['sha256'], 'changed graphics input '+name)
    for group, modules in groups(wifi, check or stage, wcd_common=wcd).items():
        if group == 'ipa' and not ipa:
            continue
        require(tree.resolve('etc/modules.'+group) ==
                ''.join('/modules/'+m+'.ko\n' for m in modules).encode(), 'wrong module order')
    if board_check is not None:
        import board
        board.verify(tree=tree, records=records, info=info, **board_check)
    return late


def control_reply(text, *, desktop):
    """Require the reply from the one control client compiled into this image."""
    panel = re.findall(r'^PANEL controls=(.*)$', text, re.M)
    settings = re.findall(r'^EXIT settings-check=(.*)$', text, re.M)
    if desktop:
        require(panel == ['ready'] and not settings, 'missing desktop driver reply or unexpected diagnostics')
        return dict(panel_controls=True)
    require(not panel, 'unexpected desktop reply in diagnostics')
    return dict(settings_check=settings == ['0'])


def pcm_progress(text, muted):
    flow = re.findall(r'^AUDIO flow written=(\d+) hw=(\d+) app=(\d+) state=(\d+) peak=(\d+)$', text, re.M)
    startup = re.findall(r'^AUDIO startup (.*)$', text, re.M)
    require(len(startup) == int(muted), 'unexpected or missing startup mute report')
    if muted:
        peak = re.fullmatch(r'input_peak=(\d+)', startup[0])
        require(peak and 0 < int(peak[1]) <= 10240 and flow and flow[0][4] == '0' and
                len(flow) == len(re.findall(r'^AUDIO flow ', text, re.M)) and
                text.index('AUDIO startup ') < text.index('AUDIO flow ') < text.find('AUDIO pcm='),
                'missing startup signal or non-silent RAM startup')
    return bool(flow) and '\nAUDIO write_error=' not in text and all(
        int(written) == int(app) and 0 < int(hw) <= int(app) and state == '3' and
        ((muted and i == 0) or 0 < int(peak) <= 10240)
        for i, (written, hw, app, state, peak) in enumerate(flow))


def verify_station_preview(text):
    """A USB ROM rehearsal can exercise the desktop, never an RF trial."""
    require(re.findall(r'^(?:MODEM |WLAN |WIFI |WCN_|RADIO_|MOBILE[ _]|BASEBAND |VOICE |PHONE |IMSD |'
                       r'SERVING |HCI |DRIVER group=(?:modem|ipa|wifi) ).*$', text, re.M)
            == ['RADIO_LOG ready=1', 'MODEM deferred=1']
            and '\nWCN739 settings=' not in text and '\nEarly return:' not in text,
            'unexpected radio activity in ROM rehearsal')


def observations(text, info, updates, *, expired_scan=False, early_cell=False):
    """Return separate evidence levels. A successful write cannot tell us what a person heard."""
    header = f'HARDWARE session={info["seconds"]} wifi={int(info["wifi"])}'
    require(text.splitlines().count(header) == 1 and text.count('\nPACK ready\n') == 1 and
            re.findall(r'^PACK result=(.*)$', text, re.M) == ['0'], 'missing RAM extension receipt')
    require(text.splitlines().count('ROM rehearsal') == int('rom' in info), 'wrong ROM receipt')
    if info.get('resident'):
        supply = [line for line in text.splitlines() if line.startswith('SUPPLY ')]
        require(len(supply) >= 3 and all(line.startswith('SUPPLY pmi8998-charger online=1 ') and
                ' health=Good ' in line for line in supply), 'missing matched charger observations')
    stage = wcn739.stage(info)
    check = modem_mode(info) or wcn739.paired_stage(info)
    require(bool(re.search(r'^BASEBAND\b', text, re.M)) == (check in wcn739.OBSERVERS),
            'unexpected or missing baseband report')
    require(re.findall(r'^WCN739 stage=(.*)$', text, re.M) == ([stage] if stage else []),
            'wrong WCN739 report')
    preview = wcn739.rehearsal(info)
    if preview:
        verify_station_preview(text)
        stage = None
    require(('\nWCN_DESK ' in text) == bool(info.get('wcn_interactive')), 'unexpected interactive WLAN report')
    require(('\nWCN_UI ' in text) == bool(info.get('wcn_settings_check')), 'unexpected WLAN settings report')
    require(('\nWCN_WEB ' in text) == bool(info.get('wcn_web')), 'unexpected public web report')
    require(text.count('\nMODEM_TEST ') == int(bool(check) and stage not in wcn739.POWERED), 'wrong modem check banner')
    scan = scan_mode(info)
    connection = connection_mode(info)
    require(text.count('\nWIFI_TEST ') == int(scan or connection), 'wrong Wi-Fi test banner')
    driver = driver_mode(info)
    require(text.count('\nWLAN_TEST ') == int(driver) and
            (stage in wcn739.WLAN_MODULES or driver or connection or guarded_scan(info) or '\nWLAN ' not in text),
            'wrong driver check banner')
    completed = re.findall(r'^GPU completed=(\d+) dispatch_ms=(\d+) fallback=([01])$', text, re.M)
    require(len(completed) == 1, 'missing GPU completion counters')
    frames, elapsed, fallback = map(int, completed[0])
    damage = re.findall(r'^GPU damage=([01])$', text, re.M)
    reads = re.findall(r'^GPU reads=(\d+) skipped=(\d+)$', text, re.M)
    require(len(damage) == len(reads) == 1 and int(reads[0][0]) >= updates and
            (damage == ['1'] or not int(reads[0][1])), 'inconsistent display activity')
    failures = re.findall(r'^GPU fallback step=(-?\d+)(?: vk_result=(-?[1-9]\d{0,9}))?$', text, re.M)
    require(0 <= frames <= updates and
            (text.count('\nGPU device=630 backend=turnip compare=exact\n') == int(frames > 0)) and
            text.count('\nGPU fallback step=') == len(failures) == fallback, 'inconsistent GPU evidence')
    audio = re.findall(r'^AUDIO pcm=2 rate=48000 frames=([1-9]\d*) drained=([1-9]\d*)$', text, re.M)
    require(all(int(a[0]) < int(b[0]) and int(a[1]) < int(b[1]) for a, b in zip(audio, audio[1:])),
            'non-monotonic PCM counters')
    gaps = re.findall(r'^AUDIO gaps=(\d+) interrupted=(\d+)$', text, re.M)
    require(len(gaps) == len(audio) and
            all(int(a[0]) <= int(b[0]) and int(a[1]) <= int(b[1]) for a, b in zip(gaps, gaps[1:])),
            'invalid audio continuity counters')
    result = dict(turnip_frames=frames, dispatch_ms=elapsed, cpu_fallback=bool(fallback),
                  xdamage=damage == ['1'], x_reads=int(reads[0][0]), x_skipped=int(reads[0][1]),
                  controls='\nCONTROLS ready=1\n' in text,
                  decoder_check=re.findall(r'^EXIT music-check=(.+)$', text, re.M) == ['0'],
                  adsp_running=re.findall(r'^DSP running=.*$', text, re.M)[-1:] ==
                               ['DSP running=1 card=1 control=1 pd=1 tftp=1'],
                  pulse='\nAUDIO server=1 fifo=1\n' in text and
                        not re.search(r'^AUDIO (?:server=0|fifo=0)', text, re.M),
                  amplifier_ready='\nAUDIO amplifier=1 firmware=1 active=1\n' in text and
                                  not re.search(r'^AUDIO amplifier=(?!1 firmware=1 active=1$)', text, re.M),
                  arm32_client=re.findall(r'^AUDIO arm32=(.+)$', text, re.M) == ['0'],
                  pcm_drained=bool(audio) or '\nAUDIO card=0 pcm=2 rate=48000 chime=0\n' in text,
                  pcm_active_frames=int(audio[-1][0]) if audio else 0,
                  pcm_drains=int(audio[-1][1]) if audio else 0,
                  pcm_progress=pcm_progress(text, info.get('startup_muted', False)),
                  fifo_starvations=int(gaps[-1][0]) if gaps else 0,
                  mid_track_drains=int(gaps[-1][1]) if gaps else 0,
                  mp3_playbacks=len(re.findall(r'^AUDIO mp3=0$', text, re.M)),
                  mp3_failed=bool(re.search(r'^AUDIO mp3=(?!0$)', text, re.M)),
                  driver_errors=bool(re.search(r'^GPU display_error=|^WIFI supplicant=0$|'
                                               r'^DRIVER .*?(?:crashes|fatal|load_errors|errno|reset|auth|timeouts)=[1-9]',
                                               text, re.M)))
    result.update(control_reply(text, desktop=info.get('desktop', False)))
    timings = frame_time.observations(text, updates, frames, required=info.get('desktop', False))
    if timings:
        result['presentation'] = timings
    if failures:
        step, code = failures[0]
        result['gpu_fallback_step'] = int(step)
        if code:
            result['vk_result'] = int(code)
    mode = 'read-only boot audit' if info.get('boot_audit') else 'signatures-only'
    require(re.findall(r'^SURVEY (.*)$', text, re.M) == ([mode] if info.get('storage_survey') else []),
            'wrong storage survey mode')
    storage = layout.survey(text, info.get('storage_survey', False))
    if storage:
        result['partitions'] = storage
    audit = layout.boot_audit(text, info.get('boot_audit', False))
    if audit:
        result['boot_audit'] = audit
    data = layout.userdata_check(text, info.get('userdata_check', False))
    if data:
        result['userdata_check'] = data
    if '\nGPU shm=' in text or '\nGPU shared_reads=' in text:
        shared = re.findall(r'^GPU shm=([01])$', text, re.M)
        shared_reads = re.findall(r'^GPU shared_reads=(\d+)$', text, re.M)
        require(len(shared) == len(shared_reads) == 1 and int(shared_reads[0]) <= result['x_reads']
                and (shared[0] == '1' or shared_reads == ['0']), 'invalid shared image counters')
        result.update(shared_surface=shared == ['1'], shared_reads=int(shared_reads[0]))
    if '\nCONTROLS volume_keys=' in text or '\nGPU volume_frames=' in text:
        keys = re.findall(r'^CONTROLS volume_keys=([01])$', text, re.M)
        levels = re.findall(r'^GPU volume_frames=(\d+)$', text, re.M)
        steps = [int(value) for value in re.findall(r'^CONTROLS volume_steps=(\d+)$', text, re.M)]
        series = list(range(1, 11)) + list(range(50, 1001, 50))
        require(len(keys) == 1 and len(levels) <= 1 and (not levels or int(levels[0]) <= updates) and steps == series[:len(steps)]
                and (not steps or keys == ['1']) and (steps or not levels or levels == ['0']),
                'inconsistent volume key report')
        result.update(volume_keys=keys == ['1'], volume_steps_at_least=steps[-1] if steps else 0)
        if levels:  # Archived capture format.
            result['volume_overlay_frames'] = int(levels[0])
    if 'rom' in info:
        result['clock_confirmed'] = '\nCONTROLS clock=confirmed\n' in text
    tests = re.findall(r'^AUDIO acoustic=(.*)$', text, re.M)
    require(len(tests) == int(info.get('acoustic_check', False)), 'unexpected acoustic test count')
    if tests:
        result['reference_detected'] = tests == ['speaker route=0 playback=0 result=0 restored=1']
    usb_events = re.findall(r'^USB_NET (.*)$', text, re.M)
    if info.get('usb_network'):
        require(not info['wifi'] and header+'\nPACK ready\nUSB_NET mode=manual\n' in text,
                'unexpected USB network startup')
        result.update(check_usb_network(usb_events))
        result['reader_check'] = re.findall(r'^EXIT reader-check=(.+)$', text, re.M) == ['0']
    else:
        require(not usb_events, 'unpaired USB network activity')
    require(('\nWCN_DAEMON ' in text) == (stage in wcn739.DRIVERS) and
            (stage in wcn739.DRIVERS or not re.search(r'^EXIT (?:wcn-owner|wlancond)=', text, re.M)),
            'wrong physical WLAN listener mode')
    require((stage == 'station') == bool(re.search(r'^(?:WCN_(?:STA|LINK) |EXIT wcn-(?:icd|eap|client|services)=)', text, re.M)),
            'unexpected or missing PR1.3 station report')
    if preview:
        result.update(resident_wlan_idle=True, modem_powered=False)
    elif expired_scan:
        counters = re.findall(r'^DRIVER events adsp=\d+ slim=\d+ tfa=\d+ ath=0 mss=(\d+) '
                              r'crashes=0 load_errors=0$', text, re.M)
        require(guarded_scan(info) and
                '\nPACK ready\nWIFI_TEST passive=1 guarded=1\n' in text and
                len(counters) == text.count('\nDRIVER events ') >= 2 and len(set(counters)) == 1 and
                not re.search(r'^DRIVER .*?(?:board|qmi)=[1-9]', text, re.M) and
                re.findall(r'^(?:WIFI |WLAN |MODEM |RADIO_|DRIVER group=(?:modem|ipa|wifi) ).*$',
                           text, re.M) == ['RADIO_LOG ready=1', 'MODEM deferred=1'] and
                not re.search(r'^(?:EXIT reader-check=|Early return:|EXIT hardware=)', text, re.M),
                'expected an unused guarded scan with no radio activity')
        require_desktop(result)
        result['expired_scan'] = True
    elif stage in wcn739.DRIVERS:
        require(f'\nPACK ready\nWCN739 stage={stage}\n' in text and
                not re.search(r'^(?:WIFI|USB_NET|EXIT hardware=|Early return:)', text, re.M),
                'mixed 7.3.9 driver session')
        observed = check_driver_start(text, scan=False, wcn=True, direct=stage in wcn739.DIRECT)
        station = stage == 'station'
        interactive = info.get('wcn_interactive', False)
        require(interactive or stage not in wcn739.DIRECT or '\nCONTACT ' not in text,
                'touch during an unattended WLAN check')
        check_wlancond_owner(text, station=station)
        result.update(wlancond_owner=True, wifi_driver_only=not station, calibration_ram=True, wlan0=True,
                      wlan_down=not station, driver_observed_ms=observed, associated=False, ipv4_lease=False,
                      modem_check=stage, modem_powered=True, modem_observed_ms=observed)
        if station:
            result.update(check_pr13_connection(text, observed, target=info.get('wcn_target_check', False),
                                                 seconds=info['seconds'], web=info.get('wcn_web', False),
                                                 interactive=interactive, settings_check=info.get('wcn_settings_check')))
            if interactive:
                import wcn_station
                result.update(wcn_station.interactive_results(text, settings=info.get('wcn_settings', False)))
            if info.get('wcn_web'):
                import wcn_station
                require(result['connection_observed_ms'] >= (info['seconds'] - 200) * 1000,
                        'insufficient time online during public checks')
                result.update(wcn_station.web_results(text, info['seconds']))
    elif check:
        result.update(check_modem_report(text, check, info['seconds'], early_cell=early_cell, measured=info.get('host_recheck'),
                                         causes=info.get('baseband_causes', False), gw=info.get('baseband_gw', False),
                                         rf=info.get('baseband_rf', False)))
    elif driver:
        result.update(check_driver_report(text))
    elif scan:
        result.update(check_scan_report(text, guarded=guarded_scan(info)))
    elif connection:
        require(guarded_connection(info), 'retired station listener cannot pass connection acceptance')
        result.update(check_connection_report(text))
    elif info['wifi']:
        if info.get('manual_wifi'):
            result['radio_idle'] = check_radio_start(text, ipa=info.get('modem_ipa', False))
        scans = re.findall(r'^WIFI scan=complete networks=(\d+)$', text, re.M)
        requested = associated = leased = False
        for event in re.findall(r'^WIFI (association=\w+|lease=\w+)$', text, re.M):
            if event == 'association=requested':
                requested = True
                associated = False
            elif event == 'association=completed':
                require(requested, 'association without a manual request')
                associated = True
            elif event == 'lease=ipv4':
                require(associated, 'lease without association')
                leased = True
            elif event in ('association=timeout', 'lease=timeout', 'lease=stopped'):
                associated = requested = False
            else:
                raise ValueError('unknown Wi-Fi event')
        result.update(reader_check=re.findall(r'^EXIT reader-check=(.+)$', text, re.M) == ['0'],
                      calibration_ram='\nMODEM calibration_ram=1 driver=1\n' in text,
                      wlan0='\nMODEM running=1 rmtfs=1 interface=1\n' in text,
                      context_subscriber='[OK] ContextKit subscriber rc=0' in text,
                      scan_counts=list(map(int, scans)),
                      listed_counts=list(map(int, re.findall(r'^WIFI listed=(\d+)$', text, re.M))),
                      associated='\nWIFI association=completed\n' in text,
                      ipv4_lease=leased)
        require(len(scans) == len(result['listed_counts']) and
                all(count <= min(24, int(rows)) for count, rows in zip(result['listed_counts'], scans)),
                'inconsistent station list counts')
    else:
        require(not re.search(r'^(?:MODEM |WIFI |DRIVER group=(?:modem|ipa|wifi) )', text, re.M),
                'unexpected radio report')
    return result


def check_usb_network(events):
    """A lease must follow a request, carrier and client start in the same attempt."""
    require(events[:2] in (['mode=manual', 'ready=1'], ['mode=manual', 'ready=0']),
            'missing USB interface state')
    ready = events[1] == 'ready=1'
    phase, requests, leases, failures = 'off', 0, 0, 0
    for event in events[2:]:
        if event == 'requested=manual' and ready and phase == 'off':
            phase = 'requested'
            requests += 1
        elif event == 'dhcp=started' and phase == 'requested':
            phase = 'dhcp'
        elif event == 'lease=ipv4' and phase == 'dhcp':
            phase = 'connected'
            leases += 1
        elif event in ('stopped=manual', 'stopped=error') and phase != 'off':
            phase = 'off'
            failures += int(event == 'stopped=error')
        else:
            raise ValueError('unmatched USB network event')
    return dict(usb_network_ready=ready, usb_requests=requests, usb_leases=leases,
                usb_errors=failures, usb_last_state=phase)


class ModemCheckError(ValueError):
    """Specific radio diagnostic outcome, distinct from an interrupted transfer."""


# Historical captures did not include the failing check. Only echo known
# categories from the service, even when reading a truncated failure report.
MODEM_FAILURE = (r'MODEM failed=[0-6] services=(?:[0-9]|[1-5][0-9]|6[0-3]) ipa_link=(?:-1|0|1)'
                 r'(?: reason=(?:ipa|pd|tftp|adsp|rmtfs|interface|mss|qrtr|memory|services|'
                 r'deadline|driver|calibration|host|sampling|baseband))?')
LEGACY_FAILURE = r'MODEM failed=[0-6] services=(?:[0-9]|[1-5][0-9]|6[0-3])(?: listings=[0-6])?'
KERNEL_EVENT = (r'event=(mss|ipa|rmtfs|qrtr|kernel|memory|remote|firmware|wlan|wlfw|gpu|'
                r'ath_msa|ath_qmi|ath_board|ath_fw|ath_error) ms=([0-9]{1,7})')


def check_window(text, *, required=False):
    """Older 300-second sessions predate the measured handshake window."""
    records = re.findall(r'^RADIO_WINDOW (.*)$', text, re.M)
    if not records and not required:
        return
    before, _, after = text.partition('RADIO_WINDOW ')
    require(len(records) == 1 and '\nMODEM started=1\n' in before and '\nMODEM ready=1 ' in after,
            'missing or misplaced readiness window')
    values = re.fullmatch(r'ms=(\d{1,5}) samples=(\d{1,5}) max_gap_ms=(\d{1,4})', records[0])
    require(values, 'invalid readiness window')
    elapsed, samples, gap = map(int, values.groups())
    require(4000 <= elapsed < 20000 and 1 <= gap <= 1000 and
            gap + samples - 2 <= elapsed <= gap * (samples - 1), 'unstable modem readiness window')


def check_kernel_log(text, mode):
    log = re.findall(r'^RADIO_LOG (.*)$', text, re.M)
    if mode not in HOST_CHECKS and mode not in ('wlan-driver', *wcn739.POWERED):
        require(not log, 'unexpected host power events')
        return
    driver = mode in ('wlan-driver', *wcn739.WLAN_MODULES)
    request = ('MODEM confirm=volume-keys' if mode in wcn739.LOCAL else 'WLAN armed=button' if mode == 'wlan-driver'
               else 'MODEM awaiting=host')
    before = text.partition('\n'+request+'\n')[0]+'\n'
    require(log[:1] == ['ready=1'] and len(log) <= 97 and '\nRADIO_LOG ready=1\n' in before,
            'missing live kernel observation')
    allowed = {'mss', 'ipa', 'rmtfs', 'qrtr'}
    if mode in ('host-wlfw', 'services') or driver:
        allowed.add('wlfw')
    if driver:
        allowed.update(('wlan', 'ath_msa', 'ath_qmi', 'ath_board', 'ath_fw'))
        require(not re.search(r'^RADIO_LOG event=(?:wlan|ath_)', text.partition('\nWLAN inserting=7\n')[0], re.M),
                'unexpected driver activity before the platform module')
    last = 0
    for event in log[1:]:
        row = re.fullmatch(KERNEL_EVENT, event)
        require(row and int(row[2]) >= last, 'lost or invalid kernel observation')
        last = int(row[2])
        if row[1] not in allowed:
            raise ModemCheckError('unexpected kernel event in '+mode+' test: '+row[1])


def check_modem_report(text, mode, seconds=None, *, measured=False, causes=False, gw=False, rf=False, early_cell=False):
    if seconds is None:
        seconds = MODEM_SECONDS.get(mode)
    local = mode == 'services'
    dedicated = mode in wcn739.POWERED
    if dedicated:
        if mode in wcn739.CELLULAR_WLAN:
            steps = [f'WLAN {event}={i}' for i in range(1, len(wcn739.WLAN)+1) for event in ('inserting', 'inserted')]
            require(re.findall(r'^WLAN.*$', text, re.M) == steps and
                    text.index('\nMODEM started=1\n') < text.index('\nWLAN inserting=1\n') <
                    text.index('\nWLAN inserted=7\n') < text.index('\nDRIVER group=wifi '),
                    'missing mobile WLAN driver insertion')
        live = wcn739.mobile_live(mode, seconds)
        require(('\nMOBILE_DESK ready=1\n' in text) == live, 'wrong interactive mobile stage')
        require((seconds == wcn739.STAGES[mode] or live) and '\nPACK ready\nWCN739 stage='+mode+'\n' in text
                and not re.search(r'^(?:MODEM_TEST |WIFI|USB_NET|Early return:|EXIT hardware=)', text, re.M),
                'missing or mixed WCN739 service banner')
        require(mode in wcn739.CELLULAR_WLAN or not re.search(r'^WLAN', text, re.M), 'unexpected WLAN activity')
        before = text.partition('\nMODEM host_check=1\n')[0]
        # The dedicated Upstart image starts during HAL initialization.
        # Keep every desktop and audio check, now after the radio handshake.
        desktop = before
        if mode == 'daily' and '\nUP end=session\n' not in before:
            require(all(tag in before for tag in ('\nCONTROLS ready=1\n', '\nPACK result=0\n',
                    '\nDSP running=1 card=1 control=1 pd=1 tftp=1\n')) and
                    '\nUP end=session\n' in text and '\nTRANSITION ' not in text, 'wrong daily radio startup')
            desktop = text
        if early_cell:
            require(mode == 'online' and '\nUP end=session\n' not in before and
                    all(tag in before for tag in ('\nCONTROLS ready=1\n', '\nPACK result=0\n',
                        '\nDSP running=1 card=1 control=1 pd=1 tftp=1\n')) and
                    '\nTRANSITION ' in text, 'wrong early modem startup')
            desktop = text
        require(all(s in desktop for s in ('\nEXIT music-check=0\n', '\nCONTROLS ready=1\n',
                '\nDSP running=1 card=1 control=1 pd=1 tftp=1\n', '\nWM observer=1 composite=0.4\n',
                '\nGPU device=630 backend=turnip compare=exact\n', '\nAUDIO pcm=2 rate=48000 ')),
                'incomplete WCN739 startup')
        require((mode == 'daily' or '\nGLES swaps=10 ' in desktop and '\nWCN739 settings=1\n' in desktop) and
                '\nOWNER Swipe pid=' in desktop and (mode not in wcn739.MODEM_ONLY or live or mode == 'incoming' or '\nCONTACT ' not in text),
                'wrong 7.3.9 desktop startup')
    else:
        require(modem_duration(mode, seconds) and re.findall(r'^MODEM_TEST (.*)$', text, re.M) == ['mode='+mode]
                and '\nPACK ready\nMODEM_TEST mode='+mode+'\n' in text, 'missing modem check banner')
    events = re.findall(r'^(?:MODEM |WIFI |DRIVER group=(?:modem|ipa|wifi) ).*$', text, re.M)
    failed = re.search(r'^(?:'+MODEM_FAILURE+'|'+LEGACY_FAILURE+r')$', text, re.M)
    if failed:
        raise ModemCheckError(f'{mode} stopped on device: {failed[0]}')
    check_window(text, required=dedicated or measured or seconds == WLFW_SOAK_SECONDS)
    check_kernel_log(text, mode)
    if mode in HOST_CHECKS:
        prefix = text.partition('\nMODEM host_check=1\n')[0]
        require(all(marker in prefix for marker in ('\nEXIT settings-check=0\n', '\nEXIT music-check=0\n',
                '\nCONTROLS ready=1\n', '\nDSP running=1 card=1 control=1 pd=1 tftp=1\n',
                '\nGPU device=630 backend=turnip compare=exact\n')) and
                not re.search(r'^(?:CONTACT |GPU fallback |Early return:|WIFI_TEST )', text, re.M),
                'incomplete or interrupted host power session')
    modem = 'DRIVER group=modem count=2 errno=0'
    ipa = f'DRIVER group=ipa count={len(groups(False, mode, wcd_common=True)["ipa"])} errno=0'
    if mode == 'preflight':
        expected = ['MODEM preflight memory=1 idle=1', modem, 'MODEM preflight offline=1', ipa]
        sample = r'MODEM preflight host=1 offline=1 ms=(\d+)'
        minimum = 60000
    else:
        request = (['MODEM awaiting=host', 'MODEM host_check=1', 'MODEM requested=host']
                   if mode in HOST_CHECKS or mode in wcn739.MODEM_ONLY
                   else ['MODEM requested=button'])
        if local:
            request = ['MODEM confirm=volume-keys', 'MODEM confirmed=volume-keys',
                       'MODEM host_check=1', 'MODEM requested=local']
        endpoint = ' wlfw=1' if mode in ('host-wlfw', 'services') else ''
        if mode in wcn739.CELLULAR_WLAN:
            endpoint = ' wlfw=1' if mode == 'daily' else ' wlfw=1 wlan_down=1'
        expected = ['MODEM deferred=1', *request, modem, 'MODEM calibration_ram=1 driver=1',
                    ipa, 'MODEM services=1 recovery=disabled', 'MODEM start_errno=0', 'MODEM started=1',
                    *(['DRIVER group=wifi count=7 errno=0'] if mode in wcn739.CELLULAR_WLAN else []),
                    'MODEM ready=1 ipa=1 link_down=1'+endpoint]
        sample = r'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1'+endpoint+r' ms=(\d+)'
        if mode in wcn739.RMNET_STAGES:
            sample = sample.replace('link_down=1', 'link_down=[01]')
        minimum = 120000 if local else (seconds-60)*1000 if mode in HOST_CHECKS or dedicated else 30000
    require(events[:len(expected)] == expected and
            re.search(r'^AUDIO pcm=2 rate=48000 frames=[1-9]\d* drained=[1-9]\d*$',
                      text if early_cell or mode == 'daily' else text.partition('\n'+modem)[0], re.M),
            'incomplete modem check or missing audio drain')
    times = []
    for line in events[len(expected):]:
        match = re.fullmatch(sample, line)
        require(match, 'unexpected modem state or WLAN activity')
        times.append(int(match[1]))
    origin = 0
    if early_cell:
        import baseband
        origin = baseband.desktop_origin(text.encode())
    check_monitor(times, minimum, seconds, origin=origin)
    result = dict(modem_check=mode, modem_powered=dedicated or mode in POWER_CHECKS, modem_observed_ms=times[-1])
    if mode in wcn739.OBSERVERS:
        import baseband
        if mode == 'daily':
            return result | baseband.check_daily(text)
        result['baseband'] = baseband.observation(text, causes=causes, gw=gw, activation=mode in wcn739.PROVISIONING,
                                                   rf=rf, online=mode in wcn739.ONLINE, data=mode in wcn739.DATA,
                                                   mobile=mode in wcn739.CELLULAR_WLAN)
        if mode in ('ims', 'voice', *wcn739.HANDSET):
            baseband.check_home(result['baseband'])
            result['ims'] = baseband.check_ims(text)
        else:
            require('\nIMSD ' not in text, 'unexpected IMS data events')
        if mode in ('voice', *wcn739.HANDSET):
            require(result['baseband']['endpoints']['voice'].count('2/0') == 1 and
                    result['baseband']['nas'].get('cs') == 'attached', 'missing primary voice service')
            result['voice'] = (baseband.check_incoming(text) if mode == 'incoming'
                               else baseband.check_phone(text) if mode == 'phone'
                               else baseband.check_voice(text))
        else:
            require('\nVOICE ' not in text, 'unexpected voice events')
        if mode == 'mobile':
            result['mobile'] = baseband.check_mobile(text, interactive=live) | dict(wlan_loaded=True, wlan_down=True)
        else:
            require('\nMOBILE ' not in text, 'unexpected mobile service events')
    else:
        require('BASEBAND' not in text, 'unrequested baseband observation')
    return result


def check_monitor(times, minimum, seconds, *, origin=0):
    require(times and times[0] == 0 and minimum <= times[-1]-origin <= seconds*1000 and
            all(10000 <= b-a <= 15000 for a, b in zip(times, times[1:])), 'incomplete radio monitoring')


def check_driver_report(text):
    """A successful insertion alone cannot establish that the driver bound."""
    require('\nHARDWARE session=300 wifi=1\nPACK ready\nWLAN_TEST driver=1\n' in text and
            re.findall(r'^WLAN_TEST (.*)$', text, re.M) == ['driver=1'] and
            not re.search(r'^(?:USB_NET |MODEM_TEST |WIFI[_ ]|EXIT reader-check=)', text, re.M),
            'unexpected WLAN driver session')
    observed = check_driver_start(text, scan=False)
    return dict(wifi_driver_only=True, calibration_ram=True, wlan0=True, wlan_down=True,
                driver_observed_ms=observed, associated=False, ipv4_lease=False)


def check_pr13_connection(text, observed, *, target=False, seconds=CONNECTION_SECONDS, web=False,
                          interactive=False, settings_check=False):
    """Only accept the same original owners, target-specific libconic reply and an independent lease."""
    expected = ['WCN_STA services=1', 'EXIT wcn-services=0', 'WCN_STA owners=1', 'WCN_STA input=1',
                'WCN_STA client=1', 'WCN_STA iap=1', 'WCN_STA request=1', 'WCN_STA connected=1',
                'EXIT wcn-services=0', 'WCN_STA owners=2']
    bands = re.findall(r'^WCN_STA target=([12]) band=([25])$', text, re.M)
    if target:
        require([n for n, band in bands] == ['1', '2'], 'missing kernel confirmation of the selected IAP')
        expected.insert(-2, 'WCN_STA target=1 band='+bands[0][1])
        expected.append('WCN_STA target=2 band='+bands[1][1])
    events = re.findall(r'^(?:WCN_STA |EXIT wcn-(?:services|eap|icd|client)=).*$', text, re.M)
    require(events in (expected, expected[:7]+['WCN_STA network=1']+expected[7:]) and
            text.index('\nWCN_DAEMON owner=2\n') < text.index('\nWCN_STA services=1\n'),
            'missing original PR1.3 connection lifecycle')
    samples = re.findall(r'^WCN_LINK state=(idle|up|carrier|lease) ms=(\d{1,7})$', text, re.M)
    require(len(samples) == text.count('\nWCN_LINK ') and samples and
            text.partition('\nWCN_DAEMON eligible=1\n')[0].count('\nWCN_LINK ') == 0 and
            not re.search(r'^WCN_LINK state=(?:carrier|lease) ', text.partition('\nWCN_STA request=1\n')[0], re.M),
            'unsolicited link or missing station samples')
    times = [int(t) for state, t in samples]
    require(wcn739.duration('station', seconds, web, interactive=interactive) and
            60000 <= observed <= 90000 and times[-1] <= seconds*1000 and
            all(10000 <= b-a <= 15000 for a, b in zip([observed]+times, times)), 'broken station timeline')
    bound = [int(t) for state, t in samples if state == 'lease']
    after = text.partition('\nWCN_STA owners=2\n')[2]
    extra = {}
    if '\nWCN_CHANGE ' in text:
        # Only the explicit Settings check can count separate leases. Never
        # credit time spent disconnected towards the uninterrupted minimum.
        require(settings_check and target and interactive and not web, 'changed station during stability check')
        import wcn_ui
        bound, extra = wcn_ui.reconnect(text, samples)
    else:
        require(bound and times[times.index(bound[0]):] == bound, 'broken continuous station lease')
    require(bound[-1]-bound[0] >= 60000 and '\nWCN_LINK state=lease ms=' in '\n'+after,
            'no sustained lease after service verification')
    return dict(wifi_connection_only=True, associated=True, ipv4_lease=True, conic_connected=True,
                target_verified=target, bands_ghz=['2.4' if band == '2' else '5' for n, band in bands],
                lease_samples=len(bound), max_lease_interval_ms=max(b-a for a, b in zip(bound, bound[1:])),
                connection_observed_ms=bound[-1]-bound[0], modem_observed_ms=times[-1], **extra)


def check_wlancond_owner(text, *, station=False):
    # Do not infer daemon ownership from a process launch or a netdevice.
    expected = ['WCN_DAEMON eligible=1', 'WCN_DAEMON started=1', 'EXIT wcn-owner=0',
                'WCN_DAEMON owner=1', 'EXIT wcn-owner=0', 'WCN_DAEMON owner=2']
    require(re.findall(r'^(?:WCN_DAEMON |EXIT (?:wcn-owner|wlancond)=).*$', text, re.M) == expected
            and text.partition('\nWCN_DAEMON eligible=1\n')[0].count('\nWLAN monitor down=1 ms=') == 7
            and ('\nWCN_LINK state=' if station else '\nWLAN monitor down=1 ms=') in
            text.partition('\nWCN_DAEMON owner=2')[2],
            'missing sustained PR1.3 wlancond ownership')


def check_driver_start(text, *, scan, wcn=False, direct=False):
    """Verify the exact permission source, timed handshake and every insertion."""
    require(not direct or (wcn and not scan), 'unexpected direct driver mode')
    failed = re.search(r'^(?:'+MODEM_FAILURE+r'|WLAN permit=0|RADIO_LOG lost=1)$', text, re.M)
    if failed:
        raise ModemCheckError('driver check stopped on device: '+failed[0])
    check_kernel_log(text, 'host-driver' if direct else 'driver' if wcn else 'wlan-driver')
    # A complete desktop run can expire without the local button ever
    # arming the test. Keep this a failed check and leave both tickets spent.
    if ('\nWLAN ' not in text and check_radio_start(text, ipa=True) and
            re.findall(r'^VIEWER_EXIT=(.*)$', text, re.M) == ['finished'] and
            re.findall(r'^EXIT bridge=(.*)$', text, re.M) == ['0'] and
            re.search(r'^END status=0 updates=[1-9]\d* touch=\d+ swipes=\d+ cancelled=\d+ errors=0$', text, re.M) and
            not re.search(r'^(?:Early return:|GPU fallback |GPU display_error=|EXIT hardware=)', text, re.M)):
        test = 'passive scan' if scan else 'WLAN driver check'
        if '\nWIFI_TEST connection=' in text:
            test = 'connection check'
        raise ModemCheckError(test+' not started: no on-device confirmation recorded')
    prefix, _, after = text.partition('\nWLAN permit=1\n')
    prefix += '\n'
    consent = (('\nMODEM confirm=volume-keys\n', '\nMODEM confirmed=volume-keys\n',
                '\nPANEL controls=ready\n', '\nOWNER Compositor pid=', '\nWM observer=1 composite=0.4\n',
                '\nOWNER Swipe pid=', '\nWCN739 settings=1\n', '\nGLES swaps=10 ')
               if wcn else ('\nCONTACT count=1 ready=1\n', '\nWLAN armed=button\n', '\nEXIT settings-check=0\n'))
    if direct:
        consent = ('\nMODEM awaiting=host\n', *consent[2:])
        require('\nCONTACT ' not in prefix and 'volume-keys' not in text, 'mixed WCN authorization')
    request = 'host' if direct else 'manual'
    require(all(marker in prefix for marker in ('\nMODEM deferred=1\n', *consent,
            '\nEXIT music-check=0\n', '\nCONTROLS ready=1\n', '\nDSP running=1 card=1 control=1 pd=1 tftp=1\n',
            '\nGPU device=630 backend=turnip compare=exact\n')) and
            re.search(r'^AUDIO pcm=2 rate=48000 frames=[1-9]\d* drained=[1-9]\d*$', prefix, re.M) and
            f'MODEM requested={request}\n' in after and not re.search(r'^(?:GPU fallback |Early return:)', text, re.M),
            'driver check needs one authorization and a healthy start')
    check_window(text, required=True)
    require(not check_radio_start(text, ipa=True, wcn=wcn, direct=direct), 'no driver request')
    events = re.findall(r'^WLAN (.*)$', text, re.M)
    expected = ['permit=1'] if wcn else ['armed=button', 'permit=1']
    for index in range(1, len(WIFI)+1):
        expected += [f'inserting={index}', f'inserted={index}']
    require(events[:len(expected)] == expected and
            text.index('\nMODEM ready=1 ipa=1 wlfw=1\n') < text.index('\nWLAN inserting=1\n') and
            text.index('\nWLAN inserted=7\n') < text.index('\nDRIVER group=wifi ') and
            '\nWLAN monitor down=1 ms=0\n' in text.partition('\nMODEM running=1 ')[2],
            'missing or out-of-order driver receipts')
    times = []
    for event in events[len(expected):]:
        sample = re.fullmatch(r'monitor down=1 ms=(\d{1,6})', event)
        require(sample, 'unexpected WLAN driver activity')
        times.append(int(sample[1]))
    check_monitor(times, 30000 if scan else 60000, DRIVER_SECONDS)
    if scan:
        require(len(times) == 4 and text.rfind('\nWLAN monitor ') < text.find('\nWIFI '),
                'scan preceded driver stabilization')
    return times[-1]


def check_connection_report(text):
    """Require one manual choice, negotiated WPA2/CCMP and sustained live IPv4."""
    banner = 'connection=1 guarded=1 events=2'
    require(f'\nHARDWARE session={CONNECTION_SECONDS} wifi=1\nPACK ready\nWIFI_TEST {banner}\n' in text and
            re.findall(r'^WIFI_TEST (.*)$', text, re.M) == [banner] and
            not re.search(r'^(?:USB_NET |MODEM_TEST |WLAN_TEST |EXIT reader-check=)', text, re.M),
            'unexpected Wi-Fi connection session')
    failed = re.search(r'^WIFI (?:failed=(?:[1-9]|1[0-8])|stopped=manual)$', text, re.M)
    if failed:
        raise ModemCheckError('connection check stopped on device: '+failed[0])
    down = check_driver_start(text, scan=True)
    events = re.findall(r'^WIFI (.*)$', text, re.M)
    require(events[:2] == ['station=starting', 'supplicant=1 scan=started'],
            'missing station start or list')
    if 'scan=no_profile' in events:
        index = events.index('scan=no_profile')
        require(index in (2, 4), 'unexpected missing-profile notification')
        del events[index]
    require(len(events) >= 4, 'missing station scan or list')
    rows = re.fullmatch(r'scan=complete networks=([1-9]\d{0,4})', events[2])
    listed = re.fullmatch(r'listed=([1-9]\d?)', events[3])
    require(rows and listed and int(listed[1]) <= min(24, int(rows[1])), 'invalid station list')
    require(events[4:7] == ['association=requested', 'association=completed', 'lease=ipv4'],
            'missing manual association or IPv4 lease')
    times = []
    for event in events[7:]:
        sample = re.fullmatch(r'monitor carrier=1 ipv4=1 ms=(\d{1,6})', event)
        require(sample, 'unexpected Wi-Fi activity during observation')
        times.append(int(sample[1]))
    check_monitor(times, 60000, CONNECTION_SECONDS)
    return dict(wifi_connection_only=True, calibration_ram=True, wlan0=True, associated=True, ipv4_lease=True,
                scan_counts=[int(rows[1])], listed_counts=[int(listed[1])], driver_observed_ms=down,
                connection_observed_ms=times[-1])


def check_scan_report(text, *, guarded=False):
    """Only count the single result after a manual start and sustained carrier-down samples."""
    banner = 'passive=1 guarded=1' if guarded else 'passive=1'
    require('\nHARDWARE session=300 wifi=1\nPACK ready\nWIFI_TEST '+banner+'\n' in text and
            re.findall(r'^WIFI_TEST (.*)$', text, re.M) == [banner] and
            not re.search(r'^(?:USB_NET |MODEM_TEST |WLAN_TEST |Early return:|EXIT reader-check=)', text, re.M),
            'unexpected passive scan session')
    failed = re.search(r'^(?:'+MODEM_FAILURE+r'|WIFI failed=\d+)$', text, re.M)
    if failed:
        raise ModemCheckError('passive scan stopped on device: '+failed[0])
    evidence = {}
    if guarded:
        evidence.update(scan_recheck=True, driver_observed_ms=check_driver_start(text, scan=True))
    else:
        require('\nWLAN ' not in text and '\nRADIO_LOG ' not in text and
                not check_radio_start(text, ipa=True), 'no manual scan request')
    before = text.partition('\nMODEM requested=manual\n')[0]
    require('\nEXIT settings-check=0\n' in before and '\nCONTROLS ready=1\n' in before and
            re.search(r'^AUDIO pcm=2 rate=48000 frames=[1-9]\d* drained=[1-9]\d*$', before, re.M),
            'scan requested before the startup checks')
    events = re.findall(r'^WIFI (.*)$', text, re.M)
    if guarded:
        require(events[:3] == ['scan=opening', 'scan=up carrier=0', 'scan=passive api=nl80211'] and
                sorted(events[3:5]) == ['scan=ack', 'scan=results'], 'missing scan ACK or completion')
        events = [events[2], *events[5:]]
    require(len(events) >= 3 and events[0] == 'scan=passive api=nl80211',
            'missing passive scan request or result')
    found = re.fullmatch(r'scan=complete bss=(\d{1,5})', events[1])
    require(found and int(found[1]) <= 65535, 'missing or invalid BSS count')
    times = []
    for event in events[2:]:
        sample = re.fullmatch(r'monitor carrier=0 ms=(\d{1,6})', event)
        require(sample, 'unexpected Wi-Fi activity after scan')
        times.append(int(sample[1]))
    check_monitor(times, 60000 if guarded else 30000, SCAN_SECONDS)
    return dict(wifi_scan_only=True, calibration_ram=True, wlan0=True, scan_bss=int(found[1]),
                scan_observed_ms=times[-1], associated=False, ipv4_lease=False, **evidence)


def check_radio_start(text, *, ipa=False, wcn=False, direct=False):
    """A successful boot does not imply permission to access any calibration data."""
    check_window(text)
    events = re.findall(r'^(?:MODEM |WIFI |DRIVER group=(?:modem|ipa|wifi) ).*$', text, re.M)
    require(events and events[0] == 'MODEM deferred=1' and events.count(events[0]) == 1,
            'missing deferred radio state')
    if len(events) == 1:
        return True
    # Check the first occurrence of every step. Searching for a late successful
    # scan could hide earlier unauthorized or failed activity in the same run.
    running = 'MODEM running=1 rmtfs=1 interface=1'
    sequence = ['MODEM requested=manual', 'DRIVER group=modem count=2 errno=0',
                'MODEM calibration_ram=1 driver=1']
    if direct:
        require(wcn, 'unauthorized host radio request')
        sequence[:1] = ['MODEM awaiting=host', 'MODEM requested=host']
    elif wcn:
        sequence[:0] = ['MODEM confirm=volume-keys', 'MODEM confirmed=volume-keys']
    if ipa:
        sequence += ['DRIVER group=ipa count=1 errno=0', 'MODEM services=1 recovery=disabled']
    sequence += ['MODEM start_errno=0', 'MODEM started=1',
                 'MODEM ready=1 ipa=1 wlfw=1' if ipa else 'MODEM ready=1',
                 'DRIVER group=wifi count=7 errno=0', running]
    require(events[1:1+len(sequence)] == sequence, 'missing or out-of-order manual radio startup')
    before = text.partition('\nDRIVER group=modem ')[0]
    require(re.search(r'^AUDIO pcm=2 rate=48000 frames=[1-9]\d* drained=[1-9]\d*$',
                      before, re.M), 'radio started before audio was idle')
    for event in events[1+len(sequence):]:
        require(event == running or event.startswith('WIFI '),
                'unexpected driver or modem state after radio startup')
    return False


def require_desktop(result):
    require(result['turnip_frames'] and not result['cpu_fallback'], 'no confirmed Adreno frames')
    require(result['controls'] and (result.get('panel_controls') or result.get('settings_check')),
            'missing panel controls or failed settings self-test')
    require(not result['driver_errors'], 'driver failures in boot report')
    require(result['adsp_running'] and result['pcm_drained'] and result['amplifier_ready'],
            'unconfirmed amplifier or playback drain')
    require(result['pcm_progress'], 'no confirmed ALSA playback progress')
    require(not result.get('mp3_failed'), 'MP3 playback failed')
    require(result['pulse'] and result['arm32_client'] and result['pcm_active_frames'] > 0
            and result['decoder_check'], 'application audio path unconfirmed')
    if 'reference_detected' in result:
        require(result['reference_detected'], 'microphone did not confirm the speaker reference')


def require_active(result, *, connected=False, radio_idle=False):
    require(not result.get('expired_scan'), 'expired confirmation is not a scan')
    require_desktop(result)
    if result.get('wifi_connection_only'):
        if result.get('modem_check') == 'station':
            require(result.get('wlancond_owner') and result.get('conic_connected') and
                    result['driver_observed_ms'] >= 60000, 'missing original station owners or IAP')
            # The first archived RAM run predates the kernel SSID check.
            # It remains valid hardware evidence, but cannot prove the target.
            if connected:
                bands = result.get('bands_ghz') or []
                require(result.get('target_verified') and len(bands) == 2 and
                        all(band in ('2.4', '5') for band in bands), 'missing kernel confirmation of the selected IAP')
        require(not radio_idle and result['calibration_ram'] and result['wlan0'] and result['associated'] and
                result['ipv4_lease'] and result['driver_observed_ms'] >= 30000 and
                result['connection_observed_ms'] >= 60000, 'connection test not confirmed')
        return
    if result.get('wifi_driver_only'):
        require(not connected and not radio_idle and result['calibration_ram'] and result['wlan0'] and
                result['wlan_down'] and not result['associated'] and not result['ipv4_lease'] and
                result['driver_observed_ms'] >= 60000, 'driver-only test not confirmed')
        return
    if result.get('wifi_scan_only'):
        if result.get('scan_recheck'):
            require(result['driver_observed_ms'] >= 30000 and result['scan_observed_ms'] >= 60000,
                    'incomplete observation before or after the passive scan')
        require(not connected and not radio_idle and result['calibration_ram'] and result['wlan0'] and
                not result['associated'] and not result['ipv4_lease'] and result['scan_bss'] > 0 and
                result['scan_observed_ms'] >= 30000, 'passive scan not confirmed')
        return
    if radio_idle:
        require(not connected and result.get('radio_idle') and result.get('reader_check') and
                result.get('context_subscriber') and not result.get('wlan0') and not result.get('calibration_ram'),
                'unconfirmed radio standby')
        return
    if 'usb_network_ready' in result:
        require(result['reader_check'] and result['usb_network_ready'] and
                result['usb_last_state'] in ('off', 'connected') and not result['usb_errors'],
                'incomplete USB networking test')
        if connected:
            require(result['usb_leases'] > 0, 'no manual USB connection with an IPv4 lease')
        return
    if 'wlan0' in result:
        require(result['reader_check'], 'offline HTTPS reader self-test failed')
        require(not result.get('radio_idle') and result['calibration_ram'] and result['wlan0'] and
                result['context_subscriber'] and
                any(result['listed_counts']),
                'no confirmed Wi-Fi scan with results')
    if connected:
        require(result.get('associated') and result.get('ipv4_lease'),
                'no manual Wi-Fi association with a confirmed IPv4 lease')
