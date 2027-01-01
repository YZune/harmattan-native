# Original media for the phone port

[简体中文](guest-inputs.zh-CN.md) · [OnePlus 6T guide](../ports/fajita/README.md) · [Media checksums](guest-media.json)

Use your own authorized copies. The names below identify exact versions. Place them under `downloads/guest-media/` for the examples in the port guide.

With explicit authorization, the [quick start](start.md) can fetch missing originals using `--fetch-media`. Run `sh start sources` to see the selected HTTPS sources, including any [configured mirrors](start.md#choose-download-sources). Neither `--setup` alone nor the preparer's `--fetch` below downloads original media. Every source must match the same size and SHA-256. A failed check stops the run and leaves existing files untouched.

| Input | Bytes | Use |
| --- | ---: | --- |
| `DFL61_HARMATTAN_40.2012.21-3_PR_LEGACY_001-OEM1-958_ARM.bin` | 1248135798 | N9 PR1.3 retail filesystem |
| `Qt_SDK_Win_offline_v1_1_2_en.exe` | 1907658896 | Build headers for the ContextKit helpers |

[The filesystem extractor](../ports/fajita/rootfs.py) verifies the entire firmware, checks the fixed payload, decompresses it with a local LZO library and compares the restored 4 GiB filesystem with both input locks. [The SDK reader](../ports/fajita/sdk_headers.py) treats the installer as an archive, checks the component and sysroot, and extracts selected headers. It never runs the installer. Always extract into fresh output directories.

To verify a previously extracted SDK tree without writing another copy, run `python3.12 -B ports/fajita/sdk_headers.py --check "$D/headers"`. The `context_sdk.header_tree` lock covers the sorted, compact JSON map of relative paths to directory, file digest or symbolic link records. The selected individual header pins remain mandatory.

The [port lock](../ports/fajita/inputs.json) also identifies the Alpine and postmarketOS packages, the three external Linux 7.3.9 source inputs, the panel driver and the repository board sources. The accepted 7.3.9 configuration and 38 board source files are under `ports/fajita/kernel739/`. Keep the upstream copyright and license notices. Detailed source provenance is in the [Linux 7.3.9 guide](../ports/fajita/linux739.md#reproduce-offline). Run `python3.12 -B ports/fajita/collect_packages.py` to list the current APK filenames and SHA-256 values offline. It no longer lists the legacy kernel APK. The [desktop build](../ports/fajita/retail-ui.md#building-and-checking) separately checks the PR1.3 startup player and theme, two Debian armel decoder packages and the selected binaries inside them. If a digest differs, check the input version. Keep the locks unchanged. A matching digest does not confer redistribution rights.

## Check local inputs

The [inventory](../scripts/inputs.py) reads the same locks as the builders. Run the first command to list SHA-256 values and names, then check the directory for each group you need. The group prefix in the list is a label. Point `--check` directly at the directory holding that group's files. Checks report all missing, unreadable and mismatched files without printing parent paths, downloading or changing anything.

```sh
python3.12 -B scripts/inputs.py
python3.12 -B scripts/inputs.py board --check ports/fajita/kernel739
python3.12 -B scripts/inputs.py kernel --check "$LINUX_INPUTS"
python3.12 -B scripts/inputs.py base --check "$APK_SOURCE"
python3.12 -B scripts/inputs.py hardware --check "$HW_SOURCE"
```

| Group | Directory contents |
| --- | --- |
| `guest` | Original N9 and SDK files from the [media lock](guest-media.json). |
| `kernel`, `board` | Three kernel sources and 38 board files in [inputs.json](../ports/fajita/inputs.json), the configuration in [llvm739.py](../ports/fajita/llvm739.py), plus the [musl archive](../tools/host/cross.py) on macOS. |
| `base`, `hardware` | The two APK sets. The [collector](../ports/fajita/collect_packages.py) and checker both take the first match in mirror, flat filename, then cache order. An incorrect first match fails the check. |
| `terminal` | Original Nokia N9 developer-mode [`meego-terminal_0.2.2+0m6_armel.deb`](https://n9.mpw.sh/n9mirror/tools/meego-terminal_0.2.2+0m6_armel.deb) in `hw-cache/`. |
| `decoder` | Both original Debian armel archives in the [hardware cache](../ports/fajita/retail-ui.md#building-and-checking). |
| `mesa`, `xorg` | The [Mesa archive and development APKs](../ports/fajita/freedreno.py) and [Xorg sources and headers](../ports/fajita/build_dummy.py), each in its own flat directory. |
| `bundle-offline`, `bundle-daily`, `bundle-diagnostic` | Check the selected kernel's `bundle/` directory. Daily RAM and resident WLAN share `bundle-daily`. The [diagnostic bundle](../ports/fajita/wcn739.py) uses `--wcn-739` alone and has its own digest. |

For the [daily RAM kernel](../ports/fajita/linux739.md#separate-739-radio-bundle), add `--wcn-739 --wcn-settings --rmnet --bluetooth --overlay`. Keep `rmnet.ko`, `bluetooth/` and `overlay.ko` beside `bundle/` for daily RAM. The bundle inventory covers the files inside `bundle/` only. The desktop builder checks the separate module exports. New resident builds omit `--overlay`. The offline desktop and core replays need `--bluetooth --overlay` with the offline kernel. The [retail layer](../ports/fajita/pr13-layer.md) comes from the locked ext4. [verify.py](../ports/fajita/verify.py) checks the finished image.

## Prepare inputs by profile

The `.apk` files here are Linux packages from Alpine and postmarketOS. The builder reads selected libraries, headers, firmware and utilities directly from verified archives. It never invokes a package manager or executes install scripts. The N9 applications come from the local PR1.3 filesystem. Kernel builds and public source tests need no APKs.

| Profile | Base | Hardware | Intended use |
| --- | ---: | ---: | --- |
| `kernel` | 0 | 0 | SDM845 sources and the host ELF header on macOS |
| `offline` | 43 | 52 | Offline desktop and ordinary RAM replays |
| `wlancond` | 43 | 53 | Offline replay with the regulatory database |
| `daily` | 43 | 65 | One RAM desktop with Wi-Fi, Bluetooth and cellular data |
| `resident` | 43 | 57 | Resident Wi-Fi image including XZ support |

All desktop profiles also prepare Mesa, Xorg, the two Debian decoder archives and Nokia Terminal. These counts cover only the base and hardware directories. A digest shared by multiple roles occupies one cache entry. The full `inputs.py` inventory and `collect_packages.py` still support existing mirrors with all 44 base and 73 hardware packages.

```sh
umask 077
mkdir -p extracted
D="$(mktemp -d "$PWD/extracted/inputs.XXXXXXXX")"
python3.12 -B scripts/dependencies.py offline
python3.12 -B scripts/dependencies.py offline --cache "$D/cache" --out "$D/inputs"
python3.12 -B scripts/dependencies.py offline --check "$D/inputs"
```

Set the local directories in the [build guide](build-from-scratch.md) or add `--fetch` to the command with `--out`. That flag allows HTTPS downloads of missing public archives only, including the selected device firmware packages. It never requests N9 media, SDK installers, pairing data or identifiers. Review the [sharing rules](../LEGAL.md). Reuse the private `--cache` path and choose a fresh `--out` path for each run. The helper checks local files first, then cached bytes, then downloads. A checksum mismatch stops the run. If an upstream version is unavailable, supply the exact archive locally. Keep all pins unchanged.

The resulting directory contains `kernel/` and, for desktop profiles, `packages/`, `hw-cache/`, `mesa/` and `xorg/`. Preparing a profile never starts a device session.
