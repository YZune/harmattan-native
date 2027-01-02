# Harmattan Native

**Bringing the Nokia N9's original MeeGo experience to modern smartphones.**

[简体中文](README.zh-CN.md) · [Try it on a 6T with an agent](#quick-start-with-an-agent) · [Help without a phone](#check-the-source-offline) · [Explore another device](docs/porting.md) · [What works](STATUS.md)

This open-source port runs the original MeeGo 1.2 Harmattan desktop (PR1.3) natively on the **OnePlus 6T (fajita)**. Swipe between the app launcher, open apps and events. The N9's own `mcompositor` and Nokia Swipe handle gestures and transitions. Linux 7.3.9 runs the 32-bit ARM applications directly on the Snapdragon 845.

![Nokia N9 on the left and OnePlus 6T on the right, both displaying the Harmattan launcher in Chinese](docs/photos/launcher.jpg)

*Nokia N9 (left) and OnePlus 6T (right), running side by side.* [Lock screen and open apps](docs/photos/README.md) · [Watch the demo](https://www.youtube.com/watch?v=WKJW_6FgFAU)

**Developer preview.** The photos and video show an earlier build. The three-minute offline trial lets you explore Home, open apps and type in English or Chinese. System suspend is still unavailable.

- **One daily RAM image.** Wi-Fi, Bluetooth and cellular service share a single build. On a 6T with a China Mobile SIM, the N9's [original Upstart jobs](ports/fajita/upstart.md#unified-daily-image-on-30-december-2026) started the desktop and network services and reached `INIT_DONE` 55.35 seconds after boot. Bluetooth powered on and LTE data worked. Startup without a SIM has software tests only.
- **Calls and messages.** Earlier RAM tests covered switching from Wi-Fi to China Mobile LTE, answering a VoLTE call with two-way speech and sending a carrier query through the original Messaging API. The reply arrived in two parts. Outgoing calls were tested in a [separate Phone diagnostic](ports/fajita/hardware.md#original-pr13-phone-in-ram).
- **Rear camera experiment.** The original Camera app captured 4656×3496 JPEGs in a dedicated [offline RAM test with `--camera`](ports/fajita/desktop.md#rear-camera-experiment). Standard images leave the camera disabled.

The same 6T passed the [full offline L4 batch](STATUS.md#configured-replays-on-31-december) of 22 RAM runs and a separate USB Power rehearsal. On 1 January the original browser loaded HTTP pages over mobile data and Wi-Fi in both a paired RAM session and the [subtractive resident build](STATUS.md#subtractive-resident-upgrade-on-1-january). [Test results](STATUS.md) distinguish RAM sessions from the installed system. See the [development history](CHANGELOG.md) for changes by date.

We publish the port, build tools and tests. You build locally with [your own authorized N9 firmware and Qt SDK](docs/guest-inputs.md). The [offline checks](#check-the-source-offline) need neither file.

## Project vision

We want people to be able to use and study MeeGo Harmattan even without an N9. We adapt drivers and system interfaces to keep the original desktop and apps running on newer phones. Our aim is to preserve the N9's look and feel, down to the distance it takes to trigger a swipe and the timing of each window animation.

We might one day start a separate project to develop a new mobile operating system inspired by Harmattan's design.

## Help wanted

- **New here?** Run the [offline checks](#check-the-source-offline) with Git and Python, then [test how the package collector chooses a file](ROADMAP.md#start-with-a-small-change).
- **Work on hardware?** [Trace wakeups or audio routing](ROADMAP.md#research-before-changing-drivers), or [compare a second Snapdragon 845 board with the 6T](docs/porting.md).

Pick a [roadmap task](ROADMAP.md) and share your first step in English or Chinese. The [contribution guide](CONTRIBUTING.md) explains how maintainers help with device checks.

## Quick start with an agent

Use an **Apple Silicon Mac** and an **unlocked OnePlus 6T test phone** you can recover. Back up your data first. The desktop runs from RAM for 180 seconds with the modem and Wi-Fi off. It does not flash the phone. A temporary boot can still affect boot metadata.

Download and unzip this repository or clone it with Git. In a coding agent that can read files and run terminal commands, open the folder containing `start` and `README.md`. **Copy one of these prompts** into the chat. The agent runs the commands for you.

**If you need the agent to download the originals**, first confirm you have permission to use the [N9 firmware and Qt SDK](docs/guest-inputs.md).

```text
Please download the N9 firmware and Qt SDK I have permission to use,
install the dependencies, boot Harmattan temporarily on my OnePlus 6T
and tell me the result after verifying its return to fastboot.
```

**If you already have both originals**, place them in `downloads/guest-media/` under their original filenames.

```text
Please install the dependencies, set up the environment and get this
project running on my connected OnePlus 6T.
```

On a mainland China connection, you can add “Please prefer mainland China mirrors.” Those mirrors do not cover the two originals yet. Use local copies if downloads fail. Elsewhere, downloads use upstream by default. You can also [configure your own mirrors](docs/start.md#choose-download-sources).

### Once the agent starts

1. When prompted, [enter fastboot](docs/start.md#three-minutes-on-the-phone) and connect the phone to the Mac with a USB data cable. On first pairing, enter the serial shown on the phone in the Mac dialog and check both boot slots. **Keep the serial out of the chat.**
2. When the desktop appears, try swiping between views and opening Notes. Stay connected until the phone returns to fastboot automatically.
3. Wait for the agent to report `RAM_VERIFIED`. This confirms the phone's desktop report and return to fastboot passed verification. `IMAGE_VERIFIED` confirms only the image build and checks.

**No phone?** On Mac or Linux, ask the agent to build and verify an image from local originals. Without the originals, you can still [check the source offline](#check-the-source-offline).

<details>
<summary>Commands and troubleshooting</summary>

- With local originals, run `sh start run --setup`. Append `--fetch-media` to authorize downloading missing originals or `--china` to prefer mainland China mirrors. You can use both flags together.
- Use `sh start build --setup` for a build only. Run `sh start network --china --direct` to check direct access from mainland China.
- See [host requirements, download help and results](docs/start.md). On `DEVICE_STOP`, stop and inspect the phone and local records. Never retry automatically.

</details>

## Explore the project

| I want to… | Start here |
| --- | --- |
| Explore the desktop | [Apps and controls](ports/fajita/desktop.md) · [Settings and lock screen](ports/fajita/retail-ui.md) · [Mac companion](ports/fajita/mac/README.md) |
| Follow a boot | [PR1.3 inventory](ports/fajita/pr13-audit.md) · [Porting plan](docs/pr13-port-plan.md) · [Upstart jobs and timing](ports/fajita/upstart.md) |
| Help without a phone | [First check](#check-the-source-offline) · [Open tasks](ROADMAP.md) · [Contribution guide](CONTRIBUTING.md) |
| Follow a touch or a frame | [Architecture and source map](docs/architecture.md) · [Original services](ports/fajita/services.md) · [Motion checks](ports/fajita/mcompositor.md) |
| Build for the 6T | [Check space and memory](docs/build-from-scratch.md#plan-space-and-memory) · [Set up tools and build](docs/build-from-scratch.md#build-with-one-entry-point) · [6T guide](ports/fajita/README.md#offline-build) · [Troubleshooting](docs/faq.md) |

To explore the N9 on a computer, see [Harmattan QEMU](https://github.com/YZune/harmattan-qemu) for Apple Silicon and its experimental [Linux x86_64 port](https://github.com/YZune/harmattan-qemu/blob/main/docs/linux.md). The 6T port builds and runs independently of QEMU.

## Check the source offline

Run these commands at the repository root with Git and Python 3.12 or newer. The examples use `python3`; substitute your Python 3.12 or newer interpreter if it has a different name. Check the environment first, then test the source rules and package collector with synthetic inputs. You can leave the phone disconnected and the firmware, SDK and compilers uninstalled.

```sh
python3 -B scripts/doctor.py quick
python3 -B -m unittest discover -s ports/fajita/tests -p 'test_public_tree.py' -v
python3 -B -m unittest discover -s ports/fajita/tests -p 'test_collect_packages.py' -v
python3 -B scripts/check-public-tree.py
```

In a Git checkout the checker reads **staged files** and reports [abandoned debug work](docs/development.md#clean-up-after-debugging) without deleting anything. In an exported tree it checks files on disk. For the full host suite, prerequisites and expected skips, see [Development](docs/development.md). The [Linux x86_64 kernel-only build and host suite](STATUS.md#linux-x86_64-host-verification) are also recorded. We welcome small fixes in English or Chinese, including improvements to the host tools and tests.

## Before using a phone

Read the [device precautions](ports/fajita/README.md#physical-device-precautions). The port targets a paired, unlocked 6T. Start with `--offline` to exclude the modem and WLAN. RAM sessions last 2–30 minutes and can affect boot metadata. The [hardware guide](ports/fajita/hardware.md#failed-passive-scan) documents previous CrashDump failures. Stop on an unexpected result.

Eligible [daily RAM sessions](ports/fajita/hardware.md#daily-ram-wi-fi) use one image with Bluetooth and Wi-Fi. ICD2 starts independently of cellular registration. With a ready China Mobile USIM in slot 1, [the same image](ports/fajita/hardware.md#wi-fi-china-mobile-data-and-volte) can offer CMNET. Original connection settings control network selection. The adapter makes no test requests. Cellular data can incur charges. Wait for the cellular account to come online before opening [Messaging](ports/fajita/services.md#text-messages-on-the-daily-ram-desktop). Sending texts may cost money. History disappears on reboot. Keep another phone for essential calls and messages.

[Resident installation](ports/fajita/resident.md) overwrites parts of the existing system and requires separate authorization, verified backups and a recovery rehearsal. Settings, application databases and MyDocs live in RAM by default. A paired [persistent data upgrade](ports/fajita/resident.md#persistent-data) requires an existing unencrypted Harmattan data area and explicit permission. Keep important files elsewhere.

## Sharing changes

Please follow the [code of conduct](CODE_OF_CONDUCT.md). Review the [source and distribution policy](LEGAL.md), [NOTICE](NOTICE) and [LICENSE](LICENSE). Keep private inputs, builds, pairing data and raw reports local. Use the [private reporting guide](SECURITY.md) for sensitive issues.
