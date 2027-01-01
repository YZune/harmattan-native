#!/usr/bin/env python3
"""Offline construction of a one-shot RAM boot experiment. No device access."""
import argparse
from contextlib import ExitStack
import gzip
import json
import os
from pathlib import Path
import re
import secrets
import stat

import image
import acceptance
from shared import host_work
import hardware
import compositor
import xserver
import xsession
import launcher
import angrybirds
import office
import video
import retail_ui
import message_bus
import connectivity
import sensors
import pulse_service
import startup_audio
import terminal_app
import feedback
import resident
import desktop
import rom
from image import Tree, Entry, require, sha
import packages
import linux739
import wcn739
import wcn_station
import wcn_settings
import probe_groups
from core.pr13.retail import Retail
from toolchain import build_tools, check_elf, SRC


def session_bus(sound, retail=False, *, extended=False, settings=False, phone=False, cell=False,
                game=True, terminal=True, setup=None, local_actions=False):
    require(not local_actions or (retail and extended and cell and setup == 'configured' and phone == settings),
            'local actions require a configured desktop')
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
        if extended and game:
            names += (angrybirds.BUS_NAME,)
        if extended and terminal:
            names += (terminal_app.BUS_NAME,)
        if cell:
            names += ('com.nokia.celluid', 'com.nokia.devicelockd')
        if setup:
            from core.pr13.first_use import SESSION_NAMES
            require(extended and cell and (not (phone or settings) or (phone and settings and setup == 'configured')), 'unexpected first-use bus')
            names += SESSION_NAMES
        if phone:
            names += message_bus.PHONE_NAMES
            if settings:
                names += message_bus.SMS_NAMES
        elif local_actions:
            names += message_bus.LOCAL_NAMES
        if settings:
            names += ('com.nokia.conndlgs.launch', 'com.nokia.internetsettings')
        data = data.replace(anchor, anchor + b''.join(
            f'\n    <allow own="{name}"/>'.encode() for name in dict.fromkeys(names)))
        for name in message_bus.SYSTEM_NAMES:
            data = data.replace(f'    <allow own="{name}"/>\n'.encode(), b'')
    return message_bus.local_policy(data) if local_actions and not phone else data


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


def layout(tree, run_id, chinese=False, sound=False, retail=False, *, web=False, settings=False,
           phone=False, cell=False, setup=None, local_actions=False, overlay=False):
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
    tree.file('etc/nsswitch.conf', b'passwd: files\ngroup: files\nhosts: files'+(b' dns' if web else b'')+b'\n')
    tree.file('etc/hosts', b'127.0.0.1 localhost\n')
    tree.file('var/lib/dbus/machine-id', (sha(run_id.encode())[:32]+'\n').encode())
    fallback = b'<family>MHeiGB18030C-Medium</family>' if chinese else b''
    tree.file('etc/fonts/fonts.conf',
              b'<fontconfig><dir>/usr/share/fonts/nokia</dir><dir>/usr/share/fonts/dejavu</dir>'
              + (terminal_app.FONT_RULE if retail else b'') +
              b'<cachedir>/tmp</cachedir><alias><family>sans-serif</family>'
              b'<prefer><family>Nokia Pure Text</family>'+fallback+
              b'</prefer></alias></fontconfig>\n')
    tree.file(message_bus.SESSION if retail else 'etc/bus.conf',
              session_bus(sound, retail, extended=retail, settings=settings, phone=phone, cell=cell,
                          setup=setup, local_actions=local_actions, game=not overlay, terminal=not overlay))
    tree.link('bin/sh', '/bin/busybox')
    if not overlay:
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


def verify_mode(tree, rid, device, keyboard, panel=False, *, standalone=False, ui_check=False, companion_id=None, web=False, settings_check=False, overlay=False):
    init = tree.resolve('init')
    bridge = tree.resolve('bin/xbridge')
    require(rid.encode() in init, 'run ID mismatch')
    mobile = b'WCN739 stage=mobile\n' in init
    mobile_check = mobile and b'MOBILE_DESK ready=1\n' not in init
    require((b'/run/mobile-frames/' in init) == (b'/run/mobile-frames/' in bridge) == mobile_check and
            (not mobile or panel and not (web or ui_check or standalone) and 'bin/mobile' in tree.rows),
            'unexpected mobile capture')
    require((b'/run/wcn-frames/' in init) == (b'/run/wcn-frames/' in bridge) == web and
            (not web or (panel and not standalone and not ui_check and b'WCN_WEB ready=1' in init
                         and b'WCN739 stage=station' in init and 'bin/wcn-web' in tree.rows)),
            'unexpected browser capture')
    require((b'/run/wcn-ui/' in init) == (b'/run/wcn-ui/' in bridge) == settings_check and
            (not settings_check or (panel and not (standalone or web or ui_check)
             and b'WCN_UI ready=1' in init and b'WCN_DESK ready=1' in init)), 'unexpected WLAN UI capture')
    require(('usr/bin/meego-im-uiserver' in tree.rows) == (keyboard and not overlay) and
            (not overlay or keyboard), 'IME mode mismatch')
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
                b'/tmp/screen' not in init and (b'---PNG ' in init) == (web or settings_check or mobile_check) and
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
    """Select init compile flags for the 7.3.9 kernel and MyDocs mode."""
    require(release == linux739.RELEASE, 'mode flags require the 7.3.9 kernel')
    require(not (data_check and storage), 'use one MyDocs survey or pairing mode')
    flags = []
    if data_check:
        flags.append('-DMYDOCS_CHECK=1')
    if compositor:
        flags.append('-DFAJITA_FB_ACTIVATE=1')
    if storage:
        flags.extend(('-DMYDOCS_PIN="' + storage['pin'] + '"',
                      '-DMYDOCS_CREATE=' + str(int(storage['create']))))
    return flags


def create(args):
    os.umask(0o077)
    with ExitStack() as stack:
        result = assemble(args, stack)
    print(*result)


def use_bilinear(args):
    """Select after expanding a named replay. Keep the dedicated 2x paths intact."""
    requested = getattr(args, 'bilinear', None)
    desktop = bool(getattr(args, 'mcompositor', None))
    require(desktop or requested is None, '--bilinear and --nearest need a desktop')
    doubled = getattr(args, 'retina', False) or getattr(args, 'probe', None) == 'density'
    require(not (requested and doubled), '--bilinear needs a 1x desktop')
    return desktop and not doubled and requested is not False


def assemble(args, stack):
    lock = json.loads((SRC/'inputs.json').read_text())
    release = linux739.configure(args, lock)
    bundle = args.linux_739
    wcn = getattr(args, 'wcn_739', None)
    web = getattr(args, 'wcn_web', False)
    interactive = getattr(args, 'wcn_interactive', False)
    settings_check = getattr(args, 'wcn_settings_check', False)
    require(not settings_check or (interactive and args.chinese and args.session_seconds >= wcn739.SETTINGS_MIN),
            f'--wcn-settings-check needs the Chinese WLAN desktop and at least {wcn739.SETTINGS_MIN} seconds')
    network = interactive or web
    gles = getattr(args, 'mcompositor', None)
    if gles:
        args.keyboard = args.system_ui = args.organiser = True
    parallel_xz = getattr(args, 'parallel_xz', False)
    if parallel_xz:
        require(args.organiser or args.chinese,
                '--parallel-xz requires --organiser or --chinese')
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
    companion = getattr(args, 'companion', False)
    pair = getattr(args, 'companion_pair', None)
    require((pair is not None) == (companion and boot_a is not None),
            'standalone --companion requires --companion-pair REHEARSAL')
    require(not companion or (retail_mode and args.chinese and
            (args.panel_usb or pair is not None) and not
            (ui_check or probe or performance or args.storage_survey or manual_feedback)),
            '--companion needs a separate paired Chinese offline desktop')
    retina = getattr(args, 'retina', False)
    bilinear = use_bilinear(args)
    require(not retina or (args.panel_usb and retail_mode and args.chinese and not
            (resident_mode or performance or ui_check or args.storage_survey or manual_feedback) and
            probe in (None, 'raster')), '--retina needs the paired Chinese offline desktop or --probe raster')
    if manual_feedback:
        require(retail_mode and args.panel_usb and args.chinese and not
                (ui_check or probe or performance or resident_mode or args.storage_survey),
                'use a separate paired offline desktop for manual feedback')
    boot_jobs = getattr(args, 'pr13_upstart', False)
    bt_modules = getattr(args, 'pr13_networks', None)
    bluetooth = getattr(args, 'pr13_bluetooth', False)
    setup = getattr(args, 'pr13_setup', None)
    # The system owns the retail job graph. The outer loader owns ROM,
    # the paired transport, power actions and the optional session deadline.
    layer = getattr(args, 'pr13_layer', None)
    overlay = getattr(args, 'pr13_overlay', False)
    overlay_module = getattr(args, 'overlay_module', None)
    require(not getattr(args, 'pr13_media', False) or layer, '--pr13-media requires --pr13-layer')
    case = retail_ui.replay_case(vars(args), arguments=True)
    core_replay = (not (power_check or performance or resident_mode) and (ui_check or probe is not None)
                   and case in retail_ui.CONFIGURED_REPLAYS and (overlay or not layer))
    require(not core_replay or not wcn, 'core replays require the offline desktop')
    system_desktop = linux739.ram_desktop(args) or resident_mode or core_replay
    offline = system_desktop and not wcn
    daily = wcn == 'daily'
    # The merged guest already has every original action and activation file.
    packed_actions = (offline or daily) and not overlay
    wireless = (system_desktop and interactive) or daily
    boot_jobs = boot_jobs or offline or wireless
    if offline or daily:
        require(setup in (None, 'configured'), 'The desktop uses the configured PR1.3 session')
        setup = 'configured'
        bluetooth = bluetooth or daily
        bt_modules = bt_modules or Path(os.environ.get('HARMATTAN_BT_739') or Path(bundle).parent/'bluetooth')
    elif wireless:
        require(not (setup or bt_modules or bluetooth), 'The station diagnostic owns the radio services')
    require(not setup or (bt_modules and (wcn == 'online' or ((offline or daily or probe == 'feedback') and setup == 'configured'))),
            '--pr13-setup needs a network panel or configured feedback replay')
    require(not bt_modules or boot_jobs, '--pr13-networks requires --pr13-upstart')
    require(not bluetooth or (bt_modules and wcn in ('online', 'daily')),
            'Bluetooth requires the paired daily desktop or --pr13-networks and --wcn-739 online')
    graphics_recovery = getattr(args, 'pr13_graphics_recovery', False)
    policy_recovery = getattr(args, 'pr13_policy_recovery', False)
    require(not (graphics_recovery or policy_recovery) or
            (boot_jobs and probe == 'keyboard' and not (graphics_recovery and policy_recovery)),
            'choose one recovery diagnostic with the isolated Upstart keyboard replay')
    if boot_jobs:
        import upstart
        replay = getattr(args, 'offline', False) and not wcn and probe in ('history', 'media', 'keyboard', 'feedback')
        modem = wcn == 'online' and not args.offline and not probe and args.chinese and args.session_seconds == 300
        require(retail_mode and (args.panel_usb or resident_mode) and
                (replay or modem or offline or wireless) and
                not any((args.storage_survey, performance, manual_feedback, retina,
                         companion and not resident_mode, ui_check and not (power_check or core_replay),
                         getattr(args, 'camera', None), getattr(args, 'install_plan', None))),
                '--pr13-upstart requires a desktop, offline replay or dedicated 300 s online panel')
    if layer or overlay:
        import pr13_layer
        media = (getattr(args, 'pr13_media', False) or probe == 'media') and not overlay
        if not overlay:
            require(media and args.offline and retail_mode and args.panel_usb and not any((
                resident_mode, args.storage_survey, companion, performance, manual_feedback, ui_check, retina,
                probe not in (None, 'media'), wcn, getattr(args, 'camera', None), getattr(args, 'install_plan', None))),
                'standalone media mounts need an isolated offline RAM desktop')
    camera = getattr(args, 'camera', None)
    require(probe != 'camera' or camera, 'camera diagnostic requires --camera DIR')
    if camera:
        require(args.offline and retail_mode and args.panel_usb and not (resident_mode or
                args.storage_survey or companion or performance or manual_feedback or ui_check or retina)
                and probe in (None, 'camera'), 'camera requires an isolated --offline RAM desktop')
    if probe is not None:
        require(probe in retail_ui.PROBES and not (ui_check or performance or resident_mode),
                'use one isolated offline probe')
        ui_check = True
    comparison = getattr(args, 'compare_gles', None)
    if comparison:
        require(probe == 'appgl' and args.chinese and args.panel_usb and
                getattr(args, 'replay_739', None) == 'appgl',
                '--compare-gles needs the 7.3.9 kernel and --replay-739 appgl')
    # The resident power replay must load the candidate's exact system
    # package, including the original feedback theme files.
    desktop_feedback = retail_mode and not ((ui_check and not (power_check or core_replay)) or
                                             performance or args.storage_survey)
    haptics = desktop_feedback or probe == 'feedback'
    require(not motion_check or (gles and not performance),
            'use the uninstrumented original compositor for motion timing')
    require(gles or args.storage_survey or getattr(args, 'install_plan', None) is not None,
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
                args.keyboard and args.system_ui and
                (not args.rehearse_rom or resident_mode),
                'retail UI needs its own paired offline hardware build with Calendar and keyboard')
    require(args.panel_usb or boot_a is not None, 'missing panel pairing or resident target')
    require(not args.rehearse_rom or resident_mode, 'only the resident desktop uses a rehearsal')
    if overlay:
        overlay_module = overlay_module or Path(os.environ.get('HARMATTAN_OVERLAY_739') or bundle.parent/'overlay.ko')
        require(overlay_module.is_file(),
                'Build the matching kernel with --overlay. Keep overlay.ko beside bundle/ '
                'or pass --overlay-module PATH')
        packages.overlay_module(overlay_module)
    if offline or daily:
        require(bt_modules.is_dir(), 'Build the matching kernel with --bluetooth. Keep bluetooth/ beside bundle/ '
                'or set HARMATTAN_BT_739 to the verified export')
    if any(getattr(args, name, None) for name in ('companion', 'install_plan', 'rescue_copy', 'standalone_a')):
        host_work.durable(args.out)
    cache = None
    cache_dir = getattr(args, 'build_cache', None)
    if cache_dir is not None:
        import build_cache
        require(parallel_xz and args.panel_usb and retail_mode and not resident_mode and
                not args.rehearse_rom and
                not cache_dir.resolve().is_relative_to(args.out.resolve()) and
                not args.out.resolve().is_relative_to(cache_dir.resolve()),
                'build cache requires a separate directory and a paired offline --parallel-xz desktop')
    # Keep keys at the durable destination, outside disposable staging and
    # the object store. Enter only after validating the original caller paths.
    destination = args.out.resolve()
    args = stack.enter_context(acceptance.image_output(args))
    if overlay:
        layer = args.pr13_layer
    write_product = args.write_product
    if cache_dir is not None:
        cache = build_cache.Cache(args.build_cache, limit=args.cache_mib << 20)
    out = args.out
    out.mkdir(mode=0o700)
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
    screen_dma = retail_mode and not retina and probe != 'density'
    if screen_dma:
        flags.append('-DSHARED_SCREEN=1')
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
        if core_replay:
            flags.append(f'-DPR13_REPLAY_BOOT_SECONDS={retail_ui.replay_boot_seconds(case)}')
            if case == 'settings':
                flags.append(f'-DPR13_REPLAY_STANDBY="{launcher.LAST_STANDBY}#"')
    trace = ui_check and gles and not (performance or resident_mode)
    if trace:
        flags.append('-DUI_TRACE=1')
    if haptics:
        flags.append('-DWITH_FEEDBACK=1')
    if manual_feedback:
        flags.append('-DFEEDBACK_TEST=1')
    if retina:
        flags.append('-DWITH_RETINA=1')
    if bilinear:
        flags.append('-DWITH_BILINEAR=1')
    if camera:
        flags.append('-DWITH_CAMERA=1')
    if probe:
        flags.extend(probe_groups.defines(probe))
    if getattr(args, 'ui_check', False) or probe == 'wallpaper':
        flags.append('-DSETTINGS_CHECK=1')
    if desktop_check:
        flags.append('-DDESKTOP_CHECK=1')
        if core_replay:
            flags.append('-DKEYBOARD_SLIDE=1')
    if apps_check:
        flags.append('-DAPPS_CHECK=1')
    if motion_check:
        flags.append('-DMOTION_CHECK=1')
    rom_source = 'partition' if standalone else 'usb' if args.rehearse_rom else None
    bank = getattr(args, 'system_bank', 0)
    if overlay and standalone:
        bank = bank or rom.OVERLAY_BANKS[0]
        require(resident_mode and bank in rom.OVERLAY_BANKS, 'expected a resident retail bank')
        flags.append(f'-DRETAIL_BANK={bank}')
    elif bank:
        require(standalone and resident_mode and bank == 1, 'second system bank requires a resident A candidate')
        flags.append('-DSECOND_SYSTEM_BANK=1')
    if rom_source:
        require(args.hardware and not args.storage_survey and
                (not args.rehearse_rom or args.panel_usb), 'ROM mode needs a separate hardware build')
        flags.append('-DWITH_ROM=1')
    if standalone:
        require(rom.seed_ok(seed), 'clock seed outside PR1.3 date range')
        flags += ['-DWITH_STANDALONE=1', '-DPANEL_REPORT=1', f'-DCLOCK_SEED={seed}']
    require(120 <= args.session_seconds <= 1800 and (args.hardware or args.session_seconds == 120),
            'extended session requires --hardware and must be 120..1800 seconds')
    if args.storage_survey:
        if retail_mode:
            require(getattr(args, 'boot_audit', False) and
                    not (ui_check or performance or resident_mode or getattr(args, 'rescue_copy', False)),
                    'use a dedicated interactive desktop for a read-only boot audit')
        require(args.hardware and args.session_seconds == 120,
                'storage survey requires a separate 120 second radio-free hardware build')
        flags.append('-DWITH_STORAGE_SURVEY=1')
    if getattr(args, 'boot_audit', False):
        require(args.storage_survey and args.panel_usb,
                'boot audit needs a dedicated paired storage survey')
        flags.append('-DWITH_BOOT_AUDIT=1')
    rescue = getattr(args, 'rescue_copy', False)
    data_check = getattr(args, 'userdata_check', False)
    require(not data_check or (retail_mode and getattr(args, 'boot_audit', False) and not rescue and not ui_check),
            '--userdata-check needs its own read-only boot audit')
    data_source = getattr(args, 'mydocs_from', None)
    require(data_source is None or (standalone and resident_mode and companion and pair is not None),
            '--mydocs-from requires a paired standalone A companion')
    install_path = getattr(args, 'install_plan', None)
    install = None
    if install_path is not None:
        import commission
        require(args.panel_usb and args.hardware and args.ams641rw and args.system_ui and
                not (rescue or args.storage_survey or retail_mode or rom_source or ui_check)
                and args.session_seconds == 120, 'maintenance requires a dedicated offline paired panel')
        install = json.loads(install_path.read_bytes())
        flags.extend(commission.compile_flags(install))
    if rescue:
        require(getattr(args, 'boot_audit', False) and args.system_ui and args.panel_usb,
                'rescue copy needs a dedicated paired boot audit')
        flags.append('-DWITH_RESCUE_COPY=1')
    if boot_jobs:
        flags.append('-DPR13_UPSTART=1')
        if offline or wireless:
            flags.append(f'-DPR13_CELL_WAIT_MS={upstart.CELL_WAIT_MS}')
        if wireless:
            flags.append('-DPR13_LIVE_ICD=1')
        if bt_modules:
            import bluetooth739
            flags.append('-DPR13_NETWORKS=1')
            modules = bluetooth739.extra(bluetooth, wlan=daily)
            if resident_mode and daily:
                # Bring up the kernel protocol stack for BlueZ without
                # inserting a physical controller before local consent.
                flags.append('-DBT_PROTOCOL_MODULES='+','.join(f'"/modules/{n}.ko"' for n in bluetooth739.STACK))
                modules = tuple(n for n in modules if n not in bluetooth739.STACK)
            flags.append('-DBT_MODULES='+','.join(f'"/modules/{name}.ko"' for name in modules))
        if offline:
            flags.append('-DPR13_OFFLINE_DESKTOP=1')
        if setup:
            flags.append('-DPR13_SETUP=1')
            if setup == 'fresh':
                flags.append('-DPR13_FRESH=1')
            elif setup in ('cherry', 'tutorial'):
                flags.append('-DPR13_PENDING=1')
            if offline or daily or wcn == 'online':
                flags.append(f'-DPR13_FIRST_BOOT_EXTRA_MS={upstart.boot.FIRST_BOOT_EXTRA_MS}')
            if wcn == 'online':
                flags.append(f'-DPR13_SETUP_HANDOFF="{upstart.SETUP_HANDOFF[setup]}"')
        if bluetooth:
            flags.append('-DPR13_BLUETOOTH=1')
        if graphics_recovery:
            flags.append('-DPR13_GRAPHICS_RECOVERY=1')
        if policy_recovery:
            flags.append('-DPR13_POLICY_RECOVERY=1')
    if layer:
        flags.append(f'-DPR13_LAYER_SECONDS={pr13_layer.SECONDS}')
        if overlay:
            flags.append('-DPR13_OVERLAY=1')
        elif media:
            flags.append('-DPR13_MEDIA=1')
    if args.hardware:
        require(args.ams641rw and panel and args.system_ui and args.touch_context and args.power_context,
                'hardware needs the paired AMS641RW build with touch, power and System UI')
        flags += ['-DWITH_HARDWARE=1', f'-DUI_SECONDS={args.session_seconds}',
                  f'-DUI_SECONDS_TEXT="{args.session_seconds}"', '-DRADIO_TEXT="0"']
    if args.ams641rw:
        require(args.panel_state and panel,
                'the 7.3.9 bundle requires its AMS641RW and panel-state modules with a panel or standalone build')
        flags.append('-DFAJITA_AMS641RW=1')
    if args.panel_state:
        require(panel, 'the 7.3.9 bundle panel-state module requires a panel or standalone build')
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
        if web:
            headers = headers | lock['context_sdk']['web_headers']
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
        if pair is not None:
            companion_id, key = companion_link.rehearsal_pair(
                pair, args.session_seconds, release=release, lock=lock, station=daily)
            flags.append('-DDEVICE_ID="'+companion_id+'"')
        companion_digest = companion_link.stage(tree, destination, key)
        flags.append('-DWITH_COMPANION=1')
    flags.append('-DFAJITA_LINUX_739=1')
    if wcn in wcn739.DIRECT:
        flags += ['-DWCN739_DRIVER=1', '-DWCN739_DIRECT=1']
        if wcn == 'station':
            flags.append('-DWCN739_STATION=1')
            if web:
                flags.append('-DWCN739_WEB=1')
            if interactive:
                flags.extend(('-DWCN739_INTERACTIVE=1', '-DWCN739_SETTINGS=1'))
                if settings_check:
                    flags.append('-DWCN739_SETTINGS_CHECK=1')
    elif wcn:
        flags.append('-DWCN739_'+wcn.upper()+'=1')
        if wcn == 'daily':
            flags.append('-DWCN739_MOBILE=1')
            if resident_mode:
                flags.append('-DWCN739_RESIDENT=1')
        if daily or wcn739.mobile_live(wcn, args.session_seconds):
            flags.append('-DWCN739_MOBILE_LIVE=1')
    storage = None
    if data_source is not None:
        storage = resident.mydocs_evidence(*data_source, companion_id,
                                           release=release, lock=lock, station=daily)
    init_flags = mode_init_flags(release, bool(gles), data_check, storage)
    layout(tree, rid, args.chinese, bool(args.hardware), retail_mode, web=network or wcn in wcn739.DATA,
           settings=interactive or wcn in wcn739.CELLULAR_WLAN, phone=wcn in wcn739.HANDSET,
           cell=boot_jobs, setup=setup, local_actions=packed_actions, overlay=overlay)
    if install:
        tree.file('etc/install', commission.encode(install), 0o600)
    if rescue or install:
        key = secrets.token_bytes(32)
        with (destination/'one-use.key').open('xb') as f:
            f.write(key)
        tree.file('etc/rescue', (sha(key)+'\n').encode(), 0o600)
    if args.hardware:
        tree.directory('run')
    if wcn in wcn739.POWERED:
        tree.directory('boot', 0o700)
    with host_work.session(out, 'assembly') as scratch:
        kernel_path = bundle/'kernel.tar'
        kernel, dtb = packages.prepare(args.packages, lock['packages'], scratch, tree,
                                       resident_mode, desktop=retail_mode, kernel=kernel_path)
        if args.panel_state:
            tree.file('fajita_panel_state.ko', args.panel_state.read_bytes(), 0o600)
        if args.ams641rw:
            import ams641rw
            dtb = ams641rw.bind(dtb, lock)
            tree.file('fajita_ams641rw.ko', args.ams641rw.read_bytes(), 0o600)
        if args.hardware:
            hardware.prepare(tree, args.hardware, kernel_path, lock, scratch, False,
                             desktop=retail_mode, modem_check=wcn, web=web, interactive=interactive,
                             nl80211=probe == 'wlancond', resident=resident_mode)
        if getattr(args, 'daily_board', False):
            import bluetooth739
            dtb = bluetooth739.uart(dtb)
        if bt_modules:
            tree.directory('var/lib/bluetooth', 0o700)
            bluetooth739.install(tree, bt_modules, args.hardware, lock['hardware']['packages'], radio=bluetooth, wlan=daily)
            if bluetooth:
                dtb = bluetooth739.uart(dtb)
        retail = Retail(args.rootfs, lock['retail_rootfs'])
        defer_photo = boot_jobs and (haptics or bool(bt_modules))
        overlay_inputs = None
        if overlay:
            import overlay_boot
            overlay_inputs = overlay_boot.install(tree, retail, args, lock, scratch, shared=screen_dma,
                                                  daily=daily, photos=desktop_check,
                                                  music=apps_check)
        else:
            retail.programs(args.keyboard, args.system_ui, args.organiser)
            retail.resources(args.keyboard, args.system_ui, args.organiser,
                             calendar_override=retail_mode)
            if args.chinese:
                retail.chinese()
            if args.power_context:
                retail.power_context()
                provider = context_provider(False, bool(gles))
                if provider is not None:
                    tree.file('usr/share/contextkit/providers/fajita.context', provider)
            if args.hardware:
                if retail_mode:
                    startup_audio.install(tree, retail, args.hardware)
                    terminal_app.install(tree, retail, args.hardware)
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
                if wcn in wcn739.HANDSET:
                    message_bus.select_phone(retail, daily=wcn == 'daily')
                if bt_modules and not wireless:
                    connectivity.select_networks(retail, cellular=bool(wcn))
                elif boot_jobs and wcn == 'online':
                    retail.include('/'+connectivity.CELL_PROVIDER)
                if probe in probe_groups.OFFLINE_ICD:
                    connectivity.select(retail, probe)
                if wcn in wcn739.CELLULAR_WLAN:
                    wcn_station.select_mobile(retail, daily=daily, bluetooth=bluetooth)
                    wcn_settings.select(retail, args.chinese)
                if wcn == 'station':
                    wcn_station.select(retail, web=network, settings=interactive)
                    if interactive:
                        wcn_settings.select(retail, args.chinese)
                elif wcn in wcn739.DRIVERS:
                    retail.include('/'+connectivity.WLAN, executable=True)
                if probe == 'wlancond':
                    connectivity.install_control(tree, bundle.parent/'obj')
                xsession.select(retail)
                if boot_jobs:
                    upstart.select(retail, networks=bool(bt_modules), setup=setup, wireless=wireless, overlay=overlay)
                    if not wireless:
                        wcn_station.select_offline_radios(retail)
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
                    feedback.select(retail, tree, args.ams641rw, lock['hardware'], sound=boot_jobs)
                retail_ui.select(retail, args.chinese)
                desktop.select(retail, args.chinese)
                if camera:
                    import camera739
                    for name in camera739.PLUGINS:
                        retail.include('/'+name, executable=True)
                    tree.file('etc/camera.conf', camera739.CONFIG_FILE)
            else:
                retail.include('/usr/share/dbus-1/services/gconf.service')
            if gles:
                xserver.install(tree, retail, args.xorg_inputs or args.packages/'xorg',
                                args.packages, args.touch_context, scratch, shared=screen_dma)
                compositor.select(retail)
                launcher.select(retail)
                angrybirds.select(retail)
                # D-Bus activation inherits no Home preload. DT_RPATH=/usr/lib
                # precedes LD_LIBRARY_PATH on this PR1.3 client.
                for alias, driver in angrybirds.DRIVERS.items():
                    tree.link(alias, '/'+driver)
                tree.file('var/run/applauncherd.lock', b'', 0o600)
                tree.directory('var/run/single-instance-locks', 0o700)
                compositor.install(tree, gles, scratch)
            if packed_actions:
                import local_actions
                import media_pack
                media_pack.select(retail, tree, probe=probe in ('media', 'local_actions'))
                local_actions.select(retail, tree, daily=daily)
            retail.install(tree, late=retail_ui.desktop_files(daily_zh=wireless and args.chinese,
                                                              upstart_feedback=defer_photo, setup=setup)
                           if retail_mode else (),
                           omit_aliases=(wcn_station.MCE_ORIGINAL,) if interactive or wcn in wcn739.CELLULAR_WLAN else ())
            if retail_mode:
                angrybirds.install(tree)
                sensors.install(tree)
                message_bus.install(tree, haptics=haptics, probe=probe, wcn_driver=wcn in wcn739.DRIVERS,
                                    station=wcn == 'station', settings=interactive, mobile=wcn in wcn739.CELLULAR_WLAN, phone=wcn in wcn739.HANDSET, cell=boot_jobs, hal=boot_jobs,
                                    networks=bool(bt_modules), bluetooth=bluetooth, setup=setup)
                pulse_service.install(tree, sound=boot_jobs)
                if haptics:
                    feedback.install(tree, sound=boot_jobs)
                retail_ui.sysuid.install(tree)
                if daily:
                    tree.file(wcn_station.RADIOS, wcn_station.ram_radios(tree.resolve(wcn_station.ORIGINAL)))
                elif boot_jobs and not wireless:
                    defaults = (wcn_station.bluetooth_radios if bluetooth else wcn_station.modem_radios if wcn
                                else wcn_station.ram_radios if offline else wcn_station.offline_radios)
                    tree.file(wcn_station.RADIOS, defaults(tree.resolve(wcn_station.ORIGINAL)))
                retail_ui.device_mode.install(tree, audio=boot_jobs, station=boot_jobs or wcn in ('station', *wcn739.CELLULAR_WLAN))
                if wcn in wcn739.CELLULAR_WLAN:
                    tree.directory('etc/ssl/certs')
                    for action in ('up', 'down'):
                        tree.link('etc/gprs/icd-gprs-'+action+'.sh', '/bin/mobile')
                if wcn == 'station':
                    wcn_station.install(tree, web=network, resident=resident_mode)
                desktop.install(tree, music=apps_check)
                if boot_jobs:
                    upstart.install(tree, desktop=True, shell=True, haptics=haptics, policy=True, ohm=True, fifo=True, cell=boot_jobs, hal=boot_jobs, wireless=wireless,
                                    modem=wcn == 'online' or daily, networks=bool(bt_modules), bluetooth=bluetooth,
                                    setup=setup, overlay=overlay)
                    if packed_actions:
                        init_flags = (*init_flags, upstart.messaging_standby(tree, setup))
                if probe == 'media':
                    tree.file('etc/MediaTest.m3u', desktop.MEDIA_LIST)
                if resident_mode:
                    resident.install(tree, args.chinese)
        if comparison:
            init_flags = (*init_flags, '-DGLES_COMPARE=1')
        if camera:
            import camera739
            camera739.install(tree, camera)
        build_tools(tree, scratch, flags, args.power_context, args.touch_context,
                    cache=cache, init_flags=init_flags, overlay_inputs=overlay_inputs)
        if overlay:
            if resident_mode:
                # Both the supervised client and Home's --show invocation use this exact executable.
                resident.install_overlay(tree, args.chinese)
            upstart.verify_replay_keys(tree.resolve('init'), tree.resolve('bin/xbridge'),
                                       compact=True, keys=desktop_check or apps_check)
            linux739.check_gallery_fixture(tree.resolve('init'), tree.resolve(xsession.CHECK) if desktop_check else b'',
                                           ordered=desktop_check)
        if comparison:
            import appgles
            reference = appgles.stage_reference(tree, comparison, args.rootfs)
        if layer:
            if overlay:
                upstart.check_overlay_targets(retail, daily=daily, slide=desktop_check)
                import overlay_references as refs
                samples = refs.Locate(retail, refs.pins(motion=motion_check, desktop=desktop_check))
                layer_info, overlay_info = pr13_layer.stage_overlay(
                    layer, out, tree, retail, overlay_module=overlay_module, offline=bool(args.offline),
                    observe=samples.page)
                overlay_info['references'] = samples.finish()
                overlay_info['board_inputs'] = overlay_inputs.mounts
                upstart.verify_overlay_bindings(tree, daily=daily, slide=desktop_check)
            else:
                layer_info = pr13_layer.stage(layer, out, tree)
                if media:
                    layer_info['media'] = pr13_layer.bindings(tree, retail, probe == 'media')
        symbols = check_elf(overlay_inputs.symbols(tree) if overlay else tree)
        kernel_image = gzip.decompress(kernel)
        board_check = dict(
            release=linux739.RELEASE,
            dtb=dtb, image=kernel_image, ams=True,
            panel_state=True, haptics=bool(haptics), nl80211=probe == 'wlancond',
            kernel_power=False, bt_stack=bool(bt_modules), bluetooth=bluetooth,
            overlay=overlay)
        if args.hardware:
            resources = hardware.desktop_resources(tree, retail.origins, setup=setup) if retail_mode and not overlay else None
            staged = scratch/'image'
            staged.mkdir(mode=0o700)
            extra = hardware.pack(tree, staged, False, args.session_seconds,
                                  rom_source=rom_source, seed=seed, retail=retail_mode,
                                  resident=resident_mode, wcn=wcn, web=web, interactive=interactive,
                                  nl80211=probe == 'wlancond',
                                  mcompositor=bool(gles), cache=cache, resources=resources,
                                  upstart_feedback=defer_photo, live_icd=wireless, setup=setup, bt_stack=bool(bt_modules), bluetooth=bluetooth,
                                  write_product=write_product, overlay=overlay,
                                  resident_layer=(out/pr13_layer.NAME).read_bytes() if resident_mode and overlay else None)
            if interactive:
                extra['wcn_settings'] = True
                if settings_check:
                    extra['wcn_settings_check'] = True
            if mute_startup:
                extra['startup_muted'] = True
            if bank:
                extra['rom']['bank'] = bank
            if args.storage_survey:
                extra['storage_survey'] = True
                if getattr(args, 'boot_audit', False):
                    extra['boot_audit'] = True
                if data_check:
                    extra['userdata_check'] = True
            hardware.verify(tree, staged, extra, lock['hardware'], standalone=standalone,
                            resources=resources, sources=retail.origins, game=retail_mode and not overlay, overlay=overlay,
                            board_check=board_check, upstart_feedback=defer_photo, live_icd=wireless, setup=setup)
        else:
            import board
            board.verify(tree=tree, records=(), info=None, **board_check)
        packages.verify_payload(tree, lock, kernel, dtb, False, True, True,
                                bool(args.hardware),
                                resident=resident_mode, desktop=retail_mode, haptics=haptics,
                                bt_stack=bool(bt_modules), bluetooth=bluetooth, nl80211=probe == 'wlancond',
                                daily_board=getattr(args, 'daily_board', False), overlay=overlay)
        verify_mode(tree, rid, device, args.keyboard, panel, standalone=standalone, ui_check=ui_check,
                    companion_id=companion_id, web=web, settings_check=settings_check, overlay=overlay)
        require(not any('qemu' in path.lower() for path in tree.rows), 'unexpected emulator file')
        codec = 'xz' if args.organiser or args.chinese else 'gzip'
        data = image.build(tree, kernel, dtb, codec, parallel_xz=parallel_xz, cache=cache,
                           kernel_image=kernel_image)
        if cache:
            print('Build cache', json.dumps(cache.stats, sort_keys=True), flush=True)
        require(len(data) <= image.LIMIT, 'exceeds the RAM boot size limit')
        image.verify(data, kernel+dtb, tree)
        if args.hardware:
            payload = rom.NAME if 'rom' in extra else hardware.NAME
            os.link(staged/payload, out/payload)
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
            if resources is not None:
                report['system_files'] = resources
            report['page_flip'] = True
            report['scanout_targets'] = 3
            report['card_cache'] = True
            report['card_filter'] = True
            report['card_worker'] = True
            if screen_dma:
                report['screen_dma'] = 1
    if install:
        report['maintenance'] = dict(plan=install, key=sha(key))
    if data_source is not None:
        report['mydocs'] = storage
    if rescue:
        report['rescue_copy'] = sha(key)
    if parallel_xz:
        report['parallel_xz'] = True
    if companion:
        report['companion'] = companion_digest
        report['companion_touch'] = True
        if companion_id:
            report['companion_id'] = companion_id
    if trace:
        report['trace_version'] = 2
    if manual_feedback:
        report['feedback_test'] = True
    elif desktop_feedback:
        report['feedback'] = True
    if retina:
        report['retina'] = True
    if bilinear:
        report['bilinear'] = True
    if probe:
        report['probe'] = probe
    if retail_mode and not overlay:
        report['angry_birds'] = True
        report['meego_terminal'] = terminal_app.PIN['archive_sha256']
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
        report['keyboard_bands'] = True
        if core_replay:
            report['keyboard_slide'] = True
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
    if setup:
        report['pr13_setup'] = setup
    if boot_jobs:
        if offline or wireless:
            report['upstart'] = 'networks'
        elif wcn:
            report['upstart'] = (upstart.BLUETOOTH_MODE if bluetooth else
                                 upstart.NETWORK_MODEM if bt_modules else upstart.CELLULAR)
        else:
            family = 'networks' if bt_modules else 'hal'
            report['upstart'] = family+('-graphics' if graphics_recovery else '-recovery' if policy_recovery else '')
    if layer:
        report['pr13_layer'] = layer_info
        if overlay:
            report['pr13_overlay'] = overlay_info
    if packed_actions:
        report['pr13_media'] = True
        report['pr13_local_actions'] = True
    report['kernel_release'] = release
    if getattr(args, 'linux_739_source', None):
        report['kernel_source'] = args.linux_739_source
    linux739.check_mode(report, lock['linux739'])
    write_product(out/'boot.img', data)
    require(image.file_sha(out/'boot.img') == report['sha256'], 'output changed')
    acceptance.record(out/'manifest.json', report)
    return role, rid, len(tree.rows), 'entries', len(data), 'bytes', report['sha256']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, required=True, help='original PR1.3 ext4')
    parser.add_argument('--packages', type=Path, required=True, help='directory matching inputs.json')
    parser.add_argument('--out', type=Path, required=True, help='new private directory')
    parser.add_argument('--compare-with', type=Path, metavar='RUN',
                        help='cold rebuild one named RAM replay or Power rehearsal and retain comparison evidence')
    parser.add_argument('--image-store', type=Path, metavar='DIR',
                        help='private same-volume store for retained 6T builds')
    parser.add_argument('--build-cache', type=Path, metavar='DIR',
                        help='private incremental cache for paired offline --parallel-xz builds')
    parser.add_argument('--parallel-xz', action='store_true',
                        help='use the host xz command for a faster, slightly larger XZ image')
    parser.add_argument('--xorg-inputs', type=Path, metavar='DIR',
                        help='verified display driver sources and headers (default PACKAGES/xorg)')
    parser.add_argument('--pr13-policy-recovery', action='store_true',
                        help='test timed, policy-cfd, qmkeyd and OHM respawn and original key client delivery')
    parser.add_argument('--pr13-graphics-recovery', action='store_true',
                        help='exercise supervised compositor and keyboard restart before the keyboard replay')
    from upstart import SETUP_MODES
    parser.add_argument('--pr13-setup', choices=SETUP_MODES,
                        help='resume PR1.3 UI startup at a selected first-use step in temporary RAM')
    parser.add_argument('--pr13-networks', type=Path, metavar='DIR',
                        help='add group-networks with Bluetooth core modules exported by build_linux739.py')
    parser.add_argument('--pr13-bluetooth', action='store_true',
                        help='also enable the WCN3990 controller in the 300 s online RAM session')
    parser.add_argument('--pr13-upstart', action='store_true', help='run retail Upstart jobs. '
                        'With --wcn-739 online, test one RF loss and re-registration cycle')
    parser.add_argument('--pr13-media', action='store_true', help='bind original PR1.3 media actions from the RAM layer')
    parser.add_argument('--pr13-layer', type=Path, metavar='FILE',
                        help='reuse a verified PR1.3 image (default HARMATTAN_PR13_LAYER, PACKAGES/retail.z '
                             'or a private trim of --rootfs cached beside the build)')
    parser.add_argument('--pr13-overlay', action='store_true',
                        help='boot configured PR1.3 Upstart on OverlayFS (explicit for daily resident upgrades)')
    parser.add_argument('--overlay-module', type=Path, metavar='KO',
                        help='pinned overlay.ko (default HARMATTAN_OVERLAY_739 or beside kernel bundle)')
    parser.add_argument('--camera', type=Path, metavar='DIR', help='pinned IMX519 modules for offline RAM')
    parser.add_argument('--offline', action='store_true',
                        help='omit WLAN for isolated debug sessions and resident builds')
    parser.add_argument('--wcn-settings-check', action='store_true', help='dedicated WLAN settings and icon replay')
    parser.add_argument('--wcn-web', action='store_true', help='fixed public HTTPS and original browser checks')
    parser.add_argument('--wcn-739', choices=tuple(wcn739.STAGES), help='isolated RAM driver stage')
    parser.add_argument('--linux-739', type=Path, metavar='DIR',
                        help='pinned 7.3.9 bundle. Interactive WLAN defaults to HARMATTAN_WCN_739 or '
                             'PACKAGES/linux-739-wcn. Offline uses HARMATTAN_LINUX_739 or PACKAGES/linux-739')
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
    # Retired legacy options stay hidden so old invocations fail with a migration hint.
    parser.add_argument('--hot-time', type=Path, action='append', metavar='TRIAL',
                        help=argparse.SUPPRESS)
    parser.add_argument('--transport-owner', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--driver-cycle', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--panel-cycle', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--panel-driver', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--live-session', type=str, help=argparse.SUPPRESS)
    parser.add_argument('--hot-kernel', type=Path, nargs=2, metavar='MODULE',
                        help=argparse.SUPPRESS)
    parser.add_argument('--hot-display', type=Path, nargs=2, metavar='MODULE',
                        help=argparse.SUPPRESS)
    replay.add_argument('--feedback-test', action='store_true',
                        help='require motor activity and collect aggregate samples in a one-use paired test')
    scaling = parser.add_mutually_exclusive_group()
    scaling.add_argument('--bilinear', dest='bilinear', action='store_true', default=None,
                         help='blend neighbouring pixels on the 1x desktop (default)')
    scaling.add_argument('--nearest', dest='bilinear', action='store_false',
                         help='use the original nearest-neighbour panel scaler for comparison')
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
                        help='use the same desktop with a ROM envelope and local power controls. --offline omits radio drivers')
    parser.add_argument('--startup-sound', action='store_true',
                        help='play the original startup melody on the RAM desktop (muted by default)')
    replay.add_argument('--apps-check', action='store_true',
                        help='paired organiser and Events replay with fixed touches and private screenshots')
    parser.add_argument('--crash-review', type=Path, metavar='REQUEST',
                        help=argparse.SUPPRESS)
    parser.add_argument('--system-bank', type=int, choices=(0, 1, *rom.OVERLAY_BANKS), default=0,
                        help='fixed system_b bank for a standalone A image (0/1 desktop pack, 2/3 OverlayFS)')
    parser.add_argument('--daily-board', action='store_true',
                        help='match the daily UART6 device tree for offline storage checks without radio payloads')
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
    parser.add_argument('--acoustic-check', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--usb-network', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--modem-check', type=str, help=argparse.SUPPRESS)
    parser.add_argument('--wifi-connection-check', action='store_true',
                        help=argparse.SUPPRESS)
    parser.add_argument('--wifi-scan-check', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--wlan-driver-check', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--wifi', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--session-seconds', type=int, help='bounded UI time, 120..1800 (daily WLAN 300..1800)')
    usb = parser.add_mutually_exclusive_group()
    usb.add_argument('--standalone-a', type=int, metavar='UTC_SECONDS',
                     help='resident candidate for boot_a with a fixed read-only system_b payload')
    parser.add_argument('--rehearse-rom', action='store_true',
                        help='rehearse the ROM payload through paired RAM, without storage access to system_b')
    usb.add_argument('--panel-usb', type=checked_id, help='interactive display status and paired payload delivery with --hardware')
    parser.add_argument('--companion', action='store_true', help='enable authenticated MyDocs, screen and touch channels')
    parser.add_argument('--companion-pair', type=Path, help='pin a standalone companion to its paired RAM rehearsal')
    parser.add_argument('--panel-state', type=Path, metavar='KO',
                        help=argparse.SUPPRESS)
    parser.add_argument('--ams641rw', type=Path, metavar='KO',
                        help=argparse.SUPPRESS)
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
    if args.compare_with and not (args.replay_739 or args.power_check):
        parser.error('--compare-with requires --replay-739 or --power-check')
    if args.image_store and args.compare_with:
        parser.error('--image-store conflicts with --compare-with')
    try:
        linux739.desktop_defaults(args)
        linux739.resolve(args)
    except ValueError as error:
        parser.error(str(error))
    if args.resident and args.wcn_739 == 'daily':
        print('Daily ROM rehearsal with radio power disabled.' if args.rehearse_rom else
              'Daily OverlayFS with retail MCE defaults. Cellular registration and metered data are possible.'
              if args.pr13_overlay else 'Daily system with local radio authorization and no USB session timer.', flush=True)
    elif args.wcn_739 == 'daily':
        print('Daily RAM with Bluetooth and Wi-Fi. A ready China Mobile USIM enables metered data and VoLTE. '
              'Carrier charges may apply.', flush=True)
    elif args.wcn_interactive:
        print('Private WLAN Settings replay. Keep hands off the phone.', flush=True)
    if args.replay_739:
        if args.kernel_release != linux739.RELEASE or \
                args.session_seconds not in (None, retail_ui.CHECK_SECONDS) or any((
                args.resident, args.rehearse_rom, args.retina, args.performance, args.threads,
                args.storage_survey, args.boot_audit,
                args.userdata_check, args.rescue_copy, args.install_plan, args.companion,
                args.companion_pair, args.mydocs_from, args.system_bank, args.feedback_test)):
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
