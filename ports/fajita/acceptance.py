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
import replay_plan
from image import file_sha, require, sha

LAYER_SESSIONS = frozenset(('configured-overlay', 'configured-usb-power'))


def expected_session(case, *, version=replay_plan.VERSION):
    from retail_ui import CONFIGURED_REPLAYS
    if case == 'power':
        return 'configured-usb-power'
    if case in replay_plan.overlay_replays(version):
        return 'configured-overlay'
    return 'configured-ram' if case in CONFIGURED_REPLAYS else 'isolated-ram'


def plan(stage, extra=0, *, cases=None, impact=None, version=replay_plan.VERSION):
    require(type(extra) is int and extra >= 0, 'extra replay count must be nonnegative')
    if stage == 'power':
        require(cases is None and impact is None, 'Power requires a separate stage')
        require(type(version) is int and version in replay_plan.ORDERS, 'unknown replay checklist version')
        cases = ()
    else:
        cases = replay_plan.replay_cases(stage, cases=cases, impact=impact, version=version)
    if stage in ('power', 'full'):
        cases += ('power',)
    # Allow a 64 MiB boot image, a 128 MiB payload and 192 MiB of capture
    # data per run. One sealed layer is shared by all OverlayFS runs. A serial
    # cold comparison or staging operation also needs its own private copy.
    # Power embeds another copy inside the bounded USB envelope.
    runs = [f'{i:02}-{name}' for i, name in enumerate(cases, 1)]
    sessions = {run: expected_session(case, version=version) for run, case in zip(runs, cases, strict=True)}
    layer_mib = 0
    if LAYER_SESSIONS.intersection(sessions.values()):
        from tools.host.retail_layer import WIRE_LIMIT
        layer_mib = WIRE_LIMIT >> 20
    if 'power' in cases:
        import rom
        layer_mib += (rom.OVERLAY_SIZE - rom.BANK_SIZE) >> 20
    selection = dict(cases=list(cases), impact=list(impact or ())) if stage == 'targeted' else {}
    return dict(stage=stage, checklist_version=version, runs=runs, sessions=sessions,
                topics=replay_plan.topics(cases), **selection, **replay_plan.estimate(cases, version=version),
                extra=extra, retained_mib=384*(len(runs)+extra) + layer_mib,
                work_mib=512 + layer_mib,
                cache_mib=0 if stage == 'power' and not extra else host_resources.cache_mib(),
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
                                     '--', 'common', 'core', 'adapters', 'ports/fajita', 'tools', 'scripts'], cwd=root)
    # toolchain.py compiles these clients into the AppGL, Apps and game images.
    clients = {'ports/fajita/tests/'+n for n in ('appgl.c', 'egl_image_test.c', 'game_audio.c')}
    items = {}
    for name in sorted(os.fsdecode(paths).split('\0')):
        if not name or name.endswith('.md') or ('tests' in Path(name).parts and name not in clients):
            continue
        path = root/name
        items[name] = file_sha(path) if path.is_file() else None
    require(items.get('ports/fajita/verify.py'), 'missing acceptance sources')
    native = {k: v for k, v in items.items() if not k.endswith('.py')}
    return dict(source=sha(json.dumps(items, sort_keys=True).encode()),
                native_sources=sha(json.dumps(native, sort_keys=True).encode()),
                verifier=items['ports/fajita/verify.py'], builder=items['ports/fajita/build.py'])


def batch(out, budget, command):
    host_work.durable(out)
    host_work.check(clean=True)
    space = sum(budget[k] for k in ('retained_mib', 'work_mib', 'cache_mib'))/1024
    with host_resources.reserve_space(out, space, retained=budget['retained_mib']/1024) as lease:
        out.mkdir(mode=0o700, parents=True)
        out = out.resolve()
        record(out/'plan.json', budget | dict(candidate=candidate(), started=int(time.time())))
        frozen = file_sha(out/'plan.json')
        with host_work.session(out, 'batch') as work:
            env = os.environ | host_work.environment(work) | lease
            env.update(HARMATTAN_BATCH=str(out), HARMATTAN_CACHE=str(work/'cache'),
                       HARMATTAN_PLAN_SHA256=frozen)
            status = host_work.execute(command, env=env)
        # A missing exit record means interrupted or incomplete. Never infer a
        # device pass from the supervisor or resume a previous batch.
        retained = artifacts.used(artifacts.inventory(base=out))
        excess = retained - (budget['retained_mib'] << 20)
        receipt = dict(driver_status=status, plan_sha256=frozen)
        if excess > 0:
            receipt['retention_overrun_bytes'] = excess
        record(out/'exit.json', receipt)
        require(excess <= 0, 'batch retention estimate exceeded, evidence kept. Review the plan and --extra.')
        require(file_sha(out/'plan.json') == frozen, 'batch plan changed during execution')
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
    overlay = getattr(args, 'pr13_overlay', False)
    if getattr(args, 'pr13_layer', None) or overlay:
        import pr13_layer
        if overlay:
            source, layer_cache = pr13_layer.overlay_input(args)
        names = (*names[:2], 'retail.z', 'manifest.json')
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
            if overlay:
                if source is None:
                    source = work/pr13_layer.NAME
                    pr13_layer.pack_layer(args.rootfs, source, full=False)
                build.pr13_layer = source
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
                    if overlay and layer_cache is not None:
                        pr13_layer.cache_trim(layer_cache, out/pr13_layer.NAME, source)
                if planned:
                    require(identity == candidate(), 'candidate changed during build')
                    record(out/'candidate.json', dict(candidate=identity, case=getattr(args, 'replay_739', None) or 'power',
                                                       manifest=file_sha(out/'manifest.json')))


REVIEW_ERRORS = (ValueError, OSError, KeyError, TypeError, SystemExit)


def startup_observation(folder, rootfs, manifest):
    """Independent diagnostics for a failed configured RAM run. Never grant coverage here."""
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


def recorded_manifest(folder, case, identity):
    manifest = (folder/'manifest.json').read_bytes()
    digest = sha(manifest)
    require(json.loads((folder/'candidate.json').read_bytes()) ==
            dict(candidate=identity, case=case, manifest=digest), 'wrong candidate or case')
    return json.loads(manifest), digest


def check_session(meta, case, *, version=replay_plan.VERSION):
    """Apply the same session boundaries before a paired request and during review."""
    import retail_ui
    session = expected_session(case, version=version)
    if session in LAYER_SESSIONS:
        import pr13_layer
        require('pr13_overlay' in meta and 'pr13_layer' in meta, 'expected OverlayFS replay')
        pr13_layer.check_mode(meta)
    else:
        require(not {'pr13_overlay', 'pr13_layer'}.intersection(meta), 'unexpected layer in replay batch')
    hw = meta['hardware']
    require(meta['mode'] == 'ui-check' and hw['wifi'] is False and 'wcn739' not in hw and
            meta.get('chinese') is True and hw['seconds'] == retail_ui.CHECK_SECONDS, 'wrong session')
    if case == 'power':
        require(meta.get('power_check') is True and hw.get('resident') is True and
                hw['rom']['source'] == 'usb', 'expected the USB Power rehearsal')
    else:
        require(retail_ui.replay_case(meta) == case and not hw.get('resident') and
                retail_ui.action_inputs(meta) and
                not {'performance', 'power_check', 'gles_reference'}.intersection(meta),
                'wrong 7.3.9 RAM replay')
    if session == 'isolated-ram':
        require('upstart' not in meta, 'wrong diagnostic session')
    else:
        require(meta.get('upstart') == 'networks' and meta.get('pr13_setup') == 'configured',
                'expected configured Upstart')
    return session


def review_run(folder, case, identity, rootfs, *, observations=None, version=replay_plan.VERSION):
    """Revalidate original inputs, request, capture, A/B return and scenario before taking credit."""
    import paired_boot
    import verify
    status = folder/'status'
    meta, digest = recorded_manifest(folder, case, identity)
    hw = meta['hardware']
    require((folder/'ui-check-requested').read_text() == meta['sha256']+'\n', 'wrong one-use ticket')
    session = check_session(meta, case, version=version)
    args = [str(folder), '--capture', str(status), '--rootfs', str(rootfs), '--check-shader', '--require-hardware']
    if case != 'power' and meta.get('probe'):
        args.extend(['--probe', meta['probe']])
    with redirect_stdout(io.StringIO()):
        try:
            result = verify.main(args)
        except REVIEW_ERRORS:
            if observations is not None and session in ('configured-ram', 'configured-overlay'):
                try:
                    observations['startup_only'] = startup_observation(folder, rootfs, digest)
                except REVIEW_ERRORS as exc:
                    observations['startup_error'] = str(exc)
            raise
    ui = result['retail_ui']
    chain = ui.get('upstart', {})
    if case != 'power':
        paired_boot.replay_summary(case, result, layer='pr13_layer' in meta)
    else:
        require(chain.get('boot', {}).get('init_done') is True and result['paired_return']['slots_unchanged'],
                'incomplete Power startup or return')
    request = json.loads((status/'request.json').read_bytes())
    return dict(session=session, evidence='paired-recheck', image=meta['sha256'],
                layer=meta.get('pr13_layer', {}).get('sha256'),
                mode=meta['mode'], chinese=meta['chinese'], radio='offline', seconds=hw['seconds'],
                frames=ui['frames'], replay_after=chain.get('replay_after'),
                payload=hw['sha256'], retail=meta['retail_sha256'], kernel=meta['kernel_sha256'],
                dtb=meta['dtb_sha256'], upstart=meta.get('upstart'), setup=meta.get('pr13_setup'),
                services=chain.get('services', []), init_done=chain.get('boot', {}).get('init_done'),
                started=request['host_utc'], elapsed=result['paired_return']['elapsed'])


def checked_plan(budget):
    """Validate the recorded expansion. Later suggestions cannot change archived cases."""
    version = budget.get('checklist_version', 1)
    expected = plan(budget['stage'], budget['extra'], cases=budget.get('cases'), version=version)
    require(budget['runs'] == expected['runs'] and budget['sessions'] == expected['sessions'],
            'changed replay checklist')
    if version != 1:
        require(budget.get('topics') == expected['topics'] and budget.get('cases') == expected.get('cases'),
                'changed replay coverage')
    if budget['stage'] == 'targeted':
        require(isinstance(budget.get('impact'), list) and all(isinstance(k, str) for k in budget['impact']),
                'invalid recorded impact')
    else:
        require('impact' not in budget, 'unexpected impact')
    return expected


def review(out, rootfs, *, stage=None, cases=None, impact=None, only=None):
    """A clean driver exit alone never establishes replay coverage."""
    raw = (out/'plan.json').read_bytes()
    budget = json.loads(raw)
    require(stage is None or stage == budget['stage'], 'requested stage differs from recorded plan')
    expected = checked_plan(budget)
    version = expected['checklist_version']
    if cases is not None or impact is not None:
        requested = plan('targeted', cases=cases, impact=impact)
        require(budget['stage'] == 'targeted' and requested['runs'] == expected['runs'],
                'requested cases differ from recorded plan')
    if only is not None:
        require(only and len(set(only)) == len(only) and set(only) <= set(expected['runs']),
                'select distinct recorded run names for an offline recheck')
    receipt = json.loads((out/'exit.json').read_bytes()) if (out/'exit.json').is_file() else None
    success = dict(driver_status=0)
    if version != 1:
        success['plan_sha256'] = sha(raw)
        require(receipt is None or isinstance(receipt, dict) and receipt.get('plan_sha256') == sha(raw),
                'changed batch plan')
    identity = budget['candidate']
    end = budget['started']
    runs, images = {}, set()
    layer = None
    for name in expected['runs']:
        if only is not None and name not in only:
            continue
        folder = out/name
        planned = dict(expected_session=expected['sessions'][name])
        if not folder.is_dir():
            runs[name] = planned | dict(status='untested')
            continue
        observations = {}
        try:
            # A one-build lookahead can leave an unused image after a stop.
            case = name.split('-', 1)[1]
            ticket, status = folder/'ui-check-requested', folder/'status'
            if not ticket.exists() and not status.exists() and (folder/'candidate.json').is_file():
                recorded_manifest(folder, case, identity)
                runs[name] = planned | dict(status='prepared')
                continue
            if (ticket.exists() or (status/'request.json').exists()) and not (status/'return.json').is_file():
                runs[name] = planned | dict(status='incomplete', reason='missing paired return')
                continue
            row = review_run(folder, case, identity, rootfs, observations=observations, version=version)
            if row.get('layer'):
                require(layer in (None, row['layer']), 'different PR1.3 layer in one batch')
                layer = row['layer']
            require(row['image'] not in images and row['started'] >= end, 'repeated image or wrong run order')
            images.add(row['image'])
            end = row['started'] + row['elapsed']
            runs[name] = planned | row | dict(status='passed')
        except REVIEW_ERRORS as error:
            runs[name] = planned | observations | dict(status='failed', reason=str(error))
    clean = receipt == success
    passed = all(v['status'] == 'passed' for v in runs.values())
    complete = only is None and clean and passed
    return dict(candidate=identity, checker=candidate(), stage=budget['stage'], runs=runs,
                checklist_version=version, planned_topics=expected['topics'], impact=budget.get('impact', []),
                recheck_only=only is not None, recheck_complete=only is not None and passed,
                replays_complete=complete, full_matrix_complete=complete and budget['stage'] == 'full',
                driver_completed=clean, extra_unassessed=budget['extra'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('plan', 'run', 'review'))
    parser.add_argument('--stage', choices=(*replay_plan.STAGES, 'power'))
    replay_plan.add_selection(parser)
    parser.add_argument('--extra', type=int, default=0, help='additional retained targeted runs')
    parser.add_argument('--out', type=Path, help='private batch directory, omit for a plan without space checks')
    parser.add_argument('--rootfs', type=Path, help='locked retail filesystem for a batch review')
    parser.add_argument('--only', nargs='+', metavar='RUN',
                        help='review just these recorded runs offline, without credit for the batch')
    args_list = list(sys.argv[1:] if argv is None else argv)
    split = args_list.index('--') if '--' in args_list else len(args_list)
    args = parser.parse_args(args_list[:split])
    command = args_list[split+1:]
    if args.action != 'plan' and not args.out:
        parser.error('run and review require --out')
    if args.cases or args.impact:
        if args.stage not in (None, 'targeted'):
            parser.error('--cases and --impact require a targeted batch')
        args.stage = 'targeted'
    if bool(command) != (args.action == 'run'):
        parser.error('only run takes a foreground driver after --')
    if bool(args.rootfs) != (args.action == 'review'):
        parser.error('review requires --rootfs, plan and run do not use it')
    if args.only and args.action != 'review':
        parser.error('--only is for offline review')
    if args.action == 'review':
        if args.extra:
            parser.error('review reads extra runs from the recorded plan')
        report = review(args.out, args.rootfs, stage=args.stage, cases=args.cases, impact=args.impact, only=args.only)
        print(json.dumps(report, indent=2))
        return 0 if report['replays_complete'] or report['recheck_complete'] else 1
    budget = plan(args.stage or 'full', args.extra, cases=args.cases, impact=args.impact)
    print(json.dumps(budget, indent=2), flush=True)
    if command:
        return batch(args.out, budget, command)
    if args.out:
        space = sum(budget[k] for k in ('retained_mib', 'work_mib', 'cache_mib'))/1024
        host_resources.check_space(args.out, space, retained=budget['retained_mib']/1024)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
