# Harmattan Native

[简体中文](README.zh-CN.md) · [OnePlus 6T build and controls](ports/fajita/README.md) · [Original media](docs/guest-inputs.md) · [Notices](NOTICE)

Run selected Nokia N9 PR1.3 applications on the **OnePlus 6T (fajita)**. An SDM845 Linux kernel runs the original 32-bit ARM binaries through its compatibility support. A small display and input bridge connects the 480 × 854 desktop to the phone. The repository builds independently of QEMU.

The default build boots once into RAM on a paired, unlocked test phone. Home, Calculator, Notes, Clock, Calendar and the English and Chinese keyboards are included. The base session lasts about two minutes. The optional [6T hardware build](ports/fajita/hardware.md) adds asynchronous Adreno 630 scaling and window composition, speaker playback, brightness and volume controls. Hardware sessions last 2–30 minutes. For the most complete offline session, use the [N9 desktop build](ports/fajita/desktop.md). It adds GPU-filtered task previews, Contacts, Gallery, Music, User Guide, a working status menu, local Events cards and the [original Settings and swipe lock](ports/fajita/retail-ui.md).

For the original window transitions, use the optional [N9 mcompositor build](ports/fajita/mcompositor.md) on the paired offline desktop. Nokia's Swipe extension runs on the 6T. A dedicated motion replay checks side entrances, Home pans, task buttons and menu dismissal on the active display buffer.

The separate [resident desktop](ports/fajita/resident.md) starts from `boot_a` and reads a checked payload from `system_b`, keeping the A boot chain. Its Power app offers power off, restart and fastboot. Installation overwrites parts of the existing OS. It requires explicit authorization, verified backups, a restoration rehearsal and hands-on checks. The installed desktop has no session timeout. User data still lives in RAM.

Optional [hardware monitoring](ports/fajita/desktop.md#hardware-performance-monitoring) records per-core CPU load, display bridge GPU time, memory and battery readings. Use `--performance` on the offline desktop or `--threads` to include process and thread CPU usage and scheduler delays. Export interactive charts, CSV and JSON after verification.

All session data is volatile. Calls, camera, persistent storage and system suspend remain unavailable. A temporary boot can still fail or affect boot metadata. Read the [device precautions](ports/fajita/README.md) before using a handset. **Normal Wi-Fi and older scan images remain blocked.** The [driver test](ports/fajita/hardware.md#manual-wlan-driver-check) keeps the interface down. A separate [single passive scan](ports/fajita/hardware.md#single-passive-scan) needs verified driver evidence and manual confirmation. The [manual hotspot check](ports/fajita/hardware.md#manual-hotspot-connection) accepts a verified scan or a completed check of the same client. Each test that can power up the modem needs a fresh preflight. Three RAM sessions entered Qualcomm CrashDump Mode after modem startup. The [third incident](ports/fajita/hardware.md#failed-passive-scan) occurred after the WLAN modules loaded. The default build is offline. A separate experimental USB Ethernet build needs no modem and has only been tested on the host. The earlier [standalone candidates](ports/fajita/rom.md) include a self-contained image with Clock and a two-file version with Calendar. Neither has been installed or booted from phone storage.

## Check the source offline

Run from the repository root with Python 3.12 or newer and a host C compiler. These checks need no firmware, SDK, USB connection or running display server.

```sh
python3 -B -m unittest discover -s ports/fajita/tests -p 'test_*.py' -v
python3 -B scripts/check-public-tree.py
```

For a build, first [identify the inputs](docs/guest-inputs.md), then follow the [port guide](ports/fajita/README.md). It covers the pinned panel driver, the optional X11 tests, image verification, pairing and the limits of the physical display tests. The paired launcher defaults to an offline check.

## Repository layout

| Path | Purpose |
| --- | --- |
| [ports/fajita](ports/fajita/README.md) | Boot image, kernel modules, runtime bridge, USB status and tests |
| [common/armel](common/armel/start-armel-libc.S) | ARM startup and the read-only Notes diagnostic helper |
| [docs/guest-media.json](docs/guest-media.json) and [ports/fajita/inputs.json](ports/fajita/inputs.json) | Required input identities |
| `downloads/`, `extracted/`, `local/`, `artifacts/` | Ignored private inputs, build directories, pairing data and local reports |

Only source and metadata belong in Git. Review [NOTICE](NOTICE) and [LICENSE](LICENSE) before sharing changes. The original applications and firmware remain separate.
