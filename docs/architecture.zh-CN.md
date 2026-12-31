# 从 N9 桌面到一加 6T 屏幕

[English](architecture.md) · [支持情况](../STATUS.zh-CN.md) · [开发指南](development.zh-CN.md) · [6T 指南](../ports/fajita/README.zh-CN.md) · [单仓分层计划](layering.zh-CN.md)

6T 启动支持 AArch32 兼容模式的 64 位 Linux 内核。原版 ARM32 应用保留 PR1.3 的 glibc 和 Qt 4 环境，AArch64 辅助程序使用 musl。新 RAM 与常驻桌面、五项核心回放均采用原版 Upstart。性能采样和隔离诊断可以由不同的监督者启动同一套界面。复用证据前核对镜像清单和采集记录。

## 谁启动桌面

普通 RAM 启动时，[6T 板级进程](../ports/fajita/init.c)准备硬件与内存文件系统，控制会话时限并负责返回 fastboot。它在独立 PID 命名空间中运行 N9 的 ARM32 `/sbin/init`，使其成为该空间的 PID 1。[原版 Upstart](../ports/fajita/upstart.zh-CN.md) 管理系统与会话总线、模式与传感器服务、Xorg、合成器、输入法和 Home。

1. 原版 FIFO 读取器将 `VIDEO_END` 交给 Cell UI 启动任务。设备锁流程结束后，`group-networks` 启动 BlueZ 和 ICD2。
2. [日常版](../ports/fajita/hardware.zh-CN.md#日常-ram-联网)由板级进程加载一次共用无线驱动。Upstart 收到桌面请求和驱动就绪事件后启动 `wlancond`，系统总线按需激活 EAP。Rust 适配层向 SIM1、SSC 和 CSNet 提供基带状态。ICD2 启动无需等待蜂窝注册，按原版策略选择连接。离线体验也运行网络组任务，实体无线设备保持关闭。
3. 原版首启与应用任务决定何时显示桌面。`BASE_BOOT_DONE` 放行应用启动器。第三方应用组执行后，依次产生 `EXT_APPS_STARTED` 和 `INIT_DONE`。[启动完成与交互体验](../STATUS.zh-CN.md#12-月-30-日统一日常版)分别验收。

## 跟踪一次滑动

下图以窗口合成期间的一次滑动为例，先看输入事件如何交给手势处理程序，再看窗口内容如何送达屏幕。自行申请 [GLES 上下文](../ports/fajita/services.zh-CN.md#应用级-gles)的应用使用独立的工作进程。

```mermaid
flowchart TD
    touch["6T 触摸屏"] --> input["坐标转换与 Linux 输入"]
    replay["回放触点"] --> input
    input --> xorg["PR1.3 Xorg 与 mtev"]
    xorg -->|XInput| swipe["PR1.3 mcompositor 与诺基亚 Swipe"]
    xorg -->|XInput| apps["Home 和应用窗口"]
    apps -->|X pixmaps| swipe
    swipe --> egl["ARM32 EGL 和 GLES 客户端"]
    egl -->|图形命令| worker["AArch64 GLES 工作进程与 Mesa Freedreno"]
    worker -->|MIT-SHM| frame["合成后的 X 画面"]
    frame --> bridge["显示桥与上屏队列"]
    bridge --> panel["6T 屏幕"]
```

1. [触摸输入](../ports/fajita/scanout.zh-CN.md#触摸输入)将 1080 × 2340 面板上的触点映射到 480 × 854 的桌面。真人触摸和回放通过[同一坐标转换](../ports/fajita/swipe_input.h)和 [Linux 输入路径](../ports/fajita/panel_input.h)传递给原版 Xorg mtev 驱动。
2. [PR1.3 原版 mcompositor 和诺基亚 Swipe](../ports/fajita/mcompositor.zh-CN.md)决定手势何时开始、取消或完成。Home 和应用各自管理自己的窗口。保留原版阈值和时序。
3. [ARM32 EGL 客户端](../adapters/graphics/egl/lib.rs)与 [GLES 客户端](../adapters/graphics/gles-client.c)向 [AArch64 工作进程](../adapters/graphics/gles-worker.c)传递图形命令。工作进程使用 [Rust 状态管理及协议检查](../adapters/graphics/gles/lib.rs)和锁定版本的 Mesa。
4. [显示桥](../ports/fajita/bridge.c)读取合成后的 X 画面，旋转 854 × 480 画布，缩放至 1080 × 1922 并居中显示。沿[显示队列](../ports/fajita/scanout.zh-CN.md)追踪上屏过程。排查跳帧时，除起止画面外，还要检查进程归属、中间帧和时序。

## 如何定位修改点

| 问题 | 先读这里 | 相关主机测试 |
| --- | --- | --- |
| 哪些文件会进入镜像？ | [输入锁](guest-inputs.zh-CN.md) → [选取原始文件](../core/pr13/retail.py) → [构建](../ports/fajita/build.py) → [验证](../ports/fajita/verify.py) | [软件包收集](../ports/fajita/tests/test_collect_packages.py) |
| 哪些部分与主板有关？ | [内核构建器](../ports/fajita/build_linux739.py)、[板级检查](../ports/fajita/board.py)、[7.3.9 模式](../ports/fajita/linux739.py) | [主板](../ports/fajita/tests/test_board.py)、[内核](../ports/fajita/tests/test_linux739.py) |
| 谁向应用提供数据？ | [PID 1](../ports/fajita/init.c) → [会话启动](../ports/fajita/session.h) → [系统和会话总线](../ports/fajita/services.zh-CN.md#两条总线) | [消息总线](../ports/fajita/tests/test_message_bus.py)、[会话](../ports/fajita/tests/test_xsession.py) |
| 一帧画面在哪里延迟？ | [EGL/GLES](../ports/fajita/gles.zh-CN.md)、[动效回放](../ports/fajita/motion_replay.py)、[硬件性能监测](../ports/fajita/desktop.zh-CN.md#硬件性能监测) | [EGL](../ports/fajita/tests/test_egl_objects.py)、[动效](../ports/fajita/tests/test_motion.py) |
| 为什么不同模式的 Wi-Fi 行为不同？ | [WLAN 模式](../ports/fajita/hardware.zh-CN.md)、[原版连接服务](../ports/fajita/services.zh-CN.md#原版-wlan-连接路径) | [模式隔离](../ports/fajita/tests/test_wcn739.py) |
| 如何核对手机按预期返回？ | [配对启动器](../ports/fajita/paired_boot.py)、[接收器](../ports/fajita/receiver.py)、[常驻演练](../ports/fajita/rom.zh-CN.md) | [配对](../ports/fajita/tests/test_paired_boot.py)、[ROM](../ports/fajita/tests/test_rom.py) |
| Mac 如何导入媒体？ | [Mac 助手](../ports/fajita/mac/README.zh-CN.md)、[USB 通道](../ports/fajita/companion_link.py)、[MyDocs](../ports/fajita/mydocs.h) | [助手](../ports/fajita/tests/test_companion.py)、[MyDocs](../ports/fajita/tests/test_mydocs.py) |

## 适配新功能

先找到[原版启动任务、D-Bus 属主、插件和使用方](../ports/fajita/services.zh-CN.md#从设备往上查)。例如调节亮度时，从设置沿 MCE 追踪到面板。改动用户态适配器前先检查驱动。若确实缺少接口，记录调用方和缺失原因，限定所需的最小行为。保留原版应用、资源和策略。

共用的 [PR1.3 文件选取](../core/pr13/retail.py)、[屏幕坐标](../adapters/display/geometry.rs)、[触点和 mtev](../adapters/input/mod.rs)、[主机临时目录](../tools/host/host_work.py)与 [ARM32 启动代码](../common/armel/start-armel-libc.S)已独立于具体机型。6T 和 Ace 3 分别提供面板尺寸、硬件读写及启动配置。后续迁移顺序见[单仓分层计划](layering.zh-CN.md)，研究新主板可从[一加 6 和 6T 的对比](porting.zh-CN.md)开始。

[图形构建配置](../adapters/graphics/bridge.py)选择 GBM 或无窗口系统的 EGL pbuffer。两端都把 [ARM32 GLES 客户端](../adapters/graphics/gles-client.c)和 [EGL 窗口适配](../adapters/graphics/egl-window.c)链接到同一份私有 Rust 库。[工作进程](../adapters/graphics/gles-worker.c)共用命令分派和启动测试。[窗口生命周期](../adapters/graphics/backend.rs)由 Rust 管理。6T 的 Xorg 前缓冲交接仍由[机型绑定](../ports/fajita/screen_gbm.h)提供。
