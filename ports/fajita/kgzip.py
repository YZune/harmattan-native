# SPDX-License-Identifier: GPL-2.0-only
"""Reproduce Kbuild's two gzip streams with the same zlib settings on both hosts."""
import sys
import zlib


if __name__ == '__main__':
    if sys.argv[1:] != ['-n', '-f', '-9']:
        raise SystemExit('expected the Kbuild gzip flags -n -f -9')
    # The OS marker is outside the deflate stream and CRC. zlib uses
    # 19 on some Darwin builds. Match the original Unix marker everywhere.
    encoded = zlib.compress(sys.stdin.buffer.read(), level=9, wbits=31)
    sys.stdout.buffer.write(encoded[:9] + b'\x03')
    sys.stdout.buffer.write(memoryview(encoded)[10:])
