# Build and test troubleshooting

[简体中文](faq.zh-CN.md) · [Start from scratch](build-from-scratch.md) · [Host tests](development.md) · [Report a problem](../CONTRIBUTING.md)

## Can I help without an N9 or a 6T?

Yes. Run the [quick start](../README.md#check-the-source-offline) or choose a [host task](../ROADMAP.md). With the extra tools installed, the public suite, ARM cross-compilation and synthetic X11 checks also run without either device or its firmware.

## Why did the host check fail?

| Symptom | What to check |
| --- | --- |
| Python cannot import `itertools.batched` | Check the interpreter used by that command. Use `python3.12` or newer. For the strict public suite use `python3.14` with `compression.zstd`. |
| Unexpected skip or missing expected skip | Compare the names and reasons with the [expected skips](development.md#full-host-suite). Run `scripts/doctor.py host` with Python 3.14 and fix the missing dependency. The public runner clears private media variables. |
| A Rust target cannot find `std` | Use `scripts/doctor.py graphics` with Python 3.14. Check which compiler `FAJITA_RUSTC` selects and install the target for that compiler. |
| Missing `ld.lld` or `pkg-config` modules | Check `PATH` and `PKG_CONFIG_PATH` in the current shell. For X11, run `python3.12 -B scripts/doctor.py x11`. The window test starts its own Xvfb. |
| Pinned LLVM tools fail with `libxml2.so.2` or `libicuuc.so.74` missing | Run `ldd` on the failing tool and supply the missing sonames from compatible local packages (Ubuntu 24.04 provides them). Keep the pinned LLVM archive unchanged. Some builders sanitize `LD_LIBRARY_PATH`, so a local `ld.lld` wrapper may be needed. |
| Kernel build stops with `unexpected 7.3.9 kernel configuration` on a newer Linux host | The Kconfig probe runs `openssl list -key-managers` with the `openssl` executable that Kbuild finds in the tool output's `llvm/bin` directory (`LLVM_BIN` in a manual build), then in `/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin`; it does not use the interactive shell `PATH`. OpenSSL 3.5 or newer reports ML-DSA and adds `CONFIG_OPENSSL_SUPPORTS_ML_DSA`, which is absent from the pinned configuration, while LibreSSL or older OpenSSL does not. Supply a pre-3.5 `openssl` executable there if needed. OpenSSL development headers and libraries used to build host tools are separate. Keep the configuration lock unchanged. |
| Mesa rejects `%code requires` | Run `bison --version` in the build shell. On macOS the system Bison 2.3 fails this check. Activate the [build environment](build-from-scratch.md#build-with-one-entry-point) with Bison 3.8.2 and rerun the desktop preflight. |
| Xorg needs `pciaccess.h` or `pixman.h` | Use `prepare offline`. It checks the local headers or extracts them from the locked libpciaccess and Pixman archives. Keep the Mesa inputs in the same profile. |
| A source check sees an older edit | In a checkout the checker reads the index. Review `git diff` and `git diff --cached` before staging the intended files. In a source archive, check a fresh export without generated files. |
| `shell examples differ` | Compare the commands in English and Chinese, including option order. Full-line shell comments may be translated. |

## What if a package disappeared or a hash differs?

Run `python3.12 -B scripts/fajita.py prepare offline` to list the [selected Linux packages](guest-inputs.md#prepare-inputs-by-profile), SHA-256 values and upstream URLs. Omit `--fetch` to stay offline. A local mirror takes precedence over the digest cache. A wrong file stops the command even if the cache has a good copy.

The `sdm845-mainline` GitLab tag is mutable. If the kernel archive digest no longer matches, rebuild `linux-sdm845-7.3.7-r0.tar.gz` from commit `3910829c2102a2067abc65767164961aeed2d016` with the [Linux 7.3.9 guide](../ports/fajita/linux739.md#reproduce-offline). Keep the original lock.

Check the [local search order](guest-inputs.md#check-local-inputs) and look up the exact filename on the original mirror even if the directory lists a newer revision. Preserve the lock and fail the build if a match is unavailable. Report only the public package name and expected revision. Never attach private media or a binary cache.

## Which kernel should I use?

- For the first offline build select `--offline`, verify `bundle-offline` and export `--bluetooth --overlay` with the matching kernel. If `LLVM_BIN` fails, compare `clang --version` with `CONFIG_CC_VERSION_TEXT` in `fajita.config`. Use upstream LLVM and LLD 22.1.8 from the same release.
- Daily RAM uses `--wcn-739 --wcn-settings --rmnet --bluetooth --overlay`. New resident builds omit `--overlay`. Both use the `bundle-daily` kernel inventory. The separate `--wcn-739` diagnostic kernel uses `bundle-diagnostic`. Keep the three outputs separate. See [wireless restrictions](../ports/fajita/hardware.md).
- If Kbuild rejects the path, use a new absolute output path containing only ASCII letters, digits, underscores, dots, slashes and hyphens. Retain prior directories.

## Do I need a different daily image without a SIM?

Use the [same daily image](../ports/fajita/hardware.md#daily-ram-wi-fi). ICD2 can start while the modem is still searching. An empty slot, locked SIM or unsupported network does not require a separate build. Only software tests cover these cases so far. If you want the radios off, use the [offline trial](start.md). Missing RMNET, Bluetooth or OverlayFS modules stop the daily RAM build. Check the [kernel exports](guest-inputs.md#check-local-inputs) beside `bundle/`.

## Does a verified build mean the phone works?

`INIT_DONE` records completion of the original startup jobs. The [30 December test](../STATUS.md#daily-ram-boot-on-30-december) reached that event with a SIM but recorded only three compositor swaps while idle. Interactive verification requires at least ten swaps. Only `RAM_VERIFIED` confirms the full paired session check.

A verified image covers local content and structure. For tested configurations see [Status](../STATUS.md). When a paired device returns unexpected state, stop and preserve the records locally. Do not retry or change slots. Review the [device precautions](../ports/fajita/README.md#physical-device-precautions) and [private reporting process](../SECURITY.md).
