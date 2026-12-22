# N9 Settings and swipe lock on OnePlus 6T

[简体中文](retail-ui.zh-CN.md) · [Port guide](README.md) · [Hardware build](hardware.md) · [Notices](../../NOTICE)

Home launches the PR1.3 control panel. The original `sysuid` loads Nokia’s screen lock extension. Both use the retail ARM code, Blanco theme and translations. Every desktop uses [Nokia Swipe](mcompositor.md). A local service connects these clients to the 6T drivers. See the [desktop guide](desktop.md) for the status menu, apps and replays.

## Using the phone

1. Wait for Home. A short Power press locks the session. Press again to wake. Swipe inward from an edge to unlock. With a short drag, watch Nokia Swipe restore the lock.
2. Open **Settings**. The original brightness slider controls five hardware levels. It starts at the PR1.3 default of 3.
3. Under **Device → Display**, choose a timeout of 15, 30, 60, 120 or 180 seconds. The default is 30 seconds. The swipe lock appears over the current app when idle. Unlock to continue there.
4. The original MCE display and inactivity modules apply the timeout and standby settings. The PR1.3 standby clock appears against black. A single tap keeps the clock in place. Double-tap nearby to wake the full lock before swiping.
5. Choose **Wallpaper**, tap one of the 30 original images, then use **Done** in the editor. **Cancel** keeps the previous image. The next lock uses the saved choice.
6. With the phone unlocked, hold Power for 1.5 seconds. PR1.3 requests shutdown before release. A temporary interactive boot shows the original logo, then returns to fastboot. Leave the cable attached.

Keep the USB cable attached through the paired return. All changes live in RAM. The lock guards against accidental input. Anyone can swipe it open. The standby view runs in software. The panel and touch controller stay powered. There is no hardware low-power mode, system suspend, PIN or fingerprint authentication.

## Scope

[The selection](retail_ui.py) includes the original display and brightness controls, battery, wallpaper, input preferences, regional formats, date and time, Calendar preferences, event feed, notification privacy, sound profiles and product information. Some controls are specific to Nokia services. Changing a preference cannot add missing hardware support.

- The original volume slider under **Sounds and vibrations** and the status menu use the PR1.3 [MainVolume module](services.md#system-sound-and-speaker). Both see the same six media levels. The [board client](main_volume.h) records the server ID for the current boot so Settings can reuse its connection when the applet reopens.
- Brightness writes use the existing bounded 6T controls. The battery applet reads charge and charging status from the fuel gauge. Battery wear and remaining time are unknown. The About page reads the 6T model from the device tree. It does not populate wireless or cellular identifiers.
- Paired sessions start from a host UTC sample in the Shanghai time zone. Settings and the lock share the clock format. Manual adjustments last only for this boot. There is no network time service.
- The port provides no telephony, radio, online account sign-in or device password service. No calibration, IMEI or stored user data is needed. The sound and notification pages do not establish that incoming calls, vibration or external services work.

The original [MCE and DSME](device_mode.py) run as UID 1000. The [screen service](screen-service.c) sends the user runlevel, desktop and init notifications from the PR1.3 X session jobs. MCE talks directly to sysuid. The display bridge requires the MCE indication and the matching sysuid X window. The [Settings helper](dcp-compat.cpp) remains local to Settings. The executable and applet files are unchanged.

The port keeps the PR1.3 PowerKey and TKLock sections intact. It changes only the hardware module list in MCE's configuration. [ARM32 input records](mode_evdev.h) carry both edges of Power and touchscreen activity. MCE's display, inactivity and proximity modules choose when to show the clock. The [board driver](services.md) provides light and proximity samples to the original MCE modules and sensorfw. The [accelerometer and orientation channels](services.md#acceleration-and-orientation) supply PR1.3 screen context. Home and the lock screen retain the portrait policy in their own styles. The input adapter no longer intercepts sensor reads. The lock replay verifies the original clock and unlock path. Checking the response to covering the phone requires a separate hands-on test.

The [display driver](bridge.c) implements the original framebuffer blanking request using an unlit scanout on the active panel. It never sends that ioctl to the physical framebuffer. The PR1.3 lock extension and MCE share RAM backlight properties in their private mount namespaces. No Nokia panel controls are exposed to applications.

One input difference remains. PR1.3 MCE expects a double-tap event from the touchscreen controller. The 6T kernel's Synaptics F12 driver reports contacts without that gesture. The [standby adapter](scanout/input/standby.rs) still approximates the tap pair. The [display bridge](swipe_input.h) reports `MSC_GESTURE` value 4 and MCE applies the user's wake setting. The [timing and distance thresholds](scanout.md#lock-and-standby) have not been verified against N9 hardware.

Home reads the unmodified PR1.3 Settings entry, including its D-Bus service. Both desktop and service activation use the [original invoker and M booster](desktop.md#applauncherd). Settings keeps its shipped `-outprocess` argument. The original window manager owns focus and the transition. The original applet launcher can open a separate window. Tapping Settings again requests the root page. To return to the wallpaper editor, restore its task card.

### Date and time

The original PR1.3 `/usr/bin/timed` owns `com.nokia.time` on the system bus. The screen service no longer assembles clock replies or processes time changes. [Input checks](time_service.py) cover the original executable, libraries, configuration and time zone tables. The [offline profile](inputs.json) resolves the 24-hour default and selects Shanghai. It disables cellular time, automatic clock updates and automatic zone selection. The bus permits clients to read the clock and submit wall-clock settings. It exposes no alarm queue or backup operations.

The daemon runs as UID 1000. It needs the N9 clock-setting interface but cannot set the kernel clock directly. Only this process loads the [clock adapter](time-device.c). It forwards whole seconds from `settimeofday` to the [board service](controls_server.h). The service accepts local years 2025 through 2037 only when the kernel exposes no RTC. It changes the running kernel clock in RAM. The image contains no hardware clock utility or saved events.

Each desktop report checks the bus owner's PID against the process running `timed` with the original `libtimed` and the adapter. The Settings [replay](ui_check.h) also checks the window owner, `libdatetimeapplet`, `libqmsystem2` and `libtimed`. The applet writes the 12/24-hour preference directly to GConf. The [verifier](retail_ui.py) checks the two values and the displayed choices separately. Switching format alone does not test manual time changes.

### Status clock

PR1.3 `sysuid` draws the clock. It asks `QmHeartbeat` to wake it one to two seconds after the next minute boundary. DSME's `iphb.so` arms a timer when a deadline is at most 11 seconds away. Longer waits rely on the regular input from the N9 device supervisor. Loading `iphb.so` alone could leave the status bar on its initial minute while the application clock advanced.

The 6T does not run the Nokia hardware watchdog. A [private socket](mode_heartbeat.h) carries the original one-byte pulse every 12 seconds and its acknowledgement. DSME loads the [pinned](inputs.json) PR1.3 `heartbeat.so` on its standard input and output. That module sends the internal heartbeat. The original services schedule their own wakeups. The adapter has no clock text, minute calculation or repaint request.

The Apps, Desktop and Motion replays sample the session clock on two launcher captures at least 90 seconds apart. [Verification](retail_ui.py) reads the [original digits](retail_pixels.py) back from the active page. On 90 earlier launcher captures, each digit and the colon had a single hash over all 36 rows of the black status bar. Each digit appeared in at least six runs. The check allows the original wake window and one partial second at rollover. It compares against the running RAM clock, which can lag the host by the transfer and boot time.

In a 6T capture at `9:41`, columns 458–466 matched the original 4 and 467–472 matched the original 1. No black column separated them. The host checks a continuous run of lit columns against whole glyphs and requires an exact match for every column. The digit hashes, timing limits and on-device rendering are unchanged.

### Battery and charge indication

The RX-71 battery daemon drives Nokia's gauge and charger, including GPIO writes. The 6T has different chips. A [read-only BME endpoint](bme-socket.h) reads the bq27411 gauge and the charger online flag when available. It uses PR1.3 `libbmeipc` for the status request and updates the original event counters on change. The low and full flags come from the gauge. This path never programs charging. The [original HAL add-on](services.md#battery-status-and-power-saving) uses the same IPC endpoint and sends the battery signals to MCE on the system bus.

All BME readers now get the same 1.5-second sample. The bq27411 driver reports charging according to the sign of the battery current. During a paired boot at 94% the gauge reported six consecutive zero or negative readings and then recovered to +3 mA. No charger node was available in that RAM session. Treating this as a stop and restart caused repeated charging banners over the movie and lock screen.

The [BME adapter](bme-status.h) confirms a stop after eight consecutive samples and a start after three, only at normal battery levels with an unchanged online or unknown supply. This can delay an indication by up to about 12 or 4.5 seconds respectively. A change in the charger connection when available, the charge percentage and low, empty or full flags reach clients on the next poll. The [power guard](battery.h) keeps using raw readings. Sysuid still controls the banner.

Sysuid uses the original `battery-1.so` ContextKit subscriber. It handles the charge percentage, bars, low battery and charging indication, including suppression of the indicator at full. The [provider descriptor](sysuid.py) leaves out `OnBattery` because the original plugin interprets an unknown charger connection as unplugged. It also omits both unsupported time estimates. The port lacks a calibrated 6T model for the Nokia `usetime` service. Driver diagnostics without the desktop still use the direct ContextKit provider.

Settings uses the original battery applet and `QmBattery`. The applet displays “good” even when the API reports unknown wear. One [Settings-only translation fallback](dcp-compat.cpp) selects PR1.3's “unknown” string in its place. No wear or time estimate is supplied. The replay checks the applet, API and IPC library in the process that owns the captured X window. Settings can open that window in another process.

### Product information

The original About applet calls Qt Mobility's `QSystemDeviceInfo`. The port no longer replaces either the model or manufacturer getter. The [desktop](desktop.py) activates PR1.3 `sysinfo_service` on the system bus as the session user. The activation file omits the original request for root. The original file and service binary are pinned.

Nokia's cache generator `sysinfod` reads CAL and BB5 data unavailable on the 6T. After init checks the device tree, the only field available in the RAM cache is `/component/product-name` with the value `OnePlus 6T`. The [startup check](power-context.cpp) verifies this exact value and the complete key list, with both replies from the same service process running as UID 1000. It never requests a device identifier.

## Building and checking

Follow the [base build](README.md) and [hardware steps](hardware.md) with Python 3.12 or later. Reuse SDK headers that pass the current input checks. If needed, extract them into a new directory with [sdk_headers.py](sdk_headers.py). Use the hardware guide's `fajita_hardware_build` function and new private output directories.

The [startup animation](services.md#original-startup-animation) also needs host `ar`, libdeflate and two Debian armel packages. Save [gstreamer0.10-plugins-bad](https://archive.debian.org/debian/pool/main/g/gst-plugins-bad0.10/gstreamer0.10-plugins-bad_0.10.23-7.1+deb7u2_armel.deb) and [libxvidcore4](https://archive.debian.org/debian/pool/main/x/xvidcore/libxvidcore4_1.3.2-9_armel.deb) under their original names in the private `$D/hw-cache`. Keep the upstream copyright and license notices. The builder checks both packages and their selected libraries against the SHA-256 pins in [inputs.json](inputs.json). It reads only the Xvid decoder plugin and runtime from those packages. If the host cannot find libdeflate, point `HARMATTAN_LIBDEFLATE` at the shared library. The [desktop pack](resident.md#system-resources-and-upgrades) uses gzip. Its envelope, including header and padding, fits in 128 MiB. The decompressed limit is 320 MiB. Separate hardware diagnostics retain their 64 MiB transfer and 160 MiB expansion limits.

```sh
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --panel-usb "$PANEL_USB_ID" \
    --session-seconds 1800 --out "$D/retail-ui"
python3.12 -B "$P/verify.py" "$D/retail-ui" \
    --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

The optional resources travel in the same authenticated `hardware.gz`. The base image contains the initial lock background. The loader checks the exact additional filenames, sizes and hashes. Use an independently verified private [pairing profile](README.md) for this image and hardware pack. Set `wifi_calibration_readonly` to false. Omit `ui_check` for interactive use. This build cannot be combined with radio, USB networking, storage, acoustic or standalone modes.

```sh
python3.12 -B "$P/paired_boot.py" "$D/retail-ui" --profile "$RETAIL_PROFILE" \
    --panel-status "$D/retail-status" --fastboot "$FASTBOOT" --check-phone
```

The read-only check above is optional. For an interactive session, follow the [paired workflow](README.md#physical-device-precautions) and use `--boot` in place of `--check-phone`. It performs the same checks before transfer. Use a fresh status directory each time. Stop on any unexpected phone state. After a complete session, check the image, driver reports, lock transitions and paired return.

```sh
python3.12 -B "$P/verify.py" "$D/retail-ui" --rootfs "$D/retail/retail-rootfs.ext4" \
    --check-shader --capture "$D/retail-status" --require-hardware
```

## Isolated UI check

Settings replay checks the rotated display, the loaded [original compositor](mcompositor.md) and active page flips. Use a separate `--motion-check` run for transitions and task editing.

The [host X11 test](README.md) uses a private Xvfb and synthetic client windows. It checks lock input forwarding, keyboard shape changes and overlay handoff without taking over WM ownership.

```sh
python3.12 -B ports/fajita/tests/run_windows.py --sanitizers --lock-stress --keyboard-stress
```

For the on-device test, use a separate build and profile. The fixed replay captures screen contents and must run without personal data. It cannot receive input commands from the host. A real contact stops the replay. On this build any complete Power press requests an early exit.

Home can remain mapped behind the sysuid lock screen. At the `unlocked` capture, the [replay](ui_check.h) saves the frame and stops further input if the lock surface or a lock transition is still active. For older captures, the [verifier](retail_ui.py) also checks the recorded lock window and phase before reporting later menu or application failures.

```sh
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --ui-check --panel-usb "$PANEL_USB_ID" \
    --session-seconds 150 --out "$D/ui-check"
python3.12 -B "$P/verify.py" "$D/ui-check" \
    --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

Keep Chinese enabled for the fixed coordinates. Add the boolean `ui_check` set to true to the new private profile. Use the new paths. For one replay, replace `--check-phone` with `--boot --ui-check-once`. The request is recorded before transfer. Use a fresh build for another run. Verify the capture with the same options as above and the matching paths.

Fixed tests start with short Power presses to lock and wake. The tests use the same ARM32 evdev records as the driver and disable physical contact input. The verifier checks the original MCE and DSME module mappings and service owners, key timing, foreground windows, lock states, page titles, selected values and wallpaper. The lock and Home pans run through the live display loop. Interactive sessions transmit no screenshots. These automated checks cannot confirm panel visibility or a person’s touch or button press.

The first Wallpaper capture on PR1.3 Xorg caught a fading position indicator. All 1,920 differing pixels after Cancel fell in columns 470–475. At 254 dpi the 0.6 mm indicator and 0.4 mm right margin in `mpositionindicatorstyle.css` give those six columns. The original hide timeout is 1,500 ms. The [Settings replay](ui_check.h) now allows 3.8 seconds after opening the gallery and 2.6 seconds after Cancel. It still compares the full tile rows, including the indicator area.

The PR1.3 dialog stylesheet delays the title by 250 ms, then moves it for 400 ms. It delays the options by 200 ms and scales and fades them over 550 ms. The previous timeout check captured 800 ms after press, just 700 ms after release. On one boot its title was still a row too high.

In a separate eight-opening check, all eight samples at 800 or 810 ms passed the title comparison while the list was still changing. All 20 samples from 1,330 to 3,800 ms agreed byte for byte. The replay now captures both selection dialogs 1,500 ms after press. It retains the title check and requires the complete width of rows 249–621 in the timeout dialog to match the settled reference.

**Sounds and vibrations** can still be sliding into view after 2.8 seconds. In a later run a fixed four-second delay also missed the change. Both the image and the board service stayed at step 1. With the original compositor the [isolated Settings replay](sound_probe.h) now checks the active page for the slider at step 1. It requires the same position for at least 250 ms and waits at least four seconds before tapping once. It stops the replay if the target is still unavailable after six seconds. The report gives the start of the stable interval and the time of the tap relative to opening Sound. The readback still needs the original profile and slider at step 2, and the service must independently confirm 1 → 2 → 1. These waits apply only to the replay.

GStreamer writes its registry into a private RAM cache. It scans the pinned plugins in process with `GST_REGISTRY_FORK=no`. This avoids repeatedly launching the external scanner when the M booster opens the sound applet.

## On-device results

### PR1.3 time service

On 15 December 2026 a separate paired 6T diagnostic used the original round time picker. Selecting 19:55 and tapping **Cancel** left the clock at 19:47. The entire page below the status bar matched its earlier pixels. Selecting the same time and tapping **Done** advanced the session clock by 457.708 seconds after subtracting elapsed monotonic time. The board acknowledged the change. Settings, the status bar and the reopened picker all showed 19:55. Only 149 pixels in the minute digits changed below the status bar on the Settings page. This diagnostic returned 16 images, 20 full readbacks and 307 flips. It is separate from the standard replays.

The following standard Settings session started with a new host sample at 19:50. A comparison with the preceding build at 480 × 854 found changes only in the minute digits below the status bar on all three time-format pages. The six views of the wallpaper list and editor matched pixel for pixel below the bar, including the restored editor, cancellation and save. Both dismissals again matched 19 distinct compositor frames to active display pages.

The first Motion run with `timed` failed the [Calculator entry check](mcompositor.md#what-qualifies-as-a-pass). The original `crossFadeTo` took over after swap 256. The slide recorded nine consecutive swaps in 114.944 ms with six intermediate positions. All 15 intermediate fade frames matched. The run remains excluded. The same early transition has occurred on earlier builds. Its variability remains unexplained.

Two independent replays with the same desktop binaries and hardware payload passed. The slides took 198.571 and 206.949 ms, each with 14 swaps and 11 intermediate positions. Each fade matched 16 intermediate frames. The launch and raise samples at +273.091 and −273.091 pixels matched the preceding build below the status bar in all three runs. Each passing run also matched all 19 swaps for Clock and all 19 for Contacts. No application delay or change to the animation or [acceptance limits](motion_replay.py) was used.

The first thread-monitored Desktop run failed the [Phone window check](desktop_replay.py). The window still appeared mapped when Home came forward after the downward swipe. The original process survived, and the dial pad matched the previous build below the status bar. That run had no separate Phone mapping events, so it cannot establish whether the window closed later. In a separate diagnostic with the same gestures, Xorg reported an unmap 1,557 ms before the reopen request and a map of the same window 127 ms after it. Neither run is counted in the standard results.

Two further Desktop runs passed the unchanged check without the extra logging. Both reused the original Phone process and window. All ten Phone threads were on CPU 4 after Messaging took focus. The Apps replay crossed the hour boundary. The Home status bar showed 19:59 at 19:59:12 and 20:00 at 20:00:49.

Eight RAM sessions passed on the paired 6T. They covered Settings, Apps, two Motion runs, two Desktop runs with thread sampling, the power preview and a rehearsal of the resident desktop. Together they returned 275 images, 306 full page readbacks, 8,813 flips and 96 pulse replies. All eight confirmed that PR1.3 `timed` owned the time service and that the A/B state was unchanged on return. The offline installation candidate and the rehearsal matched across 7,766 common entries and used identical hardware and ROM payloads. No partitions were written. Panel visibility, finger input, physical keys and sound still need hands-on checks.

### Earlier desktop checks

On 15 December 2026 the paired 6T showed 15:44 at both 15:44:17 and 15:45:53 in an Apps diagnostic. DSME recorded a 124-second sleep for sysuid without a supervisor pulse. The new clock check rejected that second image. With the PR1.3 heartbeat module loaded, all 12 pulses received replies in a separate diagnostic. The two status readings 97 seconds apart were 15:48 and 15:50.

The subsequent Apps, Motion and thread-monitored Desktop runs read 15:54 → 15:55, 15:57 → 15:59 and 16:01 → 16:03 respectively. Settings, the power preview and the timed RAM rehearsal of the resident build also passed. Together these six sessions returned 191 images, 214 full page readbacks, 6,309 flips and 72 pulse replies. Each returned to fastboot with the same A/B state. These checks cover scripted input and the rendered pages. Physical touch, keys and panel visibility still need human confirmation.

On 15 December 2026 the Settings replay with PR1.3 SystemInfo returned 40 images, 44 page readbacks and 1,870 flips. The Settings home, Battery and About pages ran in three different processes. Battery and About reused one X window ID. The recorded owner at the time of the About readback had both `libaboutapplet.so` and `libQtSystemInfo.so.1` loaded. Battery and About matched the preceding port pixel for pixel below row 35. The original image checks and reference hashes are unchanged.

The first motion replay with this service missed `menu_late` and failed with 43 images. A separate diagnostic matched four consecutive compositor swaps to the X reader during the third dismissal. The last solid Bluetooth icon row moved through 372, 367, 287 and 72. Only the last position met the sampling range of 60–274. That leaves little margin for a slow frame. The failed run had no per-swap menu trace, so its cause remains open. The diagnostic is excluded from acceptance.

The standard motion replay then passed all 44 images, including five dismissals. The Settings, motion, monitored desktop, apps and power replays and a resident RAM rehearsal passed with 191 images, 214 full readbacks and 6,248 flips in total. Every run confirmed the same public model and unchanged A/B state. The resident candidate matched the rehearsal in 7,741 shared entries. No installation or hands-on testing took place.

On 15 December 2026, two battery trials were excluded. Requiring a charger node absent on a normal RAM boot stopped the first provider. The second exposed a spurious “on battery” value and checked the Settings home process for an applet opened elsewhere. In an isolated test the original subscriber requested the same full gauge reading twice, once on subscription and again after a BME event file notification. The second request arrived before Settings opened.

The corrected Settings replay on the paired 6T returned 40 images and 1,857 flips. Sysuid loaded the original battery plugin. The battery window belonged to a different Settings process from the home page. Both readers reported 100%, full and no charging indication. All pixels below the status area on Battery and About matched the preceding port with the same reading. Also verified were 44 motion images, 40 multi-app images, 40 desktop images with thread sampling and a resident RAM rehearsal. Its hardware package, ROM and 7,738 shared entries matched the offline resident candidate. These tests did not cycle the battery, test unplugging or confirm the physical panel.

The Settings replay measures idle time from the last release after selecting 15 seconds. That setting controls dimming. The standby clock can appear later. The replay must observe the lock indication and the same sysuid window before tapping the clock, then the full lock before swiping. A missed transition stops the replay so a test gesture cannot dismiss Settings.

On 14 December 2026, an earlier replay reached the Device page but missed the expected idle lock. The cause of the delay remains open. With the checks above, two subsequent 180-second runs on the paired 6T recorded standby after 23,850 ms and 23,811 ms respectively, the latter with thread monitoring. Each returned 40 images covering four lock cycles, the clock before and after a single tap, the full lock after a double tap and Settings after unlock. Both returned with unchanged A/B state and no CPU fallback. These runs used scripted input. Physical touch, Power presses and panel visibility still require hands-on checks.

On 13 December 2026, a paired 6T completed the 150-second Chinese replay. The 40 readbacks covered three lock and unlock cycles, cancellation of a short swipe, brightness, volume, the 15-second timeout, 12-hour time, wallpaper preview and saving, and the standby clock. The editor resumed after a trip through Home. A double tap returned to the full lock, and a right-edge swipe resumed Settings. The phone replay exercised the left, right and bottom edges. A separate host X11 test covered all four edges.

The interactive build completed an unattended 1800-second session with no screenshots or contacts. The lock and standby transitions were acknowledged and the brightness dropped to 128. Both runs used the Adreno 630 for scaling without CPU fallback. Neither reported display underruns or timeouts. The A/B state was unchanged on return to fastboot. No one observed the physical display or operated the touchscreen or Power key during these checks.

## Short diagnostics

On the [7.3.9 RAM desktop](gles.md#grouped-739-diagnostics), `--replay-739 services` covers `sync`, `share` and `transfer` together. Use `--replay-739 interaction` for `lock`, `launch`, `clock` and `keyboard` in one session. The paired launcher accepts only the group named in the image, and the verifier checks the entire sequence. Use separate images for the individual cases when investigating a failure or testing independent startup.

For a local failure, build with `--probe wallpaper`, `phone`, `history`, `search`, `feeds`, `office`, `video`, `accounts`, `mail`, `sync`, `share`, `transfer`, `appgl`, `maps`, `drive`, `maps_clean`, `drive_clean`, `keyboard`, `feedback`, `launch`, `lock`, `clock`, `density` or `raster` in place of `--ui-check`. The `maps_clean`/`drive_clean` probes exercise the clean ordinary desktop Home-icon path without the isolated GConf/`Drive.ini` presets; they verify the original Nokia Account prompt and cancel/lifecycle behavior and document the offline account limitation. Keep `--session-seconds 150` as the watchdog. These builds share the offline PR1.3 desktop and synthetic touch path. Use a fresh, independently pinned UI profile, run the same preflight and consume one `--ui-check-once` receipt. No resident, radio or profiling options are allowed. A real touch stops the replay.

The last scheduled readback starts a two-second drain before normal shutdown. The five display observations fit inside the shorter session. A capture needs its matching name, for example

```sh
python3.12 -B "$P/verify.py" "$BUILD" --rootfs "$ROOTFS" --check-shader \
    --capture "$CAPTURE" --require-hardware --probe wallpaper
```

The [Search replay](services.md#local-search) uses `--probe search` to create a temporary contact in Contacts and check the original index for both an application alias and the new contact.

Build and verify the [Office replay](services.md#office) with `--probe office`. It creates two files in the RAM session, opens them from the Documents list and reads Tracker after each open. The ordinary desktop contains no test documents.

Build and verify the [Video replay](services.md#video) with `--probe video`. It supplies one silent Motion JPEG AVI in the RAM session, opens the original Video & TV list and checks indexed metadata, window ownership, the call-state module and two full-screen playback frames. The ordinary desktop contains no video sample.

Use `--probe feeds` when building and verifying the [Feeds replay](services.md#feeds). Only this diagnostic uses the original utility to add a temporary article. It checks the factory channels, unread indicator, article body and read flag in Tracker.

The wallpaper case checks both dismissals, including intermediate pages. Phone checks the original process across minimize, close and reopen. [History](services.md#communication-history) checks live contact renames in Phone and Messaging, then follows Messaging’s read acknowledgement back to a separate CommHistory model and Tracker. It uses only synthetic local records. Keyboard checks English input and the original Maliit shadow. Launch checks cold and warm Calculator windows. Lock checks a cancelled swipe, unlock and resume. A diagnostic has no standing as a full replay. Keep the standard runs for motion timing, longer observation windows and acceptance. Retain failures separately. Stop on unexpected device state.

Ordinary interactive builds include the original [feedback services](services.md#haptic-feedback) and PMI8998 driver by default. Keep the normal panel profile for these builds. The `--probe feedback` replay uses the same services and driver, runs the keyboard sequence and adds a single libngf notification after unlock. It requires separate register readbacks for the notification and keyboard intervals. Keep the [interrupted sessions and driver checks](services.md#haptic-feedback) separate from replay results.

For a hands-on test, add `--feedback-test` to the paired Chinese offline desktop build with `--session-seconds 300`. Set `feedback_test` to `true` in its independently pinned private panel profile. Use the normal paired panel checks and keep the one-use `feedback-requested` receipt even after a failed transfer. This image has no replay, scripted notification or resident mode. Wait for `VIBRA device=1` and an initial report with 32 slots. Unlock, open Notes and try the original keyboard. Confirm sensation by hand and check the complete report and paired return separately. Stop on an interrupted report or unexpected phone state.

### Optional 2× Qt text

Add `--retina` to a paired Chinese offline RAM desktop build for interactive use. Leave it out for stock rendering. Use a separately pinned image and the usual paired panel preflight. This option is off by default and unavailable on resident images.

The driver receives pixels after Qt 4 has rasterized the text. To retain outlines, the [Qt adapter](retina_qt.h) draws eligible `QStaticText` calls into a private 2× image during the normal viewport paint. Qt still draws the original once with the caller’s own text and transform. The adapter leaves the application's cache policy, 480 × 854 layout, input and animation clocks alone. It never requests an extra scene paint. The [display path](retina_scan.h) accepts only completed patches whose original backing pixels match the full X image. It maps their four samples per pixel onto the existing 1080 × 1922 viewport. A changed window, lock or keyboard falls back to normal display.

Build two separate `--probe raster` images with and without `--retina` and verify both captures with `--require-hardware --probe raster`. The [short replay](probe_steps.h) checks unlock, Home, Calculator 0 and 2 + 3 = 5, Settings, a moving list, its return and both swipes Home. The 3.2 s scroll measurement excludes the separate mid-drag readback. The [verifier](probes.py) ties the Qt output to the window owner and checks the full Calculator results and Settings body separately from the original pins.

In the first 2× trial on the paired 6T, Chinese Settings labels and Calculator keys gained detail. Home labels and artwork were already bitmaps. Qt 4 omitted the large result digits at 2×, so the [pixel check](retina_quality.h) kept their exact original appearance. Settings recorded 131 changed frames at 41.8 fps with a 36 ms P95 interval in the control and 85 at 27.4 fps with a 56 ms P95 interval with enhancement. All 85 used Qt patches. Unlock and Home each measured 18 ms P95 in both runs.

#### Scrolling with 2× text

After the normal Qt draw, the adapter trims blank margins from the extra draw, keeping two logical pixels around the ink. NEON checks eight pixels at a time with the same rounding and rejection threshold. Only during this extra work, the [current thread](retina_cores.h) can use the four fastest cores if all eight were available. It then restores and checks its original CPU affinity. Restricted threads keep their existing masks. Display updates cover the changed rows, both old and new text positions and any update missed by the other framebuffer page.

For a separate comparison, a temporary instrumented image alternated the previous (A) and updated (B) 2× paths in one Settings process on the paired 6T. The eight identical 3.2 s scrolls ran in ABBA BAAB order. A ninth scroll and a separate mid-drag capture were excluded. Mean text area fell from 115,206 to 29,704 logical pixels per frame. Rates use the total number of intervals divided by their combined duration. P95 uses the pooled intervals.

| 2× path | Changed frames with 2× text | Frames/s | P95 interval | Intervals over 25 ms |
| --- | ---: | ---: | ---: | ---: |
| Previous | 261/261 | 20.7 | 73 ms | 96.9% |
| Updated | 588/588 | 46.6 | 35 ms | 30.1% |

Individual updated runs ranged from 32.1 to 53.4 fps. A separate boot without the comparison switch passed the raster diagnostic at 36.9 fps and 35 ms P95, with 2× text in all 115 changed frames. Calculator and Settings retained their original 2× reference checks. These are completed display writes during scripted input. Keep the original [motion checks](mcompositor.md) and check visibility and touch separately.

#### Settings scroll on Linux 7.3.9

In a separate 2× trace, 55 of 104 Qt paints started and ended on different CPU clusters. Median paint time was 20.88 ms. The median interval between paints was 31.97 ms, and there was no compositor swap during the scroll. The [adapter](raster.cpp) uses the original booster's Settings identity to apply a [temporary CPU mask](retina_cores.h) once around the outer full-size paint. Nested 2× passes inherit it. The adapter restores and verifies the previous mask before publishing the page. Home, Maliit and Phone keep their existing scheduling.

Two temporary RAM diagnostics each ran eight 3.2 s scrolls in the same Settings process in ABBA BAAB order. A used the previous affinity policy. B limited each full paint to the four performance cores. Both used the same display schedule. Each frame count and duration matched its own sequence of completed flips. The table pools the intervals of four scrolls per policy and excludes the ninth scroll and the separate mid-drag capture.

| Grid | Policy | Frames/s | P95 interval | Intervals over 25 ms |
|---|---|---:|---:|---:|
| 1× | A | 50.51 | 33 ms | 19.68% |
| 1× | B | 58.17 | 19 ms | 3.28% |
| 2× | A | 33.80 | 40 ms | 80.71% |
| 2× | B | 48.02 | 34 ms | 26.33% |

The adapter restored the mask after all 762 ordinary and 626 double-resolution B paints. All 424 A and 604 B changed pages on the 2× grid carried double-resolution text. Individual 2× B scrolls still varied from 37.27 to 58.27 frames/s.

A further eight 2× scrolls compared restoring the mask before validating the pixels with keeping it through validation and the backing copy. Including those steps increased the pooled rate from 46.63 to 55.30 frames/s, with P95 falling from 34 to 32 ms and long intervals from 30.36% to 8.95%. All 587 and 697 changed pages respectively used 2× text. The latter policy, retained here, ranged from 44.34 to 59.37 frames/s. A separate row-copy experiment changed 49.75 to 48.55 frames/s with P95 unchanged at 34 ms, so the adapter retains the existing copy.

During nine consecutive 2× scrolls with that four-core mask, the slowest and fastest segments ran at 32.93 and 59.27 frames/s. The median time between X11 reads of changed frames was 31.98 and 16.80 ms respectively. From read completion to flip the medians were 8.20 and 13.72 ms. The long waits occurred before the display bridge received the new content.

Two additional 2× trials alternated the four performance cores (A) with one performance core for each paint (B). One used CPU 7 in ABBA BAAB order, the other CPU 6 in BAAB ABBA order. The pooled rates rose from 48.95 to 55.29 and from 46.15 to 52.45 frames/s. Across the 16 segments the time from selecting the mask through validation averaged 12.45 ms on A and 11.23 ms on B. The sampled performance cluster frequencies also differed, averaging 1,254 and 1,345 MHz. These samples cannot isolate the cost of migration alone.

| Paint policy | Paints ending on a different core | Pooled frames/s | P95 interval | Intervals over 25 ms | 2× pages |
|---|---:|---:|---:|---:|---:|
| Four cores | 126/1,236 | 47.55 | 34 ms | 332/1,189 | 1,194/1,197 |
| One core | 0/1,413 | 53.87 | 33 ms | 160/1,349 | 1,357/1,357 |

The final policy allows all four performance cores during ordinary Settings paints. When a 2× page is open for painting it selects the last core in that mask, separate from the first core used by Phone. A previously restricted thread keeps its mask. No process-wide frequency or scheduler setting changes. With the timing probes removed, nine consecutive 2× scrolls ranged from 40.52 to 59.28 frames/s, with a median of 54.73 and a pooled rate of 53.08. All 1,505 changed pages retained 2× text. The pooled P95 interval was still 33 ms.

#### Reusing small Settings pixmaps

On Linux 7.3.9 only, the [2× Settings path](settings_pixmaps.h) can reuse a Qt image for a whole, small X pixmap drawn into the rotated raster viewport. The cache belongs to the view and holds at most 32 images of up to 96 × 96 pixels each (1.125 MiB of pixels). It leaves point draws, cropped sources, other transforms and unsupported paint states to Qt. This keeps the shared status strip live. Do not extend this to shared memory that can change without an X request.

The Qt key and XID can both stay constant when another X client repaints. The [observer](pixmap_damage.h) uses the original libxcb on a separate connection because the ARM32 sysroot lacks the generated DAMAGE bindings. It checks [DAMAGE](https://xcb.freedesktop.org/manual/damage_8h_source.html) registration through [XCB](https://xcb.freedesktop.org/manual/xcbext_8h_source.html) before copying. One round trip per subsequent paint orders preceding notifications. Each draw also checks for pending events without waiting. First damage retires the affected image. An unrecognised notification or connection failure disables reuse for that view.

On the paired 6T, 35,248 comparisons of Qt's original draw with the image draw on identical backgrounds found no pixel differences. A separate offscreen test repainted an X pixmap while keeping its Qt key. The changed image returned to Qt and showed the new colour while another image remained reusable.

Two RAM boots alternated the original and cached paths in the same Settings process in ABBA BAAB and BAAB ABBA order. The table pools eight scrolls per path, excluding each ninth scroll and the separate mid-drag capture. Paint time runs from viewport entry to just before publication and includes observer setup. The read counts cover the GUI thread during Qt painting.

| 2× path | Median XGetImage calls / paint | Median time in those calls | Median paint | Frames/s | P95 flip interval | Over 25 ms | 2× pages |
|---|---:|---:|---:|---:|---:|---:|---:|
| Original | 43 | 2.98 ms | 10.73 ms | 56.73 | 27.79 ms | 88/1,420 | 1,428/1,428 |
| Reuse | 20 | 1.38 ms | 9.44 ms | 58.65 | 17.30 ms | 36/1,470 | 1,478/1,478 |

Pairing the scrolls by order across the two boots, the median read count and paint time fell in all eight pairs. The frame rate rose in six. The median setup time increased from 0.09 to 0.22 ms. A separate single scroll without the timing probes kept 2× text on all 180 pages at 57.30 frames/s. Its P95 flip interval was 26.20 ms, with 9 of 179 intervals over 25 ms.

Two further RAM boots used the same bridge and repeated the scripted scroll nine times each without Qt timing probes. Only the raster library and boot identities differed. These sequential boots can vary with runtime conditions.

| Nine scrolls | Frames/s | P95 flip interval | Over 25 ms | 2× pages |
|---|---:|---:|---:|---:|
| Original | 53.45 | 32.46 ms | 194/1,508 | 1,517/1,517 |
| Reuse | 58.24 | 17.42 ms | 50/1,642 | 1,650/1,651 |

One of 186 changed pages in the seventh reuse scroll used the ordinary raster. It remains in the timing results. The [reader](retina_scan.h) needs a stable Qt page with a matching base and valid text. Each boot recorded one serial change during copying. A second page can still match after such a change, and the counter has no page identifier. The trace cannot identify which condition caused the fallback.

Four stationary captures below the status bar and the aligned overlap of the mid-scroll capture matched the earlier 2× reference pixel for pixel. These are graphics diagnostics. At zero lux Qt supplied no timestamped light sample and the whole-device check failed.

### Double-resolution stills

Use `--probe density` for both build and capture verification. Qt 4 on this desktop normally paints one pixel per logical unit. Once that image has reached the panel driver, the driver cannot recover glyph outlines. In this diagnostic only, the [raster adapter](density_view.h) asks the original Qt view to paint a 1× control and a 960 × 1708 portrait image on its own GUI thread. X, layout, theme inputs, hit targets and Swipe coordinates remain unchanged.

[Scanout](density_scan.h) requires the same unlocked full-screen window and an exact match between the control and **both** surrounding desktop reads. Turnip maps the result into the existing 1080 × 1922 viewport at y = 209. The first X change returns both buffers to normal updates. The replay opens Calculator, enters 2 + 3, checks 5, returns Home, opens Settings and swipes back.

On the paired 6T, scaling the view directly lost the large zero in Calculator. Recording the original commands in Qt’s `QPicture` first and replaying them at 2× restored the zero. The [host checks](probes.py) cover the entire result area. Settings text and Calculator digits gained detail. Home’s application names and icons still repeated pixels in 2 × 2 blocks. The diagnostic request took 165–232 ms per page in the reference run, including polling, both renders and transfer. This is unsuitable for continuous motion.

In this diagnostic only these three stills use 2×. Transitions, the lock screen and ordinary boots retain their original resolution. A cached bitmap gains no detail. A successful diagnostic covers the active page and scripted input. Use the separate [motion replay](mcompositor.md) for animation timing and inspect visibility and actual touch on the phone separately.

### Clock alarm buttons

PR1.3 `clock.css` names eight Blanco `color16` images. The earlier image selection omitted them. On the paired 6T, pressing **+** and opening the alarm sheet showed flat red rectangles behind **+** and **Save**. [The builder](retail.py) now includes those eight original PNGs at their firmware paths. The Clock binary, stylesheet, shared theme service and graphics drivers are unchanged.

The [Clock diagnostic](probe_steps.h) checks one Clock window with `libclockwidgets` and `libmeegotouchviews`. It samples the pressed **+** in the full alarm list and the entire sheet header before, during and after pressing **Save**. It moves off **Save** before release, checks that the sheet returns to its original pixels below the status bar, then cancels and checks the empty list. This does not test saving or alarm wakeup.

On 16 December 2026 a separate RAM test restored the eight files after reproducing both red backgrounds. Reopening Clock alone left the same pixels. In a second test, sending `SIGHUP` to the original `mthemedaemon` after restoring the files refreshed the same Clock window without restarting either process. The pressed alarm list and both sheet header states matched the ten-image `--probe clock` run exactly. Ordinary images include the files from startup and send no reload signal.

### App-specific Blanco artwork

The PR1.3 apps can override the desktop colour. The old selection left the Contacts header and the elapsed part of the Music slider solid red (`#ff4040`). The old Contacts and task preview samples included that fallback, and the playback test counted its pixels. [Packaging](retail.py) now follows the explicit colour IDs in the selected styles and in `libgallerycore`. The additional 43 images cover the location picker (3), Messaging (6), Contacts (7), Gallery and Camera (10), and Music (12). Camera imports the Gallery style.

The [desktop](desktop.py) also includes the original search, recipient, emoticon, account, video and content widget resources. Home, notifications and search use their stock icons. Two unmodified portrait Calendar backgrounds travel in the checked RAM extension to leave space in the boot image. Their installed paths are unchanged. No additional network service runs.

The factory PR1.3 `video.css` names one selected sheet-button background that is absent from the original theme. [Packaging](retail.py) records this fallback and leaves that path out of the colour check instead of fabricating the image.

In a separate paired RAM diagnostic, restoring those 43 images and reloading the original theme service replaced all 33,243 red Contacts background pixels with the corresponding pixels of the 480 × 72 Blanco image. Everything below the header stayed identical. In the paused Music window only the 10-pixel-high slider changed below the status bar. The [desktop](desktop_replay.py) and [Music](apps_replay.py) checks cover the corrected header, task preview and slider. The colour overrides do not affect every screen. The Gallery introduction and empty Messaging view stayed identical in this comparison.

The Contacts task also changes the background under its 48 × 48 close button. In both edit samples, exactly 148 pixels changed where the icon lets the background through. Recomputing the blend from the original icon and the dimmed card matched both samples. The opaque centre and the other two button tiles were unchanged. Only the reference for the complete Contacts tile changed in the [motion check](motion_replay.py).

The [pinch samples](switcher_replay.py) also include that header. Outside the moving clock hands, every changed pixel in the inward, overview and outward samples fell within the Contacts header. Independently resampling all three full-size windows reproduced the overview previews. The same gesture timing, masks and per-page checks still apply.

The empty Messaging list hid a second omission. The new message sheet displayed `qtn_re_to` and `qtn_re_text_edit_prompt_to` because the recipient editor's translation catalog was missing. The desktop includes the stock catalogs for the recipient editor, content items, search, tagging, location, account and Save As widgets. The Phone diagnostic now opens an empty message, checks both Chinese labels outside the blinking caret and cancels back to the same empty list. It never supplies an address or sends a message.

### Inspecting a failed replay

New paired offline replays and probes without profiling or resident mode record a bounded trace automatically. Keep the private capture directory. Open `trace.json` or run the following from the repository root.

```sh
python3.12 -B ports/fajita/replay_trace.py "$CAPTURE" --label phone
```

Linux 7.3.9 also records [per-frame driver timings](scanout.md#reading-the-frame-timings) during measured drags.

Omit the label for a summary. The label selects the interval since the preceding image. The index joins module and process reports, X11 window events and screenshot numbers. Times are monotonic microseconds since boot. A page row carries the X read time, sampled RGB grid from the logical image and completion time returned by the KMS writer. The motion and Settings runs reuse their existing samples. Zero means no sample. A matching swap grid is a correlation hint. Keep using the separate page readbacks and motion checks.

Only the bridge writes the 16,384-row RAM ring. After it exits, PID 1 sends the committed rows once. A failed run can retain recent events even when the final screenshot is missing. Power loss or a lost USB connection can prevent delivery. The index can describe incomplete evidence and is never used for acceptance. The verifier reads `trace.bin` again and checks its receipt, sequence, timestamps, counts, image hashes and normal completion. Older images and captures keep their original checks.

### Trying a clock adapter in RAM

This paired diagnostic can restart the original `timed` with up to three ARM32 builds of [its adapter](time-device.c) during one launch probe. The `--hot-kernel` and `--hot-display` diagnostics also remain on the explicit legacy 6.16.7 kernel, and this diagnostic does too. Pass both `--ams641rw` and `--panel-state` and no `--linux-739`. 7.3.9 rejects `--hot-time` and uses trace version 2, while the trial payload and verifier support trace version 1 only. This clock-adapter trial is separate from hot-kernel testing and cannot be combined with `--replay-739`, resident or standalone images, `--hot-kernel`, `--hot-display`, live sessions, radio options or physical storage tests. Use a verified, non-trial probe as the source of the three PR1.3 link libraries. With the usual compiler and SDK environment, build each local candidate in a private, fresh directory. For example, the following uses size optimization. The regular adapter uses `-O2`.

```sh
python3.12 -B ports/fajita/hot_time.py --base "$BASE" --touch-context "$SDK" --opt s --out "$TRIAL"
```

Keep the source revision for each candidate. On that legacy 6.16.7 build, use `--probe launch --hot-time "$TRIAL"`. Repeat `--hot-time` for more candidates. Review each digest and the image, keep the trial files next to the new image and obtain the ordinary one-use pairing receipt. Run the standard preflight and RAM boot. Verify with the original filesystem, hardware checks and both diagnostic switches.

```sh
python3.12 -B ports/fajita/verify.py "$BUILD" --rootfs "$ROOTFS" --check-shader \
    --capture "$CAPTURE" --require-hardware --probe launch --hot-time
```

The boot image fixes each size and SHA-256 before the session. After the hardware extension receipt and readiness marker, the host sends the selected bytes once. PID 1 checks each digest, writes only fixed RAM paths and restarts only the UID 1000 clock service. The last cycle restores the original adapter. Check module mappings, the new D-Bus owner, read-only clock queries, screenshots, normal return and unchanged slots. Each cycle time includes a 600 ms settling interval. New unlisted code requires a fresh image. There is no command listener, clock-setting request, radio experiment or resident mode. A trial cannot replace a full replay.

### Switching kernel modules in RAM

The paired launch probe can load two builds of [fajita_trial](hot-kernel/fajita_trial.c) in one boot. The kernel, device tree, bound panel and MSM display controller stay in place. Use a new RAM boot for changes to built-in code. Keep these checks separate from clock trials, radio tests, profiling, resident images and full acceptance.

Follow the [panel build instructions](README.md#offline-build), adding `--trials` to `build_panel.py` and using a fresh private output directory `$MODULES`. It reproduces the normal panel pair and checks the trial sources, symbols and stripped module bytes against [the input lock](inputs.json). For later builds add `--exports "$MODULES/vmlinux.symvers"` and select a new output directory. Only the pinned export table may replace the kernel symbol rebuild. A new implementation needs review, its own source and module pins, and a new image.

Add the following options to the ordinary offline desktop build. Keep the same 150 second limit, independent image check, fresh private profile, phone preflight and one-use UI receipt.

```sh
--probe launch --hot-kernel "$MODULES/cpu.ko" "$MODULES/memory.ko"
```

The first module samples either side of unlock. The second samples either side of the Home pan. Reverse the arguments in another build to compare the same counter across interactions. CPU numbers are policy requests in kHz for CPUs 0 and 4. Memory counts total and free RAM pages. Each pair of samples must enclose real KMS flips on the replay clock. Inspect `module_trials` in the verification output.

```sh
python3.12 -B ports/fajita/verify.py "$BUILD" --rootfs "$ROOTFS" --check-shader \
    --capture "$CAPTURE" --require-hardware --probe launch --hot-kernel
```

Both files are part of the paired RAM image. [PID 1](hot_modules.h) checks each digest on the same descriptor used for loading, requires a live module, checks for zero references, requests normal removal and verifies disappearance before the next load. The final state has no trial module. There is no forced removal or USB module loader. On a failure preserve the evidence and stop.

### Switching backlight code in RAM

Use the same `--trials` output and paired launch procedure as above. This diagnostic remains on the explicit legacy 6.16.7 kernel. Pass both `--ams641rw` and `--panel-state` (the following pair) in place of the default 7.3.9 bundle, and do not pass `--linux-739`. Select `--probe launch` with `--hot-display` and keep the standard 150 second limit.

```sh
--ams641rw "$MODULES/panel.ko" --panel-state "$MODULES/fajita_panel_state.ko" \
    --probe launch --hot-display "$MODULES/helper.ko" "$MODULES/packet.ko"
```

The [diagnostic driver](hot-display/route.h) holds a module reference for just one synchronous transfer. The first [implementation](hot-display/fajita_trial.c) handles the existing 480 request and the second handles 512. One calls the standard kernel helper and the other sends the same two big-endian bytes with DCS command `0x51`. Reverse the module arguments in a fresh build to test both at each level. There are no extra writes, panel resets, display mode changes or driver rebinds.

After the independent image check, fresh pairing, preflight and one-use RAM boot, verify the capture.

```sh
python3.12 -B ports/fajita/verify.py "$BUILD" --rootfs "$ROOTFS" --check-shader \
    --capture "$CAPTURE" --require-hardware --probe launch --hot-display
```

Each module must handle exactly one successful transfer. PID 1 checks the panel reply before switching. Verification matches the write to the completed KMS refresh and checks that the normal path wrote 384 after unloading and that the panel returned 384 at the end. These readings cannot confirm visible light. Use the regular panel modules and a separate full [motion replay](mcompositor.md#what-qualifies-as-a-pass) for acceptance. Changes to the bound driver itself, the kernel image, MSM, DPU, DSI or the device tree still require a new RAM boot.

### Rebuilding a single module

Add `--keep-kbuild` to `build_panel.py --trials` once. Keep the resulting `$MODULES` directory private and in place. Treat the whole source tree, Makefiles, tools and generated headers as trusted build inputs. Recreate the kit after changing them. Use a fresh output directory for each revision.

```sh
python3.12 -B ports/fajita/rebuild_module.py --kit "$MODULES" --target cpu --out "$REVISION"
```

Choose `cpu`, `memory`, `helper` or `packet`. Omit source options to reproduce the locked reference. To check an edit, add `--source "$EDIT" --sha256 "$REVIEWED_SHA256"` after reviewing the exact C file. The tool compares global symbols and module metadata to the pinned reference and records the source and module hashes in `revision.json`. A matching interface cannot establish code safety. The regular paired images still require the original module hashes.

### Keeping the paired USB session open

Use `--probe launch --live-session link` for a transport-only check with the usual 150 second watchdog. Keep the entire build, including `live.key`, and the capture private. Each new build uses a fresh 32-byte key shared with its RAM image. After independent verification and pairing, run the usual `--check-phone`. Only for this diagnostic, add `--live-once` to `--boot --ui-check-once`. The same serial receiver stays connected. It checks the hardware receipt and waits for the seventh screenshot and a fresh device nonce.

The host generates three 8 KiB packets and a close record in sequence. Each frame carries an HMAC-SHA256 over the nonce, sequence number, type, length, source digest and payload. A partial transfer has three seconds. The entire window lasts at most 90 seconds within the existing watchdog. Keep every receipt. Stop on failure, including a lost connection. Never reuse an image, key or capture directory. The link test loads no code.

```sh
python3.12 -B ports/fajita/verify.py "$BUILD" --rootfs "$ROOTFS" --check-shader \
    --capture "$CAPTURE" --require-hardware --probe launch --live-session link
```

### Updating a kernel counter during a boot

Use `--probe launch --live-session kernel` with the live procedure above. The receiver keeps the serial port. Wait for `$CAPTURE/window.json` in a second terminal. Work in a private copy of [the counter source](hot-kernel/fajita_trial.c). Edit only the selected implementation. After reviewing each saved revision, run the first command with its SHA-256. Choose `cpu` or `memory`. Wait for the acknowledgement before the next edit. Run the second command once at the end.

```sh
python3.12 -B ports/fajita/live_update.py "$BUILD" --capture "$CAPTURE" \
    --kit "$MODULES" --target cpu --source "$EDIT" --sha256 "$REVIEWED_SHA256"
python3.12 -B ports/fajita/live_update.py "$BUILD" --capture "$CAPTURE" --finish
```

The paired Mac authorizes kernel code for this boot. Use only trusted, reviewed code. Transfer authentication and interface checks cannot isolate a faulty kernel module. Keep the build tree, key, image and capture under the developer's control. There is no shell or input for a precompiled module. Each of one to eight revisions uses a fresh compilation and a sealed anonymous RAM file. PID 1 checks two samples around a real active page readback, zero references and normal removal. A rejected transfer stops the session. Check the capture as above with `--live-session kernel`. Retain all source snapshots, binaries and receipts privately.

### Updating the AMS641RW backlight during a boot

Use a current `--trials --keep-kbuild` kit. This diagnostic remains on the explicit legacy 6.16.7 kernel. Pass `--ams641rw "$MODULES/livepanel.ko"` together with the regular state module `--panel-state "$D/panel/fajita_panel_state.ko"` and no `--linux-739`. Choose `--probe launch --live-session display` for both build and capture verification. Use the same live pairing, submission and finish commands. Set `--target backlight` and edit only the body of `encode_level` in a copy of [this C file](live-display/fajita_trial.c). CPU and memory revisions can share the same window. At least one backlight revision is required.

The separate panel build limits dispatch to PID 1 repeating the current 384 level. Startup and all other callers retain the normal path. The transfer checks both encoded bytes before issuing the original DCS command. For each revision, require a successful single write, a normal panel reply, a KMS page readback, normal unloading and another write and reply through the bound driver. The session ends with a further independent reading. A different current level stops the test. No blanking, driver rebind or new screen mode is involved. Restore the normal panel for the full [motion replay](mcompositor.md#what-qualifies-as-a-pass).

### Timing eight edits on the same boot

Use a new live display session as above. Start the paired boot in one terminal. In a second terminal run the benchmark instead of making manual submissions. It waits for the window and finishes it itself. Use the same new capture path in both terminals. Once the phone has returned and the paired launcher has exited, verify and export to a new private directory.

```sh
python3.12 -B ports/fajita/live_benchmark.py "$BUILD" --capture "$CAPTURE" --kit "$MODULES"
python3.12 -B ports/fajita/verify.py "$BUILD" --rootfs "$ROOTFS" --check-shader \
    --capture "$CAPTURE" --require-hardware --probe launch --live-session display --live-report "$REPORT"
```

The device nonce selects the order of four CPU sampling edits and four equivalent backlight encodings. The benchmark alternates targets, saves and syncs the C files and invokes the normal update command separately for each revision. It waits for each acknowledgement before the next edit. The verifier reconstructs the edits, checks eight distinct executable sections and requires a separate active page readback per update in addition to all ordinary launch checks.

`summary.json` and `timings.csv` report microseconds. On the Mac, edit, dispatch overhead, build and exchange add up to edit-to-acknowledgement time. Exchange includes the USB write, device verification, load, sampling or backlight transfer, page readback, unload, restoration and receipt. Device intervals use the phone clock and overlap that exchange. Save-to-acknowledgement and edit-to-command-return are separate totals. No figure includes thinking time, the initial boot, closing the session or full acceptance. Use a fresh boot for further batches.

On the paired 6T on 16 December 2026, the first edit through the eighth acknowledgement took 14.471 s including the gaps between commands. The last command returned at 14.478 s. The single-round median was 1.593 s (range 1.456–2.536 s), with 1.559 s for CPU sampling and 1.966 s for backlight encoding. The build and exchange medians were 1.307 s and 0.194 s. The entire RAM boot through return took 74 s with 374 KMS flips and 18 page checks. The first attempt failed shared image accounting because forced refreshes skipped the XDamage read path. The numbers above come from a new boot after fixing the bridge with the original checks in place.

### Test a bound panel driver

Use a private Kbuild tree from `--trials --keep-kbuild`. Run the following once with a new output directory.

```sh
python3.12 -B ports/fajita/panel_dev.py --kit "$MODULES" --out "$OWNER"
```

For a separate paired, offline `--probe launch` or `--motion-check` image, use the explicit legacy 6.16.7 pair. Replace `--ams641rw` with `--ams641rw "$OWNER/checked.ko"`, keep `--panel-state "$D/panel/fajita_panel_state.ko"`, and do not pass `--linux-739`. Add `--panel-driver`. Retain the rootfs, shader, pairing, one-use replay and hardware checks. The [owner](panel_owner.h) keeps the DSI device and all six callback registrations. A mutex covers each synchronous call and version change. The active version holds a module reference even between calls. The verifier requires a successful baseline activation and normal system backlight traffic. This diagnostic stays in RAM. Do not use its module for installation.

The owner build also extracts `$OWNER/driver.c` and `panel_context.h` from the verified 6T adaptation. The binding and default implementation compile as separate objects. Keep the originals in the private owner directory. To exercise all six operations before starting the desktop, add `--panel-cycle` to a dedicated `--panel-driver --probe launch` build. Expect a brief blank. PID 1 checks the power transition and panel replies, then the unchanged desktop replay runs. The [cycle](panel_cycle.h) takes the DRM modeset locks, requires the previous commit to be complete and calls the DRM panel helpers without disabling the DPU. A prior fbdev blank failed the kernel error check on encoder restart. Ordinary standby only changes the displayed pixels.

### Keep the edited driver active

Use `--panel-driver --probe launch --live-session driver` with the split owner and the normal status module. Use a fresh one-use live receipt as above. In a second terminal, copy `$OWNER/driver.c` to a private working file once. Edit and review that file while the phone is running. For each revision set `DIGEST` to the reviewed file's SHA-256, wait for the live window and run

```sh
python3.12 -B ports/fajita/live_update.py "$BUILD" --capture "$CAPTURE" --kit "$MODULES" \
    --owner "$OWNER" --target driver --source "$WORK/driver.c" --sha256 "$DIGEST"
```

The entire implementation, including helpers, compiles against the fixed device context. Preserve the two operation tables. Keep calls synchronous and do not retain resources past a callback. Only use trusted code. Review checks cannot isolate arbitrary kernel C. The active implementation stays pinned while the host edits, compiles and sends the next one. The receiver checks the old version again after loading the candidate, switches under the same lock and releases the old module after a successful write, KMS page and DCS reply. The bridge also requests a same-level write about 350 ms after acceptance. An immediate update may supersede that sample. Initialization changes take effect on the next panel initialization.

After one to eight revisions within the 90 s window, run `live_update.py "$BUILD" --capture "$CAPTURE" --finish` with Python 3.12. This explicitly returns to the built-in implementation and checks it before leaving. Verify with `--probe launch --live-session driver` and the usual paired, hardware, original file and shader checks. Stop on any failure. Dispatch rollback cannot repair a failed hardware transaction.

To exercise initialization changes immediately, add `--driver-cycle` to the live driver build. Each new version briefly blanks the panel, runs disable, unprepare, prepare and enable, and services a fresh connector query from the existing DRM master. Check the single 1080 × 2340 mode, its 60 Hz timings and the active framebuffer before the brightness and page checks. The six operations must all run on the same revision. Keep the panel mode, resource ownership and hardware limits fixed. This is a separate diagnostic from the one-time startup `--panel-cycle`.

### Work at the interactive desktop

For a dedicated offline paired RAM image use the same owner with `--panel-driver --live-session desk --session-seconds 300` and the original Chinese desktop. Omit replay flags, tracing and cycle options. On the same phone use the matching interactive profile with `--boot --driver-desk-once --live-once` after the paired preflight. The single-use receiver waits for the original compositor, panel handshake and system brightness service before opening the window. Use the same `--target driver` and `--finish` commands. Choose 150 to 1800 s for the desktop. From opening, the exchange is bounded to that duration minus 65 s, with a further second reserved by the client. Finishing closes the update window and restores the baseline. The interactive desktop must run its full allotted time. Leave enough time to compile and finish.

This separate desktop accepts physical input. It follows the actual brightness setting and records KMS readback times without screenshots or an input trace. Keep the screen showing content during transfers. With MCE standby and the matching locked sysuid window, validate the original clock on the full logical surface (at least 95% zero RGB bytes and 1300 bright pixels). Reject blank frames. The active-page pixel comparison is unchanged. Verify with `--live-session desk --capture "$CAPTURE" --require-hardware` and the normal rootfs and shader checks. Physical visibility and touch still need observation. The automated launch and motion replays remain separate and stop on real contact.

### Measure eight retained versions

Start a fresh paired `--probe launch --panel-driver --live-session driver` boot, optionally with `--driver-cycle`. Start the client once while the paired receiver is running. After the paired return, verify and export to a new directory.

```sh
python3.12 -B ports/fajita/driver_benchmark.py "$BUILD" --capture "$CAPTURE" --kit "$MODULES" --owner "$OWNER"
python3.12 -B ports/fajita/verify.py "$BUILD" --rootfs "$ROOTFS" --check-shader \
    --capture "$CAPTURE" --require-hardware --probe launch --live-session driver --driver-report "$REPORT"
```

Each edit is written and synced after the phone issues its challenge. The ordinary run changes DCS brightness encoding and transfer preconditions. The cycle run also changes shutdown, regulator error handling, preparation, enable and mode discovery. The per-build registration object contains the sequence number. The verifier checks distinct executable sections of the implementation object itself and requires those bytes in the corresponding transmitted module. Every version needs a real write, another after acknowledgement and a final one after the next module has been staged or finish requested. It also needs contiguous kernel ownership intervals and two independently checked pages. Closing explicitly restores and checks the baseline, for 27 active-page checks including the original ten.

`timings.csv` gives microseconds per round. Edit, dispatch overhead, incremental Kbuild and exchange add up to edit through receipt. Exchange includes the USB write, authentication, previous version check, handoff, any panel restart, page comparison, DCS check and retirement. Phone timings overlap the host exchange. `summary.json` includes elapsed time to the last receipt, command return and close. Only the close total includes the final 800 ms sampling delay and explicit rollback. The initial RAM boot and final full replay verification are separate.

On the paired OnePlus 6T on 16 December 2026 each run kept one kernel and one desktop for all eight edits. The ordinary group took 13.355 s from the first edit through the last receipt (13.369 s through command return, 14.617 s including close). Its per-edit median was 1.640 s, range 1.540–1.871 s. With a real panel restart on each revision the totals were 18.055 s, 18.072 s and 19.312 s respectively. Its median was 2.235 s, range 2.161–2.378 s, including a median 607 ms for the hardware cycle. Both runs passed 27 page checks. A separate 300 s interactive desktop held one version for 100.975 s across lock, wake and the next build. The operator confirmed visible output and swiping. The idle test checked six pages with the standby clock and brightness 128. Earlier attempts failed on premature interactive exit and sparse clock sampling. Preserve those failures separately from accepted runs.

### Update a bound I²C read operation

Use a separate private directory and the same pinned Kbuild kit. For the touch controller set `TARGET=touch`. Build the [transport owner](transport_dev.py) once. Keep the standard panel modules. Add `--probe launch --live-session "$TARGET" --transport-owner "$OWNER"` to the offline paired build. Verify the image and use the one-use live procedure above.

```sh
python3.12 -B ports/fajita/transport_dev.py --target "$TARGET" --kit "$MODULES" --out "$OWNER"
# Edit and review a working copy of $OWNER/read.c. Submit once per revision.
python3.12 -B ports/fajita/live_update.py "$BUILD" --capture "$CAPTURE" --kit "$MODULES" \
    --owner "$OWNER" --target "$TARGET" --source "$WORK/read.c" --sha256 "$DIGEST"
```

Keep the synchronous signature, lifetime and bus locking intact. Only use trusted, reviewed code. After one to eight edits use the same explicit `--finish` and paired launch verification with `--live-session "$TARGET"`. The [owner](transport_owner.h) retains binding, writes and the module reference. Each handoff checks an actual read before and after a verified page, reads through the previous version again before switching and checks removal. Finish also checks the original operation. Any failure ends the run.

The [RMI transport](transport_touch.h) dispatches the real block read, including the original page mutex. The hardware check reads a fixed page descriptor through the registered transport. It does not consume touch events. Three distinct implementations passed in one paired launch on the 6T. This replay does not establish physical touch on those revisions.

For the speaker use `TARGET=speaker` with its own owner and session. Keep the original codec module and the whole hardware pack unchanged. Two early full codec rebuilds stalled before the live window. A separate pack receipt confirmed successful transfer on the second boot. The precise startup fault is unresolved. Do not use those builds.

After the seventh launch image PID 1 loads a [read-only status module](transport_amp.c). It locates the bound TFA9894 and uses its public regmap under the device lock. Each [check](transport_speaker.h) requires the chip revision read to succeed. Three different implementations passed together on the paired 6T, including the regular audio, firmware and PCM checks. This covers speaker status only. The codec, playback, DSP, gain and calibration paths stay unchanged. The checks do not establish audibility.

For the BQ27411 fuel gauge use `TARGET=gauge` in another dedicated session. The [bound transport](transport_gauge.h) dispatches only two-byte full charge capacity reads (register `0x0e`). This comes from the BQ27421 register table used by BQ27411. The original driver retains all writes, charge control, voltage, current, temperature, percentage and status readings. The supervisor still applies the same battery checks. Three consecutive revisions passed on the 6T. The edits added checks for short transfers, the register and the chip type. No short transfer was induced and the run does not verify charging behavior.

### Incremental builds

On the paired offline desktop add `--parallel-xz --build-cache "$CACHE"` to the normal build. Choose a separate, user-owned private directory outside Git. Give each build and capture a new output directory. Only use a trusted local cache. It contains compressed private inputs and compiled code. Omit both options for an uncached default build.

The build prints hit and miss counts. [The cache](build_cache.py) keys compiler outputs by tool binaries, arguments, preprocessed sources and linked files. It always rebuilds PID 1, the hardware service and extension loader. It reuses hardware compression only for identical raw bytes. The single XZ stream uses blocks up to 24 MiB, with separate uncached blocks for PID 1, the machine ID and any clock trial plan or live session key. The block boundaries can change image size and digest.

The original filesystem, package and ELF checks still run. The image must unpack to the exact new tree and the hardware payload must expand to its current bytes. A corrupt cache entry stops the build. Preserve it for inspection and choose a new cache directory. Check every new image and its original filesystem and shader, pin it independently and follow the same paired workflow. Profiles and receipts cannot be reused across builds.

### Local measurements on 15 December 2026

On the paired 6T, time from RAM boot acknowledgement to fastboot return was 76 s for Wallpaper, 72 s for Phone, 64 s for Keyboard, 61 s for Launch and 63 s for Lock. The full Settings and Motion replays each took 180 s. The shorter schedules cover fewer actions and have separate verdicts. Phone still took 72 s with the trace enabled. The two trial builds and restoration took 724, 703 and 709 ms respectively from the restart request through the clock query on the last trial run. The whole launch probe still took 61 s.

On the same build host, three alternating Phone builds per configuration gave median build times of 25.47 s with parallel XZ alone and 14.51 s with a warm cache. Including the separate original filesystem and shader checks, the medians were 30.73 and 19.79 s. Initial cache population took 27.35 s for the build alone. Changing from Phone to Settings rebuilt five of 23 cacheable compiler outputs and two of nine reusable XZ blocks. All builds used new output directories. These measurements exclude investigation time and human interaction.

On the same 6T the final kernel counter check switched from CPU to memory in 33.3 ms. The backlight checks switched from helper to packet in 24.3 ms and in reverse in 36.7 ms. Each time runs from the start of normal removal through the next live module, including digest verification. Each launch probe still took 61 s. One boot covers two different requests. Comparing both implementations at the same level takes both orders. With all seven modules, rebuilding the export table took 231.55 s in total and reusing it took 33.73 s, one build each. All seven outputs and the export table matched byte for byte.
