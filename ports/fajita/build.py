#!/usr/bin/env python3
"""Offline construction of a one-shot RAM boot experiment. No device access."""
import argparse
import gzip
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
import xserver
import xsession
import launcher
import office
import video
import accounts
import retail_ui
import message_bus
import sensors
import pulse_service
import startup_audio
import feedback
import resident
import desktop
import rom
from image import Tree, Entry, require, sha
import packages
import linux739
import probe_groups
from retail import Retail
from toolchain import build_tools, check_elf, SRC


def session_bus(sound, retail=False, *, extended=False):
    data = (SRC/'session.conf').read_bytes()
    if sound and not retail:
        anchor = b'    <allow own="org.harmattan.Fajita.Power"/>'
        require(data.count(anchor) == 1, 'unexpected D-Bus policy')
        data = data.replace(anchor, anchor + b'\n    <allow own="org.PulseAudio1"/>'
                                            b'\n    <allow own="org.pulseaudio.Server"/>')
    if retail:
        data = data.replace(b'    <allow own="org.harmattan.Fajita.Power"/>\n', b'')
        anchor = b'    <allow own="com.nokia.sysuid"/>'
        require(data.count(anchor) == 1, 'unexpected D-Bus policy')
        names = retail_ui.SERVICES + (desktop.SERVICES + tuple(xsession.ROUTES) if extended else ())
        data = data.replace(anchor, anchor + b''.join(
            f'\n    <allow own="{name}"/>'.encode() for name in names))
        for name in message_bus.SYSTEM_NAMES:
            data = data.replace(f'    <allow own="{name}"/>\n'.encode(), b'')
    return data


def context_provider(wifi, compositor=False):
    if compositor:
        # The desktop uses PR1.3 battery.context and com.nokia.SensorService.
        return None
    data = (SRC/'power.context').read_bytes()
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
    tree.file('etc/passwd', b'root:x:0:0:root:/:/bin/false\nuser:x:1000:1000:user:/home/user:/bin/sh\n' +
              (pulse_service.ACCOUNT if retail else b''))
    tree.file('etc/group', b'root:x:0:\nuser:x:1000:\n' + (pulse_service.GROUP if retail else b''))
    tree.file('etc/nsswitch.conf', b'passwd: files\ngroup: files\nhosts: files\n')
    tree.file('etc/hosts', b'127.0.0.1 localhost\n')
    tree.file('var/lib/dbus/machine-id', (sha(run_id.encode())[:32]+'\n').encode())
    fallback = b'<family>MHeiGB18030C-Medium</family>' if chinese else b''
    tree.file('etc/fonts/fonts.conf',
              b'<fontconfig><dir>/usr/share/fonts/nokia</dir><dir>/usr/share/fonts/dejavu</dir>'
              b'<cachedir>/tmp</cachedir><alias><family>sans-serif</family>'
              b'<prefer><family>Nokia Pure Text</family>'+fallback+
              b'</prefer></alias></fontconfig>\n')
    tree.file(message_bus.SESSION if retail else 'etc/bus.conf', session_bus(sound, retail, extended=retail))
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


def verify_mode(tree, rid, device, keyboard, panel=False, *, standalone=False, ui_check=False, companion_id=None):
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
        raise ValueError('retired unpaired replay')
    else:
        require((b'usb_gadget' in init) == bool(standalone and companion_id)
                and all(s not in init for s in (b'--automatic', b'/dev/ttyGS0', b'/functions/acm.usb0'))
                and b'--interactive' in init, 'unexpected USB or automation')
        require(b'REPLAY' not in bridge and b'/tmp/screen' not in bridge and
                'bin/notes-read' not in tree.rows, 'unexpected diagnostic payload')


def mode_init_flags(release, compositor, data_check, storage=None):
    """Select init compile flags for the chosen kernel and MyDocs mode."""
    require(not (data_check and storage), 'use one MyDocs survey or pairing mode')
    flags = []
    if data_check:
        flags.append('-DMYDOCS_CHECK=1')
    if release == linux739.RELEASE and compositor:
        flags.append('-DFAJITA_FB_ACTIVATE=1')
    if storage:
        flags.extend(('-DMYDOCS_PIN="' + storage['pin'] + '"',
                      '-DMYDOCS_CREATE=' + str(int(storage['create']))))
    return flags


def create(args):
    os.umask(0o077)
    lock = json.loads((SRC/'inputs.json').read_text())
    release = linux739.configure(args, lock)
    ram_kernel = getattr(args, 'linux_739', None) if release == linux739.RELEASE else None
    if args.wifi and lock['vmlinuz'] == hardware.CRASHDUMP_KERNEL:
        require(all(getattr(args, target, None) is None for target in
                    ('standalone_a', 'standalone_b', 'self_contained')), hardware.RADIO_HOLD)
        print(hardware.RADIO_HOLD, 'Building only for offline analysis.', flush=True)
    gles = getattr(args, 'mcompositor', None)
    if gles:
        args.keyboard = args.system_ui = args.organiser = True
    require(not any(getattr(args, name, None) is not None for name in
                    ('standalone_b', 'self_contained', 'diagnostic_usb')), 'retired desktop target')
    parallel_xz = getattr(args, 'parallel_xz', False)
    if parallel_xz:
        require(args.organiser or args.chinese,
                '--parallel-xz requires --organiser or --chinese')
    review = getattr(args, 'crash_review', None)
    if review is not None:
        require(args.panel_usb and args.ams641rw and args.system_ui and not args.hardware and
                not args.wifi,
                'crash review needs a private radio-free panel image without a hardware pack')
        previous = json.loads(review.read_bytes())['host_utc']
        require(type(previous) is int and 1325376000 <= previous <= 2147480000,
                'bad prior session timestamp')
    modem_check = getattr(args, 'modem_check', None)
    scan_only = getattr(args, 'wifi_scan_check', False)
    driver_only = getattr(args, 'wlan_driver_check', False)
    connection_only = getattr(args, 'wifi_connection_check', False)
    wireless = args.wifi or scan_only or driver_only or connection_only
    retail_mode = bool(gles)
    require(not getattr(args, 'retail_ui', False) or gles, 'the desktop requires --mcompositor PREFIX')
    threads = getattr(args, 'threads', False)
    performance = getattr(args, 'performance', False) or threads
    require(not performance or retail_mode, '--performance requires the paired offline --mcompositor desktop')
    desktop_check = getattr(args, 'desktop_check', False)
    apps_check = getattr(args, 'apps_check', False)
    motion_check = getattr(args, 'motion_check', False)
    power_check = getattr(args, 'power_check', False)
    resident_mode = getattr(args, 'resident', False)
    startup_sound = getattr(args, 'startup_sound', False)
    require(not startup_sound or (retail_mode and not resident_mode),
            '--startup-sound is for the RAM desktop only')
    mute_startup = retail_mode and not (resident_mode or startup_sound)
    boot_a = getattr(args, 'standalone_a', None)
    ui_check = getattr(args, 'ui_check', False) or desktop_check or apps_check or power_check or motion_check
    probe = getattr(args, 'probe', None)
    manual_feedback = getattr(args, 'feedback_test', False)
    trials = getattr(args, 'hot_time', None)
    live = getattr(args, 'live_session', None)
    companion = getattr(args, 'companion', False)
    pair = getattr(args, 'companion_pair', None)
    require((pair is not None) == (companion and boot_a is not None),
            'standalone --companion requires --companion-pair REHEARSAL')
    require(not companion or (retail_mode and args.chinese and (args.panel_usb or pair) and not
            (ui_check or probe or live or performance or args.storage_survey or
             manual_feedback or wireless or modem_check or args.usb_network or args.acoustic_check)),
            '--companion needs a separate paired Chinese offline desktop')
    retina = getattr(args, 'retina', False)
    require(not retina or (args.panel_usb and retail_mode and args.chinese and not
            (wireless or resident_mode or performance or ui_check or args.storage_survey or manual_feedback or live) and
            probe in (None, 'raster')), '--retina needs the paired Chinese offline desktop or --probe raster')
    display_modules = getattr(args, 'hot_display', None)
    modules = getattr(args, 'hot_kernel', None)
    if display_modules is not None:
        require(modules is None, 'use one pair of modules per boot')
        modules = display_modules
    if modules is not None:
        require(probe == 'launch' and args.panel_usb and not trials,
                'use trial modules only with the isolated launch probe')
    panel_driver = 'split' if getattr(args, 'panel_driver', False) else False
    cycle = getattr(args, 'panel_cycle', False)
    require(not cycle or panel_driver and probe == 'launch', 'panel cycle requires the development launch replay')
    import transport_dev
    transport = getattr(args, 'transport_owner', None)
    require((live in transport_dev.MODULES) == bool(transport), 'choose the matching transport owner')
    desk = live == 'desk'
    require(not desk or (retail_mode and args.chinese and not (ui_check or probe or performance) and
                         150 <= args.session_seconds <= 1800), 'use a dedicated interactive driver desktop')
    if panel_driver:
        require(args.panel_usb and (desk or motion_check or probe == 'launch') and not
                (modules or trials or resident_mode), 'use the dedicated offline panel replay')
    restart = getattr(args, 'driver_cycle', False)
    require(not restart or live == 'driver', 'use driver cycles with the live driver only')
    if desk or live == 'driver' or (live and panel_driver):
        require((desk or live == 'driver') and panel_driver and not cycle, 'use a separate driver session')
    if live is not None:
        import live_session
        require(live in live_session.MODES and (desk or probe == 'launch') and args.panel_usb and
                modules is None and trials is None, 'live sessions require a separate paired launch probe')
    if trials is not None:
        require(probe == 'launch' and 1 <= len(trials) <= 3,
                'use one to three clock trials with --probe launch')
    if manual_feedback:
        require(retail_mode and args.panel_usb and args.chinese and not
                (ui_check or probe or performance or resident_mode or live or args.storage_survey),
                'use a separate paired offline desktop for manual feedback')
    if probe is not None:
        require(probe in retail_ui.PROBES and not (ui_check or performance or resident_mode),
                'use one isolated offline probe')
        require(probe not in probe_groups.GROUPS or ram_kernel,
                'grouped diagnostics require the 7.3.9 kernel')
        ui_check = True
    comparison = getattr(args, 'compare_gles', None)
    if comparison:
        require(ram_kernel and probe == 'appgl' and args.chinese and args.panel_usb and
                getattr(args, 'replay_739', None) == 'appgl',
                '--compare-gles needs the 7.3.9 kernel and --replay-739 appgl')
    # The resident power replay must load the candidate's exact system
    # package, including the original feedback theme files.
    desktop_feedback = retail_mode and not ((ui_check and not power_check) or
                                             performance or live or args.storage_survey)
    haptics = desktop_feedback or probe == 'feedback'
    require(not motion_check or (gles and not performance),
            'use the uninstrumented original compositor for motion timing')
    require(gles or wireless or modem_check or args.storage_survey or args.acoustic_check or
            args.usb_network or review or getattr(args, 'install_plan', None),
            'the desktop requires --mcompositor PREFIX, including standalone and rehearsal images')
    require(not resident_mode or (retail_mode and not performance
            and ((boot_a is not None and not args.panel_usb and not args.rehearse_rom)
                 or (boot_a is None and args.panel_usb and args.rehearse_rom))
            and (not ui_check or power_check)), 'resident mode needs a dedicated A candidate or paired rehearsal')
    require(boot_a is None or resident_mode, '--standalone-a requires --resident')
    require(not power_check or (resident_mode and args.rehearse_rom), 'power check requires a resident rehearsal')
    require(not ui_check or retail_mode and args.chinese and args.session_seconds == retail_ui.CHECK_SECONDS,
            f'UI replays require --mcompositor PREFIX --chinese and {retail_ui.CHECK_SECONDS} seconds')
    if retail_mode:
        require(args.hardware and (args.panel_usb or resident_mode) and args.ams641rw and args.organiser and
                args.keyboard and args.system_ui and not wireless and not modem_check and
                not args.acoustic_check and not args.usb_network and
                (not args.rehearse_rom or resident_mode),
                'retail UI needs its own paired offline hardware build with Calendar and keyboard')
    if connection_only:
        require(args.hardware and args.panel_usb and args.ams641rw and args.system_ui and
                not args.wifi and not modem_check and not scan_only and not driver_only and
                not args.usb_network and not args.storage_survey and not args.acoustic_check and
                not args.rehearse_rom and
                args.session_seconds == hardware.CONNECTION_SECONDS,
                'one manual hotspot connection needs its own 600 second paired panel build')
    if driver_only:
        require(args.hardware and args.panel_usb and args.ams641rw and args.system_ui and
                not args.wifi and not modem_check and not scan_only and not args.usb_network and
                not args.storage_survey and not args.acoustic_check and not args.rehearse_rom and
                args.session_seconds == hardware.DRIVER_SECONDS,
                'manual WLAN driver check needs its own 300 second paired panel build')
    if scan_only:
        require(args.hardware and args.panel_usb and args.ams641rw and args.system_ui and
                not args.wifi and not modem_check and
                not args.usb_network and not args.storage_survey and not args.acoustic_check and
                not args.rehearse_rom and
                args.session_seconds == hardware.SCAN_SECONDS,
                'passive scan needs its own 300 second paired panel build')
    if modem_check:
        require(args.hardware and args.panel_usb and not args.wifi and not args.usb_network and
                not args.storage_survey and not args.acoustic_check and not args.rehearse_rom and
                hardware.modem_duration(modem_check, args.session_seconds),
                'modem check needs its own paired panel build and fixed duration')
    if args.usb_network:
        require(args.hardware and args.panel_usb and not args.wifi and not args.rehearse_rom and
                not args.storage_survey and not args.acoustic_check,
                'USB networking needs a dedicated radio-free panel build without tests or ROM mode')
    require(args.panel_usb or boot_a is not None, 'missing panel pairing or resident target')
    require(not args.rehearse_rom or resident_mode, 'only the resident desktop uses a rehearsal')
    cache = None
    cache_dir = getattr(args, 'build_cache', None)
    if cache_dir is not None:
        import build_cache
        require(parallel_xz and args.panel_usb and retail_mode and not resident_mode and
                not args.rehearse_rom and not wireless and not modem_check and
                not cache_dir.resolve().is_relative_to(args.out.resolve()) and
                not args.out.resolve().is_relative_to(cache_dir.resolve()),
                'build cache requires a separate directory and a paired offline --parallel-xz desktop')
        cache = build_cache.Cache(cache_dir)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    rid = args.run_id or 'HT6'+secrets.token_hex(5).upper()
    seed = boot_a
    standalone = seed is not None
    panel = bool(args.panel_usb) or standalone
    device = args.panel_usb
    require(rid != device, 'report and device IDs must be separate')
    flags = ['-DRUN_ID="'+rid+'"']
    if gles:
        flags.extend(['-DWITH_MCOMPOSITOR=1', f'-DSENSOR_START_SECONDS={sensors.START_SECONDS}'])
    if retail_mode:
        flags.append('-DWITH_RETAIL_UI=1')
    if resident_mode:
        flags.append('-DWITH_RESIDENT=1')
    if mute_startup:
        flags.append('-DMUTE_STARTUP=1')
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
    trace = ui_check and gles and not (performance or resident_mode)
    if trials:
        flags.append('-DHOT_TIME=1')
    if live:
        flags.append('-DLIVE_SESSION=1')
        if live == 'speaker':
            flags.append('-DLIVE_AMP_STATUS=1')
        if live in transport_dev.MODULES:
            module = transport_dev.MODULES[live].replace('-', '_')
            flags += ['-DLIVE_TRANSPORT=1', f'-DTRANSPORT_MODULE="/sys/module/{module}"',
                      f'-DTRANSPORT_KIND={live_session.kind(live)}']
        if desk:
            flags.append('-DDRIVER_DESK=1')
        if desk or live == 'driver':
            flags.append('-DLIVE_DRIVER=1')
            if restart:
                flags.append('-DDRIVER_CYCLE=1')
        if live != 'link':
            flags.append('-DLIVE_MODULES=1')
    if panel_driver:
        flags.append('-DPANEL_DRIVER=1')
        if cycle:
            flags.append('-DPANEL_CYCLE=1')
    if trace:
        flags.append('-DUI_TRACE=1')
    if haptics:
        flags.append('-DWITH_FEEDBACK=1')
    if manual_feedback:
        flags.append('-DFEEDBACK_TEST=1')
    if retina:
        flags.append('-DWITH_RETINA=1')
    if probe:
        flags.extend(probe_groups.defines(probe))
    if getattr(args, 'ui_check', False) or probe == 'wallpaper':
        flags.append('-DSETTINGS_CHECK=1')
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
    rom_source = 'partition' if standalone else 'usb' if args.rehearse_rom else None
    bank = getattr(args, 'system_bank', 0)
    if bank:
        require(standalone and resident_mode and bank == 1, 'second system bank requires a resident A candidate')
        flags.append('-DSECOND_SYSTEM_BANK=1')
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
        if retail_mode:
            require(getattr(args, 'boot_audit', False) and
                    not (ui_check or live or performance or resident_mode or getattr(args, 'rescue_copy', False)),
                    'use a dedicated interactive desktop for a read-only boot audit')
        require(args.hardware and not args.wifi and not args.acoustic_check and args.session_seconds == 120,
                'storage survey requires a separate 120 second radio-free hardware build')
        flags.append('-DWITH_STORAGE_SURVEY=1')
    if getattr(args, 'boot_audit', False):
        require(args.storage_survey and args.panel_usb and not wireless and not modem_check,
                'boot audit needs a dedicated paired storage survey')
        flags.append('-DWITH_BOOT_AUDIT=1')
    rescue = getattr(args, 'rescue_copy', False)
    data_check = getattr(args, 'userdata_check', False)
    require(not data_check or (retail_mode and getattr(args, 'boot_audit', False) and not rescue and not ui_check),
            '--userdata-check needs its own read-only boot audit')
    data_source = getattr(args, 'mydocs_from', None)
    require(not data_source or (standalone and resident_mode and companion and pair and not wireless),
            '--mydocs-from requires a paired standalone A companion')
    install_path = getattr(args, 'install_plan', None)
    install = None
    if install_path:
        import commission
        require(args.panel_usb and args.hardware and args.ams641rw and args.system_ui and
                not (rescue or args.storage_survey or args.acoustic_check or wireless or modem_check
                     or args.usb_network or retail_mode or rom_source or review or ui_check)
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
        flags += ['-DPANEL_REPORT=1', '-DDEVICE_ID="'+device+'"']
    if args.keyboard:
        flags.append('-DWITH_IME=1')
    if args.chinese:
        require(args.keyboard, 'Chinese input requires --keyboard')
        flags.append('-DWITH_CHINESE=1')
    if args.system_ui:
        flags.append('-DSYSTEM_UI=1')
    if args.organiser:
        require(args.system_ui, 'Clock and Calendar need a current time sample and System UI')
        flags.append('-DWITH_ORGANISER=1')
    if args.power_context:
        require(args.system_ui, 'ContextKit power readings require System UI')
        flags.append('-DPOWER_CONTEXT=1')
    if args.touch_context:
        require(args.keyboard, 'the input context requires Maliit')
        if not retail_mode:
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
    role = 'standalone' if standalone else 'panel'
    if ui_check:
        role = 'ui-check'
    print('Building', role, rid, flush=True)
    tree = Tree()
    companion_id = None
    if companion:
        import companion_link
        key = None
        if pair:
            companion_id, key = companion_link.rehearsal_pair(
                pair, args.session_seconds, release=release, lock=lock)
            flags.append('-DDEVICE_ID="'+companion_id+'"')
        companion_digest = companion_link.stage(tree, out, key)
        flags.append('-DWITH_COMPANION=1')
    trial_plan = None
    if ram_kernel:
        flags.append('-DFAJITA_LINUX_739=1')
    storage = None
    if data_source:
        storage = resident.mydocs_evidence(*data_source, companion_id,
                                           release=release, lock=lock)
    init_flags = mode_init_flags(release, bool(gles), data_check, storage)
    if modules is not None:
        import hot_modules
        kind = 'display' if display_modules is not None else 'kernel'
        trial_plan, init_flags = hot_modules.stage(tree, lock, kind, modules)
    if live:
        live_plan = live_session.stage(tree, out, live)
        init_flags = [f'-DLIVE_MODE="{live}"']
        if live == 'display':
            init_flags.append('-DLIVE_DISPLAY=1')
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
        kernel_path = ram_kernel/'kernel.tar' if ram_kernel else args.packages/'kernel.apk'
        kernel, dtb = packages.prepare(args.packages, lock['packages'], scratch, tree,
                                       resident_mode, desktop=retail_mode, kernel=kernel_path)
        if args.panel_state:
            tree.file('fajita_panel_state.ko', args.panel_state.read_bytes(), 0o600)
        if args.ams641rw:
            import ams641rw
            dtb = ams641rw.bind(dtb, lock)
            if args.acoustic_check:
                dtb = packages.mic_clock(dtb, lock)
            tree.file('fajita_ams641rw.ko', args.ams641rw.read_bytes(), 0o600)
        if args.hardware:
            hardware.prepare(tree, args.hardware, kernel_path, lock, scratch, wireless,
                             desktop=retail_mode, usb_network=args.usb_network, modem_check=modem_check,
                             scan_only=scan_only or driver_only, connection_only=connection_only)
        retail = Retail(args.rootfs, lock['retail_rootfs'])
        retail.programs(args.keyboard, args.system_ui, args.organiser)
        retail.resources(args.keyboard, args.system_ui, args.organiser,
                         calendar_override=retail_mode)
        if args.chinese:
            retail.chinese()
        if args.power_context:
            retail.power_context()
            provider = context_provider(args.wifi, bool(gles))
            if provider is not None:
                tree.file('usr/share/contextkit/providers/fajita.context', provider)
        if args.hardware:
            if retail_mode:
                startup_audio.install(tree, retail, args.hardware)
            else:
                retail.include('/usr/share/sounds/ring-tones/Chat alert.wav', 'etc/chime.wav')
            retail.include('/usr/lib/libpulse-simple.so.0', 'lib/libpulse-simple.so.0', True)
            for index, tone in enumerate(hardware.TONES, 1):
                retail.include('/usr/share/sounds/ring-tones/'+tone, f'etc/tone{index}.mp3')
            retail.include('/usr/share/themes/blanco/meegotouch/icons/icon-l-settings.png')
            if not retail_mode:
                tree.file('usr/share/applications/fajita-settings.desktop', hardware.launcher(args.chinese))
        if retail_mode:
            sensors.select(retail, tree, args.ams641rw, lock['hardware'])
            message_bus.select(retail)
            xsession.select(retail)
            checks = probe_groups.members(probe)
            if 'office' in checks:
                for name, data in office.samples().items():
                    tree.file(name, data)
            if 'video' in checks:
                for name, data in video.samples().items():
                    tree.file(name, data)
            if 'feeds' in checks:
                retail.include('/'+xsession.FEED_UTILITY, executable=True)
            pulse_service.select(retail)
            if haptics:
                feedback.select(retail, tree, args.ams641rw, lock['hardware'])
            retail_ui.select(retail, args.chinese)
            desktop.select(retail, args.chinese)
        else:
            retail.include('/usr/share/dbus-1/services/gconf.service')
        if gles:
            xserver.install(tree, retail, args.xorg_inputs or args.packages/'xorg',
                            args.packages, args.touch_context, scratch)
            compositor.select(retail)
            launcher.select(retail)
            tree.file('var/run/applauncherd.lock', b'', 0o600)
            tree.directory('var/run/single-instance-locks', 0o700)
            compositor.install(tree, gles, scratch)
        if args.wifi or args.usb_network:
            retail.include('/lib/libnss_dns.so.2', 'lib/libnss_dns.so.2', True)
        retail.install(tree, late=retail_ui.DESKTOP_FILES if retail_mode else ())
        if retail_mode:
            sensors.install(tree)
            message_bus.install(tree, haptics=haptics)
            pulse_service.install(tree)
            if haptics:
                feedback.install(tree)
            retail_ui.sysuid.install(tree)
            retail_ui.device_mode.install(tree)
            desktop.install(tree, music=apps_check)
            if resident_mode:
                resident.install(tree, args.chinese)
        if comparison:
            init_flags = (*init_flags, '-DGLES_COMPARE=1')
        build_tools(tree, scratch, flags, args.power_context, args.touch_context,
                    cache=cache, init_flags=init_flags)
        if comparison:
            import appgles
            reference = appgles.stage_reference(tree, comparison, args.rootfs)
        if trials:
            import hot_time
            plan = hot_time.stage(trials, tree, out)
        symbols = check_elf(tree)
        if trials:
            for i in range(1, len(plan)+1):
                del tree.rows[f'usr/lib/trial-{i}.so']
        lock = transport_dev.with_driver(lock, live, tree, transport)
        kernel_image = gzip.decompress(kernel)
        board_check = dict(
            release=linux739.RELEASE if ram_kernel else linux739.DEFAULT,
            dtb=dtb, image=kernel_image, ams=bool(args.ams641rw),
            panel_state=bool(args.panel_state), haptics=bool(haptics),
            kernel_power=False)
        if args.hardware:
            resources = hardware.desktop_resources(tree, retail.origins) if retail_mode else None
            extra = hardware.pack(tree, out, wireless, args.session_seconds,
                                  rom_source=rom_source, seed=seed, usb_network=args.usb_network,
                                  modem_check=modem_check, scan_only=scan_only, driver_only=driver_only,
                                  connection_only=connection_only, retail=retail_mode, resident=resident_mode,
                                  mcompositor=bool(gles), cache=cache, resources=resources)
            if mute_startup:
                extra['startup_muted'] = True
            if bank:
                extra['rom']['bank'] = bank
            if args.acoustic_check:
                extra['acoustic_check'] = True
            if args.storage_survey:
                extra['storage_survey'] = True
                if getattr(args, 'boot_audit', False):
                    extra['boot_audit'] = True
                if data_check:
                    extra['userdata_check'] = True
            hardware.verify(tree, out, extra, lock['hardware'], standalone=standalone,
                            resources=resources, sources=retail.origins,
                            board_check=board_check)
        else:
            import board
            board.verify(tree=tree, records=(), info=None, **board_check)
        packages.verify_payload(tree, lock, kernel, dtb, False, bool(args.panel_state),
                                bool(args.ams641rw), bool(args.hardware), args.acoustic_check,
                                resident=resident_mode, desktop=retail_mode, trials=trial_plan,
                                live_display=live == 'display', panel_driver=panel_driver,
                                haptics=haptics)
        verify_mode(tree, rid, device, args.keyboard, panel, standalone=standalone, ui_check=ui_check,
                    companion_id=companion_id)
        require(not any('qemu' in path.lower() for path in tree.rows), 'unexpected emulator file')
        codec = 'xz' if args.organiser or args.chinese else 'gzip'
        data = image.build(tree, kernel, dtb, codec, parallel_xz=parallel_xz, cache=cache,
                           kernel_image=kernel_image)
        if cache:
            print('Build cache', json.dumps(cache.stats, sort_keys=True), flush=True)
        require(len(data) <= image.LIMIT, 'exceeds the RAM boot size limit')
        image.verify(data, kernel+dtb, tree)
    report = dict(run_id=rid, usb_id=device, mode=role, keyboard=args.keyboard, service_mapper=True,
                  composite=True, shell_views=False, app_cycle=False,
                  display_cycle=not bool(args.ams641rw), display_recovery=True,
                  ams641rw=bool(args.ams641rw),
                  display_recommit=not retail_mode,
                  panel_state=bool(args.panel_state),
                  system_ui=args.system_ui,
                  organiser=args.organiser, calendar_setup=args.organiser, chinese=args.chinese,
                  single_pointer=args.keyboard and not retail_mode, compression=codec, process_owners=True,
                  power_context=bool(args.power_context),
                  touch_context=bool(args.touch_context) and not retail_mode,
                  heartbeat=args.system_ui,
                  qt_im_switcher=args.keyboard,
                  wait_on_usb=False, kernel_power=False,
                  charge_to=9,
                  bytes=len(data), sha256=sha(data), kernel_sha256=sha(kernel), dtb_sha256=sha(dtb),
                  retail_sha256=lock['retail_rootfs'], sources=retail.origins, checked=symbols,
                  entries=tree.manifest())
    if args.hardware:
        report['hardware'] = extra
        report['frame_slots'] = 2
        if retail_mode:
            report['system_files'] = resources
            report['page_flip'] = True
            report['card_cache'] = True
            report['card_filter'] = True
            report['card_worker'] = True
    if install:
        report['maintenance'] = dict(plan=install, key=sha(key))
    if data_source:
        report['mydocs'] = storage
    if rescue:
        report['rescue_copy'] = sha(key)
    if parallel_xz:
        report['parallel_xz'] = True
    if trials:
        report['hot_time'] = plan
    if panel_driver:
        report['panel_driver'] = panel_driver
        if cycle:
            report['panel_cycle'] = True
    if live:
        report['live_session'] = live_plan
        if restart:
            report['driver_cycle'] = True
    if companion:
        report['companion'] = companion_digest
        report['companion_touch'] = True
        if companion_id:
            report['companion_id'] = companion_id
    if trial_plan:
        report['module_trials'] = trial_plan
    if trace:
        report['trace_version'] = 2 if ram_kernel else 1
    if manual_feedback:
        report['feedback_test'] = True
    elif desktop_feedback:
        report['feedback'] = True
    if retina:
        report['retina'] = True
    if probe:
        report['probe'] = probe
    if probe == 'appgl':
        if comparison:
            report['gles_reference'] = reference
        report['appgl_pixels'] = True
        report['appgl_images'] = True
        report['appgl_uniforms'] = True
        report['appgl_bindings'] = True
        report['appgl_protocol'] = True
        report['appgl_ownership'] = True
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
    report['kernel_release'] = release
    if release == linux739.RELEASE:
        if getattr(args, 'linux_739_source', None):
            report['kernel_source'] = args.linux_739_source
    linux739.check_mode(report, lock['linux739'])
    with (out/'boot.img').open('xb') as f:
        f.write(data)
    require(image.file_sha(out/'boot.img') == report['sha256'], 'output changed')
    (out/'manifest.json').write_text(json.dumps(report, indent=2, sort_keys=True)+'\n')
    print(role, rid, len(tree.rows), 'entries', len(data), 'bytes', report['sha256'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, required=True, help='original PR1.3 ext4')
    parser.add_argument('--packages', type=Path, required=True, help='directory matching inputs.json')
    parser.add_argument('--out', type=Path, required=True, help='new private directory')
    parser.add_argument('--build-cache', type=Path, metavar='DIR',
                        help='private incremental cache for paired offline --parallel-xz builds')
    parser.add_argument('--parallel-xz', action='store_true',
                        help='use the host xz command for a faster, slightly larger XZ image')
    parser.add_argument('--xorg-inputs', type=Path, metavar='DIR',
                        help='verified display driver sources and headers (default PACKAGES/xorg)')
    parser.add_argument('--linux-739', type=Path, metavar='DIR',
                        help='override the default 7.3.9 kernel bundle (default PACKAGES/linux-739 or HARMATTAN_LINUX_739)')
    parser.add_argument('--mcompositor', type=Path, metavar='PREFIX',
                        help='build the PR1.3 desktop using the verified Freedreno ES2 prefix (interactive haptics on by default)')
    parser.add_argument('--hardware', type=Path, metavar='CACHE',
                        help='build a digest-pinned RAM extension with Adreno and speaker support')
    parser.add_argument('--performance', action='store_true',
                        help='stream numeric CPU, display GPU, memory and battery samples on the offline desktop')
    parser.add_argument('--threads', action='store_true',
                        help='include process and thread CPU and scheduling counters (implies --performance)')
    replay = parser.add_mutually_exclusive_group()
    replay.add_argument('--replay-739', metavar='CASE', choices=retail_ui.REPLAY_739,
                        help='named Chinese offline 7.3.9 RAM replay with parallel XZ')
    parser.add_argument('--compare-gles', type=Path, metavar='APPGL_BUILD',
                        help='compare a second verified worker in a development-only 7.3.9 AppGL run')
    parser.add_argument('--hot-time', type=Path, action='append', metavar='TRIAL',
                        help='legacy 6.16.7 only: pin a RAM clock trial for the launch probe (up to three)')
    import live_session
    parser.add_argument('--transport-owner', type=Path, help='pinned development transport build')
    parser.add_argument('--driver-cycle', action='store_true',
                        help='reinitialize the panel after each driver activation')
    parser.add_argument('--panel-cycle', action='store_true', help='exercise all six callbacks before X starts')
    parser.add_argument('--panel-driver', action='store_true', help='use the pinned development panel owner')
    parser.add_argument('--live-session', choices=live_session.MODES,
                        help='one bounded USB session after the paired launch checks')
    parser.add_argument('--hot-kernel', type=Path, nargs=2, metavar='MODULE',
                        help='try both pinned kernel counters during --probe launch')
    parser.add_argument('--hot-display', type=Path, nargs=2, metavar='MODULE',
                        help='switch both pinned brightness implementations with the trial AMS641RW driver')
    replay.add_argument('--feedback-test', action='store_true',
                        help='require motor activity and collect aggregate samples in a one-use paired test')
    parser.add_argument('--retina', action='store_true',
                    help='use 2x Qt text rasterization on the paired offline desktop')
    replay.add_argument('--probe', choices=retail_ui.PROBES,
                        help='short paired diagnostic only, never a complete UI replay')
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
    parser.add_argument('--startup-sound', action='store_true',
                        help='play the original startup melody on the RAM desktop (muted by default)')
    replay.add_argument('--apps-check', action='store_true',
                        help='paired organiser and Events replay with fixed touches and private screenshots')
    parser.add_argument('--crash-review', type=Path, metavar='REQUEST',
                        help='paired base image only, count previous ramoops categories using prior request.json')
    parser.add_argument('--system-bank', type=int, choices=(0, 1), default=0,
                        help='select the fixed system_b location for a standalone A image')
    parser.add_argument('--storage-survey', action='store_true',
                        help='test only, read fixed partition sizes and filesystem signatures; '
                             '7.3.9 ordinary surveys need --mcompositor PREFIX --boot-audit')
    parser.add_argument('--boot-audit', action='store_true',
                        help='also check GPT redundancy, slot attributes and paired firmware equality, read only; '
                             'required for 7.3.9 surveys and rescue')
    parser.add_argument('--userdata-check', action='store_true',
                        help='separate paired boot audit with block-protected read-only F2FS check')
    parser.add_argument('--mydocs-from', type=Path, nargs=2, metavar=('SURVEY', 'CAPTURE'),
                        help='opt into persistent MyDocs on the exact F2FS volume verified by the paired survey')
    parser.add_argument('--install-plan', type=Path, metavar='PRIVATE_PLAN',
                        help='build a separate, one-stage RAM tool for commission.py, no device access')
    parser.add_argument('--rescue-copy', action='store_true',
                        help='one-use paired readback of boot_a, system_b and their boot GPT metadata; '
                             'the only no-desktop 7.3.9 survey')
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
    parser.add_argument('--session-seconds', type=int, help='bounded UI time, 120..1800')
    usb = parser.add_mutually_exclusive_group()
    usb.add_argument('--standalone-a', type=int, metavar='UTC_SECONDS',
                     help='resident candidate for boot_a with a fixed read-only system_b payload')
    parser.add_argument('--rehearse-rom', action='store_true',
                        help='rehearse the ROM payload through paired RAM, without storage access to system_b')
    usb.add_argument('--panel-usb', type=checked_id, help='interactive display status and paired payload delivery with --hardware')
    parser.add_argument('--companion', action='store_true', help='enable authenticated MyDocs, screen and touch channels')
    parser.add_argument('--companion-pair', type=Path, help='pin a standalone companion to its paired RAM rehearsal')
    parser.add_argument('--panel-state', type=Path, metavar='KO',
                        help='legacy 6.16.7 explicit pair: pinned 6T DCS status module; requires --ams641rw and no --linux-739')
    parser.add_argument('--ams641rw', type=Path, metavar='KO',
                        help='legacy 6.16.7 explicit pair: pinned AMS641RW module; requires --panel-state and no --linux-739')
    parser.add_argument('--run-id', type=checked_id, help='reproduce one earlier build without booting it')
    parser.add_argument('--keyboard', action='store_true', help='include the original Maliit keyboard')
    parser.add_argument('--chinese', action='store_true',
                        help='use PR1.3 Simplified Chinese with English and Pinyin layouts')
    parser.add_argument('--system-ui', action='store_true',
                        help='include PR1.3 sysuid and require a fresh clock_image.py copy to boot')
    parser.add_argument('--organiser', action='store_true',
                        help='also include the original Clock and Calendar, requires --system-ui')
    parser.add_argument('--power-context', type=Path, metavar='SDK_SYSROOT',
                        help='publish live 6T battery readings using PR1.3 ContextKit')
    parser.add_argument('--touch-context', type=Path, metavar='SDK_SYSROOT',
                        help='Harmattan SDK headers for the display driver and Qt clients')
    args = parser.parse_args(argv)
    try:
        linux739.resolve(args)
    except ValueError as error:
        parser.error(str(error))
    if args.replay_739:
        if args.kernel_release != linux739.RELEASE or \
                args.session_seconds not in (None, retail_ui.CHECK_SECONDS) or any((
                args.resident, args.rehearse_rom, args.retina, args.performance, args.threads,
                args.hot_time, args.live_session, args.storage_survey, args.boot_audit,
                args.userdata_check, args.rescue_copy, args.install_plan, args.companion,
                args.companion_pair, args.mydocs_from, args.system_bank, args.feedback_test,
                args.panel_driver, args.panel_cycle, args.driver_cycle)):
            parser.error('--replay-739 needs the default 7.3.9 kernel and the standard RAM replay settings')
        args.session_seconds = retail_ui.CHECK_SECONDS
        args.chinese = args.parallel_xz = True
        args.ui_check = args.replay_739 == 'settings'
        for field, value in retail_ui.REPLAY_739[args.replay_739].items():
            setattr(args, field, value)
    elif args.session_seconds is None:
        args.session_seconds = 120
    create(args)


if __name__ == '__main__':
    main()
