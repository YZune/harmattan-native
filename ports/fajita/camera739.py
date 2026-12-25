"""Optional, separately pinned camera modules from the unmodified offline kernel."""
from pathlib import Path

from image import require, sha
import moduleinfo
import linux739

# The async notifier waits for every endpoint in the locked OnePlus DTB.
# Only the IMX519 route is selected or streamed.
MODULES = {
    'camcc-sdm845': (57776, 'aa48623968dcabaa8a7d382ed5bcbe548d8b1a6da3abd2994b01dc3ff1e277d0'),
    'i2c-qcom-cci': (21736, 'fde16adb8506b62e28969ad3ebbe812454e2484d49b23c131b29d7c7db3d6454'),
    'v4l2-cci': (8992, 'c489233ea19c65a0d3a4c10cba83d43ae703c7f3fdfe0e367d5cf6cdfc3948bd'),
    'mc': (105272, '8570fffa6ebb6b8cbb3f8dbfe6948c216f6609f0ebe2b2002fd9ace6f8e7b2fe'),
    'videodev': (458504, 'a9f1fc1f880a44e019c53bbf874363c6a013df40625548007393cdc037e7fa2f'),
    'v4l2-async': (35688, 'fb96e6839a3b3fe3b33b9a802ccbd579b84b5d2638c8b99a894e97c3cd7f2fe6'),
    'v4l2-fwnode': (47192, 'c7979b025e85441faee672a8d7e9ac5b59ad9c1d1e0001a33a5adc408cc4ce29'),
    'imx371': (29624, '19d01c85e964631aed2f387cc36ece1ae5d56bc0cb11af33f05c6b82487f09e5'),
    'imx376': (32280, '4e2c825e46f5798c8bbd69a41b557c8fb60b19d51a109edcef572c631d348bc5'),
    'imx519': (35512, '69b981013478a7d45e82bc11239897b94304e44d276186cd34b8d56cb2241732'),
    'videobuf2-common': (94648, '00ec03c5c70f5eeeb3271b6ec4c241d05a3417e86632a48657ed8a6b2f422e06'),
    'videobuf2-memops': (9232, 'd8b44d78f90d6a8ce0e0e6d29fc21c938ea4c6b8939e891b8a05299afba0c270'),
    'videobuf2-dma-sg': (18536, '256a5b297dcd40e4a848c2719072c1c096474a59a9e7a1cb7df0bff884118cea'),
    'videobuf2-v4l2': (41544, 'c788b2da8545e04e1f1177d1c3b3e69af3c8187f0552ce054f92c18bba27e766'),
    'qcom-camss': (766352, '665b6915c8f89fda9dbb90db1884051d61a49aaa3dc37551aaeccea8f5feb74e'),
}
FLASH = 'leds-qcom-flash'
CONTROLLER = '/soc@0/spmi@c440000/pmic@3/led-controller@d300'
MODULES[FLASH] = (19832, 'cf5b242be90a7ebf0bbf80bfcbea25c4ad62c49ecc5b6c043ae5f06afe1bd192')


def modules(flash):
    # Pre-flash RAM captures still carry the original 15-module group.
    return tuple(name for name in MODULES if flash or name != FLASH)


def paths(flash):
    return tuple('modules/'+name+'.ko' for name in modules(flash))


def module_list(flash):
    return ''.join('/'+name+'\n' for name in paths(flash)).encode()


CONFIG = {
    'camcc-sdm845': 'SDM_CAMCC_845', 'i2c-qcom-cci': 'I2C_QCOM_CCI',
    'v4l2-cci': 'V4L2_CCI', 'mc': 'MEDIA_SUPPORT', 'videodev': 'VIDEO_DEV',
    'v4l2-async': 'V4L2_ASYNC', 'v4l2-fwnode': 'V4L2_FWNODE',
    'imx371': 'VIDEO_IMX371', 'imx376': 'VIDEO_IMX376', 'imx519': 'VIDEO_IMX519',
    'videobuf2-common': 'VIDEOBUF2_CORE', 'videobuf2-memops': 'VIDEOBUF2_MEMOPS',
    'videobuf2-dma-sg': 'VIDEOBUF2_DMA_SG', 'videobuf2-v4l2': 'VIDEOBUF2_V4L2',
    'qcom-camss': 'VIDEO_QCOM_CAMSS', FLASH: 'LEDS_QCOM_FLASH',
}
BINDINGS = (
    (FLASH, CONTROLLER, 'qcom,spmi-flash-led'),
    ('camcc-sdm845', '/soc@0/clock-controller@ad00000', 'qcom,sdm845-camcc'),
    ('i2c-qcom-cci', '/soc@0/cci@ac4a000', 'qcom,sdm845-cci'),
    ('imx371', '/soc@0/cci@ac4a000/i2c-bus@0/camera@10', 'sony,imx371'),
    ('imx376', '/soc@0/cci@ac4a000/i2c-bus@1/camera@10', 'sony,imx376k'),
    ('imx519', '/soc@0/cci@ac4a000/i2c-bus@0/camera@1a', 'sony,imx519'),
    ('qcom-camss', '/soc@0/camss@acb3000', 'qcom,sdm845-camss'),
)


def checked(name, data):
    size, digest = MODULES[name]
    require(len(data) == size and sha(data) == digest, 'wrong camera module '+name)
    return data


def export(obj, out):
    modules = {}
    for path in obj.rglob('*.ko'):
        if path.stem in MODULES:
            require(path.stem not in modules, 'duplicate camera module')
            modules[path.stem] = checked(path.stem, path.read_bytes())
    require(modules.keys() == MODULES.keys(), 'incomplete camera modules')
    moduleinfo.check_order([(name+'.ko', modules[name]) for name in MODULES], linux739.RELEASE)
    out.mkdir(mode=0o700)
    for name, data in modules.items():
        (out/(name+'.ko')).write_bytes(data)


def install(tree, folder):
    tree.file('etc/modules.camera', module_list(True), 0o600)
    for name, path in zip(MODULES, paths(True)):
        tree.file(path, checked(name, (folder/Path(path).name).read_bytes()), 0o600)

# Required by the original camerabin2 image sink and its encodebin audio
# profile even in photo mode. Both are selected from the pinned PR1.3 rootfs.
PLUGINS = {
    'usr/lib/gstreamer-0.10/libgstmultifile.so': 'e890dd8685a54f102631a50620326c655f450e53b4102ed7e9f3334c75d70e2e',
    'usr/lib/gstreamer-0.10/libgstnokiaaacenc.so': 'ba9264b25937de2ff6e8bca660d2b1f1c8beb0129134f770c306342b98268804',
}

# libqcamera reads this optional board file with QSettings. No original
# file is replaced. Leave out N9 ISP filters which need OMAP hardware.
CONFIG_FILE = b'''[image-encoder]
element=jpegenc
[viewfinder-sink]
element=ximagesink
[preview-source-filters]
elements=@Invalid()
[image-post-processing-filters]
elements=@Invalid()
[viewfinder-filters]
elements=@Invalid()
'''


def check_flow(text, *, flash=False):
    import re

    require(re.findall(r'^DRIVER group=camera (.*)$', text, re.M) ==
            [f'count={len(modules(flash))} errno=0'], 'incomplete camera group')
    samples = re.findall(r'^DRIVER camera frames=(\d+) seq=(\d+)$', text, re.M)
    require([int(count) for count, _ in samples] == [1, 30, 120] and
            not re.search(r'^DRIVER camera error=', text, re.M), 'no continuous IMX519 stream')
    seq = [int(value) for _, value in samples]
    require(seq[1] - seq[0] >= 29 and seq[2] - seq[1] >= 90, 'stalled IMX519 sequence')
    photos = list(re.finditer(r'^DRIVER camera jpeg=(\d+) width=(\d+) height=(\d+)$', text, re.M))
    require(len(photos) == (2 if flash else 1), 'wrong number of complete Camera JPEGs in RAM')
    native = 'DRIVER camera raw=' in text or 'DRIVER camera native_seq=' in text
    # Earlier private replays used the live pad for JPEGs as well.
    dimensions = (4656, 3496) if native else (848, 480)
    for photo in photos:
        size, width, height = map(int, photo.groups())
        require(1024 <= size <= 16 << 20 and (width, height) == dimensions,
                'wrong Camera JPEG size')
    stops = re.findall(r'^DRIVER camera stop=(\d+)$', text, re.M)
    require(len(stops) == 1 and int(stops[0]) >= 120 and
            0 < text.find(' label=viewfinder_again ') < text.find('DRIVER camera jpeg=') <
            text.find('DRIVER camera stop=') < text.find(' label=final_home '),
            'wrong Camera shutter or shutdown order')
    result = dict(frames=int(stops[0]), width=width, height=height, bytes=size)
    if flash:
        result.update(flash=check_flash(text, photos), off_bytes=int(photos[0][1]))
    if native:
        require(flash, 'native still requires the full shutter check')
        result['native'] = check_native(text, photos, result['flash'])
    return result


def check_native(text, photos, flash):
    import re

    raw = re.findall(r'^DRIVER camera raw=(.*)$', text, re.M)
    mode = len(raw) == 1 and re.fullmatch(r'4656x3496 stride=(\d+) raw10=1', raw[0])
    require(mode and 4656 * 5 // 4 <= int(mode[1]) <= 6144, 'wrong IMX519 native RAW10 format')
    samples = list(re.finditer(r'^DRIVER camera native_seq=(.*)$', text, re.M))
    require(len(samples) == 2 and
            0 < text.find('DRIVER flash mode=1 ') < samples[0].start() < photos[0].start() <
            text.find('DRIVER flash mode=2 ') < samples[1].start() < photos[1].start(),
            'missing separate native exposures')
    rows = []
    for sample in samples:
        row = re.fullmatch(r'(\d+) bytes=(\d+) y=(\d+) top=(\d+) bottom=(\d+)', sample[1])
        require(row and int(row[2]) == 4656 * 3496 * 2 and
                all(16 <= int(value) <= 235 for value in row.groups()[2:]),
                'invalid native image buffer')
        rows.append(tuple(map(int, row.groups())))
    require(rows[0][0] < rows[1][0] and f'DRIVER flash seq={rows[1][0]} ' in text and
            flash['frame_us'] >= 102000, 'native flash exposure not synchronized')
    periods = re.findall(r'^DRIVER camera period_us=(\d+)$', text, re.M)
    require(len(periods) == 1 and 80000 <= int(periods[0]) <= 102000,
            'invalid native sensor frame period')
    require(tuple(row[2] for row in rows) == flash['image_luma'],
            'native luma mismatch at the JPEG input')
    return dict(stride=int(mode[1]), luma=[row[2:] for row in rows])


def check_flash(text, photos):
    import re

    # The diagnostic uses the stock selector twice. Deny extra pulses,
    # stale preview frames, partial shutdown and any missing acknowledgements.
    events = list(re.finditer(r'^DRIVER flash (.*)$', text, re.M))
    patterns = (
        r'mode=1 dark=[01] fire=0',
        r'image_match=1 image_luma=(\d+)',
        r'mode=2 dark=[01] fire=1',
        r'pulse_us=(\d+) white_ua=75000 yellow_ua=50000 off=1 fault=0',
        r'luma_before=(\d+) luma_capture=(\d+)',
        r'seq=(\d+) frame_us=(\d+)',
        r'image_match=1 image_luma=(\d+)',
    )
    require(len(events) == len(patterns), 'incomplete or extra flash events')
    rows = [re.fullmatch(pattern, event[1]) for pattern, event in zip(patterns, events)]
    require(all(rows), 'wrong flash selection, strobe or still frame')
    require(text.find(' label=viewfinder_again ') < events[0].start() < photos[0].start() <
            events[2].start() < events[5].start() < photos[1].start() and
            max(photos[1].start(), events[6].start()) < text.find('DRIVER camera stop='),
            'flash outside shutter sequence')
    pulse = int(rows[3][1])
    frame = int(rows[5][2])
    require(70000 <= frame <= 115000 and frame <= pulse < 130000, 'flash timing outside exposure window')
    before, lit = map(int, rows[4].groups())
    require(16 <= before <= 235 and 16 <= lit <= 235, 'invalid flash luma')
    off, on = int(rows[1][1]), int(rows[6][1])
    require(16 <= off <= 235 and 16 <= on <= 235 and abs(lit - on) <= 16,
            'unexpected Camera UYVY luma before encoding')
    changed = re.findall(r'^DRIVER camera scan_changed=(.*)$', text, re.M)
    require(changed in (['0'], ['1']) and photos[1].start() < text.find('DRIVER camera scan_changed=') <
            text.find('DRIVER camera stop='), 'missing JPEG scan comparison')
    # A covered lens can still produce two equally black frames. A
    # measurable change on the image pad must survive encoding.
    require(abs(on - off) < 8 or changed == ['1'], 'JPEG lost the change in illumination')
    return dict(pulse_us=pulse, frame_us=frame, luma_before=before, luma_capture=lit,
                image_luma=(off, on), scan_changed=changed == ['1'])
