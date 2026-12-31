"""Project retail NSS identities for the offline PR1.3 RAM session."""
from tools.host.checks import require


def _records(data: bytes, columns: int) -> dict[bytes, list[bytes]]:
    require(data.endswith(b'\n') and b'\x00' not in data and b'\r' not in data, 'invalid account file')
    rows = {}
    for line in data[:-1].split(b'\n'):
        fields = line.split(b':')
        require(len(fields) == columns and fields[0] and fields[0] not in rows and fields[2].isdigit() and
                (columns == 4 or fields[3].isdigit()), 'invalid or duplicate account entry')
        rows[fields[0]] = fields
    return rows


def _encode(rows: dict[bytes, list[bytes]]) -> bytes:
    require(len({int(row[2]) for row in rows.values()}) == len(rows), 'duplicate projected Unix ID')
    return b''.join(b':'.join(row) + b'\n' for row in rows.values())


def project_accounts(passwd: bytes, group: bytes, *, offline: bool = True) -> dict[str, bytes]:
    """Keep retail names, homes, groups and memberships. Lock password login."""
    require(offline is True, 'account mapping requires an offline RAM session')
    users = _records(passwd, 7)
    groups = _records(group, 4)
    for row in users.values():
        if row[1] not in (b'*', b'!'):
            row[1] = b'!'
    # tracker-init and messageserver chown to user:users. The board hands
    # that home to UID/GID 1000. The PulseAudio peer is checked as 1002:1002.
    # Pulse clients look up pulse-access by name, so its original GID stays.
    for name, primary, uid, gid, mapped in (
            (b'user', b'users', b'29999', b'29999', b'1000'),
            (b'pulse', b'pulse', b'667', b'669', b'1002')):
        require(name in users and primary in groups and users[name][2:4] == [uid, gid]
                and groups[primary][2] == gid, 'unexpected PR1.3 user or primary group')
        require(all(row[3] not in (gid, mapped) for key, row in users.items() if key != name),
                'remapping would change another primary group')
        users[name][2:4] = [mapped, mapped]
        groups[primary][2] = mapped
    require(b'messagebus' in users and b'messagebus' in groups and
            users[b'messagebus'][3] == groups[b'messagebus'][2], 'missing system bus identity')
    return {'etc/passwd': _encode(users), 'etc/group': _encode(groups)}
