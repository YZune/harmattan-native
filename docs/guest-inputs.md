# Original media for the phone port

[简体中文](guest-inputs.zh-CN.md) · [OnePlus 6T guide](../ports/fajita/README.md) · [Media checksums](guest-media.json)

Use your own authorized copies. The names below identify exact versions. Place them under `downloads/guest-media/` for the examples in the port guide.

| Input | Bytes | Use |
| --- | ---: | --- |
| `DFL61_HARMATTAN_40.2012.21-3_PR_LEGACY_001-OEM1-958_ARM.bin` | 1248135798 | N9 PR1.3 retail filesystem |
| `Qt_SDK_Win_offline_v1_1_2_en.exe` | 1907658896 | Build headers for the ContextKit helpers |

[The filesystem extractor](../ports/fajita/rootfs.py) verifies the entire firmware, checks the fixed payload, decompresses it with a local LZO library and compares the restored 4 GiB filesystem with both input locks. [The SDK reader](../ports/fajita/sdk_headers.py) treats the installer as an archive, checks the component and sysroot, and extracts selected headers. It never runs the installer. Both tools require fresh output directories.

The [port lock](../ports/fajita/inputs.json) also identifies the Alpine and postmarketOS packages, the three external Linux 7.3.9 source inputs, the panel driver and the repository board sources. The accepted 7.3.9 configuration and 38 board source files are under `ports/fajita/kernel739/`. All port input locks are in `ports/fajita/inputs.json`. Keep the upstream copyright and license notices. Detailed source provenance is in the [Linux 7.3.9 guide](../ports/fajita/linux739.md#reproduce-offline). Run `python3 -B ports/fajita/collect_packages.py` to list the current APK filenames and SHA-256 values offline. It no longer lists the legacy kernel APK. The [desktop build](../ports/fajita/retail-ui.md#building-and-checking) separately checks the PR1.3 startup player and theme, two Debian armel decoder packages and the selected binaries inside them. If a digest differs, check the input version. Keep the locks unchanged. A matching digest does not confer redistribution rights.
