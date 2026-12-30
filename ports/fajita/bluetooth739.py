"""Optional WCN3990 UART transport for the paired 7.3.9 online RAM image."""
from image import require, sha
import linux739
import moduleinfo
import wcn739

UART = '/soc@0/geniqup@8c0000/serial@898000'
PANEL = '8eb6ecd92ae13aa229b37a7ec47bff239d655f8d101bed5ad6ba4213763155ea'
# Match the same unmodified WCN build as kernel.tar. Order is also used by PID 1.
MODULES = {
    'rfkill': ('net/rfkill/rfkill.ko', 53480,
        'a29346da6a96d131f50cce07ea341cedfd3d0c78936a488e56805365bb01b9fd'),
    'pwrseq-qcom-wcn': ('drivers/power/sequencing/pwrseq-qcom-wcn.ko', 22416,
        '044516eb4a4dfdc9f4fb2ed43e02c79baf98d4e59db225fd147e97ecd8e2ea13'),
    'ecc': ('crypto/ecc.ko', 48048,
        '16647ffee75cf0b82476d42e75e26a1554096a6563ba9296056f0ebd66b2ff09'),
    'ecdh_generic': ('crypto/ecdh_generic.ko', 12560,
        'b133a04fff6a288f7516041550f632a4d3707164fab3f22feaf6c845db569a01'),
    'bluetooth': ('net/bluetooth/bluetooth.ko', 1456352,
        '1cf305ee55d291f776f002404d556146867677fd43279df3f222c4a6aa1dfbd4'),
    'btbcm': ('drivers/bluetooth/btbcm.ko', 29600,
        'c3b256b4340acc71e4c73046771c634a276c580a2204d9b844d5beb5ee720da2'),
    'btqca': ('drivers/bluetooth/btqca.ko', 39496,
        '831088985900f86e31b196e6b74bd28795b4b0f7c0e73aa548e498e88b5328b3'),
    'hci_uart': ('drivers/bluetooth/hci_uart.ko', 221504,
        '1840dd4d5b77f447e07ca19744ef336abeafeddd0537553838929e09d78d0dac'),
}

FIRMWARE = {
    'lib/firmware/postmarketos/qca/crbtfw21.tlv': (
        'lib/firmware/qca/crbtfw21.tlv', 216380, '2410840a5d3e8f29b5d0b36e53da6f7cc3e1e4e5e7bfabe7e7cea908d55eb824'),
    'lib/firmware/qca/oneplus6/crnv21.bin': (
        'lib/firmware/qca/OnePlus/enchilada/crnv21.bin', 4619, '12b6244bc3819272c94db4d14beb39edd00b4221638389b9f7da5d902dcb0d1b'),
}


def uart(dtb, *, undo=False):
    """Change only UART6 status. FDT_NOP occupies the unused property word."""
    before, after = wcn739.KERNEL['panel_dtb'], PANEL
    disabled = b'\0\0\0\x09', b'disabled\0\0\0\0'
    enabled = b'\0\0\0\x05', b'okay\0\0\0\0\0\0\0\x04'
    if undo:
        before, after, disabled, enabled = after, before, enabled, disabled
    require(sha(dtb) == before, 'unexpected input Bluetooth DTB')
    start = dtb.index(b'\0\0\0\x01serial@898000\0')
    pos = dtb.index(disabled[1], start)
    require(dtb[pos-8:pos-4] == disabled[0], 'unexpected UART status length')
    result = dtb[:pos-8]+enabled[0]+dtb[pos-4:pos]+enabled[1]+dtb[pos+12:]
    require(sha(result) == after, 'unexpected output Bluetooth DTB')
    return result


def check(name, data):
    require((len(data), sha(data)) == MODULES[name][1:], 'wrong WCN Bluetooth module '+name)
    moduleinfo.validate(name+'.ko', data, linux739.RELEASE)
    return data


STACK = ('rfkill', 'ecc', 'ecdh_generic', 'bluetooth')


def names(radio):
    return tuple(MODULES) if radio else STACK


def extra(radio, *, wlan=False):
    # The WLAN loader already owns rfkill and the shared WCN power sequencer.
    return tuple(name for name in names(radio) if not wlan or name not in wcn739.WLAN)


def export(obj, dest, *, radio):
    dest.mkdir()
    for name in names(radio):
        path = MODULES[name][0]
        (dest/(name+'.ko')).write_bytes(check(name, (obj/path).read_bytes()))


def files(radio, *, wlan=False):
    result = {'modules/'+n+'.ko': MODULES[n][1:] for n in extra(radio, wlan=wlan)}
    if radio:
        result.update({name: (size, digest) for name, size, digest in FIRMWARE.values()})
    return result


def install(tree, folder, cache, packages, *, radio, wlan=False):
    from hardware import payload
    for name in names(radio):
        path = name+'.ko'
        data = check(name, (folder/path).read_bytes())
        if wlan and name in wcn739.WLAN:
            require(tree.resolve('modules/'+path) == data, 'different shared WCN driver '+name)
        else:
            tree.file('modules/'+path, data, 0o600)
    if not radio:
        return
    package = 'firmware-oneplus-sdm845.apk'
    with payload(cache/package, packages[package]) as archive:
        for source, (name, size, digest) in FIRMWARE.items():
            member = archive.getmember(source)
            require(member.isfile(), 'expected regular Bluetooth firmware')
            data = archive.extractfile(member).read()
            require(len(data) == size and sha(data) == digest, 'wrong Bluetooth firmware '+name)
            tree.file(name, data)
