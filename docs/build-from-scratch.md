# Build the offline 6T desktop from scratch

[简体中文](build-from-scratch.zh-CN.md) · [Host tests](development.md) · [Input inventory](guest-inputs.md#check-local-inputs) · [Troubleshooting](faq.md)

This recipe ends with an independently checked, 180-second RAM image for the OnePlus 6T. Keep the phone disconnected. For tests without firmware, follow the [quick start](../README.md#check-the-source-offline). To build just the kernel, stop after step 2.

## 1. Prepare a private workspace

Use a macOS arm64 host, Git and Python 3.12. Allow roughly 20 GiB of free space for temporary files and outputs, in addition to the original downloads and toolchains. The restored ext4 alone has a logical size of 4 GiB. Run each block from the repository root in the same shell. Stop at the first error and preserve that directory. Use fresh output paths for retries. Kbuild accepts only letters and digits from ASCII, underscores, dots, slashes and hyphens in the absolute output path.

Set the variables below to absolute local paths. Keep the paths, original media, pairing information and [build outputs](../LEGAL.md) private.

| Variable | Source and expected contents |
| --- | --- |
| `LINUX_INPUTS` | [SDM845 7.3.7 archive and two incremental patches](../ports/fajita/linux739.md#reproduce-offline). Keep the original filenames. |
| `GNUMAKE` | Executable built from [GNU Make 4.4.1](https://ftp.gnu.org/gnu/make/make-4.4.1.tar.gz). |
| `NATIVE_SDK` | OpenHarmony native directory containing `llvm/bin` and `sysroot`. The tested [DevEco Studio](https://developer.huawei.com/consumer/en/deveco-studio/) SDK is `26.0.1.130`, API 26, Clang 15.0.4. The kernel builder checks `elf.h` by digest. |
| `LLVM_BIN` | Chromium's [Mac arm64 Clang archive](https://commondatastorage.googleapis.com/chromium-browser-clang/Mac_arm64/clang-llvmorg-24-init-14453-ge063be79-1.tar.xz), extracted `bin` directory. [Chromium 158.0.8127.107](https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.107/tools/clang/scripts/update.py) identifies the build. Keep it separate from the SDK compiler. |

Install Apple Clang 21, Flex, Bison and OpenSSL 3. The default OpenSSL prefix is `/opt/homebrew/opt/openssl@3`. Adjust `OPENSSL_PREFIX` below for a different location.

```sh
umask 077
export LINUX_INPUTS GNUMAKE NATIVE_SDK LLVM_BIN
export OPENSSL_PREFIX="${OPENSSL_PREFIX:-/opt/homebrew/opt/openssl@3}"
P=ports/fajita
mkdir -p extracted
D="$(mktemp -d "$PWD/extracted/fajita.XXXXXXXX")"
python3.12 -B scripts/doctor.py kernel
python3.12 -B scripts/inputs.py board --check "$P/kernel739"
python3.12 -B scripts/inputs.py kernel --check "$LINUX_INPUTS"
```

## 2. Build the offline Linux 7.3.9 bundle

Expect 39 board and configuration files and three external inputs. The build verifies the configuration, kernel, both device trees, archive and 54 modules. The resulting `bundle` contains `kernel.tar` and five external modules. This step is independent of the N9 media.

```sh
python3.12 -B "$P/build_linux739.py" --inputs "$LINUX_INPUTS" \
  --make "$GNUMAKE" --native "$NATIVE_SDK" --llvm "$LLVM_BIN" \
  --openssl "$OPENSSL_PREFIX" --out "$D/k739"
python3.12 -B scripts/inputs.py bundle-offline --check "$D/k739/bundle"
```

## 3. Locate the desktop inputs

Use `python3.12 -B scripts/inputs.py` for the full filename and digest list. Obtain the locked versions, keeping private inputs out of shared CI. A newer package with the same name can contain different files.

| Directory | What to put there |
| --- | --- |
| `GUEST_INPUTS` | [N9 firmware and Qt SDK installer](guest-inputs.md) that you are entitled to use. |
| `APK_SOURCE`, `HW_SOURCE` | 44 base and 73 hardware APKs from [Alpine](https://dl-cdn.alpinelinux.org/alpine/) and [postmarketOS](https://mirror.postmarketos.org/postmarketos/v25.12/aarch64/). Use a local mirror, flat files or a verified cache. Both variables can point to the same mirror. |
| `DECODER_INPUTS` | The two original [Debian armel packages](../ports/fajita/retail-ui.md#building-and-checking). |
| `MESA_INPUTS` | [Mesa 25.2.7](https://archive.mesa3d.org/mesa-25.2.7.tar.xz) plus the 14 `mesa` APKs from the [Alpine v3.23 main AArch64 index](https://dl-cdn.alpinelinux.org/alpine/v3.23/main/aarch64/). |
| `DUMMY_INPUTS` | [Xorg 1.9.5](https://www.x.org/releases/individual/xserver/xorg-server-1.9.5.tar.bz2), [dummy 0.3.4](https://www.x.org/releases/individual/driver/xf86-video-dummy-0.3.4.tar.bz2) and the three headers below. |

From that same Alpine directory take `usr/include/pciaccess.h` from `libpciaccess-dev-0.18.1-r1.apk` and `pixman.h` and `pixman-version.h` from `usr/include/pixman-1/` in `pixman-dev-0.46.4-r0.apk`. Place the three files alongside the archives, without their subdirectories.

```sh
python3.12 -B scripts/inputs.py guest --check "$GUEST_INPUTS"
python3.12 -B scripts/inputs.py base --check "$APK_SOURCE"
python3.12 -B scripts/inputs.py hardware --check "$HW_SOURCE"
python3.12 -B scripts/inputs.py decoder --check "$DECODER_INPUTS"
python3.12 -B scripts/inputs.py mesa --check "$MESA_INPUTS"
python3.12 -B scripts/inputs.py xorg --check "$DUMMY_INPUTS"
```

## 4. Prepare compilers and extract the original files

Install [Rust](https://rust-lang.github.io/rustup/cross-compilation.html) with edition 2024 support. The tested version is 1.100.1 with `aarch64-unknown-linux-musl` and `armv7-unknown-linux-gnueabihf` standard libraries. With rustup, add them with `rustup target add aarch64-unknown-linux-musl armv7-unknown-linux-gnueabihf` before going offline.

Prepare the [Mesa build environment](../ports/fajita/mcompositor.md#prepare-the-private-driver) in a Python 3.12 virtual environment and activate it. Install `pkg-config`, `zstd`, `cpio`, `ar`, `bsdtar` with 7-Zip support and `glslangValidator`. Use the SDK Clang for the ARM helpers. Set `LZO_LIBRARY` to a trusted liblzo2 library. If needed, use `export` to set `HARMATTAN_DEBUGFS`, `HARMATTAN_LIBDEFLATE` and `GLSLANG_VALIDATOR` to the local debugfs executable, libdeflate library and shader compiler.

```sh
export LLVM="$NATIVE_SDK/llvm"
export HARMATTAN_ARMEL_CLANG="$LLVM/bin/clang"
export PATH="$LLVM_BIN:$PATH"
export LZO_LIBRARY
python3.12 -B scripts/doctor.py desktop
python3.12 -B "$P/collect_packages.py" --source "$APK_SOURCE" --out "$D/packages"
python3.12 -B "$P/collect_packages.py" --hardware --source "$HW_SOURCE" --out "$D/hw-cache"
cp "$DECODER_INPUTS/gstreamer0.10-plugins-bad_0.10.23-7.1+deb7u2_armel.deb" \
   "$DECODER_INPUTS/libxvidcore4_1.3.2-9_armel.deb" "$D/hw-cache/"
python3.12 -B scripts/inputs.py decoder --check "$D/hw-cache"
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
python3.12 -B "$P/build.py" --offline --linux-739 "$D/k739/bundle" \
  --rootfs "$D/retail/retail-rootfs.ext4" --packages "$D/packages" \
  --hardware "$D/hw-cache" --power-context "$D/headers" --touch-context "$D/headers" \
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

The local run at `48d6889` verified 54 kernel modules, 2,575 SDK header files, the Mesa prefix, both shaders and 9,554 original PR1.3 files. These counts describe this recipe. The builders and verifier enforce the locks. Keep the output private and preserve any failures. Device execution and hands-on checks remain separate under the [device precautions](../ports/fajita/README.md#physical-device-precautions).
