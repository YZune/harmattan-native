# Layering Harmattan Native in one repository

[简体中文](layering.zh-CN.md) · [Source map](architecture.md) · [Porting](porting.md) · [Current support](../STATUS.md)

The goal is to run the same MeeGo Harmattan PR1.3 desktop on multiple boards. For another phone with a known chip, start with the device tree, board drivers and device manifest. A new chip also needs platform support. Each phone keeps its own acceptance record.

**Progress** — Phase 1 passed acceptance. The Ace 3 passed the Phase 2 Adreno 740 desktop and swipe recheck. The 6T remains the supported port. The 6T passed [full offline L4 and Power](../ports/fajita/gles.md#full-l4-on-31-december-2026) with the shared graphics backends on 31 December. Physical multitouch and full motion acceptance remain open. The directories and profiles below describe the migration target. The existing `sh start` command still applies only to the 6T.

## Dependency direction

Following the [Phorepoc layering rules](https://github.com/Phorepoc/pdk/blob/main/docs/layering.md) and [PaeoniaOS device manifests](https://github.com/PaeoniaOS/devices), keep common code, ports and tests at one Git revision. The board build selects modules. Shared modules receive the parameters they need without looking up a board directory. Host tools run only during builds or checks.

| Directory | Owns | Interfaces it can use |
| --- | --- | --- |
| `tools/host/` | Scratch storage, resource budgets, CPIO, ELF, device tree parsing and compression | Host standard library and pinned external tools. Callers supply device packaging rules |
| `core/pr13/` | Read-only extraction, original resources and ARM32 import resolution, later the session and app manifests | Host tools at build time. Preserve original ABIs, D-Bus names and call order at runtime |
| `adapters/` | Coordinate, contact, graphics and service translation between Linux and PR1.3 | Original interfaces, generic Linux interfaces and explicit peers. Boards supply dimensions, handles and capabilities |
| `soc/qualcomm/` | Common Qualcomm driver support and differences in `sdm845/` and `sm8550/` | Generic interfaces and public chip definitions. Cannot select a particular panel, pairing record or recovery policy |
| `ports/<codename>/` | Board identity, pins, device tree, panel, firmware requirements, images and verification profiles | Compose the modules above. Each port must eventually build and verify with every other port directory absent |

Keep the existing ARM32 startup code in `common/armel/`. Preserve [NOTICE](../NOTICE), [input locks](guest-inputs.md), licence headers and digest checks. Track extraction rules and adapters. Originals, firmware, pairing data, images and captures stay private.

## Phase 1 · Share host tools, original files and input

Keep both ports’ build entry points, image formats and inputs. Save the source baseline for both before editing. Check each module in turn, then freeze the batch.

1. **Host tools.** Move resource detection, scratch management, FDT parsing, deterministic gzip and CPIO handling out of the 6T port. Check host commands, standalone scripts and the packaged Mac companion against the same implementation. Keep a single scratch registry per workspace, the separate session registry, excluded cache regions and failure recovery. Check 6T v0 and Ace 3 v4 envelopes separately.
2. **Original files.** Move read-only ext4 extraction, link resolution, resource selection and ARM32 import resolution to `core/pr13/`. Share batched ELF inspection. Ports select their own file sets. Keep root filesystem, path, mode, size and digest checks. Compare the selected manifests before and after with identical inputs. Reject missing dependencies and modified data.
3. **Geometry and input.** Share safe Rust implementations. Each port supplies panel dimensions. Keep the 480 × 854 logical desktop and 854 × 480 X canvas. Display and touch use one pixel-centre transform. Share type B slots, edge entry and type A mtev reports. Hardware identification, calibration, event I/O, lock and standby stay with the port. Only the original Nokia Swipe interprets a gesture.
4. **Build and provenance.** Update source inventories, the public tree check, documentation links and tests. A shared source change must reach the relevant build or verifier. Retain old captures with their matching source and never rewrite an old record to match a new manifest.

| Host check | 6T | Ace 3 |
| --- | --- | --- |
| Panel and visible first and last rows, zero based | 1080 × 2340, 209–2130 | 1264 × 2780, 265–2513 |
| Coordinates and contacts | Traverse edge columns, check margins, entry, exit, cancellation, slot reuse and the C ABI | Same geometry cases plus S3910 routing and separate physical and replay profiles |
| Originals and packaging | Check private cache spans, original file manifest and imports in the bundled scripts | Check the original manifest, desktop supplement and source digests for display and touch profiles |

Exit when both ports use these implementations, shared modules can be tested without board directories, host and original file comparisons pass and the device runs below are complete. Remove remaining direct dependencies between ports in subsequent phases.

### First batch and remaining dependencies

Both ports now use the [archive tools](../tools/host/newc.py), [original file selector](../core/pr13/retail.py), [panel geometry](../adapters/display/geometry.rs) and [input handling](../adapters/input/mod.rs). For example, a new panel that also fits the desktop to its width with vertical margins supplies portrait dimensions and calibrated coordinates. The shared code maps them to the X canvas, handles contacts entering from a margin and produces mtev reports. Panel power, the touch bus and contact acquisition still need bring-up on the new phone.

Before this batch, 16 of the 19 top-level Python files in `ports/astonc/` directly imported 6T modules. At the end of phase 1, six imported 11 distinct modules. After the backend split, four of 21 files import six modules. This counts direct Python imports only. The whole image still needs the 6T directory for session components, assembly, board tools and input locks.

| Ace 3 dependencies after phase 1 | Work involved | Migration |
| --- | --- | --- |
| `renderer.py`, `softpipe.py` | EGL/GLES bridge, Mesa build, ARM linking and library verification | Phase 2 removed the direct imports and preserved runtime library paths and ABIs |
| `desktop_files.py`, `gui.py` | Original desktop files, Xorg, Qt headers and dummy video driver | Phase 3, selected by profile in both ports |
| `check.py`, `ram.py` | Kernel preparation, board builds and native probes | Phase 4, then remove the 6T source directory lookup |

Run the [isolation tests](../tools/tests/test_layers.py) from the repository root with Python 3.12+, a Rust compiler supporting edition 2024 and a host C compiler. They copy only the shared code and required test entry points, leaving out all ports. They check archives, scratch storage and the PR1.3 modules, then compile and run the contact tests for a synthetic 960 × 1920 panel.

```sh
python3.12 -B -m unittest discover -s tools/tests -v
```

Continue with the [host development guide](development.md) and [Ace 3 port notes](../ports/astonc/README.md). Retain the comparison results. Compare the 6T offline boot image, hardware pack and manifest byte for byte. The Ace 3 manifest now includes `shared` source digests. Check them against the enabled features and verify the image with the original filesystem. Phase 1 passed acceptance. Recheck subsequent changes according to the impact of each batch.

## Phase 2 · Separate graphics backends

### Interfaces now in use

The [build profile](../adapters/graphics/bridge.py) selects one native window type and one expected renderer per worker. The build checks the AArch64 ELF, dynamic dependencies and imported surface operations. At startup the worker requires an exact Mesa `GL_RENDERER` match and checks the colours, row order and channels of a test frame. A renderer mismatch stops startup.

| Profile | Native window | Output | Current use |
| --- | --- | --- | --- |
| 6T · `FD630` | [GBM](../adapters/graphics/gbm_surface.h) | Linear ARGB8888 with copy or the existing Xorg DMA-BUF hand-off | Adreno 630 desktop and application bridge |
| Ace 3 · `softpipe` | [Surfaceless EGL pbuffer](../adapters/graphics/pbuffer_surface.h) | Read RGBA and use [Rust](../adapters/graphics/readback.rs) to reverse rows and convert to BGRA | Existing temporary RAM desktop and CPU replay baseline |
| Ace 3 · `FD740` | GBM | Linear copies, no Xorg buffer sharing | [Opt-in RAM image](../ports/astonc/ram.py) with a verified MSM render node and FD740 test frame |

1. **Commands and contexts.** The [ARM32 client](../adapters/graphics/egl/lib.rs) and [AArch64 worker](../adapters/graphics/gles-worker.c) share the [operation table](../adapters/graphics/gles_api.py). Keep the 48-byte packet header, 8 MiB batch and context, draw and read tokens. The original mcompositor and Nokia Swipe own animations and gestures.
2. **Window ownership.** [Rust](../adapters/graphics/backend.rs) manages the startup drawable and client windows. Capture the EGL error before releasing a failed allocation. Retire pending front buffers before destroying the EGL surface and releasing the native window. An application's own [offscreen pbuffer](../adapters/graphics/gles/pbuffers.rs) works independently of the native backend.
3. **Submission and release.** GBM locks the front buffer after swap. Release it after copying or follow the [receipt protocol](../adapters/graphics/gles/screen.rs) when Xorg takes it. The pbuffer uses private readback storage and cannot export DMA-BUFs. Profiles retain the original applications, desktop and 854 × 480 X canvas.

### ARM32 clients and verification

The [link recipe](../adapters/graphics/bridge.py) selects the compositor or application shim, preserves the private EGL symbols and links XDamage and XFixes only for the compositor. Both ports use the same [Home painting](../adapters/graphics/paint.cpp) and [Qt raster](../adapters/graphics/raster.cpp) sources. The 6T provides its own high-resolution and CPU affinity options. [X11 motion sampling](../adapters/graphics/motion_grid.h) uses the logical canvas. Only the [6T scanout](../ports/fajita/motion_tag.h) adds panel geometry and filtering. The Ace 3 supplies the checked X11 header lock and builds its own RAM loader outside the renderer.

| Phase 2 check | Result |
| --- | --- |
| Build the two Ace 3 renderers without a 6T source directory | All 16 FD740 and 15 softpipe outputs matched their respective baselines byte for byte |
| Build and verify both Ace 3 RAM images with the original filesystem | Both passed. Each `desktop.z` matched its own previous build. The source manifest changed with the move |
| Rebuild 6T AppGL, Motion, Raster and Retina offline | With the graphics changes isolated, the boot image, hardware package and manifest matched for all four cases |
| Device acceptance | Ace 3 passed two FD740 RAM replays after the client move and a separate flip stress test. The targeted commit covers code tree `49a9921b8e74`. The later 6T candidate `b63354528ad0` passed all 22 RAM runs and the separate Power rehearsal |

### Adreno 740 device validation

The [Ace 3 guide](../ports/astonc/README.md) records the firmware locks, driver build, failures and rechecks. The original compositor loaded Nokia Swipe. The same 700 ms Calculator return produced 48 distinct intermediate positions in each run after the move, compared with 49 and 50 before and nine on softpipe. Endpoint pixels matched. Keep GPU loading off in display-only builds. The owner confirmed smooth, responsive dragging on the touchscreen. Rapid submissions reproduced a repeated vblank. The [Ace 3 adapter](../ports/astonc/flip.rs) waits for the next sequence before submitting again. The same stress test passed 1,876 flips with all receipt checks enabled. Keep the same thresholds and compare the CPU copy and Xorg readback costs before changing the hand-off.

## Phase 3 · Share the system session

Use the [6T inventory](../ports/fajita/pr13-audit.md) and [PR1.3 porting plan](pr13-port-plan.md) to distinguish shared retail triggers from board-specific readiness and explicit exceptions.

Follow the [original service flow](../ports/fajita/services.md) as startup dependencies, process ownership and functional checks move over. The following composable profiles describe system content separately from hardware readiness. They are planned file and task lists. There are no matching command-line options yet.

| Profile | Adds | Evidence to enable |
| --- | --- | --- |
| `minimal` | Loader, glibc, QtCore | Native ARM32 execution, threads and shared memory |
| `graphics` | Xorg, QtGui, mtev | Original image and input mapping, with physical and injected input recorded separately |
| `desktop` | Home, mcompositor, Nokia Swipe | Processes, windows, plug-ins, pixels and swipe timing |
| `system` | sysuid, MCE, lock screen, Settings, keyboard | Bus owners, context, keys, standby and wake |
| `full` | Original apps and supported hardware services | Per-app regressions, cross-process data flow and corresponding hardware checks |

When a required interface is missing, identify its caller and the missing capability. Leave that profile pending. Daily, replay, profiling and resident builds share one desktop definition. Never replace original UI or gesture handling to fill a gap.

## Phase 4 · Separate chips and boards

Separate shared Linux 7.3.9 source preparation, patch order and tool versions from platform settings. Compare AArch32 execution, IOMMU, clocks, power domains and GPU firmware. Extract only proven common requirements. Migrate audio, power, sensor and connectivity interfaces by subsystem. Preserve original service ownership and run the [offline board checks](../ports/fajita/hardware.md#offline-board-checks).

Each port’s `device.toml` will select the chip, board variant, drivers, image format, supported build profiles and corresponding checks. Reject unknown variants and conflicting profiles. Track buildable and verified capabilities separately. Exercise cross-board mismatches as negative cases. Keep identity, pairing, both slot checks, radio restrictions and recovery procedures separate.

## Phase 5 · Unify build and acceptance entry points

Start with offline planning, builds, verification and replay reports. Each port explicitly supplies its own device entry point. Keep the current 6T commands and defaults. CI exports shared sources with one port at a time and runs its host tests independently. With private inputs available, each isolated export must also build and verify its own image. For a sibling board, check whether the board changes alone suffice. Record missing shared interfaces and add tests for them.

## Acceptance and rollback for every batch

- Use [managed scratch storage](development.md) for offline comparisons. Run module and host tests for both ports before checking the staged diff, bilingual links and source. Run the corresponding `verify.py` for every changed image, with the original filesystem when available.
- Choose the [level by impact](../ports/fajita/README.md#validation-levels-and-evidence-reuse). Phase 1 touches display and input, so the 6T batch requires L4. Freeze the candidate for the [full 7.3.9 checklist](../ports/fajita/gles.md#grouped-739-diagnostics), four consecutive Desktop passes, separate Power rehearsal and affected app and hardware checks. Preserve pixel, motion and timing thresholds.
- Use the Ace 3 temporary boot workflow only under separate authorization. Report offline checks, native execution, visible output and human touch separately. 6T results cannot establish Ace 3 behaviour.
- Record candidate sources, input digests, profiles, coverage and failures. On a discrepancy, preserve the failure and rebuild the previous matching source and inputs as a control. Revert the batch or fix it and repeat the affected checks. Keep the phase open until acceptance is complete.
