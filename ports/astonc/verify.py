#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Recheck a local Ace 3 image and optionally its saved observations. No USB access."""
import argparse
import json
from pathlib import Path

import ram
import desktop_report
import edge_report
import ram_report
import usb_identity
from tools.host.checks import require


def read(folder, name):
    path = folder/(name+'.json')
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536,
            'missing or oversized '+name)
    value = json.loads(path.read_bytes())
    require(isinstance(value, dict), 'invalid '+name)
    return value


def check_run(folder, image, manifest):
    """Replay private evidence. This neither starts a session nor authenticates its source."""
    tree = ram.fdt.parse((image/'astonc.dtb').read_bytes())

    def observation(name):
        fields = read(folder, name).get('result')
        require(isinstance(fields, dict), 'incomplete '+name)
        return fields

    size = (image/'boot.img').stat().st_size
    require(observation('used') == dict(method='fastboot boot', bytes=size,
                                       sha256=manifest['sha256']['boot.img']),
            'different RAM image')
    ack = observation('ack')
    require(ack.get('status') == 0 and ack.get('ok_count') == 2 and ack.get('fail') is False
            and ack.get('sending') is True and ack.get('booting') is True,
            'missing bootloader acknowledgement')
    ram_report.power(observation('power'))
    stock = observation('android')
    ram_report.stock(stock, tree)
    values = ram_report.boot_observation(observation('bootloader'), size)
    fastboot = manifest.get('return_to') == 'bootloader'
    if fastboot:
        ram_report.boot_observation(observation('return-bootloader'), size, before=values)
        require(not (folder/'return.json').exists(), 'unexpected Android return')
        source = observation('start')
        require(source.get('mode') in ('android', 'bootloader') and source.get('same_usb') is True,
                'missing session identity check')
        if source['mode'] == 'bootloader':
            ram_report.boot_observation(observation('previous-bootloader'), size, before=values)
    device = read(folder, 'descriptor')
    name = device.get('product')
    if 'usb_sha256' in manifest:
        require(name == usb_identity.PRODUCT and device.get('usb_sha256') == manifest['usb_sha256'],
                'different RAM accessory')
    report = ram_report.receipt(observation('report'), name, manifest['tag'], tree)
    ram_report.check_board_record(report, tree)
    require(('retail_rootfs' in manifest) == ('pr13' in report), 'wrong PR1.3 profile')
    require(('refresh' in manifest) == ('refresh' in report), 'wrong motion profile')
    require(('desktop' in manifest) == ('desktop' in report), 'wrong desktop profile')
    recording = None
    replay = 'edge_replay' in manifest
    require(('touch' in manifest) == ('touch' in report or ('desktop' in report and not replay)),
            'wrong input profile')
    if 'desktop' in manifest:
        require((2 if replay else int(manifest['swipe'])) == report['desktop']['swipe'], 'wrong Swipe profile')
        require(report.get('renderer', 'softpipe') == manifest['renderer'], 'wrong desktop renderer')
        data = image/ram.desktop_pack.PACK
        require(observation('upload') == dict(bytes=data.stat().st_size,
                                              sha256=manifest['sha256'][data.name]),
                'wrong RAM supplement receipt')
        picture = folder/'home.rgb'
        require(picture.is_file() and not picture.is_symlink() and picture.stat().st_size == 480*854*3,
                'missing complete display readback')
        desktop_report.check_picture(picture.read_bytes())
        if replay:
            recording = edge_report.check(folder/'edge.acm', manifest['tag'], report['desktop'],
                                          gpu=manifest['renderer'] == 'FD740')
        else:
            require(not (folder/'edge.acm').exists(), 'unexpected recording with a physical sensor')
    if 'touch' in report:
        require(report['touch'].get('interrupts'), 'missing physical S3910 IRQs')
    require(('xorg' in manifest) == ('xorg' in report), 'wrong Xorg profile')
    require(('panel' in manifest) == ('display' in report), 'wrong display profile')
    if 'panel' in manifest:
        require('detail' in report['display'], 'missing AA551 dependency observations')
        if fastboot:
            require(report['display']['detail'] & ram_report.ARMED,
                    'missing bootloader request readback')
    if not fastboot:
        after = observation('return')
        ram_report.stock(after, tree)
        stable = stock.keys() - {'battery_percent', 'memory_kib'}
        require(stock.keys() == after.keys() and all(stock[k] == after[k] for k in stable),
                'stock observations changed')
    return recording


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--rootfs', type=Path, help='compare PR1.3 libraries with the locked original filesystem')
    parser.add_argument('--run', type=Path, help='private observation directory for this image')
    args = parser.parse_args()
    manifest = ram.verify(args.directory, args.rootfs)
    print('Ace 3 v4 header, kernel, configuration, device tree, initramfs and probes checked offline.')
    if args.run:
        recording = check_run(args.run, args.directory, manifest)
        if "retail_rootfs" in manifest:
            print("Saved PR1.3 loader, glibc 2.10.1 and QtCore 4.7.4 checks match.")
        if "xorg" in manifest:
            print("PR1.3 Xorg 1.9.5, QtGui 4.7.4, process mappings and full 854x480 root pixels match.")
        if "refresh" in manifest:
            print("Qt movie order, KMS flip events, active page samples and timing match.")
        if "desktop" in manifest:
            if manifest['renderer'] == 'FD740':
                print("MSM render node, Adreno 740 chip ID and FD740 test frame verified.")
            print("Original mcompositor, Nokia Swipe, Home, active page pixels and RAM supplement match.")
            if 'edge_replay' in manifest:
                print(edge_report.timing(recording))
                print("Isolated mtev replay, moving Calculator pages and return to Home match. No physical touch.")
            elif manifest['swipe']:
                print("S3910 input, moving Calculator pages and exact return to Home match.")
        elif "touch" in manifest:
            print("S3910 axes, original Nokia mtev and matched Qt press, motion and release verified.")
        if "panel" in manifest:
            print("AA551 1264x2780 CRTC and 60 Hz command selection match. Check visibility separately.")
        target = 'bootloader Fastboot' if manifest.get('return_to') == 'bootloader' else 'stock Android'
        print(f'Saved A/B, ARM32, SysV, 12 GB, AA551, Iris and return to {target} match.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        raise SystemExit(f'astonc: {exc}') from None
