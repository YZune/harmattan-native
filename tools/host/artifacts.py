"""Local accounting for retained outputs. Never remove or change a build."""
from collections import Counter
from dataclasses import dataclass, field
import json
import os
import secrets
import stat

from tools.host import host_work

GIB = 1 << 30
DEFAULT_GIB = 32
BATCH_GIB = 12
ROOTS = ('artifacts', 'local')
LARGE = 64 << 20
STATE = '.harmattan-storage'
CATALOG = 'retained.json'


def root():
    return host_work.REGISTRY.parent.resolve()/'artifacts'


def managed(path):
    """Return the managed root for a resolved output, including future paths."""
    checkout = root().parent
    for name in ROOTS:
        base = checkout/name
        if path.is_relative_to(base):
            return base


def group(name):
    return '/'.join(name.split('/', 2)[:2])


def batch_key(path):
    if managed(path):
        return group(path.relative_to(root().parent).as_posix())


def state(*, create=False):
    folder = host_work.REGISTRY.parent/STATE
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    if folder.exists() or folder.is_symlink():
        host_work.private(folder, directory=True)
    return folder


@dataclass
class Catalog:
    limit_gib: int
    entries: dict = field(default_factory=dict)
    adopted: list = field(default_factory=list)
    frozen: dict = field(default_factory=dict)


def read_catalog():
    path = state()/CATALOG
    if not path.exists() and not path.is_symlink():
        return Catalog(DEFAULT_GIB)
    host_work.private(path, directory=False)
    data = json.loads(path.read_bytes())
    if isinstance(data, dict):
        limit, entries = data.get('limit_gib'), data.get('entries')
        if type(limit) is int and limit > 0 and isinstance(entries, dict) and all(
                isinstance(row, list) and len(row) == 4 and
                all(type(i) is int and i >= 0 for i in row[:3]) and
                isinstance(row[3], str) and row[3].strip() for row in entries.values()):
            if 'version' not in data:
                return Catalog(limit, {'artifacts/'+k: v for k, v in entries.items()}, ['artifacts'])
            adopted, frozen = data.get('adopted'), data.get('frozen')
            if (data['version'] == 2 and isinstance(adopted, list) and all(k in ROOTS for k in adopted)
                    and isinstance(frozen, dict) and all(isinstance(v, list) and len(v) == 3 and
                    all(type(i) is int and i >= 0 for i in v) for v in frozen.values())):
                return Catalog(limit, entries, adopted, frozen)
    raise ValueError('invalid local artifact retention catalog')


def inventory(*, skip=(), base=None, device=None):
    """Count allocated file blocks once per inode. Keep direct sizes per directory.

    A retained parent grants no credit to future subdirectories. Visit stores
    last so sealed hard links are charged to the run that retains them.
    """
    bases = [base] if base else [root().parent/name for name in ROOTS]
    relative = base or root().parent
    stores = []
    rows = {}
    links = set()

    def visit(folder):
        info = folder.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError('expected a real output directory')
        if (folder, info.st_dev, info.st_ino) in skip:
            return
        children = []
        size = 0
        with os.scandir(folder) as entries:
            for entry in entries:
                try:
                    item = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if device is not None and item.st_dev != device:
                    continue
                if stat.S_ISDIR(item.st_mode):
                    children.append(entry.name)
                elif stat.S_ISREG(item.st_mode):
                    if item.st_nlink > 1:
                        key = item.st_dev, item.st_ino
                        if key in links:
                            continue
                        links.add(key)
                    if folder in bases:
                        name = (folder/entry.name).relative_to(relative).as_posix()
                        rows[name] = [item.st_dev, item.st_ino, item.st_blocks*512]
                    else:
                        size += item.st_blocks*512
        if size:
            rows[folder.relative_to(relative).as_posix()] = [info.st_dev, info.st_ino, size]
        for name in sorted(children):
            if name == '.harmattan-images':
                stores.append(folder/name)
                continue
            try:
                visit(folder/name)
            except FileNotFoundError:
                # A concurrent build can finish and release a staging tree.
                continue

    for directory in bases:
        if directory.exists() or directory.is_symlink():
            visit(directory)
    for store in stores:
        if store.exists() or store.is_symlink():
            visit(store)
    return rows


def used(rows):
    return sum(row[2] for row in rows.values())


def unregistered(rows, retained):
    growth = {}
    for name, row in rows.items():
        old = retained.get(name)
        credit = old[2] if old and old[:2] == row[:2] else 0
        key = group(name)
        growth[key] = growth.get(key, 0) + max(0, row[2]-credit)
    return {key: value for key, value in growth.items() if value >= LARGE}


def check_limit(total, limit, pending=0):
    if total + pending > limit*GIB:
        raise ValueError(f'artifacts budget exceeded: {total/GIB:.2f} GiB retained across artifacts and local + '
                         f'{pending/GIB:.2f} GiB reserved, limit {limit} GiB. '
                         'Review retained builds with scripts/scratch.py usage.')


def batches(rows):
    totals = Counter()
    for name, row in rows.items():
        totals[group(name)] += row[2]
    return totals


def identity(key):
    info = (root().parent/key).lstat()
    return [info.st_dev, info.st_ino]


def check_batches(rows, catalog, pending=None, *, report=False):
    """Charge all sibling attempts, regardless of success or registration."""
    totals = batches(rows)
    if pending:
        totals.update({k.removeprefix('batch:'): n for k, n in pending.items() if k.startswith('batch:')})
    for key, amount in totals.most_common():
        if key in ROOTS or key.partition('/')[2] == '.harmattan-images':
            continue
        old = catalog.frozen.get(key)
        limit = BATCH_GIB*GIB
        if old and (root().parent/key).exists() and identity(key) == old[:2]:
            limit = max(limit, old[2])
        if report and amount >= limit*0.8:
            print(f'Batch {key!r}: {amount/GIB:.2f} / {limit/GIB:.2f} GiB')
        if not report and amount > limit:
            raise ValueError(f'batch budget exceeded for {key!r}: {amount/GIB:.2f} GiB '
                             f'including reservations, limit {limit/GIB:.2f} GiB. '
                             'Review scripts/scratch.py usage before another run.')


def active_work():
    return {(work, *identity) for work, _, _, identity, live, group in host_work.registrations()
            if live or host_work.running(group)}


def check(*, report=False):
    """Read-only gate. A scratch-like name alone never exempts a directory."""
    with host_work.registry():
        catalog = read_catalog()
        rows = inventory(skip=active_work())
    total = used(rows)
    missing = unregistered(rows, catalog.entries)
    if report or rows:
        print(f'artifacts + local: {total/GIB:.2f} / {catalog.limit_gib} GiB, '
              f'{len(missing)} unregistered entries of at least {LARGE >> 20} MiB')
    if report:
        for base in ROOTS:
            size = used({k: v for k, v in rows.items() if k.startswith(base+'/')})
            print(f'{base}: {size/GIB:.2f} GiB')
        print(f'Batch limit: {BATCH_GIB} GiB per top-level directory')
        check_batches(rows, catalog, report=True)
        for name, size in sorted(missing.items(), key=lambda item: -item[1]):
            print(f'{size/(1 << 20):.1f} MiB  {name!r}')
        return
    check_limit(total, catalog.limit_gib)
    check_batches(rows, catalog)
    if missing:
        names = ', '.join(repr(name) for name in sorted(missing)[:5])
        raise ValueError(f'unregistered growth in artifacts or local ({len(missing)}): {names}. '
                         'Inspect scripts/scratch.py usage and record a reason with '
                         'scripts/scratch.py retain ROOT/DIR --reason TEXT.')


def retain(path, reason, *, limit_gib=None):
    """Explicit snapshot, never a recursive exemption or a rolling quota."""
    reason = reason.strip()
    if not reason or len(reason) > 512:
        raise ValueError('give a retention reason of 1 to 512 characters')
    target = path.resolve(strict=True)
    base = managed(target)
    if not base or path.is_symlink() or not (target.is_dir() or target.is_file()):
        raise ValueError('select an existing entry under artifacts or local')
    with host_work.registry():
        catalog = read_catalog()
        if target == base and base.name in catalog.adopted:
            raise ValueError('initial inventory already recorded, select one artifact directory')
        if limit_gib is not None:
            if limit_gib <= 0:
                raise ValueError('choose a positive artifacts limit in GiB')
            catalog.limit_gib = limit_gib
        if any(work.is_relative_to(target) or target.is_relative_to(work)
               for work, *_ in host_work.registrations()):
            raise ValueError('finish managed work before recording retention')
        rows = inventory(skip=active_work())
        selected = {k: row + [reason] for k, row in rows.items() if (base.parent/k).is_relative_to(target)}
        if not selected:
            raise ValueError('no allocated artifact files to retain')
        if base.name not in catalog.adopted:
            # Only a reviewed initial root inventory may freeze oversized
            # history. Include registered v1 evidence when adopting local.
            if target == base:
                historical = {k: v for k, v in rows.items() if k in selected}
                if base.name == 'local' and 'artifacts' in catalog.adopted:
                    historical.update({k: v for k, v in rows.items() if k.startswith('artifacts/')
                                       and k in catalog.entries and catalog.entries[k][:2] == v[:2]
                                       and catalog.entries[k][2] >= v[2]})
                for key, size in batches(historical).items():
                    if size > BATCH_GIB*GIB and key not in catalog.frozen:
                        catalog.frozen[key] = [*identity(key), size]
            catalog.adopted.append(base.name)
        catalog.entries = {k: v for k, v in catalog.entries.items() if k in rows}
        catalog.entries.update(selected)
        folder = state(create=True)
        tmp = folder/('pending-'+secrets.token_hex(16))
        with tmp.open('x') as output:
            os.fchmod(output.fileno(), 0o600)
            try:
                json.dump(dict(version=2, **vars(catalog)), output, sort_keys=True)
                output.flush()
                os.fsync(output.fileno())
                tmp.replace(folder/CATALOG)
            finally:
                tmp.unlink(missing_ok=True)
        print(f'Recorded {used(selected)/GIB:.2f} GiB, artifacts + local limit {catalog.limit_gib} GiB')
