"""Offline packaging only. No fastboot, filesystem tools, slot or device writes."""
import image_store
import linux739
from image import PAGE, LIMIT, require, sha, padded

NAME = 'system_b.img'
TARGET = 'system_b'
CAPACITY = 2_998_927_360
BOOT_CAPACITY = 67_108_864
# Two independently authenticated locations inside system_b. The transfer
# limit includes the header and page padding, unlike the compressed size.
BANK_SIZE = 128 << 20
MAX_WIRE = BANK_SIZE - PAGE
# First installation replaces the ext header at byte zero. Its full extent
# overlaps bank 2, so only bank 3 can follow it. Upgrades then alternate 2/3.
OVERLAY_SIZE = 640 << 20
OVERLAY_BANKS = (2, 3)


def bank_layout(bank):
    require(type(bank) is int and bank in (0, *OVERLAY_BANKS), 'wrong system bank')
    if bank in OVERLAY_BANKS:
        return 2 * BANK_SIZE + (bank - 2) * OVERLAY_SIZE, OVERLAY_SIZE
    return 0, OVERLAY_SIZE


def envelope_bytes(length):
    return PAGE + length + (-length % PAGE)


MIN_SEED = 1_735_689_600     # 2025-01-01 UTC
MAX_SEED = 2_145_830_399     # before 2038, including time for one complete session


def seed_ok(seed):
    return type(seed) is int and MIN_SEED <= seed <= MAX_SEED


def header(info):
    return (f'HARMATTAN-6T/1 {TARGET} {CAPACITY} {info["bytes"]} {info["sha256"]}\n'
            .encode('ascii').ljust(PAGE, b'\0'))


def wrap(wire, info):
    require(0 < len(wire) == info['bytes'] <= MAX_WIRE and sha(wire) == info['sha256'],
            'unexpected hardware payload')
    return header(info) + padded(wire, PAGE)


def save(folder, wire, info, *, source, seed, write_product=image_store.write_product, layer=None):
    require((source == 'partition' and seed_ok(seed)) or (source == 'usb' and seed is None),
            'unexpected ROM source or clock seed')
    data = wrap(wire, info)
    require(info.get('resident') is True and layer is not None and
            (info.get('wcn739') == 'daily' or source == 'usb' and 'wcn739' not in info) and
            BANK_SIZE < len(layer) <= OVERLAY_SIZE - BANK_SIZE, 'invalid resident retail layer')
    data += padded(layer, PAGE)
    write_product(folder/NAME, data)
    return dict(target=TARGET, capacity=CAPACITY, source=source, seed=seed,
                bytes=len(data), sha256=sha(data),
                layer_bytes=len(layer), layer_sha256=sha(layer))


def read(folder, info):
    """Validate the complete image including its padding, before splitting off the payload."""
    desc = info['rom']
    path = folder/NAME
    length = info['bytes']
    require(type(length) is int and 0 < length <= MAX_WIRE, 'wrong ROM payload length')
    end = PAGE + length
    size = end + (-end % PAGE)
    fields = {'target', 'capacity', 'source', 'seed', 'bytes', 'sha256'}
    split = size
    fields.update(('layer_bytes', 'layer_sha256'))
    n = desc.get('layer_bytes')
    require(info.get('resident') is True and type(n) is int and BANK_SIZE < n <= OVERLAY_SIZE - BANK_SIZE and
            (info.get('wcn739') == 'daily' or desc.get('source') == 'usb' and 'wcn739' not in info),
            'invalid resident layer bounds')
    size += n + (-n % PAGE)
    if desc.get('source') == 'partition':
        bank_layout(desc.get('bank'))
        fields.add('bank')
    else:
        require(desc.get('source') == 'usb', 'invalid resident source')
    require(set(desc) == fields and
            desc['target'] == TARGET and desc['capacity'] == CAPACITY and
            type(desc['bytes']) is int and size == desc['bytes'] <= CAPACITY and
            not path.is_symlink() and path.is_file() and path.stat().st_size == size,
            'wrong ROM layout')
    data = path.read_bytes()
    require(len(data) == size and sha(data) == desc['sha256'] and
            data[:PAGE] == header(info) and data[end:split] == bytes(split - end) and
            sha(data[PAGE:end]) == info['sha256'], 'wrong ROM envelope')
    require(sha(memoryview(data)[split:split+n]) == desc['layer_sha256'] and
            data[split+n:] == bytes(-n % PAGE), 'wrong resident layer or padding')
    return data


def verify(tree, info, standalone):
    init = tree.resolve('init')
    loader = tree.resolve('bin/load-pack')
    desc = info.get('rom')
    bank = desc.get('bank') if desc else None
    if standalone:
        bank_layout(bank)
    else:
        require(not desc or 'bank' not in desc, 'unexpected USB bank')
    require(all((f'ROM bank={i}\n'.encode() in loader) == (bank == i) for i in (0, 1, *OVERLAY_BANKS)) and
            (not desc or ('layer_bytes' in desc and b'/etc/pr13.pages' in loader)) and
            (b'HARMATTAN-6T/1' in loader) == bool(desc) and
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
    boot = 'boot_a'
    bank = standalone['hardware']['rom'].get('bank')
    bank_layout(bank)
    require(current == 'a' and fastboot[boot] == BOOT_CAPACITY and
            fastboot[TARGET] == CAPACITY and survey[boot]['type'] == 'android' and
            survey[TARGET]['type'] == ('ext' if bank == 0 else 'harmattan') and
            'super' not in survey, 'unsupported candidate layout')
    s, r = standalone['hardware'], rehearsal['hardware']
    require(standalone['mode'] == 'standalone' and rehearsal['mode'] == 'panel' and
            s['rom']['source'] == 'partition' and r['rom']['source'] == 'usb' and
            s['rom']['sha256'] == r['rom']['sha256'] and s['sha256'] == r['sha256'] and
            'pr13_overlay' in standalone and 'pr13_layer' in standalone and
            standalone.get('pr13_layer') == rehearsal.get('pr13_layer') and
            standalone.get('pr13_overlay') == rehearsal.get('pr13_overlay') and
            s['wifi'] is r['wifi'] and linux739.same_kernel(standalone, rehearsal),
            'rehearsal does not match candidate')
    require(0 < standalone['bytes'] <= LIMIT and 0 < s['rom']['bytes'] <= CAPACITY,
            'candidate too large')
    return dict(**{boot+'_spare': BOOT_CAPACITY - standalone['bytes']},
                system_b_spare=CAPACITY - s['rom']['bytes'], hardware_sha256=s['sha256'],
                image_sha256=standalone['sha256'], system_sha256=s['rom']['sha256'],
                storage='pr13-data' if 'pr13_data' in standalone else 'volatile',
                slot_success='unimplemented', installation='not authorized',
                installation_authorized=False)
