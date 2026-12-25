# OnePlus 6T support and test results

[简体中文](STATUS.zh-CN.md) · [Overview](README.md) · [Development history](CHANGELOG.md) · [Validation levels](ports/fajita/README.md#validation-levels-and-evidence-reuse)

**Developer preview · 25 December 2026 · fajita · Linux 7.3.9.** The [generic interaction governor](#interaction-governor-on-25-december) passed 9/9 strictly paired ABBA comparisons and 23/23 first-try L4 checks on frozen `9a95a8e`. Earlier, the [offline RAM suite](#bilinear-default-on-24-december) passed L4 with the 1× bilinear default. These observations cover one paired phone. Keep a working phone for calls and a separate backup of your data.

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

- **Host checks.** All 866 unit tests passed (including `launch_metrics.c`, `boost.c` partial-failure rollback and elapsed-time utilization normalization, `test_boost_report.py`, `test_linux739.py` and `test_motion.py`), `check_gles.py --extended` passed, and Xvfb ASan/UBSan stress tests passed including late-set and updated `_NET_WM_PID` cache invalidation.
- **Strictly paired ABBA A/B (`55d616d` vs `9a95a8e`, 9/9 passed, 0 excluded).** All B runs reported `GOV cgroups ui=9 apps=3` and `WM boost err=0 off=0` (`idle/act/launch` totals `545442/58700/377912 ms`):
  - Launch active P50: `290.50 → 189 ms` (−34.9%); launch flip P50: `308.00 → 200 ms` (−35.1%); launch settle P50: `689.00 → 541 ms` (−21.5%).
  - Cold launch flip P50: `371.00 (n=32) → 290 ms (n=31)` (−21.8%); cold settle P50: `760.00 → 646 ms` (−15.0%).
  - Resume flip P50: `51.50 (n=14) → 54.50 ms (n=14)` (+5.8%); resume settle P50: `363.00 → 362.50 ms` (−0.1%).
  - Touch response P50 / P95: `110 / 136 → 109 / 130 ms` (−0.9% / −4.4%).
  - Keyboard paint / settle: `214 / 466 → 192 / 390 ms` (−10.3% / −16.3%).
  - Intervals `>25 ms`: `33 → 26` (−21.2%: home `16 → 13`, lock `6 → 3`, settings `11 → 10`). Home FPS `59.87 → 59.87`, lock FPS `59.29 → 59.68`, settings FPS `58.42 → 58.59`; settings P95 read-to-flip `17.12 → 17.55 ms`.
- **Preserved pre-final Motion runs.** Four earlier attempts (`motion-b1`–`b4`) returned safely to A/B and remain preserved outside the paired table: `motion-b1` cut `opening_calc` at `117.21 ms` (9 swaps) and `motion-b2` started `opening_calc` fade matching at index 3 during the synchronous ~99 ms `UI_TEST image=15` PNG capture (both pass `9a95a8e` offline); `motion-b3` missed `switcher_replay.py` by 1 LSB at `r=56.22 px` (0.22 px outside the live Clock hand mask); `motion-b4` hit a stock duplicate `milli=500` frame followed by a 4.07 ms catch-up swap (`b-a=3`). After the bounded, user-approved `motion_replay.py` updates (documented in [mcompositor.md](ports/fajita/mcompositor.md)), `motion-b5` passed end to end.
- **L4 acceptance (`9a95a8e`).** All 23/23 checks passed on the first attempt (22 named RAM replays including four consecutive Desktop runs with keyboard settle `384–401 ms`, plus the separate USB Power rehearsal): 522 images, 628 readbacks/checks, 29,364 flips, `GOV cgroups` `ui=8/9 apps=3`, `err=0 off=0` on every run, battery temperature `17.0–17.7 °C`, and unchanged A/B state on all 23 returns.
- **Untested limits.** Physical finger touch feel, panel visibility, speaker acoustics, sustained power draw and thermal equilibrium were not measured here.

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
