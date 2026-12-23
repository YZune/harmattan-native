# Harmattan Native

[English](README.md) · [观看一加 6T 真机演示](https://www.youtube.com/watch?v=WKJW_6FgFAU) · [支持情况](STATUS.zh-CN.md) · [开发记录](CHANGELOG.zh-CN.md) · [参与贡献](CONTRIBUTING.zh-CN.md)

在**一加 6T（fajita）**上使用诺基亚 N9 原版 MeeGo Harmattan PR1.3 桌面，横滑切换应用列表、多任务和事件视图。Linux 7.3.9 在骁龙 845 上直接执行 32 位 ARM 应用，原版 `mcompositor` 和诺基亚 Swipe 负责手势与窗口过渡。

**开发者预览。** 通话、相机拍摄和系统休眠尚未适配。视频展示较早的构建，各版本的实测范围见[验证记录](STATUS.zh-CN.md)。

## 让 Agent 在一加 6T 上跑起来

准备一台 Apple Silicon Mac 和一部已解锁、有恢复手段的一加 6T 测试机。临时启动可能影响引导元数据。确认你有权使用 [N9 固件和 Qt SDK](docs/guest-inputs.zh-CN.md) 后，在本仓库打开能执行终端命令的 Agent，发这一句就行。

> 请执行 `sh start run --setup --fetch-media`，安装依赖、下载我有权使用的原始介质，在我的一加 6T 上临时运行 Harmattan，等手机返回并核验后告诉我结果。

默认从上游下载，也可以[配置自己的镜像](docs/start.zh-CN.md#选择下载来源)。**在中国大陆**，可把命令换成 `sh start run --setup --china --fetch-media`。可先让 Agent 用 `sh start network --china --direct` [检查哪些站点能直连](docs/start.zh-CN.md#中国大陆网络和离线文件)。已有的两份原始介质请放在 `downloads/guest-media/`。

首次配对由你在 Mac 弹窗中确认。序列号只填在本机。桌面从内存运行 180 秒，关闭基带和 Wi-Fi，不刷机。保持 USB 连接，直到手机回到 fastboot。已有原始介质可省略 `--fetch-media`。详见[首次运行、主机要求和故障处理](docs/start.zh-CN.md)。

没有手机也可在 Mac 或 Linux 上让 Agent 执行 `sh start build --setup`，用本地介质构建并验证镜像。没有介质可先做[离线检查](#离线检查源码)。

| 想做什么 | 从这里开始 |
| --- | --- |
| 了解桌面体验 | [应用和操作](ports/fajita/desktop.zh-CN.md) · [设置与锁屏](ports/fajita/retail-ui.zh-CN.md) · [Mac 助手](ports/fajita/mac/README.zh-CN.md) |
| 没有手机也想参与 | [首次检查](#离线检查源码) · [可认领任务](ROADMAP.zh-CN.md) · [贡献指南](CONTRIBUTING.zh-CN.md) |
| 跟踪一次触摸或一帧画面 | [架构与源码地图](docs/architecture.zh-CN.md) · [原版服务](ports/fajita/services.zh-CN.md) · [动效验收](ports/fajita/mcompositor.zh-CN.md) |
| 为 6T 构建 | [估算磁盘与内存用量](docs/build-from-scratch.zh-CN.md#估算磁盘与内存用量) · [准备工具链并构建](docs/build-from-scratch.zh-CN.md#使用统一入口构建) · [6T 指南](ports/fajita/README.zh-CN.md#离线构建) · [常见问题](docs/faq.zh-CN.md) |

如需在 Apple Silicon 上模拟运行，可查看独立的 [Harmattan QEMU](https://github.com/YZune/harmattan-qemu) 项目。Native 的构建和测试均不依赖 QEMU。

## 离线检查源码

在仓库根目录使用 Git 和 Python 3.12 或更高版本运行以下命令。先检查环境，再用合成数据检查源码规则和软件包收集工具，无需连接手机，也无需准备固件、SDK 或编译器。

```sh
python3.12 -B scripts/doctor.py quick
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_public_tree.py' -v
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_collect_packages.py' -v
python3.12 -B scripts/check-public-tree.py
```

在 Git 仓库中，检查器读取**暂存区**并报告[调试遗留文件](docs/development.zh-CN.md#调试结束后清理)，不会删除文件。在导出包中，检查器直接读取文件。完整主机测试、依赖和预期跳过项见[开发指南](docs/development.zh-CN.md)。欢迎用中文或英文提交小范围改进，包括主机工具和测试。

## 使用真机前

请先阅读[真机边界](ports/fajita/README.zh-CN.md#真机边界)。目前适配已解锁、已配对的一加 6T。首次构建加 `--offline` 排除基带和 WLAN。临时 RAM 会话持续 2 至 30 分钟，可能影响引导元数据。符合条件的[日常 RAM 会话](ports/fajita/hardware.zh-CN.md#日常-ram-联网)默认启用 Wi-Fi。[硬件指南](ports/fajita/hardware.zh-CN.md#被动扫描测试失败)记录了过去的 CrashDump 故障。遇到异常请停止。

[常驻安装](ports/fajita/resident.zh-CN.md)会覆盖现有系统的部分内容，须另行获得授权、核验备份并演练恢复。设置和应用数据库只保存在内存中。只有专门配置的 [MyDocs 挂载](ports/fajita/resident.zh-CN.md#mydocs-持久化)可以保留导入文件。重要文件请另行备份。

## 分享修改

请遵守[社区行为准则](CODE_OF_CONDUCT.zh-CN.md)。分享前请阅读[源码与分发范围](LEGAL.zh-CN.md)、[来源声明](NOTICE)和[许可证](LICENSE)。私有输入、构建物、配对数据和原始报告都留在本地。敏感问题请按[私下报告指南](SECURITY.zh-CN.md)处理。
