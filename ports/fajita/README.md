# Harmattan PR1.3 on OnePlus 6T

[简体中文](README.zh-CN.md) · [Input lock](inputs.json) · [Original media](../../docs/guest-media.json) · [Notices](../../NOTICE)

The [PR1.3 inventory](pr13-audit.md) compares the retail filesystem, startup jobs and application entry points across five builds. The [porting plan](../../docs/pr13-port-plan.md) describes how to restore missing actions and evaluate retail startup. The [phase 2 experiment](pr13-layer.md) covers the full read-only layer and media actions. In [phase 3](upstart.md), retail Upstart manages 29 long-running services and the startup player in dedicated offline RAM replays. Feedback adds three services. Retail `group-hal` starts `csd` and `sscd`. The SIM plugin, SSC and MCE supply offline state. A separate [online RAM session](upstart.md#physical-modem-and-retail-sim1-plugin) publishes 6T modem readings through retail SIM1, SSC and CSNet before Cell UI starts. It verifies one controlled loss of registration and recovery against the original status bar. The retail `group-mce` starts `ohmd` between MCE and sensord. The desktop group starts `fifo-to-initctl`, `timed`, `policy-cfd` and `qmkeyd` in their original positions. It also prestarts `devicelockd` and `celluid`. The FIFO reader relays the events that release both prestarts in the offline session. Two additional keyboard replays exercise policy recovery and reconnection of existing key clients across four individual service restarts and recovery of the input method and compositor.

[Retail network startup](upstart.md#from-device_lock_done-to-networks_started) lets Upstart start `bluetoothd` and `icd2` after device lock. The offline stack and the 6T controller have separate options. Installed images remain unchanged.

The default temporary boot targets the **OnePlus 6T (fajita)**. A 64-bit SDM845 Linux kernel boots from RAM. Its ARM compatibility support runs 32-bit ARM programs from the Nokia N9 firmware directly on the phone. The installed OS does not participate in the temporary boot. Building, booting and verification do not run QEMU.

The [hardware guide](hardware.md) covers separate 6T diagnostics, Adreno scaling and presentation, speaker output and the extra pairing fields. The [daily RAM desktop](hardware.md#daily-ram-wi-fi) defaults to the [PR1.3 WLAN connection path](services.md#original-wlan-station) on the paired 6T. With the pinned `rmnet.ko` in the hardware directory, the [combined profile](hardware.md#wi-fi-china-mobile-data-and-volte) also offers China Mobile data and incoming VoLTE calls. Launching it with `--wcn-daily-once` uses metered data for two HTTPS checks. Use `--offline` for a radio-free build. This desktop and the [separately pinned RAM stages](hardware.md#paired-739-radio-stages) cannot install a ROM. New [resident builds](hardware.md#resident-wi-fi) include WLAN by default with Wi-Fi off at startup. See [tested configurations](../../STATUS.md) before selecting a bundle. USB networking and microphone trials remain disabled. The separate [Wi-Fi HTTPS and browser checks](hardware.md#public-web-checks) need an additional opt-in. The guide keeps the radio bans, preflights, one-use receipts and historical records. Three sessions entered Qualcomm CrashDump Mode after modem startup, including the [passive scan trial](hardware.md#failed-passive-scan). See [resident packaging](resident.md) for offline checks.

The [resident desktop](resident.md) uses the current A boot chain. Open the power menu from the **Power** icon. Holding the physical key does not open this menu. The device-specific installer is separate from the RAM launcher. Testing this code in RAM leaves any earlier installation unchanged.

The [Mac companion](mac/README.md) adds separate USB data and touch interfaces only with `--companion`. Connect to the paired resident desktop or start a temporary RAM desktop to manage MyDocs, import media, mirror and control the screen and save screenshots.

## What to try

- Swipe sideways on Home to switch between applications, tasks and Events. Tap an icon to launch an app or a task to return to its window.
- The [offline desktop](desktop.md) uses the original five-second launcher timeout. On first use, Contacts and Calendar show their original setup screens.
- Swipe inward from the side or up from the bottom of an app to return to Home. Drag down from the top to request a close. Nokia Swipe handles distance, velocity and cancellation. Apps handle unsaved data.
- Try the original keyboard in Notes. Interactive builds enable [touch and notification feedback](services.md#haptic-feedback) by default. No test flag or one-use test profile is needed.
- The RAM desktop currently mutes the [startup melody](services.md#startup-audio) by default. Add `--startup-sound` when building to hear it. Media volume and resident builds are unchanged.
- Set a RAM session length of 120 to 1800 seconds. Settings, notes, calendar data and input history last only for that session.
- On Home, press Power briefly to lock and press again to wake. Double-tapping the standby clock also shows the full [lock screen](retail-ui.md). Swipe inward from the edge to unlock. The lock has no authentication. On the unlocked desktop, holding Power triggers PR1.3 shutdown after 1.5 seconds. A temporary boot shows the original sequence and returns to fastboot. Keep USB connected.
- A RAM boot takes one host UTC sample before transfer and uses the Shanghai time zone. Transfer and startup introduce a small delay. A ContextKit provider publishes live gauge readings. The original sysuid uses the PR1.3 DSME heartbeat service. Calls, camera, suspend and full background services remain outside this port. The [Sync replay](services.md#synchronization) checks the empty page. Data synchronization and alarm wakeup remain unverified.

The [PR1.3 compositor](mcompositor.md) and Nokia Swipe own these interactions in every desktop session.

## Architecture

Follow the [original services and board interfaces](services.md) in startup order, from device interfaces through the system bus and session services to retail clients. The guide lists remaining gaps and how to check them.

The [builder](build.py) checks the original media identities, uses debugfs to select binaries, shared objects, translations, fonts and themes read-only, and constructs an initramfs with a new PID 1. The kernel, device tree and modules come from the verified 7.3.9 bundle built from the locked source inputs, repository board sources and toolchain. Nokia ARM32 programs use the original glibc and Qt 4. AArch64 helpers use musl. The desktop and applications run as UID 1000. The root and home filesystems live in RAM. A [paired installation](resident.md#persistent-mydocs) can mount MyDocs separately.

PR1.3 Xorg runs locally at 854 × 480. The original window manager owns XComposite, focus and stacking. The [display bridge](bridge.c) observes window changes, maps touch coordinates, and rotates and scales the finished scene to 1080 × 1922 in the center of the 1080 × 2340 panel. The [two-slot queue](scanout.md) presents three rotating Vulkan buffers directly through KMS. An independent CPU reference checks the active pixels.

New builds use [bilinear scaling](hardware.md#compare-final-panel-filters) for the 1× desktop. Add `--nearest` to the desktop build command below to compare pixel edges.

## Physical display

The [7.3.9 builder](build_linux739.py) takes the Samsung AMS641RW driver from the patched kernel tree and checks its digest against the pin for the [Linux v6.19 source](https://github.com/torvalds/linux/blob/v6.19/drivers/gpu/drm/panel/panel-samsung-s6e3fc2x01.c). [The adaptation](ams641rw.py) keeps its reset, DSI command sequence, delays, supplies and display timing. It gives the module a distinct driver name, limits probe to the 6T, counts successful prepare and enable calls and restores the DSI link flags even if a brightness update fails. The temporary device tree selects only `samsung,s6e3fc2x01-ams641rw` for the internal panel. The [7.3.9 configuration](kernel739/fajita.config) disables the in-tree panel driver. The verifier reverses the panel binding change and checks the entire original DTB digest. The kernel binary is unchanged.

[Init](display.h) checks the bound driver, one successful prepare and enable, the display mode and active state. A setup failure ends the session early. This build skips the older framebuffer power cycle. After the first desktop frame, the [bridge](recovery.h) requests brightness 480 and 512 at least 350 ms and 1.9 s later and repaints both times. On the original desktop both volume keys belong to sysuid. On the temporary desktop, unlock before holding Power for 1.5 seconds to start the shutdown preview. The session then returns to fastboot.

The [previous driver](https://gitlab.com/sdm845-mainline/linux/-/blob/sdm845-6.16.7-r0/drivers/gpu/drm/panel/panel-samsung-s6e3fc2x01.c#L143-175) can inherit the bootloader state on first prepare. Even a successful off/on cycle and two manual refreshes left one test unit dark. Its [read-only DCS probe](panel-state/fajita_panel_state.c) reported active display mode and brightness changing between 480 and 512. The controller had no underrun or frame timeout. An earlier graphics-mode power cycle could also darken a working screen. These measurements and non-black framebuffer pixels cannot prove visible light.

On the test handset with the new driver, a person confirmed two launches from Finder. Both showed the desktop automatically, including a launch more than three minutes after returning to fastboot. Calculator remained visible and accepted digits after Volume Up in one session. This limited sample cannot rule out intermittent failures. If a timed RAM session stays dark, keep the handset connected until it returns to fastboot and preserve the report. The [resident desktop](resident.md) has no timed return. Holding Power while unlocked can turn the phone off. Recovery from an already black screen remains unconfirmed.

## Offline build

Develop new drivers on the [Linux 7.3.9 RAM desktop](linux739.md) for the paired 6T. New builds, normal startup and maintenance support only 7.3.9, with no fallback to another kernel. The offline bundle is selected in order from `--linux-739 DIR`, `HARMATTAN_LINUX_739` and `PACKAGES/linux-739`. The manifest records only the source category, and a missing or incomplete bundle stops the build early with an actionable error.

Historical 6.16.7 images and manifests, unmarked or explicitly marked, keep their original identity for read-only verification. The existing package lock remains unchanged. Legacy kernel-pairing options and the old clock, hot-kernel, hot-display, panel-development, live-session, driver, wireless and microphone trial modes are retired and cannot be used for new builds.

For [GLES driver work](gles.md), reuse the bundle with `--replay-739 CASE`, or pass `--linux-739 DIR` explicitly. Named replays only accept offline 7.3.9 RAM images. All bridge builds need Rust with the `aarch64-unknown-linux-musl` target library for [touch input](scanout.md#touch-input). Hardware builds also use the [Rust scanout queue](scanout.md). Builds with `--mcompositor` also need `armv7-unknown-linux-gnueabihf` for the two EGL/GLES adapters.

The ordinary 7.3.9 storage survey uses the paired original desktop with `--mcompositor PREFIX --storage-survey --boot-audit`, optionally with `--userdata-check`. The dedicated `--rescue-copy` build also requires `--storage-survey --boot-audit` and omits `--mcompositor`. `--install-plan` is a separate maintenance build.

Run commands from the repository root. Provide Python 3.12 or newer, upstream Clang and LLD 22.1.8 for both AArch32 and AArch64, llvm-readelf, ARM64 compiler-rt builtins, debugfs, zstd, cpio, bsdtar with 7-Zip support and a trusted liblzo2. Set `FAJITA_BUILTINS` to the verified archive from the [Mesa build](mcompositor.md#prepare-the-private-driver). Use `HARMATTAN_ARMEL_CLANG` and `HARMATTAN_DEBUGFS` to select tools. The build toolchain is independent of the installed phone OS.

Prepare the firmware and Qt SDK installer listed in [original media](../../docs/guest-inputs.md). Here the installer is only an archive. Set `LZO_LIBRARY` to the local LZO shared library and `APK_SOURCE` to a local package directory. With no options, `collect_packages.py` prints the filenames and SHA-256 digests of the current Alpine and postmarketOS inputs. It does not list the legacy kernel APK. It accepts a mirror hierarchy, flat original APK filenames or the cache names in the input lock. Use the locked Alpine and postmarketOS versions. Stop if an exact input is unavailable. Each output directory must be new.

For the tested configuration, set `PANEL_USB_ID` to a private, stable identifier for this handset, using `HT6` followed by ten uppercase hexadecimal digits. Keep it separate from the build ID. [Panel status](panel_report.h) in the desktop uses a single outbound USB serial report for startup, power, display driver state, filtered kernel messages and touch counts. The default panel build accepts real input and excludes automated replay, screenshots and Notes extraction.

Build the [7.3.9 bundle](linux739.md#reproduce-offline) using GNU Make 4.4.1 (`GNUMAKE`) and the upstream LLVM 22.1.8 `bin` directory (`LLVM_BIN`). Put the SDM845 archive and two patches in `LINUX_INPUTS`. On macOS add the pinned musl source archive for its ELF header. The kernel build needs no guest media, Alpine packages or Mesa.

The builder checks the sources in [inputs.json](inputs.json) and the configuration and output digests in [llvm739.py](llvm739.py), including both DTBs, `kernel.tar` and 54 modules. It never updates the lock. Allow several GiB per build. Compare two fresh `bundle` trees with `diff -r` to check reproducibility.

```sh
umask 077
mkdir -p extracted
P=ports/fajita
D="$(mktemp -d "$PWD/extracted/fajita.XXXXXX")"

# Kernel build. It uses LINUX_INPUTS, repository sources and the toolchain.
python3.12 -B "$P/build_linux739.py" --inputs "$LINUX_INPUTS" \
  --make "$GNUMAKE" --llvm "$LLVM_BIN" --out "$D/k739"
export HARMATTAN_LINUX_739="$D/k739/bundle"

# Later desktop inputs. The kernel build does not use them.
python3.12 -B "$P/collect_packages.py"
python3.12 -B "$P/collect_packages.py" --source "$APK_SOURCE" --out "$D/packages"
python3.12 -B "$P/rootfs.py" --lzo-library "$LZO_LIBRARY" --out "$D/retail" \
  --firmware downloads/guest-media/DFL61_HARMATTAN_40.2012.21-3_PR_LEGACY_001-OEM1-958_ARM.bin
python3.12 -B "$P/sdk_headers.py" --out "$D/headers" \
  --sdk-exe downloads/guest-media/Qt_SDK_Win_offline_v1_1_2_en.exe
```

The `export` above applies only to this example's current shell and subsequent steps in that shell. Later offline examples that call `fajita_hardware_build` without `--linux-739` reuse it. With an existing bundle, set `HARMATTAN_LINUX_739` directly, pass `--linux-739 DIR`, or use the `PACKAGES/linux-739` convention.

Prepare the [hardware cache](hardware.md#build-and-verify) and [locked Mesa and display driver inputs](mcompositor.md). Set `DUMMY_INPUTS` to the display source and header directory. All desktop builds use these inputs.

```sh
fajita_hardware_build --offline --linux-739 "$D/k739/bundle" \
    --mcompositor "$D/mesa/install/usr" --out "$D/interactive" \
    --panel-usb "$PANEL_USB_ID" --session-seconds 1800
python3.12 -B "$P/verify.py" "$D/interactive" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

Debug and resident desktops include [Nokia Terminal](services.md#nokia-terminal) by default. Scroll to the bottom of Applications and tap Terminal in row six, column three. For the isolated check, use a fresh output directory and replace `--session-seconds 1800` above with `--replay-739 terminal`.

Both debug and resident desktops include [Angry Birds Free with Magic](services.md#angry-birds-free-with-magic) from the locked PR1.3 filesystem. To check just the game, use a fresh output directory, replace `--session-seconds 1800` with `--replay-739 angrybirds`, and use the matching private profile for the paired replay.

Checks cover ELF dependencies, kernel modules, device tree, boot header, decompressed archive, original files and mode isolation. The builder extracts by inode. The verifier's `--rootfs` option reads every selected source again by pathname and compares the contents. Rebuild in a fresh directory with the same tools and `--run-id` to compare the base image and manifest. Only a one-use transport copy gets the UTC sample. The host creates an independent copy-on-write file where available (APFS or Linux FICLONE) and updates just the 512-byte command line. Otherwise it copies in blocks. It checks the full base digest and compares every transfer byte before writing the USB request. A standalone RAM trial uses an unmodified private copy. Neither path writes through a hard link. Keep firmware, SDK files, fonts, generated images, serials, private data and device reports out of public trees.

For daily Wi-Fi, use the [dedicated bundle, profile and boot command](hardware.md#daily-ram-wi-fi). The following example uses the offline image above.

## Physical device precautions

If a crash leaves USB in 900E mode, preserve the evidence and follow the [remote 900E recovery](hardware.md#recover-a-paired-6t-from-qualcomm-900e) procedure.

Before a command-line RAM test from the [installed desktop](resident.md#development-after-installation), quit the Mac companion and confirm **Power → Enter fastboot** on the phone. Keep USB connected. For automatic replays, leave the phone still, face up in a lit area with the sensors unobstructed. Use a private profile matching the accepted A/B state. Keep earlier profiles with their captures.

Use only a previously unlocked, independently identified test handset with sufficient charge and a recovery plan. The product field `sdm845` alone cannot identify a 6T. Temporary boots can hang or affect boot metadata. During development a larger experimental image produced no report. A subsequent boot failed and the current slot appeared unbootable after re-entering the bootloader. The cause is undetermined. The current builder limits image size and uses XZ with ARM filtering and CRC32 for Chinese builds. Check both slots before and after each run. Stop and investigate changed flags without retrying in a loop.

The [paired launcher](paired_boot.py) defaults to a local check. Independently verify the hardware and image in a trusted environment and supply a private JSON profile. Fields are `model` (`oneplus,fajita`), `serial_sha256` (fastboot serial without a trailing newline), `image_sha256` (base image before stamping) and `ab`. Under `ab`, record `current-slot` and both slots' `slot-unbootable`, `slot-successful` and `slot-retry-count` with the respective slot suffixes. Keep the values as strings. See the [A/B state definitions](https://source.android.com/docs/core/architecture/bootloader/updating).

Add the same `panel_usb_id` and the [hardware pairing fields](hardware.md) to the private profile. The receiver uses macOS IOKit. Use a fresh directory per session. This checks the phone without booting.

```sh
python3.12 -B "$P/paired_boot.py" "$D/interactive" --profile "$PRIVATE_PROFILE" \
  --fastboot "$FASTBOOT" --panel-status "$D/status" --check-phone
```

For a temporary boot, replace `--check-phone` with `--boot`. For an offline interactive session, go straight to `--boot`. It runs the same device checks before transfer. The launcher checks the battery flag and an experimental range of 3750 to 4500 mV, observes USB disconnection, waits for the same handset and verifies the slot flags. Voltage alone cannot establish charge percentage. The launcher has no flash, wipe, slot selection or repair operations. macOS can request accessory approval for the status interface or fastboot. See [Apple's guidance](https://support.apple.com/en-us/102282).

For [named replays](gles.md#run-and-verify-one-paired-replay), `--replay-739` checks the phone before consuming the one-use request and again before transfer. For other one-use runs such as [Power](gles.md#separate-power-rehearsal) and [rescue copies](resident.md#evidence-before-installation), run `--check-phone` separately first. Once recorded, the request stays spent even if transfer or return checks fail.

The receiver matches the image ID and session UTC. Its private `request.json` records the planned transfer before USB submission. After the interactive session returns, verify the full capture, review any kernel errors and confirm the physical display separately.

```sh
python3.12 -B "$P/verify.py" "$D/interactive" --rootfs "$D/retail/retail-rootfs.ext4" \
  --check-shader --capture "$D/status" --require-hardware
```

## Validation

For [touch input](scanout.md#touch-input), run `python3.12 -B ports/fajita/check_gles.py --touch`. For the [display queue](scanout.md), use `python3.12 -B ports/fajita/check_gles.py --scanout`. For the ARM32 [EGL](gles.md#arm32-egl-ownership) and [GLES](gles.md#arm32-gles-buffers-and-draws) adapters, run `python3.12 -B ports/fajita/check_gles.py --egl`. While editing the GLES worker, run `python3.12 -B ports/fajita/check_gles.py` for a [short offline check](gles.md#edit-and-check). Then follow the applicable validation level below.

Run `python3.12 -B ports/fajita/check_gles.py --plan-739` to list the [7.3.9 RAM cases](gles.md#grouped-739-diagnostics) without accessing the phone. Append `quick` for AppGL and Motion or `graphics` to include Raster and Retina. The full checklist covers 25 diagnostic topics in 15 boots and seven complete replays, including four consecutive Desktop runs. L4 also requires a separate [Power rehearsal](gles.md#separate-power-rehearsal).

```sh
python3.12 -B ports/fajita/check_gles.py --extended --index
python3.12 -B ports/fajita/tests/run_windows.py --sanitizers --linux-739 \
  --keyboard-stress --lock-stress --handoff-stress
```

The first command runs the extended 7.3.9 host tests and checks the staged tree. For the whole port’s host suite, run `python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_*.py' -v`.

The second command also requires Xvfb, pkg-config and development files for X11, Xtst, Xcomposite, XDamage, Xfixes, Xext, XCB and X11-XCB (`libx11-xcb-dev` on Ubuntu). It uses synthetic windows on a private local display without phone access.

The 7.3.9 display test also checks input window destruction, queued compositor notifications, the deadline for a new keyboard frame and [damage notifications for individual Settings pixmaps](tests/pixmap_x11.cpp).

Use the [isolated UI checks](retail-ui.md) and [motion replay](mcompositor.md) with a separate private profile and one-use consent. They exercise the same original desktop. Ordinary sessions have no automated input, screenshots or Notes database extraction.

On the phone, replay contacts use the same [coordinate mapping](../../adapters/input/touch.rs) as the panel. A [Linux input device](panel_input.h) delivers them to the Nokia mtev driver in the original X server. This exercises the actual CPU, processes and framebuffer. Physical fingers, perceived display quality and touch latency require separate measurements.


### Validation levels and evidence reuse

Choose the smallest level whose scope covers the change; no level relaxes an
existing acceptance bound. Record the level, the affected scope, the checks
rerun and the evidence reused in every change description.

| Level | Applies to | Required checks |
| --- | --- | --- |
| L0 | Documentation, history notes or comment-only changes with no behaviour change | Documentation consistency, the Git diff and the repository source check. No device boot. |
| L1 | Host verifier and test code (Python acceptance logic, report parsing, pixel verification, negative tests) with no runtime code, image content or capture-logic change | The relevant unit tests and the complete negative tests; revalidate every related existing real capture with the latest checker; the targeted device acceptance for the affected scenario. Scenarios that require consecutive rounds keep that requirement. Do not rerun unrelated app, graphics or hardware device regressions. |
| L2 | One original app port or local adaptation | Complete device acceptance for the added or changed app; launcher, launch, exit, re-entry, task switching, window ownership and lifecycle checks; directly related original services, databases and companion apps; affected Home, Search, app-list or other page regressions; existing related targeted negative tests. If the change is truly confined to that app, do not rerun unrelated apps. |
| L3 | Shared system services and the common compatibility layer: accounts, Tracker, Contacts, Telepathy, media services, databases, shared runtime libraries, common startup mechanisms and similar | Targeted device acceptance for the changed component; every directly and indirectly affected consumer app; cross-app data flow, service ownership, lifecycle and failure-recovery checks; necessary Desktop or system interaction. Escalate to L4 when the affected scope cannot be bounded reliably. |
| L4 | System infrastructure and major changes: shared EGL/GLES, mcompositor, Nokia Swipe, display or input drivers, system start-up, the global render path, system-level scheduling and similar | The existing full device regression matrix; every affected app and hardware-specific check; the Motion, Desktop, Apps and Power system checks; public-binary identity comparison and the corresponding complete image checks. |

After each batch of app ports, at a stage milestone, before a resident
installation and before formal delivery, also run the full regression. An
already-passed full-regression result stays retained as evidence for its
own builds.

Preserve builds and captures by default. If the user explicitly requests cleanup, inventory the affected builds and explain any loss of verification or recovery coverage first. Protect the installed system and companion, their survey, backup and recovery materials, and the last complete regression set. Keep manifests, receipts, captures and failure reports. A record without the matching image and payload can support analysis but cannot establish full image verification or recovery.

For new debugging sessions, put disposable test disks, extra offline copies and short-lived build caches in [managed temporary storage](../../docs/development.md#clean-up-after-debugging). Keep the paired build directory and every device capture outside it. Use the [replay supervisor and image store](gles.md#manage-replay-storage) for new batches. Keep the store with the run directories. Automatic cleanup covers registered temporary work and verified objects in the bounded build cache.

Reuse device evidence only within its verified scope.

1. Keep every formally accepted device result and never overwrite the original capture.
2. When the relevant runtime binaries, input resources, configuration, capture logic and test scenario are unchanged, the latest checker may revalidate an existing device capture.
3. Before reuse, compare build identity, file hashes, run parameters and capture integrity; a build number alone is not enough.
4. When runtime behaviour, capture logic or a related binary changed, rerun the affected device acceptance.
5. An existing capture cannot substitute for the device verification required by a new feature, changed behaviour or new runtime path.
6. Complete the required device checks before committing a functional change. If the user explicitly asks for an interim commit after targeted passes, record the revision, checks run and outstanding regression scope. Full acceptance remains pending until the frozen candidate passes all required checks.
7. Keep every failure record. Investigate repeated anomalies to their root cause and never retain only successful samples.
8. Prefer offline replays and focused diagnostics for debugging. Formal acceptance still follows the same rules.
9. State the validation level, affected scope, checks rerun and evidence reused every time so the coverage stays traceable.

**Historical L1 example.** The 203 ms keyboard-composite fix changed only
[desktop_replay.py](desktop_replay.py) and its host tests. The plan was to
reproduce the counterexample, fix the checker and add the positive and
negative tests, revalidate `v420`, `v435`, `v452`–`v455` and `v520`–`v523`
with the latest checker, then run four consecutive complete Desktop device
replays with 40 images, 45 readbacks and all eight fixed keyboard samples.
The earlier AppGL, Drive, Maps, Video, Office, Mail, Search, Motion and
Power results could be retained without rerunning all 33 groups used at the time.
If the investigation finds that runtime code or capture logic must change,
the level rises according to the actual affected scope.
