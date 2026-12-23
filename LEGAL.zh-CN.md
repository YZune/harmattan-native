# Harmattan Native 的源码与分发范围

[English](LEGAL.md) · [来源与致谢](NOTICE) · [许可原文](LICENSE) · [原始介质](docs/guest-inputs.zh-CN.md)

Harmattan Native 是社区独立维护的移植项目。诺基亚、一加等名称用于说明原版软件和兼容硬件。项目与各厂商无隶属关系，也未获得官方背书。

## 源码与署名

先查看文件头。移动或修改代码时保留上游文件头、署名与许可条款。[NOTICE](NOTICE) 记录了共用代码的来源和没有单独声明的新增代码所用的许可。

| 材料 | 许可与来源 |
| --- | --- |
| 无单独声明的项目新增内容 | 采用 [GPL-2.0-or-later](https://spdx.org/licenses/GPL-2.0-or-later.html)。[许可文件](LICENSE)收录第 2 版原文。 |
| [ARM 启动代码](common/armel/start-armel-libc.S)、备忘读取工具、介质提取与图形适配 | 基于 [Harmattan QEMU](https://github.com/YZune/harmattan-qemu/tree/b9a2aa33c665e4fc5faecea94f6943a8e4a61769)，具体文件和署名见 NOTICE。 |
| [板级源码](ports/fajita/linux739.zh-CN.md#离线复现)、面板和触觉适配、内核模块 | 锁定的 38 份板级源码及标有 [GPL-2.0-only](https://spdx.org/licenses/GPL-2.0-only.html) 的文件只适用第 2 版。保留 Caleb Connolly、NXP 和 GOODIX 的声明。 |
| [Mac 助手](ports/fajita/mac/README.zh-CN.md)、手机端配套代码及其他单独声明许可的文件 | 以各文件中的标识为准，包括助手源码中的 GPL-2.0-only。 |
| 外部输入 | 保留 NOTICE 所列 Linux、Xorg 驱动、HexagonRPC、libssc 和解码包的原版声明。项目许可不授予外部输入的再分发权。 |

引入源码时记录上游网址、版本、原始路径、许可和所做改动。保留[原始介质锁](docs/guest-media.json)与[适配输入锁](ports/fajita/inputs.json)。摘要只用于识别输入，不代表拥有再分发权。

## 可以分享什么

可分享经过审阅的源码、构建配方、文档、合成测试及输入元数据。请自备有权使用的 [N9 PR1.3 固件与 Qt SDK](docs/guest-inputs.zh-CN.md)，在本机提取和打包。例如[游戏选取程序](ports/fajita/angrybirds.py)只在本机核验原始文件，游戏、图标与数据都留在本地。

文档中的实拍图仅限[三张已审阅的一加 6T 演示照片](docs/photos/README.zh-CN.md)。[源码检查器](scripts/check-public-tree.py)逐一核对文件名和摘要。这项例外只适用于这三份 JPEG，项目许可证不改变画面中界面和美术资源的授权范围。

以下内容不得进入 Git 历史、Issue 和 PR 附件、CI 日志、缓存或发布下载项。

- 固件、SDK 安装包、原版应用、游戏、字体、主题、音效、原始录像、其他媒体和提取出的文件系统。
- 启动与系统镜像、硬件包、备份、编译后的模块，以及引用私有路径和配对构建的[本地 Mac 应用](ports/fajita/mac/README.zh-CN.md)。
- 配对配置、密钥、USB 标识、序列号及其摘要、无线网络信息、个人数据、原始采集、截图和日志。

报告问题时使用最小合成示例和简短的脱敏摘要。分享源码前审阅暂存差异和即将公开的历史，包括提交身份。另行检查全新导出包。[源码检查器](scripts/check-public-tree.py)只检查当前索引或导出文件，无法判定作者身份、确认权利或复核过往提交。
