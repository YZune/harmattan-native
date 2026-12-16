# Original services and board interfaces on the OnePlus 6T

[简体中文](services.zh-CN.md) · [Build and pairing](README.md) · [Hardware](hardware.md) · [Desktop checks](desktop.md)

## Work up from the device

For each feature, identify the startup job, service description, plugins and actual consumers in the locked PR1.3 filesystem. Verify each layer below in turn. Prefer a 6T driver that exposes the interface the original software already uses. If a system interface is also missing, document the call and the reason, then limit compatibility code to that caller. Keep the original state machines, policies, databases and clients.

| Layer | Original components in use | Board boundary and checks |
|---|---|---|
| Devices | DSME, MCE, qmkeyd2, timed, sensord | The [input](mode_device.h), [clock](time-device.c), [light and proximity](fajita_apds.c) and [accelerometer](fajita_accel.c) paths connect to the board. Check the original state modules, heartbeat, key paths, brightness, clock and sensor readings |
| System services | dbus-daemon, GConf, OHM, pcfd, sysuid, hald-addon-bme, PulseAudio | Check names, owning processes and loaded modules. Only the [offline policy modules](sysuid.py) are enabled. In the absence of Aegis the [DSME adapter](mode-peer.c) recognizes only the MCE started in this boot |
| Session services | ohm-session-agent, contactsd, commhistoryd, clipboard | Check the [original jobs](#session-services), playback signal, contact changes, Telepathy observer and X11 selection |
| Frameworks and data | ContextKit, libbmeipc, Tracker, MServiceFw, QMAFW | The [battery interface](bme-socket.h) provides read-only board status. Nokia MainVolume controls the [board gain](main_volume.h). Check subscriptions, query results, playback resources and PCM counters |
| Clients | applauncherd, M booster, Home, applications, mcompositor and Nokia Swipe | Use the same desktop throughout. After checking services, verify processes, interactions, [intermediate frames and timing](mcompositor.md) |

## Two buses

The original `/etc/init/group-dbus.conf`, `/etc/init/dbus.conf` and `/etc/init/xsession/dbus.conf` separate system services from the graphical session. [PID 1](session.h) starts the original foreground system daemon and GConf before starting an independent foreground session daemon. Ordinary sessions, replays, profiling and resident packaging use this same path. Separate non-desktop diagnostics keep their own session configuration.

| Bus | Socket | Names checked at startup |
|---|---|---|
| System | `/var/run/dbus/system_bus_socket` | GConf, DSME, MCE, timed, sysuid's `com.nokia.system_ui`, OHM, resource manager, pcfd, `com.nokia.SensorService`, `com.nokia.bme` and `org.pulseaudio.Server` |
| Session | `/tmp/bus` | MServiceFw, Tracker store, Files, Files.Index, Applications, Userguides, sysuid's ScreenLock, `org.maemo.mcompositor.context`, OHM session agent, Playback Manager, contactsd and both CommHistory names |

Both buses run as UID 1000. The system bus also accepts the dedicated PulseAudio account, which may own only `org.pulseaudio.Server`. The RAM system lacks full Upstart, Aegis and the privileged activation helper. The [system configuration](message_bus.py) keeps the original address, EXTERNAL authentication, limits and default denials. It allows the ported names and callbacks. The system activation directory contains only GConf and the on-demand SystemInfo service, both unprivileged. Applications still use the [session directory](build.py). Key injection, system power requests and cellular time remain restricted.

The [read-only observer](bus-check.cpp) checks that the bus IDs differ, queries each unique connection, UID and PID and checks that the same name is absent from the other bus. It requests status directly from the file miner's unique connection. The host now checks 11 system and 13 session names against PID 1's process and module observations. Both sysuid and ohmd span the two buses. Four miner names belong to one process. The separate feedback probe adds two system names.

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

The 90-second interactive check on 16 December 2026 matched 117 readings with no pose or edge change. The two stability properties did not both supply valid readings. At that point only the Z-axis sign had been checked against a confirmed physical position.

The first 44-frame motion replay missed the unlock timing limit with three of 48 intervals over 25 ms and a P95 of 26 ms. An independent replay with the same original files, hardware pack and limits passed all 44 frame checks, intermediate motion and timing checks. P95 was 18 ms for the unlock drag and 23 ms for the Home pan. Both runs confirmed that the same PR1.3 mcompositor process owned the session provider and loaded Nokia Swipe.

For an independent hands-on test use a plain paired interactive desktop. Keep USB connected, hold the phone upright with the earpiece at the top, rotate the top to the left, then return upright. Hold each position for several seconds during the 90-second observation. Add `--require-orientation-events` to `verify.py --capture … --require-hardware`. It requires matching gravity axes, a Qt `TopUp → RightUp → TopUp` sequence and `Screen.TopEdge` changing from left to top and back in native display coordinates. The stationary capture failed this additional check as expected.

For a check of both directions, give the cable enough slack and start upright. Face the screen and move the earpiece left, up, right and up again. Hold each position for five seconds with the screen vertical. Use `--require-both-turns` with `--capture` and `--require-hardware`. This includes the left-turn check and also requires the first five held readings in the specified order. A mirrored sequence would still contain a left turn. Confirm the physical order separately.

The first hands-on run delivered 107 light changes and two proximity transitions to Qt. On the return to portrait, the accelerometer reported 805 mg along Y while the context still had the previous edge. Y was 610 mg when the edge caught up. The observer used to log only pose or edge transitions. A second run lost the USB report before the 90-second summary. A separate read-only check after reconnecting confirmed the same A/B state.

The observer now forwards complete numeric records while running. It keeps the transition and can add [one later sample](pose_evidence.h) for the same pose and edge, at least 250 ms later. The host checks that sample independently against the original 800 mg minimum on the expected axis and 1,250 mg maximum magnitude. Only the original services decide orientation. A partial log or a missing observer exit still fails verification.

With slack in the cable, the next interactive run matched 118 readings and returned to fastboot with unchanged A/B state. The listener confirmed the earpiece was on the left. This puts the right edge up, yet Qt reported `LeftUp` with X at −997 mg. The strict turn check failed. Upright Y and face-up Z were positive as expected. The [6T axis conversion](ssc_accel.h) now keeps the sign of SSC X when converting to milli-g and reverses gravity for Y and Z as before. The kernel input driver and PR1.3 transforms are unchanged.

After the correction, the user confirmed the order of the turns and heard the startup melody again. Over 90 seconds, 120 accelerometer readings matched. The held positions followed `TopUp → RightUp → TopUp → LeftUp → TopUp`. The corresponding edges were `left → top → left → bottom → left`. X reached +987 mg with the earpiece on the left and −1,014 mg on the right. Y reached +1,009 and +1,016 mg on return. The phone was then placed face up. The pair of stability properties still lacked a complete reading.

The interactive run passed both turn checks and full hardware verification. A subsequent 40-frame desktop replay on the same corrected reader passed with the phone face up, 119 matching samples and no spurious turns. Both temporary boots returned to fastboot with unchanged A/B state.

## Battery status and power saving

The original `/etc/init/bme.conf` selects `bme_RX-71` with `rx71.so` on the Nokia board. It controls Nokia GPIOs, a different charger and a different fuel gauge. On the 6T the [read-only endpoint](bme-socket.h) reads the bq27411 and the charger online flag when available. It serves the PR1.3 `libbmeipc` status request (`0x8003`) on `/tmp/.bmesrv` and advances the corresponding counters in `/tmp/.bmeevt` on changes. The 128-byte status includes the measured voltage in mV. This interface never programs the charger.

* The original `hald-addon-bme` reads these files, owns `com.nokia.bme` and broadcasts `battery_state_changed`. The desktop lacks the full HAL device manager. A [private peer](battery-hal.c) accepts only the original add-on for one battery object and handles the two direct libhal operations `AddonIsReady` and `SetMultipleProperties`. It neither enumerates hardware nor publishes BME signals.
* MCE loads the original `libbattery.so` and `libpowersavemode.so`. The [observer](bus-check.cpp) queries `get_psm_state` on the MCE owner's connection. Verification matches the add-on PID, HAL properties and signal to the readings from the original [ContextKit and QmBattery clients](retail-ui.md#battery-and-charge-indication). The gauge supplies the full and low flags. Wear and time estimates stay unknown.

The add-on publishes the denominator of its bar count in `battery.charge_level.design`. With a 93% charging sample it reported 93 of 100 and signalled 93, 100, 93, while `last_full` was zero. Reading that history field as a denominator prevented the first session replay from reporting the HAL observation. With the corrected peer, isolated ARM32 checks of the original add-on matched both 93% charging and 100% full samples.

## System sound and speaker

The [locked PR1.3 server](pulse_service.py) runs `/usr/bin/pulseaudio --system` as in `pulseaudio.conf`. It drops privileges to UID and GID 1002 before serving the local socket. The original pre-start script configures OMAP audio FIFOs. The stock `system.pa` expects Nokia ALSA cards, calls, radio and microphone paths. Keep it as a reference and load only the explicit 6T profile. Some inactive modules are required by the executable's ELF dependencies. Loading their libraries does not start those devices.

* PR1.3 clients send audio over the native Unix socket. The original `module-match` and `module-null-sink` provide stream matching and a clocked 48 kHz stereo mix. This firmware lacks a pipe sink. An [unprivileged ARM32 client](pulse-output.c) reads only `fajita.monitor` and writes the mix to a RAM pipe. The [PCM worker](sound.h) owns the physical route through ADSP, WCD934x and TFA9894. The desktop has no secondary server or direct playback fallback. Separate hardware diagnostics keep their existing server.
* The original `module-meego-parameters` follows a relative link from the active mode to the speaker parameters. `module-meego-mainvolume` owns `com.Nokia.MainVolume1` on the local PulseAudio D-Bus connection. Settings and sysuid use this same service. The [board client](main_volume.h) checks the peer, sets the initial step once and listens for `StepsUpdated`. The profile retains six bounded media levels from mute through 5/16 of full scale. The worker applies this gain once after mixing. The Nokia speaker curve and call routing are inactive.
* The host matches the system bus owner, socket peer, module mappings and all four UID and GID fields in `/proc/PID/status` to the server started by the driver. The [desktop replays](desktop.md) separately check the controls, hardware gain and muted music data. PCM counters cannot establish audible output or sound quality.

### Startup audio

The listener missed both earlier startup alerts. Those builds played `Chat alert.wav` before Home started. At the initial speaker level, its first and last nonzero samples were only 132 ms apart. PR1.3 starts `mpi-animation` between sysuid and Home.

The first repair copied the 175 MP3 packets from the original startup movie into a separate audio client. This isolated the speaker path while the OMAP video output was unavailable. Standalone hardware diagnostics keep their chat alert.

A new 40-frame desktop replay passed full hardware verification. Both that replay and the first interactive test produced 167,936 frames in active PCM blocks with no recorded starvation or mid-track drain. A listener heard the melody on the internal speaker at level 1. The interactive USB report stopped after the first drain. macOS reported repeated zero-byte USB transaction errors. The log contains the initial face-up pose but no record of the turn. After the user confirmed fastboot and reconnected the cable, a separate read-only check confirmed unchanged A/B state.

### Original startup animation

The [desktop build](retail-ui.md#building-and-checking) now loads the original ARM32 `/usr/bin/MProgressIndicator` and its OpenGL theme. It checks the theme selector, both `custom` logo images, the six PVR textures and `MainAnimation_LowNoise.mp4` against the [locked firmware](inputs.json). The player reads the two JPEGs even in OpenGL mode. Omitting them led to exit 255 on the 6T. The movie is a RIFF AVI with 100 MPEG-4 Visual frames at 24000/1001 fps and 175 MP3 packets. [Verification](startup_audio.py) checks the complete container and the embedded audio stream. The separate startup client is gone.

* **Session.** The RAM system lacks the full Upstart and cellular sessions. [PID 1](startup_session.h) starts the original player before `mcompositor`, signals it with 16 after sysuid, then sends `SIGUSR2` to the same process after Home and the ordinary six seconds of `group-desktop.conf` waits. The offline session keeps the modem off and omits the PIN spinner. The display bridge uses its normal X11 and KMS path during startup. Input and replays wait for the handoff to Home. Automated replays reserve six seconds for those job delays within the existing supervisor deadline.
* **Graphics.** Each GL client uses a separate Freedreno worker. [Texture upload](pvrtc.h) expands the original PVRTC1 4 bpp pixels to RGBA for the Adreno. The [GLES client](gles-client.c) disambiguates the shader function named `wave` from the uniform of the same name. The original code still supplies the wave calculations and timing. Only the compositor can signal an overlay swap.
* **Window order.** On the 6T both stages use one redirected 24-bit X window. A sysuid preview could cover the wave even with no battery events. The [player adapter](mpi-compat.c) sets `_MEEGO_STACKING_LAYER` to 6 on MPI's own window before it maps. The original PR1.3 compositor places an ordinary notification at 5.5. This 6T setting ends with the window. It leaves the active application, other windows and notification preferences alone. The [battery endpoint](retail-ui.md#battery-and-charge-indication) separately filters the current reversals that caused repeated banners.
* **Playback.** The [player adapter](mpi-compat.c) maps the OMAP-specific video sink to the original GStreamer XImage sink with the same XOverlay window. It gives the local ARM32 Xvid plugin priority over the N9 DSP decoder and implements the one missing pad-template helper using the older GStreamer API. The original `playbin2` controls both tracks and sends Nokia MP3 output to the PR1.3 PulseAudio server. The private registry and plugin path are confined to the player.
* **Checks.** MPI writes `VIDEO_END` on errors too. Require a real GStreamer end of stream, a normal exit and a continuous PCM drain. Compare RGB samples on an eight-pixel grid before and after composition and rotation. The [observer](startup_sample.h) checks the scanout input before scaling. It cannot establish panel visibility. Check the two stages and sound by watching and listening during a paired RAM boot.

On 16 December the first on-device review confirmed the logo, wave, movie, melody and transfer to Home, but charging banners appeared more than once. The last part of the film failed the sample check. Filtering battery events alone recovered all 100 film frames but only five wave frames matched on one run. That run also observed Home before the Contacts window unmapped. An earlier desktop replay missed the first Maliit sample and the first motion replay had only nine Calculator entry positions. These runs failed acceptance.

With the window layer in place, the listener saw both stages, heard the melody and saw no charging banner through the transition to Home. The original compositor loaded Nokia Swipe. The replay matched 43 distinct wave samples and all 100 movie frames. The movie spanned 4,125 ms with a maximum 45 ms interval. Active PCM blocks accounted for 167,936 frames with one drain and no gap. One charge-state change was recorded despite no visible banner. The 44-image motion replay passed the pixel and trajectory checks but missed the Home timing target. All 182 pan images matched their active pages, with a P95 flip interval of 18 ms and a P95 read-to-flip time of 36 ms against a 34 ms limit.

The separate desktop replay passed full hardware verification with 40 images, 1,585 flips and 45 readbacks. It covered the first Maliit input, Contacts close and reuse, and lock and unlock. It matched 49 distinct wave samples, all 100 movie frames and 167,936 active PCM frames. No charging change was reported during startup.

An independent motion replay with the same desktop sources, hardware pack and limits passed full verification. It returned 44 images, 1,245 flips and 49 readbacks. The P95 read-to-flip times were 14 ms on the lock screen and 29 ms on Home. All 182 Home pan frames matched the active page. The movie matched all 100 frames again. Timing varied between runs. Both replays and the desktop check returned to fastboot with unchanged A/B state. The standalone build was verified offline only.

### Paired 6T checks on 16 December 2026

The offline desktop replay passed the full device verifier with 40 frames, 11 system names and 8 session names. The gauge, original add-on, ContextKit and QmBattery all reported 100%. The add-on reported 4,271 mV and MCE returned power saving off. The original status menu and board agreed on media levels 1 → 3 → 1. The ARM32 alert reached PCM, with 6,144 active frames, a moving hardware pointer, one drain and no recorded starvation. The Qt light reader recorded seven changes during the observation.

The separate Settings replay passed its 40 frame checks, including the battery applet, media levels 1 → 2 → 1 and four lock and unlock cycles. The app replay verified 40 frames, including the original Music player, mute, pause and resume, and counted 455,680 non-silent PCM frames before attenuation. Neither run passed the full device verifier. Both lacked a Qt light timestamp at 0 lux. During the app replay the DSP reported 53 light samples without an integer change.

The three temporary boots returned to fastboot with unchanged A/B state. The five-minute interactive and resident candidates passed offline verification with the same 6,596 PR1.3 inputs and identical hardware pack. They were not installed. These checks did not cover manual visibility, touch, audible playback, charger control, low battery or switching power saving.

## Haptic feedback

Only the offline [feedback diagnostic](retail-ui.md#short-diagnostics) includes this work. The interactive desktop, ordinary keyboard replay and resident images keep their previous services and device drivers. The startup table excludes this diagnostic.

The PR1.3 job group `/etc/init/xsession/group-desktop.conf` starts `immvibed`, `ngfd` and `mfeedbackd` after Home. [PID 1](feedback.h) launches the original programs as the session user. The diagnostic keeps two paths to the same TouchSense daemon.

* **Touch** — The original `meegofeedbackd` reads the player socket, reaction maps and GConf priorities. Its reaction-map source sees Xorg's translated touch device at `/dev/input/ts`. Its vibration backend uses `libimmvibe` and the request and reply FIFOs in `/var/run/immvibed`. The theme effects and the 6,500 µs latency and 1,000 ms duration limits come from the original filesystem.
* **Notifications** — A [one-shot client](ngf-check.c) requests the original `warning_tacticon` event through libngf. OHM owns `com.nokia.NonGraphicFeedback1` on the system bus. Its notification and vibration policies mediate access to `ngfd`, which owns the `.Backend` name on that bus. The [offline configuration](feedback.py) retains the original D-Bus, transform, resource, profile and ImmVibe plugins and event files. Sound playback, calls and backlight control stay outside this diagnostic.

The locked SDM845 driver accepts rumble effects. The RM-696 daemon uploads 32 custom periodic effects to `/dev/input/vibra`, each with 306 words and a 6 ms period and duration. The [input driver](vibra_ff.h) accepts that ABI, keeps the original Linux SPMI register and fault handling and uses the PMI8998 carrier at the board's 4,255 µs period. [Pulse density](vibra_wave.h) sets the amplitude. Balanced and braking cycles stop drive. The provisional ceiling is 18 steps of 116 mV. The motor response and strength still need physical comparison.

The host checks the original inputs, the driver build and the 32 waveforms. [Capture verification](feedback.py) additionally requires the original processes and modules, both system bus owners, both sockets and FIFOs, and all 32 slots owned by `immvibed`. It checks a successful NGF reply and separate readbacks during the notification and the four-key interval. Enable, play and voltage registers must agree with the driver. Every observed start must have a matching stop. These checks cannot establish how the vibration feels.

On 16 December 2026 the first paired RAM candidate used the keyboard replay. Its USB report stopped after the initial sensor samples, before any desktop frame or haptics result. No paired fastboot return was verified within 215 seconds. The cause is unknown. The run stopped without a retry. Keep the evidence private and follow the [device precautions](README.md#physical-device-precautions) before any further device work. The separate `--probe feedback` image has only passed offline checks.

## Session services

The [input list](xsession.py) pins the PR1.3 jobs under `/etc/init/xsession`, their original binaries, the local contacts plugins and the CommHistory activation files. PID 1 exports the session bus PID and address and writes `/tmp/session_bus_address.user`. After launching Home it starts the [offline subset](xsession.h) of `group-load-launcher` in job order as UID 1000. The miner, OHM agent and contactsd retain nice level 5. PID 1 monitors exits directly. The RAM system omits Upstart's load-based spacing, respawn and reboot policies.

* **Playback** — After the file miner, `ohm-session-agent` owns `org.freedesktop.ohm_session_agent` on the session bus and announces the session to OHM on the system bus. The same `ohmd` loads `libohm_media.so` and provides `org.maemo.Playback.Manager` on the session bus. The [observer](session_bus.h) subscribes before calling `GetMute` and checks the separate Boolean `Mute` signal from that owner.
* **Contacts** — `com.nokia.contactsd` serves the import status. The original birthday, garbage collector and hotfix plugins run locally. The Qt Contacts Tracker engine needs the N9 Aegis interface even to read the birthday list. A [daemon adapter](contactsd-compat.c) verifies the running executable and shares the [private home owner check](tracker_owner.h) with Contacts. It grants no metadata group. The startup check requires the birthday stamp, collector queries and an empty list of active imports.
* **Communication history** — Both original D-Bus entries launch `commhistoryd`. The same PID must own `com.nokia.CommHistory` and `org.freedesktop.Telepathy.Client.CommHistory`. The original `CommHistory.client` advertises five filters. The running observer reports `Recover=true` and four filters, with handle types 0, 1 and 2 for Text and 1 for StreamedMedia. These give bit masks 7 and 2. The desktop and Phone replays require `libcommhistory.so.0` in both Phone and Messaging.
* **Clipboard** — The original `clipboard` uses Qt's X11 selection. It has no dedicated bus name. The [desktop replay client](session-check.cpp) writes a test selection and exits after the manager takes ownership. A second Qt process reads and clears it.

Once the miner has indexed the 30 test pictures with dates and dimensions, the replay inserts a temporary contact via Tracker, checks the birthday event in mKCal and deletes the contact. It checks the deletion marker on the same event by Tracker ID and opens the calendar only for reading. Only `--desktop-check` includes this client. The report contains exit codes and no clipboard or contact content.

On 16 December 2026 an isolated ARM32 QEMU run used the candidate's original services with Xorg, Tracker, two buses and a temporary home. It confirmed the five new names, playback signal, observer properties, clipboard transfer and birthday creation and deletion. D-Bus activation of the Telepathy entry also started both CommHistory names. Without the agent the playback name disappeared. Without the clipboard manager the transfer failed. Without the owner mapping contactsd still registered but produced no event. This setup omitted the full desktop and board services, so the whole-system bus check failed as expected. SIM, account sync, calls and SMS remain outside the offline session.

### Paired session checks on 16 December 2026

The paired 6T returned to fastboot with matching A/B state before the tests. These temporary RAM boots omitted haptics and radios. Both initial desktop replays confirmed all 24 names, the four new processes, the OHM mute signal, the empty import list and the four observer filters. Both checked clipboard transfer and birthday insertion and deletion. The original Phone and Messaging each loaded the communication history library.

Neither initial replay passed every check. The first captured the [charging banner](desktop.md) and a different order for two equal-date thumbnails. It also lacked the HAL report. The next replay matched all 40 images and the 93% battery readings. The first of eight Maliit samples at 30,808 ms differed in the original keyboard window. The other seven matched, and the two final keyboard crops matched the earlier reference. Both runs returned to fastboot after 190 seconds with unchanged A/B state. Neither confirms physical touch or panel visibility.

An independent build with unchanged programs, assets, replay schedule and checks passed the complete desktop and hardware verifier. The first keyboard sample matched at 30,810 ms. All eight source readings, 40 frames, 30 photos, 11 system names and 13 session names passed. The same mcompositor process loaded Nokia Swipe. The add-on reported 93 of 100 and 4,286 mV, consistent with the original clients. The phone returned to fastboot after 190 seconds with unchanged A/B state. The earlier keyboard discrepancy remains unexplained. The interactive and resident images passed offline checks against the same 6,613 original inputs and identical hardware payload. Neither was installed.

## Communication history

The PR1.3 Telepathy observer in `commhistoryd` uses the models in `libcommhistory.so.0`. Phone uses `CallModel`. Messaging uses `GroupModel` for the list and `ConversationModel` for a thread. All desktops [check the library](xsession.py) and both [Qt SPARQL plugins](desktop.py) against the original filesystem. The original clients, observer and D-Bus policy are unchanged.

The [history diagnostic](retail-ui.md#short-diagnostics) starts at the model API. The locked SDK subset lacks the CommHistory headers, so the [ARM32 declarations](commhistory.h) cover only the exported calls used by the [test process](history-check.cpp). The original library allocates IDs, writes Tracker and emits session signals. Only this diagnostic includes the test process. It runs as UID 1000 without additional groups, requires a temporary home and an empty store, and disables its own contact lookup. The local phone account path is a history field. The test creates no account or Telepathy channel and never requests a call or message delivery.

1. After a successful readback of the empty recent calls tab, the test adds one synthetic answered incoming call. It removes that ID after the next readback. The original Phone window must show the row and then the same empty view.
2. Once Messaging opens, the test adds a group and two already-read incoming SMS records. The same list must show both successive summaries. Opening the thread now must show both stored messages. A third record must appear in the open thread without another touch.
3. The test deletes only its own group. The thread clears in place. Back opens the empty list, which differs from the initial setup screen. The [verifier](probes.py) checks the complete application bodies below the status bar, stable window IDs, window owner PIDs, booster dispatch and the direct Tracker plugin in both clients and the writer.

A separate connection checks the writer's unique bus name and IDs on `/CommHistoryModel` for `com.nokia.commhistory` signals `eventsAdded`, `eventDeleted`, `groupsAdded` and `groupsDeleted`. Independent read-only `tracker-sparql` queries check record types, direction, read flags, answer state, message contents, channel graphs and cleanup. Neither observer generates the changes. The test covers local history from the same library entry points used by the daemon. Ingestion from a live Telepathy channel remains untested.

### History checks on 16 December 2026

In isolated ARM32 QEMU, the writer completed with the original Tracker store. With a pre-existing test call it stopped before writing and the original row remained. With the listener pointed at an unused signal path, Tracker contained the call but the probe failed. The initial group model also requested an unnecessary address book lookup. Disabling contact updates in the writer removed that request without granting any new access.

The paired 6T first showed list changes in a 13-frame diagnostic. A 15-frame run confirmed stored and new bubbles and deletion inside the thread. These runs supplied the references for the new views. The final 16-frame run also checked Back against the empty list seen in the first run. All three returned to fastboot with unchanged A/B state. The final run completed the replay in 67,003 ms with 682 display updates, four swipes and no reported kernel errors. The same PR1.3 mcompositor process loaded Nokia Swipe. The phone returned after 108 seconds. The tests used synthetic touches, no haptics and no radios. Panel visibility and physical interaction require separate checks.

The separate 40-frame desktop run had no history writer. All 40 images, the 30-photo index, clipboard, birthday and 24 bus names passed individual checks. The full verifier rejected the first Maliit source sample at 30,828 ms. The next seven matched. From the Contacts Add step, the first display page with the same grid signature took 1,490 ms here and 1,483 ms in the earlier failing run. Two earlier runs with matching first samples took 1,414 and 1,422 ms. A matching grid alone cannot identify every pixel or explain the timing. The keyboard schedule and reference values are unchanged.

An independent build of the same desktop passed the full verifier with all eight source samples, 40 images, ten swipes and no reported kernel errors. The first sample matched at 30,808 ms and the corresponding page arrived 1,473 ms after Add. Both full runs returned to fastboot after 190 seconds with unchanged A/B state. The intermittent keyboard discrepancy remains open. The interactive and resident candidates also passed offline checks without the history writer. Neither was installed.

## Original file indexing

The original `/etc/init/xsession/group-load-launcher.conf` starts the `tracker-miner` job. Its `tracker-miner.conf` selects the same `tracker-miner-fs` used here. The [build inputs](desktop.py) pin the original `tracker-store`, on-demand `tracker-extract`, MIME cache and JPEG and MP3 extraction plugins. The index covers only files visible in the temporary system. The desktop does not mount personal data partitions.

`--desktop-check` requires the original miner to reach `Idle` and the database to contain exactly 30 available photos. A second query selects only photos with creation dates and dimensions of 480 × 854. It checks every filename and the descending order by creation date and filename. See the [Gallery pixel changes and Music test scope](desktop.md). This leaves other formats, persistent database migration and personal media import unverified.

## Startup coverage

The 16 December 2026 check compared the two PR1.3 session job groups under `/etc/init/xsession` with the desktop's original input paths, packaged executables and process mappings on the paired 6T. A job can have conditions, several commands or a different launcher. These counts describe the selected targets of those jobs. They do not measure feature completeness.

| Ordinary desktop | Original process seen on 6T | Target program absent | Other tasks |
|---|---:|---:|---|
| `group-desktop` (26) | 11 | 11 | Upstart FIFO, board modules, animation signal and single sign-on activation |
| `group-load-launcher` (22) | 5 | 16 | Conditional `tracker-reindex` |

The eleven observed desktop jobs are `mprogressindicator`, `dbus`, `timed`, `mthemedaemon`, `policy-cfd`, `applauncherd`, `mcompositor`, `sysuid`, `qmkeyd`, `meego-im-uiserver` and `mthome`. The second group contributed `tracker-miner`, `ohm-session-agent`, `contactsd`, `commhistoryd` and `clipboard`. Job group and bus address are independent. For example, `timed` starts with the graphical session and serves the system bus.

## Remaining work

Continue in dependency order using the PR1.3 jobs under `/etc/init`.

1. **Sensors** — Check inverted poses and the two stability properties separately. Trace the magnetometer and calibration inputs before enabling heading.
2. **Battery and audio** — Check charger connection changes, low battery and power-saving transitions. Trace the remaining route policy, device-specific tuning and feedback services. Check other sounds and output routes separately.
3. **Feedback** — Investigate the earlier interrupted session and verify both [haptic paths](#haptic-feedback) on the phone. Check physical feel, strength settings and silence before enabling them in the regular desktop.
4. **Session services** — Extend [local history](#communication-history) to contact name changes and read state across clients. Keep transport and account activation separate. Check equal-date Gallery ordering and the first keyboard sample across cold starts.
