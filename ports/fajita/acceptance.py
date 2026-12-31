#!/usr/bin/env python3
"""Plan, supervise and review an offline 7.3.9 replay batch."""
import argparse
from contextlib import contextmanager, redirect_stdout
from functools import partial
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import host_io
from shared import host_resources, host_work
from tools.host import artifacts
import image_store
from image import file_sha, require, sha


def expected_session(case):
    from retail_ui import CORE_REPLAYS
    if case == 'power':
        return 'configured-usb-power'
    return 'configured-ram' if case in CORE_REPLAYS else 'isolated-ram'


def plan(stage, extra=0):
    from check_gles import replay_cases
    require(extra >= 0, 'extra replay count must be nonnegative')
    cases = () if stage == 'power' else replay_cases(stage)
    if stage in ('power', 'full'):
        cases += ('power',)
    # No assumed sharing. Allow a 64 MiB boot image, a 128 MiB payload
    # and 192 MiB of capture/review data per retained run, plus one build.
    runs = [f'{i:02}-{name}' for i, name in enumerate(cases, 1)]
    sessions = {run: expected_session(case) for run, case in zip(runs, cases, strict=True)}
    return dict(stage=stage, runs=runs, sessions=sessions, extra=extra, retained_mib=384*(len(runs)+extra),
                work_mib=512, cache_mib=0 if stage == 'power' and not extra else host_resources.cache_mib(),
                reserve_mib=1024*host_resources.RESERVE)


def record(path, fields):
    with open(path, 'x', encoding='utf-8', opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
        json.dump(fields, out, sort_keys=True, indent=2)
        out.write('\n')
        out.flush()
        os.fsync(out.fileno())


def candidate():
    """Include local edits to build, device and checker sources, even before commit."""
    root = Path(__file__).resolve().parents[2]
    paths = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard',
                                     '--', 'core', 'adapters', 'ports/fajita', 'tools', 'scripts'], cwd=root)
    items = {}
    for name in sorted(os.fsdecode(paths).split('\0')):
        if not name or name.endswith('.md') or 'tests' in Path(name).parts:
            continue
        path = root/name
        items[name] = file_sha(path) if path.is_file() else None
    require(items.get('ports/fajita/verify.py'), 'missing acceptance sources')
    return dict(source=sha(json.dumps(items, sort_keys=True).encode()),
                verifier=items['ports/fajita/verify.py'], builder=items['ports/fajita/build.py'])


def batch(out, budget, command):
    host_work.durable(out)
    host_work.check(clean=True)
    space = sum(budget[k] for k in ('retained_mib', 'work_mib', 'cache_mib'))/1024
    with host_resources.reserve_space(out, space, retained=budget['retained_mib']/1024) as lease:
        out.mkdir(mode=0o700, parents=True)
        out = out.resolve()
        record(out/'plan.json', budget | dict(candidate=candidate(), started=int(time.time())))
        with host_work.session(out, 'batch') as work:
            env = os.environ | host_work.environment(work) | lease
            env.update(HARMATTAN_BATCH=str(out), HARMATTAN_CACHE=str(work/'cache'))
            status = host_work.execute(command, env=env)
        # A missing exit record means interrupted or incomplete. Never infer a
        # device pass from the supervisor or resume a previous batch.
        retained = artifacts.used(artifacts.inventory(base=out))
        excess = retained - (budget['retained_mib'] << 20)
        if excess > 0:
            record(out/'exit.json', dict(driver_status=status, retention_overrun_bytes=excess))
            raise ValueError('batch retention estimate exceeded, evidence kept. Review the plan and --extra.')
        record(out/'exit.json', dict(driver_status=status))
        return status


def digests(folder, names):
    result = {}
    for name in names:
        path = folder/name
        require(not path.is_symlink() and path.is_file(), 'missing or linked '+name)
        result[name] = file_sha(path)
    return result


@contextmanager
def image_output(args):
    """Stage every 6T image. Only verified, identical comparisons are disposable."""
    ref = getattr(args, 'compare_with', None)
    out = args.out.resolve()
    temporary = host_work.temporary(args.out)
    custom = getattr(args, 'image_store', None)
    require(not (ref and custom), 'a cold comparison cannot use the image store')
    store = None
    if temporary:
        require(not custom, 'a disposable build cannot use a retained image store')
        store = host_work.require_active(out)/image_store.DIRECTORY
    elif not ref:
        store = custom or image_store.default_store(out)
        host_work.durable(out, store)
    if store:
        require(not store.resolve().is_relative_to(out) and not out.is_relative_to(store.resolve()),
                'keep the image store separate from the output')
        require(host_resources.volume(store).stat().st_dev == host_resources.volume(out).stat().st_dev,
                'use an image store on the output volume')
    rom = getattr(args, 'rehearse_rom', False) or getattr(args, 'power_check', False) or (
        getattr(args, 'standalone_a', None) is not None)
    names = ('boot.img', 'system_b.img' if rom else 'hardware.gz', 'manifest.json')
    space = 0.5
    if getattr(args, 'pr13_layer', None):
        import pr13_layer
        names = ('boot.img', 'hardware.gz', 'retail.z', 'manifest.json')
        space += pr13_layer.SPACE_GIB
    if ref:
        import verify
        host_work.durable(ref, out)
        require(not args.run_id, 'comparison uses the original run ID')
        with host_io.measure('reference'):
            meta, _, _ = verify.check_retail_build(ref, args.rootfs, check_shader=True)
            require(meta.get('usb_id') == args.panel_usb and bool(meta.get('power_check')) == args.power_check,
                    'wrong paired reference')
            before = digests(ref, names)
    cache = getattr(args, 'build_cache', None)
    budget = host_resources.cache_mib(comparison=bool(ref)) if cache else 0
    batch_dir = os.environ.get('HARMATTAN_BATCH')
    planned = batch_dir and not (ref or temporary) and (
        getattr(args, 'replay_739', None) or getattr(args, 'power_check', False))
    if planned:
        identity = candidate()
        require(identity == json.loads((Path(batch_dir)/'plan.json').read_bytes())['candidate'],
                'candidate changed before build')
    with host_resources.reserve_space(out, space, cache, budget/1024, store=store):
        out.mkdir(mode=0o700, parents=True)
        if ref:
            record(out/'reference.json', before)
        if store:
            store.mkdir(mode=0o700, parents=True, exist_ok=True)
            image_store.check_store(store, out, temporary=temporary)
        with host_work.session(out, 'comparison' if ref else 'image') as work:
            staged = work/'image'
            build = argparse.Namespace(**vars(args))
            build.out = staged
            build.write_product = partial(image_store.write_product, store=store)
            build.cache_mib = budget
            if ref:
                build.run_id = meta['run_id']
                sources = {name: (ref/name, before[name]) for name in names}
                build.write_product = partial(image_store.write_product, reference=sources)
                if cache:
                    # Keep the XZ recipe but isolate even a misbehaving producer.
                    build.build_cache = work/'cold-cache'
                    build.build_cache.mkdir(mode=0o700)
            with host_io.measure('assemble'):
                yield build
            if ref:
                with host_io.measure('compare'):
                    after = digests(staged, names)
                    record(out/'rebuild.json', after)
                    verify.check_retail_build(staged, args.rootfs, check_shader=True)
                    require(before == after == digests(ref, names), 'changed rebuild or reference, inspect unmatched/')
                record(out/'matched.json', after)
                for name in names:
                    (staged/name).unlink()
                staged.rmdir()
                print('Verified identical offline rebuild')
            else:
                with host_io.measure('store'):
                    image_store.publish(staged, out, store, names, temporary=temporary)
                if planned:
                    require(identity == candidate(), 'candidate changed during build')
                    record(out/'candidate.json', dict(candidate=identity, case=getattr(args, 'replay_739', None) or 'power',
                                                       manifest=file_sha(out/'manifest.json')))


REVIEW_ERRORS = (ValueError, OSError, KeyError, TypeError, SystemExit)


def startup_observation(folder, rootfs, manifest):
    """Independent diagnostics for a failed core run. Never grant coverage here."""
    import replay_trace
    import upstart
    import verify
    status = folder/'status'
    meta, _, _ = verify.check_retail_build(folder, rootfs, check_shader=True)
    require(file_sha(folder/'manifest.json') == manifest, 'changed capture manifest')
    upstart.check_mode(meta)
    paired = verify.check_paired_return(meta, folder, status)
    text = (status/'report.txt').read_text(errors='replace')
    require(text.startswith('HARMATTAN-RAM '+meta['run_id']+'\n'), 'unexpected report')
    chain = upstart.receipt(text, meta)
    events = []
    counts = replay_trace.check(status, text, version=meta['trace_version'], retain=events)
    upstart.check_replay_start(text, events)
    return dict(init_done=chain['boot']['init_done'], services=chain['services'],
                replay_after=chain['replay_after'], trace_images=counts['image'],
                slots_unchanged=paired['slots_unchanged'], elapsed=paired['elapsed'])


def review_run(folder, case, identity, rootfs, *, observations=None):
    """Revalidate original inputs, request, capture, A/B return and scenario before taking credit."""
    import paired_boot
    import retail_ui
    import verify
    status = folder/'status'
    manifest = folder/'manifest.json'
    digest = file_sha(manifest)
    require(json.loads((folder/'candidate.json').read_bytes()) ==
            dict(candidate=identity, case=case, manifest=digest), 'wrong candidate or case')
    meta = json.loads(manifest.read_bytes())
    hw = meta['hardware']
    require((folder/'ui-check-requested').read_text() == meta['sha256']+'\n' and
            meta['mode'] == 'ui-check' and hw['wifi'] is False and 'wcn739' not in hw and
            meta.get('chinese') is True and hw['seconds'] == retail_ui.CHECK_SECONDS,
            'wrong one-use ticket or session')
    args = [str(folder), '--capture', str(status), '--rootfs', str(rootfs), '--check-shader', '--require-hardware']
    if case == 'power':
        require(meta.get('power_check') is True and hw.get('resident') is True and
                hw['rom']['source'] == 'usb', 'expected the USB Power rehearsal')
    else:
        require(retail_ui.replay_case(meta) == case and not hw.get('resident') and
                not {'performance', 'power_check', 'gles_reference', 'pr13_layer'}.intersection(meta),
                'wrong 7.3.9 RAM replay')
        if meta.get('probe'):
            args.extend(['--probe', meta['probe']])
    if expected_session(case) == 'isolated-ram':
        require('upstart' not in meta, 'wrong diagnostic session')
    else:
        require(meta.get('upstart') == 'networks' and meta.get('pr13_setup') == 'configured',
                'expected configured Upstart')
    with redirect_stdout(io.StringIO()):
        try:
            result = verify.main(args)
        except REVIEW_ERRORS:
            if observations is not None and case in retail_ui.CORE_REPLAYS:
                try:
                    observations['startup_only'] = startup_observation(folder, rootfs, digest)
                except REVIEW_ERRORS as exc:
                    observations['startup_error'] = str(exc)
            raise
    ui = result['retail_ui']
    chain = ui.get('upstart', {})
    if case != 'power':
        paired_boot.replay_summary(case, result)
    else:
        require(chain.get('boot', {}).get('init_done') is True and result['paired_return']['slots_unchanged'],
                'incomplete Power startup or return')
    request = json.loads((status/'request.json').read_bytes())
    return dict(session=expected_session(case), evidence='paired-recheck', image=meta['sha256'],
                mode=meta['mode'], chinese=meta['chinese'], radio='offline', seconds=hw['seconds'],
                frames=ui['frames'], replay_after=chain.get('replay_after'),
                payload=hw['sha256'], retail=meta['retail_sha256'], kernel=meta['kernel_sha256'],
                dtb=meta['dtb_sha256'], upstart=meta.get('upstart'), setup=meta.get('pr13_setup'),
                services=chain.get('services', []), init_done=chain.get('boot', {}).get('init_done'),
                started=request['host_utc'], elapsed=result['paired_return']['elapsed'])


def review(out, rootfs, *, stage=None):
    """A clean driver exit alone never establishes replay coverage."""
    budget = json.loads((out/'plan.json').read_bytes())
    require(stage is None or stage == budget['stage'], 'requested stage differs from recorded plan')
    expected = plan(budget['stage'])
    require(budget['runs'] == expected['runs'] and budget['sessions'] == expected['sessions'],
            'changed replay checklist')
    identity = budget['candidate']
    end = budget['started']
    runs, images = {}, set()
    for name in expected['runs']:
        folder = out/name
        planned = dict(expected_session=expected['sessions'][name])
        if not folder.is_dir():
            runs[name] = planned | dict(status='untested')
            continue
        observations = {}
        try:
            row = review_run(folder, name.split('-', 1)[1], identity, rootfs, observations=observations)
            require(row['image'] not in images and row['started'] >= end, 'repeated image or wrong run order')
            images.add(row['image'])
            end = row['started'] + row['elapsed']
            runs[name] = planned | row | dict(status='passed')
        except REVIEW_ERRORS as error:
            runs[name] = planned | observations | dict(status='failed', reason=str(error))
    clean = (out/'exit.json').is_file() and json.loads((out/'exit.json').read_bytes()) == {'driver_status': 0}
    return dict(candidate=identity, checker=candidate(), stage=budget['stage'], runs=runs,
                replays_complete=clean and all(v['status'] == 'passed' for v in runs.values()),
                driver_completed=clean, extra_unassessed=budget['extra'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('plan', 'run', 'review'))
    parser.add_argument('--stage', choices=('quick', 'graphics', 'core', 'full', 'power'))
    parser.add_argument('--extra', type=int, default=0, help='additional retained targeted runs')
    parser.add_argument('--out', type=Path, required=True, help='private batch directory')
    parser.add_argument('--rootfs', type=Path, help='locked retail filesystem for a batch review')
    args_list = list(sys.argv[1:] if argv is None else argv)
    split = args_list.index('--') if '--' in args_list else len(args_list)
    args = parser.parse_args(args_list[:split])
    command = args_list[split+1:]
    if bool(command) != (args.action == 'run'):
        parser.error('only run takes a foreground driver after --')
    if bool(args.rootfs) != (args.action == 'review'):
        parser.error('review requires --rootfs, plan and run do not use it')
    if args.action == 'review':
        if args.extra:
            parser.error('review reads extra runs from the recorded plan')
        report = review(args.out, args.rootfs, stage=args.stage)
        print(json.dumps(report, indent=2))
        return 0 if report['replays_complete'] else 1
    budget = plan(args.stage or 'full', args.extra)
    print(json.dumps(budget, indent=2), flush=True)
    if command:
        return batch(args.out, budget, command)
    space = sum(budget[k] for k in ('retained_mib', 'work_mib', 'cache_mib'))/1024
    host_resources.check_space(args.out, space, retained=budget['retained_mib']/1024)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
