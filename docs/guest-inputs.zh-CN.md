# 真机适配所需原始介质

[English](guest-inputs.md) · [一加 6T 指南](../ports/fajita/README.zh-CN.md) · [介质摘要](guest-media.json)

请使用有权使用的原始副本。以下文件名对应特定版本。按适配指南的示例构建时，将它们放入 `downloads/guest-media/`。

| 输入 | 字节数 | 用途 |
| --- | ---: | --- |
| `DFL61_HARMATTAN_40.2012.21-3_PR_LEGACY_001-OEM1-958_ARM.bin` | 1248135798 | N9 PR1.3 零售版文件系统 |
| `Qt_SDK_Win_offline_v1_1_2_en.exe` | 1907658896 | 构建 ContextKit 辅助程序所需的头文件 |

[文件系统提取工具](../ports/fajita/rootfs.py)验证完整固件和指定数据段，调用本机 LZO 库解压，再按两份输入锁核对还原出的 4 GiB 文件系统。[SDK 读取工具](../ports/fajita/sdk_headers.py)将安装包作为压缩文件读取，核对组件和系统根目录归档，只提取选定的头文件，全程不运行安装程序。两项工具都需要全新的输出目录。

[适配输入锁](../ports/fajita/inputs.json)还记录了 Alpine 和 postmarketOS 软件包、内核源码归档与面板驱动。执行 `python3 -B ports/fajita/collect_packages.py` 可以离线列出 APK 文件名与 SHA-256。[桌面构建](../ports/fajita/retail-ui.zh-CN.md#构建和检查)另行校验 PR1.3 开机播放器和主题、两个 Debian armel 解码包及其中选用的二进制文件。若摘要不符，请核对输入版本，保留锁中原值。摘要匹配不代表拥有再分发权。
