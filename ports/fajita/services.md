# Original services and board interfaces on the OnePlus 6T

[简体中文](services.zh-CN.md) · [Build and pairing](README.md) · [Hardware](hardware.md) · [Desktop checks](desktop.md)

## Work up from the device

For each feature, identify the startup job, service description, plugins and actual consumers in the locked PR1.3 filesystem. Verify each layer below in turn. Prefer a 6T driver that exposes the interface the original software already uses. If a system interface is also missing, document the call and the reason, then limit compatibility code to that caller. Keep the original state machines, policies, databases and clients.

| Layer | Original components in use | Board boundary and checks |
|---|---|---|
| Devices | DSME, MCE, qmkeyd2, timed, sensord | The [input](mode_device.h), [clock](time-device.c), [light and proximity](fajita_apds.c) and [accelerometer](fajita_accel.c) paths connect to the board. Check the original state modules, heartbeat, key paths, brightness, clock and sensor readings |
| System services | dbus-daemon, GConf, OHM, pcfd, sysuid, hald-addon-bme, PulseAudio | Check names, owning processes and loaded modules. Only the [offline policy modules](sysuid.py) are enabled. In the absence of Aegis the [DSME adapter](mode-peer.c) recognizes only the MCE started in this boot |
| Frameworks and data | ContextKit, libbmeipc, Tracker, MServiceFw, QMAFW | The [battery interface](bme-socket.h) provides read-only board status. Nokia MainVolume controls the [board gain](main_volume.h). Check subscriptions, query results, playback resources and PCM counters |
| Clients | applauncherd, M booster, Home, applications, mcompositor and Nokia Swipe | Use the same desktop throughout. After checking services, verify processes, interactions, [intermediate frames and timing](mcompositor.md) |

## Two buses

The original `/etc/init/group-dbus.conf`, `/etc/init/dbus.conf` and `/etc/init/xsession/dbus.conf` separate system services from the graphical session. [PID 1](session.h) starts the original foreground system daemon and GConf before starting an independent foreground session daemon. Ordinary sessions, replays, profiling and resident packaging use this same path. Separate non-desktop diagnostics keep their own session configuration.

| Bus | Socket | Names checked at startup |
|---|---|---|
| System | `/var/run/dbus/system_bus_socket` | GConf, DSME, MCE, timed, sysuid's `com.nokia.system_ui`, OHM, resource manager, pcfd, `com.nokia.SensorService`, `com.nokia.bme` and `org.pulseaudio.Server` |
| Session | `/tmp/bus` | MServiceFw, Tracker store, Files, Files.Index, Applications, Userguides, sysuid's ScreenLock and `org.maemo.mcompositor.context` |

Both buses run as UID 1000. The system bus also accepts the dedicated PulseAudio account, which may own only `org.pulseaudio.Server`. The RAM system lacks full Upstart, Aegis and the privileged activation helper. The [system configuration](message_bus.py) keeps the original address, EXTERNAL authentication, limits and default denials. It allows the ported names and callbacks. The system activation directory contains only GConf and the on-demand SystemInfo service, both unprivileged. Applications still use the [session directory](build.py). Key injection, system power requests and cellular time remain restricted.

The [read-only observer](bus-check.cpp) checks that the bus IDs differ, queries each unique connection, UID and PID and checks that the same name is absent from the other bus. It requests status directly from the file miner's unique connection. The host cross-checks all 19 names against PID 1's process and module observations. One sysuid spans both buses. Four miner names belong to one process. The number of names is not a process count.

## Ambient light and proximity

The 6T uses the SDM845 sensor DSP (SLPI). The original RM-696 software expects a local APDS device. [The board service](sensor_dsp.h) starts HexagonRPC for the sensor DSP only. An [AArch64 reader](ssc-reader.c) uses libssc for discovery, on-change light and proximity readings and the accelerometer stream. Both processes run as UID 1001. The reader inherits one exclusive writer per device from the board service. Neither process implements a Nokia service or sets desktop policy.

The [driver](fajita_apds.c) exposes `/dev/apds990x0`. It rounds ambient light to integer lux and maps binary far and near to 0 and 1023. The unused raw fields remain zero. Each open receives a [14-byte record](apds_sample.h) once both channels have reported, then independent read and poll notifications. Multiple updates before a read coalesce to the latest values. A stopped transport returns an error. The former fixed uncovered read has been removed.

Following `/etc/init/group-mce.conf` and `sensord.conf`, PID 1 launches MCE and then the original `/usr/sbin/sensord`. Both read synchronously during initialization. PID 1 keeps monitoring the device for up to 18 seconds while waiting for the first sample. A timeout leaves the session diagnosable and fails verification. The desktop timer starts separately. The two consumers have different roles.

* MCE loads the original ALS brightness filter and proximity module. The panel still uses the five bounded Settings levels. Automatic panel brightness and pocket behavior remain unverified.
* Sensorfw loads the original ALS and proximity adaptors and sensor channels. Qt Mobility uses the MeeGo plugin, libsensorclient, the system bus and `/tmp/sensord.sock`. This service supplies `Environment.IsDark` and `Environment.IsBright` to ContextKit.

[Verification](sensors.py) checks the service owner and module mappings, DSP counters and a [Qt client](sensor-check.cpp) running as UID 1000. The first proximity subscription opens the channel. A second subscription reads the current timestamped value even when a steady far state produces no edge. The client requires two valid timestamps, compares the values with a separate device read and checks the original dark and bright thresholds. Steady readings can pass once both channels have delivered a sample. The original ALS channel initializes its cached lux to zero and forwards changes only. In continuous darkness a new Qt light reader can lack a timestamp even when the device and ContextKit agree. The report distinguishes this mismatch from a missing plugin. Verification still requires both timestamps. The three full Settings, desktop and app replays use the interactive observer’s 90-second window in parallel with the replay, so a real light change after startup can reach the reader.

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

## Battery status and power saving

The original `/etc/init/bme.conf` selects `bme_RX-71` with `rx71.so` on the Nokia board. It controls Nokia GPIOs, a different charger and a different fuel gauge. On the 6T the [read-only endpoint](bme-socket.h) reads the bq27411 and the charger online flag when available. It serves the PR1.3 `libbmeipc` status request (`0x8003`) on `/tmp/.bmesrv` and advances the corresponding counters in `/tmp/.bmeevt` on changes. The 128-byte status includes the measured voltage in mV. This interface never programs the charger.

* The original `hald-addon-bme` reads these files, owns `com.nokia.bme` and broadcasts `battery_state_changed`. The desktop lacks the full HAL device manager. A [private peer](battery-hal.c) accepts only the original add-on for one battery object and handles the two direct libhal operations `AddonIsReady` and `SetMultipleProperties`. It neither enumerates hardware nor publishes BME signals.
* MCE loads the original `libbattery.so` and `libpowersavemode.so`. The [observer](bus-check.cpp) queries `get_psm_state` on the MCE owner's connection. Verification matches the add-on PID, HAL properties and signal to the readings from the original [ContextKit and QmBattery clients](retail-ui.md#battery-and-charge-indication). The gauge supplies the full and low flags. Wear and time estimates stay unknown.

## System sound and speaker

The [locked PR1.3 server](pulse_service.py) runs `/usr/bin/pulseaudio --system` as in `pulseaudio.conf`. It drops privileges to UID and GID 1002 before serving the local socket. The original pre-start script configures OMAP audio FIFOs. The stock `system.pa` expects Nokia ALSA cards, calls, radio and microphone paths. Keep it as a reference and load only the explicit 6T profile. Some inactive modules are required by the executable's ELF dependencies. Loading their libraries does not start those devices.

* PR1.3 clients send audio over the native Unix socket. The original `module-match` and `module-null-sink` provide stream matching and a clocked 48 kHz stereo mix. This firmware lacks a pipe sink. An [unprivileged ARM32 client](pulse-output.c) reads only `fajita.monitor` and writes the mix to a RAM pipe. The [PCM worker](sound.h) owns the physical route through ADSP, WCD934x and TFA9894. The desktop has no secondary server or direct playback fallback. Separate hardware diagnostics keep their existing server.
* The original `module-meego-parameters` follows a relative link from the active mode to the speaker parameters. `module-meego-mainvolume` owns `com.Nokia.MainVolume1` on the local PulseAudio D-Bus connection. Settings and sysuid use this same service. The [board client](main_volume.h) checks the peer, sets the initial step once and listens for `StepsUpdated`. The profile retains six bounded media levels from mute through 5/16 of full scale. The worker applies this gain once after mixing. The Nokia speaker curve and call routing are inactive.
* The host matches the system bus owner, socket peer, module mappings and all four UID and GID fields in `/proc/PID/status` to the server started by the driver. The [desktop replays](desktop.md) separately check the controls, hardware gain and muted music data. PCM counters cannot establish audible output or sound quality.

### Paired 6T checks on 16 December 2026

The offline desktop replay passed the full device verifier with 40 frames, 11 system names and 8 session names. The gauge, original add-on, ContextKit and QmBattery all reported 100%. The add-on reported 4,271 mV and MCE returned power saving off. The original status menu and board agreed on media levels 1 → 3 → 1. The ARM32 alert reached PCM, with 6,144 active frames, a moving hardware pointer, one drain and no recorded starvation. The Qt light reader recorded seven changes during the observation.

The separate Settings replay passed its 40 frame checks, including the battery applet, media levels 1 → 2 → 1 and four lock and unlock cycles. The app replay verified 40 frames, including the original Music player, mute, pause and resume, and counted 455,680 non-silent PCM frames before attenuation. Neither run passed the full device verifier. Both lacked a Qt light timestamp at 0 lux. During the app replay the DSP reported 53 light samples without an integer change.

The three temporary boots returned to fastboot with unchanged A/B state. The five-minute interactive and resident candidates passed offline verification with the same 6,596 PR1.3 inputs and identical hardware pack. They were not installed. These checks did not cover manual visibility, touch, audible playback, charger control, low battery or switching power saving.

## Haptic feedback

Only the offline [feedback diagnostic](retail-ui.md#short-diagnostics) includes this work. The interactive desktop, ordinary keyboard replay and resident images keep their previous services and device drivers. The startup counts below still describe the verified desktop.

The PR1.3 job group `/etc/init/xsession/group-desktop.conf` starts `immvibed`, `ngfd` and `mfeedbackd` after Home. [PID 1](feedback.h) launches the original programs as the session user. The diagnostic keeps two paths to the same TouchSense daemon.

* **Touch** — The original `meegofeedbackd` reads the player socket, reaction maps and GConf priorities. Its reaction-map source sees Xorg's translated touch device at `/dev/input/ts`. Its vibration backend uses `libimmvibe` and the request and reply FIFOs in `/var/run/immvibed`. The theme effects and the 6,500 µs latency and 1,000 ms duration limits come from the original filesystem.
* **Notifications** — A [one-shot client](ngf-check.c) requests the original `warning_tacticon` event through libngf. OHM owns `com.nokia.NonGraphicFeedback1` on the system bus. Its notification and vibration policies mediate access to `ngfd`, which owns the `.Backend` name on that bus. The [offline configuration](feedback.py) retains the original D-Bus, transform, resource, profile and ImmVibe plugins and event files. Sound playback, calls and backlight control stay outside this diagnostic.

The locked SDM845 driver accepts rumble effects. The RM-696 daemon uploads 32 custom periodic effects to `/dev/input/vibra`, each with 306 words and a 6 ms period and duration. The [input driver](vibra_ff.h) accepts that ABI, keeps the original Linux SPMI register and fault handling and uses the PMI8998 carrier at the board's 4,255 µs period. [Pulse density](vibra_wave.h) sets the amplitude. Balanced and braking cycles stop drive. The provisional ceiling is 18 steps of 116 mV. The motor response and strength still need physical comparison.

The host checks the original inputs, the driver build and the 32 waveforms. [Capture verification](feedback.py) additionally requires the original processes and modules, both system bus owners, both sockets and FIFOs, and all 32 slots owned by `immvibed`. It checks a successful NGF reply and separate readbacks during the notification and the four-key interval. Enable, play and voltage registers must agree with the driver. Every observed start must have a matching stop. These checks cannot establish how the vibration feels.

On 16 December 2026 the first paired RAM candidate used the keyboard replay. Its USB report stopped after the initial sensor samples, before any desktop frame or haptics result. No paired fastboot return was verified within 215 seconds. The cause is unknown. The run stopped without a retry. Keep the evidence private and follow the [device precautions](README.md#physical-device-precautions) before any further device work. The separate `--probe feedback` image has only passed offline checks.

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
2. **Battery and audio** — Check charger connection changes, low battery and power-saving transitions. Trace the remaining route policy, device-specific tuning and feedback services. Verify audible output separately.
3. **Feedback** — Resolve the interrupted session, check the paired return and verify both [haptic paths](#haptic-feedback) on the phone. Check physical feel, strength settings and silence before enabling them in the regular desktop.
4. **Session services** — `xsession/group-load-launcher.conf` also starts `ohm-session-agent`, `clipboard`, `contactsd` and `commhistoryd`. Check their individual jobs, ownership, data changes and client subscriptions. Offline Contacts and the dialer do not establish calls, SMS or sync.
