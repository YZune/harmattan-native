"""Synthetic checks. No kernel inputs, Android tools or USB connections required."""
import contextlib
import hashlib
import io
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

PORT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT))
sys.path.insert(0, str(PORT.parent/'fajita/tests'))

import board_fixture
import check
from tools.host import fdt
import reference
import survey


def cells(*values):
    return struct.pack('>'+str(len(values))+'I', *values)


def fixture():
    def device(name, compatible, **props):
        return name, dict(props=[('compatible', compatible+'\0'), *props.items()])

    touch = device('touch@0', 'synaptics,tcm-spi-hbp', **{
        'reg': cells(0), 'spi-max-frequency': cells(19000000),
        'touchpanel,panel-coords': cells(20224, 44480),
        'interrupt-parent': cells(7), 'interrupts': cells(25, 0x2008),
        'synaptics,irq-gpio': cells(7, 25, 0x2008), 'synaptics,reset-gpio': cells(7, 24, 0),
    })
    panel = device('panel@0', 'panel,aa551-p-3-a0004-dsc', **{'reset-gpios': cells(7, 133, 1)})
    props = [('model', 'OnePlus Ace 3\0'), ('compatible', 'oneplus,aston\0qcom,sm8550\0'),
             ('qcom,msm-id', cells(519, 0x20000, 519, 0x10000, 536, 0x20000, 536, 0x10000)),
             ('qcom,board-id', cells(0x10008, 0))]
    devices = [
        ('memory', dict(props=[('device_type', 'memory\0'), ('reg', cells(0, 0, 0, 4096))])),
        ('reserved-memory', dict(children=[
            ('rmtfs-region@800', dict(props=[('reg', cells(0, 2048, 0, 512)), ('no-map', b'')]))])),
        device('pins', 'qcom,sm8550-tlmm', phandle=cells(7)),
        ('spi@a90000', dict(children=[touch])),
        ('dsi@ae94000', dict(children=[panel])),
        device('gpu', 'qcom,adreno-43050a01'),
        device('phy', 'qcom,sm8550-snps-eusb2-phy'),
        device('repeater', 'qcom,pm8550b-eusb2-repeater'),
        device('usb', 'qcom,sm8550-dwc3', dr_mode='peripheral\0', **{'maximum-speed': 'high-speed\0'}),
        ('ufshc@0', dict(props=[('status', 'disabled\0')])),
        ('remoteproc@0', dict(props=[('status', 'disabled\0')])),
    ]
    return fdt.parse(board_fixture.build_fdt(props, devices))


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.tree = fixture()
        self.enterContext(patch.dict(reference.LAYOUTS, synthetic=reference.layout(self.tree)))

    def test_effective_board(self):
        reference.check_tree(self.tree, 'synthetic')
        with self.assertRaisesRegex(ValueError, 'memory'):
            reference.check_tree(self.tree, reference.BASE)

    def test_layout_covers_reservations_and_addresses(self):
        for path, prop, value in (
            ('/memory', 'reg', cells(0, 4096, 0, 4096)),
            ('/reserved-memory/rmtfs-region@800', 'reg', cells(0, 2048, 0, 511)),
            ('/reserved-memory/rmtfs-region@800', 'no-map', None),
        ):
            with self.subTest(prop=prop), self.assertRaisesRegex(ValueError, 'memory'):
                tree = fixture()
                props = tree.node(path).props
                if value is None:
                    del props[prop]
                else:
                    props[prop] = value
                reference.check_tree(tree, 'synthetic')

    def test_refuse_changed_wiring_or_active_devices(self):
        for path, prop, value in (
            ('/', 'compatible', b'oneplus,fajita\0'),
            ('/', 'qcom,msm-id', cells(519, 0x10000)),
            ('/dsi@ae94000/panel@0', 'reset-gpios', cells(8, 133, 1)),
            ('/spi@a90000', 'status', b'disabled\0'),
            ('/spi@a90000/touch@0', 'interrupt-parent', cells(99)),
            ('/spi@a90000/touch@0', 'touchpanel,panel-coords', cells(12640, 27800)),
            ('/usb', 'dr_mode', b'host\0'),
            ('/usb', 'usb-role-switch', b''),
            ('/ufshc@0', 'status', b'okay\0'),
            ('/remoteproc@0', 'status', b'okay\0'),
            ('/reserved-memory/rmtfs-region@800', 'compatible', b'qcom,rmtfs-mem\0'),
        ):
            with self.subTest(path=path, prop=prop), self.assertRaises(ValueError):
                tree = fixture()
                tree.node(path).props[prop] = value
                reference.check_tree(tree, 'synthetic')

    def test_config_checks_resolved_values(self):
        config = ''.join(f'CONFIG_{key}=y\n' for key in check.ENABLE)
        check.check_config(config)
        for edit in ('CONFIG_DRM_MSM=m', 'CONFIG_COMPAT=n', 'CONFIG_COMPAT_BINFMT_ELF=n', 'CONFIG_QCOM_IPA=m',
                     'CONFIG_USB_CONFIGFS_RNDIS=y', 'CONFIG_SCSI_UFSHCD=y'):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                check.check_config(config+edit+'\n')

    def test_reference_inputs_checked_before_compiling(self):
        pins = {'test.dts': hashlib.sha256(b'original').hexdigest()}
        with tempfile.TemporaryDirectory() as directory, patch.object(reference, 'SOURCES', pins):
            root = Path(directory)
            (root/'test.dts').write_bytes(b'original')
            self.assertEqual(reference.read_sources(root), {'test.dts': 'original'})
            (root/'test.dts').write_bytes(b'modified')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                reference.read_sources(root)

    def test_bridge_state_creation_and_dsc_packet_assumption(self):
        source = ('.atomic_reset = drm_atomic_helper_bridge_reset,\n'
                  'ctx->dsi->dsc_slice_per_pkt = 1;\nctx->dsc.slice_count = 2;\n')
        expected = ('.atomic_create_state = drm_atomic_helper_bridge_create_state,\n'
                    'ctx->dsc.slice_count = 2;\n')
        self.assertEqual(reference.panel_source(source), expected)
        for bad in (source+'flags |= MIPI_DSI_MODE_DSC_ALL_SLICES_IN_PKT;',
                    source+expected, source+source, source.split('\n', 1)[1]):
            with self.assertRaises(ValueError):
                reference.panel_source(bad)


HEADER = 'List of devices attached\n'
PHONE = 'private-id device product:PJE110 model:PJE110 device:OP5CF9L1 transport_id:11\n'


def reply(**values):
    return ''.join(f'{key}={values.get(key, "")}\n'
                   for key in [*survey.FIELDS, *survey.LINKERS, *survey.REPORTS])


class SurveyTests(unittest.TestCase):
    def test_default_is_offline(self):
        with patch.object(survey, 'adb') as adb, contextlib.redirect_stdout(io.StringIO()):
            survey.main([])
        adb.assert_not_called()

    def test_wrong_or_unavailable_target_stops_before_shell(self):
        for rows in ('', PHONE*2, PHONE.replace(' device ', ' unauthorized '),
                     PHONE.replace('PJE110', 'CPH2609'), PHONE.replace('OP5CF9L1', 'fajita'),
                     PHONE.rstrip()+' model:another-device\n'):
            with self.subTest(rows=rows), patch.object(survey, 'adb', return_value=HEADER+rows) as adb:
                with self.assertRaises(ValueError) as error:
                    survey.main(['--read-android'])
                self.assertNotIn('private-id', str(error.exception))
                adb.assert_called_once_with('devices', '-l')

    def test_usb_only_and_sanitized(self):
        values = reply(android='16', slot='_a', kernel='5.15.180', build='private-build',
                       battery_percent='101', aarch32_el0='0-2,4', android_abi32='')
        output = io.StringIO()
        with patch.object(survey, 'adb', side_effect=[HEADER+PHONE, values]) as adb:
            with contextlib.redirect_stdout(output):
                survey.main(['--read-android'])
        self.assertEqual(adb.call_args.args, ('-d', 'shell', '-T', survey.query()))
        self.assertNotIn('private', output.getvalue())
        self.assertIn('"battery_percent": null', output.getvalue())
        self.assertIn('"android_abi32": null', output.getvalue())
        self.assertIn('"aarch32_el0": "0-2,4"', output.getvalue())

    def test_shell_identity_guard_precedes_optional_fields(self):
        # Local stub. An identity failure must stop even before another read.
        script = 'getprop() { echo wrong; }\n'+survey.query()
        result = subprocess.run(['/bin/sh', '-c', script], capture_output=True)
        self.assertEqual((result.returncode, result.stdout), (1, b''))

    def test_project_and_battery_fallbacks(self):
        data = reply(boot_project='12345', battery='  level: 54|  scale: 200|')
        result = survey.summary(data)
        self.assertEqual((result['project'], result['battery_percent']), ('12345', '27'))
        with self.assertRaisesRegex(ValueError, 'conflicting'):
            survey.summary(reply(boot_project='12345', project='12346'))
        for text in ('', 'level: 12|', 'level: 12|scale: 0|', 'level: 123|scale: 100|',
                     'level: 12|level: 15|scale: 100|'):
            with self.subTest(battery=text):
                self.assertIsNone(survey.summary(reply(battery=text))['battery_percent'])
        self.assertEqual(survey.summary(reply(battery_percent='0', battery='level: 45|scale: 100|'))['battery_percent'], '0')

    def test_touch_axes_require_a_single_direct_device(self):
        both = 'device|POSITION_X 0 199|POSITION_Y 0 399|direct|'
        valid = 'device|POSITION_X -1 32|POSITION_Y 0 71|'+both
        self.assertEqual(survey.summary(reply(touch=valid))['touch_axes'],
                         {'POSITION_X': [0, 199], 'POSITION_Y': [0, 399]})
        for text in (both+both, 'device|POSITION_X 0 12|device|POSITION_Y 0 33|direct|',
                     'device|POSITION_X 30 10|POSITION_Y 0 10|direct|', 'direct|'):
            with self.subTest(touch=text):
                self.assertIsNone(survey.summary(reply(touch=text))['touch_axes'])

    def test_native_abi_list_and_menu_strings_do_not_prove_execution(self):
        data = reply(android_abi32='armeabi-v7a', arm32_linker_help='7f454c46020101'+'00'*9+'0300b700',
                     arm64_linker_help='Usage: --list', kernel_options='CONFIG_PRIVATE=y|bad data|')
        result = survey.summary(data)
        self.assertIsNone(result['arm32_linker_help'])
        self.assertIsNone(result['arm64_linker_help'])
        self.assertEqual(result['kernel_options'], {})

    def test_kernel_option_unknown_is_distinct_from_disabled(self):
        options = 'CONFIG_COMPAT=y|# CONFIG_DEVTMPFS is not set|CONFIG_SYSVIPC is not set|# CONFIG_RD_XZ=y|'
        result = survey.summary(reply(kernel_options=options))
        self.assertEqual(result['kernel_options'], {'COMPAT': 'y', 'DEVTMPFS': 'n'})
        with self.assertRaisesRegex(ValueError, 'duplicate kernel option'):
            survey.summary(reply(kernel_options=options+'# CONFIG_COMPAT is not set|'))

    def test_fixed_shell_with_synthetic_android_commands(self):
        commands = """
getprop() {
    case "$1" in
        ro.product.manufacturer) echo OnePlus ;;
        ro.product.model) echo PJE110 ;;
        ro.product.device) echo OP5CF9L1 ;;
        ro.board.platform) echo kalama ;;
        sys.boot_completed) echo 1 ;;
        ro.boot.slot_suffix) echo _b ;;
        ro.boot.prjname) echo 12345 ;;
    esac
}
cat() { return 1; }
getconf() { echo 4096; }
uname() { echo 5.15.180-private-tag; }
grep() {
    if [ "$2" = /proc/meminfo ]; then echo 'MemTotal: 11223344 kB'; else command grep "$@"; fi
}
dumpsys() { printf '  scale: 100\\n  level: 67\\n'; }
wm() { printf 'Physical size: 1000x2000\\nOverride size: 900x1800\\n'; }
getevent() {
    [ "$1" = -pl ] || return 1
    echo 'add device 2: /dev/input/private'
    echo '  ABS_MT_POSITION_X     : value 84, min 0, max 255, fuzz 0'
    echo '  ABS_MT_POSITION_Y     : value 12, min 1, max 511, fuzz 0'
    echo '  INPUT_PROP_DIRECT'
}
zcat() { printf 'CONFIG_COMPAT=y\\n# CONFIG_SYSVIPC is not set\\n'; }
od() { echo '7f454c46 01010100 00000000 00000000 03002800'; }
mock_linker() { [ "$1" = --help ] && echo 'Usage: linker [--list] PROGRAM for dynamic executables'; }
mock_linker64() { mock_linker "$@"; return 1; }
"""
        script = survey.query().replace('/system/bin/linker', 'mock_linker')
        raw = subprocess.check_output(['/bin/sh', '-c', commands+script], text=True)
        self.assertNotIn('/dev/input/private', raw)
        self.assertNotIn('value 84', raw)
        result = survey.summary(raw)
        self.assertEqual(result['arm32_linker_help'], 'verified')
        self.assertIsNone(result['arm64_linker_help'])
        self.assertEqual(result['kernel_options'], {'COMPAT': 'y', 'SYSVIPC': 'n'})
        self.assertEqual(result['touch_axes'], {'POSITION_X': [0, 255], 'POSITION_Y': [1, 511]})
        self.assertEqual(result['project'], '12345')
        self.assertEqual(result['physical_size'], '1000x2000')
        self.assertEqual(result['override_size'], '900x1800')
        self.assertEqual(result['battery_percent'], '67')
        self.assertEqual(result['kernel'], '5.15.180')
        self.assertEqual(result['slot'], '_b')
        self.assertEqual(result['page_bytes'], '4096')
        self.assertEqual(result['memory_kib'], '11223344')
        self.assertIsNone(result['aarch32_el0'])

    def test_partial_or_injected_reply(self):
        for data in ('', reply()+'extra=1\n', reply().replace('slot=', 'build=')):
            with self.assertRaises(ValueError):
                survey.summary(data)

    def test_adb_failure_keeps_raw_output_private(self):
        failure = subprocess.CalledProcessError(1, ['adb', 'private-id'], output='private-id')
        with patch.object(subprocess, 'run', side_effect=failure):
            with self.assertRaises(ValueError) as error:
                survey.main(['--read-android'])
        self.assertNotIn('private-id', str(error.exception))

    def test_adb_timeout_is_forwarded(self):
        result = SimpleNamespace(stdout='List of devices attached\n')
        with patch.object(subprocess, 'run', return_value=result) as run:
            self.assertEqual(survey.adb('devices', '-l', timeout=2), result.stdout)
        self.assertEqual(run.call_args.kwargs['timeout'], 2)
