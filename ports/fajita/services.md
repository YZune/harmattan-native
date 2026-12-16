# Original services and board interfaces on the OnePlus 6T

[简体中文](services.zh-CN.md) · [Build and pairing](README.md) · [Hardware](hardware.md) · [Desktop checks](desktop.md)

## Work up from the device

For each feature, identify the startup job, service description, plugins and actual consumers in the locked PR1.3 filesystem. Verify each layer below in turn. Prefer a 6T driver that exposes the interface the original software already uses. If a system interface is also missing, document the call and the reason, then limit compatibility code to that caller. Keep the original state machines, policies, databases and clients.

| Layer | Original components in use | Board boundary and checks |
|---|---|---|
| Devices | DSME, MCE, qmkeyd2, timed | The [input](mode_device.h) and [clock](time-device.c) paths connect to the board. Check the original state modules, heartbeat, key paths, brightness and clock readback. The kernel exposes no proximity events. The [adapter](mode-input.c) provides only an initial uncovered sample |
| System services | dbus-daemon, GConf, OHM, pcfd, sysuid | Check names, owning processes and loaded modules. Only the [offline policy modules](sysuid.py) are enabled. In the absence of Aegis the [DSME adapter](mode-peer.c) recognizes only the MCE started in this boot |
| Frameworks and data | ContextKit, libbmeipc, Tracker, MServiceFw, QMAFW | The [battery interface](bme-socket.h) provides read-only board status. [Media volume](main_volume.h) adapts the local audio device. Check subscriptions, query results, playback resources and PCM counters |
| Clients | applauncherd, M booster, Home, applications, mcompositor and Nokia Swipe | Use the same desktop throughout. After checking services, verify processes, interactions, [intermediate frames and timing](mcompositor.md) |

## Two buses

The original `/etc/init/group-dbus.conf`, `/etc/init/dbus.conf` and `/etc/init/xsession/dbus.conf` separate system services from the graphical session. [PID 1](session.h) starts the original foreground system daemon and GConf before starting an independent foreground session daemon. Ordinary sessions, replays, profiling and resident packaging use this same path. Separate non-desktop diagnostics keep their own session configuration.

| Bus | Socket | Names checked at startup |
|---|---|---|
| System | `/var/run/dbus/system_bus_socket` | GConf, DSME, MCE, timed, sysuid's `com.nokia.system_ui`, OHM, resource manager and pcfd |
| Session | `/tmp/bus` | MServiceFw, Tracker store, Files, Files.Index, Applications, Userguides and sysuid's ScreenLock |

Both buses run as UID 1000. The RAM system lacks full Upstart, Aegis and the privileged activation helper. The [system configuration](message_bus.py) keeps the original address, EXTERNAL authentication, limits and default denials. It allows the ported names and callbacks. The system activation directory contains only GConf and the on-demand SystemInfo service, both unprivileged. Applications still use the [session directory](build.py). Key injection, system power requests and cellular time remain restricted.

The [read-only observer](bus-check.cpp) checks that the bus IDs differ, queries each unique connection, UID and PID and checks that the same name is absent from the other bus. It requests status directly from the file miner's unique connection. The host cross-checks all 15 names against PID 1's process and module observations. One sysuid spans both buses. Four miner names belong to one process. The number of names is not a process count.

## Original file indexing

The original `/etc/init/xsession/group-load-launcher.conf` starts the `tracker-miner` job. Its `tracker-miner.conf` selects the same `tracker-miner-fs` used here. The [build inputs](desktop.py) pin the original `tracker-store`, on-demand `tracker-extract`, MIME cache and JPEG and MP3 extraction plugins. The index covers only files visible in the temporary system. The desktop does not mount personal data partitions.

`--desktop-check` requires the original miner to reach `Idle` and the database to contain exactly 30 available photos. A second query selects only photos with creation dates and dimensions of 480 × 854. It checks every filename and the descending order by creation date and filename. See the [Gallery pixel changes and Music test scope](desktop.md). This leaves other formats, persistent database migration and personal media import unverified.

## Startup coverage

The 16 December 2026 check compared the two PR1.3 session job groups under `/etc/init/xsession` with the desktop's original input paths, packaged executables and process mappings on the paired 6T. A job can have conditions, several commands or a different launcher. These counts describe the selected targets of those jobs. They do not measure feature completeness.

| Group | Original process observed | Target program absent | Other tasks |
|---|---:|---:|---|
| `group-desktop` (26) | 10 | 12 | Upstart FIFO, board modules, startup animation and single sign-on activation |
| `group-load-launcher` (22) | 1 | 20 | Conditional `tracker-reindex` |

The ten observed desktop jobs are `dbus`, `timed`, `mthemedaemon`, `policy-cfd`, `applauncherd`, `mcompositor`, `sysuid`, `qmkeyd`, `meego-im-uiserver` and `mthome`. The second group contributes `tracker-miner`. Job group and bus address are independent. For example, `timed` starts with the graphical session and serves the system bus.

## Remaining work

These PR1.3 jobs under `/etc/init` still lack their original executables in the desktop image. Work in dependency order.

1. **Sensors** — `sensord.conf` starts `/usr/sbin/sensord`. Verify real proximity and ambient light samples and events before connecting the original sensor consumers. Lock replays cannot test physical occlusion.
2. **Battery and audio** — `bme.conf` selects board-specific hardware, including `bme_RX-71` with `rx71.so`. `pulseaudio.conf` starts system PulseAudio. Identify the board interfaces below these services first. Read-only power, volume control and muted playback leave charging control, full audio routing and speaker quality open.
3. **Feedback** — The image includes the libngf client library. The `immvibed`, `ngfd` and `mfeedbackd` jobs lack their original programs. Trace the board actuator and the original notification and feedback services before testing touch feedback.
4. **Session services** — `xsession/group-load-launcher.conf` also starts `ohm-session-agent`, `clipboard`, `contactsd` and `commhistoryd`. Check their individual jobs, ownership, data changes and client subscriptions. Offline Contacts and the dialer do not establish calls, SMS or sync.
