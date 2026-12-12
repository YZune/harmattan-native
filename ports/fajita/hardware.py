"""Build the optional 6T RAM extension. No USB, downloads or disk images here."""
import gzip
import re
import stat
import subprocess
import zlib

import layout
import rom
from image import PAGE, require, sha
from packages import payload

MAX_WIRE = 64 * 1024**2
MAX_RAW = 160 * 1024**2

# Two physical CrashDump incidents after starting the modem, including
# one manual request with the WLAN modules still unloaded. Pin the affected
# platform, not a generated boot ID or a particular gzip representation.
CRASHDUMP_KERNEL = 'c6ff3e49830aa21a79dd983ca4fcb06c36d4d399b65c54642d49b856e1608fd2'
RADIO_HOLD = 'Wi-Fi held after Qualcomm CrashDump Mode. Use the radio-free build.'


def radio_hold(meta):
    return bool((meta.get('hardware') or {}).get('wifi') and
                meta.get('kernel_sha256') == CRASHDUMP_KERNEL)


NAME = 'hardware.gz'
BOOT = 'etc/hardware.list'
GPU = 'lib/firmware/qcom/'
QUALCOMM = GPU+'sdm845/oneplus6/'
WCN = 'lib/firmware/ath10k/WCN3990/hw1.0/'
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
WIFI = 'rfkill cfg80211 libarc4 mac80211 ath ath10k_core ath10k_snoc'.split()


def launcher(chinese):
    title = '6T 设置' if chinese else '6T Settings'
    return (f'[Desktop Entry]\nType=Application\nName={title}\nIcon=icon-l-settings\n'
            'Exec=/usr/bin/invoker --type=m /usr/bin/fajita-settings\nOnlyShowIn=X-MeeGo;\n').encode()


def groups(wifi):
    return {'common': COMMON, 'audio': AUDIO} | ({'modem': MODEM, 'wifi': WIFI} if wifi else {})


def files(wifi, usb_network=False):
    """Only regular files. Install AArch64 libraries by SONAME, separate from PR1.3."""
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
    if wifi:
        libs.update({'libnl3': 'libnl-3.so.200.26.0 libnl-genl-3.so.200.26.0',
                     'pcsc-lite-libs': 'libpcsclite.so.1'})
    if wifi or usb_network:
        libs.update({'libcrypto3': 'libcrypto.so.3', 'libssl3': 'libssl.so.3',
                     'libcurl': 'libcurl.so.4.8.0',
                     'libxml2': 'libxml2.so.2.13.9', 'xz-libs': 'liblzma.so.5.8.5',
                     'libidn2': 'libidn2.so.0.4.0', 'libunistring': 'libunistring.so.5.2.1',
                     'c-ares': 'libcares.so.2.19.8', 'nghttp2-libs': 'libnghttp2.so.14.29.4',
                     'libpsl': 'libpsl.so.5.3.5'})
    result = {pkg: {'usr/lib/'+name: 'xl/lib/'+re.sub(r'(\.so\.\d+)\..*', r'\1', name)
                    for name in names.split()} for pkg, names in libs.items()}
    for name in ('libpulsecommon-17.0.so', 'libpulsecore-17.0.so'):
        result['libpulse']['usr/lib/pulseaudio/'+name] = 'xl/lib/'+name
    result['pulseaudio'] = {'usr/bin/pulseaudio': 'bin/pulseaudio'}
    for name in ('libprotocol-native', 'module-native-protocol-unix', 'module-pipe-sink',
                 'module-suspend-on-idle'):
        result['pulseaudio']['usr/lib/pulseaudio/modules/'+name+'.so'] = 'xl/lib/'+name+'.so'
    firmware = ['a630_zap.mbn', 'adsp.mbn', 'adspr.jsn', 'adspua.jsn']
    if wifi:
        firmware += ['mba.mbn', 'modem.mbn', 'modemr.jsn', 'modemuw.jsn', 'wlanmdsp.mbn']
        result['linux-firmware-ath10k'] = {WCN+n: WCN+n for n in ('board-2.bin.zst', 'firmware-5.bin.zst')}
        result['wireless-regdb'] = {'lib/firmware/'+n: 'lib/firmware/'+n
                                    for n in ('regulatory.db', 'regulatory.db.p7s')}
        result['wpa_supplicant'] = {'sbin/wpa_supplicant': 'bin/wpa_supplicant'}
        result['rmtfs'] = {'usr/bin/rmtfs': 'bin/rmtfs'}
    if wifi or usb_network:
        result['busybox'] = {'bin/busybox': 'bin/netbox'}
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


def prepare(tree, cache, kernel, lock, scratch, wifi, *, embedded=False, usb_network=False):
    pins = lock['hardware']
    selections = files(wifi, usb_network)
    tree.file('etc/pulse/fajita.pa', PULSE)
    tree.file('etc/pulse/daemon.conf', DAEMON)
    tree.file('etc/pulse/client.conf', CLIENT)
    for name in HEADERS + (WEB_HEADERS if wifi or usb_network else ()):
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
    with payload(kernel, lock['packages']['kernel.apk']) as archive:
        names = archive.getnames()
        early = {} if embedded else {'boot': ['algif_hash']}
        for group, modules in (early | groups(wifi)).items():
            paths = []
            for module in modules:
                filename = module+'.ko'
                match, = [k for k in names if k.endswith('/'+filename+'.zst')]
                data = subprocess.check_output(['zstd', '-dc'], input=archive.extractfile(match).read())
                require(sha(data) == pins['modules'][filename] and b'vermagic=6.16.7-sdm845 ' in data,
                        'wrong hardware module '+filename)
                dep = re.search(rb'\x00depends=([^\x00]*)\x00', data)
                require(dep and all(k.replace('-', '_') in loaded for k in dep[1].decode().split(',') if k),
                        'unsatisfied modinfo dependency '+filename)
                loaded.add(module.replace('-', '_'))
                name = filename if group == 'boot' else 'modules/'+filename
                tree.file(name, data, 0o600)
                paths.append('/'+name+'\n')
            if group != 'boot':
                tree.file('etc/modules.'+group, ''.join(paths).encode(), 0o600)


def permissions(name):
    if name.endswith('.ko'):
        return 0o600
    return 0o644 if name.startswith('lib/firmware/') or name.endswith('.crt') else 0o755


def paths(wifi, usb_network=False):
    names = {dest for values in files(wifi, usb_network).values() for dest in values.values()}
    names.update('modules/'+m+'.ko' for group in groups(wifi).values() for m in group)
    return sorted(names.difference(BASE_FILES))


def descriptor(wire, records):
    # Paths are taken from this trusted initramfs file only. No path, file
    # mode or command can be supplied by the USB peer.
    data = f'{sha(wire)} {len(wire)} {sum(len(b) for _, b in records)}\n'
    for name, content in records:
        data += f'{permissions(name):o} {len(content)} /{name}\n'
    return data.encode('ascii')


def pack(tree, out, wifi, seconds, *, rom_source=None, seed=None, usb_network=False):
    require(not usb_network or (not wifi and not rom_source), 'USB network needs its own image')
    records = [(name, tree.rows.pop(name).data) for name in paths(wifi, usb_network)]
    raw = b''.join(data for _, data in records)
    wire = gzip.compress(raw, compresslevel=6, mtime=0)
    require(0 < len(wire) <= MAX_WIRE and 0 < len(raw) <= MAX_RAW, 'hardware pack too large')
    tree.file(BOOT, descriptor(wire, records), 0o600)
    info = dict(sha256=sha(wire), bytes=len(wire), wifi=wifi, seconds=seconds)
    if wifi:
        info['manual_wifi'] = True
    if usb_network:
        info['usb_network'] = True
    if rom_source:
        info['rom'] = rom.save(out, wire, info, source=rom_source, seed=seed)
    else:
        with (out/NAME).open('xb') as f:
            f.write(wire)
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
    require(type(info['bytes']) is int and 0 < info['bytes'] <= MAX_WIRE and
            not path.is_symlink() and path.is_file() and path.stat().st_size == info['bytes'],
            'unexpected RAM extension length')
    wire = path.read_bytes()
    require(len(wire) == info['bytes'] and sha(wire) == info['sha256'], 'wrong RAM extension')
    return wire


def verify(tree, folder, info, pins, *, standalone=False):
    init = tree.resolve('init')
    if info is None:
        require(BOOT not in tree.rows and b'/bin/load-pack' not in init and
                not any(name in tree.rows for name in BASE_FILES), 'unannounced RAM extension')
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
    require(tree.resolve('etc/pulse/fajita.pa') == PULSE and
            tree.resolve('etc/pulse/daemon.conf') == DAEMON and
            tree.resolve('etc/pulse/client.conf') == CLIENT,
            'wrong local sound service configuration')
    service = tree.resolve('bin/hardware')
    require(info.get('manual_wifi', False) is wifi and
            (b'MODEM requested=manual' in service) == wifi and
            (b'MODEM deferred=1' in service) == wifi and
            (b'/boot/modem_fs1' in service) == wifi and
            ('etc/wpa.conf' in tree.rows) == wifi and
            ('etc/modules.modem' in tree.rows) == wifi and ('etc/modules.wifi' in tree.rows) == wifi,
            'radio does not match the calibration policy')
    mic = info.get('acoustic_check', False)
    require(type(mic) is bool and not (mic and wifi) and
            all((key in service) == mic for key in (b'AMIC MUX6', b'AUDIO acoustic=speaker ',
                                                       b'MultiMedia4 Mixer SLIMBUS_1_TX')),
            'wrong acoustic test policy')
    survey = info.get('storage_survey', False)
    require(type(survey) is bool and not (survey and (wifi or mic or info['seconds'] != 120)),
            'wrong storage survey policy')
    require((b'STORAGE name=' in service) == survey and (b'SURVEY signatures-only' in init) == survey,
            'wrong storage survey executable')
    if wifi:
        require(tree.resolve('etc/wpa.conf') == WPA, 'unexpected station configuration')
    usb_network = info.get('usb_network', False)
    require(type(usb_network) is bool and
            (not usb_network or not (standalone or survey or mic or wifi or 'rom' in info)) and
            all((key in init) == usb_network for key in (b'/functions/ecm.usb0', b'USB_NET mode=manual')) and
            all((key in service) == usb_network for key in (b'USB_NET requested=manual', b'/run/usb-online',
                                                              b'/sys/class/net/usb0/carrier')),
            'unexpected USB network policy')
    require(('bin/web-read' in tree.rows) == (wifi or usb_network), 'unexpected HTTPS reader mode')
    if wifi or usb_network:
        reader = tree.resolve('bin/web-read')
        require((b'/run/usb-online' in reader) == usb_network and
                (b'/run/wifi-state' in reader) == wifi and
                b'libcurl.so.4' in reader and b'libxml2.so.2' in reader and
                b'/xl/lib/ca-certificates.crt' in reader, 'incomplete HTTPS reader')
    # Radio-free builds must also exclude all modem-specific inputs from the
    # root image, including files outside the transport descriptor.
    if not wifi:
        require(not (set(paths(True)) - set(paths(False))).intersection(tree.rows),
                'wireless input in a radio-free image')
    if not embedded:
        wire = wire_bytes(folder, info)
        stream = zlib.decompressobj(31)
        raw = stream.decompress(wire, MAX_RAW + 1)
        require(stream.eof and not stream.unused_data and 0 < len(raw) <= MAX_RAW, 'bad hardware stream')
    records, offset = [], 0
    for name in paths(wifi, usb_network):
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
    if not embedded:
        require(offset == len(raw) and tree.resolve(BOOT) == descriptor(wire, records) and
                tree.rows[BOOT].mode == stat.S_IFREG | 0o600, 'wrong RAM extension plan')
    for name in BASE_FILES:
        require(sha(tree.resolve(name)) == pins['files'][name]['sha256'], 'changed graphics input '+name)
    for group, modules in groups(wifi).items():
        require(tree.resolve('etc/modules.'+group) ==
                ''.join('/modules/'+m+'.ko\n' for m in modules).encode(), 'wrong module order')


def observations(text, info, updates):
    """Return separate evidence levels. A successful write cannot tell us what a person heard."""
    header = f'HARDWARE session={info["seconds"]} wifi={int(info["wifi"])}'
    require(text.splitlines().count(header) == 1 and text.count('\nPACK ready\n') == 1 and
            re.findall(r'^PACK result=(.*)$', text, re.M) == ['0'], 'missing RAM extension receipt')
    require(text.splitlines().count('ROM rehearsal') == int('rom' in info), 'wrong ROM receipt')
    completed = re.findall(r'^GPU completed=(\d+) dispatch_ms=(\d+) fallback=([01])$', text, re.M)
    require(len(completed) == 1, 'missing GPU completion counters')
    frames, elapsed, fallback = map(int, completed[0])
    damage = re.findall(r'^GPU damage=([01])$', text, re.M)
    reads = re.findall(r'^GPU reads=(\d+) skipped=(\d+)$', text, re.M)
    require(len(damage) == len(reads) == 1 and int(reads[0][0]) >= updates and
            (damage == ['1'] or not int(reads[0][1])), 'inconsistent display activity')
    require(0 <= frames <= updates and
            (text.count('\nGPU device=630 backend=turnip compare=exact\n') == int(frames > 0)) and
            text.count('\nGPU fallback step=') == fallback, 'inconsistent GPU evidence')
    audio = re.findall(r'^AUDIO pcm=2 rate=48000 frames=([1-9]\d*) drained=([1-9]\d*)$', text, re.M)
    require(all(int(a[0]) < int(b[0]) and int(a[1]) < int(b[1]) for a, b in zip(audio, audio[1:])),
            'non-monotonic PCM counters')
    flow = re.findall(r'^AUDIO flow written=(\d+) hw=(\d+) app=(\d+) state=(\d+) peak=(\d+)$', text, re.M)
    moving = [int(written) == int(app) and 0 < int(hw) <= int(app) and state == '3' and
              0 < int(peak) <= 10240 for written, hw, app, state, peak in flow]
    gaps = re.findall(r'^AUDIO gaps=(\d+) interrupted=(\d+)$', text, re.M)
    require(len(gaps) == len(audio) and
            all(int(a[0]) <= int(b[0]) and int(a[1]) <= int(b[1]) for a, b in zip(gaps, gaps[1:])),
            'invalid audio continuity counters')
    result = dict(turnip_frames=frames, dispatch_ms=elapsed, cpu_fallback=bool(fallback),
                  xdamage=damage == ['1'], x_reads=int(reads[0][0]), x_skipped=int(reads[0][1]),
                  controls='\nCONTROLS ready=1\n' in text,
                  settings_check=re.findall(r'^EXIT settings-check=(.+)$', text, re.M) == ['0'],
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
                  pcm_progress=bool(flow) and all(moving) and '\nAUDIO write_error=' not in text,
                  fifo_starvations=int(gaps[-1][0]) if gaps else 0,
                  mid_track_drains=int(gaps[-1][1]) if gaps else 0,
                  mp3_playbacks=len(re.findall(r'^AUDIO mp3=0$', text, re.M)),
                  mp3_failed=bool(re.search(r'^AUDIO mp3=(?!0$)', text, re.M)),
                  driver_errors=bool(re.search(r'^GPU display_error=|^WIFI supplicant=0$|'
                                               r'^DRIVER .*?(?:crashes|fatal|load_errors|errno|reset|auth|timeouts)=[1-9]',
                                               text, re.M)))
    require(text.splitlines().count('SURVEY signatures-only') == int(info.get('storage_survey', False)),
            'wrong storage survey mode')
    storage = layout.survey(text, info.get('storage_survey', False))
    if storage:
        result['partitions'] = storage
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
        require(len(keys) == len(levels) == 1 and int(levels[0]) <= updates and steps == series[:len(steps)]
                and (not steps or keys == ['1']) and (steps or levels == ['0']),
                'inconsistent volume key report')
        result.update(volume_keys=keys == ['1'], volume_steps_at_least=steps[-1] if steps else 0,
                      volume_overlay_frames=int(levels[0]))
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
    if info['wifi']:
        if info.get('manual_wifi'):
            result['radio_idle'] = check_radio_start(text)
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
        require(not re.search(r'^(?:MODEM |WIFI |DRIVER group=(?:modem|wifi) )', text, re.M),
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


def check_radio_start(text):
    """A successful boot does not imply permission to access any calibration data."""
    events = re.findall(r'^(?:MODEM |WIFI |DRIVER group=(?:modem|wifi) ).*$', text, re.M)
    require(events and events[0] == 'MODEM deferred=1' and events.count(events[0]) == 1,
            'missing deferred radio state')
    if len(events) == 1:
        return True
    # Check the first occurrence of every step. Searching for a late successful
    # scan could hide earlier unauthorized or failed activity in the same run.
    running = 'MODEM running=1 rmtfs=1 interface=1'
    sequence = ['MODEM requested=manual', 'DRIVER group=modem count=2 errno=0',
                'MODEM calibration_ram=1 driver=1', 'MODEM start_errno=0', 'MODEM started=1',
                'MODEM ready=1',
                'DRIVER group=wifi count=7 errno=0', running]
    require(events[1:1+len(sequence)] == sequence, 'missing or out-of-order manual radio startup')
    before = text.partition('\nDRIVER group=modem ')[0]
    require(re.search(r'^AUDIO pcm=2 rate=48000 frames=[1-9]\d* drained=[1-9]\d*$',
                      before, re.M), 'radio started before audio was idle')
    for event in events[1+len(sequence):]:
        require(event == running or event.startswith('WIFI '),
                'unexpected driver or modem state after radio startup')
    return False


def require_active(result, *, connected=False, radio_idle=False):
    require(result['turnip_frames'] and not result['cpu_fallback'], 'no confirmed Adreno frames')
    require(result['controls'] and result['settings_check'], 'settings self-test failed')
    require(not result['driver_errors'], 'driver failures in boot report')
    require(result['adsp_running'] and result['pcm_drained'] and result['amplifier_ready'],
            'unconfirmed amplifier or playback drain')
    require(result['pcm_progress'], 'no confirmed ALSA playback progress')
    require(not result.get('mp3_failed'), 'MP3 playback failed')
    require(result['pulse'] and result['arm32_client'] and result['pcm_active_frames'] > 0
            and result['decoder_check'], 'application audio path unconfirmed')
    if 'reference_detected' in result:
        require(result['reference_detected'], 'microphone did not confirm the speaker reference')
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
