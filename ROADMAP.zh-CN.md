# 需要社区协助的方向

[English](ROADMAP.md) · [当前支持情况](STATUS.zh-CN.md) · [贡献指南](CONTRIBUTING.zh-CN.md) · [源码地图](docs/architecture.zh-CN.md) · [单仓分层计划](docs/layering.zh-CN.md)

认领任务时，请点击任务旁的 Issue 链接，留言说明准备从哪一步开始。中英文共用同一组任务编号，GitHub 的 Issue 单独编号。若任务没有 Issue 链接，请先按任务编号搜索[已有 Issue](https://github.com/YZune/harmattan-native/issues)。尚无相关讨论时，可用[提案表单](https://github.com/YZune/harmattan-native/issues/new?template=proposal.yml)说明主机环境、第一步改动和能执行的检查。在 PR 中附上讨论链接。

想补一个 Python 测试可以从 **02** 开始，熟悉 Linux 可以选 **04** 或 **11**，研究硬件服务可以选 **07** 或 **08**，希望[适配其他设备](docs/porting.zh-CN.md)可以选 **10**。研究类任务可以先交一份简短的源码分析。涉及私有输入或配对真机的检查由维护者协调。

## Linux 主机

Ubuntu arm64 和 macOS arm64 已构建出[字节一致的离线镜像](STATUS.zh-CN.md#如何理解验证结果)。Linux x86_64 已锁定 LLVM 工具链，仍需实测构建。真机引导流程中的 USB 接收器和配对弹窗均依赖 macOS。

| 任务 | 从这里开始 | 首个 PR 可交付什么 |
| --- | --- | --- |
| 04 · 在 Linux x86_64 上复现构建 · [Issue #3](https://github.com/YZune/harmattan-native/issues/3) | [主机套件](docs/development.zh-CN.md#完整主机测试)和[内核构建](docs/build-from-scratch.zh-CN.md#2-构建离线-linux-739-内核包) | 记录发行版、架构、工具版本和跳过项。单独复现第一个平台相关失败，或报告内核包核验结果。桌面镜像构建结果另列。 |
| 11 · 在 Linux 上测试 USB 设备选择 · [Issue #4](https://github.com/YZune/harmattan-native/issues/4) | [接收器](ports/fajita/receiver.py)、[配对流程](scripts/start_phone.py)和[启动测试](ports/fajita/tests/test_start.py) | 用合成的 Linux USB 设备树验证串口属于预期的父设备，拒绝身份不符、缺少子设备或多个匹配的情况。只做设备识别，不打开串口，保留现有配对、双槽核对和启动流程。 |

## 从小改动开始

01–03 适合作为首次贡献（`good first issue`），其他任务欢迎协助（`help wanted`）。下面五项都可以在没有手机和原始介质的情况下开始。

| 任务 | 从这里开始 | 首个 PR 可交付什么 |
| --- | --- | --- |
| 01 · 在干净主机上验证快速入门 · [Issue #1](https://github.com/YZune/harmattan-native/issues/1) | [主机环境](docs/development.zh-CN.md)和[常见问题](docs/faq.zh-CN.md) | 用新导出的源码运行快速检查。记录主机环境和第一个容易误解的步骤，同步修正两种语言，并在另一个新目录复验。 |
| 02 · 测试软件包查找顺序 · [Issue #2](https://github.com/YZune/harmattan-native/issues/2) | [收集工具测试](ports/fajita/tests/test_collect_packages.py) | 在镜像目录放一个损坏的合成 APK，在扁平缓存中放正确副本。预期摘要检查失败且不生成输出。移除损坏文件后验证能选用正确副本。 |
| 03 · 对照镜像清单与输入锁 | [输入清单](scripts/inputs.py)与[测试](ports/fajita/tests/test_inputs_cli.py) | 编写离线示例，用合成清单覆盖完全匹配、仅有更新版本和文件缺失三种情况。列出后两项差异，保留摘要检查和原输入锁。 |
| 05 · 定位缺失的 X11 依赖 | [Xvfb 测试程序](ports/fajita/tests/run_windows.py) | 模拟缺少一个 `pkg-config` 模块的情况，给出模块名并返回失败，输出不含异常堆栈或本地路径。补齐模块后验证原有 Xvfb 测试仍通过。 |
| 06 · 验证图形状态 | [Rust EGL 测试](adapters/graphics/egl/tests.rs)与 [C ABI 测试](ports/fajita/tests/test_egl_objects.py) | 复现一个上下文或表面的生命周期边界情况，检查其他上下文能否继续工作，用相同输入比较 C 和 Rust。 |

## 修改驱动前的研究

| 方向 | 首先要弄清的问题 | 希望提供的证据 |
| --- | --- | --- |
| 07 · [待机与唤醒](ports/fajita/linux739.zh-CN.md#传感器音频和-cpu-唤醒) · [Issue #6](https://github.com/YZune/harmattan-native/issues/6) | 不同显示状态下，哪些 PR1.3 任务或内核事件唤醒 CPU？ | 找到定时器或事件来源，设计亮屏、待机时钟可见和接近感应熄屏三种状态下的可比测量。 |
| 08 · [音频](ports/fajita/services.zh-CN.md#系统音频与扬声器) | 选一条缺失的输出路径，找到它从哪里开始偏离原版策略。 | 追踪 PR1.3 客户端、PulseAudio 路由和设备端点。说明主机测试样例和仍需人工试听的内容。 |
| 09 · [相机与应用](ports/fajita/desktop.zh-CN.md#离线应用) | 原版客户端最先请求哪个接口？ | 指出一项缺失调用及其提供方，给出预期结果、失败用例和范围明确的适配方案。 |
| 10 · [其他 SDM845 设备](docs/porting.zh-CN.md) · [Issue #5](https://github.com/YZune/harmattan-native/issues/5) | 哪些代码可与 fajita 共用，哪些仅适用于特定主板？ | 对比已公开的内核和设备树源码，列出面板、输入和电源差异。第一步只做源码分析。 |

## 维护者确认支持前的检查

固定一个 7.3.9 候选版本，完成 [RAM 分组回放](ports/fajita/gles.zh-CN.md#739-合并专项)、连续四轮 Desktop、独立 Power 演练、受影响的应用与硬件检查以及镜像比对。常驻联网候选需单独核对相符的存储证据、明确的安装授权和人工实测结果。把确切版本及待验内容写入[状态页](STATUS.zh-CN.md)。路线图不授权启动其他手机、重启旧试验或改动持久存储。
