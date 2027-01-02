"""Explicit subtractive exclusion and mask registries for the PR1.3 full baseline.

Every retail file, Upstart job, D-Bus policy, and optional large package is
included by default unless it appears in one of the reviewed registries below
with a category, technical reason, and reopening condition.
"""
from dataclasses import dataclass

from tools.host.checks import require

CATEGORIES = frozenset((
    'optional-game',
    'hardware-incompatible',
    'dangerous-maintenance',
    'aegis-security',
    'diagnostics-isolated',
    'board-superseded-early',
    'radio-policy',
))


@dataclass(frozen=True)
class Exclusion:
    path: str
    category: str
    reason: str
    reopen: str

    def __post_init__(self):
        require(self.path and not self.path.startswith('/') and '//' not in self.path
                and '..' not in self.path.split('/'), f'invalid exclusion path: {self.path!r}')
        require(self.category in CATEGORIES, f'invalid exclusion category: {self.category!r}')
        require(self.reason.strip() and self.reopen.strip(),
                f'exclusion {self.path!r} must state reason and reopening condition')


def _entries(items):
    result = {}
    for path, category, reason, reopen in items:
        require(path not in result, f'duplicate exclusion: {path}')
        result[path] = Exclusion(path, category, reason, reopen)
    return result


GRAPHICS_ADAPTATIONS: dict[str, Exclusion] = _entries((
    ('usr/lib/libEGL.so', 'hardware-incompatible',
     'Retail PowerVR SGX r125 EGL symlink cannot drive Adreno 630; redirect to fajita-app-gl/libEGL.so '
     'so DT_RPATH=/usr/lib and direct GLES2 clients use the Adreno application adapter.',
     'Never applicable on Adreno hardware.'),
    ('usr/lib/libGLESv2.so', 'hardware-incompatible',
     'Retail PowerVR SGX r125 GLESv2 symlink cannot drive Adreno 630; redirect to fajita-app-gl/libGLESv2.so '
     'so DT_RPATH=/usr/lib and direct GLES2 clients use the Adreno application adapter.',
     'Never applicable on Adreno hardware.'),
))

# Orphaned launcher/service entries belonging to each optional preinstalled game.
# Masked via OverlayFS whiteouts only when the corresponding /opt game directory is trimmed.
OPTIONAL_GAME_ENTRIES: dict[str, tuple[str, ...]] = {
    'opt/realgolf2011': (
        'usr/share/applications/realgolf2011.desktop',
    ),
    'opt/gof2': (
        'usr/share/applications/gof2.desktop',
        'usr/share/dbus-1/services/com.ngi.gof2.service',
    ),
    'opt/ea-mobile-nfsshift': (
        'usr/share/applications/ea-mobile-nfsshift.desktop',
        'opt/usr/bin/ea-mobile-nfsshift',
    ),
}

# Three preinstalled /opt games totaling 780,185,999 bytes by path.
# Separated by default from the RAM OverlayFS baseline so the full remaining
# PR1.3 filesystem transfers and mounts at roughly half the cost.
OPTIONAL_GAMES: tuple[Exclusion, ...] = (
    Exclusion(
        'opt/realgolf2011',
        'optional-game',
        'Preinstalled commercial 3D game directory (~250+ MB) excluded from default base layer.',
        'Re-enable as an explicit optional package or with --full retail layer packing.',
    ),
    Exclusion(
        'opt/gof2',
        'optional-game',
        'Preinstalled Galaxy on Fire 2 game directory excluded from default base layer.',
        'Re-enable as an explicit optional package or with --full retail layer packing.',
    ),
    Exclusion(
        'opt/ea-mobile-nfsshift',
        'optional-game',
        'Preinstalled Need for Speed Shift game directory excluded from default base layer.',
        'Re-enable as an explicit optional package or with --full retail layer packing.',
    ),
)

EXCLUDED_JOBS: dict[str, Exclusion] = _entries((
    # hardware-incompatible (12)
    ('etc/init/bme.conf', 'hardware-incompatible',
     'Nokia N9 BME battery/charging daemon talks to OMAP3/TWL4030 hardware; 6T uses bq27xxx gauge.',
     'Never enable N9 charging control on 6T; replace via 6T battery socket adapter only.'),
    ('etc/init/dsme-thermal.conf', 'hardware-incompatible',
     'Deletes the surface temperature settings and can select wider thermal limits for test releases.',
     'Revisit only when a reviewed 6T thermal policy can safely use these settings.'),
    ('etc/init/hal.conf', 'hardware-incompatible',
     'Legacy HAL daemon targets N9 hardware addons (BME, OMAP3, WL12xx).',
     'Reopen only if a non-excluded PR1.3 client requires a read-only HAL property without N9 addons.'),
    ('etc/init/infoserver.conf', 'hardware-incompatible',
     'The N9 factory information server requires PhoNet and CAL access unavailable in the offline 6T guest.',
     'Revisit only for a supported, isolated factory protocol consumer.'),
    ('etc/init/sgx.conf', 'hardware-incompatible',
     'Loads PowerVR SGX kernel module and firmware absent on 6T.',
     'Never applicable on Adreno hardware.'),
    ('etc/init/select-usb-module.conf', 'hardware-incompatible',
     'Selects N9 OMAP musb gadget drivers; outer 6T PID 1 owns USB gadget pairing.',
     'Reopen only for non-paired standalone USB mode after explicit board review.'),
    ('etc/init/udev.conf', 'hardware-incompatible',
     'Retail udevd would create conflicting device nodes and run N9 hardware rules.',
     'Reopen only with a scoped rule set inside a non-privileged namespace.'),
    ('etc/init/udevtrigger.conf', 'hardware-incompatible',
     'Replays kernel uevents into retail udev rules written for N9 hardware.',
     'Depends on reopening udev.conf with 6T-safe rules.'),
    ('etc/init/xsession/extra-modules.conf', 'hardware-incompatible',
     'Loads OMAP3/N9 extra kernel modules not present on Linux 7.3.9 SDM845.',
     'Never applicable on 6T.'),
    ('etc/init/xsession/mxt-configure.conf', 'hardware-incompatible',
     'Configures Atmel maXTouch controller; 6T uses Synaptics RMI4 touchscreen.',
     'Never applicable on Synaptics RMI4 hardware.'),
    ('etc/init/xsession/usb_moded.conf', 'hardware-incompatible',
     'Switches USB gadget roles/modes; outer 6T PID 1 owns paired USB transport and fastboot return.',
     'Reopen only for standalone installed mode after companion USB ownership review.'),
    ('etc/init/xsession/wl1271-cal.conf', 'hardware-incompatible',
     'TI WL1271 Wi-Fi calibration tool; 6T uses Qualcomm WCN3990 (ath10k_snoc).',
     'Never applicable on WCN3990 hardware.'),

    # dangerous-maintenance (11)
    ('etc/init/boot-watchdog.conf', 'dangerous-maintenance',
     'After 300 seconds the watcher fails under the retail reboot directive.',
     'Revisit only when the outer supervisor can safely own timeout recovery.'),
    ('etc/init/check_malf.conf', 'dangerous-maintenance',
     'The malfunction handler can load the N9 USB gadget, start services and force a restart or power-off.',
     'Revisit only with isolated diagnostic actions and board-owned recovery.'),
    ('etc/init/check_wipe.conf', 'dangerous-maintenance',
     'Retail factory-wipe trigger job; unsafe on a paired test phone.',
     'Permanently excluded from RAM sessions and unapproved builds.'),
    ('etc/init/enable-swap.conf', 'dangerous-maintenance',
     'Loads ramzswap and can initialize an encrypted MTD backing device, depending on memory and partition layout.',
     'Revisit only with an approved bounded swap policy managed by the board.'),
    ('etc/init/flash-check.conf', 'dangerous-maintenance',
     'In FLASH mode the retail job changes the CPU governor, runs the N9 flasher and requests a reboot.',
     'Keep flashing and power control outside paired RAM sessions.'),
    ('etc/init/mount-home.conf', 'dangerous-maintenance',
     'Can change partition types and repair N9 filesystems before mounting persistent home and MyDocs volumes.',
     'Revisit only after a separate persistent-storage layout review.'),
    ('etc/init/reboot.conf', 'dangerous-maintenance',
     'Invokes hardware reboot directly from guest Upstart.',
     'Outer 6T supervisor owns reboot/fastboot return.'),
    ('etc/init/reboot-failsafe.conf', 'dangerous-maintenance',
     'Failsafe hardware reboot path from guest Upstart.',
     'Outer 6T supervisor owns reboot/fastboot return.'),
    ('etc/init/shutdown.conf', 'dangerous-maintenance',
     'Invokes hardware power-off directly from guest Upstart.',
     'Outer 6T supervisor owns shutdown and fastboot return.'),
    ('etc/init/shutdown-failsafe.conf', 'dangerous-maintenance',
     'Failsafe hardware power-off path from guest Upstart.',
     'Outer 6T supervisor owns shutdown and fastboot return.'),
    ('etc/init/xsession/pkgm-timed-checks.conf', 'dangerous-maintenance',
     'The installed timedtasker registers a package cache refresh with the alarm service.',
     'Revisit after package sources and scheduled operations are safe for the selected network profile.'),

    # aegis-security (1)
    ('etc/init/aegisfs.conf', 'aegis-security',
     'The retail credential filesystem requires FUSE and Nokia services absent from the offline guest.',
     'Revisit when credential storage can operate with the available guest interfaces.'),

    # diagnostics-isolated (6)
    ('etc/init/dnsmasq.conf', 'diagnostics-isolated',
     'The loopback DNS forwarder accepts D-Bus configuration and can query external resolvers.',
     'Revisit with isolated resolver inputs, D-Bus control and guest restart handling.'),
    ('etc/init/group-local-test-mode.conf', 'diagnostics-isolated',
     'Nokia factory local-test-mode runlevel 3 group.',
     'Excluded from normal user sessions.'),
    ('etc/init/rich-core-pattern.conf', 'diagnostics-isolated',
     'The init.d helper is absent, but rdc_cert_verify can still authorize a write to /proc/sys/fs/suid_dumpable.',
     'Revisit when the guest can run diagnostics without changing the kernel dump policy.'),
    ('etc/init/testserver.conf', 'diagnostics-isolated',
     'Nokia factory test server.',
     'Never enabled in user sessions.'),
    ('etc/init/xsession/immvbsd.conf', 'diagnostics-isolated',
     'This TouchSense bridge listens for UDP discovery and connects to a host. Local feedback uses immvibed.',
     'Reopen only for a separately authorized and isolated host bridge.'),
    ('etc/init/ttyUSB0.conf', 'diagnostics-isolated',
     'Serial getty on USB serial port conflicting with paired USB transport.',
     'Excluded from paired USB sessions.'),

    # board-superseded-early (4)
    ('etc/init/rc-default.conf', 'board-superseded-early',
     'Reads N9 boot state and calls telinit; outer 6T supervisor emits runlevel 2 directly.',
     'Reopen only when full retail runlevel selection is ported without reboot risk.'),
    ('etc/init/runlevel-switch.conf', 'board-superseded-early',
     'Coordinates N9 runlevel transitions across charging/test/user modes.',
     'Reopen once 6T supports multiple retail runlevels safely.'),
    ('etc/init/stserver.conf', 'board-superseded-early',
     'The N9 factory self-test server mounts debugfs and probes board-specific device nodes.',
     'Revisit only with a reviewed, isolated hardware diagnostic interface.'),
    ('etc/init/stserver-normal.conf', 'board-superseded-early',
     'Runs the N9 self-test server after the flash check. The 6T lacks its hardware interfaces.',
     'Revisit alongside a supported self-test service and safe flash-check behavior.'),
))

# The N9 init extension reboots on repeated failure. Keep respawn limits and
# every job itself, including currently dormant jobs with no offline starter.
REBOOT_JOBS = (
    'mce', 'ohmd', 'pulseaudio', 'sensord', 'csd', 'sscd',
    'xsession/applauncherd', 'xsession/contactsd', 'xsession/mcompositor',
    'xsession/mthemedaemon', 'xsession/mthome', 'xsession/policy-cfd',
    'xsession/qmkeyd', 'xsession/sysuid', 'xsession/timed', 'xsession/celluid',
    'xsession/devicelockd', 'xsession/wlancond', 'xsession/wappushd',
)

# The original jobs and their event producers remain the owners. Only the
# launch line hands off to an existing 6T adapter, with the original job name.
EXEC_HANDOFFS = {
    'mce': 'MCE needs the board input namespace and the mode input bridge.',
    'ohmd': 'OHM publishes its real first-start event through the board transport.',
    'sensord': 'The sensor socket and board samples belong to the session account.',
    'csd': 'Run the original CSD launcher on a private network with a writable RAM PID file. '
           'Record the first daily exit before the original post-stop hook to diagnose respawns.',
    'sscd': 'Keep the modem state daemon off the physical radio network.',
    'xsession/icd2': 'ICD needs an isolated network and a writable RAM PID file without N9 IDLETIMER hooks.',
    'xsession/bluetoothd': 'The offline BlueZ protocol service must run without controller setup or hardware power.',
    'xsession/tonegend': 'The board uses the unprivileged no-MCC branch without requesting a SIM identity.',
    'xsession/timed': 'Use the board time device and writable account cache instead of the N9 clock.',
    'xsession/policy-cfd': 'Use the board session bus and account in place of Aegis context credentials.',
    'xsession/qmkeyd': 'Use the board key reader account and session bus in place of Aegis.',
    'xsession/mprogressindicator': 'The startup player receives the real graphics channel and shared GPU memory.',
    'xsession/mthemedaemon': 'Pass the board theme session and descriptor before clients connect.',
    'xsession/applauncherd': 'Pass the application session and DCP adapters to the boot-mode launcher.',
    'xsession/mcompositor': 'Pass the graphics channel and GPU memory to the original compositor.',
    'xsession/sysuid': 'Use the board panel namespace, key input and audio control socket.',
    'xsession/meego-im-uiserver': 'Use the board raster target with an ARGB keyboard shadow.',
    'xsession/mthome': 'The original home process needs the board card socket and graphics target.',
    'xsession/devicelockd': 'Supply the board lock orientation adapter on prestart and respawn.',
    'xsession/celluid': 'Run the original Cell UI with the isolated session environment.',
    'xsession/contactsd': 'The board session provides the contacts database compatibility library.',
    'xsession/immvibed': 'The 6T lacks /component/product. Keep the retail RM-696 parameter link and '
                         'hand the writable RAM FIFO directory to the haptics session.',
    'xsession/ngfd': 'Hand off the board notification session before event playback.',
    'xsession/mfeedbackd': 'Use the board feedback session and logging channel.',
}

DAILY_ADAPTATIONS: dict[str, Exclusion] = _entries((
    ('etc/dbus-1/system-local.conf', 'hardware-incompatible',
     'The daily UIM adapter supplies the SIM1 callbacks but lacks the N9 libsim transaction and lock state. '
     'Keep incompatible SIM calls out. The separate GPRS provider needs the original property calls '
     'for its manager and its single data context.',
     'Reopen each SIM method with the native contract. Drop the GPRS rules when CSD owns the bearer.'),
    ('usr/lib/csd/variant-settings/csd-call', 'hardware-incompatible',
     'The N9 Call plugin competes with the daily voice adapter for com.nokia.csd.Call. '
     'The variant overrides the default after plugin discovery.',
     'Restore ENABLE=1 when the retail plugin is the sole call owner and can drive the 6T modem.'),
    ('etc/default/csd-sms', 'hardware-incompatible',
     'The daily SMS adapter and the N9 SMS plugin both request com.nokia.csd.SMS.',
     'Restore ENABLE=1 when the retail plugin can own the service and handle the 6T SMS transport.'),
    ('etc/dbus-1/session.d/aegis.telepathy-ring.conf', 'aegis-security',
     'Mission Control must reach the running Telepathy ring connection manager for the daily tel account. '
     'Translate its Cellular grant to the session user and keep the original destination.',
     'Restore the credential gate when the session supports per-application Aegis credentials.'),
    *(('etc/dbus-1/'+path, 'aegis-security',
       'Translate the original radio and telephony grants to the account that runs the daily RAM clients.',
       'Restore Aegis credentials when the original per-application identities can be enforced.')
      for path in ('system.d/aegis.csd-call.conf', 'system.d/aegis.csd-gprs.conf',
                   'system.d/aegis.csd-csnet.conf', 'system.d/aegis.csd-sms.conf', 'system.d/aegis.ssc-daemon.conf',
                   'system.d/aegis.mce.conf', 'session.d/aegis.call-ui.conf', 'session.d/aegis.messaging-ui.conf')),
    ('etc/init/xsession/group-networks.conf', 'radio-policy',
     'Measure the original start sequence and query both live bus owners after NETWORKS_STARTED.',
     'Drop the observer when Upstart exposes the event timestamp and both owners directly.'),
    ('etc/init/xsession/wlancond.conf', 'hardware-incompatible',
     'Join the desktop request with WCN3990 readiness before starting the retail daemon.',
     'Restore a direct request when the WLAN driver is available before the desktop starts.'),
    ('etc/init/xsession/bluetoothd.conf', 'hardware-incompatible',
     'Configure the 6T HCI controller before handing it to the original BlueZ service.',
     'Remove the pre-start hook when the driver sets up the controller itself.'),
    ('etc/udhcpc/libicd_network_ipv4.script', 'hardware-incompatible',
     'The 6T lease adapter hands the address and DNS servers back to ICD2 without N9 device tools.',
     'Use the retail script when its device and DHCP helpers work on this board.'),
    *(('etc/gprs/icd-gprs-'+action+'.sh', 'hardware-incompatible',
       'Route the ICD2 bearer event through the board RMNET adapter.',
       'Use the original script when the bearer implements the N9 network interface.')
      for action in ('up', 'down')),
    ('etc/resolv.conf', 'hardware-incompatible',
     'The RAM desktop and network service share the live resolver file.',
     'Remove the link when the original resolver owns both interfaces.'),
    ('usr/lib/contextkit/subscriber-plugins/mce-1.so', 'hardware-incompatible',
     'The adapter supplies two missing Qt slots and links to the original MCE subscriber.',
     'Remove the adapter when the subscriber resolves both radio slots itself.'),
    ('usr/share/dbus-1/services/org.freedesktop.Telepathy.ConnectionManager.ring.service', 'hardware-incompatible',
     'The 6T publishes Call and SMS after IMS registration. Hold only the Ring activation until both names '
     'belong to the same verified phone adapter, leaving the account manager independent.',
     'Restore the direct Exec when the telephony backend owns both interfaces before account activation.'),
    ('usr/share/dbus-1/services/org.freedesktop.Telepathy.MissionControl5.service', 'aegis-security',
     'Pass the existing cellular credential adapter to every activation of the original Mission Control.',
     'Restore the declaration when the original cellular credential check works on this kernel.'),
    ('etc/ohm/plugins.d/resource.ini', 'aegis-security',
     'Retail call = creds:Cellular fails libohm_auth.so creds_gettask() without the N9 Aegis LSM on mainline 7.3.9, '
     'blocking OHM volume_mode=call and call-route policy. Omit classes = call and call = creds:Cellular in daily '
     'mode so libohm_resource.so uses its existing default = accept.',
     'Restore classes = call and call = creds:Cellular when the kernel enforces Aegis credentials.'),
))

SCRIPT_ADAPTATIONS: dict[str, Exclusion] = _entries((
    ('etc/init.d/rcS', 'board-superseded-early',
     'Keep the retail utmp setup, /var/run mode 1777 and BASE_OK. The board owns mounts, devices, kernel settings and networking.',
     'Restore the omitted actions only if the guest can own them without affecting the board or rescue path.'),
    ('usr/lib/csd/csd.sh', 'radio-policy',
     'Remove N9 cmt-reset on a stale PID and the OOM write already owned by Upstart.',
     'Revisit only with an approved modem recovery path and a single OOM policy owner.'),
    ('etc/default/csd-gprs', 'hardware-incompatible',
     'The N9 PhoNet plugin cannot initialize here. On daily RAM the RMNET adapter owns the GPRS name.',
     'Restore ENABLE=1 when the original plugin can drive the modem without conflicting with the board adapter.'),
))

OHM_ADAPTATIONS: dict[str, Exclusion] = _entries((
    ('etc/ohm/plugins.d/dres.ini', 'diagnostics-isolated',
     'The retail OHM decision engine enables a TCP debug console on every interface. '
     'The RAM desktop uses the original rules without a network console.',
     'Remove the override when the retail configuration no longer enables remote diagnostics.'),
))

STANDBY_ADAPTATIONS: dict[str, Exclusion] = _entries((
    ('etc/prestart/nokia.conf', 'hardware-incompatible',
     'Camera prestart covers Home. Offline, daily and resident desktops keep the original CallUi prestart '
     'priority 1 entry so applifed, applauncherd (invoker --type=m) and D-Bus own its lifecycle.',
     'Restore Camera when it stays in the background.'),
))

CLOCK_ADAPTATIONS: dict[str, Exclusion] = _entries((
    ('etc/localtime', 'board-superseded-early',
     'The unconfigured N9 uses UTC. Set the guest zone in RAM before Qt and sysuid start.',
     'Remove when the original first-use session supplies a zone shared with the board.'),
    ('usr/share/timed/customization.data', 'board-superseded-early',
     'Use the same fixed zone and 24-hour clock as the board. Disable automatic clock and zone changes.',
     'Revisit when the session has a trusted network time source and saves the user’s chosen zone.'),
))

CALENDAR_ADAPTATIONS: dict[str, Exclusion] = _entries((
    ('usr/share/applications/calendar.desktop', 'board-superseded-early',
     'The original Calendar updater writes its day icon in a private session mount. Home needs that one entry.',
     'Remove the link when the retail updater can publish its own changes directly in the shared RAM root.'),
))

MCE_ADAPTATIONS: dict[str, Exclusion] = _entries((
    ('etc/mce/mce-radio-states.ini', 'radio-policy',
     'Only RAM desktops override the N9 cellular and WLAN defaults. Resident boots and their previews keep them.',
     'Remove when retail defaults leave all individual radios off in the isolated session.'),
    ('var/lib/mce', 'board-superseded-early',
     'The original MCE plugin discards defaults if the session user cannot save them in the empty RAM directory.',
     'Remove when the retail MCE identity can save its own settings in the isolated RAM root.'),
))

# These declarations remain visible and supervised by retail init. Register
# the omitted operations here, separately from whole-file whiteouts.
UPSTART_ADAPTATIONS: dict[str, Exclusion] = _entries((
    ('etc/init.conf', 'board-superseded-early',
     'Mandatory checks cannot resolve whiteouts. All other checks remain in their original order.',
     'Restore each check automatically when its exact path leaves the exclusion registry.'),
    ('etc/init/sysconfig-early.conf', 'board-superseded-early',
     'Run the retail rcS and boot counter without applying N9 sysctl settings to the shared kernel.',
     'Revisit when the guest has isolated kernel settings.'),
    ('etc/init/group-system.conf', 'board-superseded-early',
     'Retain the original BASE_OK trigger, skip masked jobs and stop the group at core shutdown.',
     'Restore skipped starts with their jobs. Revisit the stop condition when guest init owns shutdown.'),
    *(('etc/init/'+name+'.conf', 'aegis-security',
       'Run the retail setup unchanged and stop this group when the RAM supervisor ends the session.',
       'Remove the stop condition when guest init owns the full shutdown sequence.')
      for name in ('aegis', 'aegis-session')),
    ('etc/init/timeconfig.conf', 'board-superseded-early',
     'Check the board-supplied time. The RAM kernel has no RTC and the guest must not set the shared clock.',
     'Revisit RTC access and clock changes only with an independent guest clock and safe time source.'),
    ('etc/init/group-console.conf', 'board-superseded-early',
     'Require successful early setup, skip masked jobs and stop this group on core shutdown.',
     'Restore each skipped start with its job. Revisit the guards when guest init owns shutdown and recovery.'),
    ('etc/init/ttyS0.conf', 'diagnostics-isolated',
     'The guest has no UART or serial console flag. Use the original exit 99 if either check fails.',
     'Revisit only with a separately approved serial console and valid device flags.'),
    ('etc/init/group-dbus.conf', 'board-superseded-early',
     'The paired supervisor ends the session with core shutdown while retaining all retail starts.',
     'Remove the stop condition when guest init owns the complete shutdown sequence.'),
    ('etc/init/sysconfig-middle.conf', 'board-superseded-early',
     'Keep the public model banner. Set the isolated host name only with a valid product key.',
     'Revisit the omitted release prompt and Bluetooth write when both interfaces are available.'),
    ('etc/init/sysconfig-late.conf', 'board-superseded-early',
     'Keep user directories and boot ID. The board owns devices, entropy, DSME startup, the FIFO and updates.',
     'Revisit each omitted operation when it has an isolated interface and a single owner.'),
    ('etc/init/xsession/signal-applauncherd.conf', 'board-superseded-early',
     'Newly forked boosters can still have the launcher name. Keep BASE_BOOT_DONE and target the original pidfd.',
     'Restore the name lookup when it can identify only the same supervised launcher throughout a fork.'),
    ('etc/init/xsession/init-done.conf', 'board-superseded-early',
     'The N9 release key is unavailable and the RAM guest cannot change the CPU governor.',
     'Revisit only with a board release key and a compatible CPU frequency policy.'),
    ('etc/init/dbus.conf', 'dangerous-maintenance',
     'Bound restarts, return a real socket failure without reboot and prepare the shared volatile PID directory.',
     'Reconsider PID directory setup if the board stops sharing it. Keep power actions outside guest init.'),
    ('etc/init/xsession/dbus.conf', 'dangerous-maintenance',
     'Start before X, skip completed FD waits and bound retries without reboot. Stop on core shutdown if X fails.',
     'Restore group-desktop startup and the sole xsession stop trigger when the bus no longer starts before X.'),
    ('etc/init/gconfd.conf', 'dangerous-maintenance',
     'Keep GConf on the session account and leave reboot decisions to the outer supervisor.',
     'Revisit the account handoff when the retail session credentials are available.'),
    ('etc/init/tracker-init.conf', 'aegis-security',
     'Metadata directories in the temporary home require session access without Aegis supplementary groups.',
     'Restore the original ownership and modes when Tracker can access the metadata groups.'),
    ('etc/init/group-dsme.conf', 'hardware-incompatible',
     'Wait for the board heartbeat listener. Omit N9 USB selection, BME, its success signals and thermal setup.',
     'Revisit if a real board battery service supplies a compatible readiness contract.'),
    ('etc/init/dsme.conf', 'hardware-incompatible',
     'The N9 watchdog and boot-state queries require CAL. The existing board adapter supplies the heartbeat.',
     'Revisit when the retail DSME supervisor can use the board heartbeat and volatile boot state directly.'),
    ('etc/init/group-mce.conf', 'board-superseded-early',
     'Gate the original MCE group on DSME and sampled sensors in place of the N9 stserver self-test.',
     'Restore the original trigger only if the board has a compatible self-test producer.'),
    ('etc/init/group-hal.conf', 'hardware-incompatible',
     'Wait for the same samples as MCE. Omit excluded daemons and the N9 bridgedriver module.',
     'Revisit after a real hardware provider needs the HAL contract.'),
    ('etc/init/group-x.conf', 'hardware-incompatible',
     'Wait for the panel and input channels instead of stserver. Omit the SGX driver but keep the watcher.',
     'Revisit if the display and input drivers supply equivalent retail readiness.'),
    ('etc/init/pvrsrv-watch.conf', 'hardware-incompatible',
     'The retail watcher exits cleanly if debugfs is absent. Treat exit 0 as normal to prevent a respawn loop.',
     'Restore the original exit handling only where the PowerVR recovery monitor can stay active.'),
    ('etc/init/xomap.conf', 'hardware-incompatible',
     'Hand Xorg its actual board descriptors, stop with group-x instead of SGX and disable guest reboot.',
     'Revisit when Xorg can open the panel and input devices directly.'),
    ('etc/init/xsession.conf', 'board-superseded-early',
     'Require successful Tracker preparation and board desktop channels alongside Xorg readiness.',
     'Remove the extra gate once Xorg readiness alone guarantees all desktop channels.'),
    ('etc/init/xsession/group-desktop.conf', 'radio-policy',
     'Skip excluded jobs, the already requested bus and offline WLAN and WAP starts. Keep the bus wait.',
     'Restore the bus start with its original trigger. Restore radio starts only on approved hardware paths.'),
    ('etc/init/pulseaudio.conf', 'hardware-incompatible',
     'Omit OMAP and DAC33 mixer writes, select board audio routing and disable guest reboot.',
     'Revisit the startup command after the original sound configuration supports the board mixer.'),
    *(('etc/init/'+name+'.conf', 'radio-policy' if name in (
       'csd', 'sscd', 'xsession/icd2', 'xsession/bluetoothd', 'xsession/tonegend')
       else 'hardware-incompatible', reason+(' Disable guest reboot.' if name in REBOOT_JOBS else ''),
       'Restore product selection when the board supplies a product key with matching TouchSense parameters.'
       if name == 'xsession/immvibed' else
       'Restore the direct launch once this service can use its board interface without the adapter.')
      for name, reason in EXEC_HANDOFFS.items()),
    *(('etc/init/'+name+'.conf', 'dangerous-maintenance',
       'A failed retail service must not reboot a temporary RAM session.',
       'Keep reboot disabled while the outer supervisor owns recovery and power actions.')
      for name in REBOOT_JOBS if name not in EXEC_HANDOFFS and name != 'pulseaudio'),
))

# These retail files remain visible with narrowly scoped edits. Neither
# the activation declaration nor the original launch helper is masked.
DBUS_ADAPTATIONS: dict[str, Exclusion] = _entries((
    ('etc/dbus-1/system.conf', 'aegis-security',
     'The retail helper returned Spawn.PermissionsInvalid for SystemInfo without Aegis. '
     'Run SystemInfo and live EAP as the session user. Check the stock wrapper before assigning '
     'network capabilities to eapd.real alone. '
     'Pass other requests to the retail helper.',
     'Remove the dispatch adapter when the retail helper can activate both services without elevated rights.'),
    ('etc/dbus-1/system.d/sysinfod.conf', 'aegis-security',
     'Only the session account running the original SystemInfo binary needs ownership of its bus name.',
     'Restore the original owner together with native SystemInfo activation.'),
    ('etc/dbus-1/system.d/ohm.conf', 'aegis-security',
     'OHM runs as user. Only root can grant the player resource set and the two sysuid '
     'volume key sets for the menu and volume bar under the original rules.',
     'Remove the user grant when OHM can send the callback under its original identity.'),
    ('etc/dbus-1/system.d/NetworkManager.conf', 'aegis-security',
     'The retail ICD2 NetworkManager plugin runs in the isolated user process. '
     'Only root could own org.freedesktop.NetworkManager under the original rule.',
     'Restore the original owner when ICD2 no longer needs the offline user handoff.'),
))

EXCLUDED_DBUS_SYSTEM_CONFS: dict[str, Exclusion] = _entries((
    ('etc/dbus-1/system.d/hal.conf', 'hardware-incompatible',
     'Legacy HAL daemon policy; HAL is excluded on 6T.',
     'Reopen alongside etc/init/hal.conf.'),
    ('etc/dbus-1/system.d/aegis.usb-moded.conf', 'hardware-incompatible',
     'USB mode-switching daemon policy; outer 6T PID 1 owns paired USB transport.',
     'Reopen alongside etc/init/xsession/usb_moded.conf.'),
    ('etc/dbus-1/system.d/dnsmasq.conf', 'diagnostics-isolated',
     'Allows root to own and control the excluded DNS forwarder on the system bus.',
     'Reopen alongside etc/init/dnsmasq.conf.'),
    ('etc/dbus-1/system.d/com.nokia.simlock.conf', 'radio-policy',
     'SIM lock mutation policy excluded to preserve radio restrictions.',
     'Reopen only under explicit cellular security review.'),
    ('etc/dbus-1/system.d/pkgmgrd.conf', 'dangerous-maintenance',
     'Privileged package installation daemon policy excluded in RAM baseline.',
     'Reopen only for authorized local package installation support.'),
    ('etc/dbus-1/system.d/aegis.package-manager.conf', 'dangerous-maintenance',
     'Aegis package-manager privilege policy excluded in RAM baseline.',
     'Reopen alongside pkgmgrd.conf.'),
    ('etc/dbus-1/system.d/nfcd.conf', 'hardware-incompatible',
     'N9 NFC daemon policy; OnePlus 6T NFC driver is not wired.',
     'Reopen once 6T NFC hardware adapter is implemented.'),
    ('etc/dbus-1/system.d/nfc_ui.conf', 'hardware-incompatible',
     'N9 NFC UI policy; depends on nfcd.',
     'Reopen alongside nfcd.conf.'),
))

# Binaries/scripts hidden via OverlayFS whiteouts so accidental invocations fail
# cleanly with ENOENT instead of touching hardware, flash, or reboot syscalls.
MASKED_PATHS: dict[str, Exclusion] = _entries((
    ('sbin/reboot', 'dangerous-maintenance',
     'Direct hardware reboot binary; outer 6T supervisor owns reboot/fastboot return.',
     'Permanently masked in guest OverlayFS root.'),
    ('sbin/halt', 'dangerous-maintenance',
     'Direct hardware halt symlink; outer 6T supervisor owns power state.',
     'Permanently masked in guest OverlayFS root.'),
    ('sbin/poweroff', 'dangerous-maintenance',
     'Direct hardware poweroff symlink; outer 6T supervisor owns power state.',
     'Permanently masked in guest OverlayFS root.'),
    ('sbin/shutdown', 'dangerous-maintenance',
     'Direct shutdown binary; outer 6T supervisor owns power state.',
     'Permanently masked in guest OverlayFS root.'),
    ('usr/sbin/bme_RX-71', 'hardware-incompatible',
     'N9 battery/charger daemon binary targeting OMAP3/TWL4030 hardware.',
     'Never enable N9 charging control on 6T.'),
    ('usr/sbin/hald', 'hardware-incompatible',
     'Legacy N9 HAL daemon binary.',
     'Reopen alongside etc/init/hal.conf.'),
    ('usr/sbin/usb_moded', 'hardware-incompatible',
     'N9 USB gadget mode switcher conflicting with paired USB transport.',
     'Reopen alongside etc/init/xsession/usb_moded.conf.'),
    ('usr/sbin/check_malf', 'dangerous-maintenance',
     'N9 flash malfunction checker.',
     'Never applicable on 6T UFS layout.'),
    ('usr/sbin/enter_malf', 'dangerous-maintenance',
     'Writes N9 malfunction state flags.',
     'Never applicable on 6T UFS layout.'),
    ('usr/sbin/fiasco-flasher', 'dangerous-maintenance',
     'N9 firmware flasher binary.',
     'Permanently masked on 6T.'),
    ('usr/sbin/fiasco-flasher-stage', 'dangerous-maintenance',
     'N9 firmware flash staging helper.',
     'Permanently masked on 6T.'),
    ('usr/sbin/fiasco-flasher-update', 'dangerous-maintenance',
     'N9 firmware flash update helper.',
     'Permanently masked on 6T.'),
    ('usr/sbin/flash_erase', 'dangerous-maintenance',
     'Raw MTD flash erase utility.',
     'Permanently masked on 6T.'),
    ('usr/sbin/flash_eraseall', 'dangerous-maintenance',
     'Raw MTD flash full-erase utility.',
     'Permanently masked on 6T.'),
    ('usr/sbin/flashcp', 'dangerous-maintenance',
     'Raw MTD flash write utility.',
     'Permanently masked on 6T.'),
    ('sbin/mkfs.ext3', 'dangerous-maintenance',
     'Filesystem formatting utility masked inside guest RAM root.',
     'Permanently masked in guest OverlayFS root.'),
    ('sbin/mkfs.ext4', 'dangerous-maintenance',
     'Filesystem formatting utility masked inside guest RAM root.',
     'Permanently masked in guest OverlayFS root.'),
))


def partition_jobs(retail_jobs: set[str]) -> tuple[list[str], dict[str, Exclusion]]:
    """Split all retail Upstart job paths into (included_by_default, excluded).

    Every job present in retail_jobs that is NOT explicitly listed in
    EXCLUDED_JOBS is included automatically (subtractive default).
    """
    missing = sorted(set(EXCLUDED_JOBS) - retail_jobs)
    require(not missing, f'excluded jobs absent from retail inventory: {missing}')
    included = sorted(retail_jobs - set(EXCLUDED_JOBS))
    return included, dict(EXCLUDED_JOBS)


def whiteout_paths(retail_paths: set[str] | None = None, *, excluded_games=()) -> list[str]:
    """Return sorted OverlayFS whiteout destinations relative to the guest root."""
    known_games = {item.path for item in OPTIONAL_GAMES}
    extra: set[str] = set()
    for game in excluded_games:
        require(game in known_games, f'unknown optional game exclusion: {game!r}')
        extra.update(OPTIONAL_GAME_ENTRIES[game])
    combined = set(EXCLUDED_JOBS) | set(EXCLUDED_DBUS_SYSTEM_CONFS) | set(MASKED_PATHS) | extra
    if retail_paths is not None:
        missing = sorted(combined - retail_paths)
        require(not missing, f'whiteout targets absent from retail filesystem: {missing}')
    return sorted(combined)


def summary() -> dict[str, object]:
    by_category: dict[str, int] = {}
    for entry in (*OPTIONAL_GAMES, *EXCLUDED_JOBS.values(),
                  *EXCLUDED_DBUS_SYSTEM_CONFS.values(), *MASKED_PATHS.values()):
        by_category[entry.category] = by_category.get(entry.category, 0) + 1
    return {
        'optional_games': len(OPTIONAL_GAMES),
        'graphics_adaptations': len(GRAPHICS_ADAPTATIONS),
        'excluded_jobs': len(EXCLUDED_JOBS),
        'excluded_dbus_system_confs': len(EXCLUDED_DBUS_SYSTEM_CONFS),
        'masked_paths': len(MASKED_PATHS),
        'whiteouts': len(whiteout_paths()),
        'by_category': dict(sorted(by_category.items())),
    }
