"""Select the pinned SDM845 7.3.9 kernel and check its modes and historical manifests."""
import os
from pathlib import Path
import re

import wcn739
import llvm739
from image import file_sha, require

RELEASE = '7.3.9-sdm845'
LEGACY_RELEASE = '6.16.7-sdm845'
BUNDLE_ENV = 'HARMATTAN_LINUX_739'
WCN_BUNDLE_ENV = 'HARMATTAN_WCN_739'
BUNDLE_FILES = ('kernel.tar', 'fajita_ams641rw.ko', 'fajita_panel_state.ko',
                'fajita_vibra.ko', 'fajita_apds.ko', 'fajita_accel.ko')
BASE_INFO = frozenset(('sha256', 'bytes', 'wifi', 'seconds'))
DESKTOP_INFO = BASE_INFO | frozenset(('retail_ui', 'desktop', 'mcompositor'))
ALLOWED_META = frozenset((
    'run_id', 'usb_id', 'mode', 'keyboard', 'service_mapper', 'composite', 'shell_views',
    'app_cycle', 'display_cycle', 'display_recovery', 'ams641rw', 'display_recommit',
    'panel_state', 'system_ui', 'organiser', 'calendar_setup', 'chinese', 'single_pointer',
    'compression', 'process_owners', 'power_context', 'touch_context', 'heartbeat',
    'qt_im_switcher', 'wait_on_usb', 'kernel_power', 'charge_to', 'bytes', 'sha256',
    'kernel_sha256', 'dtb_sha256', 'retail_sha256', 'sources', 'checked', 'entries',
    'hardware', 'frame_slots', 'system_files', 'page_flip', 'scanout_targets', 'card_cache', 'card_filter',
    'card_worker', 'screen_dma', 'maintenance', 'mydocs', 'rescue_copy', 'parallel_xz',
    'panel_driver', 'panel_cycle', 'live_session', 'driver_cycle', 'companion', 'pr13_layer', 'pr13_overlay', 'upstart', 'pr13_setup',
    'companion_touch', 'companion_id', 'module_trials', 'trace_version', 'feedback_test',
    'pr13_media', 'pr13_local_actions',
    'feedback', 'retina', 'bilinear', 'probe', 'gles_reference', 'appgl_pixels', 'appgl_images',
    'appgl_uniforms', 'appgl_bindings', 'appgl_protocol', 'appgl_ownership',
    'desktop_check', 'apps_check', 'motion_check', 'power_check', 'performance', 'threads',
    'keyboard_bands', 'keyboard_slide', 'angry_birds', 'meego_terminal', 'workload', 'crash_review_utc', 'kernel_release', 'kernel_source',
))
DESKTOP_ONLY = frozenset((
    'desktop_check', 'apps_check', 'motion_check', 'power_check', 'performance', 'threads',
    'keyboard_bands', 'keyboard_slide', 'workload', 'trace_version', 'probe', 'retina', 'bilinear', 'feedback', 'feedback_test', 'companion',
    'angry_birds', 'meego_terminal', 'companion_touch', 'companion_id', 'mydocs', 'system_files', 'page_flip', 'scanout_targets',
    'card_cache', 'card_filter', 'card_worker', 'screen_dma', 'gles_reference', 'appgl_pixels',
    'appgl_images', 'appgl_uniforms', 'appgl_bindings', 'appgl_protocol', 'appgl_ownership',
))
FORBIDDEN_INFO = frozenset((
    'modem_check', 'host_recheck', 'manual_wifi', 'modem_ipa', 'wifi_scan_only',
    'scan_recheck', 'wifi_connection_only', 'station_events', 'wifi_driver_only',
    'usb_network', 'embedded', 'acoustic_check',
))
FORBIDDEN_META = frozenset((
    'module_trials', 'live_session', 'panel_driver', 'crash_review_utc',
    'panel_cycle', 'driver_cycle',
))
REPLAY_META = frozenset((
    'desktop_check', 'apps_check', 'motion_check', 'power_check', 'retina', 'trace_version',
    'keyboard_bands', 'keyboard_slide', 'probe', 'performance', 'threads', 'workload', 'feedback_test',
))
NON_DESKTOP_OPTIONS = frozenset((
    'ui_check', 'probe', 'desktop_check', 'apps_check', 'motion_check', 'power_check',
    'performance', 'threads', 'workload', 'feedback_test', 'feedback', 'retina',
    'companion', 'companion_pair', 'mydocs_from', 'system_bank', 'trace_version',
    'page_flip', 'card_cache', 'card_filter', 'card_worker', 'gles_reference', 'compare_gles',
    'app_cycle', 'shell_views', 'wait_on_usb', 'kernel_power', 'replay_739',
))
HOT_TIME_HINT = ('--hot-time is retired with the legacy 6.16.7 kernel; '
                 'build only the 7.3.9 kernel')


def release_of(meta):
    """Unmarked historical manifests and the original package lock mean 6.16.7."""
    if 'kernel_release' not in meta:
        return LEGACY_RELEASE
    release = meta['kernel_release']
    require(release in (LEGACY_RELEASE, RELEASE), 'unrecognized kernel release')
    return release


def kernel_identity(meta):
    release = release_of(meta)
    require(all(isinstance(meta.get(key), str) and re.fullmatch('[0-9a-f]{64}', meta[key])
                for key in ('kernel_sha256', 'dtb_sha256')), 'missing kernel identity')
    return release, meta['kernel_sha256'], meta['dtb_sha256']


def same_kernel(first, second):
    return kernel_identity(first) == kernel_identity(second)


def _bundle_hint(interactive):
    if interactive:
        return (f'pass --linux-739 DIR, set {WCN_BUNDLE_ENV} or use PACKAGES/linux-739-wcn. '
                'Build it with build_linux739.py --wcn-739 --wcn-settings --rmnet --bluetooth --overlay '
                'or select --offline for a radio-free desktop')
    return (f'pass --linux-739 DIR, put the verified bundle in PACKAGES/linux-739, or set {BUNDLE_ENV}. '
            'Build it with build_linux739.py')


def validate_bundle(path, *, interactive=False):
    hint = _bundle_hint(interactive)
    require(path is not None, f'missing 7.3.9 kernel bundle. {hint}')
    require(isinstance(path, (str, os.PathLike)),
            f'invalid 7.3.9 kernel bundle path {path!r}')
    path = Path(path)
    require(path.is_dir(), f'missing 7.3.9 kernel bundle {path}. {hint}')
    missing = [name for name in BUNDLE_FILES if not (path/name).is_file()]
    require(not missing,
            f'incomplete 7.3.9 kernel bundle {path}, missing {", ".join(missing)}. {hint}')
    return path


def settings_kernel(args):
    return getattr(args, 'wcn_interactive', False) or getattr(args, 'wcn_739', None) == 'daily'


def _default_selection(args):
    interactive = settings_kernel(args)
    configured = os.environ.get(WCN_BUNDLE_ENV if interactive else BUNDLE_ENV)
    if configured:
        return Path(configured), 'environment'
    packages = getattr(args, 'packages', None)
    require(packages is not None, 'missing 7.3.9 kernel bundle. '+_bundle_hint(interactive))
    require(isinstance(packages, (str, os.PathLike)),
            f'invalid 7.3.9 kernel bundle directory {packages!r}')
    return Path(packages)/('linux-739-wcn' if interactive else 'linux-739'), 'packages'


def _ram_session(args, *, replay=False):
    excluded = NON_DESKTOP_OPTIONS
    if replay:
        excluded = excluded - {'replay_739', 'motion_check', 'desktop_check', 'apps_check', 'probe', 'ui_check'}
    return (all(getattr(args, key, None) for key in ('mcompositor', 'hardware', 'panel_usb')) and
            getattr(args, 'standalone_a', None) is None and
            not any(getattr(args, key, None) for key in excluded | {
                'resident', 'storage_survey', 'boot_audit', 'userdata_check', 'daily_board',
                'install_plan', 'rescue_copy', 'rehearse_rom', 'pr13_media', 'camera',
                'wcn_settings_check', 'wcn_web', 'pr13_graphics_recovery', 'pr13_policy_recovery'}))


def ram_desktop(args):
    """Select the ordinary paired RAM panel before choosing its radio and filesystem."""
    return _ram_session(args)


def overlay_session(args):
    """Use the same root for the two ordinary RAM panels and the five offline core scripts."""
    import retail_ui
    if getattr(args, 'wcn_739', None) == 'daily':
        return ram_desktop(args) and not getattr(args, 'wcn_interactive', False)
    if any(getattr(args, key, None) for key in ('wcn_739', 'wcn_interactive', 'pr13_bluetooth')):
        return False
    if ram_desktop(args):
        return True
    if not _ram_session(args, replay=True):
        return False
    case = retail_ui.replay_case(vars(args), arguments=True)
    return (case in retail_ui.CORE_REPLAYS and
            getattr(args, 'replay_739', None) in (None, case) and
            bool(getattr(args, 'ui_check', False)) == (case == 'settings'))


def desktop_defaults(args):
    """Daily RAM and resident desktops use the settings-capable bundle."""
    args.wcn_interactive = False
    if args.offline:
        require(not (args.wcn_739 or args.wcn_web), '--offline conflicts with wireless diagnostics')
        return
    # A ROM preview carries the daily system with all radio grants disabled.
    # Scripted Power uses the radio-free system just like other replays.
    if getattr(args, 'power_check', False) and not (args.resident and getattr(args, 'pr13_overlay', False)):
        return
    if not args.resident and not getattr(args, 'wcn_settings_check', False) and (
            not ram_desktop(args) or getattr(args, 'startup_sound', False)):
        return
    if not (args.mcompositor and args.hardware) or args.wcn_739 or args.wcn_web:
        return
    # Keep bounded short desktop checks offline. Firmware bring-up, the
    # original owners and the two kernel observations need a longer window.
    if not args.resident and args.session_seconds is not None and args.session_seconds < wcn739.INTERACTIVE_MIN:
        return
    if args.session_seconds is None:
        args.session_seconds = wcn739.INTERACTIVE_DEFAULT
    # Missing driver inputs must never silently select a different desktop.
    if getattr(args, 'wcn_settings_check', False):
        args.wcn_739 = 'station'
        args.wcn_interactive = True
    else:
        args.wcn_739 = 'daily'


def _default_bundle(args):
    path, source = _default_selection(args)
    return validate_bundle(path, interactive=settings_kernel(args)), source


def _check_retired(args):
    require(getattr(args, 'ams641rw', None) is None and
            getattr(args, 'panel_state', None) is None,
            '--ams641rw/--panel-state are retired with the 6.16.7 kernel; '
            'do not mix them with 7.3.9 --linux-739')
    require(getattr(args, 'hot_time', None) is None, HOT_TIME_HINT)
    require(getattr(args, 'standalone_b', None) is None and
            getattr(args, 'self_contained', None) is None and
            getattr(args, 'diagnostic_usb', None) is None, 'retired desktop target')
    require(all(getattr(args, key, None) is None for key in (
        'modem_check', 'hot_kernel', 'hot_display', 'transport_owner', 'live_session',
        'crash_review')) and all(getattr(args, key, False) is False for key in (
        'wifi', 'wifi_scan_check', 'wlan_driver_check', 'wifi_connection_check',
        'usb_network', 'acoustic_check', 'panel_driver', 'panel_cycle', 'driver_cycle')),
        '7.3.9 forbids radio, hot-kernel, live and unapproved diagnostics')


def resolve(args):
    """Select only the verified 7.3.9 bundle; legacy 6.16.7 builds are retired."""
    explicit = getattr(args, 'linux_739', None)
    current = getattr(args, 'kernel_release', None)
    prior = getattr(args, 'linux_739_source', None)
    require(prior is None or prior in ('argument', 'environment', 'packages'),
            'invalid 7.3.9 selection source')
    _check_retired(args)
    if explicit is not None:
        require(current in (None, RELEASE), 'mixed kernel selection')
        path = validate_bundle(explicit, interactive=settings_kernel(args))
        source = 'argument'
    else:
        if current == LEGACY_RELEASE:
            require(False, 'explicit 6.16.7 selection is retired; build only the 7.3.9 kernel')
        require(current in (None, RELEASE), 'unrecognized kernel release')
        path, source = _default_bundle(args)
    if prior is not None and prior != source:
        require(source == 'argument' and prior in ('environment', 'packages'),
                '7.3.9 selection source does not match the bundle')
        expected, expected_source = _default_selection(args)
        require(expected_source == prior and expected == path,
                '7.3.9 selection source does not match the bundle')
        source = prior
    args.linux_739 = path
    args.linux_739_source = source
    args.kernel_release = RELEASE
    return RELEASE


def _check_build_args(args):
    """Reject forbidden 7.3.9 build mixes before creating an output directory."""
    def get(name, default=None):
        return getattr(args, name, default)

    require(get('hardware'), '7.3.9 requires the paired hardware pack')
    retail = bool(get('mcompositor'))
    resident = bool(get('resident'))
    standalone = get('standalone_a') is not None
    survey = bool(get('storage_survey'))
    install = get('install_plan') is not None
    if install:
        require(isinstance(get('install_plan'), (str, os.PathLike)), 'invalid maintenance plan')
    rescue = bool(get('rescue_copy'))
    audit = bool(get('boot_audit'))
    data_check = bool(get('userdata_check'))
    rehearse = bool(get('rehearse_rom'))
    seconds = 120 if get('session_seconds') is None else get('session_seconds')
    require(bool(get('panel_usb')) or standalone,
            '7.3.9 requires a paired panel or resident candidate')
    require(get('companion_pair') is None or standalone,
            '--companion-pair requires a standalone companion candidate')
    if get('companion_pair') is not None:
        require(isinstance(get('companion_pair'), (str, os.PathLike)),
                'invalid companion rehearsal')
    source = get('mydocs_from')
    if source is not None:
        require(isinstance(source, (tuple, list)) and len(source) == 2 and
                all(isinstance(item, (str, os.PathLike)) for item in source),
                'invalid MyDocs survey or capture')

    def reject_extra(message, keys=NON_DESKTOP_OPTIONS):
        require(not any(get(key) for key in keys), message)

    require(not get('offline') or not (get('wcn_739') or get('wcn_web') or get('wcn_interactive')),
            'wireless options on an offline desktop')
    require(not get('overlay_module') or get('pr13_overlay'), '--overlay-module requires --pr13-overlay')
    if get('pr13_overlay'):
        if resident:
            # An explicit choice. A USB preview uses the identical daily payload
            # with the hardware grant writer compiled out, including Power.
            require(retail and get('wcn_739') == 'daily' and not get('offline') and
                    (standalone != rehearse) and get('pr13_setup') in (None, 'configured') and
                    not any(get(key) for key in ('pr13_media', 'pr13_bluetooth', 'camera', 'pr13_policy_recovery',
                                                 'pr13_graphics_recovery', 'startup_sound', 'ui_check')) and
                    (not get('system_bank') or standalone and get('system_bank') in (2, 3)),
                    'resident OverlayFS needs a dedicated daily candidate or paired USB preview')
            reject_extra('unexpected resident OverlayFS option', NON_DESKTOP_OPTIONS - {'system_bank', 'power_check'})
        else:
            require((get('offline') or get('wcn_739') == 'daily') and overlay_session(args)
                    and get('pr13_setup') in (None, 'configured'),
                    '--pr13-overlay requires a configured RAM desktop or offline core replay')
    if get('wcn_interactive'):
        require(get('wcn_739') == 'station' and not (get('wcn_web') or get('startup_sound')),
                'interactive WLAN requires the settings-capable desktop')
    if get('wcn_web'):
        require(get('wcn_739') == 'station', 'public web checks need a dedicated station')
    if resident and get('wcn_739') is not None:
        require(get('wcn_739') == 'daily' and not get('wcn_interactive') and retail
                and not any((survey, install, rescue, audit, data_check, get('wcn_settings_check'),
                             get('power_check') and not get('pr13_overlay'), get('wcn_web'))) and 120 <= seconds <= 1800,
                'resident radio requires the daily desktop without diagnostics')
    elif get('wcn_739') is not None:
        stage = get('wcn_739')
        require(wcn739.duration(stage, seconds, get('wcn_web'), interactive=get('wcn_interactive'))
                and (get('linux_739_source') == 'argument' or settings_kernel(args)) and retail and get('panel_usb')
                and not any((standalone, resident, survey, install, rescue, audit, data_check, rehearse)),
                'WCN739 requires an explicit, dedicated 7.3.9 RAM panel')
        reject_extra('WCN739 cannot mix other desktop options')
    if standalone:
        require(retail, '7.3.9 standalone candidate requires --mcompositor PREFIX')
        require(resident and not get('panel_usb') and not rehearse and
                not survey and not audit and not data_check and not install and not rescue and
                (get('companion_pair') is not None) == bool(get('companion')) and
                (source is None or (get('companion') and get('companion_pair') is not None)) and
                not any(get(key) for key in (
                    'ui_check', 'probe', 'desktop_check', 'apps_check', 'motion_check',
                    'power_check', 'performance', 'threads', 'feedback_test', 'retina',
                    'replay_739')),
                '7.3.9 standalone candidate requires an isolated resident desktop build')
        return
    if install:
        require(not retail and not survey and not audit and not data_check and not rescue and
                not rehearse and not resident and seconds == 120,
                '7.3.9 maintenance requires a dedicated offline paired panel build')
        reject_extra('7.3.9 maintenance requires a dedicated offline paired panel build')
        return
    if rescue:
        require(not retail and survey and audit and not data_check and not rehearse and
                not resident and seconds == 120,
                '7.3.9 rescue copy requires a dedicated storage survey and boot audit')
        reject_extra('7.3.9 rescue copy requires a dedicated storage survey and boot audit')
        return
    if survey:
        require(seconds == 120 and not rehearse,
                '7.3.9 storage survey requires a dedicated 120 second build')
        if retail:
            require(audit and not resident,
                    '7.3.9 desktop storage survey requires its dedicated boot audit')
            reject_extra('7.3.9 desktop storage survey requires its dedicated boot audit')
        else:
            require(False,
                    '7.3.9 non-desktop storage survey requires --rescue-copy and --boot-audit; '
                    'use --mcompositor PREFIX --storage-survey --boot-audit for the ordinary survey')
        return
    if not retail:
        require(False, '7.3.9 requires --mcompositor PREFIX, a rescue copy or maintenance build')
    require(not audit and not data_check,
            '7.3.9 userdata check requires --storage-survey --boot-audit')
    require(not resident or rehearse,
            '7.3.9 resident rehearsal requires --rehearse-rom and a paired panel build')
    require(not get('power_check') or (resident and not standalone and rehearse),
            '7.3.9 power check requires a paired resident rehearsal')
    require(source is None,
            '7.3.9 MyDocs requires a paired standalone companion candidate')


def storage_board(meta):
    """Match an explicitly supplied WCN kernel without selecting radio payloads."""
    import bluetooth739
    info = meta.get('hardware') or {}
    return (meta.get('kernel_source') == 'argument' and meta.get('kernel_release') == RELEASE
            and meta.get('kernel_sha256') == wcn739.board_for(meta)['vmlinuz']
            and meta.get('dtb_sha256') in (wcn739.KERNEL['panel_dtb'], bluetooth739.PANEL)
            and info.get('wifi') is False and 'wcn739' not in info and
            (('maintenance' in meta) or
             (info.get('storage_survey') is True and info.get('boot_audit') is True)))


def check_mode(meta, pins):
    """Apply the same release and strict 7.3.9 whitelist on both sides of the image."""
    release = release_of(meta)
    if 'pr13_overlay' in meta:
        require(release == RELEASE and 'upstart' in meta and 'pr13_layer' in meta,
                'OverlayFS requires a 7.3.9 PR1.3 layer with Upstart')
    if 'pr13_local_actions' in meta or meta.get('probe') == 'local_actions':
        require(meta.get('pr13_local_actions') is True and meta.get('pr13_media') is True,
                'local actions require the configured content actions')
    if 'pr13_media' in meta or (meta.get('probe') == 'media' and 'pr13_layer' not in meta):
        require(meta.get('pr13_media') is True and release == RELEASE and 'pr13_layer' not in meta and
                meta.get('upstart') == 'networks' and meta.get('pr13_setup') == 'configured' and
                meta.get('feedback') is True, 'packed media requires the configured PR1.3 desktop')
    if 'scanout_targets' in meta:
        require(release == RELEASE and type(meta['scanout_targets']) is int and meta['scanout_targets'] == 3
                and meta.get('frame_slots') == 2 and meta.get('page_flip') is True, 'invalid direct scanout')
    if 'screen_dma' in meta:
        require(type(meta['screen_dma']) is int and meta['screen_dma'] == 1 and 'scanout_targets' in meta
                and 'retina' not in meta and meta.get('probe') != 'density', 'invalid shared screen')
    if 'bilinear' in meta:
        require(release == RELEASE and meta['bilinear'] is True and 'retina' not in meta
                and meta.get('probe') != 'density', 'invalid bilinear desktop mode')
    if release == LEGACY_RELEASE:
        require(not {'camera', 'camera_flash'}.intersection(meta.get('hardware') or {}) and meta.get('probe') != 'camera',
                'camera requires the 7.3.9 desktop')
        require('angry_birds' not in meta and meta.get('probe') != 'angrybirds',
                'Angry Birds requires the 7.3.9 desktop')
        require('wcn739' not in (meta.get('hardware') or {}) and
                meta.get('kernel_sha256') != wcn739.board_for(meta)['vmlinuz'] and
                meta.get('dtb_sha256') != wcn739.KERNEL['panel_dtb'], 'missing WCN739 release')
        require(meta.get('kernel_sha256') != pins['vmlinuz'] and not llvm739.active(meta),
                'missing 7.3.9 release')
        if 'dtb_sha256' in meta:
            require(meta['dtb_sha256'] != pins['panel_dtb'], 'missing 7.3.9 release')
        return
    require('hot_time' not in meta, HOT_TIME_HINT)
    require(set(meta) <= ALLOWED_META, 'unexpected 7.3.9 manifest fields')
    require('keyboard_bands' not in meta or
            (meta['keyboard_bands'] is True and meta.get('desktop_check') is True),
            'keyboard bands require Desktop')
    if 'keyboard_slide' in meta:
        import retail_ui
        require(meta['keyboard_slide'] is True and meta.get('keyboard_bands') is True and
                retail_ui.configured_replay(meta), 'keyboard slide requires configured Desktop')
    require('pr13_setup' not in meta or 'upstart' in meta, 'first use without Upstart')
    if 'upstart' in meta:
        import upstart
        upstart.check_mode(meta)
    if 'pr13_layer' in meta:
        import pr13_layer
        pr13_layer.check_mode(meta)
    info = meta.get('hardware')
    require(isinstance(info, dict), '7.3.9 requires the paired hardware pack')
    stage = wcn739.stage(info)
    if stage in wcn739.OBSERVERS:
        require(meta.get('kernel_sha256') == wcn739.KERNEL['vmlinuz'],
                'baseband observation needs the current radio kernel')
    if storage_board(meta):
        import bluetooth739
        pins = wcn739.pins(pins, settings=True)
        if meta['dtb_sha256'] == bluetooth739.PANEL:
            pins = pins | dict(panel_dtb=bluetooth739.PANEL)
    elif wcn739.resident(info):
        overlay = 'pr13_overlay' in meta
        require(stage != 'daily' or (meta.get('upstart') == 'networks' and
                meta.get('pr13_setup') == 'configured' and ('power_check' not in meta or
                (overlay and meta['power_check'] is True and wcn739.rehearsal(info) and meta['mode'] == 'ui-check'))),
                'resident daily requires the original network group')
        require(meta.get('feedback') is True and (overlay or meta.get('angry_birds') is True) and
                meta.get('kernel_source') in ('argument', 'environment', 'packages') and
                not (set(meta) & ((REPLAY_META - {'power_check'}) | {'maintenance', 'rescue_copy'})),
                'wrong resident radio desktop')
        pins = wcn739.pins(pins, settings=True)
    elif stage:
        require(meta.get('mode') == 'panel' and (meta.get('kernel_source') == 'argument' or
                ((info.get('wcn_interactive') or stage == 'daily') and meta.get('kernel_source') in ('environment', 'packages'))) and
                meta.get('feedback') is True and not (set(meta) & (REPLAY_META | {'companion', 'mydocs', 'maintenance',
                                                'rescue_copy'})),
                'WCN739 requires a dedicated paired RAM panel')
        pins = wcn739.pins(pins, settings=stage == 'daily' or info.get('wcn_settings', False))
    require(meta.get('kernel_release') == RELEASE and meta.get('kernel_sha256') == pins['vmlinuz']
            and meta.get('dtb_sha256') == (wcn739.panel_for(meta) if stage else pins['panel_dtb'])
            and meta.get('panel_state') is True
            and meta.get('ams641rw') is True, 'wrong 7.3.9 kernel or board inputs')
    for key in ('desktop_check', 'apps_check', 'motion_check', 'power_check', 'retina',
                'performance', 'threads', 'workload', 'feedback', 'feedback_test'):
        if key in meta:
            require(meta[key] is True, 'invalid 7.3.9 boolean option '+key)
    require(not any(k in meta for k in FORBIDDEN_META),
            '7.3.9 rejects hot-kernel, live, crash and alternate panel diagnostics')
    require(not any(meta.get(key) is True for key in
                    ('app_cycle', 'shell_views', 'wait_on_usb', 'kernel_power')),
            'unexpected 7.3.9 session options')
    if 'kernel_source' in meta:
        require(meta['kernel_source'] in ('argument', 'environment', 'packages'),
                'invalid 7.3.9 selection source')
    require(not any(k in info for k in FORBIDDEN_INFO),
            '7.3.9 forbids radio, USB network, microphone and embedded modes')
    require(info.get('wifi') is False, '7.3.9 offline builds must disable wireless')
    mode = meta.get('mode')
    require(mode in ('panel', 'ui-check', 'standalone'), '7.3.9 requires a paired RAM or standalone mode')
    standalone = mode == 'standalone'
    # Historical desktops can predate the game. Trimmed roots omit the optional games.
    if 'angry_birds' in meta or meta.get('probe') == 'angrybirds':
        require(meta.get('angry_birds') is True and info.get('desktop') is True,
                'invalid PR1.3 game selection')
    if standalone:
        require(meta.get('usb_id') is None, '7.3.9 standalone image cannot have a USB id')
    else:
        require(bool(meta.get('usb_id')), '7.3.9 panel image requires a paired USB id')
    require(('companion_touch' in meta) == ('companion' in meta),
            'unpaired 7.3.9 companion channel')
    companion = 'companion' in meta
    if companion:
        require(meta.get('companion_touch') is True and isinstance(meta.get('companion'), str)
                and re.fullmatch('[0-9a-f]{64}', meta['companion']),
                'invalid 7.3.9 companion channel')
    if standalone:
        require(('companion_id' in meta) == companion, 'unexpected 7.3.9 companion identity')
        if companion:
            require(isinstance(meta.get('companion_id'), str) and
                    re.fullmatch('HT6[A-F0-9]{10}', meta['companion_id']),
                    'invalid 7.3.9 companion identity')
    else:
        require('companion_id' not in meta, 'unexpected 7.3.9 companion identity')
    desktop = info.get('desktop') is True
    if 'desktop' in info:
        require(desktop, 'invalid 7.3.9 desktop field')
    if desktop:
        require(meta.get('usb_id') is None or mode in ('panel', 'ui-check'), 'invalid desktop mode')
        require(info.get('mcompositor') is True and info.get('retail_ui') is True,
                '7.3.9 desktop requires the original compositor and retail UI')
        require('maintenance' not in meta and 'rescue_copy' not in meta,
                '7.3.9 desktop cannot be a maintenance or rescue tool')
        allowed = DESKTOP_INFO | ({'wcn739'} if stage else set())
        if stage in wcn739.OBSERVERS:
            allowed |= {'baseband_causes', 'baseband_gw', 'baseband_rf'}
        if 'camera' in info or meta.get('probe') == 'camera':
            require(info.get('camera') is True and not (stage or standalone or companion) and
                    not {'storage_survey', 'resident', 'rom'}.intersection(info) and
                    not (set(meta) & (REPLAY_META - {'probe', 'trace_version'})) and
                    ((mode == 'panel' and 'probe' not in meta) or
                     (mode == 'ui-check' and meta.get('probe') == 'camera')), 'invalid camera mode')
            allowed |= {'camera'}
            if 'camera_flash' in info:
                require(info['camera_flash'] is True, 'invalid camera flash mode')
                allowed |= {'camera_flash'}
        if stage == 'station':
            allowed |= {'wcn_target_check', 'wcn_web', 'wcn_interactive', 'wcn_settings', 'wcn_settings_check'}
        if 'storage_survey' in info:
            require(mode == 'panel' and not standalone and info.get('storage_survey') is True
                    and info.get('boot_audit') is True and info.get('seconds') == 120
                    and 'resident' not in info
                    and 'rom' not in info and not (set(meta) & {
                        'companion', 'companion_touch', 'companion_id', 'mydocs'})
                    and not (set(meta) & (REPLAY_META - {'feedback_test'}))
                    and 'feedback' not in meta and not meta.get('feedback_test'),
                    '7.3.9 desktop storage survey requires its dedicated boot audit')
            require('userdata_check' not in info or info.get('userdata_check') is True,
                    'invalid 7.3.9 userdata check')
            require('startup_muted' not in info or info.get('startup_muted') is True,
                    'invalid 7.3.9 startup mute')
            allowed |= {'storage_survey', 'boot_audit', 'userdata_check', 'startup_muted'}
            require(set(info) <= allowed, 'unexpected 7.3.9 storage survey fields')
            return
        require(not any(k in info for k in ('storage_survey', 'boot_audit', 'userdata_check')),
                'unexpected 7.3.9 desktop survey field')
        if standalone:
            require(info.get('resident') is True, '7.3.9 standalone image requires resident mode')
        if 'resident' in info:
            require(info['resident'] is True, 'invalid 7.3.9 resident field')
        resident = info.get('resident') is True
        if resident:
            rom = info.get('rom')
            require(isinstance(rom, dict) and rom.get('source') ==
                    ('partition' if standalone else 'usb'), '7.3.9 resident requires its ROM source')
            allowed |= {'resident', 'rom'}
            require('startup_muted' not in info, 'unexpected 7.3.9 startup mute')
        else:
            require('rom' not in info, 'unexpected 7.3.9 ROM payload')
            if 'startup_muted' in info:
                require(info['startup_muted'] is True, 'unexpected 7.3.9 startup mute')
                allowed |= {'startup_muted'}
        if standalone:
            require(resident and 'storage_survey' not in info and 'boot_audit' not in info and
                    'userdata_check' not in info, 'unexpected 7.3.9 standalone survey field')
            require(not (set(meta) & (REPLAY_META | {'power_check'})),
                    'unexpected 7.3.9 standalone replay option')
            if 'mydocs' in meta:
                require(companion and 'companion_id' in meta, '7.3.9 MyDocs requires a paired companion')
        else:
            require('mydocs' not in meta, '7.3.9 MyDocs requires the standalone candidate')
            if resident:
                require(mode in ('panel', 'ui-check'), 'invalid 7.3.9 resident mode')
                if mode == 'ui-check':
                    require(meta.get('power_check') is True and not companion,
                            '7.3.9 resident replay requires the power check')
                    require(not (set(meta) & (REPLAY_META - {'power_check', 'feedback'})),
                            '7.3.9 power rehearsal cannot mix other replays')
                else:
                    require(not (set(meta) & (REPLAY_META | {'power_check'})),
                            'unexpected 7.3.9 rehearsal replay option')
            else:
                require('rom' not in info and meta.get('power_check') is not True,
                        '7.3.9 power check requires its resident rehearsal')
                require(not companion or mode == 'panel', '7.3.9 companion requires the interactive desktop')
                require('feedback_test' not in meta or mode == 'panel',
                        '7.3.9 manual haptics test requires the interactive panel')
                require('retina' not in meta or mode in ('panel', 'ui-check'),
                        'invalid 7.3.9 retina mode')
        require(set(info) <= allowed, 'unexpected 7.3.9 desktop hardware fields')
        require(sum(key in meta for key in ('desktop_check', 'apps_check', 'motion_check',
                                           'probe')) <= 1, 'mixed 7.3.9 replay selectors')
        if 'trace_version' in meta:
            require(meta['trace_version'] == 2, 'unexpected 7.3.9 UI trace version')
        if 'probe' in meta:
            import retail_ui
            require(meta['probe'] in retail_ui.PROBES, 'invalid 7.3.9 probe')
        return

    # Dedicated non-desktop hardware: rescue copy or maintenance only.
    require('desktop' not in info and 'mcompositor' not in info and 'retail_ui' not in info and
            'resident' not in info and 'rom' not in info and 'startup_muted' not in info,
            'unexpected 7.3.9 non-desktop hardware mode')
    require(mode == 'panel' and meta.get('usb_id'), '7.3.9 non-desktop image requires a paired panel')
    require(not (set(meta) & DESKTOP_ONLY), 'unexpected 7.3.9 non-desktop diagnostics')
    require(not (set(meta) & {'companion', 'companion_touch', 'companion_id', 'mydocs'}),
            'unexpected 7.3.9 non-desktop companion or MyDocs')
    require(info.get('seconds') == 120, '7.3.9 non-desktop image requires 120 seconds')
    if 'maintenance' in meta:
        require(isinstance(meta['maintenance'], dict) and 'rescue_copy' not in meta and
                set(info) <= BASE_INFO and
                not (set(info) & {'storage_survey', 'boot_audit', 'userdata_check'}),
                '7.3.9 maintenance requires its dedicated radio-free pack')
        return
    if 'rescue_copy' in meta:
        require(isinstance(meta['rescue_copy'], str) and
                re.fullmatch('[0-9a-f]{64}', meta['rescue_copy']) and
                info.get('storage_survey') is True and info.get('boot_audit') is True and
                'userdata_check' not in info and set(info) <= BASE_INFO | {'storage_survey', 'boot_audit'},
                '7.3.9 rescue copy requires its dedicated storage survey and boot audit')
        return
    require(False,
            '7.3.9 non-desktop storage survey requires the rescue_copy marker and boot audit; '
            'the ordinary survey requires --mcompositor PREFIX')


def select(lock, *, wcn=False, settings=False, archived=False):
    """Overlay just the kernel inputs on a freshly loaded PR1.3 lock."""
    require(not settings or wcn, 'interactive WLAN requires the radio bundle')
    if not archived:
        lock['linux739'] = llvm739.current(lock['linux739'])
    pins = wcn739.pins(lock['linux739'], settings=settings) if wcn else lock['linux739']
    modules = pins['modules']
    lock['vmlinuz'] = pins['vmlinuz']
    lock['dtb'] = pins['dtb']
    power = {k: modules[k+'.ko']['sha256'] for k in ('qcom-spmi-rradc', 'qcom_smbx')}
    packages = lock['packages']
    packages.pop('kernel.apk', None)
    packages['kernel.tar'] = dict(release=RELEASE, sha256=pins['archive'], power=power)
    lock['ams641rw'].update(dtb_sha256=pins['panel_dtb'],
                           sha256=modules['fajita_ams641rw.ko']['sha256'],
                           state_sha256=modules['fajita_panel_state.ko']['sha256'])
    for name in lock['modules']:
        lock['modules'][name] = modules[name]['sha256']
    lock['uinput.ko'] = modules['uinput.ko']['sha256']
    hw = lock['hardware']
    for key in ('accel', 'apds', 'vibra'):
        hw[key].update(modules['fajita_'+key+'.ko'])
    hw['sensors']['modules/fastrpc.ko'] = modules['fastrpc.ko']
    if wcn:
        hw['modules'].update(dict.fromkeys(wcn739.MODULES))
        hw['modules']['rmnet.ko'] = wcn739.RMNET_SHA256
        hw['lengths']['modules/rmnet.ko'] = wcn739.RMNET_SIZE
    for name in (hw['modules'].keys() & modules.keys()) | {'snd-soc-wcd-common.ko'}:
        hw['modules'][name] = modules[name]['sha256']
        if name != 'algif_hash.ko':
            hw['lengths']['modules/'+name] = modules[name]['size']
    return lock


def configure(args, lock):
    """Apply the only supported 7.3.9 kernel selection and check build args."""
    release = resolve(args)
    path = args.linux_739
    if overlay_session(args):
        # Named and expanded replay switches, --offline and short radio-free
        # panels reach the same path. Missing inputs must never pick a different root.
        args.pr13_overlay = True
        if not getattr(args, 'wcn_739', None):
            args.offline = True
    _check_build_args(args)
    args.ams641rw = path/'fajita_ams641rw.ko'
    args.panel_state = path/'fajita_panel_state.ko'
    storage = (args.linux_739_source == 'argument' and
               (getattr(args, 'storage_survey', False) or getattr(args, 'install_plan', None) is not None)
               and file_sha(path/'kernel.tar') == wcn739.SETTINGS_ARCHIVE)
    if getattr(args, 'daily_board', False):
        require(storage and args.offline and not getattr(args, 'wcn_739', None),
                '--daily-board needs an offline storage operation with the explicit settings bundle')
    select(lock, wcn=storage or bool(getattr(args, 'wcn_739', None)),
           settings=storage or settings_kernel(args))
    return release


def verify(meta, lock):
    release = release_of(meta)
    current = llvm739.active(meta)
    if release == RELEASE and current:
        lock['linux739'] = llvm739.current(lock['linux739'])
    check_mode(meta, lock['linux739'])
    if release == RELEASE:
        info = meta.get('hardware') or {}
        storage = storage_board(meta)
        select(lock, wcn=storage or bool(info.get('wcn739')), settings=storage or info.get('wcn739') == 'daily' or info.get('wcn_settings', False),
               archived=not current)


def check_read_queue(events):
    """The two-slot writer must finish page n before the read of n+2 completes."""
    pages = [event for event in events if event['kind'] == 'page']
    require(len(pages) >= 3 and all(current['read_us'] >= previous['us']
            for previous, current in zip(pages, pages[2:])), 'full scanout queue during X11 read')


def check_ram_transfer(text, *, desktop=False, overlay=False):
    """Only transfer may overlap panel sampling, never driver startup."""
    ready = text.find('\nPACK ready\nUI_CHECK isolated=1\n')
    result = text.find('\nPACK result=0\n')
    sampled = text.find('\nDEVICES_SAMPLED\n')
    bus = text.find('\nSESSION_BUS=PASS\n')
    power = text.find('\nPOWER ')
    drivers = text.find('\nDRIVER group=')
    # The loader can still have pipe data waiting when PID 1 reaps it.
    # Both pack success and the merged root must precede the bus handshake.
    mounted = text.find('\nPR13 overlay=1 ')
    bus_order = (ready < mounted < bus < drivers and result < bus if overlay
                 else 0 <= bus < power and mounted < 0)
    require(bus_order and 0 <= power < ready < result and
            0 <= text.find('\nDCS phase=online ') < sampled < result < drivers and
            text.count('\nDEVICES_SAMPLED\n') == 1 and (not desktop or sampled < ready),
            'unexpected 7.3.9 RAM transfer or driver startup order')


def check_sensor_order(text):
    """Keep the original InputDevAdaptor's poll and event indices paired."""
    groups = re.findall(r'^DRIVER group=(common|sensors|audio) (.*)$', text, re.M)
    require(groups == [('common', 'count=7 errno=0'), ('sensors', 'count=3 errno=0'),
                       ('audio', 'count=32 errno=0')], 'unexpected 7.3.9 sensor load order')
    records = re.findall(r'^DSP accelerometer=(.*)$', text, re.M)
    require(len(records) == 1 and re.fullmatch(r'input([0-9]|1[0-5])/event\1', records[0]),
            'unpaired 7.3.9 accelerometer input and event')


def check_gallery_fixture(init, checker, *, ordered, historical=False):
    """Both binaries must agree about staging, including old 7.3.9 captures."""
    path = b'/home/user/MyDocs/.gallery-pending'
    output = path in init
    require((path in checker) == output and (output == ordered or (historical and not output)) and
            (b'/org/freedesktop/Tracker1/Miner/Files/Index\0' in checker) == output and
            (not output or all(token in checker for token in
                               (b'IndexFile\0', b'org.freedesktop.Tracker1.Miner.Files.Index\0',
                                b'setAutoStartService', b'libQtDBus.so.4', b'Autumn.jpg\0',
                                b'Water-Drops.jpg\0', b'__lxstat\0', b'rename\0'))),
            'incomplete ordered Gallery replay')


def check_photo_dates(text, *, ordered=False):
    """Confirm the replay kept the seven original equal dates in the real Tracker store."""
    sections = re.findall(r'^\[OK\] Observed creation dates rc=0\nResults:\n((?:  [^\n]+\n)+)\n', text, re.M)
    require(len(sections) == text.count('Observed creation dates') == 1, 'missing Gallery creation dates')
    rows = sections[0].splitlines()
    photos = [re.fullmatch(r'  (.+\.jpg), ([1-9]\d*), 2011-11-09T14:15:53Z', row) for row in rows]
    # desktop.check_index independently pins the complete 30-name list.
    names = text.partition('[OK] PR1.3 photo metadata rc=0\nResults:\n')[2].splitlines()[:7]
    require(len(rows) == 7 and all(photos) and len({p[2] for p in photos}) == 7 and
            {'  '+p[1] for p in photos} == set(names), 'wrong Gallery creation dates or factory files')
    if ordered:
        ids = [int(p[2]) for p in photos]
        require(['  '+p[1] for p in photos] == names[::-1] and ids == sorted(ids),
                'wrong equal-date Gallery index order')


def check_keyboard_clock(text):
    """Check the actual X11 observation times as well as the loop's original time budget."""
    import desktop_replay as desktop
    clocks = re.findall(r'^WM key_clock=(.*)$', text, re.M)
    frames = re.findall(r'^WM key_frame=(\d+) ms=(\d+) keys=', text, re.M)
    require(len(clocks) == text.count('WM key_clock=') == len(frames) > 0, 'missing keyboard observation clock')
    observed = []
    reads = re.findall(r'^WM key_reads=(\d+) longest_us=(\d+) scenes=(\d+) waits=(\d+)$', text, re.M)
    require(len(reads) == text.count('WM key_reads=') == 1, 'missing keyboard observation count')
    count, gap, scenes, waits = map(int, reads[0])
    last = 0
    for index, (row, (frame, sample)) in enumerate(zip(clocks, frames)):
        fields = re.fullmatch(r'(\d+) loop=(\d+) begin_us=(\d+) end_us=(\d+)', row)
        require(fields, 'invalid keyboard observation clock')
        seq, loop, begin, end = map(int, fields.groups())
        observed.append((begin, end))
        require(index == seq == int(frame) and loop*1000 <= begin <= end and
                last <= begin and begin//1000 == int(sample), 'wrong keyboard observation time')
        if index == 0:
            origin = loop
            start = begin
        last = end
    require(count >= len(frames) and scenes > 0 and scenes + waits < count and
            0 < gap <= begin-start <= gap*(count-1),
            'inconsistent keyboard observation intervals')
    for event, limit in (('paint', desktop.KEY_PAINT_MAX_LATENCY), ('settled', desktop.KEY_SETTLE_MAX_LATENCY)):
        stamps = re.findall(rf'^WM key_{event} ms=(\d+) keys=', text, re.M)
        require(len(stamps) == 1 and 0 <= int(stamps[0])-origin <= limit,
                'keyboard observation outside original latency budget')
    return observed


def check_ime_damage(text, *, desktop):
    """One delay at most per real client update, bounded independently of the observer."""
    records = re.findall(r'^WM ime_damage=(\d+) waits=(\d+) budget_us=(\d+) elapsed_us=(\d+)$',
                         text, re.M)
    require(len(records) == text.count('WM ime_damage=') == 1, 'missing input damage counters')
    changes, waits, budget, elapsed = map(int, records[0])
    require((not desktop or changes) and waits <= changes and waits <= budget <= waits*12000
            and bool(waits) == bool(elapsed), 'invalid input damage or wait budget')


def check_launch_metrics(text):
    """Validate generic launch and response metric lines without gating on timing values."""
    launches = re.findall(
        r'^WM launch n=(\d+) cold=(\d+) resume=(\d+) switch=(\d+) '
        r'active_p50=(\d+) flip_p50=(\d+) settle_p50=(\d+)(?: incomplete=(\d+))?$', text, re.M)
    require(len(launches) == text.count('WM launch ') == 1, 'missing launch metrics')
    n, cold, resume, sw, a_p50, f_p50, s_p50 = map(int, launches[0][:7])
    require(cold + resume + sw == n and 0 <= a_p50 <= f_p50 <= s_p50, 'invalid launch metric order')
    samples = re.findall(
        r'^WM launch_ms k=([crw,]+) a=([0-9,]+) f=([0-9,]+) s=([0-9,]+)$', text, re.M)
    if n == 0:
        require(not samples, 'unexpected launch samples')
    else:
        require(len(samples) == 1, 'missing launch sample list')
        kl = samples[0][0].split(',')
        al, fl, sl = ([int(x) for x in group.split(',')] for group in samples[0][1:])
        require(len(kl) == len(al) == len(fl) == len(sl) == n, 'wrong launch sample count')
        require(kl.count('c') == cold and kl.count('r') == resume and kl.count('w') == sw,
                'wrong launch kind counts')
        require(all(0 <= a <= f <= s for a, f, s in zip(al, fl, sl)), 'invalid launch sample order')
    responses = re.findall(r'^WM response n=(\d+) p50=(\d+) p95=(\d+) max=(\d+)$', text, re.M)
    require(len(responses) == text.count('WM response ') == 1, 'missing response metrics')
    rn, p50, p95, mx = map(int, responses[0])
    require(0 <= p50 <= p95 <= mx and (rn > 0 or mx == 0), 'invalid response metric order')


def check_boost(text, *, replay=True, standby_only=False):
    """Require the generic governor summary, cgroup placement and active evidence."""
    require('GOV unavailable=' not in text, 'interaction governor cgroup setup failed')
    require('GOV assign_failed=' not in text, 'interaction governor cgroup assignment failed')
    cpuidle = re.findall(r'^WM cpuidle cpu0=(\S+) cpu4=(\S+)$', text, re.M)
    require(len(cpuidle) == text.count('WM cpuidle ') == 1, 'missing cpuidle summary')
    cgroups = re.findall(r'^GOV cgroups ui=(\d+) apps=(\d+)$', text, re.M)
    require(len(cgroups) == text.count('GOV cgroups ') == 1, 'missing cgroup counts')
    ui_n, apps_n = map(int, cgroups[0])
    require(ui_n >= 6 and apps_n >= 1, 'incomplete cgroup placement')
    records = re.findall(
        r'^WM boost idle=(\d+) act=(\d+) launch=(\d+) tr=(\d+) pro=(\d+) dem=(\d+) '
        r'qos=(\d+) gpu=(\d+) err=(\d+) off=(\d+)$', text, re.M)
    require(len(records) == text.count('WM boost ') == 1, 'missing boost summary')
    idle, act, launch, tr, pro, dem, qos, gpu, err, off = map(int, records[0])
    require(err == 0 and off == 0 and idle > 0 and (tr == 0 or tr >= 2),
            'interaction governor faulted')
    require(act >= 0 and launch >= 0 and qos >= 0 and gpu >= 0 and pro >= 0 and dem >= 0,
            'invalid boost counters')
    if replay:
        require(tr >= 2 and (act > 0 or launch > 0) and qos > 0 and gpu > 0,
                'interaction governor did not activate during replay')
        if 'BOOST app=' in text and not standby_only:
            require(pro > 0, 'foreground app promotion did not run')


def check_movie_sink(text):
    """Check the property read back from MPI's own PR1.3 XImage sink."""
    require(re.findall(r'^MPI expose=(.*)$', text, re.M) == ['0'], 'wrong startup movie redraw mode')


def check_playback(text):
    """Bind the original mix to whole 20 ms Q6ASM playback periods."""
    rings = re.findall(r'^AUDIO q6asm (.*)$', text, re.M)
    flows = re.findall(r'^AUDIO flow written=(\d+) hw=(\d+) app=(\d+) state=3 peak=\d+$', text, re.M)
    require(set(rings) == {'prepared=7680 period=960'} and
            0 < len(flows) == text.count('\nAUDIO flow ') <= len(rings),
            'missing or inconsistent 7.3.9 Q6ASM playback buffer')
    for written, hw, app in flows:
        require(int(written) == int(app) and 0 < int(hw) <= int(app) <= int(hw)+7680 and
                int(app) % 960 == int(hw) % 960 == 0, 'unaligned 7.3.9 Q6ASM playback progress')


def banner(meta):
    release = release_of(meta)
    return f'OnePlus 6T | Linux {release} aarch64 | page=4096'
