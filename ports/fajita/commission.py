#!/usr/bin/env python3
"""Prepare, verify or request one specific operation on the paired 6T.
The normal RAM launcher, survey and replays cannot write partitions.
This module never issues fastboot flash, erase, set_active or lock.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import struct

from image import require, sha, file_sha
from shared import host_resources, host_work
import linux739
import rescue
import rom

RECOVERY = ('restore-boot', 'restore-system')
ACTIONS = ('rehearse', 'system', 'boot', 'accept-a', *RECOVERY)
HASHES = ('table', 'old_boot', 'old_system', 'old_prefix', 'new_boot', 'new_system', 'new_prefix')


def encode(plan):
    fields = {*HASHES, 'length', 'flags', 'action'}
    upgrade = 'bank' in plan
    if upgrade:
        fields.add('bank')
        require(type(plan['bank']) is int and plan['bank'] in rom.OVERLAY_BANKS and
                plan['flags'] == 127 and plan['action'] != 'accept-a', 'unexpected upgrade state')
    if 'reuse_system' in plan:
        fields.add('reuse_system')
    require(set(plan) == fields and plan['action'] in ACTIONS,
            'unexpected maintenance operation')
    if 'reuse_system' in plan:
        require(upgrade and plan['reuse_system'] is True and
                plan['action'] in ('rehearse', 'boot', 'restore-boot') and
                plan['old_system'] == plan['new_system'] and plan['old_prefix'] == plan['new_prefix'],
                'invalid read-only system upgrade')
    bank = plan.get('bank', 0)
    _, capacity = rom.bank_layout(bank)
    minimum = rom.BANK_SIZE + 4096
    require(type(plan['length']) is int and minimum <= plan['length'] <= capacity and
            not plan['length'] % 4096, 'unexpected system payload length')
    flags = plan['flags']
    require(type(flags) is int and 0 <= flags <= 127 and flags & 7 == 7 and flags & 56 and
            (upgrade or plan['action'].startswith('restore-') or
             (not flags & 64 if plan['action'] == 'accept-a' else flags == 63)), 'unexpected A flags')
    hashes = [plan[k] for k in HASHES]
    distinct = len(hashes) - (2 if plan.get('reuse_system') else 0)
    require(all(isinstance(h, str) and re.fullmatch('[0-9a-f]{64}', h) for h in hashes)
            and len(set(hashes)) == distinct, 'missing or duplicate operation fingerprints')
    data = struct.pack('<I', plan['length']) + b''.join(h.encode()+b'\0' for h in hashes) + bytes([flags])
    return data + struct.pack('<I', plan['bank']) if upgrade else data


def compile_flags(plan):
    flags = ['-DINSTALL_STAGE='+str(ACTIONS.index(plan['action'])+1),
             '-DPLAN_HASH="'+sha(encode(plan))+'"', '-DSTAGE_NAME="'+plan['action']+'"']
    if 'bank' in plan:
        flags.append('-DUPGRADE_BANK='+str(plan['bank']))
    if plan.get('reuse_system'):
        flags.append('-DREUSE_SYSTEM')
    return flags


def verify_tool(tree, meta):
    info = meta.get('maintenance')
    init = tree.resolve('init')
    require(('maintenance' in meta) == ('etc/install' in tree.rows) == (b'FAJITA SERVICE ' in init),
            'unannounced maintenance operation')
    if 'maintenance' not in meta:
        return
    require(set(info) == {'plan', 'key'} and re.fullmatch('[a-f0-9]{64}', info['key']) and
            meta['mode'] == 'panel' and 'rescue_copy' not in meta and
            set(meta['hardware']) == {'seconds', 'bytes', 'sha256', 'wifi'} and
            meta['hardware']['wifi'] is False and meta['hardware']['seconds'] == 120 and
            tree.resolve('etc/rescue') == (info['key']+'\n').encode() and
            all(tree.rows[name].mode == 0o100600 for name in ('etc/rescue', 'etc/install')),
            'invalid maintenance tool or transport')
    plan = info['plan']
    data = encode(plan)
    require(tree.resolve('etc/install') == data and sha(data).encode() in init and
            ('FAJITA SERVICE '+plan['action']+' '+meta['run_id']).encode() in init and
            (b'rehearsal\x00' in init) == (plan['action'] == 'rehearse') and b'/sys/class/block' in init,
            'inconsistent maintenance tool')


def read_json(path):
    return json.loads(path.read_bytes())


def record(path, data):
    with path.open('x') as f:
        json.dump(data, f, sort_keys=True, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())


def expected_ab(plan, *, after=False):
    encode(plan)
    marked = bool(plan['flags'] & 64 or (after and plan['action'] == 'accept-a'))
    return rescue.INITIAL | {'slot-retry-count:a': str((plan['flags'] >> 3) & 7),
                             'slot-successful:a': 'yes' if marked else 'no'}


def hash_with_prefix(path, prefix, bank=0):
    """Hash the complete partition with one fixed bank's new prefix."""
    offset, capacity = rom.bank_layout(bank)
    require(0 < len(prefix) <= capacity, 'wrong system bank')
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for start in range(0, offset, 1 << 20):
            length = min(1 << 20, offset - start)
            chunk = f.read(length)
            require(len(chunk) == length, 'short system backup')
            digest.update(chunk)
        digest.update(prefix)
        f.seek(len(prefix), os.SEEK_CUR)
        for data in iter(lambda: f.read(1 << 20), b''):
            digest.update(data)
    return digest.hexdigest()


def verify_installed(backup, previous, verified):
    """Check the previous boot plan against the accepted device and its actual loader."""
    from image import PAGE, verified_tree
    encode(previous)
    require(previous['action'] == 'boot' and
            verified['boot_a.img'] == previous['new_boot'] and verified['system_b.img'] == previous['new_system'],
            'backup differs from installed pair')
    table = verified['boot.gpt'] if 'bank' in previous else rescue.original_table_digest(
        (backup/'boot.gpt').read_bytes())
    require(table == previous['table'], 'boot partition table changed since installation')
    data = (backup/'boot_a.img').read_bytes()
    kernel, _, ramdisk = struct.unpack_from('<III', data, 8)
    end = PAGE + sum(n + (-n % PAGE) for n in (kernel, ramdisk))
    require(end <= rom.LIMIT and not any(data[end:]), 'invalid installed boot padding')
    tree = verified_tree(data[:end], data[PAGE:PAGE+kernel], 'xz')
    loader = tree.resolve('bin/load-pack')
    bank = previous.get('bank', 0)
    require(b'HARMATTAN-6T/1' in loader and b'androidboot.slot_suffix=' in loader and
            all((f'ROM bank={i}\n'.encode() in loader) == (bank == i) for i in (0, 1, *rom.OVERLAY_BANKS)) and
            b'CLOCK source=seed' in tree.resolve('init'),
            'installed loader differs from the previous plan')
    digest, size, _ = tree.resolve('etc/hardware.list').splitlines()[0].split()
    length = int(size)
    split = rom.envelope_bytes(length)
    require(0 < length <= rom.MAX_WIRE and
            previous['length'] > split,
            'wrong installed system length')
    with (backup/'system_b.img').open('rb') as f:
        f.seek(rom.bank_layout(bank)[0])
        old = f.read(previous['length'])
    require(len(old) == previous['length'] and sha(old) == previous['new_prefix'] and
            rom.wrap(old[PAGE:PAGE+length], dict(bytes=length, sha256=digest.decode('ascii'))) == old[:split],
            'installed system does not match its boot image')
    from tools.host import retail_layer
    import pr13_layer
    import io
    table = tree.resolve(pr13_layer.PLAN)
    require(len(table) == pr13_layer.TRIMMED['raw_bytes'] // retail_layer.PAGE * retail_layer.RECORD.size,
            'invalid installed page table')
    n = sum(4 + size for size, _, _ in retail_layer.RECORD.iter_unpack(table))
    require(rom.BANK_SIZE < n <= rom.OVERLAY_SIZE - rom.BANK_SIZE and
            old[split+n:] == bytes(-n % PAGE), 'invalid installed lower bounds or padding')
    plan, _ = retail_layer.inspect(io.BytesIO(old[split:split+n]), pr13_layer.PIN,
                                   size=pr13_layer.TRIMMED['raw_bytes'],
                                   expected_raw_sha256=pr13_layer.TRIMMED['trimmed_sha256'])
    require(table == plan, 'installed layer differs from its boot page table')


def derive(candidate, backup, verified, *, action, flags, previous=None, bank=0, data_id=None):
    """Use original and candidate bytes. Never copy addresses from a request."""
    system = (candidate/rom.NAME).read_bytes()
    boot = (candidate/'boot.img').read_bytes()
    require(0 < len(boot) <= rom.LIMIT and len(boot) % 4096 == 0 and boot.startswith(b'ANDROID!')
            and system.startswith(b'HARMATTAN-6T/1 system_b 2998927360 '), 'unexpected payloads')
    boot = boot.ljust(rom.BOOT_CAPACITY, b'\0')
    offset, capacity = rom.bank_layout(bank)
    tag = bytes(16)
    if data_id is not None:
        require(previous is not None and re.fullmatch('HT6[A-F0-9]{10}', data_id), 'invalid data upgrade')
        tag = data_id.encode().ljust(16, b'\0')
        with (backup/'boot_a.img').open('rb') as f:
            require(f.read(64)[48:64] != tag, 'trial could use installed data')
    require(rom.BANK_SIZE < len(system) <= capacity and boot[48:64] == tag,
            'invalid resident system length or boot tag')
    if previous is not None:
        old_bank = previous.get('bank', 0)
        old_offset, old_capacity = rom.bank_layout(old_bank)
        require(flags == 127 and action != 'accept-a' and bank in rom.OVERLAY_BANKS and
                (offset >= old_offset + old_capacity or old_offset >= offset + capacity),
                'upgrade requires a disjoint retail bank')
        verify_installed(backup, previous, verified)
    else:
        require(bank == 0, 'first install requires bank zero')
    with (backup/'system_b.img').open('rb') as f:
        f.seek(offset)
        old = f.read(len(system))
    require(len(old) == len(system) and (previous is not None or old[1080:1082] == b'\x53\xef'),
            'incorrect system_b backup')
    plan = dict(action=action, length=len(system), flags=flags,
                table=verified['boot.gpt'], old_boot=verified['boot_a.img'], old_system=verified['system_b.img'],
                old_prefix=sha(old), new_boot=sha(boot), new_system=hash_with_prefix(backup/'system_b.img', system, bank),
                new_prefix=sha(system))
    if previous is not None:
        plan['bank'] = bank
        # Compare the entire candidate with the disjoint bank in the verified
        # backup. The phone still checks both partitions and rehearses both
        # extents, but there is no system write or system rollback to request.
        if old == system:
            plan['reuse_system'] = True
    encode(plan)
    return plan


def data_for(plan, candidate, backup):
    """Everything is checked and buffered by the phone before a write can start."""
    action = plan['action']
    if action == 'accept-a':
        return
    if action in ('rehearse', 'system'):
        yield (candidate/rom.NAME).read_bytes(), plan['new_prefix']
    if action in ('rehearse', 'restore-system'):
        with (backup/'system_b.img').open('rb') as f:
            f.seek(rom.bank_layout(plan.get('bank', 0))[0])
            yield f.read(plan['length']), plan['old_prefix']
    if action in ('rehearse', 'boot'):
        yield (candidate/'boot.img').read_bytes().ljust(rom.BOOT_CAPACITY, b'\0'), plan['new_boot']
    if action in ('rehearse', 'restore-boot'):
        yield (backup/'boot_a.img').read_bytes(), plan['old_boot']


def check_rehearsal(proposal):
    """The installed settings may be present. The USB rehearsal must stay unpowered."""
    require('boot_a_spare' in proposal and proposal['original_files'] > 0 and
            proposal['wifi_included'] is True and proposal.get('resident_wlan_idle') is True and
            proposal['wifi_scan'] is False and proposal['ipv4_lease'] is False,
            'expected a verified A candidate and unpowered rehearsal')


def checked_context(path, action, flags):
    """Re-open every receipt for each operation, including a restoration."""
    import check_rom
    import hardware
    import paired_boot
    import verify

    paths = argparse.Namespace(**{k: Path(v).resolve(strict=True) for k, v in read_json(path).items()})
    host_work.durable(path, *vars(paths).values())
    paired_boot.require_release(read_json(paths.candidate/'manifest.json'), 'maintenance')
    proposal = check_rom.compare(paths)
    check_rehearsal(proposal)
    candidate = verify.check_build(paths.candidate, check_shader=True)
    paired_boot.require_release(candidate, 'maintenance')
    rehearsal = verify.check_build(paths.rehearsal, check_shader=True)
    require(candidate['hardware'].get('resident') is True and rehearsal['hardware'].get('resident') is True
            and candidate['hardware']['rom']['sha256'] == file_sha(paths.candidate/rom.NAME),
            'wrong resident candidate')
    diagnostic, audit, ab = check_rom.evidence(paths.survey, paths.survey_capture)
    require(linux739.same_kernel(diagnostic, candidate),
            'survey kernel differs from candidate')
    data = audit['boot_audit']
    upgrade = hasattr(paths, 'previous')
    expected = rescue.RESIDENT if upgrade else rescue.INITIAL
    require(ab == expected and data['slot'] == 'a' and data['suffixes'] == 1 and data['aliases'] == 0
            and audit['partitions']['system_b']['type'] == ('harmattan' if upgrade else 'ext')
            and data['gpt_error'] == 0 and data['attributes'] == {'a': rescue.backup_attribute(expected), 'b': 58}
            and data['entries'] == 96 and data['page'] == 4096 and data['a']['version'] == 0
            and data['a']['page'] == 4096 and all(v in ('same', 'different') for v in data['firmware'].values()),
            'unsupported boot-chain inventory')
    menu = verify.check_build(paths.menu, check_shader=True)
    require(linux739.same_kernel(menu, candidate), 'menu kernel differs from candidate')
    require(menu.get('power_check') and menu['hardware']['rom']['sha256'] == candidate['hardware']['rom']['sha256']
            and menu.get('pr13_overlay') == candidate.get('pr13_overlay')
            and menu.get('pr13_layer') == candidate.get('pr13_layer')
            and menu['entries']['usr/bin/fajita-power'] == candidate['entries']['usr/bin/fajita-power'],
            'power rehearsal did not exercise the candidate client')
    report = verify.check_panel(menu, paths.menu_capture)
    verify.check_paired_return(menu, paths.menu, paths.menu_capture, expected_ab=expected)
    require(not report['kernel_errors'] and report['retail_ui']['previews'] == ['off', 'restart', 'fastboot'],
            'power UI did not pass')
    hardware.require_active(report['hardware'])
    profile = read_json(paths.copy/'profile.json')
    require(profile['ab'] == expected, 'backup does not match the audited slot')
    verified = rescue.verify_backup(paths.copy, paths.backup, expected=candidate)
    for folder, meta in ((paths.survey, diagnostic), (paths.rehearsal, rehearsal), (paths.menu, menu)):
        peer = read_json(folder/'profile.json')
        paired_boot.check_target(peer, meta, panel=True)
        require(peer['ab'] == expected and all(peer[k] == profile[k]
                for k in ('model', 'ab', 'serial_sha256', 'panel_usb_id')),
                'evidence belongs to different phones')
    plan = derive(paths.candidate, paths.backup, verified, action=action, flags=flags,
                  previous=read_json(paths.previous) if upgrade else None,
                  bank=candidate['hardware']['rom'].get('bank', 0),
                  data_id=candidate['run_id'] if 'pr13_data' in candidate else None)
    require(sha((paths.candidate/'boot.img').read_bytes()) == candidate['sha256'] and
            plan['new_prefix'] == proposal['system_sha256'], 'image changed during checks')
    return paths, profile, plan


def check_step(folder, action, plan, source_profile, *, expected):
    """Validate a completed step, including its single-use request and paired return."""
    import paired_boot
    import clock_image
    import verify
    result = read_json(folder/'receipt.json')
    build = Path(result['build'])
    meta = verify.check_build(build)
    require(linux739.same_kernel(meta, expected),
            'maintenance tool kernel differs from candidate')
    req, back = read_json(folder/'request.json'), read_json(folder/'return.json')
    ready = read_json(folder/'ready.json')
    tool = meta['maintenance']
    old = tool['plan']
    peer = read_json(build/'profile.json')
    paired_boot.check_target(peer, meta, panel=True)
    require(all(peer[k] == source_profile[k] for k in ('model', 'serial_sha256', 'panel_usb_id'))
            and peer['ab'] == expected_ab(old) and old['action'] == action and
            old.get('bank') == plan.get('bank') and
            all(old[k] == plan[k] for k in (*HASHES, 'length')) and
            req['before'] == back['before'] and req['sha256'] == meta['sha256'] == back['image'] and
            req['boot_sha256'] == sha(clock_image.stamp((build/'boot.img').read_bytes(), req['host_utc'])) and
            req['run_id'] == meta['run_id'] == result['run_id'] and result['status'] == 'verified' and
            result['stage'] == action and result['digest'] == sha(encode(old)) and
            ready == dict(digest=result['digest'], stage=action, run_id=meta['run_id']) and
            (build/'stage-requested').read_text() == meta['sha256']+'\n' and
            1 <= back['elapsed'] <= 425, 'unmatched maintenance receipt for '+action)
    paired_boot.validate_phone(peer, back['before'])
    paired_boot.validate_phone({'ab': expected_ab(old, after=True)}, back['after'])


def before_trial(folder, plan):
    """Require the on-phone rehearsal and every applicable partition receipt."""
    if plan.get('reuse_system'):
        encode(plan)
        require(not any((folder/name).exists() for name in ('system', 'restore-system')),
                'unexpected system operation during read-only upgrade')
        return ('rehearse',)
    return ('rehearse', 'system')


def check_history(folder, plan, profile, candidate):
    action = plan['action']
    required = {
        'rehearse': (), 'system': ('rehearse',), 'boot': before_trial(folder, plan),
        'accept-a': ('rehearse', 'system', 'boot'), 'restore-boot': ('boot',), 'restore-system': ('system',),
    }
    if action == 'restore-system' and (folder/'boot').exists():
        # A newer boot image depends on the resident envelope. Never
        # consume the system recovery tool while boot is still installed.
        required[action] += ('boot', 'restore-boot')
    expected = read_json(candidate/'manifest.json')
    for previous in required[action]:
        check_step(folder/previous, previous, plan, profile, expected=expected)
    if action in ('boot', 'accept-a'):
        import desktop_boot
        meta = expected
        desktop_boot.check_payload(candidate, plan, meta)
        desktop_boot.check_return(folder, 'trial', profile, plan, meta)
        require(not any((folder/name).exists() for name in ('restore-boot', 'restore-system')),
                'cannot continue during recovery')
        if action == 'accept-a':
            status = desktop_boot.check_return(folder, 'first', profile, plan, meta)
            require(status == expected_ab(plan), 'A flags differ from first paired return')


class Service:
    """The caller supplies no raw messages or device files."""
    def __init__(self, plan, paths):
        self.plan = plan
        self.paths = paths
        self.complete = False

    def exchange(self, build, meta, out, utc):
        tool = meta['maintenance']
        key = rescue.private_file(build/'one-use.key', 32).read_bytes()
        require(tool['plan'] == self.plan and sha(key) == tool['key'], 'changed tool or key')
        stage, rid = self.plan['action'], meta['run_id']
        digest = sha(encode(self.plan))
        with rescue.connect(meta) as fd:
            channel = rescue.Channel(fd, duration=330, wait=95)
            channel.send(key)
            hello = re.fullmatch(f'FAJITA SERVICE {stage} {rid} ([0-9]{{10}})', channel.line())
            require(hello and utc <= int(hello[1]) <= utc+60, 'unmatched service handshake')
            print('Checking GPT and both full partition digests on the phone', flush=True)
            status = channel.line()
            ready = re.fullmatch(f'VERIFIED {rid} ([0-9]{{10}}) {digest}', status)
            require(ready and utc <= int(ready[1]) <= utc+160, 'device layout or full digest mismatch')
            for data, pin in data_for(self.plan, self.paths.candidate, self.paths.backup):
                require(sha(data) == pin, 'different stage input')
                channel.send(data)
                print(len(data), 'bytes dispatched', flush=True)
            require(channel.line() == 'READY '+digest and not channel.buf, 'phone rejected stage, no confirmation')
            record(out/'ready.json', dict(digest=digest, stage=stage, run_id=rid))
            channel.send(digest.encode())
            print('Phone acknowledged all inputs. Awaiting local readback.', flush=True)
            result = channel.line()
            require(result == 'RESULT 0 '+digest and not channel.buf,
                    'missing or failed final on-phone readback, inspect before proceeding')
            self.complete = True

    def check_return(self, phone):
        import paired_boot
        ab = expected_ab(self.plan, after=self.complete)
        peer = paired_boot.PairedPhone(phone.profile | dict(ab=ab), phone.fastboot)
        return peer.check()


def perform(paths, source_profile, plan, folder, build, fastboot):
    import paired_boot
    import verify
    host_work.durable(build, folder, *vars(paths).values())
    host_work.check(clean=True)
    host_resources.check_space(build, 0.125, folder, 0.125)
    build = build.resolve(strict=True)
    meta = verify.check_build(build, check_shader=True)
    tool = meta['maintenance']
    require(plan == tool['plan'] and file_sha(rescue.private_file(build/'one-use.key', 32)) == tool['key'],
            'unpaired operation or one-use key')
    candidate_meta = read_json(paths.candidate/'manifest.json')
    paired_boot.require_release(candidate_meta, 'maintenance')
    require(linux739.same_kernel(meta, candidate_meta) and
            verify.compare_retail(meta, paths.rootfs) > 0, 'maintenance inputs did not match')
    profile = {k: source_profile[k] for k in ('model', 'serial_sha256', 'panel_usb_id')}
    profile.update(ab=expected_ab(plan), maintenance=tool['key'], image_sha256=meta['sha256'],
                   hardware_sha256=meta['hardware']['sha256'], wifi_calibration_readonly=False)
    paired_boot.check_target(profile, meta, panel=True)
    phone = paired_boot.PairedPhone(profile, fastboot)
    evidence = verify.check_panel(verify.check_build(paths.survey), paths.survey_capture)['hardware']['partitions']
    sizes, _, _ = paired_boot.PairedPhone(profile | dict(storage_survey=True), fastboot).check_layout(evidence)
    require(sizes['boot_a'] == rom.BOOT_CAPACITY and sizes['system_b'] == rom.CAPACITY, 'layout changed')
    out = folder/plan['action']
    require(not out.exists() and not out.is_symlink(), 'need a fresh operation directory')
    service = Service(plan, paths)
    with (build/'boot.img').open('rb') as base:
        fcntl.flock(base, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not (build/'stage-requested').exists(), 'tool already used')
        out.mkdir(mode=0o700, exist_ok=False)
        record(build/'profile.json', profile)
        with (build/'stage-requested').open('x') as f:
            f.write(meta['sha256']+'\n')
        before, after, elapsed = phone._transfer(build, meta, None, out, None, None, service=service)
        record(out/'return.json', dict(before=before, after=after, elapsed=elapsed, image=meta['sha256']))
    if phone.panel_error:
        raise ValueError('interrupted operation, inspect receipts, no retry') from phone.panel_error
    require(service.complete, 'no verified service result')
    record(out/'receipt.json', dict(build=str(build), digest=sha(encode(plan)), stage=plan['action'],
                                   status='verified', run_id=meta['run_id']))
    check_step(out, plan['action'], plan, profile, expected=candidate_meta)
    print('Verified', plan['action'], 'on device, paired return after', elapsed, 's', flush=True)


def check_intent(action, execute, trial_observed, desktop_observed):
    # Permit offline recovery provisioning before any phone write. Acceptance
    # plans must always use the actual post-boot state and an observed desktop.
    require((execute and action == 'boot') == trial_observed, 'boot write requires observed trial')
    require((action == 'accept-a') == desktop_observed, 'A acceptance requires observed boot and desktop')


def main():
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--context', type=Path, required=True, help='private evidence paths')
    ap.add_argument('--history', type=Path, required=True, help='private directory of stage receipts')
    ap.add_argument('--action', required=True, choices=ACTIONS)
    ap.add_argument('--flags', type=int, help='expected observed A attribute byte, defaults to the audited state')
    ap.add_argument('--trial-observed', action='store_true',
                    help='confirm visible trial, touch and live return through the power menu')
    ap.add_argument('--desktop-observed', action='store_true',
                    help='confirm hands-on boot from storage, working desktop and return to fastboot')
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument('--prepare', type=Path, help='offline only, emit one private build plan')
    group.add_argument('--execute-once', type=Path, metavar='TOOL', help='request exactly the selected operation')
    ap.add_argument('--fastboot', type=Path)
    args = ap.parse_args()
    host_work.durable(args.context, args.history, args.execute_once, args.prepare)
    check_intent(args.action, bool(args.execute_once), args.trial_observed, args.desktop_observed)
    require(not args.execute_once or args.fastboot, 'missing paired fastboot tool')
    flags = args.flags if args.flags is not None else (127 if 'previous' in read_json(args.context) else 63)
    paths, profile, plan = checked_context(args.context, args.action, flags)
    if args.execute_once or args.action == 'accept-a':
        check_history(args.history, plan, profile, paths.candidate)
    if args.prepare:
        record(args.prepare, plan)
        print('Verified proposal for', args.action, 'without device access')
    else:
        perform(paths, profile, plan, args.history, args.execute_once, args.fastboot)


if __name__ == '__main__':
    main()
