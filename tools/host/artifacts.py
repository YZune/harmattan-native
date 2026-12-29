"""Local accounting for retained outputs. Never remove or change a build."""
import json
import os
import secrets
import stat

from tools.host import host_work

GIB = 1 << 30
DEFAULT_GIB = 32
LARGE = 64 << 20
STATE = '.harmattan-storage'
CATALOG = 'retained.json'


def root():
    return host_work.REGISTRY.parent.resolve()/'artifacts'


def state(*, create=False):
    folder = host_work.REGISTRY.parent/STATE
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    if folder.exists() or folder.is_symlink():
        host_work.private(folder, directory=True)
    return folder


def read_catalog():
    path = state()/CATALOG
    if not path.exists() and not path.is_symlink():
        return DEFAULT_GIB, {}
    host_work.private(path, directory=False)
    data = json.loads(path.read_bytes())
    if isinstance(data, dict):
        limit, entries = data.get('limit_gib'), data.get('entries')
        if type(limit) is int and limit > 0 and isinstance(entries, dict) and all(
                isinstance(row, list) and len(row) == 4 and
                all(type(i) is int and i >= 0 for i in row[:3]) and
                isinstance(row[3], str) and row[3].strip() for row in entries.values()):
            return limit, entries
    raise ValueError('invalid local artifact retention catalog')


def inventory(*, skip=(), base=None, device=None):
    """Count allocated file blocks once per inode. Keep direct sizes per directory.

    A retained parent grants no credit to future subdirectories. Visit stores
    last so sealed hard links are charged to the run that retains them.
    """
    base = base or root()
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
                    if folder == base:
                        rows[entry.name] = [item.st_dev, item.st_ino, item.st_blocks*512]
                    else:
                        size += item.st_blocks*512
        if size:
            rows[folder.relative_to(base).as_posix()] = [info.st_dev, info.st_ino, size]
        for name in sorted(children, key=lambda s: (s == '.harmattan-images', s)):
            try:
                visit(folder/name)
            except FileNotFoundError:
                # A concurrent build can finish and release a staging tree.
                continue

    if base.exists() or base.is_symlink():
        visit(base)
    return rows


def used(rows):
    return sum(row[2] for row in rows.values())


def unregistered(rows, retained):
    growth = {}
    for name, row in rows.items():
        old = retained.get(name)
        credit = old[2] if old and old[:2] == row[:2] else 0
        group = name.split('/', 1)[0]
        growth[group] = growth.get(group, 0) + max(0, row[2]-credit)
    return {key: value for key, value in growth.items() if value >= LARGE}


def check_limit(total, limit, pending=0):
    if total + pending > limit*GIB:
        raise ValueError(f'artifacts budget exceeded: {total/GIB:.2f} GiB retained + '
                         f'{pending/GIB:.2f} GiB reserved, limit {limit} GiB. '
                         'Review retained builds with scripts/scratch.py usage.')


def check(*, report=False):
    """Read-only gate. A scratch-like name alone never exempts a directory."""
    with host_work.registry():
        active = {(work, *identity) for work, _, _, identity, live, group in host_work.registrations()
                  if live or host_work.running(group)}
        limit, retained = read_catalog()
        rows = inventory(skip=active)
    total = used(rows)
    missing = unregistered(rows, retained)
    if report or rows:
        print(f'artifacts: {total/GIB:.2f} / {limit} GiB, '
              f'{len(missing)} unregistered entries of at least {LARGE >> 20} MiB')
    if report:
        for name, size in sorted(missing.items(), key=lambda item: -item[1]):
            print(f'{size/(1 << 20):.1f} MiB  {name!r}')
        return
    check_limit(total, limit)
    if missing:
        names = ', '.join(repr(name) for name in sorted(missing)[:5])
        raise ValueError(f'unregistered growth in artifacts ({len(missing)}): {names}. '
                         'Inspect scripts/scratch.py usage and record a reason with '
                         'scripts/scratch.py retain artifacts/DIR --reason TEXT.')


def retain(path, reason, *, limit_gib=None):
    """Explicit snapshot, never a recursive exemption or a rolling quota."""
    reason = reason.strip()
    if not reason or len(reason) > 512:
        raise ValueError('give a retention reason of 1 to 512 characters')
    base = root()
    target = path.resolve(strict=True)
    if not target.is_relative_to(base) or path.is_symlink() or not (target.is_dir() or target.is_file()):
        raise ValueError('select an existing entry under artifacts')
    with host_work.registry():
        limit, entries = read_catalog()
        if target == base and (state()/CATALOG).exists():
            raise ValueError('initial inventory already recorded, select one artifact directory')
        if limit_gib is not None:
            if limit_gib <= 0:
                raise ValueError('choose a positive artifacts limit in GiB')
            limit = limit_gib
        if any(work.is_relative_to(target) or target.is_relative_to(work)
               for work, *_ in host_work.registrations()):
            raise ValueError('finish managed work before recording retention')
        rows = inventory()
        selected = {k: row + [reason] for k, row in rows.items() if (base/k).is_relative_to(target)}
        if not selected:
            raise ValueError('no allocated artifact files to retain')
        entries = {k: v for k, v in entries.items() if k in rows}
        entries.update(selected)
        folder = state(create=True)
        tmp = folder/('pending-'+secrets.token_hex(16))
        with tmp.open('x') as output:
            os.fchmod(output.fileno(), 0o600)
            try:
                json.dump(dict(limit_gib=limit, entries=entries), output, sort_keys=True)
                output.flush()
                os.fsync(output.fileno())
                tmp.replace(folder/CATALOG)
            finally:
                tmp.unlink(missing_ok=True)
        print(f'Recorded {used(selected)/GIB:.2f} GiB, artifacts limit {limit} GiB')
