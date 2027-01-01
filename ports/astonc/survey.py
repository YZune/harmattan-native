#!/usr/bin/env python3
"""Plan by default. A separately requested Android survey only reads fixed fields."""
import argparse
import json
import os
import re
import subprocess


IDENTITY = {
    'ro.product.manufacturer': 'OnePlus',
    'ro.product.model': 'PJE110',
    'ro.product.device': 'OP5CF9L1',
    'ro.board.platform': 'kalama',
    'sys.boot_completed': '1',
}
CPU_LIST = r'[0-7](?:-[0-7])?(?:,[0-7](?:-[0-7])?){0,7}'
# Never echo arbitrary property values, USB identifiers or a full kernel build string.
FIELDS = {
    'android': ('getprop ro.build.version.release', r'[0-9]{2}(?:\.[0-9])?'),
    'build': ('getprop ro.build.display.id', r'PJE110_[0-9.]{5,18}\(CN[0-9]{2}\)'),
    'slot': ('getprop ro.boot.slot_suffix', r'_[ab]'),
    'flash_locked': ('getprop ro.boot.flash.locked', '[01]'),
    'vbmeta_state': ('getprop ro.boot.vbmeta.device_state', 'locked|unlocked'),
    'iris_support': ('getprop sys.pxlw.iris.support', '[0-9]{1,3}'),
    'dsi_driver': ('readlink /sys/devices/platform/soc/soc:qcom,dsi-display-primary/driver | '
                   "sed 's@.*/@@'", 'msm-dsi-display'),
    'iris_driver': ('readlink /sys/devices/platform/soc/soc:pxlw,iris/driver | '
                    "sed 's@.*/@@'", 'pxlw-iris'),
    'dtb_index': ('getprop ro.boot.dtb_idx', '[0-9]{1,3}'),
    'dtbo_indices': ('getprop ro.boot.dtbo_idx', r'[0-9]{1,3}(?:,[0-9]{1,3}){0,15}'),
    'project': ('cat /proc/oplusVersion/prjName', '[0-9]{5}'),
    'boot_project': ('getprop ro.boot.prjname', '[0-9]{5}'),
    'pcb': ('cat /proc/oplusVersion/pcbVersion', '[0-9]{1,3}'),
    'kernel': ("uname -r | cut -d- -f1", r'[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,4}'),
    'page_bytes': ('getconf PAGESIZE', '4096|16384|65536'),
    'android_abi32': ('getprop ro.product.cpu.abilist32', 'armeabi-v7a(?:,armeabi)?'),
    'online_cpus': ('cat /sys/devices/system/cpu/online', CPU_LIST),
    'aarch32_el0': ('cat /sys/devices/system/cpu/aarch32_el0', CPU_LIST),
    'memory_kib': ("grep '^MemTotal:' /proc/meminfo | tr -cd '0-9'", '[0-9]{7,8}'),
    'battery_percent': ('cat /sys/class/power_supply/battery/capacity', '[0-9]{1,2}|100'),
}

KERNEL_KEYS = 'COMPAT|COMPAT_BINFMT_ELF|KUSER_HELPERS|SYSVIPC|DEVTMPFS|RD_XZ'

# Keep only ranges from getevent's capability listing. Do not record device names,
# event paths, instantaneous coordinates or a stream of touch events.
REPORTS = {
    'zones': "grep -E '^[[:space:]]*(spanned|present|start_pfn:)[[:space:]]+[0-9]+$' /proc/zoneinfo",
    'blocks': "ls -1 /sys/devices/system/memory | sed -nE 's/^memory([0-9]+)$/\\1/p' | sort -n",
    'battery': "dumpsys battery | grep -E '^[[:space:]]+(level|scale):[[:space:]]*[0-9]+$'",
    'display': "wm size | grep -E '^(Physical|Override) size: [0-9]{3,4}x[0-9]{3,4}$'",
    'touch': r"""getevent -pl | sed -nE '
        s/^add device.*/device/p
        s/.*ABS_MT_(POSITION_X|POSITION_Y|SLOT) *:.*min (-?[0-9]+), max (-?[0-9]+).*/\1 \2 \3/p
        s/.*INPUT_PROP_DIRECT.*/direct/p'""",
    'kernel_options': f"zcat /proc/config.gz | grep -E '^(# )?CONFIG_({KERNEL_KEYS})(=| is not set)'",
}


def linker_check(path):
    # Run only the stock linker's help action. Require both its exit status and
    # its known help signature. Never ask it to load a supplied executable.
    return f"""help=$({path} --help 2>&1) &&
        echo "$help" | grep -Fq '[--list] PROGRAM' &&
        echo "$help" | grep -Fq 'dynamic executables' &&
        od -An -N20 -tx1 {path} | tr -d '[:space:]'"""


LINKERS = {
    'arm32_linker_help': (linker_check('/system/bin/linker'), r'7f454c46010101[0-9a-f]{18}0[23]002800'),
    'arm64_linker_help': (linker_check('/system/bin/linker64'), r'7f454c46020101[0-9a-f]{18}0[23]00b700'),
}


def touch_axes(lines):
    candidates = []
    axes = {}
    for line in [*lines, 'device']:
        if line == 'device':
            if all(key in axes for key in ('direct', 'POSITION_X', 'POSITION_Y')):
                del axes['direct']
                candidates.append(axes)
            axes = {}
        elif line == 'direct':
            axes['direct'] = True
        elif match := re.fullmatch(r'(POSITION_X|POSITION_Y|SLOT) (-?[0-9]{1,6}) (-?[0-9]{1,6})', line):
            low, high = int(match[2]), int(match[3])
            if match[1] in axes or low > high:
                return None
            axes[match[1]] = [low, high]
    return candidates[0] if len(candidates) == 1 else None


def memory(zones, blocks):
    # The kernel may also list empty zones. Only report a single populated span.
    fields = {'start_pfn': [], 'spanned': [], 'present': []}
    for line in zones:
        m = re.fullmatch(r'\s*(start_pfn:|spanned|present)\s+([0-9]{1,12})', line)
        if not m:
            return None
        if int(m[2]):
            fields[m[1].rstrip(':')].append(int(m[2]))
    if any(len(v) != 1 for v in fields.values()) or not 1 <= len(blocks) <= 512:
        return None
    if not all(re.fullmatch('[0-9]{1,5}', k) for k in blocks):
        return None
    indices = list(map(int, blocks))
    if indices != sorted(set(indices)) or fields['present'][0] > fields['spanned'][0]:
        return None
    return {k: val[0] for k, val in fields.items()} | {'blocks': indices}


def battery_percent(lines):
    values = {}
    for line in lines:
        match = re.fullmatch(r'\s*(level|scale):\s*([0-9]{1,5})', line)
        if not match or match[1] in values:
            return None
        values[match[1]] = int(match[2])
    scale = values.get('scale', 0)
    if scale and 0 <= values.get('level', -1) <= scale:
        return str(100 * values['level'] // scale)
    return None


def check_listing(listing):
    rows = [row.split() for row in listing.splitlines() if row.strip()]
    if len(rows) != 2 or rows[0] != ['List', 'of', 'devices', 'attached']:
        raise ValueError('expected exactly one Android device')
    if len(rows[1]) < 2 or rows[1][1] != 'device':
        raise ValueError('Android device offline or not authorized')
    fields = rows[1][2:]
    for key, val in (('product', 'PJE110'), ('model', 'PJE110'), ('device', 'OP5CF9L1')):
        if [field for field in fields if field.startswith(key+':')] != [key+':'+val]:
            raise ValueError('expected a stock PJE110 Android USB connection')


def query():
    # The USB selector is enforced by adb, even on libusb without a usb: column.
    # Recheck identity in the same shell before collecting any optional fields.
    checks = [f'[ "$(getprop {prop})" = "{value}" ] || exit 1' for prop, value in IDENTITY.items()]
    reads = []
    for key, (command, _) in (FIELDS | LINKERS).items():
        reads.append(f"printf '{key}=%s\\n' \"$( ( {command} ) 2>/dev/null)\"")
    for key, command in REPORTS.items():
        reads.append(f"printf '{key}=%s\\n' \"$( ( {command} ) 2>/dev/null | tr '\\n' '|')\"")
    return '\n'.join(checks+reads)


def summary(response):
    lines = response.splitlines()
    keys = [*FIELDS, *LINKERS, *REPORTS]
    if len(lines) != len(keys):
        raise ValueError('incomplete or unexpected Android survey')
    raw = {}
    for line, key in zip(lines, keys, strict=True):
        name, sep, value = line.partition('=')
        if name != key or not sep:
            raise ValueError('unexpected Android response')
        raw[key] = value
    result = {k: raw[k] if re.fullmatch(pattern, raw[k]) else None
              for k, (_, pattern) in FIELDS.items()}
    boot_project = result.pop('boot_project')
    if boot_project and result['project'] and result['project'] != boot_project:
        raise ValueError('conflicting board project numbers')
    result['project'] = result['project'] or boot_project
    for key, (_, pattern) in LINKERS.items():
        result[key] = 'verified' if re.fullmatch(pattern, raw[key]) else None
    reports = {k: raw[k].rstrip('|').split('|') for k in REPORTS}
    if not raw['battery_percent']:
        result['battery_percent'] = battery_percent(reports['battery'])
    for kind in ('Physical', 'Override'):
        sizes = [m[1] for line in reports['display']
                 if (m := re.fullmatch(kind+r' size: ([0-9]{3,4}x[0-9]{3,4})', line))]
        result[kind.lower()+'_size'] = sizes[0] if len(sizes) == 1 else None
    result['memory'] = memory(reports['zones'], reports['blocks'])
    result['touch_axes'] = touch_axes(reports['touch'])
    result['kernel_options'] = {}
    for line in reports['kernel_options']:
        m = re.fullmatch(rf'(# )?CONFIG_({KERNEL_KEYS})(=[ym]| is not set)', line)
        if m and bool(m[1]) == (m[3] == ' is not set'):
            if m[2] in result['kernel_options']:
                raise ValueError('duplicate kernel option in Android survey')
            result['kernel_options'][m[2]] = 'n' if m[1] else m[3][1]
    return result


def adb(*args, timeout=12):
    env = os.environ.copy()
    for key in ('ANDROID_SERIAL', 'ADB_TRACE', 'ADB_SERVER_SOCKET', 'ANDROID_ADB_SERVER_ADDRESS',
                'ANDROID_ADB_SERVER_PORT'):
        env.pop(key, None)
    env['ADB_MDNS_AUTO_CONNECT'] = '0'
    try:
        return subprocess.run(['adb', *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, check=True, text=True, env=env,
                              timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise ValueError('USB survey stopped. Check local adb, authorization and stock identity.') from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--read-android', action='store_true',
                        help='at the owner’s request, read one stock PJE110 over USB and run '
                             'the built-in 32-bit and 64-bit linkers with --help')
    if not parser.parse_args(argv).read_android:
        print('Offline plan only. No ADB access. Expected OnePlus PJE110 / OP5CF9L1 / kalama.')
        print('Optional fields:', ', '.join([*FIELDS, *LINKERS, *REPORTS]))
        return
    check_listing(adb('devices', '-l'))
    result = summary(adb('-d', 'shell', '-T', query()))
    print(json.dumps(result, indent=2))
    print('This Android survey alone cannot verify the exact RAM map, another kernel or PR1.3.')


if __name__ == '__main__':
    try:
        main()
    except ValueError as exc:
        raise SystemExit(f'astonc: {exc}') from None
