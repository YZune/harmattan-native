# OnePlus Ace 3 · astonc

[简体中文](README.zh-CN.md) · [Porting guide](../../docs/porting.md) · [Supported hardware](../../STATUS.md)

**The original PR1.3 desktop ran on one Chinese 12 GB PJE110 from RAM on Linux 7.3.9.** Xorg and QtGui drove the AA551. The owner swiped from Calculator to Home using the S3910, original mtev, mcompositor and Nokia Swipe. That softpipe run showed visible steps. Two later Adreno 740 replays passed the original desktop and edge-return checks. Every desktop test returned directly to bootloader Fastboot with both slots unchanged.

**Current boot path · 2027-01-01.** The same PJE110 runs Android 17 build `PJE110_17.0.1.200(CN01)` in slot B. Classic Fastboot was restored by flashing the official Android 16 `abl` and `engineering_cdt` to slot B. It enumerates again and has run three fresh Linux 7.3.9 RAM images that all returned to Fastboot. Slot A remains marked unbootable.

Only the 6T is supported. Keep its images, pairing records and boot procedures separate. Neither `sh start` nor `scripts/fajita.py` targets the Ace 3.

## On-device RAM boot · 2026-12-27

The bootloader accepted an Android v4 image through a single `fastboot boot` request. No partition was flashed, no slot was switched and no boot was marked successful. A USB self-test summary appeared about 2.8 seconds after the request. After reconnecting the cable at the same port, the Mac received two byte-identical ACM reports matching the summary.

| Check | Result on this phone |
| --- | --- |
| Running kernel | `7.3.9-astonc-ram`, 4 KiB pages, CPUs 0–7 online, `aarch32_el0=0-2,5-6` |
| Native execution | An [ARM64](../fajita/arm64.S) process executed an [ARMv7](../fajita/armv7.S) program. Both output markers and the exit status matched. Creation and removal of a private 4 KiB SysV shared memory segment succeeded. |
| Bootloader memory map | All eight `reg` tuples, including one zero-length placeholder, matched `_12G` byte for byte. The addresses, lengths and `no-map` flags of all 43 non-empty fixed reservations matched both public 23801 examples. The firmware marked 39 as `no-map`. The FDT header reservation table was empty. |
| Display selection | The boot arguments and Iris primary selector both contained AA551. The primary light-up reference pointed to the Iris7P AA551 P 3 A0004 node. The panel had a 1264 × 2780 DSC command mode. |
| Automatic return | Userspace requested a restart after a 75-second window. Three Android uptime samples place the next stock kernel start about 81.4 seconds after the bootloader acknowledgement. After the owner unlocked and reconnected the phone, ADB confirmed the original slot A, build and hardware observations. |

The first three trials confirmed only bootloader acknowledgements and subsequent returns. Enabling the PSCI CPU idle power domains and restoring normal device dependency ordering preceded the first successful self-test on trial four. Trial five delivered the complete serial reports. No failure trace identifies a single change as the cause.

**Host simulation.** A diskless QEMU ARM64 guest used a virtual board and a serial console. With the byte-identical initramfs it restarted after 75.8 seconds. It also rejected an incompatible firmware tree before PID 1. In a separate test with a sleeping PID 1 that never invoked reboot, the kernel timer reset the guest after 105.7 seconds. These fallback tests ran only in the VM.

## Original PR1.3 runtime and AA551 · 2026-12-27

**Runtime first.** Linux 7.3.9 ran the [ARM32 probe](../fajita/qt-smoke.c) natively as an unprivileged user. The [loader checks](pr13.rs) used `--verify` and `--list` to validate the ELF and dependency paths. Running libc directly reported glibc 2.10.1. Normal interpreter startup returned a four-byte pointer size and QtCore 4.7.4. A worker thread started and joined. The Qt event loop exited with status zero after exactly 120 ms on a 120 ms timer. The Mac received two identical reports. Stock Android returned on slot A. This first test stopped at QtCore.

**Internal display next.** The first two trials produced no `/dev/dri/card0`. The second captured a translation fault on SM8550 display stream `0x1c00`. The display build alone backports [Linux IOMMU change aa7466a0f119](https://git.kernel.org/iommu/c/aa7466a0f119). The bootloader splash keeps its initial address mapping until MSM attaches a paging domain. Other devices retain the strict DMA policy. The [Rust probe](aa551.rs) checks the SMMU, display group and paging attachment before drawing a single CPU-rendered frame of red, green, blue and white vertical bars. This pattern serves only as a display diagnostic. Record the controller readback and the owner's observations separately.

**Display initialization.** The built-in display driver can run before the display power domain is available. The trial waits for PID 1 to verify the clock, interconnect and SMMU providers and the original runtime before requesting the display probe. A missing state creation callback in the AA551 bridge also stopped initialization. [The verifier](ram_image.py) now compares the creation, duplication and destruction callbacks in the linked image with the MSM DSI bridge. The display-only configuration uses `msm.separate_gpu_kms=1`. Opening the KMS device creates its file context without requesting Adreno firmware. The verifier checks that the combined and display-only drivers have distinct open callbacks.

**Observed frame.** Two matching reports reached the Mac about 5.5 seconds after the boot request. The controller read back the submitted framebuffer and the requested 1264 × 2780 mode. The panel driver selected the 60 Hz command sequence. The owner independently confirmed four stable bars, red, green, blue and white from left to right. The phone returned directly to bootloader Fastboot after about 99 seconds, with both slots unchanged. After removing the temporary kernel tracing, a repeat produced two matching reports in about 5.2 seconds and returned to Fastboot in 98.5 seconds. Only device reports were collected on the repeat. Both runs used a static test pattern. Physical refresh, input and the PR1.3 desktop need separate tests.

## Xorg, QtGui and single-finger input · 2026-12-27 to 28

**Display without touch.** The original Xorg 1.9.5 and a QtGui 4.7.4 test client ran as separate ARM32 processes. The client decoded the original N9 Blue lights wallpaper and read back all 854 × 480 pixels from the X root. The RGB32 checksum matched the virtual board. The owner confirmed a stable, centred portrait image on the AA551. The phone returned to bootloader Fastboot after 100.3 seconds.

**Physical input.** A first run found the S3910 but the owner missed the input window. Both reports contained zero input frames and failed verification. A new build counted the sensor interrupts and reported when input was ready. The owner confirmed dragging and tapping, including extra touches. Two matching USB reports arrived after 20.8 seconds. The phone returned to Fastboot after 96.8 seconds. The active slot, both sets of flags and both retry counts were unchanged. No partitions were flashed.

| Observation on the phone | Result |
| --- | --- |
| S3910 interrupt count during observation | 256 |
| Physical evdev reports | 218, with one simultaneous contact at most |
| Events forwarded to mtev | 4 presses, 180 moves, 4 releases |
| Spontaneous mouse events in Qt | 4 presses, 184 moves, 4 releases |
| Largest coordinate difference after translation | 0 logical pixels |
| Largest displacement along either axis during a drag | 279 logical pixels |

Qt can deliver repeated positions or merge motion. The [comparison](routing.rs) checks both endpoints and the order of the positions delivered within each contact. The difference measures the translated input against Qt. The wallpaper stays still while testing. Digitizer accuracy, physical multitouch, refresh rate and GPU acceleration need separate measurements.

**Host simulation.** A separate diskless ARM64 virtual machine exercised the original Xorg, mtev and QtGui with 28 synthetic input frames. Two presses and two releases reached Qt. A changed root checksum failed the display check. The physical touch profile contains no input replay fixture.

Two further simulations covered the black margins and concurrent contacts. Four taps confined to the margins produced no Qt presses. Drags entering from opposite margins began at the correct X root corners. With slots 0 and 9 active together, the primary pointer reached Qt. All three input simulations had zero coordinate difference. The Qt observer checks only the primary pointer.

## Continuous refresh and original Home · 2026-12-28

**AA551 page flips.** The original Maps calibration GIF ran in a PR1.3 Qt `QMovie` over the N9 wallpaper. The [reader](xroot.rs) captures the X root. The [display adapter](flip.rs) draws only to the inactive XRGB8888 page and checks the matching DRM event, vblank order and active CRTC before reading the page. The [movie check](live.rs) tracks all 35 positions in order, including two identical frames at different positions. It compares the changed area with the X root on every flip.

On the phone, 438 consecutive flips took 34.949 s from the first event to the last. No frame skipped or changed order. The longest interval was 90 ms for a nominal 80 ms per frame. This measures the animation cadence. The panel command selects 60 Hz. Tearing, visible flicker and the physical refresh frequency still need independent observation.

**Original desktop.** A separate RAM session reached the Chinese Blanco launcher 13.116 s after the boot request. The [session check](session.rs) found the original `mcompositor`, `libmcompositor.so.1`, QtOpenGL and Nokia’s `libnokiaswipeextension.so` in one process. It verified both X11 ownership selections, the active window, the launcher, mtev, mthemedaemon, GConf, both D-Bus instances and the separate EGL/GLES renderer. Two matching reports arrived. The [active page readback](pages.rs) matched the X root at all 409,920 logical pixel centres. The Mac also compared all 480 × 854 RGB pixels with an independent ARM virtual board capture. Bootloader Fastboot returned after 100.28 s. Both slots were unchanged.

The original `meegotouchhome` draws 21 launcher entries with the original icons, fonts and Chinese labels. The top strip is blank without sysuid. The calendar icon uses the packaged default. Most entries have no app or activation service here. The [ARM32 client](../../adapters/graphics/egl-window.c) passes the compositor’s own GLES calls to the [ARM64 worker](../../adapters/graphics/gles-worker.c). The baseline uses Mesa 25.2.7 softpipe on the CPU. [Rust](../../adapters/graphics/readback.rs) converts the pbuffer scanline order and channels. The baseline keeps Adreno disabled.

**Edge test.** In a diskless virtual machine, a simulated left-edge drag delivered through mtev moved the original Calculator across three distinct sampled positions and restored the identical launcher. The physical test uses a separate [S3910 reader](direct.rs). Only the original applications and Nokia Swipe handle gestures. The [desktop check](scene.rs) compares the 37 × 36 grid at the original swap, on the X root and on the active page. It checks the Calculator and Home endpoints in full. Two or more distinct intermediate translations and a completed contact with IRQ activity establish a functional edge return. Keep this separate from the [full motion and timing checks](../fajita/mcompositor.md#what-qualifies-as-a-pass).

**On the phone.** The first isolated replay produced eight distinct intermediate positions and restored the entire original Home frame. In a separate physical test, the owner saw Calculator follow the finger in visible steps, with no black flash, then return to Home. Four matching reports recovered from the serial stream recorded one press, 285 moves, one release and 24 distinct intermediate positions. The host missed some of the RGB transfer, so this physical run failed the complete capture check. A later uncompressed replay timed out during data transfer. Retain both failures.

**Recorded baseline.** A fresh replay used the same 700 ms stroke, cached the scaled scanlines, ran the AArch64 softpipe worker on CPU 7 and encoded the pages after motion ended. All 28 pages from Calculator to Home arrived in order with their original KMS timestamps. Nine distinct intermediate translations spanned 806 ms. The median gap between those positions was 100 ms and the longest was 123 ms. The median rotate-and-scale time was 5.2 ms. This demonstrates functional motion with visible steps. It does not establish smooth playback. All Home pixel centres matched again and the phone returned directly to bootloader Fastboot after 93.91 s.

### Check the Adreno 740 worker offline

Set `FREEDRENO` to the verified Mesa 25.2.7 Freedreno `install/usr` prefix. The same prefix used by the 6T build works here. Use the project defaults for LLVM, Rust 1.100.1, the AArch64 musl target and local Mesa inputs or set `--llvm`, `--rustc` and `--inputs`. This check requires no original media, phone or firmware.

```sh
python3.12 -B ports/astonc/gpu.py --mesa "$FREEDRENO"
```

The [offline check](gpu.py) verifies driver, header and loader digests, cross-links the FD740 worker using the [shared profile](../../adapters/graphics/bridge.py), checks ELF dependencies and GBM window calls, then prints the digest. The temporary build is removed on exit. The command creates no boot image and never accesses USB. The standalone link cannot test firmware or the render node. Without `--adreno`, `ram.py --desktop` accepts only the pinned softpipe files. The manifest records the selected renderer and shared source digests. Verify older images with their matching tools.

### Build the Adreno 740 RAM profile

Use new output directories and the original PR1.3 filesystem and headers described below. Place local copies of `a740_sqe.fw` and `gmu_gen70200.bin` from [linux-firmware](https://kernel.googlesource.com/pub/scm/linux/kernel/git/firmware/linux-firmware/+/30979b116b5c5857b72c4332db8db0ff1ca2dc08) and the [OPLUS-signed `a740_zap.mbn`](https://github.com/TheMuppets/proprietary_vendor_oneplus_sm8550-common/blob/f5bb9eb92847df50c0338f15ee331b841d17dce7/proprietary/vendor/firmware/a740_zap.mbn) together in `$FIRMWARE`. [Input checks](adreno.py) pin all three digests. The generic ZAP failed authentication on this phone. Keep firmware and images private.

```sh
python3.12 -B ports/astonc/gpu.py --build-mesa artifacts/astonc-fd740-01
python3.12 -B ports/astonc/ram.py --rootfs "$ROOTFS" --panel --return-fastboot \
  --xorg --headers "$HEADERS" --edge-replay --desktop artifacts/astonc-fd740-01 \
  --adreno "$FIRMWARE" --out artifacts/astonc-gpu-01
python3.12 -B ports/astonc/verify.py artifacts/astonc-gpu-01 --rootfs "$ROOTFS"
```

These are offline steps. A phone run requires a separate paired RAM session. The [kernel profile](adreno.py) enables GPUCC, GMU, the Adreno SMMU and devfreq cooling. A small guard in the staged Linux probe defers binding until PID 1 requests it after the return target and AA551 modeset have been checked. [Rust](adreno.rs) checks the driver, device number and MSM chip ID `0x43050a01`. Only the worker inherits the render descriptor. It must report `FD740` and pass the test frame before the desktop starts. GBM uses linear copies with Xorg buffer sharing disabled.

Use the Ace 3 Mesa build for RAM. On this device the stock sampler truncated interpolated texture coordinates and shifted some edge colours by one or two levels. [The build](gpu.py) selects nearest-even coordinate rounding on A7xx. It leaves the 6T prefix, compositor, gesture thresholds, timings and reference pixels unchanged.

### Adreno 740 on the phone · 2026-12-28

Two separate Linux 7.3.9 RAM builds passed `verify.py --rootfs "$ROOTFS" --run "$RUN"` with the matching image directory. Both verified the MSM node and FD740 test frame, then the original PR1.3 Xorg, mcompositor with Nokia Swipe, meegotouchhome and Calculator. The full launcher RGB readbacks matched the software baseline byte for byte. The original Calculator and returned Home passed the full logical pixel checks. The phone returned to bootloader Fastboot after 98.16 and 96.50 seconds with both slots unchanged.

[The same 700 ms mtev replay](tests/edge.rs) ran on the phone for each row. [The host](edge_report.py) reconstructs every recorded XRGB page and checks both endpoints and the sampled compositor swaps. Times measure the gaps between successive distinct intermediate application positions using KMS flip timestamps. The span runs from the first such position to the last, including motion after release.

| Renderer | Pages | Positions | Span (ms) | Median gap (ms) | Longest gap (ms) | Gaps > 50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| softpipe | 28 | 9 | 806.0 | 100.1 | 123.4 | 8 / 8 |
| FD740 · 1 | 52 | 49 | 827.7 | 15.0 | 40.4 | 0 / 48 |
| FD740 · 2 | 53 | 50 | 867.3 | 20.4 | 37.1 | 0 / 49 |

Both GPU runs advanced monotonically. Each had one gap over 33.33 ms. The higher update rate does not establish a locked 60 fps, optical panel timing, physical touch latency or full motion acceptance. X root readback, rotation and scaling still use the CPU.

Keep the earlier failures separate. A skipped root could leave a stale signature, so [the observer](scene.rs) now caches the pixels and signature together. The first fast replay exhausted 64 pages. FD740 can now keep 96 and still fails on overflow. The reduced kernel also failed MSM cooling registration. Enabling `DEVFREQ_THERMAL` fixed that error with all DRM checks intact. Sustained thermal behaviour remains untested.

**Separate hands-on test.** With FD740, physical S3910 input and the original mtev and Nokia Swipe, the owner found the Calculator drag smooth and responsive. The phone recorded 32 intermediate positions over 499 ms with a longest KMS gap of 34.1 ms. The original Home returned and its RGB readback matched the reference. These intervals do not measure touch-to-display latency.

The longer manual session failed after that return. After 422 accepted flips the active framebuffer check succeeded, then [the flip event check](flip.rs) rejected the next receipt (desktop stage 45, error 1015). The report does not identify the rejected field. Preserve the failure separately from both automated passes. The extended session and higher input report limit were local to this test. The normal RAM timeouts are unchanged.

### Repeated DRM events after Home

On Linux 7.3.9 the MSM DPU completes a flip with `drm_crtc_send_vblank_event()`, which reads the last recorded vblank counter and time. Two distinct submissions can therefore receive the same pair. The [Rust adapter](flip.rs) now distinguishes a repeated pair (stage 45, error 1511) from a regression, bad event header, cookie, CRTC or microsecond field. The old 1015 report cannot prove which field failed in the manual session.

After the first flip, use an absolute `DRM_IOCTL_WAIT_VBLANK` for the previous accepted sequence plus one, including 32-bit wrap. Use the selected index in the DRM resource list for the wait and the CRTC object ID for the flip. If the counter has already advanced, the wait returns immediately. A failed wait or stale reply stops the desktop at stage 49. Only a valid flip event and matching active page can advance the clock. The wait never substitutes for a receipt.

Two diagnostic builds added load for up to 19 seconds after the normal Calculator return. Redrawing Home with full pixel checks passed 708 flips. Reusing the two verified Home buffers on unchanged reads with extra page samples triggered 1511 on flip 98 without launching Settings. The cookie, CRTC and active framebuffer matched. With the wait enabled, the same rapid submissions passed 1,876 flips. Counts include the desktop and swipe. These additional submissions are confined to the diagnostic builds and cannot measure panel refresh rate.

### Phase 2 device recheck

Two fresh RAM images used the same source tree `49a9921b8e74` before the acceptance notes. Both ran the standard 700 ms replay without additional submissions. Each passed `verify.py` with the original filesystem and the matching run directory. The FD740 test frame passed, and [process and library checks](session.rs) confirmed PR1.3 Xorg with mtev, mcompositor with Nokia Swipe, Home and Calculator. The desktop payload and the full Home RGB readback matched the pre-move GPU baseline byte for byte. The two endpoints matched and the intermediate positions advanced monotonically.

| Run | Flips | Replay pages | Positions | Span (ms) | Median gap (ms) | Longest gap (ms) | Gaps > 50 ms | Fastboot return (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 101 | 50 | 48 | 846.7 | 17.6 | 34.5 | 0 / 47 | 98.12 |
| 2 | 102 | 50 | 48 | 875.0 | 19.5 | 51.4 | 1 / 47 | 96.16 |

The first two intermediate positions in run 2 were 51.4 ms apart. For the second page, CPU painting took 22.8 ms and the wait and flip together took 1.0 ms. Keep this sample in the results. A sustained 60 fps remains unverified. Both slots were unchanged. These checks cover automated motion and flip ordering on the Ace 3. The earlier hands-on result remains separate. The extended physical session was not repeated.

## Repeat the host checks

Run from the repository root. The first two commands need only Python 3.12+. The survey defaults to a plan and does not invoke ADB.

```sh
python3.12 -B -m unittest discover -s ports/astonc/tests -v
python3.12 -B ports/astonc/survey.py
```

For the compile check, use the [locked 7.3.9 sources and host tools](../fajita/linux739.md#reproduce-offline). The defaults are `extracted/quickstart/inputs/kernel` and `extracted/quickstart/tools`. Override them with `--inputs` and `--tools` if needed. The latter contains `llvm/bin` and `make-4.4.1/make`. On macOS the default `--openssl` prefix is `/opt/homebrew/opt/openssl@3`.

Supply a local checkout of [Quiet-of-far/aston-mainline at 7bea433ed7af](https://github.com/Quiet-of-far/aston-mainline/tree/7bea433ed7afb882038233bc6bc161357e9fabf8) with `--source`, or place the eight files in [SOURCES](reference.py) under `downloads/public/astonc-7bea433ed7af/`, preserving relative paths. Retain the upstream notices. No downloads, original media, phone firmware or Android SDK are needed by this check.

```sh
python3.12 -B ports/astonc/check.py
python3.12 -B scripts/scratch.py check
```

[check.py](check.py) validates the SHA-256 pins, extracts the kernel in managed scratch storage and applies the two stable updates before any 6T board edits. It resolves the ARM64 configuration, compiles three reduced device trees and 17 objects including both ELF loaders, and checks the combined touch driver. Scratch files are removed on exit. This checks selected interfaces only. It produces no boot image, linked kernel or installable modules.

## Build the RAM diagnostic offline

Use the same kernel inputs and tools as the comparison above, plus Rust 1.100.1 with the `aarch64-unknown-linux-musl` standard library. The default compiler path is `local/rust-1.100.1/bin/rustc`. Select a different installation with `--rustc`. Use a fresh output directory for every run. Each image has a new run tag. Keep it and the manifest private.

```sh
python3.12 -B ports/astonc/ram.py --out artifacts/astonc-probe-01
python3.12 -B ports/astonc/verify.py artifacts/astonc-probe-01
python3.12 -B scripts/scratch.py check
```

- [ram.py](ram.py) builds a 4 KiB ARM64 kernel from the locked 7.3.9 baseline. It removes the legacy SDM845 load offset, compiles a restricted board and checks the USB power and clock path. The PSCI cluster power domain supplies the RPMh controller. All profiles omit block devices, loadable modules, IP networking, radios, remote processors and USB host mode. Display, touch and Adreno default to off.
- [handoff.rs](handoff.rs) reads the bootloader FDT in RAM and edits only the separate board template. [platform.h](platform.h) binds it before Linux scans memory. The template, enforced command line and built-in initramfs exclude vendor FDT device bindings, external boot arguments and external init programs. An early rejection requests a PSCI reset. A separate 105-second reset timer starts once kernel timers are available. Neither mechanism can guarantee recovery from a hang before it runs.
- [init.rs](init.rs) mounts only virtual filesystems, reads the running release, page size and CPU masks, runs the two ELF probes, checks a private SysV segment, and offers a fixed report over a USB ACM function. It provides no shell, command input or USB networking. After the observation window the diagnostic requests the reboot target selected at build time.
- [verify.py](verify.py) checks the [Android v4 container](https://source.android.com/docs/core/architecture/bootloader/boot-image-header), Linux header, embedded configuration, exact board and archive locations, static ELF headers and source and output digests. The base archive has only the two assembly probes and PID 1. The optional PR1.3 profile also checks the dynamic ARM32 probe and its original dependencies. Use the matching source revision. Use only trusted local builds. The manifest checks consistency.
- [ram_report.py](ram_report.py) checks the stock and bootloader observations, physical USB path and one-use image tag. Select only the unique ACM port under that device. Require two complete, matching pairs of summaries and detailed reports. A bootloader acknowledgement or a reboot delay alone cannot demonstrate a working kernel.

These commands do not contact the phone. The tested hardware procedure uses a separate single-use request for the identified device. Do not run 6T tools on it. Never infer a healthy fallback from slot B or write these images to a partition.

Add `--run <observations>` to the verification command to recheck matching private records. For an Android return the directory contains the before and after surveys `android.json` and `return.json`, power readings in `power.json`, the bootloader acknowledgement in `ack.json`, repeated slot checks in `bootloader.json`, the one-use image record `used.json`, the USB identity digest and product in `descriptor.json`, the paired results `report.json` and the session entry, same-port check and return/survey outcome in `start.json`. A run that started in Fastboot also contains `previous-bootloader.json`; the verifier checks that record and its slots for either return target. The verifier reconstructs the serial message from parsed values and compares its digest with the saved digest. It also compares the reservation digest derived from both public examples. Encode each address and length as big-endian 64-bit integers followed by a one-byte `no-map` flag, sort and concatenate the records, then compute SHA-256. An offline replay checks internal consistency only.

## Original Xorg and QtGui

Add `--panel --return-fastboot --xorg --headers <sdk-headers>` to the PR1.3 build. Restore the full set of headers from the verified offline SDK using [sdk_headers.py](../fajita/sdk_headers.py). Supply the pinned `xorg/` and `packages/` directories next to the kernel inputs. This profile enables local Unix sockets and keeps the 32 MiB image bound. Verification compares the embedded gzip initramfs, the separate archive and both v4 payloads.

The [builder](gui.py) reads the original Xorg 1.9.5, XKB rules, xkbcomp, QtGui 4.7.4 and JPEG plugin. It reuses the pinned Xorg memory display driver. Only a temporary linker input needs the QtGui section-header correction. The runtime library matches the factory file byte for byte. Xorg requests the default keyboard map through `popen`. The `/bin/sh` link points to a launcher accepting just that fixed request without interpreting any other commands.

The [ARM test client](qt-gui.cpp) shows the N9 Blue lights wallpaper in a stock QLabel and reads the X root back through Qt. The [Rust adapter](gui.rs) checks the two process identities, executable mappings, server release, XInput extension, depth 24, window size and all 854 × 480 RGB32 pixels before requesting a modeset. The portrait image fits the panel with black margins above and below. Visibility needs a separate human check. This test does not start a window manager, Nokia Swipe or the desktop.

### Add the S3910 input path

Use a new output directory for each build. Set `ROOTFS` to the locked original `retail-rootfs.ext4` and `HEADERS` to the directory restored by the SDK tool. These commands are offline. Confirm the visible Qt window on the phone before trying the second image.

```sh
python3.12 -B ports/fajita/sdk_headers.py --check "$HEADERS"
python3.12 -B ports/astonc/ram.py --rootfs "$ROOTFS" --panel --return-fastboot \
  --xorg --headers "$HEADERS" --out artifacts/astonc-xorg-01
python3.12 -B ports/astonc/verify.py artifacts/astonc-xorg-01 --rootfs "$ROOTFS"
python3.12 -B ports/astonc/ram.py --rootfs "$ROOTFS" --panel --return-fastboot \
  --xorg --headers "$HEADERS" --touch --out artifacts/astonc-touch-01
python3.12 -B ports/astonc/verify.py artifacts/astonc-touch-01 --rootfs "$ROOTFS"
python3.12 -B scripts/scratch.py check
```

With `--touch`, [touch_hw.py](touch_hw.py) stages the pinned community Synaptics TCM2 C driver in scratch. Its kernel callbacks handle SPI, power, interrupts and input slots. The build disables firmware update and testing interfaces. Only PID 1 may request the S3910 probe, after the original runtime, X root and AA551 modeset pass. The display-only image omits both the sensor and mtev.

The [Rust adapter](input.rs) checks the SPI4 device path, driver, direct-touch property and inclusive evdev ranges. It maps the ten physical slots through the [shared contact tracker](../../adapters/input/contacts.rs) and emits type A events on `/dev/input/pr13-touch`. Xorg must load the original mtev module and open this translated input. The [Qt client](qt-gui.cpp) observes events without consuming them. The handset keeps individual coordinates in RAM and returns only aggregate results.

When the input path is ready, drag one finger across the wallpaper for roughly two seconds, lift and tap the centre. The observation lasts up to 51 seconds. It can finish early after two complete contacts. The [report check](ram_report.py) requires S3910 interrupt activity, physical input, matched presses and releases, and motion of at least 24 logical pixels with at most one pixel of position error. These thresholds apply only to the diagnostic. The normal exit target is bootloader Fastboot for both images.

### Continuous animation and desktop profiles

Use `--refresh` with `--xorg` and no `--touch` to run just the original Maps GIF. The remaining examples use the locked Mesa and package inputs next to `kernel/`, the Meson and Ninja environment used by the [renderer build](../fajita/mcompositor.md), and Rust with both `aarch64-unknown-linux-musl` and `armv7-unknown-linux-gnueabihf`. Use the locked `llvm-readelf` on PATH when comparing the desktop with the original root filesystem. Keep the Mesa prefix for reuse.

```sh
python3.12 -B ports/astonc/softpipe.py --out artifacts/astonc-mesa-01
python3.12 -B ports/astonc/ram.py --rootfs "$ROOTFS" --panel --return-fastboot \
  --xorg --headers "$HEADERS" --touch --desktop artifacts/astonc-mesa-01 \
  --out artifacts/astonc-home-01
PATH="$PWD/extracted/quickstart/tools/llvm/bin:$PATH" \
  python3.12 -B ports/astonc/verify.py artifacts/astonc-home-01 --rootfs "$ROOTFS"
python3.12 -B scripts/scratch.py check
```

- The example waits on the original launcher. To test one finger, add `--swipe-test` and choose a fresh directory. The test starts the original Calculator after six seconds on Home. Start at the far left edge near mid-height, drag right across most of the display and lift. No host input is accepted.
- For an unattended test, replace `--touch` with `--edge-replay`. This separate kernel omits the physical touchscreen and SPI controller. A [fixed 700 ms stroke](tests/edge.rs) follows the 6T motion test through the same slot translator and mtev. Its report has a distinct code and requires zero hardware interrupts. Never count it as physical input.
- The boot image still fits the 32 MiB limit. [The packer](desktop_pack.py) puts paths, modes, lengths and two SHA-256 digests in the initramfs. `desktop.z` contains only compressed bytes for this build. Keep both outputs and all original files private.
- In a separately authorized RAM session, the host checks the device, location, unique ACM interface and image first. [Transfer](desktop_report.py) accepts only the matching tag, length and digest. Send the validated supplement at most once on this connection. The [receiver](supplement.rs) waits up to 28 s. The [ARM32 helper](inflate.rs) verifies both digests, with bounded expansion, before any additional file is created in RAM. There is no remote command or path input.
- Save `upload.json` with the byte count and digest and `home.rgb` with the 854 ordered RGB rows next to the other private observations. [Verification](verify.py) requires the receipt, identical reference pixels, two complete reports and the same bootloader and A/B state on return.
- Only `--edge-replay` saves `edge.acm`. Preserve the ordered `ASTONC-PAGE` and `ASTONC-X` lines with their terminating line feeds. [Capture](tests/capture.rs) stores up to 64 consecutive XRGB pages for softpipe or 96 for FD740 and encodes them after the animation. [The host](edge_report.py) checks the run tag, span lengths, every reconstructed page signature, matched swap samples, KMS sequence and timestamps and both endpoints. A gap, truncated transfer or capture on a physical input profile fails verification.

## Stable USB identity and return target

[usb_identity.py](usb_identity.py) generates a random identifier on the host in `artifacts/astonc-local/usb-id`. The directory uses mode `0700` and the file uses `0600`. Reuse it across builds for one phone. The product stays `Harmattan Ace 3 RAM`. Select a separate `--usb-dir` for each additional handset. Keep the file private and local. It contains no Android serial number. Each image carries a fresh tag in both `ASTONC-STATUS` and the detailed record. The host checks the path and the identity digest in the manifest. A first connection, a lost profile or [Mac accessory settings](https://support.apple.com/en-us/102282) can still cause a prompt.

The default normal exit returns to stock Android. [adb_return.py](adb_return.py) follows the authorized phone on the original USB path in the foreground. It distinguishes missing USB, waiting for ADB, booting and boot completion. Only a continuously offline USB transport is eligible for a single targeted reconnect. ADB cannot reconnect to an absent USB device. This phone sometimes needed a cable reconnect on its return to Android. In nine subsequent runs with the same approved accessory, ACM appeared within 0.33 s of USB detection.

For successive diagnostics add `--return-fastboot` to the build. PID 1 requests `bootloader` through `RESTART2`. The PMK8550 device tree in 7.3.9 and the [OnePlus reboot driver](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8550/blob/15a0e25e0dda3be945dce068b8f9457b812fb267/drivers/power/reset/qcom-reboot-reason.c) agree on the mode. Only bits 1–7 of the PMIC reboot reason byte carry this request. No block device or partition write path is present. Stop at bootloader Fastboot. No slot switching, marking successful or automatic next boot. For the display test, the kernel sets and reads back this one-boot reason before probing the display. One normal exit took about 87 seconds to reach Fastboot. Early resets during display initialization also reached Fastboot in about 17–20 seconds. A reset before the request can still return to stock.

For a Fastboot return, `android.json` and `power.json` preserve the original stock survey from the start of the session. `start.json` distinguishes Android and bootloader entry. Use `return-bootloader.json` in place of `return.json`. A run starting in Fastboot also checks `previous-bootloader.json`, whichever target it returns to. Recheck the bootloader type, model, voltage, battery status, partition sizes, both slots and retry counts before and after every run. The Android temperature reading applies only to the beginning of the session.

### Linux host capture

The 2027-01-01 offline builds and three post-restore RAM sessions ran on Linux x86_64. The `verify.py --run` records are platform-independent; `adb_return.py` and its accessory prompts remain macOS-only.

On Linux the RAM accessory enumerates with `idVendor 1d6b`, `idProduct 0104`, the product from [usb_identity.py](usb_identity.py) and one `/dev/ttyACM*` node. The default node permissions allow only `dialout`. An owner who authorizes the accessory can add a rule scoped to these IDs (adjust the group for the host). The port tag keeps ModemManager from probing the serial node:

```sh
sudo tee /etc/udev/rules.d/99-astonc-ram.rules >/dev/null <<'EOF'
SUBSYSTEM=="tty", ATTRS{idVendor}=="1d6b", ATTRS{idProduct}=="0104", ENV{ID_MM_PORT_IGNORE}="1", GROUP="plugdev", MODE="0660", TAG+="uaccess"
EOF
sudo udevadm control --reload-rules
```

Use [linux_session.py](linux_session.py) in stock Android with one authorized phone and `adb` and `fastboot` on `PATH`:

```sh
python3.12 -B ports/astonc/linux_session.py <IMAGE> <OBSERVATIONS> \
  [--rootfs <RETAIL_ROOTFS>] [--timeout 140]
```

The tool verifies the image before touching USB, requires one authorized device on the same USB path in Android, classic Fastboot and the RAM accessory, [surveys](survey.py) the stock system, captures the raw serial stream, sends `desktop.z` once only after the exact `ASTONC-PACK` request, and writes the observation files described above. It supports both targets: `return_to: bootloader` checks the returned slot flags and retry counts and then returns to Android, otherwise it waits for stock Android and writes `return.json`; both targets recheck the original USB path after returning to Android. The serial capture timeout does not shorten the normal return wait: classic Fastboot is awaited until at least 110 seconds after the boot attempt ends. The bootloader-switch ADB command is skipped when the remaining transition budget is already exhausted, otherwise it is limited by the remaining time; the Android reboot and every Fastboot command after device discovery target the confirmed serial, and both Fastboot entries recheck that serial and USB path. Even while Android reports a non-ready state, any provided serial, USB path and product fields are compared before waiting. On Android return, partial ADB identity fields are awaited while the serial and USB path match; a known conflict stops immediately. Every known RAM accessory USB path, product name and serial digest is checked as soon as its field is available; missing fields are awaited only while all known fields still match the original handset, and a confirmed conflict stops immediately without authorization for later commands. The direct Android return records its confirmation deadline before waiting, and recovery reuses that deadline, so an interruption during the wait does not shorten it. Fastboot query output with a nonzero exit status or `FAILED` is rejected, as is a Fastboot device listing that exits nonzero. Before changing device state, the tool requires both `adb` and `fastboot` on `PATH`, validates any existing registry directory including write and traverse permission and a private create-and-remove probe so read-only mounts fail before device access, and holds an exclusive session lock at `artifacts/astonc-local/session.lock` through the normal return or recovery. A second session exits during preflight without sending a device command, regardless of its image tag. The resolved image directory is fixed at session start and the boot image digest is rechecked before loading. Before the boot request it atomically records the image tag under `artifacts/astonc-local/used/` (directory `0700`, files `0600`) relative to the repository root, not the current working directory, so the same image cannot be requested again from another observation directory or working directory; an owned real directory is required and symlinks are rejected without changing their target. Keep this registry private. Before booting it reads the slot fields twice and requires the Fastboot current slot to match the Android survey. After a failure beyond the bootloader transition it waits through the guest's 75-second window (110 seconds from the end of the boot attempt), returns only the confirmed original serial and USB path from classic Fastboot with `is-userspace` read back as `no`, and records the outcome in `recovery.json`; an unconfirmed recovery command is recorded as unknown without replacing the original error. If recovery begins after the bootloader switch request but before the first classic Fastboot observation, a still-ready Android is not accepted immediately: the tool waits for it to leave or for the bootloader transition deadline, then confirms the presented Android state. A failed Android query or incomplete identity observation is treated as unknown, not as confirmed offline, and is retried until the deadline. The normal return reboot and recovery share one attempt state: the return reboot subprocess receives the remaining returned-Fastboot stage time and at most 20 seconds, a late or timed-out completion stays unknown, and a timeout, interruption or nonzero result never causes a second `fastboot reboot`; with an unknown result the tool only waits for and records the actual device state. Direct Android return has a 180-second readiness window; once readiness is confirmed, the final read-only stock survey uses an independent 12-second budget, records its outcome separately from the return, and must still pass verification. SIGHUP and SIGTERM enter the same bounded recovery after device state has changed and exit with status 128 plus the signal number; before that transition they send no device command. A first Ctrl+C or other interruption after device state has changed enters the same bounded recovery; a first interrupt inside recovery is deferred so it keeps current progress and does not repeat a reboot request. It does not end the Android confirmation window, which continues until the device returns or the deadline expires, then records and prints the result and propagates the interruption with the original failure attached. The recovery notice uses an unbuffered write, so a failed terminal write or interpreter-exit flush does not replace the original error or signal exit code. Serial retries are bound to the already verified accessory path, product and serial digest. Preflight failures send no Fastboot command. It then runs the same offline record check as `verify.py --run`. Opening the ACM port can clip a report line; the tool resynchronizes on later lines only until the first complete report is found, then strictly validates the second report, including its tag. It does not flash, switch slots, retry a RAM boot or accept multiple devices. `--rootfs` adds the original PR1.3 filesystem check; with either mode, rerun `verify.py --rootfs ... --run ...` if that check was skipped. The observation directory must be fresh and outside scratch storage. The command uses the manifest verified by the session for its final rootfs reminder even if the original image link changed or disappeared.

### Session states and recovery

The session control layer uses one explicit state machine for normal execution, failure recovery and cancellation. Device queries return explicit observations (`unknown`, `conflict`, `reconnecting`, `identifying`, `offline`, `booting`, `ready`; classic Fastboot `ready`, `absent`, `pending`, `expired`, `userspace`, `wrong`, `unknown`), and the session decides whether a stage may advance. A reconnecting or identifying device is not confirmed offline; only an empty successful ADB listing or a confirmed classic Fastboot device proves the original Android left. Fastboot may be queried while Android is reconnecting or absent, independently of that proof.

Every stage records one absolute deadline when it is entered. Normal waits, cancellation and recovery compute remaining time from that stored value, so another path cannot restart or shorten it. Deadlines govern both command initiation and acceptance of completion. Every child process sharing a stage deadline receives the remaining stage time as its subprocess timeout, and the clock is read again after it returns; a result that completes after the deadline is treated as expired or unknown and cannot advance the stage. The bootloader transition budget is fixed when the switch request is recorded, so the ADB child is limited to the remaining time and its duration counts against the switch; the returned-Fastboot stage records `max(entry + BOOTLOADER_TIMEOUT, boot end + RAM_RETURN_TIMEOUT)`. The return reboot child receives `min(RETURN_REBOOT_TIMEOUT, remaining)` (at most 20 seconds) and opens one Android confirmation window from the same pre-send clock sample; it restarts that window only after an in-deadline success. A late, timed-out or failed return reboot keeps its attempted flag, is never resent, and leaves only the device's actual return to be observed. `wait_classic_fastboot` and recovery both read `observe_fastboot`: `absent` and `pending` wait, `wrong` and `unknown` stop, `userspace` records `wrong_mode` and stops, and `ready` advances.

Stage fields and their deadlines or entry flags are prepared before the stage is changed, so an interruption at a transition boundary leaves the previous complete stage. Recovery entry also supplies a bounded fallback deadline if the stored stage lacks one. Each blocking Fastboot query is limited by the remaining stage time, and the clock is read again after it returns; a `ready` or `pending` result that arrives after the deadline never advances the stage or sends a boot or reboot command. A confirmed identity conflict stores a terminal `other_device` reason in the session, and a non-timeout Fastboot `unknown` stores `unconfirmed`; accessory path, product and serial-digest conflicts use the same terminal `other_device` path. One shared classifier handles complete Fastboot reads: a transient second-pass query failure leaves no terminal reason, so recovery may revalidate the original serial, USB path and classic `is-userspace=no` mode before its one return reboot; explicit `is-userspace=yes` stores terminal `wrong_mode`; and an A/B slot, retry-count, stock-slot or changed-boot-state contradiction stores terminal `slot_conflict` (or `unconfirmed` when only a non-slot boot field changed). A failed query before classic mode is first confirmed still stores terminal `unconfirmed` and sends no command. Confirmed conflicts are locked as soon as their field is read against the expected product, Android slot, legal A/B slot state or pre-boot snapshot, so a later getvar failure, interrupt or observation write error cannot clear the terminal reason; product identity mismatches are classified before other before/after boot-state changes, an explicit `slot_conflict` overrides an earlier `unconfirmed` change, and a second-pass `is-userspace=yes` replaces the final Fastboot observation with `userspace`. All terminal Fastboot mode or boot-state reasons leave the handset in Fastboot for manual confirmation, and every terminal reason forbids later device operations; later observations cannot reauthorize device operations. Returned-Fastboot slot checks pass the remaining time to every query, and the return reboot is only sent while the stored deadline remains valid. An active Android confirmation window limits each ADB device or `getprop` query by the remaining time and rechecks the deadline before and after it; the initial bootloader-switch check of a still-online Android keeps its separate rule. The final read-only stock survey has its own budget: it starts when Android readiness is confirmed, is capped at `FINAL_SURVEY_TIMEOUT` (12 seconds), passes the remaining budget to its ADB child, and rechecks it before accepting the parsed survey. A confirmed Android return is recorded separately from a failed survey, and verification still requires the stock survey, stock configuration comparison and slot consistency checks. Recovery uses the same rule when a stage has no Android confirmation window yet: a query started while the stage deadline remains uses the remaining time, while an expired deadline allows only a bounded read-only observation to record the actual state; a readiness result completed after the deadline is recorded as the actual return but never as `returned_on_time`, and a booting result after that deadline cannot open a new confirmation window, so recovery ends after the single observation.

| Stage | Entry basis | Commands allowed | Deadline and exit | Failure or cancellation |
| --- | --- | --- | --- | --- |
| Preflight | fresh observation directory, verified image and tools, unclaimed image tag, one ready stock Android, no Fastboot or RAM accessory | read-only ADB survey; no state-changing command | none | no recovery command; release the session lock and propagate |
| Request bootloader | stock survey recorded | record the attempt, then one `adb -s <serial> reboot bootloader` | `BOOTLOADER_TIMEOUT` fixed at request entry governs the whole switch; the ADB child receives the remaining time and its duration counts | recovery and normal wait use the same absolute deadline; a still-ready Android that never left becomes `already_android`; the switch is never resent; an expired deadline sends no ADB command |
| Confirm bootloader | switch requested | read-only `observe_fastboot`: `fastboot devices`, USB path and `is-userspace` queries | same fixed transition deadline; queries are capped by remaining time and rechecked on return | `absent` or `pending` waits; a wrong identity stores terminal `other_device`; explicit `is-userspace=yes` stores terminal `wrong_mode`; a non-timeout unknown query stores terminal `unconfirmed`; confirmed classic Fastboot may receive one return reboot |
| Confirm stock | classic Fastboot confirmed | read-only slot fields twice and boot image digest check; one classifier validates mode, repeated slots, the Android slot and later boot state; atomically reserve the image tag before the RAM request | transition deadline only when finding the device | same as Confirm bootloader; a transient query failure leaves recovery to revalidate the original before one return reboot; terminal `wrong_mode` or `slot_conflict` leaves the handset in Fastboot with no command |
| Request RAM | stock checks passed and tag reserved | record the attempt, then one `fastboot -s <serial> boot <boot.img>`; when it ends, record the RAM return deadline | `RAM_RETURN_TIMEOUT` from the end of the attempt | a timeout, interruption or bad acknowledgement keeps the stage at Request RAM and capture at `not_started`; recovery waits through the guest return window; the boot request is never repeated |
| Capture | RAM boot acknowledged and accessory confirmed (otherwise the stage stays Request RAM) | one serial capture with its own timeout; one validated desktop upload; each retry checks the known accessory path, product and serial digest | capture timeout, plus the RAM return deadline | capture or parse status is recorded separately; an accessory conflict stays terminal `other_device`; recovery may confirm Android return or send one return reboot after confirmed classic Fastboot |
| Return via Fastboot | image target `bootloader`, capture and report complete | read-only returned-slot checks bounded by the remaining time, then one recorded return reboot after a final deadline check | one absolute deadline fixed at stage entry: `max(entry + BOOTLOADER_TIMEOUT, boot end + RAM_RETURN_TIMEOUT)`; normal wait, cancellation and recovery use the same remaining time; slot queries receive the remaining time and are rechecked after return; the return reboot child (at most 20 seconds) uses the same pre-send sample and is rechecked after return | a recorded attempt is never repeated; a query or reboot completion crossing the deadline stops without confirmation; an unknown or failed reboot result only observes and records the device return; a slot, retry or boot-state contradiction stores terminal `slot_conflict` and stays in Fastboot, while a transient query failure may recover after revalidating the original; one Android window after the attempt |
| Return to Android | image target `android` | read-only Android wait; ADB device and `getprop` queries capped by the remaining time | one Android window recorded at stage entry; the deadline is checked before and after each query | recovery reuses that window; a late `ready` after expiry is not accepted; polling does not extend it |
| Confirm Android | original Android confirmed ready or return wait in progress | read-only stock survey and `return.json` or `start.json` | Android readiness uses the same Android window; the final read-only survey starts when readiness is confirmed, is capped at `FINAL_SURVEY_TIMEOUT` (12 seconds), and passes its remaining budget to the ADB child | a failed survey records `android_returned` with `survey=failed` and no additional device command; the stock survey, stock configuration comparison and slot consistency checks must still pass |
| Finish | evidence complete and Android confirmed | offline `verify.py` record check | none | no device command; the original error is preserved |

A failure after the bootloader switch records `recovery.json` and `failure.json`. `failure.json` contains the failed stage, the original error or signal, any terminal `stop_reason`, the capture state (`not_started`, `started`, `captured`, `parsed`), the final Android and Fastboot observations, `returned_on_time` for the confirmed Android return, `survey` (`not_started`, `started`, `succeeded`, `failed`) for the final stock survey, and the recorded command attempts. Normal Android waits and recovery record every observation through the same session path, so a failure record keeps the last observed Android state even when the confirmation deadline has already expired and recovery does not query again. A confirmed accessory or port identity conflict records `stop_reason` `other_device`; explicit userspace Fastboot records `wrong_mode`, and a slot, retry or changed boot state contradiction records `slot_conflict`, with the handset left in Fastboot and no further command sent. A RAM boot request that times out, is interrupted or receives a bad acknowledgement records stage `request_ram` and capture `not_started`. Recovery success never turns a capture failure into success; the original failure still propagates.

The earlier 2027-01-01 records were captured with a private driver. The repository tool has since completed new minimal-probe sessions on the same Android 17 slot-B phone and reproduced the verified report. Its tests need no device and run with `python3.12 -B -m unittest discover -s ports/astonc/tests`.

### Add original files and the optional internal display test

Set `ROOTFS` to the verified original `retail-rootfs.ext4`. The host needs `debugfs`, optionally located with `HARMATTAN_DEBUGFS`. [pr13.py](pr13.py) checks the filesystem against the [input lock](../fajita/inputs.json), extracts 13 runtime files and three character conversion files read-only, and checks every size and SHA-256. Keep originals, images and device records private. Use a new directory per build.

```sh
python3.12 -B ports/astonc/ram.py --rootfs "$ROOTFS" --out artifacts/astonc-runtime-01
python3.12 -B ports/astonc/verify.py artifacts/astonc-runtime-01 --rootfs "$ROOTFS"
python3.12 -B ports/astonc/ram.py --rootfs "$ROOTFS" --panel --return-fastboot --out artifacts/astonc-panel-01
python3.12 -B ports/astonc/verify.py artifacts/astonc-panel-01 --rootfs "$ROOTFS"
python3.12 -B scripts/scratch.py check
```

`--panel` requires `--rootfs`. Verify the runtime on the physical phone first. [aa551.py](aa551.py) keeps the pinned community driver and command data, exposes only the nominal 1264 × 2780 60 Hz mode and requests 640/4094 brightness. Before registering drivers the kernel checks the firmware selection, Iris reference and DSC parameters. PID 1 waits up to six seconds for USB configuration. The panel requires the serial link, the firmware checks and all five runtime checks. For a Fastboot return it also requires a matching PMIC readback. The frame lasts about 55 seconds within the 75-second restart window. Driver reports alone cannot establish visible pixels, the physical scan rate or working touch.

## How to identify the board

The [OnePlus specifications](https://www.oneplus.com/cn/ace-3/specs) list Snapdragon 8 Gen 2, Adreno 740, 12 or 16 GB RAM, a 1264 × 2780 display and USB 2.0. LineageOS distinguishes [Ace 3 / astonc / PJE110](https://github.com/LineageOS/lineage_wiki/blob/f09fc3896481b5f9c2f468c6c374b502b2806691/_data/devices/astonc.yml) from [12R / aston / CPH2585, CPH2609, CPH2611](https://github.com/LineageOS/lineage_wiki/blob/f09fc3896481b5f9c2f468c6c374b502b2806691/_data/devices/aston.yml). The [stock identity](https://github.com/LineageOS/android_device_oneplus_astonc/blob/9b66d5b8e22339329064ad14007b86ac62747cc9/properties/odm.prop) includes `OP5CF9L1`. Both vendor and community DTS filenames use `aston`. The name alone cannot identify the phone.

The [OnePlus manifest](https://github.com/OnePlusOSS/kernel_manifest/blob/9429a781afe67f89689269575937bb457ca158d2/oneplus_ace3_b.xml) refers to a moving branch. The source comparison used the following snapshots for `PJE110_16.0.3.500(CN01)`, an earlier build than the one surveyed.

| Public input | What to inspect |
| --- | --- |
| [Common kernel c94c34e8](https://github.com/OnePlusOSS/android_kernel_common_oneplus_sm8550/blob/c94c34e874e034f432839fa5e4ac2fd03c85ba34/Makefile) · [MSM kernel 15a0e25e](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8550/blob/15a0e25e0dda3be945dce068b8f9457b812fb267/arch/arm64/configs/gki_defconfig) | Linux 5.15.180, GKI `CONFIG_COMPAT=y`. Inspect the final kernel separately. |
| [Board overlays 3825cc10](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8550/tree/3825cc10940c64878b095b0fff8d85809c4c3ad2/kernel_platform/qcom/proprietary/devicetree/oplus) | Read `oplus,project-id`, `oplus,hw-id` and optional `oplus,batt_id` on each original overlay, before merging. |
| [Display](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8550/blob/3825cc10940c64878b095b0fff8d85809c4c3ad2/vendor/qcom/proprietary/display-devicetree/oplus/aston-23801-display-kalama-overlay.dtsi) · [touch](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8550/blob/3825cc10940c64878b095b0fff8d85809c4c3ad2/kernel_platform/qcom/proprietary/devicetree/oplus/tp/aston-oplus_tp-23801.dtsi) | Inspect both primary display candidates and effective status on each touch controller and its bus. |

Six vendor board overlays compiled and merged individually with a Kalama base, GPU, display and audio overlays for structural comparison. No bootloader selection was simulated.

| Project | Hardware IDs | Board overlay suffix | Battery selector |
| --- | --- | --- | --- |
| 23801 | 16, 17 | `-T0` | absent |
| 23801 | 25, 26, 33 | `-EVB` | absent |
| 23801 | 24, 32, 40 | plain / `-v2` | 0 / 1 respectively |
| 23861 | 16, 17 | `-T0` | absent |
| 23861 | 24, 32, 40 | plain | absent |

## Read-only Android results · 2026-12-27 and 2027-01-01

One PJE110 reported project 23801, Android 16 build `PJE110_16.0.5.1301(CN01)`, Linux 5.15.197, 4 KiB pages, an unlocked bootloader and active slot A. Android reported `dtb_idx=1` and `dtbo_idx=5`. Neither these indices nor the device name uniquely identify a public overlay.

- **ARM32 works on stock Android.** A 64-bit shell successfully ran the built-in ARM32 and AArch64 linkers with `--help`. Both ELF headers, exit codes and help responses matched. The kernel reports `aarch32_el0=0-2,5-6` with CPUs 0–7 online. Only CPUs 5 and 6 within the 3–6 frequency policy support ARM32. Read the eligible set on the target kernel before setting affinity.
- **Kernel requirements.** The stock configuration enables `COMPAT`, `COMPAT_BINFMT_ELF` and `KUSER_HELPERS`. It disables `DEVTMPFS`, `SYSVIPC` and `RD_XZ`. The current [init](../fajita/init.c) mounts devtmpfs and the [GLES worker](../../adapters/graphics/gles-worker.c) allocates SysV shared memory. The 7.3.9 compile check requires these options, including XZ ramdisk support. The original PR1.3 libraries ran later in the RAM test.
- **Display and touch.** Android reports 1264 × 2780 physical pixels and a 1080 × 2376 override. The single direct multitouch device reports inclusive X 0–20224, Y 0–44480 and slots 0–9. S3910 and Synaptics TCM2 modules were loaded. These are stock observations. They do not establish display or touch operation on 7.3.9.
- **Memory.** All 34 observed reserved-memory names with unit addresses occur in both public 23801 examples (plain and `-v2`). Android denied access to the actual ranges. The vendor modem node's name even differs from its `reg` start. Comparing the two vendor trees with the community `_12G` tree gives identical `reg` and `no-map` for the 20 shared region names after normalizing underscores to hyphens. The RAM diagnostic compares the actual address and length pairs independently of node names.

### Android 17 on slot B · 2027-01-01

A new read-only survey through the same USB connection reports Android 17 build `PJE110_17.0.1.200(CN01)` in active slot B. It still reports project 23801, `dtb_idx=1` and `dtbo_idx=8`. The kernel is still 5.15.197 with 4 KiB pages. CPUs 0–7, `aarch32_el0=0-2,5-6`, both ARM32 and AArch64 linkers, the 1264 × 2780 panel, the 1080 × 2376 override, touch axes, the 95 memory blocks and the same six kernel options match the earlier survey. The battery was 86%. The offline [stock check](ram_report.py) accepts either surveyed build only with its matching slot and DTBO index.

`adb reboot bootloader` left the phone absent from USB and returned to Android after about 22 seconds. A [public ColorOS 17 report](https://xdaforums.com/t/guide-fix-lost-fastboot-mode-on-ace-3-pje110-coloros-17-by-flashing-older-abl.4813538/) describes the same behaviour on this build and attributes it to abl. Fastbootd (`adb reboot fastboot`) enumerated normally. Its read-only fields were `product: ossi`, `is-userspace: yes`, current slot b, both slots successful, `slot-unbootable:a: yes`, `slot-unbootable:b: no`, `max-download-size: 0x10000000`, `battery-voltage: 4210` and the same partition sizes. It did not expose retry counts. Slot A is therefore no longer a bootable fallback on this phone. A test `fastboot boot` in fastbootd transferred its file and failed with `Unrecognized command boot`, so fastbootd cannot start a RAM image. No partition was flashed, erased or marked successful, and the active slot stayed B.

The public report restores classic Fastboot by changing abl. That recovery was later performed with explicit authorization and is recorded below. No new on-device RAM result is claimed for Android 17.

### Restore classic Fastboot · 2027-01-01

With explicit authorization, the last Android 16 build `PJE110_16.0.5.1301(CN01)`, OTA `PJE110_11.F.32_2320_202610191534`, supplied the replacement partitions. Its payload yielded `abl` (270,336 bytes, SHA-256 `0f1bf2e97c9ca3b5b392191587ddfae035f50f3f131fea51829db06257c2e342`) and `engineering_cdt` (1,048,576 bytes, SHA-256 `4ace3ed5592a3c4eb159c941d15529c6179f889668e1791ae1cdf6ff6e90bb71`); both matched the payload manifest. The matching Android 17 partitions from `PJE110_17.0.1.200(CN01)`, OTA `PJE110_11.H.21_3210_202611231131`, were retained privately for rollback: `abl` `71fd540b68ebcefb6642e33333f3daa5b5ab4efb00980bc9e2f2d668f9c53946` and `engineering_cdt` `2e5c3aadde3c8fd7f5f6e870db8e0769504dc2169e57dfc8b3a0a07b5c6e3da7`. Both builds report anti-rollback index 0 and OEM version 2.0.

In Android 17 fastbootd, only the active B slot was written with `fastboot flash abl_b` and `fastboot flash engineering_cdt_b`. Both writes succeeded. No other partition, slot table or success flag was changed. Android 17 booted from slot B. `adb reboot bootloader` then enumerated as classic Fastboot (`18d1:d00d`) after about 7 seconds. It reported `product: kalama`, `is-userspace: no`, `unlocked: yes`, `snapshot-update-status: none`, `battery-soc-ok: yes`, `battery-voltage: 8478`, `current-slot: b`, both slots successful, `slot-unbootable:a: yes`, `slot-unbootable:b: no`, retry counts A 7 and B 6, `max-download-size: 805306368` and unchanged partition sizes. The [offline check](ram_report.py) accepts this B-slot state together with the earlier A-slot state.

### Post-restore RAM runs · 2027-01-01

Three fresh images built from source tree `06609a1` booted through the restored classic Fastboot and returned to it with identical slot flags and retry counts. The Android bootloader and the RAM USB accessory stayed on the same port for every phase. Their private verifier records contain the stock survey, battery, boot acknowledgement, bootloader reads, USB identity and serial report.

- The minimal diagnostic produced two matching `Ace3 RAM 7.3.9 OK F43 N19 H0 DSI-AA551 Iris-AA551 Link1 Mode1` reports. It verified A/B, ARM32, SysV, the 12 GB memory layout and AA551/Iris selection before returning to Fastboot.
- The PR1.3 Xorg/QtGui image produced two matching reports with `P5 T120 X0`, `G10 Yd2711b15f6fe1ed1` and `V20.0 R437.437.0 J34930.89`. It verified the original loader, glibc 2.10.1 and QtCore 4.7.4, Xorg 1.9.5 and QtGui 4.7.4, all 854 × 480 root pixels, 437 consecutive KMS flips in 34.930 s with a longest 89 ms interval, and the AA551 1264 × 2780 60 Hz mode. The same run returned to Fastboot with unchanged slot state.
- The softpipe desktop edge replay produced two matching reports and returned via Fastboot. It verified the original `mcompositor` with Nokia Swipe, Home and Calculator, the complete Home RGB readback, 28 active pages with 9 distinct intermediate positions over 820.8 ms (median gap 105.8 ms, longest 123.9 ms), and the exact return to Home. This was the sensor-free 700 ms replay, so it does not establish physical touch or Adreno 740 speed.

The offline [verifier](verify.py) rechecked all three images and their private evidence; the latter two also used the original PR1.3 filesystem. Physical visibility, touch and human motion remain separate. The Adreno 740 desktop and physical multitouch checks are still pending.

## Bootloader, memory and panel evidence

**Returning to Android.** The bootloader reported `kalama`, unlocked, outside userspace fastboot, with no snapshot update in progress. Slot A was active, bootable and successful. Slot B had neither the unbootable flag nor a successful boot recorded. Both reported seven retries remaining. Leave B untouched. Normal reboot from the bootloader returned to the same Android build on A. Android may need an owner unlock and a USB reconnect before ADB becomes available.

**Android 17 slot state.** Before the restore, fastbootd reported current slot B, both slots successful, slot A unbootable and slot B bootable. After the restore, classic Fastboot reported the same flags with retry counts A 7 and B 6. All three post-restore RAM runs returned with those counts unchanged.

| Both slots | Reported size per slot |
| --- | ---: |
| `boot`, `vendor_boot` | 192 MiB each |
| `init_boot` | 8 MiB |
| `dtbo` | 24 MiB |
| `recovery` | 100 MiB |
| `vbmeta` | 64 KiB |

These are bootloader size queries. They reveal neither the bytes of the installed images nor the health of the recovery system. The [SM8550 build configuration](https://github.com/LineageOS/android_device_oneplus_sm8550-common/blob/874a7347bf9259b8cef85a159d803806ece48379/BoardConfigCommon.mk) specifies version 4 for boot and init_boot.

**Memory.** The only populated Android zone starts at PFN 524288, spans 11010048 pages and contains 3070368 present pages. The 95 block indices are 16–31, 272–278 and 280–351. The `_12G` template predicts those values with 4 KiB pages and 128 MiB blocks. These observations cannot resolve holes inside a block. The kernel compares the entire ordered memory map provided by the bootloader, merging only adjacent intervals and skipping zero lengths. It also checks the kernel's physical span. The two public 23801 overlays each provide 43 fixed non-empty ranges, 19 additional to the 24 exact matches in the template. The diagnostic reserves each missing live range as a separate `no-map` region and carries over the firmware reservation table. It also keeps the remaining 12 KiB of the [SM8550 AOP guard area](https://lore-kernel.gnuweeb.org/linux-arm-msm/7fdcb5ca-521f-4247-a458-28f0b54a0099%40linaro.org/T/) after the existing 4 KiB chip information region. That report concerns the HDK. This phone has no confirmed fault in that range.

**Panel selection.** Stock Android binds both `msm-dsi-display` and `pxlw-iris` and reports `sys.pxlw.iris.support=71`. In both merged 23801 examples the [Iris7P primary selector and light-up configuration](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8550/blob/3825cc10940c64878b095b0fff8d85809c4c3ad2/vendor/qcom/proprietary/display-devicetree/oplus/pxlw-aston/dsi-panel-pxlw-iris7p.dtsi#L49-L53) select AA551 P 3 A0004 DSC command mode at the physical resolution. The VTDR6130 example uses 1080 × 2400. The phone confirmed the configuration choice. The owner saw the 7.3.9 test frame. Hardware panel ID readback and the live Iris mode remain unverified.

## What the 7.3.9 comparison covers

- **Memory.** The [community DTS files](https://github.com/Quiet-of-far/aston-mainline/tree/7bea433ed7afb882038233bc6bc161357e9fabf8/arch/arm64/boot/dts/qcom) replace the SoC reservations. The base, `_12G` and `_16G_A14` files contain 25, 25 and 24 reserved regions. The last also changes the secure and hardware-fence reservations. The checker compares memory and reservation paths, `reg`, `no-map` and effective status against each original 7.2 result, including the zero-size bootloader placeholder. A RAM capacity or Android version alone cannot choose a map.
- **Peripherals.** The 7.2 Wi-Fi and front camera fragments reference `pcieport0` and `cci1_i2c1`, absent in the 7.3.9 base. [The reduced comparison](reference.py) omits these subsystems, UFS, audio and radio enablement. It retains the modem memory reservation without its service binding. USB at `/soc@0/usb@a600000` is limited to high-speed peripheral mode. It carried the serial reports. Type-C role changes and charging management need separate verification.
- **Display and GPU.** Check the panel hardware ID and live Iris mode separately. The trial targets only the AA551 DSC candidate at `/soc@0/display-subsystem@ae00000/dsi@ae94000/panel@0`. The vendor list also includes VTDR6130. For the compile test, DRM 7.3.9 initializes bridge private state at attach and MSM DSI defaults to one slice per packet. The adaptation migrates `atomic_reset` to `atomic_create_state` and drops the old slice-per-packet assignment. It preserves both slices per line and the panel commands. The kernel and [Mesa 25.2.7](../fajita/freedreno.py) recognize chip ID `0x43050a01`. The [Android module list](https://github.com/LineageOS/android_device_oneplus_sm8550-common/blob/874a7347bf9259b8cef85a159d803806ece48379/modules.load) includes KGSL. The separate FD740 RAM profile uses the Linux MSM render node and the pinned A740 firmware.
- **Touch.** In the merged vendor examples the enabled S3910 HBP node matches the community `/soc@0/geniqup@ac0000/spi@a90000/synaptics_tcm_hbp@0` at 19 MHz, IRQ 25, reset 24, coordinates 20224 × 44480. The 12640 × 27800 sibling is disabled. Linux 7.3.9 returned the same inclusive limits and slots 0–9 through `EVIOCGABS` on this phone. Applying the [6T geometry](../../adapters/display/geometry.rs) to the physical 1264 × 2780 display gives rows 265–2513 for the 480 × 854 desktop. In a disposable copy with only the panel dimensions changed, the existing [Rust input tracker](../../adapters/input/touch.rs) passed 5,056 synthetic margin entries and exits across all columns. Recheck rows 264/265 and 2513/2514 on hardware.

## Repeat the survey and continue validation

1. Once the owner requests a read-only check, use a single authorized USB connection in normal stock Android. Only then run `python3.12 -B ports/astonc/survey.py --read-android`. The [survey](survey.py) checks the listing and repeats identity checks inside the [USB-only ADB shell](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/docs/user/adb.1.md). It runs both built-in linkers with `--help` and reads touch capabilities without recording events. ADB may start its local server. The owner handles authorization privately. Missing fields are `null` and unknown kernel options are omitted. Stop on mismatches, multiple devices or uncertain identity. The survey does not read partitions, reboot, request root, pair, upload files or write to the phone.
2. Recheck the target, stock build, battery, both slots and return path before each hardware session. Also confirm that classic Fastboot enumerates and accepts the build request, since fastbootd alone cannot boot a RAM image. The [community report](https://github.com/Quiet-of-far/archlinux-aston/blob/c6f871b693eae70292b8d477f24bc97188e9a99b/VALIDATION.md) used a modified phone. Its [kernel setup](https://github.com/Quiet-of-far/aston-mainline/blob/7bea433ed7afb882038233bc6bc161357e9fabf8/arch/arm64/configs/sm8550.config) forces a disk root and depends on appended-DTB support absent from this 7.3.9 base. The diagnostic supplies its own in-memory handoff and bounded restart. Keep storage, radios and USB networking off.
3. Recheck [asymmetric AArch32 support](https://docs.kernel.org/arch/arm64/asymmetric-32bit.html), `allow_mismatched_32bit_el0`, the eligible CPUs and both ELF probes on subsequent images. Keep the original loader, libc, [QtCore](../fajita/qt-smoke.c), Xorg, QtGui and mtev checks. Repeat the interprocess shared memory and continuous refresh checks.
4. Measure physical refresh and test multiple contacts and edge transitions at the margins. Check original `mcompositor` and Nokia Swipe on each run and compare [motion and timing](../fajita/mcompositor.md#what-qualifies-as-a-pass). Keep [service ownership](../fajita/services.md), gesture thresholds and assets intact. Power, charging, audio, sensors and connectivity each need their own evidence.
