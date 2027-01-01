"""Host checks for the subtractive PR1.3 exclusion and whiteout registries."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit_pr13 as audit
import pr13_layer
import upstart as board
from core.pr13 import exclusions, overlay_jobs, upstart
from tools.host import host_work
from tools.host.checks import sha


class ExclusionsTests(unittest.TestCase):
    def test_optional_jobs_stay_in_the_original_layer(self):
        names = ('ssh', 'sim-snitch', 'rich-core-dumps', 'klogd', 'syslogd', 'no-bme', 'xsession/group-actd-daemons',
                 'xsession/crash-reporter-daemon', 'xsession/bugreporter', 'xsession/backup-framework')
        paths = {upstart.PREFIX+name+'.conf' for name in names}
        self.assertTrue(paths <= set(audit.review_queues()))
        self.assertTrue(paths.isdisjoint(exclusions.whiteout_paths()))
        self.assertTrue(paths.isdisjoint(overlay_jobs.INPUTS))

    def test_optional_programs_cannot_be_supplied_by_the_lower_layer_or_a_bind(self):
        absent = SimpleNamespace(lookup={}.get)
        pr13_layer._check_job_guards(absent)
        error = 'unexpected optional PR1.3 program usr/sbin/sshd'
        for mode in (0o100755, 0o120777):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, error):
                pr13_layer._check_job_guards(SimpleNamespace(lookup={'/usr/sbin/sshd': (42, mode)}.get))
        for target in ('usr/sbin/sshd', 'usr/sbin'):
            with self.subTest(target=target), patch.object(board, 'overlay_bindings',
                                                          return_value=(('usr/lib/adapt', target),)):
                with self.assertRaisesRegex(ValueError, error):
                    pr13_layer._check_job_guards()

    def test_serial_tty_and_flags_are_not_supplied_by_the_board(self):
        import desktop
        error = 'unexpected PR1.3 serial console access'
        for target in ('dev', 'dev/ttyS0'):
            with self.subTest(target=target), patch.object(board, 'overlay_bindings',
                                                          return_value=(('usr/lib/adapt', target),)):
                with self.assertRaisesRegex(ValueError, error):
                    pr13_layer._check_job_guards()
        with patch.object(board, 'OVERLAY_RUNTIME', board.OVERLAY_RUNTIME-{'dev'}), self.assertRaisesRegex(ValueError, error):
            pr13_layer._check_job_guards()
        with patch.object(desktop, 'MODEL_VALUE', desktop.MODEL_VALUE+b'/device/rd-flags=serial-console\n'):
            with self.assertRaisesRegex(ValueError, error):
                pr13_layer._check_job_guards()

    def test_no_bme_and_aegis_cannot_enable_board_maintenance_or_securityfs(self):
        for name in ('bme', 'check_wipe', 'enable-swap'):
            with self.subTest(name=name), patch.dict(exclusions.EXCLUDED_JOBS):
                del exclusions.EXCLUDED_JOBS[upstart.PREFIX+name+'.conf']
                with self.assertRaisesRegex(ValueError, 'missing PR1.3 offline job isolation'):
                    pr13_layer._check_job_guards()
        for target in ('sys', 'sys/kernel', 'sys/kernel/security', 'sys/kernel/security/entry'):
            with self.subTest(target=target), patch.object(board, 'overlay_bindings',
                                                          return_value=(('usr/lib/adapt', target),)):
                with self.assertRaisesRegex(ValueError, 'unexpected PR1.3 securityfs mount'):
                    pr13_layer._check_job_guards()
        for target in ('sys/kernel/debug', 'sys/kernel/debug/pvr'):
            with self.subTest(target=target), patch.object(board, 'overlay_bindings',
                                                          return_value=(('usr/lib/adapt', target),)):
                with self.assertRaisesRegex(ValueError, 'unexpected PR1.3 debugfs mount'):
                    pr13_layer._check_job_guards()
        retail = SimpleNamespace(lookup={'/usr/bin/libcreds-audit': (42, 0o100755)}.get)
        with self.assertRaisesRegex(ValueError, 'unexpected optional PR1.3 program usr/bin/libcreds-audit'):
            pr13_layer._check_job_guards(retail)

    @unittest.skipUnless(os.environ.get('HARMATTAN_TEST_ROOTFS'), 'needs the locked retail ext4')
    def test_stock_optional_program_checks_and_backup_state(self):
        from core.pr13.retail import Retail
        retail = Retail(Path(os.environ['HARMATTAN_TEST_ROOTFS']), pr13_layer.PIN)
        files = pr13_layer._policy_files(retail)
        for name, program in (('ssh', '/usr/sbin/sshd'), ('sim-snitch', '/usr/sbin/sim-snitch'),
                              ('rich-core-dumps', '/etc/init.d/rich-core-dumps'), ('klogd', '/sbin/klogd'),
                              ('syslogd', '/sbin/syslogd'), ('xsession/crash-reporter-daemon', '/usr/bin/crash-reporter-daemon'),
                              ('xsession/bugreporter', '/usr/bin/bugreporter-daemon')):
            path = upstart.PREFIX+name+'.conf'
            self.assertNotIn(path, files)
            self.assertIsNone(retail.lookup(program))
            original = retail.read(f'cat "/{path}"')
            self.assertIn('-x '+program, ' '.join(original.split()))
        backup = '/home/user/.backup-framework'
        self.assertIsNone(retail.lookup(backup))
        self.assertIn('home', board.OVERLAY_RUNTIME)
        self.assertEqual(retail.lookup('/usr/bin/backup-framework')[1], 0o100755)
        task = retail.read('cat "/etc/init/xsession/backup-framework.conf"')
        for marker in ('last-restore.xml', 'backuplockfile', 'restorelockfile'):
            self.assertIn('[ -f '+backup+'/'+marker+' ]', task)
        self.assertIn('exec /usr/bin/backup-framework -f', task)
        for name in ('ssh', 'klogd', 'syslogd', 'rich-core-dumps', 'aegis', 'aegis-session', 'no-bme', 'group-system', 'ttyS0',
                     'timeconfig',
                     'sysconfig-early', 'group-console', 'sysconfig-middle', 'sysconfig-late', 'xsession/init-done'):
            self.assertIn('mandatory /etc/init/'+name+'.conf', files['etc/init.conf'].decode().splitlines())
        group = files['etc/init/group-mce.conf'].decode()
        self.assertEqual(audit.job(group)[3], 'sysconfig-late|mce|ssh|ohmd|sensord|rich-core-dumps')

    @unittest.skipUnless(os.environ.get('HARMATTAN_TEST_ROOTFS'), 'needs the locked retail ext4')
    def test_original_console_counter_and_conditional_jobs(self):
        from core.pr13.retail import Retail
        retail = Retail(Path(os.environ['HARMATTAN_TEST_ROOTFS']), pr13_layer.PIN)
        files = pr13_layer._policy_files(retail)
        for path in ('/var/local/bootcount', '/var/run/first-boot', '/usr/bin/libcreds-audit', '/sys/kernel/security'):
            self.assertIsNone(retail.lookup(path))
        self.assertIsNone(retail.lookup('/sys/kernel/debug'))
        watch = retail.read('cat "/usr/sbin/pvrsrv-watch.sh"')
        guard = watch.index('if [ ! -e $DEBUGFS_DIR ]; then')
        self.assertIn('DEBUGFS_DIR=/sys/kernel/debug\n', watch[:guard])
        self.assertIn('\n\texit\nfi', watch[guard:watch.index('mount -t debugfs')])
        original = retail.read('cat "/etc/init/pvrsrv-watch.conf"')
        self.assertEqual(files['etc/init/pvrsrv-watch.conf'].decode().replace('normal exit 0\n', ''), original)
        self.assertEqual(audit.job(files['etc/init/group-dbus.conf'].decode())[3], 'dbus|sysconfig-middle|gconfd|no-bme')
        fallback = retail.read('cat "/etc/init/no-bme.conf"')
        self.assertIn('if [ ! -f /etc/init/bme.conf ]; then', fallback)
        self.assertEqual(audit.job(fallback)[2], 'BME_OK')
        aegis = retail.read('cat "/etc/init/aegis.conf"')
        self.assertIn('if [ -d /sys/kernel/security ]; then', aegis)
        self.assertIn('if [ -x /usr/bin/libcreds-audit ]; then', aegis)
        actd = retail.read('cat "/etc/init/xsession/group-actd-daemons.conf"')
        self.assertEqual(audit.job(actd)[:2], ['XSESSION_ACTDEAD_STARTING', 'stopping xsession'])
        self.assertNotIn('xsession/usb_moded', audit.job(actd)[3])
        self.assertIn('if [ -e /tmp/ACT_DEAD ];', files['etc/init/xsession.conf'].decode())
        early = files['etc/init/sysconfig-early.conf'].decode()
        self.assertIn('/etc/init.d/rcS', early)
        self.assertNotIn('/sbin/sysctl', early)
        console = files['etc/init/group-console.conf'].decode()
        self.assertEqual(audit.job(console)[:4],
                         ['stopped sysconfig-early RESULT=ok', 'core_shutdown', '', 'klogd|syslogd|ttyS0|tracker-init'])
        self.assertNotIn('start on ', files['etc/init/tracker-init.conf'].decode())
        self.assertEqual(audit.job(files['etc/init/group-system.conf'].decode())[:4],
                         ['BASE_OK', 'core_shutdown', '', 'aegis|aegis-session|timeconfig'])
        for name in ('aegis', 'aegis-session'):
            path = upstart.PREFIX+name+'.conf'
            original = retail.read(f'cat "/{path}"')
            self.assertEqual(files[path].decode(), original.replace('console output\n', 'console output\nstop on core_shutdown\n'))
        rcs = files['etc/init.d/rcS'].decode()
        self.assertTrue(rcs.startswith('#!/bin/sh'))
        self.assertEqual(list(upstart.lines(rcs))[-5:], [': > /var/run/utmp', 'chmod 664 /var/run/utmp',
                         'chgrp utmp /var/run/utmp', '/sbin/initctl --quiet emit BASE_OK', 'exit 0'])
        self.assertNotRegex(rcs, r'(?m)^\s*(?:mount|mknod|ifup|mount_devpts|prepare_udev|rm|cp)\b|ham-rescue|/sys/kernel|/proc/cpu')
        self.assertEqual(rcs.count('BASE_OK'), 1)
        clock = files['etc/init/timeconfig.conf'].decode()
        self.assertIn('THRESHOLD="2011-01-31 00:00:00"', clock)
        self.assertIn('thrs_value=$(date +%s -u -d "$THRESHOLD")', clock)
        self.assertIn('readlink /etc/localtime', clock)
        self.assertNotRegex(clock, r'udevadm|hwclock|date -s|/dev/rtc|trusted\.gpg|FALLBACK')
        self.assertNotIn('BASE_OK', early)
        for path in ('/etc/hostname', '/etc/hosts', '/var/local/uniq_id'):
            self.assertIsNone(retail.lookup(path))
        for path in ('/etc/issue', '/etc/issue.net', '/usr/bin/xdg-user-dirs-update'):
            self.assertGreater(retail.lookup(path)[2], 0)
        for name, start in (('sysconfig-late', '    if [ -x /usr/bin/xdg-user-dirs-update ]; then'),
                            ('xsession/init-done', '  # Maintain bootcount file')):
            path = upstart.PREFIX+name+'.conf'
            original = retail.read(f'cat "/{path}"')
            projected = files[path].decode()
            if name == 'sysconfig-late':
                self.assertEqual(original[original.index(start):original.index('    if [ ! -f /var/lib/apt-desktop')],
                                 projected[projected.index(start):projected.index('    # create unique boot id')])
                start = '    # create unique boot id'
            else:
                signal = '  echo "----------------------------------"'
                self.assertEqual(original[:original.index(signal)], projected[:projected.index(signal)])
            self.assertEqual(original[original.index(start):], projected[projected.index(start):])
        if not Path('/bin/bash').is_file():
            return
        # Execute the projected retail counter twice in private RAM-like state.
        script = early[early.index('BOOTCOUNT_FILE='):].split('\nend script', 1)[0]
        script = script.replace('/var/local/bootcount', './bootcount').replace('/var/run/first-boot', './first-boot')
        with host_work.session() as work:
            command = ['/bin/bash', '-e', '-c', script]
            subprocess.run(command, cwd=work, check=True)
            self.assertEqual((work/'bootcount').read_text().split(), ['1', '0', '0', '0'])
            (work/'first-boot').unlink()
            (work/'bootcount').write_text('1 1 1 old-id\n')
            subprocess.run(command, cwd=work, check=True)
            self.assertEqual((work/'bootcount').read_text().split(), ['2', '1', '0', 'old-id'])
            self.assertFalse((work/'first-boot').exists())

    @unittest.skipUnless(os.environ.get('HARMATTAN_TEST_ROOTFS') and Path('/bin/bash').is_file() and shutil.which('md5sum'),
                         'needs locked retail ext4 and the shell tools for the boot counter')
    def test_original_completion_requires_the_real_late_boot_id_and_counts_it_once(self):
        from core.pr13.retail import Retail
        retail = Retail(Path(os.environ['HARMATTAN_TEST_ROOTFS']), pr13_layer.PIN)
        files = pr13_layer._policy_files(retail)
        with host_work.session() as work:
            def run(name, start):
                source = files[upstart.PREFIX+name+'.conf'].decode()
                tail = source[source.index(start):].split('\nend script', 1)[0]
                tail = tail.replace('/var/local/', './').replace('/var/run/', './')
                return subprocess.run(['/bin/bash', '-e', '-c', tail], cwd=work, capture_output=True).returncode
            self.assertEqual(run('sysconfig-early', 'BOOTCOUNT_FILE='), 0)
            self.assertNotEqual(run('xsession/init-done', 'BOOTCOUNT_FILE='), 0)
            self.assertTrue((work/'first-boot').is_file())
            self.assertEqual(run('sysconfig-late', 'UNIQ_ID_TMP='), 0)
            boot_id = (work/'uniq_id').read_text().strip()
            self.assertRegex(boot_id, r'^[0-9a-f]{32}$')
            for _ in range(2):
                self.assertEqual(run('xsession/init-done', 'BOOTCOUNT_FILE='), 0)
                self.assertEqual((work/'bootcount').read_text().split(), ['1', '1', '1', boot_id])
                self.assertFalse((work/'first-boot').exists())

    def test_gprs_default_switch_keeps_the_plugin_job_and_bus_policy_visible(self):
        path = 'etc/default/csd-gprs'
        self.assertEqual(exclusions.SCRIPT_ADAPTATIONS[path].category, 'hardware-incompatible')
        self.assertEqual({p for p in exclusions.SCRIPT_ADAPTATIONS if p.startswith('etc/default/csd-')}, {path})
        self.assertTrue({path, 'usr/lib/csd/plugins/libcsd-gprs.so', 'etc/init/csd.conf',
                         'etc/dbus-1/system.d/aegis.csd-gprs.conf'}.isdisjoint(exclusions.whiteout_paths()))

    def test_all_excluded_jobs_belong_to_retail_inventory(self):
        retail_jobs = set(audit.review_queues())
        self.assertEqual(len(retail_jobs), 147)
        included, excluded = exclusions.partition_jobs(retail_jobs)
        self.assertEqual(len(included) + len(excluded), 147)
        self.assertEqual(set(included) & set(excluded), set())
        self.assertGreater(len(included), len(excluded))

    def test_rejects_unknown_excluded_job_or_whiteout(self):
        with self.assertRaises(ValueError):
            exclusions.partition_jobs({'etc/init/dbus.conf'})
        with self.assertRaises(ValueError):
            exclusions.whiteout_paths({'etc/init/dbus.conf'})

    def test_readonly_battery_addon_policy_does_not_enable_n9_charging_or_hal(self):
        whiteouts = set(exclusions.whiteout_paths())
        self.assertNotIn('etc/dbus-1/system.d/hald-addon-bme.conf', whiteouts)
        self.assertNotIn('etc/init/no-bme.conf', whiteouts)
        self.assertTrue({'etc/init/bme.conf', 'usr/sbin/bme_RX-71', 'etc/init/check_wipe.conf', 'etc/init/enable-swap.conf',
                         'etc/init/xsession/usb_moded.conf',
                         'etc/init/hal.conf', 'usr/sbin/hald', 'etc/dbus-1/system.d/hal.conf'} <= whiteouts)

    def test_metadata_and_whiteout_uniqueness(self):
        all_entries = (
            *exclusions.OPTIONAL_GAMES,
            *exclusions.EXCLUDED_JOBS.values(),
            *exclusions.EXCLUDED_DBUS_SYSTEM_CONFS.values(),
            *exclusions.MASKED_PATHS.values(),
            *exclusions.UPSTART_ADAPTATIONS.values(),
            *exclusions.SCRIPT_ADAPTATIONS.values(),
            *exclusions.OHM_ADAPTATIONS.values(),
            *exclusions.DAILY_ADAPTATIONS.values(),
            *exclusions.STANDBY_ADAPTATIONS.values(),
            *exclusions.CLOCK_ADAPTATIONS.values(),
            *exclusions.CALENDAR_ADAPTATIONS.values(),
            *exclusions.MCE_ADAPTATIONS.values(),
            *exclusions.DBUS_ADAPTATIONS.values(),
        )
        for item in all_entries:
            self.assertIn(item.category, exclusions.CATEGORIES)
            self.assertFalse(item.path.startswith('/'))
            self.assertTrue(item.reason.strip())
            self.assertTrue(item.reopen.strip())
        whiteouts = exclusions.whiteout_paths()
        self.assertEqual(whiteouts, sorted(set(whiteouts)))
        self.assertEqual(
            len(whiteouts),
            len(exclusions.EXCLUDED_JOBS)
            + len(exclusions.EXCLUDED_DBUS_SYSTEM_CONFS)
            + len(exclusions.MASKED_PATHS),
        )
        info = exclusions.summary()
        self.assertEqual(info['optional_games'], 3)
        self.assertEqual(info['whiteouts'], len(whiteouts))


class OverlayJobsTest(unittest.TestCase):
    def setUp(self):
        self.events = dict(session='board-session', mode='board-mode', sensors='board-samples', pulse_command=board.PULSE_COMMAND,
                           panel='board-panel', desktop='board-desktop')
        bus = ('respawn\nrespawn limit 0 0\nreboot\n'
               'post-start script\n/sbin/reboot -f\nexit 1\nend script\n')
        after_test = 'start on started stserver-normal\nstop on core_shutdown\n'
        self.files = {upstart.PREFIX+name+'.conf': data.encode() for name, data in {
            'dbus': (bus+'stop on dsme_shutdown\npre-start script\nif [ ! -d $PIDDIR ]; then\n'
                     '  mkdir -p $PIDDIR\n  chown $DAEMONUSER:$DAEMONUSER $PIDDIR\nfi\n'
                     'if [ -e $PIDFILE ]; then\n  test -s $PIDFILE\nfi\nend script\n'
                     'exec /usr/bin/dbus-daemon --system --nofork\n'),
            'xsession/dbus': (bus+'stop on stopped xsession\nexec 5>/tmp/dbus-info-address 6>/tmp/dbus-info-pid\n'
                              'exec dbus-daemon --session --nofork --print-address=5 --print-pid=6\n'
                              'inotifywait $DBUS_DIR -e modify -t $DBUS_TIMEOUT -qq --includei $DBUS_PID\\$\n'
                              'read address < $DBUS_DIR/$DBUS_ADDR || true\nread pid < $DBUS_DIR/$DBUS_PID || true\n'
                              'dbus-send com.nokia.startup.signal.session_started || true\n'
                              'post-stop exec rm -f /tmp/session_bus_address.user\n'),
            'xsession/group-desktop': ('start xsession/dbus || true\nwaitdbus session\nstart xsession/timed || true\n'
                                       'start xsession/wl1271-cal || true\nstart xsession/wlancond || true\n'
                                       'start xsession/wappushd || true\nstart --no-wait xsession/usb_moded || true\n'
                                       'start xsession/applauncherd PAR1=--boot-mode || true\n'
                                       'start xsession/mthome PAR1=-prestart || true\n'),
            'xsession/bluetoothd': 'stop on stopping xsession\nrespawn limit 3 300\nexec /usr/sbin/bluetoothd -n\n',
            'xsession/tonegend': ('start on cellmo-sim-ready\nstop on stopping xsession or cellmo-sim-ready\n'
                                  'respawn\nrespawn limit 3 300\nscript\nset +e\n'
                                  'imsi=`dbus-send --system --dest=com.nokia.csd.SIM \\\n'
                                  '  com.nokia.csd.SIM.Identity.GetIMSI` 2>/dev/null\nrc=$?\n'
                                  'if [ $rc -ne 0 ]; then\nmcc=""\nelse\nmcc=`echo $imsi | cut -b 1-3`\nfi\n'
                                  'case $mcc in\n  *) signal_option="" ;;\nesac\n'
                                  'exec /usr/bin/tonegend $signal_option -b 100 -r 20 > /dev/null\nend script\n'),
            'group-dbus': ('start on runlevel [25]\nstart dbus\nstart sysconfig-middle\nstart gconfd\n'
                           'start no-bme || true\nstart new-retail-job || true\n'),
            'gconfd': 'reboot\nexec /usr/lib/gconf2/gconfd-2\n',
            'sysconfig-early': ('start on startup\nscript\n/etc/init.d/rcS\n/sbin/sysctl -p /etc/default/sysctl >/dev/null\n'
                                'touch /var/run/first-boot\nlet a=$a+1\nend script\n'),
            'group-system': ('start on BASE_OK\nconsole output\npost-start script\n'
                             'start aegis\nstart udev\nstart udevtrigger\nstart aegis-session\n'
                             'start timeconfig\nstart rc-default\nend script\n'),
            'aegis': 'console output\npost-start script\ntest -d /sys/kernel/security\nend script\n',
            'aegis-session': 'console output\npost-start script\n/usr/bin/aegis-session --clear\nend script\n',
            'timeconfig': ('console output\npre-start exec /sbin/udevadm settle --exit-if-exists=/dev/rtc0\n'
                           'post-start script\nLOST_FILE=./lost\nTHRESHOLD="2011-01-31 00:00:00"\n'
                           '# RTC to system time\nhwclock -s -u\n# system time value and threshold\n'
                           'syst_value=$(date -u +%s)\nthrs_value=$(date +%s -u -d "$THRESHOLD")\n'
                           '# if the system time is too old, it\'s invalid and LOST_FILE is created\n'
                           'if [ "$syst_value" -le "$thrs_value" ] && [ ! -f "$LOST_FILE" ] ; then\n'
                           'echo "System time not valid !"\n# Take fallback date from certificates if available\n'
                           'date -s "$FALLBACK"\nhwclock -u -w\nfi\necho "Current time settings:"\n'
                           'echo -n " Real time clock (UTC) : " ; TZ= hwclock -u -r\ndate -u\ndate\nend script\n'),
            'group-console': ('start on stopped sysconfig-early\npost-start script\n'
                              'if [ $RUNLEVEL -eq 0 ] || [ $RUNLEVEL -eq 6 ]; then\nexit 0\nfi\n'
                              'start --no-wait klogd || true\nstart syslogd  || true\nstart ttyS0 || true\n'
                              'start mount-home\nstart tracker-init || true\nstart rich-core-pattern\nend script\n'),
            'ttyS0': ('normal exit 99\nrespawn\nrespawn limit 3 300\nscript\n'
                      'RDFLAGS=rd_flags=$(sysinfoclient -p /device/rd-flags 2> /dev/null)\n'
                      'echo $RDFLAGS | grep -q serial-console || exit 99\n'
                      '[ "x$(getbootstate 2>/dev/null)" = "xFLASH" ] && exit 99\nexec /sbin/getty 115200 ttyS0\nend script\n'),
            'sysconfig-middle': ('console output\npost-start script\nSID=lookup\n'
                                 'hostname="`$SID -p /component/product | sed \'s/-//\'`"\n'
                                 'echo $hostname > /etc/hostname\necho "127.0.0.1 $hostname localhost" > /etc/hosts\n'
                                 'chmod 644 /etc/hosts\nif [ ! -s /etc/issue ]; then\n'
                                 'full_name="`$SID -p /component/product-name`"\necho "$full_name" > /etc/issue\nfi\n'
                                 'hostname -F /etc/hostname\n# Add SW version to shell prompt\n'
                                 'echo 6000 > /sys/class/bluetooth/hci0/idle_timeout\nend script\n'),
            'sysconfig-late': ('console output\npost-start script\nif [ ! -d /dev/pts ]; then\nmkdir /dev/pts\nfi\n'
                               'mkfifo -m 664 /var/run/upstart.fifo\nif [ -x /usr/bin/xdg-user-dirs-update ]; then\n'
                               '/usr/bin/aegis-exec -u user /usr/bin/xdg-user-dirs-update\nfi\n'
                               'if [ ! -f /var/lib/apt-desktop/init-done ]; then\n/usr/bin/apt-desktop -v update\nfi\n'
                               '# create unique boot id\nmv $UNIQ_ID_TMP $UNIQ_ID_FILE\nend script\n'),
            'xsession/signal-applauncherd': ('start on BASE_BOOT_DONE\nstop on stopping xsession\npost-start script\n'
                                             'status=$(initctl status xsession/applauncherd | cut -d" " -f 2)\n'
                                             'if [ $status = "start/running," ]; then\n'
                                             'kill -SIGUSR1 `pgrep applauncherd.bin`\nfi\nend script\n'),
            'xsession/init-done': ('start on EXT_APPS_STARTED\nstop on stopping xsession\npost-start script\n'
                                   'initctl emit --no-wait INIT_DONE\necho "`sysinfoclient -p /device/sw-release-ver`" >> /var/run/boot.log\n'
                                   '# set scaling governor back to ondemand\necho $pm_scaling > /sys/cpufreq\n'
                                   '# Maintain bootcount file\nread e < $UNIQ_ID_FILE\nend script\n'),
            'tracker-init': ('task\nscript\nset +e\nmkdir -p /home/user/.cache/tracker\n'
                             'chmod 070  /home/user/.cache/tracker\n'
                             'chown metadata-user:metadata-users /home/user/.cache/tracker\n'
                             'chown user:metadata-users /home/user/.cache/tracker/*\nchmod 644 /home/user/.cache/tracker/*\n'
                             'chmod 070 /home/user/.local/share/tracker/data\n'
                             'chown metadata-user:metadata-users /home/user/.local/share/tracker/data\n'
                             'touch_dir() {\n    test -d "$1"\n}\nend script\n'),
            'group-dsme': ('start on runlevel [2345]\npost-start script\nstart dsme\nstart bme\n'
                           'initctl emit --no-wait BME_OK\ninitctl emit --no-wait BME_LOCAL_OK\nend script\n'),
            'dsme': 'stop on dsme_shutdown\nscript\ngetbootstate\nexec /sbin/dsme\nend script\n',
            'group-mce': (after_test+'start sysconfig-late\nstart mce\nstart ssh || true\nstart ohmd\nstart sensord\n'
                          'start dnsmasq || true\nstart rich-core-dumps || true\n'),
            'group-hal': after_test+'start hal\nmodprobe bridgedriver\nstart pulseaudio\nstart infoserver\nstart csd\nstart sscd\n',
            'group-x': after_test+'start sgx\nstart --no-wait pvrsrv-watch || true\nstart xomap\n',
            'pvrsrv-watch': ('stop on core_shutdown\nrespawn\nrespawn limit 3 30\n'
                             'exec /usr/sbin/pvrsrv-watch.sh\n'),
            'xomap': 'stop on stopping sgx\nreboot\nexpect stop\nnice -15\nexec /usr/bin/Xorg -sigstop\n',
            'xsession': ('start on started xomap and stopped tracker-init\nstop on stopping xomap\n'
                         'initctl emit "$XEVENT"\ndbus-send com.nokia.startup.signal.runlevel_switch_done\n'),
        }.items()}
        self.add_services()
        self.files['etc/init.conf'] = (b'mandatory /etc/init/bme.conf\nmandatorybinary /usr/sbin/bme_RX-71\n'
                                       b'mandatory /etc/init/dbus.conf\nmandatorybinary /usr/bin/dbus-daemon \n'
                                       b'mandatory /etc/init/aegis-session.conf\nmandatorybinary /usr/bin/aegis-session\n'
                                       b'mandatorybinary /sbin/reboot\nmandatory /etc/init/xsession/load-launcher.sh\n')
        self.pins = {path: sha(data) for path, data in self.files.items()}
        self.assertEqual(overlay_jobs.INPUTS.keys(), self.pins.keys())
        self.assertEqual(overlay_jobs.INPUTS.keys(), exclusions.UPSTART_ADAPTATIONS.keys())
        self.assertFalse(overlay_jobs.INPUTS.keys() & set(exclusions.whiteout_paths()))

    def add_services(self):
        services = {
            'mce': 'test -d $RUNDIR || (rm -f $RUNDIR; mkdir $RUNDIR)\nexec /sbin/mce --force-syslog',
            'ohmd': ('exec /usr/sbin/ohmd --no-daemon -vvvv > /var/log/ohmd_`date +%s`.log 2>&1\n'
                     'exec /usr/sbin/ohmd --no-daemon'),
            'sensord': 'exec /usr/sbin/sensord',
            'csd': ('pre-start exec $CSD pre-start\nexec $CSD start\npost-start exec $CSD post-start\n'
                    'pre-stop exec $CSD pre-stop\npost-stop exec $CSD post-stop'),
            'sscd': 'exec /usr/sbin/sscd --no-info $SSC_OPTIONS',
            'pulseaudio': ('pre-start exec /etc/pulse/pulseaudio_pre-start.sh\n'
                           'exec /usr/bin/pulseaudio --system --high-priority --log-level=4 '
                           '--log-target=stderr --log-time=1 > /var/log/pulseaudio_`date +%s`.log 2>&1\n'
                           'exec /usr/bin/pulseaudio --system --high-priority --log-level=0'),
            'xsession/icd2': 'modprobe xt_IDLETIMER\nexec /usr/sbin/icd2 -l2\nrmmod xt_IDLETIMER || true',
            'xsession/timed': ('test -d $TIMED_DATA_DIR || mkdir -m 755 -p $TIMED_DATA_DIR\n'
                               'exec $DAEMON $TIMED_OPTS'),
            'xsession/policy-cfd': 'exec /usr/sbin/pcfd -c /etc/pcfd.conf',
            'xsession/qmkeyd': 'exec /usr/sbin/qmkeyd2',
            'xsession/wlancond': 'exec /usr/sbin/wlancond',
            'xsession/wappushd': 'exec /usr/sbin/wappushd -b',
        }
        for name, command in {
            'applauncherd': '/usr/bin/applauncherd $PAR1',
            'mprogressindicator': '/usr/bin/MProgressIndicator',
            'mthemedaemon': '/usr/bin/mthemedaemon',
            'mcompositor': '/usr/bin/mcompositor',
            'sysuid': '/usr/bin/sysuid -graphicssystem meego $PAR1',
            'meego-im-uiserver': '/usr/bin/meego-im-uiserver -remote-theme -use-self-composition',
            'mthome': '/usr/bin/meegotouchhome -remote-theme -upstart -graphicssystem meego $PAR1',
            'celluid': '/usr/bin/celluid $PAR1',
            'devicelockd': '/usr/bin/devicelockd -remote-theme $PAR1',
            'contactsd': '/usr/bin/contactsd',
            'immvibed': '/usr/sbin/immvibed --no-fork',
            'ngfd': '$DAEMON',
            'mfeedbackd': '/usr/bin/meegofeedbackd --log --syslog',
        }.items():
            services['xsession/'+name] = 'exec /usr/bin/aegis-exec -s -u user -l "exec '+command+'"'
        services['xsession/immvibed'] = (
            'script\n'
            '    product_id=`sysinfoclient -p /component/product`\n'
            '    if [ -e /etc/immvibed/pparam_Maemo_${product_id}.so ]; then\n'
            '        ln -sf /etc/immvibed/pparam_Maemo_${product_id}.so /etc/immvibed/pparam_Maemo\n'
            '    fi\n'
            '    mkdir -m 775 -p /var/run/immvibed\n'
            '    chown root:input /var/run/immvibed\n'
            '    '+services['xsession/immvibed']+'\nend script')
        services['xsession/mthemedaemon'] += ('\nexec /usr/bin/aegis-exec -s -u user -l "exec /usr/bin/mthemedaemon'
                                             ' 2>&1 | /usr/bin/logger -t mthemedaemon"')
        services['xsession/mcompositor'] += '\ninitctl emit --no-wait mcompositor-restarted'
        services['xsession/mthome'] += '\ntest $UPSTART_JOB_RESPAWNED -eq 1 && PAR1=""'
        self.no_reboot = {'xsession/'+name for name in ('icd2', 'mprogressindicator', 'meego-im-uiserver',
                                                       'immvibed', 'ngfd', 'mfeedbackd')}
        self.assertEqual(set(services)-self.no_reboot, set(exclusions.REBOOT_JOBS))
        for name, command in services.items():
            text = 'stop on core_shutdown\nrespawn\nrespawn limit 3 300\n# Leave this comment intact\n'
            if name not in self.no_reboot:
                text += 'reboot\n'
            self.files[upstart.PREFIX+name+'.conf'] = (text+command+'\n').encode()

    def project(self, **events):
        with patch.object(overlay_jobs, 'INPUTS', self.pins):
            result = overlay_jobs.project(self.files, **(self.events | events))
        return {path.removeprefix(upstart.PREFIX).removesuffix('.conf'): text.decode() for path, text in result.items()}

    def test_mandatory_follows_exact_masks_and_every_original_is_locked(self):
        self.files['etc/init/unrelated.conf'] = b'start on startup\n'
        jobs = self.project()
        self.assertNotIn('unrelated', jobs)
        self.assertEqual(jobs['etc/init'], 'mandatory /etc/init/dbus.conf\nmandatorybinary /usr/bin/dbus-daemon \n'
                         'mandatory /etc/init/aegis-session.conf\nmandatorybinary /usr/bin/aegis-session\n'
                         'mandatory /etc/init/xsession/load-launcher.sh\n')
        for path in self.pins:
            with self.subTest(path=path), patch.dict(self.files, {path: self.files[path]+b'# drift\n'}):
                with self.assertRaisesRegex(ValueError, 'wrong retail Upstart input'):
                    self.project()
        for event in ('', 'mode\nstart bme', 'board-panel'):
            with self.assertRaisesRegex(ValueError, 'readiness event'):
                self.project(mode=event)

    def test_original_bus_supervision_publication_and_failure_without_reboot(self):
        jobs = self.project()
        self.assertEqual(audit.job(jobs['group-dbus'])[3], 'dbus|sysconfig-middle|gconfd|no-bme|new-retail-job')
        for name in ('dbus', 'xsession/dbus'):
            self.assertIn('respawn limit 3 300\n', jobs[name])
            self.assertNotIn('reboot', jobs[name])
            self.assertIn('exit 1\n', jobs[name])
        self.assertIn('fi\nchown $DAEMONUSER:$DAEMONUSER $PIDDIR\nif [ -e $PIDFILE ]',
                      '\n'.join(upstart.lines(jobs['dbus'])))
        self.assertIn('exec /usr/bin/dbus-daemon --system --nofork', jobs['dbus'])
        self.assertEqual(audit.job(jobs['xsession/dbus'])[:2],
                         ['board-session', 'stopped xsession or core_shutdown'])
        self.assertEqual(audit.job(jobs['dbus'])[1], 'dsme_shutdown')
        self.assertIn('--print-address=5 --print-pid=6', jobs['xsession/dbus'])
        self.assertIn('if [ ! -s "$DBUS_DIR/$DBUS_ADDR" ] || [ ! -s "$DBUS_DIR/$DBUS_PID" ]; then\n'
                      'inotifywait $DBUS_DIR -e modify -t $DBUS_TIMEOUT -qq --includei $DBUS_PID\\$\nfi\n'
                      'read address < $DBUS_DIR/$DBUS_ADDR || true\nread pid < $DBUS_DIR/$DBUS_PID || true',
                      '\n'.join(upstart.lines(jobs['xsession/dbus'])))
        self.assertIn('com.nokia.startup.signal.session_started || true', jobs['xsession/dbus'])
        self.assertIn('post-stop exec rm -f /tmp/session_bus_address.user', jobs['xsession/dbus'])
        self.assertTrue(jobs['xsession/group-desktop'].startswith('waitdbus session\nstart xsession/timed || true\n'))
        self.assertEqual(jobs['gconfd'], 'exec /usr/bin/aegis-exec -u user /usr/lib/gconf2/gconfd-2\n')

    @unittest.skipIf(sys.platform == 'win32', 'requires a POSIX shell and symbolic links')
    def test_touchsense_uses_only_the_existing_retail_parameters(self):
        job = self.project()['xsession/immvibed']
        self.assertIn('stop on core_shutdown\nrespawn\nrespawn limit 3 300\n', job)
        self.assertNotIn('sysinfoclient', job)
        self.assertNotIn('ln -', job)
        guard, handoff = job.split('script\n', 1)[1].split('    mkdir ', 1)
        self.assertEqual(handoff, '-m 775 -p /var/run/immvibed\n    chown user:users /var/run/immvibed\n'
                         '    exec /init /usr/sbin/immvibed\nend script\n')
        with tempfile.TemporaryDirectory() as folder:
            link = Path(folder)/'pparam_Maemo'
            def check(expected):
                # Use the real projected guard with a private parameter directory.
                script = guard.replace('/etc/immvibed/', './')
                run = subprocess.run(['/bin/sh', '-e', '-c', script], cwd=folder, capture_output=True)
                self.assertEqual(run.returncode, expected)
            check(1)
            target = link.with_name(link.name+'_RM-696.so')
            link.symlink_to(target.name)
            check(1)
            target.touch()
            check(0)
            self.assertEqual(link.readlink(), Path(target.name))
            link.unlink()
            other = link.with_name(link.name+'_RM-680.so')
            other.touch()
            link.symlink_to(other.name)
            check(1)
            self.assertEqual(link.readlink(), Path(other.name))

    def test_board_execs_preserve_supervision_and_match_the_native_slot_table(self):
        jobs = self.project()
        slots = board.AUDIO_JOBS | board.FEEDBACK | board.ANIMATION | board.NETWORK_JOBS
        handoffs = set(exclusions.EXEC_HANDOFFS) | {'xomap', 'dsme'}
        signal = jobs['xsession/signal-applauncherd']
        self.assertIn('start on BASE_BOOT_DONE\nstop on stopping xsession\npost-start script\n', signal)
        self.assertIn('set -- $(/sbin/initctl status xsession/applauncherd)', signal)
        self.assertIn('exec /init --signal "$4"', signal)
        self.assertNotIn('pgrep', signal)
        self.assertEqual(handoffs | {'xsession/signal-applauncherd'},
                         {name for name, data in jobs.items() if 'exec /init ' in data})
        for name in handoffs:
            with self.subTest(job=name):
                launches = [s for s in upstart.lines(jobs[name]) if s.startswith('exec /init ')]
                self.assertEqual({s.split(' > ')[0] for s in launches}, {'exec /init '+slots[name][1]})
        for name in exclusions.REBOOT_JOBS:
            self.assertNotIn('reboot', upstart.lines(jobs[name]))
            self.assertIn('respawn limit 3 300\n# Leave this comment intact\n', jobs[name])
        self.assertIn('initctl emit --no-wait mcompositor-restarted', jobs['xsession/mcompositor'])
        self.assertIn('test $UPSTART_JOB_RESPAWNED -eq 1 && PAR1=""', jobs['xsession/mthome'])
        self.assertIn('start xsession/applauncherd PAR1=--boot-mode', jobs['xsession/group-desktop'])
        self.assertIn('start xsession/mthome PAR1=-prestart', jobs['xsession/group-desktop'])
        self.assertEqual(jobs['pulseaudio'].count(board.PULSE_COMMAND), 2)
        self.assertNotIn('pulseaudio_pre-start.sh', jobs['pulseaudio'])
        for suffix in ('\nreboot', '; reboot', ' $(reboot)', ' > /tmp/bus', ' \uFF21'):
            with self.assertRaisesRegex(ValueError, 'PulseAudio command'):
                self.project(pulse_command=board.PULSE_COMMAND+suffix)

    def test_offline_keeps_radio_declarations_but_removes_unsafe_starts(self):
        jobs = self.project()
        desktop = jobs['xsession/group-desktop']
        for name in ('wl1271-cal', 'wlancond', 'wappushd', 'usb_moded'):
            self.assertNotIn('xsession/'+name, desktop)
        for name in ('xsession/wlancond', 'xsession/wappushd'):
            original = self.files[upstart.PREFIX+name+'.conf'].decode()
            self.assertEqual(jobs[name], original.replace('reboot\n', ''))
        self.assertNotIn('xsession/group-networks', jobs)
        self.assertNotIn('etc/init/xsession/group-networks.conf', exclusions.whiteout_paths())
        self.assertIn('exec /init /usr/sbin/bluetoothd', jobs['xsession/bluetoothd'])
        self.assertNotIn('--configure-bt', jobs['xsession/bluetoothd'])
        self.assertNotIn('xt_IDLETIMER', jobs['xsession/icd2'])
        self.assertIn('chown user:users /var/run/icd2.pid', jobs['xsession/icd2'])
        self.assertIn('chown user:users /var/run/csd', jobs['csd'])
        self.assertIn('pre-stop exec $CSD pre-stop', jobs['csd'])
        self.assertNotIn('usr/lib/csd/csd.sh', overlay_jobs.INPUTS)
        self.assertIn('usr/lib/csd/csd.sh', exclusions.SCRIPT_ADAPTATIONS)

    def test_tone_generator_retains_retail_triggers_without_reading_a_sim(self):
        jobs = self.project()
        self.assertNotIn('xsession/group-load-launcher', jobs)
        tone = jobs['xsession/tonegend']
        self.assertIn('start on cellmo-sim-ready\nstop on stopping xsession or cellmo-sim-ready\n'
                      'respawn\nrespawn limit 3 300\n', tone)
        self.assertIn('mcc=""\ncase $mcc in', tone)
        self.assertIn('exec /init /usr/bin/tonegend', tone)
        self.assertNotIn('GetIMSI', tone)

    def test_real_board_events_gate_only_the_existing_retail_groups(self):
        jobs = self.project()
        self.assertEqual(audit.job(jobs['group-dsme'])[:4],
                         ['runlevel [2345] and board-mode', 'dsme_shutdown', '', 'dsme'])
        self.assertEqual(jobs['dsme'], 'stop on dsme_shutdown\nexec /init /sbin/dsme-server\n')
        for name, order in (('group-mce', 'sysconfig-late|mce|ssh|ohmd|sensord|rich-core-dumps'), ('group-hal', 'pulseaudio|csd|sscd')):
            self.assertEqual(audit.job(jobs[name])[:4], ['started group-dsme and board-samples', 'core_shutdown', '', order])
        for name in ('ssh', 'rich-core-dumps'):
            self.assertIn('start '+name+' || true', jobs['group-mce'].splitlines())
        self.assertNotIn('modprobe', jobs['group-hal'])
        self.assertEqual(audit.job(jobs['group-x'])[:4], ['board-panel', 'core_shutdown', '', 'pvrsrv-watch|xomap'])
        self.assertIn('start --no-wait pvrsrv-watch || true', jobs['group-x'].splitlines())
        self.assertEqual(jobs['pvrsrv-watch'],
                         'stop on core_shutdown\nrespawn\nrespawn limit 3 30\nnormal exit 0\nexec /usr/sbin/pvrsrv-watch.sh\n')
        self.assertIn('expect stop\nnice -15\nexec /init /usr/bin/Xorg', jobs['xomap'])
        self.assertEqual(audit.job(jobs['xomap'])[1], 'stopping group-x')
        self.assertEqual(audit.job(jobs['xsession'])[0],
                         'started xomap and stopped tracker-init RESULT=ok and board-desktop')
        self.assertIn('initctl emit "$XEVENT"', jobs['xsession'])
        self.assertFalse(any('BME_OK' in body or 'BME_LOCAL_OK' in body for body in jobs.values()))

    def test_system_group_waits_for_original_base_ok_and_stops_its_groups(self):
        jobs = self.project()
        self.assertEqual(audit.job(jobs['group-system'])[:4],
                         ['BASE_OK', 'core_shutdown', '', 'aegis|aegis-session|timeconfig'])
        self.assertFalse(any('BASE_OK' in audit.job(body)[2] for body in jobs.values()))
        for name in ('aegis', 'aegis-session', 'timeconfig'):
            self.assertEqual(audit.job(jobs[name])[:2], ['', 'core_shutdown'])

    @unittest.skipIf(sys.platform == 'win32', 'requires a POSIX shell')
    def test_rcs_requires_ram_mounts_and_a_regular_non_symlink_utmp_before_base_ok(self):
        source = (b'#!/bin/sh\nif [ -L /var/run ]\nthen\nrm -f /var/run\nfi\nmount /dev\n'
                  b': > /var/run/utmp\nchmod 664 /var/run/utmp\nchgrp utmp /var/run/utmp\n'
                  b'# Finalize SSU in case it has been interrupted by power failure\n/usr/libexec/ham-rescue.sh\n'
                  b'/sbin/initctl --quiet emit BASE_OK\nmount_devpts\nifup lo &\nexit 0\n')
        projected = overlay_jobs.rcs(source).decode()
        self.assertNotRegex(projected, r'mount /dev|ham-rescue|ifup|rm -f|mount_devpts')
        self.assertEqual(projected.count('/sbin/initctl --quiet emit BASE_OK'), 1)
        script = projected.replace('/var/run', './run').replace('/proc/self/mounts', './mounts')
        script = script.replace('chgrp utmp', 'test -f').replace('/sbin/initctl --quiet emit BASE_OK', 'touch ./called')
        mounts = ['overlay / overlay rw,nodev', 'tmpfs /tmp tmpfs rw,nodev', 'tmpfs /dev tmpfs rw,nosuid',
                  'rootfs /dev/shm rootfs rw,nodev']
        with host_work.session() as work:
            (work/'run').mkdir()
            utmp = work/'run/utmp'
            utmp.write_bytes(b'old')
            def run(rows):
                (work/'mounts').write_text('\n'.join(rows)+'\n')
                return subprocess.run(['/bin/sh', '-c', script], cwd=work, capture_output=True).returncode
            for missing in mounts:
                self.assertNotEqual(run([row for row in mounts if row != missing]), 0)
                self.assertFalse((work/'called').exists())
                self.assertEqual(utmp.read_bytes(), b'old')
            utmp.rename(work/'other')
            utmp.symlink_to('../other')
            self.assertNotEqual(run(mounts), 0)
            self.assertFalse((work/'called').exists())
            self.assertEqual((work/'other').read_bytes(), b'old')
            utmp.unlink()
            (work/'other').rename(utmp)
            self.assertEqual(run(mounts), 0)
            self.assertEqual(utmp.read_bytes(), b'')
            self.assertEqual(utmp.stat().st_mode & 0o777, 0o664)
            self.assertTrue((work/'called').is_file())

    @unittest.skipIf(sys.platform == 'win32', 'requires a POSIX shell')
    def test_timeconfig_creates_only_the_expected_guest_zone_and_preserves_it_on_restart(self):
        zone = '/usr/share/zoneinfo/Asia/Shanghai'
        for bad in ('/tmp/zone', zone+'\nexec reboot', zone+'/extra', zone+' $(true)'):
            with self.assertRaisesRegex(ValueError, 'time zone'):
                self.project(zone_file=bad)
        clock = self.project(zone_file=zone)['timeconfig']
        self.assertNotRegex(clock, r'hwclock|udev|date -s|FALLBACK')
        script = clock.split('pre-start script\n')[1].split('\nend script')[0]
        with host_work.session() as work:
            link = work/'localtime'
            cmd = ['/bin/sh', '-e', '-c', script.replace('/etc/localtime', './localtime')]
            for _ in range(2):
                subprocess.run(cmd, cwd=work, check=True)
                self.assertEqual(link.readlink(), Path(zone))
            link.unlink()
            link.symlink_to('/usr/share/zoneinfo/UTC')
            self.assertNotEqual(subprocess.run(cmd, cwd=work).returncode, 0)
            self.assertEqual(link.readlink(), Path('/usr/share/zoneinfo/UTC'))

    @unittest.skipIf(sys.platform == 'win32', 'requires a POSIX shell')
    def test_timeconfig_rejects_lost_invalid_and_old_times_without_setting_the_clock(self):
        clock = self.project()['timeconfig']
        self.assertNotRegex(clock, r'hwclock|udev|date -s|FALLBACK')
        script = clock.split('post-start script\n')[1].split('\nend script')[0]
        sample = ('date() { case "$*" in "-u +%s") echo "$NOW" ;; "+%s -u -d $THRESHOLD") echo 100 ;; '
                  '"-u"|"") echo readback ;; *) return 3 ;; esac; }\n')
        with host_work.session() as work:
            for now, lost, valid in (('invalid', False, False), ('99', False, False), ('100', False, False),
                                     ('101', False, True), ('101', True, False)):
                with self.subTest(now=now, lost=lost):
                    if lost:
                        (work/'lost').touch()
                    result = subprocess.run(['/bin/sh', '-e', '-c', sample+script], cwd=work,
                                            env=dict(os.environ, NOW=now), capture_output=True)
                    self.assertEqual(result.returncode == 0, valid)
                    self.assertEqual(result.stdout.count(b'readback'), 2 if valid else 0)

    def test_only_successful_sysconfig_starts_console_and_tracker(self):
        jobs = self.project()
        self.assertEqual(jobs['sysconfig-early'],
                         'start on startup\nscript\n/etc/init.d/rcS\ntouch /var/run/first-boot\nlet a=$a+1\nend script\n')
        self.assertEqual(jobs['group-console'],
                         'start on stopped sysconfig-early RESULT=ok\nstop on core_shutdown\npost-start script\n'
                         'if [ $RUNLEVEL -eq 0 ] || [ $RUNLEVEL -eq 6 ]; then\nexit 0\nfi\n'
                         'start --no-wait klogd || true\nstart syslogd  || true\nstart ttyS0 || true\n'
                         'start tracker-init || true\nend script\n')
        self.assertEqual([name for name, body in jobs.items() if 'start tracker-init' in body], ['group-console'])
        self.assertIn('start no-bme || true', jobs['group-dbus'].splitlines())

    def test_missing_or_repeated_block_boundary_is_rejected(self):
        path = upstart.PREFIX+'sysconfig-late.conf'
        marker = b'# create unique boot id'
        for substitute in (marker+b' extra', marker+b'\n'+marker):
            damaged = self.files[path].replace(marker, substitute)
            with patch.dict(self.files, {path: damaged}), patch.dict(self.pins, {path: sha(damaged)}):
                with self.assertRaisesRegex(ValueError, 'wrong PR1.3 block'):
                    self.project()

    def test_only_board_owned_operations_are_removed_from_the_original_jobs(self):
        jobs = self.project()
        for name in ('sysconfig-middle', 'sysconfig-late'):
            self.assertEqual(audit.job(jobs[name])[:2], ['', 'core_shutdown'])
        self.assertNotIn('/sys/', jobs['sysconfig-middle'])
        late = jobs['sysconfig-late']
        for blocked in ('/dev/pts', 'upstart.fifo', 'apt-desktop'):
            self.assertNotIn(blocked, late)
        self.assertIn('/usr/bin/aegis-exec -u user /usr/bin/xdg-user-dirs-update', late)
        self.assertIn('mv $UNIQ_ID_TMP $UNIQ_ID_FILE', late)
        final = jobs['xsession/init-done']
        self.assertEqual(audit.job(final)[:3], ['EXT_APPS_STARTED', 'stopping xsession', 'INIT_DONE'])
        self.assertNotIn('sw-release-ver', final)
        self.assertNotIn('/sys/', final)
        self.assertIn('read e < $UNIQ_ID_FILE', final)
        self.assertIn('normal exit 99\nrespawn\nrespawn limit 3 300', jobs['ttyS0'])
        self.assertIn('exec /sbin/getty 115200 ttyS0', jobs['ttyS0'])

    @unittest.skipIf(sys.platform == 'win32', 'requires a POSIX shell')
    def test_serial_guard_rejects_failed_or_absent_flags_and_absent_device(self):
        script = self.project()['ttyS0'].split('\nscript\n')[1].split('\nend script')[0]
        script = script.replace('exec /sbin/getty 115200 ttyS0', 'exit 10')
        prefix = 'sysinfoclient() { echo "$FLAGS"; return "$RC"; }\ngetbootstate() { echo USER; }\n'
        for flags, rc, device in (('serial-console', '1', '/dev/null'), ('', '0', '/dev/null'),
                                  ('error', '1', '/dev/null'), ('serial-console', '0', '/dev/null/absent')):
            with self.subTest(flags=flags, rc=rc, device=device):
                run = subprocess.run(['/bin/sh', '-e', '-c', prefix+script.replace('/dev/ttyS0', device)],
                                     env=dict(os.environ, FLAGS=flags, RC=rc), capture_output=True)
                self.assertEqual(run.returncode, 99)

    @unittest.skipIf(sys.platform == 'win32', 'requires a POSIX shell')
    def test_hostname_and_issue_require_independent_successful_nonempty_values(self):
        body = self.project()['sysconfig-middle'].split('post-start script\n')[1].split('\nend script')[0]
        body = body.replace('/etc/', './').replace('hostname -F ./hostname', 'cp ./hostname ./applied')
        lookup = 'lookup() { echo "$VALUE"; return "$RC"; }\n'
        for value, rc in (('error', '1'), ('', '0'), ('FX-1', '0')):
            with self.subTest(value=value, rc=rc), host_work.session() as work:
                run = subprocess.run(['/bin/sh', '-e', '-c', lookup+body], cwd=work, capture_output=True,
                                     env=dict(os.environ, VALUE=value, RC=rc))
                if value != 'FX-1':
                    self.assertNotEqual(run.returncode, 0)
                    self.assertEqual(list(work.iterdir()), [])
                    (work/'issue').write_text('existing\n')
                    retry = subprocess.run(['/bin/sh', '-e', '-c', lookup+body], cwd=work, capture_output=True,
                                           env=dict(os.environ, VALUE=value, RC=rc))
                    self.assertEqual(retry.returncode, 0)
                    self.assertEqual(list(work.iterdir()), [work/'issue'])
                    self.assertEqual((work/'issue').read_text(), 'existing\n')
                else:
                    self.assertEqual(run.returncode, 0)
                    self.assertEqual((work/'applied').read_text(), 'FX1\n')
                    self.assertEqual((work/'hosts').read_text(), '127.0.0.1 FX1 localhost\n')
                    self.assertEqual((work/'issue').read_text(), 'FX-1\n')

    def test_tracker_requires_successful_private_session_directories(self):
        tracker = self.project()['tracker-init']
        self.assertNotIn('start on ', tracker)
        self.assertIn('task\nscript\nset -e', tracker)
        self.assertIn('set +e\n    touch_dir() {', tracker)
        self.assertNotIn('metadata-', tracker)
        self.assertNotIn('/*', tracker)
        for path in ('/home/user/.cache/tracker', '/home/user/.local/share/tracker/data'):
            self.assertIn('chmod 0700 '+path, tracker)
            self.assertIn('chown user:users '+path, tracker)


if __name__ == '__main__':
    unittest.main()
