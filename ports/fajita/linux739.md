# Linux 7.3.9 for the paired OnePlus 6T

[简体中文](linux739.zh-CN.md) · [Offline build](README.md#offline-build) · [Input lock](inputs.json)

**Linux 7.3.9 is the only supported kernel for new builds, normal startup and maintenance.** The paired 6T now runs 7.3.9. Its build and normal use do not require historical 6.16.7 archives, kernels or backups.

The 7.3.9 build covers the paired PR1.3 desktop, named RAM replays, Power and USB ROM rehearsals, read-only storage surveys and boot audits with optional `--userdata-check`, one-use rescue copies and `--install-plan` tools. Use `--resident --standalone-a` for an OverlayFS candidate. The [first installation](resident.md#subtractive-resident-upgrades) uses `system_b` bank 0. Upgrade to bank 3 first, then alternate between 2 and 3. MyDocs is volatile unless a paired upgrade enables [persistent data](resident.md#persistent-data). The Mac companion runs in a separate RAM session.

The [completed RAM L4 checks](gles.md#full-ram-run-on-22-december-2026) cover the offline replays and the separate Power rehearsal. Storage surveys, rescue copies, maintenance operations and the resident upgrade each require their own device checks.

Offline builds select the verified 7.3.9 bundle in order from `--linux-739 DIR`, `HARMATTAN_LINUX_739` and `PACKAGES/linux-739`. The manifest records only the source category (`argument`, `environment` or `packages`) and no private path. A missing or incomplete bundle stops the build early with an actionable error. There is no fallback to another kernel. Historical 6.16.7 images, manifests and package locks keep their original identity for read-only verification and are not 7.3.9 build inputs. Unmarked historical manifests remain 6.16.7, and explicitly marked manifests keep their recorded kernel identity. The normal 7.3.9 bundle forbids wireless, modem, USB-network, embedded, hot-kernel, live-session, alternate panel, clock-adapter and other unapproved diagnostics. It also rejects mixed legacy flags and `--hot-time`. The old auxiliary build and hosted trial tools are retired.

## Reproduce offline

For subsequent [GLES development and paired replays](gles.md), reuse the verified bundle. Desktop builds also require the Rust toolchain and target library listed there.

Put these three kernel sources in `LINUX_INPUTS` under the original filenames. This build is independent of the desktop and the N9 media.

- [linux-sdm845-7.3.7-r0.tar.gz](https://gitlab.com/sdm845-mainline/linux/-/archive/sdm845-7.3.7-r0/linux-sdm845-7.3.7-r0.tar.gz) at commit `3910829c2102a2067abc65767164961aeed2d016`
- [patch-7.3.7-8.xz](https://cdn.kernel.org/pub/linux/kernel/v7.x/incr/patch-7.3.7-8.xz) and [patch-7.3.8-9.xz](https://cdn.kernel.org/pub/linux/kernel/v7.x/incr/patch-7.3.8-9.xz) from kernel.org

The GitLab tag `sdm845-7.3.7-r0` is mutable. If its archive no longer matches the [input lock](inputs.json), reconstruct the pinned archive from the recorded commit without changing the lock:

```sh
git init linux-7.3.7
cd linux-7.3.7
git fetch --depth 1 https://gitlab.com/sdm845-mainline/linux.git 3910829c2102a2067abc65767164961aeed2d016
git archive --format=tar --prefix=linux-sdm845-7.3.7-r0/ 3910829c2102a2067abc65767164961aeed2d016 | gzip -n -6 > linux-sdm845-7.3.7-r0.tar.gz
sha256sum linux-sdm845-7.3.7-r0.tar.gz
```

The expected SHA-256 is `f56d88a70e69e07b64b4adeceb1f70c9c5be944031f930558e2cfd084c76a04b`. Both the top-level prefix and `gzip -n -6` are part of the locked file; a GitLab web archive generated for a commit uses a different top-level directory and does not match. Use `shasum -a 256` instead of `sha256sum` on macOS. Copy the verified archive to `LINUX_INPUTS` or `downloads/public/`.

The accepted 7.3.9 configuration and board sources live in `ports/fajita/kernel739/`. The [configuration](kernel739/fajita.config) is checked against [`llvm739.OFFLINE['config']`](llvm739.py) and used as the `olddefconfig` seed. Its output is checked against the same locked digest. `fajita_vibra.c` and `include/dt-bindings/input/qcom,spmi-haptics.h` derive from the upstream `qcom-spmi-haptics` driver and header in the locked 6.16.7 board kernel. The 36 `.c`/`.h` files under `tfa98xx/` derive from its `tfa98xx-downstream` codec. All 38 are independent GPL board sources locked by `linux739.board_sources` through a forward-slash path relative to `ports/fajita/kernel739/` and a SHA-256 digest. Keep the original copyright and license notices. See [NOTICE](../../NOTICE). No 6.16.7 kernel APK, source tree, historical build or archive is needed.

Use upstream [LLVM 22.1.8](https://github.com/llvm/llvm-project/releases/tag/llvmorg-22.1.8) including LLD, GNU Make 4.4.1, Flex, Bison and OpenSSL development files. The kernel configuration probe uses the `openssl` executable found on Kbuild's reduced `PATH`; OpenSSL 3.5 or newer there adds `CONFIG_OPENSSL_SUPPORTS_ML_DSA`, while development headers and libraries used to build host tools are separate. See the [FAQ](../../docs/faq.md#why-did-the-host-check-fail). On macOS arm64 use Apple Clang 21 for host programs and add [musl-1.2.5.tar.gz](https://musl.libc.org/releases/musl-1.2.5.tar.gz) to `LINUX_INPUTS` for `elf.h`. Linux arm64 and x86_64 use system ELF headers and host `cc` and `c++`.

Set `LLVM_BIN` to the extracted `bin` directory. [cross.py](../../tools/host/cross.py) checks the compiler revision and host input. [llvm739.py](llvm739.py) pins the new configuration, kernel, both DTBs, `kernel.tar` and 54 modules. The old output digests remain available to verify archived images. Compare the complete `bundle` trees from two fresh builds with `diff -r`. Kbuild uses [kgzip.py](../../tools/host/kgzip.py) for the embedded configuration and the kernel image so both hosts use the same zlib settings and gzip header. The builder never updates the lock.

The example also builds a RAM image afterward. That step uses the [existing private inputs](README.md#offline-build), [hardware cache](hardware.md#build-and-verify), [Mesa prefix](mcompositor.md#prepare-the-private-driver) and display inputs prepared separately. The kernel step does not use them.

```sh
P=ports/fajita
# Kernel build. It uses LINUX_INPUTS, repository sources and the toolchain.
python3.12 -B "$P/build_linux739.py" --inputs "$LINUX_INPUTS" \
  --make "$GNUMAKE" --llvm "$LLVM_BIN" --out "$D/k739"
# Later RAM image build. It also uses the retail rootfs, packages, hardware
# cache, Mesa prefix and display inputs.
# Either pass --linux-739 "$D/k739/bundle" here, set HARMATTAN_LINUX_739, or
# place the verified bundle in "$D/packages/linux-739".
python3.12 -B "$P/build.py" --linux-739 "$D/k739/bundle" \
  --rootfs "$D/retail/retail-rootfs.ext4" --packages "$D/packages" --hardware "$D/hw-cache" \
  --power-context "$D/headers" --touch-context "$D/headers" \
  --mcompositor "$D/mesa/install/usr" --xorg-inputs "$DUMMY_INPUTS" \
  --panel-usb "$PANEL_USB_ID" --replay-739 motion --out "$D/motion739"
python3.12 -B "$P/verify.py" "$D/motion739" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

The [builder](build_linux739.py) keeps ARM32 compatibility, 4 KiB pages, the AMS641RW panel path, touch limits, firmware names and the adapted haptics driver. USB starts in peripheral mode. The audio module list loads SoundWire and the shared WCD driver before the WCD934x codec. The original applications, compositor and Nokia Swipe stay unchanged.

The RAM configuration enables `TASK_DELAY_ACCT` to retain `SCHED_INFO` without KVM. The builder checks the resulting configuration. This lets `--threads` read per-thread runtime, run queue delay and timeslice counts from `schedstat`.

## Separate 7.3.9 radio bundle

The [radio lock](wcn739.py) inherits the original board sources, release and 54 module hashes. It pins the changed configuration, kernel, two DTBs, archive and ten additional modules independently. The device tree enables MSS, IPA and Wi-Fi and names the existing OnePlus firmware. Bluetooth stays disabled in the base bundle. The board checks also require the OnePlus board variant, the SNOC quirk and the WCN3990 power sequencer and XO regulator.

For daily RAM and resident desktops, add `--wcn-739 --wcn-settings --rmnet --bluetooth --overlay` to the kernel command and use a fresh output directory. Keep the matching `overlay.ko` beside `bundle/`. WCN3990 reported an error during pairwise key removal. On disconnect this build uses ath10k’s existing group-key invalidation path for that radio. It keeps key installation, firmware completion checks, and the error stop intact. Only `ath10k_core.ko` and the archive containing it have new hashes. For [daily RAM Wi-Fi](hardware.md#daily-ram-wi-fi), point `HARMATTAN_WCN_739` to the resulting `bundle` or put it at `PACKAGES/linux-739-wcn`. An explicit `--linux-739 DIR` takes precedence for either mode. Keep `rmnet.ko`, `bluetooth/` and `overlay.ko` beside `bundle/` for daily RAM. A hardware-cache copy of the pinned RMNET module takes precedence. Set `HARMATTAN_BT_739` only for a separate Bluetooth export. For the other [paired RAM stages](hardware.md#paired-739-radio-stages), build separately with `--wcn-739` alone and pass that `bundle` directory explicitly to `build.py --linux-739`. Never replace the normal bundle. The two bundles reject each other's kernel, configuration and panel DTB. The separate build reproduced the locked kernel and all 64 modules, including the five external board modules. The earlier desktop L4 result applies to the normal bundle only.

For the offline desktop and the five core replays, add `--bluetooth --overlay`. The two RAM bundles export the same pinned `overlay.ko`. The desktop builder accepts `--overlay-module PATH`, then `HARMATTAN_OVERLAY_739`, then the file beside `bundle/`.

Append `--bluetooth` to the kernel build to export drivers separately under `bluetooth/` in the output directory. The offline build exports rfkill, ECC, ECDH and the Bluetooth core. With `--wcn-739` it also exports the power sequencer, Broadcom and Qualcomm helpers and HCI UART. The pinned UART module links directly to the Broadcom helper. The kernel, base DTB and `kernel.tar` keep their existing digests. The daily image enables UART6 in its panel DTB. The shared WCN module set supplies rfkill and the WCN power sequencer. The Bluetooth loader inserts the six remaining modules once. Keep camera diagnostics separate.

Daily RAM enables the physical controller automatically. The [online network diagnostic](upstart.md#from-device_lock_done-to-networks_started) requires `--pr13-bluetooth`. The offline image keeps UART6 disabled. After panel binding, the [board code](bluetooth739.py) changes only the UART6 status from disabled to okay. FDT_NOP preserves the structure size. Check the new digest, serial and Bluetooth nodes, configuration, module dependencies and firmware, then undo the change and require the pinned WCN panel DTB digest.

## Storage survey and rescue entry

The ordinary 7.3.9 storage survey uses the paired original desktop with `--mcompositor PREFIX --storage-survey --boot-audit`, optionally with `--userdata-check`. The original desktop is required because 7.3.9 keeps one desktop session (`cc43167`). `windows.h` is only the X11 observer, and `bridge.c` waits for Home before its first presented frame. A dedicated `--rescue-copy` 7.3.9 build also requires `--storage-survey --boot-audit` and must not pass `--mcompositor`. `--install-plan` is a separate maintenance build. Both the builder and the manifest verifier reject any other non-desktop survey, including a rescue manifest with its `rescue_copy` marker removed.

A trial non-desktop 7.3.9 survey without the desktop and without `--rescue-copy` failed early at 37 seconds. The storage survey reported `STORAGE count=14`, the boot audit ran and audio loaded 32 modules, but the X11 observer made 749 image reads with zero presentations, Home timed out and the bridge ended with `status=11`. Keep that report as a failed non-desktop trial. It is not acceptance evidence and does not lower any existing threshold. Use the original desktop survey instead.

On 22 December 2026 the paired test handset passed the 7.3.9 read-only survey and candidate rehearsal, then completed the 7.3.9 resident upgrade, recorded in [the test handset observations](resident.md#observed-on-the-test-handset).

## Sensors, audio and CPU wakeups

The original InputDevAdaptor reads the accelerometer at `eventN` and controls its sampling interval at `inputN/poll`. Both indices must match and must be below 16. With the audio modules loaded first, some runs showed a running SLPI but no sensor clients, followed by a landscape User Guide. Load the accelerometer before ASoC can allocate jack devices. Start the readers at the usual point after the DSP services are available. Verify the module order and the matching sysfs and evdev numbers, then require the original SSC, Qt and ContextKit checks.

The first build with a registered sound card reported a broken PCM pipe during startup. The newer TFA driver also lacks the two status files used to verify the amplifier. The 36 adapted TFA9894 `.c`/`.h` files under `ports/fajita/kernel739/tfa98xx/` are independent GPL board sources locked by `linux739.board_sources`. Keep their original copyright and license notices. Only the original firmware and DSP state readers remain in the debug directory, both read-only. The adapted source omits the raw register files and calibration commands. The original speaker profile, 48 kHz stereo stream and volume limiter stay unchanged.

[Q6ASM now requires 10 ms alignment](https://cos.googlesource.com/third_party/kernel/%2B/5e50bbab20757668e8f63459d237c39fe5cc5054). A request for 1,024 frames per period produced 1,440 frames on the phone. With eight periods ALSA reported 11,520 available frames. After the first 1,024-frame write it reported 10,496 free frames, a hardware pointer of zero and an underrun. The [speaker driver](speaker.h) requests 960 frames per period and checks that the prepared ring holds 7,680 frames. It pads only the tail after playback so the DSP can consume the final period. PulseAudio and the replay counters keep their 1,024-frame blocks. Check both hardware and application pointers as well as the original progress, drain and interruption tests.

Keep ADSP, SLPI and CDSP firmware names under `qcom/sdm845/oneplus6/`. The pinned [pd-mapper 1.0](https://github.com/linux-msm/pd-mapper/blob/v1.0/pd-mapper.c#L220-L260) scans the parent directories of all registered remote processors for service descriptions. Even the CDSP name matters when the RAM package carries no CDSP firmware. The build checks all three remoteproc nodes by path, compatible, ancestor-aware status and firmware-name in the compiled DTB. It also checks the real ELF `.modinfo` dependencies and locked desktop load groups in the explicit `common -> sensors -> audio` order. Selected in-kernel modules use the Kconfig option that builds them; external `fajita_*` drivers are exempt from Kconfig mapping. The `soundwire-bus` and `snd-soc-wcd-common` modules must precede `snd-soc-wcd934x`. Disabled IPA, MSS and Bluetooth nodes are still checked for compatible and disabled status, including ancestors. Their optional `firmware-name` path changes appear only in `fdt.py diff`; when present the property is still validated as an FDT string list. The package and DTB digest locks remain independent checks. These checks validate selected board constraints, not every peripheral. Verify the sound card, mixer, original PulseAudio peer, amplifier status and PCM progress separately.

In paired desktop diagnostics, the 7.3.9 menu governor took 1,288 ms from the first keyboard map to the settled image. A temporary 200 μs CPU wake latency request reduced this to 536 ms. The request closed after ten seconds. The regular build uses the TEO governor to account for short wake intervals. It keeps deep idle states, CPU frequencies and thermal controls available. The regular build has no diagnostic latency request or IME affinity rule.

## Startup movie

In two replays the original film produced 100 different images in 4,127 ms but the sink submitted 102 images. The samples from frame 25 onward were one frame early. The pinned [XImage sink 0.10.34](https://gstreamer.freedesktop.org/src/gst-plugins-base/gst-plugins-base-0.10.34.tar.bz2) can redraw its last buffer on an X11 Expose or ConfigureNotify event independently of playback. See `gst_ximagesink_handle_xevents` in `sys/ximage/ximagesink.c`.

Two separate diagnostic builds queued one local Expose on the sink connection. With the old setting the event thread resubmitted the first picture 1 ms after the event. All six probes matched the two failed runs. With `handle-expose` off the event arrived without a second redraw. All 100 pictures matched. This reproduces the failure pattern. Neither earlier run recorded the actual event.

On 7.3.9 only, the [MPI adapter](mpi-compat.c) disables that automatic redraw for the fixed-size startup window retained by the compositor. Read the setting back from the sink. Require exactly 101 submissions including preroll, the same timed pixel samples, audio drain and a clean end of stream. Keep the original player, decoded frames and playback clock. Video playback elsewhere is unchanged. The local event and thread tracing are absent from normal builds.

### Reading the film before Home appears

In two further Desktop runs the player submitted the correct first picture, but the page trace started at picture two and contained only 99 different movie pictures. This also happened before the pixel transfer changes. Two instrumented RAM runs saw root damage about 2 ms after submission. The reader waited for the next tick and started reading at 7.24 and 12.41 ms. Both runs captured the first picture, so the exact cause of the earlier losses remains unconfirmed.

On 7.3.9 the [display reader](bridge.c) now wakes on XDamage during startup. Between the first panel update and MPI exit, [damage tracking and periodic resynchronisation](damage.h) let it skip unchanged scenes. The first update and handoff to Home still force reads. Without XDamage it keeps polling. Empty exposures between the wave and the movie leave the previous displayed rows intact. The [Xvfb test](tests/observer.h) paints the root without compositor swaps and checks wakeups, idle suppression and the forced read.

In two AppGL runs with the same Rust worker, the 100 movie page grids matched in order before and after this change. Whole-run X11 reads fell from 1,690 to 1,327 and the 95th percentile gap between movie pages fell from 54.15 to 44.96 ms. Both device runs took 96 seconds. Each build ran once. A separate instrumented variant also showed a compositor page between pictures 88 and 89 despite matching all 100 pictures. The [paired results](gles.md#paired-739-observations) distinguish the extra order check from the original movie checks.

## Status menu paints

On the PR1.3 350 ms InOutQuint slide, the Bluetooth icon meets the [third dismissal](motion_check.h) bounds at integer ticks 153 through 203. In a failed replay, two successive compositor swaps were 58.9 ms apart. The display reader returned within 4 ms of each swap. A separate diagnostic timed the first three full-screen `sysuid` paints during that dismissal at 68.7, 57.4 and 48.5 ms on the lower-capacity cores. A single paint can span the entire sample window.

On 7.3.9 the [raster adapter](../../adapters/graphics/raster.cpp) gives an outer, full-screen translucent view in full update mode the same four performance cores as the renderer while Qt paints. It restores the calling thread's mask afterwards. Restricted threads keep their masks. The [Settings cache](retina_cores.h) retains its separate single-core policy. In a second diagnostic the longest measured paint during the third dismissal took 36.8 ms. Both diagnostic runs remain excluded from acceptance. The first filled the report buffer and the second missed the end of the Clock crossfade. Keep the original animation, all five menu readbacks and the [pixel and timing checks](motion_replay.py).

## Desktop replay timing

One 40-image replay recorded two different Maliit source samples at 30,495 ms. The eight nearby active-page intervals were 16,417 to 17,001 μs. The run failed the existing keyboard timing check. In a separate diagnostic the X11 read started up to 9.24 ms after the loop timestamp. This identifies a source of timing error but cannot recover the original sample times.

On 7.3.9 only, the isolated [Desktop observer](ui_check.h) reads the monotonic clock at the keyboard observation and records the loop time and both ends of each changed source read in microseconds. The [verifier](linux739.py) checks order, non-overlap, correspondence with the millisecond log and the original first-paint and settle limits from the earlier loop timestamp. The input schedule, fixed samples, animation and compositing checks are unchanged.

A later run measured two different source reads only 1,004 μs apart. A display swap can wake the observer late in one source frame and early in the next. During keyboard entry the replay now limits each idle poll to 2 ms until the keyboard settles or one second elapses. The next display deadline stays in place. The log includes the number of reads and the longest interval. Every changed sample still goes through the original checks.

The second Expose diagnostic failed a separate keyboard check. A 13 ms composite hold had only 6 ms of support from the recorded sources. At the time [the bridge](bridge.c) could wait for a free scanout slot after reading a changed X11 scene while the clients kept painting. The replay now also samples the source windows immediately after updating the CPU copy of the scene. It counts these observations separately. Keep the original loop samples, all eight fixed samples and the checks for every display hold. These times describe the observed X11 scene. The active-page trace measures display updates independently.

With slot allocation moved before the read, one replay observed the first dark keyboard edge in the composite but missed its source during a gap of almost 20 ms. The 7.3.9 Desktop observer also wakes during the [queue wait](scanout.h) at 2 ms intervals during keyboard entry. Release the queue mutex before querying X11 and recheck completion after reacquiring it. Count these samples separately and include the entire interval in the blocking time. Other modes still wait on the normal completion signal.

## Input surface updates

In a later replay, the first dark edge lasted 13 ms in the source window. The display reader saw the scenes on either side of it. A separate diagnostic recorded three edge pixels from each original compositor swap, the input window's XDamage timestamps and the display trace. Contacts can finish a background update after the keyboard changes. Waiting for the next swap alone can still deliver the older scene. In one trial with an 8 ms budget, the swap containing the new keyboard edge finished about 9.4 ms after the input update, after the display reader had requested the image.

The 7.3.9 [display reader](bridge.c) watches the original input window through [XDamage](ime_damage.h). With one frame in flight it uses the existing 12 ms asynchronous touch redraw deadline, measured from the earlier of the first pending input update and the last flip. It waits at most once before reading. An empty queue, active touch and forced readbacks consume the pending updates without waiting. The report records changes, waits, budget and elapsed time. Frame age includes the wait. The interactive RAM desktop and the isolated replay use the same scheduling conditions, independent of pixel colours, foreground application and test steps. The original window contents, focus, input region and animation are unchanged.

In a Desktop replay with the Rust worker, the display reader missed a 13 ms edge between two samples 27 ms apart. The [observer test](tests/observer.h) reproduces a scheduling error when two updates arrive while the queue is full. Replacing the first timestamp with the second granted another 11.5 ms of waiting after 13.5 ms had already elapsed. Subsequent updates now keep the original deadline, including across a wrap of the X11 timestamp. The verifier reports the missing source frame and the surrounding composite samples and retains the original matching rules.

A later replay caught a second gap. Two source changes were 11 ms apart and the second one was absent from the composite. The X11 reads of pages 421 and 422 were 27.1 ms apart. A [host test](tests/scanout.c) reproduced a related problem. Reading the first pending paint could discard the second deadline and let a third paint postpone the next read. The [scheduler](ime_deadline.h) now retains the first two distinct timestamps, one per scanout slot. Additional rectangles coalesce while both deadlines are pending. The test covers duplicates and 32-bit clock wrap without X11. The [Xvfb test](tests/observer.h) also checks delivery through the actual observer. Both checks use the same 12 ms limit.

A separate Desktop run recorded two source reads 11.455 ms apart with no intervening Contacts or display change. It failed the existing spacing check. A timing diagnostic measured 14 ms between two XDamage updates and 12.276 ms between the corresponding reads. The observer could start a fresh 2 ms wait at the idle poll, the full queue and the repaint delay. The isolated 7.3.9 Desktop check now shares a [single deadline](scanout.h) across those waits. Each actual source read sets the next deadline from its start. All eight scheduled samples, the original spacing checks and the animation remain unchanged. The error now includes both times and any intervening observation.

### Keyboard frames behind a late flip

In a failed Desktop replay, page 439 finished 31.4 ms after page 438. Both slots were occupied. The X reads for pages 440 and 441 were 31.6 ms apart. Two compositor swaps occurred in that gap. The observer recorded a Maliit source for 12 ms without a corresponding composite. The original trace does not identify which part of the write delayed page 439.

The [page writer](scanout.h) can start before init assigns CPU affinity to the bridge's main thread. Linux applies that change to the main thread alone. In a diagnostic, all 13 sampled page copies during keyboard entry ran on CPU 0 with eight CPUs allowed. The writer now selects the [render cluster](render_cluster.h) on its own thread at startup. Missing capacity data, a restricted mask or a failed affinity call leaves the inherited scheduling in place.

In two diagnostic runs, the median time from starting a 1,670-row write to requesting its flip went from 2.81 ms (11 samples) to 2.01 ms (10 samples). This leaves more time before the next refresh. Keep both slots, wait for completion before reuse and retain all source, composite and fixed keyboard checks.

### Window scans during keyboard entry

Two Maliit source reads started 7,826 µs apart in a failed Desktop replay. The first started 7,269 µs after the main loop's millisecond timestamp and took 167 µs. The trace does not identify what ran before that read. In a separate diagnostic, a scan of 34 root children occupied 10.4 ms of an 11.5 ms gap between reads. Only five children needed class checks. The extra logging filled the report buffer, so this diagnostic did not pass.

While the keyboard is mapped on 7.3.9, the [X11 display bridge](windows.h) remembers which children failed the visibility or size check. Each scan still queries the root tree. A different window at the same index, a map, resize, reparent, creation or destruction forces a fresh check. The bridge leaves notifications queued for the original handlers and rereads eligible windows and their classes on each scan. An [Xvfb test](tests/observer.h) with 96 hidden windows reduced the requests per quiet scan from 204 to 10. The keyboard reads, eight fixed samples, frame spacing and composite checks are unchanged.

## Gallery replay

The original Gallery sorts by creation time. Seven factory photos without an embedded date share the same timestamp. In two replays different pairs traded places, including a pair whose cropped pixels matched the opposite references exactly. See the [existing ordering issue](desktop.md). In 7.3.9 Desktop replays only, [copy the photos into tmpfs](gallery_seed.h) with three dated files between successive members of that group. Preserve the directory order within each group, every file and its modification time. Leave Tracker and Gallery unchanged.

After the replay, query Tracker for the names, distinct resource IDs and creation times of the seven photos. All seven must still report `2011-11-09T14:15:53Z`. Keep the complete 30-name metadata check and all six Gallery pixel comparisons. The copy order reduces the chance of ties being indexed out of order. It does not give the original app a secondary sort key.

A full OverlayFS Desktop run still assigned IDs to Trees and Water-Drops before Blue-Bird. The 30 names and all dates were correct, but the prompt, grid, pictures and toolbar changed. Only this replay now puts the 23 dated files and Autumn into Pictures initially. It stages the remaining six in a hidden sibling on the same RAM volume. The [session check](session-check.cpp) runs as the desktop user after the clipboard round trip. Within the original five-second photo wait it [checks](gallery_order/lib.rs) the indexed count, dimensions, date presence and previous name before each atomic rename. It asks the running `Files.Index` service to index that URI without activating a service. Tracker still imports all metadata. The birthday check still requires all 30 rows. The seven names must now match their successful resource order with increasing IDs. The six pixel checks, input and replay timing are unchanged.

For this replay, birthday-check exits 20–26 indicate a timeout at the first through seventh equal-date observation. Exit 27 indicates extra rows, 28 a missing or repeated name and 29 a query failure. Exits 30–34 identify a bad source or occupied destination, a failed move, a changed file after the move, an IndexFile failure or an uncleared staging directory, respectively.

## Display bring-up

The Darwin RELR probe now targets arm64 Linux. The initial arm64 image header declared 42.25 MiB. With RELR and the current configuration it declares 35.5625 MiB. The new kernel also needs a few board-specific changes.

- Build the QCOM REFGEN regulator into the kernel so the DSI host can bind before the USB payload arrives. Check both the embedded configuration and the built-in module list.
- Keep the 6.16.7 parent clock policy on both SDM845 pixel clocks. Enabling the parent during clock registration can request a DSI PLL lock before the host has powered the PHY.
- Build the separate Adreno dependency table only for the A8xx firmware interface that consumes it. The A630 retains its v1 interface, frequencies, rail votes and bandwidth requests.
- In [early display setup](startup_fb.h), keep the VT in graphics mode. If the connected panel is still idle, write and check the original logo, then submit the mode already reported by DRM fbdev once. Check the mode, pixel format and driver state first. An already active panel needs no commit. Both paths require the usual panel, DCS and readback checks.

## Scanout queue

One Motion replay had an 18 ms Home flip interval at P95 but its P95 frame age was 36 ms, over the 34 ms limit. In the full trace, 120 X11 reads finished while both previous frames were still awaiting completion. Avoid holding a third image in the CPU copy. On 7.3.9 the [display bridge](bridge.c) now waits for a free [scanout slot](scanout.h) before reading the next scene. Keep the FIFO, both GPU slots, the input schedule and all presentation checks. Charge the wait to queue blocking time. Frame age still covers the entire source read through completion of the matching flip.

In a separate Motion diagnostic the Home interval remained 18 ms at P95, P95 age was 26 ms and blocking accounted for 0.17% of the pan. All 183 pan frames matched their active pages. For each replay with a trace, [verify](linux739.py) that page n has completed by the end of the X11 read for page n+2. The [host test](tests/scanout.c) holds a framebuffer write until the producer waits for space. It also checks that readback drains both slots on both kernels.

### Home pan after a late flip

The Motion replay at `493ceb7` had an 18 ms P95 flip interval and a 33 ms P95 frame age. Replaying the same executables gave 29 ms. Across all 23 accepted pans in each of `996b2de` and `493ceb7`, the median of the P95 ages rose from 26 to 27 ms. Neither set had compositor swaps inside the measured pan. After a late flip, X11 could return the next read more than 8 ms before the preceding page completed. A fixed 60 Hz poll could retain this lead for 94 consecutive frames.

The original [queue adjustment](presentation.h) applied only after a changed frame filled both slots during a forwarded drag. It used the last completed flip plus two refresh intervals, less 8 ms, moving the deadline later by at most 4 ms per step. This remains the policy outside Home. The bridge still processes input during the wait. Keep the fractional clock, queue order, source timestamps and original [motion limits](mcompositor.md#what-qualifies-as-a-pass).

Two temporary 7.3.9 images ran the same eight extra pans in ABBA BAAB and BAAB ABBA order. A kept the fixed poll. B used the adjustment above. All 16 windows matched the page traces. The mean of the eight per-pan P95 ages fell from 24.38 to 20.50 ms. The mean rate was 59.59 and 59.62 changed frames/s respectively. Intervals over 25 ms accounted for 9/1,479 and 10/1,481. The longest run of reads returning at least 8 ms before the previous flip fell from 45 to 3. A separate comparison allowing only 4 ms of lead had 24 long intervals in 1,468 under B, so that version kept the larger margin.

### Timing a Home drag with either queue depth

An early read can leave a frame waiting behind another page. A late read leaves too little time for X11, the GPU fence and the KMS copy. In 22 earlier accepted replays the time from starting the source read to requesting the flip reached 9.77 ms at P95. A separate diagnostic found another 2.3 ms from the scheduled poll to the actual X read at the median. Advancing only the late reads left 18 intervals over 25 ms in 1,475 against 14 in 1,479 for the original policy.

For an unlocked Home drag without a pending overlay, [the bridge](bridge.c) now adjusts the next poll after submitting a changed frame. Take the last completed flip plus two refresh periods. With two pending pages, aim 4 ms before that time and delay by at most 4 ms. With one pending page, the next read supplies the second flip. Aim 16 ms before it and advance by at most 2 ms, leaving at least 15 ms from this poll when advancing. Ignore missing, future or stale single-page timestamps. [Tests](tests/presentation.c) cover the bounds and the unchanged clock for applications.

Four temporary RAM boots each alternated eight extra 3.2 s Home drags in ABBA BAAB or BAAB ABBA order. The first drag on each boot was excluded. The last two boots used the integrated scheduling function. Each window matched its page trace. Times below start at the X read. Transfer completion uses the panel driver's transmit interrupt and excludes the last page of each window, whose transfer can end after tracing stops.

| Home policy | P95 to flip | P95 to transfer completion | Frames/s | P95 flip interval | Over 25 ms |
|---|---:|---:|---:|---:|---:|
| Original | 21.68 ms | 37.89 ms | 59.29 | 17.19 ms | 35/2,950 |
| Both queue depths | 18.10 ms | 34.26 ms | 59.38 | 17.18 ms | 31/2,953 |

Of the 2.25 ms reduction in mean time from X read to flip completion, 2.20 ms came after the flip request. The average time to prepare a page changed from 8.39 to 8.33 ms. The P95 time to flip fell on all four boots and in 14 of 16 pairs matched by drag order across opposite sequences. The number of long intervals varied in both directions. These measurements do not establish physical touch latency or visible panel output. The whole-device check still failed at zero lux with no timestamped Qt light sample.

In the 22 standard RAM replays without the experimental switch, each Home pan had a lower P95 frame age than its earlier accepted counterpart. Pooling pages within each build, the P95 time from the start of source acquisition to flip completion fell from 22.00 to 18.26 ms. The P95 flip interval was 17.25 ms in both sets. The four consecutive Desktop runs had 16 intervals over 25 ms in each set. These historical comparisons include differences in runtime conditions.

## MCE touch activity

The [ARM32 input driver](mode-input.c) exposes two private input streams to PR1.3 MCE. It writes whole event and SYN_REPORT pairs. MCE reads one 16-byte record at a time and pauses touchscreen monitoring between reads. In a 7.3.9 Settings diagnostic, the kernel FIFO was empty 169 ms after the last release. The GLib channel still delivered records after 1.56, 8.00 and 9.56 seconds, then delivered another record as the screen dimmed. Standby arrived at 30.15 seconds, after the fixed 27.24-second check. In another run dimming was immediately followed by activity and the lock took 51.21 seconds.

On 7.3.9 the driver [disables GLib read-ahead](https://docs.gtk.org/glib/method.IOChannel.set_buffered.html) when MCE selects binary mode for the private touchscreen FIFO. It verifies the node, owner, group and permissions first. Subsequent records remain visible to poll. The power button, sensor delivery, original MCE modules, lock policy and gesture timing are unchanged. The [host test](tests/mode_input.c) feeds four event pairs through GLib, checks each pending byte count and rejects unrelated streams. It needs host GLib development files and pkg-config.

The instrumented comparison saw the last touch activity at 2.03 seconds, dimming at 17.03 seconds and the lock at 22.04 seconds. With the proximity sensor reporting covered, the display state changed again at 27.03 seconds. Both clock readbacks were black. The [verifier](retail_ui.py) retains the original limits of at least 95% zero RGB bytes and 1,300 bright pixels in each image. Reaching standby on time does not establish a visible clock.

In the build without instrumentation, standby began 22.24 seconds after release. The first clock image at 27.15 seconds had 2,685 bright pixels. The single-tap image was black. Checking the 40 archived readbacks individually found no other frame-level failures. The double tap woke the full lock, but the Settings replay failed. The phone reported face down and covered.

In a fresh [Rust worker replay](gles.md#paired-739-observations) the phone reported face up and uncovered. Standby began after 21.86 seconds. At 27.15 seconds and after the single tap, each image had 3,088 bright pixels and 1,217,856 of 1,229,760 RGB bytes were zero. Double-tap wake and all 40 images passed. The display bridge also changed between the runs, so the comparison cannot isolate proximity. Start Settings face up with the sensor clear. Keep the phone still and retain both clock checks.

## Device status

The [full RAM run](gles.md#full-ram-run-on-22-december-2026) used `c56ea8a`. After the [resident upgrade](resident.md#observed-on-the-test-handset), `3dc147f` and `c7769dc` each rechecked the 23 archived captures offline. Fresh device tests covered Motion for the former, Feedback and Power for the latter. After returning to the installed 7.3.9 desktop, the operator confirmed display, touch, lock and wake, vibration and speaker output. See [order and recovery](resident.md#order-and-recovery) for the limits on rollback.

### Earlier C worker runs

On 20 December 2026 the paired 6T passed four consecutive Desktop replays of the Chinese PR1.3 session from RAM. The original `mcompositor` loaded Nokia Swipe in the same process and used the FD630 renderer. The four runs produced 160 screenshots, 180 readbacks and 7,781 page flips. The keyboard settled in 536–538 ms. Motion and Apps also passed. Across these six runs the verifier checked 244 screenshots, 274 readbacks and 11,154 page flips. Each timed boot returned to fastboot with both slot states unchanged.

Settings stopped at the idle check after selecting the 15-second dim timeout. In three separate diagnostics MCE reported dim and bright together, then standby 51–55 seconds after release. The check ran at about 27 seconds. An earlier 6.16.7 replay also missed this check. In a fresh 6.16.7 control the clock appeared after 23.365 seconds but the single-tap capture was black. Both kernels reported a covered proximity sensor during the comparison. The cause remains open.

Separate diagnostics also recorded a 7.477 ms gap between keyboard source reads and intermittent failures to match the first movie frame to a display update. These runs failed the original checks. Power and the remaining application and hardware checks are outstanding. The results do not establish full functional parity or confirm visibility, human touch, sound or vibration in person.

An earlier 7.3.9 build received fastboot acknowledgement. The launcher observed no complete disconnect and return within 215 seconds and received no USB report. Read-only checks matched the paired phone and both slot states afterward. Preserve the evidence and do not retry that image. This does not establish kernel execution or explain the timeout.

Another send failed before the launcher received an acknowledgement. Later builds confirmed native ARM32 execution, then panel binding, then the original Chinese desktop with Nokia Swipe. The first 40-frame desktop capture exhausted the 48 KiB report buffer after repeated DSI and GPU diagnostics. Its paired return passed, but the missing exit record disqualified the run. The driver changes above address the two diagnostics. Report limits and acceptance thresholds stay unchanged.

Use a new image and profile for each [paired replay](mcompositor.md#paired-replay). Require the full [L4 matrix](README.md#validation-levels-and-evidence-reuse), including Motion, Desktop, Apps, Power and affected hardware. Verify a complete USB capture and paired return for each run. Confirm visible output, touch and haptics in person.

### Generic interaction governor verification

Configured Power and OverlayFS Angry Birds replays can have `BOOST app=` records with `pro=0`. Only background clients use `applauncherd` in these cases. The session bus starts the game directly. Both the verifier and the performance report require exactly the configured standby dispatches and reject any `BOOSTED` foreground mapping before allowing zero promotions. All other governor checks still apply.

On 25 December 2026 `check_boost()` in [`linux739.py`](linux739.py) began requiring `GOV cgroups ui>=6 apps>=1`, no `GOV unavailable=` or `GOV assign_failed=` lines, a `WM cpuidle` summary, `WM boost err=0 off=0 idle>0`, active counters (`tr>=2`, `act>0` or `launch>0`, `qos>0`, `gpu>0`) during replays, and `pro>0` whenever `BOOST app=` appears. Diagnostic lines use the `GOV ` prefix so they never collide with PR1.3 `applauncherd` `BOOST ` dispatch records. Under daylight, earlier revision `9a95a8e` passed 23/23 strict first-try L4 checks (522 images, 628 readbacks/checks, 29,364 flips, battery 17.0–17.7 °C). After the second review fixes (`3f422ef`: strict `boost_report.py` build-dir normalization and nearest-rank P50, XID-reuse PID cache invalidation, CPU sampling baseline reset, tap-only launch attribution and `trace.bin` fade-overlap binding), all 23 L4 runs executed with unchanged A/B state (522 images, 630 readbacks/checks, 29,381 flips, four consecutive Desktop runs with keyboard settle `388–396 ms`, `GOV cgroups ui=8/9 apps=3`, `err=0 off=0`, battery `16.0–16.6 °C`, `01-appgl` and `07-services` at `WM launch n=0`): `06-navigation_comms` passed strictly, while the other 22 runs hit only the documented 0-lux `EXIT sensor-check=7` condition and passed all remaining checks in read-only offline review. Re-running strict L4 under >0 lux lighting and hands-on touch, panel visibility, acoustic output, battery drain and thermal equilibrium remain open.
