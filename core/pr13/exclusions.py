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
    # hardware-incompatible (17)
    ('etc/init/bme.conf', 'hardware-incompatible',
     'Nokia N9 BME battery/charging daemon talks to OMAP3/TWL4030 hardware; 6T uses bq27xxx gauge.',
     'Never enable N9 charging control on 6T; replace via 6T battery socket adapter only.'),
    ('etc/init/no-bme.conf', 'hardware-incompatible',
     'N9 fallback path when BME is absent; superseded by 6T board battery adapter.',
     'Revisit only if the 6T battery adapter migrates behind an N9-compatible Upstart unit.'),
    ('etc/init/dsme-thermal.conf', 'hardware-incompatible',
     'N9 thermal zone monitor targets OMAP3 sensors and may trigger unsafe shutdowns.',
     'Reopen after mapping SDM845 thermal policies through a reviewed 6T thermal adapter.'),
    ('etc/init/hal.conf', 'hardware-incompatible',
     'Legacy HAL daemon targets N9 hardware addons (BME, OMAP3, WL12xx).',
     'Reopen only if a non-excluded PR1.3 client requires a read-only HAL property without N9 addons.'),
    ('etc/init/infoserver.conf', 'hardware-incompatible',
     'N9 device info daemon reads OMAP3/CAL partitions absent on 6T.',
     'Reopen if replaced by a read-only 6T sysinfo provider backing the same job name.'),
    ('etc/init/pvrsrv-watch.conf', 'hardware-incompatible',
     'PowerVR SGX kernel watchdog; 6T uses Adreno 630 / freedreno.',
     'Never applicable on Adreno hardware.'),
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
    ('etc/init/xsession/act-dead-charging-indicator.conf', 'hardware-incompatible',
     'N9 acting-dead charging mode UI relies on BME and N9 charger path.',
     'Reopen only when an isolated 6T offline-charging UX is designed and reviewed.'),
    ('etc/init/xsession/extra-modules.conf', 'hardware-incompatible',
     'Loads OMAP3/N9 extra kernel modules not present on Linux 7.3.9 SDM845.',
     'Never applicable on 6T.'),
    ('etc/init/xsession/group-actd-daemons.conf', 'hardware-incompatible',
     'Groups acting-dead charging daemons tied to N9 BME and runlevel 5.',
     'Depends on reopening acting-dead charging mode on 6T.'),
    ('etc/init/xsession/immvbsd.conf', 'hardware-incompatible',
     'Immersion N9 vibrator hardware daemon; 6T uses qcom spmi-haptics via board adapter.',
     'Reopen only if a 6T kernel/userspace bridge exposes the N9 immvbsd device contract.'),
    ('etc/init/xsession/mxt-configure.conf', 'hardware-incompatible',
     'Configures Atmel maXTouch controller; 6T uses Synaptics RMI4 touchscreen.',
     'Never applicable on Synaptics RMI4 hardware.'),
    ('etc/init/xsession/usb_moded.conf', 'hardware-incompatible',
     'Switches USB gadget roles/modes; outer 6T PID 1 owns paired USB transport and fastboot return.',
     'Reopen only for standalone installed mode after companion USB ownership review.'),
    ('etc/init/xsession/wl1271-cal.conf', 'hardware-incompatible',
     'TI WL1271 Wi-Fi calibration tool; 6T uses Qualcomm WCN3990 (ath10k_snoc).',
     'Never applicable on WCN3990 hardware.'),

    # dangerous-maintenance (12)
    ('etc/init/boot-watchdog.conf', 'dangerous-maintenance',
     'N9 boot-loop watchdog may trigger reboot/wipe actions incompatible with RAM sessions.',
     'Never enable in RAM sessions; review separately for resident deployments.'),
    ('etc/init/check_malf.conf', 'dangerous-maintenance',
     'Checks N9 malfunction state flags in CAL/flash partitions.',
     'Never enable against 6T flash partitions.'),
    ('etc/init/check_wipe.conf', 'dangerous-maintenance',
     'Retail factory-wipe trigger job; unsafe on a paired test phone.',
     'Permanently excluded from RAM sessions and unapproved builds.'),
    ('etc/init/enable-swap.conf', 'dangerous-maintenance',
     'Attempts to enable N9 swap partition or swapfile on persistent storage.',
     'Reopen only if an explicit bounded RAM/zram swap policy is approved.'),
    ('etc/init/flash-check.conf', 'dangerous-maintenance',
     'Verifies N9 eMMC/flash layout and blocks boot on mismatch.',
     'Never applicable to 6T UFS layout.'),
    ('etc/init/mount-home.conf', 'dangerous-maintenance',
     'Mounts N9 persistent /home partition; 6T RAM sessions use volatile tmpfs.',
     'Reopen only for explicit persistent-storage designs (not RAM OverlayFS).'),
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
    ('etc/init/xsession/backup-framework.conf', 'dangerous-maintenance',
     'Runs retail restore/backup state hooks targeting N9 persistent storage.',
     'Reopen only when isolated to volatile or authorized MyDocs storage.'),
    ('etc/init/xsession/pkgm-timed-checks.conf', 'dangerous-maintenance',
     'Scheduled package-manager checks for retired Nokia repositories.',
     'Reopen only if an approved local/custom package feed is configured.'),

    # aegis-security (3)
    ('etc/init/aegis.conf', 'aegis-security',
     'Requires Nokia Aegis LSM kernel hooks not present on mainline Linux 7.3.9.',
     'Replaced by standard Unix UID/GID shim (aegis-exec) and translated D-Bus policies.'),
    ('etc/init/aegis-session.conf', 'aegis-security',
     'Sets Aegis session credentials via missing kernel LSM interface.',
     'Reopen when the original session helper can publish credentials without the missing LSM.'),
    ('etc/init/aegisfs.conf', 'aegis-security',
     'Mounts Aegis credential filesystem unsupported by Linux 7.3.9.',
     'Not applicable without Aegis LSM in kernel.'),

    # diagnostics-isolated (13)
    ('etc/init/dnsmasq.conf', 'diagnostics-isolated',
     'Tethering DNS/DHCP daemon kept out of default offline RAM baseline.',
     'Reopen when mobile hotspot/tethering is explicitly authorized and scoped.'),
    ('etc/init/group-local-test-mode.conf', 'diagnostics-isolated',
     'Nokia factory local-test-mode runlevel 3 group.',
     'Excluded from normal user sessions.'),
    ('etc/init/klogd.conf', 'diagnostics-isolated',
     'Reads kernel ring buffer; outer 6T supervisor owns kernel logs and kmsg isolation.',
     'Reopen only for isolated diagnostics with read-only log access.'),
    ('etc/init/rich-core-dumps.conf', 'diagnostics-isolated',
     'Collects full process memory dumps that may exhaust RAM tmpfs.',
     'Reopen only for bounded crash-capture debugging.'),
    ('etc/init/rich-core-pattern.conf', 'diagnostics-isolated',
     'Overwrites kernel core_pattern inside guest namespace.',
     'Excluded to keep host/supervisor crash handling intact.'),
    ('etc/init/sim-snitch.conf', 'diagnostics-isolated',
     'Nokia diagnostic daemon monitoring SIM state.',
     'Excluded from normal offline/daily RAM sessions.'),
    ('etc/init/ssh.conf', 'diagnostics-isolated',
     'Retail SSH server kept off in default paired RAM baseline.',
     'Reopen only for an explicit isolated networking debug profile.'),
    ('etc/init/syslogd.conf', 'diagnostics-isolated',
     'Syslog daemon disabled in minimal RAM OverlayFS baseline; Upstart logs via console file.',
     'Reopen if a PR1.3 service requires /dev/log and tmpfs log rotation is bounded.'),
    ('etc/init/testserver.conf', 'diagnostics-isolated',
     'Nokia factory test server.',
     'Never enabled in user sessions.'),
    ('etc/init/ttyS0.conf', 'diagnostics-isolated',
     'Serial getty on N9 UART ttyS0 absent on 6T.',
     'Never applicable on 6T.'),
    ('etc/init/ttyUSB0.conf', 'diagnostics-isolated',
     'Serial getty on USB serial port conflicting with paired USB transport.',
     'Excluded from paired USB sessions.'),
    ('etc/init/xsession/bugreporter.conf', 'diagnostics-isolated',
     'Nokia bug-reporting daemon targeting retired cloud endpoints.',
     'Excluded unless redirected to a local collector.'),
    ('etc/init/xsession/crash-reporter-daemon.conf', 'diagnostics-isolated',
     'Crash-upload daemon targeting retired Nokia backend and consuming tmpfs.',
     'Reopen only for local crash-log inspection.'),

    # board-superseded-early (10)
    ('etc/init/sysconfig-early.conf', 'board-superseded-early',
     'Early N9 rootfs/device/bootcount setup; outer 6T PID 1 prepares volatile mounts and devices.',
     'Reopen individual sub-tasks only if a retail consumer needs an unprovided file.'),
    ('etc/init/sysconfig-middle.conf', 'board-superseded-early',
     'Mid N9 hardware/fs setup superseded by outer 6T PID 1.',
     'Reopen individual sub-tasks only if a retail consumer needs an unprovided file.'),
    ('etc/init/sysconfig-late.conf', 'board-superseded-early',
     'Late N9 system setup superseded by outer 6T PID 1.',
     'Reopen individual sub-tasks only if a retail consumer needs an unprovided file.'),
    ('etc/init/timeconfig.conf', 'board-superseded-early',
     'Sets N9 hardware RTC/timezone from persistent storage; 6T seeds clock in RAM.',
     'Reopen only if safe read-only timezone setup is wired to RAM seed.'),
    ('etc/init/rc-default.conf', 'board-superseded-early',
     'Reads N9 boot state and calls telinit; outer 6T supervisor emits runlevel 2 directly.',
     'Reopen only when full retail runlevel selection is ported without reboot risk.'),
    ('etc/init/runlevel-switch.conf', 'board-superseded-early',
     'Coordinates N9 runlevel transitions across charging/test/user modes.',
     'Reopen once 6T supports multiple retail runlevels safely.'),
    ('etc/init/stserver.conf', 'board-superseded-early',
     'Nokia boot-state daemon coupled to CAL/flash state flags.',
     'Reopen only behind a read-only RAM boot-state shim.'),
    ('etc/init/stserver-normal.conf', 'board-superseded-early',
     'Triggers N9 normal boot after stserver/flash checks; 6T supplies explicit board readiness.',
     'Reopen alongside a RAM stserver shim.'),
    ('etc/init/group-console.conf', 'board-superseded-early',
     'Starts N9 early console/tracker-init tied to sysconfig-early; 6T handles console privately.',
     'Reopen once sysconfig-early dependencies are decoupled.'),
    ('etc/init/group-system.conf', 'board-superseded-early',
     'Top-level N9 system bootstrap group invoking excluded N9 hardware/maintenance jobs.',
     'Reopen once remaining child jobs have board-safe readiness triggers.'),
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
    'csd': 'Run the original CSD launcher on a private network with a writable RAM PID file.',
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

SCRIPT_ADAPTATIONS: dict[str, Exclusion] = _entries((
    ('usr/lib/csd/csd.sh', 'radio-policy',
     'Remove N9 cmt-reset on a stale PID and the OOM write already owned by Upstart.',
     'Revisit only with an approved modem recovery path and a single OOM policy owner.'),
    ('etc/default/csd-gprs', 'hardware-incompatible',
     'The offline 6T kernel lacks AF_PHONET. GPRS initialization can unregister a null D-Bus path on failure.',
     'Restore ENABLE=1 when GPRS can initialize or defer its channel safely in the isolated offline session.'),
))

MCE_ADAPTATIONS: dict[str, Exclusion] = _entries((
    ('etc/mce/mce-radio-states.ini', 'radio-policy',
     'The N9 enables cellular and WLAN by default. Use the 6T offline master-only defaults in the merged root.',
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
    ('etc/init/group-dbus.conf', 'board-superseded-early',
     'Skip excluded sysconfig-middle and no-bme starts, keeping dbus before gconfd.',
     'Restore individual starts with their jobs when the corresponding exclusions reopen.'),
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
     'The excluded group-console was the sole starter. Metadata group access needs Aegis supplementary groups.',
     'Restore group-console ordering and group modes when the early jobs and metadata groups are available.'),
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
     'Wait for the panel and input channels in place of stserver and skip the excluded SGX jobs.',
     'Revisit if the display and input drivers supply equivalent retail readiness.'),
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
     'Route that exact request to the session user and pass other requests to the retail helper.',
     'Remove the dispatch adapter when the retail helper can activate SystemInfo without elevated rights.'),
    ('etc/dbus-1/system.d/sysinfod.conf', 'aegis-security',
     'Only the session account running the original SystemInfo binary needs ownership of its bus name.',
     'Restore the original owner together with native SystemInfo activation.'),
    ('etc/dbus-1/system.d/ohm.conf', 'aegis-security',
     'OHM runs as user. The retail player needs the grant method on its first resource set, '
     'but only root can send that callback under the original rules.',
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
     'Tethering DNS/DHCP policy excluded from default offline RAM baseline.',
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


def whiteout_paths(retail_paths: set[str] | None = None) -> list[str]:
    """Return sorted OverlayFS whiteout destinations relative to the guest root."""
    combined = set(EXCLUDED_JOBS) | set(EXCLUDED_DBUS_SYSTEM_CONFS) | set(MASKED_PATHS)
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
        'excluded_jobs': len(EXCLUDED_JOBS),
        'excluded_dbus_system_confs': len(EXCLUDED_DBUS_SYSTEM_CONFS),
        'masked_paths': len(MASKED_PATHS),
        'whiteouts': len(whiteout_paths()),
        'by_category': dict(sorted(by_category.items())),
    }
