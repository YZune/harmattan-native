# Working on Harmattan Native

[简体中文](AGENTS.zh-CN.md)

- Work from the repository root. Check Git status and diffs first. Keep English and Chinese docs aligned. Preserve [notices](NOTICE) and [input locks](docs/guest-inputs.md).
- Keep media, firmware, SDKs, images, private USB identifiers, pairing profiles, captures and logs out of Git. Reuse verified inputs. Build and capture in fresh directories. Preserve existing inputs, builds and evidence.
- Use Python 3.12+. For behavior changes, run relevant unit tests before the [source check](README.md#check-the-source-offline). For docs alone, the source check suffices. The checker reads the Git **index**. Stage only intended changes, review staged and unstaged diffs and run `git diff --cached --check`.
- Check changed images with `verify.py`, supplying the original filesystem when available. Report host tests, native execution and hands-on tests separately. Panel reports alone cannot confirm visibility or human touch.
- For graphics changes, use the [motion checks](ports/fajita/mcompositor.md#what-qualifies-as-a-pass) to examine intermediate frames as well as endpoints. Trace the reference to the original component that owns the transition. Explain differences before changing a pixel reference.

## Paired OnePlus 6T

- When the task needs the phone, use the [paired workflow](ports/fajita/README.md#physical-device-precautions) directly for read-only checks, temporary RAM boots, diagnostics and repeat tests. No separate user approval is needed per step or run.
- Keep model, pairing, image, battery and A/B checks. Follow the [hardware guide](ports/fajita/hardware.md) for radio restrictions, preflights, one-use receipts and on-device confirmations. Stop on unexpected device state, preserve evidence and avoid automatic retries.
- Using another phone or making persistent changes such as flashing, wiping, switching slots or marking boot success requires an explicit user request.
