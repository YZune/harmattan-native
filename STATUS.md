# OnePlus 6T support and test results

[简体中文](STATUS.zh-CN.md) · [Overview](README.md) · [Development history](CHANGELOG.md) · [Validation levels](ports/fajita/README.md#validation-levels-and-evidence-reuse)

**Developer preview · 25 December 2026 · fajita · Linux 7.3.9.** The [generic interaction governor](#interaction-governor-on-25-december) (`3f422ef`) passed all host checks, 5/5 strict daylight ABBA pairs (and all 9/9 pairs in non-sensor review with identical launch counts) and all 23 L4 runs (`06-navigation_comms` strict pass; 22 passed all non-sensor checks in offline review with 0-lux `EXIT sensor-check=7`). Earlier `9a95a8e` passed 23/23 strict L4 checks under daylight. These observations cover one paired phone. Keep a working phone for calls and a separate backup of your data.

## What works and what remains

| Area | Evidence | Limit or next check |
| --- | --- | --- |
| [Panel scaling](ports/fajita/hardware.md#compare-final-panel-filters) | The 1× desktop defaults to bilinear. Paired Raster and Motion comparisons used the same 480 × 854 source dimensions. | Small text may look softer. Use `--nearest` to compare. Existing installations keep their filter. |
| [Home, Swipe and input](ports/fajita/mcompositor.md) | Original PR1.3 `mcompositor` and Nokia Swipe, ARM32 applications, English and Chinese input. Four consecutive Desktop replays passed. | Check visibility and physical touch separately. |
| [Apps](ports/fajita/desktop.md) | Calculator, Notes, Gallery, Music and other original apps have individual checks. `e0302f3` includes targeted game, search, motion, density and Power evidence. | Launching Phone or Camera does not establish calling or image capture. Confirm actual touch, visible output and game audio separately. |
| [Nokia Terminal](ports/fajita/services.md#nokia-terminal) | The 15-frame paired RAM replay verified keyboard input, `id` as UID 1000, task switching, exit and relaunch. | Hands-on testing remains pending. At 0 lux, the Qt light sensor check failed during the replays. |
| [Daily Wi-Fi](ports/fajita/hardware.md#daily-ram-wi-fi) | Paired RAM checks at `16cbf55` and `9c82122` covered a connection, original Settings and the status menu. | Separate website probes do not establish general browser compatibility. Historical radio failures remain documented. |
| [Resident desktop](ports/fajita/resident.md) | The offline 22 December installation had hands-on confirmation of display, touch, lock/wake, vibration and speaker. | The WLAN candidate at `e0302f3` was built and checked offline. Installation, association, DHCP and internet access on that candidate are unverified. |
| [Storage and Mac companion](ports/fajita/mac/README.md) | Paired builds support USB media import and screen control. [Opt-in MyDocs](ports/fajita/resident.md#persistent-mydocs) can retain files on a configured installation. | Temporary MyDocs, settings, app data and network choices are lost on reboot. Keep backups. |
| [Power and hardware](ports/fajita/hardware.md) | Lock and wake, brightness, sensors and speaker output have targeted evidence. | System suspend, alarm wake, complete audio routing, telephony and camera capture remain open. The lock screen provides no authentication. |

## Choosing a build

Start with the [offline build](docs/build-from-scratch.md). The bundle names below are [input inventory groups](docs/guest-inputs.md#check-local-inputs). A matching bundle verifies build inputs only.

| Desktop | Linux 7.3.9 bundle | Intended use and evidence |
| --- | --- | --- |
| RAM with `--offline` | `bundle-offline` | First build and regression tests. Modem and WLAN excluded. Full suite passed on 24 December. |
| [Daily RAM](ports/fajita/hardware.md#daily-ram-wi-fi) | `bundle-daily` | Wi-Fi is the default for eligible paired interactive sessions. Connection and UI checks are specific to this mode. |
| Resident with `--offline` | `bundle-offline` | The installed 22 December desktop has hands-on results. |
| [Resident WLAN](ports/fajita/hardware.md#resident-wi-fi) | `bundle-daily` | Default for new `--resident` desktops. Wi-Fi is **off at startup**. Offline verification only. |

USB ROM and Power rehearsals cannot start the radio. The [retired trials](ports/fajita/hardware.md#failed-passive-scan) stay closed.

RAM boots can affect boot metadata. Resident installation overwrites parts of the existing OS. Read the [phone precautions](ports/fajita/README.md#physical-device-precautions) and [recovery requirements](ports/fajita/resident.md#evidence-before-installation) first.

## Reading the evidence

### Interaction governor on 25 December

- **Host checks (`3f422ef`).** All 868 unit tests passed (4 skipped), `check_gles.py --extended` passed, and Xvfb ASan/UBSan stress tests passed including late-set, updated and exact client-exit XID-reuse `_NET_WM_PID` invalidation. Fault-injection tests confirmed partial uclamp rollback, GPU retry at idle/exit, CPU sampling baseline reset after read failure, drag/dismiss/cancel exclusion from launch attribution, nearest-rank P50 parity, `status/` subdir rejection in `boost_report.py`, and `trace.bin`-bound `opening_calc` fade overlap.
- **Clean apples-to-apples ABBA A/B (`perf-a3` vs `3f422ef`).** Both sides shared identical foreground detection, tap-only launch attribution, nearest-rank P50 and `motion_replay.py`; `appgl` and `services` recorded `n=0` launches on both sides, `navigation_comms` matched `n=7 (5c/2r)` on both sides, all C and Python P50s matched exactly, and `status/` paths matched build directories byte for byte. All B runs reported `GOV cgroups ui=9 apps=3` and `WM boost err=0 off=0`.
  - *Strict daylight pairs (`5/9`: `apps`, `raster`, `retina`, `navigation_comms`, `desktop`; `285867/32270/264318 ms` idle/act/launch):* launch active P50 `194 → 107 ms` (−44.8%), launch flip P50 `207 → 124 ms` (−40.1%), launch settle P50 `585 → 481 ms` (−17.8%); cold flip P50 `364 (n=21) → 242 ms (n=21)` (−33.5%), cold settle P50 `759 → 612 ms` (−19.4%); resume flip P50 `58 (n=11) → 54 ms (n=11)` (−6.9%), resume settle P50 `369 → 360 ms` (−2.4%); response P50/P95 `110/143 → 109/129 ms`; keyboard paint/settle `199/488 → 180/394 ms` (−9.5%/−19.3%); `>25 ms` intervals `23 → 14` (−39.1%: home `8 → 5`, lock `4 → 2`, settings `11 → 7`).
  - *Full 9/9 diagnostic comparison (including 4 pairs captured at 0 lux and verified offline for all non-sensor checks: `services`, `interaction`, `motion-a2`, `appgl-b2`; `545311/58547/378348 ms` idle/act/launch):* launch active P50 `209 → 149 ms` (−28.7%), launch flip P50 `227 → 152 ms` (−33.0%), launch settle P50 `585 → 483 ms` (−17.4%); cold flip P50 `364 (n=27) → 242 ms (n=27)` (−33.5%), cold settle P50 `759 → 612 ms` (−19.4%); resume flip P50 `57 (n=14) → 54 ms (n=14)` (−5.3%), resume settle P50 `365 → 358 ms` (−1.9%); response P50/P95 `109/137 → 109/132 ms`; keyboard paint/settle `199/488 → 180/394 ms`; `>25 ms` intervals `31 → 27` (home `14 → 16`, lock `6 → 4`, settings `11 → 7`); home FPS `59.91 → 59.84`, lock `59.30 → 59.53`, settings `57.88 → 58.71`; settings P95 read-to-flip `12.91 → 13.51 ms`.
- **Preserved earlier failures.** On `3f422ef`, `motion-a1` (2-LSB live-Clock overview diff), `appgl-b1` (pre-`xbridge` `DRIVER events ... crashes=1`) and `desktop-b1` (Gallery `faces` check) returned safely to A/B and remain preserved outside the table. From the preceding `9a95a8e` batch, `motion-b1`–`b4` remain preserved as well.
- **L4 suite (`3f422ef` vs earlier `9a95a8e`).** Earlier `9a95a8e` passed 23/23 strict L4 checks under daylight (522 images, 628 readbacks/checks, 29,364 flips, battery `17.0–17.7 °C`, A/B unchanged). On frozen `3f422ef`, all 23 L4 runs executed cleanly on the first attempt with unchanged A/B state (522 images, 630 readbacks/checks, 29,381 flips, four consecutive Desktop runs with keyboard settle `388–396 ms`, `GOV cgroups ui=8/9 apps=3`, `err=0 off=0`, battery `16.0–16.6 °C`, `01-appgl` and `07-services` at `WM launch n=0`): `06-navigation_comms` passed strictly, while the other 22 runs encountered only 0-lux `EXIT sensor-check=7` and passed every remaining check in read-only offline review (including `02-motion` with `trace.bin` overlap binding and `23-power`).
- **Untested limits.** Re-running strict L4 on `3f422ef` under >0 lux lighting, physical finger touch feel, panel visibility, speaker acoustics, sustained power draw and thermal equilibrium remain untested.
- **Rust migration (`70a20fa`, `318eb45`, `1bf6cd6` + follow-up).** Moved the governor (`scanout/governor/boost.rs`), focus cgroup policy and retry state machine (`scanout/governor/focus.rs`, `FocusState`, `boost_focus_retries() = 3`, distinguishing `ENOENT`/`ESRCH` exits from real read/write errors with fake test path injection in `tests/boost.c`), `_NET_WM_PID` cache/watch table (`scanout/governor/pid_cache.rs`) and launch/response metrics (`scanout/governor/metrics.rs`) into `libfajita_scanout.a` as `#![forbid(unsafe_code)]` `no_std` Rust modules with `MaybeUninit<u8>` output-buffer FFI, `boost_latency_us()` as single latency source, cancel-aware forwarded-touch gating (leaving prior valid tap stats untouched on ignored/never-forwarded touches), explicit `incomplete=` reporting for unfinished launches (correcting the earlier `apps` `11 → 10` note: `trace.bin` showed a ~38 ms Camera foreground visit without a flip consuming the tap) and exact `status/` normalization in `boost_report.py` (see [scanout record](ports/fajita/scanout.md#interaction-governor-migration-on-25-december-2026)). `check_gles.py --extended` (11.43 s, 20 `scanout` Rust tests), `tests/windows.c` compilation and all 870 host tests (5 skipped) passed; targeted 6T RAM checks (`desktop`, `motion`, `apps` in `local/perf-rust-v4.n1kb9d`) ran cleanly with `GOV cgroups ui=9 apps=3`, `err=0 off=0`, `incomplete=0`, exact Rust/Python P50 parity and unchanged A/B state (`apps` `n=11`, `opening_calc` `7` positions / `120.87 ms`, 0-lux `EXIT sensor-check=7` only; non-sensor offline reviews passed). Strict >0 lux L4 on the Rust refactor remains pending.

### Bilinear default on 24 December

The 7.3.9 offline build with LLVM 22.1.8 passed [22 named replays](ports/fajita/gles.md#grouped-739-diagnostics) and the separate USB Power rehearsal. All 23 sensor checks passed. The suite verified 522 images and 629 readbacks. Two additional replays covered Raster with `--nearest` and the game with the new default. A/B state stayed unchanged across all 25 passes.

In one paired Raster comparison, Home ran at 59.73 fps with bilinear scaling and 60.03 fps with nearest neighbour. Settings scrolled at 57.83 and 58.44 fps respectively. The operator preferred bilinear scaling in a separate three-minute session. The new default reproduced that session's image, hardware package and manifest byte for byte.

In the first Motion run, one changed pixel fell outside the clock thumbnail mask. An independent run passed with the same mask. The Settings replay exposed two assumptions about unfiltered pixels in the slider and wallpaper checks. After correcting the checks, we repeated Settings and verified byte-identical rebuilds of the nine preceding cases. Pixel references and timing limits stayed unchanged.

### Earlier results

The [offline RAM run](ports/fajita/linux739.md#device-status) at `c56ea8a` passed 22 named replays including four consecutive Desktop passes, plus a separate Power rehearsal. A/B state stayed unchanged across all 23 returns. `3dc147f` and `c7769dc` rechecked those archives offline. Each also ran targeted device tests.

### Upstream LLVM rebuild at `fb23840`

**This revision did not pass L4.** At 0 lux the original Qt light sensor returned no timestamp. All 24 cases below failed `sensor-check`. The client stopped before the final sensor summary and any requested lock observations. The later run under steady light used the same sensor criteria.

- **Host builds.** The [offline build](docs/build-from-scratch.md#compare-two-builds) with LLVM 22.1.8 produced identical kernel bundles on macOS arm64 and Ubuntu 24.04 arm64. With the same test IDs, `boot.img`, `hardware.gz` and `manifest.json` matched byte for byte. Both builds verified 54 modules, 2,575 SDK headers and 9,554 original PR1.3 files. Linux x86_64 has a pinned archive but no build result here.
- **Host tests.** All 753 tests passed with private media on macOS. The public export skipped the three media tests as expected. Ubuntu with Python 3.12 skipped only `compression.zstd` with media present. X11 keyboard, lock and handoff stress tests passed with sanitizers. Daily and resident Wi-Fi images received offline verification only.
- **Archived evidence.** The current verifier accepted the previous 22 replays, separate Power rehearsal and game capture with their original images. These results apply only to those builds.
- **Paired 6T.** The [22 offline RAM replays](ports/fajita/gles.md#grouped-739-diagnostics), separate USB Power preview and game run returned 536 frames and 647 readbacks. A separate offline review of the captures passed the remaining checks, including four consecutive Desktop runs and the original `mcompositor` loading Nokia Swipe. No hands-on checks or resident installation were performed.
- **Two earlier attempts are excluded.** In `navigation_comms`, `MProgressIndicator` exited with status 137 and the playback check failed. In Desktop, Phone still reported a mapped window on return to Home after a downward swipe. Both failures were retained. New images passed those checks, though the underlying causes remain open. All 26 runs returned with unchanged A/B state. Offline reproduction matched every boot image and payload.

Record revision and build mode with each result. Distinguish host checks, archived capture rechecks, new device runs and hands-on observations. L0–L4 describe the checks required by a change. A framebuffer match alone cannot establish visible output, physical touch or sound.
