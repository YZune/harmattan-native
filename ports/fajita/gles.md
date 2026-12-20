# Rust in the 6T GLES worker

[简体中文](gles.zh-CN.md) · [Linux 7.3.9](linux739.md) · [Motion checks](mcompositor.md) · [Validation levels](README.md#validation-levels-and-evidence-reuse)

## Progress and trade-offs

The migration targets resource lifetimes and data transfers in the ARM64 userspace renderer. An invalid call in one context must leave the other contexts usable. Rust can test this property with a failing allocator before a phone run. The ARM32 adapters still read application memory and prepare packets. C still manages EGL, GBM, Mesa and dispatch. The [FFI layer](gles/lib.rs) and the allocator still require manual review of pointer lifetimes.

| 7.3.9 RAM revision | New Rust responsibility | Lines in `gles-worker.c` | Rust tests | Desktop worker bytes |
|---|---|---:|---:|---:|
| `37083ad` | C baseline | 2,998 | 0 | 81,736 |
| `d6d1a3d` | Object names and buffers | 2,265 | 13 | 98,448 |
| `e4d23c8` | Pbuffer ownership and handoff | 1,963 | 21 | 101,720 |
| `996b2de` | Vertex arrays and draw bounds | 1,911 | 27 | 107,016 |
| Pixel transfers | Pixel store, transfer lengths and PVRTC1 | 1,906 | 32 | 109,232 |

The C file shrank by 36.4% and the worker executable grew by 33.6% from the baseline. The line count covers one translation unit and excludes headers such as the former PVRTC decoder. It cannot measure the fraction of the port completed. The tests catch specific lifetime, range and recovery errors. We have no comparable defect-rate data across revisions. Startup timing, application memory and driver behaviour on hardware still need device evidence.

The [pixel transfer cases](#pixel-transfers) illustrate where the checks belong. After a rejected alignment change, the next call needs the last valid stride on both sides. The client must preserve that stride before reading application memory. The Rust worker independently checks the resulting packet against its own context. Testing only the worker would miss padding overwritten by the client. The [startup film](linux739.md#reading-the-film-before-home-appears) required separate timing measurements in the display process.

The first three Rust batches reduced accepted boots from 32 to 27 to 23. Summed device time fell from 67 min 15 s to 61 min 38 s to 56 min 58 s, a 15.3% reduction across the three batches. The [grouped diagnostics](#grouped-739-diagnostics) share startup work. These measurements exclude development attempts and do not establish a rendering speedup.

For a like-for-like comparison, the 15 diagnostics now covered by six groups took 1,490, 1,150, 874 and 876 device seconds in successive Rust batches. All four used the same 7.3.9 kernel, device tree and PR1.3 filesystem. The current groups save nine boots and 10 min 14 s (41.2%) against the individual runs. The latest change adds pixel checks inside AppGL without another boot.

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

### Four pairs added at `996b2de`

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
- [Pixel store](gles/pixels.rs) keeps independent pack and unpack alignments per context. Both sides retain the last valid alignment when Mesa rejects a change. The ARM32 adapters copy just the pixels in each row. The worker checks the length including gaps between rows, the upload header and the separate readback limit. Supported transfers too large for the channel report `GL_OUT_OF_MEMORY` before copying data. An odd-width X pixmap temporarily uses four-byte unpack alignment if needed.
- The [PVRTC1 decoder](gles/pvrtc.rs) accepts the square, level-zero 4 bpp textures used by the original progress indicator. It checks the dimensions and compressed length before allocating RGBA storage. It reads one eight-byte block at a time and reuses interpolated columns. The synchronous upload callback can read the output only until it returns. If the decoder cannot allocate the output buffer it skips the Mesa upload.
- All six model and decoder modules forbid unsafe Rust. Tests cover genuine allocation failure, named AppGL faults, rollback, counter wrap, context isolation and immediate name reuse. Independent models check 100,000 texture operations and 20,000 buffer operations with fixed seeds. The [pbuffer tests](gles/pbuffer_tests.rs) run another 10,000 operations covering shared and independent contexts, pixel retention and final release. The [vertex tests](gles/vertex_tests.rs) compare 20,000 layouts with a separate model. The [AppGL device diagnostic](tests/appgl.c) also exercises color and depth upload failures on new textures and a depth upload failure on reused textures. It checks both draw paths with a short VBO and verifies that a failed vertex copy leaves the target untouched before a successful redraw.
- The two ARM32 adapters share a SONAME. Their private link destinations follow the full guest path, and each probe links to its own adapter. The worker link cache includes the freshly compiled Rust archive. Compiler inputs, boot image identities, original files and returned reports remain subject to their normal checks.

## Local measurements

### Pixel transfers

The quick check passed 149 entries and the extended check passed 370, including the 32 Rust tests as one entry. The [C ABI test](tests/gles_objects.c) compared client and worker decisions for 180,312 combinations of width, height, format, type and alignment. The [Rust tests](gles/pixel_tests.rs) also check exact buffer limits, context reuse, allocation failure and reference pixels from the previous C decoder.

A separate host replay isolated nine calls or sequences in the ARM32 client source. At `996b2de` six hit the invalid-packet exit and one overwrote readback padding. All nine passed after the change. These are synthetic cases, including multiple paths to the same failure. The two Xvfb configurations also passed the 7.3.9 keyboard, lock and overlay stress tests with address and undefined-behaviour sanitizers.

The old C decoder and the production Rust archive agreed byte for byte on 1,404 synthetic cases and 12 decodes of six original PR1.3 textures in RGB and RGBA modes, covering 71,365,632 pixels. A separate run exercised all 65,536 encodings of each endpoint with the four modulation codes in both modes. All 131,072 comparisons matched.

For the four 2048 × 2048 originals, the first Rust decoder took 1.393 times as long as C on the host. Reusing interpolated columns brought the median ratio to 0.995 (range 0.955–1.027). Five rounds alternated the two Rust implementations. Each image and round provided one ratio of medians from seven alternating Rust and C samples, including allocation and release. This measures host decoding only. The final difference from C is within the observed variation.

Compared with `996b2de`, the Desktop worker gained 2,216 bytes. Its BSS fell from 4,752 to 4,496 bytes. AppGL grew from 111,288 to 113,496 bytes and Motion from 107,328 to 109,536 bytes. Both ARM32 adapters changed. The dynamic exports, SONAMEs and dependencies of both adapters and the worker stayed the same in all three builds. The packet and channel sizes are unchanged.

### Checking the panel readback on the host

[The verifier](verify.py) still checks every scanline, horizontal repeat and RGB channel. Each group of nine panel columns covers four logical columns at 1× or eight at 2×. Strided slices process the 120 groups per line together. The host temporarily keeps one row per logical scanline, at most 5.3 MiB of RGB data. The panel image, original PNG checks and X11 hash stay unchanged.

On the same 40 Desktop captures, the median time to decode and invert the panel mapping fell from 2.820 to 0.242 seconds over five alternating rounds. A separate five rounds of full offline verification of that replay, including the image, shaders, original filesystem and hardware report, took 11.233 and 9.557 seconds at the median (14.9% less). Both versions returned identical reports in every round.

For each capture, the old and new readers produced the same bytes including the status bar. This covered all 498 captures at `996b2de` and all 498 in the pixel transfer batch, with eight at double resolution in each. Of 116 altered samples, both rejected 66 with inconsistent columns and eight with inconsistent rows or content outside the viewport. The remaining 42 changed a column without a repeat and failed the original hash comparison. [The regression test](tests/test_port.py) generates both mappings independently and changes each channel in the last group of columns.

### Vertex arrays (`996b2de`)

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

### Fourth stage pixel transfers

The paired 6T passed all 23 planned RAM replays on 7.3.9. Every image used the same kernel, device tree and original PR1.3 filesystem as `996b2de`. The 21 ordinary workers were byte-identical to one another. AppGL and Motion used diagnostic builds. The original mcompositor loaded Nokia Swipe and GLES in the same process. Every run used FD630 with synchronized flips, no CPU fallback and no driver errors. A second offline verification reproduced each report.

| Accepted replays | Runs | Images captured | Readbacks | Page flips | Device time |
|---|---:|---:|---:|---:|---:|
| Desktop × 4, Motion, Apps and Settings | 7 | 284 | 319 | 13,578 | 23 min 07 s |
| Diagnostics covering 25 topics | 16 | 214 | 285 | 14,615 | 33 min 55 s |
| Total | 23 | 498 | 604 | 28,193 | 57 min 02 s |

Both batches ran the same 1,119 actions and matched foreground and lock state at all 498 observations. Both required 596 readbacks including four fixed checks per run and six extra density checks. A flip after the last capture triggers another read before exit. This happened nine times previously and eight now, with the difference in Subscriptions. Device time grew by four seconds. The paired commands including preflight, transfer and verification took 63 min 55 s, down from 64 min 17 s. These are single batches excluding builds and separate offline checks.

AppGL passed padded 3 × 2 transfers, subimage updates, rejected alignment changes, odd-width X pixmaps, PVRTC1 and recovery after allocation failure. The test image matched below the status bar. Four consecutive Desktop runs each passed all five standby transitions. Of 160 captures, 128 matched below the status bar. Differences involved the clock, scrollbar and scroll position in the guide and its task card. Guide rows in the overlapping regions matched after accounting for the scroll offset.

Motion matched all 182 active Home pages and 19 swaps each for Clock and Contacts. Home flip interval P95 moved from 21 to 18 ms and frame age P95 from 26 to 33 ms. The [limits](mcompositor.md#what-qualifies-as-a-pass) are 25 and 34 ms respectively. Of 44 images, 24 matched below the status bar, including Calculator launch and Contacts restore at +273.091 px. Calculator raise was sampled at 32 ms (−273.091 px) versus 33 ms (−268.034 px) previously. Both samples matched the other build’s settled frame at their own offsets.

Home managed 59.05 flips/s, up from 58.01, but had only 1 ms of frame age margin. From the start of a read to the return of the X image, the mean rose from 1.85 to 1.94 ms. From that return to flip completion the mean rose from 18.65 to 19.97 ms and P95 from 23.41 to 30.19 ms. In the separate Settings scroll tests, regular and double-resolution output fell from 55.15 and 35.06 to 51.26 and 32.93 flips/s respectively. All 103 changed frames in the latter used double-resolution text. Each version has only one accepted sample per test. These measurements cannot establish a sustained change in rendering speed.

All 23 runs matched 100 distinct [startup film frames](linux739.md#reading-the-film-before-home-appears). The 20 runs recording per-page grids also matched their exact order. Motion, Settings and Wallpaper retain timed sampling. Across the 1,980 comparable film intervals, P95 fell from 53.57 to 44.02 ms. X11 reads across all 23 sessions fell from 51,103 to 43,545 (14.8%). The display process now responds to XDamage during playback. These observations cannot isolate the effect of the Rust code.

Development also used five superseded passes, four instrumented runs and four failed runs. Before the display change, two Desktop runs missed the first film frame and another sampled the keyboard source only 10.286 ms apart. The first Motion run missed an intermediate frame on the third menu dismissal, capturing 43 images. All failures were retained. The final Motion run captured all five dismissals under the original checks.

All 36 temporary boots returned with unchanged A/B state, using 91 min 23 s on device. Only 7.3.9 RAM images were built and checked. The resident package and its Power replay were excluded. Visibility, touch, physical keys, sound and vibration still need hands-on confirmation.

### Third stage vertex arrays and four new pairs (`996b2de`)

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
