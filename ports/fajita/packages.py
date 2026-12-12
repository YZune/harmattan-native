"""Load only pinned, local ARM64 packages. Nothing is fetched or installed on the host."""
import io
from pathlib import PurePosixPath
import subprocess
import tarfile
import zlib

from image import require, sha


def payload(path, lock):
    raw = path.read_bytes()
    require(sha(raw) == lock['sha256'], f'unexpected package checksum for {path.name}')
    # APK v2 has separate gzip streams for the signature, metadata and payload.
    for _ in range(2):
        stream = zlib.decompressobj(31)
        stream.decompress(raw)
        require(stream.eof and stream.unused_data, 'invalid package ' + path.name)
        raw = stream.unused_data
    return tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz')


POWER_MODULES = {
    'qcom-spmi-rradc': ('b96e1cb90ea2e3b5ba39bd2553815e95a8662cff449c4f35eac4699d252f9ed6',
                        b'alias=of:N*T*Cqcom,pmi8998-rradc\x00'),
    'qcom_smbx': ('4cd7c01a4d5bec846589a38a875d6af04dfc0c8d61947ec1090ed5f3b7dc423e',
                  b'alias=of:N*T*Cqcom,pmi8998-charger\x00'),
}


def verify_payload(tree, lock, kernel, dtb, kernel_power, panel_state=False, ams=False):
    """Use the source lock independently of the output manifest."""
    require(sha(kernel) == lock['vmlinuz'], 'wrong kernel or DTB')
    modules = dict(lock['modules'])
    if ams:
        import ams641rw
        require(not kernel_power and panel_state and sha(dtb) == lock['ams641rw']['dtb_sha256'],
                'wrong display driver combination or DTB')
        original = ams641rw.change_panel(dtb, ams641rw.PANEL, ams641rw.LEGACY)
        require(sha(original) == lock['dtb'], 'invalid DTB outside display binding')
        modules['fajita_ams641rw.ko'] = lock['ams641rw']['sha256']
    else:
        require(sha(dtb) == lock['dtb'], 'wrong kernel or DTB')
    if kernel_power:
        modules.update({k+'.ko': v[0] for k, v in POWER_MODULES.items()})
    if panel_state:
        require(not kernel_power and 'panel_state' in lock, 'unrecognized display module')
        modules['fajita_panel_state.ko'] = (lock['ams641rw']['state_sha256'] if ams else
                                            lock['panel_state']['sha256'])
    require({k for k in tree.rows if k.endswith('.ko')} == modules.keys(), 'unexpected modules')
    for name, digest in modules.items():
        require(sha(tree.resolve(name)) == digest, 'changed kernel module '+name)


def prepare(cache, lock, dest, tree, kernel_power=False):
    modules = ('gpi', 'rmi_core', 'rmi_i2c', 'bq27xxx_battery', 'bq27xxx_battery_i2c')
    if kernel_power:
        modules += ('qcom-spmi-rradc', 'qcom_smbx')
    with payload(cache/'kernel.apk', lock['kernel.apk']) as archive:
        vmlinuz = archive.extractfile('boot/vmlinuz').read()
        dtb = archive.extractfile('boot/dtbs/qcom/sdm845-oneplus-fajita.dtb').read()
        names = archive.getnames()
        for name in modules:
            filename, = [k for k in names if k.endswith('/'+name+'.ko.zst')]
            module = subprocess.check_output(['zstd', '-dc'], input=archive.extractfile(filename).read())
            require(b'vermagic=6.16.7-sdm845 ' in module, 'kernel mismatch for ' + name)
            if name in POWER_MODULES:
                digest, compatible = POWER_MODULES[name]
                require(sha(module) == digest and compatible in module
                        and b'depends=\x00' in module, 'wrong kernel power module '+name)
            tree.file(name+'.ko', module, 0o600)
    with payload(cache/'musl.apk', lock['musl.apk']) as archive:
        for item in archive:
            if item.isfile() and (item.name.startswith('usr/include/') or item.name in
                                  ('usr/lib/crt1.o', 'usr/lib/crti.o', 'usr/lib/crtn.o', 'usr/lib/libc.a')):
                archive.extract(item, path=dest/'musl', filter='data')
    links = {}
    for rel, meta in sorted(lock.items()):
        if rel in ('kernel.apk', 'musl.apk'):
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
