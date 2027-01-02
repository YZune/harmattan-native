# Working on Harmattan Native

[简体中文](AGENTS.zh-CN.md)

- Work from the repository root. Check Git status and diffs first. Keep English and Chinese docs aligned. Preserve [notices](NOTICE) and [input locks](docs/guest-inputs.md).

## First run

- For a requested temporary 6T boot with dependency setup, run `sh start run --setup` once. For a build only, use `sh start build --setup`. Append `--fetch-media` only when the user authorizes downloading both originals they have permission to use. `sh start` only plans.
- Use upstream by default. For a mainland China connection append `--china`. Respect the user's `HARMATTAN_MIRRORS` and package settings. Use `sh start network --china --direct` to sample access without proxies and `sh start sources --china` for offline filenames and hashes. Omit `--china` elsewhere. Originals go in `downloads/guest-media/` and public archives in `downloads/public/`. Name any missing files and the directory. Keep versions, digest checks and HTTPS intact.
- Keep the foreground command running. Tell the owner to answer the Mac pairing dialogs privately. Wait on the same process. Only the final `RAM_VERIFIED` confirms a verified phone session. `IMAGE_VERIFIED` confirms a build only. On `DEVICE_STOP`, stop without retrying. For other results, missing tools or media, follow [first run](docs/start.md). Share the short result, never raw logs or identifiers.

## Development

- Before large builds or replay batches, [check available resources](docs/build-from-scratch.md#plan-space-and-memory). Budget for retained images, captures and any VM disk. Reuse verified tools, kernel bundles and base files. On constrained hosts run one build at a time.
- Use [managed scratch storage](docs/development.md#clean-up-after-debugging) for temporary test disks, throwaway images, exports and one-off caches. Save logs and required evidence outside it. On success, failure or cancellation, stop the foreground jobs, unmount test volumes and run `python3.12 -B scripts/scratch.py check`. Resolve abandoned work before committing or reporting completion. Report cleanup failures and any intentionally retained work trees.
- Use the [batch storage plan](ports/fajita/gles.md#manage-replay-storage) for grouped runs. Keep device evidence, failure records and the matching image store together. Use `--compare-with` for named RAM and Power reproductions. Check the separate [Mac session registry](ports/fajita/mac/README.md#retained-sessions-and-temporary-files) after companion work.
- Review new artifact growth with `python3.12 -B scripts/scratch.py usage`. [Record the reason](docs/development.md#record-retained-builds) for keeping large outputs. Keep the shared image store and each run’s receipt together.
- Keep media, firmware, SDKs, images, private USB identifiers, pairing profiles, captures and logs out of Git. The sole media exception is the [three reviewed demonstration photos](docs/photos/README.md) pinned by the source checker. Reuse verified inputs. Build and capture in fresh directories. Preserve existing inputs, builds and evidence. For explicitly requested cleanup, follow the [retention and reuse rules](ports/fajita/README.md#validation-levels-and-evidence-reuse).
- Use Python 3.12+. For behavior changes, run relevant unit tests before the [source check](README.md#check-the-source-offline). For docs alone, the source check suffices. The checker reads the Git **index**. Stage only intended changes, review staged and unstaged diffs and run `git diff --cached --check`.
- Check changed images with `verify.py`, supplying the original filesystem when available. Report host tests, native execution and hands-on tests separately. Panel reports alone cannot confirm visibility or human touch.

## Prioritize the 6T and share code incrementally

- Keep the ports in one repository. Use the OnePlus 6T (`fajita`) as the reference device and prioritize its day-to-day functionality, reliability and performance. Use the OnePlus Ace 3 (`astonc`) to check which interfaces work across devices. Record acceptance separately for each phone. The device authorization rules below still apply.
- Put new shared PR1.3 file and service definitions in `core/pr13/`, reusable Linux adapters in `adapters/` and host utilities in `tools/host/`. Keep board drivers, calibration and hardware startup order in `ports/<codename>/`. Each port supplies its capabilities and parameters. Shared modules must be testable without the port directories.
- Keep refactoring close to the feature being changed. Leave stable code in place until another port needs it or duplication makes fixes harder. Revisit [phase 3, sharing the system session](docs/layering.md#phase-3--share-the-system-session), when the 6T service startup order settles, the Ace 3 needs services such as the lock screen or keyboard, or both ports start implementing the same service. Verify the original callers and data flow for each service you extract.

## Preserve the original N9 experience

- Use the **subtractive PR1.3 baseline** for daily RAM and resident desktops. Start from the complete locked Nokia N9 retail filesystem (with only the three optional large `/opt` games separated by default) mounted read-only under OverlayFS (`--pr13-overlay`), keep original Upstart jobs and D-Bus policies/services by default, and record every exclusion or mask in `core/pr13/exclusions.py` with category, reason and reopening condition. Do not introduce new one-off additive file packs (like `media_pack` / `local_actions`) for ordinary PR1.3 features. Reserve additive packs for isolated RAM diagnostics.
- Keep Harmattan PR1.3 visuals, motion and interactions faithful to the N9. For ports and Rust refactors, trace the [original service and data flow](ports/fajita/services.md#work-up-from-the-device). Limit hardware changes to kernel drivers and user-space device adapters by default. For a missing interface, document why the caller needs it and implement only what it needs.
- Identify and port the original component responsible for each UI element or interaction. Do not substitute a custom compositor, UI, gesture recognizer or animation. If the original cannot run yet, document why and list any visible differences.
- Preserve the original assets, layout, gesture thresholds and animation timing even when optimizing performance. If pixels differ, check the driver and compatibility layer first. Document the cause before updating the reference.
- For graphics changes, verify which processes and modules handled the interaction. Confirm that PR1.3 `mcompositor` loaded Nokia Swipe. Keep a single desktop across paired boots, resident packaging and profiling. Use the [motion checks](ports/fajita/mcompositor.md#what-qualifies-as-a-pass) to compare endpoints, intermediate frames and timing.

## Prefer Rust for device adapters

- Default to Rust for new or refactored device adapters and compatibility code, including extensions to existing C modules. Reuse the target's Rust library where possible. Implement policy, state machines, algorithms, parsing, validation, resource lifetimes and error recovery in safe Rust.
- Keep C bindings thin for system calls, X11, Vulkan, original library ABIs and hardware access. Define each policy threshold once and give each state transition and recovery action one owner. For example, C reports a failed write and Rust decides whether to retry or roll back.
- Keep Python for host builds, offline analysis and acceptance tools. Test the production Rust logic directly. Use C tests for ABI checks, simulated external calls and independent reference comparisons. Avoid copying the production state machine into tests.
- Review all new C logic, including inline functions in headers. If logic beyond the bindings must stay in C, explain the technical reason and the scope of the exception in the change summary.

## Validate 6T refactors and service handoffs in batches

- Group related changes into one candidate. Run host tests and replay relevant captures. Compare C and Rust on identical inputs when migrating an algorithm. When replacing manual launches, trace the retail declaration, trigger, sole supervisor and actual consumer. Record each board exception and test normal boot, activation, first use and recovery separately.
- Keep all acceptance thresholds, including pixels and timing. Address correctness failures and severe, reproducible slowdowns in the current batch. Record routine performance measurements and defer extra benchmarking and tuning to a dedicated pass. A single FPS fluctuation within bounds needs no extra boots.
- For incremental PR1.3 porting on the 6T, [choose checks by impact](ports/fajita/README.md#validation-levels-and-evidence-reuse). Recheck matching captures first, then run the [targeted cases](ports/fajita/gles.md#targeted-acceptance) for affected consumers and hardware. Exercise a real consumer through the current startup path for shared services. Core replays require offline configured PR1.3 Upstart through `INIT_DONE`. Record expected and actual startup. Keep isolated diagnostics, historical evidence and hands-on results separate.
- **Standing permission for this work.** After the relevant host and targeted device checks pass, you may commit without asking again or waiting for L4. Record the tested revision or source fingerprint, impact, results, failures, reused evidence and checks outstanding at the next milestone. Mark L4 pending. Stop on failure, preserve evidence, diagnose offline and rerun affected checks after changes. Never pool partial batches for full acceptance.
- At a phase milestone or system session cutover, and before resident installation or formal delivery, freeze the accumulated changes for one [full 7.3.9 checklist](ports/fajita/gles.md#grouped-739-diagnostics). Include four consecutive Desktop passes, separate Power and all affected app and hardware checks. The full run already includes the core cases. Shared graphics, input, global scheduling and unbounded changes still require L4 under the validation rules.

## Paired OnePlus 6T

- Use only the [pinned Linux 7.3.9 bundle](ports/fajita/linux739.md) for new builds, normal boots and Mac packages. For device tree, kernel configuration, module or firmware changes, run the [offline board checks](ports/fajita/hardware.md#offline-board-checks).
- When the task needs the phone, use the [paired workflow](ports/fajita/README.md#physical-device-precautions) directly for read-only checks, temporary RAM boots, diagnostics and repeat tests. No separate user approval is needed per step or run.
- Check model, pairing, image, battery and both slots. Respect preflights, one-use requests and required on-device confirmations. Keep the [radio restrictions](ports/fajita/hardware.md) in force. The old modem, WLAN and USB networking trials remain retired. Use `--offline` for ordinary regression and rehearsal builds. The [daily RAM](ports/fajita/hardware.md#daily-ram-wi-fi) and [resident](ports/fajita/hardware.md#resident-wi-fi) WLAN paths have separate requirements. Stop on unexpected state, preserve evidence and avoid automatic retries.
- Using another phone or making persistent changes such as flashing, wiping, switching slots or marking boot success requires an explicit user request. For resident upgrades or restores, follow the [resident guide](ports/fajita/resident.md#evidence-before-installation).
