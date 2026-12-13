"""Offline packaging only. No fastboot, filesystem tools, slot or device writes."""
from image import PAGE, LIMIT, require, sha, padded

NAME = 'system_b.img'
TARGET = 'system_b'
CAPACITY = 2_998_927_360
BOOT_CAPACITY = 67_108_864
MIN_SEED = 1_735_689_600     # 2025-01-01 UTC
MAX_SEED = 2_145_830_399     # before 2038, including time for one complete session


def seed_ok(seed):
    return type(seed) is int and MIN_SEED <= seed <= MAX_SEED


def header(info):
    return (f'HARMATTAN-6T/1 {TARGET} {CAPACITY} {info["bytes"]} {info["sha256"]}\n'
            .encode('ascii').ljust(PAGE, b'\0'))


def wrap(wire, info):
    require(0 < len(wire) == info['bytes'] <= 64 * 1024**2 and sha(wire) == info['sha256'],
            'unexpected hardware payload')
    return header(info) + padded(wire, PAGE)


def save(folder, wire, info, *, source, seed):
    require((source == 'partition' and seed_ok(seed)) or (source == 'usb' and seed is None),
            'unexpected ROM source or clock seed')
    data = wrap(wire, info)
    with (folder/NAME).open('xb') as file:
        file.write(data)
    return dict(target=TARGET, capacity=CAPACITY, source=source, seed=seed,
                bytes=len(data), sha256=sha(data))


def read(folder, info):
    """Validate the complete image including its padding, before splitting off the payload."""
    desc = info['rom']
    path = folder/NAME
    length = info['bytes']
    require(type(length) is int and 0 < length <= 64 * 1024**2, 'wrong ROM payload length')
    end = PAGE + length
    size = end + (-end % PAGE)
    require(set(desc) == {'target', 'capacity', 'source', 'seed', 'bytes', 'sha256'} and
            desc['target'] == TARGET and desc['capacity'] == CAPACITY and
            type(desc['bytes']) is int and size == desc['bytes'] <= CAPACITY and
            not path.is_symlink() and path.is_file() and path.stat().st_size == size,
            'wrong ROM layout')
    data = path.read_bytes()
    require(len(data) == size and sha(data) == desc['sha256'] and
            data[:PAGE] == header(info) and data[end:] == bytes(size - end) and
            sha(data[PAGE:end]) == info['sha256'], 'wrong ROM envelope')
    return data


def verify(tree, info, standalone):
    init = tree.resolve('init')
    loader = tree.resolve('bin/load-pack')
    desc = info.get('rom')
    require((b'HARMATTAN-6T/1' in loader) == bool(desc) and
            (b'androidboot.slot_suffix=' in loader) == standalone and
            (b'/sys/class/block' in loader) == standalone and
            (b'CLOCK source=seed' in init) == standalone and
            (b'ROM rehearsal' in init) == (bool(desc) and not standalone),
            'wrong ROM loader or clock')
    if desc is None:
        require(not standalone, 'missing ROM metadata')
        return
    require(desc and not info.get('storage_survey') and not info.get('acoustic_check') and
            (b'/run/clock-set' in tree.resolve('bin/hardware')) and
            (not info['wifi'] or b'/run/clock-set' in tree.resolve('bin/web-read')),
            'unexpected ROM test or missing clock control')
    if standalone:
        require(desc['source'] == 'partition' and seed_ok(desc['seed']) and
                f'CLOCK source=seed value={desc["seed"]}\n'.encode() in init and
                b'HARMATTAN_UTC=' not in init, 'invalid standalone mode')
    else:
        require(desc['source'] == 'usb' and desc['seed'] is None and b'HARMATTAN_UTC=' in init,
                'unexpected rehearsal source')


def feasibility(standalone, rehearsal, survey, fastboot, current):
    """Compare independent size observations. This is never an installation decision."""
    import layout
    require(set(fastboot) == set(layout.SIZES) and
            all(layout.size_ok(fastboot[k]) and fastboot[k] == survey[k]['bytes']
                for k in layout.SIZES), 'inconsistent partition capacities')
    boot = 'boot_a' if standalone['hardware'].get('resident') else 'boot_b'
    require(current == 'a' and fastboot[boot] == BOOT_CAPACITY and
            fastboot[TARGET] == CAPACITY and survey[boot]['type'] == 'android' and
            survey[TARGET]['type'] == 'ext' and 'super' not in survey, 'unsupported candidate layout')
    s, r = standalone['hardware'], rehearsal['hardware']
    require(standalone['mode'] == 'standalone' and rehearsal['mode'] == 'panel' and
            s['rom']['source'] == 'partition' and r['rom']['source'] == 'usb' and
            s['rom']['sha256'] == r['rom']['sha256'] and s['sha256'] == r['sha256'] and
            s['wifi'] is r['wifi'] and standalone['kernel_sha256'] == rehearsal['kernel_sha256'] and
            standalone['dtb_sha256'] == rehearsal['dtb_sha256'], 'rehearsal does not match candidate')
    require(0 < standalone['bytes'] <= LIMIT and 0 < s['rom']['bytes'] <= CAPACITY,
            'candidate too large')
    return dict(**{boot+'_spare': BOOT_CAPACITY - standalone['bytes']},
                system_b_spare=CAPACITY - s['rom']['bytes'], hardware_sha256=s['sha256'],
                image_sha256=standalone['sha256'], system_sha256=s['rom']['sha256'],
                storage='volatile', slot_success='unimplemented', installation='not authorized')
