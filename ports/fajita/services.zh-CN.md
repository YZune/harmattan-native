# 一加 6T 上的原版服务与驱动适配

[English](services.md) · [构建和配对](README.zh-CN.md) · [硬件](hardware.zh-CN.md) · [桌面验收](desktop.zh-CN.md)

## 从设备往上查

移植一项能力时，先从锁定的 PR1.3 文件系统找出启动任务、服务声明、插件和实际消费者。沿下面的路径逐层验收。优先让 6T 驱动提供原版程序已经使用的接口。如果板级差异以外还有缺失的系统接口，记录具体调用和原因，把兼容范围限于该调用者。保留原版服务的状态机、策略、数据库和客户端。

| 层次 | 已接入的原版组件 | 6T 边界和检查 |
|---|---|---|
| 设备 | DSME、MCE、qmkeyd2、timed、sensord | [输入](mode_device.h)、[时钟](time-device.c)、[环境光和接近驱动](fajita_apds.c)、[加速度计驱动](fajita_accel.c)接入本机设备。检查原版状态模块、心跳、按键路径、亮度、时钟和传感器读数 |
| 系统服务 | dbus-daemon、GConf、OHM、pcfd、sysuid、hald-addon-bme、PulseAudio | 检查总线名称、属主进程和加载模块。只启用[离线策略模块](sysuid.py)。缺少 Aegis 时，[DSME 适配](mode-peer.c)只认本次启动的 MCE |
| 会话服务 | ohm-session-agent、contactsd、commhistoryd、clipboard | 核对[原版任务](#会话服务)、播放信号、联系人变化、Telepathy 观察者和 X11 选区 |
| 框架和数据 | ContextKit、libbmeipc、Tracker、MServiceFw、QMAFW | [电池接口](bme-socket.h)提供本板只读状态。诺基亚 MainVolume 控制[板级增益](main_volume.h)。检查订阅值、查询结果、播放资源和 PCM 计数 |
| 客户端 | applauncherd、M booster、Home、应用、mcompositor 和 Nokia Swipe | 复用同一桌面。服务通过后，再核对进程、实际交互、[中间帧和时序](mcompositor.zh-CN.md) |

## 两条总线

原版 `/etc/init/group-dbus.conf`、`/etc/init/dbus.conf` 和 `/etc/init/xsession/dbus.conf` 将系统服务与图形会话分开。[PID 1](session.h)先启动前台运行的原版系统守护进程和 GConf，再启动独立的原版会话守护进程。普通桌面、回放、性能监测和常驻打包走同一路径。独立的非桌面诊断保留自己的会话配置。

| 总线 | 套接字 | 启动时核对的名称 |
|---|---|---|
| 系统 | `/var/run/dbus/system_bus_socket` | GConf、DSME、MCE、timed、sysuid 的 `com.nokia.system_ui`、OHM、资源管理器、pcfd、`com.nokia.SensorService`、`com.nokia.bme`、`org.pulseaudio.Server` |
| 会话 | `/tmp/bus` | MServiceFw、Tracker 存储、Files、Files.Index、Applications、Userguides、sysuid 的 ScreenLock、`org.maemo.mcompositor.context`、OHM 会话代理、播放管理、contactsd 和两个 CommHistory 名称 |

两条总线都以 UID 1000 运行。系统总线还接受 PulseAudio 专用账号，它只能持有 `org.pulseaudio.Server`。6T 的 RAM 环境没有完整的 Upstart、Aegis 和特权激活助手。[系统配置](message_bus.py)保留原版监听地址、EXTERNAL 认证、限制和默认拒绝规则，只开放已移植的名称和回调。系统服务目录只有 GConf 和按需激活的 SystemInfo，两者均不提权。应用仍从[会话目录](build.py)激活。按键注入、系统电源请求和蜂窝授时仍受限。

[只读检查程序](bus-check.cpp)核对两个总线实例的 ID 不同，逐项查询唯一连接、UID、PID，并检查另一条总线上没有同名服务。它直接向文件索引器的唯一连接请求状态。主机现将系统总线的 11 个名称、会话总线的 13 个名称与 PID 1 从进程和模块取得的记录交叉核对。sysuid 和 ohmd 各自跨两条总线，四个索引名称属于同一个进程。独立的触觉专项额外检查两个系统总线名称。

## 环境光与接近传感器

6T 通过 SDM845 传感器 DSP（SLPI）读取传感器，原版 RM-696 软件则要求本机提供 APDS 设备。[板级服务](sensor_dsp.h)只为传感器 DSP 启动 HexagonRPC。[AArch64 读取程序](ssc-reader.c)通过 libssc 发现传感器，接收环境光与接近状态的变化及加速度计的连续采样。两个进程都以 UID 1001 运行。读取程序继承板级服务为两个设备分别打开的独占写入端。诺基亚服务与桌面策略仍由原版组件负责。

[驱动](fajita_apds.c)提供 `/dev/apds990x0`，将照度四舍五入为整数 lux，将远、近两种状态分别映射为 0 和 1023。未使用的原始值字段保留为零。两路都取得首样本后，每次打开设备都可以读取一条 [14 字节记录](apds_sample.h)，后续各自独立接收可读通知。一次读取前的多次变化合并为最新状态。传输进程退出后，读取返回错误。此前固定返回无遮挡的拦截已移除。

PID 1 依据 `/etc/init/group-mce.conf` 和 `sensord.conf` 的顺序启动 MCE 和原版 `/usr/sbin/sensord`。两者初始化时都会同步读取设备，因此 PID 1 最多等 18 秒取得首样本，期间继续监测设备。超时后保留诊断能力，验收失败。桌面会话单独计时。两条消费路径分别负责不同的工作。

* MCE 加载原版环境光亮度过滤器和接近模块。面板仍由设置中的五档亮度控制。面板自动调光和放入口袋时的行为尚未验证。
* sensorfw 加载原版环境光和接近适配器及传感器通道。Qt Mobility 通过 MeeGo 插件、libsensorclient、系统总线和 `/tmp/sensord.sock` 接收数据。此服务向 ContextKit 提供 `Environment.IsDark` 和 `Environment.IsBright`。

[验收程序](sensors.py)检查服务属主、模块映射、DSP 计数和以 UID 1000 运行的 [Qt 客户端](sensor-check.cpp)。第一次接近订阅开启通道，第二次订阅读取带时间戳的当前值，覆盖设备始终无遮挡、没有状态跳变的情况。客户端要求两路时间戳都有效，逐项对照独立读取的设备值，并检查原版明暗阈值。两路都收到样本后，普通验收允许读数不变。原版环境光通道将缓存照度初始化为零，只转发变化。持续黑暗时，即使设备与 ContextKit 一致，新接入的 Qt 光线客户端也可能收不到时间戳。报告会区分样本不一致与插件缺失，验收仍要求两路时间戳有效。完整的设置、桌面和应用回放都并行使用交互会话已有的 90 秒观察窗口，以接收启动后实际发生的照度变化。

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

## 电池状态与省电模式

原版 `/etc/init/bme.conf` 在诺基亚设备上选择 `bme_RX-71` 和 `rx71.so`，直接控制该板的 GPIO、充电芯片和电量计。6T 的[只读接口](bme-socket.h)读取 bq27411，并在充电器在线标志可用时一并读取。它通过 `/tmp/.bmesrv` 应答 PR1.3 `libbmeipc` 的 `0x8003` 状态查询，状态变化时递增 `/tmp/.bmeevt` 的相应计数器。128 字节状态中包含实测电压，单位为 mV。此接口不写充电控制。

* 原版 `hald-addon-bme` 读取上述数据，持有 `com.nokia.bme`，广播 `battery_state_changed`。桌面缺少完整的 HAL 设备管理器。[私有接口](battery-hal.c)只接受原版插件对单个电池对象的连接，处理 libhal 直连所需的 `AddonIsReady` 和 `SetMultipleProperties`。它不枚举硬件，也不代发 BME 信号。
* MCE 加载原版 `libbattery.so` 和 `libpowersavemode.so`。[检查程序](bus-check.cpp)向 MCE 的唯一连接查询 `get_psm_state`。验收将插件 PID、HAL 属性和信号与原版 [ContextKit 和 QmBattery 客户端](retail-ui.zh-CN.md#电池与充电指示)的读数交叉核对。低电量和充满标志由电量计提供，损耗和时间估计保持未知。

原版插件通过 `battery.charge_level.design` 上报电量格数的满刻度。使用 93% 充电样本时，它上报 93/100，发出的信号为 93、100、93，而 `last_full` 为零。把这个历史字段当作满刻度，导致首次会话回放缺少 HAL 观测记录。修正后，原版插件在隔离 ARM32 环境下通过了 93% 充电和 100% 已充满两组样本核对。

## 系统音频与扬声器

[锁定的 PR1.3 服务](pulse_service.py)沿用 `pulseaudio.conf` 的 `/usr/bin/pulseaudio --system`，在提供本地套接字前降权到 UID 和 GID 1002。原版启动前脚本会配置 OMAP 音频 FIFO，`system.pa` 依赖诺基亚 ALSA 声卡、通话、无线和麦克风路径。保留原版配置供核对，只加载明确列出的 6T 配置。原版程序的 ELF 依赖包含部分未启用的模块，映射这些库不会启动相应设备。

* PR1.3 客户端通过本地 Unix 套接字提交音频。原版 `module-match` 和 `module-null-sink` 负责音频流匹配和按时钟输出的 48 kHz 立体声混音。该固件没有管道输出模块。[非特权 ARM32 客户端](pulse-output.c)只读取 `fajita.monitor`，通过内存管道把混音交给 [PCM 进程](sound.h)。后者控制 ADSP、WCD934x 和 TFA9894 物理通路。桌面不再保留第二套服务器或直放回退。独立硬件诊断沿用原有服务。
* 原版 `module-meego-parameters` 按当前模式的相对链接找到扬声器参数。`module-meego-mainvolume` 在 PulseAudio 本地 D-Bus 连接上提供 `com.Nokia.MainVolume1`，设置和 sysuid 共用它。[板级客户端](main_volume.h)核验对端，一次性设置初始档位，随后监听 `StepsUpdated`。沿用 6T 的六档受限媒体音量，从静音到满幅的 5/16。PCM 进程在混音后只施加一次增益。诺基亚扬声器曲线和通话路由未启用。
* 主机核对系统总线属主、套接字对端、模块映射和 `/proc/PID/status` 中四组 UID、GID，确认均来自驱动启动的同一个服务进程。[桌面回放](desktop.zh-CN.md)分别检查控件、硬件增益和静音播放数据。PCM 计数不能证明外放可听或音质。

### 2026 年 12 月 16 日配对 6T 验收

离线桌面回放通过完整真机校验，覆盖 40 张画面、11 个系统总线名称和 8 个会话总线名称。电量计、原版插件、ContextKit 和 QmBattery 均报告 100%。插件报告 4271 mV，MCE 返回省电模式关闭。原版状态菜单和板级音量都按 1 → 3 → 1 变化。ARM32 提示音到达 PCM，记录到 6144 个有效帧，硬件指针前进，排空一次，未记录供数中断。Qt 光线客户端在观察期间记录到 7 次照度变化。

独立设置回放的 40 张画面通过检查，覆盖电池小程序、媒体音量 1 → 2 → 1 和四轮锁屏与解锁。应用回放的 40 张画面也通过检查，覆盖原版音乐播放器、静音、暂停和恢复。衰减前记录到 455680 个非静音 PCM 帧。两轮整体验收均未通过，原因是照度为 0 lux 时原版 Qt 光线客户端未收到时间戳。应用回放中 DSP 的 53 次光线采样没有出现整数照度变化。

三次临时启动均返回 fastboot，A/B 状态不变。五分钟交互版和常驻候选版通过离线核验，使用相同的 6596 个 PR1.3 原始输入和同一份硬件包，均未安装。本轮未人工验收画面、触控和听感，也未测试充电控制、低电量或省电模式切换。

## 触觉反馈

目前只有离线[触觉专项](retail-ui.zh-CN.md#专项短诊断)包含这项适配。日常桌面、常规键盘回放和常驻镜像沿用原来的服务与驱动。下方启动任务统计不含该专项。

PR1.3 的 `/etc/init/xsession/group-desktop.conf` 在 Home 之后启动 `immvibed`、`ngfd` 和 `mfeedbackd`。[PID 1](feedback.h) 以会话用户身份启动原版程序。两条路径共用原版 TouchSense 守护进程。

* **触控**　原版 `meegofeedbackd` 读取播放套接字、反应映射和 GConf 优先级。反应映射插件通过 `/dev/input/ts` 读取 Xorg 使用的同一份转换后触摸输入。振动后端通过 `libimmvibe` 与 `/var/run/immvibed` 下的请求和应答管道通信。主题效果、6,500 微秒延迟上限和 1,000 毫秒时长上限均来自原始文件系统。
* **通知**　[一次性客户端](ngf-check.c)通过 libngf 请求原版 `warning_tacticon` 事件。OHM 在系统总线上持有 `com.nokia.NonGraphicFeedback1`，通过通知和振动策略管理请求。原版 `ngfd` 在同一总线上持有带 `.Backend` 后缀的名称。[离线配置](feedback.py)保留原版总线、转换、资源、情景模式、ImmVibe 插件及事件文件。专项不启用声音播放、通话和背光控制。

锁定的 SDM845 驱动接受普通振动效果。RM-696 守护进程向 `/dev/input/vibra` 上传 32 个自定义周期效果，每个包含 306 个 16 位字，周期和时长均为 6 毫秒。[输入驱动](vibra_ff.h)实现原版接口，保留 Linux 的 SPMI 寄存器访问和故障处理，按板级配置使用 PMI8998 的 4,255 微秒载波周期。按[脉冲密度](vibra_wave.h)换算幅度，平衡和制动波形停止驱动。暂定上限为 18 档，每档 116 毫伏。马达响应和力度仍需上手对比。

主机核对原始输入、驱动构建和 32 个波形。[回传验收](feedback.py)还要求原版进程与模块、两个系统总线名称的属主、两个套接字和两条管道齐全，32 个效果槽均归 `immvibed`。通知需要收到 NGF 成功回执，通知与四次按键分别取样。使能、播放和电压寄存器的回读必须与驱动状态一致，启停次数必须配对。实际手感需单独确认。

2026 年 12 月 16 日，首个配对 RAM 候选版沿用键盘回放。USB 报告在传感器首批采样之后中断，未收到桌面帧或触觉结果，215 秒内也未确认配对手机返回 fastboot。原因未明，已停止且未重试。保留私有记录，继续真机工作前遵守[设备注意事项](README.zh-CN.md#真机边界)。独立的 `--probe feedback` 镜像仅通过离线检查。

## 会话服务

[输入清单](xsession.py)锁定 PR1.3 的 `/etc/init/xsession` 任务、原版程序、本地联系人插件和 CommHistory 激活文件。PID 1 导出会话总线的 PID 和地址，写入 `/tmp/session_bus_address.user`。启动 Home 后，以 UID 1000 按 `group-load-launcher` 的顺序启动[离线任务](xsession.h)。索引器、OHM 代理和 contactsd 保留原版 nice 值 5。PID 1 直接监测进程退出，RAM 环境暂未恢复 Upstart 按负载间隔启动、自动重启进程和重启系统的策略。

* **播放管理**　文件索引器启动后，`ohm-session-agent` 在会话总线上持有 `org.freedesktop.ohm_session_agent`，通过系统总线向 OHM 通知新会话。同一个 `ohmd` 加载 `libohm_media.so`，在会话总线上提供 `org.maemo.Playback.Manager`。[检查程序](session_bus.h)先订阅再调用 `GetMute`，核对该属主单独发出的布尔信号 `Mute`。
* **联系人**　`com.nokia.contactsd` 提供导入状态，本地运行原版生日、垃圾回收和修复插件。Qt Contacts 的 Tracker 引擎读取生日列表也需要 N9 的 Aegis 接口。[守护进程适配](contactsd-compat.c)核对运行中的程序文件，与通讯录共用[私有主目录属主检查](tracker_owner.h)，不授予元数据用户组权限。启动检查要求生日插件生成标记、回收插件写入查询文件，且活动导入列表为空。
* **通信历史**　两份原版 D-Bus 激活文件均指向 `commhistoryd`。同一 PID 必须持有 `com.nokia.CommHistory` 和 `org.freedesktop.Telepathy.Client.CommHistory`。原版 `CommHistory.client` 声明五条过滤规则。运行中的观察者返回 `Recover=true` 和四条规则，其中 Text 的句柄类型为 0、1、2，StreamedMedia 为 1，对应位掩码 7 和 2。桌面和电话回放均要求电话与信息两个进程加载 `libcommhistory.so.0`。
* **剪贴板**　原版 `clipboard` 通过 Qt 使用 X11 选区，没有独立的总线名称。[桌面回放客户端](session-check.cpp)写入测试选区，等管理器接管后退出，由第二个 Qt 进程读取并清空。

索引器取得全部 30 张测试照片的日期和尺寸后，回放经 Tracker 新增临时联系人，在 mKCal 中核对生日事件，再删除联系人，按 Tracker ID 核对同一事件的删除标记。检查程序只读打开日历。只有 `--desktop-check` 包含该客户端，报告只记录退出码，不含剪贴板或联系人内容。

2026 年 12 月 16 日，在隔离的 ARM32 QEMU 环境中，从候选镜像取出原版服务，配合 Xorg、Tracker、两条总线和临时主目录运行。已核对新增的五个名称、播放信号、观察者属性、剪贴板交接和生日增删。单独通过 D-Bus 激活 Telepathy 入口也能取得两个 CommHistory 名称。去掉会话代理后，播放管理名称消失。去掉剪贴板管理器后，交接失败。去掉属主映射后，contactsd 仍能注册，但没有生成事件。隔离环境未启动完整桌面和板级服务，整机总线检查如期未通过。离线会话不含 SIM、账号同步、通话或短信。

### 2026 年 12 月 16 日配对真机会话检查

测试前确认配对 6T 已回到 fastboot，A/B 状态与配对记录一致。临时 RAM 启动未启用触觉和无线功能。前两次桌面回放都核对了 24 个总线名称、四个新增进程、OHM 静音信号、空导入列表和四条观察者过滤规则。两次均通过剪贴板交接和生日增删检查。原版电话和信息各自加载了通信历史库。

前两轮均未通过全部验收。首轮拍到[充电横幅](desktop.zh-CN.md)，两张同日期缩略图顺序不同，且缺少 HAL 报告。下一轮 40 张画面和 93% 电量读数均匹配。Maliit 共八次采样，第 30,808 毫秒的首次采样在原版键盘窗口中出现差异。其余七次匹配，最终两张键盘裁剪也与先前基准完全一致。两次均在 190 秒后回到 fastboot，A/B 状态不变。自动回放不能确认实际触控和面板可见性。

独立构建复测保留相同程序、资源、回放时序和验收标准，通过了完整桌面和硬件核验。第 30,810 毫秒的第一次键盘采样匹配，八次源窗口采样、40 帧画面、30 张照片、系统总线 11 个名称和会话总线 13 个名称均通过。同一个 mcompositor 进程加载了 Nokia Swipe。电池插件上报 93/100 和 4,286 mV，与原版客户端一致。手机在 190 秒后返回 fastboot，A/B 状态不变。此前键盘采样差异的原因仍未确定。交互版和常驻候选版使用同一组 6,613 个原版输入和完全相同的硬件包，通过了离线核验，均未安装。

## 原版文件索引

原版 `/etc/init/xsession/group-load-launcher.conf` 启动 `tracker-miner` 任务。其 `tracker-miner.conf` 指定了这里使用的 `tracker-miner-fs`。原版 `tracker-store`、按需启动的 `tracker-extract`、MIME 缓存和 JPEG、MP3 提取插件由[构建清单](desktop.py)锁定。索引范围只包含临时系统可见的内容。桌面不挂载手机的个人数据分区。

`--desktop-check` 要求原版索引器最终返回 `Idle`，数据库中恰好有 30 张可用照片。另一次查询只选取有创建日期且尺寸为 480 × 854 的照片，核对全部文件名及按创建日期、文件名降序排列的结果。见[图库像素变化和音乐测试范围](desktop.zh-CN.md)。这不能证明所有媒体格式、长期数据库升级或用户媒体导入可用。

## 启动任务覆盖情况

2026 年 12 月 16 日，逐项对照 PR1.3 的 `/etc/init/xsession` 两组启动任务、桌面镜像的原件路径、打包程序和配对 6T 上的进程映射。任务可能有前置条件、多条命令或不同启动器。以下仅统计各项选取的目标，不按数量推算功能完成度。

| 常规桌面任务组 | 6T 已观察到的原版进程 | 目标程序未打包 | 其他任务 |
|---|---:|---:|---|
| `group-desktop`（26 项） | 10 | 12 | Upstart 管道、板级模块、开机动画和单点登录激活 |
| `group-load-launcher`（22 项） | 5 | 16 | 按条件执行的 `tracker-reindex` |

第一组已观察到 `dbus`、`timed`、`mthemedaemon`、`policy-cfd`、`applauncherd`、`mcompositor`、`sysuid`、`qmkeyd`、`meego-im-uiserver` 和 `mthome` 对应的原版进程。第二组为 `tracker-miner`、`ohm-session-agent`、`contactsd`、`commhistoryd` 和 `clipboard`。启动任务归属与总线地址要分开核对，例如 `timed` 随图形会话启动，在系统总线上提供服务。

## 尚需补齐

继续对照 PR1.3 的 `/etc/init`，按依赖顺序推进。

1. **传感器**　分别验证实际转动、遮挡、照度变化和稳定性。启用航向前先追踪磁力计和校准数据。
2. **电池与音频**　继续验证充电器插拔、低电量和省电模式切换。追踪其余路由策略、设备调校和反馈服务，单独验收扬声器听感。
3. **触觉反馈**　排查此前的会话中断，在手机上验收[两条触觉路径](#触觉反馈)。确认实际手感、力度设置和静默状态后再接入常规桌面。
4. **会话服务**　沿[通信历史观察者](#会话服务)继续追踪本地历史记录更新和原版客户端订阅。这条路径的离线回放目前只核对模块映射和观察者属性。后续冷启动时继续核对图库同日期照片的顺序和键盘首次采样。
