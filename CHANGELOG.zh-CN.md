# Harmattan Native 开发记录

[English](CHANGELOG.md) · [当前支持情况](STATUS.zh-CN.md) · [路线图](ROADMAP.zh-CN.md)

**开发者预览。** 这里选录重要的源码改动。具体测试配置请查阅[验证记录](STATUS.zh-CN.md#如何理解验证结果)。

## 2026-12-25

- 新增 Linux 7.3.9 通用[交互调度器](ports/fajita/desktop.zh-CN.md#linux-739-通用交互调度器)：基于 cgroup2 `ui`/`fg`/`apps`、`uclamp.min`、PM QoS（`1000 µs`）与 Adreno devfreq 下限实现按需加速，支持独立回滚与空闲/退出恢复、`_NET_WM_PID` 缓存失效刷新、`cold`/`resume`/`switch` 启动归因及严格 `GOV ` 回放校验；无按应用特调，未修改内核、电压或温控上限。9/9 严格配对 ABBA 对比（`55d616d` → `9a95a8e`）显示启动 flip P50 降低 35.1%、冷启动 flip P50 降低 21.8%、键盘稳定耗时降低 16.3%、超过 25 ms 的帧间隔减少 21.2%。冻结版本 `9a95a8e` 一次通过 23/23 轮 L4 验收（含连续 4 轮 Desktop 与独立 USB Power 演练）。

## 2026-12-24

- 调试版和常驻版桌面默认预装 N9 原版 [Terminal](ports/fajita/services.zh-CN.md#nokia-terminal)。构建时校验外部 `meego-terminal` 软件包。SSH 和开发者模式保持关闭。
- 新构建的一加 6T 镜像在 1× 桌面上默认使用[双线性面板缩放](ports/fajita/hardware.zh-CN.md#对照面板缩放算法)，可用 `--nearest` 对照最近邻。PR1.3 布局和触摸映射保持不变。离线 RAM 全套回放与 USB Power 演练均已通过。

## 2026-12-23

- 6T 构建改用上游 LLVM 和 LLD 22.1.8。[统一构建命令](scripts/fajita.py)可准备本地工具链，按模式核验输入，构建离线内核或桌面。仅指定 `--fetch` 时才下载公开输入。内核无需 APK，桌面使用的 [Linux 软件包](docs/guest-inputs.zh-CN.md#按构建模式准备输入)来自 Alpine 和 postmarketOS。
- 在 arm64 版 macOS 和 Ubuntu 上复现了相同的[离线桌面](docs/build-from-scratch.zh-CN.md#比较两次构建)。[验证记录](STATUS.zh-CN.md#如何理解验证结果)分别说明构建结果和配对 6T 上的传感器问题。
- 增加[本地输入核对](scripts/inputs.py)和工具链诊断。[新构建指南](docs/build-from-scratch.zh-CN.md)介绍从零构建和离线验证镜像的步骤。公开 CI 配置新增图形和 X11 检查（`48d6889`、`9c1d04a`）。
- 恢复对 PR1.3 原版 [Angry Birds Free with Magic](ports/fajita/services.zh-CN.md#angry-birds-free-with-magic) 的支持，为常驻联网候选接入原版设置。该候选仅完成离线核验（`e0302f3`）。
- 在配对 6T 上验证日常 RAM 的 Wi-Fi、原版设置和状态菜单（`16cbf55`、`9c82122`）。
- Linux 7.3.9 构建不再依赖 6.16.7 源码和内核 APK（`c7769dc`）。

## 2026-12-22

- 记录离线常驻桌面的人工实测（`160ce23`）。离线 RAM 版本 `c56ea8a` 通过 22 轮命名回放和一次独立的 Power 演练。
- 将上屏调度、GPU 完成跟踪及 ARM32 GLES 上下文和位置状态迁入 Rust（`6671437`、`9bead1c`）。

## 2026-12-17

- 增加配对使用的 [Mac 助手](ports/fajita/mac/README.zh-CN.md)，支持按需持久化 MyDocs 并由 PR1.3 Tracker 建立索引（`9e81257`、`65744ff`）。

## 2026-12-14

- 跑通原版 N9 `mcompositor` 和诺基亚 Swipe，统一日常交互和回放的桌面（`f3596bf`、`cc43167`）。

## 2026-12-12

- 导入独立的一加 6T RAM 移植，增加 Adreno 缩放、扬声器播放和离线启动选项（`19ea3aa`、`daa0e5a`）。
