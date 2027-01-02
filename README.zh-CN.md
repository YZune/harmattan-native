# Harmattan Native

**让诺基亚 N9 的原版 MeeGo 体验在现代智能手机上重生。**

[English](README.md) · [用 Agent 在 6T 上体验](#用-agent-快速开始) · [无需手机也能参与](#离线检查源码) · [研究其他机型](docs/porting.zh-CN.md) · [支持情况](STATUS.zh-CN.md)

Harmattan Native 是一个开源移植项目，让原版 MeeGo 1.2 Harmattan 桌面（PR1.3）在 **一加 6T（fajita）** 上原生运行。左右滑动即可切换应用列表、多任务和事件视图。手势与窗口过渡由 N9 原版的 `mcompositor` 和诺基亚 Swipe 负责。Linux 7.3.9 在骁龙 845 上直接执行 32 位 ARM 应用。

![左侧诺基亚 N9 和右侧一加 6T 并排显示 Harmattan 中文应用列表](docs/photos/launcher.jpg)

*诺基亚 N9（左）与一加 6T（右）同框实拍。* [查看锁屏和多任务](docs/photos/README.zh-CN.md) · [观看演示视频](https://www.youtube.com/watch?v=WKJW_6FgFAU)

**开发者预览。** 照片和视频展示的是早期构建。首次离线体验持续三分钟，可以滑动切换桌面、打开应用、使用中英文输入。系统休眠仍不可用。

- **一个日常 RAM 版本。** 同一镜像包含 Wi-Fi、蓝牙和蜂窝网络。插入中国移动 SIM 卡的 6T 由 [N9 原版 Upstart](ports/fajita/upstart.zh-CN.md#2026-年-12-月-30-日统一日常版) 启动桌面和网络服务，开机后 55.35 秒到达 `INIT_DONE`。真机已验证蓝牙上电和 LTE 数据连接。无卡启动仅做了软件测试。
- **通话与短信。** 此前的 RAM 测试验证了从 Wi-Fi 切回中国移动 LTE、接听 VoLTE 来电并双向通话。通过原版「信息」接口发出运营商查询后，收到了分两段传回的回复。外呼仅在[独立电话诊断](ports/fajita/hardware.zh-CN.md#ram-中的-pr13-原版电话)中验证。
- **后置主摄实验。** 在单独的 [`--camera` 离线 RAM 测试](ports/fajita/desktop.zh-CN.md#后置主摄实验)中，原版相机拍出了 4656×3496 的 JPEG 照片。常规镜像不启用相机硬件。

同一部配对 6T 已通过[完整离线 L4 验收](STATUS.zh-CN.md#12-月-31-日已配置回放)，包括 22 轮 RAM 和独立 USB Power 演练。1 月 1 日实测，配对 RAM 版与[减法常驻版](STATUS.zh-CN.md#1-月-1-日减法常驻升级)的原版浏览器均能通过蜂窝和 Wi-Fi 加载 HTTP 网页。[支持情况](STATUS.zh-CN.md)分别列出 RAM 会话与常驻系统的实测范围，历次改动见[开发记录](CHANGELOG.zh-CN.md)。

这里公开移植源码、构建工具和测试。请自备[获准使用的 N9 固件和 Qt SDK](docs/guest-inputs.zh-CN.md)，在本机构建镜像。参与[离线源码检查](#离线检查源码)无需这两份原件。

## 项目愿景

我们希望，即使手边没有 N9，大家也能亲自使用和研究 MeeGo Harmattan。我们通过适配驱动和系统接口，让原版桌面和应用在新手机上继续运行。界面布局、触发手势所需的滑动距离和窗口动画的节奏，都以 N9 的原版体验为准。

未来，我们也可能在独立项目中尝试开发一款延续 Harmattan 设计理念的新系统。

## 一起参与

- **第一次贡献？** 用 Git 和 Python 完成[离线检查](#离线检查源码)，再试着[为软件包查找顺序补一个测试](ROADMAP.zh-CN.md#从小改动开始)。
- **熟悉硬件？** 可以[追踪待机唤醒或音频路由](ROADMAP.zh-CN.md#修改驱动前的研究)，也可以[对比另一款骁龙 845 设备与一加 6T 的主板差异](docs/porting.zh-CN.md)。

从[路线图](ROADMAP.zh-CN.md)选一个任务，用中文或英文说明准备从哪一步开始。[贡献指南](CONTRIBUTING.zh-CN.md)介绍了维护者如何协助完成真机检查。

## 用 Agent 快速开始

准备一台 **Apple Silicon Mac** 和一部**已解锁、能恢复系统的一加 6T 测试机**。先备份数据。桌面从内存运行 180 秒，关闭基带和 Wi-Fi，不刷机。临时启动仍可能影响引导元数据。

下载并解压本仓库，或用 Git 克隆。用能读取文件、执行终端命令的编程 Agent 打开包含 `start` 和 `README.md` 的文件夹。**选一句复制给 Agent 即可**，无需自己敲命令。

**需要 Agent 下载原件**，请先确认你有权使用 [N9 固件和 Qt SDK](docs/guest-inputs.zh-CN.md)。

```text
请下载我有权使用的 N9 固件和 Qt SDK，装好依赖，
在我的一加 6T 上临时运行 Harmattan，等手机返回并核验后告诉我结果。
```

**已有两份原件**，请按原文件名放进 `downloads/guest-media/`。

```text
帮我装好依赖、搭好环境，把这个项目在我连着的一加 6T 上跑起来。
```

使用中国大陆网络时，可以在提示末尾加上「请优先使用国内镜像」。国内镜像尚未覆盖这两份原件，下载受阻时请使用本地副本。其他地区默认从上游下载，也可以[配置自己的镜像](docs/start.zh-CN.md#选择下载来源)。

### Agent 开始工作后

1. 按提示让手机[进入 fastboot](docs/start.zh-CN.md#手机上的三分钟)，用 USB 数据线连接 Mac。首次配对时，在 Mac 弹窗里输入手机显示的序列号并核对双槽状态。**不要把序列号发给 Agent。**
2. 看到桌面后可以左右滑动，试着打开记事本。保持 USB 连接，等手机自动回到 fastboot。
3. 等 Agent 报告 `RAM_VERIFIED`，这表示真机桌面回传和手机返回状态均已核验。`IMAGE_VERIFIED` 仅表示镜像构建和核验完成。

**没有手机？** 在 Mac 或 Linux 上，可以让 Agent 用本地原件构建并核验镜像。没有原件也能参与[离线源码检查](#离线检查源码)。

<details>
<summary>查看对应命令和故障处理</summary>

- 已有原件时执行 `sh start run --setup`。授权下载缺失原件时追加 `--fetch-media`，优先使用国内镜像时追加 `--china`。
- 仅构建用 `sh start build --setup`。检查国内直连可用 `sh start network --china --direct`。
- 参见[主机要求、下载问题和结果说明](docs/start.zh-CN.md)。遇到 `DEVICE_STOP` 时停止操作，检查手机和本地记录，不要自动重试。

</details>

## 了解项目

| 想做什么 | 从这里开始 |
| --- | --- |
| 了解桌面体验 | [应用和操作](ports/fajita/desktop.zh-CN.md) · [设置与锁屏](ports/fajita/retail-ui.zh-CN.md) · [Mac 助手](ports/fajita/mac/README.zh-CN.md) |
| 跟踪一次启动 | [PR1.3 差异审计](ports/fajita/pr13-audit.zh-CN.md) · [移植方案](docs/pr13-port-plan.zh-CN.md) · [Upstart 任务与实测时序](ports/fajita/upstart.zh-CN.md) |
| 没有手机也想参与 | [首次检查](#离线检查源码) · [可认领任务](ROADMAP.zh-CN.md) · [贡献指南](CONTRIBUTING.zh-CN.md) |
| 跟踪一次触摸或一帧画面 | [架构与源码地图](docs/architecture.zh-CN.md) · [原版服务](ports/fajita/services.zh-CN.md) · [动效验收](ports/fajita/mcompositor.zh-CN.md) |
| 为 6T 构建 | [估算磁盘与内存用量](docs/build-from-scratch.zh-CN.md#估算磁盘与内存用量) · [准备工具链并构建](docs/build-from-scratch.zh-CN.md#使用统一入口构建) · [6T 指南](ports/fajita/README.zh-CN.md#离线构建) · [常见问题](docs/faq.zh-CN.md) |

想在电脑上体验 N9，可以试试面向 Apple Silicon 的 [Harmattan QEMU](https://github.com/YZune/harmattan-qemu) 或其实验性的 [Linux x86_64 移植](https://github.com/YZune/harmattan-qemu/blob/main/docs/linux.zh-CN.md)。一加 6T 版的构建与运行均不依赖 QEMU。

## 离线检查源码

在仓库根目录使用 Git 和 Python 3.12 或更高版本运行以下命令。示例使用 `python3`；如果你的 Python 3.12 或更高版本解释器名称不同，请相应替换。先检查环境，再用合成数据检查源码规则和软件包收集工具，无需连接手机，也无需准备固件、SDK 或编译器。

```sh
python3 -B scripts/doctor.py quick
python3 -B -m unittest discover -s ports/fajita/tests -p 'test_public_tree.py' -v
python3 -B -m unittest discover -s ports/fajita/tests -p 'test_collect_packages.py' -v
python3 -B scripts/check-public-tree.py
```

在 Git 仓库中，检查器读取**暂存区**并报告[调试遗留文件](docs/development.zh-CN.md#调试结束后清理)，不会删除文件。在导出包中，检查器直接读取文件。完整主机测试、依赖和预期跳过项见[开发指南](docs/development.zh-CN.md)。Linux x86_64 上的[仅内核构建和主机测试](STATUS.zh-CN.md#linux-x86_64-主机验证)也已有记录。欢迎用中文或英文提交小范围改进，包括主机工具和测试。

## 使用真机前

请先阅读[真机边界](ports/fajita/README.zh-CN.md#真机边界)。目前适配已解锁、已配对的一加 6T。首次构建加 `--offline` 排除基带和 WLAN。临时 RAM 会话持续 2 至 30 分钟，可能影响引导元数据。[硬件指南](ports/fajita/hardware.zh-CN.md#被动扫描测试失败)记录了过去的 CrashDump 故障。遇到异常请停止。

符合条件的[日常 RAM 会话](ports/fajita/hardware.zh-CN.md#日常-ram-联网)统一使用包含蓝牙和 Wi-Fi 的镜像。ICD2 启动无需等待蜂窝注册。卡槽 1 有就绪的中国移动 USIM 时，[同一镜像](ports/fajita/hardware.zh-CN.md#wi-fi中国移动蜂窝数据和-volte)可提供 CMNET，网络选择由原版连接设置决定。适配层不发起测试请求，使用蜂窝数据仍可能计费。请等蜂窝账户上线后再打开[「信息」](ports/fajita/services.zh-CN.md#日常-ram-桌面短信)。发送短信可能产生费用，历史记录重启后丢失。重要通话和短信请使用其他手机。

[常驻安装](ports/fajita/resident.zh-CN.md)会覆盖现有系统的部分内容，须另行获得授权、核验备份并演练恢复。设置、应用数据库和 MyDocs 默认只保存在内存中。配对机可通过[数据持久化升级](ports/fajita/resident.zh-CN.md#数据持久化)复用已有的未加密 Harmattan 数据区，须明确授权。重要文件请另行备份。

## 分享修改

请遵守[社区行为准则](CODE_OF_CONDUCT.zh-CN.md)。分享前请阅读[源码与分发范围](LEGAL.zh-CN.md)、[来源声明](NOTICE)和[许可证](LICENSE)。私有输入、构建物、配对数据和原始报告都留在本地。敏感问题请按[私下报告指南](SECURITY.zh-CN.md)处理。
