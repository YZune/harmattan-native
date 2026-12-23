# Harmattan Native

[简体中文](README.zh-CN.md) · [OnePlus 6T build and controls](ports/fajita/README.md) · [Original media](docs/guest-inputs.md) · [Status](STATUS.md) · [Sharing source](LEGAL.md) · [Notices](NOTICE)

Run selected Nokia N9 PR1.3 applications on the **OnePlus 6T (fajita)**. An SDM845 Linux kernel runs the original 32-bit ARM binaries through its compatibility support. A small display and input bridge connects the 480 × 854 desktop to the phone. The repository builds independently of QEMU.

The port has one [PR1.3 desktop](ports/fajita/desktop.md). It runs the original Home, applications, [Settings and lock screen](ports/fajita/retail-ui.md) with English and Chinese input. A paired, unlocked OnePlus 6T can run a 2–30 minute RAM session. The [hardware guide](ports/fajita/hardware.md) covers the Adreno 630 display path, internal speaker and device checks. Only Linux 7.3.9 is maintained. Its build does not require historical 6.16.7 images, manifests or backups. See the [Linux 7.3.9 guide](ports/fajita/linux739.md#reproduce-offline) for kernel inputs and source provenance and the [resident guide](ports/fajita/resident.md#order-and-recovery) for controlled recovery.

The [Mac companion](ports/fajita/mac/README.md) manages MyDocs, imports photos and music, mirrors the screen with optional mouse and trackpad control and saves full-resolution PNGs over USB. Use a paired temporary or resident desktop built with `--companion`. The sidebar indicates whether MyDocs survives a restart. Keep backups on the Mac.

Every desktop build requires [`--mcompositor PREFIX`](ports/fajita/mcompositor.md). PR1.3 mcompositor and Nokia Swipe own window transitions and edge gestures. The display bridge reads their output. Without the verified driver or compositor the desktop cannot start. The motion replay checks live scanout during launch, Home pans, task editing and menu dismissal.

The same [desktop in a resident installation](ports/fajita/resident.md) starts from `boot_a` and reads a checked payload from `system_b`, keeping the A boot chain. Its Power app offers power off, restart and fastboot. Installation overwrites parts of the existing OS. It requires explicit authorization, verified backups, a restoration rehearsal and hands-on checks. The installed desktop has no session timeout. An optional [MyDocs mount](ports/fajita/resident.md#persistent-mydocs) retains imports on the paired phone.

Optional [hardware monitoring](ports/fajita/desktop.md#hardware-performance-monitoring) records per-core CPU load, display bridge GPU time, memory and battery readings. Use `--performance` on the offline desktop or `--threads` to include process and thread CPU usage and scheduler delays. Export interactive charts, CSV and JSON after verification.

Settings and application databases remain in RAM. Calls, camera and system suspend remain unavailable. A temporary boot can still fail or affect boot metadata. Read the [device precautions](ports/fajita/README.md) before using a handset. The [daily paired RAM desktop](ports/fajita/hardware.md#daily-ram-wi-fi) defaults to Wi-Fi. Use `--offline` to omit the modem and WLAN. Named replays and temporary Mac companion builds stay offline. New [resident builds](ports/fajita/hardware.md#resident-wi-fi) include WLAN with the switch off at startup. The 22 December installation is offline. The old WLAN, scan, modem and USB-network modes remain retired. Keep the historical preflights, confirmations, receipts and CrashDump observations as records. Three RAM sessions entered Qualcomm CrashDump Mode after modem startup. The [third incident](ports/fajita/hardware.md#failed-passive-scan) followed WLAN module loading. The [driver test](ports/fajita/hardware.md#manual-wlan-driver-check), [single passive scan](ports/fajita/hardware.md#single-passive-scan), [manual hotspot check](ports/fajita/hardware.md#manual-hotspot-connection) and host-tested USB Ethernet experiment are historical only.

## Check the source offline

From the repository root, use Python 3.12 or newer, Git, a host C compiler and Rust with its host standard library. No firmware, SDK, USB connection or display server is needed. The [GLES checks](ports/fajita/gles.md#edit-and-check) also cross-compile ARM64 and ARMv7 libraries.

```sh
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_*.py' -v
python3.12 -B scripts/check-public-tree.py
```

Report skipped tests separately. The [build cache tests](ports/fajita/tests/test_build_cache.py) look for `clang`, `ld.lld` and `xz` on `PATH`. The [touch input](ports/fajita/tests/test_linux739.py) and [companion](ports/fajita/tests/test_companion.py) GLib tests need `pkg-config` and GLib development files. The [recovery model](ports/fajita/tests/test_rom.py) needs SQLite serialization support. For the companion Zstandard test, use Python 3.14 or newer with `compression.zstd`.

For a build, first [identify the inputs](docs/guest-inputs.md), then follow the [port guide](ports/fajita/README.md). It covers the pinned panel driver, the optional X11 tests, image verification, pairing and the limits of the physical display tests. The paired launcher defaults to an offline check.

## Repository layout

| Path | Purpose |
| --- | --- |
| [ports/fajita](ports/fajita/README.md) | Boot image, kernel modules, runtime bridge, USB status and tests |
| [common/armel](common/armel/start-armel-libc.S) | ARM startup and the read-only Notes diagnostic helper |
| [docs/guest-media.json](docs/guest-media.json) and [ports/fajita/inputs.json](ports/fajita/inputs.json) | Required input identities |
| `downloads/`, `extracted/`, `local/`, `artifacts/` | Ignored private inputs, build directories, pairing data and local reports |

Only source and metadata belong in Git. Review [NOTICE](NOTICE) and [LICENSE](LICENSE) before sharing changes. The original applications and firmware remain separate.
