"""Read many ELF reports without changing object order or boundaries."""
from itertools import batched
import re
import subprocess

from .checks import require


def _archive(objects):
    """Simple ar members for llvm-readelf on stdin. Member numbers are local to a batch."""
    parts = [b'!<arch>\n']
    for i, data in enumerate(objects):
        # The fixed-width ar header is 60 bytes, followed by an even-aligned payload.
        member = f'{i}/'
        header = f'{member:<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(data):<10}\x60\n'
        require(len(header) == 60, 'ELF member too large')
        parts.extend((header.encode('ascii'), data))
        if len(data) % 2:
            parts.append(b'\n')
    return b''.join(parts)


def elf_reports(objects, *options):
    """Amortize LLVM startup without writing each ELF to a scratch file."""
    def inspect(data):
        return subprocess.check_output(['llvm-readelf', *options, '-'], input=data).decode()

    for group in batched(objects, 32):
        if len(group) == 1:
            yield inspect(group[0])
            continue
        report = inspect(_archive(group))
        parts = re.split(r'^File: (.+)\n', report, flags=re.M)
        names = [f'<stdin>({i})' for i in range(len(group))]
        if not parts[0].strip() and parts[1::2] == names and all(x.strip() for x in parts[2::2]):
            yield from parts[2::2]
        else:
            # Never guess which object contributed a dependency or symbol.
            for data in group:
                yield inspect(data)
