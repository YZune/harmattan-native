# Harmattan Native development history

[简体中文](CHANGELOG.zh-CN.md) · [Current support](STATUS.md) · [Roadmap](ROADMAP.md)

**Developer preview.** These are selected source revisions. Use the [test record](STATUS.md#reading-the-evidence) to check which configuration was tested.

## 2026-12-25

- Added a generic Linux 7.3.9 [interaction governor](ports/fajita/desktop.md#generic-interaction-governor-on-linux-739) using cgroup2 `ui`/`fg`/`apps`, `uclamp.min`, PM QoS (`1000 µs`) and Adreno devfreq floors with independent rollback/restore, `_NET_WM_PID` cache invalidation, `cold`/`resume`/`switch` launch attribution and strict `GOV ` replay verification. No per-app rules or kernel/voltage/thermal ceiling changes were made. Strictly paired 9/9 ABBA runs (`55d616d` vs `9a95a8e`) cut launch flip P50 by 35.1%, cold launch flip P50 by 21.8%, keyboard settle by 16.3% and `>25 ms` intervals by 21.2%. Frozen `9a95a8e` passed 23/23 first-try L4 checks (22 named RAM replays including four consecutive Desktop runs, plus the separate USB Power rehearsal).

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
