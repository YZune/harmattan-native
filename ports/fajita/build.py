#!/usr/bin/env python3
"""Offline construction of a one-shot RAM boot experiment. No device access."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile

import image
import hardware
import compositor
import retail_ui
import resident
import desktop
import rom
from image import Tree, Entry, require, sha
import packages
from retail import Retail
from toolchain import build_tools, check_elf, SRC


def session_bus(sound, retail=False, *, extended=False):
    data = (SRC/'session.conf').read_bytes()
    if sound:
        anchor = b'    <allow own="org.harmattan.Fajita.Power"/>'
        require(data.count(anchor) == 1, 'unexpected D-Bus policy')
        data = data.replace(anchor, anchor + b'\n    <allow own="org.PulseAudio1"/>'
                                            b'\n    <allow own="org.pulseaudio.Server"/>')
    if retail:
        anchor = b'    <allow own="com.nokia.sysuid"/>'
        require(data.count(anchor) == 1, 'unexpected D-Bus policy')
        names = retail_ui.SERVICES + (desktop.SERVICES if extended else ())
        data = data.replace(anchor, anchor + b''.join(
            f'\n    <allow own="{name}"/>'.encode() for name in names))
    return data


def context_provider(wifi, compositor=False):
    data = (SRC/'power.context').read_bytes()
    if compositor:
        data = data.replace(b'</provider>', b'  <key name="Screen.TopEdge"/>\n</provider>')
    if wifi:
        extra = (b'  <key name="Internet.NetworkType"/>\n'
                 b'  <key name="Internet.NetworkState"/>\n'
                 b'  <key name="Internet.NetworkWlanAdhoc"/>\n'
                 b'  <key name="System.WlanEnabled"/>\n')
        data = data.replace(b'</provider>', extra + b'</provider>')
    return data


def layout(tree, run_id, chinese=False, sound=False, retail=False):
    for name in ('dev', 'sys', 'proc', 'config', 'bin', 'lib', 'etc', 'home/user',
                 'home/user/.config', 'home/user/.cache', 'home/user/.gconf',
                 'home/user/.local/share/applications', 'var/lib/xkb', 'var/run',
                 'usr/share/meegotouch/applicationextensions', 'usr/share/contextkit/providers',
                 'usr/lib/maemo-meegotouch-services',
                 'etc/xdg/meegotouchhome-nokia/applications', 'etc/gconf/gconf.xml.mandatory',
                 'var/cache/meegotouch/css', 'var/cache/meegotouch/themedaemon/images'):
        tree.directory(name)
    for name in ('tmp', 'var/tmp', 'dev/shm'):
        tree.directory(name, 0o1777)
    tree.insert('dev/console', Entry(stat.S_IFCHR | 0o600, major=5, minor=1))
    tree.insert('dev/null', Entry(stat.S_IFCHR | 0o666, major=1, minor=3))
    tree.file('etc/passwd', b'root:x:0:0:root:/:/bin/false\nuser:x:1000:1000:user:/home/user:/bin/sh\n')
    tree.file('etc/group', b'root:x:0:\nuser:x:1000:\n')
    tree.file('etc/nsswitch.conf', b'passwd: files\ngroup: files\nhosts: files\n')
    tree.file('etc/hosts', b'127.0.0.1 localhost\n')
    tree.file('var/lib/dbus/machine-id', (sha(run_id.encode())[:32]+'\n').encode())
    fallback = b'<family>MHeiGB18030C-Medium</family>' if chinese else b''
    tree.file('etc/fonts/fonts.conf',
              b'<fontconfig><dir>/usr/share/fonts/nokia</dir>'
              b'<cachedir>/tmp</cachedir><alias><family>sans-serif</family>'
              b'<prefer><family>Nokia Pure Text</family>'+fallback+
              b'</prefer></alias></fontconfig>\n')
    tree.file('etc/bus.conf', session_bus(sound, retail, extended=retail))
    tree.link('bin/sh', '/bin/busybox')
    tree.link('etc/localtime', '/usr/share/zoneinfo/Asia/Shanghai')


def checked_id(s):
    if not re.fullmatch('HT6[A-F0-9]{10}', s):
        raise argparse.ArgumentTypeError('expected HT6 followed by ten uppercase hex digits')
    return s


def power_flags(device, wait, driver, target):
    require(not wait or device, 'USB wait is diagnostic-only')
    require(not driver or (wait and device), 'kernel power requires monitored diagnostics')
    require(type(target) is int and 9 <= target <= 40, 'UI charge target must be 9..40')
    require(target == 9 or driver, 'extra charge reserve requires monitored kernel power')
    flags = [f'-DCHARGE_TARGET={target}', '-DWAIT_ON_BATTERY=1'] if wait else []
    if driver:
        flags.append('-DKERNEL_POWER=1')
    return flags


def verify_mode(tree, rid, device, keyboard, panel=False, *, standalone=False, ui_check=False):
    init = tree.resolve('init')
    bridge = tree.resolve('bin/xbridge')
    require(rid.encode() in init, 'run ID mismatch')
    require(('usr/bin/meego-im-uiserver' in tree.rows) == keyboard, 'IME mode mismatch')
    require((b'PANEL_REPORT phase=' in init) == bool(panel), 'wrong panel probe mode')
    if standalone:
        require(panel and not device and b'CLOCK source=seed' in init, 'wrong standalone mode')
    require((b'--ui-check' in init) == (b'--ui-check' in bridge) == ui_check, 'unexpected UI check')
    if ui_check:
        require(panel and device and device.encode() in init and b'usb_gadget' in init
                and not standalone and b'--automatic' not in init and b'--interactive' not in init
                and b'---PNG ' in init and b'/tmp/screen' in bridge and b'REPLAY' not in bridge
                and 'bin/notes-read' not in tree.rows, 'wrong UI check mode')
    elif panel and not standalone:
        require(device and device.encode() in init and b'usb_gadget' in init and
                b'--interactive' in init and b'--automatic' not in init and
                b'/tmp/screen' not in init and b'---PNG ' not in init and
                b'REPLAY' not in bridge and b'/tmp/screen' not in bridge and
                'bin/notes-read' not in tree.rows, 'unexpected panel replay or capture')
    elif device:
        require(device.encode() in init and b'usb_gadget' in init and b'--automatic' in init,
                'diagnostic mode mismatch')
        require(b'REPLAY' in bridge and 'bin/notes-read' in tree.rows, 'incomplete diagnostic')
    else:
        require(all(s not in init for s in (b'usb_gadget', b'--automatic', b'/dev/ttyGS0'))
                and b'--interactive' in init, 'unexpected USB or automation')
        require(b'REPLAY' not in bridge and b'/tmp/screen' not in bridge and
                'bin/notes-read' not in tree.rows, 'unexpected diagnostic payload')


def create(args):
    os.umask(0o077)
    lock = json.loads((SRC/'inputs.json').read_text())
    embedded = args.self_contained is not None
    parallel_xz = getattr(args, 'parallel_xz', False)
    if parallel_xz:
        require(embedded or args.organiser or args.chinese,
                '--parallel-xz requires --organiser, --chinese or --self-contained')
    review = getattr(args, 'crash_review', None)
    if review is not None:
        require(args.panel_usb and args.ams641rw and args.system_ui and not args.hardware and
                not args.wifi and not args.diagnostic_usb and not embedded and args.standalone_b is None,
                'crash review needs a private radio-free panel image without a hardware pack')
        previous = json.loads(review.read_bytes())['host_utc']
        require(type(previous) is int and 1325376000 <= previous <= 2147480000,
                'bad prior session timestamp')
    if args.wifi and lock['vmlinuz'] == hardware.CRASHDUMP_KERNEL:
        require(args.standalone_b is None and not embedded, hardware.RADIO_HOLD)
        print(hardware.RADIO_HOLD, 'Building only for offline analysis.', flush=True)
    modem_check = getattr(args, 'modem_check', None)
    scan_only = getattr(args, 'wifi_scan_check', False)
    driver_only = getattr(args, 'wlan_driver_check', False)
    connection_only = getattr(args, 'wifi_connection_check', False)
    wireless = args.wifi or scan_only or driver_only or connection_only
    retail_mode = getattr(args, 'retail_ui', False)
    threads = getattr(args, 'threads', False)
    performance = getattr(args, 'performance', False) or threads
    require(not performance or retail_mode, '--performance requires the paired offline --retail-ui desktop')
    desktop_check = getattr(args, 'desktop_check', False)
    apps_check = getattr(args, 'apps_check', False)
    motion_check = getattr(args, 'motion_check', False)
    power_check = getattr(args, 'power_check', False)
    resident_mode = getattr(args, 'resident', False)
    boot_a = getattr(args, 'standalone_a', None)
    ui_check = getattr(args, 'ui_check', False) or desktop_check or apps_check or power_check or motion_check
    gles = getattr(args, 'mcompositor', None)
    require(not motion_check or gles, 'the motion replay needs the original compositor')
    require(not gles or (retail_mode and args.panel_usb and not resident_mode and not performance),
            'the stock compositor needs a paired offline retail UI build')
    require(not resident_mode or (retail_mode and not performance and not embedded
            and args.standalone_b is None and not args.diagnostic_usb
            and ((boot_a is not None and not args.panel_usb and not args.rehearse_rom)
                 or (boot_a is None and args.panel_usb and args.rehearse_rom))
            and (not ui_check or power_check)), 'resident mode needs a dedicated A candidate or paired rehearsal')
    require(boot_a is None or resident_mode, '--standalone-a requires --resident')
    require(not power_check or (resident_mode and args.rehearse_rom), 'power check requires a resident rehearsal')
    require(not ui_check or retail_mode and args.chinese and args.session_seconds == retail_ui.CHECK_SECONDS,
            f'UI replays require --retail-ui --chinese and {retail_ui.CHECK_SECONDS} seconds')
    if retail_mode:
        require(args.hardware and (args.panel_usb or resident_mode) and args.ams641rw and args.organiser and
                args.keyboard and args.system_ui and not wireless and not modem_check and
                not args.storage_survey and not args.acoustic_check and not args.usb_network and
                (not args.rehearse_rom or resident_mode) and args.standalone_b is None and not embedded,
                'retail UI needs its own paired offline hardware build with Calendar and keyboard')
    if connection_only:
        require(args.hardware and args.panel_usb and args.ams641rw and args.system_ui and
                not args.wifi and not modem_check and not scan_only and not driver_only and
                not args.usb_network and not args.storage_survey and not args.acoustic_check and
                not args.rehearse_rom and args.standalone_b is None and not embedded and
                not args.diagnostic_usb and args.session_seconds == hardware.CONNECTION_SECONDS,
                'one manual hotspot connection needs its own 600 second paired panel build')
    if driver_only:
        require(args.hardware and args.panel_usb and args.ams641rw and args.system_ui and
                not args.wifi and not modem_check and not scan_only and not args.usb_network and
                not args.storage_survey and not args.acoustic_check and not args.rehearse_rom and
                args.standalone_b is None and not embedded and args.session_seconds == hardware.DRIVER_SECONDS,
                'manual WLAN driver check needs its own 300 second paired panel build')
    if scan_only:
        require(args.hardware and args.panel_usb and args.ams641rw and args.system_ui and
                not args.wifi and not modem_check and
                not args.usb_network and not args.storage_survey and not args.acoustic_check and
                not args.rehearse_rom and args.standalone_b is None and not embedded and
                args.session_seconds == hardware.SCAN_SECONDS,
                'passive scan needs its own 300 second paired panel build')
    if modem_check:
        require(args.hardware and args.panel_usb and not args.wifi and not args.usb_network and
                not args.storage_survey and not args.acoustic_check and not args.rehearse_rom and
                args.standalone_b is None and not embedded and
                hardware.modem_duration(modem_check, args.session_seconds),
                'modem check needs its own paired panel build and fixed duration')
    if args.usb_network:
        require(args.hardware and args.panel_usb and not args.wifi and not args.rehearse_rom and
                not args.storage_survey and not args.acoustic_check and args.standalone_b is None and not embedded,
                'USB networking needs a dedicated radio-free panel build without tests or ROM mode')
    if embedded:
        require(args.hardware and args.keyboard and args.system_ui and not args.wifi and
                not args.organiser and not args.storage_survey and not args.acoustic_check and
                not args.rehearse_rom and args.standalone_b is None and
                not args.panel_usb and not args.diagnostic_usb and rom.seed_ok(args.self_contained),
                'self-contained mode needs a valid seed, keyboard and offline hardware without Calendar or USB')
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    rid = args.run_id or 'HT6'+secrets.token_hex(5).upper()
    seed = args.self_contained if embedded else boot_a if boot_a is not None else args.standalone_b
    standalone = seed is not None
    panel = bool(args.panel_usb) or standalone
    device = args.diagnostic_usb or args.panel_usb
    require(rid != device, 'report and device IDs must be separate')
    flags = ['-DRUN_ID="'+rid+'"']
    if gles:
        flags.append('-DWITH_MCOMPOSITOR=1')
    if retail_mode:
        flags.append('-DWITH_RETAIL_UI=1')
    if resident_mode:
        flags.append('-DWITH_RESIDENT=1')
    if power_check:
        flags.append('-DPOWER_CHECK=1')
    if performance:
        flags.append('-DWITH_PERFORMANCE=1')
        if threads:
            flags.append('-DWITH_THREADS=1')
        if desktop_check or apps_check:
            flags.append('-DWITH_WORKLOAD=1')
    if ui_check:
        flags.append('-DUI_CHECK=1')
    if desktop_check:
        flags.append('-DDESKTOP_CHECK=1')
    if apps_check:
        flags.append('-DAPPS_CHECK=1')
    if motion_check:
        flags.append('-DMOTION_CHECK=1')
    if review is not None:
        flags.append(f'-DREVIEW_UTC="{previous}"')
    if modem_check in hardware.HOST_CHECKS:
        flags += ['-DWITH_MODEM_POWER=1', '-DWITH_HOST_POWER=1']
        if modem_check == 'host-wlfw':
            flags.append('-DWITH_WLFW_CHECK=1')
    elif modem_check:
        flags.append('-DWITH_MODEM_'+modem_check.upper()+'=1')
    if connection_only:
        flags.append('-DWITH_WIFI_JOIN=1')
    if scan_only:
        flags.append('-DWITH_WIFI_SCAN=1')
    if driver_only:
        flags.append('-DWITH_WLAN_DRIVER=1')
    rom_source = 'partition' if standalone and not embedded else 'usb' if args.rehearse_rom else None
    if embedded:
        flags += ['-DWITH_EMBEDDED=1', '-DWITH_CLOCK=1', '-DWITH_ROM=1']
    if rom_source:
        require(args.hardware and not args.storage_survey and not args.acoustic_check and
                (not args.rehearse_rom or args.panel_usb), 'ROM mode needs a separate hardware build')
        flags.append('-DWITH_ROM=1')
    if standalone:
        require(rom.seed_ok(seed), 'clock seed outside PR1.3 date range')
        flags += ['-DWITH_STANDALONE=1', '-DPANEL_REPORT=1', f'-DCLOCK_SEED={seed}']
    require(not args.wifi or args.hardware, '--wifi requires --hardware')
    require(120 <= args.session_seconds <= 1800 and (args.hardware or args.session_seconds == 120),
            'extended session requires --hardware and must be 120..1800 seconds')
    if args.storage_survey:
        require(args.hardware and not args.wifi and not args.acoustic_check and args.session_seconds == 120,
                'storage survey requires a separate 120 second radio-free hardware build')
        flags.append('-DWITH_STORAGE_SURVEY=1')
    if getattr(args, 'boot_audit', False):
        require(args.storage_survey and args.panel_usb and not wireless and not modem_check,
                'boot audit needs a dedicated paired storage survey')
        flags.append('-DWITH_BOOT_AUDIT=1')
    rescue = getattr(args, 'rescue_copy', False)
    install_path = getattr(args, 'install_plan', None)
    install = None
    if install_path:
        import commission
        require(args.panel_usb and args.hardware and args.ams641rw and args.system_ui and
                not (rescue or args.storage_survey or args.acoustic_check or wireless or modem_check
                     or args.usb_network or retail_mode or embedded or rom_source or review or ui_check)
                and args.session_seconds == 120, 'maintenance requires a dedicated offline paired panel')
        install = json.loads(install_path.read_bytes())
        flags.extend(commission.compile_flags(install))
    if rescue:
        require(getattr(args, 'boot_audit', False) and not review and args.system_ui and args.panel_usb,
                'rescue copy needs a dedicated paired boot audit')
        flags.append('-DWITH_RESCUE_COPY=1')
    if args.acoustic_check:
        require(args.hardware and not args.wifi, 'acoustic check needs a radio-free hardware build')
        flags.append('-DWITH_ACOUSTIC=1')
    if args.hardware:
        require(args.ams641rw and panel and args.system_ui and args.touch_context and args.power_context,
                'hardware needs the paired AMS641RW build with touch, power and System UI')
        flags += ['-DWITH_HARDWARE=1', f'-DUI_SECONDS={args.session_seconds}',
                  f'-DUI_SECONDS_TEXT="{args.session_seconds}"', f'-DRADIO_TEXT="{int(wireless)}"']
        if args.wifi or args.usb_network:
            flags.append('-DWITH_WEB=1')
            flags.append('-DWITH_WIFI=1' if args.wifi else '-DWITH_USB_NET=1')
    if args.ams641rw:
        require(args.panel_state and panel, 'AMS641RW requires --panel-state and a panel or standalone build')
        flags.append('-DFAJITA_AMS641RW=1')
    if args.panel_state:
        require(panel, 'panel state is available only with --panel-usb')
        for name, digest in lock['panel_state']['sources'].items():
            require(sha((SRC/'panel-state'/name).read_bytes()) == digest, 'changed panel probe '+name)
        flags += ['-DPANEL_STATE=1']
    if device:
        flags += ['-DPANEL_REPORT=1' if panel else '-DDIAGNOSTIC=1', '-DDEVICE_ID="'+device+'"']
    flags += power_flags(args.diagnostic_usb, args.wait_on_usb, args.kernel_power, args.charge_to)
    if args.keyboard:
        flags.append('-DWITH_IME=1')
    if args.chinese:
        require(args.keyboard, 'Chinese input requires --keyboard')
        flags.append('-DWITH_CHINESE=1')
    if args.shell_views:
        require(args.diagnostic_usb, 'shell view replay is diagnostic-only')
        require(args.touch_context, 'the PR1.3 Home pan recognizer needs --touch-context')
        flags.append('-DSHELL_VIEWS=1')
    if args.app_cycle:
        require(args.diagnostic_usb, 'application lifecycle replay is diagnostic-only')
        flags.append('-DAPP_CYCLE=1')
    if args.system_ui:
        flags.append('-DSYSTEM_UI=1')
    if args.organiser:
        require(args.system_ui, 'Clock and Calendar need a current time sample and System UI')
        flags.append('-DWITH_ORGANISER=1')
    if args.power_context:
        require(args.system_ui, 'ContextKit power readings require System UI')
        flags.append('-DPOWER_CONTEXT=1')
    if args.touch_context:
        require(args.keyboard, 'Qt touch translation delegates text input to Maliit')
        flags.append('-DTOUCH_CONTEXT=1')
    for sysroot in set(filter(None, (args.power_context, args.touch_context))):
        inc = sysroot.resolve()/'usr'/'include'
        for name, digest in lock['context_sdk']['headers'].items():
            require(image.file_sha(inc/name) == digest, 'wrong SDK header '+name)
    if args.hardware:
        inc = args.touch_context.resolve()/'usr'/'include'
        headers = lock['context_sdk']['hardware_headers']
        if retail_mode:
            headers = headers | lock['context_sdk']['retail_ui_headers']
        for name, digest in headers.items():
            require((inc/name).is_file() and image.file_sha(inc/name) == digest,
                    'restore SDK headers with sdk_headers.py for hardware support '+name)
    role = 'standalone' if standalone else 'panel' if panel else 'diagnostic' if device else 'interactive'
    if ui_check:
        role = 'ui-check'
    print('Building', role, rid, flush=True)
    tree = Tree()
    layout(tree, rid, args.chinese, bool(args.hardware), retail_mode)
    if install:
        tree.file('etc/install', commission.encode(install), 0o600)
    if rescue or install:
        key = secrets.token_bytes(32)
        with (out/'one-use.key').open('xb') as f:
            f.write(key)
        tree.file('etc/rescue', (sha(key)+'\n').encode(), 0o600)
    if args.hardware:
        tree.directory('run')
        if wireless or modem_check in hardware.POWER_CHECKS:
            tree.directory('boot', 0o700)
        if args.wifi or connection_only:
            tree.file('etc/wpa.conf', hardware.WPA)
        if args.wifi or args.usb_network:
            tree.rows.pop('etc/nsswitch.conf')
            tree.file('etc/nsswitch.conf', b'passwd: files\ngroup: files\nhosts: files dns\n')
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        scratch = Path(tmp)
        kernel, dtb = packages.prepare(args.packages, lock['packages'], scratch, tree,
                                       args.kernel_power or resident_mode)
        if args.panel_state:
            tree.file('fajita_panel_state.ko', args.panel_state.read_bytes(), 0o600)
        if args.ams641rw:
            import ams641rw
            dtb = ams641rw.bind(dtb, lock)
            if args.acoustic_check:
                dtb = packages.mic_clock(dtb, lock)
            tree.file('fajita_ams641rw.ko', args.ams641rw.read_bytes(), 0o600)
        if args.hardware:
            hardware.prepare(tree, args.hardware, args.packages/'kernel.apk', lock, scratch, wireless,
                             embedded=embedded, usb_network=args.usb_network, modem_check=modem_check,
                             scan_only=scan_only or driver_only, connection_only=connection_only)
        retail = Retail(args.rootfs, scratch/'pr13', lock['retail_rootfs'])
        retail.programs(args.keyboard, args.system_ui, args.organiser, clock=embedded)
        retail.resources(args.keyboard, args.system_ui, args.organiser, clock=embedded,
                         calendar_override=retail_mode)
        if args.chinese:
            retail.chinese()
        if args.power_context:
            retail.power_context()
            tree.file('usr/share/contextkit/providers/fajita.context', context_provider(args.wifi, bool(gles)))
        if args.hardware:
            retail.include('/usr/share/sounds/ring-tones/Chat alert.wav', 'etc/chime.wav')
            retail.include('/usr/lib/libpulse-simple.so.0', 'lib/libpulse-simple.so.0', True)
            for index, tone in enumerate(hardware.TONES, 1):
                retail.include('/usr/share/sounds/ring-tones/'+tone, f'etc/tone{index}.mp3')
            retail.include('/usr/share/themes/blanco/meegotouch/icons/icon-l-settings.png')
            tree.file('usr/share/applications/fajita-settings.desktop',
                      hardware.launcher(args.chinese, retail=retail_mode, desktop=retail_mode))
        if retail_mode:
            retail_ui.select(retail, args.chinese)
            desktop.select(retail, args.chinese)
        if gles:
            compositor.select(retail)
            compositor.install(tree, gles, scratch)
        if args.wifi or args.usb_network:
            retail.include('/lib/libnss_dns.so.2', 'lib/libnss_dns.so.2', True)
        retail.install(tree, late=retail_ui.DESKTOP_FILES if retail_mode else ())
        if retail_mode:
            tree.file(retail_ui.MAIN, retail_ui.launcher(tree.resolve(retail_ui.ORIGINAL_ENTRY)))
            desktop.install(tree, retail.origins, native=bool(gles))
            if resident_mode:
                resident.install(tree, args.chinese)
        build_tools(tree, scratch, flags, bool(args.diagnostic_usb), args.power_context, args.touch_context)
        symbols = check_elf(tree, scratch)
        if args.hardware:
            if embedded:
                extra = dict(embedded=True, seed=seed, wifi=False, seconds=args.session_seconds)
            else:
                extra = hardware.pack(tree, out, wireless, args.session_seconds,
                                      rom_source=rom_source, seed=seed, usb_network=args.usb_network,
                                      modem_check=modem_check, scan_only=scan_only, driver_only=driver_only,
                                      connection_only=connection_only, retail=retail_mode, resident=resident_mode,
                                      mcompositor=bool(gles))
            if args.acoustic_check:
                extra['acoustic_check'] = True
            if args.storage_survey:
                extra['storage_survey'] = True
                if getattr(args, 'boot_audit', False):
                    extra['boot_audit'] = True
            hardware.verify(tree, out, extra, lock['hardware'], standalone=standalone)
        packages.verify_payload(tree, lock, kernel, dtb, args.kernel_power, bool(args.panel_state),
                                bool(args.ams641rw), bool(args.hardware), args.acoustic_check, embedded=embedded,
                                resident=resident_mode)
        verify_mode(tree, rid, device, args.keyboard, panel, standalone=standalone, ui_check=ui_check)
        require(not any('qemu' in path.lower() for path in tree.rows), 'unexpected emulator file')
        codec = 'xz' if embedded or args.organiser or args.chinese else 'gzip'
        data = image.build(tree, kernel, dtb, codec, parallel_xz=parallel_xz)
        require(len(data) <= image.LIMIT, 'exceeds the RAM boot size limit')
        image.verify(data, kernel+dtb, tree)
    report = dict(run_id=rid, usb_id=device, mode=role, keyboard=args.keyboard, service_mapper=True,
                  composite=True, shell_views=args.shell_views, app_cycle=args.app_cycle,
                  display_cycle=not bool(args.ams641rw), display_recovery=not bool(args.diagnostic_usb),
                  ams641rw=bool(args.ams641rw),
                  display_recommit=not bool(args.diagnostic_usb),
                  panel_state=bool(args.panel_state),
                  system_ui=args.system_ui,
                  organiser=args.organiser, calendar_setup=args.organiser, chinese=args.chinese,
                  single_pointer=args.keyboard, compression=codec, process_owners=True,
                  power_context=bool(args.power_context),
                  touch_context=bool(args.touch_context),
                  heartbeat=args.system_ui,
                  qt_im_switcher=args.keyboard,
                  wait_on_usb=args.wait_on_usb, kernel_power=args.kernel_power,
                  charge_to=args.charge_to,
                  bytes=len(data), sha256=sha(data), kernel_sha256=sha(kernel), dtb_sha256=sha(dtb),
                  retail_sha256=lock['retail_rootfs'], sources=retail.origins, checked=symbols,
                  entries=tree.manifest())
    if args.hardware:
        report['hardware'] = extra
        report['frame_slots'] = 2
        report['gpu_layers'] = True
        if retail_mode:
            report['page_flip'] = True
            report['card_cache'] = True
            report['card_filter'] = True
            report['card_worker'] = True
    if install:
        report['maintenance'] = dict(plan=install, key=sha(key))
    if rescue:
        report['rescue_copy'] = sha(key)
    if parallel_xz:
        report['parallel_xz'] = True
    if desktop_check:
        report['desktop_check'] = True
    if apps_check:
        report['apps_check'] = True
    if motion_check:
        report['motion_check'] = True
    if power_check:
        report['power_check'] = True
    if performance:
        report['performance'] = True
        if threads:
            report['threads'] = True
        if desktop_check or apps_check:
            report['workload'] = True
    if review is not None:
        report['crash_review_utc'] = previous
    with (out/'boot.img').open('xb') as f:
        f.write(data)
    require(image.file_sha(out/'boot.img') == report['sha256'], 'output changed')
    (out/'manifest.json').write_text(json.dumps(report, indent=2, sort_keys=True)+'\n')
    print(role, rid, len(tree.rows), 'entries', len(data), 'bytes', report['sha256'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, required=True, help='original PR1.3 ext4')
    parser.add_argument('--packages', type=Path, required=True, help='directory matching inputs.json')
    parser.add_argument('--out', type=Path, required=True, help='new private directory')
    parser.add_argument('--parallel-xz', action='store_true',
                        help='use the host xz command for a faster, slightly larger XZ image')
    parser.add_argument('--mcompositor', type=Path, metavar='PREFIX',
                        help='run the original PR1.3 window manager with the verified Freedreno ES2 build')
    parser.add_argument('--hardware', type=Path, metavar='CACHE',
                        help='build a digest-pinned RAM extension with Adreno and speaker support')
    parser.add_argument('--retail-ui', action='store_true',
                        help='add the original Settings, lock, status menu and offline desktop applications')
    parser.add_argument('--performance', action='store_true',
                        help='stream numeric CPU, display GPU, memory and battery samples on the offline desktop')
    parser.add_argument('--threads', action='store_true',
                        help='include process and thread CPU and scheduling counters (implies --performance)')
    replay = parser.add_mutually_exclusive_group()
    replay.add_argument('--ui-check', action='store_true',
                        help='separate paired synthetic Settings and lock check with private screenshots')
    replay.add_argument('--desktop-check', action='store_true',
                        help='paired offline desktop replay with fixed touches and private screenshots')
    replay.add_argument('--motion-check', action='store_true',
                        help='paired offline launch, menu, pan and task editing replay with private screenshots')
    replay.add_argument('--power-check', action='store_true',
                        help='exercise all menu confirmations in a non-executing paired rehearsal')
    parser.add_argument('--resident', action='store_true',
                        help='full offline desktop with the power menu, A candidate or paired rehearsal')
    replay.add_argument('--apps-check', action='store_true',
                        help='paired organiser and Events replay with fixed touches and private screenshots')
    parser.add_argument('--crash-review', type=Path, metavar='REQUEST',
                        help='paired base image only, count previous ramoops categories using prior request.json')
    parser.add_argument('--storage-survey', action='store_true',
                        help='test only, read fixed partition sizes and filesystem signatures')
    parser.add_argument('--boot-audit', action='store_true',
                        help='also check GPT redundancy, slot attributes and paired firmware equality, read only')
    parser.add_argument('--install-plan', type=Path, metavar='PRIVATE_PLAN',
                        help='build a separate, one-stage RAM tool for commission.py, no device access')
    parser.add_argument('--rescue-copy', action='store_true',
                        help='one-use paired readback of boot_a, system_b and their boot GPT metadata')
    parser.add_argument('--acoustic-check', action='store_true',
                        help='test-only, play a reference and use the top mic once for at most 3 s')
    parser.add_argument('--usb-network', action='store_true',
                        help='experimental paired CDC ECM with manual IPv4 DHCP, no modem or Wi-Fi')
    parser.add_argument('--modem-check', choices=hardware.MODEM_SECONDS,
                        help='no WLAN drivers. Preflight (120 s), power (300 s) or host-wlfw (300 or 1800 s)')
    parser.add_argument('--wifi-connection-check', action='store_true',
                        help='one paired manual WPA2/IPv4 check after a verified passive scan, no web reader')
    parser.add_argument('--wifi-scan-check', action='store_true',
                        help='one paired manual passive scan after a verified driver check, no association')
    parser.add_argument('--wlan-driver-check', action='store_true',
                        help='paired manual driver check with wlan0 down, no scan or station tools')
    parser.add_argument('--wifi', action='store_true',
                        help='offline development only, Wi-Fi held after a modem-related system crash')
    parser.add_argument('--session-seconds', type=int, default=120, help='bounded UI time, 120..1800')
    usb = parser.add_mutually_exclusive_group()
    usb.add_argument('--self-contained', type=int, metavar='UTC_SECONDS',
                     help='single offline boot image with Clock, no Calendar, USB or system partition')
    usb.add_argument('--standalone-a', type=int, metavar='UTC_SECONDS',
                     help='resident candidate for boot_a with a fixed read-only system_b payload')
    usb.add_argument('--standalone-b', type=int, metavar='UTC_SECONDS',
                     help='build a no-USB, read-only slot B candidate with this provisional UTC seed')
    parser.add_argument('--rehearse-rom', action='store_true',
                        help='rehearse the ROM payload through paired RAM, without storage access to system_b')
    usb.add_argument('--diagnostic-usb', type=checked_id, help='opt in to replay and one-way USB reports')
    usb.add_argument('--panel-usb', type=checked_id, help='interactive display status, no screenshots, paired payload delivery with --hardware')
    parser.add_argument('--panel-state', type=Path, metavar='KO',
                        help='include the pinned, read-only 6T DCS status module in a panel or standalone build')
    parser.add_argument('--ams641rw', type=Path, metavar='KO',
                        help='bind the pinned AMS641RW module with its matching DCS probe')
    parser.add_argument('--run-id', type=checked_id, help='reproduce one earlier build without booting it')
    parser.add_argument('--wait-on-usb', action='store_true',
                        help='allow up to 90 minutes of monitored charging before UI, diagnostics only')
    parser.add_argument('--kernel-power', action='store_true',
                        help='probe the stock SDM845 charger and ADC drivers during a low-battery wait')
    parser.add_argument('--charge-to', type=int, default=9,
                        help='wait for a reserve of 9..40 percent before the UI (monitored driver only)')
    parser.add_argument('--keyboard', action='store_true', help='include the original Maliit keyboard')
    parser.add_argument('--chinese', action='store_true',
                        help='use PR1.3 Simplified Chinese with English and Pinyin layouts')
    parser.add_argument('--shell-views', action='store_true',
                        help='also exercise the original task switcher and Events via pointer gestures')
    parser.add_argument('--app-cycle', action='store_true',
                        help='also test exit and cold relaunch via the top edge in a diagnostic')
    parser.add_argument('--system-ui', action='store_true',
                        help='include PR1.3 sysuid and require a fresh clock_image.py copy to boot')
    parser.add_argument('--organiser', action='store_true',
                        help='also include the original Clock and Calendar, requires --system-ui')
    parser.add_argument('--power-context', type=Path, metavar='SDK_SYSROOT',
                        help='publish live 6T battery readings using PR1.3 ContextKit')
    parser.add_argument('--touch-context', type=Path, metavar='SDK_SYSROOT',
                        help='also deliver single-contact touch events to the ARM Qt Home process')
    create(parser.parse_args())


if __name__ == '__main__':
    main()
