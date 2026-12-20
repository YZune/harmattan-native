# Rust object management for the 6T GLES worker

[简体中文](gles.zh-CN.md) · [Linux 7.3.9](linux739.md) · [Motion checks](mcompositor.md) · [Validation levels](README.md#validation-levels-and-evidence-reuse)

## Edit and check

Run from the repository root with Python 3.12+, Git, a host C compiler and Rust. The tested Rust toolchain is 1.100.1 with the host standard library and the `aarch64-unknown-linux-musl` target. With rustup, preinstall the target for the selected toolchain using `rustup target add aarch64-unknown-linux-musl`. [The build](toolchain.py) checks `FAJITA_RUSTC`, then `local/rust-1.100.1/bin/rustc`, then `rustc` on PATH. The compiler and target libraries stay outside Git. No Cargo registry or download is used during a build.

```sh
P=ports/fajita
python3.12 -B "$P/check_gles.py"
```

This runs the [Rust tests](gles/tests.rs), [C ABI tests](tests/gles_objects.c), GLES wire and pixel tests, AppGL checks, 7.3.9 scanout tests, Desktop replay checks, cache and pairing tests, and an ARM64 static library build in parallel. The cache test needs Clang and LLD. If `ld.lld` is missing from PATH, this test group also looks for the LLD driver bundled with the selected Rust compiler. Image builds still use the configured cross toolchain. The [MCE touch stream test](linux739.md#mce-touch-activity) uses pkg-config and host GLib development files. Skips appear in the summary. Use this during editing without firmware, a display or the phone. After staging the intended files, add `--index` to run the [source check](../../README.md#check-the-source-offline) once the tests pass. The tests use the working tree. The source check reads the index. Shared rendering changes still need L4 hardware acceptance.

For the broader 7.3.9 check, include the app and system service tests, Motion, native helpers, image inputs, transport and replay verification. This includes the quick set once. Both modes exercise the [input deadlines](ime_deadline.h) with simulated scanout timing. The [Xvfb check](README.md#validation) additionally exercises real X11 notifications. After staging, run the following command.

```sh
python3.12 -B "$P/check_gles.py" --extended --index
```

The [card snapshot test](tests/card_wire.c) needs System V shared memory. A host may allow creation but deny attachment. In that case the test requests removal of its own segment and reports the failing operation. The extended check still fails.

## Grouped 7.3.9 diagnostics

Run `python3.12 -B ports/fajita/check_gles.py --plan-739` to list the offline RAM cases. This only prints a checklist. Use each case name for both commands below. The list covers seven complete replays including four consecutive Desktop boots, plus 25 diagnostic topics in 16 boots. The six [fixed groups](probe_groups.py) share the initial Home, unlock and pan observations. They retain separate frame, process and transition checks for each topic.

Each group counts as one diagnostic, with a pass only when every member and the paired return pass. A grouped run shares startup state. Use the individual case names for cold starts and to isolate failures. Keep failed records and build a fresh image for each subsequent run. Times below measure the device interval from the paired receipts, one sample per case on the same phone and kernel.

### Four new pairs

| Case | Checks in execution order | Individual at `e4d23c8` | Paired |
|---|---|---:|---:|
| `navigation` | Preset Maps and its globe, then Drive terms, service and map | 198 s | 129 s |
| `communications` | Phone minimize, close and reopen, Messaging compose and cancel, Mail handoff to Accounts | 202 s | 134 s |
| `subscriptions` | FeedReader read state and return, then Accounts providers, email setup and cancellation | 238 s | 169 s |
| `library` | PDF and ODT viewers, two raises of the original Office list, then Tracker video index and silent playback | 238 s | 170 s |
| Total | Eight boots reduced to four | 876 s | 602 s |

The four pairs saved 274 s of device time (31.3%). Including the paired command’s preflight, transfer and post-boot checks, the sum of command times fell from 17 min 01.7 s to 11 min 14.3 s (34.0%). This excludes image builds and separate offline checks.

Each pair uses the [same steps](probe_steps.h) as its individual runs. The first client returns to Home. The second timeline starts 1 s after that readback and retains the original coordinates, delays and process inspection. The second inspection has its own signal so an earlier Accounts or Mail window cannot satisfy a later provider check. The [tests](tests/test_probes.py) compare the full action sequences including inspection times.

All 71 original observations matched their foreground and lock states in 55 images. Each pair shares four opening observations. Of the 71 comparisons, 48 matched pixel for pixel below the status bar. The remaining differences involved Home, the lock clock, time-dependent Maps lighting or publication times. The individual pixel checks and time limits apply unchanged. The verifier rejected 53 altered copies of these reports, covering missing handoffs, incorrect owners, corrupted readbacks and other incomplete results.

AppGL injects worker faults and Feedback needs additional hardware inputs. The density and raster tests exercise different rendering modes. Clean Maps and Drive must boot without presets. Wallpaper, history and search change session state. The plan keeps these cases separate.

### Existing service and interaction groups

| Case | Checks inside one RAM session | Individual boots on 7.3.9 | Grouped on 7.3.9 |
|---|---|---:|---:|
| `services` | Check the window, D-Bus owner and modules for Sync, Share and Transfer. Each Home readback precedes the next launch. | 285 s | 147 s |
| `interaction` | Lock and resume Calculator, raise the same window from Home, test Clock press and cancellation, type and save in Notes with the Maliit shadow checks. | 329 s | 127 s |

The first two groups were measured at `e4d23c8` against individual runs at `d6d1a3d`. Sharing the sessions reduced the total for these seven cases from 614 to 274 s (55.4%).

The two groups captured 32 images. All 51 original observations mapped to the expected foreground client and lock state. The groups shared 20 repeated startup observations and one Calculator launch image, and added two Home confirmations. Sync, Share, Transfer and all three Calculator states matched the individual captures pixel for pixel below the status bar. Tests compare the input sequence, coordinates and relative timing against the [individual scripts](probe_steps.h).

## Build one 7.3.9 RAM image

Use the verified bundle and private inputs from the [7.3.9 build](linux739.md#reproduce-offline). Set `RUN` to a new directory for each run. Keep the private cache separate. The case selector requires `--linux-739`, selects the original Chinese desktop, a 150-second session and parallel XZ, and rejects conflicting replay modes. To run a group, replace `CASE=appgl` below with its case name, for example `CASE=navigation`.

```sh
CASE=appgl
ROOTFS="$D/retail/retail-rootfs.ext4"
python3.12 -B "$P/build.py" --linux-739 "$D/k739/bundle" --replay-739 "$CASE" \
  --rootfs "$ROOTFS" --packages "$D/packages" --hardware "$D/hw-cache" \
  --power-context "$D/headers" --touch-context "$D/headers" \
  --mcompositor "$D/mesa/install/usr" --xorg-inputs "$DUMMY_INPUTS" \
  --panel-usb "$PANEL_USB_ID" --build-cache "$D/build-cache" --out "$RUN"
```

The [case list](retail_ui.py) includes `motion`, `desktop`, `apps`, `settings`, each named diagnostic and `retina` for the double-resolution raster diagnostic. For an offline image check alone run `python3.12 -B "$P/verify.py" "$RUN" --rootfs "$ROOTFS" --check-shader`.

## Run and verify one paired replay

Follow the [phone precautions](README.md#physical-device-precautions) and [isolated UI check](retail-ui.md#isolated-ui-check). Set `PROFILE` to a fresh private profile independently pinning the paired phone, A/B state, USB identity, exact image and hardware payload. For Settings, place the phone face up before boot with the proximity sensor clear for the [standby clock checks](linux739.md#mce-touch-activity). Keep USB connected and leave the handset untouched. The following command requests one temporary RAM boot.

```sh
python3.12 -B "$P/paired_boot.py" "$RUN" --profile "$PROFILE" --fastboot "$FASTBOOT" \
  --panel-status "$RUN/status" --rootfs "$ROOTFS" --replay-739 "$CASE" --boot --ui-check-once
```

The launcher matches the case, checks the image, embedded shaders and original files, then reads the paired phone state before consuming the one-use request. It repeats the device checks at transfer. After a complete report and paired return, it runs [the offline verifier](verify.py) with the image, original files, shaders, capture, hardware and matching probe. After verification the last line identifies the case, renderer, image and scanout counts, slot status and elapsed device time. Motion also writes a private `motion-review` directory. The command stops on failure. Preserve all records and never retry a consumed image. A probe counts only for that diagnostic. Four consecutive Desktop passes still require four fresh images. Panel reports cannot establish visibility, physical touch, sound or haptics.

## Ownership and failure handling

The [C worker](gles-worker.c) owns EGL, GBM, Mesa calls and dispatch. Its [private C interface](gles_objects.h) uses one opaque store per worker and integer context tokens. Calls are synchronous on that worker's dispatch thread. The [FFI layer](gles/lib.rs) holds no channel pointers between calls. The [allocator](gles/runtime.rs) uses the worker's existing libc. The static library runs in ARM64 userspace. The kernel, ARM32 clients, shared packet format, original applications, mcompositor and Nokia Swipe need no Rust runtime.

- [Object tables](gles/objects.rs) distinguish reserved names, live instances and deleted instances held by bindings. Textures and renderbuffers share the EGL group's lifetime. Framebuffers belong to one context. Deleting a name can leave a different context or an unbound framebuffer referring to the earlier instance.
- [Buffer storage](gles/buffers.rs) tracks array and element bindings and retains storage referenced by individual attributes. The last release runs with that group's context active. An upload prepares replacement bytes first and commits only on Mesa success. Checked byte ranges support unaligned little-endian indices.
- [Vertex arrays](gles/vertices.rs) store 16 enabled flags, formats and sources per context. A VBO source refers to a particular buffer instance and offset. For inline arrays Rust copies the packet to aligned storage on demand. Mesa can read that allocation until the next pointer update or context close. Growing the context table leaves these pointers valid.
- Each draw checks the final element against the current byte length, including offset and stride. Inline indices and element buffers use the same little-endian reader. A short VBO produces `GL_INVALID_OPERATION`. A failed copy blocks reuse of earlier bytes and reports `GL_OUT_OF_MEMORY`. The next successful copy restores drawing.
- Rust manages [pbuffer storage](gles/pbuffers.rs). Each group owns a color and depth texture pair with packed stencil where supported. Each context has its own FBO. Contexts in one group reuse the textures. Transfers across groups save both planes together. Ownership moves only after both uploads succeed and the FBO is complete. A failed transfer leaves a usable copy for the next request.
- Closing the last context saves all live pbuffers owned by that group before releasing any resources. If a read fails, the original GPU contents, bindings and buffers survive. EGL termination discards the surfaces without allocating snapshots. C callbacks run synchronously with the corresponding EGL context and must never re-enter the Rust store or retain data pointers.
- All four state modules forbid unsafe Rust. Tests cover genuine allocation failure, named AppGL faults, rollback, counter wrap, context isolation and immediate name reuse. Independent models check 100,000 texture operations and 20,000 buffer operations with fixed seeds. The [pbuffer tests](gles/pbuffer_tests.rs) run another 10,000 operations covering shared and independent contexts, pixel retention and final release. The [vertex tests](gles/vertex_tests.rs) compare 20,000 layouts with a separate model. The [AppGL device diagnostic](tests/appgl.c) also exercises color and depth upload failures on new textures and a depth upload failure on reused textures. It checks both draw paths with a short VBO and verifies that a failed vertex copy leaves the target untouched before a successful redraw.
- The two ARM32 adapters share a SONAME. Their private link destinations follow the full guest path, and each probe links to its own adapter. The worker link cache includes the freshly compiled Rust archive. Compiler inputs, boot image identities, original files and returned reports remain subject to their normal checks.

## Local measurements

The quick check passed 147 entries and the extended check passed 367. Each counts all 27 Rust tests as one unittest entry and includes a separate C ABI test. The regular Desktop worker grew from 101,720 to 107,016 bytes and the AppGL worker from 105,928 to 111,288 bytes. Each retains the same four dependencies (EGL, GLESv2, GBM and musl). In both builds the ARM32 client libraries matched their counterparts at `e4d23c8` byte for byte.

The worker's zero-initialized data (BSS) fell from 134,238,864 to 4,752 bytes. The old table reserved 32 contexts × 16 attributes × 256 KiB of vertex storage. Each active inline array now grows as needed, up to the same limit, and retains capacity until context close. These ELF sizes measure static address space. Resident memory depends on the workload.

At `e4d23c8` the quick check ran 146 entries in a median 1.49 s over three runs. For the extended check, three interleaved runs per schedule used the same 365 entries and five workers. Running the [launcher feedback states](tests/test_motion.py) in parallel with other Motion tests reduced median wall time from 7.39 s to 5.99 s (18.9%). These times include the ARM64 archive and exclude the index check and phone. All 33 pairs of synthetic images matched the earlier inputs and results, with four accepted and 29 rejected. A [coverage test](tests/test_check_gles.py) compares the scheduled cases with all tests in the Motion module, including any new ones.

### First stage baseline (`d6d1a3d`)

On an ARM64 Mac, three runs per mode with the same inputs gave these median wall times. They describe the first stage checkout and toolchain. Both host sets cross-compile the ARM64 library. Each includes a suite of 13 Rust tests and the C ABI test, counted as two unittest entries. The serial and parallel measurements used the same test groups with one or five workers. No tests were skipped. Phone time is separate.

| Operation | Before | After |
|---|---:|---:|
| Quick host check, 144 entries | 5.31 s | 1.50 s |
| Extended host check, 360 entries | 23.97 s | 7.31 s |
| Same 518 staged files, one Git process per blob then one batch process | 4.16 s | 0.095 s |

One 7.3.9 AppGL build took 45.03 s with an empty private cache. Another took 19.46 s with that cache, including a fresh Rust archive. Checking the two images against the original filesystem and shaders took a further 6.31 and 7.22 s respectively. The AppGL worker grew from 84,344 to 102,208 bytes with the same four dynamic dependencies. A regular Desktop worker is 98,448 bytes and contains no AppGL fault points.

## Paired 7.3.9 observations

### Third stage vertex arrays and four new pairs

The paired 6T passed all 23 planned 7.3.9 RAM replays. All used the same kernel, device tree and PR1.3 filesystem. The 21 ordinary workers were identical. AppGL and Motion used their diagnostic builds. Each replay confirmed Nokia Swipe and GLES in the original mcompositor process, FD630 rendering, synchronized flips, no CPU fallback and a clean exit.

| Accepted replays | Runs | Images captured | Readbacks | Page flips | Device time |
|---|---:|---:|---:|---:|---:|
| Desktop × 4, Motion, Apps and Settings | 7 | 284 | 319 | 13,454 | 23 min 05 s |
| Diagnostics covering 25 topics | 16 | 214 | 286 | 14,277 | 33 min 53 s |
| Total | 23 | 498 | 605 | 27,731 | 56 min 58 s |

Compared with the 27 accepted runs at `e4d23c8`, device time fell by 4 min 40 s (7.6%). The four new pairs account for 274 s. The other 19 runs retained their action order, 443 foreground and lock observations, and 533 readbacks. Summing the paired commands including preflight, transfer and verification on return gives 70 min 41 s previously and 64 min 17 s now (9.1% less). Both comparisons use one batch per version and exclude image builds and standalone host checks.

AppGL recovered from a failed client copy without drawing stale data. It also rejected short vertex buffers for both array and indexed draws. The resulting AppGL test image matched the preceding build pixel for pixel below the status bar. Four consecutive [Desktop runs](desktop.md#isolated-replays-and-performance) passed after adjusting idle time for charging notifications. All five standby transitions were present in every run.

Motion matched 179 of 179 active Home pages and 19 of 19 swaps each for Clock and Contacts. Home flip interval P95 rose from 18 to 21 ms. Frame age P95 fell from 29 to 26 ms, within the [34 ms limit](mcompositor.md#what-qualifies-as-a-pass). Of 44 captures, 22 matched pixel for pixel below the status bar, including Calculator launch and Contacts restore at +273.091 px. The Calculator raise was sampled at 33 ms (−268.034 px) on the original 300 ms curve, compared with 32 ms (−273.091 px) previously. Both samples passed against the other build’s settled image at their own offsets.

Development also used six superseded passing images and three failed runs. A Sysuid charging preview affected the first lock capture. After waiting for it, another Desktop run missed the final standby transition. The first History run passed its 22 images but failed the [startup movie check](startup_audio.py). The first sample had the right pixels and time but no matching display update. The first failed Desktop report also shows this symptom. Its cause remains unknown. A fresh History image matched all 100 distinct movie frames. All failures were retained and the original checks still apply.

All 32 temporary boots returned with unchanged A/B state and took 84 min 15 s of device time including development. Only 7.3.9 RAM images were built and checked. Resident images and the Power replay requiring a resident package were outside this batch. Physical visibility, touch, key presses, sound and vibration still need hands-on confirmation.

### Second stage pbuffers and grouped diagnostics (`e4d23c8`)

The paired 6T completed all 27 planned [7.3.9 RAM replays](retail_ui.py). Each used a fresh image with the same kernel, device tree and PR1.3 filesystem. The 25 ordinary workers were byte-identical. AppGL and Motion used diagnostic builds. Each accepted replay verified Nokia Swipe and GLES in the original mcompositor process, FD630 rendering, synchronized display updates, no CPU fallback and a clean exit.

| Accepted replays | Runs | Images captured | Readbacks | Page flips | Device time |
|---|---:|---:|---:|---:|---:|
| Desktop × 4, Motion, Apps and Settings | 7 | 284 | 319 | 13,400 | 23 min 08 s |
| Diagnostics covering 25 topics | 20 | 230 | 318 | 16,335 | 38 min 30 s |
| Total | 27 | 514 | 637 | 29,735 | 61 min 38 s |

The preceding 32 accepted replays took 67 min 15 s. Including the 96 s failed run below, this stage used 63 min 14 s of device time across 28 temporary boots. All 28 returned with unchanged A/B state. Each total represents one batch and excludes builds and host checks.

On 20 December 2026 AppGL verified recovery from failed color and depth uploads to new textures and a failed depth upload to a reused pair. The original context and pixels survived. Texture, renderbuffer and framebuffer counts returned to zero. The ordinary ARM64 worker grew from 98,448 to 101,720 bytes and kept the same four dynamic dependencies. Both ARM32 clients were unchanged.

Four consecutive Desktop runs recorded 160 screenshots, 180 readbacks and 7,760 flips. From keyboard window mapping, first paint took 198–211 ms and settling took 542–558 ms.

Motion matched all 181 Home pages and all 19 swaps each for Clock and Contacts. Home flip interval P95 was 18 ms. Frame age P95 rose from 24 to 29 ms, within the [34 ms limit](mcompositor.md#what-qualifies-as-a-pass). Compared with the first Rust stage, 25 of 44 captures matched pixel for pixel below the status bar. These included the Calculator launch, raise and Contacts restore at +273.091, −273.091 and +273.091 px. The other captures differed in live clock content, scroll indicators or sampled animation positions. The references and timing limits were unchanged.

The first Density run returned normally but failed the [startup movie check](startup_audio.py). The first sample had the correct pixels and timestamp but no matching display update. All 12 Density images passed their own checks. The failed run remains separate. After an independent read-only device check, a new image passed with 100 distinct movie frames. Earlier 7.3.9 C captures also show this intermittent failure. Its cause is unknown. The verifier now distinguishes malformed samples, incorrect pixels, timing violations and missing display matches. Comparing 137 archived 7.3.9 startup reports and 1,680 test inputs gave identical verdicts before and after the change.

This stage covers offline RAM testing under L4. It excludes the earlier kernel, resident builds and the Power replay that needs a resident package. Physical visibility, touch, sound and vibration still need hands-on confirmation.

### First stage object tables and buffers (`d6d1a3d`)

On 20 December 2026 the AppGL diagnostic passed allocation recovery, context sharing, pbuffer destruction failure and object collection. The final texture, renderbuffer and framebuffer counts were all zero. With the [input window scheduling fix](linux739.md#input-surface-updates) and [MCE input change](linux739.md#mce-touch-activity), four consecutive Desktop replays passed with 160 screenshots, 180 readbacks and 7,775 flips. From keyboard window mapping, the first paint took 196–212 ms and settling took 539–555 ms.

Motion matched all 181 active pages during the Home sweep. Of the original swaps during uninterrupted entries, 19 of 20 for Clock and 19 of 19 for Contacts matched distinct displayed pages. The [motion checks](mcompositor.md#what-qualifies-as-a-pass) allow one coalesced tick. Home flip interval P95 was 18 ms. Frame age P95 was 24 ms against a 34 ms limit. At displacements of +273.091, −273.091 and +273.091 px, the Calculator launch, Calculator raise and Contacts restore matched the earlier 7.3.9 C worker pixel for pixel below the status bar. Menu dismissals sampled different subpixel offsets on the original curve. No reference or time limit changed.

The 32 fresh [7.3.9 RAM cases](retail_ui.py) passed on the paired 6T. All used the same kernel, device tree and PR1.3 filesystem. The four Desktop images differed only in init and the D-Bus machine ID. The ordinary ARM64 worker was identical in 30 images. AppGL and Motion used their respective diagnostic builds. Each run verified the original mcompositor, Nokia Swipe and GLES in the same process, FD630 rendering, completed display updates, clean exit and unchanged A/B state.

| Scope | Runs | Images captured | Readbacks | Page flips |
|---|---:|---:|---:|---:|
| Desktop × 4, Motion, Apps and [Settings](linux739.md#mce-touch-activity) | 7 | 284 | 319 | 13,422 |
| Isolated diagnostics, including both raster resolutions | 25 | 249 | 357 | 18,692 |
| Total | 32 | 533 | 676 | 32,114 |

The first Wallpaper preflight could not find the paired phone. It stopped before issuing a request. Two independent read-only checks matched the handset and slot state. The table counts the subsequent run on a fresh verified image. Earlier failures and instrumented runs remain separate. The earlier C comparison used the same 7.3.9 kernel.

This covers the offline RAM portion of L4. Power [requires a resident rehearsal](build.py) and was outside this run, as were the earlier kernel and any installed build. Automated playback cannot confirm physical visibility, touch, sound or vibration.
