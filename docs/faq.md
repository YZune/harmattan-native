# Build and test troubleshooting

[简体中文](faq.zh-CN.md) · [Start from scratch](build-from-scratch.md) · [Host tests](development.md) · [Report a problem](../CONTRIBUTING.md)

## Can I help without an N9 or a 6T?

Yes. Run the [quick start](../README.md#check-the-source-offline) or choose a [host task](../ROADMAP.md). With the extra tools installed, the public suite, ARM cross-compilation and synthetic X11 checks also run without either device or its firmware.

## Why did the host check fail?

| Symptom | What to check |
| --- | --- |
| Python cannot import `itertools.batched` | Check the interpreter used by that command. Use `python3.12` or newer. For the strict public suite use `python3.14` with `compression.zstd`. |
| Unexpected skip or missing expected skip | Compare the names and reasons with the [three media cases](development.md#full-host-suite). Run `scripts/doctor.py host` with Python 3.14 and fix the missing dependency. The public runner clears private media variables. |
| A Rust target cannot find `std` | Use `scripts/doctor.py graphics` with Python 3.14. Check which compiler `FAJITA_RUSTC` selects and install the target for that compiler. |
| Missing `ld.lld` or `pkg-config` modules | Check `PATH` and `PKG_CONFIG_PATH` in the current shell. For X11, run `python3.12 -B scripts/doctor.py x11`. The window test starts its own Xvfb. |
| A source check sees an older edit | In a checkout the checker reads the index. Review `git diff` and `git diff --cached` before staging the intended files. In a source archive, check a fresh export without generated files. |
| `shell examples differ` | Compare the commands in English and Chinese, including option order. Full-line shell comments may be translated. |

## What if a package disappeared or a hash differs?

List the relevant [input group](guest-inputs.md#check-local-inputs) and check a trusted local cache. For an APK, check the exact filename on the original mirror even if the directory lists a newer revision. Check whether an older file higher in the search order shadows your copy. Preserve the lock and fail the build if a match is unavailable. Report only the public package name and expected revision. Never attach private media or a binary cache.

## Which kernel should I use?

- For the first offline build select `--offline` and verify `bundle-offline`. If `LLVM_BIN` fails, compare `clang --version` with `CONFIG_CC_VERSION_TEXT` in `fajita.config`. Use upstream LLVM and LLD 22.1.8 from the same release.
- For a daily RAM or resident WLAN build, the kernel flags are `--wcn-739 --wcn-settings` and the inventory group is `bundle-daily`. The separate `--wcn-739` diagnostic kernel uses `bundle-diagnostic`. Keep the three outputs separate. See [wireless restrictions](../ports/fajita/hardware.md).
- If Kbuild rejects the path, use a new absolute output path containing only ASCII letters, digits, underscores, dots, slashes and hyphens. Retain prior directories.

## Does a verified build mean the phone works?

A verified image covers local content and structure. For tested configurations see [Status](../STATUS.md). When a paired device returns unexpected state, stop and preserve the records locally. Do not retry or change slots. Review the [device precautions](../ports/fajita/README.md#physical-device-precautions) and [private reporting process](../SECURITY.md).
