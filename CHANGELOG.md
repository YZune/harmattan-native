# Harmattan Native development history

[简体中文](CHANGELOG.zh-CN.md) · [Current support](STATUS.md) · [Roadmap](ROADMAP.md)

**Developer preview.** These are selected source revisions. Use the [test record](STATUS.md#reading-the-evidence) to check which configuration was tested.

## 2027-01-01

- The Ace 3 now reports Android 17 build `PJE110_17.0.1.200(CN01)` in slot B. Classic Fastboot had stopped enumerating and fastbootd rejected `fastboot boot`; flashing the official Android 16 `abl` and `engineering_cdt` to slot B restored classic Fastboot. The offline [stock and bootloader checks](ports/astonc/ram_report.py) accept the surveyed Android 16 and 17 states with their paired slot, DTBO index and slot flags. Fresh minimal, PR1.3 Xorg/QtGui refresh and softpipe desktop edge-replay RAM images then passed and returned to Fastboot; the Adreno 740 and physical multitouch checks remain pending.
- The Ace 3 guide now documents Linux host capture, including the scoped ACM udev rule (with the ModemManager port-ignore tag) and same-port checks. The Linux 7.3.9 guide and FAQ explain how to rebuild the kernel archive from pinned commit `3910829c` if the GitLab tag moves and how to supply the pinned LLVM compatibility libraries on newer Linux distributions.
- Added the tested [Linux host session tool](ports/astonc/linux_session.py) for the Ace 3. It verifies the image before USB access, requires one authorized device, supports both Fastboot and Android return targets, sends the desktop supplement once on the exact request, resynchronizes after a clipped serial line, verifies the saved records and includes synthetic tests. New minimal-probe sessions on the Android 17 slot-B phone reproduced the verified report and returned to Android. It re-reads A/B fields, matches the Android and Fastboot slots, checks the returned USB path, targets the confirmed serial for the Android reboot and Fastboot commands, binds serial retries to the verified accessory, waits for incomplete return-time ADB identities without treating known conflicts as transient, checks known ADB identities even while a device is not ready, rejects nonzero Fastboot getvar results and device listings, confirms classic Fastboot with `is-userspace=no`, and limits failure recovery to the confirmed original device. It fixes the resolved image directory at session start, rechecks the boot image digest, requires `adb` and `fastboot` before changing device state, holds an exclusive session lock before device changes, and atomically records each image tag in a private cross-session registry rooted at the repository, rejecting registry symlinks without changing their target and probing registry write access before device access, so concurrent sessions, another observation directory or another working directory cannot interfere or reuse the image and read-only mounts fail early. The serial capture timeout is separate from the normal return wait, which lasts at least 110 seconds from the end of the boot attempt. The normal return reboot and recovery share one attempt state, so a timeout, interruption or nonzero result never causes a second reboot and an unknown result only waits for and records the observed device state. SIGHUP and SIGTERM run the bounded recovery after device state changes and exit with 128 plus the signal number; before that transition they send no device command. A first interruption after device state has changed runs the bounded recovery; one during recovery is deferred without repeating a reboot request, does not end the Android confirmation window, and records the observed outcome before propagating with the original failure attached. Recovery begun before the first classic Fastboot observation waits for a still-ready Android to leave or for the bootloader transition deadline, treats failed Android queries or incomplete identities as unknown rather than offline, and reuses a direct Android return confirmation deadline; serial resynchronization is limited to the lines before the first complete report. The recovery notice uses an unbuffered write so a failed terminal write or interpreter-exit flush does not mask the original error or signal exit code. Its final message uses the session-verified manifest. The offline verifier checks `previous-bootloader.json` for bootloader-entry runs whichever target they return to.
- The Ace 3 host session control now uses one explicit state machine for normal execution, failure recovery and cancellation. Stage, command attempts and deadlines live in a shared session object; Android and Fastboot queries return distinct `unknown`, `conflict`, `reconnecting`, `identifying`, `offline`, `booting`, `ready`, `absent`, `pending` and `wrong` observations, and only a confirmed empty ADB listing or confirmed classic Fastboot proves the old Android left. Recovery reuses recorded deadlines, establishes one bounded Android confirmation window for a confirmed booting original, never repeats the bootloader or RAM boot request or a recorded return reboot, and records the failed stage, original error or signal, capture state, final device observations and command attempts in `failure.json` alongside `recovery.json`.
- Each Ace 3 host session stage now records one absolute deadline at entry, and normal waits, cancellation and recovery compute remaining time from the same value. The ADB bootloader-switch command duration counts against the transition budget; the returned-Fastboot stage records `max(entry + BOOTLOADER_TIMEOUT, boot end + RAM_RETURN_TIMEOUT)`. `wait_classic_fastboot` uses the same Fastboot observations as recovery, including a `pending` USB path. The `capture` stage is entered only after the RAM boot acknowledgement and accessory confirmation; a boot timeout, interruption or bad acknowledgement keeps the failed stage at `request_ram` with capture `not_started`.
- Ace 3 host session transitions now prepare their deadline and entry fields before writing the new stage, so a signal at a transition boundary leaves the previous complete stage, and recovery entry supplies a bounded fallback deadline if one is missing. Blocking Fastboot queries are capped by the remaining stage time and rechecked against the clock after returning, so a late `ready` cannot trigger a RAM boot or return reboot. A confirmed identity conflict is stored as a terminal `other_device` reason in the session and `failure.json`, and later observations cannot reauthorize device commands.

## 2026-12-31

- The 6T [full L4 batch](ports/fajita/gles.md#full-l4-on-31-december-2026) passed 22 offline RAM runs and a separate Power rehearsal on `b63354528ad0`. All eight core replays now wait for the original PR1.3 Upstart `INIT_DONE` event.
- Desktop replay measures the [original Maliit slide](ports/fajita/mcompositor.md#forward-slide-on-the-frozen-6t-candidate) from the first shadow and Qt's completion signal. On the phone, fixed pixels reached their final colours up to 114.344 ms before the signal.

## 2026-12-30

- The 6T now uses [PR1.3 Upstart](ports/fajita/upstart.md) for ordinary offline and daily RAM boots. The original network group starts BlueZ and ICD2. The launcher waits for `BASE_BOOT_DONE`, then the third-party application group runs and the original jobs emit `EXT_APPS_STARTED` and `INIT_DONE`.
- The [daily image](ports/fajita/hardware.md#daily-ram-wi-fi) combines Wi-Fi, Bluetooth and cellular data on Linux 7.3.9. The Rust modem adapter supplies live state to SSC and CSNet. ICD2 starts independently of registration. Upstart manages WLAN and the system bus activates EAP. Only dedicated diagnostics request a test connection or visit test pages. The hardware pack now uses Zstandard within the existing size and time limits.
- A [paired boot with a SIM](STATUS.md#daily-ram-boot-on-30-december) reached `INIT_DONE` in 55.35 s. The no-SIM path has software coverage. Hands-on checks and full L4 acceptance are pending.
- On the [6T resident candidate](ports/fajita/hardware.md#resident-wi-fi), Wi-Fi, cellular or Bluetooth can request the shared drivers first. The daily RAM and resident builds share MCE defaults. The installed switches still need hands-on testing.

## 2026-12-29

- Connected [PR1.3 Messaging](ports/fajita/services.md#text-messages-on-the-daily-ram-desktop) to the 6T modem through Rust CSD and WMS adapters in the daily RAM image. A live query and its two-part reply appeared in the same conversation in Tracker.

## 2026-12-25

- Migrated the Linux 7.3.9 interaction governor, focus cgroup policy/retry state machine (`FocusState`, `boost_focus_retries()`, isolated fake paths in `tests/boost.c`), `_NET_WM_PID` cache/watch table and launch/response metrics state machines into `#![forbid(unsafe_code)]` `no_std` Rust modules under [`ports/fajita/scanout/governor/`](ports/fajita/scanout/governor/mod.rs) inside `libfajita_scanout.a`, with `MaybeUninit<u8>` output-buffer FFI, `boost_latency_us()` as single latency source, cancel-aware forwarded-touch gating (preserving prior valid tap stats on ignored touches), explicit `incomplete=` launch reporting and exact `status/` normalization in `boost_report.py`. Verified by `check_gles.py --extended` (20 `scanout` Rust tests), `tests/windows.c` compile check, 870 host tests (5 skipped) and three targeted 6T RAM replays (`desktop`, `motion`, `apps`, `err=0 off=0`, `incomplete=0`, exact Rust/Python P50 parity; 0-lux `EXIT sensor-check=7` only). Strict >0 lux L4 on the Rust refactor remains pending.
- Added a generic Linux 7.3.9 [interaction governor](ports/fajita/desktop.md#generic-interaction-governor-on-linux-739) using cgroup2 `ui`/`fg`/`apps`, `uclamp.min`, PM QoS (`1000 µs`) and Adreno devfreq floors with independent rollback/restore, CPU sampling baseline reset on read failure, XID-reuse-safe `_NET_WM_PID` cache invalidation, tap-only `cold`/`resume`/`switch` launch attribution, `trace.bin`-bound `opening_calc` fade overlap, nearest-rank P50 and strict `boost_report.py`/`GOV ` verification. No per-app rules or kernel/voltage/thermal ceiling changes were made. Clean apples-to-apples ABBA comparisons at `3f422ef` (identical launch counts across all 9 cases, `appgl`/`services` at `n=0`, C==Python P50) cut cold launch flip P50 by 33.5% (`364 → 242 ms`), cold settle P50 by 19.4% (`759 → 612 ms`) and keyboard settle by 19.3% (`488 → 394 ms`). Earlier `9a95a8e` passed 23/23 strict L4 checks under daylight; at `3f422ef`, 23/23 L4 runs completed cleanly (`06-navigation_comms` strict pass; 22 passed all non-sensor checks in offline review with 0-lux `EXIT sensor-check=7`).

## 2026-12-24

- Debug and resident desktops now include the original N9 [Terminal](ports/fajita/services.md#nokia-terminal) by default. The build verifies the external `meego-terminal` package. SSH and developer mode stay disabled.
- The OnePlus 6T now defaults to [bilinear panel scaling](ports/fajita/hardware.md#compare-final-panel-filters) for new 1× desktop builds. Use `--nearest` for comparison. The PR1.3 layout and touch mapping stay the same. The offline RAM suite and USB Power rehearsal passed.

## 2026-12-23

- Switched the 6T build to upstream LLVM and LLD 22.1.8. The [build command](scripts/fajita.py) prepares a local toolchain, checks the inputs for one profile and builds an offline kernel or desktop. Public downloads require `--fetch`. The kernel needs no APKs. [Desktop packages](docs/guest-inputs.md#prepare-inputs-by-profile) come from Alpine and postmarketOS.
- Reproduced the same [offline desktop](docs/build-from-scratch.md#compare-two-builds) on arm64 macOS and Ubuntu. The [test record](STATUS.md#reading-the-evidence) separates these build results from the sensor issue on the paired 6T.
- Added [local input checks](scripts/inputs.py) and toolchain diagnostics. The [new build guide](docs/build-from-scratch.md) walks through a clean build and offline image verification. Expanded the public CI configuration to cover graphics and X11 (`48d6889`, `9c1d04a`).
- Restored support for the original PR1.3 [Angry Birds Free with Magic](ports/fajita/services.md#angry-birds-free-with-magic) and added Settings integration for a resident Wi-Fi candidate. That candidate has only been checked offline (`e0302f3`).
- Verified daily RAM Wi-Fi, original Settings and the status menu on the paired 6T (`16cbf55`, `9c82122`).
- Removed the 6.16.7 source and kernel APK prerequisites from the Linux 7.3.9 build (`c7769dc`).

## 2026-12-22

- Recorded hands-on checks of the offline resident desktop (`160ce23`). The offline RAM suite passed 22 named replays and a separate Power rehearsal at `c56ea8a`.
- Moved scanout scheduling, GPU completion tracking and ARM32 GLES context and location state into Rust (`6671437`, `9bead1c`).

## 2026-12-17

- Added the paired [Mac companion](ports/fajita/mac/README.md) and optional persistent MyDocs with PR1.3 Tracker indexing (`9e81257`, `65744ff`).

## 2026-12-14

- Brought up the original N9 `mcompositor` and Nokia Swipe and made them the shared desktop for interactive use and replays (`f3596bf`, `cc43167`).

## 2026-12-12

- Imported the standalone 6T RAM port and added Adreno scaling, speaker playback and offline boot options (`19ea3aa`, `daa0e5a`).
