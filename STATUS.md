# OnePlus 6T support and test results

[简体中文](STATUS.zh-CN.md) · [Overview](README.md) · [Development history](CHANGELOG.md) · [Validation levels](ports/fajita/README.md#validation-levels-and-evidence-reuse)

**Developer preview · 23 December 2026 · fajita · Linux 7.3.9.** The latest runtime covered here is `e0302f3`. Full L4 acceptance is pending for that revision. These observations cover one paired phone. Keep a working phone for calls and a separate backup of your data.

## What works and what remains

| Area | Evidence | Limit or next check |
| --- | --- | --- |
| [Home, Swipe and input](ports/fajita/mcompositor.md) | Original PR1.3 `mcompositor` and Nokia Swipe, ARM32 applications, English and Chinese input. The offline RAM suite passed at `c56ea8a`. | Retest the full suite on one frozen candidate after the launcher and WLAN changes. |
| [Apps](ports/fajita/desktop.md) | Calculator, Notes, Gallery, Music and other original apps have individual checks. `e0302f3` includes targeted game, search, motion, density and Power evidence. | Launching Phone or Camera does not establish calling or image capture. Confirm actual touch, visible output and game audio separately. |
| [Daily Wi-Fi](ports/fajita/hardware.md#daily-ram-wi-fi) | Paired RAM checks at `16cbf55` and `9c82122` covered a connection, original Settings and the status menu. | Separate website probes do not establish general browser compatibility. Historical radio failures remain documented. |
| [Resident desktop](ports/fajita/resident.md) | The offline 22 December installation had hands-on confirmation of display, touch, lock/wake, vibration and speaker. | The WLAN candidate at `e0302f3` was built and checked offline. Installation, association, DHCP and internet access on that candidate are unverified. |
| [Storage and Mac companion](ports/fajita/mac/README.md) | Paired builds support USB media import and screen control. [Opt-in MyDocs](ports/fajita/resident.md#persistent-mydocs) can retain files on a configured installation. | Temporary MyDocs, settings, app data and network choices are lost on reboot. Keep backups. |
| [Power and hardware](ports/fajita/hardware.md) | Lock and wake, brightness, sensors and speaker output have targeted evidence. | System suspend, alarm wake, complete audio routing, telephony and camera capture remain open. The lock screen provides no authentication. |

## Choosing a build

Start with the [offline build](docs/build-from-scratch.md). The bundle names below are [input inventory groups](docs/guest-inputs.md#check-local-inputs). A matching bundle verifies build inputs only.

| Desktop | Linux 7.3.9 bundle | Intended use and evidence |
| --- | --- | --- |
| RAM with `--offline` | `bundle-offline` | First build and regression tests. Modem and WLAN excluded. Last full run at `c56ea8a`. |
| [Daily RAM](ports/fajita/hardware.md#daily-ram-wi-fi) | `bundle-daily` | Wi-Fi is the default for eligible paired interactive sessions. Connection and UI checks are specific to this mode. |
| Resident with `--offline` | `bundle-offline` | The installed 22 December desktop has hands-on results. |
| [Resident WLAN](ports/fajita/hardware.md#resident-wi-fi) | `bundle-daily` | Default for new `--resident` desktops. Wi-Fi is **off at startup**. Offline verification only. |

USB ROM and Power rehearsals cannot start the radio. The [retired trials](ports/fajita/hardware.md#failed-passive-scan) stay closed.

RAM boots can affect boot metadata. Resident installation overwrites parts of the existing OS. Read the [phone precautions](ports/fajita/README.md#physical-device-precautions) and [recovery requirements](ports/fajita/resident.md#evidence-before-installation) first.

## Reading the evidence

The [last complete offline RAM run](ports/fajita/linux739.md#device-status) at `c56ea8a` passed 22 named replays including four consecutive Desktop passes, plus a separate Power rehearsal. A/B state stayed unchanged across all 23 returns. `3dc147f` and `c7769dc` rechecked those archives offline. Each also ran targeted device tests.

Record revision and build mode with each result. Distinguish host checks, archived capture rechecks, new device runs and hands-on observations. L0–L4 describe the checks required by a change. A framebuffer match alone cannot establish visible output, physical touch or sound.
