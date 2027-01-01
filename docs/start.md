# Run Harmattan for the first time

[简体中文](start.zh-CN.md) · [Copy a prompt for your agent](../README.md#quick-start-with-an-agent) · [Manual build](build-from-scratch.md) · [Phone precautions](../ports/fajita/README.md#physical-device-precautions)

## Get the phone and computer ready

- **To run on a phone**, use an Apple Silicon Mac, Apple Clang 21 command line tools, a USB data cable and an unlocked OnePlus 6T (fajita) test phone you can recover. Back up your data, charge the phone and check the model. Even a temporary boot can affect boot metadata. Connect only this phone. Never have an agent unlock, flash or switch slots for a trial.
- **For a build only**, Linux arm64 also works. Linux x86_64 has a pinned LLVM archive; its [kernel-only build and host suite](../STATUS.md#linux-x86_64-host-verification) are verified, while the full desktop has not been compared. The USB receiver requires macOS. Allow about 20 GiB for a first build, plus the original media, Python packages and Rust. See [space planning](build-from-scratch.md#plan-space-and-memory).
- Run at the repository root. To install missing system packages, use [Homebrew](https://brew.sh/) on macOS or apt on Ubuntu 24.04. Handle any system authorization locally. Existing environments can use Python 3.12 or newer.
- Use [originals](guest-inputs.md) you have permission to use. Place both files under their original names in `downloads/guest-media/` or set `GUEST_INPUTS`. To explicitly authorize downloading them, append `--fetch-media` to a build or run command. The script downloads only missing files, checks their size and SHA-256 against [the media lock](guest-media.json) and saves them locally. It never executes the SDK installer.

## Choose one command

| Goal | Command |
| --- | --- |
| List resources, missing packages and filenames without network or phone access | `sh start` |
| Build and verify locally without contacting a phone | `sh start build --setup` |
| Build and temporarily boot the 6T once | `sh start run --setup` |

`--setup` allows installing missing host tools, preparing a private Python environment and Rust targets, and downloading missing [public build inputs](guest-inputs.md#prepare-inputs-by-profile) over HTTPS. It installs fastboot if needed. Omit `--setup` when the tools and cache are ready. The phone always uses the offline configuration. Downloads and compilation can take a long time. Keep the foreground command running and invoke it only once per session.

## Choose download sources

The default is upstream. On mainland China connections, `--china` prefers the [mirror list](mirrors.json). The launcher never infers a region from language or IP. You can also supply your own trusted HTTPS mirrors.

Replace the example URLs below and save the file locally as `downloads/mirrors.json`. Include just the entries to change.

```json
{
  "llvm": ["https://mirror.example.org/llvm/{file}"],
  "sdk": ["https://mirror.example.org/qt/{file}"]
}
```

```sh
export HARMATTAN_MIRRORS="$PWD/downloads/mirrors.json"
sh start sources
```

Check the list and use the same terminal for the build or run command. Use `firmware`, `sdk` or a source name from the [public input groups](../scripts/dependencies.py). Use `{file}` for a filename and `{path}` for a path relative to the upstream directory. An exact HTTPS file URL also works. Omit credentials, query strings and fragments. Keep the listing local as it includes custom URLs.

Each entry replaces its preset list. An empty array selects upstream only for that group. If a connection fails, the launcher tries the next URL in order and finally upstream. A digest mismatch stops the run. Mirrors cannot change versions, hashes or media permissions. Existing `PIP_INDEX_URL`, `RUSTUP_DIST_SERVER`, `RUSTUP_UPDATE_ROOT`, `HOMEBREW_API_DOMAIN` and `HOMEBREW_BOTTLE_DOMAIN` take priority.

## Mainland China and local files

In mainland China use `sh start run --setup --china --fetch-media`. Omit `--fetch-media` if you already have both originals. This leaves system package sources unchanged. Availability varies by network and over time.

| Downloads that can stall | What to do |
| --- | --- |
| [N9 PR1.3 firmware](https://archive.org/details/RM696) and [Qt SDK 1.1.2](https://archive.org/details/nokia-qt-sdk-1.1.2) on the Internet Archive, about 3.16 GB combined | Prepare these first. No mainland mirror is configured. Put authorized copies in `downloads/guest-media/`. |
| LLVM 22.1.8 (about 1.48 GB on Mac) | With `--china`, [Lanzhou University](https://mirror.lzu.edu.cn/hpc/llvm-project/llvmorg-22.1.8/) comes first for Mac ARM64, Linux ARM64 and Linux x64. GitHub remains available upstream. |
| [glslang 11.0.0](https://github.com/KhronosGroup/glslang/tree/11.0.0) on GitHub and the [SDM845 kernel baseline](https://gitlab.com/sdm845-mainline/linux/-/tree/3910829c2102a2067abc65767164961aeed2d016) on GitLab | Connections can drop. The `sdm845-7.3.7-r0` tag can move; the [Linux 7.3.9 guide](../ports/fajita/linux739.md#reproduce-offline) gives the pinned archive recipe. Place the archives in `downloads/public/` ahead of time. |
| musl from Buildroot, two decoder packages from the Debian archive, Mesa and two X.Org sources | These still come from upstream. If unavailable, put the files in `downloads/public/` too. |
| Google's [Android SDK Platform Tools](https://developer.android.com/tools/releases/platform-tools) for Macs missing fastboot | The Homebrew mirror does not cover this installer. Use an existing installation or point `FASTBOOT` to a trusted executable. |

- `sh start network --china --direct` ignores environment and system proxies while sampling preferred sources and preset package servers. It installs nothing and does not contact a phone. Omit `--direct` to respect proxy settings. This flag is for diagnostics only. The command sends only HEAD requests for originals and reads just the start of other responses. It samples one file each for Alpine and postmarketOS. Look for failures in `unavailable` on the final `NETWORK` line. Redirects, throttling and servers rejecting HEAD can affect results. A sample cannot guarantee a complete download. Omit `--china` to check the default sources.
- `sh start sources --china` lists each original and public archive offline with its SHA-256, destination and URLs. Save exact archives under the listed names without unpacking or changing versions. For example, save glslang as `downloads/public/glslang-11.0.0.tar.gz`. The launcher checks local files and the cache before fetching missing files. A digest mismatch stops the run.
- `--china` applies only to the current command. [Tsinghua](https://mirrors.tuna.tsinghua.edu.cn/help/alpine/) serves Alpine and GNU Make. [USTC](https://mirrors.ustc.edu.cn/) serves postmarketOS and incremental Linux patches. If a mirror connection fails, the public archive downloader tries upstream with the same digest. Host package managers handle their own checks using [Tsinghua PyPI](https://mirrors.tuna.tsinghua.edu.cn/help/pypi/), [USTC Rust](https://mirrors.ustc.edu.cn/help/rust-static.html) and [Homebrew](https://mirrors.ustc.edu.cn/help/homebrew-bottles.html) mirrors. apt keeps its system settings.

## Three minutes on the phone

1. Open the bootloader menu (fastboot) on the unlocked 6T. From power off, press and hold both volume keys and Power together. See the [LineageOS 6T button guide](https://lineageos.github.io/lineage_wiki/devices/fajita/variant1/#special-boot-modes). From resident Harmattan, quit the Mac companion and confirm “Enter fastboot” in the phone's power menu. Connect USB. If macOS asks about an accessory, check that it is your test phone.
2. On first pairing, enter the serial you independently verified on the phone into the Mac dialog. Keep it out of chat. Check the current slot and both A/B states before confirming. Cancel if you cannot verify the model or state. Subsequent runs check this local record and stop on a change.
3. Try swiping between Home views. Open Notes and swipe in from an edge to return. Stay connected and let the 180-second session finish. Powering off early can fail the duration check. When fastboot returns, wait for the computer to finish verification.

## Read the last line

| Result | Next step |
| --- | --- |
| `PLAN` | Planning only. Choose the requested build or run command. |
| `NEED_HOST` or `UNSUPPORTED` | Check the host and Python version. Linux supports image builds only here. |
| `NEED_MEDIA` | Supply the listed filenames or use `--fetch-media` with explicit authorization. |
| `BUSY` | Wait for the running command. Avoid a second invocation. |
| `STOP` | Check the last step, host environment, disk or [original inputs](faq.md). Keep failed records and original locks. |
| `IMAGE_VERIFIED` | Image, original files and shaders verified. No phone access. |
| `DEVICE_STOP` | Stop and inspect the phone and local records. Never retry automatically, pair again or change slots. |
| `RAM_VERIFIED` | Phone desktop report, hardware checks and paired return passed. Check screen visibility, touch and sound by hand. |

Without a final result, success is unconfirmed. Agents receiving a process ID should wait for the same process. If interrupted, inspect local records and the phone first and preserve any requests already issued.

## Repeat runs and private records

The default workspace is `extracted/quickstart/`. Each run creates a new `run-*/` with the image in `image/desktop/` and phone evidence in its `status/` subdirectory. Keep the first successful build for verification and reuse. Each run creates a fresh image with independently checked digests and a new device binding. Keep the shared `.harmattan-images/` store in the workspace with each run’s `image-set.json`. The default download cache is `extracted/fajita-cache/`. Keep workspaces, media, pairing data, logs and captures [private](../LEGAL.md).

The offline RAM desktop runs [retail Upstart](../ports/fajita/upstart.md) with first use already configured. The Bluetooth service needs the Linux 7.3.9 protocol modules. The controller, cellular modem and WLAN stay off. When reusing an older kernel bundle without a sibling `bluetooth/` directory, the first build regenerates the modules from locked sources and caches them in `bluetooth-739/` in the workspace. You can also point `HARMATTAN_BT_739` at an existing module export.

For custom storage, set absolute paths in `HARMATTAN_WORKSPACE` (a fresh private directory using ASCII letters, digits, dots, slashes, underscores and hyphens) and `HARMATTAN_INPUT_CACHE`. To reuse a [manual build](build-from-scratch.md#build-with-one-entry-point), point `HARMATTAN_TOOLS`, `HARMATTAN_LINUX_739` and `HARMATTAN_REUSE_FROM` at the tools directory, offline kernel bundle and first desktop directory respectively. Maintainers may point `HARMATTAN_PAIRING` at a trusted private profile for the same phone. Only the model, serial hash, panel ID and slot states carry over. The previous image and radio authorizations do not.
