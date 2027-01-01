# 一加 Ace 3 · astonc

[English](README.md) · [移植指南](../../docs/porting.zh-CN.md) · [已支持的硬件](../../STATUS.zh-CN.md)

**一台国行 12 GB PJE110 已从内存临时启动 Linux 7.3.9 并进入原版 PR1.3 桌面。** Xorg 和 QtGui 已在 AA551 上显示画面。机主从计算器边缘滑回了桌面，S3910、原版 mtev、mcompositor 和 Nokia Swipe 均参与了这次操作。这次 softpipe 实测能看到明显跳帧。随后两次 Adreno 740 真机回放均通过原版桌面和边缘返回检查。各轮桌面测试都直接回到引导程序 Fastboot，两槽状态不变。

**当前启动路径 · 2027-01-01。** 同一台 PJE110 现运行 Android 17 构建 `PJE110_17.0.1.200(CN01)`，当前槽位为 B。向 B 槽刷入官方 Android 16 的 `abl` 和 `engineering_cdt` 后，传统 Fastboot 已恢复枚举，并已运行三个新的 Linux 7.3.9 内存镜像，三轮均返回 Fastboot。A 槽仍标记为不可引导。

当前支持的机型仍只有一加 6T。两台手机的镜像、配对记录和启动流程互相独立。`sh start` 和 `scripts/fajita.py` 均不适用于 Ace 3。

## 真机临时启动 · 2026-12-27

一次性 `fastboot boot` 请求使用 Android v4 格式镜像。没有刷写分区、切槽或标记启动成功。发出启动请求约 2.8 秒后，Mac 读到 USB 自检摘要。Mac 在原接口重新插线后从 ACM 串口收到两条逐字节一致的报告，设备描述符中的自检摘要与报告吻合。

| 检查项 | 这台手机上的结果 |
| --- | --- |
| 运行中的内核 | `7.3.9-astonc-ram`，4 KiB 页，CPU 0–7 在线，`aarch32_el0=0-2,5-6` |
| 原生执行 | [ARM64](../fajita/arm64.S) 进程成功执行 [ARMv7](../fajita/armv7.S) 程序，两段输出和退出码均符合预期。成功创建并删除 4 KiB 私有 SysV 共享内存段。 |
| 引导程序传入的内存 | 8 条 `reg` 记录（含一个零长度占位项）逐字节匹配 `_12G`。43 个非空固定保留区的地址、大小和 `no-map` 标志与两个 23801 公开示例全部一致。39 个原本标有 `no-map`，FDT 头部地址保留表为空。 |
| 主屏选择 | 启动参数和 Iris 主屏属性均包含 AA551。主屏点亮配置实际引用 Iris7P 的 AA551 P 3 A0004 节点。该面板有 1264 × 2780 的 DSC 命令模式。 |
| 自动返回 | 用户空间观察 75 秒后请求重启。根据三次原厂系统运行时长推算，约在引导程序应答后 81.4 秒启动原厂内核。机主解锁重连后，ADB 确认 A 槽、原厂构建和硬件观测均与启动前一致。 |

前三次试验只有引导程序应答和返回记录。启用 PSCI CPU 空闲电源域并恢复默认设备依赖顺序后，第四次读到自检通过标志，第五次收到完整串口报告。没有故障栈可将之前的失败归因于某一项改动。

**主机模拟。** 无磁盘的 QEMU ARM64 虚拟机使用虚拟板和串口控制台。载入与真机逐字节一致的内存盘后，虚拟机在 75.8 秒后重启。传入不兼容的设备树时，内核在启动 PID 1 前复位。另一次让 PID 1 一直休眠，不调用重启，内核计时器在 105.7 秒后复位。两条备用路径仅在虚拟机验证。

## 原版 PR1.3 与 AA551 · 2026-12-27

**先单独验证运行库。** 7.3.9 在这台手机上以非特权用户原生执行 [ARM32 探针](../fajita/qt-smoke.c)。[原版加载器](pr13.rs)的 `--verify` 和 `--list` 验证了 ELF 与依赖路径。直接运行 libc 报告 glibc 2.10.1。探针通过解释器正常启动，读出 4 字节指针和 QtCore 4.7.4，创建并回收工作线程，进入 Qt 事件循环。120 毫秒定时器实测 120 毫秒，进程返回 0。Mac 收到两条相同报告。原厂 Android 返回 A 槽。首次运行库测试到 QtCore 为止。

**再单独验证内屏。** 两次初测都未创建设备 `/dev/dri/card0`。第二次捕获到 SM8550 显示数据流 `0x1c00` 的地址转换错误。只在启用内屏的临时构建中回移 [Linux IOMMU 修复 aa7466a0f119](https://git.kernel.org/iommu/c/aa7466a0f119)。引导画面沿用启动时的地址映射，MSM 接管后改用自己的分页域。其他设备沿用严格的 DMA 映射策略。[Rust 探针](aa551.rs)先核对 SMMU、显示设备组与分页域，再用 CPU 绘制单帧红、绿、蓝、白竖条。图案仅用于显示诊断。控制器的回读值和人的观察分开记录。

**显示初始化。** 内置的显示驱动可能早于显示电源域就绪。诊断镜像由 PID 1 确认时钟、互连、SMMU 和原版运行库准备就绪后，再请求探测显示设备。AA551 显示桥一度缺少创建状态的回调，导致初始化无法继续。[镜像校验器](ram_image.py)会将成品中创建、复制、销毁状态的回调与 MSM DSI 桥逐项比对。显示专用配置使用 `msm.separate_gpu_kms=1`。打开 KMS 设备时直接创建文件上下文，不请求 Adreno 固件。校验器也会核实显示驱动与组合驱动各自的打开回调。

**可见画面。** 启动请求发出约 5.5 秒后，Mac 收到两份相同报告。显示控制器读回的帧缓冲区和请求一致，模式为 1264 × 2780。面板驱动选择了 60 Hz 指令。机主独立确认画面稳定，从左至右为红、绿、蓝、白四条竖条。约 99 秒后手机自动回到引导程序 Fastboot，两槽状态不变。移除临时内核追踪后复测，约 5.2 秒收到两份一致的成功报告，约 98.5 秒回到 Fastboot。这次复测只记录设备回报。两轮显示的内容都是静态测试图，实际刷新率、触控和原版 PR1.3 桌面需要单独验证。

## Xorg、QtGui 和单指输入 · 2026-12-27 至 28 日

**先验证显示。** 原版 Xorg 1.9.5 和使用 QtGui 4.7.4 的测试客户端分别以 ARM32 进程运行。客户端解码 N9 原版《Blue lights》壁纸，从 X 根窗口回读完整的 854 × 480 像素。RGB32 校验值与虚拟机一致。机主确认 AA551 上的竖屏画面居中、稳定。手机用时约 100.3 秒回到引导程序 Fastboot。

**再验证真机触控。** 首轮识别到了 S3910，但机主错过了操作窗口。两份报告都记录了零帧输入，未通过验收。新镜像增加了触控中断计数和就绪提示。机主确认滑动、轻点并有额外触摸。约 20.8 秒后，Mac 收到两份相同的报告。手机用时约 96.8 秒回到 Fastboot。活动槽位、两槽标志及重试次数均未改变，未刷写任何分区。

| 真机观测项 | 结果 |
| --- | --- |
| 观察期内 S3910 的中断增量 | 256 次 |
| 物理 evdev 输入帧 | 218 帧，同时最多 1 个触点 |
| 转发给 mtev 的事件 | 按下 4 次、移动 180 次、抬起 4 次 |
| Qt 收到的自发鼠标事件 | 按下 4 次、移动 184 次、抬起 4 次 |
| 转换后坐标与 Qt 坐标的最大偏差 | 0 个逻辑像素 |
| 滑动时沿单轴的最大位移 | 279 个逻辑像素 |

Qt 可能重复报告同一位置，也可能合并移动事件。[比对逻辑](routing.rs)逐次核对每次按下、抬起的位置和中间坐标的先后顺序。这里的偏差只衡量坐标转换结果与 Qt 收到的坐标是否一致。测试时壁纸保持静止。触控面板的物理精度、真机多指操作、实际刷新率和 GPU 加速都需要单独验证。

**主机模拟。** 另用无磁盘的 ARM64 虚拟机向原版 Xorg、mtev 和 QtGui 发送 28 帧合成输入，Qt 收到两次按下和两次抬起。改变根窗口校验值后，显示检查按预期失败。实体触控配置不含输入回放程序。

另外两轮模拟覆盖了黑边和并发触点。四次只落在黑边内的轻点均未触发 Qt 按下事件。从上下黑边分别滑入画面时，起点落在 X 根窗口对应的两个角上。槽位 0 和 9 同时活动时，主指针的事件送达 Qt。三轮模拟的坐标偏差均为零。Qt 端只核对主指针。

## 连续刷新与原版桌面 · 2026-12-28

**AA551 连续翻页。** PR1.3 的 Qt `QMovie` 在 N9 壁纸上播放原版地图校准 GIF。[读取程序](xroot.rs)获取 X 根窗口画面。[显示适配层](flip.rs)只向未显示的 XRGB8888 页面绘制，核对 DRM 翻页事件、垂直消隐顺序和当前 CRTC 后再读回显示页。[动画检查](live.rs)逐步跟踪 35 个帧位置，其中有两处画面相同。每次翻页都将变化区域与 X 根窗口比对。

真机连续完成 438 次翻页，首尾事件间隔 34.949 秒，没有跳帧或乱序。素材每帧标称 80 毫秒，实测最长间隔 90 毫秒。这里测得的是动画节奏。面板指令选择了 60 Hz，是否存在肉眼可见的撕裂或闪烁、屏幕实际刷新频率仍需独立确认。

**原版桌面。** 另一次内存启动在发出请求 13.116 秒后进入中文 Blanco 应用列表。[会话检查](session.rs)确认同一进程内有原版 `mcompositor`、`libmcompositor.so.1`、QtOpenGL 和诺基亚的 `libnokiaswipeextension.so`，还核对了 X11 两项管理权、前台窗口、桌面进程、mtev、mthemedaemon、GConf、两个 D-Bus 实例与独立的 EGL/GLES 渲染进程。Mac 收到两份一致报告。[当前显示页回读](pages.rs)的 409,920 个逻辑像素中心全部与 X 根窗口一致。Mac 另将 480 × 854 的 RGB 画面与 ARM 虚拟机独立采集的参考图逐像素比较，完全一致。手机在 100.28 秒后回到引导程序 Fastboot，两槽状态不变。

原版 `meegotouchhome` 使用原有图标、字体和中文标签绘制 21 个应用入口。尚未运行 sysuid，顶部状态栏区域留空。日历图标使用随包提供的默认日期。多数应用和启动服务尚未载入。[ARM32 客户端](../../adapters/graphics/egl-window.c)把原版合成器的 GLES 调用交给 [ARM64 渲染进程](../../adapters/graphics/gles-worker.c)。基准配置用 Mesa 25.2.7 softpipe 在 CPU 上渲染，[Rust 适配层](../../adapters/graphics/readback.rs)转换 pbuffer 的扫描行顺序和颜色通道。该配置不启用 Adreno。

**边缘手势。** 无磁盘虚拟机通过 mtev 模拟从左边缘拖动，采集到原版计算器的三个不同中间位置，返回后桌面与初始画面完全一致。手动测试在独立线程[读入 S3910 事件](direct.rs)，手势由原版应用和 Nokia Swipe 处理。[桌面检查](scene.rs)对照原版交换帧、X 根窗口和当前显示页的 37 × 36 采样网格，完整核对计算器和桌面两个端点。至少两个不同中间位移，并且接触完整、产生中断，才能确认边缘返回可用。[完整动画和时序验收](../fajita/mcompositor.zh-CN.md#通过条件)另行进行。

**真机边缘返回。** 首次独立回放抓到 8 个不同的中间位置，随后原版桌面整帧恢复。另一次手动测试中，机主看到计算器跟手移动，但有明显跳帧，没有闪黑，松手后回到桌面。从串口补收的四份一致报告中核对到 1 次按下、285 次移动、1 次抬起和 24 个不同的中间位置。该轮 RGB 回读不全，未通过完整采集检查。随后一轮未压缩的自动回放在回传中超时。两次失败记录均予保留。

**录像基准。** 新一轮独立回放沿用 700 毫秒的滑动轨迹，缓存缩放后的扫描行，将 AArch64 softpipe 渲染进程放在 CPU 7 上，等动画结束后再压缩回传。从计算器到桌面的 28 个页面按顺序完整送达，保留了原始 KMS 时间戳。9 个不同的中间位置跨度为 806 毫秒，相邻位置的显示间隔中位数为 100 毫秒，最长 123 毫秒。旋转和缩放的耗时中位数为 5.2 毫秒。边缘返回功能已跑通，仍有明显跳帧。桌面全部逻辑像素中心再次匹配，手机在 93.91 秒后直接回到引导程序 Fastboot。

### 离线检查 Adreno 740 工作进程

将 `FREEDRENO` 指向已核验的 Mesa 25.2.7 Freedreno 构建目录 `install/usr`。可复用 6T 构建的相同前缀。使用项目默认的 LLVM、Rust 1.100.1、AArch64 musl 目标和本地 Mesa 输入，也可以用 `--llvm`、`--rustc`、`--inputs` 指定路径。此检查无需原版介质、手机或固件。

```sh
python3.12 -B ports/astonc/gpu.py --mesa "$FREEDRENO"
```

[离线检查](gpu.py)核对驱动、头文件及加载器摘要，使用[共用构建配置](../../adapters/graphics/bridge.py)交叉链接 FD740 工作进程，检查 ELF 依赖和 GBM 窗口调用后输出摘要。临时产物随检查结束清理。该命令不生成镜像，不访问 USB。它无法验证 GPU 固件加载、渲染节点或实际画面。省略 `--adreno` 时，`ram.py --desktop` 只接受已锁定的 softpipe 文件。镜像清单记录所选后端及共用源码摘要。旧镜像请使用匹配版本的核验工具。

### 构建 Adreno 740 临时启动镜像

使用新的输出目录和下文所述的原版 PR1.3 文件系统及头文件。将 [linux-firmware](https://kernel.googlesource.com/pub/scm/linux/kernel/git/firmware/linux-firmware/+/30979b116b5c5857b72c4332db8db0ff1ca2dc08) 的 `a740_sqe.fw`、`gmu_gen70200.bin` 和 [OPLUS 签名的 `a740_zap.mbn`](https://github.com/TheMuppets/proprietary_vendor_oneplus_sm8550-common/blob/f5bb9eb92847df50c0338f15ee331b841d17dce7/proprietary/vendor/firmware/a740_zap.mbn) 放在本机同一个 `$FIRMWARE` 目录下。[输入检查](adreno.py)锁定三份文件的摘要。此机未能通过通用版 ZAP 的认证。固件和镜像只在本地保留。

```sh
python3.12 -B ports/astonc/gpu.py --build-mesa artifacts/astonc-fd740-01
python3.12 -B ports/astonc/ram.py --rootfs "$ROOTFS" --panel --return-fastboot \
  --xorg --headers "$HEADERS" --edge-replay --desktop artifacts/astonc-fd740-01 \
  --adreno "$FIRMWARE" --out artifacts/astonc-gpu-01
python3.12 -B ports/astonc/verify.py artifacts/astonc-gpu-01 --rootfs "$ROOTFS"
```

以上命令只做离线构建和核验。上机需另开已配对的 RAM 会话。[内核配置](adreno.py)启用 GPUCC、GMU、Adreno SMMU 和 devfreq 降频支持。构建时在 Linux 探测入口加一处限制，等 PID 1 核对返回目标并完成 AA551 模式设置后才允许它请求绑定。[Rust 适配层](adreno.rs)核对驱动、设备号和 MSM 芯片 ID `0x43050a01`。只有渲染进程继承渲染节点描述符。必须报告 `FD740` 并通过测试帧检查后才能进入桌面。GBM 走线性复制，关闭 Xorg 缓冲区共享。

上机使用 Ace 3 专用的 Mesa 构建。此机默认的采样器截断了插值后的纹理坐标，部分边缘颜色相差一到两个色阶。[构建脚本](gpu.py)仅对 A7xx 采用就近舍入，平局时取偶数。保留 6T 的库、原版合成器、手势阈值、动画时长和参考像素。

### Adreno 740 真机结果 · 2026-12-28

两次独立构建的 Linux 7.3.9 临时镜像均通过了 `verify.py` 的镜像、原版文件系统和配套 `--run` 记录核验。两轮都先验证 MSM 节点和 FD740 测试帧，再核对原版 PR1.3 Xorg、加载 Nokia Swipe 的 mcompositor、meegotouchhome 和计算器。完整桌面 RGB 读回与软件基准逐字节相同，计算器和返回后的桌面也通过了全部逻辑像素检查。手机分别在 98.16 秒和 96.50 秒后直接回到引导程序 Fastboot，两槽状态不变。

三轮均在同一台手机上运行[相同的 700 毫秒 mtev 回放](tests/edge.rs)。[主机](edge_report.py)逐页还原 XRGB，核对两个端点及合成器交换帧采样。间隔取自 KMS 翻页时间戳，只统计原版应用相邻的不同中间位置。跨度从第一个中间位置算到最后一个，包含松手后继续移动的时间。

| 渲染器 | 页面数 | 中间位置数 | 跨度（毫秒） | 间隔中位数（毫秒） | 最长间隔（毫秒） | 超过 50 毫秒的间隔 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| softpipe | 28 | 9 | 806.0 | 100.1 | 123.4 | 8 / 8 |
| FD740 · 1 | 52 | 49 | 827.7 | 15.0 | 40.4 | 0 / 48 |
| FD740 · 2 | 53 | 50 | 867.3 | 20.4 | 37.1 | 0 / 49 |

两轮 GPU 位移均持续向前，各有一次间隔超过 33.33 毫秒。仍无法认定稳定 60 帧、屏幕实际发光时序、实体触控延迟或完整动效验收通过。X 根窗口读回、旋转和缩放仍由 CPU 处理。

此前失败记录单独保留。跳过尚未呈现的根窗口时可能沿用错误的校验值，[采集端](scene.rs)现将已显示的像素和校验值一起缓存。第一轮快速回放耗尽了 64 页容量，FD740 已扩至 96 页，溢出仍判失败。精简内核还曾导致 MSM 注册降频设备失败，启用 `DEVFREQ_THERMAL` 后通过原有 DRM 检查。尚未验证持续负载下的温控表现。

**独立手测。** FD740 配合实体 S3910 触控、原版 mtev 和 Nokia Swipe，机主确认拖动计算器时滑动流畅、跟手。手机记录到 32 个中间位置，跨度 499 毫秒，最长 KMS 间隔 34.1 毫秒。返回原版桌面成功，桌面 RGB 读回与参考图一致。这些间隔不能用来计算触控到画面显示的延迟。

回到桌面后的长时间手测未通过完整核验。连续接受 422 次翻页后，下一次当前帧缓冲区检查通过，但[翻页事件检查](flip.rs)未通过（桌面阶段 45，错误 1015）。报告未指明具体不匹配的字段。此次失败与前两轮自动回放通过的结果分别保留。延长操作窗口和增加触控上报容量仅用于本次手测，常规镜像的时限不变。

### 返回桌面后的 DRM 重复事件

Linux 7.3.9 的 MSM DPU 通过 `drm_crtc_send_vblank_event()` 完成翻页。该函数读取最近一次垂直消隐的序号和时间戳，两次不同提交可能拿到相同的一对值。[Rust 显示适配层](flip.rs)现可区分两者同时重复（阶段 45，错误 1511）、倒退、事件头错误、提交编号错误、CRTC 错误和微秒字段越界。旧手测的 1015 报告无法追溯具体字段。

从第二次翻页起，提交前用 `DRM_IOCTL_WAIT_VBLANK` 绝对等待上一次通过检查的序号加一，处理 32 位回绕。等待使用 DRM 资源列表中的实际通道下标，翻页使用 CRTC 对象 ID。若绘制期间序号已前进，等待立即返回。等待失败或返回过期序号时，桌面在阶段 49 停止。只有翻页事件和当前显示页都通过检查才会更新计数。

两种专项镜像都在计算器正常回到桌面后追加最长 19 秒的负载。每次重绘桌面并逐像素核对时通过 708 次翻页。在画面不变时复用已核对的两个桌面缓冲区，对额外翻页抽样读回，第 98 次翻页触发 1511。全程没有打开设置，提交编号、CRTC 和当前帧缓冲区均正确。启用等待后，相同的密集提交通过 1,876 次翻页。次数包含桌面与滑动阶段。额外提交只用于专项镜像，无法据此推断面板实际刷新率。

### 第二阶段真机复核

两份新建的临时镜像均来自写入验收记录前的源码树 `49a9921b8e74`，使用常规 700 毫秒回放，无额外翻页。分别用原版文件系统和对应运行记录执行 `verify.py`，均通过。FD740 测试帧正确，[进程与动态库检查](session.rs)确认原版 PR1.3 Xorg 加载 mtev、mcompositor 加载 Nokia Swipe，原版桌面和计算器均在运行。桌面载荷和完整桌面 RGB 读回与迁移前的 GPU 基准逐字节相同。两个端点像素均通过核对，中间位移持续向前。

| 轮次 | 翻页数 | 回放页数 | 中间位置数 | 跨度（毫秒） | 间隔中位数（毫秒） | 最长间隔（毫秒） | 超过 50 毫秒的间隔 | 返回 Fastboot（秒） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 101 | 50 | 48 | 846.7 | 17.6 | 34.5 | 0 / 47 | 98.12 |
| 2 | 102 | 50 | 48 | 875.0 | 19.5 | 51.4 | 1 / 47 | 96.16 |

第二轮前两个中间位置间隔 51.4 毫秒。后一页 CPU 绘制耗时 22.8 毫秒，等待和翻页共耗时 1.0 毫秒。该样本计入结果，尚未验证稳定 60 帧。两次返回时两槽状态均未改变。此次定向验收覆盖 Ace 3 自动滑动和翻页顺序。此前机主手测单独记录，本轮未重复长时间实体操作。

## 复现主机检查

在仓库根目录执行。前两条命令只需要 Python 3.12 或更新版本。信息采集脚本默认仅显示计划，不调用 ADB。

```sh
python3.12 -B -m unittest discover -s ports/astonc/tests -v
python3.12 -B ports/astonc/survey.py
```

试编使用[锁定的 7.3.9 源码和主机工具](../fajita/linux739.zh-CN.md#离线复现)。默认目录分别为 `extracted/quickstart/inputs/kernel` 和 `extracted/quickstart/tools`。可通过 `--inputs` 和 `--tools` 指定其他位置。工具目录下应有 `llvm/bin` 和 `make-4.4.1/make`。macOS 上 `--openssl` 的默认路径为 `/opt/homebrew/opt/openssl@3`。

用 `--source` 指向 [Quiet-of-far/aston-mainline 的 7bea433ed7af 版本](https://github.com/Quiet-of-far/aston-mainline/tree/7bea433ed7afb882038233bc6bc161357e9fabf8)本地源码树，也可以按原有相对路径将 [SOURCES](reference.py) 中的八个文件放入 `downloads/public/astonc-7bea433ed7af/`。保留上游署名和许可声明。检查全程离线，无需 N9 原版介质、手机固件或 Android SDK。

```sh
python3.12 -B ports/astonc/check.py
python3.12 -B scripts/scratch.py check
```

[check.py](check.py) 校验 SHA-256，在托管临时目录里解压内核并应用两份稳定版增量补丁，未叠加 6T 板级改动。它核对 ARM64 最终配置，编译三份裁剪后的设备树和包括两种 ELF 加载器在内的 17 个目标文件，并检查合并链接后的触控驱动。退出时清理临时文件。试编只验证选定接口，不生成启动镜像、完整链接的内核或可安装模块。

## 离线构建内存诊断镜像

除前述内核输入和工具外，还需要 Rust 1.100.1 和 `aarch64-unknown-linux-musl` 标准库。默认使用 `local/rust-1.100.1/bin/rustc`，可用 `--rustc` 指定其他安装位置。每次构建都使用新目录。每份镜像都有独立的运行标识，和清单一起私下保留。

```sh
python3.12 -B ports/astonc/ram.py --out artifacts/astonc-probe-01
python3.12 -B ports/astonc/verify.py artifacts/astonc-probe-01
python3.12 -B scripts/scratch.py check
```

- [ram.py](ram.py) 用锁定的 7.3.9 基线构建 4 KiB 页 ARM64 内核，移除沿用的 SDM845 加载偏移，编译裁剪后的板级模板并核对 USB 电源与时钟路径。RPMh 控制器依赖 PSCI 的 CPU 簇电源域。所有配置均关闭块设备、可加载模块、IP 网络、无线、远程处理器和 USB 主机模式。显示、触控和 Adreno 默认关闭。
- [handoff.rs](handoff.rs) 读取引导程序在内存中传入的设备树，只编辑独立的板级模板。[platform.h](platform.h) 在 Linux 扫描物理内存前接入模板。内核强制使用内置启动参数和内存盘，不沿用厂商树中的驱动绑定、外部启动参数或外部初始化程序。若早期校验失败，立即进入 PSCI 复位流程。内核计时器可用后另有 105 秒复位保护。若在保护机制生效前卡死，仍可能需要人工重启。
- [init.rs](init.rs) 只挂载虚拟文件系统，读取运行中的内核版本、页大小与 CPU 集合，执行两个 ELF 探针，检查私有 SysV 共享内存段，再用 USB ACM 串口回传固定格式报告。没有命令行、指令接收或 USB 网络。观察时间结束后请求重启到构建时指定的目标。
- [verify.py](verify.py) 校验 [Android v4 容器](https://source.android.com/docs/core/architecture/bootloader/boot-image-header)、Linux 头、内嵌配置、设备树与内存盘的实际位置、静态 ELF 头和源码、成品摘要。基础版只包含两个汇编探针和 PID 1。可选的 PR1.3 版本还核对 ARM32 动态探针和原版依赖。校验应使用与构建匹配的源码。仅使用可信的本地构建，清单用于检查一致性。
- [ram_report.py](ram_report.py) 核对原厂系统、引导程序、USB 物理接口和本次启动标记，只接受对应设备下唯一的 ACM 串口。必须收到两组完整且一致的摘要与详细报告。引导程序应答和重启用时均不足以证明内核正常运行。

上述命令不接触手机。真机流程针对已核对身份的设备单独发出一次性启动请求。请勿在 Ace 3 上运行 6T 工具，不要假定 B 槽能够恢复系统，勿将这些镜像写入分区。

已有对应私有记录时，可在校验命令后追加 `--run <记录目录>`。返回 Android 时，该目录中应有启动前后的 `android.json` 和 `return.json`、供电状态 `power.json`、引导程序应答 `ack.json`、两次槽位查询 `bootloader.json`、一次性镜像记录 `used.json`、USB 标识摘要和产品名 `descriptor.json`、两条报告的核对结果 `report.json`，以及会话入口、同端口检查和返回/调查结果 `start.json`。若从 Fastboot 开始，目录中还需有 `previous-bootloader.json`；两种返回目标都会核对这份记录及其槽位。校验器从已解析的数值重建报文并比对现场摘要，同时对照两份公开示例的保留区摘要。计算方式为将每个地址和长度编码为大端 64 位整数，后接一字节 `no-map` 标志，按记录排序并串接后计算 SHA-256。离线复核只检查保存的证据是否一致。

## 原版 Xorg 和 QtGui

在启用 PR1.3 的构建命令后追加 `--panel --return-fastboot --xorg --headers <SDK头文件目录>`。用 [sdk_headers.py](../fajita/sdk_headers.py) 从已核验的离线 SDK 恢复完整头文件。内核输入目录旁需有已锁定的 `xorg/` 与 `packages/` 目录。图形配置启用本地 Unix 套接字，保留 32 MiB 镜像上限。校验器会比对内置的 gzip 内存盘、独立归档及 v4 容器中的两份载荷。

[构建脚本](gui.py)读取原版 Xorg 1.9.5、XKB 规则、xkbcomp、QtGui 4.7.4 和 JPEG 插件，并复用已锁定的 Xorg 内存显示驱动。QtGui 仅在链接器的临时输入中修正节头，运行时库与原厂文件逐字节相同。Xorg 通过 `popen` 请求编译默认键盘映射，`/bin/sh` 指向只接受该固定请求的启动程序，不解析其他命令。

[ARM 测试客户端](qt-gui.cpp)在原版 QLabel 中显示 N9 的《Blue lights》壁纸，通过 Qt 回读 X 根窗口。[Rust 适配层](gui.rs)核对两个进程的身份、执行映射、服务端版本、XInput 扩展、24 位色深、窗口尺寸与 854 × 480 的全部 RGB32 像素，然后才申请显示。机身竖置时画面等比居中，上下留黑。真人需另行确认可见性。此项测试未启动窗口管理器、Nokia Swipe 或桌面。

### 加入 S3910 触控

每次构建都使用新的输出目录。将 `ROOTFS` 设为已锁定的原版 `retail-rootfs.ext4`，将 `HEADERS` 设为 SDK 工具恢复的头文件目录。以下命令只在主机离线运行。真机先确认第一份镜像能显示 Qt 窗口，再测试第二份镜像。

```sh
python3.12 -B ports/fajita/sdk_headers.py --check "$HEADERS"
python3.12 -B ports/astonc/ram.py --rootfs "$ROOTFS" --panel --return-fastboot \
  --xorg --headers "$HEADERS" --out artifacts/astonc-xorg-01
python3.12 -B ports/astonc/verify.py artifacts/astonc-xorg-01 --rootfs "$ROOTFS"
python3.12 -B ports/astonc/ram.py --rootfs "$ROOTFS" --panel --return-fastboot \
  --xorg --headers "$HEADERS" --touch --out artifacts/astonc-touch-01
python3.12 -B ports/astonc/verify.py artifacts/astonc-touch-01 --rootfs "$ROOTFS"
python3.12 -B scripts/scratch.py check
```

加上 `--touch` 后，[touch_hw.py](touch_hw.py) 在临时目录中准备已锁定的社区 Synaptics TCM2 C 驱动。驱动的内核回调处理 SPI、供电、中断与输入槽位。构建时关闭固件更新和测试接口。只有 PID 1 可以请求探测 S3910，且需先通过原版运行库、X 根窗口和 AA551 模式设置检查。只测显示的镜像不带触控驱动和 mtev。

[Rust 适配层](input.rs)核对 SPI4 设备路径、驱动、直触属性与包含端点的 evdev 轴范围，通过[共享触点跟踪代码](../../adapters/input/contacts.rs)映射 10 个物理槽位，从 `/dev/input/pr13-touch` 输出 A 型事件。Xorg 必须加载原版 mtev 模块并打开这个转换后的输入设备。[Qt 客户端](qt-gui.cpp)只观察事件，继续交给原控件处理。各点坐标只留在手机内存中，向主机回传汇总值。

输入就绪后，在壁纸内单指滑动约两秒，抬手后轻点中央。观察窗口最长 51 秒，收到两次完整操作且比对通过后可提前结束。[报告校验](ram_report.py)要求 S3910 有中断增量和物理输入，按下、抬起均匹配，移动至少 24 个逻辑像素，坐标偏差最多 1 个逻辑像素。这些阈值仅用于诊断。两份镜像的正常退出目标均为引导程序 Fastboot。

### 连续动画与桌面配置

在 `--xorg` 的基础上加 `--refresh`，不加 `--touch`，即可单独测试原版地图 GIF。下面的桌面构建还需要与 `kernel/` 同级的已锁定 Mesa 和软件包输入、[渲染构建](../fajita/mcompositor.zh-CN.md)使用的 Meson 和 Ninja 环境，以及带 `aarch64-unknown-linux-musl` 和 `armv7-unknown-linux-gnueabihf` 两个目标的 Rust 工具链。与原版根文件系统比对桌面时，应确保 PATH 含锁定的 `llvm-readelf`。保留 Mesa 输出目录以供复用。

```sh
python3.12 -B ports/astonc/softpipe.py --out artifacts/astonc-mesa-01
python3.12 -B ports/astonc/ram.py --rootfs "$ROOTFS" --panel --return-fastboot \
  --xorg --headers "$HEADERS" --touch --desktop artifacts/astonc-mesa-01 \
  --out artifacts/astonc-home-01
PATH="$PWD/extracted/quickstart/tools/llvm/bin:$PATH" \
  python3.12 -B ports/astonc/verify.py artifacts/astonc-home-01 --rootfs "$ROOTFS"
python3.12 -B scripts/scratch.py check
```

- 示例停留在原版桌面。手动测试时另加 `--swipe-test`，使用新目录。进入桌面六秒后，测试程序会启动原版计算器。在屏幕中部从最左边缘向右拖过大半屏并抬手。不接收主机传入的触点。
- 无人值守测试将 `--touch` 替换为 `--edge-replay`。该内核不带实体触控和 SPI 控制器驱动。[固定的 700 毫秒轨迹](tests/edge.rs)沿用 6T 的动画测试，经过相同的触点转换和 mtev。报告使用独立编号，要求硬件中断数为零，不能算作手动操作。
- 启动镜像仍受 32 MiB 上限约束。[打包器](desktop_pack.py)将文件路径、权限、长度和两份 SHA-256 摘要写入内存盘。`desktop.z` 只包含对应构建的压缩数据。两份输出和全部原版文件都应私下保留。
- 在另行授权的内存启动中，主机先核对设备、接口位置、唯一的 ACM 串口和本次镜像。[传输检查](desktop_report.py)只接受运行标记、长度和摘要均相符的请求。在同一连接上最多发送一次已校验的数据包。[接收端](supplement.rs)限时 28 秒。[ARM32 辅助程序](inflate.rs)限制解压大小，在内存中新建任何附加文件之前校验两份摘要。接口不接受远程命令或文件路径。
- 把记录字节数和摘要的 `upload.json`、按顺序包含 854 行 RGB 数据的 `home.rgb` 与其他私有观测记录存放在一起。[复核程序](verify.py)要求传输回执正确、参考图像素一致、两份报告完整匹配、回到相同引导程序且 A/B 状态不变。
- 仅 `--edge-replay` 保存 `edge.acm`，按顺序保留 `ASTONC-PAGE` 和 `ASTONC-X` 各行及行尾换行符。[采集程序](tests/capture.rs)在 softpipe 下最多保留连续 64 个 XRGB 页面，在 FD740 下最多保留 96 个，等动画结束后再压缩。[主机检查](edge_report.py)核对本次标记、编码段长度、逐页还原的画面校验值、匹配的交换帧采样、KMS 序号和时间戳以及两个端点。缺页、传输不完整或实体输入配置带有录像时均判定失败。

## 固定 USB 标识和返回目标

[usb_identity.py](usb_identity.py) 在主机的 `artifacts/astonc-local/usb-id` 创建随机标识。目录权限为 `0700`，文件为 `0600`。同一台手机的不同构建沿用这个文件，产品名固定为 `Harmattan Ace 3 RAM`。另一台手机请指定独立的 `--usb-dir`。保留这份本地文件，不要提交或分发。它不含 Android 的真实序列号。每份镜像都有独立标记，`ASTONC-STATUS` 和详细报告都携带该标记。主机还会核对设备路径和清单中的标识摘要。首次使用、丢失标识文件或 Mac 的[配件策略](https://support.apple.com/zh-cn/102282)都可能带来授权提示。

默认正常重启回原厂 Android。[adb_return.py](adb_return.py) 只在前台跟踪原接口上的已授权手机，区分没有 USB 设备、等待 ADB、正在启动和启动完成。仅在同一个有线 ADB 连接持续离线时请求一次定向重连。Mac 未枚举到手机时无法用 ADB 恢复连接。实测回到 Android 后曾需要重新插线。首次允许固定标识后，在随后九轮成功枚举的测试中，从检测到该 USB 设备到挂上串口的间隔均在 0.33 秒以内。

连续调试时给构建命令加 `--return-fastboot`。PID 1 用 `RESTART2` 请求 `bootloader`。7.3.9 的 PMK8550 设备树和[一加重启驱动](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8550/blob/15a0e25e0dda3be945dce068b8f9457b812fb267/drivers/power/reset/qcom-reboot-reason.c)对这个模式的编码一致。唯一的重启目标是 PMIC 重启原因字节中的第 1 至 7 位。没有块设备或分区写入路径。按请求返回引导程序 Fastboot 后停止，不切槽、不标记启动成功，也不自动发出下一轮请求。内屏测试时，内核在探测显示设备前预设并读回这个一次性重启原因。一次正常退出约 87 秒回到 Fastboot。显示初始化过程中提前复位的几次也在约 17 至 20 秒内回到 Fastboot。若在设置重启原因前复位，仍可能回到原厂系统。

复核 Fastboot 返回时，`android.json` 和 `power.json` 保留本轮调试开始时的原厂读数。`start.json` 区分本次从 Android 还是引导程序进入。`return-bootloader.json` 替代 `return.json`，若从 Fastboot 开始，无论返回哪个目标都要核对 `previous-bootloader.json`。每轮前后重新检查 Fastboot 类型、机型、电压、电量状态、分区大小、两槽标记和重试次数。原厂温度读数只代表首次进入前的状态。

### Linux 主机采集

2027-01-01 的离线构建和三轮恢复后的内存启动都在 Linux x86_64 上完成。`verify.py --run` 的记录与平台无关；[adb_return.py](adb_return.py)及其配件授权提示仍只适用于 macOS。

在 Linux 上，RAM 配件以 `idVendor 1d6b`、`idProduct 0104`、[usb_identity.py](usb_identity.py) 的产品名和一个 `/dev/ttyACM*` 节点枚举。节点默认只允许 `dialout` 组访问。已授权该诊断配件的机主可以添加仅针对这组 ID 的规则（按主机调整所属组）。端口标记用于阻止 ModemManager 探测该串口节点：

```sh
sudo tee /etc/udev/rules.d/99-astonc-ram.rules >/dev/null <<'EOF'
SUBSYSTEM=="tty", ATTRS{idVendor}=="1d6b", ATTRS{idProduct}=="0104", ENV{ID_MM_PORT_IGNORE}="1", GROUP="plugdev", MODE="0660", TAG+="uaccess"
EOF
sudo udevadm control --reload-rules
```

在原厂 Android 中，使用一台已授权手机并在 `PATH` 中准备好 `adb` 和 `fastboot`，运行 [linux_session.py](linux_session.py)：

```sh
python3.12 -B ports/astonc/linux_session.py <IMAGE> <OBSERVATIONS> \
  [--rootfs <RETAIL_ROOTFS>] [--timeout 140]
```

工具先校验镜像，再访问 USB；要求 Android、传统 Fastboot 和 RAM 配件阶段始终只有一台设备且 USB 路径一致，[采集](survey.py)原厂系统状态，保留原始串口数据流，仅在收到完全一致的 `ASTONC-PACK` 请求后发送一次 `desktop.z`，并写入上文所述观测文件。它支持两种返回目标：`return_to: bootloader` 时核对返回后的槽位标记与重试次数再回到 Android，否则等待原厂 Android 返回并写入 `return.json`；两种返回路径都会在回到 Android 后核对原 USB 路径。串口采集时限不会缩短正常返回的等待：传统 Fastboot 至少等待到启动尝试结束后 110 秒。剩余切换预算已耗尽时不发送进入引导程序的 ADB 命令，否则按剩余时间限时；Android 重启及设备发现后的每条 Fastboot 命令都针对已确认的序列号，两次进入 Fastboot 都会重新核对序列号和 USB 路径。即使 Android 处于非就绪状态，也会先核对列表中已提供的序列号、USB 路径和产品字段。返回 Android 时，如果序列号和 USB 路径匹配但 ADB 身份字段尚未齐全，工具会继续等待；已知字段冲突则立即停止。RAM 配件的 USB 路径、产品名和序列号摘要会逐项检查：字段缺失时仅在其他已知字段仍与原机一致的情况下继续等待，已确认冲突则立即停止且不会重新授权后续设备命令。直接返回 Android 时，工具会在等待前记录确认截止时间，恢复流程沿用该期限，因此等待期间的中断不会缩短确认窗口。返回非零退出码或包含 `FAILED` 的 Fastboot 查询输出，以及非零退出的设备枚举结果，均不会被采信。更改设备状态前，工具要求 `PATH` 中同时存在 `adb` 和 `fastboot`，验证已有的登记目录及其写入、遍历权限并创建删除私有探测文件以发现只读挂载，还会在 `artifacts/astonc-local/session.lock` 持有独占会话锁直至正常返回或恢复结束；另一并发会话会在预检阶段退出，无论使用哪个镜像标签都不会发送设备命令。会话开始时固定解析后的镜像目录，并在加载前重新核对启动镜像摘要。发出启动请求前，工具会把镜像标签原子地登记到相对于仓库根目录、而非当前工作目录的 `artifacts/astonc-local/used/`（目录 `0700`、文件 `0600`），因此不能通过更换观测目录或工作目录再次请求同一镜像；登记目录必须是当前用户拥有的真实目录，符号链接会被拒绝且不会修改其目标权限。该登记目录应私下保留。启动前会二次读取槽位字段，并要求 Fastboot 当前槽位与 Android 调查记录一致。引导程序切换后发生失败时，工具会等待 75 秒用户空间观察窗口（自启动尝试结束起 110 秒），仅将确认属于原序列号和 USB 路径、且 `is-userspace` 读回为 `no` 的传统 Fastboot 设备恢复为原厂 Android，并把结果写入 `recovery.json`；无法确认的恢复命令记为 unknown，且不会覆盖原始故障。若恢复流程在发出引导程序切换请求后、尚未观察到首次传统 Fastboot 时开始，仍在线的 Android 不会被立即视为已恢复：工具会等待它离线，或等待引导程序切换期限结束后再确认 Android 的实际状态。Android 查询失败或身份字段未齐会被视为未知而非已确认离线，并在期限内重试。正常返回的重启与恢复流程共享同一次尝试状态：返回重启子进程受剩余返回 Fastboot 阶段时间限制，最多 20 秒，迟到或超时的完成保持未知，超时、中断或非零结果都不会再次发送 `fastboot reboot`；结果未知时只等待并记录设备实际状态。直接返回 Android 有 180 秒就绪窗口；确认就绪后，最终只读原厂调查使用独立的 12 秒预算，与返回结果分开记录，并且仍须通过校验。设备状态改变后收到 SIGHUP 或 SIGTERM 会进入同一受限恢复流程，并以 128 加信号编号退出；在状态切换前收到时不会发送任何设备命令。设备状态已改变后首次收到 Ctrl+C 或其他中断时，工具会进入同一受限恢复流程；恢复期间的首次中断会延后处理，保留当前进度且不重复发送重启请求，也不会提前结束 Android 返回确认窗口，而是等到设备返回或截止时间后记录并输出结果，再携带原始故障向上传递中断。恢复提示使用无缓冲写入，因此终端写入失败或解释器退出刷新失败不会掩盖原始错误或信号退出码。串口重试会绑定已核验配件的路径、产品名和序列号摘要。预检失败不会发送任何 Fastboot 命令。随后执行与 `verify.py --run` 相同的离线记录检查。打开 ACM 端口可能截断一条报告；工具仅在找到首份完整报告前跳过残帧并重新对齐，之后严格校验第二份报告（包括其标签）。它不刷写分区、不切槽、不重试内存启动，也不接受多台设备。`--rootfs` 会增加原版 PR1.3 文件系统检查；若跳过该检查，可用 `verify.py --rootfs ... --run ...` 单独复验。观测目录必须是全新的，且不能位于临时存储中。命令结束时即使原始镜像链接已变化或消失，也使用本次会话已验证的清单输出原版文件系统提示。

### 会话状态与恢复

会话控制层用同一套显式状态机处理正常执行、失败恢复和取消。设备查询返回明确观测结果（Android 为 `unknown`、`conflict`、`reconnecting`、`identifying`、`offline`、`booting`、`ready`；传统 Fastboot 为 `ready`、`absent`、`pending`、`expired`、`userspace`、`wrong`、`unknown`），由会话判断阶段能否推进。正在重连或身份字段未齐不等于确认离线；只有成功的空 ADB 列表或已确认的原机传统 Fastboot 才能证明旧 Android 已离开。Android 正在重连或不在列表中时仍可查询 Fastboot，但该查询本身不构成上述证明。

每个阶段在进入时保存一个绝对截止时间。正常等待、取消和恢复都基于该值计算剩余时长，其他路径不能重新开始或缩短它。期限同时约束命令发起和完成结果是否被接受。共用阶段期限的每个子进程都按剩余阶段时间设置子进程超时，返回后会重新读取时钟；超过期限才完成的结果记为过期或未知，不能推进阶段。引导程序切换预算在记录切换请求时确定，ADB 子进程按剩余时间限时，其耗时计入切换；经 Fastboot 返回的阶段在进入时保存 `max(进入时间 + BOOTLOADER_TIMEOUT, 启动结束时间 + RAM_RETURN_TIMEOUT)`。返回重启子进程以 `min(RETURN_REBOOT_TIMEOUT, 剩余时间)` 为超时（最多 20 秒），并用发送前同一次时钟采样建立一个 Android 确认窗口；只有期限内成功的命令才重新开始该窗口。迟到、超时或失败的返回重启保留已尝试标志，绝不重发，后续只观察设备的实际返回状态。`wait_classic_fastboot` 与恢复都读取 `observe_fastboot`：`absent`、`pending` 继续等待，`wrong`、`unknown` 结束，`userspace` 保存为 `wrong_mode` 并结束，`ready` 推进。

阶段字段及其期限或进入标志会先全部准备好，最后才更新当前阶段，因此切换边界上的中断会保留上一个完整阶段。恢复入口还会在阶段缺少期限时补充一个有上限的备用期限。每次阻塞的 Fastboot 查询都按剩余阶段时间限时，查询返回后会重新读取时钟；超过期限才返回的 `ready` 或 `pending` 不会推进阶段，也不会发送启动或重启命令。已确认的身份冲突会在会话中保存为终止原因 `other_device`，非超时的 Fastboot `unknown` 会保存为 `unconfirmed`；配件路径、产品名或序列号摘要冲突也使用同一 `other_device` 终止路径。同一处分类器处理完整的 Fastboot 读取：第二次模式或槽位读取中的临时查询失败不设置终止原因，恢复可在执行唯一一次返回重启前重新核对原序列号、USB 路径和经典 `is-userspace=no` 模式；明确的 `is-userspace=yes` 保存为终止原因 `wrong_mode`；A/B 槽位、重试次数、原厂槽位或前后启动状态矛盾保存为终止原因 `slot_conflict`（仅非槽位启动字段变化时保存为 `unconfirmed`）。首次确认经典模式之前的查询失败仍保存为终止原因 `unconfirmed` 且不发送命令。已确认的冲突在读到相应字段时立即与原厂产品、Android 槽位、合法 A/B 槽位状态或启动前快照核对并锁定，后续 getvar 失败、中断或观测写入错误都不能清除终止原因；产品身份冲突先于其他前后启动状态变化分类，明确的 `slot_conflict` 会覆盖较早的 `unconfirmed` 变化，二次查询发现 `is-userspace=yes` 时最终 Fastboot 观测更新为 `userspace`。所有 Fastboot 模式或启动状态的终止原因都会让手机停留在 Fastboot 等待人工确认，所有终止原因都会禁止后续设备操作；后续观测不能重新授权设备操作。经 Fastboot 返回时的槽位复核会把剩余时间传给每次查询，只有期限仍有效时才发送返回重启。已开始的 Android 确认窗口会按剩余时间为每次 ADB 设备枚举和 `getprop` 查询限时，并在查询前后重新核对期限；首次切换时检查旧 Android 是否仍在线的逻辑保持独立。最终只读原厂调查使用独立预算：从确认 Android 就绪开始，上限为 `FINAL_SURVEY_TIMEOUT`（12 秒），把剩余预算传给 ADB 子进程，并在接受解析后的调查前再次核对。已确认的 Android 返回与失败的调查分开记录，校验仍要求通过原厂调查、原厂配置比较和槽位一致性检查。恢复流程在阶段尚未建立 Android 确认窗口时遵循同一规则：阶段期限仍然有效时，查询按剩余时间限时；期限已过时只允许一次有界的只读观测来记录实际状态；超过期限才完成的就绪结果会记录为设备实际返回，但绝不标记为 `returned_on_time`，期限过后的启动中结果也不能建立新的确认窗口，恢复在这一次观测后结束。

| 阶段 | 进入依据 | 允许执行的命令 | 期限与退出条件 | 失败或取消后 |
| --- | --- | --- | --- | --- |
| 预检 | 全新观测目录、已校验镜像与工具、未登记的镜像标签、一台就绪的原厂 Android、无 Fastboot 或 RAM 配件 | 只读 ADB 调查；不改变设备状态 | 无 | 不执行恢复命令；释放会话锁并向上传递 |
| 请求进入 Fastboot | 原厂调查已记录 | 先记录尝试，再发送一次 `adb -s <serial> reboot bootloader` | 进入时固定 `BOOTLOADER_TIMEOUT` 并约束整个切换；ADB 子进程按剩余时间限时，耗时计入 | 恢复与正常等待使用同一绝对期限；始终未离开但仍就绪的 Android 记为 `already_android`；不会重发切换命令；期限已过时不发送 ADB 命令 |
| 确认目标引导程序 | 已请求切换 | 只读 `observe_fastboot`：`fastboot devices`、USB 路径和 `is-userspace` 查询 | 同一固定切换期限；查询按剩余时间限时，返回后重新核对期限 | `absent`、`pending` 继续等待；身份冲突保存为终止原因 `other_device`；明确的 `is-userspace=yes` 保存为终止原因 `wrong_mode`；非超时的未知查询保存为终止原因 `unconfirmed`；确认的原机传统 Fastboot 可接收一次返回重启 |
| 确认原厂槽位 | 已确认传统 Fastboot | 只读二次读取槽位字段并复核启动镜像摘要；由同一分类器核对模式、重复槽位、原厂槽位与后续启动状态；在发出 RAM 请求前原子登记镜像标签 | 仅在寻找设备时使用切换期限 | 同“确认目标引导程序”；临时查询失败由恢复重新核对原机后执行一次返回重启；终止原因 `wrong_mode` 或 `slot_conflict` 会留在 Fastboot 且不发送命令 |
| 请求 RAM 启动 | 原厂检查通过且标签已登记 | 先记录尝试，再发送一次 `fastboot -s <serial> boot <boot.img>`；结束时记录 RAM 返回期限 | 自尝试结束起 `RAM_RETURN_TIMEOUT` | 超时、中断或应答不合格时阶段保留在请求 RAM、采集为 `not_started`；恢复在访客返回窗口内等待，且不会重发启动请求 |
| 采集 | RAM 启动应答通过且配件已确认（否则阶段保留在请求 RAM） | 一次限定时间的串口采集和一批经过校验的桌面补充包上传；每次重试都检查已知配件的路径、产品名和序列号摘要 | 采集超时，加上 RAM 返回期限 | 单独记录采集或解析状态；配件冲突保持终止原因 `other_device`；恢复可确认 Android 返回，或在确认传统 Fastboot 后发送一次返回重启 |
| 经 Fastboot 返回 | 镜像目标为 `bootloader`，采集与报告已完成 | 按剩余时间只读核对返回后的槽位，最后复核期限再发送一次已记录的返回重启 | 在阶段进入时固定一个绝对期限：`max(进入时间 + BOOTLOADER_TIMEOUT, 启动结束时间 + RAM_RETURN_TIMEOUT)`；正常等待、取消和恢复使用相同剩余时间；槽位查询按剩余时间限时并在返回后再次核对；返回重启子进程（最多 20 秒）使用发送前同一次采样并在返回后再次核对 | 已记录的尝试不会重发；查询或重启完成跨过期限即停止且不确认；结果未知或失败时只观察并记录设备返回；槽位、重试次数或启动状态矛盾会保存为终止原因 `slot_conflict` 并留在 Fastboot，临时查询失败可在重新核对原机后恢复；尝试后只建立一个 Android 确认窗口 |
| 直接返回 Android | 镜像目标为 `android` | 只读等待 Android；ADB 设备枚举和 `getprop` 按剩余时间限时 | 进入阶段时记录一个 Android 确认窗口，查询前后都核对期限 | 恢复沿用该窗口；过期后才返回的 `ready` 不会被接受；轮询不会续期 |
| 确认 Android 就绪 | 已确认原 Android 就绪，或正在等待返回 | 只读采集原厂状态并写入 `return.json` 或 `start.json` | Android 就绪沿用同一确认窗口；最终只读调查从确认就绪开始，上限为 `FINAL_SURVEY_TIMEOUT`（12 秒），并把剩余预算传给 ADB 子进程 | 调查失败会记录 `android_returned` 和 `survey=failed`，不再发送设备命令；原厂调查、原厂配置比较和槽位一致性检查仍须通过 |
| 结束 | 证据完整且 Android 已确认 | 离线执行 `verify.py` 记录检查 | 无 | 不发送设备命令；保留原始错误 |

引导程序切换后的失败会同时写入 `recovery.json` 和 `failure.json`。`failure.json` 记录失败阶段、原始错误或信号、任何终止原因 `stop_reason`、采集状态（`not_started`、`started`、`captured`、`parsed`）、最终 Android 与 Fastboot 观测结果、确认 Android 按时返回的 `returned_on_time`、最终原厂调查状态 `survey`（`not_started`、`started`、`succeeded`、`failed`），以及已记录的命令尝试。正常 Android 等待与恢复通过同一会话路径记录每次观测，因此即使确认期限已过、恢复不再查询，失败记录仍保留最后一次观测到的 Android 状态。已确认的配件或端口身份冲突会把 `stop_reason` 记录为 `other_device`；明确的用户空间 Fastboot 记录为 `wrong_mode`，槽位、重试次数或启动状态矛盾记录为 `slot_conflict`，手机停留在 Fastboot 且不再发送命令。RAM 启动请求超时、被中断或应答不合格时，失败阶段记录为 `request_ram`、采集状态记录为 `not_started`。恢复成功不会把采集失败改成通过，原始故障仍会向上传递。

2027-01-01 的早期记录由本机私有脚本采集；仓库工具随后在同一台 Android 17 / B 槽手机上完成了新的最小探针会话，并复现了已验证的报告。其测试无需手机，可通过 `python3.12 -B -m unittest discover -s ports/astonc/tests` 运行。

### 加入原版文件和可选的内屏测试

将 `ROOTFS` 设为已验证的原版 `retail-rootfs.ext4` 路径。主机需要 `debugfs`，可通过 `HARMATTAN_DEBUGFS` 指定。[pr13.py](pr13.py) 先比对[输入锁](../fajita/inputs.json)中的文件系统摘要，再只读提取 13 个运行库文件和 3 个字符转换文件，逐项核对大小和 SHA-256。原版文件、生成镜像和真机记录均留在私有目录。每次使用新的输出目录。

```sh
python3.12 -B ports/astonc/ram.py --rootfs "$ROOTFS" --out artifacts/astonc-runtime-01
python3.12 -B ports/astonc/verify.py artifacts/astonc-runtime-01 --rootfs "$ROOTFS"
python3.12 -B ports/astonc/ram.py --rootfs "$ROOTFS" --panel --return-fastboot --out artifacts/astonc-panel-01
python3.12 -B ports/astonc/verify.py artifacts/astonc-panel-01 --rootfs "$ROOTFS"
python3.12 -B scripts/scratch.py check
```

`--panel` 需要 `--rootfs`。只有上一次真机通过原版运行库验证后，才进入内屏试验。[aa551.py](aa551.py) 沿用已锁定的社区驱动与指令，只公布 1264 × 2780 标称 60 Hz 模式，默认亮度为 640/4094。内核在驱动注册前检查固件选择、Iris 引用和 DSC 参数。PID 1 最多等待六秒让主机配置 USB。内屏试验需要串口连接、固件校验成功和五项原版运行库检查通过。选择返回 Fastboot 时，还须读回正确的 PMIC 重启原因。显示窗口约 55 秒，PID 1 的重启时间仍为 75 秒。驱动回报不能证明像素可见、实际扫描频率或触控可用。

## 如何识别板型

[一加官方规格](https://www.oneplus.com/cn/ace-3/specs)列出骁龙 8 Gen 2、Adreno 740、12 或 16 GB 内存、1264 × 2780 屏幕和 USB 2.0。LineageOS 区分 [Ace 3 / astonc / PJE110](https://github.com/LineageOS/lineage_wiki/blob/f09fc3896481b5f9c2f468c6c374b502b2806691/_data/devices/astonc.yml) 和 [12R / aston / CPH2585、CPH2609、CPH2611](https://github.com/LineageOS/lineage_wiki/blob/f09fc3896481b5f9c2f468c6c374b502b2806691/_data/devices/aston.yml)。[原厂设备标识](https://github.com/LineageOS/android_device_oneplus_astonc/blob/9b66d5b8e22339329064ad14007b86ac62747cc9/properties/odm.prop)包含 `OP5CF9L1`。一加和社区的 DTS 文件名都使用 `aston`，单凭这个名字无法确定机型。

[一加清单](https://github.com/OnePlusOSS/kernel_manifest/blob/9429a781afe67f89689269575937bb457ca158d2/oneplus_ace3_b.xml)引用会变化的分支。此次对比使用下列 `PJE110_16.0.3.500(CN01)` 源码快照，版本早于本次检查的实机系统。

| 公开输入 | 核对内容 |
| --- | --- |
| [通用内核 c94c34e8](https://github.com/OnePlusOSS/android_kernel_common_oneplus_sm8550/blob/c94c34e874e034f432839fa5e4ac2fd03c85ba34/Makefile) · [MSM 内核 15a0e25e](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8550/blob/15a0e25e0dda3be945dce068b8f9457b812fb267/arch/arm64/configs/gki_defconfig) | Linux 5.15.180，GKI 基础配置为 `CONFIG_COMPAT=y`。另行核对最终内核。 |
| [板级叠加树 3825cc10](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8550/tree/3825cc10940c64878b095b0fff8d85809c4c3ad2/kernel_platform/qcom/proprietary/devicetree/oplus) | 在合并前逐份读取 `oplus,project-id`、`oplus,hw-id` 和可选的 `oplus,batt_id`。 |
| [显示](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8550/blob/3825cc10940c64878b095b0fff8d85809c4c3ad2/vendor/qcom/proprietary/display-devicetree/oplus/aston-23801-display-kalama-overlay.dtsi) · [触控](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8550/blob/3825cc10940c64878b095b0fff8d85809c4c3ad2/kernel_platform/qcom/proprietary/devicetree/oplus/tp/aston-oplus_tp-23801.dtsi) | 核对两个主屏候选，以及触控控制器及其总线是否实际启用。 |

已编译六份厂商板级叠加树，分别和 Kalama 基础树、GPU、显示、音频叠加树合并做结构对照。没有模拟引导程序选板。

| 项目号 | 硬件 ID | 板级叠加树后缀 | 电池选择值 |
| --- | --- | --- | --- |
| 23801 | 16、17 | `-T0` | 未指定 |
| 23801 | 25、26、33 | `-EVB` | 未指定 |
| 23801 | 24、32、40 | 无后缀 / `-v2` | 分别为 0 / 1 |
| 23861 | 16、17 | `-T0` | 未指定 |
| 23861 | 24、32、40 | 无后缀 | 未指定 |

## Android 只读实测 · 2026-12-27、2027-01-01

一台国行 PJE110 报告项目号 23801，运行 Android 16 `PJE110_16.0.5.1301(CN01)` 和 Linux 5.15.197，页大小 4 KiB，引导程序已解锁，当前槽位为 A。系统报告 `dtb_idx=1`、`dtbo_idx=5`。这些序号和设备名称不足以单独确定使用了哪份公开叠加树。

- **原厂 Android 可执行 ARM32 程序。** 从 64 位 shell 分别运行系统自带的 ARM32 和 AArch64 动态加载器的 `--help`，两个 ELF 文件头、退出码和帮助内容均符合预期。CPU 0–7 在线，内核报告 `aarch32_el0=0-2,5-6`。在 CPU 3–6 共用的调频组里，只有 5、6 支持 ARM32。设置亲和性前应重新读取目标内核的可用核心集合。
- **内核依赖。** 原厂内核启用了 `COMPAT`、`COMPAT_BINFMT_ELF`、`KUSER_HELPERS`，关闭了 `DEVTMPFS`、`SYSVIPC`、`RD_XZ`。现有 [init](../fajita/init.c) 要挂载 devtmpfs，[GLES 进程](../../adapters/graphics/gles-worker.c)要分配 SysV 共享内存。7.3.9 试编要求启用这些选项，包括 XZ 内存盘解压支持。后续内存启动测试已运行原版 PR1.3 库。
- **显示与触控。** Android 报告物理分辨率 1264 × 2780，当前覆盖值 1080 × 2376。唯一的直触多点设备报告 X 轴 0–20224、Y 轴 0–44480、触点槽 0–9，均包含端点。S3910 和 Synaptics TCM2 模块已加载。这些信息来自 Android，不能证明新内核已驱动面板和触控。
- **内存。** 实机可见的 34 个带地址后缀的保留区名称，在公开的两份 23801 示例（无后缀和 `-v2`）中均存在。Android 未开放实际区间的读取权限。厂商基带节点名的地址与其 `reg` 起点也有差异。将下划线统一为连字符后，两份厂商树分别和社区 `_12G` 树有 20 个同名保留区，`reg` 和 `no-map` 均一致。本次诊断另外按实际地址和大小对比，不依赖节点名称。

### Android 17 与 B 槽 · 2027-01-01

沿用同一条 USB 连接重新只读采集，系统报告 Android 17 构建 `PJE110_17.0.1.200(CN01)`，当前槽位为 B。项目号仍为 23801，系统报告 `dtb_idx=1`、`dtbo_idx=8`。内核仍为 5.15.197，页大小 4 KiB。CPU 0–7、`aarch32_el0=0-2,5-6`、ARM32 与 AArch64 两个加载器、1264 × 2780 面板、1080 × 2376 覆盖值、触控轴范围、95 个内存块和同样的六项内核选项均与上次采集一致。采集时电量为 86%。离线[原厂状态检查](ram_report.py)只接受上述两种已实测构建各自对应的槽位与 DTBO 序号。

执行 `adb reboot bootloader` 后，手机在 USB 上消失，约 22 秒后回到 Android。公开的 [ColorOS 17 记录](https://xdaforums.com/t/guide-fix-lost-fastboot-mode-on-ace-3-pje110-coloros-17-by-flashing-older-abl.4813538/)描述了这一构建上的相同行为，并将其归因于 abl。fastbootd（`adb reboot fastboot`）可以正常枚举。其只读字段为 `product: ossi`、`is-userspace: yes`、当前槽位 b、两槽均有启动成功标记、`slot-unbootable:a: yes`、`slot-unbootable:b: no`、`max-download-size: 0x10000000`、`battery-voltage: 4210`，分区容量与之前一致。它不提供剩余尝试次数。因此这台手机上的 A 槽已不再是可以回退启动的槽位。在 fastbootd 中试发的 `fastboot boot` 完成了文件传输后以 `Unrecognized command boot` 失败，说明 fastbootd 无法启动内存镜像。检查期间未刷写、擦除分区，也未改动启动成功标记，活动槽位仍为 B。

上述公开记录通过更换 abl 恢复传统 Fastboot。后续在明确授权下完成了该恢复，过程如下。Android 17 尚无新的真机内存启动结果。

### 恢复传统 Fastboot · 2027-01-01

经明确授权，使用最后一个 Android 16 构建 `PJE110_16.0.5.1301(CN01)`（OTA `PJE110_11.F.32_2320_202610191534`）提供替换分区。其负载提取出的 `abl`（270,336 字节，SHA-256 `0f1bf2e97c9ca3b5b392191587ddfae035f50f3f131fea51829db06257c2e342`）和 `engineering_cdt`（1,048,576 字节，SHA-256 `4ace3ed5592a3c4eb159c941d15529c6179f889668e1791ae1cdf6ff6e90bb71`）均与原负载清单一致。同时从 `PJE110_17.0.1.200(CN01)`（OTA `PJE110_11.H.21_3210_202611231131`）提取了同名的 Android 17 分区，保留在本地用于回退：`abl` `71fd540b68ebcefb6642e33333f3daa5b5ab4efb00980bc9e2f2d668f9c53946`，`engineering_cdt` `2e5c3aadde3c8fd7f5f6e870db8e0769504dc2169e57dfc8b3a0a07b5c6e3da7`。两个构建的防回滚索引均为 0，OEM 版本均为 2.0。

在 Android 17 的 fastbootd 中，只向当前 B 槽执行 `fastboot flash abl_b` 和 `fastboot flash engineering_cdt_b`，两次写入均成功。没有改动其他分区、槽位表或启动成功标记。Android 17 随后从 B 槽正常启动。执行 `adb reboot bootloader` 后，设备约 7 秒后以传统 Fastboot（`18d1:d00d`）枚举，并报告 `product: kalama`、`is-userspace: no`、`unlocked: yes`、`snapshot-update-status: none`、`battery-soc-ok: yes`、`battery-voltage: 8478`、`current-slot: b`、两槽均有启动成功标记、`slot-unbootable:a: yes`、`slot-unbootable:b: no`、剩余尝试次数 A 槽 7 次和 B 槽 6 次、`max-download-size: 805306368`，分区容量不变。离线[检查器](ram_report.py)同时接受这一 B 槽状态和之前的 A 槽状态。

### 恢复后的内存启动 · 2027-01-01

由源码树 `06609a1` 构建的三个新镜像通过恢复后的传统 Fastboot 启动，并在返回时保持相同的槽位标记和剩余尝试次数。Android 引导程序与 RAM USB 配件在各阶段都位于同一端口。三轮的私有验证记录包含原厂调查、供电、启动确认、引导程序读数、USB 标识和串口报告。

- 最小诊断镜像收到两份一致的 `Ace3 RAM 7.3.9 OK F43 N19 H0 DSI-AA551 Iris-AA551 Link1 Mode1` 报告。它核对了 A/B、ARM32、SysV、12 GB 内存布局和 AA551/Iris 选择，随后返回 Fastboot。
- PR1.3 Xorg/QtGui 镜像收到两份一致的报告：`P5 T120 X0`、`G10 Yd2711b15f6fe1ed1` 和 `V20.0 R437.437.0 J34930.89`。它核对了原版加载器、glibc 2.10.1 和 QtCore 4.7.4、Xorg 1.9.5 和 QtGui 4.7.4、全部 854 × 480 根窗口像素、34.930 秒内连续 437 次 KMS 翻页且最长间隔 89 毫秒，以及 AA551 1264 × 2780 60 Hz 模式。该轮返回 Fastboot 时槽位状态不变。
- softpipe 桌面边缘回放收到两份一致的报告并返回 Fastboot。它核对了加载 Nokia Swipe 的原版 `mcompositor`、Home 和计算器、完整的 Home RGB 读回、820.8 毫秒内的 28 个活动页面与 9 个不同中间位置（间隔中位数 105.8 毫秒，最长 123.9 毫秒），以及准确返回 Home。这是不含实体触控的 700 毫秒回放，不能证明实体触控或 Adreno 740 速度。

离线[校验器](verify.py)复核了全部三个镜像及其私有记录；后两张镜像同时使用了原版 PR1.3 文件系统。实屏可见性、触控和人工操作仍需单独确认。Adreno 740 桌面和实体多指检查仍待完成。

## 引导程序、内存与面板依据

**返回 Android。** 引导程序报告产品为 `kalama`，已解锁，处于引导程序 Fastboot 模式，没有进行中的快照更新。当前 A 槽可引导且已有启动成功标记。B 槽未标记为不可引导，但没有启动成功标记。两个槽位的剩余尝试次数均为 7。保持 B 槽不动。从引导程序正常重启后，已确认回到 A 槽相同版本的 Android。机主可能需要解锁后重新插接 USB 才能恢复 ADB。

**Android 17 槽位状态。** 恢复前，fastbootd 报告当前槽位为 B、两槽均有启动成功标记、A 槽不可引导、B 槽可引导。恢复后，传统 Fastboot 报告相同标记，剩余尝试次数为 A 槽 7 次、B 槽 6 次。恢复后的三轮内存启动返回时这些计数均未改变。

| 两个槽位的分区 | 每槽报告的容量 |
| --- | ---: |
| `boot`、`vendor_boot` | 各 192 MiB |
| `init_boot` | 8 MiB |
| `dtbo` | 24 MiB |
| `recovery` | 100 MiB |
| `vbmeta` | 64 KiB |

以上容量来自引导程序查询。没有读取原厂分区内容，也未验证恢复环境能否启动。[SM8550 构建配置](https://github.com/LineageOS/android_device_oneplus_sm8550-common/blob/874a7347bf9259b8cef85a159d803806ece48379/BoardConfigCommon.mk)为 boot 和 init_boot 指定 v4 头。

**内存。** Android 唯一有物理内存的区域起始页帧号为 524288，跨度 11010048 页，实际存在 3070368 页。95 个内存块的编号是 16–31、272–278 和 280–351。按 4 KiB 页和 128 MiB 块计算，`_12G` 模板和这些观测一致。它们仍不足以确定块内空洞。内核会跳过零长度条目，只合并相邻区间，按顺序逐段核对引导程序传入的内存映射，并检查内核自身的物理范围。两份公开 23801 叠加示例各有 43 个非空固定保留区，其中 24 个与模板精确匹配，另有 19 个需要补充。诊断内核将实机多出的每个区间单独标为 `no-map`，并保留固件的地址保留表。模板已有 4 KiB 芯片信息区，另保留 [SM8550 AOP 保护范围](https://lore-kernel.gnuweeb.org/linux-arm-msm/7fdcb5ca-521f-4247-a458-28f0b54a0099%40linaro.org/T/)中的其余 12 KiB。该上游报告针对 HDK 开发板，本机未证实在此处发生故障。

**面板选择。** 原厂 Android 的 `msm-dsi-display` 和 `pxlw-iris` 驱动均已绑定，`sys.pxlw.iris.support=71`。两份 23801 合并示例中，[Iris7P 的主面板选择和点亮配置](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8550/blob/3825cc10940c64878b095b0fff8d85809c4c3ad2/vendor/qcom/proprietary/display-devicetree/oplus/pxlw-aston/dsi-panel-pxlw-iris7p.dtsi#L49-L53)均指向匹配实机物理分辨率的 AA551 P 3 A0004 DSC 命令模式。VTDR6130 示例为 1080 × 2400。真机回报确认了配置选择。机主看到了 7.3.9 测试图。尚未读回面板硬件 ID，也未确认 Iris 的实时工作模式。

## 7.3.9 离线对比范围

- **内存。** [社区 DTS](https://github.com/Quiet-of-far/aston-mainline/tree/7bea433ed7afb882038233bc6bc161357e9fabf8/arch/arm64/boot/dts/qcom) 整体替换了 SoC 的保留区。基础版、`_12G` 和 `_16G_A14` 分别含 25、25 和 24 个保留区。最后一份还调整了安全区和硬件同步区。检查器逐一对比 7.2 原始结果中的内存与保留区路径、`reg`、`no-map` 和有效状态，包含留给引导程序填写的零长度节点。单凭容量或 Android 版本无法选定布局。
- **外设。** 社区 7.2 的 Wi-Fi 和前摄片段分别引用 `pcieport0` 和 `cci1_i2c1`，7.3.9 基线中缺少这两个标签。[裁剪后的对比树](reference.py)略去这两项及 UFS、音频、无线设备的启用逻辑。保留基带所占内存，移除对应服务绑定。`/soc@0/usb@a600000` 限定为 USB 2.0 高速外设模式。已通过这个接口回传串口报告。Type-C 角色切换和充电管理另行验证。
- **显示与 GPU。** 单独核实 Iris 实时工作模式和面板硬件 ID。当前只测试 `/soc@0/display-subsystem@ae00000/dsi@ae94000/panel@0` 上的 AA551 DSC 候选。厂商还列出 VTDR6130。7.3.9 的 DRM 在连接时初始化桥接器私有状态，MSM DSI 默认每包一个切片。把旧版的 `atomic_reset` 迁移到 `atomic_create_state`，省去旧的单包切片数赋值，保留每行两个切片及面板指令。内核与 [Mesa 25.2.7](../fajita/freedreno.py) 均能识别芯片 ID `0x43050a01`。[Android 模块表](https://github.com/LineageOS/android_device_oneplus_sm8550-common/blob/874a7347bf9259b8cef85a159d803806ece48379/modules.load)包含 KGSL。独立的 FD740 临时启动配置使用 Linux MSM 渲染节点和锁定的 A740 固件。
- **触控。** 厂商合并示例中启用的 S3910 HBP 节点与社区 `/soc@0/geniqup@ac0000/spi@a90000/synaptics_tcm_hbp@0` 一致，均为 19 MHz、IRQ 25、复位 24、坐标 20224 × 44480。12640 × 27800 的同级节点已禁用。本机 Linux 7.3.9 的 `EVIOCGABS` 实测轴范围与上述值一致，触点槽为 0–9。针对 1264 × 2780 的物理屏幕，按 [6T 的几何公式](../../adapters/display/geometry.rs)推算，480 × 854 桌面占第 265 至 2513 行，行号从零起算。在临时副本中只改屏幕宽高，原有 [Rust 触控跟踪代码](../../adapters/input/touch.rs)通过了覆盖每一列的 5,056 组边缘进出合成测试。实机还要复核 264/265 和 2513/2514 两对边界。

## 复查实机与后续验证

1. 机主明确要求只读检查后，让手机正常进入原厂 Android，只保留这一台已授权的 USB 设备，再执行 `python3.12 -B ports/astonc/survey.py --read-android`。[采集脚本](survey.py)核对设备列表，并在[限定 USB 的 ADB shell](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/docs/user/adb.1.md) 里再次确认机型和平台。它对系统自带的两个加载器执行 `--help`，读取触控能力，不记录触控事件。ADB 可能启动本地服务。授权提示由机主私下处理。缺失字段记为 `null`，无法确认的内核选项省略。机型不符、设备不止一台或身份存疑时停止。该步骤不读取分区、不重启、不提权、不建配对档案、不上传文件、不向手机写入数据。
2. 每次真机工作都要核对目标设备、原厂构建、电量、两个槽位和返回路径，并确认传统 Fastboot 能枚举且接受启动请求，因为 fastbootd 本身无法启动内存镜像。[社区实测](https://github.com/Quiet-of-far/archlinux-aston/blob/c6f871b693eae70292b8d477f24bc97188e9a99b/VALIDATION.md)所用手机改过分区。其[内核配置](https://github.com/Quiet-of-far/aston-mainline/blob/7bea433ed7afb882038233bc6bc161357e9fabf8/arch/arm64/configs/sm8550.config)强制使用磁盘根分区，依赖当前 7.3.9 基线没有的追加 DTB 支持。本诊断采用独立的内存交接和限时重启流程。保持存储、无线和 USB 网络关闭。
3. 后续镜像应复核[非对称 AArch32 支持](https://docs.kernel.org/arch/arm64/asymmetric-32bit.html)、`allow_mismatched_32bit_el0`、CPU 集合及两个 ELF 的实际执行结果。保留原版加载器、libc、[QtCore](../fajita/qt-smoke.c)、Xorg、QtGui 和 mtev 检查，复测跨进程共享内存与画面连续更新。
4. 测量实际刷新率，在真机验证黑边附近的触点进出和多指操作。每轮确认原版 `mcompositor` 加载 Nokia Swipe，核对[动画过程与时序](../fajita/mcompositor.zh-CN.md#通过条件)。保持[原有服务分工](../fajita/services.zh-CN.md)、手势阈值和素材不变。电源、充电、音频、传感器和连接功能各自留证。
