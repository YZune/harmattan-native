"""Paired, opt-in PR1.3 data volumes. Never accept device paths from a manifest."""
import json
import re

from image import require

PHASES = ('write', 'read', 'clean', 'recover')
RW_OPTIONS = b'nodiscard,disable_roll_forward,fsync_mode=strict,errors=remount-ro'
RECOVERY_OPTIONS = b'nodiscard,background_gc=off,fsync_mode=strict,errors=remount-ro'


def usable(hw):
    audit = hw['boot_audit']
    data = hw['userdata_check']
    require(audit['slot'] == 'a' and audit['suffixes'] == 1 and audit['aliases'] == 0 and
            audit['gpt_error'] == 0 and audit['attributes'] == dict(a=127, b=58) and
            hw['partitions']['userdata'] == dict(bytes=118112366592, type='f2fs') and
            data['exists'] is True and data['encrypted'] is False and not data['superblock'] and
            data['checkpoint'] and not data['checkpoint'] & ~0x5c5 and data['free_mib'] >= 512 and
            re.fullmatch('[0-9a-f]{64}', data['pin']), 'need a clean, paired F2FS MyDocs survey')
    return data['pin']


def plan(args):
    folder = getattr(args, 'pr13_data', None)
    probe = getattr(args, 'data_probe', None)
    recovery = getattr(args, 'recover_pr13_data', None)
    if recovery is not None:
        require(probe is None and re.fullmatch('[0-9a-f]{32}', recovery), 'need a separate recovery ID')
        probe = 'recover-'+recovery
    else:
        require(not probe or not probe.startswith('recover'), 'use --recover-pr13-data')
    if folder is None:
        require(probe is None, '--data-probe needs --pr13-data SURVEY')
        return None
    import check_rom
    import hardware
    import linux739
    import paired_boot
    import rescue
    import rom
    require(args.pr13_overlay and not args.rehearse_rom and not args.replay_739 and
            (args.resident and args.standalone_a is not None and not args.run_id and probe is None
             and args.system_bank in rom.OVERLAY_BANKS or
             probe and args.offline and linux739.ram_desktop(args) and args.session_seconds == 120
             and args.chinese and re.fullmatch('(write|read|clean|recover)-[0-9a-f]{32}', probe)),
            'data needs a paired resident upgrade with an automatic ID or a dedicated 120 s Chinese offline probe')
    survey, hw, ab = check_rom.evidence(folder, folder/'status')
    profile = json.loads((folder/'profile.json').read_bytes())
    paired_boot.check_target(profile, survey, panel=True)
    require(linux739.storage_board(survey) and survey['hardware'].get('userdata_check') is True and
            ab == profile['ab'] == rescue.RESIDENT and (not probe or survey['usb_id'] == args.panel_usb),
            'need the paired 7.3.9 daily-board userdata survey')
    hardware.require_active(hw)
    phase, _, token = (probe or 'resident').partition('-')
    return dict(phase=phase, token=token, pin=usable(hw))


def flags(data):
    if not data:
        return []
    require(isinstance(data, dict) and set(data) == {'phase', 'pin', 'token'} and
            all(isinstance(v, str) for v in data.values()), 'invalid data fields')
    phase, pin, token = data['phase'], data['pin'], data['token']
    require(re.fullmatch('[0-9a-f]{64}', pin) and
            (phase == 'resident' and token == '' or phase in PHASES and re.fullmatch('[0-9a-f]{32}', token)),
            'invalid persistent data plan')
    name = 'probe-'+token if token else 'pr13-v1'
    return [f'-DPR13_DATA="{pin}"', f'-DPR13_DATA_{phase.upper()}=1',
            f'-DPR13_DATA_NAME="{name}"']


def verify(meta, init):
    active = 'pr13_data' in meta
    recovering = active and meta['pr13_data'].get('phase') == 'recover'
    require((RECOVERY_OPTIONS in init) == recovering and (RW_OPTIONS in init) == (active and not recovering)
            and (b'PR13_DATA recovered=1' in init) == recovering and
            all((s in init) == active for s in (b'PR13_DATA stage=', b'PR13_DATA mode=')),
            'unexpected writable data path')
    if not active:
        return
    data = meta['pr13_data']
    require(isinstance(data, dict) and flags(data) and 'pr13_overlay' in meta and
            meta.get('pr13_setup') == 'configured' and meta.get('upstart') == 'networks' and
            not {'maintenance', 'rescue_copy', 'companion', 'probe'}.intersection(meta),
            'wrong PR1.3 data session')
    hw = meta['hardware']
    installed = data['phase'] == 'resident'
    require((b'PR13-persistent-bookmark' in init) == (data['phase'] in ('write', 'read')) and
            all((op in init) == (data['phase'] == 'write')
                for op in (b'Data set', b'Data insert', b'INSERT { <urn:fajita:storage>')) and
            (b'PR13_DATA discarded=1' in init) == (data['phase'] == 'clean'), 'unexpected data operation')
    import rom
    require((installed and meta['mode'] == 'standalone' and hw.get('resident') is True
             and hw['rom'].get('bank') in rom.OVERLAY_BANKS and b'pr13-v1\0' in init or
             not installed and meta['mode'] == 'panel' and hw['seconds'] == 120 and meta['chinese']
             and hw.get('wifi') is False and meta['pr13_overlay'].get('offline') is True
             and not {'resident', 'wcn739', 'storage_survey', 'rom'}.intersection(hw)) and
            data['pin'].encode()+b'\0' in init and
            ('PR13_DATA mode='+data['phase']+'\n').encode() in init and
            (b'PR13-DATA-A/' in init) == installed and
            (('PR13-DATA-A/'+meta['run_id']).encode()+b'\0' if installed else
             ('probe-'+data['token']).encode()+b'\0') in init, 'unpaired persistence policy')


def observation(meta, text):
    lines = [s for s in text.splitlines() if s.startswith('PR13_DATA')]
    if 'pr13_data' not in meta:
        require(not lines, 'unexpected persistence report')
        return None
    phase = meta['pr13_data']['phase']
    import audit_pr13
    # The retail invoker normally waits as long as its M booster child lives.
    # A failed exit or a missing Calculator mapping invalidates the capture.
    audit_pr13._OverlayReceipt(text).process('StorageCalc', '/usr/bin/applauncherd.bin', '/usr/bin/calc')
    require(re.findall(r'^EXIT storage-invoker=(.*)$', text, re.M) in ([], ['0']),
            'failed storage probe foreground activation')
    expected = ['PR13_DATA mode='+phase, 'PR13_DATA stage=ready']
    commands = re.findall(r'^\[OK\] Data (.*) rc=0$', text, re.M)
    if phase in ('clean', 'recover'):
        require(not commands, 'maintenance must not run sample commands')
        expected += ['PR13_DATA discarded=1' if phase == 'clean' else 'PR13_DATA recovered=1']
    else:
        seeds = ('Set Chinese', 'Set dates', 'Set region', 'Set locale formats', 'Dual layout')
        changes = ['set', 'insert'] if phase == 'write' else []
        require(commands == changes + ['clock', 'bookmark'] and
                all(text.count(f'[OK] {key} rc=0\n') == int(phase == 'write') for key in seeds) and
                text.count('[OK] Data clock rc=0\n12\n') == 1 and
                text.count('[OK] Data bookmark rc=0\n[Argument: aas {{"PR13-persistent-bookmark"}}]\n') == 1,
                'incomplete PR1.3 settings or Tracker proof')
        expected += ['PR13_DATA guest=1', 'PR13_DATA files=1 gconf=1 tracker=1', 'PR13_DATA sync=1']
    require(phase in PHASES and lines == expected, 'incomplete persistent data probe')
    return dict(phase=phase, isolated=phase != 'recover')
