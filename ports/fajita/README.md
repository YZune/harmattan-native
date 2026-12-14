# Harmattan PR1.3 on OnePlus 6T

[简体中文](README.zh-CN.md) · [Input lock](inputs.json) · [Original media](../../docs/guest-media.json) · [Notices](../../NOTICE)

The default temporary boot targets the **OnePlus 6T (fajita)**. A 64-bit SDM845 Linux kernel boots from RAM. Its ARM compatibility support runs 32-bit ARM programs from the Nokia N9 firmware directly on the phone. The installed OS stays offline. Building, booting and verification do not run QEMU.

The [hardware guide](hardware.md) covers the 6T Settings app, asynchronous Adreno scaling and composition, speaker output and the extra pairing fields. **Normal Wi-Fi and older scan images remain blocked.** The [manual driver check](hardware.md#manual-wlan-driver-check) keeps the interface down. A separate [single passive scan](hardware.md#single-passive-scan) needs a successful driver check, a new preflight and confirmation on the phone. A [manual hotspot check](hardware.md#manual-hotspot-connection) accepts a verified scan or a completed check of the same client. Each test that can power up the modem needs a fresh preflight. Three sessions entered Qualcomm CrashDump Mode after modem startup, including the [passive scan trial](hardware.md#failed-passive-scan). The separate USB Ethernet experiment has only been checked on the host. See [standalone ROM designs](rom.md) for the self-contained build and limits of the two-file RAM rehearsal. The commands below describe the base build.

The separate [resident desktop](resident.md) uses the current A boot chain and has a Power app. On this version, release Power after about two seconds to open the menu, or after 4–5 seconds to leave for fastboot. These timings differ from the temporary builds below. The device-specific installer is separate from the RAM launcher.

## What to try

- Swipe between the Home launcher, running tasks and Events. Tap an icon to launch or a task card to resume. The base build includes Calculator, Notes, Clock and Calendar. Choose offline use the first time you open Calendar.
- The offline [desktop build](desktop.md) adds Contacts, Gallery, Music and User Guide. Calendar opens directly in month view. The clock menu shows volume, brightness, battery status and time left in the session. Its Home theme releases a tapped icon after 600 ms. Other builds keep the original five-second timeout.
- In an app, swipe in from either side or up from the bottom to return to Home. Travel at least one third of the content width or height. A vertical drag can start in the black margin. When the keyboard is visible, swipe quickly from **the keyboard edge** to switch between English and Simplified Chinese Pinyin. Start above it to return to Home. Drag down from the top beyond one third of the content height to request a close. The application handles unsaved changes.
- The interactive session accepts one contact. The base configuration lasts about two minutes and the hardware build accepts 120–1800 seconds. By default, once the UI appears, briefly press and release Power to request an early exit. The system attempts to return to fastboot. Notes, calendar entries, settings and input history live in RAM for this run only.
- In the optional [Settings and lock screen](retail-ui.md) interactive build, a short Power press locks the screen or brightens the lock. Swipe inward from any edge. To return to fastboot early, hold Power for about two seconds and release it. The swipe lock guards against accidental input and offers no authentication.
- The system takes one host UTC sample before transfer and uses the Shanghai time zone. Transfer and startup introduce a small delay. A ContextKit provider publishes live gauge readings. The original sysuid uses a local wakeup timer service. Calls, camera, persistent storage, suspend and full background services remain outside this port. Alarm wakeup, sync and other applications are unverified.

For Nokia's window management, gestures and transitions, choose the [original mcompositor](mcompositor.md) on the paired offline desktop. Its Swipe extension controls gesture thresholds and timing. This build also supports an isolated motion replay.

## Architecture

The [builder](build.py) checks the original media identities, uses debugfs to select binaries, shared objects, translations, fonts and themes read-only, and constructs an initramfs with a new PID 1. The kernel, device tree and modules come from the locked postmarketOS package. Nokia ARM32 programs use the original glibc and Qt 4. AArch64 helpers use musl. The desktop and applications run as UID 1000. Both the root and the user directory are RAM-backed. Init does not mount phone storage partitions.

Xvfb runs on the phone as a local X11 display. The [display bridge](bridge.c) scales a 480 × 854 surface to 1080 × 1922, centers it on the 1080 × 2340 display and checks the framebuffer line by line on full readback. [Hardware sessions](hardware.md) update changed rows between checks. By default the bridge's window manager implements XComposite, XShape, ICCCM and a subset of EWMH for task cards and keyboard clipping. Qt 4 applications use the raster paint engine. Hardware builds with this manager offload eligible window translations, volume drawing and scaling to Adreno, with two independent display buffers. The N9 desktop also [filters task previews on the GPU and caches the results](desktop.md#home-rendering). The touchscreen feeds Linux type B slots, with an extra [Qt 4 single-contact adapter](touch-context.cpp) for Home. The launcher accepts only selected original desktop and D-Bus invocations.

## Physical display

The tested interactive build uses the [Samsung AMS641RW driver from Linux v6.19](https://github.com/torvalds/linux/blob/v6.19/drivers/gpu/drm/panel/panel-samsung-s6e3fc2x01.c). [The adaptation](ams641rw.py) keeps its reset, DSI command sequence, delays, supplies and display timing. It gives the module a distinct driver name, limits probe to the 6T, counts successful prepare and enable calls and restores the DSI link flags even if a brightness update fails. The temporary device tree selects only `samsung,s6e3fc2x01-ams641rw` for the internal panel. Including the generic fallback would allow the older built-in driver to bind first. The verifier reverses this one property change and checks the entire original DTB digest. The kernel binary is unchanged.

[Init](display.h) checks the bound driver, one successful prepare and enable, the display mode and active state. A setup failure ends the session early. This build skips the older framebuffer power cycle. After the first desktop frame, the [bridge](recovery.h) requests brightness 480 and 512 at least 350 ms and 1.9 s later and repaints both times. A short **Volume Up** press and release requests a new commit at the same scanout origin and two repaints at least 450 ms apart. The key never blanks the display. Use it only after the UI starts, with no finger on the touchscreen. Allow five seconds between requests, up to three per session. In the [Settings and lock screen](retail-ui.md) interactive build, hold Power for about two seconds and release to exit. A short press requests an early exit in the base build.

The [previous driver](https://gitlab.com/sdm845-mainline/linux/-/blob/sdm845-6.16.7-r0/drivers/gpu/drm/panel/panel-samsung-s6e3fc2x01.c#L143-175) can inherit the bootloader state on first prepare. Even a successful off/on cycle and two manual refreshes left one test unit dark. Its [read-only DCS probe](panel-state/fajita_panel_state.c) reported active display mode and brightness changing between 480 and 512. The controller had no underrun or frame timeout. An earlier graphics-mode power cycle could also darken a working screen. These measurements and non-black framebuffer pixels cannot prove visible light.

On the test handset with the new driver, a person confirmed two launches from Finder. Both showed the desktop automatically, including a launch more than three minutes after returning to fastboot. Calculator remained visible and accepted digits after Volume Up in one session. This limited sample cannot rule out intermittent failures. If the screen stays black for about 25 seconds, try one short press and wait three seconds. If a timed RAM session stays dark, keep the handset connected until it returns to fastboot and preserve the report. On the [resident desktop](resident.md) use the separate 4–5 second Power shortcut. Recovery from an already black screen remains unconfirmed.

## Offline build

Run commands from the repository root. Provide Python 3.12 or newer, Clang and lld for both AArch32 and AArch64, llvm-readelf, ARM64 compiler-rt builtins, debugfs, zstd, cpio, bsdtar with 7-Zip support and a trusted liblzo2. Use `HARMATTAN_ARMEL_CLANG`, `FAJITA_BUILTINS` and `HARMATTAN_DEBUGFS` to select tools as needed. The build toolchain is independent of the installed phone OS.

Prepare the firmware and Qt SDK installer listed in [original media](../../docs/guest-inputs.md). Here the installer is only an archive. Set `LZO_LIBRARY` to the local LZO shared library and `APK_SOURCE` to a local package directory. With no options, `collect_packages.py` prints the filenames and SHA-256 digests. It accepts a mirror hierarchy, flat original APK filenames or the cache names in the input lock. Use the locked Alpine and postmarketOS versions. Stop if an exact input is unavailable. Each output directory must be new.

For the tested configuration, set `PANEL_USB_ID` to a private, stable identifier for this handset, using `HT6` followed by ten uppercase hexadecimal digits. Keep it separate from the build ID. [Panel status](panel_report.h) in the base build uses a single outbound USB serial report for startup, power, display driver state, filtered kernel messages and touch counts. The panel build accepts real input and excludes automated replay, screenshots and Notes extraction.

For the AMS641RW build, set `SDM_SOURCE` and `PANEL_SOURCE` to local copies of the SDM845 archive and the v6.19 panel source file identified by [inputs.json](inputs.json). Set `GNUMAKE` to GNU Make 4.4.1 and `NATIVE_SDK` to the SDK directory with `llvm/bin` and `sysroot`. [build_panel.py](build_panel.py) targets macOS arm64 with Apple Clang 21.0.0 and the OpenHarmony native LLVM 15.0.4 toolchain. It reads IKCONFIG from the locked kernel, builds the built-in export table with SDK Clang and prepares the external modules with Apple Clang. Only the two byte-verified modules enter the RAM image. Kbuild needs several GiB of local scratch space. A different toolchain may produce a different digest.

```sh
umask 077
mkdir -p extracted
P=ports/fajita
D="$(mktemp -d "$PWD/extracted/fajita.XXXXXX")"
python3 -B "$P/collect_packages.py"
python3 -B "$P/collect_packages.py" --source "$APK_SOURCE" --out "$D/packages"
python3 -B "$P/rootfs.py" --lzo-library "$LZO_LIBRARY" --out "$D/retail" \
  --firmware downloads/guest-media/DFL61_HARMATTAN_40.2012.21-3_PR_LEGACY_001-OEM1-958_ARM.bin
python3 -B "$P/sdk_headers.py" --out "$D/headers" \
  --sdk-exe downloads/guest-media/Qt_SDK_Win_offline_v1_1_2_en.exe
python3 -B "$P/build_panel.py" --kernel-apk "$D/packages/kernel.apk" \
  --source "$SDM_SOURCE" --driver "$PANEL_SOURCE" --make "$GNUMAKE" \
  --native "$NATIVE_SDK" --out "$D/panel"
python3 -B "$P/build.py" --rootfs "$D/retail/retail-rootfs.ext4" \
  --ams641rw "$D/panel/fajita_ams641rw.ko" --panel-state "$D/panel/fajita_panel_state.ko" \
  --packages "$D/packages" --out "$D/interactive" --panel-usb "$PANEL_USB_ID" --keyboard --system-ui \
  --power-context "$D/headers" --touch-context "$D/headers" --organiser --chinese
python3 -B "$P/verify.py" "$D/interactive" --rootfs "$D/retail/retail-rootfs.ext4"
```

Checks cover ELF dependencies, kernel modules, device tree, boot header, decompressed archive, original files and mode isolation. The builder extracts by inode. The verifier's `--rootfs` option reads every selected source again by pathname and compares the contents. Rebuild in a fresh directory with the same tools and `--run-id` to compare the base image and manifest. Only a one-use transport copy gets the UTC sample. Keep firmware, SDK files, fonts, generated images, serials, private data and device reports out of public trees.

## Physical device precautions

On the [installed A desktop](resident.md#development-after-installation), enter fastboot through Power. Use a private profile matching the **accepted** A state for subsequent RAM tests. Keep the original profiles with their captures.

Use only a previously unlocked, independently identified test handset with sufficient charge and a recovery plan. The product field `sdm845` alone cannot identify a 6T. Temporary boots can hang or affect boot metadata. During development a larger experimental image produced no report. A subsequent boot failed and the current slot appeared unbootable after re-entering the bootloader. The cause is undetermined. The current builder limits image size and uses XZ with ARM filtering and CRC32 for Chinese builds. Check both slots before and after each run. Stop and investigate changed flags without retrying in a loop.

The [paired launcher](paired_boot.py) defaults to a local check. Independently verify the hardware and image in a trusted environment and supply a private JSON profile. Fields are `model` (`oneplus,fajita`), `serial_sha256` (fastboot serial without a trailing newline), `image_sha256` (base image before stamping) and `ab`. Under `ab`, record `current-slot` and both slots' `slot-unbootable`, `slot-successful` and `slot-retry-count` with the respective slot suffixes. Keep the values as strings. See the [A/B state definitions](https://source.android.com/docs/core/architecture/bootloader/updating).

For the panel build, add the same `panel_usb_id` to the private profile. The receiver uses macOS IOKit and requires a new output directory for each session. The following command only checks the device.

```sh
python3 -B "$P/paired_boot.py" "$D/interactive" --profile "$PRIVATE_PROFILE" \
  --fastboot "$FASTBOOT" --panel-status "$D/status" --check-phone
```

For a temporary boot, replace `--check-phone` with `--boot`. For an offline interactive session, go straight to `--boot`. It runs the same device checks before transfer. The launcher checks the battery flag and an experimental range of 3750 to 4500 mV, observes USB disconnection, waits for the same handset and verifies the slot flags. Voltage alone cannot establish charge percentage. The launcher has no flash, wipe, slot selection or repair operations. macOS can request accessory approval for the status interface or fastboot. See [Apple's guidance](https://support.apple.com/en-us/102282).

For [hardware tests](hardware.md) with one-use receipts, run `--check-phone` first to catch a missing phone or a state mismatch. `--boot` consumes the receipts before checking the phone for transfer, even if that check fails. Keep the required preflight and any on-device confirmation for the selected mode.

The paired receiver checks the image ID and the session UTC. The private `request.json` records the planned transfer before USB submission. After a full run, use `python3 -B "$P/verify.py" "$D/interactive" --capture "$D/status"` to check the bound driver, initialization counters, DCS replies, encoder progress, forced repaints, manual refreshes and input counters. Review any reported kernel errors. This leaves physical inspection as a separate check. To build without reporting, omit the module build and all four options `--ams641rw`, `--panel-state`, `--panel-usb` and `--panel-status`. That path retains the older display driver. Use a new image digest for each distinct base image.

## Validation

```sh
python3 -B -m unittest discover -s ports/fajita/tests -p 'test_*.py' -v
python3 -B ports/fajita/tests/run_windows.py --sanitizers
```

The second command also requires Xvfb, pkg-config and development files for X11, Xtst, Xcomposite, XDamage and Xext. It uses synthetic windows on a private local display without phone access.

For automated diagnostics, use a fresh directory, omit the panel modules and both `--ams641rw` and `--panel-state`, then replace `--panel-usb` with `--diagnostic-usb` using the same USB identifier. Add `--shell-views` and `--app-cycle`. Diagnostics type test text and send images and logs over a dedicated serial interface. Use only an isolated session without personal data. On macOS, `receiver.py BUILD --out CAPTURE` only receives data. Run `verify.py BUILD --capture CAPTURE` to check the run ID, original processes and UIDs, images, input routing and Notes database. The interactive launcher rejects diagnostics.

The phone replay goes through contact slot handling and XTEST to the original apps. It exercises the actual CPU, processes and framebuffer. Physical fingers, perceived display quality, latency and frame rate require separate measurements.
