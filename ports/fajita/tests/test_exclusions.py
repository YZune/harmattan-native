"""Host checks for the subtractive PR1.3 exclusion and whiteout registries."""
import os
from pathlib import Path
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
        names = ('ssh', 'sim-snitch', 'rich-core-dumps', 'klogd', 'syslogd', 'no-bme', 'aegis', 'xsession/group-actd-daemons',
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

    def test_no_bme_and_aegis_cannot_enable_board_maintenance_or_securityfs(self):
        for name in ('bme', 'check_wipe', 'enable-swap', 'xsession/act-dead-charging-indicator'):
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
        for name in ('ssh', 'klogd', 'syslogd', 'rich-core-dumps', 'aegis', 'no-bme', 'sysconfig-early', 'group-console'):
            self.assertIn('mandatory /etc/init/'+name+'.conf', files['etc/init.conf'].decode().splitlines())
        group = files['etc/init/group-mce.conf'].decode()
        self.assertEqual(audit.job(group)[3], 'mce|ssh|ohmd|sensord|rich-core-dumps')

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
        self.assertEqual(audit.job(files['etc/init/group-dbus.conf'].decode())[3], 'dbus|gconfd|no-bme')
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
        self.assertNotIn('/etc/init.d/rcS', early)
        self.assertNotIn('/sbin/sysctl', early)
        console = files['etc/init/group-console.conf'].decode()
        self.assertEqual(audit.job(console)[:4],
                         ['stopped sysconfig-early RESULT=ok', 'core_shutdown', '', 'klogd|syslogd|tracker-init'])
        self.assertNotIn('start on ', files['etc/init/tracker-init.conf'].decode())
        if not Path('/bin/bash').is_file():
            return
        # Execute the projected retail counter twice in private RAM-like state.
        script = early.split('\nscript\n', 1)[1].split('\nend script', 1)[0]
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
                         'etc/init/xsession/act-dead-charging-indicator.conf', 'etc/init/xsession/usb_moded.conf',
                         'etc/init/hal.conf', 'usr/sbin/hald', 'etc/dbus-1/system.d/hal.conf'} <= whiteouts)

    def test_metadata_and_whiteout_uniqueness(self):
        all_entries = (
            *exclusions.OPTIONAL_GAMES,
            *exclusions.EXCLUDED_JOBS.values(),
            *exclusions.EXCLUDED_DBUS_SYSTEM_CONFS.values(),
            *exclusions.MASKED_PATHS.values(),
            *exclusions.UPSTART_ADAPTATIONS.values(),
            *exclusions.SCRIPT_ADAPTATIONS.values(),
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
            'group-console': ('start on stopped sysconfig-early\npost-start script\n'
                              'if [ $RUNLEVEL -eq 0 ] || [ $RUNLEVEL -eq 6 ]; then\nexit 0\nfi\n'
                              'start --no-wait klogd || true\nstart syslogd  || true\nstart ttyS0 || true\n'
                              'start mount-home\nstart tracker-init || true\nstart rich-core-pattern\nend script\n'),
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
                         'mandatorybinary /usr/bin/aegis-session\nmandatory /etc/init/xsession/load-launcher.sh\n')
        for path in self.pins:
            with self.subTest(path=path), patch.dict(self.files, {path: self.files[path]+b'# drift\n'}):
                with self.assertRaisesRegex(ValueError, 'wrong retail Upstart input'):
                    self.project()
        for event in ('', 'mode\nstart bme', 'board-panel'):
            with self.assertRaisesRegex(ValueError, 'readiness event'):
                self.project(mode=event)

    def test_original_bus_supervision_publication_and_failure_without_reboot(self):
        jobs = self.project()
        self.assertEqual(audit.job(jobs['group-dbus'])[3], 'dbus|gconfd|no-bme|new-retail-job')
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
        self.assertEqual(handoffs, {name for name, data in jobs.items() if 'exec /init ' in data})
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
        for name, order in (('group-mce', 'mce|ssh|ohmd|sensord|rich-core-dumps'), ('group-hal', 'pulseaudio|csd|sscd')):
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

    def test_only_successful_sysconfig_starts_console_and_tracker(self):
        jobs = self.project()
        self.assertEqual(jobs['sysconfig-early'],
                         'start on startup\nscript\ntouch /var/run/first-boot\nlet a=$a+1\nend script\n')
        self.assertEqual(jobs['group-console'],
                         'start on stopped sysconfig-early RESULT=ok\nstop on core_shutdown\npost-start script\n'
                         'if [ $RUNLEVEL -eq 0 ] || [ $RUNLEVEL -eq 6 ]; then\nexit 0\nfi\n'
                         'start --no-wait klogd || true\nstart syslogd  || true\nstart tracker-init || true\nend script\n')
        self.assertEqual([name for name, body in jobs.items() if 'start tracker-init' in body], ['group-console'])
        self.assertIn('start no-bme || true', jobs['group-dbus'].splitlines())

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
