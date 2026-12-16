# Original services and board interfaces on the OnePlus 6T

[简体中文](services.zh-CN.md) · [Build and pairing](README.md) · [Hardware](hardware.md) · [Desktop checks](desktop.md)

## Work up from the device

For each feature, identify the startup job, service description, plugins and actual consumers in the locked PR1.3 filesystem. Verify each layer below in turn. Prefer a 6T driver that exposes the interface the original software already uses. If a system interface is also missing, document the call and the reason, then limit compatibility code to that caller. Keep the original state machines, policies, databases and clients.

| Layer | Original components in use | Board boundary and checks |
|---|---|---|
| Devices | DSME, MCE, qmkeyd2, timed, sensord | The [input](mode_device.h), [clock](time-device.c), [light and proximity](fajita_apds.c) and [accelerometer](fajita_accel.c) paths connect to the board. Check the original state modules, heartbeat, key paths, brightness, clock and sensor readings |
| System services | dbus-daemon, GConf, OHM, pcfd, sysuid | Check names, owning processes and loaded modules. Only the [offline policy modules](sysuid.py) are enabled. In the absence of Aegis the [DSME adapter](mode-peer.c) recognizes only the MCE started in this boot |
| Frameworks and data | ContextKit, libbmeipc, Tracker, MServiceFw, QMAFW | The [battery interface](bme-socket.h) provides read-only board status. [Media volume](main_volume.h) adapts the local audio device. Check subscriptions, query results, playback resources and PCM counters |
| Clients | applauncherd, M booster, Home, applications, mcompositor and Nokia Swipe | Use the same desktop throughout. After checking services, verify processes, interactions, [intermediate frames and timing](mcompositor.md) |

## Two buses

The original `/etc/init/group-dbus.conf`, `/etc/init/dbus.conf` and `/etc/init/xsession/dbus.conf` separate system services from the graphical session. [PID 1](session.h) starts the original foreground system daemon and GConf before starting an independent foreground session daemon. Ordinary sessions, replays, profiling and resident packaging use this same path. Separate non-desktop diagnostics keep their own session configuration.

| Bus | Socket | Names checked at startup |
|---|---|---|
| System | `/var/run/dbus/system_bus_socket` | GConf, DSME, MCE, timed, sysuid's `com.nokia.system_ui`, OHM, resource manager, pcfd and `com.nokia.SensorService` |
| Session | `/tmp/bus` | MServiceFw, Tracker store, Files, Files.Index, Applications, Userguides, sysuid's ScreenLock and `org.maemo.mcompositor.context` |

Both buses run as UID 1000. The RAM system lacks full Upstart, Aegis and the privileged activation helper. The [system configuration](message_bus.py) keeps the original address, EXTERNAL authentication, limits and default denials. It allows the ported names and callbacks. The system activation directory contains only GConf and the on-demand SystemInfo service, both unprivileged. Applications still use the [session directory](build.py). Key injection, system power requests and cellular time remain restricted.

The [read-only observer](bus-check.cpp) checks that the bus IDs differ, queries each unique connection, UID and PID and checks that the same name is absent from the other bus. It requests status directly from the file miner's unique connection. The host cross-checks all 17 names against PID 1's process and module observations. One sysuid spans both buses. Four miner names belong to one process. The number of names is not a process count.

## Ambient light and proximity

The 6T uses the SDM845 sensor DSP (SLPI). The original RM-696 software expects a local APDS device. [The board service](sensor_dsp.h) starts HexagonRPC for the sensor DSP only. An [AArch64 reader](ssc-reader.c) uses libssc for discovery, on-change light and proximity readings and the accelerometer stream. Both processes run as UID 1001. The reader inherits one exclusive writer per device from the board service. Neither process implements a Nokia service or sets desktop policy.

The [driver](fajita_apds.c) exposes `/dev/apds990x0`. It rounds ambient light to integer lux and maps binary far and near to 0 and 1023. The unused raw fields remain zero. Each open receives a [14-byte record](apds_sample.h) once both channels have reported, then independent read and poll notifications. Multiple updates before a read coalesce to the latest values. A stopped transport returns an error. The former fixed uncovered read has been removed.

Following `/etc/init/group-mce.conf` and `sensord.conf`, PID 1 launches MCE and then the original `/usr/sbin/sensord`. Both read synchronously during initialization. PID 1 keeps monitoring the device for up to 18 seconds while waiting for the first sample. A timeout leaves the session diagnosable and fails verification. The desktop timer starts separately. The two consumers have different roles.

* MCE loads the original ALS brightness filter and proximity module. The panel still uses the five bounded Settings levels. Automatic panel brightness and pocket behavior remain unverified.
* Sensorfw loads the original ALS and proximity adaptors and sensor channels. Qt Mobility uses the MeeGo plugin, libsensorclient, the system bus and `/tmp/sensord.sock`. This service supplies `Environment.IsDark` and `Environment.IsBright` to ContextKit.

[Verification](sensors.py) checks the service owner and module mappings, DSP counters and a [Qt client](sensor-check.cpp) running as UID 1000. The first proximity subscription opens the channel. A second subscription reads the current timestamped value even when a steady far state produces no edge. The client requires two valid timestamps, compares the values with a separate device read and checks the original dark and bright thresholds. Normal captures can pass with steady readings.

On 16 December 2026 the paired 6T delivered both samples after 9.736 seconds in the lock probe. The Qt client read 1 lux and far, and ContextKit reported dark. Neither value changed during the 20-second observation. In a separate cold start the DSP registry was still pending when libssc finished its first discovery attempt. Waiting for registration in the same reader delivered both samples after 11.174 seconds. The reader limits discovery and first measurements to 15 seconds and does not restart a failed stream.

The automatic `--probe lock` observes changes for 20 seconds. A plain paired interactive desktop observes for 90 seconds. For a separate hands-on check, change the illumination, cover the earpiece for several seconds and uncover it twice while the client is active. Add `--require-sensor-events` to the usual interactive `verify.py` command with `--capture` and `--require-hardware`. It requires a light change and proximity transitions in both directions at the Qt client. It cannot confirm what appeared on the panel.

## Acceleration and orientation

The [6T transport](ssc-reader.c) converts the SSC gravity vector from m/s² to signed integer milli-g at the [board boundary](accel_sample.h). The [input driver](fajita_accel.c) publishes the latest fresh sample as `ABS_X`, `ABS_Y` and `ABS_Z`. The SSC sample count on `ABS_MISC` preserves a sync event when a stationary phone produces identical rounded readings. When the last reader closes, the driver invalidates the cached axis values. The next reader needs the complete vector because the original adaptor accumulates events without first querying axis state. Loss of the writer unregisters the input device.

The driver exposes the PR1.3 input name and poll interval through Linux input. The board service checks the correspondence between `eventN` and `inputN/poll` before granting the desktop group read access to the device and control of its interval. The original `accelerometeradaptor` discovers it by name. Sensorfw runs the accelerometer chain, coordinate alignment filter, orientation chain, interpreter and both sensor channels. The PR1.3 matrix, poll settings, thresholds, orientation offset and discard time are intact.

Two original providers serve different consumers.

* On the system bus, `com.nokia.SensorService` publishes `Screen.TopEdge`, `Position.IsFlat` and `Screen.IsCovered` through the context plugin. The latter describes the screen's pose. The proximity channel still has its own readings. The original stability keys are registered separately from the orientation proof. The provider omits `Location.Heading` pending magnetometer support.
* On the session bus, `org.maemo.mcompositor.context` supplies the desktop and current window angles. The original Home and lock screen styles choose portrait. The desktop no longer supplies a fixed top edge through the battery service or passes a fixed angle to Home, sysuid or the input server.

The [read-only observer](accel_check.h) requires the original MeeGo accelerometer and orientation backends. It compares all three Qt values with evdev across at least two increasing acceleration timestamps, checks a timestamped pose and reads both sets of context properties. On the paired phone a user-confirmed face-up position initially gave about −0.98 g on Z. Reversing the gravity convention at the board interface gave +0.98 g and `FaceUp`. A separate failure showed a sideways lock screen. With the input state reset between readers, the lock replay matched the original references. The subsequent 40-frame desktop replay passed without fixed angles, with both compositor angles at 270° at the observation.

The 90-second interactive check on 16 December 2026 matched 117 readings with no pose or edge change. The two stability properties did not both supply valid readings. Only the Z-axis sign was checked against a confirmed physical position.

The first 44-frame motion replay missed the unlock timing limit with three of 48 intervals over 25 ms and a P95 of 26 ms. An independent replay with the same original files, hardware pack and limits passed all 44 frame checks, intermediate motion and timing checks. P95 was 18 ms for the unlock drag and 23 ms for the Home pan. Both runs confirmed that the same PR1.3 mcompositor process owned the session provider and loaded Nokia Swipe.

For an independent hands-on test use a plain paired interactive desktop. Keep USB connected, hold the phone upright with the earpiece at the top, rotate the top to the left, then return upright. Hold each position for several seconds during the 90-second observation. Add `--require-orientation-events` to `verify.py --capture … --require-hardware`. It requires matching gravity axes, a Qt `TopUp → RightUp → TopUp` sequence and `Screen.TopEdge` changing from left to top and back in native display coordinates. The stationary capture failed this additional check as expected.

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

Continue in dependency order using the PR1.3 jobs under `/etc/init`.

1. **Sensors** — Check physical turns, occlusion, illumination and stability separately. Trace the magnetometer and calibration inputs before enabling heading.
2. **Battery and audio** — `bme.conf` selects board-specific hardware, including `bme_RX-71` with `rx71.so`. `pulseaudio.conf` starts system PulseAudio. Identify the board interfaces below these services first. Read-only power, volume control and muted playback leave charging control, full audio routing and speaker quality open.
3. **Feedback** — The image includes the libngf client library. The `immvibed`, `ngfd` and `mfeedbackd` jobs lack their original programs. Trace the board actuator and the original notification and feedback services before testing touch feedback.
4. **Session services** — `xsession/group-load-launcher.conf` also starts `ohm-session-agent`, `clipboard`, `contactsd` and `commhistoryd`. Check their individual jobs, ownership, data changes and client subscriptions. Offline Contacts and the dialer do not establish calls, SMS or sync.
