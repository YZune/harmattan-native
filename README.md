# Harmattan Native

[简体中文](README.zh-CN.md) · [Watch the OnePlus 6T demo](https://www.youtube.com/watch?v=WKJW_6FgFAU) · [What works](STATUS.md) · [Development history](CHANGELOG.md) · [Contribute](CONTRIBUTING.md)

Swipe between Home, running apps and events on a **OnePlus 6T (fajita)** using the Nokia N9's original MeeGo Harmattan PR1.3 desktop. Linux 7.3.9 runs the 32-bit ARM applications directly on the Snapdragon 845. The original `mcompositor` and Nokia Swipe handle gestures and transitions.

**Developer preview.** Calls, camera capture and system suspend remain unavailable. The video shows an earlier build. See the [test record](STATUS.md) for the scope of each result.

## Ask an agent to run it on a OnePlus 6T

Use an Apple Silicon Mac and an unlocked OnePlus 6T test phone you can recover. A temporary boot can affect boot metadata. If you have permission to use the [N9 firmware and Qt SDK](docs/guest-inputs.md), open this repository in an agent with terminal access and send this sentence.

> Run `sh start run --setup --fetch-media` to install dependencies, download the originals I have permission to use, boot Harmattan temporarily on my OnePlus 6T and tell me the result after verifying its return.

Downloads use upstream by default. You can also [configure your own mirrors](docs/start.md#choose-download-sources). **In mainland China**, use `sh start run --setup --china --fetch-media` in the prompt. An agent can run `sh start network --china --direct` to [check direct access](docs/start.md#mainland-china-and-local-files) first. Place existing copies of both originals in `downloads/guest-media/`.

Confirm the first pairing in the Mac dialogs. Enter the serial only there. The desktop runs from RAM for 180 seconds with the modem and Wi-Fi off. It does not flash the phone. Keep USB connected until fastboot returns. Omit `--fetch-media` if you have the originals locally. See [first run, host requirements and troubleshooting](docs/start.md).

Without a phone, ask the agent to run `sh start build --setup` on Mac or Linux to build and verify an image from local originals. Without media, try the [offline checks](#check-the-source-offline).

| I want to… | Start here |
| --- | --- |
| Explore the desktop | [Apps and controls](ports/fajita/desktop.md) · [Settings and lock screen](ports/fajita/retail-ui.md) · [Mac companion](ports/fajita/mac/README.md) |
| Help without a phone | [First check](#check-the-source-offline) · [Open tasks](ROADMAP.md) · [Contribution guide](CONTRIBUTING.md) |
| Follow a touch or a frame | [Architecture and source map](docs/architecture.md) · [Original services](ports/fajita/services.md) · [Motion checks](ports/fajita/mcompositor.md) |
| Build for the 6T | [Check space and memory](docs/build-from-scratch.md#plan-space-and-memory) · [Set up tools and build](docs/build-from-scratch.md#build-with-one-entry-point) · [6T guide](ports/fajita/README.md#offline-build) · [Troubleshooting](docs/faq.md) |

For emulation on Apple Silicon, see the separate [Harmattan QEMU](https://github.com/YZune/harmattan-qemu) project. Native builds and tests run independently of QEMU.

## Check the source offline

Run these commands at the repository root with Git and Python 3.12 or newer. Check the environment first, then test the source rules and package collector with synthetic inputs. You can leave the phone disconnected and the firmware, SDK and compilers uninstalled.

```sh
python3.12 -B scripts/doctor.py quick
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_public_tree.py' -v
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_collect_packages.py' -v
python3.12 -B scripts/check-public-tree.py
```

In a Git checkout the checker reads **staged files** and reports [abandoned debug work](docs/development.md#clean-up-after-debugging) without deleting anything. In an exported tree it checks files on disk. For the full host suite, prerequisites and expected skips, see [Development](docs/development.md). We welcome small fixes in English or Chinese, including improvements to the host tools and tests.

## Before using a phone

Read the [device precautions](ports/fajita/README.md#physical-device-precautions). The port targets a paired, unlocked 6T. Start with `--offline` to exclude the modem and WLAN. RAM sessions last 2–30 minutes and can affect boot metadata. Eligible [daily RAM sessions](ports/fajita/hardware.md#daily-ram-wi-fi) default to Wi-Fi. The [hardware guide](ports/fajita/hardware.md#failed-passive-scan) documents previous CrashDump failures. Stop on an unexpected result.

[Resident installation](ports/fajita/resident.md) overwrites parts of the existing system and requires separate authorization, verified backups and a recovery rehearsal. Settings and application databases live in RAM. Only an explicitly configured [MyDocs mount](ports/fajita/resident.md#persistent-mydocs) retains imports. Back up important files elsewhere.

## Sharing changes

Please follow the [code of conduct](CODE_OF_CONDUCT.md). Review the [source and distribution policy](LEGAL.md), [NOTICE](NOTICE) and [LICENSE](LICENSE). Keep private inputs, builds, pairing data and raw reports local. Use the [private reporting guide](SECURITY.md) for sensitive issues.
