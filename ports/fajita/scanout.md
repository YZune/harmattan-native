# Rust in the OnePlus 6T display bridge

[简体中文](scanout.zh-CN.md) · [GLES worker](gles.md) · [Motion checks](mcompositor.md#what-qualifies-as-a-pass) · [Validation levels](README.md#validation-levels-and-evidence-reuse)

## Direct scanout on 7.3.9

The ARM64 display bridge `xbridge` takes the finished X11 scene from PR1.3. Turnip scales it into a linear Vulkan buffer that KMS can display directly. Qt raster clients, GLES clients and the desktop all use this path. The [GLES worker](gles.md) runs separately. PR1.3 mcompositor and Nokia Swipe still control window motion.

The [two-slot queue](scanout/queue.rs) still admits at most two unfinished jobs. The [producer](scanout.h) advances a ring of three targets only when it reserves a slot for a changed frame. Each target owns its input, output, descriptor set, command buffer and fence. Frame n can reuse the output of n−3 because reserving n requires that n−2 has finished flipping. Its KMS event released n−3. A signalled GPU fence alone cannot release a page.

The producer waits for a free job slot before reading X11. At most one earlier job still uses its input, so the [portrait rotation](surface.h) can write into the next mapped Vulkan input. A discarded read or an unchanged image leaves that target available. The [source cache](source_cache.h) compares the new pixels directly with the last accepted input. Both mappings are coherent and read-only to the GPU. A full 480 × 854 change avoids a second copy of 1,639,680 bytes. The bridge saves a separate CPU copy before a checked submission, before overwriting a retained input and before recovery. It never needs to read an unfinished GPU output. Blank frames, early startup and 2× sample uploads retain their own packing paths. The [NEON loop](rotate.h) transposes 32 X rows at a time, reusing the same rows across consecutive reads.

The [XDamage observer](damage.h) flushes its subtract request. Both MIT-SHM and ordinary root reads wait for a reply on that same connection, so the reader can omit one synchronous round trip. Overlay markers still gate publication after the read. This does not change the separate X11 upload acknowledgement in the GLES path.

The [private ABI](scanout_queue.h) uses a 12-byte queue under the mutex and a separate 24-byte page ring owned by the producer. Rust retains no borrows between calls. The extra input and output at a 4,352-byte pitch cost about 11.3 MiB at 1×. Three targets can also increase the region redrawn after sparse, widely separated changes.

The 1× [bilinear shader](scale.comp) computes both sampling steps from constant ratios. The [axis test](tests/test_bilinear.py) compares all 3,002 coordinates with the original division before clamping. Each channel uses a signed difference and one product per interpolation, keeping all fractional bits until the last rounding. The [Rust CPU scaler](scanout/bilinear.rs) uses the same geometry for page verification, fallback, Motion grid samples and the Settings slider. The [pixel test](tests/bilinear.c) compares both whole pages and individual samples against the [original C implementation](tests/bilinear_reference.h), including unaligned and padded rows. The [host Vulkan test](tests/gpu.c) also uses that independent C reference.

| Event | Required behaviour |
|---|---|
| The producer reserves a free slot | The writer cannot see a partial upload. Publishing a submission makes its metadata available under the same lock. |
| The writer claims a submission | Wait for its fence, check pixels if requested, submit the target framebuffer ID and wait for the matching event. The slot stays occupied throughout. |
| The writer finishes | It can start the next submitted job. Only the producer can retire a completed page and reuse its slot. Linux 7.3.9 waits for a free slot before acquiring another X image. |
| GPU submission, fence or pixel comparison fails | Resolve older work first. Stop the writer, quarantine all GPU targets and repaint once from the latest CPU shadow on a separate CPU page. Verify it by reading it back. |
| Display write or readback fails | Stop presentation. A failed KMS acknowledgement leaves the visible page uncertain. Even a later GPU failure cannot turn this into a successful CPU recovery. |

The [page ring](scanout/pages.rs) fills each target on first use. Later dispatches cover the current change and the preceding two changes. It keeps the original ranges so full repaints expire after three flips. The [damage calculation](scanout/damage.rs) compares the X rows against the last packed input, ignoring padding. Before merging, the bridge includes both bilinear taps or both footprints of moving 2× text. Dispatches round out to whole groups of eight rows.

[Turnip](adreno.h) exports only the three output buffers. The [DRM adapter](page_flip.h) imports their DMA-BUF descriptors once and maps each through the KMS handle for independent active-page readback. Two separate CPU pages cover early startup and fault recovery. If import fails, the bridge can still copy to them. Hardware acceptance requires the direct flip count to match completed GPU frames. A missing KMS acknowledgement blocks further writes and restoration. A successful restore also requires a matching CRTC readback.

During direct scanout, the [scanout clock](scanout/timing.rs) estimates the next available refresh from the last retired flip and the number of occupied slots. During active input it leaves 14 ms for X damage, scaling and submission across all windows. It corrects the phase by at most 2 ms per poll. An advance keeps at least 15 ms between polls. The clock keeps its fractional 60 Hz phase, resetting after a delay over 4 ms. Stale or invalid timestamps do not steer it. New input can still wake the poll. Idle and fallback policies are unchanged.

On 7.3.9 the [display reader](scanout/governor/render.rs) requests a minimum utilization of 768 out of 1024 for its own thread during input or frame submission. After 160 ms without either, the next loop restores the default. The request leaves the scheduler policy, CPU affinity, utilization ceiling and thermal limits intact. An incompatible policy, inherited minimum or failed request disables the hint. The final report counts starts and stops. No window identity, motion label or application name enters the decision.

The writer reports the fence result to [Rust](scanout/lib.rs) before touching the output pixels. Only a successful wait and reset can trigger a reference comparison or a write. The producer accounts for completed writes in queue order. Checked frames and CPU repaints advance the completion timestamp without contributing to live frame age or overlap. The [timing report](frame_time.h) keeps its original histogram and thresholds.

## Frame delivery after `c6d278d`

On 24 December 2026 we ran the frozen changes on the same paired 6T and offline 7.3.9 kernel. Across 25 RAM cases the graphics checks covered 31,998 directly displayed GPU frames, 661 readbacks and 547 captures. The unmodified whole-device verifier accepted 20 cases, including four consecutive Desktop runs. The other five (wallpaper, feedback, density, power, nearest-raster) reported zero lux without a timestamped Qt light sample. We checked their graphics separately. This performance comparison includes those frames. Strict L4 still records the sensor failures. We retained the original failure and the independent repeat of Wallpaper. No sensor reading, image reference or timing threshold was changed.

Home and unlock pool the same 20 standard 1× bilinear replays per version. Restricting the comparison to the 18 whole-device pairs also yielded fewer long intervals for Home (40 → 30) and unlock (19 → 10). Each list row is one replay per version. The arrow goes from `c6d278d` to this batch. Times in milliseconds start before the X read. A long interval is more than 25 ms between consecutive completed flips in a gesture.

| Gesture | Long intervals / total | Mean to KMS request | Mean to flip | P95 to flip |
| --- | --- | --- | --- | --- |
| Home | 42/3,636 → 32/3,658 | 5.72 → 5.15 | 11.65 → 11.92 | 13.87 → 13.42 |
| Unlock | 20/992 → 11/1,005 | 5.58 → 4.89 | 11.85 → 12.18 | 15.39 → 14.13 |
| 1× list | 5/183 → 6/182 | 5.33 → 4.66 | 12.60 → 12.72 | 20.19 → 20.74 |
| 2× list | 3/185 → 7/181 | 6.61 → 5.84 | 11.58 → 12.60 | 12.69 → 20.16 |

For Home, processing after X read and rotation fell from 432 to 78 µs per page. Waiting for the flip grew from 5.93 to 6.78 ms. Home and unlock had fewer long intervals, but the mean page age increased and both lists had more long intervals. The 2× list went from 59.18 to 57.97 fps. The nearest-neighbour control held at 7/181 long intervals. Aligned list regions matched across 211,200, 844,800 and 208,800 pixels respectively. These scripted results do not establish human touch latency, visibility, power consumption or sustained performance.

We discarded an adaptive change to the 14 ms lead and a separate early wake after a missed paint. A trial Xorg row copy produced no consistent gain and reported a display error at teardown. A sub-millisecond wait trial failed a Desktop picture comparison. Neither trial is part of this candidate.

## Paired results on 24 December 2026

We ran both the baseline (`e640c82`) and the combined changes on the same paired 6T using offline Linux 7.3.9 RAM images. The first two rows pool 20 standard 1× bilinear replays per version. Each remaining row compares one list scroll per version in the indicated mode. The middle columns show mean milliseconds from the start of the source read, including pacing after a job slot becomes available. The last column counts flip intervals longer than 25 ms.

| Gesture | Read to KMS request | Read to flip completion | Long intervals / total |
|---|---:|---:|---:|
| Home pan | 8.77 → 5.72 | 15.12 → 11.65 | 30/3,646 → 42/3,636 |
| Lock drag | 8.82 → 5.58 | 16.19 → 11.85 | 24/978 → 20/992 |
| 1× bilinear list | 7.93 → 5.33 | 17.30 → 12.60 | 7/181 → 5/183 |
| 2× text list | 8.12 → 6.61 | 18.76 → 11.58 | 13/175 → 3/185 |
| 1× nearest-neighbour list | 7.04 → 5.14 | 16.67 → 12.72 | 5/183 → 7/181 |

All 20 Home runs had lower mean frame age. The average time from the start of presentation to the KMS request fell from 1.620 ms for the CPU copy to 0.001 ms for selecting a page. Time waiting on the GPU fence fell from 4.00 to 3.07 ms. P95 time from read to flip completion fell from 18.49 to 13.87 ms. P95 flip interval edged up from 17.18 to 17.21 ms. The Motion pan contributed five of the twelve additional long intervals. All 177 submitted pages matched their source samples. In the separate 2× scroll all 186 frames retained the extra detail. The P95 flip interval fell from 29.74 to 17.07 ms in that run and rose from 18.93 to 21.63 ms with nearest-neighbour scaling. These timings cannot establish physical touch-to-light latency or sustained power consumption.

Of the 42 long Home intervals, 17 occurred within the first ten frames of a gesture. In six, successive reads of changed X11 frames also finished over 25 ms apart. In 21, the bridge requested the next flip more than one nominal refresh period after the preceding completion. These counts overlap. The trace cannot identify the exact display latch deadline.

The [L4 batch](gles.md#grouped-739-diagnostics) covered 22 named replays, a separate USB-only Power rehearsal, nearest-neighbour Raster and the additional game check. The 25 accepted runs produced 547 images, 662 readbacks and 31,744 direct flips. In the 2× list the two middle samples differed in scroll position by five logical pixels. All 835,200 overlapping source pixels matched after alignment. Each RAM image set matched its independent rebuild byte for byte. Offline verification checked the original PR1.3 files, embedded shaders, active framebuffer, restoration and unchanged A/B state. These were temporary boots. All ran the original mcompositor with Nokia Swipe on FD630, without CPU fallback, driver errors or kernel errors. A host replay of the 24 traces covered 51 gestures and 6,159 timed pages. Power has no timing trace.

Two rejected runs remain separate. In an earlier input buffer experiment the startup movie reached end of stream but MProgressIndicator exited with 137. In the first Desktop sequence the second replay sampled two Maliit changes 11.787 ms apart without an intervening observed change. The 12 ms gate rejected it. After each rejection the offline check reproduced the failure and a read-only check confirmed the phone state. Four fresh consecutive Desktop replays then passed all 32 keyboard samples. The checks and limits are unchanged.

## Fast checks

Use the [offline toolchain](gles.md#edit-and-check) from the repository root. The focused command builds the ARM64 archive and runs host tests without the phone, firmware or an X server.

```sh
python3.12 -B ports/fajita/check_gles.py --scanout
```

The [Rust tests](scanout/tests.rs) enumerate valid four-frame interleavings and check that a new reservation never targets a pending or displayed page. They compare the three rotating targets against a complete shadow after each of 2,000 updates, and also exercise the two CPU pages. The [C tests](tests/scanout.c) hold real pthreads at the simulated fence and write, including a failed submission behind an outstanding write. They cover the legacy queue, 7.3.9 and its Desktop keyboard observer. The check also runs the C row and page tests and [trace tests](tests/test_replay_trace.py).

Pass one or more private capture directories to [replay](scanout/replay.rs) earlier 7.3.9 jobs through the current Rust queue on the host.

```sh
python3.12 -B ports/fajita/check_gles.py --scanout "$CAPTURE"
```

The command reads `report.txt` and `trace.bin` without changing the capture. It requires a complete version 2 trace with no reported faults. Each glide starts with an empty queue. The replay models reservation at the start of scaling, publication, writer claim and completion in timestamp order. It checks slot reuse, drains around readbacks and counts overlapping reservations. The trace omits retirement timestamps and physical slot indices, so this tests one possible ordering, with completed pages retired just before the next reservation. It does not measure device speed or replace hardware acceptance.

The quick and extended [GLES checks](gles.md#edit-and-check) include this set. Use the [paired checklist](gles.md#grouped-739-diagnostics) for L4. The AppGL hot comparison replaces a separate worker. It cannot replace the live bridge that owns the DRM pages, Vulkan mappings and pending writes. Use the verified build cache and a fresh paired RAM image per replay. Keep the separate USB-only Power rehearsal.

On the ARM64 Mac, four runs of each host check in rotating order took a median 1.55 s for `--scanout`, 2.79 s for the quick set and 7.18 s for `--extended`, excluding the index check. Including the AppGL, Motion, Raster and Retina captures in `--scanout` took a median 1.64 s. The first 22 named images took a median 22.99 s to build with a warm cache and 3.00 s to verify offline. A new cache reproduced the boot image, manifest and hardware payload byte for byte for all 19 distinct bridge variants. Disabling the cache changes XZ block boundaries. The uncompressed Desktop archive matched in full.

Compared with `8a8cea0`, Desktop `xbridge` grew from 102,664 to 107,544 bytes. The Power build without the replay trace grew from 94,296 to 98,144 bytes. Both kept the same dynamic libraries and exports. The only new dynamic import was libc `abort` for the Rust panic handler.

## Reading the frame timings

New isolated Linux 7.3.9 replays use version 2 of the [trace](retail-ui.md#inspecting-a-failed-replay). Interactive sessions, Power and profiling keep their existing paths. Older version 1 captures remain verifiable. Run the following on a private capture directory.

```sh
python3.12 -B ports/fajita/replay_trace.py "$CAPTURE"
```

The summary lists lock, Home and, for Raster and Retina, the Settings scroll. Each timed page carries a `glide` label and `stages_us`. The producer records three adjacent rows before the existing page record. All timestamps come from the monotonic clock. Only the writer measures the wait and the page operation. The producer publishes the trace in retirement order. The existing ring is transferred once after exit.

| Field in `stages_us` | Interval in microseconds |
|---|---|
| `prepare`, `pace` | Prepare the next read, including any slot wait, then handle pacing before the X call. |
| `x_read`, `process` | Acquire the desktop image, then process it through the start of scaling. |
| `submit`, `publish` | Submit the GPU work, then finish the per-frame metadata and publish it. |
| `queue`, `fence`, `compare` | Wait for the writer, wait inside the GPU finish call, then reach the start of the write. The last interval includes any requested pixel check. |
| `copy`, `flip` | From the start of presentation to the KMS request, then through its completion. With direct scanout the first interval covers only page selection and bookkeeping. Older captures include the CPU row copy. |

Starting with the second changed page in each drag, `gap_us` compares consecutive completions and `read_gap_us` compares X read returns. `between_jobs_us` runs from publication of the previous job to preparation of this one. It can include polling, scheduling and reads with no changed pixels. The writer can overlap this interval. A long read gap alone cannot identify a slow X call or measure Qt paint time.

`early_over_25ms` counts gaps above 25 ms within the first ten changed pages. `both_over_25ms` counts long completion gaps whose read gaps also exceed 25 ms. The verifier independently checks the raw records against frame counts, span, interval P95 and long gaps. For lock and Home it also compares the existing scale, write, wait, age and overlap counters. These checks cannot establish touch-to-light latency or confirm physical visibility.

## Host validation on 21 December 2026

All 580 port tests passed under Python 3.14. The 37 scanout scenarios across three C configurations each ran ten times with AddressSanitizer and UndefinedBehaviorSanitizer together, then ten times with ThreadSanitizer. Both sets of 370 passed. These checks instrumented the C integration and used simulated GPU and display failures. The 7.3.9 Xvfb checks also completed 1,024 overlay handoffs with shared memory and 1,024 without it.

## Desktop on 21 December 2026

Four consecutive 7.3.9 Desktop runs on the paired 6T passed with 160 screenshots, 180 readbacks and 7,846 flips. The 32 fixed keyboard samples ran 0–73 ms after their scheduled times, within the 200 ms limit. From window mapping, Maliit first painted in 197–215 ms and settled in 543–562 ms. The User Guide stopped at different positions. After aligning the 440-pixel-wide article body against the previous four accepted runs, all 1,078,880 overlapping pixels matched.

Two earlier sequences stopped on different failures. The four single passes in those sequences remain separate. Both runs returned with unchanged A/B state. After each failure we checked the paired phone in read-only mode before starting a new sequence with fresh images. Offline verification reproduced both rejections.

* The first sequence stopped on run four. The original startup movie matched 100 distinct frames, reached end of stream and recorded no PCM gaps. `MProgressIndicator` failed to exit normally and returned 137. The [startup supervisor](startup_session.h) could not report successful ARM32 playback. The cause of the exit delay is unknown.
* The next sequence stopped on run two. At 30,474 ms Maliit first painted a middle sample of `fa000000`. The composite sampled at 30,488 ms still showed the Contacts background `c8c9c9`. The expected RGB was `040404`. The source changed at 30,496 ms. The [observer](ui_check.h) reads the CPU shadow before upload. An earlier C queue capture also lacked a matching first composite. The sparse swap grids cannot establish whether the exact pixel was drawn between reads. The [keyboard requirements](desktop_replay.py) are unchanged.

## Paired 7.3.9 RAM replays

The [full checklist](gles.md#grouped-739-diagnostics) ran on fresh images. All 22 accepted runs used the original PR1.3 mcompositor with Nokia Swipe and GLES in the same process. FD630 presented synchronously with a peak of two jobs. No CPU fallback, driver error or kernel error was recorded. Independent offline verification reproduced every report and the [Motion review](mcompositor.md#what-qualifies-as-a-pass). All 182 Motion Home pages matched, with 144 distinct positions and no split pages.

| Accepted cases | Boots | Images | Readbacks | Flips | Device time |
|---|---:|---:|---:|---:|---:|
| Desktop × 4, Motion, Apps and Settings | 7 | 284 | 319 | 13,589 | 22 min 51 s |
| Diagnostics covering 25 topics | 15 | 210 | 277 | 14,157 | 31 min 41 s |
| Total | 22 | 494 | 596 | 27,746 | 54 min 32 s |

All 1,111 scripted steps and the labels, foreground apps and lock states at 494 checkpoints matched the previous batch. Settings polls step 65 until the sound slider is stable. The number of observations varied but both runs tapped once. Below the status bar, 352 screenshots matched pixel for pixel. Differences included live clocks, scroll positions, the matching task previews, Maps globe lighting and intermediate animation positions. The references and thresholds are unchanged.

AppGL recorded ten readbacks. In the previous batch an extra page arrived after the last screenshot and triggered an eleventh readback at shutdown. This time the last screenshot already covered the final page. All six AppGL screenshots were checked in both runs.

The separate [USB-only Power rehearsal](gles.md#separate-power-rehearsal) verified the three menu previews, 28 images, 32 readbacks and 1,069 flips in 191 s. No menu action was executed. The 22 named cases and Power together took 57 min 43 s on the device. All returned with unchanged A/B state. These L4 results cover the offline 7.3.9 RAM builds. They exclude persistent installation, radio operation and hands-on confirmation of visibility, touch, sound and vibration.

In the 19 replays that record the startup grid, all 100 distinct movie frames matched in order with no extra page between them. Motion, Settings and Wallpaper use different sampling during startup. Their original startup checks still apply. The five Music playback views matched below the artwork. Four of ten earlier captures also matched the [cover colour](apps_replay.py).

Replaying all 46 glides with `--scanout` on the host took a median 1.52 s over three runs, including the regular focused checks. All 5,444 timed pages fit the two slots. In this reconstruction 35 glides reached two pending jobs and 1,952 reservations overlapped earlier work.

### Timing observations

| Home, 22 glides | Previous C queue | Rust queue |
|---|---:|---:|
| Total intervals divided by total duration | 59.56 fps | 59.55 fps |
| Interval P95 | 17.303 ms | 17.252 ms |
| Intervals above 25 ms | 36 / 4,011 | 38 / 4,013 |
| Above 25 ms within each glide’s first ten pages | 13 / 198 | 14 / 198 |

One of the 38 long intervals also exceeded 25 ms between X11 read completions. To compare the remaining work, subtract the preceding page’s duration for each stage from the current page’s duration. In 36 cases the stage with the largest increase after the read was the KMS request through write completion. This stage grew by at least 8 ms in 34 cases. Scheduling and refresh timing can both contribute. These measurements do not isolate the kernel or the panel as the cause.

The Settings list ran at 58.62 fps at 1× and 43.44 fps at 2×. The previous 2× run reached 57.57 fps. All 136 changed pages retained double resolution. Of 54 long intervals, 52 were also long between X11 read completions. In 47 the time from the previous publication to the next changed job’s acquisition already exceeded 25 ms. These counts overlap. The X11 read itself took 2.441 ms at P95. The named 2× runs both moved 61 logical pixels at the mid-drag sample. All 844,800 pixels in the comparison region matched.

### Separate 2× comparison

Four additional RAM boots ran the C queue at `8a8cea0`, the Rust queue twice, then the C queue again. Both used version 1 tracing and the same nine-scroll script to exclude the new per-stage timing. Each boot kept one Settings process. Every changed page retained double resolution. All four captures passed independent verification. The mid-drag offsets were 61, 61, 61 and 66 logical pixels. All overlapping pixels matched after alignment.

| Queue, 18 scrolls each | Frames | Range (fps) | Median (fps) | Pooled (fps) | Read to completion P95 (ms) | Gaps above 25 ms | Also above 25 ms between reads |
|---|---:|---:|---:|---:|---:|---:|---:|
| C | 2,934 | 31.35–59.67 | 53.95 | 51.80 | 20.160 | 493 / 2,916 | 475 / 493 |
| Rust | 2,784 | 31.03–59.24 | 50.72 | 49.13 | 20.251 | 652 / 2,766 | 628 / 652 |

The four individual rates were 53.12, 47.57, 50.69 and 50.48 fps. The pooled Rust rate was lower. The direction changed when the order reversed, and there were only two independent boots per queue. The cause of the variability remains open. The comparison does not replace the first slow result.

Including the six earlier Desktop attempts and four comparison boots, all 33 temporary sessions returned with unchanged A/B state. Total device time was 1 h 26 min 21 s.

## Touch input

The ARM64 bridge shares an allocation-free Rust library with the display queue. All builds use the [private input interface](scanout/input/mod.rs), including single-contact hardware probes. The display thread owns the state. [C callbacks](forward_input.h) make synchronous X11 calls and device writes and retain no contact references.

| Module | Responsibility |
|---|---|
| [Touch](scanout/input/touch.rs) | Track presses, motion, cancellation and release. For an eligible margin press, send the edge point first and keep the actual point for the following move. Rotate pixel centres into Xorg coordinates. |
| [Contacts](scanout/input/contacts.rs) | Keep type B axes across reports and map up to 32 slots to six stable mtev IDs. Reserve lifted IDs until the next report. Standby rejects overlapping fingers even when the extra finger lifts before synchronization. |
| [mtev](scanout/input/mtev.rs) | List every active finger for each type A report. On the last lift, repeat the last contact list and send the button release in its own report. |
| [Forwarding](scanout/input/forward.rs) | Share press, cancellation and release state between desktop mtev and XTest probes. A failed send cancels attribution while preserving the final release. |

The [C bridge](bridge.c) reads evdev, recovers slots after a sync loss, [queries the window under a contact](swipe_input.h) and [writes native events](mtev.h). Standby timing and the original [Nokia Swipe and Home gesture handling](mcompositor.md#pr13-xorg-and-mtev) are unchanged. The [launch metrics test](tests/launch_metrics.c) calls the production forwarding interface with simulated external operations. The [C stream test](tests/mtev.c) compares both axes with the Rust output and checks every event in both [Motion pinch sequences](motion_check.h).

Run `python3.12 -B ports/fajita/check_gles.py --touch` to cross-compile the bridge library and exercise the [Rust model](scanout/input/tests.rs), [C touch](tests/touch.c), [slot](tests/contacts.c), mtev and [companion](tests/companion_touch.c) tests offline. The [Xvfb check](README.md#validation) with `--linux-739 --sanitizers --lock-stress` also exercises 1,024 lower-margin unlock drags.

For targeted development on [7.3.9 RAM](gles.md#build-one-739-ram-image), use separate `motion`, `interaction` and `settings` replays. They cover two-finger zoom and edges, press and cancel, and single-tap rejection and double-tap wake respectively. Full acceptance of input-driver changes requires [L4](README.md#validation-levels-and-evidence-reuse).

### Targeted results on 21 December 2026

On the host, C at `1ff150b` and Rust produced identical state and output for 2,760,658 generated reports and 22,788,185 events. Both passed the same stream tests. We also rechecked the three accepted stage-eight captures for comparison.

The paired 6T ran three fresh 7.3.9 RAM images. PR1.3 Xorg loaded mtev and mcompositor loaded Nokia Swipe. The following input, pixel and timing checks passed independently.

| Replay | Images | Readbacks | Observed behaviour |
|---|---:|---:|---|
| Motion | 44 | 49 | Inward and outward strokes each kept both IDs for 21 pairs, showed 11 distinct pages and released both fingers. All 180 Home pages matched. |
| Interaction | 22 | 26 | Lock cancellation, app return, Clock press and cancellation, and keyboard input matched. |
| Settings | 40 | 45 | One tap left the standby clock visible. A double tap woke the lock screen. |

All three overall verifications failed. The device reported a steady 0 lux and Qt lacked a timestamped light sample. Offline verification reproduced each failure. A/B state was unchanged. Scripted input and readback cannot establish physical visibility or hand input. Full L4 acceptance remains pending.

## Lock and standby

Stage ten moves the [lock observer and contact routing](scanout/input/lock.rs) and the [standby tap pair](scanout/input/standby.rs) into the bridge library. The [C receiver](lock_session.h) still reads up to 16 mode notifications per tick. Rust applies them in order, then checks the [sysuid window](lock_window.h) once. The bridge acknowledges desktop readiness only after a successful socket write. The [original services](retail-ui.md#scope) retain the display policy, lock surface and unlock animation.

* An opening or closing lock waits up to 4,000 ms for the matching window state. A missing window while locked blocks input immediately and times out after 1,500 ms. Its disappearance alone never unlocks the session.
* While locked, a press requires a ready lock and a hit on its window or a Nokia Swipe input window. A press from the black margin requires the latter. A contact already forwarded to mtev still gets its release when standby starts.
* The 6T adapter accepts two single contacts of at most 300 ms each. Movement may reach 36 physical pixels on each axis. The next press must follow the first release by 30–400 ms and start within 108 physical pixels of the first press on each axis. Overlap or lost synchronization cancels the pair. MCE decides whether to wake.

The [touch check](#touch-input) includes the [service socket and C ABI test](tests/lock_state.c). The [Xvfb test](tests/observer.h) also holds a contact across lock creation and another across the change to standby.

### Lock checks on 21 December 2026

The host compared the C lock code at `963bd71` and the Rust version at 4,954,636 steps. All states, service replies, mtev reports and diagnostics matched, including timeouts and failed writes. Both versions passed 1,024 Xvfb drags. Reconstructing the transitions from six earlier 7.3.9 captures reproduced all 150 recorded lock, standby and desktop notification lines. These captures provide a baseline only.

Three fresh paired 7.3.9 RAM boots passed the individual checks below. The original MCE display and inactivity modules, sysuid lock extension, Xorg mtev and mcompositor with Nokia Swipe were active. The 75 service lines matched the previous batch in order. Across ten lock images, all 2,592,000 background pixels in source rows 240–779 matched.

| Replay | Images | Readbacks | Lock behaviour |
|---|---:|---:|---|
| Settings | 40 | 45 | Four lock and unlock cycles. The standby image stayed identical after one tap. Two taps woke the same lock over the same app. |
| Interaction | 22 | 26 | A short swipe restored the lock. Unlocking over Calculator resumed its original window. |
| Motion | 44 | 49 | The unlock moved after 107.9 ms and reached 385.6 px over 48 swaps. The 50 lock flips had a P95 interval of 18 ms and a P95 frame age of 23 ms. All 179 Home pages matched. |

All three sessions returned with unchanged A/B state. Overall verification again failed at the steady 0 lux sample without a Qt light timestamp. Offline checks reproduced the failures. Full L4 and hands-on checks remain pending.

## Framebuffer checks on 22 December 2026

Against C at `f610d06`, Rust matched 6,840 synthetic shadow updates, 859 boundaries, 2,741,311 row ranges and 392 observations across 56 simulated flip sequences. Replaying 66 earlier and 66 new images through both implementations reproduced the same damage and shadow bytes. The [DRM tests](tests/page_flip.c) also reject a malformed event length and the wrong framebuffer after restoration.

Three paired Linux 7.3.9 RAM checks passed independently and on offline review. Motion matched all 182 Home pages at 59.00 fps. Raster and Retina scrolled Settings at 58.77 and 58.81 fps. All 185 Retina pages retained 2× detail. The moving list matched 211,200 pixels at 1× and 844,800 at 2× against earlier captures. Each run restored the original framebuffer and returned with unchanged A/B state. These targeted checks exclude full L4 and hands-on acceptance.

## Scheduling checks on 22 December 2026

The Rust implementation matched C at `9ef47a5` for 1,107,016 deadlines and their fractional phases, 112 GPU completion cases and 100,000 synthetic timing records. Running both versions on the recorded stages of 1,299 earlier and 1,293 new pages reproduced the same timing counters.

Four paired Linux 7.3.9 RAM checks passed and were independently verified offline. Motion matched all 181 Home pages at 58.68 fps. Settings scrolled at 58.25 fps in Raster and 57.56 fps in Retina. All 181 Retina pages retained 2× detail. The moving list matched the previous batch at both resolutions. One Desktop replay checked 40 images, 45 readbacks and 1,959 flips. Each run restored the original framebuffer and returned with unchanged A/B state. These targeted results exclude full L4 and hands-on acceptance.

## Interaction governor migration on 25 December 2026

The generic [interaction governor](desktop.md#generic-interaction-governor-on-linux-739) (`scanout/governor/boost.rs`) and launch/response metrics (`scanout/governor/metrics.rs`) moved into `libfajita_scanout.a` as `#![forbid(unsafe_code)]` `no_std` modules, with fixed-width C ABI glue in `scanout/governor/mod.rs` and layout assertions in [`boost.h`](boost.h) and [`launch_metrics.h`](launch_metrics.h). Only POSIX sysfs/cgroup2/devfreq/PM QoS calls remain in [`boost_sys.h`](boost_sys.h), alongside PID 1 early setup (`init.c`, `session.h`, `boost_group.h`) and Xlib window hooks (`windows.h`, `bridge.c`).

PID 1 now links the [process groups and weights](scanout/governor/groups.rs) statically from the same library. Rust also owns [foreground selection](scanout/governor/foreground.rs), [device parsing](scanout/governor/devices.rs) and the [display thread hint](scanout/governor/render.rs). The [fault injection test](tests/uclamp.c) fails each group through the production C write binding and checks that each failed promotion triggers a single rollback.

`check_gles.py --extended` passed in 9.32 s, covering 17 `scanout` Rust unit tests (including 6 new governor/metrics tests) and the C/Rust `Governor ABI` tests ([`tests/boost.c`](tests/boost.c), [`tests/launch_metrics.c`](tests/launch_metrics.c)). The full host suite passed 869 tests (5 skipped). On the paired 6T, three fresh offline 7.3.9 RAM builds (`desktop`, `motion`, `apps`) ran cleanly with unchanged A/B state, `GOV cgroups ui=9 apps=3`, `WM boost err=0 off=0`, `END status=0 ... errors=0` and exact Rust-vs-Python nearest-rank P50 parity across all 9 medians:

| Replay | Launches (`c/r/w`) | `active`/`flip`/`settle` P50 (ms) | `pro`/`dem`/`qos`/`gpu` | Home / Lock fps (`>25 ms`) |
| --- | --- | --- | --- | --- |
| Desktop | 10 (`5/5/0`) | 65 / 69 / 492 | 10 / 10 / 36 / 36 | 58.82 (`5`) / 60.16 (`0`); kb `198/397 ms` |
| Motion | 5 (`3/2/0`) | 293 / 300 / 616 | 5 / 5 / 33 / 33 | 58.86 (`4`) / 60.16 (`0`); `opening_calc` `dx=273`, `6` positions, `109.04 ms` |
| Apps | 11 (`7/4/0`) | 125 / 152 / 435 | 12 / 13 / 37 / 37 | 60.16 (`0`) / 59.04 (`1`) |

All three runs hit only 0-lux `EXIT sensor-check=7` and passed every remaining check in read-only offline review. Strict >0 lux L4 on the Rust refactor and hands-on checks remain pending.

Follow-up review fixes moved the `_NET_WM_PID` cache/watch lifecycle (`scanout/governor/pid_cache.rs`, [`pid_cache.h`](pid_cache.h)) and foreground cgroup promote/demote policy (`scanout/governor/focus.rs`) into `#![forbid(unsafe_code)]` Rust modules, switched formatting FFI to `MaybeUninit<u8>` (with zero-initialized C buffers), exposed `boost_latency_us()` as the single latency source of truth, gated launch/response touch tracking on forwarded contacts only (`swipe_input.h`, `windows.h`), and restricted `boost_report.py` directory normalization strictly to `status/`. On that updated build, `check_gles.py --extended` passed in 10.00 s (20 `scanout` Rust tests, `Governor ABI` OK), `tests/windows.c` compiled cleanly against Rust `libfajita_scanout.a`, and the full host suite passed 869 tests (5 skipped). Three fresh paired 6T RAM checks (`desktop`, `motion`, `apps` in `local/perf-rust-v2.gyFWn4`) ran cleanly with unchanged A/B state, `GOV cgroups ui=9 apps=3`, `err=0 off=0`, exact Rust/Python P50 parity and `0LUX_NON_SENSOR_PASS` offline reviews:

| Replay | Launches (`c/r/w`) | `active`/`flip`/`settle` P50 (ms) | `pro`/`dem`/`qos`/`gpu` | Home / Lock fps (`>25 ms`) |
| --- | --- | --- | --- | --- |
| Desktop | 10 (`5/5/0`) | 61 / 65 / 480 | 10 / 10 / 35 / 35 | 59.08 (`3`) / 59.32 (`1`); kb `201/396 ms` |
| Motion | 5 (`3/2/0`) | 298 / 309 / 626 | 5 / 5 / 35 / 35 | 58.47 (`5`) / 59.46 (`1`); `opening_calc` `dx=273`, `5` positions, `101.72 ms` |
| Apps | 11 (`7/4/0`) | 118 / 123 / 419 | 12 / 13 / 38 / 38 | 59.63 (`2`) / 59.05 (`1`) |

A second review pass separated normal contact release from cancelled or failed forwarding (`CONTACT_CANCEL`/`CONTACT_IDLE`/`CONTACT_ACTIVE`, calling `lm_touch_cancel()` on viewport slide-out, mid-press input disable, slot replacement, `prior_ignore`, and `panel_contact`/`XTest` errors) and updated `focus.rs`/`boost_sys.h` to distinguish `ENOENT`/`ESRCH` exits from real cgroup read/write errors with bounded retries. `check_gles.py --extended` passed in 9.52 s (20 `scanout` Rust tests, `Governor ABI` OK), `tests/windows.c` compiled cleanly (`-Werror`), and the full host suite passed 869 tests (5 skipped). Three fresh paired 6T RAM checks (`desktop`, `motion`, `apps` in `local/perf-rust-v3.b8rUjf`) returned safely with unchanged A/B state, `GOV cgroups ui=9 apps=3`, `err=0 off=0`, exact Rust/Python P50 parity and `0LUX_NON_SENSOR_PASS` offline reviews. In `apps`, `trace.bin` showed 11 launch operations across v2, v3 and v4, with Camera briefly entering foreground before returning to Home in all three: v2 stayed `37.67 ms` with `1` completed flip (`11` completed launches), v3 stayed `38.11 ms` with `0` completed flips (`10` completed launches), and v4 stayed `38.30 ms` with `2` completed flips (`11` completed launches); only v3 missed a flip during that brief visit.

| Replay | Launches (`c/r/w`) | `active`/`flip`/`settle` P50 (ms) | `pro`/`dem`/`qos`/`gpu` | Home / Lock fps (`>25 ms`) |
| --- | --- | --- | --- | --- |
| Desktop | 10 (`5/5/0`) | 65 / 68 / 505 | 10 / 10 / 36 / 36 | 58.70 (`3`) / 59.31 (`1`); kb `183/375 ms` |
| Motion | 5 (`3/2/0`) | 285 / 289 / 644 | 5 / 5 / 33 / 33 | 59.16 (`3`) / 59.50 (`1`); `opening_calc` `dx=273`, `5` positions, `97.89 ms` |
| Apps | 10 (`6/4/0`) | 105 / 126 / 410 | 12 / 13 / 38 / 38 | 60.01 (`0`) / 59.07 (`1`) |

A third review pass consolidated the focus retry state machine into Rust (`FocusState`, `boost_focus_retries() = 3`, removing the duplicate C macro), injected fake cgroup/proc paths into `tests/boost.c` so host tests never touch real `/sys/fs/cgroup`, guarded `LaunchMetrics::touch_cancel()` so ignored/never-forwarded touches do not clear a prior valid tap's stats, and added explicit `incomplete=` reporting on `WM launch` (surfaced by `boost_report.py` and validated by `linux739.check_launch_metrics`). `check_gles.py --extended` passed in 11.43 s (20 `scanout` Rust tests, `Governor ABI` OK), `tests/windows.c` compiled cleanly (`-Werror`), and the full host suite passed 870 tests (5 skipped). Three fresh paired 6T RAM checks (`local/perf-rust-v4.n1kb9d`) returned safely with unchanged A/B state, `GOV cgroups ui=9 apps=3`, `err=0 off=0`, `incomplete=0`, exact Rust/Python P50 parity and `0LUX_NON_SENSOR_PASS` offline reviews:

| Replay | Launches (`c/r/w`, `inc`) | `active`/`flip`/`settle` P50 (ms) | `pro`/`dem`/`qos`/`gpu` | Home / Lock fps (`>25 ms`) |
| --- | --- | --- | --- | --- |
| Desktop | 10 (`5/5/0`, `0`) | 52 / 64 / 499 | 10 / 10 / 34 / 34 | 58.96 (`4`) / 59.97 (`0`); kb `194/398 ms` |
| Motion | 5 (`3/2/0`, `0`) | 294 / 315 / 615 | 5 / 5 / 33 / 33 | 58.95 (`4`) / 59.40 (`1`); `opening_calc` `dx=273`, `7` positions, `120.87 ms` |
| Apps | 11 (`7/4/0`, `0`) | 123 / 127 / 425 | 12 / 13 / 37 / 37 | 60.06 (`0`) / 59.81 (`0`) |
