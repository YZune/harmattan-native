# SPDX-License-Identifier: GPL-2.0-only
"""Reproduce Kbuild's two gzip streams with the same zlib settings on both hosts."""
import sys
import zlib


def compress(source, target):
    # The OS marker is outside the deflate stream and CRC. zlib uses
    # 19 on some Darwin builds. Match the original Unix marker everywhere.
    stream = zlib.compressobj(level=9, wbits=31)
    header = stream.compress(b'')
    if len(header) != 10:
        raise ValueError('unexpected gzip header')
    target.write(header[:9] + b'\x03')
    while chunk := source.read(1024**2):
        target.write(stream.compress(chunk))
    target.write(stream.flush())


if __name__ == '__main__':
    if sys.argv[1:] != ['-n', '-f', '-9']:
        raise SystemExit('expected the Kbuild gzip flags -n -f -9')
    compress(sys.stdin.buffer, sys.stdout.buffer)
