# 需要社区协助的方向

[English](ROADMAP.md) · [当前支持情况](STATUS.zh-CN.md) · [贡献指南](CONTRIBUTING.zh-CN.md) · [源码地图](docs/architecture.zh-CN.md) · [单仓分层计划](docs/layering.zh-CN.md)

认领任务时，请点击任务旁的 Issue 链接，留言说明准备从哪一步开始。中英文共用同一组任务编号，GitHub 的 Issue 单独编号。若任务没有 Issue 链接，请先按任务编号搜索[已有 Issue](https://github.com/YZune/harmattan-native/issues)。尚无相关讨论时，可用[提案表单](https://github.com/YZune/harmattan-native/issues/new?template=proposal.yml)说明主机环境、第一步改动和能执行的检查。在 PR 中附上讨论链接。

想补一个 Python 测试可以从 **02** 开始，研究硬件服务可以选 **07** 或 **08**，希望[适配其他设备](docs/porting.zh-CN.md)可以选 **10**。研究类任务可以先交一份简短的源码分析。涉及私有输入或配对真机的检查由维护者协调。

## Linux 主机

Ubuntu arm64 和 macOS arm64 已构建出[字节一致的离线镜像](STATUS.zh-CN.md#如何理解验证结果)。[Ubuntu 26.10 x86_64](STATUS.zh-CN.md#linux-x86_64-主机验证)通过了仅内核构建和主机测试套件；完整离线桌面构建尚无匹配记录。

## 从小改动开始

03 适合作为首次贡献（`good first issue`），其他任务欢迎协助（`help wanted`）。下面三项都可以在没有手机和原始介质的情况下开始。

| 任务 | 从这里开始 | 首个 PR 可交付什么 |
| --- | --- | --- |
| 03 · 对照镜像清单与输入锁 | [输入清单](scripts/inputs.py)与[测试](ports/fajita/tests/test_inputs_cli.py) | 编写离线示例，用合成清单覆盖完全匹配、仅有更新版本和文件缺失三种情况。列出后两项差异，保留摘要检查和原输入锁。 |
| 05 · 定位缺失的 X11 依赖 | [Xvfb 测试程序](ports/fajita/tests/run_windows.py) | 模拟缺少一个 `pkg-config` 模块的情况，给出模块名并返回失败，输出不含异常堆栈或本地路径。补齐模块后验证原有 Xvfb 测试仍通过。 |
| 06 · 验证图形状态 | [Rust EGL 测试](adapters/graphics/egl/tests.rs)与 [C ABI 测试](ports/fajita/tests/test_egl_objects.py) | 复现一个上下文或表面的生命周期边界情况，检查其他上下文能否继续工作，用相同输入比较 C 和 Rust。 |

## 修改驱动前的研究

| 方向 | 首先要弄清的问题 | 希望提供的证据 |
| --- | --- | --- |
| 07 · [待机与唤醒](ports/fajita/linux739.zh-CN.md#传感器音频和-cpu-唤醒) · [Issue #6](https://github.com/YZune/harmattan-native/issues/6) | 不同显示状态下，哪些 PR1.3 任务或内核事件唤醒 CPU？ | 找到定时器或事件来源，设计亮屏、待机时钟可见和接近感应熄屏三种状态下的可比测量。 |
| 08 · [通话音频](ports/fajita/hardware.zh-CN.md#ram-中的-pr13-原版电话) | 后续实测已确认双向语音，早期测试中接通之初的语音为何较模糊？ | 追踪听筒路由和麦克风启动时序，设计主机测试和一次只改变一个条件的人工试听方案。[其他输出路径](ports/fajita/services.zh-CN.md#系统音频与扬声器)另行分析。 |
| 09 · [后置主摄](ports/fajita/desktop.zh-CN.md#后置主摄实验) | 暗场已拍出 JPEG，如何在光线充足时验证对焦和构图？ | 对比裁切后的取景、回看与完整照片。设计远近对焦、闪光照明检查和间歇黑屏复现步骤，保留提示框像素检查标准。 |
| 10 · [其他 SDM845 设备](docs/porting.zh-CN.md) · [Issue #5](https://github.com/YZune/harmattan-native/issues/5) | 哪些代码可与 fajita 共用，哪些仅适用于特定主板？ | 对比已公开的内核和设备树源码，列出面板、输入和电源差异。第一步只做源码分析。 |

## 已完成的工作

**02 · 测试软件包查找顺序。** [收集工具测试](ports/fajita/tests/test_collect_packages.py)现在会同时放置损坏的镜像副本和正确的扁平副本。收集会报告 `wrong SHA-256` 且不留下输出；只移除损坏文件后，它会从扁平副本成功完成收集，测试用的输入锁全程不变。此项关闭了 [Issue #2](https://github.com/YZune/harmattan-native/issues/2)。

**01 · 干净主机快速入门。** `ea57bac` 的全新导出在 Ubuntu 26.10 x86_64 和 Python 3.14.8 上通过了全部四条[离线快速入门命令](README.zh-CN.md#离线检查源码)；[Linux x86_64 主机记录](STATUS.zh-CN.md#linux-x86_64-主机验证)还覆盖了仅内核构建和完整公开主机测试。快速入门示例现使用 `python3`，并说明如何选择其他 Python 3.12 或更高版本解释器。此项关闭了 [Issue #1](https://github.com/YZune/harmattan-native/issues/1)。

**04 · Linux x86_64 内核构建。** 在 Ubuntu 26.10 x86_64 上，`cb46421` 的仅内核构建和完整主机测试套件均通过，并关闭了 [Issue #3](https://github.com/YZune/harmattan-native/issues/3)。构建输出 `Verified 7.3.9 kernel in build/bundle`；套件运行 1,107 项测试，按预期跳过六项原始介质测试。Linux x86_64 上的完整离线桌面构建另列。

**11 · Linux USB 串口选择。** [PR #20](https://github.com/YZune/harmattan-native/pull/20) 已关闭 [Issue #4](https://github.com/YZune/harmattan-native/issues/4)。[离线样例](docs/development.zh-CN.md#linux-usb-串口选择样例)可选出唯一匹配的串口，拒绝父设备不符、缺少串口子设备和多个匹配的情况。这组 L1 测试仅使用合成数据。USB 接收器和配对弹窗仍依赖 macOS，引导真机启动仍需 Apple Silicon Mac。

## 维护者确认支持前的检查

[统一日常版](STATUS.zh-CN.md#12-月-30-日统一日常版)已到达 `INIT_DONE`。下一步在同一镜像上验证真机无卡启动、Wi-Fi 关联、蓝牙配对和人工交互。[此前的相机、蜂窝通信和短信测试](STATUS.zh-CN.md#12-月-25-至-29-日专项结果)单独记录。完整 L4 验收须固定一个 7.3.9 候选版本，完成 [RAM 分组回放](ports/fajita/gles.zh-CN.md#739-合并专项)、连续四轮 Desktop、独立 Power 演练、受影响的应用与硬件检查以及镜像比对。常驻联网候选需单独核对相符的存储证据、明确的安装授权和人工实测结果。把确切版本及待验内容写入[状态页](STATUS.zh-CN.md)。路线图不授权拨打电话、发送短信、启动其他手机、重启旧试验或改动持久存储。
