#!/usr/bin/env python3
"""Plan storage for 7.3.9 replays or supervise one foreground batch driver."""
import argparse
from contextlib import contextmanager
from functools import partial
import json
import os
from pathlib import Path
import sys

import host_io
from shared import host_resources, host_work
from tools.host import artifacts
import image_store
from image import file_sha, require


def plan(stage, extra=0):
    from check_gles import replay_cases
    require(extra >= 0, 'extra replay count must be nonnegative')
    cases = () if stage == 'power' else replay_cases(stage)
    if stage in ('power', 'full'):
        cases += ('power',)
    # No assumed sharing. Allow a 64 MiB boot image, a 128 MiB payload
    # and 192 MiB of capture/review data per retained run, plus one build.
    runs = [f'{i:02}-{name}' for i, name in enumerate(cases, 1)]
    return dict(runs=runs, extra=extra, retained_mib=384*(len(runs)+extra),
                work_mib=512, cache_mib=0 if stage == 'power' and not extra else host_resources.cache_mib(),
                reserve_mib=1024*host_resources.RESERVE)


def record(path, fields):
    with open(path, 'x', encoding='utf-8', opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
        json.dump(fields, out, sort_keys=True, indent=2)
        out.write('\n')
        out.flush()
        os.fsync(out.fileno())


def batch(out, budget, command):
    host_work.durable(out)
    host_work.check(clean=True)
    space = sum(budget[k] for k in ('retained_mib', 'work_mib', 'cache_mib'))/1024
    with host_resources.reserve_space(out, space, retained=budget['retained_mib']/1024) as lease:
        out.mkdir(mode=0o700, parents=True)
        out = out.resolve()
        record(out/'plan.json', budget)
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
    space = sum(budget[k] for k in ('retained_mib', 'work_mib', 'cache_mib'))/1024
    host_resources.check_space(args.out, space, retained=budget['retained_mib']/1024)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
