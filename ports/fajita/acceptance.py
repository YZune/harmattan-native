#!/usr/bin/env python3
"""Plan storage for 7.3.9 replays or supervise one foreground batch driver."""
import argparse
from functools import partial
import json
import os
from pathlib import Path
import sys

import host_io
from shared import host_resources, host_work
import image_store
from image import file_sha, require


def plan(stage, extra=0):
    from check_gles import replay_cases
    require(extra >= 0, 'extra replay count must be nonnegative')
    cases = () if stage == 'power' else replay_cases(stage)
    if stage in ('power', 'full'):
        cases += ('power',)
    # No assumed sharing. Allow a 64 MiB boot image, a 128 MiB payload
    # and 128 MiB of capture/review data per retained run, plus one build.
    runs = [f'{i:02}-{name}' for i, name in enumerate(cases, 1)]
    return dict(runs=runs, extra=extra, retained_mib=320*(len(runs)+extra),
                work_mib=512, cache_mib=0 if stage == 'power' and not extra else host_resources.cache_mib(),
                reserve_mib=1024*host_resources.RESERVE)


def record(path, fields):
    with path.open('x', encoding='utf-8') as out:
        json.dump(fields, out, sort_keys=True, indent=2)
        out.write('\n')
        out.flush()
        os.fsync(out.fileno())


def batch(out, budget, command):
    host_work.durable(out)
    host_work.check(clean=True)
    host_resources.check_space(out, sum(budget[k] for k in ('retained_mib', 'work_mib', 'cache_mib'))/1024)
    out.mkdir(mode=0o700, parents=True)
    out = out.resolve()
    record(out/'plan.json', budget)
    with host_work.session(out, 'batch') as work:
        env = os.environ | host_work.environment(work)
        env.update(HARMATTAN_BATCH=str(out), HARMATTAN_CACHE=str(work/'cache'))
        status = host_work.execute(command, env=env)
    # A missing exit record means interrupted or incomplete. Never infer a
    # device pass from the supervisor or resume a previous batch.
    record(out/'exit.json', dict(driver_status=status))
    return status


def digests(folder, names):
    result = {}
    for name in names:
        path = folder/name
        require(not path.is_symlink() and path.is_file(), 'missing or linked '+name)
        result[name] = file_sha(path)
    return result


def build_replay(args, assemble):
    """Stage new RAM/Power outputs. Only exact offline copies are disposable."""
    import verify
    ref = args.compare_with
    out = args.out
    if args.image_store:
        host_work.durable(out, args.image_store)
    names = ('boot.img', 'system_b.img' if args.power_check else 'hardware.gz', 'manifest.json')
    if getattr(args, 'pr13_layer', None):
        names = ('boot.img', 'hardware.gz', 'retail.z', 'manifest.json')
    if ref:
        host_work.durable(ref, out)
        require(not args.run_id, 'comparison uses the original run ID')
        with host_io.measure('reference'):
            meta, _, _ = verify.check_retail_build(ref, args.rootfs, check_shader=True)
            require(meta.get('usb_id') == args.panel_usb and bool(meta.get('power_check')) == args.power_check,
                    'wrong paired reference')
            before = digests(ref, names)
        args.run_id = meta['run_id']
    if args.build_cache:
        cache = args.build_cache.resolve()
        require(not args.power_check and not cache.is_relative_to(out.resolve())
                and not out.resolve().is_relative_to(cache), 'need a separate RAM replay cache')
    space = 0.5
    if getattr(args, 'pr13_layer', None):
        import pr13_layer
        space += pr13_layer.SPACE_GIB
    host_resources.check_space(out, space, args.build_cache, host_resources.cache_mib(comparison=bool(ref))/1024)
    out.mkdir(mode=0o700, parents=True)
    if ref:
        record(out/'reference.json', before)
    store = args.image_store or out.parent/image_store.DIRECTORY
    with host_work.session(out, 'comparison' if ref else 'image') as work:
        staged = work/'image'
        build = argparse.Namespace(**(vars(args) | dict(out=staged)))
        if ref:
            sources = {name: (ref/name, before[name]) for name in names}
            build.write_product = partial(image_store.write_product, reference=sources)
        elif not host_work.temporary(out) and not args.run_id and store.exists():
            image_store.check_store(store, out)
            build.write_product = partial(image_store.write_product, store=store)
        if ref and args.build_cache:
            # Keep the XZ recipe and isolate even a misbehaving producer
            # from the caller's cache. Assembly disables all cache I/O.
            build.build_cache = work/'cold-cache'
            build.build_cache.mkdir(mode=0o700)
        with host_io.measure('assemble'):
            assemble(build)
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
        elif host_work.temporary(out) or args.run_id:
            # Publish the manifest last. No incomplete set is launchable.
            for name in names:
                os.link(staged/name, out/name, follow_symlinks=False)
        else:
            with host_io.measure('store'):
                image_store.publish(staged, out, store, names)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('plan', 'run'))
    parser.add_argument('--stage', choices=('quick', 'graphics', 'full', 'power'), default='full')
    parser.add_argument('--extra', type=int, default=0, help='additional retained targeted runs')
    parser.add_argument('--out', type=Path, required=True, help='new private directory for all retained runs')
    args_list = list(sys.argv[1:] if argv is None else argv)
    split = args_list.index('--') if '--' in args_list else len(args_list)
    args = parser.parse_args(args_list[:split])
    command = args_list[split+1:]
    if bool(command) != (args.action == 'run'):
        parser.error('only run takes a foreground driver after --')
    budget = plan(args.stage, args.extra)
    print(json.dumps(budget, indent=2), flush=True)
    if command:
        return batch(args.out, budget, command)
    host_resources.check_space(args.out, (budget['retained_mib']+budget['work_mib']+budget['cache_mib'])/1024)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
