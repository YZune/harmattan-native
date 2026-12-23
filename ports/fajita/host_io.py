"""Optional host process counters. Never collect paths, command lines or device IDs."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import time


def counters():
    if sys.platform == 'linux':
        import resource
        fields = dict(line.split(': ', 1) for line in Path('/proc/self/io').read_text().splitlines())
        return (int(fields['read_bytes']), int(fields['write_bytes']),
                resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024)
    if sys.platform == 'darwin':
        import ctypes
        proc = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True).proc_pid_rusage
        proc.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
        proc.restype = ctypes.c_int
        # sys/resource.h, rusage_info_v4. The UUID occupies two 64-bit words.
        # Use ri_diskio_bytesread, ri_diskio_byteswritten and ri_lifetime_max_phys_footprint.
        data = (ctypes.c_uint64 * 64)()
        if proc(os.getpid(), 4, ctypes.byref(data)) == 0:
            return data[18], data[19], data[30]
    raise OSError('no process I/O counters')


def sample():
    try:
        return counters()
    except (OSError, AttributeError, KeyError, ValueError):
        return None


@contextmanager
def measure(phase):
    if os.environ.get('HARMATTAN_IO_STATS') != '1':
        yield
        return
    start = time.monotonic()
    before = sample()
    try:
        yield
    finally:
        after = sample()
        row = dict(phase=phase, platform=sys.platform, seconds=round(time.monotonic()-start, 3))
        if before and after and after[0] >= before[0] and after[1] >= before[1]:
            row.update(read_bytes=after[0]-before[0], write_bytes=after[1]-before[1],
                       process_peak_bytes=after[2])
        else:
            row['counters'] = 'unavailable'
        print('Host I/O', json.dumps(row, sort_keys=True), file=sys.stderr, flush=True)
