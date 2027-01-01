# Researching another phone

[简体中文](porting.zh-CN.md) · [Task 10](../ROADMAP.md#research-before-changing-drivers) · [Source map](architecture.md) · [Current support](../STATUS.md) · [Layering plan](layering.md)

**Only the OnePlus 6T (`fajita`) is supported.** Start with an offline comparison of one subsystem. A useful first PR can be a table of differences and a test using invented data. You can do that without a phone, firmware or SDK.

The [OnePlus Ace 3 porting notes](../ports/astonc/README.md) cover a Linux 7.3.9 RAM diagnostic on one Chinese 12 GB PJE110. The original PR1.3 loader, glibc 2.10.1, QtCore and QtGui 4.7.4 and Xorg 1.9.5 ran natively. The owner saw the N9 wallpaper centred on the AA551 at 1264 × 2780. A separate test delivered single-finger drags and taps from the S3910 through Nokia’s original mtev module to Qt. The phone returned directly to bootloader Fastboot with both slots unchanged. A separate run verified 438 continuous page flips. The original mcompositor loaded Nokia Swipe, and the owner dragged Calculator back to the original Chinese Home screen. The software path showed visible steps. The owner confirmed smooth, responsive dragging on Adreno 740. A subsequent flip check failed after Home returned. After the client migration and a fix for repeated vblanks, two RAM replays verified the original desktop and edge return with 48 intermediate positions each. Physical multitouch and full motion acceptance remain open. After the phone moved to Android 17 in slot B, classic Fastboot stopped enumerating; flashing the official Android 16 `abl` and `engineering_cdt` to slot B restored it. Fresh minimal, Xorg/QtGui refresh and softpipe desktop edge-replay RAM images then passed through the restored Fastboot and returned to it; the Adreno 740 desktop and physical multitouch checks remain pending. Those three runs were built and captured on Linux x86_64.

## Example · OnePlus 6 and 6T

The [locked kernel sources](../ports/fajita/linux739.md#reproduce-offline) start from `sdm845-7.3.7-r0` and apply two updates to reach 7.3.9. In `arch/arm64/boot/dts/qcom/`, read `sdm845-oneplus-common.dtsi` first, then `sdm845-oneplus-fajita.dts` and `sdm845-oneplus-enchilada.dts`. Both boards include the shared file. These are declarations from source, with no OnePlus 6 run implied.

| Check | OnePlus 6T · fajita | OnePlus 6 · enchilada | What needs separate verification |
| --- | --- | --- | --- |
| Board identity | `oneplus,fajita` | `oneplus,enchilada` | Keep the model and board ID checks in [board.py](../ports/fajita/board.py) specific to each board. |
| Panel and framebuffer height | Samsung AMS641RW, 2340 px | Samsung AMS628NW01, 2280 px | Check the panel binding, mode and power sequence before considering [6T display code](../ports/fajita/ams641rw.py). |
| Touch sensor height | 148 mm override | 144 mm inherited | Trace the physical sensor, coordinate limits and rotation. The [6T kernel builder](../ports/fajita/build_linux739.py) sets `syna,clip-y-high` to 2339. |
| Speaker amplifier | NXP TFA9894 | Maxim MAX98927 | Trace the board's codec, supplies and audio routing before changing the [original audio policy](../ports/fajita/services.md#system-sound-and-speaker). |

**Trace a swipe from the bottom edge.** On the 6T, the 480 × 854 desktop occupies [panel rows 209 through 2130](../adapters/display/geometry.rs), counting from zero. With edge handling enabled, a press at row 2131 starts in the lower margin. [Touch tracking](../adapters/input/touch.rs) waits for the finger to enter the image, then sends a press at row 2130. [Input forwarding](../ports/fajita/swipe_input.h) passes on the actual contact position if it differs. Compare both ends and the margins using synthetic coordinates. Keep Nokia Swipe's gesture thresholds unchanged.

## What can be shared?

| Layer | Starting points | What to establish |
| --- | --- | --- |
| Harmattan PR1.3 | [Retail file selection](../core/pr13/retail.py), [services](../ports/fajita/services.md), [EGL](../adapters/graphics/egl/lib.rs) | Identify the original caller and the interface it needs. Keep the ARM32 ABI, Qt, Xorg, Home and Nokia Swipe behavior intact. |
| Snapdragon 845 | [Kernel recipe](../ports/fajita/build_linux739.py), [Mesa](../ports/fajita/freedreno.py), [GLES worker](../adapters/graphics/gles-worker.c) | Check AArch32 compatibility, kernel configuration, Adreno nodes, module dependencies and firmware names on both boards. |
| Physical phone | [Board rules](../ports/fajita/board.py), [display](../ports/fajita/README.md#physical-display), [hardware](../ports/fajita/hardware.md) | Document panel, touch, power, audio, haptics and sensor differences. Keep calibration and hardware identities private. |
| Host and recovery | [Pairing](../scripts/start_phone.py), [boot checks](../ports/fajita/paired_boot.py), [USB receiver](../ports/fajita/receiver.py) | Review the target's boot format, return path and recovery plan independently. A 6T profile belongs to one handset. |

Treat shared code as a proposal until two boards demonstrate the same requirements. Keep board-specific expectations separate and retain the existing 6T checks, input locks and [notices](../NOTICE).

## Offline checks for a first PR

Run these at the repository root with Python 3.12 or newer. The first checks the existing 6T sources and configuration. The second exercises the device-tree, kernel and module checks with synthetic data.

```sh
python3.12 -B scripts/inputs.py board --check ports/fajita/kernel739
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_board.py' -v
```

If you already have two compiled device trees from public sources, use the [offline comparison tool](../ports/fajita/hardware.md#offline-board-checks). Set `FAJITA_DTB` and `CANDIDATE_DTB` to the local files. The extra properties include the two dimensions in the example above.

```sh
python3.12 -B ports/fajita/fdt.py diff "$FAJITA_DTB" "$CANDIDATE_DTB" --property height --property touchscreen-y-mm
```

In a [proposal](https://github.com/YZune/harmattan-native/issues/new?template=proposal.yml), give the public source URL, revision, board codename, node paths, inherited and overridden values, one test and one open question. Share a short summary. Keep DTBs, proprietary inputs, logs and device identifiers local.

## Evidence for a future port

Record progress by subsystem. The existing [L0–L4 levels](../ports/fajita/README.md#validation-levels-and-evidence-reuse) describe the checks required for a change.

1. **Board and recovery.** Identify the exact model, kernel inputs, boot format and a recovery path. List unresolved differences before any hardware work.
2. **Boot and display.** On a separately authorized target, establish a bounded offline boot and return, then check panel initialization and visible output independently.
3. **Input.** Verify the mapping through Linux input and PR1.3 Xorg. Record real touches separately from injected events.
4. **Desktop.** Confirm that the original `mcompositor` loads Nokia Swipe. Check [frames and timing](../ports/fajita/mcompositor.md#what-qualifies-as-a-pass) for app launch, switching and return to Home.
5. **Services.** Report audio, sensors, power, storage and connectivity separately with the tested revision, mode and outstanding work.

The [6T workflow](../ports/fajita/README.md#physical-device-precautions) applies only to the paired 6T. Never reuse its images, pairing records or recovery instructions on another model. This research task authorizes no device operation, radio test or persistent change.
