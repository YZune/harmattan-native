# 从零构建一加 6T 离线桌面

[English](build-from-scratch.md) · [主机测试](development.zh-CN.md) · [输入清单](guest-inputs.zh-CN.md#核对本地输入) · [排障](faq.zh-CN.md)

要自动搭建环境，可用[首次运行](start.zh-CN.md)中的 `sh start build --setup`。这条命令执行下方离线构建和核验流程，不访问 USB。

这份指南的终点是通过独立校验的 180 秒一加 6T 临时 RAM 镜像。全程保持手机断开。无需固件的测试见[快速入门](../README.zh-CN.md#离线检查源码)。只想构建内核时，完成第 2 步即可。

## 估算磁盘与内存用量

首次参与可先做[源码检查](../README.zh-CN.md#离线检查源码)，无需工具链、虚拟机、介质或镜像。本地构建前，先对计划使用的工作目录和缓存目录做只读检查。两个路径都可以放在外置磁盘上。

```sh
python3.12 -B scripts/fajita.py plan --out extracted --cache extracted/fajita-cache
df -h .
du -sh extracted artifacts local downloads 2>/dev/null || true
```

[构建命令](../scripts/fajita.py)会在每一步检查还需多少可用空间。下表是单次构建的估算值，每个卷还要额外保留 8 GiB。原始介质、Rust、Python 包和既有构建占用的空间另计。

| 步骤 | 工作目录新增空间 | 空缓存额外需要 |
| --- | ---: | ---: |
| `tools` | macOS 4 GiB，Linux 5 GiB | 2 GiB |
| `prepare` | 1 GiB | 1 GiB |
| `kernel` | 4 GiB | — |
| `desktop` | 7 GiB | — |
| [用 `--reuse-from` 重建](#再次构建桌面) | 2 GiB | — |

首次生成 PR1.3 只读层另需最多 9.25 GiB 临时空间。复用已校验的层时跳过裁剪。

此前在一台 arm64 Mac 上实测，带着色器编译器的工具目录约占 1.1 GiB，验证后的内核目录约 19 MiB，首次桌面构建约 2.06 GiB，复用后新增约 179 MiB。两次桌面构建都使用 `--jobs 1`。首次构建直接将固件解码到稀疏 ext4 文件，实际占用取决于所在文件系统对稀疏文件的支持。这些数字只统计构建结束后保留的文件。

6T 构建器写入前会按文件系统合并预留输出和缓存空间，同一仓库中的并发命令共用预留记录。上层命令的预算覆盖其子构建，并发子任务共同使用这笔额度。进程退出后释放预留，崩溃后已失效的锁不再占用额度。其他程序仍可能占用磁盘。规划命令也会列出[产物留存上限](development.zh-CN.md#登记构建留存理由)。资源紧张时一次只运行一个构建。工具会根据 CPU 和估算的可用内存选择最多 8 个并行编译任务，并考虑 Linux cgroup v2 限额。可在三条编译命令中加入 `--jobs 1` 以降低内存峰值。该参数控制并行编译数，每个进程实际占用的内存会有差异。

## 使用统一入口构建

在新检出的仓库或源码归档根目录运行 [fajita.py](../scripts/fajita.py)。以下步骤适用于 macOS arm64 和 Linux arm64 的离线桌面。另已锁定 Linux x86_64 的 LLVM 归档；仅内核路径已在 Ubuntu 26.10 上[验证](../STATUS.zh-CN.md#linux-x86_64-主机验证)，完整桌面尚未对比。配对 USB 接收器仍需 macOS。工具会校验完整的 LLVM 归档，只解压构建需要的命令和配套文件。所有产物仅保存在本地。

只构建内核时，将所有 `prepare` 命令的模式改为 `kernel`，在 `tools` 中省略 `--shaders`，执行完 `kernel` 命令即止。内核路径需要 Git、Python 3.12 或更高版本、主机 C/C++ 工具链、Make、Flex、Bison、OpenSSL 开发文件、pkg-config、tar、bc 和 xz。可跳过虚拟环境、Rust、Mesa 和原机介质。准备工具链时会用系统 Make 在本地构建 GNU Make 4.4.1。Kbuild 会先在工具输出目录内的 `llvm/bin`，再在 `/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin` 中查找主机工具，配置探测使用的 `openssl` 可执行文件也在其中；请将 `cc`、`c++`、Flex、Bison 和 `openssl` 安装到标准路径，或链接到该目录。OpenSSL 3.5 或更高版本会在那里报告 ML-DSA 并加入 `CONFIG_OPENSSL_SUPPORTS_ML_DSA`（见[常见问题](faq.zh-CN.md)）；用于构建主机工具的 OpenSSL 开发头文件和库另计。

完整桌面还需准备 [Rust 目标库](#4-准备编译器并提取原始文件)、debugfs、liblzo2、libdeflate、zstd、cpio、ar 和支持 7-Zip 的 bsdtar。macOS 使用 Apple 命令行工具和 OpenSSL 3。在 Ubuntu 24.04 上，对应软件包包括 `build-essential`、`python3-venv`、`libssl-dev`、`flex`、`bison`、`bc`、`pkg-config`、`zstd`、`cpio`、`xz-utils`、`e2fsprogs`、`liblzo2-2`、`libdeflate0` 和 `libarchive-tools`。整个构建使用同一套 Python 环境。下方 pip 命令会访问配置的软件源，离线时可用 `--no-index --find-links DIR` 指定本地 wheel 文件目录。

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

最后两条命令列出文件名、摘要和公开链接。本地构建可导出 `TOOLCHAIN_INPUTS` 指向三份工具归档，再设置[本地输入目录](#3-准备桌面输入)，或直接复用已有私有缓存。联网时，可给下面带 `--cache` 的两条命令添加 `--fetch`，下载缺失的公开输入。请先核对[下载范围](guest-inputs.zh-CN.md#按构建模式准备输入)。准备器不会安装系统软件包。

```sh
python3.12 -B scripts/fajita.py tools --shaders --cache "$CACHE" --out "$D/tools"
python3.12 -B scripts/fajita.py prepare offline --cache "$CACHE" --out "$D/inputs"
python3.12 -B scripts/fajita.py prepare offline --check "$D/inputs"
python3.12 -B scripts/fajita.py doctor kernel --tools "$D/tools" --inputs "$D/inputs"
python3.12 -B scripts/fajita.py kernel --tools "$D/tools" --inputs "$D/inputs" --out "$D/kernel"
```

将 `GUEST_INPUTS` 指向[两份原始介质](guest-inputs.zh-CN.md)所在目录，`LZO_LIBRARY` 指向本机 liblzo2 文件，按[设备说明](../ports/fajita/README.zh-CN.md#离线构建)设置私有 `PANEL_USB_ID`。按需导出 `HARMATTAN_DEBUGFS` 和 `HARMATTAN_LIBDEFLATE`。例如，Homebrew 安装可使用 `$(brew --prefix e2fsprogs)/sbin/debugfs` 和 `$(brew --prefix lzo)/lib/liblzo2.dylib`。在 Ubuntu 上运行 `ldconfig -p | grep liblzo2` 可查看库路径。

```sh
export GUEST_INPUTS LZO_LIBRARY PANEL_USB_ID
python3.12 -B scripts/fajita.py doctor desktop --tools "$D/tools" --inputs "$D/inputs"
python3.12 -B scripts/fajita.py desktop --tools "$D/tools" --inputs "$D/inputs" \
  --media "$GUEST_INPUTS" --kernel "$D/kernel/build/bundle" --out "$D/image"
python3.12 -B scripts/fajita.py verify "$D/image" --tools "$D/tools"
```

桌面命令依次校验内核包和自备介质、构建 Mesa、在 `$D/image/desktop` 打包镜像并执行核验。最后一条命令独立复查该镜像。要复用已核验的 Mesa 构建，请添加 `--mesa "$D/image/mesa"` 并使用新的输出目录。工具链、内核和桌面构建的 `--jobs` 取值范围均为 1 至 16。每次构建的私有日志都保存在输出目录。保留失败现场，下一次使用新目录。上述步骤不会启动或安装设备系统。

## 再次构建桌面

保留第一次完整构建的桌面。再次构建时复用已核验的根文件系统、Mesa 和 SDK 头文件，并生成独立镜像和日志。仍会核验原始介质，编译前还会检查头文件目录中的每个路径、文件摘要、目录和 C++ 别名。缺少整个 `headers/` 目录时重新提取，目录内容有变时停止构建并保留旧目录。独立执行 `verify` 时也要指定首次构建目录。单独使用 `--mesa` 可重新提取根文件系统和头文件。

```sh
python3.12 -B scripts/fajita.py desktop --tools "$D/tools" --inputs "$D/inputs" \
  --media "$GUEST_INPUTS" --kernel "$D/kernel/build/bundle" \
  --reuse-from "$D/image" --jobs 1 --out "$D/next"
python3.12 -B scripts/fajita.py verify "$D/next" --tools "$D/tools" --reuse-from "$D/image"
```

统一入口在目标卷的[受管临时目录](development.zh-CN.md#调试结束后清理)内暂存下载和编译文件。即使失败，也会将已有的构建日志、内核配置、内核包、已安装的工具、Mesa 库、桌面和已核验的基础文件保存在本次输出目录，清理临时副本、源码树和编译中间目录。只使用核验通过的产物。原始输入、共享缓存和复用目录均保留。

仅在检查编译现场时使用 `--keep-work`，它会特意在输出中保留编译目录，失败时也保留。如果只需当场查看，在同一次 `scratch.py run` 里执行构建和检查，输出放在 `$HARMATTAN_SCRATCH` 下。退出前先将需留存的证据保存在外部。下方手动内核和 Mesa 命令默认也会清理。需检查源码树或对象目录时，给相应的构建器传入 `--keep-work`。手动内核输出保留 `bundle/`、`kernel.config` 和 `build.log`。Mesa 保留 `install/`、`compiler-rt/`、交叉编译配置和日志。

每轮回放都要使用新目录。完整的 6T 回归还要为 22 份镜像和采集记录、Power 演练及附加用例预留空间。直接调用镜像构建器时，每份输出按 0.5 GiB 检查，另计启用的缓存预算，默认为 1 GiB。成组运行前先做[整批空间检查](../ports/fajita/gles.zh-CN.md#管理批量回放空间)。小磁盘可在预检和构建时都设置环境变量 `HARMATTAN_CACHE_MIB=128`。为保持分块格式一致，无缓存的 `--parallel-xz` 至少使用两个线程。清理前先看[证据保留规则](../ports/fajita/README.zh-CN.md#分级验证与证据复用)。不要整体删除私有工作区，里面可能有仅存的备份、配对配置或失败记录。

### 测量主机磁盘读写量

在构建或核验命令前设置 `HARMATTAN_IO_STATS=1`，可将每个测量阶段的 `Host I/O` JSON 记录输出到标准错误流。桌面入口将它们保存在 `headers.log`、`desktop.log` 和 `verify.log`。镜像构建记录组装和入库，离线比对记录参照核验、组装与比对。默认不采样。

使用相同输入、缓存预算和并发数比较。读写增量以字节为单位，内存峰值覆盖进程整个生命周期。macOS 用 `proc_pid_rusage` 记录调用进程，Linux 用 `/proc/self/io` 和常驻内存峰值，读写量可能包括已等待结束的子进程。计数器不可用时会标记为 unavailable。系统缓存和其他进程会影响结果，不能据此推算 SSD 总写入量或剩余寿命。保留完整比对、着色器与恢复校验。

以下章节在独立工作目录中给出等效的手动构建步骤。

## 1. 准备私有工作目录

使用 macOS arm64 或 Linux arm64、Git 和 Python 3.12。除了原始下载文件和工具链，建议为临时文件与构建产物预留约 20 GiB。仅恢复后的 ext4 逻辑大小就有 4 GiB。在同一 shell 的仓库根目录依次运行各段命令。出错即停，保留失败现场，重试时换用全新输出目录。Kbuild 的绝对输出路径只允许 ASCII 字母、数字、下划线、点、斜杠和连字符。

下表中的变量均使用本机绝对路径。路径、原始介质、配对信息和[构建产物](../LEGAL.zh-CN.md)请自行保密。

| 变量 | 来源及所需内容 |
| --- | --- |
| `LINUX_INPUTS` | [SDM845 7.3.7 源码包与两份增量补丁](../ports/fajita/linux739.zh-CN.md#离线复现)，保留原文件名。 |
| `GNUMAKE` | 从 [GNU Make 4.4.1](https://ftp.gnu.org/gnu/make/make-4.4.1.tar.gz) 构建的可执行文件。 |
| `LLVM` | 解压与主机匹配的 [LLVM 22.1.8 官方发行包](https://github.com/llvm/llvm-project/releases/tag/llvmorg-22.1.8)，指向包含 `bin/clang` 和 `bin/ld.lld` 的目录。 |
| 仅 macOS | 将 [musl-1.2.5.tar.gz](https://musl.libc.org/releases/musl-1.2.5.tar.gz) 放入 `LINUX_INPUTS`。Kbuild 主机工具仅读取其中经过校验的 `elf.h`。 |

SDM845 源码的 GitLab 标签可以移动。若归档摘要不再一致，按 [Linux 7.3.9 指南](../ports/fajita/linux739.zh-CN.md#离线复现)从锁定提交重建归档。Linux x86_64 上的锁定 LLVM 发行包还需要 `libxml2.so.2` 和 ICU 74，Ubuntu 24.04 自带这些库。内核配置探测使用 Kbuild 缩减后的 `PATH` 中的 `openssl` 可执行文件；那里的 OpenSSL 3.5 或更高版本会加入 ML-DSA 选项，而主机构建使用的 OpenSSL 开发文件另计。较新的发行版请查看[常见问题](faq.zh-CN.md)。

安装 Flex 和 Bison。macOS 使用 Apple Clang 21 和 OpenSSL 3，必要时设置 `OPENSSL_PREFIX`。Linux 使用主机 C 和 C++ 编译器、系统 ELF 头文件和 OpenSSL 开发包。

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

## 2. 构建离线 Linux 7.3.9 内核包

上一步应核对通过 39 个板级及配置文件、3 个内核源码输入，macOS 还会校验 musl 源码包。构建器核对配置、内核、两份设备树、归档和 54 个模块。生成的 `bundle` 含 `kernel.tar` 和 5 个外置模块。此步无需 N9 介质。

```sh
python3.12 -B "$P/build_linux739.py" --inputs "$LINUX_INPUTS" \
  --make "$GNUMAKE" --llvm "$LLVM_BIN" \
  --openssl "$OPENSSL_PREFIX" --out "$D/k739"
python3.12 -B scripts/inputs.py bundle-offline --check "$D/k739/bundle"
```

## 3. 准备桌面输入

先用 `python3.12 -B scripts/dependencies.py offline` 列出本例所需的公开输入、原始链接和 SHA-256。若已有下列目录，可以直接复用。也可只准备自备介质，按[分模式清单](guest-inputs.zh-CN.md#按构建模式准备输入)显式下载缺失的公开文件。

| 目录 | 所需文件 |
| --- | --- |
| `GUEST_INPUTS` | 有权使用的 [N9 固件与 Qt SDK 安装包](guest-inputs.zh-CN.md)。 |
| `APK_SOURCE`, `HW_SOURCE` | [Alpine](https://dl-cdn.alpinelinux.org/alpine/) 和 [postmarketOS](https://mirror.postmarketos.org/postmarketos/v25.12/aarch64/) 的 43 个基础包和 52 个硬件包。支持本地镜像、平铺目录或已核验缓存。 |
| `TERMINAL_INPUTS` | 原版 [Nokia Terminal](../ports/fajita/services.zh-CN.md#nokia-terminal) 的 `meego-terminal_0.2.2+0m6_armel.deb`。 |
| `DECODER_INPUTS` | 两个原始 [Debian armel 软件包](../ports/fajita/retail-ui.zh-CN.md#构建和检查)。 |
| `MESA_INPUTS` | [Mesa 25.2.7](https://archive.mesa3d.org/mesa-25.2.7.tar.xz) 和 [Alpine v3.23 main AArch64 目录](https://dl-cdn.alpinelinux.org/alpine/v3.23/main/aarch64/)中的 15 个 `mesa` 组 APK（含 `compiler-rt-21.1.2-r0.apk`）。 |
| `DUMMY_INPUTS` | [Xorg 1.9.5](https://xorg.freedesktop.org/archive/individual/xserver/xorg-server-1.9.5.tar.bz2)、[dummy 0.3.4](https://xorg.freedesktop.org/archive/individual/driver/xf86-video-dummy-0.3.4.tar.bz2) 和下述三个头文件。 |

已有的三个头文件可以直接复用。若无，准备器从 Mesa 依赖 `libpciaccess-dev-0.18.1-r1.apk` 和 `DUMMY_INPUTS` 内的 `pixman-dev-0.46.4-r0.apk` 中提取并逐个校验。默认离线。需要联网时，只给下面的准备命令添加 `--fetch`。

```sh
python3.12 -B scripts/inputs.py guest --check "$GUEST_INPUTS"
export APK_SOURCE HW_SOURCE DECODER_INPUTS TERMINAL_INPUTS MESA_INPUTS DUMMY_INPUTS
python3.12 -B scripts/dependencies.py offline --cache "$D/cache" --out "$D/inputs"
python3.12 -B scripts/dependencies.py offline --check "$D/inputs"
export MESA_INPUTS="$D/inputs/mesa" DUMMY_INPUTS="$D/inputs/xorg"
```

## 4. 准备编译器并提取原始文件

安装支持 2024 edition 的 [Rust](https://rust-lang.github.io/rustup/cross-compilation.html)。实测使用 1.100.1，需配好 `aarch64-unknown-linux-musl` 和 `armv7-unknown-linux-gnueabihf` 标准库。使用 rustup 时，可在离线前执行 `rustup target add aarch64-unknown-linux-musl armv7-unknown-linux-gnueabihf`。

在 Python 3.12 虚拟环境中准备 [Mesa 构建工具](../ports/fajita/mcompositor.zh-CN.md#准备本地驱动)并启用该环境。安装 `pkg-config`、`zstd`、`cpio`、`ar`、支持 7-Zip 的 `bsdtar` 和 `glslangValidator`。ARM 辅助程序也使用同一套上游 Clang。将 `LZO_LIBRARY` 指向可信的 liblzo2 库。按需用 `export` 将 `HARMATTAN_DEBUGFS`、`HARMATTAN_LIBDEFLATE` 和 `GLSLANG_VALIDATOR` 分别设为本机 debugfs 可执行文件、libdeflate 库和着色器编译器的路径。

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

此步应得到通过校验的 `retail/retail-rootfs.ext4` 和 `headers/usr` 目录。SDK 读取器直接提取头文件，全程不运行安装程序。

## 5. 编译 Mesa 并打包桌面

按 [6T 说明](../ports/fajita/README.zh-CN.md#离线构建)在本机私下设置 `PANEL_USB_ID`。保持与自己的配对配置一致，切勿在 Issue 中写入它的值。显式指定 `--offline` 排除基带和 WLAN。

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

## 6. 独立核验并结束

核对 `$D/interactive` 下的 `boot.img`、`hardware.gz` 和 `manifest.json`。用已验证的原始文件系统比对镜像，并重新编译两份着色器进行比较。

```sh
python3.12 -B "$P/verify.py" "$D/interactive" \
  --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

## 比较两次构建

用 `diff -r` 比较两份内核 `bundle` 目录。每次新建桌面镜像都会生成不同的运行标识，写入 `init` 并决定 `var/lib/dbus/machine-id` 的内容，二者都会影响启动镜像的摘要。**仅限离线复现**时，可通过 `--run-id` 将原构建的私有运行标识传给 `build.py`，保持面板标识、参数、输入版本和工具一致。普通桌面比对在 `$HARMATTAN_SCRATCH` 中新建输出目录，在外部保存结果。具名 RAM 回放和 Power 使用[自动比对](../ports/fajita/gles.zh-CN.md#管理批量回放空间)。核验后比较 `boot.img`、`hardware.gz` 和 `manifest.json`。不要启动复现镜像，也不要复用配对配置。

最初在 `48d6889` 上构建时，以及使用 [LLVM 22.1.8 在 macOS 和 Linux arm64 上重建](../STATUS.zh-CN.md#如何理解验证结果)时，均按此配置核验了 54 个内核模块、2,575 个 SDK 头文件、Mesa 前缀、两份着色器和 9,554 个 PR1.3 原版文件。数量仅描述本次配置，实际以构建器和验证器的锁定检查为准。产物保持私有，失败记录请保留。真机运行和人工体验另按[真机边界](../ports/fajita/README.zh-CN.md#真机边界)执行。
