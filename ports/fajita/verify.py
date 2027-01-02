#!/usr/bin/env python3
"""Verify an offline build or an actual phone capture. Never connects to a device."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import performance
import workload
import thread_metrics
import launcher
import angrybirds
import office
import video
import accounts
import mail
import sync
import share
import transfer
import appgles
import maps
import drive
import frame_time
import retail_ui
import probe_groups
import sensors
import startup_audio
import terminal_app
import retail_pixels as pixels
import resident
import linux739
import llvm739
import wcn739
from core.pr13 import session_services

from image import PAGE, check_dtb, require, sha, verified_tree
from receiver import check_ui_report_space, decode, interactive_report, modem_report, report_limit, wide_ui_report
from core.pr13.retail import (CHINESE_FONT, CHINESE_FONT_SHA256, CHINESE_IME, CHINESE_IME_PIN,
                              CLOCK_IMAGES, accent_images, read_originals)

RETAIL = {
    'usr/bin/meegotouchhome': 'ed36fd7097327d490ec8ea5ada334d37382573a2cbb1fb81907ee9e899cb0f76',
    'lib/libmeegotouchhome.so.1': '36142e5e8ff5334ec05a1cd870e32241f97ddeddf341d4d45f054fe262b0bbd7',
    'usr/bin/calc': '042d1d712e0b87470e26565af3afdbb4cb11f0d81e7c793a171075c1499ccb41',
    'usr/bin/notes': '56ac095e846637e3bc4f0f974216496aed65b89dff1b42b07864d44eaf988e13',
    'lib/libQtCore.so.4': '0fc6e2823ec376813d3e1f23a430f05748c4ee6fa05629a6b5211ab18002a52a',
    'lib/libQtGui.so.4': 'b5d9900f445eccb8d008b49fd0fa7b057f6ea7a8069ebdec5fe515e7bc27d49b',
}
IME = {
    'usr/bin/meego-im-uiserver': '57e154e522c80df5a41f06fdf270e91842c449527e0033a1e16fe9510db14131',
    'usr/lib/meego-im-plugins/libmeego-keyboard.so':
        '3fa4afa2244519a026d86abd0dd4da85195de8a83b918f61b07f090744d731a9',
    'usr/lib/qt4/plugins/inputmethods/libminputcontext.so':
        '96110c3cccbef55ef5a9138d99f48c264ac002513cb1965cdda6149c348995d5',
}
ORGANISER = {
    'usr/bin/clock': '6dfba92f9e6bc92df62202191c9145bd3dd90cf68509ef837da4d892c9b6d6f1',
    'usr/share/themes/base/meegotouch/clock/style/clock.css':
        '074802bd704084c85f868a2e0d333c0a1320f76c7b078ee249a82eb2f542f1f2',
    **CLOCK_IMAGES,
    'usr/bin/organiser': '3ace0645929ce85afa0151485a196f71f2cec8dae77ac995dd1aff595cea00df',
}
CHINESE = {
    CHINESE_IME: CHINESE_IME_PIN['sha256'],
    CHINESE_FONT: CHINESE_FONT_SHA256,
    'usr/share/l10n/meegotouch/essentials_zh.qm':
        '6ceef9970a0eef11b3686edfbfaafc3c19ffb279790a7a4eee8d48108af8bbf5',
    'usr/share/l10n/meegotouch/home_zh.qm':
        '1de605ab0ede20a6de491294feb2dd82ac0d72fd71f5d76a4da8eb81de4e298a',
    'usr/share/l10n/meegotouch/notes_zh.qm':
        'd0868888660f51343e178cb89f72f119894011bff533a29d12efc96d42e577bc',
    'usr/share/l10n/meegotouch/calendar_zh.qm':
        '30b03b91df702c7ffa6a1aaaf5a6c99571d4e4b809870451660556d342b7b92a',
}
# Original, visually inspected 480x854 display bytes recovered from the earlier
# independent Calculator and Home -> Calculator boots on the same 6T.
ZERO = 'bfaac64f54e8cc20f8f8ace8a8eef6ce923268e0fb690b2314f389a50a79f6f1'
FIVE = 'fcaf7c4b3bc22522a7acaf87a2624e3eb451aa3ebfcb3c2f526842771f11e889'

# Small 480x854 RGB crops checked visually in the first independent Pinyin
# run. They exclude the date, blinking caret and surrounding animations.
# Prove that the glyphs reached the screen as well as the SQLite database.
GLYPHS = {
    'candidates': (6, 480, 84, 55, '73057e4a9a76ea298f3afdec7a5eaafbfcf2e3b52e1d7c5c5a324daf134e0bd3'),
    'committed': (14, 135, 53, 35, 'a0cb2d3f0c361eefd6df78467357de0f286627ef2809f280d40112f42f2dd8b3'),
    'saved_zh': (14, 79, 54, 27, '6d8f7716acd017029c346ac63952a1d74e5de1db033dd14e3086ca3db984cdd7'),
}


def check_scaler(bridge, module=None, card=None):
    """Match a separate compiler output against the executable, without loading either."""
    magic = b'\x03\x02\x23\x07'
    require(all(marker in bridge for marker in (
        b'/xl/lib/libvulkan_freedreno.so', b'GPU device=630 backend=turnip compare=exact',
        b'GPU completed=', b'GPU fallback step=', b'XDamageSubtract', magic)),
        'missing Adreno scaler or damage tracking')
    for name, code in (('scale', module), ('card', card)):
        if code is not None:
            require(len(code) > 20 and not len(code) % 4 and code.startswith(magic) and
                    bridge.count(code) == 1, 'embedded compute shader differs from '+name+'.comp')


def compile_scaler(name='scale', *, density=False, retina=False, bilinear=False, shared=False):
    source = Path(__file__).with_name(name+'.comp')
    with tempfile.TemporaryDirectory() as folder:
        binary = Path(folder)/'scale.spv'
        subprocess.run([os.environ.get('GLSLANG_VALIDATOR', 'glslangValidator'), '-V',
                        *(['-DPROBE_DENSITY=1'] if density else []),
                        *(['-DWITH_BILINEAR=1'] if bilinear else []),
                        *(['-DSHARED_SCREEN=1'] if shared else []),
                        *(['-DWITH_RETINA=1'] if retina else []), '-o', binary, source],
                       check=True, stdout=subprocess.PIPE, timeout=30)
        return binary.read_bytes()


def check_build(folder, *, check_shader=False):
    meta, _ = _checked_image(folder, check_shader=check_shader)
    return meta


def _checked_image(folder, *, check_shader, clock_libs=False):
    meta = json.loads((folder/'manifest.json').read_bytes())
    return _inspect_image(folder, meta, check_shader=check_shader, clock_libs=clock_libs)


def check_retail_build(folder, rootfs, *, check_shader, worker_reference=False):
    """Check the two independent inputs against one manifest snapshot."""
    manifest = (folder/'manifest.json').read_bytes()
    # Neither side trusts the manifest. compare_retail checks the locked
    # filesystem and every path before invoking debugfs. Give image checks
    # their own copy for derived capabilities such as Drive dispatch markers.
    with ThreadPoolExecutor(max_workers=1) as pool:
        original = pool.submit(compare_retail, json.loads(manifest), rootfs)
        options = {'worker_reference': True} if worker_reference else {}
        meta, references = _inspect_image(folder, json.loads(manifest), check_shader=check_shader, **options)
        return meta, references, original.result()


def _check_manifest(meta, init, lock):
    """Check the original manifest before deriving the Drive probe capability."""
    linux739.verify(meta, lock)
    require('drive_dispatch_markers' not in meta, 'unexpected Drive dispatch marker field')
    require('mpi_stop_dispatch' not in meta, 'unexpected startup stop field')
    if meta.get('probe') == 'drive_clean':
        return meta | {'drive_dispatch_markers': drive.dispatch_marker_capability(init)}
    return meta


def _inspect_image(folder, meta, *, check_shader, clock_libs=False, worker_reference=False):
    """Retain only the requested inputs from the independently checked tree."""
    from build import power_flags, verify_mode
    data = (folder/'boot.img').read_bytes()
    require(len(data) == meta['bytes'] and sha(data) == meta['sha256'], 'image digest mismatch')
    ks, = struct.unpack_from('<I', data, 8)
    kernel = data[PAGE:PAGE+ks]
    import zlib
    kz = zlib.decompressobj(31)
    unpacked = kz.decompress(kernel)
    dtb = kz.unused_data
    require(kz.eof and dtb and unpacked[56:60] == b'ARMd', 'wrong kernel')
    check_dtb(dtb)
    require(sha(dtb) == meta['dtb_sha256'] and sha(kernel[:-len(dtb)]) == meta['kernel_sha256'],
            'kernel digest mismatch')
    if 'parallel_xz' in meta:
        require(meta['parallel_xz'] is True and meta.get('compression') == 'xz',
                'inconsistent parallel compression metadata')
    tree = verified_tree(data, kernel, meta.get('compression', 'gzip'))
    require(tree.manifest() == meta['entries'], 'manifest mismatch')
    standalone = meta['mode'] == 'standalone'
    ui_check = meta['mode'] == 'ui-check'
    panel = meta['mode'] == 'panel' or standalone or ui_check
    require(meta['mode'] in (('panel', 'ui-check') if meta['usb_id'] else ('standalone',)),
            'mode mismatch')
    if meta['usb_id']:
        require(re.fullmatch('HT6[A-F0-9]{10}', meta['usb_id']), 'invalid USB identity')
    require(not panel or not any(meta.get(k) for k in ('shell_views','app_cycle','wait_on_usb',
                                                        'kernel_power')), 'unexpected panel options')
    require(not any('qemu' in name.lower() for name in tree.rows), 'unexpected emulator')
    require(re.fullmatch('HT6[A-F0-9]{10}', meta['run_id']) and meta['run_id'] != meta['usb_id'],
            'invalid run id')
    machine_id = (sha(meta['run_id'].encode('ascii'))[:32]+'\n').encode('ascii')
    require(tree.resolve('var/lib/dbus/machine-id') == machine_id, 'unexpected D-Bus machine ID')
    import packages
    power_flags(None if panel else meta['usb_id'], meta.get('wait_on_usb'), meta.get('kernel_power'),
                meta.get('charge_to', 9))
    init = tree.resolve('init')
    import pr13_layer
    import overlay_boot
    samples = pr13_layer.verify(folder, tree, meta)
    compact = overlay_boot.compact(meta)
    if compact:
        overlay_boot.verify(tree, meta)
    originals = samples if compact else tree
    import upstart
    appgles.verify_reference(tree, meta)
    import hot_time
    hot_time.verify(tree, meta, folder)
    require((b'DISPLAY_CYCLE down=' in init) == bool(meta.get('display_cycle')),
            'panel power sequence mismatch')
    if 'single_pointer' in meta:
        require(meta['single_pointer'] == (meta['keyboard'] and not retail_ui.mode(meta)) ==
                (b'/meegotouch/inputmethods/multitouch/enabled' in init), 'wrong input mode')
    if 'calendar_setup' in meta:
        require(meta['calendar_setup'] == meta['organiser'] and
                (b'calendar_setup' in tree.resolve('bin/xbridge')) ==
                (meta['organiser'] and meta['mode'] == 'diagnostic'), 'wrong Calendar diagnostic')
    require(not meta.get('shell_views') or meta.get('touch_context'), 'missing Home touch context')
    require((b'CYCLE original pid=' in tree.resolve('bin/xbridge')) == bool(meta.get('app_cycle'))
            and (not meta.get('app_cycle') or meta['mode'] == 'diagnostic'),
            'application lifetime check mode mismatch')
    if not compact and (b'mode=0755,size=96m' in init or b'mode=0700,size=96m' in init):
        require(len(tree.resolve('home/user/.calendar/db')) == 2315264, 'missing calendar seed')
    touch_lib = 'usr/lib/qt4/plugins/inputmethods/libfajitatouch.so'
    touch = bool(meta.get('touch_context'))
    require((touch_lib in tree.rows) == touch and (b'FajitaTouch' in init) == touch,
            'Qt touch mode mismatch')
    if touch:
        require(meta['keyboard'] and b'qt_translateRawTouchEvent' in tree.resolve(touch_lib),
                'missing Qt contact translator')
    require(('usr/bin/sysuid' in tree.rows) == (bool(meta.get('system_ui')) and not compact) and
            (b'HARMATTAN_UTC=' in init) == (bool(meta.get('system_ui')) and not standalone),
            'System UI mode mismatch')
    if meta.get('system_ui') and not compact:
        require(sha(tree.resolve('usr/bin/sysuid')) ==
                '6f80aef6204815ba235ab1336d0f2ef86891f32202275129dc583903159c0465',
                'changed PR1.3 System UI')
    native_timer = bool((meta.get('hardware') or {}).get('desktop'))
    diagnostic_timer = bool(meta.get('heartbeat')) and not native_timer
    require(('bin/heartbeat' in tree.rows) == diagnostic_timer and
            (b'/bin/heartbeat' in init) == diagnostic_timer and
            (b'/lib/dsme/iphb.so' in init) == native_timer and
            (b'/lib/dsme/heartbeat.so' in init) == native_timer and
            (b'MODE pulse=' in init) == native_timer, 'wrong heartbeat mode')
    if meta.get('heartbeat') and not compact:
        timer = 'lib/dsme/iphb.so' if native_timer else 'bin/heartbeat'
        require(meta.get('system_ui') and b'/dev/shm/iphb' in tree.resolve(timer),
                'heartbeat service missing')
    require(('bin/power-context' in tree.rows) == bool(meta.get('power_context')),
            'power context mode mismatch')
    if meta.get('power_context') and not compact:
        require(meta.get('system_ui'), 'ContextKit without System UI')
        for path, digest in {
              'lib/libcontextprovider.so.0': '2a410dac7435db5e79351a959087f6ead56d51ebba5c350bb70151a3270ca3bd',
              'lib/libcontextsubscriber.so.0': '5fbaa4d7822a5d30f4a9ce7db893167884246fa128c4ab16145409cab220451a',
              'usr/bin/update-contextkit-providers': 'a1e5f3ba808d0951560e554fabe59a716a73c1ad1dae7d63bdd944d9fb43fec5',
        }.items():
            require(sha(tree.resolve(path)) == digest, 'changed ContextKit '+path)
    for marker in (b'IDLE USB disconnected', b'IDLE Power key pressed', b'IDLE exit elapsed='):
        require((marker in init) == bool(meta.get('wait_on_usb')), 'power monitoring mode mismatch')
    with_charger = bool((meta.get('hardware') or {}).get('resident'))
    require((b'/qcom_smbx.ko' in init) == (b'/qcom-spmi-rradc.ko' in init) ==
            (with_charger or bool(meta.get('kernel_power'))), 'power driver mismatch')
    if 'charge_to' in meta and meta.get('wait_on_usb'):
        target = ('IDLE monitoring USB power target=%d\n' % meta['charge_to']).encode()
        require(target in init, 'charge target mismatch')
    lock = json.loads(Path(__file__).with_name('inputs.json').read_text())
    meta = _check_manifest(meta, init, lock)
    release = linux739.release_of(meta)
    desktop_compositor = bool((meta.get('hardware') or {}).get('mcompositor'))
    require((b'BOOT_FB activate=' in init) ==
            (release == linux739.RELEASE and desktop_compositor),
            'wrong RAM display activation path')
    import hot_modules
    hot_modules.verify(tree, meta, lock)
    import live_session
    live_session.verify_image(tree, meta, folder)
    import companion_link
    companion_link.verify_image(tree, meta, folder)
    import panel_dev
    panel_dev.verify_image(tree, meta)
    require(meta['retail_sha256'] == lock['retail_rootfs'], 'wrong PR1.3 source')
    state = meta.get('panel_state', False)
    require(type(state) is bool and (not state or panel), 'unexpected panel state module')
    ams = meta.get('ams641rw', False)
    require(type(ams) is bool and (not ams or state and meta.get('display_cycle') is False)
            and all((s in init) == ams for s in (
                b'/fajita_ams641rw.ko', b'DISPLAY_INIT driver=ams641rw ',
                b'/sys/module/fajita_ams641rw/parameters/prepared',
                b'/sys/module/fajita_ams641rw/parameters/enabled')),
            'wrong AMS641RW configuration')
    import hardware
    extra = meta.get('hardware')
    review = 'crash_review_utc' in meta
    require(all((token in init) == review for token in
                (b'/tmp/ramoops', b'PSTORE mounted=', b'PSTORE category=', b'%s-ramoops-%d')),
            'unannounced or incomplete crash review')
    if review:
        previous = meta['crash_review_utc']
        require(panel and ams and not standalone and extra is None and meta.get('system_ui') and
                type(previous) is int and 1325376000 <= previous <= 2147480000 and
                ('HARMATTAN_UTC='+str(previous)).encode() in init and
                not any(key in init for key in (b'/sys/class/block', b'/dev/block/', b'/bin/load-pack',
                                                 b'/bin/hardware', b'pmsg-ramoops')) and
                not {'bin/hardware', 'bin/load-pack', 'bin/rmtfs', 'bin/wpa_supplicant',
                     'etc/wpa.conf', 'bin/netbox', 'bin/web-read', 'boot'}.intersection(tree.rows) and
                not set(hardware.paths(True)).intersection(tree.rows), 'unexpected crash review image')
    require(extra is None or (panel and ams and meta.get('system_ui') and meta.get('power_context')
                               and (touch or retail_ui.mode(meta))), 'unexpected hardware extension')
    embedded = bool(extra and extra.get('embedded'))
    import transport_dev
    lock = transport_dev.with_driver(lock, meta.get('live_session', {}).get('mode'))
    bt_stack = upstart.bluetooth_jobs(meta)
    bluetooth = upstart.controller(meta)
    import bluetooth739
    daily_board = linux739.storage_board(meta) and meta['dtb_sha256'] == bluetooth739.PANEL
    packages.verify_payload(tree, lock, kernel[:-len(dtb)], dtb, meta.get('kernel_power'), state, ams,
                            extra is not None, bool(extra and extra.get('acoustic_check')), embedded=embedded,
                            resident=with_charger, desktop=retail_ui.mode(meta), trials=meta.get('module_trials'),
                            live_display=meta.get('live_session', {}).get('mode') == 'display',
                            panel_driver=meta.get('panel_driver', False), haptics=retail_ui.feedback.enabled(meta),
                            nl80211=meta.get('probe') == 'wlancond', bt_stack=bt_stack, bluetooth=bluetooth,
                            daily_board=daily_board, overlay='pr13_overlay' in meta)
    require(not standalone or (extra and meta['usb_id'] is None), 'incomplete standalone image')
    resources = meta.get('system_files')
    game = meta.get('angry_birds', False)
    board_check = dict(
        release=release, bt_stack=bt_stack, bluetooth=bluetooth, overlay='pr13_overlay' in meta,
        dtb=dtb, image=unpacked, ams=ams, panel_state=state,
        haptics=retail_ui.feedback.enabled(meta),
        kernel_power=bool(meta.get('kernel_power')), nl80211=meta.get('probe') == 'wlancond')
    late = hardware.verify(tree, folder, extra, lock.get('hardware'), standalone=standalone,
                           resources=resources, sources=meta['sources'], game=game,
                           upstart_feedback=upstart.feedback_pack(meta), live_icd=upstart.live_icd(meta), setup=meta.get("pr13_setup"),
                           board_check=board_check, archived_graphics=not llvm739.active(meta), overlay=compact) or {}
    if resources is not None:
        # Existing application checks inspect the filesystem seen by Home.
        # Reconstruct it only after checking the boot tree and entire pack.
        for name in resources:
            tree.file(name, late[name])
        require(resources == hardware.desktop_resources(tree, meta['sources'], game=game, setup=meta.get('pr13_setup')),
                'incomplete system resources')
    if 'pr13_setup' in meta and not compact:
        from core.pr13 import first_use
        require(bt_stack and first_use.LATE.keys() <= late.keys(), 'missing first-use extension')
        for name in first_use.LATE:
            tree.file(name, late[name], 0o755)
    upstart.verify(tree, meta)
    if 'pr13_overlay' in meta:
        upstart.verify_overlay_bindings(tree, late, daily=upstart.daily_desktop(meta),
                                        slide=meta.get('keyboard_slide', False))
    for name in (*angrybirds.LATE, *retail_ui.RESIDENT_LATE, CHINESE_IME):
        if name in late:
            tree.file(name, late[name], 0o755)
    copy = meta.get('rescue_copy')
    require(not (release == linux739.RELEASE and extra and extra.get('storage_survey') is True
                 and extra.get('desktop') is not True
                 and ('rescue_copy' not in meta or extra.get('boot_audit') is not True)),
            '7.3.9 non-desktop storage survey requires the rescue_copy marker and boot audit')
    require(('etc/rescue' in tree.rows) == ('rescue_copy' in meta or 'maintenance' in meta)
            and (b'RESCUE/4 ' in init) == ('rescue_copy' in meta)
            and ('rescue_copy' not in meta or (isinstance(copy, str) and re.fullmatch('[a-f0-9]{64}', copy)
                 and extra and extra.get('boot_audit') is True and meta['mode'] == 'panel'
                 and not extra['wifi'] and b'COPY COMPLETE' in init
                 and tree.resolve('etc/rescue') == (copy+'\n').encode()
                 and tree.rows['etc/rescue'].mode == 0o100600)), 'unexpected rescue copy')
    import commission
    commission.verify_tool(tree, meta)
    retail_ui.verify(tree, meta, samples=samples)
    if extra and extra.get('desktop') and not compact:
        verify_accents(tree, late, meta['sources'])
    if meta.get('desktop_check'):
        pixels.verify_guide(originals, late)
    require((b'Observed creation dates' in init) ==
            (release == linux739.RELEASE and bool(meta.get('desktop_check'))),
            'unexpected Gallery creation date check')
    if compact:
        reader = retail_ui.xsession.CHECK
        linux739.check_gallery_fixture(init, tree.resolve(reader) if reader in tree.rows else b'',
                                       ordered=bool(meta.get('desktop_check')), historical=True)
    import compositor
    compositor.verify(tree, meta)
    if retail_ui.mode(meta):
        retail_ui.xserver.verify(tree, meta, late)
    launcher.verify(tree, meta)
    angrybirds.verify_profile(tree, meta)
    terminal_app.verify(tree, meta)
    resident.verify(tree, meta)
    if extra:
        from build import context_provider, session_bus
        import message_bus
        ui = retail_ui.mode(meta)
        if ui and compact:
            retail_ui.xsession.verify_clients(tree, meta, late)
        elif ui:
            message_bus.verify(tree, meta)
            retail_ui.xsession.verify(tree, meta, late)
            retail_ui.xsession.verify_history(tree, meta, late)
            retail_ui.xsession.verify_search(tree, meta, late)
            retail_ui.xsession.verify_feeds(tree, meta, late)
            office.verify(tree, meta, late)
            video.verify(tree, meta, late)
            accounts.verify(tree, meta, late)
            mail.verify(tree, meta, late)
            sync.verify(tree, meta, late)
            share.verify(tree, meta, late)
            transfer.verify(tree, meta, late)
            appgles.verify(tree, meta, late)
            maps.verify(tree, meta, late)
            drive.verify(tree, meta, late)
        if ui:
            sensors.verify(tree, meta, late)
            retail_ui.pulse_service.verify(tree, meta, late)
            retail_ui.feedback.verify(tree, meta)
        provider = 'usr/share/contextkit/providers/fajita.context'
        require(tree.resolve(message_bus.SESSION if ui else 'etc/bus.conf') ==
                session_bus(True, ui, extended=extra.get('desktop'), settings=extra.get('wcn_settings') or extra.get('wcn739') in ('mobile', 'daily'),
                            game=game, terminal='meego_terminal' in meta, phone=extra.get('wcn739') in wcn739.HANDSET,
                            cell=meta.get('upstart') in upstart.CELL_MODES, setup=meta.get('pr13_setup'),
                            local_actions=meta.get('pr13_local_actions', False)) and
                (tree.resolve(provider) if provider in tree.rows else None) ==
                context_provider(extra['wifi'] and not (hardware.scan_mode(extra) or hardware.driver_mode(extra)
                                                        or hardware.connection_mode(extra)),
                                 bool(extra.get('mcompositor'))),
                'different session service policy')
        diagnostic = 'usr/bin/fajita-settings'
        entry = 'usr/share/applications/fajita-settings.desktop'
        require(all((name in tree.rows) != ui for name in (diagnostic, entry)) and
                (b'/usr/bin/fajita-settings' in init) != ui and
                (ui or (tree.resolve(entry) == hardware.launcher(meta.get('chinese')) and
                        b'/run/fajita' in tree.resolve(diagnostic))),
                'diagnostic UI in desktop or missing diagnostic client')
        if ui:
            startup_audio.verify(tree, late, overlay=compact)
            if startup_audio.stop_dispatch(init, tree.resolve('usr/lib/libfajita-mpi.so')):
                meta = meta | {'mpi_stop_dispatch': True}
            require((b'handle-expose' in tree.resolve('usr/lib/libfajita-mpi.so')) ==
                    (release == linux739.RELEASE), 'wrong startup movie adapter')
            require((b'AUDIO q6asm prepared=' in tree.resolve('bin/hardware')) ==
                    (release == linux739.RELEASE), 'wrong Q6ASM playback period')
            require((b'DSP accelerometer=input' in tree.resolve('bin/hardware')) ==
                    (release == linux739.RELEASE), 'wrong accelerometer setup')
        require(b'/run/fajita' in tree.resolve('bin/hardware') and
                (ui or b'libpulse-simple.so.0' in tree.resolve('bin/alert')) and
                b'libmpg123.so.0' in tree.resolve('bin/music'), 'missing hardware clients')
    verify_mode(tree, meta['run_id'], meta['usb_id'], meta['keyboard'], panel,
                standalone=standalone, ui_check=ui_check, companion_id=meta.get('companion_id'),
                web=(meta.get('hardware') or {}).get('wcn_web', False),
                settings_check=(meta.get('hardware') or {}).get('wcn_settings_check', False), overlay=compact)
    bridge = tree.resolve('bin/xbridge')
    require((b'WM KS ' in bridge) == meta.get('keyboard_bands', False),
            'wrong keyboard band observer')
    require((b'WM key_onset=' in bridge) == meta.get('keyboard_slide', False),
            'wrong keyboard first paint observer')
    require((b'WM ime_damage=' in bridge) == (release == linux739.RELEASE),
            'wrong input surface tracking')
    require((b'WM launch n=' in bridge) == (release == linux739.RELEASE),
            'wrong launch metrics')
    require((b'WM boost idle=' in bridge) == (release == linux739.RELEASE),
            'wrong boost governor')
    for marker in (b'WM key_clock=', b'WM key_reads=%u longest_us=%ld scenes=%u waits=%u'):
        require((marker in bridge) ==
                (release == linux739.RELEASE and bool(meta.get('desktop_check'))),
                'wrong keyboard observation clock')
    require(not check_shader or extra, 'shader comparison needs a hardware build')
    require(('frame_slots' not in meta or (extra and type(meta['frame_slots']) is int and
            meta['frame_slots'] == 2)) and (b'GPU queue=all slots=2 ' in bridge) == ('frame_slots' in meta),
            'unexpected display queue')
    compositor.verify_observer(bridge, meta)
    if extra:
        require((b'DISPLAY filter=bilinear8' in bridge) == meta.get('bilinear', False),
                'wrong display filter')
        check_scaler(bridge, compile_scaler(density=meta.get('probe') == 'density',
                                            bilinear=meta.get('bilinear', False),
                                            shared=bool(meta.get('screen_dma')),
                                            retina=meta.get('retina', False)) if check_shader else None,
                     compile_scaler('card') if check_shader and meta.get('card_filter') else None)
    state_path = b'/sys/module/fajita_panel_state/parameters/status'
    require((b'/fajita_panel_state.ko' in init) == state and
            all((state_path in program) == state for program in (init, bridge)),
            'panel state mode mismatch')
    recovery = meta.get('display_recovery', False)
    recommit = meta.get('display_recommit', False)
    desktop = retail_ui.mode(meta)
    require(not state or meta.get('display_recommit') is (not desktop), 'wrong panel recovery mode')
    require(type(recommit) is bool and (not recommit or recovery) and
            (b'DISPLAY_COMMIT status=' in bridge) == recommit and
            (b'DISPLAY_REWAKE down=' in bridge) == (recovery and not desktop and not recommit),
            'display commit mode mismatch')
    require(type(recovery) is bool and (not recovery or meta['mode'] in ('interactive', 'panel', 'standalone', 'ui-check')) and
            all((marker in bridge) == (recovery and not desktop) for marker in (
                b'WAKE_REQUEST n=', b'Volume keys', b'WAKE_KEY available=')) and
            all((marker in bridge) == recovery for marker in (
                b'/sys/class/backlight/ae94000.dsi.0/brightness', b'BRIGHTNESS phase=',
                b'REFRESH phase=')), 'display recovery mismatch')
    require((b'HOME flick dir=' in bridge) == bool(meta.get('shell_views')), 'view replay mismatch')
    if meta.get('composite'):
        native = bool(extra and extra.get('mcompositor'))
        if native and not compact:
            owner = tree.resolve(compositor.LIBRARY)
            require(b'XCompositeRedirectSubwindows' in owner and b'_NET_CLIENT_LIST_STACKING' in owner,
                    'wrong original window manager')
        require('xl/lib/libXcomposite.so.1' in tree.rows, 'missing XComposite library')
    if not compact and (meta.get('service_mapper') or session_services.MAPPER in tree.rows):
        require(sha(tree.resolve(session_services.MAPPER)) == session_services.INPUTS[session_services.MAPPER],
                'changed PR1.3 service mapper')
        require(sha(tree.resolve(session_services.MAPPER_SERVICE)) ==
                session_services.INPUTS[session_services.MAPPER_SERVICE],
                'unexpected service mapper configuration')
    required = RETAIL | (IME if meta['keyboard'] else {})
    if meta.get('qt_im_switcher'):
        require(meta['keyboard'], 'Qt input switcher without keyboard')
        required['usr/lib/qt4/plugins/inputmethods/libqimsw-multi.so'] = (
            'b7e1b0622b1669bb3e82e6fde9a6564271661acd8c324d11f5f14859db0fec86')
    require(not embedded, 'retired desktop target')
    require(all((name in tree.rows) == (bool(meta.get('organiser')) and not compact) for name in ORGANISER),
            'organiser mode mismatch')
    if meta.get('organiser'):
        require(meta.get('system_ui'), 'clock without time sample support')
        required.update(ORGANISER)
    zh = bool(meta.get('chinese'))
    require(all((name in tree.rows) == (zh and not compact) for name in CHINESE) and
            (b'zh_CN' in init) == zh and (b'zh_cn_pinyin.xml' in init) == zh,
            'Chinese mode mismatch')
    if zh:
        require(meta['keyboard'] and b'MHeiGB18030C-Medium' in tree.resolve('etc/fonts/fonts.conf')
                and b'zh_CN' in init, 'incomplete Chinese locale')
        required.update(CHINESE)
    if not compact:
        require(set(required) <= meta['sources'].keys(), 'missing factory source records')
        for name, digest in required.items():
            require(sha(tree.resolve(name)) == digest, 'original content changed '+name)
    for name, info in meta['sources'].items():
        require(sha(late[name] if name in late else tree.resolve(name)) == info['sha256'],
                'source mismatch '+name)
    if worker_reference:
        appgles.check_reference_base(meta)
        return meta, tree.resolve(compositor.WORKER)
    if clock_libs:
        require(meta.get('probe') and meta.get('trace_version') == 1 and
                'hot_time' not in meta and 'module_trials' not in meta and 'live_session' not in meta,
                'use an ordinary traced probe as the link base')
        return meta, {name: tree.resolve('lib/'+name) for name in hot_time.LIBS}
    references = ()
    if meta.get('motion_check'):
        references = (originals.resolve(compositor.SWIPE), originals.resolve(pixels.CLOSE_ICON),
                      pixels.menu_masks(originals), b'WM clock_target=' in bridge)
    return meta, references


def verify_accents(tree, late, sources):
    # Pin the sorted paths and contents of all 106 explicit PR1.3 overrides.
    # A missing stylesheet must not silently shrink the required image set.
    def read(name):
        return late[name] if name in late else tree.resolve(name)

    images = accent_images(sources, read)
    for name in images:
        require(name in sources and sources[name]['source'] == '/'+name, 'missing original accent '+name)
    records = ''.join(name+' '+sha(read(name))+'\n' for name in sorted(images))
    require(sha(records.encode('ascii')) == '51e8dd73816cf0b4c57a6348319587f0ffc3c8be612be5d19c914b183603c052',
            'changed PR1.3 app colour references or artwork')


def compare_retail(meta, rootfs):
    """Check records independently by pathname instead of the builder's inode map."""
    from image import file_sha, valid_name
    lock = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
    rootfs = rootfs.resolve(strict=True)
    require(file_sha(rootfs) == meta['retail_sha256'] == lock['retail_rootfs'],
            'wrong original rootfs')
    rows = sorted(meta['sources'].items())
    require(rows, 'empty factory source list')
    late = {}
    import overlay_boot
    if retail_ui.mode(meta) and not overlay_boot.compact(meta):
        import upstart
        late = (retail_ui.desktop_files(station_rom=wcn739.legacy_station(meta['hardware']),
                                        daily_zh=(upstart.live_icd(meta) or (upstart.wireless_desktop(meta) and
                                                  meta['hardware'].get('wcn739') == 'daily')) and meta.get('chinese'), upstart_feedback=upstart.feedback_pack(meta),
                                        setup=meta.get('pr13_setup'))
                if meta['hardware'].get('desktop') else retail_ui.LATE)
    entries = meta['entries'] | late | meta.get('system_files', {})
    requests = []
    for name, info in rows:
        origin = info['source']
        require(origin.startswith('/') and valid_name(origin[1:]) and
                valid_name(name) and entries[name]['sha256'] == info['sha256'],
                'invalid original source '+name)
        requests.append((origin, entries[name]['size']))
    digests = read_originals(rootfs, requests, hashes=True)
    for (name, info), digest in zip(rows, digests, strict=True):
        require(digest == info['sha256'], 'factory contents mismatch '+name)
    if 'pr13_overlay' in meta:
        import pr13_layer
        pr13_layer.verify_original(rootfs, meta)
    return len(rows)


def reverse_rgb(data, *, double=False, bilinear=False):
    """Validate the complete scanout before returning its logical RGB."""
    if bilinear:
        from bilinear import checked_source
        require(not double, 'unsupported bilinear 2x readback')
        return checked_source(data)
    raw = decode(data)
    stride = 3241
    require(not any(raw[:209*stride]) and not any(raw[2131*stride:]), 'pixels outside viewport')
    width, height = (960, 1708) if double else (480, 854)
    rows = bytearray()
    prior_y, previous = -1, None
    for row in range(1922):
        y = (2*row+1)*height//3844
        start = (row+209)*stride+1
        line = raw[start:start+3240]
        if y == prior_y:
            require(line == previous, 'different adjacent scanlines')
            continue
        require(y == prior_y+1, 'lost logical row')
        rows.extend(line)
        previous, prior_y = line, y
    require(len(rows) == 3240*height, 'incomplete logical image')
    # Nine panel columns map to four or eight logical ones. The same pattern
    # repeats exactly 120 times per line, so a strided slice visits one
    # channel of that column in every group, including the following lines.
    step = 3*(8 if double else 4)
    result = bytearray(width*height*3)
    prior_x = -1
    for column in range(9):
        x = (2*column+1)*width//2160
        for channel in range(3):
            samples = rows[3*column+channel::27]
            if x == prior_x:
                require(samples == result[3*x+channel::step], 'unmatched panel pixel')
            else:
                result[3*x+channel::step] = samples
        prior_x = x
    return bytes(result)


def fnv32(rgb):
    # X11 hashes one 0x00RRGGBB word per pixel. Pack all three channels
    # with strided copies so the inner loop needs no per-pixel unpacking.
    require(len(rgb) % 3 == 0, 'incomplete RGB pixel')
    packed = bytearray(len(rgb)//3*4)
    offsets = (2, 1, 0) if sys.byteorder == 'little' else (1, 2, 3)
    for channel, offset in enumerate(offsets):
        packed[offset::4] = rgb[channel::3]
    h = 2166136261
    for word in memoryview(packed).cast('I'):
        h = ((h ^ word)*16777619) & 0xffffffff
    return f'{h:08x}'


def inspect_capture(meta, session):
    require(meta['mode'] == 'diagnostic', 'interactive image has no USB reports')
    text = (session/'report.txt').read_text(errors='replace')
    require(text.startswith('HARMATTAN-RAM '+meta['run_id']+'\n'), 'stale report')
    records = re.findall(r'^FRAME (\d+) (\w+) role=(\w+) id=([0-9a-f]+) fnv=([0-9a-f]{8})$',
                         text, re.M)
    require(len(records) == len(list(session.glob('frame-*.png'))), 'frame log mismatch')
    frames = {}
    checksums = json.loads((session/'frames.json').read_bytes())
    for i, (number, label, role, window, digest) in enumerate(records):
        require(int(number) == i and label not in frames, 'wrong frame order')
        data = (session/f'frame-{i:02}.png').read_bytes()
        require(sha(data) == checksums.get(str(i)), 'capture digest mismatch '+label)
        rgb = reverse_rgb(data)
        require(fnv32(rgb) == digest, 'X11/readback mismatch '+label)
        frames[label] = dict(index=i, role=role, window=window, rgb=sha(rgb), png=sha(data))
        if meta.get('chinese') and label in GLYPHS:
            x, y, width, height, _ = GLYPHS[label]
            glyphs = b''.join(rgb[(row*480+x)*3:(row*480+x+width)*3]
                              for row in range(y, y+height))
            frames[label]['glyphs'] = sha(glyphs)
        if label in ('editor', 'typed') and meta.get('keyboard'):
            keys = struct.iter_unpack('BBB', rgb[555*1440:615*1440])
            dark, light = 0, 0
            for key in keys:
                dark += max(key) < 64
                light += min(key) >= 240
            frames[label].update(keys_dark=dark, keys_light=light)
        if label in ('calendar_setup', 'calendar') and meta.get('calendar_setup'):
            frames[label]['error_red'] = sum(c == (255,64,64) for c in struct.iter_unpack('BBB', rgb))
        if meta.get('system_ui'):
            # Compare the entire application to the independent reference with
            # its original black 36-row band. Validate the live provider below.
            size = 480*36*3
            frames[label].update(body=sha(bytes(size)+rgb[size:]),
                                 bar=sha(rgb[:size]), ink=sum(v != 0 for v in rgb[:size]))
            if role == 'home':
                right = b''.join(rgb[row*1440+960:(row+1)*1440] for row in range(36))
                left = b''.join(rgb[row*1440:row*1440+960] for row in range(36))
                frames[label].update(clock=sha(right),
                                     left=sum(any(c) for c in struct.iter_unpack('BBB', left)),
                                     right=sum(any(c) for c in struct.iter_unpack('BBB', right)))
    require(len(checksums) == len(frames), 'extra capture digests')
    return text, frames


def check_power(meta, text):
    stats = re.findall(r'^POWER bq27411-\d+ capacity=(\d+) voltage_uV=(\d+) current_uA=(-?\d+) '
                       r'temp_dC=(-?\d+) status=(.+)$', text, re.M)
    require(len(stats) >= 2, 'insufficient real battery samples')
    target = meta.get('charge_to', 9)
    if 'pr13_overlay' in meta:
        # The overlay starts its buses *after* both transfers. The board
        # already samples and enforces power from CORE through bridge exit.
        require(text.count('\nCORE=PASS\n') == 1, 'missing overlay power boundary')
        active = text.split('\nCORE=PASS', 1)[1]
        require(0 <= active.find('\nPOWER bq27411-') < active.find('\nPACK ready\n') <
                active.find('\nSESSION_BUS=PASS\n') < active.find('\nMODE desktop=ready\n') <
                active.rfind('\nPOWER bq27411-') and 'POWER no valid battery reading' not in active,
                'missing bracketing overlay battery samples')
    else:
        active = text.split('SESSION_BUS=PASS\n', 1)[-1]
    samples = re.findall(r'^POWER bq27411-\d+ capacity=(\d+) voltage_uV=(\d+) current_uA=-?\d+ '
                         r'temp_dC=(-?\d+) status=.+$', active, re.M)
    if 'pr13_overlay' in meta:
        require(len(samples) == active.count('\nPOWER bq27411-'), 'malformed overlay battery sample')
    require(len(samples) >= 2 and int(samples[0][0]) >= target and
            all(9 <= int(capacity) <= 100 and 3500000 <= int(volts) <= 4500000 and
                50 <= int(temp) < 420 for capacity,volts,temp in samples), 'unsafe session reading')
    if meta.get('wait_on_usb') and int(stats[0][0]) < target:
        require(re.search(r'^IDLE exit elapsed=\d+ permit=1$', text, re.M), 'charging wait failed')
        if meta.get('kernel_power'):
            require('SUPPLY pmi8998-charger online=1 status=Charging health=Good ' in text and
                    any(int(s[2]) > 0 and s[4] == 'Charging' for s in stats),
                    'no matched charging evidence')


def check_processes(meta, text):
    expected = {'Calc':('calc', 'libmeegotouchcore'), 'Notes':('notes', 'libminputcontext')}
    if meta.get('keyboard'):
        expected['IME'] = ('meego-im-uiserver', 'libmeego-keyboard')
    if meta.get('process_owners'):
        expected['Home'] = ('meegotouchhome', 'libmeegotouchhome')
        if meta.get('system_ui'):
            expected['SystemUI'] = ('sysuid', 'libmeegotouchcore')
        if meta.get('organiser'):
            expected.update(Clock=('clock','libclockwidgets'),Calendar=('organiser','liborganiser'))
    pids = set()
    for role, (exe, lib) in expected.items():
        mapped = int(role != 'Notes' or meta.get('keyboard', False))
        hits = re.findall(rf'^PROCESS {role} /usr/bin/{exe} pid=(\d+) QtGui=1 {lib}={mapped} '
                          r'emulation=0$', text, re.M)
        require(len(hits) == 1 and int(hits[0]) > 1 and hits[0] not in pids, 'process mismatch '+role)
        pids.add(hits[0])
        if meta.get('process_owners'):
            require(f'OWNER {role} pid={hits[0]} uid=1000 gid=1000\n' in text, 'owner mismatch '+role)
        if role == 'Home' and meta.get('touch_context'):
            require(f'PROCESS Touch /usr/bin/meegotouchhome pid={hits[0]} QtGui=1 '
                    'libfajitatouch=1 emulation=0\n' in text and
                    f'OWNER Touch pid={hits[0]} uid=1000 gid=1000\n' in text and
                    'TOUCH_BRIDGE ready\n' in text, 'no touch context in Home')
        if role == 'IME' and meta.get('single_pointer'):
            require(f'[OK] Maliit owner rc=0\n{hits[0]}\n' in text and
                    '[OK] Single pointer rc=0\n' in text and
                    '[OK] GConf multitouch rc=0\nfalse\n' in text, 'wrong keyboard owner or mode')
        if role == 'SystemUI':
            require(f'System UI pid={hits[0]}\n' in text, 'unexpected System UI process')


def check_typed(text, frames):
    block = text.split('FRAME 7 editor ', 1)[-1].split('FRAME 8 typed ', 1)[0]
    owners = re.findall(r'^EDITOR keyboard=([a-f0-9]+)$', block, re.M)
    require(len(owners) == 1 and int(owners[0], 16) and
            f'IME_FOCUS active={frames["editor"]["window"]} ' in block, 'wrong Notes focus')
    target = owners[0]
    require(target != frames['editor']['window'] and 'IME_REGION 0 536 480 318\n' in block,
            'invalid keyboard shape')
    taps = re.findall(r'^REPLAY tap (\d+) (\d+)\nTAP_TARGET ([a-f0-9]+) mask=([a-f0-9]+) '
                      r'keyboard=([a-f0-9]+)$', block, re.M)
    expected = [(str(x), '580', target, '100', target) for x in (456, 408, 168, 216)]
    require(taps == expected and block.count('REPLAY tap ') == 4 and
            'REPLAY onscreen P o r t\n' in block and 'undrawn probe' not in text,
            'keyboard taps missed Maliit')
    require(frames['editor']['keys_dark'] > 18000 and frames['editor']['keys_light'] > 300,
            'no visible keys on the panel')


def check_status(text, frames):
    started = re.findall(r'^System UI pid=(\d+)$', text, re.M)
    owner = re.findall(r'^\[OK\] Status bar owner rc=0\n(\d+)\n', text, re.M)
    handle = re.findall(r'^\[OK\] Status bar pixmap rc=0\n(\d+)\n', text, re.M)
    records = re.findall(r'^STATUS window=([0-9a-f]+) pixmap=([0-9a-f]+) '
                         r'size=(\d+)x(\d+) depth=(\d+)$', text, re.M)
    require(len(started) == 1 and int(started[0]) > 1 and started == owner and
            'EXIT System UI=' not in text, 'no matching real System UI owner')
    require(len(records) == 2 and len(set(records)) == 1 and len(handle) == 1 and
            'STATUS absent' not in text, 'inconsistent status provider')
    w, p, width, height, depth = records[0]
    require(int(w, 16) and int(p, 16) == int(handle[0]) != 0 and
            480 <= int(width) <= 1024 and int(height) == 72 and int(depth) in (24, 32),
            'status pixmap or geometry mismatch')
    clock = re.findall(r'^CLOCK source=host sample=(\d+) realtime=(\d+)$', text, re.M)
    require(len(clock) == 1 and 1325376000 <= int(clock[0][0]) <= 2147480000 and
            0 <= int(clock[0][1])-int(clock[0][0]) < 2, 'unverified wall time')
    require(all(frames[k]['ink'] >= 40 for k in ('home','final_home')), 'empty status bar')


def check_clock(text, frames, full_minute):
    uid = re.findall(r'^System UI pid=(\d+)$', text, re.M)
    require(len(uid) == 1 and 'TIMER ready uid=1000\n' in text and
            f'WAIT pid={uid[0]} ' in text and 'EXIT Heartbeat=' not in text, 'timer unavailable')
    sample = re.findall(r'^STATUS_INK row=1 left=(\d+) right=(\d+) extra=0$', text, re.M)
    require(len(sample) == 2, 'missing portrait status samples')
    for key, (left, right) in zip(('home','final_home'),sample):
        require(int(left) == frames[key]['left'] >= 40 and
                int(right) == frames[key]['right'] >= 40,
                'status pixmap and panel do not match '+key)
    if full_minute:
        require(f'WAKE pid={uid[0]} ' in text and
                len({f['clock'] for f in frames.values() if 'clock' in f}) >= 2,
                'no minute change in the active status bar')


def check_display_cycle(text):
    """The sysfs defaults can describe an active display even while it is dark."""
    rows = re.findall(r'^DISPLAY_CYCLE .+$', text, re.M)
    require(len(rows) == 1 and
            re.fullmatch(r'DISPLAY_CYCLE down=0 off=1 up=0 on=1 elapsed=[1-9]\d*', rows[0])
            and int(rows[0].split('=')[-1]) >= 460, 'no confirmed display off/on cycle')
    prior, _, after = text.partition(rows[0])
    require('display=msmdrmfb\n' in prior and 'fb0=1080,2340\n' in prior and
            'DEVICES_SAMPLED\n' in after and 'DISPLAY stride=' not in prior and
            'Display power sequence was not confirmed' not in text, 'display cycle out of order')


def check_recovery(text, updates, *, recommit=False, desktop=False):
    """Check paired driver requests and forced copies, never physical luminance."""
    events = [line for line in text.splitlines() if line.startswith((
        'WAKE_KEY ', 'PRESENT updates=1 ', 'WAKE_REQUEST ', 'DISPLAY_REWAKE ',
        'DISPLAY_COMMIT ', 'BRIGHTNESS ', 'REFRESH ', 'END '))]
    def take(pattern):
        match = events and re.fullmatch(pattern, events[0])
        require(match, 'incomplete or failed recovery step '+pattern.split()[0])
        events.pop(0)
        return tuple(map(int, match.groups()))

    if not desktop:
        take('WAKE_KEY available=1')
    take(r'PRESENT updates=1 contacts=\d+')
    previous = 1
    last_age = 0
    def repaint(phase, level, minimum):
        nonlocal previous, last_age
        age, = take(rf'BRIGHTNESS phase={phase} target={level} status=0 age=(\d+)')
        frame, content = take(rf'REFRESH phase={phase} updates=(\d+) content=([01])')
        require(max(minimum, last_age) <= age and previous < frame <= updates,
                'recovery timing or frame count mismatch')
        require(phase == 'first' or content, 'dark rendered frame after refresh')
        previous, last_age = frame, age

    repaint('first', 480, 350)
    repaint('settled', 512, 1900)
    manual = 0
    earliest = last_age
    while not desktop and events and events[0].startswith('WAKE_REQUEST '):
        manual += 1
        age, = take(rf'WAKE_REQUEST n={manual} age=(\d+)')
        require(manual <= 3 and age >= max(earliest, last_age),
                'unexpected display wake request')
        if recommit:
            committed, = take(r'DISPLAY_COMMIT status=0 age=(\d+)')
            require(committed >= age, 'premature display commit')
            repaint('manual', 480, committed)
            earliest = last_age + 3500
            repaint('restored', 512, last_age + 450)
        else:
            elapsed, = take(r'DISPLAY_REWAKE down=0 off=1 up=0 on=1 elapsed=(\d+)')
            require(elapsed >= 850, 'manual wake too short')
            repaint('manual', 512, age + elapsed)
            earliest = age + elapsed + 3500
    require(len(events) == 1 and events[0].startswith('END '), 'unexpected display recovery events')
    return manual


def check_display_init(text, *, fb_activate=False):
    """Check direct hardware bring-up, distinct from the legacy FBIOBLANK workaround."""
    require('DISPLAY_CYCLE ' not in text and 'First prepare!' not in text and
            'samsung_s6e3fc2x01_probe' not in text, 'unexpected legacy panel path')
    driver = 'module /fajita_ams641rw.ko loaded\n'
    status = 'DISPLAY_INIT driver=ams641rw bound=1 prepared=1 enabled=1 active=1\n'
    require(text.count('module /fajita_ams641rw.ko ') == 1 and
            text.count('DISPLAY_INIT ') == 1, 'ambiguous AMS641RW setup')
    fb = re.findall(r'^BOOT_FB (.*)$', text, re.M)
    if fb_activate:
        require(fb in (['activate=0 active=1'], ['already_active=1']) and
                0 <= text.find(driver) < text.find('BOOT_FB ') < text.find('BOOT_LOGO readback=1 ') <
                text.find('fb0=1080,2340\n'), 'invalid RAM framebuffer activation')
    else:
        require(not fb, 'unexpected RAM framebuffer activation')
    for item in (driver, 'fb0=1080,2340\n', 'display=msmdrmfb\n', 'PANEL_REPORT phase=boot ',
                 status, 'module /fajita_panel_state.ko loaded\n', 'DCS phase=online ',
                 'DEVICES_SAMPLED\n', 'DISPLAY stride='):
        _, found, text = text.partition(item)
        require(found, 'missing or out-of-order AMS641RW setup '+item.strip())


def dcs_readings(text, manual, *, ams=False, revisions=0, warm=False, driver=0):
    """Decode panel responses separately from cached backlight class values."""
    module = 'module /fajita_panel_state.ko loaded\n'
    require(text.count(module) == 1 and text.count('module /fajita_panel_state.ko ') == 1,
            'no matching DCS module')
    rows = []
    for line in text.splitlines():
        if not line.startswith('DCS '):
            continue
        m = re.fullmatch(r'DCS phase=([a-z]+) seq=(\d+) mode=(-?\d+) control=(-?\d+) level=(-?\d+)', line)
        require(m, 'missing or malformed panel reading '+line[:48])
        seq, mode, control, level = map(int, m.groups()[1:])
        require(1 <= seq <= 32 and -4095 <= mode <= 255 and -4095 <= control <= 255
                and -4095 <= level <= 65535, 'panel reading outside DCS range')
        rows.append(dict(seq=seq, phase=m[1], mode=mode, control=control, level=level))
    # The bridge log and init snapshots can be delivered out of order.
    rows.sort(key=lambda x: x['seq'])
    phases = [x['phase'] for x in rows]
    initial = (['online', 'warm'] if warm else ['online']) if ams else ['before', 'after']
    require([x['seq'] for x in rows] == list(range(1, len(rows)+1)) and
            phases[:len(initial)] == initial and
            [p for p in phases if p in ('home', 'end')] == ['home', 'end'] and
            [p for p in phases if p not in ('home', 'end')] ==
            initial + ['first', 'settled'] + ['manual', 'restored'] * manual + ['revision', 'baseline'] * revisions
            + ['driver'] * driver,
            'missing, repeated or out-of-order DCS sample')
    if ams:
        require(text.index(module) < text.index('DCS phase=online ') < text.index('DEVICES_SAMPLED\n'),
                'DCS reading outside initial setup')
    else:
        require(text.index(module) < text.index('DCS phase=before ') < text.index('DISPLAY_CYCLE ')
                < text.index('DCS phase=after ') < text.index('DEVICES_SAMPLED\n'),
                'DCS samples do not bracket the display cycle')
    return rows


def check_ams_readings(rows, levels=(), *, desk=False):
    """Require unambiguous hardware responses. These do not measure emitted light."""
    expected = {'first': 480, 'manual': 480, 'settled': 512, 'restored': 512, 'online': 512,
                'revision': 384, 'baseline': 384, 'warm': 512, 'driver': 384}
    if desk:
        del expected['driver']
    for row in rows:
        phase = row['phase']
        require(min(row['mode'], row['control'], row['level']) >= 0,
                'failed DCS read at '+phase)
        require(row['mode'] & 0x7c == 0x1c and row['control'] & 0x20,
                'panel not in normal display mode at '+phase)
        # Init snapshots may run during either leg of a requested repaint.
        require(row['level'] in ((expected[phase],) if phase in expected else (480, 512, *levels)),
                'unexpected DCS brightness at '+phase)


def check_dpu(text):
    """One SDM845 DSI encoder per snapshot. The counter is not an FPS measurement."""
    chunks = re.split(r'^PANEL_REPORT phase=', text, flags=re.M)
    require([s.split()[0] for s in chunks[1:] if s.strip()] == ['boot', 'home', 'live', 'live', 'end']
            and text.count('DISPLAY_DPU ') == 5, 'missing display controller snapshots')
    vsync = []
    for block in chunks[1:]:
        rows = re.findall(r'^DISPLAY_DPU intf=1 vsync=(\d+) underrun=0 timeout=0$', block, re.M)
        require(len(rows) == 1, 'display encoder missing or reporting errors')
        vsync.append(int(rows[0]))
    require(vsync == sorted(vsync) and vsync[-1] > vsync[0], 'no display encoder progress')
    return vsync


def check_paired_request(meta, build, request, text, *, expected_ab=None):
    """Check identity and clock even if the phone never returned to fastboot."""
    import clock_image
    from paired_boot import AB_KEYS, validate_ab, validate_phone
    utc = request['host_utc']
    require(request['run_id'] == meta['run_id'] and
            request['sha256'] == meta['sha256'] and
            request['boot_sha256'] == sha(clock_image.stamp((build/'boot.img').read_bytes(), utc)),
            'mismatched paired image or UTC sample')
    samples = re.findall(r'^CLOCK source=host sample=(\d+) realtime=(\d+)$', text, re.M)
    require(len(samples) == 1 and int(samples[0][0]) == utc and utc <= int(samples[0][1]) <= utc + 2,
            'unmatched clock in report')
    ab = {key: request['before'].get(key) for key in AB_KEYS}
    validate_ab(ab)
    require(expected_ab is None or ab == expected_ab, 'survey and paired profile have different A/B states')
    validate_phone({'ab': ab}, request['before'])
    return ab


def check_paired_return(meta, build, session, *, expected_ab=None):
    """Tie the report to the one-use boot header and the two fastboot snapshots."""
    from paired_boot import validate_phone
    request = json.loads((session/'request.json').read_bytes())
    returned = json.loads((session/'return.json').read_bytes())
    text = (session/'report.txt').read_text(errors='replace')
    ab = check_paired_request(meta, build, request, text, expected_ab=expected_ab)
    duration = 120 if 'crash_review_utc' in meta else meta['hardware']['seconds']
    transfer = 0
    if 'pr13_layer' in meta:
        import pr13_layer
        transfer = pr13_layer.receipt(text, meta) // 1000
        duration += transfer
    duration += retail_ui.boot_allowance(meta)
    minimum = duration
    if 'probe' in meta:
        import probes
        minimum = probes.completion(meta, text) // 1000 + transfer
    require(returned['image'] == meta['sha256'] and request['before'] == returned['before'] and
            type(returned['elapsed']) is int and
            minimum <= returned['elapsed'] <= duration + 75,
            'unexpected boot duration or initial state')
    validate_phone({'ab': ab}, returned['after'])
    return dict(elapsed=returned['elapsed'], slots_unchanged=True,
                battery_mv=[int(returned[k]['battery-voltage']) for k in ('before', 'after')])


def check_crash_review(text):
    """Validate fixed counters. A successful check can still find no retained record."""
    labels = set(('kernel panic oops abort watchdog memory smmu scm remote modem rmtfs ipa qrtr wifi '
                  'msa board firmware gpu fence regulator ecc haptics spmi vibraprobe vibrastop '
                  'forcefeedback evdev pidone').split())
    rows = [row for row in text.splitlines() if row.startswith('PSTORE ')]
    require(rows and not re.search(r'^(?:HARDWARE |PACK |MODEM[_ ]|WIFI[_ ]|WLAN[_ ]|USB_NET |STORAGE )', text, re.M),
            'missing or mixed crash review')
    summary = re.fullmatch(r'PSTORE mounted=1 opened=1 records=(\d{1,2}) errors=(\d{1,2}) detached=1', rows[-1])
    require(summary, 'ramoops inventory unavailable')
    records = {}
    record = None
    for row in rows[:-1]:
        header = re.fullmatch(r'PSTORE record=(console|dmesg) index=(\d{1,2}) '
                              r'clock=(unknown|different|matched) lines=(\d{1,6})', row)
        if header:
            kind, index, clock, lines = header.groups()
            name = kind+'-'+index
            require(name not in records and 0 <= int(index) < (1 if kind == 'console' else 16)
                    and int(lines) <= 260*1024, 'invalid or repeated previous record')
            record = dict(clock=clock, lines=int(lines), categories={})
            records[name] = record
            continue
        hit = re.fullmatch(r'PSTORE category=([a-z]+) count=(\d{1,6}) errors=(\d{1,6})', row)
        require(hit and record and record['clock'] != 'different' and hit[1] in labels and
                hit[1] not in record['categories'] and 0 < int(hit[2]) <= record['lines'] and
                int(hit[3]) <= int(hit[2]), 'invalid previous-boot counters')
        record['categories'][hit[1]] = dict(lines=int(hit[2]), error_lines=int(hit[3]))
    require(len(records) == int(summary[1]) and len(records)+int(summary[2]) <= 17,
            'inconsistent previous-boot inventory')
    return dict(records=records, unreadable=int(summary[2]))


def check_timeline(session, info=None, *, early_cell=False, transfer_ms=0):
    """Verify host arrival times against the exact successive USB prefixes."""
    data = (session/'report.txt').read_bytes()
    elapsed, end = 0, 0
    times = []
    for row in (session/'timeline.jsonl').read_text().splitlines():
        item = json.loads(row)
        require(isinstance(item, dict) and set(item) == {'ms', 'size', 'sha256'}
                and type(item['ms']) is int and item['ms'] >= elapsed
                and type(item['size']) is int and end < item['size'] <= len(data)
                and data[item['size']-1] == 10
                and item['sha256'] == sha(data[:item['size']]), 'invalid radio timeline')
        elapsed, end = item['ms'], item['size']
        times.append((elapsed, end))
    require(times and end == len(data), 'incomplete radio timeline')
    if info is not None:
        # An end-of-run dump or two copies of the final state cannot prove
        # that we observed the window live. Compare intervals, not epochs.
        samples = []
        offset = 0
        connection = info.get('wifi_connection_only')
        scan = info.get('scan_recheck') or connection
        driver = info.get('wifi_driver_only') or scan or info.get('wcn739') in wcn739.DRIVERS
        station = info.get('wcn739') == 'station'
        lease_samples = []
        link = rb'carrier=1 ipv4=1' if connection else rb'carrier=0'
        modules = []
        post_scan = []
        sample = rb'^WLAN monitor down=1 ms=(\d+)$' if driver else (
            rb'^MODEM (?:monitor |preflight host=)[^\n]* ms=(\d+)$')
        for ms, size in times:
            chunk = data[offset:size]
            if driver:
                for match in re.finditer(rb'^WLAN (inserting|inserted)=([1-7])$', chunk, re.M):
                    modules.append((match[1], int(match[2]), ms))
            if scan:
                for match in re.finditer(rb'^WIFI monitor '+link+rb' ms=(\d+)$', chunk, re.M):
                    post_scan.append((ms, int(match[1])))
            for match in re.finditer(sample, chunk, re.M):
                samples.append((ms, int(match[1])))
            if station:
                for match in re.finditer(rb'^WCN_LINK state=(idle|up|carrier|lease) ms=(\d+)$', chunk, re.M):
                    samples.append((ms, int(match[2])))
                    if match[1] == b'lease':
                        lease_samples.append(ms)
            offset = size
        if driver:
            # A completion and the next start can share a USB prefix.
            # Each start must reach the host before its own completion.
            expected = [(event, i) for i in range(1, 8) for event in (b'inserting', b'inserted')]
            require([(event, i) for event, i, ms in modules] == expected and
                    all(a[2] < b[2] for a, b in zip(modules[::2], modules[1::2])) and
                    samples and modules[-1][2] < samples[0][0], 'incomplete live driver timeline')
        seconds = info['seconds']
        if scan:
            require(len(samples) == 4 and samples[0][1] == 0 and samples[-1][1] >= 30000 and
                    all(abs(host-samples[0][0]-device) <= 5000 for host, device in samples) and
                    all(a[0] < b[0] for a, b in zip(samples, samples[1:])) and
                    post_scan and samples[-1][0] < post_scan[0][0], 'incomplete pre-scan timeline')
            samples = post_scan
        if connection or station:
            # A lease seen only in the final transfer is not live coverage.
            marker = b'\nVIEWER_EXIT='
            exit_at = data.find(marker)
            require(exit_at >= 0, 'missing connection timeline exit')
            exit_ms = next(ms for ms, size in times if size >= exit_at + len(marker))
            require(samples and samples[-1][0] < exit_ms, 'late connection timeline')
        minimum = 60000 if driver else 30000 if info.get('modem_check') == 'power' else (seconds-60)*1000

        def received(marker):
            line = b'\n'+marker+b'\n'
            require(data.count(line) == 1, 'missing or duplicate radio milestone')
            end = data.index(line)+len(line)
            return next(ms for ms, size in times if size >= end)

        stage = info.get('wcn739')
        if station:
            owners = received(b'WCN_STA owners=1')
            client = received(b'WCN_STA client=1')
            request = received(b'WCN_STA request=1')
            connected = received(b'WCN_STA connected=1')
            last = received(b'WCN_STA owners=2')
            if info.get('wcn_target_check'):
                matches = re.findall(rb'^WCN_STA target=[12] band=[25]$', data, re.M)
                require(lease_samples and len(matches) == 2 and connected <= received(matches[0]) < connected + 5000 and
                        last < received(matches[1]) < lease_samples[-1] and
                        63500 <= received(matches[1])-received(matches[0]) <= 70500,
                        'missing live nl80211 identity checks')
            require(received(b'WCN_DAEMON owner=2') < owners <= received(b'WCN_STA input=1') < client
                    <= received(b'WCN_STA iap=1') <= request <= connected and 58000 <= last-connected <= 68000 and
                    lease_samples and request <= lease_samples[0] and lease_samples[-1]-lease_samples[0] >= 58000
                    and last < lease_samples[-1], 'incomplete live original IAP or lease evidence')
        if info.get('wcn_web'):
            import wcn_station
            require(station and info.get('wcn_target_check') and lease_samples, 'wrong public station role')
            wcn_station.web_timeline(data, times, seconds, lease_samples[0], connected)
        if info.get('wcn_interactive'):
            import wcn_station
            require(station and info.get('wcn_target_check') and lease_samples, 'wrong interactive station role')
            wcn_station.interactive_timeline(data, times, lease_samples, connected)
        if stage in wcn739.POWERED:
            if stage in wcn739.MODEM_ONLY or stage in wcn739.DIRECT:
                begin = received(b'MODEM awaiting=host')
                grant = received(b'MODEM requested=host')
                require(0 <= grant-begin <= 5000, 'missing live WCN739 modem authorization')
            else:
                # Up to 90 seconds are reserved for the local key chord.
                if not driver:
                    minimum = 120000
                begin = received(b'MODEM confirm=volume-keys')
                grant = received(b'MODEM confirmed=volume-keys')
                require(1000 <= grant-begin <= 91000, 'missing live WCN739 confirmation')
            before = received(b'MODEM services=1 recovery=disabled')
            started = received(b'MODEM started=1')
            ready = b'MODEM ready=1 ipa=1' + (b'' if driver else b' link_down=1')
            suffix = b'' if stage in wcn739.MODEM_ONLY else b' wlfw=1'
            if stage in wcn739.CELLULAR_WLAN:
                suffix = b' wlfw=1' if stage == 'daily' else b' wlfw=1 wlan_down=1'
                loaded = [received(f'WLAN {event}={i}'.encode()) for i in range(1, 8)
                          for event in ('inserting', 'inserted')]
                require(samples and started < loaded[0] and loaded == sorted(loaded) and loaded[-1] < samples[0][0],
                        'missing live mobile WLAN load')
            handshake = received(ready + suffix)
            require(grant < before <= started < handshake and samples and handshake <= samples[0][0],
                    'incomplete live MSS handshake')
            if stage == 'daily':
                import baseband
                baseband.daily_timeline(received, samples, report=data, absent=b'\nBASEBAND cellular=absent\n' in data)
                if b'\nSERVING ' in data:
                    import upstart
                    upstart.serving_timeline(data, received, samples[0][0])
            elif stage in wcn739.OBSERVERS:
                import baseband
                baseband.check_live(data, received, samples, early_cell=early_cell, activation=stage in wcn739.PROVISIONING,
                                    rf=info.get('baseband_rf', False), online=stage in wcn739.ONLINE,
                                    cellular=stage in wcn739.DATA, extra_ms=(seconds - wcn739.STAGES["baseband"])*1000)
                if b'\nSERVING ' in data:
                    import upstart
                    require(stage == 'online', 'unexpected serving system feed')
                    upstart.serving_timeline(data, received, samples[0][0], early_cell=early_cell)
            if driver:
                start = received(b'WCN_DAEMON started=1')
                first, second = (received(b'WCN_DAEMON owner='+n) for n in (b'1', b'2'))
                require(handshake <= modules[0][2] and len(samples) >= 8 and samples[6][0] <= start
                        and 2000 <= first-start <= 9000 and 28000 <= second-first <= 37000 and second < samples[-1][0],
                        'missing live PR1.3 wlancond owner checks')
        origin = 0
        if early_cell:
            import baseband
            origin = baseband.desktop_origin(data)
        # The listener starts before the layer transfer. Its measured
        # duration precedes the entire protected radio observation window.
        require(type(transfer_ms) is int and transfer_ms >= 0 and
                (not transfer_ms or (stage == 'daily' and samples and transfer_ms < samples[0][0])),
                'unexpected radio transfer interval')
        require(samples and samples[0][1] == 0 and
                minimum <= samples[-1][1]-origin <= seconds*1000 and
                0 <= elapsed-samples[-1][0] <= 15000 and
                seconds*1000 <= elapsed-transfer_ms <= (seconds+38)*1000 and
                all(abs(host-samples[0][0]-device) <= 5000 for host, device in samples) and
                all(a[0] < b[0] for a, b in zip(samples, samples[1:])),
                'missing live coverage in radio timeline')
    return times


def check_station_stop(meta, folder, *, expected_ab):
    """Classify the original listener's controlled exit before a list.

    This is never a successful connection or a full-duration return.
    Only the old event parser can enter this specific evidence path.
    """
    import hardware
    from paired_boot import validate_phone
    info = meta['hardware']
    require(hardware.connection_mode(info) and not hardware.guarded_connection(info),
            'expected the archived station listener')
    session = folder/'status'
    data = (session/'report.txt').read_bytes()
    text = data.decode('utf-8', errors='replace')
    end = 'Early return: modem observation stopped\n'
    require(data.startswith(('HARMATTAN-RAM '+meta['run_id']+'\n').encode()) and len(data) < 49152 and
            b'\0' not in data and text.count('\nHARDWARE ') == text.count('\nPACK ready\n') == 1 and
            text.endswith('WIFI failed=8\n'+end) and text.count('Early return:') == 1 and
            '\nHARDWARE session=600 wifi=1\nPACK ready\nWIFI_TEST connection=1 guarded=1\n' in text and
            re.findall(r'^WIFI_TEST (.*)$', text, re.M) == ['connection=1 guarded=1'] and
            re.findall(r'^WIFI (.*)$', text, re.M) ==
            ['station=starting', 'supplicant=1 scan=started', 'failed=8'] and
            re.findall(r'^PACK result=(.*)$', text, re.M) == ['0'] and
            json.loads((session/'frames.json').read_bytes()) == {} and not any(session.glob('*.png')) and
            not re.search(r'^(?:EXIT (?:hardware|reader-check|bridge)=|GPU display_error=|DISPLAY_KERNEL .*ERROR|'
                          r'REPLAY |FRAME |USB_NET |WLAN_TEST |MODEM_TEST |PSTORE |VIEWER_EXIT=|END |'
                          r'DRIVER .*?(?:crashes|fatal|load_errors|errno|reset|auth|timeouts)=[1-9])', text, re.M),
            'expected a single controlled station event stop before selection')
    check_power(meta, text)
    check_display_init(text)
    hardware.check_driver_start(text.removesuffix(end), scan=True)
    request = json.loads((session/'request.json').read_bytes())
    ab = check_paired_request(meta, folder, request, text, expected_ab=expected_ab)
    returned = json.loads((session/'return.json').read_bytes())
    validate_phone({'ab': ab}, returned['after'])
    elapsed = returned['elapsed']
    times = check_timeline(session)

    def received(line):
        marker = ('\n'+line+'\n').encode()
        at = data.find(marker)
        require(at >= 0, 'missing station stop milestone')
        return next(ms for ms, size in times if size >= at+len(marker))

    for i in range(1, 8):
        require(received(f'WLAN inserting={i}') < received(f'WLAN inserted={i}'), 'missing live loading report')
    down = [(received(line), int(ms)) for line, ms in re.findall(r'^(WLAN monitor down=1 ms=(\d+))$', text, re.M)]
    start = received('WIFI supplicant=1 scan=started')
    last = times[-1][0]
    require(len(down) == 4 and received('WLAN inserted=7') < down[0][0] and
            all(a[0] < b[0] for a, b in zip(down, down[1:])) and
            all(abs(t-down[0][0]-ms) <= 5000 for t, ms in down) and
            down[-1][0] < start < received('WIFI failed=8') <= last <= start+20000 and
            returned['image'] == meta['sha256'] and request['before'] == returned['before'] and
            type(elapsed) is int and elapsed < info['seconds'] and 0 <= elapsed*1000-last <= 35000,
            'incomplete station stop timeline or return')
    return request['host_utc'] + elapsed


def check_expired_timeline(session, text):
    """Only a full, journaled desktop whose first touch was too late can qualify."""
    times = check_timeline(session)
    data = text.encode()
    require(data == (session/'report.txt').read_bytes() and times[0][0] < 30000 and
            300000 <= times[-1][0] <= 338000 and
            all(b[0]-a[0] <= 60000 for a, b in zip(times, times[1:])),
            'incomplete expired scan timeline')

    def first(marker):
        offset = data.find(marker)
        require(offset >= 0, 'missing expired scan milestone')
        return next(ms for ms, size in times if size >= offset+len(marker))

    display = first(b'\nDISPLAY stride=')
    touch = first(b'\nCONTACT ')
    require('\nCONTACT count=1 ready=1\n' in text and
            160000 <= touch-display < 300000 and touch < first(b'\nVIEWER_EXIT=finished\n') and
            295000 <= times[-1][0]-display <= 315000, 'first touch must follow the confirmation deadline')
    return len(times)


def check_panel(meta, session, *, samples=None, threads=None, motion=None, live_key=None):
    """Validate the driver's sequence. Visibility still needs a person looking at the panel."""
    return _panel(meta, session, expired_scan=False, samples=samples, threads=threads, motion=motion, live_key=live_key)


def check_expired_scan(meta, session):
    """Review a missed local confirmation. Never accept it as radio evidence."""
    import hardware
    require(hardware.guarded_scan(meta.get('hardware') or {}), 'expected a guarded passive scan')
    result = _panel(meta, session, expired_scan=True)
    require(not result['kernel_errors'] and result['hardware'].get('expired_scan') is True,
            'invalid expired scan report')


def _panel(meta, session, *, expired_scan, samples=None, threads=None, motion=None, live_key=None):
    release = linux739.release_of(meta)
    ams = meta.get('ams641rw', False)
    require(meta['mode'] in ('panel', 'ui-check') and type(ams) is bool and
            meta.get('display_cycle') is (not ams) and (not ams or meta.get('panel_state') is True)
            and (not meta.get('panel_state') or (meta.get('display_recovery') is True
                                                  and meta.get('display_recommit') is (not retail_ui.mode(meta)))),
            'missing display fix')
    report = (session/'report.txt').read_bytes()
    limit = report_limit(meta.get('workload'), motion=meta.get('motion_check') and meta['mode'] == 'ui-check',
                         modem_jobs=modem_report(meta),
                         ui=wide_ui_report(meta), web=(meta.get('hardware') or {}).get('wcn_web'),
                         interactive=interactive_report(meta.get('hardware') or {}))
    require(len(report) < limit and b'\0' not in report, 'invalid panel report')
    text = report.decode(errors='replace')
    import pr13_layer
    transfer_ms = pr13_layer.receipt(text, meta) or 0
    import overlay_boot
    if overlay_boot.compact(meta):
        overlay_boot.check_qt(text)
    import upstart
    require(text.startswith('HARMATTAN-RAM '+meta['run_id']+'\n'), 'wrong panel run')
    if meta['mode'] == 'ui-check':
        # A stopped script may never request the module snapshot. Report
        # the failed action before diagnosing the missing service receipts.
        retail_ui.check_replay_progress(text)
    upstart_info = upstart.receipt(text, meta)
    if meta['mode'] == 'ui-check':
        check_ui_report_space(report, limit)
    elif (meta.get('hardware') or {}).get('wcn739') == 'mobile' and not wcn739.mobile_live(
            'mobile', meta['hardware']['seconds']):
        import baseband
        baseband.check_frames(session, meta.get('bilinear', False))
    elif not any((meta.get('hardware') or {}).get(k) for k in ('wcn_web', 'wcn_settings_check')):
        require(json.loads((session/'frames.json').read_bytes()) == {} and
                not any(session.glob('frame-*.png')), 'unexpected screenshots')
    require(not any(item in text for item in ('REPLAY ', 'FRAME ', '---PNG ', 'Early return:',
                                             'N00_NOTES_COUNT', 'Frame readback failed',
                                             'Failed to initialize panel')), 'unsuitable panel run')
    require(('\nPSTORE ' in text) == ('crash_review_utc' in meta), 'unexpected crash review mode')
    if (meta.get('hardware') or {}).get('wifi_connection_only'):
        from hardware import check_connection_report
        check_connection_report(text)
    if not expired_scan and (meta.get('hardware') or {}).get('wifi_scan_only'):
        # Identify the explicit failure before secondary truncation symptoms
        # such as missing power samples or a missing normal desktop exit.
        from hardware import check_scan_report, guarded_scan
        check_scan_report(text, guarded=guarded_scan(meta['hardware']))
    check_power(meta, text)
    if ams:
        desktop_compositor = bool((meta.get('hardware') or {}).get('mcompositor'))
        check_display_init(text, fb_activate=release == linux739.RELEASE and desktop_compositor)
    else:
        check_display_cycle(text)
    for item in (linux739.banner(meta),
                 'CORE=PASS\n', 'SESSION_BUS=PASS\n', 'INPUT Synaptics S3706B',
                 'DISPLAY stride=4352 view=1080x1922 y=209\n', 'PRESENT updates=1 contacts=',
                 'EXIT bridge=0\n', 'VIEWER_EXIT=finished\n'):
        require(item in text, 'missing panel record '+item.strip())
    boot, mark, rest = text.partition('PANEL_REPORT phase=home ')
    require(mark and 'PANEL_REPORT phase=boot ' in boot and
            ('DISPLAY_INIT ' in boot if ams else
             'First prepare!' in boot and 'DISPLAY_CYCLE ' in boot), 'no matching pre-UI trace')
    home = rest.split('PANEL_REPORT phase=', 1)[0]
    for item in ('card0-DSI-1/enabled=enabled', 'card0-DSI-1/dpms=On',
                 'card0-DSI-1/status=connected', 'card0-DSI-1/modes=1080x2340',
                 'DRM0 active=1', 'ae94000.dsi.0/bl_power=0'):
        require(item+'\n' in home, 'missing active panel field '+item)
    require(re.search(r'ae94000\.dsi\.0/actual_brightness=[1-9]\d*\n', home),
            'no nonzero display brightness')
    if not ams:
        for event in ('First prepare!', 'samsung_s6e3fc2x01_disable', 'samsung_s6e3fc2x01_prepare'):
            _, match, home = home.partition(event)
            require(match, 'no driver reinitialization '+event)
    rows = re.findall(r'^END status=0 updates=([1-9]\d*) touch=(\d+) swipes=(\d+) '
                      r'cancelled=\d+ errors=0$', text, re.M)
    require(len(rows) == 1 and len(re.findall('^END ', text, re.M)) == 1, 'incomplete bridge report')
    updates, touches, swipes = map(int, rows[0])
    logged = list(map(int, re.findall(r'^CONTACT count=(\d+) ready=[01]$', text, re.M)))
    if meta.get('hardware'):
        expected = (list(range(1, min(touches, 10)+1)) + list(range(20, min(touches, 1000)+1, 10)) +
                    list(range(1250, min(touches, 20000)+1, 250)))
        require(logged == expected, 'inconsistent physical touch count')
    else:
        require(len(logged) == min(touches, 10) + max(0, touches//10-1) and
                all(n == (i if i <= 10 else (i-9)*10) for i, n in enumerate(logged, 1)),
                'inconsistent physical touch count')
    warnings = sorted(set(re.findall(r'^DISPLAY_KERNEL .*?(\*ERROR\* .+)$', text, re.M)))
    result = dict(updates=updates, contacts=touches, swipes=swipes, kernel_errors=warnings)
    if meta['mode'] == 'ui-check':
        require(not touches, 'unexpected input during UI check')
    stream = performance.checked(meta, session, text)
    if stream:
        result['performance'] = stream.summary()
        if samples is not None:
            samples.extend(stream.rows)
        if threads is not None and stream.threads:
            threads.extend(stream.threads.rows)
    windows = workload.checked(meta, text, updates)
    actions = thread_metrics.action_counters(meta, text, windows)
    if actions:
        result['performance']['action_threads'] = actions
    if windows:
        result['performance']['workloads'] = windows
    filtered = meta.get('bilinear', False)
    check_queue = release == linux739.RELEASE
    events = [] if check_queue or 'module_trials' in meta or 'live_session' in meta else None
    phone_trace = None
    # Bind Phone's handoff to the same validated events as the queue and
    # startup checks. Graphics recovery must validate after its swap count.
    if (check_queue and meta.get('trace_version') == 2 and
            not (upstart_info and upstart_info.get('graphics_recovery')) and
            (meta.get('desktop_check') or probe_groups.checks_phone_window(meta.get('probe')))):
        import replay_trace
        result['ui_trace'] = replay_trace.check(session, text, version=2, retain=events)
        phone_trace = events
    if retail_ui.mode(meta):
        require(text.splitlines().count('DISPLAY filter=bilinear8') == int(filtered),
                'unexpected display filter report')
        require(re.findall(r'^Power key available=(.*)$', text, re.M) == ['1'], 'missing power key device')
        if meta['hardware'].get('desktop'):
            services = upstart.desktop_service_report(text, upstart_info)
            retail_ui.check_desktop_services(services, fixtures=bool(meta.get('apps_check')))
            retail_ui.check_mode_services(text)
        if meta['mode'] == 'ui-check':
            game = meta.get('angry_birds', False)
            terminal = 'meego_terminal' in meta
            overlay = overlay_boot.compact(meta)
            if overlay:
                retail_ui.check_lock_decoder(text)
            if 'probe' in meta:
                import probes
                result['retail_ui'] = probes.check_session(session, text, meta, phone_trace=phone_trace)
            elif meta.get('power_check'):
                import power_replay
                result['retail_ui'] = power_replay.check_session(
                    session, text, game=game, terminal=terminal, bilinear=filtered, overlay='pr13_overlay' in meta)
            elif meta.get('motion_check'):
                import motion_replay
                require(motion is not None, 'missing verified Swipe reference')
                result['retail_ui'] = motion_replay.check_session(
                    session, text, motion, game=game, terminal=terminal, bilinear=filtered,
                    configured=upstart_info is not None, transfer_ms=transfer_ms, overlay=overlay)
            elif meta.get('apps_check'):
                import apps_replay
                result['retail_ui'] = apps_replay.check_session(
                    session, text, game=game, terminal=terminal, bilinear=filtered,
                    configured=upstart_info is not None, transfer_ms=transfer_ms, overlay=overlay)
            elif meta.get('desktop_check'):
                import desktop_replay
                require(text.count('WM KS ') == (3 if meta.get('keyboard_bands') else 0),
                        'wrong number of keyboard bands')
                result['retail_ui'] = desktop_replay.check_session(
                    session, text, game=game, terminal=terminal, bilinear=filtered,
                    configured=upstart_info is not None, transfer_ms=transfer_ms, overlay=overlay,
                    phone_trace=phone_trace, slide=meta.get('keyboard_slide', False))
                if release == linux739.RELEASE and not meta.get('keyboard_slide'):
                    linux739.check_keyboard_clock(text)
            else:
                result['retail_ui'] = retail_ui.check_session(
                    session, text, bilinear=filtered, configured=upstart_info is not None, overlay=overlay)
        else:
            require('UI_TEST ' not in text and 'UI_CHECK ' not in text, 'unexpected UI replay')
            result['retail_ui'] = retail_ui.check_locks(text)
    if (meta.get('hardware') or {}).get('mcompositor'):
        import compositor
        import desktop
        import message_bus
        result['retail_ui']['compositor'] = compositor.check_runtime(
            text, meta['mode'] == 'ui-check', recovery=meta.get('upstart') in upstart.GRAPHICS_RECOVERY)
        result['retail_ui']['launcher'] = launcher.check_runtime(text, meta)
        result['retail_ui']['battery'] = retail_ui.check_battery(text)
        result['retail_ui']['audio'] = retail_ui.pulse_service.check_runtime(text, overlay='pr13_overlay' in meta)
        result['retail_ui']['audio']['startup_frames'] = startup_audio.check_playback(text)
        if release == linux739.RELEASE:
            if meta['mode'] == 'ui-check' and not meta['hardware'].get('resident'):
                linux739.check_ram_transfer(text, desktop=bool(meta.get('desktop_check')), overlay='pr13_overlay' in meta)
            linux739.check_playback(text)
            linux739.check_sensor_order(text)
            linux739.check_movie_sink(text)
            linux739.check_ime_damage(text, desktop=bool(meta.get('desktop_check')))
            linux739.check_launch_metrics(text)
            linux739.check_boost(text, replay=(meta['mode'] == 'ui-check'),
                                 standby_only=meta.get('power_check') and meta.get('pr13_setup') == 'configured')
        if 'pr13_overlay' in meta:
            animation = startup_audio.check_overlay_animation(
                text, replay=meta['mode'] == 'ui-check', panel_lifecycle=upstart.offline_panel_lifecycle(meta),
                preview=upstart.resident_desktop(meta))
        else:
            animation = startup_audio.check_animation(
                text, dispatched=meta.get('mpi_stop_dispatch', False), supervised=meta.get('upstart') in upstart.SHELL_MODES,
                first_boot=bool(meta.get('pr13_setup')))
        result['retail_ui']['startup_animation'] = animation
        result['retail_ui']['system_info'] = retail_ui.check_system_info(text)
        haptics = retail_ui.feedback.enabled(meta)
        result['retail_ui']['buses'] = message_bus.check_runtime(
            text, sound=upstart.supervised_audio(meta), haptics=haptics, fresh=meta.get('pr13_setup') == 'fresh',
            overlay='pr13_overlay' in meta,
            activation=upstart.session_activation(meta), desktop_replay=bool(meta.get('desktop_check')))
        if upstart_info is not None:
            result['retail_ui']['upstart'] = upstart_info
        retail_ui.xsession.check_search_peer(text, query=meta.get('probe') == 'search')
        result['retail_ui']['xsession'] = retail_ui.xsession.check_runtime(
            text, replay=bool(meta.get('desktop_check')), history=meta.get('probe') == 'history',
            local_actions=meta.get('probe') == 'local_actions')
        if haptics:
            result['retail_ui']['feedback'] = retail_ui.feedback.check_runtime(
                text, sound=upstart.supervised_audio(meta), manual=meta.get('feedback_test', False), desktop=meta.get('feedback', False),
                overlay='pr13_overlay' in meta,
                upstart_owner=upstart_info['feedback_owner'] if upstart_info is not None else None)
        result['retail_ui']['sensors'] = sensors.check_runtime(
            text, lock_probe='lock' in probe_groups.interactions(meta.get('probe')))
        photos = desktop.check_index(text, meta)
        if photos is not None:
            if release == linux739.RELEASE:
                linux739.check_photo_dates(text, ordered=overlay_boot.compact(meta))
            result['retail_ui']['indexed_photos'] = photos
    if 'hot_time' in meta:
        import hot_time
        result['hot_time'] = hot_time.check(meta, text)
    else:
        require('\nHOT ' not in text, 'unexpected RAM clock trial')
    if 'trace_version' in meta:
        import replay_trace
        restart = (result['retail_ui']['compositor'] if upstart_info and upstart_info.get('graphics_recovery')
                   else None)
        if phone_trace is None:
            result['ui_trace'] = replay_trace.check(session, text, version=meta['trace_version'], retain=events,
                                                    restart=restart)
        if meta.get('motion_check'):
            motion_replay.check_clock_target(text, events, required=motion.clock_target)
        if retail_ui.configured_replay(meta):
            upstart.check_replay_start(text, events)
            if overlay_boot.compact(meta) and retail_ui.replay_case(meta) == 'settings':
                retail_ui.check_scroll_intervals(text, events)
        if meta.get('upstart') in ('policy', 'ohm', 'fifo', 'cell', 'hal', 'networks') and meta.get('probe') == 'history':
            upstart.check_phone_handoff(text, events)
        if meta.get('upstart') in ('fifo', 'cell', 'hal', 'networks') and meta.get('probe') == 'media':
            gallery = result['retail_ui']['media']['gallery']
            gallery['foreground_us'] = pr13_layer.gallery_windows(text, events)
        if check_queue:
            linux739.check_read_queue(events)
    else:
        require('UI_TRACE ' not in text and not (session/'trace.bin').exists(), 'unexpected UI trace')
    if meta.get('panel_driver'):
        import panel_dev
        result['panel_driver'] = panel_dev.check(text, meta.get('panel_cycle', False),
                                                 'live_session' in meta)
    else:
        require(not re.search(r'^PANEL_EPOCHS ', text, re.M), 'unexpected panel history')
    if 'module_trials' in meta:
        import hot_modules
        result['module_trials'] = hot_modules.check(meta['module_trials'], text, events)
    else:
        require(not re.search(r'^KMOD ', text, re.M), 'unexpected RAM module trial')
    session_mode = meta.get('live_session', {}).get('mode')
    if session_mode not in ('desk', 'driver'):
        require(not re.search(r'^DRIVER_REV ', text, re.M), 'unexpected driver change')
    import transport_dev
    if session_mode not in transport_dev.MODULES:
        require(not re.search(r'^TRANSPORT ', text, re.M), 'unexpected transport evidence')
    if session_mode != 'desk':
        require(not re.search(r'^DRIVER_(?:DESK|PAGE|END) ', text, re.M), 'unexpected driver desktop')
    if 'live_session' in meta:
        import live_session
        result['live_session'] = live_session.check(meta['live_session'], live_key, session, text, events,
                                                    meta.get('driver_cycle', False))
    else:
        require(not re.search(r'^(?:LIVE|MODULE|BACKLIGHT) ', text, re.M) and not (session/'window.json').exists(), 'unexpected live data')
    cards = retail_ui.card_counts(meta, text)
    if cards is not None:
        result['retail_ui']['cards'] = cards
        if stream:
            result['performance']['cards'] = cards
    if 'crash_review_utc' in meta:
        result['crash_review'] = check_crash_review(text)
    import hardware
    info = meta.get('hardware') or {}
    driver = hardware.driver_mode(info) or hardware.guarded_scan(info) or hardware.connection_mode(info)
    if wcn739.paired_stage(info) or hardware.host_check(meta) or driver or (session/'timeline.jsonl').exists():
        require(driver or wcn739.paired_stage(info) or info.get('modem_check'), 'unexpected radio timeline')
        if expired_scan:
            result['radio_reports'] = check_expired_timeline(session, text)
        else:
            radio_times = check_timeline(session, info, early_cell=meta.get('upstart') in upstart.EARLY_CELL,
                                         transfer_ms=transfer_ms)
            result['radio_reports'] = len(radio_times)
            if info.get('wcn739') == 'daily':
                import baseband
                result['daily_startup_ms'] = baseband.daily_startup_ms(report, radio_times)
                if (('pr13_overlay' in meta or 'usr/share/telepathy/clients/Messaging.client' in meta.get('sources', {})) and
                        b'\nBASEBAND cellular=' not in report):
                    result['sms'] = baseband.check_sms(text)
            if info.get('wcn_settings_check'):
                import wcn_ui
                result['wlan_settings'] = wcn_ui.check_frames(session, text, bilinear=filtered)
            if info.get('wcn_web'):
                import wcn_station
                result['web'] = wcn_station.check_frames(
                    session, text, qt_check='bin/wcn-qt' in meta['entries'], bilinear=filtered)
                result['web']['standby'] = wcn_station.standby_results(report, radio_times)
    if meta.get('display_recovery'):
        result['manual_wakes'] = check_recovery(text, updates, desktop=retail_ui.mode(meta),
                                                 recommit=meta.get('display_recommit', False))
    if meta.get('panel_state'):
        count = sum(r.get('target') == 'backlight' for r in result.get('live_session', ()))
        versions = sum(r.get('target') == 'driver' for r in result.get('live_session', ()))
        result['dcs'] = dcs_readings(text, result['manual_wakes'], ams=ams, revisions=count,
                                     warm=meta.get('panel_cycle', False), driver=2*versions+1 if versions else 0)
        if count or versions:
            require(result['dcs'][-1]['phase'] == 'end' and
                    (result['dcs'][-1]['level'] == 384 or session_mode == 'desk' and
                     result['dcs'][-1]['level'] == result['panel_driver'][-1]['level']),
                    'missing final baseline backlight reply')
        result['dpu_vsync'] = check_dpu(text)
        if ams:
            levels = []
            if meta.get('hardware'):
                for line in re.findall('^LIGHT .+$', text, re.M):
                    target = re.fullmatch(r'LIGHT target=(128|256|384|512|640) status=0', line)
                    require(target, 'unexpected brightness change')
                    levels.append(int(target[1]))
                result['brightness_targets'] = levels
            check_ams_readings(result['dcs'], levels, desk=session_mode == 'desk')
        if meta.get('hardware'):
            from receiver import hardware_ending
            require(hardware_ending(text.encode()) == 'completed', 'unfinished hardware session')
            result['hardware'] = hardware.observations(text, meta['hardware'], updates, expired_scan=expired_scan,
                                                       early_cell=meta.get('upstart') in upstart.EARLY_CELL)
            if 'pr13_overlay' in meta:
                # The old worker wrote AUDIO arm32 on child exit. The
                # retail job instead supplies the player's loaded Pulse
                # plugin, the first PCM drain and the kernel exit status.
                startup = result['retail_ui']['startup_animation']
                result['hardware'].update(arm32_client=0 < startup['pcm_frames'] <= result['hardware']['pcm_active_frames'],
                                          arm32_evidence='MProgressIndicator')
            if session_mode == 'desk':
                require(result['hardware']['presentation']['checks'] >= 4 + 2*len(result['live_session']),
                        'missing interactive page checks')
            if session_mode == 'driver' or session_mode in transport_dev.MODULES:
                require(result['hardware']['presentation']['checks'] == 11 + 2*len(result['live_session']),
                        'missing driver page checks')
            require(not re.search(r'^GPU layers', text, re.M),
                    'unexpected layer evidence')
            if meta.get('frame_slots'):
                hw = result['hardware']
                timing = hw.get('presentation', {})
                require(timing, 'missing frame timing for queued presentation')
                timing['queue'] = frame_time.queue_observations(text, timing, hw['turnip_frames'])
                inputs = frame_time.screen_sources(text, hw, timing['checks'], enabled='screen_dma' in meta,
                                                   replay=meta['mode'] == 'ui-check')
                if inputs:
                    timing['screen_dma'] = inputs
                    if upstart_info and upstart_info.get('graphics_recovery'):
                        graphics = result['retail_ui']['compositor']
                        require(inputs['published'] >= graphics['swaps_at_least'] +
                                graphics['before_restart']['swaps_at_least'],
                                'replacement renderer did not publish to Xorg')
                if meta.get('trace_version') == 2:
                    replay_trace.check_timing(events, timing)
                if meta.get('page_flip'):
                    direct = hw['turnip_frames'] if 'scanout_targets' in meta else None
                    timing['scanout'] = frame_time.page_flips(text, updates, timing['checks'], direct_frames=direct)
                    if meta.get('motion_check'):
                        motion_replay.check_timing(timing, result['retail_ui'])
                tests = re.findall(r'^GPU offscreen=(.*)$', text, re.M)
                offscreen = meta.get('card_filter') and meta['mode'] == 'ui-check' and not hw['cpu_fallback']
                targets = meta.get('scanout_targets', 2)
                require(tests == ([f'{targets} scale=1 compare=exact'] if offscreen else []),
                        'wrong offscreen comparison evidence')
                if offscreen:
                    timing['offscreen_verified'] = targets
                if stream:
                    result['performance']['presentation'] = timing
            else:
                require(not re.search(r'^GPU queue', text, re.M), 'unannounced display queue')
    else:
        require(not re.search(r'^(DCS |DISPLAY_DPU |module /fajita_panel_state\.ko )', text, re.M),
                'unexpected panel probe')
    return result


def check_run(meta, text, frames):
    if meta.get('display_cycle'):
        check_display_cycle(text)
    views = meta.get('shell_views', False)
    field = 'body' if meta.get('system_ui') else 'rgb'
    expected = ['home', 'zero', 'five', 'swiping', 'return', 'resume', 'notes', 'editor',
                'typed', 'saved', 'home_after_notes', 'reopen_notes', 'final_home']
    if views:
        expected += ['task_view', 'selected', 'task_return', 'launcher', 'events', 'launcher_again']
    swipes = 5 if views else 4
    if meta.get('organiser'):
        expected += ['clock', 'after_clock']
        if meta.get('calendar_setup'):
            expected.append('calendar_setup')
        expected += ['calendar', 'after_calendar']
        swipes += 2
    if meta.get('chinese'):
        expected += ['notes_again','layout_en','layout_zh','candidates','committed','saved_zh',
                     'exit_home']
        swipes += 1
    if meta.get('app_cycle'):
        expected += ['before_close','dropping','closed','cold_calc','cycle_home']
        swipes += 1
    for tag in (linux739.banner(meta), 'CORE=PASS',
                'HARMATTAN_ARM64_EXEC_OK', 'HARMATTAN_ARM32_EXEC_OK', 'PR13_BusyBox_42',
                'retail libc=2.10.1 Qt=4.7.4 pointer=4', 'thread=ok', 'HARMATTAN_QTCORE_OK',
                '[OK] GConf theme rc=0\nblanco', '[OK] PR1.3 services rc=0',
                'SESSION_BUS=PASS', 'DISPLAY stride=4352 view=1080x1922 y=209',
                'INPUT Synaptics S3706B', 'EXIT bridge=0', 'VIEWER_EXIT=finished',
                'CALC_RESTORED same_id=1 ', 'NOTES_RESTORED same_id=1',
                f'REPLAY completed images={len(expected)}\n', 'END status=0',
                f'touch=0 swipes={swipes} cancelled=0 errors=0',
                'REPLAY tap 240 680', 'REPLAY tap 380 330', 'REPLAY tap 380 680', 'REPLAY tap 380 790',
                'PROCESS Calc /usr/bin/calc ', 'PROCESS Notes /usr/bin/notes '):
        require(tag in text, 'missing '+tag)
    require('REPLAY failure' not in text and 'X_ERROR' not in text and 'Early return' not in text,
            'runtime failure')
    require(list(frames) == expected, 'incomplete sequence')
    check_power(meta, text)
    check_processes(meta, text)
    if meta.get('power_context'):
        matches = re.findall(r'^CONTEXT verified capacity=(\d+) charging=([01])$',text,re.M)
        require('[OK] ContextKit directory rc=0' in text and '[OK] ContextKit subscriber rc=0' in text
                and len(matches) == 1 and f'PROVIDER capacity={matches[0][0]} charging={matches[0][1]}' in text,
                'no confirmed live battery subscription')
    if meta.get('service_mapper'):
        require('[OK] PR1.3 service mapper rc=0' in text and 'com.nokia.MServiceFw\n' in text,
                'service mapper missing')
    if meta.get('composite'):
        require(re.search(r'^COMPOSITE [0-9]+\.[0-9]+ automatic$', text, re.M) and
                'CLIENTS count=3 ' in text, 'missing XComposite or client list')
    for role, names in [('home', ['home','return','home_after_notes','final_home']),
                        ('calc', ['zero','five','swiping','resume']),
                        ('notes', ['notes','editor','typed','saved','reopen_notes'])]:
        ids = {frames[n]['window'] for n in names}
        require(len(ids) == 1 and '0' not in ids and all(frames[n]['role'] == role for n in names),
                'window not preserved '+role)
    if meta.get('system_ui'):
        check_status(text, frames)
        if meta.get('heartbeat'):
            check_clock(text, frames, bool(views and meta.get('calendar_setup')))
    else:
        require('CALC_RESTORED same_id=1 same_pixels=1' in text, 'calculator changed on restore')
    require(frames['zero'][field] == ZERO and frames['five'][field] == frames['resume'][field] == FIVE,
            'incorrect calculator pixels')
    require(len({frames[n][field] for n in ['home','return','home_after_notes','final_home']}) == 1,
            'Home pixels changed')
    require(frames['swiping'][field] not in (FIVE, frames['home'][field]), 'no in-progress swipe')
    require(len({frames[n][field] for n in ('notes','editor','typed','saved')}) == 4, 'no Notes change')
    if meta['keyboard']:
        for marker in ('REPLAY onscreen P o r t', 'libmeego-keyboard=1', 'libminputcontext=1',
                       '[OK] Maliit on bus rc=0', 'PROCESS IME /usr/bin/meego-im-uiserver '):
            require(marker in text, 'missing IME proof '+marker)
        require('hardware-key alternative' not in text, 'unexpected hardware key events')
        if meta.get('single_pointer'):
            check_typed(text, frames)
    rows = re.findall(r'^N00_NOTES_TEXT_HEX ([0-9A-F]+)$', text, re.M)
    count = 2 if meta.get('chinese') else 1
    require(f'N00_NOTES_COUNT {count}\n' in text and len(rows) == count and
            bytes.fromhex(rows[0]) in (b'Port', b'port'), 'unexpected Notes database contents')
    if meta.get('chinese'):
        require(bytes.fromhex(rows[1]) == '你好'.encode(), 'wrong Chinese note')
        check_chinese(text, frames, field)
    if views:
        check_views(text, frames, field)
    if meta.get('app_cycle'):
        check_cycle(text, frames, field)
    if meta.get('organiser'):
        for key, role, name, lib in (('clock','clock','Clock','libclockwidgets'),
                                     ('calendar','organiser','Calendar','liborganiser')):
            pattern = rf'^PROCESS {name} /usr/bin/{role} pid=\d+ QtGui=1 {lib}=1 emulation=0$'
            require(re.search(pattern,text,re.M), 'missing process proof '+name)
            f = frames[key]
            require(f['role'] == role and f['window'] != '0' and f[field] != frames['home'][field],
                    'no application window '+name)
            after = frames['after_'+key]
            require(after['window'] == frames['home']['window'] and
                    after['role'] == 'home' and after[field] == frames['home'][field],
                    'Home not restored after '+name)
        require('CLIENTS count=5 ' in text, 'not all four applications remained mapped')
        if meta.get('calendar_setup'):
            setup, month = frames['calendar_setup'], frames['calendar']
            require(max(setup['error_red'], month['error_red']) < 2000, 'missing Calendar texture')
            require(setup['window'] == month['window'] and setup['role'] == 'organiser' and
                    setup[field] != month[field] and 'REPLAY tap 240 748\n' in text,
                    'Calendar setup did not advance')


def check_cycle(text, frames, field):
    home, old = frames['home'], frames['five']
    for label in ('closed','cycle_home'):
        frame = frames[label]
        require(frame['role'] == 'home' and frame['window'] == home['window'] and
                frame[field] == home[field], 'missing Home in '+label)
    for label in ('before_close','dropping'):
        frame = frames[label]
        require(frame['role'] == 'calc' and frame['window'] == old['window'], 'wrong close target')
    new = frames['cold_calc']
    require(frames['before_close'][field] == FIVE and
            frames['dropping'][field] not in (ZERO, FIVE, home[field]) and
            new['role'] == 'calc' and int(new['window'],16) and new[field] == ZERO,
            'incorrect Calculator pixels during close or relaunch')
    # X11 can recycle an ID when a client disconnects. Require a fresh
    # process in addition to a withdrawn window and a new launcher request.
    pids = re.findall(r'Launch /usr/bin/calc pid=(\d+)\n', text)
    require(len(set(pids)) == len(pids) == 2 and min(map(int, pids)) > 1,
            'expected two Calculator processes')
    evidence = (f"CYCLE original pid={pids[0]} id={old['window']}\n", ' dropping role=calc ',
                f"CLOSE request id={old['window']}\n", f"DISMISS calc id={old['window']} dy=",
                ' closed role=home ', 'CYCLE launcher ready elapsed=', 'CYCLE withdrawn=1 exited=1\n',
                ' cold_calc role=calc ',
                f"CYCLE reopened pid={pids[1]} id={new['window']}\n", ' cycle_home role=home ',
                f'PROCESS Calc /usr/bin/calc pid={pids[1]} ')
    pos = 0
    for marker in evidence:
        at = text.find(marker, pos)
        require(at >= 0, 'missing or out of order '+marker.strip())
        pos = at + len(marker)
    require(text.count('CLOSE request id=') == 1 and text.count('DISMISS ') == 1,
            'unexpected close requests')
    start = text.split('CYCLE withdrawn=1 exited=1\n', 1)[1]
    block = start.split(' cold_calc role=', 1)[0]
    taps = re.findall(r'^REPLAY tap (\d+) 100\nTAP_TARGET ([0-9a-f]+) mask=100 keyboard=0$',
                      block, re.M)
    require(len(taps) == 1 and block.count('REPLAY tap ') == 1 and
            taps[0][1] == home['window'] and
            text.split(' zero role=calc ',1)[0].count('REPLAY tap '+taps[0][0]+' 100\n') == 1,
            'relaunch must use one tap on the original Home icon')


def check_chinese(text, frames, field):
    for marker in ('[OK] Set Chinese rc=0', '[OK] GConf locale rc=0\nzh\n',
                   '[OK] GConf dates rc=0\nzh_CN\n',
                   '[OK] Dual layout rc=0', '[OK] GConf Pinyin rc=0\n'
                   '[libmeego-keyboard.so,en_gb.xml,libmeego-keyboard.so,zh_cn_pinyin.xml]',
                   '[OK] Current layout rc=0\n[libmeego-keyboard.so,zh_cn_pinyin.xml]',
                   'REPLAY pinyin n i h a o'):
        require(marker in text, 'missing locale proof '+marker)
    ime = re.findall(r'^PROCESS IME /usr/bin/meego-im-uiserver pid=(\d+) ', text, re.M)
    require(len(ime) == 1 and f'PROCESS Pinyin /usr/bin/meego-im-uiserver pid={ime[0]} '
            'QtGui=1 libmeegosogou=1 emulation=0\n' in text and
            f'OWNER Pinyin pid={ime[0]} uid=1000 gid=1000\n' in text, 'no Sogou engine in Maliit')
    notes = frames['saved']
    stages = ('notes_again', 'layout_en', 'layout_zh','candidates','committed','saved_zh')
    require(all((frames[k]['role'],frames[k]['window']) == ('notes',notes['window'])
                for k in stages), 'wrong Notes window for Pinyin')
    require(len({frames[k][field] for k in stages}) == len(stages), 'no visible layout or edit')
    for label, (*_, digest) in GLYPHS.items():
        require(frames[label].get('glyphs') == digest, 'unexpected Chinese glyphs '+label)
    regions = re.findall(r'^IME_REGION (.*)$', text, re.M)
    require(regions == ['0 536 480 318']*2 + ['0 471 480 383']*2,
            'no confirmed switch to Pinyin candidate region')
    require(frames['exit_home']['window'] == frames['home']['window'] and
            frames['exit_home'][field] == frames['home'][field], 'no desktop after Chinese input')
    keyboard = re.findall(r'^LAYOUT swipe keyboard=([0-9a-f]+)$', text, re.M)
    require(len(keyboard) == 1 and int(keyboard[0],16), 'no keyboard gesture')
    require('EDITOR keyboard='+keyboard[0]+'\n' in text and
            'WITHDRAW id='+keyboard[0]+' keyboard=1\n' in text and
            text.count('LAYER keyboard '+keyboard[0]+' over notes\n') >= 2,
            'keyboard did not return to the same editor')
    block = text.split('REPLAY pinyin n i h a o\n',1)[-1].split(' committed role=',1)[0]
    taps = re.findall(r'^REPLAY tap (\d+) (\d+)\nTAP_TARGET ([a-f0-9]+) mask=([a-f0-9]+) '
                      r'keyboard=([a-f0-9]+)$', block, re.M)
    coords = ((336,736),(360,580),(288,654),(48,654),(408,580),(46,507))
    require(taps == [(str(x),str(y),keyboard[0],'100',keyboard[0]) for x,y in coords],
            'missing Pinyin or candidate keypress')


def check_views(text, frames, field):
    require(re.findall(r'^HOME flick dir=(-?1)$', text, re.M) == ['-1','1','1','-1'],
            'desktop gestures missing')
    home = frames['home']
    for stage in ('task_view','task_return','events','launcher','launcher_again'):
        require(frames[stage]['role'] == 'home' and frames[stage]['window'] == home['window'],
                'not the same Home window '+stage)
    for stage in ('launcher', 'launcher_again'):
        require(frames[stage][field] == home[field], 'launcher was not restored '+stage)
    require(len({frames[k][field] for k in ('home','task_view','events')}) == 3 and
            frames['task_return'][field] != home[field], 'missing Home view')
    selected = frames['selected']
    require(selected['role'] in ('notes','calc'), 'no application selected')
    prior = frames['resume' if selected['role'] == 'calc' else 'reopen_notes']
    require(selected['window'] == prior['window'] and selected[field] == prior[field],
            'card did not restore original application')
    begin = text.split('FRAME 13 task_view ',1)[-1].split('FRAME 14 selected ',1)[0]
    check_card(begin, home['window'], selected['role'], selected['window'])
    pans = re.findall(r'^PANNING xy=(\d+),(\d+) fnv=([0-9a-f]{8}) child=([0-9a-f]+) '
                      r'buttons=([0-9a-f]+)$', text, re.M)
    expected_x = (340, 240, 140, 40, 140, 240, 340, 440, 140, 240, 340, 440, 340, 240, 140, 40)
    require(len(pans) == len(expected_x) and
            all((int(x), y, window, mask) == (want, '620', home['window'], '100')
                for (x, y, _, window, mask), want in zip(pans, expected_x)) and
            all(len({p[2] for p in pans[i:i+4]}) > 1 for i in range(0, 16, 4)),
            'missing pointer drag or page movement on Home')


def check_card(block, home_id, role, window):
    coords = re.findall(rf'^CARD {role} id={window} xy=(\d+),(\d+) wh=(\d+)x(\d+)$', block, re.M)
    require(len(coords) == 1, 'missing selected card geometry')
    x, y, width, height = map(int, coords[0])
    require(48 < width <= 480-x and 48 < height <= 854-y, 'invalid card geometry')
    steps = [f'CARD tap source={role}\n', f'REPLAY tap {x+width//2} {y+height//2}\n',
             f'TAP_TARGET {home_id} mask=100 keyboard=0\n', f'ACTIVE request id={window}\n',
             f'FRONT {role} id={window}\n']
    for item in steps:
        _, match, block = block.partition(item)
        require(match, 'no card-driven activation '+item.strip())


def compare_ram(candidate, meta, ram, other):
    """Compare two verified builds without consuming a phone or install evidence."""
    import hardware
    import upstart
    left, right = meta['hardware'], other['hardware']
    require(upstart.resident_desktop(meta) and other['mode'] == 'panel' and
            not {'resident', 'rom'}.intersection(right) and
            'companion' not in other and other.get('upstart') == 'networks' and
            meta.get('pr13_setup') == other.get('pr13_setup') == 'configured' and
            left.get('wcn739') == right.get('wcn739') and linux739.same_kernel(meta, other),
            'expected the matching configured RAM desktop and ROM build')
    import overlay_boot
    from wcn_station import RADIOS
    overlay = overlay_boot.compact(meta)
    require(overlay == overlay_boot.compact(other), 'different desktop layouts')
    common = ('chinese', 'retail_sha256', 'sources')
    for key in common + (('pr13_layer',) if overlay else ('system_files',)):
        require(key in meta and meta[key] == other.get(key), 'different desktop '+key)
    if overlay:
        # Both lower filesystems and their page plans have been verified.
        # Only the reviewed resident service masks and MCE defaults differ.
        import pr13_layer

        def projection(build, resident):
            ov = build['pr13_overlay'].copy()
            legacy = pr13_layer.legacy_resident_masks(build)
            for key, value in pr13_layer.mask_counts(resident=resident, legacy_resident=legacy).items():
                require(ov.pop(key, None) == value, 'wrong desktop masks')
            return ov

        require(projection(meta, True) == projection(other, False), 'different desktop overlay')
        seed = 'pr13-board/'+RADIOS
        require(upstart.daily_desktop(meta) and seed not in meta['entries'] and seed in other['entries'],
                'wrong overlay radio defaults')
        prefix, init, mce = 'pr13-board/etc/init', 'pr13-board/etc/init.conf', 'pr13-board/etc/init/mce.conf'
    else:
        if upstart.daily_desktop(meta):
            require(RADIOS in meta['entries'] and meta['entries'][RADIOS] == other['entries'].get(RADIOS),
                    'different MCE radio defaults')
        prefix, init, mce = 'etc/board-', 'etc/board-init.conf', 'etc/board-jobs/mce.conf'

    def jobs(build):
        return {p: entry for p, entry in build['entries'].items() if p.startswith(prefix)}
    projected = jobs(meta)
    require(init in projected and mce in projected and projected == jobs(other), 'different system jobs')
    require(hardware.wire_bytes(candidate, left) == hardware.wire_bytes(ram, right),
            'different system payload bytes')
    return left['bytes']


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('build', type=Path)
    ap.add_argument('--capture', type=Path)
    import live_session
    ap.add_argument('--live-session', choices=live_session.MODES)
    ap.add_argument('--driver-report', type=Path, metavar='NEW_DIR',
                    help='export the eight retained driver edits after all device checks pass')
    ap.add_argument('--live-report', type=Path, metavar='NEW_DIR',
                    help='require all eight benchmark edits and export validated timings')
    ap.add_argument('--compare-gles', action='store_true', help='verify a development-only worker comparison')
    ap.add_argument('--hot-time', action='store_true', help='verify the pinned RAM clock trials')
    ap.add_argument('--hot-kernel', action='store_true', help='verify the pinned RAM kernel trials')
    ap.add_argument('--hot-display', action='store_true', help='verify both AMS641RW transfers and restoration')
    ap.add_argument('--require-sensor-events', action='store_true',
                    help='require a light change and both proximity transitions at the MeeGo client')
    ap.add_argument('--require-orientation-events', action='store_true',
                    help='require upright, left turn and return through Qt Mobility and Screen.TopEdge')
    ap.add_argument('--require-both-turns', action='store_true',
                    help='require held readings in the order upright, left, upright, right and upright')
    ap.add_argument('--probe', choices=retail_ui.PROBES,
                    help='expect this short diagnostic capture, never a standard replay')
    ap.add_argument('--motion-out', type=Path, metavar='NEW_DIR',
                    help='write a private offline comparison of verified motion frames and swap positions')
    ap.add_argument('--performance-out', type=Path, metavar='NEW_DIR',
                    help='write offline HTML, CSV and JSON after paired hardware verification')
    ap.add_argument('--check-shader', action='store_true',
                    help='recompile the display shaders with the same glslangValidator and compare embedded SPIR-V')
    ap.add_argument('--require-hardware', action='store_true',
                    help='require confirmed Turnip frames, PCM drain and a nonempty scan if Wi-Fi is included')
    ap.add_argument('--require-radio-idle', action='store_true',
                    help='require GPU and sound with the Wi-Fi build left in its default off state')
    ap.add_argument('--require-internet', action='store_true',
                    help='also require every scheduled, certificate-verified public request')
    ap.add_argument('--require-connection', action='store_true',
                    help='require an IPv4 lease and connection evidence, including target checks on a 7.3.9 station')
    ap.add_argument('--compare-ram', type=Path, metavar='RAM',
                    help='also verify a plain RAM build and compare jobs, originals and exact payload bytes')
    ap.add_argument('--rootfs', type=Path, help='compare every selected original by path with the pinned ext4')
    args = ap.parse_args(argv)
    if args.rootfs:
        meta, references, original_files = check_retail_build(args.build, args.rootfs,
                                                               check_shader=args.check_shader)
    else:
        meta, references = _checked_image(args.build, check_shader=args.check_shader)
    import hardware
    if args.compare_ram:
        other = check_build(args.compare_ram, check_shader=args.check_shader)
        size = compare_ram(args.build, meta, args.compare_ram, other)
        print('Matched PR1.3 jobs, originals and system payload bytes', size, flush=True)
    if hardware.driver_mode(meta.get('hardware') or {}):
        if args.require_connection or args.require_radio_idle:
            ap.error('use --require-hardware for the WLAN driver test')
    elif hardware.scan_mode(meta.get('hardware') or {}):
        if not hardware.guarded_scan(meta['hardware']):
            print(hardware.RADIO_HOLD, 'Legacy scan, verifying local files only.', flush=True)
        if args.require_connection or args.require_radio_idle:
            ap.error('use --require-hardware for the passive scan test')
    elif hardware.guarded_connection(meta.get('hardware') or {}):
        if args.require_radio_idle:
            ap.error('use --require-connection for the Wi-Fi connection test')
    elif hardware.radio_hold(meta):
        print(hardware.RADIO_HOLD, 'Verifying local files only.', flush=True)
    if args.check_shader:
        print('Verified embedded SPIR-V against scale.comp'+
              (' and card.comp' if meta.get('card_filter') else ''), flush=True)
    print('Verified boot image', meta['mode'], meta['run_id'], meta['sha256'], flush=True)
    if args.rootfs:
        print('Verified original PR1.3 files', original_files, flush=True)
    if args.require_radio_idle and (args.require_connection or args.require_hardware or
                                    not (args.capture and meta.get('hardware', {}).get('manual_wifi'))):
        ap.error('--require-radio-idle needs a Wi-Fi capture without active radio checks')
    transport = meta.get('hardware') or {}
    if args.require_internet:
        if not (args.capture and args.require_hardware and transport.get('wcn_web')):
            ap.error('--require-internet needs a public station capture and --require-hardware')
        args.require_connection = True
    if args.require_connection and not (args.capture and (
            transport.get('wifi') or transport.get('usb_network') or wcn739.paired_stage(transport) == 'station')):
        ap.error('--require-connection needs a Wi-Fi or USB network capture')
    if (args.require_sensor_events or args.require_orientation_events or args.require_both_turns) and not (
            args.capture and args.require_hardware and retail_ui.mode(meta) and meta['mode'] == 'panel'):
        ap.error('sensor events need an interactive desktop capture and --require-hardware')
    if args.require_hardware and not (args.capture and meta.get('hardware')):
        ap.error('--require-hardware needs a captured hardware build')
    if args.driver_report and not (args.capture and args.require_hardware and args.live_session == 'driver'
                                   and args.rootfs and args.check_shader):
        ap.error('--driver-report requires the driver capture, hardware, rootfs and shader checks')
    if args.live_report and not (args.capture and args.require_hardware and args.live_session == 'display'
                                 and args.rootfs and args.check_shader):
        ap.error('--live-report requires the display capture, hardware, rootfs and shader checks')
    if args.live_session != (meta.get('live_session', {}).get('mode') if args.capture else None):
        ap.error('live captures require the matching --live-session')
    if args.compare_gles != bool(args.capture and 'gles_reference' in meta):
        ap.error('worker comparison captures also require --compare-gles')
    if args.hot_time != bool(args.capture and 'hot_time' in meta):
        ap.error('clock trial captures also require --hot-time')
    kind = meta.get('module_trials', {}).get('kind') if args.capture else None
    if (args.hot_kernel, args.hot_display) != (kind == 'kernel', kind == 'display'):
        ap.error('module captures require the matching --hot-kernel or --hot-display')
    if args.probe != (meta.get('probe') if args.capture else None) or (args.probe and not args.require_hardware):
        ap.error('diagnostic captures require the matching --probe and --require-hardware')
    if args.capture and meta['mode'] == 'standalone':
        ap.error('standalone images have no USB capture')
    if args.motion_out and not (meta.get('motion_check') and args.capture and args.require_hardware):
        ap.error('--motion-out needs a motion replay, --capture and --require-hardware')
    if args.performance_out and not (meta.get('performance') and args.capture and args.require_hardware):
        ap.error('--performance-out needs a monitored build, --capture and --require-hardware')
    if args.capture and meta['mode'] in ('panel', 'ui-check'):
        rows, threads = [], []
        motion = None
        if meta.get('motion_check'):
            import motion_replay
            motion = motion_replay.Capture(*references)
        key = live_session.session_key(args.build, meta) if args.live_session else None
        result = check_panel(meta, args.capture, samples=rows, threads=threads, motion=motion, live_key=key)
        if meta.get('hardware') or 'crash_review_utc' in meta:
            result['paired_return'] = check_paired_return(meta, args.build, args.capture)
        if args.driver_report or (args.capture/'driver-run').exists():
            import driver_benchmark
            require(args.live_session == 'driver' and result['paired_return']['slots_unchanged'],
                    'benchmark outside its paired driver return')
            result['driver_benchmark'] = driver_benchmark.check(args.capture, result, meta.get('driver_cycle', False))
        if args.live_report or (args.capture/'benchmark').exists():
            import live_benchmark
            require(args.live_session == 'display' and result['paired_return']['slots_unchanged'],
                    'benchmark outside its paired display return')
            result['live_benchmark'] = live_benchmark.check(args.capture, result)
        print(json.dumps(result, indent=2))
        if args.require_hardware or args.require_connection or args.require_radio_idle:
            if args.require_sensor_events:
                sensors.require_events(result['retail_ui']['sensors'])
            if args.require_orientation_events or args.require_both_turns:
                sensors.require_orientation_events(result['retail_ui']['sensors'], both_turns=args.require_both_turns)
            require(not result['kernel_errors'], 'display errors in kernel report')
            if args.require_internet:
                require(result['hardware'].get('internet_continuous') is True, 'incomplete public HTTPS checks')
            hardware.require_active(result['hardware'], connected=args.require_connection,
                                    radio_idle=args.require_radio_idle)
            if meta.get('page_flip') or meta.get('card_filter'):
                retail_ui.require_graphics(meta, result)
            if args.driver_report:
                driver_benchmark.export(args.driver_report, result)
            if args.live_report:
                live_benchmark.export(args.live_report, result)
            if args.motion_out:
                import motion_report
                motion_report.export(args.motion_out, motion, result)
            if args.performance_out:
                performance.export(args.performance_out, rows, result['performance'], meta, threads=threads)
            if 'retail_ui' in result:
                print('Offline hardware counters verified. Physical gestures, key presses and sound need separate checks.')
            else:
                print('Hardware counters verified. Check audibility and Internet access separately.')
        if retail_ui.core_replay(meta):
            if 'upstart' not in meta:
                print('Historical launch only. No configured Upstart replay credit.')
            else:
                print('Configured Upstart replay after INIT_DONE.')
        if args.probe and not retail_ui.configured_replay(meta):
            print('Diagnostic only:', args.probe, '(excluded from standard replay acceptance)')
        print('Checked driver startup and local rendering. Check physical visibility separately.')
        return result
    elif args.capture:
        report, frames = inspect_capture(meta, args.capture)
        print(json.dumps(frames, indent=2), flush=True)
        check_run(meta, report, frames)
        print('Verified phone replay and Notes database')


if __name__ == '__main__':
    import host_io
    with host_io.measure('verify'):
        main()
