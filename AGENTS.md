# Working on Harmattan Native

[简体中文](AGENTS.zh-CN.md)

- Work from the repository root. Check Git status and diffs first. Keep English and Chinese docs aligned. Preserve [notices](NOTICE) and [input locks](docs/guest-inputs.md).
- Keep media, firmware, SDKs, images, private USB identifiers, pairing profiles, captures and logs out of Git. Reuse verified inputs. Build and capture in fresh directories. Preserve existing inputs, builds and evidence.
- Use Python 3.12+. For behavior changes, run relevant unit tests before the [source check](README.md#check-the-source-offline). For docs alone, the source check suffices. The checker reads the Git **index**. Stage only intended changes, review staged and unstaged diffs and run `git diff --cached --check`.
- Check changed images with `verify.py`, supplying the original filesystem when available. Report host tests, native execution and hands-on tests separately. Panel reports alone cannot confirm visibility or human touch.

## Preserve the original N9 experience

- During the port, keep visuals, motion and interactions faithful to Harmattan PR1.3. Limit changes to hardware drivers by default. If a missing interface requires a compatibility layer outside the driver, explain why and implement only the interface the original component needs.
- Identify and port the original component responsible for each UI element or interaction. Do not substitute a custom compositor, UI, gesture recognizer or animation. If the original cannot run yet, document why and list any visible differences.
- Preserve the original assets, layout, gesture thresholds and animation timing even when optimizing performance. If pixels differ, check the driver and compatibility layer first. Document the cause before updating the reference.
- For graphics changes, verify which processes and modules handled the interaction. Confirm that PR1.3 `mcompositor` loaded Nokia Swipe. Keep a single desktop across paired boots, resident packaging and profiling. Use the [motion checks](ports/fajita/mcompositor.md#what-qualifies-as-a-pass) to compare endpoints, intermediate frames and timing.

## Validate 6T Rust refactors in batches

- Group related modules into one candidate. Check each module for correctness as you migrate it. Use host tests, compare C and Rust results on the same inputs and replay relevant captures offline. Run targeted device checks as needed.
- Keep all acceptance thresholds, including pixels and timing. Address correctness failures and severe, reproducible slowdowns in the current batch. Record routine performance measurements and defer extra benchmarking and tuning to a dedicated pass. A single FPS fluctuation within bounds needs no extra boots.
- Choose the [validation level](ports/fajita/README.md#validation-levels-and-evidence-reuse) for the whole batch. For L4, freeze the candidate and run the [full 7.3.9 checklist](ports/fajita/gles.md#grouped-739-diagnostics) once per batch, including four consecutive Desktop passes. Also complete the separate Power rehearsal and all affected app and hardware checks.
- Preserve failures and report individual results separately from overall acceptance. If the candidate changes, rerun affected checks under the evidence reuse rules. Commit the batch only after every change passes its required device checks.

## Paired OnePlus 6T

- When the task needs the phone, use the [paired workflow](ports/fajita/README.md#physical-device-precautions) directly for read-only checks, temporary RAM boots, diagnostics and repeat tests. No separate user approval is needed per step or run.
- Keep model, pairing, image, battery and A/B checks. Follow the [hardware guide](ports/fajita/hardware.md) for radio restrictions, preflights, one-use receipts and on-device confirmations. Stop on unexpected device state, preserve evidence and avoid automatic retries.
- Using another phone or making persistent changes such as flashing, wiping, switching slots or marking boot success requires an explicit user request.
