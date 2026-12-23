# 从零构建一加 6T 离线桌面

[English](build-from-scratch.md) · [主机测试](development.zh-CN.md) · [输入清单](guest-inputs.zh-CN.md#核对本地输入) · [排障](faq.zh-CN.md)

这份指南的终点是通过独立校验的 180 秒一加 6T 临时 RAM 镜像。全程保持手机断开。无需固件的测试见[快速入门](../README.zh-CN.md#离线检查源码)。只想构建内核时，完成第 2 步即可。

## 1. 准备私有工作目录

使用 macOS arm64、Git 和 Python 3.12。除了原始下载文件和工具链，建议为临时文件与构建产物预留约 20 GiB。仅恢复后的 ext4 逻辑大小就有 4 GiB。在同一 shell 的仓库根目录依次运行各段命令。出错即停，保留失败现场，重试时换用全新输出目录。Kbuild 的绝对输出路径只允许 ASCII 字母、数字、下划线、点、斜杠和连字符。

下表中的变量均使用本机绝对路径。路径、原始介质、配对信息和[构建产物](../LEGAL.zh-CN.md)请自行保密。

| 变量 | 来源及所需内容 |
| --- | --- |
| `LINUX_INPUTS` | [SDM845 7.3.7 源码包与两份增量补丁](../ports/fajita/linux739.zh-CN.md#离线复现)，保留原文件名。 |
| `GNUMAKE` | 从 [GNU Make 4.4.1](https://ftp.gnu.org/gnu/make/make-4.4.1.tar.gz) 构建的可执行文件。 |
| `NATIVE_SDK` | 包含 `llvm/bin` 和 `sysroot` 的 OpenHarmony 原生 SDK 目录。实测 [DevEco Studio](https://developer.huawei.com/consumer/en/deveco-studio/) SDK 版本为 `26.0.1.130`，API 26，Clang 15.0.4。内核构建器按摘要核对 `elf.h`。 |
| `LLVM_BIN` | Chromium 的 [Mac arm64 Clang 包](https://commondatastorage.googleapis.com/chromium-browser-clang/Mac_arm64/clang-llvmorg-24-init-14453-ge063be79-1.tar.xz) 解压后的 `bin` 目录。版本见 [Chromium 158.0.8127.107](https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.107/tools/clang/scripts/update.py)。与 SDK 编译器分开放置。 |

另需 Apple Clang 21、Flex、Bison 和 OpenSSL 3。OpenSSL 默认前缀为 `/opt/homebrew/opt/openssl@3`，其他安装位置可调整下方的 `OPENSSL_PREFIX`。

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

## 2. 构建离线 Linux 7.3.9 内核包

上一步应核对通过 39 个板级及配置文件、3 个外部输入。构建器核对配置、内核、两份设备树、归档和 54 个模块。生成的 `bundle` 含 `kernel.tar` 和 5 个外置模块。此步无需 N9 介质。

```sh
python3.12 -B "$P/build_linux739.py" --inputs "$LINUX_INPUTS" \
  --make "$GNUMAKE" --native "$NATIVE_SDK" --llvm "$LLVM_BIN" \
  --openssl "$OPENSSL_PREFIX" --out "$D/k739"
python3.12 -B scripts/inputs.py bundle-offline --check "$D/k739/bundle"
```

## 3. 准备桌面输入

用 `python3.12 -B scripts/inputs.py` 查看完整文件名和摘要列表。按锁定版本准备，私有输入不进入共享 CI。新版同名包中的文件可能已有变化。

| 目录 | 所需文件 |
| --- | --- |
| `GUEST_INPUTS` | 有权使用的 [N9 固件与 Qt SDK 安装包](guest-inputs.zh-CN.md)。 |
| `APK_SOURCE`、`HW_SOURCE` | [Alpine](https://dl-cdn.alpinelinux.org/alpine/) 和 [postmarketOS](https://mirror.postmarketos.org/postmarketos/v25.12/aarch64/) 的 44 个基础 APK、73 个硬件 APK。可使用本地镜像、扁平目录或已核验缓存。两个变量可以指向同一镜像。 |
| `DECODER_INPUTS` | 两个原始 [Debian armel 软件包](../ports/fajita/retail-ui.zh-CN.md#构建和检查)。 |
| `MESA_INPUTS` | [Mesa 25.2.7](https://archive.mesa3d.org/mesa-25.2.7.tar.xz) 和 [Alpine v3.23 main AArch64 目录](https://dl-cdn.alpinelinux.org/alpine/v3.23/main/aarch64/)中的 14 个 `mesa` 组 APK。 |
| `DUMMY_INPUTS` | [Xorg 1.9.5](https://www.x.org/releases/individual/xserver/xorg-server-1.9.5.tar.bz2)、[dummy 0.3.4](https://www.x.org/releases/individual/driver/xf86-video-dummy-0.3.4.tar.bz2) 和下述三个头文件。 |

在同一 Alpine 目录下，从 `libpciaccess-dev-0.18.1-r1.apk` 取出 `usr/include/pciaccess.h`，从 `pixman-dev-0.46.4-r0.apk` 的 `usr/include/pixman-1/` 取出 `pixman.h` 和 `pixman-version.h`。将三个头文件直接放在源码包旁，不保留子目录。

```sh
python3.12 -B scripts/inputs.py guest --check "$GUEST_INPUTS"
python3.12 -B scripts/inputs.py base --check "$APK_SOURCE"
python3.12 -B scripts/inputs.py hardware --check "$HW_SOURCE"
python3.12 -B scripts/inputs.py decoder --check "$DECODER_INPUTS"
python3.12 -B scripts/inputs.py mesa --check "$MESA_INPUTS"
python3.12 -B scripts/inputs.py xorg --check "$DUMMY_INPUTS"
```

## 4. 准备编译器并提取原始文件

安装支持 2024 edition 的 [Rust](https://rust-lang.github.io/rustup/cross-compilation.html)。实测使用 1.100.1，需配好 `aarch64-unknown-linux-musl` 和 `armv7-unknown-linux-gnueabihf` 标准库。使用 rustup 时，可在离线前执行 `rustup target add aarch64-unknown-linux-musl armv7-unknown-linux-gnueabihf`。

在 Python 3.12 虚拟环境中准备 [Mesa 构建工具](../ports/fajita/mcompositor.zh-CN.md#准备本地驱动)并启用该环境。安装 `pkg-config`、`zstd`、`cpio`、`ar`、支持 7-Zip 的 `bsdtar` 和 `glslangValidator`。ARM 辅助程序使用 SDK 的 Clang。将 `LZO_LIBRARY` 指向可信的 liblzo2 库。按需用 `export` 将 `HARMATTAN_DEBUGFS`、`HARMATTAN_LIBDEFLATE` 和 `GLSLANG_VALIDATOR` 分别设为本机 debugfs 可执行文件、libdeflate 库和着色器编译器的路径。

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

此步应得到通过校验的 `retail/retail-rootfs.ext4` 和 `headers/usr` 目录。SDK 读取器直接提取头文件，全程不运行安装程序。

## 5. 编译 Mesa 并打包桌面

按 [6T 说明](../ports/fajita/README.zh-CN.md#离线构建)在本机私下设置 `PANEL_USB_ID`。保持与自己的配对配置一致，切勿在 Issue 中写入它的值。显式指定 `--offline` 排除基带和 WLAN。

```sh
python3.12 -B "$P/freedreno.py" --inputs "$MESA_INPUTS" --llvm "$LLVM" --out "$D/mesa"
python3.12 -B "$P/build.py" --offline --linux-739 "$D/k739/bundle" \
  --rootfs "$D/retail/retail-rootfs.ext4" --packages "$D/packages" \
  --hardware "$D/hw-cache" --power-context "$D/headers" --touch-context "$D/headers" \
  --xorg-inputs "$DUMMY_INPUTS" --mcompositor "$D/mesa/install/usr" \
  --keyboard --system-ui --chinese --panel-usb "$PANEL_USB_ID" \
  --session-seconds 180 --out "$D/interactive"
```

## 6. 独立核验并结束

核对 `$D/interactive` 下的 `boot.img`、`hardware.gz` 和 `manifest.json`。用已验证的原始文件系统比对镜像，并重新编译两份着色器进行比较。

```sh
python3.12 -B "$P/verify.py" "$D/interactive" \
  --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

在 `48d6889` 对应源码上，本地按此配置核验了 54 个内核模块、2,575 个 SDK 头文件、Mesa 前缀、两份着色器和 9,554 个 PR1.3 原版文件。数量仅描述本次配置，实际以构建器和验证器的锁定检查为准。产物保持私有，失败记录请保留。真机运行和人工体验另按[真机边界](../ports/fajita/README.zh-CN.md#真机边界)执行。
