# 真机适配所需原始介质

[English](guest-inputs.md) · [一加 6T 指南](../ports/fajita/README.zh-CN.md) · [介质摘要](guest-media.json)

请使用有权使用的原始副本。以下文件名对应特定版本。按适配指南的示例构建时，将它们放入 `downloads/guest-media/`。

[首次运行](start.zh-CN.md)可以在你明确授权后用 `--fetch-media` 下载缺失的原件。执行 `sh start sources` 可查看将使用的 HTTPS 来源，包括[自行配置的镜像](start.zh-CN.md#选择下载来源)。单独使用 `--setup` 或下文准备器的 `--fetch` 不下载原始介质。所有来源均须通过同一套大小和 SHA-256 校验。校验失败时停止，保留已有文件。

| 输入 | 字节数 | 用途 |
| --- | ---: | --- |
| `DFL61_HARMATTAN_40.2012.21-3_PR_LEGACY_001-OEM1-958_ARM.bin` | 1248135798 | N9 PR1.3 零售版文件系统 |
| `Qt_SDK_Win_offline_v1_1_2_en.exe` | 1907658896 | 构建 ContextKit 辅助程序所需的头文件 |

[文件系统提取工具](../ports/fajita/rootfs.py)验证完整固件和指定数据段，调用本机 LZO 库解压，再按两份输入锁核对还原出的 4 GiB 文件系统。[SDK 读取工具](../ports/fajita/sdk_headers.py)将安装包作为压缩文件读取，核对组件和系统根目录归档，只提取选定的头文件，全程不运行安装程序。提取操作都要使用全新的输出目录。

用 `python3.12 -B ports/fajita/sdk_headers.py --check "$D/headers"` 可以原地核验已有的 SDK 头文件。输入锁 `context_sdk.header_tree` 覆盖整棵目录树，按相对路径排序，以紧凑 JSON 记录目录、文件摘要或符号链接。原有的单文件摘要仍须全部匹配。

[适配输入锁](../ports/fajita/inputs.json)还记录了 Alpine 和 postmarketOS 软件包、3 个外部 Linux 7.3.9 源码输入、面板驱动和仓库内板级源码。已验收的 7.3.9 配置和 38 个板级源码文件位于 `ports/fajita/kernel739/`。请保留上游版权和许可声明。完整源码出处见 [Linux 7.3.9 指南](../ports/fajita/linux739.zh-CN.md#离线复现)。执行 `python3.12 -B ports/fajita/collect_packages.py` 可以离线列出当前 APK 文件名与 SHA-256。该脚本不再列取旧内核 APK。[桌面构建](../ports/fajita/retail-ui.zh-CN.md#构建和检查)另行校验 PR1.3 开机播放器和主题、两个 Debian armel 解码包及其中选用的二进制文件。若摘要不符，请核对输入版本，保留锁中原值。摘要匹配不代表拥有再分发权。

## 核对本地输入

[输入清单](../scripts/inputs.py)直接读取构建器使用的锁定值。第一条命令列出 SHA-256 和文件名，之后按需核对各组目录。清单中的组名前缀用于分类，`--check` 应直接指向保存该组文件的目录。工具会一次报告缺失、无法读取和摘要不符的文件，省略本地父目录，不下载或改写文件。

```sh
python3.12 -B scripts/inputs.py
python3.12 -B scripts/inputs.py board --check ports/fajita/kernel739
python3.12 -B scripts/inputs.py kernel --check "$LINUX_INPUTS"
python3.12 -B scripts/inputs.py base --check "$APK_SOURCE"
python3.12 -B scripts/inputs.py hardware --check "$HW_SOURCE"
```

| 分组 | 目录内容 |
| --- | --- |
| `guest` | [介质锁](guest-media.json)中的 N9 原版固件与 SDK 文件。 |
| `kernel`、`board` | [inputs.json](../ports/fajita/inputs.json) 中的三份内核源码输入和 38 份板级文件，以及 [llvm739.py](../ports/fajita/llvm739.py) 中的配置。macOS 还需校验 [musl 源码包](../tools/host/cross.py)。 |
| `base`、`hardware` | 两组 APK。[收集器](../ports/fajita/collect_packages.py)和检查器依次查找镜像目录、扁平目录的原始文件名和缓存文件名。首个匹配文件摘要不符时检查失败。 |
| `terminal` | Nokia N9 开发者模式的原版 [`meego-terminal_0.2.2+0m6_armel.deb`](https://n9.mpw.sh/n9mirror/tools/meego-terminal_0.2.2+0m6_armel.deb)，保存到 `hw-cache/`。 |
| `decoder` | [硬件缓存](../ports/fajita/retail-ui.zh-CN.md#构建和检查)中的两个原始 Debian armel 包。 |
| `mesa`、`xorg` | [Mesa 源码和开发包](../ports/fajita/freedreno.py)及 [Xorg 源码和头文件](../ports/fajita/build_dummy.py)，分别放在两个扁平目录。 |
| `bundle-offline`、`bundle-daily`、`bundle-diagnostic` | 核对所选内核的 `bundle/` 目录。日常 RAM 和常驻 WLAN 共用 `bundle-daily`。[诊断内核包](../ports/fajita/wcn739.py)只加 `--wcn-739`，有独立摘要。 |

构建[日常 RAM 内核](../ports/fajita/linux739.zh-CN.md#独立的-739-无线内核包)时加上 `--wcn-739 --wcn-settings --rmnet --bluetooth --overlay`，将 `rmnet.ko`、`bluetooth/` 和 `overlay.ko` 留在 `bundle/` 同级。内核包清单只涵盖 `bundle/` 内的文件，桌面构建器另行核验导出的模块。新常驻版省略 `--overlay`。离线桌面和核心回放在离线内核构建时加 `--bluetooth --overlay`。[零售下层](../ports/fajita/pr13-layer.zh-CN.md)从锁定的 ext4 生成。最后用 [verify.py](../ports/fajita/verify.py) 检查成品镜像。

## 按构建模式准备输入

这里的 `.apk` 是 Alpine 和 postmarketOS 的 Linux 软件包。构建器校验归档后，直接读取所需的库、头文件、固件和工具，不调用包管理器，也不执行安装脚本。N9 应用从本地 PR1.3 文件系统提取。内核构建和公开源码测试无需任何 APK。

| 模式 | 基础包 | 硬件包 | 用途 |
| --- | ---: | ---: | --- |
| `kernel` | 0 | 0 | SDM845 源码，macOS 另需主机 ELF 头文件 |
| `offline` | 43 | 52 | 离线桌面和常规 RAM 回放 |
| `wlancond` | 43 | 53 | 需要无线监管数据库的离线回放 |
| `daily` | 43 | 65 | 包含 Wi-Fi、蓝牙与蜂窝数据的日常 RAM 桌面 |
| `resident` | 43 | 57 | 含 XZ 支持的常驻 Wi-Fi 镜像 |

所有桌面模式还会准备 Mesa、Xorg、两个 Debian 解码器归档和 Nokia Terminal。表中数量只统计基础包和硬件包目录。同一摘要用于多个位置时只占一个缓存条目。`inputs.py` 的完整清单和 `collect_packages.py` 继续支持包含 44 个基础包和 73 个硬件包的已有镜像。

```sh
umask 077
mkdir -p extracted
D="$(mktemp -d "$PWD/extracted/inputs.XXXXXXXX")"
python3.12 -B scripts/dependencies.py offline
python3.12 -B scripts/dependencies.py offline --cache "$D/cache" --out "$D/inputs"
python3.12 -B scripts/dependencies.py offline --check "$D/inputs"
```

按[构建指南](build-from-scratch.zh-CN.md)设置本地目录，或给带 `--out` 的命令添加 `--fetch`。该选项只允许通过 HTTPS 下载缺失的公开归档，包括所选机型固件包。它不会请求 N9 介质、SDK 安装包、配对信息或设备标识。请遵守[共享规则](../LEGAL.zh-CN.md)。复用私有 `--cache` 路径，每次选择全新的 `--out` 目录。准备器依次检查本地文件、缓存，最后才尝试下载。摘要不符时立即停止。上游版本下架时，请从本地提供完全一致的归档，保持所有锁不变。

输出目录包含 `kernel/`，桌面模式另有 `packages/`、`hw-cache/`、`mesa/` 和 `xorg/`。准备输入不会启动设备会话。
