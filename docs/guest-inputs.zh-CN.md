# 真机适配所需原始介质

[English](guest-inputs.md) · [一加 6T 指南](../ports/fajita/README.zh-CN.md) · [介质摘要](guest-media.json)

请使用有权使用的原始副本。以下文件名对应特定版本。按适配指南的示例构建时，将它们放入 `downloads/guest-media/`。

| 输入 | 字节数 | 用途 |
| --- | ---: | --- |
| `DFL61_HARMATTAN_40.2012.21-3_PR_LEGACY_001-OEM1-958_ARM.bin` | 1248135798 | N9 PR1.3 零售版文件系统 |
| `Qt_SDK_Win_offline_v1_1_2_en.exe` | 1907658896 | 构建 ContextKit 辅助程序所需的头文件 |

[文件系统提取工具](../ports/fajita/rootfs.py)验证完整固件和指定数据段，调用本机 LZO 库解压，再按两份输入锁核对还原出的 4 GiB 文件系统。[SDK 读取工具](../ports/fajita/sdk_headers.py)将安装包作为压缩文件读取，核对组件和系统根目录归档，只提取选定的头文件，全程不运行安装程序。两项工具都需要全新的输出目录。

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
| `kernel`、`board` | [inputs.json](../ports/fajita/inputs.json) 中的三份内核源码输入和 38 份板级文件，以及 [llvm739.py](../ports/fajita/llvm739.py) 中的配置。macOS 还需校验 [musl 源码包](../ports/fajita/cross.py)。 |
| `base`、`hardware` | 两组 APK。[收集器](../ports/fajita/collect_packages.py)和检查器依次查找镜像目录、扁平目录的原始文件名和缓存文件名。首个匹配文件摘要不符时检查失败。 |
| `decoder` | [硬件缓存](../ports/fajita/retail-ui.zh-CN.md#构建和检查)中的两个原始 Debian armel 包。 |
| `mesa`、`xorg` | [Mesa 源码和开发包](../ports/fajita/freedreno.py)及 [Xorg 源码和头文件](../ports/fajita/build_dummy.py)，分别放在两个扁平目录。 |
| `bundle-offline`、`bundle-daily`、`bundle-diagnostic` | 只需核对所选内核构建的 `bundle` 目录。[无线版本](../ports/fajita/wcn739.py)的归档摘要各不相同。日常 RAM 和常驻联网版用 `--wcn-739 --wcn-settings`，只用 `--wcn-739` 会生成独立的诊断包。 |

清单按文件摘要核对。构建器仍会检查包结构和内容，最终镜像需经 [verify.py](../ports/fajita/verify.py) 验证。
