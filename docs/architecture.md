# From the N9 desktop to the 6T panel

[简体中文](architecture.zh-CN.md) · [Status](../STATUS.md) · [Development](development.md) · [6T guide](../ports/fajita/README.md) · [Layering plan](layering.md)

The 6T boots a 64-bit Linux kernel with AArch32 compatibility. The original ARM32 applications keep their PR1.3 glibc and Qt 4 environment. AArch64 helpers use musl. New RAM and resident desktops and the five core replay cases use retail Upstart. Profiling and isolated diagnostics can start the same UI through a different supervisor. Check the image manifest and capture before reusing evidence.

## Who starts the desktop

In a standard RAM boot the [6T supervisor](../ports/fajita/init.c) prepares the devices and RAM filesystems, keeps the session deadline and handles the return to fastboot. It starts the N9's ARM32 `/sbin/init` as PID 1 in a private PID namespace. [Retail Upstart](../ports/fajita/upstart.md) manages the system and session buses, mode and sensor services, Xorg, the compositor, input method and Home.

1. The original FIFO reader delivers `VIDEO_END` to Cell UI. Device lock completes before `group-networks` starts BlueZ and ICD2.
2. On the [daily image](../ports/fajita/hardware.md#daily-ram-wi-fi), the board loads the shared radio drivers once. Upstart starts `wlancond` after driver readiness and the desktop request. The system bus activates EAP on demand. Rust adapters supply modem state to SIM1, SSC and CSNet. ICD2 starts independently of cellular registration and applies the original connection policy. The offline trial runs the network jobs with the radios off.
3. The original setup and application jobs decide when to show the desktop. `BASE_BOOT_DONE` releases the launcher. The third-party group then runs before `EXT_APPS_STARTED` and `INIT_DONE`. [Boot completion and interaction](../STATUS.md#daily-ram-boot-on-30-december) have separate checks.

## Follow a swipe

The diagram traces one composited swipe. Follow the input to the gesture handler, then the window contents to the panel. Applications requesting their own [GLES context](../ports/fajita/services.md#application-gles) have a separate worker.

```mermaid
flowchart TD
    touch["6T touchscreen"] --> input["Coordinate mapping and Linux input"]
    replay["Replayed contacts"] --> input
    input --> xorg["PR1.3 Xorg and mtev"]
    xorg -->|XInput| swipe["PR1.3 mcompositor and Nokia Swipe"]
    xorg -->|XInput| apps["Home and application windows"]
    apps -->|X pixmaps| swipe
    swipe --> egl["ARM32 EGL and GLES client"]
    egl -->|Commands| worker["AArch64 GLES worker and Mesa Freedreno"]
    worker -->|MIT-SHM| frame["Composed X image"]
    frame --> bridge["Display bridge and scanout queue"]
    bridge --> panel["6T panel"]
```

1. [Touch input](../ports/fajita/scanout.md#touch-input) maps contacts from the 1080 × 2340 panel into the 480 × 854 desktop. Both physical and replay contacts use [the same coordinates](../ports/fajita/swipe_input.h) and [Linux input path](../ports/fajita/panel_input.h). The original Xorg mtev driver consumes the events.
2. [PR1.3 mcompositor and Nokia Swipe](../ports/fajita/mcompositor.md) decide when to start, cancel or complete the gesture. Home and applications own their windows. Preserve the original thresholds and timing.
3. The [ARM32 EGL client](../adapters/graphics/egl/lib.rs) and [GLES client](../adapters/graphics/gles-client.c) exchange graphics commands with the [AArch64 worker](../adapters/graphics/gles-worker.c). The worker uses [Rust state and protocol checks](../adapters/graphics/gles/lib.rs) and the pinned Mesa stack.
4. The [display bridge](../ports/fajita/bridge.c) presents the composed X image. It rotates the 854 × 480 canvas, scales to 1080 × 1922 and centers it on the panel. Trace presentation through the [scanout queue](../ports/fajita/scanout.md). To investigate a jump, check process ownership, intermediate frames and timing as well as the endpoints.

## Find the right change

| Question | Read first | Nearby host test |
| --- | --- | --- |
| Which files go into the image? | [Input locks](guest-inputs.md) → [selection](../core/pr13/retail.py) → [builder](../ports/fajita/build.py) → [verification](../ports/fajita/verify.py) | [Package collector](../ports/fajita/tests/test_collect_packages.py) |
| What depends on the board? | [Kernel builder](../ports/fajita/build_linux739.py), [board checks](../ports/fajita/board.py), [7.3.9 modes](../ports/fajita/linux739.py) | [Board](../ports/fajita/tests/test_board.py), [kernel](../ports/fajita/tests/test_linux739.py) |
| Who provides an app's data? | [PID 1](../ports/fajita/init.c) → [session startup](../ports/fajita/session.h) → [system and session buses](../ports/fajita/services.md#two-buses) | [Message bus](../ports/fajita/tests/test_message_bus.py), [session](../ports/fajita/tests/test_xsession.py) |
| Is a frame delayed? | [EGL/GLES](../ports/fajita/gles.md), [motion replay](../ports/fajita/motion_replay.py), [performance monitoring](../ports/fajita/desktop.md#hardware-performance-monitoring) | [EGL](../ports/fajita/tests/test_egl_objects.py), [motion](../ports/fajita/tests/test_motion.py) |
| Why does Wi-Fi differ by mode? | [WLAN modes](../ports/fajita/hardware.md), [original services](../ports/fajita/services.md#original-wlan-station) | [Mode separation](../ports/fajita/tests/test_wcn739.py) |
| How does the phone return safely? | [Paired launcher](../ports/fajita/paired_boot.py), [receiver](../ports/fajita/receiver.py), [resident rehearsal](../ports/fajita/rom.md) | [Pairing](../ports/fajita/tests/test_paired_boot.py), [ROM](../ports/fajita/tests/test_rom.py) |
| How does a Mac import media? | [Mac companion](../ports/fajita/mac/README.md), [USB link](../ports/fajita/companion_link.py), [MyDocs](../ports/fajita/mydocs.h) | [Companion](../ports/fajita/tests/test_companion.py), [MyDocs](../ports/fajita/tests/test_mydocs.py) |

## Adapting another feature

Start with the [original job, D-Bus owner, plugin and consumer](../ports/fajita/services.md#work-up-from-the-device). For example, follow a brightness change from Settings through MCE to the panel. Check the driver before changing a user-space adapter. Document any missing interface, its caller and the smallest behavior that caller needs. Preserve the original application, artwork and policy.

[PR1.3 file selection](../core/pr13/retail.py), [panel geometry](../adapters/display/geometry.rs), [contacts and mtev](../adapters/input/mod.rs), [host scratch storage](../tools/host/host_work.py) and [ARM32 startup](../common/armel/start-armel-libc.S) are shared across ports. The 6T and Ace 3 supply their own panel dimensions, hardware I/O and boot profiles. See the [layering plan](layering.md) for the next steps and the [OnePlus 6 and 6T comparison](porting.md) for board research.

The [graphics build profile](../adapters/graphics/bridge.py) selects GBM or a surfaceless EGL pbuffer. Both ports link the [ARM32 GLES client](../adapters/graphics/gles-client.c) and [EGL window adapter](../adapters/graphics/egl-window.c) against the same private Rust archive. Both use the [worker's dispatch and startup checks](../adapters/graphics/gles-worker.c). Rust manages [window lifetime](../adapters/graphics/backend.rs). The 6T supplies its own [Xorg front-buffer bindings](../ports/fajita/screen_gbm.h).
