"""Synthetic input tests for the separate Ace 3 RAM probe. Never use a transport."""
from pathlib import Path
from types import SimpleNamespace
import hashlib
import json
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ram
import pr13
import ram_image
import ram_report
import survey
import usb_identity


def pair(a, b):
    return struct.pack('>QQ', a, b)


class Container(unittest.TestCase):
    def test_adreno_requires_the_full_display_and_separate_render_path(self):
        flags = dict(panel=True, fastboot=True, xorg=True, replay=True)
        with self.assertRaises(ValueError):
            ram.options(True, gpu=True)
        with self.assertRaises(ValueError):
            ram.provenance(True, gpu=True, panel=True)
        enabled, disabled = ram.options(**flags, gpu=True)
        self.assertFalse(set(enabled) & set(disabled))
        # msm_devfreq_init needs a real cooling device, even for short RAM replays.
        self.assertTrue({'THERMAL', 'DEVFREQ_THERMAL', 'PM_OPP'} <= set(enabled))
        self.assertNotIn('DEVFREQ_THERMAL', ram.options(**flags)[0])
        config = ''.join(f'CONFIG_{k}=y\n' for k in enabled)
        config += ''.join(f'CONFIG_{k}={v}\n' for k, v in ram.values(True).items())
        ram.check_config(config, **flags, gpu=True)
        for key in (*ram.adreno.ENABLE, 'QCOM_SCM', 'ARM_SMMU_QCOM'):
            with self.assertRaises(ValueError):
                ram.check_config(config.replace(f'CONFIG_{key}=y', ''), **flags, gpu=True)
        for key in ('BLOCK', 'DRM_MSM_GPU_SUDO', 'QCOM_IPA', 'USB_F_RNDIS', 'SPI_QCOM_GENI'):
            with self.assertRaises(ValueError):
                ram.check_config(config+f'CONFIG_{key}=y\n', **flags, gpu=True)
        gpu = ram.provenance(True, home=True, swipe=True, gpu=True, **flags)
        self.assertEqual(gpu['renderer'], 'FD740')
        self.assertEqual(gpu['firmware'], ram.adreno.FIRMWARE)
        self.assertIn('adapters/graphics/gbm_surface.h', gpu['shared'])
        self.assertNotIn('adapters/graphics/pbuffer_surface.h', gpu['shared'])
        self.assertNotEqual(gpu['desktop'], ram.desktop_pack.PROFILE)
        modules = ram.desktop_pack.modules_for(True)
        self.assertIn('xl/lib/dri_gbm.so', modules)
        self.assertNotEqual(modules['bin/gles-worker'], ram.desktop_pack.MODULES['bin/gles-worker'])
        self.assertNotIn('xl/lib/dri_gbm.so', ram.desktop_pack.MODULES)

    def test_reject_incomplete_or_modified_adreno_firmware(self):
        files = {k: b'fake' for k in ram.adreno.FIRMWARE}
        for data in ({}, files, files | {'another.fw': b'bad'}):
            with self.assertRaises(ValueError):
                ram.adreno.add(ram_image.Tree(), data)

    def test_only_display_driver_skips_gpu_loading(self):
        image = bytearray(1024)
        syms = dict(_text=4096, msm_driver=4352, msm_kms_driver=4608,
                    msm_open=4104, context_init=4108, msm_postclose=4112,
                    msm_gem_dumb_create=4116)
        for name, op in (('msm_driver', 'msm_open'), ('msm_kms_driver', 'context_init')):
            pos = syms[name]-syms['_text']
            struct.pack_into('<2Q', image, pos+8, syms[op], syms['msm_postclose'])
            struct.pack_into('<Q', image, pos+104, syms['msm_gem_dumb_create'])
        ram_image.check_kms(image, syms)
        for name, op in (('msm_driver', 'context_init'), ('msm_kms_driver', 'msm_open')):
            broken = bytearray(image)
            struct.pack_into('<Q', broken, syms[name]-syms['_text']+8, syms[op])
            with self.assertRaisesRegex(ValueError, 'KMS'):
                ram_image.check_kms(broken, syms)

    def test_aa551_uses_the_same_state_callbacks_as_the_dsi_bridge(self):
        image = bytearray(1024)
        syms = dict(_text=4096, dsi_mgr_bridge_funcs=4352, aa551_mode_bridge_funcs=4608)
        for slot, op in ((10, 'duplicate'), (11, 'destroy'), (15, 'create')):
            fn = syms[f'drm_atomic_helper_bridge_{op}_state'] = 4096 + 4*slot
            for table in (256, 512):
                struct.pack_into('<Q', image, table + slot*8, fn)
        ram_image.check_bridge(image, syms)
        for pos in (256, 512):
            for slot in (10, 11, 15):
                changed = bytearray(image)
                struct.pack_into('<Q', changed, pos + slot*8, 0)
                with self.assertRaisesRegex(ValueError, 'bridge'):
                    ram_image.check_bridge(changed, syms)
        with self.assertRaises(ValueError):
            ram_image.check_bridge(image[:600], syms)

    def test_stable_private_accessory_profile(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(usb_identity.host_work, 'durable'):
            directory = Path(tmp)/'phone'
            serial = usb_identity.profile(directory, create=True)
            self.assertRegex(serial, '^'+usb_identity.SERIAL+'$')
            self.assertEqual(usb_identity.profile(directory, create=True), serial)
            path = directory/'usb-id'
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            init = (serial+' '+usb_identity.PRODUCT+' ASTONC-STATUS').encode()
            tag = '0123456789abcdef'
            self.assertEqual(usb_identity.check_init(init, tag), hashlib.sha256(serial.encode()).hexdigest())
            for invalid in (init.replace(b'STATUS', b'FAIL'), init+b' ha30123456789abcdef', b''):
                with self.assertRaises(ValueError):
                    usb_identity.check_init(invalid, tag)
            with self.assertRaises(ValueError):
                usb_identity.check_init(init, serial[3:])
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                usb_identity.profile(directory, create=True)
            path.chmod(0o600)
            path.write_bytes(b'invalid')
            with self.assertRaises(ValueError):
                usb_identity.profile(directory, create=True)
            self.assertEqual(path.read_bytes(), b'invalid')
            path.rename(directory/'original')
            path.symlink_to('original')
            with self.assertRaises(ValueError):
                usb_identity.profile(directory)

    def test_v4_boundaries(self):
        original = (b'kernel', b'ramdisk')
        raw = ram_image.pack(*original)
        self.assertEqual(ram_image.split(raw), original)
        for idx in (0, 8, 12, 16, 20, 24, 40, 44, 1580, 4095, 4096, 8191, 8192, len(raw)-1):
            with self.subTest(offset=idx), self.assertRaises(ValueError):
                ram_image.split(raw[:idx] + bytes([raw[idx] ^ 1]) + raw[idx+1:])
        for bad in (raw[:-4096], raw + bytes(4096), raw[:4410]):
            with self.assertRaises(ValueError):
                ram_image.split(bad)

    def test_one_bounded_member(self):
        member = ram_image.gzip.compress(bytes(100))
        for data, cap in [(member, 99), (member*2, 200), (member[:-1], 100)]:
            with self.assertRaises(ValueError):
                ram_image.inflate(data, cap)

    def test_config(self):
        text = ''.join(f'CONFIG_{key}=y\n' for key in ram.ENABLE)
        text += ''.join(f'CONFIG_{k}={v}\n' for k, v in ram.VALUES.items())
        ram.check_config(text)
        boot = text+'CONFIG_NVMEM_REBOOT_MODE=y\nCONFIG_REBOOT_MODE=y\n'
        ram.check_config(boot, fastboot=True)
        with self.assertRaises(ValueError):
            ram.check_config(boot)
        for invalid in (text, boot+'CONFIG_NVMEM_SYSFS=y\n', boot+'CONFIG_SYSCON_REBOOT_MODE=y\n',
                        boot+'CONFIG_SCSI=y\n', boot.replace('CONFIG_REBOOT_MODE=y', '')):
            with self.assertRaises(ValueError):
                ram.check_config(invalid, fastboot=True)
        self.assertEqual(ram.provenance(fastboot=True)['return_to'], 'bootloader')
        self.assertNotIn('return_to', ram.provenance())
        for key in ('BLOCK', 'USB_F_MASS_STORAGE', 'USB_F_DIAG', 'USB_DWC3_HOST',
                    'NET', 'DRM', 'MTD', 'MODULES', 'SCSI', 'PCI', 'QCOM_IPA'):
            with self.subTest(option=key), self.assertRaises(ValueError):
                ram.check_config(text+f'CONFIG_{key}=y\n')
        for key in ('INITRAMFS_FORCE', 'CMDLINE_FORCE', 'COMPAT', 'USB_F_ACM'):
            with self.assertRaises(ValueError):
                ram.check_config(text.replace(f'CONFIG_{key}=y', ''))

    def test_common_sources_follow_each_profile_and_detect_changes(self):
        flags = dict(panel=True, fastboot=True, xorg=True)
        plain = ram.provenance()['shared']
        gui = ram.provenance(True, **flags)['shared']
        live = ram.provenance(True, touch=True, **flags)['shared']
        replay = ram.provenance(True, home=True, swipe=True, replay=True, **flags)['shared']
        self.assertIn('tools/host/newc.py', plain)
        self.assertNotIn('core/pr13/retail.py', plain)
        self.assertIn('core/pr13/retail.py', gui)
        self.assertIn('adapters/display/geometry.rs', gui)
        files = {'adapters/input/'+n for n in ('mod.rs', 'contacts.rs', 'mtev.rs', 'touch.rs')}
        self.assertEqual(live.keys() - gui.keys(), files)
        desktop = ram.provenance(True, home=True, swipe=True, touch=True, **flags)
        self.assertEqual(desktop['renderer'], 'softpipe')
        self.assertEqual(desktop['shared'], replay)
        self.assertEqual(live, {k: v for k, v in replay.items() if not k.startswith('adapters/graphics/')})
        for name in ('backend.rs', 'pbuffer_surface.h', 'readback.rs', 'gles-worker.c',
                     'gles/display.rs', 'egl/lib.rs', 'gles_api.py', 'bridge.py', 'mesa.py',
                     'gles-client.c', 'egl-window.c', 'app-gles-stubs.c', 'compositor-compat.c',
                     'gles_arrays.h', 'egl_pixmap.h', 'motion_grid.h', 'canvas.h', 'card_wire.h',
                     'paint.cpp', 'raster.cpp'):
            self.assertIn('adapters/graphics/'+name, replay)
        self.assertNotIn('adapters/graphics/gbm_surface.h', replay)
        self.assertNotIn('adapters/graphics/frame_map.h', replay)
        original = ram.file_sha
        change = 'adapters/input/touch.rs'
        with patch.object(ram, 'file_sha', lambda p: '0'*64 if p == ram.check.ROOT/change else original(p)):
            self.assertEqual(ram.provenance(True, **flags)['shared'], gui)
            self.assertEqual(ram.provenance(True, touch=True, **flags)['shared'], live | {change: '0'*64})

    def test_touch_is_separate_and_only_with_pr13_and_aa551(self):
        with self.assertRaises(ValueError):
            ram.provenance(True, panel=True, fastboot=True, touch=True)
        args = dict(panel=True, fastboot=True, xorg=True, touch=True)
        enabled, disabled = ram.options(**args)
        self.assertFalse(set(enabled) & set(disabled))
        text = ''.join(f'CONFIG_{k}=y\n' for k in enabled)
        text += ''.join(f'CONFIG_{k}={v}\n' for k, v in ram.values(True).items())
        ram.check_config(text, **args)
        self.assertEqual(ram.provenance(True, **args)['touch'], ram.touch_hw.PROFILE)
        for k in ('SPI_QCOM_GENI', 'INPUT_EVDEV', 'INPUT_UINPUT', 'QCOM_GPI_DMA'):
            with self.assertRaises(ValueError):
                ram.check_config(text.replace(f'CONFIG_{k}=y', ''), **args)
        for k in ('SPI_SPIDEV', 'QCOM_IPA', 'NETDEVICES', 'HID', 'INPUT_MOUSE', 'BLOCK', 'SCSI'):
            with self.assertRaises(ValueError):
                ram.check_config(text+f'CONFIG_{k}=y\n', **args)
        with self.assertRaises(ValueError):
            ram.check_config(text, panel=True, fastboot=True, xorg=True)

    def test_refresh_requires_original_moving_content_and_flips(self):
        for args in ({}, dict(panel=True, fastboot=True), dict(panel=True, fastboot=True,
                                                                xorg=True, touch=True)):
            with self.assertRaises(ValueError):
                ram.provenance(True, refresh=True, **args)
        args = dict(panel=True, fastboot=True, xorg=True, refresh=True)
        self.assertIn('refresh', ram.provenance(True, **args))
        self.assertEqual(ram.gui.names(False, True) - ram.gui.names(False),
                         {ram.gui.GIF, ram.gui.MOVIE})
        full = 'V20.0 R420.420.0 J33520.95'
        stats = ram_report.refresh_summary(full)
        self.assertEqual(' '.join(ram_report.refresh_fields(stats)), full)
        for part, bad in [('V20.0', 'V20.5'), ('420.0', '419.1'), ('420.420', '1.1'),
                          ('33520', '0'), ('33520', '40000'), ('95', '161'), ('95', '0')]:
            with self.subTest(change=bad), self.assertRaises(ValueError):
                ram_report.refresh_summary(full.replace(part, bad))
        self.assertEqual(ram_report.refresh_summary('V19.1019 R1.1.0 J0.0')['error'], 1019)
        self.assertEqual(ram_report.refresh_summary('V13.1013 R0.0.0 J0.0')['error'], 1013)

    def test_touch_delivery_counts_and_coordinates(self):
        summary = 'U10 F003f R28.1 A2.24.2 Q2.26.2 C0.465'
        seen = ram_report.touch_summary(summary)
        self.assertEqual(' '.join(ram_report.touch_fields(seen)), summary)
        self.assertEqual(seen['qt'], [2, 26, 2])
        self.assertEqual(ram_report.touch_summary(summary+' I31')['interrupts'], 31)
        for suffix in (' I-', ' I0', ' I01', ' I4294967296', ' I-1', ' I3 I2'):
            with self.assertRaises(ValueError):
                ram_report.touch_summary(summary+suffix)
        for field, bad in [('U10', 'U11'), ('F003f', 'F001f'), ('R28.1', 'R28.0'),
                           ('R28.1', 'R28.7'), ('R28', 'R0'), ('R28', 'R8193'),
                           ('A2.24.2', 'A2.24.1'), ('Q2.26.2', 'Q1.26.1'),
                           ('Q2.26.2', 'Q2.0.2'), ('C0', 'C2'), ('465', '23'), ('465', '854')]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                ram_report.touch_summary(summary.replace(field, bad))
        for stage, flags in [(0, 0), (2, 1), (3, 7), (4, 31), (8, 63)]:
            fields = f'U{stage} F{flags:04x} R0.0 A0.0.0 Q0.0.0 C0.0'
            self.assertEqual(ram_report.touch_summary(fields)['stage'], stage)
            with self.assertRaises(ValueError):
                ram_report.touch_summary(fields.replace('R0.', 'R1.'))

    def test_interrupts_alone_do_not_confirm_motion(self):
        idle = 'U8 F003f R0.0 A0.0.0 Q0.0.0 C0.0'
        for suffix, count in [(' I-', None), (' I0', 0), (' I7', 7)]:
            with self.subTest(interrupts=count):
                parsed = ram_report.touch_summary(idle+suffix)
                self.assertEqual(parsed['interrupts'], count)
                self.assertEqual(' '.join(ram_report.touch_fields(parsed)), idle+suffix)
                with self.assertRaises(ValueError):
                    ram_report.touch_summary(idle.replace('U8', 'U10')+suffix)
        # A tap alone is still insufficient, even with IRQs and a Qt release.
        tap = 'U9 F003f R2.1 A1.0.1 Q1.1.1 C0.0 I3'
        self.assertEqual(ram_report.touch_summary(tap)['stage'], 9)
        with self.assertRaises(ValueError):
            ram_report.touch_summary(tap.replace('U9', 'U10'))

    def test_xorg_requires_private_local_ipc_and_a_bounded_boot(self):
        for flags in ({}, dict(panel=True), dict(fastboot=True)):
            with self.assertRaises(ValueError):
                ram.provenance(True, xorg=True, **flags)
        args = dict(panel=True, fastboot=True, xorg=True)
        enabled, disabled = ram.options(**args)
        self.assertFalse(set(enabled) & set(disabled))
        text = ''.join(f'CONFIG_{k}=y\n' for k in enabled)
        text += ''.join(f'CONFIG_{k}={v}\n' for k, v in ram.values(True).items())
        ram.check_config(text, **args)
        with self.assertRaises(ValueError):
            ram.check_config(text, panel=True, fastboot=True)
        for key in ('NET', 'UNIX', 'INITRAMFS_COMPRESSION_GZIP', 'INITRAMFS_FORCE'):
            with self.assertRaises(ValueError):
                ram.check_config(text.replace(f'CONFIG_{key}=y', ''), **args)
        for key in ('INPUT', 'INET', 'PACKET', 'IPV6', 'NETDEVICES', 'WLAN', 'QRTR', 'QCOM_IPA',
                    'USB_F_ECM', 'BLOCK', 'MTD', 'SCSI', 'MODULES', 'WIRELESS', 'BT'):
            with self.subTest(option=key), self.assertRaises(ValueError):
                ram.check_config(text+f'CONFIG_{key}=y\n', **args)
        self.assertEqual(ram.provenance(True, **args)['xorg'], ram.gui.PROFILE)

    def test_xorg_requires_the_original_arm_files(self):
        gui = ram.gui
        self.assertNotIn(gui.MTEV, gui.names(False))
        self.assertNotIn(b'InputDevice', gui.configuration(False))
        self.assertEqual(gui.configuration(True), gui.CONFIG.read_bytes())
        self.assertEqual(gui.names(True)-gui.names(False), {gui.MTEV})
        self.assertEqual(gui.ORIGINALS['lib/libQtGui.so.4'][2], ram.cross.QTGUI_SHA)
        for path, digest in gui.xserver.ORIGINALS.items():
            self.assertEqual(gui.ORIGINALS[path][2], digest)
        with self.assertRaisesRegex(ValueError, 'wrong original'):
            gui.add(None, dict.fromkeys(gui.names(False), b'changed'))
        with self.assertRaisesRegex(ValueError, 'wrong Xorg archive'):
            gui.add(None, dict.fromkeys(gui.names(True), b'changed'))

    def test_retail_archive_requires_the_pinned_closure(self):
        data = {name: b'invalid' for name in pr13.ORIGINALS}
        with self.assertRaisesRegex(ValueError, 'wrong PR1.3 file'):
            pr13.check_originals(data)
        with self.assertRaisesRegex(ValueError, 'unexpected PR1.3'):
            ram_image.ramdisk(dict.fromkeys(ram_image.EXECUTABLES, b'elf'), data)
        with self.assertRaisesRegex(ValueError, 'ARM32 executable'):
            pr13.check_probe(bytes(4096))
        self.assertEqual(13, sum(name.startswith('lib/') for name in pr13.ORIGINALS))
        self.assertEqual(3, sum(name.startswith('usr/lib/gconv/') for name in pr13.ORIGINALS))
        self.assertFalse(any(k.startswith('bin/') for k in pr13.ORIGINALS))

    def test_panel_needs_pr13_and_isolates_scanout(self):
        with self.assertRaisesRegex(ValueError, 'requires PR1.3'):
            ram.provenance(panel=True)
        enabled, disabled = ram.options(True)
        self.assertFalse(set(enabled) & set(disabled))
        text = ''.join(f'CONFIG_{k}=y\n' for k in enabled)
        text += ''.join(f'CONFIG_{k}={v}\n' for k, v in ram.values(True).items())
        ram.check_config(text, panel=True)
        with self.assertRaises(ValueError):
            ram.check_config(text.replace('msm.separate_gpu_kms=1', ''), panel=True)
        with self.assertRaises(ValueError):
            ram.check_config(text)
        for key in ('DRM_MSM_DSI', 'DRM_MSM_DPU', 'SM_DISPCC_8550', 'DRM_DISPLAY_DSC_HELPER'):
            with self.subTest(missing=key), self.assertRaises(ValueError):
                ram.check_config(text.replace(f'CONFIG_{key}=y', ''), panel=True)
        for key in ('BLOCK', 'NET', 'MODULES', 'USB_F_MASS_STORAGE', 'DRM_MSM_GPU_SUDO',
                    'IOMMU_DEFAULT_PASSTHROUGH', 'IOMMU_DEFAULT_DMA_LAZY',
                    'DRM_MSM_DP', 'INPUT', 'DRM_CLIENT_LOG', 'DRM_FBDEV_EMULATION', 'FB', 'VT'):
            with self.subTest(option=key), self.assertRaises(ValueError):
                ram.check_config(text+f'CONFIG_{key}=y\n', panel=True)

    def test_cpio_does_not_accept_arbitrary_files(self):
        rows = {k: b'ELF' for k in ram_image.EXECUTABLES}
        blob = ram_image.ramdisk(rows)
        with self.assertRaises(ValueError):
            ram_image.check_archive(blob, '1234567890abcdef')
        with self.assertRaisesRegex(ValueError, 'unexpected initramfs'):
            ram_image.check_archive(blob.replace(b'armv7', b'shell'), '1234567890abcdef')


class Evidence(unittest.TestCase):
    def test_empty_zones_and_block_holes(self):
        zones = [' spanned 0', 'present 0', 'spanned 65537', 'present 2', 'start_pfn: 32768']
        memory = pair(1 << 27, 4096) + pair(3 << 27, 4096)
        self.assertEqual(survey.memory(zones, ['1', '3']), ram_report.geometry(memory))
        for bad in (['1', '1'], ['3', '1'], [], ['1', '3x']):
            self.assertIsNone(survey.memory(zones, bad))
        self.assertIsNone(survey.memory(zones*2, ['1', '3']))

    def test_ram_coalescing(self):
        reg = pair(4096, 4096) + pair(8192, 0) + pair(8192, 4096)
        self.assertEqual(ram_report.banks(reg), [(4096, 12288)])
        for bad in (b'', reg[1:], reg + reg, pair(3, 4096), pair(4096, 0),
                    pair(2**64-4096, 4096), pair(0, 2**42)):
            with self.assertRaises(ValueError):
                ram_report.geometry(bad)

    def test_framing_reservations_and_abi(self):
        memory = pair(0x80000000, 0x40000000)
        reg = b''.join(pair(0x80000000+4096*n, 4096) for n in range(34))
        known = SimpleNamespace(enabled=True, props={'reg': reg[:16], 'no-map': b''})
        nodes = {'/memory': SimpleNamespace(props={'reg': memory}),
                 '/reserved-memory': SimpleNamespace(children={'known': known})}
        tree = SimpleNamespace(node=nodes.__getitem__)
        tag = '0123456789abcdef'
        flags = '01'*34
        line = (f'ASTONC2 {tag} {ram.REV} 4096 0-7 0-2,5-6 1 1 0222210000010101 '
                f'{flags} {reg.hex()} {memory.hex()} - END')
        info = ram_report.report(line, tag, tree)
        self.assertTrue(info['passed'])
        self.assertEqual((info['panel_argument'], info['iris_default']), ('unknown', 'AA551'))
        self.assertNotIn(tag, str(info))
        name = 'Ace3 RAM 7.3.9 OK F34 N33 H0 DSI-unknown Iris-AA551 Link1 Mode1'
        ram_report.check_descriptor(name, info)
        data = json.loads(json.dumps(info | dict(matches=2, sha256=hashlib.sha256(line.encode()).hexdigest())))
        self.assertEqual(ram_report.receipt(data, name, tag, tree), info)
        for diff in [dict(matches=1), dict(no_map=[0]*34), dict(header=[[1, 1]]),
                     dict(added=0), dict(passed=False), dict(arm64_to_armv7=1),
                     dict(iris_default='other'), dict(sha256='0'*64)]:
            with self.assertRaises(ValueError):
                ram_report.receipt(data | diff, name, tag, tree)
        with self.assertRaises(ValueError):
            ram_report.receipt(data, name, tag[::-1], tree)
        with self.assertRaises(ValueError):
            ram_report.check_board_record(info, tree)
        retail = line.replace('ASTONC2', 'ASTONC3').replace(' END', ' P5 T123 X0 END')
        record = ram_report.report(retail, tag, tree)
        self.assertTrue(record['passed'])
        self.assertEqual(record['pr13'], dict(steps=5, elapsed_ms=123, error=0))
        capture = record | dict(matches=2, sha256=hashlib.sha256(retail.encode()).hexdigest())
        self.assertEqual(ram_report.receipt(capture, name+' P5 T123 X0', tag, tree), record)
        stopped = ram_report.report(retail.replace('P5 T123 X0', 'P3 T0 X11'), tag, tree)
        self.assertFalse(stopped['passed'])
        ram_report.check_descriptor(name.replace('OK', 'CHECK')+' P3 T0 X11', stopped)
        for suffix in ('', ' P4 T123 X0', ' P5 T125 X0', ' P5 T0 X0', ' P5 T89 X0', ' P5 T5001 X0'):
            with self.assertRaises(ValueError):
                ram_report.check_descriptor(name+suffix, record)
        for part in ('P1 T1 X1', 'P5 T100 X11', 'P3 T0 X0', 'P6 T0 X1', 'P5 T1O0 X0'):
            with self.assertRaises(ValueError):
                ram_report.report(retail.replace('P5 T123 X0', part), tag, tree)
        for word, changed in [('F34', 'F35'), ('N33', 'N32'), ('OK', 'CHECK'),
                              ('AA551', 'unknown'), ('Link1', 'Link0'), ('Mode1', 'Mode0')]:
            with self.assertRaises(ValueError):
                ram_report.check_descriptor(name.replace(word, changed), info)
        for src, dst in (('0-2,5-6', 'unknown'), ('1 1 ', '1 0 '), ('0-7', '0-6')):
            self.assertFalse(ram_report.report(line.replace(src, dst), tag, tree)['passed'])
        for bad in (line[:-1], line.replace(tag, tag[::-1]), line.replace('02222100', '02222200'),
                    line.replace('02222100', '02222101'), line.replace(flags, '0a'*34),
                    line.replace(memory.hex(), pair(0x80000000, 0x30000000).hex())):
            with self.assertRaises(ValueError):
                ram_report.report(bad, tag, tree)

    def test_descriptors_are_bounded(self):
        name = 'Ace3 RAM 7.3.9 OK F43 N19 H0 DSI-AA551 Iris-AA551 Link1 Mode1'
        self.assertTrue(ram_report.descriptor(name)['iris_aa551_link'])
        for bad in (None, name[:-1], name+' extra', name.replace('43', '97'),
                    name.replace('H0', 'H33'), name.replace('19', '49'),
                    name.replace('Mode1', 'Mode2'), name.replace('AA551', 'other')):
            with self.assertRaises(ValueError):
                ram_report.descriptor(bad)

    def test_panel_requires_exact_firmware_and_matching_pr13(self):
        reg = [pair(0x80000000+4096*n, 4096) for n in range(43)]
        memory = b''.join(pair(0x80000000+0x100000*n, 0x100000) for n in range(8))
        known = {i: SimpleNamespace(enabled=True, props={'reg': r, 'no-map': b''})
                 for i, r in enumerate(reg[:24])}
        nodes = {'/memory': SimpleNamespace(props={'reg': memory}),
                 '/reserved-memory': SimpleNamespace(children=known)}
        tree = SimpleNamespace(node=nodes.__getitem__)
        tag = '0123456789abcdef'
        name = 'Ace3 RAM 7.3.9 OK F43 N19 H0 DSI-AA551 Iris-AA551 Link1 Mode1 P5 T120 X0 D10 E0 K00ff'
        line = (f'ASTONC4 {tag} {ram.REV} 4096 0-7 0-2,5-6 1 1 022b130001010101 '
                f'{"01"*43} {b"".join(reg).hex()} {memory.hex()} - P5 T120 X0 D10 E0 K00ff END')
        record = ram_report.report(line, tag, tree)
        self.assertTrue(record['passed'])
        self.assertEqual(record['display'], dict(stage=10, error=0, flags=255))
        saved = record | dict(matches=2, sha256=hashlib.sha256(line.encode()).hexdigest())
        self.assertEqual(record, ram_report.receipt(saved, name, tag, tree))
        detail = ' B4000080000ffffff'
        newer = line.replace('ASTONC4', 'ASTONC5').replace(' END', detail+' END')
        checked = ram_report.report(newer, tag, tree)
        self.assertTrue(checked['passed'])
        self.assertEqual(checked['display']['detail'], 0x4000080000ffffff)
        captured = checked | dict(matches=2, sha256=hashlib.sha256(newer.encode()).hexdigest())
        self.assertEqual(checked, ram_report.receipt(captured, name+detail, tag, tree))
        product = usb_identity.PRODUCT
        status = f'ASTONC-STATUS {tag} {name}{detail}'
        wire = ('\n'+status+'\n'+newer+'\n').encode('ascii')
        frames = ram_report.Frames(tag, tree)
        self.assertIsNone(frames.feed(b'partial\n'+wire+wire[:17]))
        paired = frames.feed(wire[17:])
        self.assertEqual(ram_report.receipt(paired, product, tag, tree), checked)
        resynced = ram_report.Frames(tag, tree, resync=True)
        clipped = b'ASTONC-STATUS '+tag.encode()+b'ASTONC2 clipped\nstray\n'
        self.assertIsNone(resynced.feed(clipped+wire))
        self.assertEqual(ram_report.receipt(resynced.feed(wire), product, tag, tree), checked)
        resynced_first = ram_report.Frames(tag, tree, resync=True)
        wrong_wire = wire.replace(tag.encode(), b'fedcba9876543210')
        self.assertIsNone(resynced_first.feed(wire))
        with self.assertRaises(ValueError):
            resynced_first.feed(wrong_wire + wire)
        # The complete GUI readback is a separate gate from the CRTC.
        pix = ' G10 Yd2711b15f6fe1ed1'
        gui_line = newer.replace('ASTONC5', 'ASTONC6').replace(' END', pix+' END')
        status_gui = status+pix
        home = (' Z20.0.0 M59.58.61.0.57.51.56.52 F3559.5.3.2.178 '
                'Hb771d911353f311d.0000000000000000.0000000000000000.b771d911353f311d '
                'Q0.0.0.0.0 N0.0.0.0.0')
        swipe = (' Z20.0.1 M58.57.60.68.56.50.55.51 F2209.17.14.11.895 '
                 'Hb771d911353f311d.264e894bfde05d82.b771d911353f311d.b771d911353f311d '
                 'Q26.1.24.1.26 N3.35199.429423.7110953.5511424')
        replay = swipe.replace('Z20.0.1', 'Z20.0.2').replace('Q26.1.24.1.26', 'Q26.1.24.1.0')
        for mode, suffix in enumerate((home, swipe, replay)):
            version = 'ASTONC'+str(10+mode)
            full = gui_line.replace('ASTONC6', version).replace(' END', suffix+' END')
            saved = ram_report.frame(status_gui+suffix, full, tag, tree)
            self.assertEqual(saved['desktop']['swipe'], mode)
            gpu = full.replace(version, 'ASTONC'+str(13+mode))
            accelerated = ram_report.frame(status_gui+suffix, gpu, tag, tree)
            self.assertEqual(accelerated['renderer'], 'FD740')
            self.assertEqual(ram_report.receipt(accelerated | dict(matches=2), product, tag, tree),
                             ram_report.report(gpu, tag, tree))
            with self.assertRaises(ValueError):
                ram_report.receipt(saved | dict(matches=2, renderer='FD740'), product, tag, tree)
            self.assertTrue(saved['passed'])
            self.assertEqual(ram_report.receipt(saved | dict(matches=2), product, tag, tree),
                             ram_report.report(full, tag, tree))
            for bad in (full.replace(version, 'ASTONC'+str(10+(mode+1)%3)), full.replace('Z20.', 'Z10.'), gui_line):
                with self.assertRaises(ValueError):
                    ram_report.frame(status_gui+suffix, bad, tag, tree)
        motion = ' V20.0 R425.425.0 J33920.102'
        movie = gui_line.replace('ASTONC6', 'ASTONC9').replace(' END', motion+' END')
        moving = ram_report.frame(status_gui+motion, movie, tag, tree)
        self.assertTrue(moving['passed'])
        self.assertEqual(ram_report.receipt(moving | dict(matches=2), product, tag, tree),
                         ram_report.report(movie, tag, tree))
        for left, right in [(status_gui, movie), (status_gui+motion, gui_line),
                            (status_gui+motion, movie.replace('.102', '.103'))]:
            with self.assertRaises(ValueError):
                ram_report.frame(left, right, tag, tree)
        stalled = ' V18.1018 R1.1.0 J0.0'
        stopped = ram_report.frame(status_gui.replace(' OK ', ' CHECK ')+stalled,
                                   movie.replace(motion, stalled), tag, tree)
        self.assertFalse(stopped['passed'])
        first = ram_report.frame(status_gui, gui_line, tag, tree)
        self.assertTrue(first['passed'])
        self.assertEqual(first['xorg']['stage'], 10)
        self.assertEqual(ram_report.receipt(first | dict(matches=2), product, tag, tree),
                         ram_report.report(gui_line, tag, tree))
        for bad in ('', pix[:-1], pix.replace('G10', 'G9'), ' G10 Yf5e6dde3e85f0925',
                    ' G10 Y0000000000000000', ' G9 Y0000000000000000'):
            with self.assertRaises(ValueError):
                ram_report.report(gui_line.replace(pix, bad), tag, tree)
        with self.assertRaises(ValueError):
            ram_report.frame(status, gui_line, tag, tree)
        with self.assertRaises(ValueError):
            ram_report.frame(status_gui, newer, tag, tree)
        inputs = ' U10 F003f R28.1 A2.24.2 Q2.26.2 C0.465'
        touch_line = gui_line.replace('ASTONC6', 'ASTONC7').replace(' END', inputs+' END')
        pair_touch = ram_report.frame(status_gui+inputs, touch_line, tag, tree)
        self.assertEqual(ram_report.receipt(pair_touch | dict(matches=2), product, tag, tree),
                         ram_report.report(touch_line, tag, tree))
        with self.assertRaises(ValueError):
            ram_report.frame(status_gui, touch_line, tag, tree)
        with self.assertRaises(ValueError):
            ram_report.frame(status_gui+inputs, gui_line, tag, tree)
        with self.assertRaises(ValueError):
            ram_report.frame(status_gui+inputs, touch_line.replace('C0.', 'C1.'), tag, tree)
        with_irq = touch_line.replace('ASTONC7', 'ASTONC8').replace(' END', ' I30 END')
        status_irq = status_gui+inputs+' I30'
        checked_irq = ram_report.frame(status_irq, with_irq, tag, tree)
        received = ram_report.receipt(checked_irq | dict(matches=2), product, tag, tree)
        self.assertEqual(received['touch']['interrupts'], 30)
        # A complete but different second pair must not validate the first one.
        wire_irq = (status_irq+'\n'+with_irq+'\n').encode('ascii')
        stream = ram_report.Frames(tag, tree)
        self.assertIsNone(stream.feed(wire_irq))
        with self.assertRaisesRegex(ValueError, 'conflicting USB reports'):
            stream.feed(wire_irq.replace(b' I30', b' I31'))
        with self.assertRaises(ValueError):
            ram_report.frame(status_irq, with_irq.replace(' I30', ' I31'), tag, tree)
        with self.assertRaises(ValueError):
            ram_report.frame(status_gui+inputs, with_irq, tag, tree)
        idle = ' U8 F003f R0.0 A0.0.0 Q0.0.0 C0.0'
        failure = ram_report.frame(status_gui.replace(' OK ', ' CHECK ')+idle,
                                   touch_line.replace(inputs, idle), tag, tree)
        self.assertFalse(failure['passed'])
        with self.assertRaises(ValueError):
            ram_report.frame(status_gui+idle, touch_line.replace(inputs, idle), tag, tree)
        stopped_gui = gui_line.split(' D10')[0]+' D0 E1000 K0000 B0000000000000000 G9 Y0000000000000000 END'
        self.assertFalse(ram_report.report(stopped_gui, tag, tree)['passed'])
        for invalid in (captured, paired | dict(summary=name), paired | dict(sha256=captured['sha256'])):
            with self.assertRaises(ValueError):
                ram_report.receipt(invalid, product, tag, tree)
        for wrong in (wire.replace(tag.encode(), tag[::-1].encode(), 1),
                      wire.replace(b'T120', b'T121', 1), wire.replace(b'T120', b'T121'),
                      wire.replace(b'ASTONC-STATUS', b'missing'), b'a'*6146):
            with self.assertRaises(ValueError):
                ram_report.Frames(tag, tree).feed(wire+wrong)
        with self.assertRaises(ValueError):
            ram_report.receipt(captured, name, tag, tree)
        for bad in ('', detail[:-1], detail+'0', ' Bfffffffffffffffz'):
            with self.assertRaises(ValueError):
                ram_report.report(newer.replace(detail, bad), tag, tree)
        self.assertFalse(ram_report.report(newer.replace(detail, ' B0000000000000201'), tag, tree)['passed'])
        for bit in range(8):
            with self.subTest(binding=bit):
                missing = newer.replace('K00ff', f'K{0xff ^ (1 << bit):04x}')
                self.assertFalse(ram_report.report(missing, tag, tree)['passed'])
        fault = newer.replace(detail, ' B4000880000ffffff')
        self.assertFalse(ram_report.report(fault, tag, tree)['passed'])
        stopped = newer.replace(detail, ' B0000000000000001')
        self.assertFalse(ram_report.report(stopped, tag, tree)['passed'])
        with self.assertRaises(ValueError):
            ram_report.receipt(saved, name.replace('K00ff', 'K00fe'), tag, tree)
        with self.assertRaises(ValueError):
            ram_report.check_descriptor(name.split(' D10')[0], record)
        for src, dst in [('ASTONC4', 'ASTONC3'), ('D10', 'D9'), ('D10', 'D11'),
                         ('K00ff', 'KFFFF'), ('K00ff', 'Kfff'), ('E0', 'E11'),
                         ('P5 T120 X0', 'P3 T0 X11'), ('022b130001', '022b130002')]:
            with self.subTest(change=src), self.assertRaises(ValueError):
                ram_report.report(line.replace(src, dst), tag, tree)
        for suffix in ('P3 T0 X11 D0 E1000 K0000', 'P5 T120 X0 D3 E22 K001f',
                       'P5 T120 X0 D10 E0 K04ff', 'P5 T120 X0 D10 E0 K007f'):
            got = ram_report.report(line.split(' P5')[0]+' '+suffix+' END', tag, tree)
            self.assertFalse(got['passed'])
            ram_report.check_descriptor(name.split(' P5')[0].replace('OK', 'CHECK')+' '+suffix, got)

    def test_mac_acm_before_and_after_configuration(self):
        tag = '0123456789abcdef'
        name = 'Ace3 RAM 7.3.9 OK F43 N19 H0 DSI-AA551 Iris-AA551 Link1 Mode1'
        path = '/dev/cu.usbmodemDemo'
        device = {'USB Serial Number': tag, 'USB Product Name': name,
                  'locationID': 9, 'idVendor': 0x1d6b, 'idProduct': 0x0104}
        child = {'IOObjectClass': 'IOUSBHostInterface', 'bInterfaceNumber': 1,
                 'IORegistryEntryChildren': [{'IOCalloutDevice': path}]}
        ready = device | {'kUSBProductString': name, 'USB Product Name': name[:31],
                          'IORegistryEntryChildren': [child]}
        other = ready | {'USB Serial Number': tag[::-1]}
        self.assertEqual(ram_report.mac_acm([other], tag, 9), (None, None))
        self.assertEqual(ram_report.mac_acm([device], tag, 9), (name, None))
        self.assertEqual(ram_report.mac_acm([other, ready], tag, 9), (name, path))
        serial = 'ha3'+tag
        fixed = ready | {'USB Serial Number': serial, 'USB Product Name': usb_identity.PRODUCT,
                         'kUSBProductString': usb_identity.PRODUCT}
        self.assertEqual(ram_report.mac_acm([fixed], serial, 9), (usb_identity.PRODUCT, path))
        self.assertEqual(ram_report.mac_acm([fixed], tag, 9), (None, None))
        for bad in ([fixed, fixed], [fixed | {'USB Product Name': name}],
                    [fixed | {'kUSBProductString': name}], [fixed | {'locationID': 7}]):
            with self.assertRaises(ValueError):
                ram_report.mac_acm(bad, serial, 9)
        for nodes in ([ready, ready], [ready | {'locationID': 3}], [ready | {'idVendor': 1}],
                      [device | {'USB Product Name': name[:31]}],
                      [ready | {'IORegistryEntryChildren': [child, child]}],
                      [ready | {'IORegistryEntryChildren': [{'IOCalloutDevice': path}]}],
                      [ready | {'IORegistryEntryChildren': [child | {'bInterfaceNumber': 3}]}],
                      [ready | {'IORegistryEntryChildren': [child | {'IORegistryEntryChildren':
                                [{'IOCalloutDevice': '/dev/other'}]}]}]):
            with self.assertRaises(ValueError):
                ram_report.mac_acm(nodes, tag, 9)

    def test_power_limits(self):
        good = dict(status=2, health=2, level=50, temperature=255)
        ram_report.power(good)
        for change in [dict(level=49), dict(level=101), dict(status=3), dict(health=3),
                       dict(temperature=100), dict(temperature=395), dict(temperature='252')]:
            with self.assertRaises(ValueError):
                ram_report.power(good | change)

    def test_session_identity(self):
        ram_report.session_identity({'mode': 'android', 'same_usb': True})
        ram_report.session_identity({'mode': 'bootloader', 'same_usb': True})
        for bad in ({}, {'mode': 'android', 'same_usb': False},
                    {'mode': 'android', 'same_usb': 1}, {'mode': 'other', 'same_usb': True}, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ram_report.session_identity(bad)

    def test_stock_geometry_and_build(self):
        memory = pair(0x80000000, 4096)
        tree = SimpleNamespace(node=lambda _: SimpleNamespace(props={'reg': memory}))
        profiles = (
            ('16', 'PJE110_16.0.5.1301(CN01)', '_a', '5'),
            ('17', 'PJE110_17.0.1.200(CN01)', '_b', '8'),
        )
        for android, build, slot, dtbo in profiles:
            fields = dict(android=android, project='23801', build=build,
                          kernel='5.15.197', slot=slot, flash_locked='0', vbmeta_state='unlocked',
                          dtb_index='1', dtbo_indices=dtbo, page_bytes='4096', online_cpus='0-7',
                          aarch32_el0='0-2,5-6', arm32_linker_help='verified', arm64_linker_help='verified',
                          physical_size='1264x2780', dsi_driver='msm-dsi-display', iris_driver='pxlw-iris',
                          iris_support='71', memory=dict(start_pfn=524288, blocks=[16], present=1, spanned=1),
                          touch_axes=dict(POSITION_X=[0, 20224], POSITION_Y=[0, 44480], SLOT=[0, 9]),
                          kernel_options=dict(COMPAT='y', COMPAT_BINFMT_ELF='y', KUSER_HELPERS='y',
                                              SYSVIPC='n', DEVTMPFS='n', RD_XZ='n'),
                          battery_percent='55')
            ram_report.stock(fields, tree)
            for key in fields:
                with self.subTest(build=build, key=key), self.assertRaises(ValueError):
                    ram_report.stock(fields | {key: None}, tree)
            for low in ('49', '101', 'a', '055'):
                with self.subTest(build=build, battery=low), self.assertRaises(ValueError):
                    ram_report.stock(fields | dict(battery_percent=low), tree)
            for change in ({'android': '18'}, {'slot': '_b' if slot == '_a' else '_a'},
                           {'dtbo_indices': '9'}, {'build': 'PJE110_17.0.1.201(CN01)'}):
                with self.subTest(build=build, change=change), self.assertRaises(ValueError):
                    ram_report.stock(fields | change, tree)

    def test_both_slots(self):
        data = {'product': 'kalama', 'is-userspace': 'no', 'unlocked': 'yes',
                'snapshot-update-status': 'none', 'battery-soc-ok': 'yes',
                'slot-count': '2', 'current-slot': 'a', 'max-download-size': '805306368',
                'battery-voltage': '8120'}
        sizes = dict(boot='C000000', init_boot='800000', vendor_boot='C000000',
                     dtbo='1800000', recovery='6400000', vbmeta='10000')
        for slot in ('a', 'b'):
            data.update({'slot-successful:'+slot: 'yes' if slot == 'a' else 'no',
                         'slot-unbootable:'+slot: 'no', 'slot-retry-count:'+slot: '7'})
            for key, value in sizes.items():
                data[f'partition-size:{key}_{slot}'] = '0x'+value
        ram_report.bootloader(data, 1024)
        slots = {k: v for k, v in data.items() if k == 'current-slot' or k.startswith('slot-')}
        before = ram_report.boot_observation(dict(values=data, confirmed_ab=slots), 1024)
        loader = dict(values=data, confirmed_ab=slots)
        ram_report.boot_observation(loader, 1024, stock={'slot': '_a'})
        with self.assertRaisesRegex(ValueError, 'slots differ'):
            ram_report.boot_observation(loader, 1024, stock={'slot': '_b'})
        after = dict(values=data | {'battery-voltage': '8200'}, confirmed_ab=slots)
        ram_report.boot_observation(after, 1024, before=before)
        for invalid in (after | dict(confirmed_ab={}),
                        after | dict(values=data | {'is-userspace': 'yes'}),
                        after | dict(values=data | {'current-slot': 'b'}),
                        after | dict(values=data | {'slot-retry-count:b': '6'}),
                        after | dict(values=data | {'battery-soc-ok': 'no'})):
            with self.assertRaises(ValueError):
                ram_report.boot_observation(invalid, 1024, before=before)
        for k in data:
            with self.subTest(field=k), self.assertRaises(ValueError):
                ram_report.bootloader(data | {k: None}, 1024)
        for bad in (0, ram_image.LIMIT+1):
            with self.assertRaises(ValueError):
                ram_report.bootloader(data, bad)

    def test_android17_slot_b_bootloader(self):
        data = {'product': 'kalama', 'is-userspace': 'no', 'unlocked': 'yes',
                'snapshot-update-status': 'none', 'battery-soc-ok': 'yes',
                'slot-count': '2', 'current-slot': 'b', 'max-download-size': '805306368',
                'battery-voltage': '8478',
                'slot-successful:a': 'yes', 'slot-successful:b': 'yes',
                'slot-unbootable:a': 'yes', 'slot-unbootable:b': 'no',
                'slot-retry-count:a': '7', 'slot-retry-count:b': '6'}
        sizes = dict(boot='C000000', init_boot='800000', vendor_boot='C000000',
                     dtbo='1800000', recovery='6400000', vbmeta='10000')
        for slot in ('a', 'b'):
            for key, value in sizes.items():
                data[f'partition-size:{key}_{slot}'] = '0x'+value
        ram_report.bootloader(data, 1024)
        ram_report.bootloader(data | {'slot-retry-count:b': '7'}, 1024)
        slots = {k: v for k, v in data.items() if k == 'current-slot' or k.startswith('slot-')}
        before = ram_report.boot_observation(dict(values=data, confirmed_ab=slots), 1024)
        loader = dict(values=data, confirmed_ab=slots)
        ram_report.boot_observation(loader, 1024, stock={'slot': '_b'})
        with self.assertRaisesRegex(ValueError, 'slots differ'):
            ram_report.boot_observation(loader, 1024, stock={'slot': '_a'})
        after = dict(values=data | {'battery-voltage': '8380'}, confirmed_ab=slots)
        ram_report.boot_observation(after, 1024, before=before)
        for change in ({'current-slot': 'a'}, {'product': 'ossi'}, {'is-userspace': 'yes'},
                       {'unlocked': 'no'}, {'max-download-size': '268435456'},
                       {'slot-successful:a': 'no'}, {'slot-unbootable:a': 'no'},
                       {'slot-unbootable:b': 'yes'}, {'slot-retry-count:a': '6'},
                       {'slot-retry-count:b': '5'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                ram_report.bootloader(data | change, 1024)
        with self.assertRaises(ValueError):
            ram_report.boot_observation(dict(values=data | {'slot-retry-count:b': '7'},
                                             confirmed_ab=slots | {'slot-retry-count:b': '7'}),
                                        1024, before=before)
        for key in data:
            with self.subTest(field=key), self.assertRaises(ValueError):
                ram_report.bootloader(data | {key: None}, 1024)
        for bad in (0, ram_image.LIMIT+1):
            with self.assertRaises(ValueError):
                ram_report.bootloader(data, bad)
