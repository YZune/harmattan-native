# Build the offline 6T desktop from scratch

[简体中文](build-from-scratch.zh-CN.md) · [Host tests](development.md) · [Input inventory](guest-inputs.md#check-local-inputs) · [Troubleshooting](faq.md)

For automatic setup, use [the quick start](start.md). Its `sh start build --setup` command runs the offline build and verification below without accessing USB.

This recipe ends with an independently checked, 180-second RAM image for the OnePlus 6T. Keep the phone disconnected. For tests without firmware, follow the [quick start](../README.md#check-the-source-offline). To build just the kernel, stop after step 2.

## Plan space and memory

For a first contribution, the [source checks](../README.md#check-the-source-offline) need no toolchain, VM, media or images. Before a local build run the read-only plan against the intended workspace and cache. Both paths may be on external storage.

```sh
python3.12 -B scripts/fajita.py plan --out extracted --cache extracted/fajita-cache
df -h .
du -sh extracted artifacts local downloads 2>/dev/null || true
```

The [build command](../scripts/fajita.py) checks additional free space at each step. These are estimates for one build. Leave another 8 GiB free on each volume. Space already used by the originals, Rust, Python packages and previous builds is separate.

| Step | Additional workspace | Extra for an empty cache |
| --- | ---: | ---: |
| `tools` | 4 GiB on macOS, 5 GiB on Linux | 2 GiB |
| `prepare` | 1 GiB | 1 GiB |
| `kernel` | 4 GiB | — |
| `desktop` | 7 GiB | — |
| [Repeat with `--reuse-from`](#repeat-a-desktop-build) | 2 GiB | — |

The first PR1.3 trim reserves up to 9.25 GiB of additional temporary space. Reusing a verified layer skips the trim.

In a previous build on one arm64 Mac, the tool directory with shaders took about 1.1 GiB after setup. The verified kernel directory took 19 MiB, the first desktop 2.06 GiB and the repeat 179 MiB. Both desktops used `--jobs 1`. The first build decodes the firmware directly into a sparse ext4 file. Actual space use depends on filesystem support for holes. These measurements cover retained files only.

The 6T builders reserve estimated output and cache space together on each filesystem before writing. Concurrent commands in this checkout share the reservation ledger. A supervisor covers its child builds within the estimate and concurrent children share that allowance. The host releases reservations on exit and ignores abandoned locks after a crash. Unrelated processes can still consume space. The plan also reports the [retained artifact limit](development.md#record-retained-builds). Run one build at a time when space is tight. The tools select up to eight compiler jobs based on CPU and estimated available memory, accounting for Linux cgroup v2 limits. Use `--jobs 1` on the three compilation commands to reduce peak memory. This limits concurrent compilers. Memory used by each process varies.

## Build with one entry point

Use [fajita.py](../scripts/fajita.py) from a fresh checkout or source archive. The commands below build an offline desktop on macOS arm64 or Linux arm64. A Linux x86_64 LLVM archive is also pinned; the kernel-only path is [verified](../STATUS.md#linux-x86_64-host-verification) on Ubuntu 26.10, while the full desktop has not been compared. The paired USB receiver still requires macOS. The helper verifies the complete LLVM archive and unpacks just the build tools and supporting files. Keep all outputs private.

For a kernel alone, use `kernel` in all `prepare` commands, omit `--shaders` from `tools` and stop after the `kernel` command. The kernel path needs Git, Python 3.12+, a host C/C++ toolchain, Make, Flex, Bison, OpenSSL development files, pkg-config, tar, bc and xz. It skips the virtual environment, Rust, Mesa and guest media. The local bootstrap builds GNU Make 4.4.1 with your system Make. Kbuild looks for host tools, including the `openssl` executable used by the configuration probe, in the `llvm/bin` directory inside the tools output and then in `/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin`; install `cc`, `c++`, Flex, Bison and `openssl` in a standard path or link them into that directory. OpenSSL 3.5 or newer reports ML-DSA there and adds `CONFIG_OPENSSL_SUPPORTS_ML_DSA` (see the [FAQ](faq.md)); the OpenSSL development headers and libraries used to build host tools are separate.

For the full desktop, prepare the [Rust targets](#4-prepare-compilers-and-extract-the-original-files), debugfs, liblzo2, libdeflate, zstd, cpio, ar and bsdtar with 7-Zip support. On macOS use the Apple command line tools and OpenSSL 3. On Ubuntu 24.04 the corresponding packages include `build-essential`, `python3-venv`, `libssl-dev`, `flex`, `bison`, `bc`, `pkg-config`, `zstd`, `cpio`, `xz-utils`, `e2fsprogs`, `liblzo2-2`, `libdeflate0` and `libarchive-tools`. Use one Python environment for the complete build. The pip command uses your package index. For an offline machine, supply the wheels with `--no-index --find-links DIR`.

```sh
umask 077
mkdir -p extracted
D="$(mktemp -d "$PWD/extracted/fajita.XXXXXXXX")"
CACHE="$PWD/extracted/fajita-cache"
python3.12 -m venv "$D/venv"
. "$D/venv/bin/activate"
python3.12 -m pip install cmake==3.31.10 meson==1.12.1 ninja==1.13.2 \
  Mako==1.4.3 MarkupSafe==3.0.4 ply==3.11 PyYAML==6.0.4 packaging==26.4
if [ "$(uname -s)" = Darwin ]; then
  python3.12 -m pip install bison-bin==3.8.2.3 flex-bin==2.6.4.2
fi
python3.12 -B scripts/fajita.py doctor quick
python3.12 -B scripts/fajita.py tools --shaders
python3.12 -B scripts/fajita.py prepare offline
```

The last two commands print filenames, checksums and public URLs. For a local build, export `TOOLCHAIN_INPUTS` pointing to the three tool archives and the [local input directories](#3-locate-the-desktop-inputs), or reuse a populated private cache. On a connected host, add `--fetch` to the two lines with `--cache` to download missing public inputs. Review [what gets downloaded](guest-inputs.md#prepare-inputs-by-profile) first. No system packages are installed by the helper.

```sh
python3.12 -B scripts/fajita.py tools --shaders --cache "$CACHE" --out "$D/tools"
python3.12 -B scripts/fajita.py prepare offline --cache "$CACHE" --out "$D/inputs"
python3.12 -B scripts/fajita.py prepare offline --check "$D/inputs"
python3.12 -B scripts/fajita.py doctor kernel --tools "$D/tools" --inputs "$D/inputs"
python3.12 -B scripts/fajita.py kernel --tools "$D/tools" --inputs "$D/inputs" --out "$D/kernel"
```

Set `GUEST_INPUTS` to your [two original files](guest-inputs.md), `LZO_LIBRARY` to the local liblzo2 file, and `PANEL_USB_ID` to your [private identifier](../ports/fajita/README.md#offline-build). Export `HARMATTAN_DEBUGFS` and `HARMATTAN_LIBDEFLATE` if needed. For example, a Homebrew installation can use `$(brew --prefix e2fsprogs)/sbin/debugfs` and `$(brew --prefix lzo)/lib/liblzo2.dylib`. On Ubuntu the loader lists the library with `ldconfig -p | grep liblzo2`.

```sh
export GUEST_INPUTS LZO_LIBRARY PANEL_USB_ID
python3.12 -B scripts/fajita.py doctor desktop --tools "$D/tools" --inputs "$D/inputs"
python3.12 -B scripts/fajita.py desktop --tools "$D/tools" --inputs "$D/inputs" \
  --media "$GUEST_INPUTS" --kernel "$D/kernel/build/bundle" --out "$D/image"
python3.12 -B scripts/fajita.py verify "$D/image" --tools "$D/tools"
```

The desktop command checks the bundle and original media, builds Mesa, packs the image in `$D/image/desktop` and runs verification. The last line repeats that check independently. To reuse a verified Mesa build, add `--mesa "$D/image/mesa"` and use a fresh output directory. Tool, kernel and desktop builds accept `--jobs` from 1 to 16. Each build keeps private logs in its output directory. Keep failed runs and start the next one in a fresh directory. There is no boot or installation step.

## Repeat a desktop build

Keep the first complete desktop. Each repeat gets a fresh image and logs while reusing its verified root filesystem, Mesa installation and SDK headers. The original media check still runs. Before compiling, the helper checks every header path, file digest, directory and the C++ alias. A missing `headers/` directory triggers fresh extraction. A changed tree stops the build and leaves the earlier directory intact. Pass the first directory to `verify` too. Use `--mesa` alone to re-extract both the filesystem and headers.

```sh
python3.12 -B scripts/fajita.py desktop --tools "$D/tools" --inputs "$D/inputs" \
  --media "$GUEST_INPUTS" --kernel "$D/kernel/build/bundle" \
  --reuse-from "$D/image" --jobs 1 --out "$D/next"
python3.12 -B scripts/fajita.py verify "$D/next" --tools "$D/tools" --reuse-from "$D/image"
```

The CLI stages downloads and compilation in [managed temporary directories](development.md#clean-up-after-debugging) on the destination volume. Even on failure it keeps the available build logs, kernel configuration, bundle, installed tools, Mesa libraries, desktop and verified base files in the new output. It discards temporary copies, source and object trees. Only use outputs that passed verification. Original inputs, shared caches and reused directories stay in place.

Use `--keep-work` only to inspect a compiler work tree. This deliberately retains the tree in the output, including on failure. For one-off inspection, run the build and inspection inside a single `scratch.py run` command with its output under `$HARMATTAN_SCRATCH`. Save any evidence outside first. The direct kernel and Mesa commands below also clean up by default. To inspect their source or object trees, pass `--keep-work` to the corresponding builder. Direct kernel outputs include `bundle/`, `kernel.config` and `build.log`. Mesa keeps `install/`, `compiler-rt/`, its cross file and logs.

Each replay needs a fresh directory. For a full 6T regression, also budget for 22 images and captures, Power and any extra cases. The direct image builder checks each output separately, allowing 0.5 GiB plus the configured cache budget (1 GiB by default). Use the [batch storage plan](../ports/fajita/gles.md#manage-replay-storage) before starting a group. On a small disk set `HARMATTAN_CACHE_MIB=128` in the environment for both steps. Uncached `--parallel-xz` keeps at least two threads for a consistent block format. Check the [retention rules](../ports/fajita/README.md#validation-levels-and-evidence-reuse) before cleanup. Never delete a private workspace wholesale. It can contain the only copy of a backup, a pairing profile or a failure report.

### Measure host disk I/O

Set `HARMATTAN_IO_STATS=1` for a build or verification command to print one `Host I/O` JSON record per measured stage to standard error. The desktop helper captures these in `headers.log`, `desktop.log` and `verify.log`. Image builds report assembly and storage. Offline comparisons report reference checks, assembly and comparison. No counters run by default.

Compare the same inputs, cache budget and worker count. Read and write deltas are in bytes. The process peak is a lifetime high-water mark. macOS uses `proc_pid_rusage` for the calling process. Linux uses `/proc/self/io`, which can include children the process has waited for, and peak resident memory. Missing counters are marked unavailable. Filesystem caches and other processes affect the results. These figures cannot establish total SSD writes or remaining drive life. Keep full comparison, shader and recovery checks enabled.

The sections below give the equivalent manual build in a separate workspace.

## 1. Prepare a private workspace

Use macOS arm64 or Linux arm64, Git and Python 3.12. Allow roughly 20 GiB of free space for temporary files and outputs, in addition to the original downloads and toolchains. The restored ext4 alone has a logical size of 4 GiB. Run each block from the repository root in the same shell. Stop at the first error and preserve that directory. Use fresh output paths for retries. Kbuild accepts only letters and digits from ASCII, underscores, dots, slashes and hyphens in the absolute output path.

Set the variables below to absolute local paths. Keep the paths, original media, pairing information and [build outputs](../LEGAL.md) private.

| Variable | Source and expected contents |
| --- | --- |
| `LINUX_INPUTS` | [SDM845 7.3.7 archive and two incremental patches](../ports/fajita/linux739.md#reproduce-offline). Keep the original filenames. |
| `GNUMAKE` | Executable built from [GNU Make 4.4.1](https://ftp.gnu.org/gnu/make/make-4.4.1.tar.gz). |
| `LLVM` | Extract the [upstream LLVM 22.1.8 release](https://github.com/llvm/llvm-project/releases/tag/llvmorg-22.1.8) for your host. Point this at the directory containing `bin/clang` and `bin/ld.lld`. |
| macOS only | Put [musl-1.2.5.tar.gz](https://musl.libc.org/releases/musl-1.2.5.tar.gz) in `LINUX_INPUTS`. Kbuild's host tools use only its verified `elf.h`. |

The GitLab tag for the SDM845 source is mutable. If the archive digest no longer matches, rebuild it from the pinned commit as described in the [Linux 7.3.9 guide](../ports/fajita/linux739.md#reproduce-offline). On Linux x86_64, the pinned LLVM release also expects `libxml2.so.2` and ICU 74, which Ubuntu 24.04 provides. The kernel configuration probe uses the `openssl` executable from Kbuild's reduced `PATH`; OpenSSL 3.5 or newer there adds an ML-DSA option, while the host compiler's OpenSSL development files are separate. See the [troubleshooting guide](faq.md) for newer distributions.

Install Flex and Bison. On macOS use Apple Clang 21 and OpenSSL 3. Set `OPENSSL_PREFIX` if needed. On Linux use the host C and C++ compilers, system ELF headers and the OpenSSL development package.

```sh
umask 077
export LINUX_INPUTS GNUMAKE LLVM
export LLVM_BIN="$LLVM/bin"
export OPENSSL_PREFIX="${OPENSSL_PREFIX:-/opt/homebrew/opt/openssl@3}"
P=ports/fajita
mkdir -p extracted
D="$(mktemp -d "$PWD/extracted/fajita.XXXXXXXX")"
python3.12 -B scripts/doctor.py kernel
python3.12 -B scripts/inputs.py board --check "$P/kernel739"
python3.12 -B scripts/inputs.py kernel --check "$LINUX_INPUTS"
```

## 2. Build the offline Linux 7.3.9 bundle

Expect 39 board and configuration files and three kernel source inputs, plus the musl archive on macOS. The build verifies the configuration, kernel, both device trees, archive and 54 modules. The resulting `bundle` contains `kernel.tar` and five external modules. This step is independent of the N9 media.

```sh
python3.12 -B "$P/build_linux739.py" --inputs "$LINUX_INPUTS" \
  --make "$GNUMAKE" --llvm "$LLVM_BIN" \
  --openssl "$OPENSSL_PREFIX" --out "$D/k739"
python3.12 -B scripts/inputs.py bundle-offline --check "$D/k739/bundle"
```

## 3. Locate the desktop inputs

List the required public inputs, URLs and SHA-256 values with `python3.12 -B scripts/dependencies.py offline`. Reuse the directories below if available. With only your own media, [prepare the selected profile](guest-inputs.md#prepare-inputs-by-profile) by explicitly fetching missing public files.

| Directory | What to put there |
| --- | --- |
| `GUEST_INPUTS` | [N9 firmware and Qt SDK installer](guest-inputs.md) that you are entitled to use. |
| `APK_SOURCE`, `HW_SOURCE` | 43 base and 52 hardware packages from [Alpine](https://dl-cdn.alpinelinux.org/alpine/) and [postmarketOS](https://mirror.postmarketos.org/postmarketos/v25.12/aarch64/). Use a local mirror, flat files or a verified cache. |
| `TERMINAL_INPUTS` | The original [Nokia Terminal](../ports/fajita/services.md#nokia-terminal) package `meego-terminal_0.2.2+0m6_armel.deb`. |
| `DECODER_INPUTS` | The two original [Debian armel packages](../ports/fajita/retail-ui.md#building-and-checking). |
| `MESA_INPUTS` | [Mesa 25.2.7](https://archive.mesa3d.org/mesa-25.2.7.tar.xz) plus the 15 `mesa` APKs including `compiler-rt-21.1.2-r0.apk` from the [Alpine v3.23 main AArch64 index](https://dl-cdn.alpinelinux.org/alpine/v3.23/main/aarch64/). |
| `DUMMY_INPUTS` | [Xorg 1.9.5](https://xorg.freedesktop.org/archive/individual/xserver/xorg-server-1.9.5.tar.bz2), [dummy 0.3.4](https://xorg.freedesktop.org/archive/individual/driver/xf86-video-dummy-0.3.4.tar.bz2) and the three headers below. |

Reuse the three headers when available. Otherwise the helper extracts and verifies them individually from Mesa’s `libpciaccess-dev-0.18.1-r1.apk` and `pixman-dev-0.46.4-r0.apk` in `DUMMY_INPUTS`. The default is offline. To allow downloads, add `--fetch` only to the preparation command below.

```sh
python3.12 -B scripts/inputs.py guest --check "$GUEST_INPUTS"
export APK_SOURCE HW_SOURCE DECODER_INPUTS TERMINAL_INPUTS MESA_INPUTS DUMMY_INPUTS
python3.12 -B scripts/dependencies.py offline --cache "$D/cache" --out "$D/inputs"
python3.12 -B scripts/dependencies.py offline --check "$D/inputs"
export MESA_INPUTS="$D/inputs/mesa" DUMMY_INPUTS="$D/inputs/xorg"
```

## 4. Prepare compilers and extract the original files

Install [Rust](https://rust-lang.github.io/rustup/cross-compilation.html) with edition 2024 support. The tested version is 1.100.1 with `aarch64-unknown-linux-musl` and `armv7-unknown-linux-gnueabihf` standard libraries. With rustup, add them with `rustup target add aarch64-unknown-linux-musl armv7-unknown-linux-gnueabihf` before going offline.

Prepare the [Mesa build environment](../ports/fajita/mcompositor.md#prepare-the-private-driver) in a Python 3.12 virtual environment and activate it. Install `pkg-config`, `zstd`, `cpio`, `ar`, `bsdtar` with 7-Zip support and `glslangValidator`. Use the same upstream Clang for the ARM helpers. Set `LZO_LIBRARY` to a trusted liblzo2 library. If needed, use `export` to set `HARMATTAN_DEBUGFS`, `HARMATTAN_LIBDEFLATE` and `GLSLANG_VALIDATOR` to the local debugfs executable, libdeflate library and shader compiler.

```sh
export MESA_INPUTS
export HARMATTAN_ARMEL_CLANG="$LLVM/bin/clang"
export PATH="$LLVM_BIN:$PATH"
export LZO_LIBRARY
python3.12 -B scripts/doctor.py desktop
python3.12 -B "$P/rootfs.py" --lzo-library "$LZO_LIBRARY" --out "$D/retail" \
  --firmware "$GUEST_INPUTS/DFL61_HARMATTAN_40.2012.21-3_PR_LEGACY_001-OEM1-958_ARM.bin"
python3.12 -B "$P/sdk_headers.py" --out "$D/headers" \
  --sdk-exe "$GUEST_INPUTS/Qt_SDK_Win_offline_v1_1_2_en.exe"
```

Expect a verified `retail/retail-rootfs.ext4` and a `headers/usr` tree. The SDK reader extracts headers without executing the installer.

## 5. Compile Mesa and package the desktop

Set `PANEL_USB_ID` privately, following the [6T instructions](../ports/fajita/README.md#offline-build). Keep it consistent with your own paired setup. Do not include its value in an issue. The explicit `--offline` option excludes the modem and WLAN.

```sh
python3.12 -B "$P/freedreno.py" --inputs "$MESA_INPUTS" --llvm "$LLVM" --out "$D/mesa"
export FAJITA_BUILTINS="$D/mesa/compiler-rt/libclang_rt.builtins-aarch64.a"
python3.12 -B "$P/build.py" --offline --linux-739 "$D/k739/bundle" \
  --rootfs "$D/retail/retail-rootfs.ext4" --packages "$D/inputs/packages" \
  --hardware "$D/inputs/hw-cache" --power-context "$D/headers" --touch-context "$D/headers" \
  --xorg-inputs "$DUMMY_INPUTS" --mcompositor "$D/mesa/install/usr" \
  --keyboard --system-ui --chinese --panel-usb "$PANEL_USB_ID" \
  --session-seconds 180 --out "$D/interactive"
```

## 6. Verify and stop

Look for `boot.img`, `hardware.gz` and `manifest.json` in `$D/interactive`. Check the image against the verified original filesystem and rebuild both shaders for comparison.

```sh
python3.12 -B "$P/verify.py" "$D/interactive" \
  --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

## Compare two builds

Compare the two kernel `bundle` directories with `diff -r`. For the desktop, each new run generates a different identifier. It goes into `init` and determines `var/lib/dbus/machine-id`. Both affect the boot image digest. To reproduce an earlier image **offline only**, pass its private run ID to `build.py` with `--run-id` and keep the panel ID, flags, input versions and tools identical. Use a fresh directory inside `$HARMATTAN_SCRATCH` for an ordinary desktop comparison and save the results outside. For named RAM replays and Power use [automatic comparison](../ports/fajita/gles.md#manage-replay-storage). Compare `boot.img`, `hardware.gz` and `manifest.json` after verification. Never boot a reproduction or reuse a pairing profile.

The original run at `48d6889` and the [LLVM 22.1.8 rebuilds](../STATUS.md#reading-the-evidence) on macOS and Linux arm64 verified 54 kernel modules, 2,575 SDK header files, the Mesa prefix, both shaders and 9,554 original PR1.3 files. These counts describe this recipe. The builders and verifier enforce the locks. Keep the output private and preserve any failures. Device execution and hands-on checks remain separate under the [device precautions](../ports/fajita/README.md#physical-device-precautions).
