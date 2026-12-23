# Host development

[简体中文](development.zh-CN.md) · [Source map](architecture.md) · [Contributing](../CONTRIBUTING.md) · [6T build](../ports/fajita/README.md#offline-build)

Run commands from the repository root. The [first two tests](../README.md#check-the-source-offline) need only Git and Python 3.12+. They run without the N9 inputs, a graphical session or a connected device.

## Full host suite

Use Python 3.14 with `compression.zstd` and SQLite serialization for full coverage. Python 3.12 and 3.13 can run the suite with the Zstandard case skipped. The reference host is macOS arm64. For a Linux host, report compiler and distribution versions with any portability issue.

| Dependency | Used by |
| --- | --- |
| Host C compiler (`cc`), Rust with edition 2024 and its host standard library | Native helpers, graphics models and C ABI tests. The reference Rust version is 1.100.1. Set `FAJITA_RUSTC` to an existing compiler if needed. |
| `clang`, `ld.lld`, `xz`, host liblzma | Build cache, parallel compression and the resident XZ decoder test. |
| `pkg-config`, GLib development files, libcurl ≥ 7.85 | Touch and companion tests, WLAN socket callbacks. |
| Git | Temporary index tests and checks of staged files. |

```sh
python3.14 -B -m unittest discover -s ports/fajita/tests -p 'test_*.py' -v
python3.14 -B scripts/check-public-tree.py
```

A fully provisioned host without private media should skip exactly these three cases. Check each reason and report any additional skip.

- [Game](../ports/fajita/tests/test_angrybirds.py) — `test_real_ext4_selection_install_and_verify`.
- [WLAN settings](../ports/fajita/tests/test_wcn_settings.py) — `test_real_ext4_selection` and `test_status_asset_matches_every_pixel`.

To run them privately, point `HARMATTAN_TEST_ROOTFS` to the verified [PR1.3 ext4](guest-inputs.md), set `HARMATTAN_DEBUGFS` to the trusted executable and put `llvm-readelf` on `PATH`. Repeat the suite. Keep these paths and inputs out of shared automation.

## Choose a focused check

```sh
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_drive.py' -v
python3.12 -B ports/fajita/check_gles.py --plan-739
```

Replace `test_drive.py` with the relevant [test module](architecture.md#find-the-right-change). The second command lists device checks without contacting a phone. [Extended graphics tests](../ports/fajita/gles.md#edit-and-check) additionally need the `aarch64-unknown-linux-musl` and `armv7-unknown-linux-gnueabihf` Rust targets. [X11 stress tests](../ports/fajita/README.md#validation) have separate dependencies.

## Build locally

1. Read the [input inventory](guest-inputs.md) and [sharing policy](../LEGAL.md). Use `python3.12 -B ports/fajita/collect_packages.py` and repeat with `--hardware` to list locked APK inputs without fetching them.
2. Follow [kernel reproduction](../ports/fajita/linux739.md#reproduce-offline) for the three external sources, 38 in-tree board files and host toolchain. The tested kernel recipe targets macOS arm64. It does not need the N9 filesystem.
3. For a desktop image, follow the [6T offline build](../ports/fajita/README.md#offline-build), including the [hardware cache](../ports/fajita/hardware.md#build-and-verify) and [Mesa prefix](../ports/fajita/mcompositor.md#prepare-the-private-driver). Use fresh output directories and verify the image against the original filesystem. Stop before the device steps unless you have an authorized paired handset.
4. Keep `downloads/`, `extracted/`, `local/` and `artifacts/` private. A successful host build does not complete the [device acceptance plan](../ports/fajita/README.md#validation-levels-and-evidence-reuse).
