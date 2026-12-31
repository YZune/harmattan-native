"""Host resource planning requires neither media nor a phone."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared import host_resources as resources


class HostResources(unittest.TestCase):
    def setUp(self):
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        # Simulated free space must see only reservations on the test volume.
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(resources.host_work, 'REGISTRY', root/'.harmattan-tmp'))
        self.enterContext(patch('shutil.disk_usage')).return_value.free = 32 << 30

    def test_cache_space_on_one_volume_is_counted_once_with_output(self):
        with tempfile.TemporaryDirectory() as temp, patch('shutil.disk_usage') as disk:
            folder = Path(temp)
            disk.return_value.free = (resources.RESERVE+10) << 30
            resources.check_space(folder/'out', 10)
            with self.assertRaisesRegex(ValueError, 'output and cache'):
                resources.check_space(folder/'out', 10, folder/'cache', 2)
            disk.return_value.free = (resources.RESERVE+12) << 30
            resources.check_space(folder/'out', 10, folder/'cache', 2)
            self.assertFalse(list(folder.iterdir()))

    def test_kernel_and_mesa_commands_use_resource_budget_by_default(self):
        import build_linux739
        import freedreno
        with tempfile.TemporaryDirectory() as temp, patch.object(resources, 'detect', return_value=resources.Host(2, 4 << 30)):
            out = Path(temp)/'new'
            argv = ['test', '--inputs', temp, '--llvm', temp, '--out', str(out)]
            with patch.object(sys, 'argv', argv + ['--make', 'make']), patch.object(build_linux739, 'build') as build:
                build_linux739.main()
                self.assertEqual(build.call_args.args[0].jobs, 1)
            with patch.object(sys, 'argv', argv[:-1]+[str(Path(temp)/'mesa')]), patch.object(freedreno, 'prepare'), \
                    patch.object(freedreno.host_work, 'checked') as run, patch.dict(freedreno.mesa.DRIVERS, {}, clear=True), \
                    patch.dict(freedreno.mesa.HEADERS, {}, clear=True):
                freedreno.main()
                ninja, = [call.args[0] for call in run.call_args_list if call.args[0][0] == 'ninja']
                self.assertEqual(ninja[ninja.index('-j')+1], '1')

    def test_standalone_builds_stop_before_launch_on_a_full_disk(self):
        import build_linux739
        import freedreno
        import rootfs
        with tempfile.TemporaryDirectory() as temp, patch('shutil.disk_usage') as disk:
            disk.return_value.free = 256 << 20
            out = Path(temp)/'new'
            shared = ['--inputs', temp, '--llvm', temp]
            for module, extra, task in ((build_linux739, shared + ['--make', 'make'], 'build'),
                                        (freedreno, shared, 'prepare'),
                                        (rootfs, ['--firmware', 'guest', '--lzo-library', 'lib'], 'restore')):
                with self.subTest(script=module.__name__), patch.object(module, task) as worker, \
                        patch.object(sys, 'argv', ['test', '--out', str(out), *extra]):
                    with self.assertRaisesRegex(ValueError, 'low space'):
                        module.main()
                    worker.assert_not_called()
                    self.assertFalse(out.exists())

    def test_budget_limits_workers_even_on_many_core_hosts(self):
        for cpus, gib, expected in ((32, 4, 1), (12, 8, 3), (2, 16, 2), (32, 64, 8), (8, 0, 1)):
            with self.subTest(cpus=cpus, gib=gib):
                self.assertEqual(resources.Host(cpus, gib << 30).jobs(), expected)
        self.assertEqual(resources.Host(16, 32 << 30).jobs(5), 5)

    def test_linux_honours_parent_and_child_cgroup_v2_limits(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'group/task').mkdir(parents=True)
            (root/'group/memory.max').write_text(str(8 << 30))
            (root/'group/memory.current').write_text(str(5 << 30))
            (root/'group/task/memory.max').write_text('max')
            (root/'group/task/cpu.max').write_text('250000 100000')
            host = resources.linux_host(12, 'MemAvailable: 14000000 kB', root, '0::/group/task')
            self.assertEqual(host.cpus, 2)
            self.assertEqual(host.available, 3 << 30)
            self.assertEqual(host.jobs(), 1)
            self.assertEqual(resources.linux_host(8, '', root, '').jobs(), 1)
            self.assertEqual(resources.linux_host(8, 'MemAvailable: 8388608 kB', root, '').jobs(), 3)

    def test_macos_respects_page_size_and_missing_memory_readings(self):
        info = ('Mach Virtual Memory Statistics: (page size of 16384 bytes)\n'
                'Pages free: 262144.\nPages active: 123456.\nPages inactive: 262144.\n')
        with patch('sys.platform', 'darwin'), patch('os.cpu_count', return_value=16), \
                patch('subprocess.check_output', return_value=info) as command:
            self.assertEqual(resources.detect().available, 8 << 30)
            self.assertEqual(resources.detect().jobs(), 3)
            command.side_effect = OSError()
            self.assertEqual(resources.detect().jobs(), 1)
