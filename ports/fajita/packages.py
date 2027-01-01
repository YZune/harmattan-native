"""Load only pinned, local ARM64 packages. Nothing is fetched or installed on the host."""
import io
from pathlib import PurePosixPath
import re
import tarfile

from image import change_property, require, sha
from tools.host.apk import payload
import linux739
import llvm739
import moduleinfo


def kernel_archive(path, pin):
    require(isinstance(pin, dict) and pin.get('release') == linux739.RELEASE,
            'kernel archive requires the 7.3.9 release pin')
    require(path is not None, 'missing 7.3.9 kernel.tar path')
    raw = path.read_bytes()
    require(sha(raw) == pin['sha256'], 'wrong RAM kernel archive')
    try:
        return tarfile.open(fileobj=io.BytesIO(raw), mode='r:')
    except tarfile.TarError as error:
        raise ValueError(f'invalid 7.3.9 kernel archive: {error}') from error


def kernel_module(archive, names, pin, name):
    require(isinstance(pin, dict) and pin.get('release') == linux739.RELEASE,
            'kernel module requires the 7.3.9 release pin')
    matches = [k for k in names if k.endswith('/'+name+'.ko')]
    require(len(matches) == 1,
            f'expected one 7.3.9 module {name}.ko in kernel archive')
    data = archive.extractfile(matches[0]).read()
    moduleinfo.validate(name + '.ko', data, linux739.RELEASE)
    return data


POWER_MODULES = {
    'qcom-spmi-rradc': ('b96e1cb90ea2e3b5ba39bd2553815e95a8662cff449c4f35eac4699d252f9ed6',
                        b'alias=of:N*T*Cqcom,pmi8998-rradc\x00'),
    'qcom_smbx': ('4cd7c01a4d5bec846589a38a875d6af04dfc0c8d61947ec1090ed5f3b7dc423e',
                  b'alias=of:N*T*Cqcom,pmi8998-charger\x00'),
}

# Exported alongside the locked offline bundle, outside kernel.tar.
OVERLAY_SIZE = 248936
OVERLAY_SHA256 = '534b74ecb642e597fe427311ee74883ef47b9fc22672f5e6f5841a180629738c'


def overlay_module(path):
    require(path.is_file() and path.stat().st_size == OVERLAY_SIZE, 'missing or wrong 7.3.9 overlay.ko')
    data = path.read_bytes()
    require(sha(data) == OVERLAY_SHA256, 'unexpected 7.3.9 overlay.ko')
    return data


def _power_pins(pin):
    power = pin.get('power') if isinstance(pin, dict) else None
    require(isinstance(power, dict) and set(power) == set(POWER_MODULES),
            'missing or invalid 7.3.9 power module pins')
    for name, digest in power.items():
        require(isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest),
                'invalid 7.3.9 power module pin '+name)
    return power


# The speaker uses the separate TFA amplifier. It does not power the WCD
# clock through RX_BIAS. Add the dependency for the test input alone.
# See https://lore.kernel.org/lkml/20261122-b4-fajita-codec-mclk-v1-1-ee4bca21d8ba@enser.io/
ROUTING = (b'RX_BIAS\0MCLK\0AMIC1\0MIC BIAS3\0AMIC2\0MIC BIAS2\0AMIC3\0MIC BIAS4\0'
           b'AMIC4\0MIC BIAS1\0AMIC5\0MIC BIAS3\0')
TEST_ROUTING = ROUTING + b'AMIC3\0MCLK\0'


def mic_clock(dtb, lock, *, undo=False):
    before, after = lock['ams641rw']['dtb_sha256'], lock['hardware']['test_dtb_sha256']
    old, new = ROUTING, TEST_ROUTING
    if undo:
        before, after, old, new = after, before, new, old
    require(sha(dtb) == before, 'wrong DTB for the microphone test')
    result = change_property(dtb, b'audio-routing', old, new)
    require(sha(result) == after and change_property(result, b'audio-routing', new, old) == dtb,
            'unexpected microphone clock routing')
    return result


def verify_payload(tree, lock, kernel, dtb, kernel_power, panel_state=False, ams=False,
                   hardware=False, acoustic=False, *, embedded=False, resident=False, desktop=False,
                   trials=None, live_display=False, panel_driver=False, haptics=False, nl80211=False,
                   bt_stack=False, bluetooth=False, daily_board=False, overlay=False):
    """Use the source lock independently of the output manifest."""
    require(sha(kernel) == lock['vmlinuz'], 'wrong kernel or DTB')
    if acoustic:
        require(hardware, 'microphone test requires hardware')
        dtb = mic_clock(dtb, lock, undo=True)
    modules = dict(lock['modules'])
    if overlay:
        from pr13_layer import OVERLAY_MODULE
        kernel_pin = llvm739.STATION if bluetooth else llvm739.OFFLINE
        require(lock['vmlinuz'] == kernel_pin['vmlinuz'] and bt_stack and haptics and
                (not resident or bluetooth) and not (daily_board or trials is not None),
                'unexpected OverlayFS kernel or desktop mode')
        modules[OVERLAY_MODULE] = OVERLAY_SHA256
    if daily_board:
        import bluetooth739
        require(not (bt_stack or bluetooth or resident or nl80211), 'radio payload in storage check')
        dtb = bluetooth739.uart(dtb, undo=True)
    if bt_stack or bluetooth:
        import bluetooth739
        require(bt_stack and desktop and hardware and ams and panel_state and
                not (embedded or acoustic or live_display or panel_driver or kernel_power or
                     trials or nl80211), 'unexpected Bluetooth payload')
        if bluetooth:
            dtb = bluetooth739.uart(dtb, undo=True)
    if nl80211:
        import connectivity
        require(desktop and hardware and ams and panel_state and not (resident or embedded or acoustic or
                haptics or kernel_power or trials or live_display or panel_driver)
                and sha(kernel) == lock['linux739']['vmlinuz'], 'nl80211 requires the isolated 7.3.9 check')
        modules.update({name+'.ko': digest for name, (_, digest) in connectivity.CONTROL.items()})
    if panel_driver:
        require(not live_display and (panel_driver is True or panel_driver == 'split'), 'mixed display owner')
    if live_display or panel_driver:
        require(trials is None and desktop and hardware and ams and panel_state and
                not (resident or embedded or acoustic or kernel_power), 'unexpected live display mode')
    if trials is not None:
        import hot_modules
        require(desktop and hardware and ams and panel_state and
                not (resident or embedded or acoustic or kernel_power), 'unexpected module trial mode')
        modules.update(hot_modules.pins(lock, trials))
    if desktop:
        modules['uinput.ko'] = lock['uinput.ko']
    if haptics:
        require(desktop and hardware and ams and panel_state and trials is None and
                not (embedded or acoustic or live_display or panel_driver or kernel_power),
                'unexpected haptics driver mode')
        modules['fajita_vibra.ko'] = lock['hardware']['vibra']['sha256']
    require(not embedded or (hardware and not acoustic), 'unexpected embedded hardware mode')
    if hardware:
        require(ams, 'hardware extension requires AMS641RW')
        if embedded:
            from hardware import groups
            for group in groups(False).values():
                for name in group:
                    modules['modules/'+name+'.ko'] = lock['hardware']['modules'][name+'.ko']
        else:
            modules['algif_hash.ko'] = lock['hardware']['modules']['algif_hash.ko']
    if ams:
        import ams641rw
        require(not kernel_power and panel_state and sha(dtb) == lock['ams641rw']['dtb_sha256'],
                'wrong display driver combination or DTB')
        original = ams641rw.change_panel(dtb, ams641rw.PANEL, ams641rw.LEGACY)
        require(sha(original) == lock['dtb'], 'invalid DTB outside display binding')
        diagnostic = trials is not None and trials['kind'] == 'display'
        if panel_driver:
            panel = lock['panel_driver']['owner' if panel_driver is True else 'split']
        elif live_display:
            panel = lock['ram_modules']['live']['livepanel']
        elif diagnostic:
            panel = lock['ram_modules']['panel']
        else:
            panel = lock['ams641rw']['sha256']
        modules['fajita_ams641rw.ko'] = panel
    else:
        require(sha(dtb) == lock['dtb'], 'wrong kernel or DTB')
    require(not resident or (hardware and ams and panel_state and not acoustic and not kernel_power and
            not embedded), 'unexpected resident charger configuration')
    if kernel_power or resident:
        packages = lock.get('packages', {})
        pins = lock.get('linux739')
        selected = isinstance(pins, dict) and lock.get('vmlinuz') == pins.get('vmlinuz')
        if selected or 'kernel.tar' in packages:
            power = _power_pins(packages.get('kernel.tar'))
            modules.update({k+'.ko': power[k] for k in POWER_MODULES})
        else:
            # Only historical 6.16.7 verification may use the old verified digests.
            legacy = packages.get('kernel.apk')
            require(not (isinstance(legacy, dict) and legacy.get('release') == linux739.RELEASE),
                    '7.3.9 power modules require kernel.tar pins')
            power = legacy.get('power', {}) if isinstance(legacy, dict) else {}
            modules.update({k+'.ko': power.get(k, v[0]) for k, v in POWER_MODULES.items()})
    if panel_state:
        require(not kernel_power and 'panel_state' in lock, 'unrecognized display module')
        modules['fajita_panel_state.ko'] = (lock['ams641rw']['state_sha256'] if ams else
                                            lock['panel_state']['sha256'])
    require({k for k in tree.rows if k.endswith('.ko')} == modules.keys(), 'unexpected modules')
    for name, digest in modules.items():
        require(sha(tree.resolve(name)) == digest, 'changed kernel module '+name)


def prepare(cache, lock, dest, tree, kernel_power=False, *, desktop=False, kernel):
    require(kernel is not None, 'explicit 7.3.9 kernel.tar path is required')
    modules = ('gpi', 'rmi_core', 'rmi_i2c', 'bq27xxx_battery', 'bq27xxx_battery_i2c')
    if desktop:
        modules += ('uinput',)
    if kernel_power:
        modules += ('qcom-spmi-rradc', 'qcom_smbx')
    pin = lock.get('kernel.tar')
    require(isinstance(pin, dict), 'missing 7.3.9 kernel.tar package pin')
    with kernel_archive(kernel, pin) as archive:
        power = _power_pins(pin)
        vmlinuz = archive.extractfile('boot/vmlinuz').read()
        dtb = archive.extractfile('boot/dtbs/qcom/sdm845-oneplus-fajita.dtb').read()
        names = archive.getnames()
        for name in modules:
            module = kernel_module(archive, names, pin, name)
            if name in POWER_MODULES:
                _, compatible = POWER_MODULES[name]
                require(sha(module) == power[name] and compatible in module
                        and b'depends=\x00' in module, 'wrong kernel power module '+name)
            tree.file(name+'.ko', module, 0o600)
    with payload(cache/'musl.apk', lock['musl.apk']) as archive:
        for item in archive:
            if item.isfile() and (item.name.startswith('usr/include/') or item.name in
                                  ('usr/lib/crt1.o', 'usr/lib/crti.o', 'usr/lib/crtn.o', 'usr/lib/libc.a')):
                archive.extract(item, path=dest/'musl', filter='data')
    links = {}
    for rel, meta in sorted(lock.items()):
        if rel in ('kernel.apk', 'kernel.tar', 'musl.apk') or (
                desktop and rel == 'x11pkg/xvfb.apk'):
            continue
        if not rel.startswith('x11pkg/'):
            with payload(cache/rel, meta) as archive:
                for item in archive:
                    if item.isfile() and item.name.startswith('usr/include/'):
                        archive.extract(item, path=dest/'musl', filter='data')
            continue
        with payload(cache/rel, meta) as archive:
            for member in archive:
                name = member.name
                if member.issym() and name.startswith('usr/lib/'):
                    links[PurePosixPath(name).name] = member.linkname
                if not member.isfile():
                    continue
                if name in ('usr/bin/Xvfb', 'usr/bin/xkbcomp', 'lib/ld-musl-aarch64.so.1'):
                    tree.file(name, archive.extractfile(member).read(), 0o755)
                elif name.startswith('usr/lib/'):
                    data = archive.extractfile(member).read()
                    if data.startswith(b'\x7fELF'):
                        require(data[4:6] == b'\x02\x01' and data[18:20] == b'\xb7\0', name)
                        tree.file('xl/lib/'+PurePosixPath(name).name, data, 0o755)
                elif name.startswith('usr/share/X11/'):
                    tree.file(name, archive.extractfile(member).read())
    for alias, target in sorted(links.items()):
        if 'xl/lib/'+target in tree.rows:
            tree.link('xl/lib/'+alias, '/xl/lib/'+target)
    tree.link('xl/lib/libc.musl-aarch64.so.1', '/lib/ld-musl-aarch64.so.1')
    tree.file('etc/ld-musl-aarch64.path', b'/xl/lib\n')
    return vmlinuz, dtb
