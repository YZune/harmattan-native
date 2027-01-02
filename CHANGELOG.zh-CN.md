# Harmattan Native 开发记录

[English](CHANGELOG.md) · [当前支持情况](STATUS.zh-CN.md) · [路线图](ROADMAP.zh-CN.md)

**开发者预览。** 这里选录重要的源码改动。具体测试配置请查阅[验证记录](STATUS.zh-CN.md#如何理解验证结果)。

## 2027-01-02

- 在减法版 PR1.3 日常会话中启用手动 VoLTE 去电、听筒实时音量调节（`RX0 Digital Volume`）、CallUi 挂断及时关闭与异常重启（`Terminated` 信号与有界重启）、日常 OHM `resource.ini` 通话资源类回退，以及免提切换（`QUAT_MI2S_RX`，加载 `snd-soc-tfa98xx.ko` 时传入 `pcm_no_constraint=1`）（`683f709`）。
- 冻结源码 `bcb98ea93fa1`（`683f709`）通过[完整 23/23 离线 L4 验收](ports/fajita/gles.zh-CN.md#2027-年-1-月-2-日完整-l4-验收)（522 张画面、670 次回读、30,625 次翻页、4,019 秒设备耗时，23/23 冷重建一致，独立复审 `full_matrix_complete: true`）。

## 2027-01-01

- 新增[6T 减法版 PR1.3 常驻升级](ports/fajita/resident.zh-CN.md#减法版常驻升级)。常驻桌面沿用零售版 MCE 默认值和原版 ICD2 选网流程。[真机实测](STATUS.zh-CN.md#1-月-1-日减法常驻升级)确认蜂窝和 Wi-Fi 均能访问 HTTP 网页。
- 在 Ubuntu 26.10 x86_64 上，`cb46421` 的仅内核构建和完整主机测试套件通过。锁定 LLVM 22.1.8 构建输出 `Verified 7.3.9 kernel in build/bundle`；套件运行 1,107 项测试，按预期跳过六项原始介质测试。主机提供了 OpenSSL 3.0.13 工具，因为 OpenSSL 4.0 会加入 ML-DSA 配置项；Linux C 测试也为 glibc 补充了 `_GNU_SOURCE`。[主机指南](docs/development.zh-CN.md#完整主机测试)现已列出 `cpio`，[常见问题](docs/faq.zh-CN.md#主机检查为什么失败)记录了 OpenSSL 要求。Linux x86_64 上的完整桌面构建仍待验证。
- 一加 Ace 3 现报告 Android 17 构建 `PJE110_17.0.1.200(CN01)`，当前槽位为 B。传统 Fastboot 曾停止枚举，fastbootd 也拒绝 `fastboot boot`；向 B 槽刷入官方 Android 16 的 `abl` 和 `engineering_cdt` 后已恢复。离线[原厂与引导程序检查](ports/astonc/ram_report.py)接受已实测的 Android 16 和 17 状态，并分别核对其槽位、DTBO 序号与槽位标记。新的最小镜像、PR1.3 Xorg/QtGui 连续刷新镜像和 softpipe 桌面边缘回放镜像随后通过验证并返回 Fastboot，Adreno 740 与实体多指检查仍待执行。
- Ace 3 记录补充 Linux 主机采集、范围受限的 ACM udev 规则（含 ModemManager 端口忽略标记）和同端口核对；Linux 7.3.9 指南与常见问题补充 GitLab 标签移动时按锁定提交 `3910829c` 重建内核归档，以及较新 Linux 发行版补充锁定 LLVM 兼容库的方法。
- 新增经过测试的一加 Ace 3 [Linux 主机会话工具](ports/astonc/linux_session.py)。它在访问 USB 前校验镜像，只接受一台已授权设备，支持 Fastboot 和 Android 两种返回目标，仅在请求完全一致时发送一次桌面补充包，遇到被截断的串口行时重新对齐，校验已保存记录，并包含合成测试。新的最小探针会话已在 Android 17 / B 槽手机上通过验证并返回 Android。工具会二次读取 A/B 字段、核对 Android 与 Fastboot 槽位、检查返回后的 USB 路径，将 Android 重启和 Fastboot 命令绑定到已确认序列号，将串口重试绑定到已核验配件，在返回阶段等待未补齐的 ADB 身份字段而不是把已知冲突当作暂时状态，在 ADB 非就绪时也核对已知设备身份，拒绝返回非零退出码的 Fastboot `getvar` 结果和设备枚举结果，确认经典 Fastboot 的 `is-userspace=no`，并把失败恢复限制在已确认的原设备上。它在会话开始时固定解析后的镜像目录、重新核对启动镜像摘要、在更改设备状态前要求主机具备 `adb` 和 `fastboot` 并在设备状态变化前持有独占会话锁，将镜像标签原子登记到以仓库根目录为基准、跨会话保留的私有记录中；登记目录为符号链接时会拒绝且不修改目标权限，并在访问设备前验证登记目录的写入、遍历权限和实际可创建探测文件，因此并发会话、更换观测目录或工作目录都无法干扰或再次使用同一镜像，只读挂载也会提前失败。串口采集时限与正常返回等待分开，正常流程至少等待到启动尝试结束后 110 秒；正常返回重启与恢复流程共享同一次尝试状态，超时、中断或非零结果都不会再次发送重启命令，结果未知时只等待并记录设备实际状态；设备状态改变后收到 SIGHUP 或 SIGTERM 会执行受限恢复并以 128 加信号编号退出，切换前不发送设备命令。设备状态已改变后首次收到中断时会执行受限恢复，恢复期间的首次中断会延后处理，不重复发送重启请求，也不会提前结束 Android 返回确认窗口，而是记录实际结果后再携带原始故障向上传递中断。在首次观察到传统 Fastboot 前开始的恢复会等待仍在线的 Android 离线，或等待引导程序切换期限结束后再确认状态，并把 Android 查询失败或身份字段未齐视为未知而非离线；直接返回 Android 的确认期限也会被恢复流程沿用；串口重新对齐只允许发生在首份完整报告之前。恢复提示使用无缓冲写入，因此终端写入失败或解释器退出刷新失败不会掩盖原始错误或信号退出码。命令结束时使用本次会话已验证的清单。离线校验器会对从引导程序进入的会话按入口模式核对 `previous-bootloader.json`，无论最终返回哪个目标。
- Ace 3 主机会话控制层现在用同一套显式状态机处理正常执行、失败恢复和取消。阶段、命令尝试和期限由共享会话对象持有；Android 与 Fastboot 查询分别返回 `unknown`、`conflict`、`reconnecting`、`identifying`、`offline`、`booting`、`ready`、`absent`、`pending`、`wrong` 等明确观测结果，只有成功的空 ADB 列表或已确认的传统 Fastboot 才能证明旧 Android 已离开。恢复沿用已记录的期限，对已确认正在启动的原 Android 只建立一个有界确认窗口，不重发引导程序切换、RAM 启动或已记录的返回重启命令，并把失败阶段、原始错误或信号、采集状态、最终设备观测和命令尝试与 `recovery.json` 一同写入 `failure.json`。
- Ace 3 主机会话的每个阶段现在会在进入时保存一个绝对截止时间，正常等待、取消和恢复都基于同一个值计算剩余时间。ADB 引导程序切换命令的耗时计入切换预算；经 Fastboot 返回阶段保存 `max(进入时间 + BOOTLOADER_TIMEOUT, 启动结束时间 + RAM_RETURN_TIMEOUT)`。`wait_classic_fastboot` 与恢复使用相同的 Fastboot 观测结果，包括 USB 路径暂未出现的 `pending`。只有在 RAM 启动应答与配件确认都完成后才进入 `capture` 阶段；启动超时、中断或应答不合格时，失败阶段保留为 `request_ram`、采集状态为 `not_started`。
- Ace 3 主机会话切换现在会先准备期限和进入字段，最后才写入新阶段，因此在切换边界收到信号会保留上一个完整阶段；恢复入口会在缺失期限时补充有上限的备用期限。阻塞的 Fastboot 查询按剩余阶段时间限时，返回后重新核对时钟，迟到的 `ready` 不会触发 RAM 启动或返回重启。已确认的身份冲突会在会话和 `failure.json` 中保存为终止原因 `other_device`，后续观测不能重新授权设备命令。
- Ace 3 主机会话现在会把非超时的 Fastboot `unknown` 保存为终止原因 `unconfirmed`，把配件产品、序列号摘要或 USB 端口冲突保存为 `other_device`，恢复流程不能重新授权设备命令。经 Fastboot 返回时的槽位复核和返回重启受已保存的阶段期限约束；已开始的 Android 确认窗口会按剩余时间限制每次 ADB 设备枚举和 `getprop` 查询，并在查询前后重新核对期限。

## 2026-12-31

- 6T 冻结源码 `b63354528ad0` 通过[完整 L4 验收](ports/fajita/gles.zh-CN.md#2026-年-12-月-31-日完整-l4-验收)，含 22 轮离线 RAM 和独立 Power 演练。八轮核心回放均等到原版 PR1.3 Upstart 发出 `INIT_DONE` 后再开始。
- Desktop 回放通过首次阴影和 Qt 结束信号测量 [Maliit 原版滑入动画](ports/fajita/mcompositor.zh-CN.md#6t-冻结候选的正向滑入实测)。真机实测固定点最多提前 114.344 毫秒达到终值。

## 2026-12-30

- 6T 普通离线和日常 RAM 桌面改由 [PR1.3 原版 Upstart](ports/fajita/upstart.zh-CN.md) 启动。原版网络组启动 BlueZ 和 ICD2。应用启动器等到 `BASE_BOOT_DONE` 后放行，随后运行第三方应用组，由原版任务发出 `EXT_APPS_STARTED` 和 `INIT_DONE`。
- Linux 7.3.9 [日常镜像](ports/fajita/hardware.zh-CN.md#日常-ram-联网)统一包含 Wi-Fi、蓝牙和蜂窝数据。Rust 基带适配器向 SSC 和 CSNet 提供实时状态。ICD2 启动无需等待蜂窝注册。Upstart 管理 WLAN，系统总线按需激活 EAP。只有专用诊断会请求测试连接、访问测试页面。硬件包改用 Zstandard 压缩，大小和加载时间上限保持不变。
- [有卡真机](STATUS.zh-CN.md#12-月-30-日统一日常版)在开机后 55.35 秒到达 `INIT_DONE`。无卡路径已做软件测试，人工交互和完整 L4 验收仍待进行。
- [6T 常驻候选版](ports/fajita/hardware.zh-CN.md#常驻版联网)允许 Wi-Fi、蜂窝或蓝牙中的任一设备先请求共用驱动。日常 RAM 版和常驻版共用 MCE 默认配置，三个开关仍需在安装后实测。

## 2026-12-29

- 日常 RAM 镜像通过 Rust CSD 和 WMS 适配器将[原版 PR1.3「信息」](ports/fajita/services.zh-CN.md#日常-ram-桌面短信)接入 6T 基带。实网查询与两段合并后的回复已写入 Tracker 的同一会话。

## 2026-12-25

- 将 Linux 7.3.9 通用交互调度器、前台 cgroup 升降级策略与重试状态机（`FocusState`、`boost_focus_retries()`，`tests/boost.c` 注入模拟路径）、`_NET_WM_PID` 缓存/监听表与启动/触摸响应统计状态机迁入 `libfajita_scanout.a` 中的 `#![forbid(unsafe_code)]` `no_std` Rust 模块 [`ports/fajita/scanout/governor/`](ports/fajita/scanout/governor/mod.rs)，采用 `MaybeUninit<u8>` 输出缓冲 FFI、`boost_latency_us()` 统一延迟来源、避免被忽略触摸清除有效统计的取消门控、显式 `incomplete=` 未完成启动计数并限制 `boost_report.py` 仅归一化 `status/`。已通过 `check_gles.py --extended`（20 项 `scanout` Rust 测试）、`tests/windows.c` 编译检查、870 项主机测试（5 项跳过）及三个 6T 定向 RAM 回放（`desktop`、`motion`、`apps`，`err=0 off=0`，`incomplete=0`，Rust/Python P50 精确一致；仅 0 lux `EXIT sensor-check=7`）。Rust 重构版在 >0 lux 下的严格 L4 仍待补跑。
- 新增 Linux 7.3.9 通用[交互调度器](ports/fajita/desktop.zh-CN.md#linux-739-通用交互调度器)：基于 cgroup2 `ui`/`fg`/`apps`、`uclamp.min`、PM QoS（`1000 µs`）与 Adreno devfreq 下限实现按需加速，支持独立回滚与空闲/退出恢复、CPU 采样失败重置基线、覆盖 XID 复用的 `_NET_WM_PID` 缓存失效、仅静止点击触发的 `cold`/`resume`/`switch` 启动归因、绑定 `trace.bin` 的 `opening_calc` 淡入重叠例外、最近秩 P50 及严格 `boost_report.py`/`GOV ` 回放校验；无按应用特调，未修改内核、电压或温控上限。`3f422ef` 同口径 ABBA 对比（9/9 用例两侧启动计数完全一致，`appgl`/`services` 为 `n=0`，C/Python P50 精确一致）显示冷启动 flip P50 降低 33.5%（`364 → 242 ms`）、冷启动 settle P50 降低 19.4%（`759 → 612 ms`）、键盘稳定耗时降低 19.3%（`488 → 394 ms`）。早期 `9a95a8e` 在光照下通过 23/23 轮严格 L4；`3f422ef` 完成全部 23 轮 L4（`06-navigation_comms` 严格全通过，其余 22 轮仅因 0 lux 触发 `EXIT sensor-check=7`，只读离线复核除传感器外全部检查通过）。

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
