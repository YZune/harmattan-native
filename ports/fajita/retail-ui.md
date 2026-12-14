# N9 Settings and swipe lock on OnePlus 6T

[简体中文](retail-ui.zh-CN.md) · [Port guide](README.md) · [Hardware build](hardware.md) · [Notices](../../NOTICE)

Use this option with the paired, offline RAM build. See the [desktop guide](desktop.md) for the status menu, Contacts, Gallery, Music, User Guide and app replays. Home launches the original PR1.3 control panel. The original `sysuid` process runs Nokia's screen lock extension. Both use the retail ARM code, Blanco theme and translation catalogs. The 6T window manager supplies swipe gestures by default. With [`--mcompositor PREFIX`](mcompositor.md), the original Nokia Swipe extension receives the gestures. A local service connects apps to supported hardware.

## Using the phone

1. Wait for Home and the first lock. Swipe inward from an edge to unlock. With a short drag, watch Nokia Swipe return the lock to its original position.
2. Open **Settings**. Its brightness slider and **6T Controls** share the same five levels. The separate 6T menu retains session status, audio and volume controls.
3. Under **Device → Display**, choose a timeout of 15, 30, 60, 120 or 180 seconds. The default is one minute. The swipe lock appears over the current app when idle. Unlock to continue there.
4. The lock dims after 15 seconds. With the standby screen enabled, the original clock appears on a black background. Double-tap near the same point to show the full lock. The display settings control both options. A single tap on the clock stays on that screen. Swiping from the edge still unlocks it.
5. Choose **Wallpaper**, tap one of the 30 original images, then use **Done** in the editor. **Cancel** keeps the previous image. The next lock uses the saved choice.
6. Briefly press and release Power to lock or to show the full lock again. To end an interactive session early, hold Power for about two seconds and release it. A release after at least 1.5 seconds requests a return to fastboot.

Keep the USB cable attached through the paired return. All changes live in RAM. The lock guards against accidental input. Anyone can swipe it open. The standby view runs in software. The panel and touch controller stay powered. There is no hardware low-power mode, system suspend, PIN or fingerprint authentication.

## Scope

[The selection](retail_ui.py) includes the original display and brightness controls, battery, wallpaper, input preferences, regional formats, date and time, Calendar preferences, event feed, notification privacy, sound profiles and product information. Some controls are specific to Nokia services. Changing a preference cannot add missing hardware support.

- The original volume slider under **Sounds and vibrations** shares six steps with the status menu and 6T Controls. The [local service](main_volume.h) accepts up to three local client connections under the same user ID. Passing its temporary D-Bus server ID to Settings lets the original applet reuse the connection when reopened.
- Brightness writes use the existing bounded 6T controls. The battery applet reads charge and charging status from the fuel gauge. Battery wear and remaining time are unknown. The About page reads the 6T model from the device tree. It does not populate wireless or cellular identifiers.
- The session starts from a host UTC sample with the Shanghai time zone. The clock format is shared with the lock. The manual time path only permits a bounded session clock update when the RTC is absent. There is no network time service.
- The port provides no telephony, radio, account setup or device password service. No calibration, IMEI or stored user data is needed. The sound and notification pages do not establish that incoming calls, vibration or external services work.

[The screen service](screen-service.c) runs as UID 1000. It implements the display and touch-lock calls used by PR1.3, without starting the Nokia hardware daemon. The window manager accepts a lock only after a successful reply and a matching portrait `sysuid` surface. It keeps the lock out of Home's task list. The [Settings helper](dcp-compat.cpp) loads only in Settings. The [system UI](sysuid.py) loads its own PR1.3 extensions. The original executables and applet libraries remain byte-for-byte identical to the source filesystem.

Home reads the unmodified PR1.3 Settings entry, including its D-Bus service. Both desktop and service activation use the [original invoker and M booster](desktop.md#applauncherd). Settings keeps its shipped `-outprocess` argument. The original window manager owns focus and the transition. The original applet launcher can open a separate window. Tapping Settings again requests the root page. To return to the wallpaper editor, restore its task card.

## Building and checking

Follow the [base build](README.md) and [hardware steps](hardware.md) with Python 3.12 or later. Reuse SDK headers that pass the current input checks. If needed, extract them into a new directory with [sdk_headers.py](sdk_headers.py). Use the hardware guide's `fajita_hardware_build` function and new private output directories.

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

```sh
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --ui-check --panel-usb "$PANEL_USB_ID" \
    --session-seconds 150 --out "$D/ui-check"
python3.12 -B "$P/verify.py" "$D/ui-check" \
    --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

Keep Chinese enabled for the fixed coordinates. Add the boolean `ui_check` set to true to the new private profile. Use the new paths. For one replay, replace `--check-phone` with `--boot --ui-check-once`. The request is recorded before transfer. Use a fresh build for another run. Verify the capture with the same options as above and the matching paths.

The bridge sends fixed contacts through the gesture recognizer and follows the on-screen menus. A simulated short Power press takes the same socket path as the key handler. The lock and Home pans run through the live presentation loop and record the intervals between completed writes. For each of the 40 readbacks the verifier matches the foreground window and the last confirmed lock and standby states. It also checks process owners, loaded modules, the Power input device, the original page headings, selected values and wallpaper changes. Interactive sessions do not contain the replay or transmit screenshots. Host tests, native execution and active display reports cannot establish what a person saw or whether a physical finger or button worked.

The PR1.3 dialog stylesheet delays the title by 250 ms, then moves it for 400 ms. It delays the options by 200 ms and scales and fades them over 550 ms. The previous timeout check captured 800 ms after press, just 700 ms after release. On one boot its title was still a row too high.

In a separate eight-opening check, all eight samples at 800 or 810 ms passed the title comparison while the list was still changing. All 20 samples from 1,330 to 3,800 ms agreed byte for byte. The replay now captures both selection dialogs 1,500 ms after press. It retains the title check and requires the complete width of rows 249–621 in the timeout dialog to match the settled reference.

**Sounds and vibrations** can still be sliding into view after 2.8 seconds. In a later run a fixed four-second delay also missed the change. Both the image and the board service stayed at step 1. With the original compositor the [isolated Settings replay](sound_probe.h) now checks the active page for the slider at step 1. It requires the same position for at least 250 ms and waits at least four seconds before tapping once. It stops the replay if the target is still unavailable after six seconds. The report gives the start of the stable interval and the time of the tap relative to opening Sound. The readback still needs the original profile and slider at step 2, and the service must independently confirm 1 → 2 → 1. These waits apply only to the replay.

GStreamer writes its registry into a private RAM cache. It scans the pinned plugins in process with `GST_REGISTRY_FORK=no`. This avoids repeatedly launching the external scanner when the M booster opens the sound applet.

## On-device results

On 13 December 2026, a paired 6T completed the 150-second Chinese replay. The 40 readbacks covered three lock and unlock cycles, cancellation of a short swipe, brightness, volume, the 15-second timeout, 12-hour time, wallpaper preview and saving, and the standby clock. The editor resumed after a trip through Home. A double tap returned to the full lock, and a right-edge swipe resumed Settings. The phone replay exercised the left, right and bottom edges. A separate host X11 test covered all four edges.

The interactive build completed an unattended 1800-second session with no screenshots or contacts. The lock and standby transitions were acknowledged and the brightness dropped to 128. Both runs used the Adreno 630 for scaling without CPU fallback. Neither reported display underruns or timeouts. The A/B state was unchanged on return to fastboot. No one observed the physical display or operated the touchscreen or Power key during these checks.
