# Rust in the 6T EGL adapters and GLES worker

[简体中文](gles.zh-CN.md) · [Linux 7.3.9](linux739.md) · [Motion checks](mcompositor.md) · [Validation levels](README.md#validation-levels-and-evidence-reuse)

The [shared graphics code](../../docs/layering.md) provides two native window types. The 6T selects `FD630` and [GBM](../../adapters/graphics/gbm_surface.h). The 1× desktop retains its Xorg hand-off. Application workers and profiles without sharing use copies. Guest EGL pbuffers still use separate FBOs. Startup checks the entire renderer name reported by Mesa and rejects other GPUs and software fallback.

## Progress and trade-offs

The two ARM32 adapters use Rust to manage EGL ownership, GLES buffer copies, vertex attributes, draw bounds, data transfers and client connections. The ARM64 worker uses Rust for renderer objects, data transfers and GLES protocol checks. An invalid call in one context must leave the others usable. The C entry points fill operation codes and arguments. Rust reserves packet space, reads inline indices and copies pixel rows. The worker uses C for EGL, GBM, Mesa and dispatch. Review pointer lifetimes at the [EGL](../../adapters/graphics/egl/lib.rs), [GLES client](../../adapters/graphics/egl/client.rs) and [worker](../../adapters/graphics/gles/lib.rs) interfaces and in both allocators.

| 7.3.9 RAM revision | New Rust responsibility | Lines in `gles-worker.c` | Rust tests | Desktop worker bytes |
|---|---|---:|---:|---:|
| `37083ad` | C baseline | 2,998 | 0 | 81,736 |
| `d6d1a3d` | Object names and buffers | 2,265 | 13 | 98,448 |
| `e4d23c8` | Pbuffer ownership and handoff | 1,963 | 21 | 101,720 |
| `996b2de` | Vertex arrays and draw bounds | 1,911 | 27 | 107,016 |
| `493ceb7` | Pixel store, transfer lengths and PVRTC1 | 1,906 | 32 | 109,232 |
| `5d2a6b4` | Display lifetime and EGL image tokens | 1,887 | 37 | 110,368 |
| `2a083c2` | Uniform element names, response lengths and allocation failures | 1,842 | 43 | 116,416 |
| `8ccf581` | EGL lifetimes, draw/read binding and rollback | 1,614 | 51 | 123,536 |
| `4f1455b` | Variable packets, query replies and error propagation | 1,494 | 57 | Not measured |

Through stage seven the C file shrank by 46.2% and the Desktop worker executable grew by 51.1% from the baseline. The line count covers one translation unit and excludes the former PVRTC and uniform query headers. It cannot measure the fraction of the port completed. The tests catch specific lifetime, range and recovery errors. We have no comparable defect-rate data across revisions. Startup timing, application memory and driver behaviour on hardware still need device evidence.

The [pixel transfer cases](#pixel-transfers) illustrate where the checks belong. After a rejected alignment change, the next call needs the last valid stride on both sides. The client must preserve that stride before reading application memory. The Rust worker independently checks the resulting packet against its own context. Testing only the worker would miss padding overwritten by the client. The [startup film](linux739.md#reading-the-film-before-home-appears) required separate timing measurements in the display process.

The first three Rust batches reduced accepted boots from 32 to 27 to 23. Summed device time fell from 67 min 15 s to 61 min 38 s to 56 min 58 s, a 15.3% reduction across the three batches. The [grouped diagnostics](#grouped-739-diagnostics) share startup work. These measurements exclude development attempts and do not establish a rendering speedup.

During the seven Rust stages, the same 15 diagnostics took 1,490, 1,150, 874, 876, 877, 872 and 873 device seconds. All used the same 7.3.9 kernel, device tree and PR1.3 filesystem. The six groups used in stage seven saved nine boots and 10 min 17 s (41.4%) against the individual runs. AppGL checks pixel transfers, image lifetimes, uniform allocation failures, thread exit and draw/read rollback in one boot.

Stages eight to ten cover the [scanout queue](scanout.md), [touch input](scanout.md#touch-input) and [lock and standby](scanout.md#lock-and-standby) in the separate display bridge. Stage eleven returns to the GLES worker for [protocol checks](#gles-protocol-checks). Stage twelve moves [EGL ownership](#arm32-egl-ownership) into the two ARM32 adapters. Stage thirteen covers [ARM32 buffer and draw state](#arm32-gles-buffers-and-draws). Stage fourteen covers [ARM32 GLES transfers](#arm32-gles-transfers). Stage fifteen covers the [ARM32 GLES channel](#arm32-gles-channel). The table counts worker tests only.

## ARM32 EGL ownership

The application and compositor each link a private copy of the same ARMv7 Rust archive. Each adapter has a zero-initialized 4,744-byte [display store](../../adapters/graphics/egl/display.rs). Its 16 contexts and 16 surfaces keep their original handle tags and generation fields. A slot retires when its generation runs out. The [C adapter](../../adapters/graphics/egl-window.c) owns Xlib resources and keeps the current context handle in thread-local storage.

A context holds its draw and read surfaces exclusively. After a destroy request, public lookups fail immediately. The current thread can keep using its binding until it releases it or switches successfully. A rejected switch leaves the previous binding in place. The [driver callbacks](../../adapters/graphics/egl_objects.h) run synchronously under the GL lock and cannot re-enter the store. Rust identifies the last context in a group, frees the client buffer copies and reports the slots ready for release. C frees X11 resources. Thread exit flushes outstanding commands before freeing thread-local storage.

[Texture units](../../adapters/graphics/egl/images.rs) belong to a context. Texture names belong to a share group. Deleting a name leaves peers bound to the old storage until they release it. Reusing that name creates a distinct binding. The compositor's [Rust pixmap registry](../../adapters/graphics/egl/pixmaps.rs) tracks each EGLImage import and its texture siblings. A handle can expire while its siblings still read the backing. The Xlib free hook and the registry share the display lock. A deferred free follows the last surviving import. Display termination waits for the last binding and invalidates the remaining handles.

The GL lock protects the separate list of texture siblings. Rust selects bound textures once per frame. A final direct paint can force another sample in the same frame. The [C adapter](../../adapters/graphics/egl_pixmap.h) uses snapshots for XDamage, XShm and GL calls. For pixmaps with shared writers it still compares live pixels even without damage events. The [X11 tests](tests/upload.h) cover both paths, repeated releases and immediate texture name reuse.

## ARM32 GLES buffers and draws

Both [GLES adapters](../../adapters/graphics/gles-client.c) link the same [private interface](../../adapters/graphics/gles_arrays.h). The GL mutex covers the Rust store and synchronous callbacks. A callback can submit a packet but cannot re-enter the store. Pixmap preparation finishes before the adapter asks Rust to emit vertex data.

After a successful switch, [thread-local storage](../../adapters/graphics/egl_client.h) holds the worker's context token. Rust looks up the [client context](../../adapters/graphics/egl/buffers.rs) by token, so moving another context during removal cannot change the binding. Each context starts with four-byte [pack and unpack alignment](../../adapters/graphics/egl/pixels.rs). Invalid changes reach the worker for error reporting and leave both client strides intact.

The [location cache](../../adapters/graphics/egl/locations.rs) holds up to 128 nonnegative attribute and uniform replies. The key includes the share group, query type, program and complete name, including its terminator. Names over 48 bytes go to the worker every time. Relinking or deleting a program clears its entries. Closing the last context in a group clears that group. A full cache or allocation failure leaves the query result intact.

* [Buffers](../../adapters/graphics/egl/buffers.rs) share names and bytes within each group. Deleting a name detaches the current context. A peer can keep the old allocation through an index binding or even a disabled attribute. A failed bind or upload leaves the previous binding and bytes intact.
* [Vertex attributes](../../adapters/graphics/egl/vertices.rs) capture the current buffer or a client pointer when defined. Only a buffer offset can enter a metadata packet. Each draw copies enabled client arrays in slot order through the last element, excluding trailing stride padding. A detached offset cannot become a client address.
* [Draws](../../adapters/graphics/egl/draw.rs) use the first vertex and count or scan byte and little-endian short indices. A bound element buffer supplies its own bytes, including at odd offsets. The client sends the maximum index plus one. The ARM64 worker independently checks the draw against its own storage.

The [model tests](../../adapters/graphics/egl/array_tests.rs) cover name reuse, allocation failures, pointer lifetime, stride arithmetic and both index sources. The [C test](tests/gles_arrays.c) checks callback arguments, record limits and packet words.

## ARM32 GLES transfers

Both adapters use the same [transfer interface](../../adapters/graphics/gles_transfer.h). The [packet code](../../adapters/graphics/egl/packet.rs) reserves a 48-byte header and rounds each payload up to a four-byte boundary inside the 8 MiB batch. It bounds vector sizes and shader strings before copying. Padding never counts as payload.

The [reply decoder](../../adapters/graphics/egl/reply.rs) checks the acknowledged byte count against the destination capacity. A name includes a terminator on the wire, a log omits it and a word array contains only whole words. An empty error reply leaves query storage intact. The [pixel code](../../adapters/graphics/egl/pixels.rs) copies active bytes only, with no padding after the last row. X pixmap uploads exchange red and blue, preserving premultiplied alpha for translucent sources. The [C tests](tests/gles_transfer.c) compare record placement and pixel layout with the previous [C implementation](tests/gles_layout.h).

## Compositor buffers

Only the 1× compositor’s [GBM worker](screen_gbm.h) receives a private channel to Xorg. A native swap locks a single-plane linear ARGB8888 buffer. A [common layout check](../../adapters/graphics/dmabuf.rs) bounds its pitch and allocation. Xorg matches a one-use ticket from the EGL request with the descriptor from the worker. The [Rust owner](../../adapters/graphics/gles/screen.rs) keeps one displayed buffer and at most one pending offer. A matching Xorg receipt releases the retired buffer. On refusal the worker reads the same pending buffer into MIT-SHM before unlocking it. This preserves one native swap and one client notification.

[Screen input](scanout.md#shared-screen-input) describes the separate Xorg-to-Turnip loan. A worker swap does not establish that its pixels reached the display. The [worker test](tests/screen_front.c) checks out-of-order receipts and recovery of the same buffer. The [DDX test](tests/screen.c) exercises the real request handler, descriptor transfer, initialization failure, clipped updates, raster writes, new pixels in a reused mapping, descriptor lifetimes and a wrong completion ticket. The [host Vulkan checks](tests/run_gpu.py) include a [reader test](tests/screen_reader.c) with simulated Vulkan imports. It keeps the GBM buffer empty and checks the independent reference against the populated root. It rejects a stale generation and distinguishes a failed import from a submitted job that lost its release fence. The [GPU test](tests/gpu.c) switches between packed and padded input on the same target while poisoning the unused upload. The phone checks actual DMA-BUF imports and release fences.

## ARM32 GLES channel

The [transport](../../adapters/graphics/egl/transport.rs) stores the thread identity, context and both surface tokens with the first record of a batch. A different owner, binding or insufficient space submits the old batch first. Thread exit flushes only that thread's pending bytes. The shared header belongs to the worker until a matching byte count comes back. A missing or mismatched acknowledgement or an oversized reply ends the connection.

The compositor borrows socket 0. An application owns its socket, including during connection setup. The [native callbacks](../../adapters/graphics/gles_connection.h) check peer credentials, receive a single descriptor and map a regular file of exactly the channel size. Rust closes the temporary descriptor after the mapping attempt, releases an owned socket on failure and clears the store before unmapping. The [C tests](tests/gles_transport.c) exercise actual descriptor transfers, rejected ancillary data, mapping sizes, repeated close and reconnect. The broker and the wire format stay unchanged.

On a dedicated blocking socket the [receiver](../../adapters/graphics/gles_io.h) waits in `recvmsg` itself. The client sets a five-second receive timeout once per connection and falls back to the original timed poll if that fails. The worker waits for the next packet or disconnect. Both sides retry interruptions and reject short, oversized or truncated packets. [Packet tests](tests/gles_wire.c) cover both waiting paths and expiry.

The [worker](../../adapters/graphics/gles/objects.rs) checks the expected slot of a generated name before scanning. A hit must still be visible and match the exact name. Explicit IDs, deleted instances retained in other contexts, name reuse and compaction can all invalidate the guess. Private Mesa IDs need collision checks after the first wrap. [Buffer cleanup](../../adapters/graphics/gles/buffers.rs) skips scans while all buffers are named and a context still owns the group. Closing the last context releases every remaining buffer.

In a host test on 24 December 2026, two threads exchanged 120,000 local datagrams per implementation in alternating runs. Median round-trip time across 4,000-message blocks fell from 5.97 to 5.64 µs. A separate optimized Rust test mixed texture binds, buffer lookups, rebinds and collection. With 128 objects, six runs of 40,000 iterations gave median times of 119 → 9 ns for consecutive names and 125 → 74 ns after deleting and replacing every seventh name. Eight irregular names took about 21 ns in both versions. Checksums matched.

The paired 6T [AppGL test](tests/appgl.c) exercises repeated creation, binding, reuse and deletion. Summing the first and last 200 iterations for each of the three object types gave 75.94 ms on `c6d278d` and 78.51 ms on the [frozen candidate](scanout.md#frame-delivery-after-c6d278d). The intermediate transport trial took 67.46 ms. These device samples show no consistent improvement for small, short-lived object sets.

## GLES protocol checks

The [generator](../../adapters/graphics/gles_api.py) produces the C and Rust operation tables from the same list. The ARM32 packet layout and operation numbers stay fixed. The worker copies one 48-byte header before calling the [private interface](../../adapters/graphics/gles_protocol.h).

* [Packet decoding](../../adapters/graphics/gles/wire.rs) checks the padded extent within the 8 MiB batch before reading a string terminator. Vector widths, object counts and binary lengths must match the unpadded payload. Pixel and vertex checks still use the current context. A malformed record stops dispatch.
* [Query replies](../../adapters/graphics/gles/reply.rs) check capacities before Mesa runs and actual counts before publishing a reply. Active names carry a 12-byte header and a terminator. Logs and shader source omit the terminator on the wire. Only the final command publishes a reply.
* [Error handling](../../adapters/graphics/gles/errors.rs) keeps up to eight saved errors per context. `glGetError` returns saved errors in order, then the driver's errors, then the first pending synthetic error. Recoverable failures clear the reply length and allow the next command to run. A failed location lookup returns −1 on allocation failure. EGL failures leave the GL queue alone.

The [Rust tests](../../adapters/graphics/gles/protocol_tests.rs) cover truncation, count limits, driver replies and error ordering. The [C ABI test](tests/gles_protocol.c) compares every `BufferSubData` payload length from zero through 8 MiB with the ARM32 record size and rejects every valid record cut one byte short.

## Edit and check

Run from the repository root with Python 3.12+, Git, a host C compiler and Rust. The tested Rust toolchain is 1.100.1 with the host standard library, `aarch64-unknown-linux-musl` for the worker and display bridge, and `armv7-unknown-linux-gnueabihf` for both EGL adapters and the shared Xorg driver. With rustup, preinstall the targets using `rustup target add aarch64-unknown-linux-musl armv7-unknown-linux-gnueabihf`. [The build](toolchain.py) checks `FAJITA_RUSTC`, then `local/rust-1.100.1/bin/rustc`, then `rustc` on PATH. The compiler and target libraries stay outside Git. No Cargo registry or download is used during a build.

```sh
P=ports/fajita
python3.12 -B "$P/check_gles.py"
```

This runs the [Rust tests](../../adapters/graphics/gles/tests.rs), [C ABI tests](tests/gles_objects.c), GLES wire and pixel tests, AppGL checks, 7.3.9 scanout tests, Desktop replay checks, cache and pairing tests, and parallel builds of the two ARM64 libraries and the ARMv7 library. Use `--egl` for the [EGL](../../adapters/graphics/egl/tests.rs) and [GLES](../../adapters/graphics/egl/array_tests.rs) client models, their C interfaces, adapter link cache, AppGL receipts and ARMv7 build. Use `--touch` for the [touch input tests](scanout.md#touch-input) alone or `--scanout` for the queue, governor, bilinear pixels, C integration and trace checks. The cache test needs Clang and LLD. If `ld.lld` is missing from PATH, this test group also looks for the LLD driver bundled with the selected Rust compiler. Image builds still use the configured cross toolchain. The [MCE touch stream test](linux739.md#mce-touch-activity) uses pkg-config and host GLib development files. Skips appear in the summary. Use this during editing without firmware, a display or the phone. After staging the intended files, add `--index` to run the [source check](../../README.md#check-the-source-offline) once the tests pass. The tests use the working tree. The source check reads the index. Shared rendering changes still need L4 hardware acceptance.

For the broader 7.3.9 check, include the app and system service tests, Motion, native helpers, image inputs, transport and replay verification. This includes the quick set once. Both modes exercise the [input deadlines](ime_deadline.h) with simulated scanout timing. The [Xvfb check](README.md#validation) additionally exercises real X11 notifications. After staging, run the following command.

```sh
python3.12 -B "$P/check_gles.py" --extended --index
```

The [card snapshot test](tests/card_wire.c) needs System V shared memory. A host may allow creation but deny attachment. In that case the test requests removal of its own segment and reports the failing operation. The extended check still fails.

## Grouped 7.3.9 diagnostics

Use the same case name for the build and paired commands below. Each command here prints a checklist without touching the device.

The 22 runs include eight offline configured Upstart runs. The current order is `motion`, `interaction`, `settings`, `apps`, then four consecutive `desktop` runs. These use the same [OverlayFS root](pr13-layer.md), `bluetooth/` and `overlay.ko` as the ordinary offline desktop. In every private core profile pin `upstart="networks"` and `pr13_sha256` for the verified `retail.z`. Keep radios off. Require the original jobs, both buses, service owners, launcher release, `INIT_DONE` and clean shutdown in addition to all existing gesture, timing and pixel checks. Record the remaining 14 runs as diagnostics. Run Power separately. An offline recheck of a previous launcher cannot qualify the new chain. The bridge, outer watchdog and paired receiver reserve an additional 30 seconds for startup on these cases, or 45 seconds for Settings. Settings also waits for the original launcher to dispatch the last standby request. Its first tap follows 8,650 ms into the script and the image is still due at 11,300 ms. The 150-second script setting, Home watchdog, gesture intervals and frame thresholds are unchanged.

For Motion, Desktop and Apps, the 60-second first clock sample budget excludes whole seconds of verified layer transfer and mount time plus the observed wait from Home to `INIT_DONE`. Cap the wait at 30 seconds. Require the two launcher samples to be 90–150 seconds apart and their interval to match the device trace to within one second. Check the clock pixels in both images. Check the first input and readback timestamps against the guest’s `INIT_DONE`. The original launcher starts two network applications and five standby apps. Motion reuses Contacts and cold-starts Calculator and Clock.

Use ambient light with the proximity sensor clear. Record darkness separately and keep missing timestamped sensor samples as failures. Choose unattended observation or interaction before boot. Idle observations give no interaction credit and cannot turn a failed panel or replay into a pass. Keep the GLES minimums of 10 for normal panels and 100 for replay.

```sh
python3.12 -B ports/fajita/check_gles.py --plan-739 quick
python3.12 -B ports/fajita/check_gles.py --plan-739 graphics
python3.12 -B ports/fajita/check_gles.py --plan-739 core
python3.12 -B ports/fajita/check_gles.py --plan-739
```

| Plan | Cases in order | RAM boots |
| --- | --- | ---: |
| `targeted` | Affected consumers from `--impact` and named cases from `--cases` | As selected |
| `quick` | AppGL, Motion | 2 |
| `graphics` | Add Raster and Retina | 4 |
| `core` | Only the configured RAM runs in checklist order | 8 |
| `full` (default) | Finish all 25 diagnostic topics and seven complete replays, including four consecutive Desktop runs | 22 |

Use [targeted acceptance](#targeted-acceptance) during incremental porting. Select a single plan. `quick` and `graphics` are prefixes of the full checklist. At the milestone, freeze the candidate and run the full list once with a separate [Power rehearsal](#separate-power-rehearsal). Version 3 keeps the version 2 order with Apps, Wallpaper and History at 11–13 before Desktop 14–17. It requires `configured-overlay` and a common layer digest on all eight core runs. The estimate adds 38 seconds per core transfer based on the trimmed layer measurement. The separate offline Power estimate uses the measured 227 seconds from USB boot to paired return, including the system package and retail layer transfers. Version 2 keeps its original session and budget checks. The reviewer keeps the original order for unversioned archives, including the 31 December result below. Keep each image, profile, one-use request and capture separate. While one run is on the phone, build and check the next image in a fresh directory. Stop on failure. If the runtime, inputs, capture or scenario change, rerun affected cases under the [validation rules](README.md#validation-levels-and-evidence-reuse). A development comparison never replaces AppGL.

The five [fixed groups](probe_groups.py) in the full list share initial Home, unlock and pan observations. They retain separate frame, process and transition checks for each topic.

Each group needs one boot. Every member and the paired return must pass. A grouped run shares startup state. Use the individual case names for cold starts and to isolate failures. Keep failed records and build a fresh image for each subsequent run. Historical group timings below measure the device interval from the paired receipts, one sample per case on the same phone and kernel.

### Full L4 on 2 January 2027

Frozen source `bcb98ea93fa1` (commit `683f709`, Git tree `6ec1ba588c3c`) passed all 22 offline RAM runs and the separate USB Power rehearsal (`23/23`) in one batch on the paired OnePlus 6T with Linux 7.3.9. Each run used a fresh image and a single ticket, with no skips, failures or retries.

| Session | Runs in checklist order | Images | Readbacks | Flips | Device seconds |
| --- | --- | ---: | ---: | ---: | ---: |
| Isolated diagnostics | 01, 03–04, 06–09, 12–13, 18–22 | 188 | 275 | 13,382 | 1,791 |
| Configured Upstart | 02 Motion, 05 Interaction, 10 Settings, 11 Apps, 14–17 Desktop | 306 | 361 | 16,133 | 2,033 |
| [USB Power](#separate-power-rehearsal) | 23 | 28 | 34 | 1,110 | 195 |
| **Total** | **23/23** | **522** | **670** | **30,625** | **4,019** |

All nine configured runs (eight OverlayFS core replays and Power) started after `INIT_DONE` and verified 36 supervised services each. All four consecutive Desktop passes (`14`–`17`) succeeded (Home 59.03–59.58 fps, P95 interval 17 ms, P95 age 13–18 ms). Power verified the locked hold, the off, restart and Fastboot previews, the original logo and shutdown sequence. The USB package stayed in RAM, and both slots returned unchanged after every boot.

The [independent review](acceptance.py) reopened all 23 images and captures, reported `full_matrix_complete: true` (`driver_completed: true`, `replays_complete: true`, `extra_unassessed: 0`), and confirmed 23/23 matching cold rebuilds. All runs recorded FD630, PR1.3 `mcompositor` with Nokia Swipe, 1–5 lux and no kernel errors.

The host suites on `683f709` passed 1,367 public tests (14 skipped), 1,367 private tests with the locked retail ext4 (1 skipped), Rust `baseband`/`cellular` tests (52 + 64 + 17), the extended GLES checks and the staged public-tree check (1,020 files). An earlier attempt on the same frozen commit passed `01-appgl` and stopped at `02-motion` when Clock's first crossfade swap followed the terminal slide swap by 2.935 ms before the next 60 Hz read; it is retained separately. This offline batch did not test human visibility, physical touch, listening, live radios or booting an installed partition.

### Full L4 on 31 December 2026

Frozen source `b63354528ad0` (commit `765ec30`, Git tree `57348316f011`) passed all 22 offline RAM runs and the separate USB Power rehearsal on one paired OnePlus 6T with Linux 7.3.9. Each run used a fresh image and a single ticket. The full batch had no skips, failures or retries. The eight core runs below were part of this batch. The earlier standalone core result counts separately.

| Session | Runs in checklist order | Images | Readbacks | Flips | Device seconds |
| --- | --- | ---: | ---: | ---: | ---: |
| Isolated diagnostics | 01, 03–04, 06–09, 16–22 | 188 | 275 | 13,365 | 1,794 |
| Configured Upstart | 02 Motion, 05 Interaction, 10 Settings, 11–14 Desktop, 15 Apps | 306 | 361 | 15,329 | 1,779 |
| [USB Power](#separate-power-rehearsal) | 23 | 28 | 34 | 1,110 | 195 |
| **Total** | **23/23** | **522** | **670** | **29,804** | **3,768** |

The core replays started after `INIT_DONE` and verified 36 supervised services each. All four consecutive Desktop runs passed the [Maliit timing and composition checks](mcompositor.md#timing-the-original-slide). Power verified the locked hold, the off, restart and Fastboot previews, the original logo and a 1,522 ms shutdown sequence. The USB package stayed in RAM. The phone returned to the bootloader with both slots unchanged after every run.

The [independent review](acceptance.py) reopened all 23 images and captures and confirmed the frozen source, order and paired returns. Every cold rebuild matched. The 9,473 original inputs and 6,069 system files common to all runs were identical. The binary comparison found no unexpected differences within each configuration. All runs recorded FD630, PR1.3 mcompositor with Nokia Swipe, 146–147 lux and no kernel errors.

The public host suite ran 1,092 tests with six original-media skips. All 1,085 6T tests with the original inputs passed, as did the extended GLES checks. This offline batch did not test human visibility, physical touch, listening, live radios or booting an installed partition.

### Paired command times on the same 6T

On 21 December 2026 we compared the 7.3.9 workflow with `8ccf581`. Each column sums elapsed times for accepted paired commands, including device time and checks inside the commands. Builds, gaps, development runs, failed attempts and the separate Power preflight and verification are excluded. Rows overlap.

| Scope | Previous seconds | Current seconds | Reduction |
| --- | ---: | ---: | ---: |
| AppGL and Motion | 313.386 | 303.935 | 3.0% |
| With Raster and Retina | 530.587 | 512.048 | 3.5% |
| Navigation and communications | 279.488 | 198.358 | 29.0% |
| All named replays | 3,631.362 | 3,471.347 | 4.4% |
| Full L4 including Power | 3,827.741 | 3,667.350 | 4.2% |

The previous order reached the fourth graphics result at boot 16 after 2,706.691 seconds. It now arrives at boot 4, mainly because of the new order. Eighteen replays requested the pack early. Navigation and communications shared eight opening actions and four observations. All later actions, foreground and lock checks were retained. All 22 named replays passed independent verification.

The work took 41 paired commands totalling 6,798.355 seconds. Alongside the 23 accepted runs there were four development runs, six passes superseded when repeating a sequence and eight failures. Failures involved a host module change, a clock edge pixel, Gallery content, keyboard animation and the first startup film frame. We retained the failed records and all original criteria. Desktop required four consecutive passes. A/B state was unchanged on every return.

### Navigation and communications in one boot

`navigation_comms` runs Maps, Drive, Phone with Messaging, then Mail. Each transition starts one second after a captured Home. The original clients, touches, relative timings and process inspections are unchanged. Phone inspection follows the compose screen and precedes the inbox. Mail inspection follows its account page. The verifier requires all three ordered handoffs, seven swipe returns, the original frame checks and the final two-second drain within 150 seconds. The earlier `navigation` and `communications` pairs remain available separately.

On 7.3.9 offline UI boots other than Desktop and Power the loader may request the pinned hardware pack once the core services, power guard and USB configuration are ready. Panel observation still runs in full. Drivers wait for both panel sampling and successful pack verification. A late USB configuration takes the existing path after panel sampling. Desktop retains the original request after panel sampling. Two trials with earlier transfers showed incorrect ordering of Gallery photos with the same creation time. Power retains its separate USB system package flow. After a complete capture, the host checks for fastboot every 250 ms for up to eight seconds with the original return deadline, identity, battery and A/B checks.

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

## Targeted acceptance

Use the [impact rules](README.md#commits-and-milestones-for-incremental-pr13-porting) to choose original clients. During development, start with one to three cases that can expose the change. Add all affected consumers, lifecycle, recovery and hardware checks before signing off that scope. The following commands only list cases. An explicit `--out` also checks available space for a new private batch.

```sh
python3.12 -B ports/fajita/check_gles.py --plan-739 targeted --impact phone
python3.12 -B ports/fajita/acceptance.py plan --stage targeted --cases desktop interaction apps
python3.12 -B ports/fajita/acceptance.py plan --stage targeted --impact tracker --cases history --out "$BATCH"
```

[Impact suggestions](replay_plan.py) are starting points. `session` selects Desktop, Interaction and Apps. `phone` selects Desktop, History and Navigation/Comms. Combine names after `--impact` and add explicit names after `--cases`. The planner keeps the first occurrence of each case, with suggestions first. A group and an individual cold start are different cases.

Version 4 moves `--cases angrybirds` to the configured offline OverlayFS desktop. Pin `upstart="networks"` and `pr13_sha256` as for a core replay. The game must run after `INIT_DONE` and use the same retail layer as any other OverlayFS replay in the batch. The full checklist stays at 22 RAM runs plus Power. Version 3 plans retain the isolated game session for offline review.

`--impact media` selects Media and Apps on the configured offline RAM desktop. Media uses retail content actions to open two photos, a track, a relative M3U and the track again. Apps checks the launcher and player separately. At a milestone run `--cases media` once and use `full` on the same candidate for Apps, four consecutive Desktop runs and the rest of the checklist, ending with separate Power. Media is additional to the 22 RAM runs. Use the separate [Power](#separate-power-rehearsal), [camera](desktop.md) and [read-only layer](pr13-layer.md) procedures for their special packages.

`--impact local-actions` selects Local Actions, Desktop and History in that order. On the configured offline desktop, Local Actions runs the original `lca-tool` as the session user to open a saved contact from a fixed `tel:` string via `--string`, return home and open a local unread message by event ID. Check both pairs of bus names, processes, windows, the sender of the read notification, Tracker readbacks and frames. Fixtures live only in the temporary user volume. Desktop covers standby and ordinary launches. History retains its separate call, contact rename and conversation lifecycle checks. Use `--impact local-actions media` when changes affect both routes. It selects each of the five checks once. Schedule full acceptance independently. Targeted checks run only the selected cases.

Read `runs`, `sessions` and `topics` together. Check that a shared service has a consumer in configured RAM. A topic list cannot show who requested activation or whether a client recovered. `estimated_device_seconds` uses the 31 December paired return times and excludes builds, host checks and extra runs. It is null for any unmeasured case. Estimates never set timeouts.

### Run on the paired 6T

The [foreground driver](replay_driver.py) reads the frozen plan from [acceptance.py](acceptance.py). Follow the [physical device precautions](README.md#physical-device-precautions) and use the [verified build inputs](#build-one-739-ram-image). Set `P=ports/fajita`, `BATCH` to a new private directory and `FASTBOOT` to the executable path. Set `PHONE` to a private JSON file with exactly the independently verified `model`, `serial_sha256`, `panel_usb_id` and `ab` fields. Keep it out of Git.

**The following command requests temporary offline boots.** The Tracker example runs Desktop, Apps, Search and History in order. For a milestone replace the entire selection with `--stage full` in both plan and run. The driver verifies each build, pins the image and payload in a fresh profile, checks the phone and makes one request. Once the request is recorded, one worker prepares at most the next image and checks the current one with `--compare-with`. Both the paired return and the offline work must succeed before the next preflight. Stop on failure and keep all evidence.

```sh
python3.12 -B "$P/acceptance.py" run --stage targeted --impact tracker --cases history --out "$BATCH" -- \
  python3.12 -B "$P/replay_driver.py" --paired-offline --phone "$PHONE" --fastboot "$FASTBOOT" \
  --linux-739 "$D/k739/bundle" --rootfs "$ROOTFS" --packages "$D/packages" --hardware "$D/hw-cache" \
  --power-context "$D/headers" --touch-context "$D/headers" \
  --mcompositor "$D/mesa/install/usr" --xorg-inputs "$DUMMY_INPUTS"
```

Review the original directory offline, even if the driver stopped. Use a fresh output filename for each review.

```sh
python3.12 -B "$P/acceptance.py" review --stage targeted --out "$BATCH" --rootfs "$ROOTFS" > "$BATCH/review.json"
python3.12 -B "$P/acceptance.py" review --out "$BATCH" --rootfs "$ROOTFS" --only 01-desktop > "$BATCH/desktop-recheck.json"
```

- `review` reads the recorded selection. Repeat the selectors to require the same ordered cases. New exit receipts bind the original plan digest. Compare actual images, inputs, capture logic and scenarios before reusing any result. The native source digest includes the AppGL, EGLImage and audio test clients. It cannot establish binary identity alone.
- `prepared` marks a recorded build without a ticket or capture. `incomplete` means a spent ticket or request lacks a return. `failed` includes verification errors. Missing runs remain `untested`. Only a clean driver exit and every selected run passing can yield `replays_complete`.
- `--only` accepts one or more exact run names. It rechecks just those archives and returns success for `recheck_complete` alone, even when the original batch stopped. It never gives batch credit. Only a complete `full` review can set `full_matrix_complete`. L4 also requires independent comparisons and all affected checks. Preserve original verdicts and never combine batches.

## Manage replay storage

Run [acceptance.py](acceptance.py) in the foreground from a Git checkout. Both `run` and `review` use Git to fingerprint the working sources, including untracked files. Use the [paired driver](#run-on-the-paired-6t) above or set `DRIVER` to a local script that reads the recorded plan. Always use a fresh private `BATCH`. Use `plan --out` to check space in advance. `run` reserves space for the batch, one build at a time. For a milestone, select `full` once, including four consecutive Desktop boots and the separate Power rehearsal. Smaller scopes include [targeted](#targeted-acceptance), `quick`, `graphics`, `core` and `power`. Budget extra retained runs with `--extra N`.

```sh
python3.12 -B "$P/acceptance.py" plan --stage full --out "$BATCH"
python3.12 -B "$P/acceptance.py" run --stage full --out "$BATCH" -- sh -e "$DRIVER"
python3.12 -B scripts/scratch.py usage
python3.12 -B "$P/acceptance.py" review --out "$BATCH" --rootfs "$ROOTFS" > "$BATCH/review.json"
```

Allow 384 MiB per planned run including captures, 512 MiB for one build and the cache budget. Plans with any OverlayFS replay, including Power, reserve 1.25 GiB each for the shared layer and staging. Power adds up to 512 MiB to each for the copy in the USB package. A full 23-run plan reserves 10.375 GiB for evidence. Leave 8 GiB free on the volume. An initial trim needs a separate 9.25 GiB working allowance. To reuse a verified input, pass `--pr13-layer FILE` to `replay_driver.py`. It also accepts `--overlay-module PATH` for all OverlayFS replays. Every retry under the same top-level task in `artifacts/` or `local/` also counts against its 12 GiB limit. A serial child can use space already reserved by its supervisor. After the driver exits, the supervisor measures the batch. If the retained data exceeds the plan, it records the overrun in `exit.json`, preserves the evidence and reports failure. Review the results, register the retention reason and run `scripts/scratch.py check`.

The driver runs once. Read `$HARMATTAN_BATCH/plan.json`, put each new `RUN`, profile and log under `$HARMATTAN_BATCH`, and pass `--build-cache "$HARMATTAN_CACHE"` to named replays that use cached XZ. Put disposable files in `$HARMATTAN_SCRATCH`. Stop on any failure or unexpected phone state. The supervisor never requests or retries a boot. A missing `exit.json` means an incomplete batch. Its driver status alone cannot certify acceptance.

For offline review, use the exact directory names from `plan.json`, for example `RUN="$HARMATTAN_BATCH/01-appgl"` in a full batch. Keep each capture in `$RUN/status`. The supervisor fingerprints the working sources and the builder pins the case and manifest in `candidate.json`. The review reopens the image and original inputs, verifies the one-use ticket, capture, paired return, startup and actions, and checks order and distinct images. It never boots a phone. If a configured RAM replay fails, the reviewer independently rechecks startup, the trace and the paired return. It records `startup_only` or `startup_error` alongside the original failure. These fields give no replay credit. Keep the JSON private. `replays_complete` applies only to the selected checklist. Additional runs, affected hardware and hands-on checks need separate evidence. A core run uses the same assertions in both plans and does not count twice.

The launcher checks space before taking a ticket and removes its stamped transfer copy after dispatch. Batch exit removes the temporary cache and scratch files even on failure. After a hard kill, the next managed command recovers abandoned work. Keep every run with its receipts and payload, including failed runs. Follow the [cleanup rules](../../docs/development.md#clean-up-after-debugging).

To compare a named replay or Power offline, repeat the build command with `--compare-with "$RUN"` and a **new** `--out` for the comparison records. Omit `--run-id`. Match the original cache option exactly. Cached XZ has different block boundaries. Comparisons retain that recipe with zero cache I/O and reserve no cache space in the image builder. Both builds must pass the original filesystem and shader checks. Matching images, payloads and manifests leave digest records only. Examine `unmatched/` for differences or interrupted comparisons. Never use a comparison copy for another boot.

### Reuse images and limit cache size

All retained 6T builds use a private SHA-256 store, including ordinary desktops, wireless diagnostics, named replays, resident rehearsals, generated standalone candidates and offline `--run-id` copies. Runs under `artifacts/` and `local/` on the same volume share `artifacts/.harmattan-images/`. A separate local volume uses `local/.harmattan-images/`. Recovery still searches older per-batch stores. Elsewhere the default is `.harmattan-images/` beside the output directory, or in the quick-start workspace. To select a private store on the same volume, use `--image-store DIR` and pass `--store DIR` to the recovery commands. Keep each `image-set.json`, the store and an independent backup with the evidence. [Record the retention reason](../../docs/development.md#record-retained-builds) after reviewing a batch.

The builder checks newly assembled bytes before reusing a sealed boot image, hardware package or retail layer. Cold comparisons include `retail.z` for OverlayFS runs. The run files are read-only hard links. Do not change permissions or edit them in place. Removing a run leaves the stored objects intact. Pairing profiles, key files, captures and actual partition backups stay outside the store. Builds inside a live scratch lease share a separate temporary store that expires with the lease. Cold `--compare-with` runs bypass both stores. Matching comparison outputs may use independent clones checked byte for byte against new data. Mismatches are retained for inspection.

Use [image_store.py](image_store.py) to check the stored objects and the run. If files are missing, use `restore` in the original directory and repeat the original verification, including the capture checks. Restoration checks every digest first and refuses conflicting files. It cannot recover missing tickets, profiles or captures. It never authorizes another boot. A Power package in the store is a USB rehearsal payload. Keep real partition backups separate.

```sh
python3.12 -B "$P/image_store.py" check "$RUN"
python3.12 -B "$P/image_store.py" restore "$RUN"
python3.12 -B "$P/verify.py" "$RUN" --rootfs "$ROOTFS" --check-shader
```

The optional `--build-cache` uses a separate `.harmattan-cache` directory. Set `HARMATTAN_CACHE_MIB` before planning and building. The default limit is 1024 MiB per cache. Try 128 on small disks, or 0 to skip reads and writes while retaining the same XZ recipe. Before publication the writer evicts the least recently used verified objects to fit the byte budget. Objects over budget bypass storage. A new hardware pack larger than two thirds of the cache also bypasses storage so compiler and XZ objects can stay warm. This trades recompression for fewer evictions. The build reports these skips as `hardware_bypass` when the pack individually fits the budget. Older flat caches remain read-only and outside this budget. Neither the image store nor original downloads are evicted.

## Build one 7.3.9 RAM image

Use the verified bundle and private inputs from the [7.3.9 build](linux739.md#reproduce-offline). Set `RUN` to a new directory for each run. Keep the private cache separate. The build selects the default 7.3.9 bundle in order from `--linux-739 DIR`, `HARMATTAN_LINUX_739` and `PACKAGES/linux-739`. The example passes it explicitly. The case selector selects the original Chinese desktop, a 150-second session and parallel XZ, and rejects conflicting replay modes. To run a group, replace `CASE=appgl` below with its case name, for example `CASE=navigation_comms` for Maps, Drive, Phone and Mail.

```sh
CASE=appgl
ROOTFS="$D/retail/retail-rootfs.ext4"
python3.12 -B "$P/build.py" --linux-739 "$D/k739/bundle" --offline --replay-739 "$CASE" \
  --rootfs "$ROOTFS" --packages "$D/packages" --hardware "$D/hw-cache" \
  --power-context "$D/headers" --touch-context "$D/headers" \
  --mcompositor "$D/mesa/install/usr" --xorg-inputs "$DUMMY_INPUTS" \
  --panel-usb "$PANEL_USB_ID" --build-cache "$D/build-cache" --out "$RUN"
```

The [case list](retail_ui.py) includes `motion`, `desktop`, `apps`, `settings`, each named diagnostic and `retina` for the double-resolution raster diagnostic. For an offline image check alone run `python3.12 -B "$P/verify.py" "$RUN" --rootfs "$ROOTFS" --check-shader`.

## Run and verify one paired replay

Follow the [phone precautions](README.md#physical-device-precautions) and [isolated UI check](retail-ui.md#isolated-ui-check). Set `PROFILE` to a fresh private profile independently pinning the paired phone, A/B state, USB identity, exact image and hardware payload. For an OverlayFS replay also pin the retail layer and configured Upstart as [above](#grouped-739-diagnostics). For Settings, place the phone face up before boot with the proximity sensor clear for the [standby clock checks](linux739.md#mce-touch-activity). Keep USB connected and leave the handset untouched. The following command requests one temporary RAM boot.

```sh
python3.12 -B "$P/paired_boot.py" "$RUN" --profile "$PROFILE" --fastboot "$FASTBOOT" \
  --panel-status "$RUN/status" --rootfs "$ROOTFS" --replay-739 "$CASE" --boot --ui-check-once
```

The launcher matches the case, checks the image, embedded shaders and original files, then reads the paired phone state before consuming the one-use request. It repeats the device checks at transfer. After a complete report and paired return, it runs [the offline verifier](verify.py) with the image, original files, shaders, capture, hardware and matching probe. After verification the last line identifies the case, renderer, image and scanout counts, slot status and elapsed device time. Motion also writes a private `motion-review` directory. The command stops on failure. Preserve all records and never retry a consumed image. A probe counts only for that diagnostic. Four consecutive Desktop passes still require four fresh images. Panel reports cannot establish visibility, physical touch, sound or haptics.

The [summary](paired_boot.py) separates Home's changed frames/s, P95 flip interval and P95 age from the Settings scroll in `raster` and `retina`. The last case also reports how many changed frames used 2× text. All values come from the completed checks. Comparing them needs no extra capture or boot.

### Compare two GLES workers during development

For a separate `appgl` build add `--compare-gles "$REFERENCE"`, where `REFERENCE` is an ordinary 7.3.9 AppGL build from another worker revision. The builder checks the reference image, original files and shader, requires a byte-identical ARM32 EGLImage test client and pins a different ARM64 worker inside the new image. Add `--compare-gles` to the paired AppGL command. For a later offline check of that capture, pass both `--probe appgl` and `--compare-gles` with the standard hardware, rootfs and shader options.

Only the private EGLImage test pair restarts. It runs the current worker, the reference, then the current worker again. Each pair must exit successfully with unique PIDs and complete pixel, cross-context, restore and lifetime receipts. Each gets a fresh sealed buffer, socket pair and render descriptor. The desktop compositor, its worker and the application hub stay up. Both versions are fixed before boot. No live host commands or new binaries are accepted during the run. The reported milliseconds cover each isolated pair, including startup and exit.

### Separate Power rehearsal

Power uses the [USB system package rehearsal](resident.md#evidence-before-installation) in addition to the 22 named replays. For a fresh 7.3.9 RAM build, keep the same kernel and inputs, omit `--replay-739 "$CASE"` and `--build-cache "$D/build-cache"`, keep `--offline` and add `--chinese --parallel-xz --session-seconds 150 --resident --rehearse-rom --power-check`. The package comes from USB and stays in RAM. For this offline OverlayFS run, pin `upstart="networks"`, `rom_sha256` for `system_b.img` and `pr13_sha256` for `retail.z` in the private profile. Installation requires a separate USB Power rehearsal matching the daily candidate.

Verify the image and check the phone separately before the one-use request. Check the full capture after the paired return. The three previews never execute a power command. Power runs in resident rehearsal mode, so [the builder](build.py) leaves `UI_TRACE` off. Expect no `trace.bin` for this run. Check the menu previews, locked hold and shutdown sequence in the Power capture.

```sh
python3.12 -B "$P/verify.py" "$RUN" --rootfs "$ROOTFS" --check-shader &&
python3.12 -B "$P/paired_boot.py" "$RUN" --profile "$PROFILE" --fastboot "$FASTBOOT" \
  --panel-status "$RUN/status" --check-phone &&
python3.12 -B "$P/paired_boot.py" "$RUN" --profile "$PROFILE" --fastboot "$FASTBOOT" \
  --panel-status "$RUN/status" --boot --ui-check-once &&
python3.12 -B "$P/verify.py" "$RUN" --rootfs "$ROOTFS" --check-shader \
  --capture "$RUN/status" --require-hardware
```

## Ownership and failure handling

The [C worker](../../adapters/graphics/gles-worker.c) owns native EGL and GBM handles, Mesa calls and dispatch. Its [private C interface](../../adapters/graphics/gles_objects.h) uses one opaque store per worker and integer context tokens. Calls are synchronous on that worker's dispatch thread. The [FFI layer](../../adapters/graphics/gles/lib.rs) holds no channel pointers between calls. The [allocator](../../adapters/graphics/gles/runtime.rs) uses the worker's existing libc. The worker library runs in ARM64 userspace. The ARM32 adapters statically link their own Rust code. No new shared library is required. The kernel, shared packet format, original applications, mcompositor and Nokia Swipe are unchanged.

- The [display](../../adapters/graphics/gles/display.rs) issues separate monotonic tokens for contexts and surfaces. Each table has 32 reusable native slots. Windows and pbuffers share the surface limit. Termination retires all live tokens. Reopening the display cannot revive them. Creation stops at token exhaustion.
- Only a successful `eglMakeCurrent` publishes a context and its draw/read pair. A batch header can resume an exact binding while another thread is suspended. It cannot change either endpoint. Explicit release frees both endpoints. The [ARM32 adapter](../../adapters/graphics/gles-client.c) restores the exiting thread's state while running its destructor so the final queued commands and unbind carry the same tokens.
- [Object tables](../../adapters/graphics/gles/objects.rs) distinguish reserved names, live instances and deleted instances held by bindings. Textures and renderbuffers share the EGL group's lifetime. Framebuffers belong to one context. Deleting a name can leave a different context or an unbound framebuffer referring to the earlier instance.
- [Buffer storage](../../adapters/graphics/gles/buffers.rs) tracks array and element bindings and retains storage referenced by individual attributes. The last release runs with that group's context active. An upload prepares replacement bytes first and commits only on Mesa success. Checked byte ranges support unaligned little-endian indices.
- [Vertex arrays](../../adapters/graphics/gles/vertices.rs) store 16 enabled flags, formats and sources per context. A VBO source refers to a particular buffer instance and offset. For inline arrays Rust copies the packet to aligned storage on demand. Mesa can read that allocation until the next pointer update or context close. Growing the context table leaves these pointers valid.
- Each draw checks the final element against the current byte length, including offset and stride. Inline indices and element buffers use the same little-endian reader. A short VBO produces `GL_INVALID_OPERATION`. A failed copy blocks reuse of earlier bytes and reports `GL_OUT_OF_MEMORY`. The next successful copy restores drawing.
- Rust manages [pbuffer storage](../../adapters/graphics/gles/pbuffers.rs). Each group owns a color and depth texture pair with packed stencil where supported. Each context has its own FBO. Contexts in one group reuse the textures. Transfers across groups save both planes together. For split draw and read, Rust prepares both targets before committing either. If capture, upload, attachment or the final bind fails, it releases new FBOs and texture pairs and keeps the original owners. If the native restore also fails, the next batch must reselect the committed binding.
- Closing the last context saves all live pbuffers owned by that group before releasing any resources. If a read fails, the original GPU contents, bindings and buffers survive. EGL termination discards the surfaces without allocating snapshots. Pbuffer callbacks run synchronously with the corresponding EGL context. No callback may re-enter the Rust store or retain data pointers.
- [Texture images](../../adapters/graphics/gles/images.rs) belong to the display. Rust resolves the texture in the named source context and checks capacity before calling Mesa. It keeps up to 63 opaque Mesa handles and never dereferences them. A failed creation consumes no token. Closing the last source context leaves the images available. A failed explicit destroy preserves the token. Display termination revokes all tokens even without a current context and keeps failed releases for the next cleanup.
- The [ARM32 adapter](../../adapters/graphics/egl_pixmap.h) returns its own increasing handles for both pixmaps and texture images. Neither side reuses a token on slot reuse or display reinitialization. Both stop issuing tokens at exhaustion. An invalid target image queues `GL_INVALID_VALUE` without replacing a live texture. Immediate and deferred termination share [one cleanup path](../../adapters/graphics/egl-window.c) for texture references, XDamage subscriptions and deferred pixmap frees.
- [Pixel store](../../adapters/graphics/gles/pixels.rs) keeps independent pack and unpack alignments per context. Both sides retain the last valid alignment when Mesa rejects a change. The ARM32 adapters copy just the pixels in each row. The worker checks the length including gaps between rows, the upload header and the separate readback limit. Supported transfers too large for the channel report `GL_OUT_OF_MEMORY` before copying data. An odd-width X pixmap temporarily uses four-byte unpack alignment if needed.
- The [PVRTC1 decoder](../../adapters/graphics/gles/pvrtc.rs) accepts the square, level-zero 4 bpp textures used by the original progress indicator. It checks the dimensions and compressed length before allocating RGBA storage. It reads one eight-byte block at a time and reuses interpolated columns. The synchronous upload callback can read the output only until it returns. If the decoder cannot allocate the output buffer it skips the Mesa upload.
- The [uniform resolver](../../adapters/graphics/gles/uniforms.rs) uses the specified program’s active names and asks Mesa for each candidate location. It handles base names, structure members and array subscripts without assuming consecutive locations. The reply contains only the selected element, up to 16 words. An unknown location still goes to Mesa for the GL error and returns no data.
- Two temporary buffers hold the active name and candidate names for one query. Each can grow with a fallible allocation. A failure returns `GL_OUT_OF_MEMORY` and leaves application memory untouched. Both Mesa callbacks borrow the buffers only for the duration of the call.
- All twelve modules for resource management, data conversion, uniform queries and protocol checks forbid unsafe Rust. Tests cover genuine allocation failure, named AppGL faults, rollback, counter wrap, context isolation and immediate name reuse. Independent models check 100,000 texture operations and 20,000 buffer operations with fixed seeds. The [pbuffer tests](../../adapters/graphics/gles/pbuffer_tests.rs) run another 10,000 operations covering shared and independent contexts, pixel retention and final release. The [vertex tests](../../adapters/graphics/gles/vertex_tests.rs) compare 20,000 layouts with a separate model. The [AppGL device diagnostic](tests/appgl.c) also exercises color and depth upload failures on new textures and a depth upload failure on reused textures. It checks both draw paths with a short VBO and verifies that a failed vertex copy leaves the target untouched before a successful redraw.
- The two ARM32 adapters share a SONAME. Their private link destinations follow the full guest path, and each probe links to its own adapter. Each link cache key includes the corresponding Rust archive. The adapters keep the Rust symbols local. Compiler inputs, boot image identities, original files and returned reports remain subject to their normal checks.

## Local measurements

### Contexts and surfaces

The [display tests](../../adapters/graphics/gles/display_tests.rs) interleave three simulated threads for 20,000 operations. An independent model tracks each thread's binding and each surface's pixels. Other tests cover native slot reuse, identifier exhaustion, allocation failures, mixed GPU and CPU copies, a failed second target, and failure to restore the old context. The [C ABI test](tests/gles_objects.c) uses the same create, bind, select, destroy and terminate calls as the worker.

Compared with `2a083c2`, the regular ARM64 worker grew by 7,120 bytes, Motion from 116,736 to 123,832 bytes and AppGL from 120,928 to 128,320. The ARM32 adapters changed to handle thread exit. Dynamic exports, SONAMEs and dependencies matched in all three builds. The wire format is unchanged.

The quick and extended checks passed 153 and 376 unittest entries. Each counts the 51 Rust tests as one entry. The complete port suite passed 563 tests with Python 3.14. Rust also passed with overflow checks at optimization levels 0 and 3. The C ABI, wire and both 7.3.9 scanout configurations passed under AddressSanitizer and UndefinedBehaviorSanitizer.

### Original files and RGB checks

[Offline verification](verify.py) hashes the locked filesystem on each invocation and reads every original independently by path. One `debugfs` batch sends command echoes and binary contents through a pipe. The verifier hashes exactly the declared length in chunks and checks each echo, process exit, stderr and end of stream. Even a failed lookup for an empty file fails verification. Paired replays perform this full comparison before boot and again after return.

The [builder](../../core/pr13/retail.py) shares bytes by inode within one installation while preserving destination paths and modes. The [ELF checks](toolchain.py) feed in-memory objects to `llvm-readelf` in batches of up to 32. If the member headings do not match in order, each object gets its own invocation to keep symbol reports separate. The [link cache](build_cache.py) still checks each library's contents and the build recipe. A hit skips staging those libraries on disk.

The [extraction tests](tests/test_port.py) cover empty files, data spanning multiple chunks, aliases, embedded command echoes, reordered paths, truncation and trailing bytes. The [cache tests](tests/test_build_cache.py) cover architecture changes at the same filename and equal-length content changes. The earlier 42-entry comparison included empty files, spaces in paths and a repeated source. Both verifiers in that comparison accepted the originals and rejected five altered variants.

For the screen readback, the host packs RGB channels into native words before computing the same X11 hash over `0x00RRGGBB` pixels. The sixth and seventh stages each supplied 526 images, including Power and eight double-resolution images per stage. All 1,052 image hashes and 1,013 standalone samples matched the old calculation.

We timed ten pairs per capture on the same Mac using the same `2a083c2` images and reports. We alternated the two verifiers and reversed their starting order and the capture order after five pairs. Each command checked the image, shaders, original filesystem, screenshots and hardware counters. All 40 structured results matched the saved reports. The new verifier finished sooner in all 20 pairs. These medians cover the host command only.

| 7.3.9 capture | Images | `2a083c2` | Both changes | Time saved |
|---|---:|---:|---:|---:|
| AppGL | 6 | 3.986 s | 3.222 s | 19.2% |
| Desktop | 40 | 5.620 s | 4.359 s | 22.4% |

### Uniform queries

The old C implementation distinguished a failed allocation of the active name from invalid metadata. A failure while building an alias or array element name lost that distinction and stopped the worker. A host test reproduced this for arrays of one and two elements. The [Rust tests](../../adapters/graphics/gles/uniform_tests.rs) force the allocator to fail at each buffer and during growth, then repeat the query. They cover 1,024 active uniforms, names up to the buffer limit, all supported types and the original search bounds of eight dimensions and 4,096 combinations with an outer and inner fallback.

The [C interface tests](tests/uniforms.h) check 31 cases against the production Rust library. A separate host comparison with `5d2a6b4` agreed on all 18,125 queries with successful allocation, including misses and invalid inputs. The C harnesses for the worker interface, wire protocol and 7.3.9 display queue also passed AddressSanitizer and UndefinedBehaviorSanitizer.

On the Mac, a C harness linked the normal `no_std` archive and failed one `malloc` at a time. The base alias and indexed element each used two allocations. A later, longer name grew both buffers for a total of four. All eight failures returned the distinct out-of-memory code, released every successful allocation and allowed an immediate retry.

The regular ARM64 worker grew by 6,048 bytes. The AppGL worker grew from 114,624 to 120,928 bytes and Motion from 110,672 to 116,736. Dynamic exports, SONAMEs and dependencies matched in all three builds. Both ARM32 adapters were byte-identical to the corresponding previous builds.

The quick and extended checks passed 152 and 374 unittest cases respectively. Each count includes the 43 Rust tests as one case. All 561 host tests passed with Python 3.14. The 7.3.9 X11 handoff, keyboard and lock stress tests passed with both ordinary and shared-memory transfers under the sanitizers.

### Full offline verification

[Image verification](verify.py) reads the manifest once. It checks the boot image and the original PR1.3 filesystem concurrently using separate copies of that snapshot. Both checks must finish successfully before phone access. Verification runs again after the phone returns. The [archive check](image.py) streams the in-memory initramfs to `cpio -it` over one pipe. Private temporary files collect the listing and diagnostics. This avoids polling for every 512-byte input chunk on the tested Mac. The list must match every entry in order, without duplicates.

Two batches used the same two `5d2a6b4` captures on the same Mac. Each batch reversed the verifier order between pairs. The second batch ran Desktop first and included the stricter AppGL client marker check and the extra keyboard failure details. Each median covers five full checks of the original filesystem, embedded shaders, screen captures and hardware counters.

| 7.3.9 capture | Images | Batch | `5d2a6b4` | Parallel verification | Time saved |
|---|---:|---:|---:|---:|---:|
| AppGL | 6 | 1 | 9.579 s | 5.617 s | 41.4% |
| AppGL | 6 | 2 | 7.589 s | 3.912 s | 48.5% |
| Desktop | 40 | 1 | 9.058 s | 6.023 s | 33.5% |
| Desktop | 40 | 2 | 10.155 s | 6.537 s | 35.6% |

All 40 structured results matched the original reports. Parallel checks were faster in 19 of the 20 pairs. In one Desktop pair they took 10.893 s against 9.145 s. The final verifier also reproduced all 23 accepted reports from `5d2a6b4`.

These times cover the offline host command only. The device replay, USB transfer and image build are timed separately.

### EGL images

The quick check passed 152 unittest entries and the extended check passed 374. Each counts the 37 Rust tests as one entry. The C ABI, wire and presentation tests also passed with AddressSanitizer and UndefinedBehaviorSanitizer.

The [Rust image tests](../../adapters/graphics/gles/image_tests.rs) cover identical texture names in independent groups, storage after closing the source group, invalid attributes, failure during release and reuse of the same native address. After one failed release only the other 62 slots are available. The worker retains the image for cleanup while revoking the old token. The [counter test](../../adapters/graphics/gles/images.rs) also checks exhaustion. The [C ABI test](tests/gles_objects.c) exercises callbacks and error mapping. [X11 tests](tests/upload.h) cover stale handles, deferred frees and display cleanup with ordinary and shared memory uploads.

The regular ARM64 worker grew by 1,136 bytes. AppGL grew from 113,496 to 114,624 bytes and Motion from 109,536 to 110,672. For each case the worker and both ARM32 adapters kept the same dynamic exports, SONAMEs and library dependencies.

### Pixel transfers

The quick check passed 149 entries and the extended check passed 370, including the 32 Rust tests as one entry. The [C ABI test](tests/gles_objects.c) compared client and worker decisions for 180,312 combinations of width, height, format, type and alignment. The [Rust tests](../../adapters/graphics/gles/pixel_tests.rs) also check exact buffer limits, context reuse, allocation failure and reference pixels from the previous C decoder.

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

### Full RAM run on 22 December 2026

The frozen `c56ea8a` build passed 23 of 23 automated checks on the paired 6T. The 22 named replays included four consecutive Desktop passes. The separate [Power rehearsal](#separate-power-rehearsal) passed all three previews. All 23 returns matched the original A/B state. The replays confirmed PR1.3 `mcompositor` and Nokia Swipe in the same process. The earlier AppGL report interruption and 8 ms gap between Desktop keyboard samples remain separate failures.

This automated run did not assess the screen, touch, audio or vibration by hand. The [resident checks](resident.md#observed-on-the-test-handset) document installation, physical keys and MyDocs across reboots separately.

### Stage fifteen ARM32 GLES channel on 22 December 2026

The adapters at `e2b5717` and this revision submitted identical commands, payloads and context and surface tokens in both configurations. Each used 246,080 commands in 91,538 AppGL or 91,968 Motion batches. A second comparison used 768 thread exits and a full 8 MiB batch. All 1,290 submissions matched. Three concurrent threads alternated 12,288 times. Every clear used the expected context and draw and read surfaces. Six failure cases, including truncated acknowledgements and peer closure, retained exit status 72.

On the host, 128 simulated connect failures and 128 peer check failures each left a socket open in the old adapter. The new adapter closed all 256. A sanitizer caught a truncated descriptor record whose header still reported the original length. The receiver now reads only whole descriptors within the returned control bytes. The [socket tests](tests/gles_transport.c) verify that discarded descriptors are closed and repeated cleanup releases each mapping once.

The 100 focused host checks included 33 client and 57 worker Rust tests as one entry each. Client tests passed with overflow checks at optimization levels 0 and 3. All four C interfaces and the X11 tests passed with address and undefined behavior sanitizers. Both adapters retained their exports and shared library dependencies. The ARM64 worker and broker binaries were unchanged.

The initial AppGL run passed. Motion missed `menu_late` and failed with 43 captures. The old C texture upload used NEON. The generic ARMv7 Rust build copied one pixel per iteration. The [ARM32 archive build](toolchain.py) now uses the C adapter's Cortex-A8 target. Both final libraries in each image contain NEON texture loops. The cause of the missed sample remains uncertain. Both diagnostics ran again with the original thresholds. The table covers the final images.

| Run | Device seconds | Images | Readbacks | Flips | Home fps | Home P95 interval / age |
|---|---:|---:|---:|---:|---:|---:|
| AppGL | 91 | 6 | 10 | 790 | 59.82 | 18 / 19 ms |
| Motion | 193 | 44 | 49 | 1,535 | 58.42 | 20 / 21 ms |

[AppGL](tests/appgl.c) checked two client connections, two reinitializations, cross-thread ownership and the last flush on thread exit. All six application workers disconnected and exited normally. All 392,640 pixels below the status bar matched the previous run and the pinned reference. Motion checked 180 Home pan pages, 10 inward and 11 outward pinch pages and 55 samples across six edge drags. Five switcher views matched the previous run below the status bar outside the existing clock masks.

Both paired 7.3.9 RAM runs and independent replays passed. PR1.3 mcompositor loaded Nokia Swipe. FD630 presentation stayed synchronous and A/B did not change. These diagnostics do not cover full L4 acceptance or hands-on tests.

### Stage fourteen ARM32 GLES transfers on 22 December 2026

AppGL and Motion each ran the same 246,008 simulated commands through the ARM32 adapters at `6d40d39` and this revision. Both versions agreed on headers, payloads, batch boundaries and results for 74,402 queries per configuration. Tests covered all payload lengths up to 8 MiB, row alignment, names and multipart shaders. The worker and client agreed on 876,557 reply length boundaries. Replaying 50 previous frames gave identical bytes for 1,600 row layouts and 100 X pixmap conversions.

The 99 focused host tests included 28 client and 57 worker Rust tests as one entry each. The client tests passed with overflow checks at optimization levels 0 and 3. The C interfaces and X11 checks passed with address and undefined behavior sanitizers. Both adapters kept their exported symbols and shared library dependencies. Each ARM64 worker matched its previous binary exactly.

The first Motion run failed after 193 seconds with 43 images. It missed the third menu dismissal sample (`menu_late`). The menu and return views matched the other dismissals below the status bar. The trace does not record each menu row, so the cause is unresolved. A fresh image with the same driver binaries passed all 44 images, including the five menu samples. Only passing runs appear below.

| Run | Device seconds | Images | Readbacks | Flips | Home fps | Home P95 interval / age |
|---|---:|---:|---:|---:|---:|---:|
| AppGL | 92 | 6 | 10 | 769 | 59.87 | 18 / 18 ms |
| Motion | 193 | 44 | 49 | 1,516 | 58.77 | 19 / 16 ms |

[AppGL](tests/appgl.c) passed four protocol queries, two error recovery cases and two uniform allocation failures. The main application worker completed 75 draws with zero errors. All 392,640 pixels below the status bar matched the previous capture and pinned reference. Motion checked 180 Home pan pages, 10 inward and 11 outward pinch pages. The five switcher views matched the previous capture below the status bar outside the existing clock masks. Six edge drags covered 236 pages and 56 checked samples. Lock drag P95 interval and age were 24 and 20 ms.

The two passing 7.3.9 RAM runs also passed independent offline checks. Original mcompositor loaded Nokia Swipe, FD630 presentation stayed synchronous and A/B did not change. These results cover AppGL and Motion only. Full L4 acceptance and hands-on checks remain open.

### Stage thirteen ARM32 GLES buffers and draws on 22 December 2026

The C client at `2208632` and the Rust client ran identical calls against a simulated channel. Each client issued 196,305 commands in each of the AppGL and Motion configurations. Packet headers, payloads, submission boundaries and buffer counts matched byte for byte. A separate comparison covered maximum payloads, draws spanning batches and 20 invalid calls. The new [detached attribute test](../../adapters/graphics/egl/array_tests.rs) checks that a deleted VBO offset never becomes a client pointer.

The 99 focused host tests included 22 client and 57 worker Rust tests as one entry each. The client tests passed with overflow checks at optimization levels 0 and 3. The C interfaces and X11 checks passed with address and undefined behavior sanitizers. Both adapters kept their exported symbols and shared library dependencies. Each ARM64 worker matched its previous binary exactly.

| Run | Device seconds | Images | Readbacks | Flips | Home fps | Home P95 interval / age |
|---|---:|---:|---:|---:|---:|---:|
| AppGL | 91 | 6 | 10 | 799 | 59.37 | 18 / 23 ms |
| Motion | 193 | 44 | 49 | 1,535 | 58.87 | 18 / 19 ms |

[AppGL](tests/appgl.c) passed buffer and allocation recovery checks. The main application worker completed 75 draws with zero errors. All 392,640 pixels below the status bar matched the previous capture and pinned reference. Motion checked 181 Home pan pages, 10 inward and 11 outward pinch pages. The five switcher views matched the previous capture below the status bar outside the existing clock masks. Six edge drags covered 235 pages and 55 checked samples. Lock drag P95 interval and age were 19 and 20 ms.

Both paired 7.3.9 RAM diagnostics and independent offline checks passed. Original mcompositor loaded Nokia Swipe, FD630 presentation stayed synchronous and A/B did not change. These results cover AppGL and Motion only. Full L4 acceptance and hands-on checks remain open.

### Stage twelve ARM32 EGL ownership on 21 December 2026

Two host runs compared the C adapter at `4f1455b` with the new [display store](../../adapters/graphics/egl/display.rs) using the same simulated driver and three logical threads. The first comparison found extra X11 geometry queries when all surface slots were full. Restoring the capacity check before the query gave identical records across 539,472 steps, including 15,335 driver refusals. The comparison covered handles, errors, current draw/read pairs and driver calls. Generation exhaustion and failed surface release have separate [tests](../../adapters/graphics/egl/tests.rs).

The 99 focused host tests included the 10 EGL and 57 worker Rust tests as one entry each. The EGL tests passed with overflow checks at optimization levels 0 and 3. The C interface and the [X11 tests](tests/upload.h) passed with address and undefined behavior sanitizers. The AppGL compositor and application adapters grew from 131,536 and 117,796 bytes to 138,456 and 122,772 bytes. The Motion adapters grew from 134,280 and 117,204 bytes to 141,200 and 122,180 bytes. Both kept their public EGL and GLES symbols and shared library dependencies. Each ARM64 worker matched its counterpart at `4f1455b` byte for byte.

In [AppGL](tests/appgl.c), a second thread could neither take a current context nor acquire its draw or read surface. It requested destruction of all three objects. The original thread still read the green surface after clearing the separate draw surface red. The [compositor probe](tests/egl_image_test.c) switched through an unrelated context and imported a pixmap on the original texture unit without rebinding it. All 392,640 RGB pixels below the AppGL status bar matched both the previous capture and the pinned reference. The [verifier](appgles.py) rejected 23 altered or mismatched reports and accepted the earlier receipts with their original image metadata.

| Run | Device seconds | Images | Readbacks | Flips | Home fps | Home P95 interval / age |
|---|---:|---:|---:|---:|---:|---:|
| AppGL | 91 | 6 | 10 | 791 | 59.86 | 18 / 19 ms |
| Motion | 193 | 44 | 49 | 1,535 | 58.69 | 18 / 19 ms |

Motion matched 181 Home pan pages, 10 inward and 11 outward pinch pages. Both pinches released all contacts after 21 pairs. All five switcher frames matched the previous capture below the status bar outside the existing clock masks. Six edge drags covered 234 pages with 56 checked samples. Lock drag P95 interval and frame age were 18 and 22 ms. Both paired 7.3.9 RAM checks and their offline replays passed. Original mcompositor loaded Nokia Swipe, FD630 scanout was synchronous and A/B stayed unchanged. These targeted results leave full L4 acceptance and hands-on checks open.

### Stage eleven GLES protocol checks on 21 December 2026

On the host, the C dispatcher at `8023e11` and the new worker ran 223,734 generated batches containing 230,738 commands against the same driver stubs. The two runs matched byte for byte on the recorded results, including reply data, error queues, 51,919 rejected batches and 12,591 recoverable failure replies. The generated ARM32 client and opcode headers also matched. The new decoder additionally rejects stray payloads on fixed commands and checks for negative or excessive driver counts.

The AppGL and Motion builds for 7.3.9 kept the ARM32 adapters and all four worker dependencies unchanged. Compared with `8023e11`, the AppGL worker grew from 128,320 to 128,568 bytes and the Motion worker from 123,832 to 123,968 bytes. Only AppGL includes the new query fault.

The [AppGL probe](tests/appgl.c) checked a short shader source reply, zero capacity, one attached shader and a one-byte active name. With a native error pending, two injected allocation failures left the output guards intact and returned −1 for the location. The client received `GL_INVALID_ENUM`, `GL_OUT_OF_MEMORY` and then `GL_NO_ERROR`. Both queries succeeded on retry. [Verification](appgles.py) ties the ordered `queries=4 recovery=2` record to the probe and worker in the image. All 392,640 RGB pixels below the status bar matched the earlier accepted AppGL capture and the pinned reference.

The first Motion replay failed the Clock preview comparison. At (208, 178) the overview showed RGB (199, 199, 199). Reconstructing it from the full-size Clock predicted (199, 197, 196). This was the only differing preview pixel. At 22:59 the tip of the second hand covered source pixel (130, 447), one of the four samples used just outside the comparison mask. The overview showed 23:00. The same full-size frame reproduced the mismatch against both earlier overviews. Both earlier full-size frames matched the new overview. The failed replay and its offline result are retained. The reference pixels, mask and timing limits are unchanged.

AppGL and a fresh Motion run passed both the paired and offline checks. The two Motion builds had identical runtime binaries. The original Xorg loaded mtev. PR1.3 mcompositor loaded Nokia Swipe and used the FD630 renderer. All three RAM boots returned with unchanged A/B state. This checkpoint covers only these two scripted cases. Full L4 and hands-on checks remain pending.

| Passing run | Device seconds | Images | Readbacks | Flips | Home fps | Home P95 interval / age |
|---|---:|---:|---:|---:|---:|---:|
| AppGL | 91 | 6 | 10 | 794 | 59.87 | 18 / 19 ms |
| Motion | 193 | 44 | 49 | 1,546 | 58.80 | 18 / 19 ms |

Motion matched all 181 Home pan pages and 10 inward and 11 outward pinch pages. Both gestures released all contacts after 21 pairs. Six edge drags covered 237 pages with 56 checked samples. The lock drag had a P95 interval of 21 ms and a P95 frame age of 25 ms.

### Seventh stage EGL bindings

The first AppGL run failed at the thread handoff in stage 15. A separate instrumented image showed why. PR1.3 had cleared the ARM32 thread key before the destructor ran. The final batch selected no context and the next thread received `EGL_BAD_ACCESS` when reclaiming the old one. Both runs stopped on failure and returned with A/B unchanged.

The [adapter](../../adapters/graphics/gles-client.c) now uses a single key and reinstates the exiting thread's state during cleanup. The Rust checks on ownership still apply. On a fresh image the next thread read back the last queued clear. The [AppGL test](tests/appgl.c) also interrupted the upload to the second target and the final bind of two prepared targets. After each failure it checked the original context, draw/read pair, viewport, scissor and pixels. Writes after rollback remained visible on retry.

[Verification](appgles.py) requires `exit_flush=1` and `pair_rollback=2` in their respective phases and checks the client and worker against the image manifest. The main client completed 20 swaps, 75 draws and six uploads using 16 programs with no errors. Offline checks reproduced 18 earlier AppGL reports and the new one. All 52 counterexamples with invalid phases, counts or manifests failed.

#### EGL binding results on 7.3.9

The paired 6T completed the offline RAM scope of L4. Each run used a fresh image. PR1.3 mcompositor loaded Nokia Swipe and GLES in the same process. FD630 flipped synchronously without CPU fallback or driver errors. A second offline pass reproduced all 23 named reports and the separate [Power rehearsal](#separate-power-rehearsal).

| Named replays | Runs | Captures | Readbacks | Flips | Device time |
|---|---:|---:|---:|---:|---:|
| Four consecutive Desktop runs, Motion, Apps and Settings | 7 | 284 | 319 | 13,607 | 23 min 06 s |
| Diagnostics covering 25 topics | 16 | 214 | 286 | 14,690 | 33 min 51 s |
| Total | 23 | 498 | 605 | 28,297 | 56 min 57 s |

Compared with `2a083c2`, all 1,119 actions, foreground and lock states at 498 checkpoints and 596 required readbacks matched. Flips after the last capture triggered 9 additional readbacks. The kernel, device tree, original files and display bridge stayed unchanged. Rebuilding Desktop, Motion and AppGL without the cache reproduced every entry except init and the D-Bus machine ID.

All 23 paired commands finished sooner. Their total time fell from 61 min 39.2 s to 60 min 31.4 s, saving 67.9 s (1.8%). Device time changed from 56 min 58 s to 56 min 57 s. The comparison includes preflight, transfer and verification on return. It excludes builds, the second offline pass, Power, development attempts and the additional scrolling measurements. These measurements cover one batch per stage and cannot establish a GPU speedup.

Desktop passed all 20 standby transitions. All 36 fixed captures matched below the status bar. The final guide positions shifted by 0, −1, 0 and +180 pixels. After alignment all 1,805 overlapping text rows matched.

Motion matched all 182 active Home pages. P95 flip interval was 18 ms and P95 age was 23 ms. Clock and Contacts each matched 19 swaps to 19 pages. Launching Calculator, raising it again and restoring the Contacts card matched below the status bar at +273.091, −273.091 and +273.091 px respectively. The sampled Home pan moved from 95 to 94 px. Pixel references and timing limits stayed unchanged.

Across the 23 Home pans the pooled rate changed from 59.47 to 59.56 changes/s. Intervals over 25 ms changed from 42/4,190 to 36/4,197. Each run matched 100 distinct startup movie frames. In Apps an extra page between frames 51 and 52 matched a compositor swap 21.826 ms earlier.

Power passed with 28 captures, 32 readbacks and 1,065 flips in 191 seconds. It covered a hold while locked, three previews, cancellation, timeout and the original shutdown logo. All 26 boots in this batch, including the two failed AppGL runs, preserved A/B state. We tested only the new kernel in RAM. Visibility, physical touch and keys, sound and haptics still need hands-on confirmation.

#### Repeated Settings scrolls

The named replays measured one 3.2 s scroll per resolution. At 1× the rate changed from 58.37 to 57.50 frames/s. At 2× it fell from 52.09 to 36.96. All 116 changed pages retained double-resolution text. Every interval above 25 ms (76 of 115) also exceeded 25 ms between X11 image reads. The initial, mid-drag and settled list images matched the previous stage below the status bar at both resolutions.

We retained that result and measured nine scrolls per boot in four additional 7.3.9 RAM boots. We ran stages six and seven in that order, then reversed the order. Only the test steps and reporting in the display bridge changed for each version. Each set of nine ran in one Settings process with starts scheduled 4.8 s apart. The four pooled rates in order were 52.93, 58.18, 55.83, 51.98 frames/s.

| Settings 2× | Frames/s range | Median | Pooled | P95 interval (ms) | Intervals over 25 ms |
|---|---:|---:|---:|---:|---:|
| Stage six | 38.85–59.04 | 54.64 | 52.46 | 33 | 449/2,953 |
| Stage seven | 50.78–59.31 | 58.47 | 57.00 | 27 | 182/3,212 |

Every changed page retained double-resolution text, 2,971 in stage six and 3,230 in stage seven. Of the 182 long intervals in stage seven, 151 also exceeded 25 ms between X11 image reads. This includes polling and waiting for the next image. No compositor swap occurred during any of the 36 scrolls. At the mid-drag sample the list moved 61 logical pixels in all four boots, compared with 66 in the named replays. After alignment all 835,200 overlapping pixels matched in each comparison. All four replays passed independent offline verification and preserved A/B state.

The first 36.96 frames/s result did not recur in the 18 additional stage seven scrolls. Its cause remains unresolved. With two boots per version we cannot attribute the higher pooled rate to the EGL changes.

### Sixth stage uniform queries

The [ARM32 AppGL test](tests/appgl.c) forces an allocation failure while resolving `u_arr[2]` for each of `glGetUniformfv` and `glGetUniformiv`. On the paired 6T both calls reported `GL_OUT_OF_MEMORY` with all sentinels intact. Both immediate retries returned 9 and left the remaining words untouched. This ran within the existing AppGL boot alongside the active-name allocation check, pixel transfers and EGL image lifetime checks.

[Verification](appgles.py) ties the new `candidate_oom=2` receipt to the AppGL client, worker and manifest. The ordered log must contain it exactly once. Older images retain their original checks. Full verification reproduced the 17 earlier 7.3.9 AppGL reports and the new one. Swapping the old and new uniform markers caused all 18 copies to fail. Separate negative tests rejected missing, duplicated or reordered records, wrong fault counts, two mismatched manifests, a wrong root filesystem and an incomplete boot image.

#### Retained Desktop failure

The third Desktop attempt returned normally with the same A/B state but failed the keyboard check. At 30,465 ms, the first sampled Maliit pixel was opaque `ff404041`. At 30,479 ms the corresponding RGB in the composite was `414142`, one level higher in each channel. The next source appeared at 30,482 ms. Static inspection found no Desktop client directly importing either uniform readback function. That leaves dynamic calls and the cause of the colour difference unresolved.

The [keyboard check](desktop_replay.py) now reports the unexplained composite’s frame number, timestamp and RGB values alongside the source ARGB values. A [test](tests/test_desktop.py) keeps the one-level mismatch failing. Across 92 retained 7.3.9 keyboard traces the old and new checks agreed on all 77 passes and 15 rejections. Those are keyboard results only. The run and the preceding two successes remain separate from the four consecutive Desktop runs. A fresh read-only pairing check confirmed unchanged A/B state before starting the sequence again with unused images.

#### 7.3.9 RAM acceptance

This stage covered the offline RAM scope of L4 on the new kernel. The paired 6T completed all 23 named replays and a separate [Power rehearsal](#separate-power-rehearsal) on fresh images. In each run the original PR1.3 mcompositor loaded Nokia Swipe and GLES in the same process. FD630 flipped synchronously without CPU fallback or driver errors. Separate offline verification reproduced all 24 reports.

| Named replays | Runs | Captures | Readbacks | Flips | Device time |
|---|---:|---:|---:|---:|---:|
| Four Desktop runs, Motion, Apps and Settings | 7 | 284 | 319 | 13,603 | 23 min 07 s |
| Diagnostics covering 25 topics | 16 | 214 | 285 | 14,680 | 33 min 51 s |
| Total | 23 | 498 | 604 | 28,283 | 56 min 58 s |

The kernel, device tree, original files, both ARM32 adapters and display bridge matched the corresponding builds from `5d2a6b4`. The 21 ordinary workers in this stage were identical to one another. Motion and AppGL used their own builds. Uncached rebuilds of Desktop, Motion and AppGL differed from the tested images only in init and the D-Bus machine ID. All 1,119 actions, foreground and lock states at 498 checkpoints and 596 required readbacks matched the previous stage. Flips after the last capture triggered 8 additional readbacks.

The 23 paired commands took 61 min 39.2 s against 63 min 58.3 s, saving 2 min 19.1 s (3.6%). Device time changed from 57 min 07 s to 56 min 58 s. All 23 paired commands finished sooner. Timing includes preflight, transfer and verification on return. It excludes builds, independent offline checks, Power, the first three Desktop attempts and the three interrupted navigation attempts. One batch per stage cannot establish a GPU speedup.

Four consecutive Desktop runs passed all 20 standby transitions. All 36 fixed captures including the Contacts form, typed name and keyboard matched below the status bar. The guide stopped −3, +3, 0 and −182 pixels from the previous positions. After alignment all 1,798 overlapping text rows matched.

Motion matched all 181 active Home pages. P95 flip interval changed from 21 to 18 ms and P95 age from 21 to 23 ms. Clock and Contacts matched 19 swaps to 19 pages each. The intermediate offsets for launching Calculator, raising it again and restoring the Contacts card remained +273.091, −273.091 and +273.091 px. The card restore matched below the status bar. The two Calculator samples differed by 128 and 1,095 pixels respectively. All differences traced to the transformed Calendar icon as the date in Shanghai changed from 20 to 21 December. Pixel references and timing limits stayed unchanged.

Across the 23 Home pans the pooled rate changed from 59.48 to 59.47 changes/s. Intervals over 25 ms changed from 41/4,193 to 42/4,190. Each run matched 100 distinct startup movie frames. Twenty runs retained page grids and three used timed samples. Including extra flips, P95 intervals in the grid traces were 44.23 and 44.38 ms respectively.

The 1× Settings scroll rate changed from 58.71 to 58.37 frames/s and 2× from 53.86 to 52.09. Both fell within the respective nine-scroll ranges from the previous stage. All 164 changed 2× pages kept double-resolution text. For 26 of 27 intervals over 25 ms the corresponding X11 reads also completed more than 25 ms apart. The 2× mid-drag offset moved from 61 to 66 logical pixels. All 835,200 overlapping pixels matched after alignment. One sample per resolution cannot establish sustained performance.

Power passed with 28 captures, 32 readbacks and 1,066 flips in 191 seconds, covering a hold while locked, three previews, cancellation, timeout and the original shutdown logo. Including the first three Desktop attempts, the 27 boots excluding the three interrupted navigation attempts took 70 min 01 s on device. All 27 returns preserved the A/B state. No resident system was flashed and the older kernel was not tested. Visibility, physical touch and keys, sound and haptics still need hands-on confirmation.

The last four groups (navigation, communications, subscriptions and library) produced 55 captures, 71 readbacks and 3,802 flips. Of these captures, 36 matched the previous stage below the status bar. Differences in the other 19 stayed within the launcher scroll indicator, lock clock, globe, feed publication times or document date headings.

Three interrupted navigation attempts remain separate. The first stopped on a touch event after five captures. No paired return was verified within 215 seconds. Two PNG transfers failed CRC validation after one and three complete captures. The phone returned after 130 and 128 seconds with the A/B state unchanged, but both reports were incomplete. One subsequent read-only fastboot query also failed. After reconnection an independent read-only check matched the phone and A/B state before a fresh image completed navigation. The cause of the CRC errors remains unknown. A temporary host callback would have saved raw data on a CRC error during the last four runs. It never fired. All integrity checks stayed in force.

### Fifth stage EGL images

On the paired 6T, a new diagnostic using the `493ceb7` adapters and worker left one image alive when the last context closed before EGL termination. After reinitialization only 62 of 63 slots were available. The next request failed with `EGL_BAD_ALLOC` and destroying the old handle still succeeded. The previous AppGL checks passed in that same run.

The [extended image test](tests/egl_image_test.c) reads the original pixel after deleting the source texture and closing its group. It checks all 63 slots after immediate and deferred termination, rejects the 64th allocation and stale handles, and reads the replacement image after slot reuse. [AppGL](appgles.py) requires the lifetime result for images built with this test. The additional checks run in the existing boot.

The [collector](compositor_log.h) converts an image release failure into the fixed marker `GLES failed=image_release`. This catches hexadecimal status values without forwarding arbitrary text. The startup movie collector counts the same failure as an error. This check was added after the initial 23 replays. A host test reproduced the omission and then verified rejection even with a full log. A separate AppGL replay passed with only init and the temporary machine ID changed in the image. Injecting an error at the beginning, middle and end of each of the 24 retained compositor logs resulted in 72 rejections. Lines omitted by the initial collector cannot be recovered.

#### Initial replays

The paired 6T completed the plan on the same 7.3.9 kernel, device tree and PR1.3 filesystem as `493ceb7`. The 21 ordinary workers were byte-identical. AppGL and Motion used diagnostic builds. In each accepted run the original mcompositor loaded Nokia Swipe and GLES in the same process. FD630 flipped synchronously with no CPU fallback or driver errors. Independent offline verification reproduced all 23 reports.

| Accepted replays | Runs | Captures | Readbacks | Flips | Device time |
|---|---:|---:|---:|---:|---:|
| Four Desktop runs, Motion, Apps and Settings | 7 | 284 | 319 | 13,602 | 23 min 07 s |
| Diagnostics covering 25 topics | 16 | 214 | 285 | 14,776 | 34 min 00 s |
| Total | 23 | 498 | 604 | 28,378 | 57 min 07 s |

Both batches had the same 1,119 actions, foreground and lock states at 498 checkpoints, 596 required readbacks and eight final reads after a late page change. Device time rose by five seconds. Paired commands including preflight, upload and verification took 64 min 39 s against 63 min 55 s. Builds and separate offline checks are excluded.

Every replay captured 100 distinct startup movie frames. The 20 grid traces matched in order. Motion, Settings and Wallpaper used timed sampling. Over 1,980 comparable movie intervals, P95 changed from 44.02 to 43.83 ms. X11 reads across the 23 runs rose from 43,545 to 43,845.

Four consecutive Desktop replays each passed five standby transitions. Of 160 images, 129 matched `493ceb7` below the status bar. The Contacts form and name entry, including the keyboard, matched on all four runs. Differences were confined to the clock, launcher scrollbar, scrolled guide and its task card. The guide moved by 0, 3, 45 and −1 pixels relative to the corresponding earlier samples. Every overlapping text row matched after alignment.

Motion matched all 181 active Home pages. The [P95 interval](mcompositor.md#what-qualifies-as-a-pass) stayed at 18 ms. The [P95 age](linux739.md#home-pan-after-a-late-flip) fell from 33 to 23 ms, with 58.60 versus 59.05 changes/s. Intervals over 25 ms increased from three to five in this sample. Of 44 images, 24 matched below the status bar, including Calculator launch and raise and Contacts restore at +273.091, −273.091 and +273.091 px. Clock had 19 matching flips for 20 swaps. Two consecutive swaps at 0.003 px had the same grid. The last grid reached the active page. Contacts matched 19 of 19.

Across all 23 Home pans, the median per-run P95 age fell from 27 to 22 ms and the maximum from 34 to 23 ms. It fell in 21 pairs, tied once and rose from 21 to 22 ms in the double-resolution diagnostic. The longest streak of X11 reads returning at least 8 ms before the previous flip fell from 94 to three frames. Pooled rates were 59.54 and 59.60 changes/s, with 36/4,198 and 31/4,199 intervals over 25 ms.

#### Final replays

After the changes to the log collector and the ARM32 raster library, the paired 6T repeated all seven full replays and 16 diagnostic runs covering 25 topics on fresh 7.3.9 RAM images. The display bridge, both GLES adapters and the corresponding workers were unchanged from the initial batch. All 21 ordinary workers were byte-identical. The original mcompositor loaded Nokia Swipe and GLES in the same process in every run. FD630 flipped synchronously without CPU fallback or driver errors. A separate check with the final verifier reproduced each of the 23 reports.

The final runs matched all 1,119 actions and foreground and lock states at 498 checkpoints from `493ceb7`. They took 57 min 07 s on the phone and 63 min 58 s including preflight, transfer and verification. The 28,398 flips included 13,644 in full replays and 14,754 in diagnostics. Readbacks again comprised 596 required checks and eight final reads.

Across 23 Home pans, the median per-run P95 age fell from 27 to 22 ms and the highest P95 from 34 to 24 ms. Twenty pairs improved, one tied, and Search and the 2× diagnostic rose from 21 to 22 ms. Reads returning at least 8 ms early fell from 517 to seven, with the longest streak down from 94 frames to three. Pooled rates were 59.54 and 59.48 changes/s. Intervals over 25 ms rose from 36/4,198 to 41/4,193.

Motion matched all 180 Home pages. P95 age fell from 33 to 21 ms, P95 interval rose from 18 to 21 ms and the rate changed from 59.05 to 58.45 changes/s. Long intervals rose from three to five. The three intermediate frames at the offsets listed above again matched exactly below the status bar. Clock and Contacts each matched 19 swaps to 19 pages.

Four consecutive Desktop replays passed all 20 standby transitions. The Contacts forms, typed names and keyboards matched. The guide moved by 47, 42, 47 and −1 pixels. Every overlapping text row matched after alignment. Across all 498 captures, 249 matched below the status bar. Another 77 differed only in the live Calendar icon after Shanghai midnight and 38 in that icon and the launcher indicator. The date was checked against each session clock.

Every run matched 100 distinct movie frames. Of the 20 traces with page grids, 19 matched exactly. Search retained all 100 in order with one extra flip between grids 86 and 87. Its grid matched a compositor swap 15.438 ms earlier. Including that page, P95 was 44.23 ms for 1,981 intervals, against 44.02 ms for 1,980. The other three runs used timed samples.

#### Settings comparison across both batches

Both batches used the same 3.2 s [Settings scrolls](retail-ui.md#settings-scroll-on-linux-739). A separate replay of the previous binaries yielded 55.85 and 36.92 frames/s. In the latter run 115 of 116 changed pages used double-resolution text. The initial and final batches used the same Rust image management and display bridge. The changes concerned scheduling of double-resolution paints and error collection.

| Settings text | Frames/s at `493ceb7` | Initial rate | Final rate | P95 interval (ms) | Intervals over 25 ms |
|---|---:|---:|---:|---:|---:|
| 1× | 51.26 | 58.78 | 58.71 | 33 → 18 → 18 | 30/160 → 4/184 → 4/184 |
| 2× | 32.93 | 58.24 | 53.86 | 38 → 20 → 32 | 87/102 → 6/182 → 19/168 |

All 183 initial and 169 final changed pages in the 2× scrolls carried double-resolution text. At both resolutions the Calculator frames and the list before and after scrolling matched `493ceb7` below the status bar. The separate mid-drag captures moved from 61 to 66 and from 60 to 61 logical pixels respectively. All 208,800 and 842,880 pixels in the overlapping list regions matched at their own offsets.

Each combination used a separate boot for nine 3.2 s scrolls in one Settings process, scheduled 4.8 s apart. Its raster library, GLES adapters and worker matched the corresponding formal replay. Each scroll matched its gesture start, frame count, flip span and intervals. The initial single 2× sample was near the fastest of the nine segments. The final policy keeps each 2× paint on the same performance core. All 1,505 changed pages retained 2× text, with 203 long intervals remaining.

| Text and batch | Range in frames/s | Median rate | Pooled rate | Pooled P95 interval | Intervals over 25 ms |
|---|---:|---:|---:|---:|---:|
| 1× initial | 57.77–59.10 | 58.63 | 58.56 | 18 ms | 38/1,656 |
| 1× final | 57.06–59.02 | 58.31 | 58.35 | 18 ms | 43/1,648 |
| 2× initial | 32.93–59.27 | 39.63 | 42.91 | 35 ms | 512/1,209 |
| 2× final | 40.52–59.28 | 54.73 | 53.08 | 33 ms | 203/1,496 |

For 189 of the 203 long intervals in the final nine 2× scrolls, the two corresponding X11 reads of changed frames also returned more than 25 ms apart. Only two of the 203 later frames took over 25 ms from read completion to flip. In the slowest scroll, 60 of 62 long intervals already exceeded 25 ms between read completions. These gaps include waiting for the next changed frame and polling. They do not isolate Qt paint time.

#### Retained exceptions and total cost

The first Feedback run returned to the expected A/B state but [verification](retail_ui.py) rejected `EXIT tracker-store=139` before the first Home capture. This was the only Tracker store exit in 247 retained 7.3.9 RAM reports identifying that process through this run. All used the same Tracker executable. The numeric status alone does not distinguish a signal from an explicit exit code. A separate diagnostic sampled the original process 13 times. It saw six threads and an eight-CPU mask, with Tracker and SQLite loaded and no GLES, QtGui or raster adapter. This does not explain the original exit. The verifier now identifies the service and status and still rejects the failed capture.

The diagnostic and both subsequent Feedback runs passed. No further Tracker exits were recorded in the following 40 boots. The first final Library replay failed on the [Office date heading](services.md#office) after Shanghai midnight. The time-aware check reproduced all five earlier Office reports and verified the overnight capture. It rejected all 201 altered inputs. The final batch counts an independent run on a fresh image. A separate scheduling diagnostic showed an extra compositor page between movie grids 87 and 88, retaining all 100 in order.

The two batches of 23, 30 additional controls and diagnostics and the two initially rejected runs took 3 h 00 min 15 s on the phone and 3 h 24 min 49 s in paired commands. A/B state was unchanged on all 78 returns. Only 7.3.9 RAM images were built and verified. Resident packaging, its Power replay and older kernels were outside this run. Physical visibility, human touch, buttons, sound and vibration still need hands-on confirmation.

### Fourth stage pixel transfers (`493ceb7`)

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

Four consecutive Desktop runs recorded 160 screenshots, 180 readbacks and 7,760 flips. From keyboard window mapping, the three [fixed probes](mcompositor.md#timing-the-original-slide) first changed after 198–211 ms and settled after 542–558 ms.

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
