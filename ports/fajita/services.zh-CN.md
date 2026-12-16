# 一加 6T 上的原版服务与驱动适配

[English](services.md) · [构建和配对](README.zh-CN.md) · [硬件](hardware.zh-CN.md) · [桌面验收](desktop.zh-CN.md)

## 从设备往上查

移植一项能力时，先从锁定的 PR1.3 文件系统找出启动任务、服务声明、插件和实际消费者。沿下面的路径逐层验收。优先让 6T 驱动提供原版程序已经使用的接口。如果板级差异以外还有缺失的系统接口，记录具体调用和原因，把兼容范围限于该调用者。保留原版服务的状态机、策略、数据库和客户端。

| 层次 | 已接入的原版组件 | 6T 边界和检查 |
|---|---|---|
| 设备 | DSME、MCE、qmkeyd2、timed、sensord | [输入](mode_device.h)、[时钟](time-device.c)、[环境光和接近驱动](fajita_apds.c)、[加速度计驱动](fajita_accel.c)接入本机设备。检查原版状态模块、心跳、按键路径、亮度、时钟和传感器读数 |
| 系统服务 | dbus-daemon、GConf、OHM、pcfd、sysuid | 检查总线名称、属主进程和加载模块。只启用[离线策略模块](sysuid.py)。缺少 Aegis 时，[DSME 适配](mode-peer.c)只认本次启动的 MCE |
| 框架和数据 | ContextKit、libbmeipc、Tracker、MServiceFw、QMAFW | [电池接口](bme-socket.h)提供本板只读状态。[媒体音量](main_volume.h)适配板上音频设备。检查订阅值、查询结果、播放资源和 PCM 计数 |
| 客户端 | applauncherd、M booster、Home、应用、mcompositor 和 Nokia Swipe | 复用同一桌面。服务通过后，再核对进程、实际交互、[中间帧和时序](mcompositor.zh-CN.md) |

## 两条总线

原版 `/etc/init/group-dbus.conf`、`/etc/init/dbus.conf` 和 `/etc/init/xsession/dbus.conf` 将系统服务与图形会话分开。[PID 1](session.h)先启动前台运行的原版系统守护进程和 GConf，再启动独立的原版会话守护进程。普通桌面、回放、性能监测和常驻打包走同一路径。独立的非桌面诊断保留自己的会话配置。

| 总线 | 套接字 | 启动时核对的名称 |
|---|---|---|
| 系统 | `/var/run/dbus/system_bus_socket` | GConf、DSME、MCE、timed、sysuid 的 `com.nokia.system_ui`、OHM、资源管理器、pcfd、`com.nokia.SensorService` |
| 会话 | `/tmp/bus` | MServiceFw、Tracker 存储、Files、Files.Index、Applications、Userguides、sysuid 的 ScreenLock、`org.maemo.mcompositor.context` |

两条总线都以 UID 1000 运行。6T 的 RAM 环境没有完整的 Upstart、Aegis 和特权激活助手。[系统配置](message_bus.py)保留原版监听地址、EXTERNAL 认证、限制和默认拒绝规则，只开放已移植的名称和回调。系统服务目录只有 GConf 和按需激活的 SystemInfo，两者均不提权。应用仍从[会话目录](build.py)激活。按键注入、系统电源请求和蜂窝授时仍受限。

[只读检查程序](bus-check.cpp)核对两个总线实例的 ID 不同，逐项查询唯一连接、UID、PID，并检查另一条总线上没有同名服务。它直接向文件索引器的唯一连接请求状态。主机将 17 个名称与 PID 1 从进程和模块取得的记录交叉核对。sysuid 跨两条总线，四个索引名称属于同一个进程。名称数量不代表进程数量。

## 环境光与接近传感器

6T 通过 SDM845 传感器 DSP（SLPI）读取传感器，原版 RM-696 软件则要求本机提供 APDS 设备。[板级服务](sensor_dsp.h)只为传感器 DSP 启动 HexagonRPC。[AArch64 读取程序](ssc-reader.c)通过 libssc 发现传感器，接收环境光与接近状态的变化及加速度计的连续采样。两个进程都以 UID 1001 运行。读取程序继承板级服务为两个设备分别打开的独占写入端。诺基亚服务与桌面策略仍由原版组件负责。

[驱动](fajita_apds.c)提供 `/dev/apds990x0`，将照度四舍五入为整数 lux，将远、近两种状态分别映射为 0 和 1023。未使用的原始值字段保留为零。两路都取得首样本后，每次打开设备都可以读取一条 [14 字节记录](apds_sample.h)，后续各自独立接收可读通知。一次读取前的多次变化合并为最新状态。传输进程退出后，读取返回错误。此前固定返回无遮挡的拦截已移除。

PID 1 依据 `/etc/init/group-mce.conf` 和 `sensord.conf` 的顺序启动 MCE 和原版 `/usr/sbin/sensord`。两者初始化时都会同步读取设备，因此 PID 1 最多等 18 秒取得首样本，期间继续监测设备。超时后保留诊断能力，验收失败。桌面会话单独计时。两条消费路径分别负责不同的工作。

* MCE 加载原版环境光亮度过滤器和接近模块。面板仍由设置中的五档亮度控制。面板自动调光和放入口袋时的行为尚未验证。
* sensorfw 加载原版环境光和接近适配器及传感器通道。Qt Mobility 通过 MeeGo 插件、libsensorclient、系统总线和 `/tmp/sensord.sock` 接收数据。此服务向 ContextKit 提供 `Environment.IsDark` 和 `Environment.IsBright`。

[验收程序](sensors.py)检查服务属主、模块映射、DSP 计数和以 UID 1000 运行的 [Qt 客户端](sensor-check.cpp)。第一次接近订阅开启通道，第二次订阅读取带时间戳的当前值，覆盖设备始终无遮挡、没有状态跳变的情况。客户端要求两路时间戳都有效，逐项对照独立读取的设备值，并检查原版明暗阈值。环境稳定时，普通验收允许读数不变。

2026 年 12 月 16 日，配对 6T 在锁屏专项中等待 9.736 秒后取得两路首样本。Qt 客户端读到 1 lux 和无遮挡，ContextKit 报告暗环境。20 秒内两路读数均未变化。另一次冷启动中，libssc 首次发现结束时 DSP 注册表尚未就绪。同一个读取进程继续等待注册，在 11.174 秒时取得两路样本。读取进程对发现和首样本合计限时 15 秒，已建立的数据流中断后不会自动重启。

自动 `--probe lock` 专项观察变化 20 秒，普通配对交互桌面观察 90 秒。另行手测时，在观察窗口内改变环境光，遮住听筒附近几秒后移开，重复两次。交互验收的 `verify.py` 命令除 `--capture` 和 `--require-hardware` 外，再加 `--require-sensor-events`。它要求 Qt 客户端观察到照度变化和接近状态的双向切换。面板实际显示仍需目视确认。

## 加速度计与方向

[6T 读取程序](ssc-reader.c)在[板级接口](accel_sample.h)将 SSC 的重力向量从 m/s² 转成有符号整数毫 g。[输入驱动](fajita_accel.c)通过 `ABS_X`、`ABS_Y`、`ABS_Z` 发布最新的有效采样。手机静置时，连续两次读数取整后可能完全相同，`ABS_MISC` 携带的 SSC 样本序号可以保留这次同步事件。最后一个读取端关闭时，驱动清除三个轴的缓存。原版适配器依靠输入事件拼出三轴数据，启动时不查询各轴当前值，因此下次打开时需要完整向量。写入端退出后，驱动注销输入设备。

驱动通过 Linux 输入子系统提供 PR1.3 要求的设备名和轮询间隔。板级服务核对 `eventN` 和 `inputN/poll` 对应同一设备后，才允许桌面用户组读取设备、设置轮询间隔。原版 `accelerometeradaptor` 按名称找到设备。加速度处理链、坐标对齐过滤器、方向处理链、方向解释器和两个传感器通道都由 sensorfw 运行。保留 PR1.3 的坐标变换矩阵、轮询设置、阈值、方向偏移和样本过期时间。

两个原版服务分别提供设备姿态和窗口角度。

* 系统总线上的 `com.nokia.SensorService` 通过原版上下文插件发布 `Screen.TopEdge`、`Position.IsFlat` 和 `Screen.IsCovered`。后者描述屏幕朝向，接近传感器仍有独立读数。原版稳定性属性已注册，另行验收。磁力计接入前不声明 `Location.Heading`。
* 会话总线上的 `org.maemo.mcompositor.context` 提供桌面和当前窗口的方向角。Home 和锁屏由原版样式选择竖屏。桌面已移除电池服务中固定的屏幕上边缘，也不再为 Home、sysuid 和输入法服务器指定固定角度。

[只读检查程序](accel_check.h)要求使用原版 MeeGo 加速度计和方向后端。它至少取得两组时间戳递增的加速度数据，逐轴比较 Qt 和 evdev 的值，核对带时间戳的姿态，并读取两组上下文属性。用户确认配对手机屏幕朝上平放时，最初 Z 轴读数约为 −0.98 g。在板级接口换算重力方向后，读数变为 +0.98 g，Qt 报告 `FaceUp`。另一次回放出现锁屏横置。在读取端关闭时重置输入缓存后，锁屏回放符合原有像素基准。随后取消固定角度，完整桌面回放的 40 张画面通过验收，采样时两个窗口方向角均为 270°。

2026 年 12 月 16 日的交互桌面测试在 90 秒内取得 117 组匹配读数，没有观察到姿态或屏幕上边缘变化。两项稳定性属性未同时取得有效值。仅 Z 轴的正负经过实际摆放姿势核对。

首次 44 帧动画回放的解锁拖动未达标，48 个间隔中有 3 个超过 25 毫秒，P95 为 26 毫秒。独立复测使用相同的原版文件、硬件包和验收标准，44 张画面、中间运动轨迹与时序均通过。解锁拖动和桌面平移的 P95 分别为 18 和 23 毫秒。两次均确认持有会话方向服务的 PR1.3 mcompositor 进程加载了 Nokia Swipe。

独立手测使用普通配对交互桌面。保持 USB 连接，在 90 秒观察期内将手机竖直拿起，听筒朝上，再将顶端向左转到横屏，最后恢复竖持。每个姿势保持数秒。在 `verify.py --capture … --require-hardware` 后增加 `--require-orientation-events`。验收同时检查重力轴、Qt 的 `TopUp → RightUp → TopUp` 序列和原生显示坐标系下 `Screen.TopEdge` 从左到上再回到左的变化。用上述静置记录执行这项附加验收，按预期未通过。

## 原版文件索引

原版 `/etc/init/xsession/group-load-launcher.conf` 启动 `tracker-miner` 任务。其 `tracker-miner.conf` 指定了这里使用的 `tracker-miner-fs`。原版 `tracker-store`、按需启动的 `tracker-extract`、MIME 缓存和 JPEG、MP3 提取插件由[构建清单](desktop.py)锁定。索引范围只包含临时系统可见的内容。桌面不挂载手机的个人数据分区。

`--desktop-check` 要求原版索引器最终返回 `Idle`，数据库中恰好有 30 张可用照片。另一次查询只选取有创建日期且尺寸为 480 × 854 的照片，核对全部文件名及按创建日期、文件名降序排列的结果。见[图库像素变化和音乐测试范围](desktop.zh-CN.md)。这不能证明所有媒体格式、长期数据库升级或用户媒体导入可用。

## 启动任务覆盖情况

2026 年 12 月 16 日，逐项对照 PR1.3 的 `/etc/init/xsession` 两组启动任务、桌面镜像的原件路径、打包程序和配对 6T 上的进程映射。任务可能有前置条件、多条命令或不同启动器。以下仅统计各项选取的目标，不按数量推算功能完成度。

| 任务组 | 原版进程已运行 | 目标程序未打包 | 其他任务 |
|---|---:|---:|---|
| `group-desktop`（26 项） | 10 | 12 | Upstart 管道、板级模块、开机动画和单点登录激活 |
| `group-load-launcher`（22 项） | 1 | 20 | 按条件执行的 `tracker-reindex` |

第一组已观察到 `dbus`、`timed`、`mthemedaemon`、`policy-cfd`、`applauncherd`、`mcompositor`、`sysuid`、`qmkeyd`、`meego-im-uiserver` 和 `mthome` 对应的原版进程。第二组为 `tracker-miner`。启动任务归属与总线地址要分开核对，例如 `timed` 随图形会话启动，在系统总线上提供服务。

## 尚需补齐

继续对照 PR1.3 的 `/etc/init`，按依赖顺序推进。

1. **传感器**　分别验证实际转动、遮挡、照度变化和稳定性。启用航向前先追踪磁力计和校准数据。
2. **电池与音频**　`bme.conf` 会选择板级实现，其中包括配合 `rx71.so` 的 `bme_RX-71`。`pulseaudio.conf` 启动系统级 PulseAudio。先核实这些服务的底层设备接口。只读电量、音量控制和静音播放未覆盖充电控制、全套路由或扬声器听感。
3. **触觉反馈**　镜像已有 libngf 客户端库，仍缺 `immvibed`、`ngfd` 和 `mfeedbackd` 任务的原版程序。先查本机振动器和原版通知、反馈服务，再验收触觉反馈。
4. **会话服务**　`xsession/group-load-launcher.conf` 还启动 `ohm-session-agent`、`clipboard`、`contactsd` 和 `commhistoryd`。逐项核对启动任务、服务所有权、数据变化和原版客户端订阅。离线联系人和拨号界面不能证明通话、短信或同步可用。
