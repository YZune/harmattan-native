# SPDX-License-Identifier: GPL-2.0-only
"""Validate the PR1.3 input side of the pinned SDM845 SPMI haptics driver."""
import re

from image import require


def check_ftrace(elf):
    """Check the section base and every patch location before loading on arm64."""
    sections = {name: int(align) for name, align in re.findall(
        r'^\s*\[\s*\d+\]\s+(\S+)\s+PROGBITS\s+.*?\s+AX\s+\d+\s+\d+\s+(\d+)\s*$', elf, re.M)}
    entries = re.search(r"^Relocation section '\.rela__patchable_function_entries' .*? contains (\d+) entries:\n"
                        r"([^\n]*\n(?:[^\n]+\n)+)", elf, re.M)
    require(entries, 'missing arm64 ftrace sites')
    sites = re.findall(r'R_AARCH64_ABS64\s+0+\s+(\S+) \+ ([0-9a-f]+)$', entries[2], re.M)
    require(len(sites) == int(entries[1]) > 0 and
            all(sections.get(name, 0) >= 8 and int(offset, 16) % 8 == 0 for name, offset in sites),
            'unaligned or unknown arm64 ftrace site')
