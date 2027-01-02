# 一加 6T 上的原版服务与驱动适配

[English](services.md) · [构建和配对](README.zh-CN.md) · [硬件](hardware.zh-CN.md) · [桌面验收](desktop.zh-CN.md)

## 从设备往上查

移植一项能力时，先从锁定的 PR1.3 文件系统找出启动任务、服务声明、插件和实际消费者。沿下面的路径逐层验收。优先让 6T 驱动提供原版程序已经使用的接口。如果板级差异以外还有缺失的系统接口，记录具体调用和原因，把兼容范围限于该调用者。保留原版服务的状态机、策略、数据库和客户端。

| 层次 | 已接入的原版组件 | 6T 边界和检查 |
|---|---|---|
| 设备 | DSME、MCE、qmkeyd2、timed、sensord | [输入](mode_device.h)、[时钟](time-device.c)、[环境光和接近驱动](fajita_apds.c)、[加速度计驱动](fajita_accel.c)接入本机设备。检查原版状态模块、心跳、按键路径、亮度、时钟和传感器读数 |
| 系统服务 | dbus-daemon、GConf、OHM、pcfd、sysuid、hald-addon-bme、PulseAudio | 检查总线名称、属主进程和加载模块。只启用[离线策略模块](sysuid.py)。缺少 Aegis 时，[DSME 适配](mode-peer.c)只认本次启动的 MCE |
| 会话服务 | ohm-session-agent、contactsd、commhistoryd、clipboard、smartsearch、tonegend、feedengine、immvibed、ngfd、meegofeedbackd | 核对[原版任务](#会话服务)、播放信号、联系人变化、Telepathy 观察者和 X11 选区 |
| 框架和数据 | ContextKit、libbmeipc、Tracker、MServiceFw、QMAFW | [电池接口](bme-socket.h)提供本板只读状态。诺基亚 MainVolume 控制[板级增益](main_volume.h)。检查订阅值、查询结果、播放资源和 PCM 计数 |
| 客户端 | applauncherd、M/E booster、Home、应用、mcompositor 和 Nokia Swipe | 复用同一桌面。服务通过后，再核对进程、实际交互、[中间帧和时序](mcompositor.zh-CN.md) |

## 两条总线

普通 RAM、新常驻候选和核心回放启动时，[原版 Upstart](upstart.zh-CN.md) 通过 `/etc/init/group-dbus.conf` 和 `/etc/init/dbus.conf` 启动系统总线和 GConf。6T 提前请求运行 `/etc/init/xsession/dbus.conf`，建立会话总线。两个守护进程均在原版 init 管理下前台运行。[板级进程](session.h)在客户端连接前核对套接字和进程归属。已装版本与隔离诊断单独验证。

| 总线 | 套接字 | 启动时核对的名称 |
|---|---|---|
| 系统 | `/var/run/dbus/system_bus_socket` | GConf、DSME、MCE、timed、sysuid 的 `com.nokia.system_ui`、OHM、资源管理器、pcfd、`com.nokia.SensorService`、`com.nokia.bme`、`org.pulseaudio.Server`，启用 Upstart 时另有 `com.Nokia.Telephony.Tones` |
| 会话 | `/tmp/bus` | MServiceFw、Tracker 存储、Files、Files.Index、Applications、Userguides、sysuid 的 ScreenLock、`org.maemo.mcompositor.context`、OHM 会话代理、播放管理、`com.nokia.FeedEngine`、contactsd 和两个 CommHistory 名称 |

两条总线都以 UID 1000 运行。系统总线还接受 PulseAudio 专用账号，它只能持有 `org.pulseaudio.Server`。6T 的 RAM 环境运行选定的 PR1.3 任务，未启用 Aegis 和特权激活助手。[系统配置](message_bus.py)保留原版监听地址、EXTERNAL 认证、限制和默认拒绝规则，只开放已移植的名称和回调。系统服务目录只有 GConf 和按需激活的 SystemInfo，两者均不提权。应用仍从[会话目录](build.py)激活。按键注入、系统电源请求和蜂窝授时仍受限。

[总线检查程序](bus-check.cpp)核对两个总线实例的 ID 不同，逐项查询唯一连接、UID、PID，并检查另一条总线上没有同名服务。它直接向文件索引器的唯一连接请求状态。主机将系统总线的 11 个基础名称和会话总线最多 14 个属主与独立采集的进程和模块记录交叉核对。FeedEngine 等待首启设置完成，Mapper 可保持休眠。启用 Upstart 时另核对系统总线上 Tones 服务的属主。sysuid 和 ohmd 各自跨两条总线，四个索引名称属于同一个进程。交互桌面和两种[触觉专项](#触觉反馈)还会核对通知策略与后端的两个系统总线名称。

### 按需激活的会话服务

新构建的所有 PR1.3 首启配置都使用[原版服务声明](../../core/pr13/session_services.py)。会话总线按需为 `com.nokia.MServiceFw` 启动 `mservicemapper`，为 `org.freedesktop.Tracker1` 启动 `tracker-store`。两项服务都已撤掉板级手工启动和固定等待。未加载首启任务的隔离构建及历史手工启动镜像保留各自的检查。

* 启动 X 前，两个名称都必须可激活且尚无属主。加载队列拉起文件索引器和联系人服务后，存储服务必须已有属主。常规检查仅向总线守护进程查询这两个名称。始终未触发的 Mapper 无需提供 PID。
* 仅离线 Desktop 回放在界面检查结束后发出两次解析请求。通过 `MServiceFwIf.serviceName` 解析 `ContactsInterface` 和 `ContentSearchInterface`，逐项核对完整服务名，两次回复必须来自同一个 Mapper 进程。原有图库查询继续核对 30 张照片的索引及元数据。
* [验收工具](message_bus.py)逐一核对已激活名称与原版程序、模块、UID 和 GID 1000、会话总线设置的激活环境是否吻合。报告不保留环境内容。原版 `stopped xsession` 事件触发会话总线停止，Mapper 在断开连接后退出。同一事件触发[投影后的 tracker-stop 任务](upstart.py)，在来宾 PID 命名空间内以 `user` 身份运行原版 `tracker-control -t`。板级只替代 Aegis 用户切换。
* 验收要求停止任务恰好成功一次，会话地址已清理，并通过预先打开的 PID 描述符确认进程实际退出。Desktop 的重复解析验证进程复用。异常退出后的恢复需要另行专项验证。

## 离线连接服务

按[配对的 7.3.9 RAM 回放流程](gles.zh-CN.md#配对真机单次回放与验收)单独运行 `connectivity`。诊断复用锁屏回放时序。普通构建、常驻桌面和图形验收清单均不增加该服务。继续遵守[无线限制](hardware.zh-CN.md)。

* 在 [原版 Upstart 网络组](upstart.zh-CN.md#从-device_lock_done-到-networks_started)中，`DEVICE_LOCK_DONE` 触发原版脚本依次启动 BlueZ 和 ICD2。由原版 init 监管这两个服务。事件和关机前均通过系统总线读取实际状态。蓝牙开关与连接数据业务分开验证。下述独立回放仍用原有启动器。
* PR1.3 的 `/etc/init/xsession/group-networks.conf` 在设备解锁后启动 `icd2`。[RAM 启动任务](connectivity.h)以桌面用户身份在独立网络命名空间中运行一次原版 `/usr/sbin/icd2 -l2`。[原版 GConf 文件](connectivity.py)指定九个策略插件和 WLAN_INFRA 的 EAP、WPS、WLAN、IPv4、NetworkManager 五个网络插件。镜像不含已保存的接入点、蜂窝插件和 DHCP 脚本。总线允许查询状态，拒绝首次启动时请求 MCE 改变无线状态的调用。
* WLAN 插件调用 `com.nokia.wlancond`。原版守护进程在取得总线名称前需要内核提供 `nl80211`。[7.3.9 配置](kernel739/fajita.config)将 cfg80211 编为模块，锁定的包没有收录该模块。MSS、IPA 和 ath10k 未编入内核，[设备树](build_linux739.py)也禁用了这三项设备。诊断只执行 `wlancond --version`，不模拟网卡，不生成网络列表，不传入凭据。
* [Rust 板级检查](connectivity.rs)读取实际设备树、两段保留内存的描述，以及内核导出的 RMTFS 客户端编号、地址和长度。起始于 0xf5b00000、长度为 0x202000 字节的保留区扣除两端保护页后，从 0xf5b01000 开始可用 2 MiB。检查不打开共享内存、校准数据或块设备。只允许存在回环接口。[ARM32 观察器](bus-check.cpp)通过 PR1.3 libnl 读取通用 netlink 协议族列表，并按唯一属主查询 ICD2。验收核对总线名称、原版进程和插件映射。

配对 6T 上，同一个 UID 1000 进程加载了全部五个网络插件和九个策略插件，在系统总线上持有 `com.nokia.icd`、`com.nokia.icd2`、`com.nokia.icd2.context` 和 `org.freedesktop.NetworkManager`。首次锁屏前和解锁进入计算器后，`state_req` 均返回零，PR1.3 ContextKit 订阅方从 `Internet.NetworkState` 读到 `disconnected`。两次都查到 `nlctrl`，均未查到 `nl80211`。手机在 77 秒后回到 fastboot，双槽状态不变。

独立的 `wlancond` 回放沿用同一离线内核。保留与 `bundle` 同级的配套 `obj` 目录。该诊断仅增加经摘要核验的 `rfkill` 和 `cfg80211` 模块，以及监管数据库和签名文件。[观察器](wlancond-check.c)在独立网络命名空间中只跟踪自己启动的非特权 ARM32 子进程。[Rust 核验器](connectivity.rs)只接受固定的系统调用结果，不在报告中记录进程内存、地址、接口名或报文。

配对 6T 上，PR1.3 libnl 两次都找到 `nl80211`。前台运行的原版 `wlancond` 打开两个通用 netlink 套接字，成功加入两个多播组。获取接口序号和硬件地址的请求均返回 `ENODEV`，守护进程以状态 1 退出，未持续持有总线名称。手机在 78 秒后通过配对返回检查。该结果验证了无 WLAN 网卡时的控制接口。[真机驱动阶段](hardware.zh-CN.md#配对的-739-无线诊断)还需在实际设备上两次检查服务属主。

原版 `wlancond` 4.0.105+0m8 还有条件调用 `/usr/bin/wl1271-cal` 的分支，并访问 `/sys/devices/platform/wl1271/` 下的扫描参数。这些路径对应 N9 硬件。诊断不包含该校准程序，不能证明与 6T 的 WCN3990 兼容，也无法解释历史崩溃，未测试扫描、关联或 DHCP。

### 离线蜂窝注册

使用离线内核包，按[配对的 7.3.9 RAM 回放流程](gles.zh-CN.md#配对真机单次回放与验收)单独运行 `CASE=cellular`。沿用锁屏时序和已有板级检查。只有这项诊断增加 PR1.3 原版 GPRS 插件、两份 GConf 文件和 CSNet 的 ContextKit 声明。默认桌面、WLAN 和标准图形验收清单保持原样。

N9 的 `csd` 插件依赖 Nokia ISI，6T 离线镜像没有这条传输链路。[Rust 设备适配器](cellular/lib.rs)以 UID 1000 在独立网络命名空间中运行，向系统总线提供只读接口子集。为直接使用原版库，适配器编译为 ARM32。[Qt 绑定](cellular.cpp)调用原版客户端，[Rust](cellular/bus.rs)处理 D-Bus 消息、错误和带类型的属性字典。保留原版程序、库、素材与交互。只有 init 启动的观察器能通过继承的套接字推进编译时固定的事件序列。

| PR1.3 使用方 | 验收要求 |
| --- | --- |
| `libcellular-qt` | 无卡、需要 PIN、需要 PUK、就绪时，SIM 查询和变化通知须一致。观察器显式订阅信号格变化，使用原版 Qt 枚举核对注册状态，包括合法的 `UnknownStatus` 值 −1。 |
| ContextKit 和 `sysuid` | 注册、服务、运营商名称与信号格跟随合成状态。两个制式键均留空，分组数据保持关闭。桌面及首次锁屏前后的四格信号须与原版 Blanco 图标像素一致，第二次锁屏须显示原版无卡图标。 |
| `icd2` | 首次成功查询 GPRS `GetAll` 的进程须同时持有 ICD2 服务名并加载六个网络插件和九个策略插件。两次检查的活动连接数均为零，`Internet.NetworkState` 均为断开。 |

[回放](cellular/replay.rs)在首次锁屏前检查 19 次状态，覆盖搜索、本地注册、信号变化、掉网、拒绝注册、关闭无线、漫游和重复事件。适配器释放三个 CSD 服务名并在新连接上重新取得，ContextKit 提供者持续运行。清空状态后，适配器拒绝旧事件并重新注册。解锁进入计算器后，由新观察器检查保持的注册状态、失网和拔卡。合计 22 个观察点，其中一项跨锁屏重复核对。

`460/00` 与 `CMCC Test` 均为中国大陆、中国移动的合成测试值。诊断不读取或提交 SIM 身份及口令，不配置 APN、不激活数据、不改路由、不拨号、不收发短信。结果无法证明实际 LTE、IMS、VoLTE、紧急呼叫或网络覆盖。继续遵守[无线限制](hardware.zh-CN.md)。

配对 6T 上两次独立构建的 7.3.9 RAM 回放均通过 22 个观察点和 8 张画面检查，分别在 78 秒和 80 秒后回到 fastboot，双槽状态不变。两次冷重建均复现了各自的启动镜像、硬件包和清单。单独运行 `connectivity` 时仍为五个网络插件，对照镜像的 9,505 个原版输入与蜂窝镜像逐一相同。本专项核对回读画面，人工操作和完整 L4 验收另计。

## 通过 ICD2 使用蜂窝数据

日常桌面提供接入点和 GPRS 上下文接口，仅接受原版 ICD2 属主的连接请求。以下扫描、libconic 请求、定时断开和浏览器检查均属于[独立诊断客户端](cellular/mobile_check.rs)。

[真机蜂窝镜像](hardware.zh-CN.md#通过-icd2-使用蜂窝数据) 保留原版 ICD2、GPRS 网络插件、连接设置库、互联网设置、GPRS 接入点编辑器、libconic 和 Qt ICD 联网插件。N9 的 CSD 后端依赖原机基带。[ARM32 Rust 适配层](cellular/mobile.rs) 在系统总线上提供这些组件需要的 SIM 状态、CSNet 注册状态和单个 GPRS 数据上下文。原版 GPRS 插件通过比较 `sim_imsi` 和 SIM.Identity 来匹配接入点。两端使用相同的 RAM 临时标签，不向 SIM 卡查询 IMSI。原版状态目录没有 LTE 标签。

原版 MCE 需要 RAM 文件系统中可写的 `/var/lib/mce` 目录才能报告请求的无线电状态。Rust 客户端请求 ICD2 搜索 GPRS 接入点，通过 libconic 请求 CMNET。临时配置将 `ask_password` 设为关闭。该请求仅在本次会话有效，接入点配置中的自动重连仍保持关闭。

这个镜像允许启动原版 `conndlgs`，供 GPRS 插件完成认证。联网期间，`Properties.GetAll` 返回当前 IP、DNS、网络接口和 Linux 字节计数。浏览器可以单独持有连接引用。测试结束时，客户端在仅有一个接入点的总线上，使用原版互联网设置的 ICD2 `disconnect_req` 用户断开标志。ICD2 随后请求 `Context.Delete`。适配层等待 WDS 停止并清理临时网络配置后才发出断开和删除信号。

只有原版 ICD2 进程能创建数据上下文、设置 `cmnet` 并请求连接。[高权限 Rust 适配层](baseband/mobile.rs) 通过私有套接字接收固定请求，负责 WDS、RMNET、路由和 DNS。只有拿到真实地址并配置成功后，才通过 Connected 信号通知网卡和地址。N9 的上下线脚本需要执行路由命令并更新 dnsmasq。此处由适配层核对驱动已配置的网络，无需给 ICD2 分配网络管理权限。[离线蜂窝回放](#离线蜂窝注册)和底层 `data` 镜像仍可独立使用。

### 信号格数

蜂窝联网期间，独立的 [NAS 客户端](baseband/signal.rs) 约每 5 秒采样一次当前 LTE 小区的 RSRP，不占用 WDS 应答通道。PR1.3 提供五格信号，没有 LTE 分档。适配器从 −140 dBm 起显示一格，达到 −120、−110、−100 和 −90 dBm 时分别增加一格。缺失或无效的样本会清除读数。CSD 的 SignalBars、SignalBarsChanged 和 ContextKit 的 Cellular.SignalBars 使用同一份状态。一加 6T 真机报告五格，原版互联网连接页也显示五格图标。较低档位与边界变化目前仅经过主机测试。

### 语音服务接口

离线 OverlayFS 桌面保留原版 `/etc/prestart/nokia.conf` 里优先级为 1 的 CallUi。两个原版 D-Bus 激活文件都请求 `/usr/bin/invoker --type=m /usr/bin/call-ui -prestart`，由原版 M booster 以会话用户身份运行。回放核对预启动顺序、程序和 booster 映射及进程身份。这只验证应用启动，离线蜂窝策略仍拒绝通话。

日常与常驻 OverlayFS 桌面沿用同一份 `nokia.conf` 与 M booster CallUi 生命周期。[语音适配器](baseband/mobile.rs)不再直接拉起或重启 `/usr/bin/call-ui`；改为由[电话适配器](cellular/phone.rs)在电话账户就绪后接入或通过 D-Bus 按需激活 `Com.Nokia.Telephony.CallUi`，并核对持有者是同时映射了 `libmbooster.so` 和 `/usr/bin/call-ui` 的 `applauncherd.bin`。`libfajita-session.so` 的 `creds_confine2()` 会把被 boost 的 CallUi 绑定到单核、设置 `M_USE_SOFTWARE_RENDERING=1`、加载 `libfajita-call-pixmap.so`，并仅对 `CALL_UI` 转发预链接的 `QMeeGoLivePixmap` 接口（其他应用保持原样转发）。会话总线对端适配器（`libfajita-call-peer.so`）为被 boost 的 CallUi 赋予与 `messaging-ui` 相同的会话内 Cellular 标签。非 Overlay 的 `phone`/`incoming` 隔离诊断阶段仍保留原有直接启动路径。

日常 OverlayFS 上，桌面客户端可能在 IMS 注册前激活 Mission Control。硬件确认语音信道空闲后，系统总线才有实际的 Call 和 SMS 持有者。过早请求 Ring 可能使账户保持断开，管理器也可能在 CallUi 启动前退出。

Mission Control 仍可独立激活。仅日常版 Ring 服务通过[电话适配器](cellular/phone.rs)的激活入口启动。适配器先在系统总线上订阅最后发布的 SMS 的持有者变更，再检查当前归属。它在核对 UID 1000 和 `/bin/telephony` 可执行文件前后，均要求 Call 和 SMS 由同一个进程持有。若缺少任一名称、进程号改变或超时，则停止激活。激活进程沿用原有 24 秒电话启动时限，在原进程内执行原版 `/usr/lib/telepathy/telepathy-ring`，自身不申请任何服务名。无卡时硬件保持被动观察，桌面启动任务无需等待 Ring。

电话服务持有 Call 和 SMS 后，请求同一会话总线启动或复用 `org.freedesktop.Telepathy.ConnectionManager.ring`。它核对 UID 1000 和可执行文件，随后持续检查管理器的进程号。只有该进程持有 `ring/tel/ring` 连接且已确认的 Mission Control 进程持有 AccountManager 后，才启动 CallUi。

电话错误码 61、62 和 35 分别表示首次激活或查询持有者失败、首次服务身份核验失败，以及管理器退出或更换。持有者丢失后，适配器不会重试激活。独立电话诊断没有 Ring 激活文件，仍由适配器启动和监控子进程。

PR1.3 通过 org.freedesktop.Telepathy.Client.CallUi 启动 /usr/bin/call-ui。原版 ring 连接管理器调用 com.nokia.csd.Call，路径为 /com/nokia/csd/call。CreateWith 接受字符串和无符号标志，返回对象路径。Coming 和 Created 携带路径及字符串。com.nokia.csd.Call.Instance 上的 CallStatus 携带三个无符号整数。Answer 和 Release 不带参数，作用于指定通话实例。[单次试拨](hardware.zh-CN.md#中国移动试拨) 在这些接口下层执行，不能证明原版电话操作和双向音频已可用。

Ring 预先创建 1 到 7 号通话对象。[来电适配器](baseband/voice.rs) 为每次单路语音来电分配一个新的实例。主机测试覆盖明确接听、拒接、挂断以及基带编号和对象槽位复用后旧请求失效。只有基带另行报告通话已激活，才认定接通。专用电话镜像已把原版客户端接到此适配器。无人操作时不会接听来电。

[原版 CSD 接口的 Rust 适配器](cellular/phone.rs)在确认网络注册成功且通话列表为空后启动。它发布已经确认的调制解调器、SIM 和服务状态。SSC 属性表为空时，CallUi 会返回请求标识，但请求不会继续。呼出测试沿用 PR1.3 通话记录应用的 `RequestCallToContact` 接口，联系人名称留空，不请求视频。Mission Control 把通道交给原版 CallUi。只有本次启动的 Ring 进程能提交限定范围内的 CSD 操作。来电测试不提供主叫号码。远程接听会等到 CallUi 发出 `NewCall` 后才调用 `AnswerCall`。发送 QMI 接听指令前，适配器再次读取通话列表。

来电 RAM 镜像使用原版程序的本地主题、Qt 光栅渲染和本机 PulseAudio 套接字。启动器在 Qt 创建工作线程前将进程绑定到一个可用的 CPU，并直接检查自己启动的子进程的退出状态。仅在本次来电获得单独授权且确认进程退出时，才允许继续[声学测试](hardware.zh-CN.md#ram-中的-pr13-原版电话)。此路径绕过 Ring 接听，须单列结果，不能算作原版界面接听通过。

CallUi 使用 `QMeeGoLivePixmap` 绘制来电状态栏。6T 的离线来电复现中，原版图形插件报告缺少 `EGL_KHR_lock_surface2`，进程在接听请求发出前中止。来电镜像的启动器只在 CallUi 中加载[本地图像适配器](cellular/call_pixmap.rs)。四个接口使用 PR1.3 Qt 的 QPixmap 和 QImage，仍由原版程序绘制。该实现不导出 PowerVR 共享句柄，锁屏客户端暂时无法导入这块通话状态栏。其他应用沿用原有图形库。

6T 内核没有 N9 的 Aegis 服务。[本地权限适配器](cellular/permission.rs)在配对通话镜像中为 CallUi 分配独立主组。会话总线通过 Unix 套接字读取真实 UID 和 GID。Mission Control 的适配器把 Cellular 标签解析到这个组，通道创建和分发仍由原版访问控制策略判定。在隔离的 ARM 环境中，原版客户端请求能到达 Ring，普通用户进程独立发起的请求则被拒绝。系统总线、离线桌面和已安装系统均不使用这一映射。

日常 OverlayFS 运行原版 `xsession/dbus` 任务。除总线上的名称与消息权限外，Mission Control 还会单独调用 `GetConnectionCredentials` 查询对端身份。来宾没有 N9 的 `/sys/kernel/security/creds/read` 接口。[登录适配器](aegis_exec/lib.rs)仅为完全匹配的会话总线命令加载 `libfajita-call-peer.so`，该库加载后立即清除预加载变量。采集验收在会话发布前核对持有套接字的进程确实映射了该库的可执行段。此项检查仅覆盖适配器交接，实际通话与短信收发仍须另测。

[听筒和麦克风适配器](baseband/handset.rs)采用 [6T 通话路由](https://gitlab.com/sdm845-mainline/alsa-ucm-conf/-/blob/45cb4c634e534ddfb255e85162fe705f94a23015/ucm2/OnePlus/fajita/VoiceCall.conf)。适配器打开声卡 0、设备 6 的 VoiceMMode1 双向音频流，将无主机播放流的应用指针前移一个周期，启动两个流并分别确认 ALSA 返回 `RUNNING`。启动动作会启用 WCD934x 编解码器的 SLIMbus 通路。DSP 将下行送到 RX0 听筒，上行从 ADC4 经 DEC7 传送。听筒使用 WCD934x RX0 数字音量 84（0 dB），扬声器音量和上行增益保持不变。适配器在结束时恢复改过的控制项，不录制语音。仍需通话双方分别确认能否听清语音。

### 日常 RAM 桌面短信

原版 `messaging-ui` 注册 `com.nokia.Messaging` 和 Telepathy 的 Messaging 处理程序。Mission Control 使用原版 `Messaging.client` 的文本通道过滤规则和 `ring/tel/ring` 账户。会话总线按内核报告的对端 PID、PR1.3 启动器可执行文件以及 M booster 和目标应用（`messaging-ui` 或 `call-ui`）的可执行映射识别它们。只有这两个客户端共用本地 Cellular 标签。启动器和其他应用的 Linux 用户组保持不变。

Ring 生成 SMS-SUBMIT 分段。[ARM32 CSD 适配器](cellular/sms.rs)在系统总线上核实 Ring 进程身份后接受 `com.nokia.csd.SMS.Send`。原版 Ring 传入客户端、TPDU 数组和短信中心（`saays`），等待消息 ID 和状态（`si`）。私有顺序包套接字每次传给 [WMS 客户端](baseband/sms.rs)一个 TPDU，使用默认短信中心并请求通过 IMS 发送。超时或被拒绝均不自动重发。基带接受分段后，若需确认对方收到，仍要另查送达依据。

本地 LTE 和 IMS 注册成功后，WMS 使用独立的 QRTR 套接字。适配器保存点对点路由，请求基带转交并确认 0 类、1 类和无类别短信，正常会话结束前恢复路由。不枚举、读取或删除 SIM 卡和基带内已存的短信。[分段收集器](cellular/text.rs)最多同时处理四条短信，每条最多十二段。6T 转交的是裸 DELIVER TPDU，短信中心放在单独的 WMS 字段中。适配器还支持随 TPDU 提供的 GSM 短信中心前缀。它把号码和地址类型传给原版 Ring 的 `com.nokia.ShortMessageHandler.IncomingTpdu` 方法。解码器要求短信中心非空，解码成功时返回 `0x100`。原版 commhistoryd 的 Telepathy 观察者负责更新历史。短信与设置一样，仅在本次 RAM 会话内保留。

在同一轮实时记录中检查 `PHONE sms=ready` 和 `restored`。有短信流量时，[验收程序](baseband.py)要求基带接受每个提交的分段，且 Ring 回调的段数与已接受和已接收的段数逐项相符。空闲会话只能验证服务启停。端到端验收还要在原版「信息」的同一会话中确认指定查询和对应回复。报告中不记录号码、正文或用户标识。

**请等账户上线后再打开「信息」。** 两轮测试中应用未注册文本处理程序，其中一轮确认账户上线时应用已经在运行。等账户上线再启动应用的几轮都成功注册了处理程序。提前打开应用仍有限制。

配对 6T 的三次授权查询均取得一次基带确认、一次 Ring 回调和对应的发件记录。第一版未识别短信中心单列的来信分段。第二版重组了两段真实 UCS-2 来信，但传给 Ring 的短信中心为空，该轮短信验收失败。修正后，在 6T 的只收不发测试中逆序注入两段合成数据，Tracker 中的 123 个字符与测试原文完全一致。

最后一次实网查询通过原版「信息」接口发出。WMS 收到查询对象发来的两个裸 UCS-2 TPDU，短信中心单列。原版 Ring 确认解码整条短信，Telepathy 发出收信通知。只读查询 Tracker 确认，发出的查询和非空回复位于同一会话。从 USB 收到基带提交记录到收到 Ring 收信确认相隔 3.25 秒，其中包括网络、运营商处理和 USB 回报时间。日常镜像不含合成数据和自动查询。

## 原版 WLAN 连接路径

[配对联网测试](hardware.zh-CN.md#配对的-739-无线诊断)在 RAM 中调用 PR1.3 原版连接服务。它沿用离线诊断中的五个网络插件和九个策略插件，原版守护进程可以访问已注册的 WCN3990 和 `nl80211`。不安装 N9 校准程序，也不引入替代的认证服务。

1. 驱动稳定后，原版 `wlancond` 在系统总线上持有 `com.nokia.wlancond`。原版 MCE 加载 `radiostates` 模块，在出厂默认设置中关闭蜂窝数据。接收 IAP 之前核对总开关和 WLAN 状态位。
2. 启动 PR1.3 的 `eapd.real` 和 `icd2`，核实三个服务名的属主均为对应的 UID 1000 进程。仅为这些网络进程及其 DHCP 子进程提供所需的网络能力。桌面和 IAP 客户端仍以普通权限运行。
3. [Rust 客户端](wcn739/connect.rs)通过配对线缆接收一次网络名和 WPA 口令。它用原版 `libconnsettings` 写入单个临时 `WLAN_INFRA` 配置，调用原版 `libconic` 的 `con_ic_connection_connect_by_id` 并在连接期间保持运行。总线、凭据和配置仅存在于 RAM 会话。只在可信 USB 线缆上输入凭据。
4. 原版 IPv4 插件调用原版 `udhcpc`。N9 的 DHCP 脚本依赖可写的系统配置和 `dnsmasq`。针对 RAM 环境的[租约回调](wcn739/lease.rs)只处理 `wlan0`，校验并设置地址、掩码、网关和 DNS，再发送原版 `autoconf_changed` 信号。它不配置其他接口。
5. 验收要求原版客户端收到指定 IAP 的连接成功事件，60 秒后再次核实总线属主和 MCE 状态，持续采集载波、租约、地址、掩码与默认路由并交叉核对。新启动还通过[只读 GET_INTERFACE](wcn739/interface.rs)两次核对关联网络名称，仅回传匹配结果和频段。以上证明局域网连接。互联网访问、漫游、持久化和长期稳定性需要单独验证。

## 原版浏览器与公网访问

[日常 RAM 桌面](hardware.zh-CN.md#日常-ram-联网)和[公网检查](hardware.zh-CN.md#公网检查)都启用 PR1.3 的 DNS 解析模块和 Qt ICD 网络插件，在 RAM 中链接锁定的 CA 证书包。两者每隔 120 秒复核关联网络。日常模式由用户自行启动应用，镜像不含网页测试客户端和截屏代码。

只有公网检查自动打开网页。浏览器和引擎保留原版 ARM32 软件栈。监控程序按 `browser.desktop` 的启动方式执行 `/usr/bin/invoker --type=m /usr/bin/grob URL`，每次打开网页都核对 QtWebKit 库和进程属主。使用 MCE 的常规临时亮屏请求，仅在浏览器位于前台时每页最多回读两帧。需要检查画面中的地址、正文和错误提示。仅凭进程和地址栏无法确认页面加载成功。

独立的[普通用户客户端](wcn-web.c)绑定 `wlan0` 的 DHCP 地址。第 0 秒、第 24 秒及此后每满 120 秒交替请求 Apple 成功页和 Example Domain。检查证书链、主机名、HTTP 200 和[预期正文](wcn739/web.rs)，不跟随重定向。状态日志不传输网络地址、凭据或响应正文。每 120 秒核对一次网络身份，每 300 秒复查服务属主。电脑按 USB 实际到达时间复核。间隔采样可以判断各采样时刻的可达性，无法排除两次采样间的短暂中断。

浏览器分别访问 CERN 的 HTTP 首页和 Example Domain 的 HTTPS 页面。DNS 解析配置和 CA 证书包均在内存中提供。[原版 Qt 4.7.4 证书加载逻辑](https://raw.githubusercontent.com/qt/qt/v4.7.4/src/network/ssl/qsslsocket_openssl.cpp)会搜索 `/etc/ssl/certs` 等目录，RAM 会话把已核对的证书包链接到该目录。在浏览器两次观测结束后，[ARM32 Qt 诊断](wcn-qt.cpp)在首次匹配租约后的第 90、144 和 168 秒依次检查默认 CA 数量，再通过同一个 QtNetwork 库验证到两个 HTTPS 站点的 TLS 连接。握手不发送应用数据，失败时不会添加证书例外。Qt 诊断、浏览器画面和独立 HTTPS 响应分别记录。

`web.engine_modules` 按每次访问分别列出 `QtWebProcess` 加载的库。每个库的进程号必须与本次观测到的网页引擎一致，用户和组编号均须为 1000。两页都应检查 ICD 插件、QtNetwork 和 DNS 模块，HTTPS 页还应检查 SSL 库。加载记录可用于定位页面失败的原因，证书是否有效和网页是否显示成功仍需分别验证。

两轮 1800 秒测试中，原版浏览器均显示了 CERN 首页的标题、正文和四条链接，访问 Example Domain 时均停在证书不受信任警告。将画面还原为 480 × 854 后，去掉顶部 36 行状态栏，两轮对应的四对画面逐像素一致。第二轮原版 Qt 读到 118 张默认 CA 证书，对 Apple 返回 `SslHandshakeFailedError`，对 Example Domain 返回 `UnableToGetLocalIssuerCertificate`。未添加证书例外。画面回读只覆盖自动打开网页，尚未现场确认屏幕可见性、触控和链接跳转。

## 环境光与接近传感器

6T 通过 SDM845 传感器 DSP（SLPI）读取传感器，原版 RM-696 软件则要求本机提供 APDS 设备。[板级服务](sensor_dsp.h)只为传感器 DSP 启动 HexagonRPC。[AArch64 读取程序](ssc-reader.c)通过 libssc 发现传感器，接收环境光与接近状态的变化及加速度计的连续采样。两个进程都以 UID 1001 运行。读取程序继承板级服务为两个设备分别打开的独占写入端。诺基亚服务与桌面策略仍由原版组件负责。

[驱动](fajita_apds.c)提供 `/dev/apds990x0`，将照度四舍五入为整数 lux，将远、近两种状态分别映射为 0 和 1023。未使用的原始值字段保留为零。两路都取得首样本后，每次打开设备都可以读取一条 [14 字节记录](apds_sample.h)，后续各自独立接收可读通知。一次读取前的多次变化合并为最新状态。传输进程退出后，读取返回错误。此前固定返回无遮挡的拦截已移除。

MCE 和原版 `/usr/sbin/sensord` 初始化时都会同步读取设备。板级进程监测首个样本，最长等待 18 秒。超时后保留诊断能力，验收失败。桌面会话单独计时。

[日常 RAM 版](hardware.zh-CN.md#日常-ram-联网)可以在传感器初始化期间启动 Xorg。首样到达后，[板级适配器](upstart/lib.rs)发出 `fajita-sensors-ready`。当 DSME 也已就绪，原版 `group-mce` 依次启动 MCE、OHM 和 sensord，再进入桌面组。实测过早发出动画信号会让波纹动画在屏幕能显示之前就开始播放。

两条消费路径分别负责不同的工作。

* MCE 加载原版环境光亮度过滤器和接近模块。面板仍由设置中的五档亮度控制。面板自动调光和放入口袋时的行为尚未验证。
* sensorfw 加载原版环境光和接近适配器及传感器通道。Qt Mobility 通过 MeeGo 插件、libsensorclient、系统总线和 `/tmp/sensord.sock` 接收数据。此服务向 ContextKit 提供 `Environment.IsDark` 和 `Environment.IsBright`。

[验收程序](sensors.py)检查服务属主、模块映射、DSP 计数和以 UID 1000 运行的 [Qt 客户端](sensor-check.cpp)。第一次接近订阅开启通道，第二次订阅读取带时间戳的当前值，覆盖设备始终无遮挡、没有状态跳变的情况。客户端要求两路时间戳都有效，逐项对照独立读取的设备值，并检查原版明暗阈值。两路都收到样本后，普通验收允许读数不变。原版环境光通道将缓存照度初始化为零，只转发变化。持续黑暗时，即使设备与 ContextKit 一致，新接入的 Qt 光线客户端也可能收不到时间戳。报告会区分样本不一致与插件缺失，验收仍要求两路时间戳有效。订阅源、文档、视频、账户、邮件、同步、分享、传输、地图、驾驶、历史、电话、应用 GLES、双倍分辨率、动效和电源回放从启动阶段起观察 40 秒。搜索专项和完整的设置、桌面及应用回放都并行使用交互会话已有的 90 秒观察窗口，以接收启动后实际发生的照度变化。第一轮 Review 中，历史专项在持续低照度下只失败于 Qt 检查，因为它使用默认 5 秒观察；现在它与其它长时应用探针共用 40 秒显示观察窗口，`v201 --probe history` 通过完整回放。

观察程序在判定光照与接近样本是否同时有效之前输出加速度汇总。即使观察程序以错误码退出，PID 1 也会记录传感器服务所加载的模块。这两项独立记录便于排查光照时间戳缺失。原有的不匹配记录、退出码和两路时间戳要求保持不变。

2026 年 12 月 16 日，配对 6T 在锁屏专项中等待 9.736 秒后取得两路首样本。Qt 客户端读到 1 lux 和无遮挡，ContextKit 报告暗环境。20 秒内两路读数均未变化。另一次冷启动中，libssc 首次发现结束时 DSP 注册表尚未就绪。同一个读取进程继续等待注册，在 11.174 秒时取得两路样本。读取进程对发现和首样本合计限时 15 秒，已建立的数据流中断后不会自动重启。

自动 `--probe lock` 专项观察变化 20 秒，普通配对交互桌面观察 90 秒。另行手测时，在观察窗口内改变环境光，遮住听筒附近几秒后移开，重复两次。交互验收的 `verify.py` 命令除 `--capture` 和 `--require-hardware` 外，再加 `--require-sensor-events`。它要求 Qt 客户端观察到照度变化和接近状态的双向切换。面板实际显示仍需目视确认。

## 加速度计与方向

[6T 读取程序](ssc-reader.c)在[板级接口](accel_sample.h)将 SSC 的重力向量从 m/s² 转成有符号整数毫 g。[输入驱动](fajita_accel.c)通过 `ABS_X`、`ABS_Y`、`ABS_Z` 发布最新的有效采样。手机静置时，连续两次读数取整后可能完全相同，`ABS_MISC` 携带的 SSC 样本序号可以保留这次同步事件。最后一个读取端关闭时，驱动清除三个轴的缓存。原版适配器依靠输入事件拼出三轴数据，启动时不查询各轴当前值，因此下次打开时需要完整向量。写入端退出后，驱动注销输入设备。

驱动通过 Linux 输入子系统提供 PR1.3 要求的设备名和轮询间隔。板级服务核对 `eventN` 和 `inputN/poll` 对应同一设备后，才允许桌面用户组读取设备、设置轮询间隔。原版 `accelerometeradaptor` 按名称找到设备。加速度处理链、坐标对齐过滤器、方向处理链、方向解释器和两个传感器通道都由 sensorfw 运行。保留 PR1.3 的坐标变换矩阵、轮询设置、阈值、方向偏移和样本过期时间。

两个原版服务分别提供设备姿态和窗口角度。

* 系统总线上的 `com.nokia.SensorService` 通过原版上下文插件发布 `Screen.TopEdge`、`Position.IsFlat` 和 `Screen.IsCovered`。后者描述屏幕朝向，接近传感器仍有独立读数。原版稳定性属性已注册，另行验收。磁力计接入前不声明 `Location.Heading`。
* 会话总线上的 `org.maemo.mcompositor.context` 提供桌面和当前窗口的方向角。Home 和锁屏由原版样式选择竖屏。桌面已移除电池服务中固定的屏幕上边缘，也不再为 Home、sysuid 和输入法服务器指定固定角度。

[只读检查程序](accel_check.h)要求使用原版 MeeGo 加速度计和方向后端。它至少取得两组时间戳递增的加速度数据，逐轴比较 Qt 和 evdev 的值，核对带时间戳的姿态，并读取两组上下文属性。用户确认配对手机屏幕朝上平放时，最初 Z 轴读数约为 −0.98 g。在板级接口换算重力方向后，读数变为 +0.98 g，Qt 报告 `FaceUp`。另一次回放出现锁屏横置。在读取端关闭时重置输入缓存后，锁屏回放符合原有像素基准。随后取消固定角度，完整桌面回放的 40 张画面通过验收，采样时两个窗口方向角均为 270°。

2026 年 12 月 16 日的交互桌面测试在 90 秒内取得 117 组匹配读数，没有观察到姿态或屏幕上边缘变化。两项稳定性属性未同时取得有效值。当时仅 Z 轴的正负经过实际摆放姿势核对。

首次 44 帧动画回放的解锁拖动未达标，48 个间隔中有 3 个超过 25 毫秒，P95 为 26 毫秒。独立复测使用相同的原版文件、硬件包和验收标准，44 张画面、中间运动轨迹与时序均通过。解锁拖动和桌面平移的 P95 分别为 18 和 23 毫秒。两次均确认持有会话方向服务的 PR1.3 mcompositor 进程加载了 Nokia Swipe。

独立手测使用普通配对交互桌面。保持 USB 连接，在 90 秒观察期内将手机竖直拿起，听筒朝上，再将顶端向左转到横屏，最后恢复竖持。每个姿势保持数秒。在 `verify.py --capture … --require-hardware` 后增加 `--require-orientation-events`。验收同时检查重力轴、Qt 的 `TopUp → RightUp → TopUp` 序列和原生显示坐标系下 `Screen.TopEdge` 从左到上再回到左的变化。用上述静置记录执行这项附加验收，按预期未通过。

双向验收时给线缆留足余量，先竖持，正对屏幕，将听筒依次转向左、上、右、上。每个姿势保持 5 秒，屏幕保持垂直地面。配合 `--capture` 和 `--require-hardware` 使用 `--require-both-turns`。此项包含左转验收，还要求前五组持稳读数按指定顺序出现。左右颠倒的序列也会包含一次左转，因此需要另外在现场确认实际顺序。

首次手测时，Qt 收到 107 次照度变化和两次接近切换。手机回正时，Y 轴读到 805 mg，此时上下文仍保留之前的屏幕上边缘。等上边缘跟上时，Y 轴为 610 mg。此前观察程序只记录姿态或上边缘切换的瞬间。第二次手测在 90 秒汇总前丢失 USB 报告。重新接线后，单独只读核对了 A/B 状态，确认未变。

现在观察期间就会转发完整的数值记录。除了切换瞬间，还可以为同一姿态和上边缘保留[至少 250 毫秒后的一组读数](pose_evidence.h)。主机独立核验补充读数，沿用目标轴至少 800 mg、向量模长至多 1,250 mg 的标准。方向仍由原版服务判断。日志不完整或缺少观察进程退出记录时，验收仍失败。

给线缆留足余量后，下一次交互测试取得 118 组匹配读数，手机回到 fastboot，A/B 状态不变。现场确认听筒在左，即手机右侧边向上，但 Qt 报告 `LeftUp`，X 轴读数为 −997 mg。严格转向验收未通过。竖持时的 Y 轴和屏幕朝上时的 Z 轴均符合正值预期。[6T 坐标转换](ssc_accel.h)现在将读数换算成毫 g 时保留 SSC 的 X 轴符号，Y、Z 轴照旧反转重力方向。内核输入驱动和 PR1.3 坐标变换均未改动。

修正后，现场确认了转动顺序，再次听到启动旋律。90 秒内取得 120 组匹配的加速度读数。持稳时 Qt 依次报告 `TopUp → RightUp → TopUp → LeftUp → TopUp`，对应上边缘为 `left → top → left → bottom → left`。听筒朝左时 X 轴为 +987 mg，朝右时为 −1,014 mg。两次回正的 Y 轴分别为 +1,009 和 +1,016 mg。之后手机屏幕朝上平放。两项稳定性属性仍未同时取得有效值。

本次交互测试通过左转、双向和完整硬件验收。使用同一修正版读取程序的 40 帧桌面回放随后也通过了验收。屏幕朝上平放时取得 119 组匹配读数，未误报转向。两次临时启动均返回 fastboot，A/B 状态不变。

## 电池状态与省电模式

原版 `/etc/init/bme.conf` 在诺基亚设备上选择 `bme_RX-71` 和 `rx71.so`，直接控制该板的 GPIO、充电芯片和电量计。6T 的[只读接口](bme-socket.h)读取 bq27411，并在充电器在线标志可用时一并读取。它通过 `/tmp/.bmesrv` 应答 PR1.3 `libbmeipc` 的 `0x8003` 状态查询，状态变化时递增 `/tmp/.bmeevt` 的相应计数器。128 字节状态中包含实测电压，单位为 mV。此接口不写充电控制。

* 原版 `hald-addon-bme` 读取上述数据，持有 `com.nokia.bme`，广播 `battery_state_changed`。桌面缺少完整的 HAL 设备管理器。[私有接口](battery-hal.c)只接受原版插件对单个电池对象的连接，处理 libhal 直连所需的 `AddonIsReady` 和 `SetMultipleProperties`。它不枚举硬件，也不代发 BME 信号。
* MCE 加载原版 `libbattery.so` 和 `libpowersavemode.so`。[检查程序](bus-check.cpp)向 MCE 的唯一连接查询 `get_psm_state`。验收将插件 PID、HAL 属性和信号与原版 [ContextKit 和 QmBattery 客户端](retail-ui.zh-CN.md#电池与充电指示)的读数交叉核对。低电量和充满标志由电量计提供，损耗和时间估计保持未知。

原版插件通过 `battery.charge_level.design` 上报电量格数的满刻度。使用 93% 充电样本时，它上报 93/100，发出的信号为 93、100、93，而 `last_full` 为零。把这个历史字段当作满刻度，导致首次会话回放缺少 HAL 观测记录。修正后，原版插件在隔离 ARM32 环境下通过了 93% 充电和 100% 已充满两组样本核对。

## 系统音频与扬声器

[锁定的 PR1.3 服务](pulse_service.py)沿用 `pulseaudio.conf` 的 `/usr/bin/pulseaudio --system`，在提供本地套接字前降权到 UID 和 GID 1002。原版启动前脚本会配置 OMAP 音频 FIFO，`system.pa` 依赖诺基亚 ALSA 声卡、通话、无线和麦克风路径。保留原版配置供核对，只加载明确列出的 6T 配置。原版程序的 ELF 依赖包含部分未启用的模块，映射这些库不会启动相应设备。

启用[原版 Upstart](upstart.zh-CN.md) 时，`group-hal` 先启动 PulseAudio，再启动 CSD 和 SSC。硬件进程核对本地套接字对端，启动监听客户端，等待 PCM 设备就绪并收到首个完整立体声数据块。静音块也有效，因此混音无需等待开机动画或无线设备上电。[Rust 观察器](upstart/lib.rs) 确认该对端是原版 init 的直接子进程，随后才允许桌面启动。未启用 Upstart 的独立诊断保留原启动路径。

加载队列第七项以会话用户运行 `tonegend`，沿用原版默认参数，不读取 SIM 身份信息。系统总线允许 NGFD 在 Tones 对象上调用 `StartEventTone` 和 `StopTone`。PulseAudio 在接受本地客户端之前加载 `module-stream-restore` 和[两份原版表](../../core/pr13/audio.py)，关闭设备选择和静音状态的恢复。MCE 加载 `libaudiorouting.so`。物理输出仍走 6T 扬声器，尚未接入 N9 的 OHM 通话和外设路由。

* PR1.3 客户端通过本地 Unix 套接字提交音频。原版 `module-match` 和 `module-null-sink` 负责音频流匹配和按时钟输出的 48 kHz 立体声混音。该固件没有管道输出模块。[非特权 ARM32 客户端](pulse-output.c)只读取 `fajita.monitor`，通过内存管道把混音交给 [PCM 进程](sound.h)。后者控制 ADSP、WCD934x 和 TFA9894 物理通路。桌面不再保留第二套服务器或直放回退。独立硬件诊断沿用原有服务。
* 原版 `module-meego-parameters` 按当前模式的相对链接找到扬声器参数。`module-meego-mainvolume` 在 PulseAudio 本地 D-Bus 连接上提供 `com.Nokia.MainVolume1`，设置和 sysuid 共用它。[板级客户端](main_volume.h)核验对端，一次性设置初始档位，随后监听 `StepsUpdated`。沿用 6T 的六档受限媒体音量，从静音到满幅的 5/16。PCM 进程在混音后只施加一次增益。诺基亚扬声器曲线和通话路由未启用。
* 主机核对系统总线属主、套接字对端、模块映射和 `/proc/PID/status` 中四组 UID、GID，确认均来自同一个服务进程。[桌面回放](desktop.zh-CN.md)分别检查控件、硬件增益和静音播放数据。PCM 计数不能证明外放可听或音质。

### 启动音

RAM 桌面及其自动回放暂时默认静音开机铃声。构建时给 [build.py](build.py) 加上 `--startup-sound` 即可恢复。常驻版、常驻 ROM 排练和独立硬件诊断沿用原有声音设置。

MPI 仍完整解码原片和音轨。[PCM 进程](sound.h)对 MPI 结束前打开的首路扬声器音频静音，直至缓冲区排空。混音和媒体音量设置保持不变。清单中标有 `hardware.startup_muted` 的构建[核验](hardware.py)时，首路音频限幅后的峰值必须非零，实际输出采样峰值必须为零。播放、时序和后续音频检查沿用原有标准。

静音的[数据验证镜像](resident.zh-CN.md#真机隔离验证)在恢复已保存的会话时可能先收到一段提示音。首次提交电影画面或 MPI 退出前，PCM 进程静音消耗这些管道数据并单独记录帧数，将首路扬声器音频留给开机动画。帧数、缺口、中断与输出检查保持不变。

前两轮现场均未听到提示音。当时在 Home 启动前播放的是 `Chat alert.wav`，初始音量下首尾非零采样只相隔 132 毫秒。PR1.3 在 sysuid 和 Home 之间启动 `mpi-animation`。

最初修复启动音时，6T 尚不支持 OMAP 视频输出。为单独验证扬声器路径，当时把原片中的 175 个 MP3 包交给独立音频客户端播放。单独的硬件诊断仍沿用聊天提示音。

更新后的 40 帧桌面回放通过了完整硬件核验。回放和首次交互测试的非静音 PCM 块均累计 167,936 帧，未记录供数中断或播放中途排空。现场确认通过内置扬声器第 1 档听到了启动旋律。交互测试在首次排空后丢失 USB 报告，macOS 连续报告传输错误，每次收到 0 字节。日志只保留了最初平放的姿态，缺少转动记录。现场确认 fastboot 并重新接线后，单独只读核对了 A/B 状态，确认未变。

### 原版开机动画

[桌面构建](retail-ui.zh-CN.md#构建和检查)现已接入原版 ARM32 `/usr/bin/MProgressIndicator` 和 OpenGL 主题。按[锁定的固件](inputs.json)核对主题选择文件、`custom` 下的两张标志图、六张 PVR 纹理和 `MainAnimation_LowNoise.mp4`。即便选择 OpenGL，播放器也会读这两张 JPEG。缺失时，6T 上的原程序以 255 退出。影片实际采用 RIFF AVI 容器，含 100 帧 MPEG-4 Visual 视频和 175 个 MP3 包，帧率为 24000/1001。[验证程序](startup_audio.py)同时检查整份影片和内嵌音轨。已移除独立启动音客户端。

* **X11 启动前**　GLES 渲染进程、纹理和播放器来自硬件包。屏幕比这些组件先就绪。桌面版的 [PID 1](init.c) 将 tty1 切到图形模式，文本报告保留在内存和配对 USB 通道。通过首次电源和机型检查后，[显示驱动](startup_fb.h)以桌面用户身份调用 PR1.3 [libjpeg](startup-logo.c)，解码 MPI 原版的 `custom/nokia-logo.jpg`。解码程序只把像素写到内存文件。驱动按[桌面相同的方向和比例](startup_pixels.h)送显，回读核对 fb0 的全部可见像素。硬件包和传感器就绪前保持静态标志，随后由原版 MPI 播放动画和旋律。6T 引导程序画面、独立维护镜像和硬件诊断镜像的终端保持原样。
* **会话**　普通 RAM 桌面由 [PR1.3 原版 Upstart](upstart.zh-CN.md) 运行播放器和信号任务。`mpi-animation` 发送信号 16。`mwelcome` 等到 `CELLUI_READY`、`ohm-running` 和 `GROUP_DESKTOP_DONE` 后才发出 `SIGUSR2`。原版 FIFO 读取器把 `VIDEO_END` 交给 Cell UI 启动任务。未启用 Upstart 的构建使用[板级启动逻辑](startup_session.h)。显示桥全程使用 X11 和 KMS。输入和回放等待桌面交给 Home。
* **启动波纹**　MPI 在信号 16 的处理函数中调用 GLES 上传纹理。如果打断 6T 渲染通道中未完成的提交，新提交可能提前取走上次的应答。[启动器](compositor_session.h)只在 MPI 子进程执行程序前屏蔽该信号。成功交换画面并完成 XSync 后，[EGL 适配层](../../adapters/graphics/egl-window.c)在渲染线程上把[待处理的信号](../../adapters/graphics/startup_signal.h)交给原版处理函数。报告需包含启动波纹前已完成的帧号、三张纹理和正常退出记录。
* **图形**　两个 GL 客户端各用独立的 Freedreno 进程。[纹理上传层](../../adapters/graphics/gles/pvrtc.rs)把原始 PVRTC1 四位纹理解码为 Adreno 可用的 RGBA。[GLES 客户端](../../adapters/graphics/gles-client.c)消除着色器中 `wave` 函数与同名 uniform 的命名冲突。波纹计算和时序仍由原程序控制。只有合成器能报告覆盖层交换。
* **窗口层级**　6T 的两段画面共用一个重定向的 24 位 X 窗口。即使没有充电状态切换，sysuid 的通知预览仍可能遮挡波纹。[播放器适配层](mpi-compat.c)在 MPI 映射自己的窗口前，将该窗口的 `_MEEGO_STACKING_LAYER` 设为 6。PR1.3 原版合成器把普通通知放在 5.5 层。这个 6T 专用设置随窗口退出而消失，其他窗口、前台应用和通知偏好均保持原样。反复弹出横幅的电流波动由[电量接口](retail-ui.zh-CN.md#电池与充电指示)单独处理。
* **播放**　[播放器适配层](mpi-compat.c)把 OMAP 专用视频输出映射到固件自带的 GStreamer XImage 输出，沿用同一 XOverlay 窗口。优先选择本地 ARM32 Xvid 插件，用旧版 GStreamer 已有接口补齐插件所需的一个 pad 模板函数。原版 `playbin2` 统一控制音视频，诺基亚 MP3 解码结果由 PR1.3 PulseAudio 服务输出。专用插件目录与注册表仅供启动播放器使用。
* **结束影片**　原版播放器在 GStreamer 总线回调内写入 `VIDEO_END`，在 SIGTERM 处理函数中关闭 playbin2。仅播放器在执行前屏蔽 SIGTERM，避免 PID 1 的退出请求打断回调或流处理线程。[播放器适配层](mpi-compat.c)通过 Linux `signalfd` 读取信号。[一次性 GLib 监听](mpi_exit.rs)与总线共用主循环，在回调返回后调用原版退出函数。启动影片不接收触控，XImage 输出关闭输入事件和 Expose 重绘，启动后由 Home 接管输入。
* **退出核验**　使用此适配层的镜像须确认输入事件已关闭，并依次记录一次正常流末尾回调返回、一次退出请求派发和 GStreamer 成功切换到 NULL。[PID 1](startup_session.h)保留 800 毫秒的退出时限。强制退出、缺少影片汇总或缺少 ARM32 音频成功记录均不通过。验证器根据启动器和适配库识别旧镜像，沿用对应的原始检查。
* **核验**　原版程序发生错误时也会写入 `VIDEO_END`。必须同时确认 GStreamer 正常到达流末尾、进程正常退出、PCM 连续播放并排空。[观察程序](startup_sample.h)按 8 像素间距比对合成、旋转前后的 RGB 采样。取样位置是缩放前的送显输入。两段画面是否肉眼可见、旋律是否能听见，需在配对 RAM 启动时现场验收。

12 月 16 日首次现场验收确认标志、波纹、短片、旋律和切入桌面正常，但多次弹出充电横幅。短片末尾的画面采样未通过。单独过滤电量事件后，一轮回放的 100 帧短片全部匹配，波纹却只匹配 5 帧。同一轮切到桌面后才观察到通讯录窗口取消映射。更早一轮桌面回放的首个 Maliit 采样未通过，首次手势回放只测到 9 个计算器入场位置。以上均未计为通过。

调整播放器窗口层级后，现场确认两段画面和旋律正常，直到切入桌面都没有看到充电横幅。原版合成器加载了 Nokia Swipe。回放匹配 43 个不同的波纹采样和全部 100 帧短片。短片跨度 4,125 毫秒，最大帧间隔 45 毫秒。活跃 PCM 块共 167,936 帧，排空一次，无供数间断。虽未见横幅，仍记录到一次充电状态变化。44 张手势回放的像素和轨迹检查通过，桌面时序未达标。横滑的 182 帧均与对应活动页匹配，翻页间隔 P95 为 18 毫秒，读取到翻页的耗时 P95 为 36 毫秒，超过 34 毫秒上限。

独立桌面回放通过完整硬件核验，覆盖 40 张画面、1,585 次翻页、45 次回读，包括 Maliit 首次输入、通讯录关闭与复用和锁屏解锁。匹配 49 个不同的波纹采样和全部 100 帧短片，活跃 PCM 块共 167,936 帧。开机期间未上报充电状态变化。

用相同桌面源码、硬件包和验收标准独立复测手势，通过完整核验。共 44 张画面、1,245 次翻页和 49 次回读。读取到翻页的耗时 P95 为锁屏 14 毫秒、桌面 29 毫秒。横滑的 182 帧均与活动页匹配，短片再次匹配全部 100 帧。两轮手势回放的时序有波动。两轮手势和一轮桌面检查均返回 fastboot，A/B 状态未变。常驻构建仅做离线核验。

将终端文字替换为开机标志后，一次配对手势回放中现场只看到 Nokia。请求启动波纹时，MPI 以 72 退出，此前加载了两张纹理、提交了 36 帧，短片没有启动。将信号 16 的处理推迟到帧结束后，一次启动诊断在第 39 帧交换完毕后交付信号，加载了三张纹理，匹配 46 个不同的波纹采样和全部 100 帧短片。该诊断不计入手势回放验收。

修正后两轮桌面回放分别在 PID 1 启动后的 1,473 和 1,500 毫秒完成开机标志回读。两轮均匹配 42 个不同的波纹采样和全部 100 帧短片，PCM 无间断。两轮均未通过通讯录的首次 Maliit 窗口采样。后七次键盘采样符合预期，分别独立核对两轮各 40 张截图也都通过。第二轮首次采样的像素与增加开机首屏前的一次失败记录相同。采样时刻和验收条件均保持原样。

配对实机现场确认静态 Nokia 标志、波纹、短片和旋律正常，没有终端文字或遮挡。PID 1 启动后 1,540 毫秒完成首屏回读，MPI 在第 39 帧后收到信号 16。匹配 41 个不同的波纹采样和全部 100 帧短片，短片跨度 4,124 毫秒。活跃 PCM 共 166,912 帧，未出现间断。原版合成器加载了 Nokia Swipe。44 张手势回放的画面与轨迹检查通过，桌面横滑的 180 帧均与活动页匹配。首次锁屏拖动的时序未达标，48 个帧间隔中有 3 个超过 25 毫秒，P95 为 26 毫秒。手机已返回 fastboot，A/B 未变。常驻镜像仅做离线核验。

### 2026 年 12 月 16 日配对 6T 验收

离线桌面回放通过完整真机校验，覆盖 40 张画面、11 个系统总线名称和 8 个会话总线名称。电量计、原版插件、ContextKit 和 QmBattery 均报告 100%。插件报告 4271 mV，MCE 返回省电模式关闭。原版状态菜单和板级音量都按 1 → 3 → 1 变化。ARM32 提示音到达 PCM，记录到 6144 个有效帧，硬件指针前进，排空一次，未记录供数中断。Qt 光线客户端在观察期间记录到 7 次照度变化。

独立设置回放的 40 张画面通过检查，覆盖电池小程序、媒体音量 1 → 2 → 1 和四轮锁屏与解锁。应用回放的 40 张画面也通过检查，覆盖原版音乐播放器、静音、暂停和恢复。衰减前记录到 455680 个非静音 PCM 帧。两轮整体验收均未通过，原因是照度为 0 lux 时原版 Qt 光线客户端未收到时间戳。应用回放中 DSP 的 53 次光线采样没有出现整数照度变化。

三次临时启动均返回 fastboot，A/B 状态不变。五分钟交互版和常驻候选版通过离线核验，使用相同的 6596 个 PR1.3 原始输入和同一份硬件包，均未安装。本轮未人工验收画面、触控和听感，也未测试充电控制、低电量或省电模式切换。

## 触觉反馈

`--mcompositor` 交互版默认启用触觉反馈，包括常驻候选镜像及其 RAM 排练版。常驻版的 `--power-check` 回放也启用触觉反馈，以便加载包含原版振动效果的同一份系统包。构建清单记录 `feedback: true`。配对时沿用普通配置格式，按新镜像更新摘要。两种[触觉专项](retail-ui.zh-CN.md#专项短诊断)保留各自的测试模式。其他回放、性能采样和存储调查不启用触觉反馈。

PR1.3 的 `/etc/init/xsession/group-desktop.conf` 在 Home 之后启动 `immvibed`、`ngfd` 和 `mfeedbackd`。普通 RAM 桌面由[板级适配器](feedback.h)为 Upstart 准备振动和触摸设备，原版守护进程以会话用户身份运行。两条路径共用原版 TouchSense 守护进程。

* **触控**　原版 `meegofeedbackd` 读取播放套接字、反应映射和 GConf 优先级。反应映射插件通过 `/dev/input/ts` 读取 Xorg 使用的同一份转换后触摸输入。振动后端通过 `libimmvibe` 与 `/var/run/immvibed` 下的请求和应答管道通信。主题效果、6,500 微秒延迟上限和 1,000 毫秒时长上限均来自原始文件系统。
* **通知**　只有回放版包含[一次性客户端](ngf-check.c)，通过 libngf 请求原版 `warning_tacticon` 事件。OHM 在系统总线上持有 `com.nokia.NonGraphicFeedback1`，通过通知和振动策略管理请求。原版 `ngfd` 在同一总线上持有带 `.Backend` 后缀的名称。启用 Upstart 时，[构建器](feedback.py)保留原版 `ngfd.ini`，在总线、转换、资源、情景模式和 ImmVibe 之外加载 GST、Tonegen、StreamRestore、CallState 和 MCE。未启用 Upstart 的诊断沿用五插件振动配置。

Upstart 反馈回放在振动回调后单独请求 `warning_snd`。验收要求两次客户端调用均正常退出，原版 NGFD 进程同时加载 WAV 解析器和 PulseAudio 输出插件，打开便笺前新增一次无中断的 PCM 排空。这样可以单独检查通知音，避免把开机音计入结果。实际听感、通话内提示音和真实来电联动仍需另验。

锁定的 SDM845 驱动接受普通振动效果。RM-696 守护进程向 `/dev/input/vibra` 上传 32 个自定义周期效果，每个包含 306 个 16 位字，周期和时长均为 6 毫秒。[输入驱动](vibra_ff.h)实现原版接口，保留 Linux 的 SPMI 寄存器访问和故障处理，按板级配置使用 PMI8998 的 4,255 微秒载波周期。按[脉冲密度](vibra_wave.h)换算幅度，上限为 18 档，每档 116 毫伏。平衡波形立即停机。正向驱动期间收到负向波形时，立即发出 STOP，最多留一个 6 毫秒采样周期供硬件制动。

主机核对原始输入、驱动构建和 32 个波形。[回传验收](feedback.py)还要求原版进程与模块、两个系统总线名称的属主、两个套接字和两条管道齐全，32 个效果槽均归 `immvibed`。普通配对会话核对启动和结束两次计数，不生成测试事件。触觉检查允许键盘空闲。做完整验收时请解锁并打开应用，让合成器实际绘制。回放版要求 NGF 成功回执，通知与四次按键分别取样。手动版要求会话中已完成的振动次数增加。只在空闲计数发生变化时采样，间隔至少 3 秒，最多 12 次。计数无法区分具体按键或请求来源。每次启动均须成功写入 PLAY，使能和电压回读正确，状态由空闲转为忙碌。每次启动均须有对应的停止，停机后模块须关闭、状态空闲且 PLAY 清零。实际手感需单独确认。

2026 年 12 月 16 日，首个配对 RAM 候选版沿用键盘回放。USB 报告在传感器首批采样之后中断，未收到桌面帧或触觉结果，215 秒内也未确认配对手机返回 fastboot。原因未明，已停止且未重试。保留私有记录，继续真机工作前遵守[设备注意事项](README.zh-CN.md#真机边界)。独立的 `--probe feedback` 镜像仅通过离线检查。

12 月 17 日，首个手动版在 `VIBRA preparing` 后停止回传。用户看到常驻版的「电源管理」，手动返回 fastboot，145 秒后配对核对完成。单独的[只读复查](hardware.zh-CN.md#不启动无线的崩溃取证)只找到两行控制台记录，没有可匹配的时间标记。该次显示桥在首次显示前以状态 11 退出，未通过验收。第二个手动版把模块加载和首次 evdev 检查分给两个子进程，各限时 4 秒。加载子进程收到信号 11，尚未进入 evdev 检查。PID 1 回传失败结果后返回 fastboot，配对核对耗时 35 秒。三次返回的 A/B 状态均未改变。

**离线定位**　在 QEMU 中使用锁定的 ARM64 内核，即使未接入 PMIC，加载同一模块也能复现信号 11。内核先报告 ftrace 位置未对齐，随后在 `patch_map` 出错。Apple Clang 将短路中断处理函数拆出的代码放入只按 4 字节对齐的 `.text.unlikely.` 段，内核要求 8 字节。模块构建现将该段对齐到 8 字节，并由[检查程序](vibra.py)逐一核对 ftrace 重定位位置。各段内容逐字节保持一致，包括指令和重定位数据。

用内存模拟寄存器后，重建模块成功注册输入设备。原版 `immvibed` 启动时创建管道，本地测试客户端通过原版 `libimmvibe` 打开设备后才上传全部 32 个效果。播放 PR1.3 警告效果时启停次数一致，驱动错误为零。PID 1 现先等管道就绪，启动原版客户端，再核对波形。虚拟机测试未覆盖 PR1.3 桌面与策略链路，也未接入实体马达。

**真机结果**　配对 6T 成功加载修正对齐后的模块，通过 evdev 检查，原版 TouchSense 守护进程持有 32 个效果槽。报告确认两个总线名称的属主、原版进程和插件、两条管道及两个套接字。第一条非零请求产生 1 次错误，确认启动次数为 0。驱动阻止后续播放，用户确认完全没有振动。该版计数无法区分写入失败与回读不符。完整验收在手动阶段的马达采样处失败。面板记录 25 次触摸和 394 次更新。手机在 340 秒后返回，A/B 状态未变。

诊断驱动记录首次失败的环节、返回码、请求档位、回读字段和关闭结果。回读值为 `-1` 表示未取得字段。关闭结果为零要求关闭操作成功且回读确认空闲。只要发生错误即不通过验收。虚拟寄存器分别模拟了播放位未置位和使能寄存器读取超时。两种模拟均无法确定真机故障原因。

**自动诊断**　PR1.3 键盘回放的 8 帧检查和 NGF 回调均已完成。警告事件请求第 18 档，使能位符合预期，但首次回读 PLAY 为零。驱动记录 `failed=read-play rc=-5 target=18 observed=0 shutdown=0`。故障状态一直保留到键盘操作结束。验收在通知环节失败，不能据此确认键盘振动。6T 在 82 秒后回到 fastboot，A/B 状态未变。

新版诊断在启动时首次读到 PLAY 为零后，读取 PMIC 的忙碌、短路及谐振错误状态。仅在没有短路和谐振错误、请求仍有效时，在同一采样周期内再读一次 PLAY，不重发播放命令。BUSY 不能替代 PLAY。模拟 PMIC 上，播放位首次为零、随后置位时通过检查。持续为零、读取超时或出现短路标志时均停止播放。原有 6 毫秒定时器和电压限制保持不变。

最后一次配对回放通过 8 帧检查，回放耗时 29,163 毫秒。警告事件的两次 PLAY 回读均为零，中间状态为 `2`（仅 BUSY 置位）。关闭和空闲回读成功。完整验收在通知环节失败，键盘阶段没有新增马达启动。手机在 82 秒后返回 fastboot，A/B 状态未变。两次自动诊断都未证明实体马达振动。[一加 SDM845 驱动](https://github.com/OnePlusOSS/android_kernel_oneplus_sdm845/blob/cd387643b48a89ff77820f39fd778e9646cf602a/drivers/leds/leds-qpnp-haptics.c#L612-L702)写入 PLAY，通过 BUSY 判断空闲。仍需确认该 PMIC 忙碌期间 PLAY 读零的含义。常规桌面继续关闭触觉反馈。

**2026 年 12 月 17 日，直接模式诊断。** 临时镜像参考 [PMI8998 驱动提案](https://lore-kernel.gnuweeb.org/lkml/20261207-qcom-pmi8998-haptics-v9-1-96f5d7ab4ee9@ixit.cz/T/)，试用直接模式，短采样期间关闭自动谐振跟踪，同时修正制动模式读取。配对 6T 返回全部 8 帧、原版 NGF 应答和 32 个效果槽。警告事件的首个正向请求报告 `failed=read-status rc=-5 target=18 observed=0 status=8 shutdown=0`，PMIC 短路标志置位。该版在 PLAY 前后共用同一标签，无法确认是否已发出播放命令。驱动确认关闭成功，禁止后续输出，确认启动次数为零。完整验收在通知环节失败。手机在 82 秒后回到 fastboot，A/B 状态未变。真机测试到此停止。仅凭该标志无法判定马达损坏。

**离线修正。** [6T 原厂板级配置](https://github.com/OnePlusOSS/android_kernel_oneplus_sdm845/blob/1f584f0fefc7a67853f95b00880847a0d4302d1c/arch/arm64/boot/dts/qcom/fajita.dtsi#L1103-L1117)指定缓冲模式。[驱动适配](vibra.py)沿用该模式，将锁定设备树中的四个制动参数按 32 位单元读为 3、3、2、1。原先按字节读取只得到 0、0、0、3。[PMIC 配置](https://github.com/OnePlusOSS/android_kernel_oneplus_sdm845/blob/1f584f0fefc7a67853f95b00880847a0d4302d1c/arch/arm64/boot/dts/qcom/pmi8998.dtsi#L702-L720)指定短路检测去抖为 8 个周期，[原厂驱动](https://github.com/OnePlusOSS/android_kernel_oneplus_sdm845/blob/1f584f0fefc7a67853f95b00880847a0d4302d1c/drivers/leds/leds-qpnp-haptics.c#L1125-L1143)将其编码为 1。锁定内核把 32 直接写入三位字段，实际选中 0。尚未证实这两处配置错误与真机故障之间的因果关系。

[PMIC 检查](vibra_pmic.h)在使能前核对空闲状态、缓冲模式、去抖字段、400 毫安限流及请求电压。6 毫秒采样期间保持自动谐振跟踪关闭。驱动区分使能前、PLAY 前、播放中和关闭后的状态，在硬件应答后仍保留短路中断记录，即使 STOP 写入失败也尝试关闭模块。原版 TouchSense 守护进程配合模拟 PMIC，分别在三个阶段复现同一标志。驱动在三种情况下均拦截输出，BUSY 置位而 PLAY 为零时也未通过。

**2026 年 12 月 17 日，缓冲模式修正版真机回放。** 全部 8 帧通过检查，回放耗时 29,198 毫秒。原版服务已加载 32 个效果并应答警告请求。模式、去抖、限流、电压和 PLAY 前的空闲检查均通过。写入 PLAY 后，使能和电压回读正确。最后一次状态采样仅 BUSY 置位，PLAY 仍为零（`failed=read-play rc=-5 target=18 observed=0 status=2 shutdown=0`）。驱动确认关闭成功并禁止后续输出。通知、键盘及最终报告均为 1 次请求、0 次确认启动。完整验收在通知环节失败。本次报告未再出现先前的短路标志。手机在 84 秒后回到 fastboot，A/B 状态未变。常规桌面继续关闭两条触觉路径。

**PLAY 命令处理。** [一加原厂播放函数](https://github.com/OnePlusOSS/android_kernel_oneplus_sdm845/blob/1f584f0fefc7a67853f95b00880847a0d4302d1c/drivers/leds/leds-qpnp-haptics.c#L616-L781)检查 PLAY 写入结果，用 BUSY 判断空闲，不要求命令位持续置位。[6T 驱动](vibra_pmic.h)在播放期间仅将该位的值用于诊断。计数器 `play_clear` 统计启动时该位读零的次数，增量不得超过同期启动次数。驱动在使能前和使能后、写入 PLAY 之前均须确认空闲。保留 6 毫秒定时器、限压限流、短路故障锁定及谐振检查。读取失败仍会阻止输出。通知和键盘两个阶段须分别完成启停。

**2026 年 12 月 17 日，配对触觉专项。** 6T 在 29,194 毫秒内通过全部 8 帧检查，触觉专项完整验收通过。32 个效果槽均归原版守护进程。通知阶段新增 3 次启动，四次按键期间新增 8 次。驱动共收到 28 次正向请求，确认 11 次启动和 11 次停止。全部 11 次启动时 PLAY 均读零。最终模块空闲，峰值为 18 级，错误为零。手机在 82 秒后回到 fastboot，A/B 状态未变。本次确认了控制器活动，尚不能确定马达的机械响应、实际手感或 PLAY 寄存器的硬件读写属性。独立手动镜像仅通过离线校验。

**2026 年 12 月 18 日，手动测试。** 使用 `28e6492` 对应的临时 RAM 镜像进行 5 分钟手动测试。测试者在记事本中确认原版键盘有振动，但力度偏弱。手动镜像未执行脚本通知或键盘回放。完整报告通过核验，共收到 268 次正向请求，确认 140 次启动和 140 次停止。每次启动时 PLAY 均读零，结束时驱动空闲、零错误。18 级是整轮测试的峰值，无法据此判断某次按键的幅度。6T 在 341 秒后回到 fastboot，A/B 状态未变。

**2026 年 12 月 18 日，6T 键盘振动力度。** [一加原厂短振动配置](https://github.com/OnePlusOSS/android_kernel_oneplus_sdm845/blob/1f584f0fefc7a67853f95b00880847a0d4302d1c/drivers/leds/leds-qpnp-haptics.c#L1181-L1275)在 LRA 自动模式开启时对不超过 20 毫秒的请求加强起振。[模式选择逻辑](https://github.com/OnePlusOSS/android_kernel_oneplus_sdm845/blob/1f584f0fefc7a67853f95b00880847a0d4302d1c/drivers/leds/leds-qpnp-haptics.c#L2286-L2309)和 6T 设备树显式指定的缓冲模式不能证明 Android 运行时开启了该功能。移植版保留 PR1.3 样本时序、2,088 毫伏上限、400 毫安限流和故障检查，未启用过驱动，也未用 Android 的短振动替换原版效果。

在模拟 PMIC 上使用原版守护进程和库，PR1.3 静态按下效果的高强度设置产生两次 18 档请求，静态松开效果产生两次 8 档请求。临时[驱动](vibra_wave.h)对中间档最多增加两档，松开升至 10 档，按下保持 18 档。警告振动使用的 18 档和 12 档均保持不变。所有使用相同档位的效果均受这次调整影响。

回放分别统计通知区间和键盘区间。`full` 统计满档正向请求，`expired` 统计定时器将正向目标清零的次数。`drive_us` 累计 PLAY 至 STOP 之间的微秒数，`step_us` 按设置的电压档位对时长加权，包含播放中途的档位变化。后者除以前者得到按时间加权的平均档位。这些命令计时无法测量马达位移或电能。

两次配对 RAM 回放使用相同的 6,962 项 PR1.3 原始输入，均通过 8 帧检查，在 83 秒后回到 fastboot，A/B 状态未变。每轮完成 11 次启停，驱动零错误，没有定时器将正向目标清零。两轮的四次按键均触发 8 次启动、16 次正向请求，其中 8 次达到上限。

| 回放区间 | 原映射 | 已撤销的增益方案 |
| --- | ---: | ---: |
| 四次按键累计驱动时长 | 78.946 毫秒 | 79.383 毫秒 |
| 四次按键平均档位 | 13.05 | 14.02 |
| 警告累计驱动时长 | 59.603 毫秒 | 59.180 毫秒 |
| 警告平均档位 | 12.98 | 12.99 |

测试者在记事本中感觉增益版键盘振动**比之前更弱**。5 分钟手动测试中，整个桌面共收到 280 次正向请求，完成 99 次启停，驱动零错误。手机在 341 秒后回到 fastboot，A/B 状态未变。驱动已恢复原有线性映射。本次平均档位提高，实际手感却没有增强。

**缓冲模式停机。** [一加原厂驱动](https://github.com/OnePlusOSS/android_kernel_oneplus_sdm845/blob/1f584f0fefc7a67853f95b00880847a0d4302d1c/drivers/leds/leds-qpnp-haptics.c#L616-L680)在关闭模块前检查 BUSY。先前的移植版在写入 STOP 后立即关闭模块。恢复原有幅度映射后，配对回放中键盘 8 次、警告 3 次停止在写入 STOP 后仍显示 BUSY。最后一个正向样本的剩余时间内均未自行转为空闲，关断后 11 次均空闲。8 帧检查通过，6T 在 86 秒后回到 fastboot，A/B 状态未变。

在模拟 PMIC 上，原版守护进程在高强度静态按下和松开效果的末尾分别发送了一个负向样本。[解码器](vibra_wave.h)先前把它和平衡样本都当作零处理，现在区分两者，保持所有正向档位不变。[驱动](vibra_ff.h)仍立即发送 STOP。只有紧接有效正向驱动的负向样本才能使用自身的 6 毫秒等待硬件制动。驱动确认 PLAY 已清零且制动已启用，不请求反向驱动。连续负向样本无法延后截止时间。新正向请求、静音或退出会中断等待。正向样本超时或故障时直接关断。保留关闭后的禁用和空闲检查。

`busy_stop` 统计主动停止后、关闭模块前仍忙的次数，其中等待期间转为空闲的次数记入 `drained`。两项计数均无法测量马达的机械响应。

**2026 年 12 月 18 日，制动样本试验。** 模拟 PMIC 覆盖 30 组测试，包括制动未启用、延迟转为空闲和制动阶段故障。6T 键盘区间收到 16 次正向请求，完成 8 次启停，累计驱动 78.095 毫秒。警告另有 3 次启动。11 次停止在关闭模块前均仍显示 BUSY，关断后均确认空闲，驱动零错误。给制动留出一个样本的时间，仍无法确认硬件是否完成制动。

完整验收在锁屏检查时失败。原版「正在充电」横幅遮住了基准区域。解锁前驱动收到 88 次正向请求，峰值 4 档。在模拟 PMIC 上播放原版 `tct_charging_started.ivt` 得到了相同的请求数和峰值。这些请求均在警告和键盘区间之外。触觉计数单独核验通过，画面检查标准未变。手机在 85 秒后回到 fastboot，A/B 状态未变。

独立的 5 分钟手动镜像通过离线核验。fastboot 确认接收临时启动命令，测试者报告持续黑屏。未记录到串口连接或桌面扩展包传输。配对工具等待 365 秒后超时，未能确认自动返回 fastboot，未重试。测试者用实体组合键手动回到 fastboot。单独的只读配对检查确认 7 项 A/B 状态均与启动前一致，当前仍为 A 槽，成功标记正常。黑屏原因未明，没有证据表明这次启动已进入触觉驱动准备阶段。该轮未能验证制动版手感。

**2026 年 12 月 18 日，制动版手动复测。** 新建的 5 分钟 RAM 镜像使用相同的制动驱动、硬件扩展包和 6,962 项 PR1.3 原始输入。测试者在记事本中试用原版键盘，与初版相比，手感「更清脆，力度合适」。正向幅度映射保持不变。完整手动报告通过核验。整个桌面共收到 257 次正向请求，完成 134 次启停，驱动零错误。定时器 4 次将正向目标清零。130 次停止在制动窗口结束时仍显示 BUSY，最终模块关闭且空闲。此次手感反馈无法确定马达是否在一个样本内完成制动。手机在 341 秒后自动回到 fastboot，7 项 A/B 状态均未改变。

**2026 年 12 月 18 日，默认交互版。** 120 秒普通 RAM 镜像沿用手感测试时的驱动和 PR1.3 原始输入。全程无触摸，单独核对总线和触觉均通过。驱动收到 88 次请求，完成 3 次启停，峰值为 4 档，错误为零，结束时处于空闲状态。报告确认 mcompositor 和 Nokia Swipe 在同一进程中。GLES 最后记录到第 3 次换帧，未达到 10 次的要求，整体验收未通过。手机在 161 秒后返回 fastboot，A/B 状态不变。

30 分钟交互镜像、常驻候选镜像及其 RAM 排练版均通过离线镜像、着色器和原始文件检查。排除两个传输程序和会话机器标识，常驻候选与排练镜像共 3,289 个条目一致。本次未安装常驻镜像。

## 会话服务

[普通 RAM 会话](upstart.zh-CN.md)由 `group-x` 启动 Xorg。原版 `xsession/group-desktop` 启动播放器、FIFO 读取器、timed、主题服务、policy-cfd、处于开机模式的 applauncherd、mcompositor、sysuid、qmkeyd、devicelockd、输入法和 Home。启用反馈时另有 immvibed、ngfd 和 mfeedbackd。板级提供心跳、时钟接口、隔离的音量输入和图形通道。

[6T 基带适配层](baseband/serving.rs)把实时 DMS、UIM 和 NAS 采样交给 CSD 的原版 SIM1、CSNet 插件以及 SSC。CSNet 的 ContextKit 提供方更新信号格。缺失或过期的样本无法证明已经注册。[在线诊断](upstart.zh-CN.md#实体基带与原版-sim1-插件)单独验证掉网和重新注册。离线体验保持基带关闭。

`GROUP_DESKTOP_DONE` 放行加载队列。原版首启任务决定何时显示 Home。普通 RAM 桌面只有在 `BASE_BOOT_DONE` 后才将 applauncherd 切到正常模式。合成器重启时，原版 `mcompositor-restarted` 事件触发输入法重启。服务诊断另行核对时钟和上下文服务归属、OHM 重启后的播放管理恢复，以及 qmkeyd2 重启后 sysuid 原有三项订阅的按键投递。

[输入清单](xsession.py)锁定 PR1.3 的 `/etc/init/xsession` 任务、原版程序、本地联系人插件和 CommHistory 激活文件。会话总线任务发布 `/tmp/session_bus_address.user`。启用 Upstart 时，[板级代码](xsession.h)记录文件索引器、OHM 会话代理、contactsd、commhistoryd、剪贴板、smartsearch 和 FeedEngine 的进程归属。只有未启用 Upstart 的构建才编译直接拉起这些服务的逻辑。

* **播放管理**　文件索引器启动后，`ohm-session-agent` 在会话总线上持有 `org.freedesktop.ohm_session_agent`，通过系统总线向 OHM 通知新会话。同一个 `ohmd` 加载 `libohm_media.so`，在会话总线上提供 `org.maemo.Playback.Manager`。[检查程序](session_bus.h)先订阅再调用 `GetMute`，核对该属主单独发出的布尔信号 `Mute`。
* **联系人**　`com.nokia.contactsd` 提供导入状态，本地运行原版生日、垃圾回收和修复插件。Qt Contacts 的 Tracker 引擎读取生日列表也需要 N9 的 Aegis 接口。[守护进程适配](contactsd-compat.c)核对运行中的程序文件，与通讯录、电话和信息共用[私有主目录属主检查](tracker_owner.h)，不授予元数据用户组权限。启动检查要求生日插件生成标记、回收插件写入查询文件，且活动导入列表为空。
* **通信历史**　两份原版 D-Bus 激活文件均指向 `commhistoryd`。同一 PID 必须持有 `com.nokia.CommHistory` 和 `org.freedesktop.Telepathy.Client.CommHistory`。原版 `CommHistory.client` 声明五条过滤规则。运行中的观察者返回 `Recover=true` 和四条规则，其中 Text 的句柄类型为 0、1、2，StreamedMedia 为 1，对应位掩码 7 和 2。桌面和电话回放均要求电话与信息两个进程加载 `libcommhistory.so.0`。
* **剪贴板**　原版 `clipboard` 通过 Qt 使用 X11 选区，没有独立的总线名称。[桌面回放客户端](session-check.cpp)写入测试选区，等管理器接管后退出，由第二个 Qt 进程读取并清空。

索引器取得全部 30 张测试照片的日期和尺寸后，回放经 Tracker 新增临时联系人，在 mKCal 中核对生日事件，再删除联系人，按 Tracker ID 核对同一事件的删除标记。检查程序只读打开日历。只有 `--desktop-check` 包含该客户端，报告只记录退出码，不含剪贴板或联系人内容。

2026 年 12 月 16 日，在隔离的 ARM32 QEMU 环境中，从候选镜像取出原版服务，配合 Xorg、Tracker、两条总线和临时主目录运行。已核对新增的五个名称、播放信号、观察者属性、剪贴板交接和生日增删。单独通过 D-Bus 激活 Telepathy 入口也能取得两个 CommHistory 名称。去掉会话代理后，播放管理名称消失。去掉剪贴板管理器后，交接失败。去掉属主映射后，contactsd 仍能注册，但没有生成事件。隔离环境未启动完整桌面和板级服务，整机总线检查如期未通过。离线会话不含 SIM、账号同步、通话或短信。

### 2026 年 12 月 16 日配对真机会话检查

测试前确认配对 6T 已回到 fastboot，A/B 状态与配对记录一致。临时 RAM 启动未启用触觉和无线功能。前两次桌面回放都核对了 24 个总线名称、四个新增进程、OHM 静音信号、空导入列表和四条观察者过滤规则。两次均通过剪贴板交接和生日增删检查。原版电话和信息各自加载了通信历史库。

前两轮均未通过全部验收。首轮拍到[充电横幅](desktop.zh-CN.md)，两张同日期缩略图顺序不同，且缺少 HAL 报告。下一轮 40 张画面和 93% 电量读数均匹配。Maliit 共八次采样，第 30,808 毫秒的首次采样在原版键盘窗口中出现差异。其余七次匹配，最终两张键盘裁剪也与先前基准完全一致。两次均在 190 秒后回到 fastboot，A/B 状态不变。自动回放不能确认实际触控和面板可见性。

独立构建复测保留相同程序、资源、回放时序和验收标准，通过了完整桌面和硬件核验。第 30,810 毫秒的第一次键盘采样匹配，八次源窗口采样、40 帧画面、30 张照片、系统总线 11 个名称和会话总线 13 个名称均通过。同一个 mcompositor 进程加载了 Nokia Swipe。电池插件上报 93/100 和 4,286 mV，与原版客户端一致。手机在 190 秒后返回 fastboot，A/B 状态不变。此前键盘采样差异的原因仍未确定。交互版和常驻候选版使用同一组 6,613 个原版输入和完全相同的硬件包，通过了离线核验，均未安装。

## 本地搜索

Home 按原版 `launcherbuttons.data` 排序，把搜索放在通讯录后面。原版 `search.desktop` 通过 invoker 和 M booster 启动 `/usr/bin/search`。对应的会话服务为 `com.nokia.maemo.meegotouch.ContentSearch`。前端通过 `libcontentmanager` 和 `libsmartsearch` 查询本地索引。固件保留了 `com.veveo.smartsearch` 服务文件，这个版本的查询实际走抽象 Unix 套接字 `/tmp/smartsearch-p2p` 上的点对点 D-Bus。[检查程序](search_peer.h)把监听套接字的 inode 与原版服务进程的文件描述符核对，不读取查询内容。

在全新的内存目录中，SmartSearch 会先检查 `/home` 的可用空间，再用 `rm` 清理自己的旧索引。原有 96 MiB tmpfs 现挂在 `/home`，由 root 管理，保留 nosuid、nodev 和 noexec。`/home/user` 仍为用户私有的 0700 目录。桌面提供已有 BusyBox 的 `rm` 入口。剪贴板启动后，仅搜索子进程等候原版 Tracker 首轮扫描和应用目录的语言标记。若同时启动，SmartSearch 可能在应用入库前创建空索引。新增联系人由原版服务异步分批处理。

原版 M 服务描述和插件提供 Contacts 和 ContentSearch 接口。[关联表](desktop.py)和 Tracker 条件供 libcontentaction 选择联系人的打开方式。为保持构建可复现，initramfs 将文件修改时间统一置零。在隔离的 ARM32 环境中，修改时间为零时，有效的联系人 URI 也找不到打开方式。恢复 `mimeinfo.cache` 和 `defaults.list` 在 PR1.3 中的原始修改时间后，同一个 URI 就能匹配 `opencontactcard.desktop`。[启动时](home.h)只在内存中恢复这两个时间戳，文件内容保持原样。

[搜索回放](probe_steps.h)从原版通讯录保存临时联系人，经 Maliit 输入 `Maths`，选择原版 `app.conf` 中的计算器别名，核对计算结果后返回搜索。只有此镜像带有[只读检查程序](search-check.c)，用 Tracker 和 SmartSearch 的记录 ID 核对应用和联系人。用户目录和索引随 RAM 会话结束而丢弃。

保存后持续亮屏约 95 秒，Tracker 已有该联系人，SmartSearch 仍只提供网页搜索。回放现在通过 MCE 待机 31 秒，再正常解锁。原版服务会监听屏幕状态变化。待机后，两份数据库都能查到同一个联系人 ID。若记录缺失或 ID 不一致，回放会在点击首条结果前停止。

2026 年 12 月 17 日，配对的 6T 通过了 21 帧搜索回放。从 `Maths` 结果行打开原版计算器，输入 2 + 3 后显示 5。返回同一搜索进程后，计算器排在首位，接着查到新增的 `Aie`。点按结果后，原版通讯录进程打开了独立的名片窗口。验收核对了两组数据库 ID、SmartSearch 的监听和已连接套接字、客户端模块、窗口属主、结果页及完整名片。三次滑动均返回主屏幕，A/B 状态未变。此次采用脚本输入和显示缓冲区回读，未确认人手触控、肉眼可见的屏幕、在线搜索或跨重启保存。

恢复原版 Accounts UI 后，其桌面入口按字母序排在浏览器之前，日历从第三个可见结果移到第四个。`search_body` 现在在第四项位置屏蔽日历日期（`SEARCH_DATE`）；首次 `v178` 运行仅因旧的第三项遮罩失败。2026 年 12 月 18 日 `v210 --probe search` 通过完整 21 帧回放，索引、待机、结果与名片检查保持不变。

另有未通过的记录。双倍分辨率回放中，移动后的图标逐一匹配，但 Qt 光线时间戳无效，MProgressIndicator 也未正常退出。两个后续实验版本均再次打开名片，整机检查仍在这两项失败。设备报告 0 lux，Qt 通道没有时间戳。播放器报告流结束，但在原有退出时限前没有报告 GStreamer 最终的 NULL 状态。实验性的信号处理改动已撤回。双倍分辨率回放尚未整轮通过。

启动器排序会改变主屏幕、状态菜单下方的暗色主屏幕和双倍分辨率参考图。2026 年 12 月 17 日，配对的 6T 完成了 40 帧桌面回放。按新位置对照，原有 13 个 114 × 148 的图标及文字区域逐像素一致。日历右移一列，仍显示设备当天的日期。五张状态菜单回读图下方的暗色网格均一致。[回放点按坐标](replay_grid.h)按已安装应用排序，快捷启动和任务卡片保留各自的位置。

第四轮 Review 后，Search 探针改为屏蔽完整的原版日历日期图标 `(380,425,20,82)`，不再只屏蔽数字区域：日期由 18 变为 19 时，其卷角阴影抗锯齿也会使附近 13 个像素变化；历史 `v383` 与当前 `v472` 现在得到相同的掩码正文摘要，并更新 `search` 与 `resumed` 基准哈希，边界测试仍然拒绝掩码外像素。2026 年 12 月 19 日 `v472 --probe search` 通过完整硬件与镜像核验。旧的双倍分辨率 Home 基准与日历掩码位置也按当前 21 项应用布局刷新，`v485 --probe density` 通过完整核验；更早的失败双倍分辨率记录保留为历史。

第五轮 Review 后，移除了扩大的 `SEARCH_DATE = (380,425,20,82)` 跳过掩码。`search` 与 `resumed` 现在对除 2 像素光标外的全部正文像素做逐字节校验：稳定区域（包括此前新增屏蔽的全部 990 个像素）由 `SEARCH_PAGES` 锁定，完整的 64 × 64 日历图标 `(364,428,16,80)`（含卷角阴影）则按会话上海日期（保留既有 0/210 s 跨午夜窗口）对照 31 个互不相同的 `SEARCH_CALENDAR_DATES` 摘要逐字节核验。这些摘要来自未修改的 PR1.3 `icon-l-calendar-01..31.png`：按 `QImage::scaled(64,64,Qt::IgnoreAspectRatio,Qt::SmoothTransformation)` 缩放到 `#E0E1E2` 底色、按 Search 方式旋转为竖屏，再经原版 `mcompositor`（`GL_LINEAR`，全屏 `GL_TRIANGLE_FAN`）合成到 FD630 `GBM_FORMAT_ARGB8888`（`GBM_BO_USE_LINEAR`）；诊断运行 `v503`–`v518` 定位了 Freedreno FD630 上 `Pbuffer` FBO 与线性 `GBM` 渲染之间的 1 LSB 差异，并对 `v383`（18 日）与 `v472`（19 日）实现零像素误差匹配。主机负向测试在 `search` 与 `resumed` 两页均覆盖：新增 990 像素全部变黑、稳定区域单像素错误、图标缺失/边缘黑块/阴影异常、错误日期、1 像素错位以及缺失采集时间戳。对提交 `82e902f` 双倍分辨率 Home 日历掩码的核查确认其仍为移动至新日历位置的 164 × 164 像素，未降低像素覆盖率。2026 年 12 月 19 日 `v519 --probe search` 通过干净的硬件与镜像核验；`v210` 与 `v472` 保留为历史记录。

加入 Angry Birds 后，日历在搜索结果中排第五。当前图标覆盖 x=16–79、y=444–507。使用相同的 PR1.3 缩放程序和 FD630 合成器在新位置重新采集了 31 天的基准，历史镜像仍使用第四行基准。两种布局都通过了定向离线复核，涵盖卷角阴影、光标边界和从计算器返回。

## 文档

Home 从 [office-tools-frontpage.desktop](launcher.py) 启动「文档」，图标位于计算器和订阅源之间。原版单实例 invoker 把 `-showfrontpage` 交给 M booster。其余两个桌面入口保持隐藏，用于文件类型关联和快速预览。原版服务文件提供 `com.nokia.OfficeToolsService`。首页通过 QtSparql 读取 Tracker。在列表中打开文件时，原版程序会再启动一个 Office 进程。[会话策略](desktop.py)逐一列出 PR1.3 的 `liboffice-tools-common` 使用的查看器总线名称。

[输入锁](inputs.json)包含查看器、Calligra、KDE 插件和 Poppler。服务缓存、导入过滤器、样式和新增的 9 张 color15 配色图片均与原版文件系统核对。Tracker 文件索引器使用原版文本、PDF、ODF 和微软 Office 提取器。[ELF 检查](toolchain.py)从原版宿主 `tracker-extract` 解析它们所需的配置和压缩包读取函数。

[专项回放](office.py)在文件索引器启动前将 `Alpha.odt` 和 `Beta.pdf` 放到 `MyDocs/Documents`。两个文件均不含链接。专项程序只读查询 Tracker，检查文档 ID 和 MIME 类型是否保持一致，并核对每次打开文件后 `nfo:fileLastAccessed` 的变化。这项回放不覆盖编辑和跨重启保存。

配对 6T 在上海时间 23:26 启动回放时，原版首页把两个文件归为“今天”。00:55 再次启动时，Tracker 里的 UTC 日期仍是本地的前一天，标题显示“昨天”。三张列表各有 225 个像素发生变化，均位于“今”和“昨”这一个字内。PDF 和 ODT 的正文画面完全相同。[核验器](office.py)先对照会话时钟检查访问时间，再把两个文件的 UTC 日期与最近一次访问时的上海日期比较，为每张列表选定唯一的精确参考。两个文件的日期不一致时拒绝通过。列表只排除实时状态栏，两个查看器都核对全屏。

2026 年 12 月 17 日，首次配对 RAM 回放进入了文档列表，但加载指示器一直转动。原版启动器为查看器创建了独立进程，后者无法取得会话总线名称。补齐原版查看器名称后，两轮 12 帧回放均通过 Office 专项检查，用时分别为 73.845 秒和 73.899 秒。每轮有五次核实过的 invoker 请求，对应三个不同进程。其中两次单实例请求将同一个首页窗口带回前台。两个正文窗口分别属于独立的查看器服务，都加载了原版查看器插件。两轮 PDF 和 ODT 正文画面逐像素一致。读完 PDF 再读 ODT 后，ODT 移到列表首位。两篇文档在 Tracker 中的 ID 都保持不变。三次侧滑返回 Home 均由加载了 Nokia Swipe 的 PR1.3 `mcompositor` 处理。

同一台手机另用 RAM 诊断镜像补测了临时生成的 DOCX、XLSX 和 PPTX，通过原版 `OfficeToolsInterface.launchFile` 打开文件。使用的 PR1.3 文件和资源包与文档专项相同。三个原版查看器分别显示 Word 段落、工作表和幻灯片标题。会话总线属主、窗口进程和 Tracker 记录均能对应，每次只更新当前文件的最近访问时间。首份工作表显示了行名，B 列在画面之外。这些文件和补充诊断脚本均未放进普通镜像或 Git。测试只覆盖简单样本。

窄列 XLSX 样本**未通过**。第一组的 B1、B2 分别为 14 和 8，B3 显示 22。空行之后，工作表 XML 的 A5、A6 分别为 14 和 8，A7 为 `SUM(A5:A6)`，缓存值为 22。文件中没有 B5 到 B7。查看器却将两个数显示在 B5、B6，并在 B7 显示 0。文件大小变化也使列表画面与首份样本不同。未将窄列样本设为新的验收参考。

独立的 QEMU ARM 环境使用相同的原版 Office、查看器和 Calligra 二进制打开同一份 XLSX，复现了错列和错误合计。X11 横屏窗口与 6T 竖屏读回中的工作表原点相同。从 (0, 55) 开始比较宽 480、高 415 像素的区域，两边蓝色通道低于 90 的像素位置完全一致。该比较只覆盖前七行。未在驱动中修正显示，也未改写文件。

「文档」位于第四行第一列，原有 15 个应用的图标和文字均保持原样。订阅源、备忘和用户指南各顺移一位，状态菜单遮罩下的画面只在该行有变化。常驻桌面预演中「电源管理」移到第五行第一列，图标和文字像素不变。40 帧标准桌面和 27 帧电源预演均通过界面检查，通讯录关闭和重开流程也已通过。整机验收仍因持续 0 lux 时 Qt 缺少有效环境光时间戳而失败。各轮均从 RAM 启动并正常返回 fastboot，A/B 状态未变。脚本输入和显示缓冲区读回不能确认屏幕可见性和手指触控。

为账户目录恢复原版 `DejaVuSans.ttf` 后，fontconfig 对 PDF 查看器中未嵌入 Helvetica 的回退字形发生变化，只影响该单张 PDF 文本页；其余四个 Office 页面仍逐字节一致。第一轮 Review 整改只重新采样 `first_doc` 单页精确画面，保留 ODT 文本、列表、文档流程和 XLSX 限制不变；2026 年 12 月 18 日 `v191 --probe office` 通过完整 12 帧 Office 回放。

## 视频

Home 通过原版 [video-suite.desktop](launcher.py) 启动「视频」，位于音乐和设置之间。会话策略提供原版 `com.nokia.VideoSuite`、`com.nokia.maemo.meegotouch.VideoSuiteService` 和 `com.nokia.video.Thumbnailer1` 名称。原版列表、播放器、控件、译文、图标、启动图和 `video.css` 均来自[输入锁](inputs.json)。

原版 `QmCallState` 通过 MCE 查询通话状态。[设备模式](device_mode.py)恢复 MCE 模块列表中的原厂 `libcallstate.so` 后，未修改的播放器不再误判手机处于通话中。RAM 会话将 `MyDocs` 挂载为独立的 `ramfs` 卷，对应原机独立的 MyDocs 文件系统，使 MAFW 卷监视器把 `file:///home/user/MyDocs` 识别为挂载点。

输入锁包含 Video & TV 程序、缩略图服务、Tracker 的 GStreamer 提取模块和 TagReader 插件、MAFW GStreamer 渲染器，以及 AVI、MJPEG、PNG 帧和 X11 输出所需的原版 GStreamer 插件。本地 [`libfajita-media.so`](media-compat.c) 把不存在的 `omapxvsink` 映射为同一 XOverlay 窗口中的原版 `ximagesink`，把本地 ARM32 `xviddec` 的优先级排在缺失的 DSP 解码器之上，补齐该插件用到的一个 pad 模板函数，并清除 playbin2 的 `NATIVE_VIDEO` 标志，使只声明 RGB 的原版 `ximagesink` 能完成 MJPEG 输出协商。私有插件目录和注册表只传给渲染器进程。本地 [`libfajita-query.so`](video-query.cpp) 只规范化 6T 产品名生成的 `urn:equipment:` SPARQL IRI，保留设置里的产品名。

[专项回放](video.py)在文件索引器启动前把一段确定性的静音 8 秒 320 × 176 Motion JPEG AVI（5 帧/秒，每 2 秒换一种颜色）写入 `MyDocs/Movies`。原版索引器和缩略图服务登记它的 MIME 类型、尺寸和时长，原版 Video & TV 播放器通过 MAFW 渲染器全屏播放。专项程序核对原版应用、索引器与渲染器的属主，VideoSuite 的 D-Bus 名称，加载的通话状态模块，Tracker 元数据，列表页和两帧播放画面（依次为红、蓝），然后正常返回 Home。

「视频」位于第三行第三列，处于音乐和设置之间。设置、计算器、文档、订阅源、备忘和用户指南各顺移一位，用户指南移到第五行。[常驻电源回放](power_replay.py)改为在第五行第二列核对原有的 114 × 144「电源管理」图标。

2026 年 12 月 18 日，两轮干净的配对 RAM 回放通过了视频专项和 `verify.py --capture --require-hardware --probe video`。每轮收到 8 张截图，核对了原版应用、索引器与渲染器的属主，VideoSuite 的 D-Bus 名称，通话状态模块，索引元数据，列表页和两帧播放画面。Tracker 记录为 `Sample.avi`、`video/x-msvideo`、8 秒、320 × 176。全程没有出现格式错误提示，播放结束后回到详情页，最后一次侧滑返回 Home。配对返回后仍使用 A 槽，A/B 状态未变。原版 `video-suite` 加载了 `libfajita-query.so` 和 Tracker 扩展，独立的 MAFW 渲染器加载了 `libfajita-media.so`、`libgstximagesink.so` 和 `libgstjpeg.so`。MCE 加载了 `libcallstate.so`，查询结果为 `none` / `normal`。

Review 后收紧了 SPARQL 兼容路径。原厂 `applauncherd.bin` 通过预链接的 SignOn/账户依赖继承了 `libQtSparql`，因此后置 `dlopen` 无法抢占 `QSparqlQuery`。现在由已预加载的 [`libfajita-session.so`](launcher-compat.c) 提供构造入口：仅当被限制的应用为 `VIDEO` 时才调用 `libfajita-query.so` 的 `fajita_query_forward`，其他 booster 的原始 `QString` 和类型原样交给原版构造函数。`libfajita-query.so` 只在 Video booster 加载，其转发实现只改写 `urn:equipment:` IRI 内的非法字符。原始构造函数或 Video 辅助函数缺失时会打印诊断并中止，不再返回未构造对象。2026 年 12 月 18 日 `v164 --probe video` 再次通过列表、两帧播放、Tracker 元数据、渲染器模块以及 `PROCESS VideoQuery ... libfajita-query.so=1` 与 Video booster PID 的显式关联检查；此前 `v157` 的空列表失败已定位为旧的延迟加载路径并保留为证据。

同日 40 帧桌面回放通过，覆盖新的主屏幕参考值和五张状态菜单画面及更新后的下方遮罩。此前一次干净视频回放虽返回 fastboot 且 A/B 状态未变，但未通过检查：第 4 张截图起捕获失败，媒体渲染器以信号 7 退出。该轮单独保留，不计入通过。前后各诊断构建均未再出现这两种失败，其中两轮带有捕获和渲染器插桩。测试只覆盖静音 Motion JPEG 样本，未验证 Xvid 播放、音频输出和启用 MyDocs 持久化时的视频播放。脚本触控和显示缓冲区回读不能确认屏幕可见性和手指操作。

## 账户

Home 通过原版 [accountsui.desktop](launcher.py) 在「视频」和「设置」之间启动「账户」。会话策略开放 `com.nokia.AccountsUI`、`com.nokia.accounts-ui` 以及原版供应商设置进程使用的 14 个 `com.nokia.AccountPlugin.<provider>` 名称。原版界面、四个 Qt 服务插件、供应商与服务描述、译文、图标、启动图和 AccountSetup 主题样式均来自[输入锁](inputs.json)，完整的 `/usr/lib/AccountSetup` 目录也逐项锁定，包括 12 个 shell 包装脚本、12 个设置程序和原版 QML 插件。

供应商设置在独立的 booster 进程中运行。[启动策略](launcher_policy.h)允许这 12 个确定的 `/usr/lib/AccountSetup/bin/*plugin` 路径，[retail.py](../../core/pr13/retail.py) 保留原版 `#!/bin/sh` 包装脚本的可执行位，但不把它们当作 ELF 分析。专项程序观察到供应商窗口 `emailplugin/Emailplugin`。账户继续使用原版中英文资源。中文语言包在汉字之间包含 U+FEFF；现在同时打包原版 `DejaVuSans.ttf` 并加入 fontconfig 目录，排在 Nokia Pure 和 MHei 之后，其中 U+FEFF 的步进宽度为零。未修改语言包或原版二进制。

[隔离回放](accounts.py)打开账户页，截取空状态页面，点「增加帐户」，截取滚动前后的供应商列表，打开「其他邮件帐户」并在独立供应商窗口中截取原版邮件设置页，再用供应商的返回按钮回到列表，最后收起应用返回 Home。检查内容包括两个进程和窗口属主、`com.nokia.AccountsUI` 与 `com.nokia.AccountPlugin.email` 的 D-Bus 属主、已加载的 `NAccountsUI`、`AccountPlugin`、`NAccountPlugin` 和服务模块，以及 `/home/user/.accounts/accounts.db` 是否存在；五张页面主体都做精确比对。未验证创建账户、保存凭据、登录、联网以及其他供应商的设置流程。

「账户」位于第三行第四列，处于「视频」和「设置」之间。设置、计算器、文档、订阅源、备忘和用户指南各顺移一位，用户指南位于第五行。[常驻电源回放](power_replay.py)改为在第五行第三列核对原有的 114 × 144「电源管理」图标。其余桌面区域与旧参考逐像素一致；主屏幕主体和状态菜单遮罩参考已按配对回读更新。

2026 年 12 月 18 日，两轮干净的配对 RAM 回放通过了账户专项和 `verify.py --capture --require-hardware --probe accounts`。每轮收到 10 张截图，126 秒后返回 fastboot，仍使用 A 槽且 A/B 状态未变。原版 `accounts-ui` 和 `emailplugin` 进程分别拥有各自的窗口，会话总线的 `com.nokia.AccountsUI` 与 `com.nokia.AccountPlugin.email` 属主与进程一致。界面加载了 `libNAccountsUI.so.1` 和 `libAccountPlugin.so.1`，供应商进程加载了 `libNAccountPlugin.so.1`，本地账户数据库存在。40 帧桌面回放也通过了新的主屏幕参考和全部五张状态菜单遮罩参考，其余已保存区域均一致。本次采用脚本触控和显示缓冲区回读，未确认屏幕可见性或手指触控，也未创建账户、保存凭据、登录、访问网络或打开其他供应商的设置页。

邮件恢复原版 `emailplugin` 样式后，供应商窗口底部显示原版深色导航栏。只有 `email_setup` 单页画面变化，其余四个账户页面保持逐字节一致。第一轮 Review 整改仅重新采样该单页精确画面，2026 年 12 月 18 日 `v193 --probe accounts` 通过完整 10 帧账户回放。

## 邮件

Home 通过原版 [mail.desktop](launcher.py) 在「信息」和「日历」之间启动 Fenix Mail。原版 `Exec` 行使用 invoker、`--global-syms --wait-term --type=m` 和 `/usr/bin/fenix %U`；原版服务文件提供 `com.nokia.fenix`。会话策略开放该名称，启动白名单也包含 `/usr/bin/fenix` 与 AccountSetup 供应商程序。[输入锁](inputs.json)锁定 Fenix 主程序、运行时界面插件 `libfenixmeegotouch.so`、QMF 消息服务、存储管理器以及 IMAP、POP、SMTP 和设置服务插件，同时包含 `qmftool` 和原版 `messageserver.sh`。原版邮件主题（`mail.conf`、`mail.css`、SVG 资源、基础主题中的 38 张图片和 Blanco 覆盖样式）、邮件图标以及 `accountssso`、`activesync`、`common`、`mail`、`transfer` 语言包均已选取。邮件样式表增加了原版 color8 配色图片，使固定的主题配色集合更新为 106 张图片。

原版 QMF Exchange 服务插件 `libmfemail.so` 未包含在镜像中：原版二进制引用了 `_ZN9MfeSource18cancelExternalSyncEv`，而 PR1.3 根文件系统中没有其他文件定义该符号，因此离线 ELF 符号检查会拒绝未修改的插件，除非新增替身实现。因此 Exchange 邮件同步不可用；其余 QMF 服务插件保持锁定。

[隔离回放](mail.py)打开邮件，截取首次设置页，点按原版按钮，并确认 Fenix 通过 D-Bus 账户设置接口以邮件服务过滤条件启动原版 `accounts-ui`。第二张截图是原版供应商列表，包含 Exchange、Google 和其他邮件帐户。检查绑定 Fenix 窗口 `mail/Mail` 与 `com.nokia.fenix` 属主，以及加载的 `libfenix.so.0`、`libfenixmeegotouch.so` 模块；同时绑定独立的 `accounts-ui/Accounts-ui` 窗口、`com.nokia.AccountsUI` 属主和 `libNAccountsUI.so.1` 模块。未启动 `messageserver.sh` 或创建邮箱，未同步、编写或发送邮件，也未尝试在线登录。脚本触控和显示缓冲区回读不能确认屏幕可见性或手指触控。

「邮件」位于第二行第二列，处于「信息」和「日历」之间。日历、时钟、相机、多媒体资料、音乐、视频、账户、设置、计算器、文档、订阅源、备忘和用户指南各顺移一位，相机从第三行开始，用户指南位于第五行第三列。[常驻电源回放](power_replay.py)改为在第五行第四列核对原有的 114 × 144「电源管理」图标。其余桌面区域与旧参考逐像素一致；主屏幕主体、日历图标位置和状态菜单遮罩参考已按配对回读更新。

2026 年 12 月 18 日，两轮干净的配对 RAM 回放通过了邮件专项和 `verify.py --capture --require-hardware --probe mail`。每轮收到 7 张截图，103 秒后返回 fastboot，仍使用 A 槽且 A/B 状态未变。原版 Fenix 进程拥有 `com.nokia.fenix` 并加载了 `libfenix.so.0` 与 `libfenixmeegotouch.so`；账户交接进程拥有 `com.nokia.AccountsUI` 并加载了 `libNAccountsUI.so.1`。40 帧桌面回放也通过了新的主屏幕、日历图标位置和全部五张状态菜单遮罩参考，其余已保存区域均一致。未创建邮箱、未启动 `messageserver.sh`，未验证消息传输、Exchange 同步、在线登录、屏幕可见性或手指触控。

## 同步

原版 `sync-ui.desktop` 入口不在 MeeGo 主屏显示（`NotShowIn=X-MeeGo`）；设置里的同步项使用同一 invoker 命令，会话服务 `com.nokia.syncui` 也会启动 `/usr/bin/sync-ui`。会话策略开放 `com.nokia.syncui`，启动白名单包含 `/usr/bin/sync-ui`。[输入锁](inputs.json)锁定 `sync-ui` 及原版主题标记 `synchronization.conf`；同时选取同步主题、`synchronization-ui` 图片和 `synchronization` 语言包，依赖库由已校验的原版根文件系统解析。

[隔离回放](sync.py)无法点按主屏上的隐藏入口，因此通过会话的受限启动器执行与 `sync-ui.desktop` 相同的原版 invoker 命令，等待原版窗口并截取空的同步页面（「无设备」及「增加设备」）。检查绑定 `sync-ui/Sync-ui` 窗口、`com.nokia.syncui` D-Bus 所有者、界面进程以及已加载的 `libsyncwidget.so.0`、`libsynctransferui.so.0` 模块，随后最小化返回 Home。未启动同步守护进程 `msyncd` 和设置中的「同步与备份」分类；当前没有配置或设备，未验证设备配对、蓝牙、账户同步、备份和在线服务。

该隐藏应用不占用主屏位置，因此主屏幕参考、日历图标位置和常驻「电源管理」位置与邮件布局一致。

2026 年 12 月 18 日，两轮干净的配对 RAM 回放通过了同步专项和 `verify.py --capture --require-hardware --probe sync`。每轮收到 6 张截图，分别在 97 和 95 秒后返回 fastboot，仍使用 A 槽且 A/B 状态未变。原版 `sync-ui` 进程拥有 `com.nokia.syncui` 并加载了 `libsyncwidget.so.0` 与 `libsynctransferui.so.0`；截图显示带「增加设备」按钮的空状态页面，最后一次滑动返回 Home。专项使用脚本启动和触控以及显示缓冲区回读，未验证配置、设备配对、守护进程同步、蓝牙、备份或在线服务。

## 分享

原版 `share-ui.desktop` 入口不在 MeeGo 主屏显示（`NotShowIn=X-MeeGo`）；固件服务文件 `com.nokia.ShareUi.service` 通过 M booster 携带分享启动图执行 `/usr/bin/share-ui --service`。会话策略开放 `com.nokia.ShareUi` 以及原版 `MApplicationService` 用于单实例派发的 `com.nokia.share-ui` 名称，启动白名单包含 `/usr/bin/share-ui`。[输入锁](inputs.json)锁定 `/usr/bin/share-ui`、`/etc/share-ui.conf`、`/usr/lib/share-ui/implementations/libdefault.so`（内容为原版 `libnokia-share-ui.so` 符号链接目标）以及 `libnokia.so`、`libmms-share-plugin.so` 插件。原版 `libwebupload.so` 引用了未定义的 `_ZN15WebUploadMethod12pageFinishedEv` 符号，因此未纳入，在线发布功能不可用。同时选取基础主题 `libnokia-share-widgets`、`images/sharing` 缩略图背景、`icon-l-sharing-*` 图标、分享启动图和 `common` 语言包。

[隔离回放](share.py)无法点按隐藏的启动入口，因此与桌面回放一样先向会话的 `MyDocs/Pictures` 种入原版 JPEG 供 Tracker 索引，再用 `file://` 项目执行原版 invoker 命令。截取的分享页显示原版预览和文件信息、「取消」、彩信与蓝牙两行以及「新帐户」按钮。检查绑定 `share-ui/Share-ui` 窗口、boost 进程及已加载的 `libshare-widgets.so.0` 和 `libshare-ui-common.so.0` 模块，以及 `com.nokia.share-ui` 的 D-Bus 所有者，随后最小化返回 Home。未调用 D-Bus `share()` 接口，未执行分享、彩信或蓝牙传输、新建账户或在线发布，也未验证其他插件项。该隐藏应用不改变主屏布局和已有参考值。

2026 年 12 月 18 日，两轮干净的配对 RAM 回放通过了分享专项和 `verify.py --capture --require-hardware --probe share`。每轮收到 6 张截图，分别在 98 和 99 秒后到达 fastboot，仍使用 A 槽且 A/B 状态未变。原版 boost 后的 share-ui 进程加载了 `libshare-widgets.so.0` 和 `libshare-ui-common.so.0`，拥有 `com.nokia.share-ui`，并生成相同的分享页面哈希；最后一次触控返回 Home。脚本启动、触控和显示缓冲区回读不能确认实际屏幕可见性或手指触控。

## 传输

原版 `transfer-ui.desktop` 入口不在 MeeGo 主屏显示（`NotShowIn=X-MeeGo`），直接执行 `/usr/bin/transfer-ui --showUI`；固件服务 `com.meego.transferui.service` 也直接启动 `/usr/bin/transfer-ui`，不经过 invoker 或 M booster。会话策略开放 `com.meego.transferui` 和 `com.meego.transfer-ui.interface`，[启动入口清单](launcher.py)锁定这两个原版文件。[输入锁](inputs.json)锁定 `/usr/bin/transfer-ui`、`/usr/lib/transfer-ui/implementations/libdefault.so`（内容为原版 `libnokia-transfer-ui.so` 符号链接目标）、设置文件 `tuisettings`，以及 `com.nokia.FeedTransfer`、`com.nokia.as-info-ui` 客户端定义。同时选取基础主题 `libnokia-transfer-widgets` 和 `libtransfereventextension` 样式、传输与未知内容图标以及 `transfer` 语言包；依赖库由已校验的原版根文件系统解析。

[隔离回放](transfer.py)通过会话的受限启动器直接执行桌面命令，等待原版 `transfer-ui/Transfer-ui` 窗口并截取带「完成」按钮的空传输页（「无传送」）。它把窗口进程及已加载的 `libnokia-transfer-widgets.so.1`、`libdefault.so` 模块与窗口读取到的 `com.meego.transferui` D-Bus 所有者绑定，随后最小化返回 Home。未启动传输客户端或数据模型服务，未执行上传、下载、暂停、继续、取消、重试或进度状态。该隐藏应用不改变 Home 和已有参考值。

2026 年 12 月 18 日，两轮干净的配对 RAM 回放通过了传输专项和 `verify.py --capture --require-hardware --probe transfer`。每轮收到 6 张截图，分别在 95 和 99 秒后到达 fastboot，仍使用 A 槽且 A/B 状态未变。原版 transfer-ui 进程拥有 `com.meego.transferui`，加载了 `libnokia-transfer-widgets.so.1` 和 `libdefault.so`，并生成相同的空传输页哈希；最后一次触控返回 Home。脚本启动、触控和显示缓冲区回读不能确认实际屏幕可见性或手指触控。

## 应用级 GLES

合成器使用的 [ARM32 GLES 客户端与 EGL 窗口](../../adapters/graphics/egl-window.c)也通过独立 broker 为应用服务。PID 1 携带 Adreno 渲染节点启动 `/bin/app-gles-hub`，在 `/tmp/fajita-app-gles.sock`（权限 0600，UID 1000）监听。客户端连接后收到一个封口的共享通道，hub 为其派生独立的 `/bin/gles-worker` 并传入 GBM 后端和渲染描述符。会话环境通过 `/usr/lib/fajita-app-gl` 解析 `libGLESv2.so` 与 `libEGL.so`；适配层随 Qt 和 GL 应用加载，但只在初始化 EGL 时连接 broker。它导出 PR1.3 的完整 GLES2 符号集合以及 EGL 窗口、pbuffer、上下文、配置和查询子集；EGL pixmap 表面、客户端缓冲 pbuffer、copy-buffers 和 bind-tex-image 操作返回拒绝。原版合成器继续使用自己的私有适配层和工作进程，不受影响。适配层在 Qt 尚未提供显示连接时会为 `eglGetDisplay(EGL_DEFAULT_DISPLAY)` 打开配置的 X 显示。由于 PR1.3 可执行文件可带优先于 `LD_LIBRARY_PATH` 的 `DT_RPATH=/usr/lib`，Home 会在既有 paint/raster 构造函数清除 `LD_PRELOAD` 后通过 `FAJITA_APP_GL_PRELOAD` 为子进程保留应用适配层；Drive 依赖这一路径。

隔离的 `appgl` 专项只为该探针编译一个 ARM32 EGL/GLES2 诊断客户端。它创建 854 × 480 全屏 X 窗口，编译链接着色器，查询活动 uniform 和 attribute，调用新增标量与查询接口，上传纹理与 VBO，渲染 FBO，绘制全屏棋盘纹理和 FBO 方块后退出，再进行最终 Home 截图。验收绑定 `appgl-test/Appgl-test` 窗口的客户端进程、已加载的 `libGLESv2.so`、`APPGLAPP APPGLTEST result=ok` 行以及工作进程的 `GLES renderer=FD630` 启动与交换计数。未测试屏幕实际可见性或触控。

[uniform 检查](gles.zh-CN.md#第六阶段-uniform-查询)覆盖浮点和整数回读。候选名称分配失败时须保留输出缓冲区原值，随后在同一工作进程中立即重试成功。

[EGL 绑定检查](gles.zh-CN.md#上下文与表面)要求一条线程未调用 `eglReleaseThread` 就退出后，另一条线程能读到它最后一次排队清屏的结果。绘制与读取目标分开时，分别在第二个目标上传期间和最后绑定前中断切换。两次失败都须保留原来的绑定、视口、裁剪框和像素。核验器在相应阶段分别检查 `exit_flush=1` 和 `pair_rollback=2`。

同一次 AppGL 启动还运行链接到合成器适配库的第二个 [ARM32 图像测试程序](tests/egl_image_test.c)，覆盖 [EGL 图像生命周期](gles.zh-CN.md#第五阶段-egl-图像)，并复核像素传输。独立的应用适配库仍不提供 EGL 图像扩展。

2026 年 12 月 18 日，两轮干净的配对 RAM 回放通过了应用级 GLES 专项和 `verify.py --capture --require-hardware --probe appgl`。每轮收到 6 张截图，分别在 96 和 95 秒后到达 fastboot，仍使用 A 槽且 A/B 状态未变；截取的页面匹配同一固定哈希。脚本启动和显示回读不能确认实际屏幕可见性、触控或长期应用兼容性。

完成第一轮 Review 整改后，应用适配层只声明实际实现的扩展：`eglQueryString(EGL_EXTENSIONS)` 返回空串，拒绝 EGLImage/KHR 入口，离线校验检查编译产物的声明、导出符号以及 APP_ADAPTER/APP_EGL 一致性。uniform 查询按驱动返回的每个活动数组元素位置解析，只复制该标量/向量/矩阵/布尔元素的分量数，非法位置保留 `GL_INVALID_OPERATION` 且不改写调用者缓冲区。删除缓冲区同时清除客户端与 worker 的 `ARRAY_BUFFER`/`ELEMENT_ARRAY_BUFFER` 绑定和顶点属性引用，客户端数组可继续绘制。EGL 窗口表面、上下文、pbuffer、`eglMakeCurrent`、`eglReleaseThread` 与 `eglTerminate` 使用带存活标记的池化句柄，支持同进程表面重建与重复交换，拒绝陈旧句柄和 pbuffer 交换，并把启动共享通道图案校验与后续表面分离。hub 校验 `SO_PEERCRED`，把 worker 绑定到应用 PID，回收子进程并记录 `worker`、`start`、`disconnect`、`exit status=0`；appgl 专项要求唯一 hub、完整有序的 worker 生命周期、单调的 swap/draw/upload/program 计数且无 GL 或 hub 错误，主机负向测试拒绝先成功后失败。2026 年 12 月 18 日 `v139 --probe appgl` 通过扩展后的真机专项，uniform、buffers、lifecycle 全部通过，最终 worker 被回收，截图匹配固定 appgl 页面。脚本输入和回读仍不能证明屏幕可见性。

第二轮 Review 后，应用 worker 使用真实 EGL 上下文及原有共享组，并为每个 EGL 窗口表面创建独立的原生 GBM/EGL 窗口表面，使窗口继续走原版 GBM 默认帧缓冲与交换路径；pbuffer 表面仍按共享组使用独立离屏帧缓冲。draw/read 表面、`glBindFramebuffer(0)` 和应用自建 FBO 保持 GLES2 语义，worker 内部对象不会出现在应用可见绑定中。 Mesa GBM/DRM EGL 后端没有 PbufferSurface 能力，因此 pbuffer 在每个共享组使用独立离屏帧缓冲仿真，窗口保持原生表面。扩展后的 appgl 专项覆盖长名称和结构体 uniform、标量/向量/矩阵/布尔/采样器查询、数组首/中/末元素及调用者保护范围、EBO 与客户端数组及 VBO 属性混用、缓冲区删除与名称复用后的精确像素回读、独立与共享上下文、不同尺寸 pbuffer、多窗口表面的交替绘制/交换/内容保持、窗口与 pbuffer 交叉 draw/read、上下文与表面的反复创建/切换/销毁/重建、`eglTerminate` 多轮重初始化，以及包含快速、并发和异常断开客户端后再空闲回收窗口的 hub 测试。验收要求唯一有序的最终成功记录、全部 API 阶段、固定的 `uniform_locations` 诊断行、唯一单调的 swap/draw/upload/program 计数和完整有序的 worker 生命周期；hub 必须在下一次 worker 启动前回收已断开的 worker。主机负向测试拒绝追加或重复成功记录、缺失/重复阶段、缺失检查点或 uploads 为零的检查点、截断日志、滞后失败、错误 worker 归属和延迟回收。

2026 年 12 月 18 日 `v375 --probe appgl` 通过硬件与镜像核验：唯一有序成功记录、全部 9 个 API 阶段、固定 uniform 位置、6 个 worker 生命周期（含正常、并发与异常断开 hub 客户端及空闲回收）以及固定最终画面均通过。

最终源码再次通过 `v385 --probe appgl` 相同核验。第二轮回归矩阵还通过了 `v367` 驾驶、`v369` 干净驾驶、`v370` 视频、`v376` 账户、`v377` 邮件、`v378` 同步、`v379` 分享、`v380` 传输、`v381` Office、`v382` 订阅源和 `v383` 搜索专项，随后通过 `v384` 地图与 `v385` AppGL 专项。

第三轮 Review 后，EGL 适配层与 GLES 客户端按线程维护当前 draw/read 绑定和 EGL 错误状态；共享通道携带所属 context/draw/read 权标串行提交批次，工作进程激活对应真实 EGL 上下文，以 `EGL_BAD_ACCESS` 拒绝跨线程抢占，并在 `eglReleaseThread` 或线程退出时只解除该线程绑定而不销毁对象。销毁当前表面或上下文立即使其句柄失效，但延迟到没有线程持有后才释放；带标签句柄使用 19 位代际，回收的槽位不会与新对象混淆。pbuffer 在独立共享组交替使用时通过每组 backing 纹理和 CPU shadow 同步像素，覆盖多组循环、同组多上下文、不同尺寸、draw/read 分离、局部更新、最后上下文销毁以及应用 FBO 隔离。共享缓冲区在客户端与 worker 使用版本化实例表：删除名称只清除当前上下文绑定，其他上下文保留旧对象引用，名称可立即复用于新对象，最后一个引用消失后回收存储。Mesa 以 ES2 创建的上下文内部可能带 ES3 状态，因此适配层强制 GLES2 默认帧缓冲语义：默认帧缓冲附件查询返回 `GL_INVALID_OPERATION` 且不改写调用者缓冲区，内部 FBO、renderbuffer、纹理名称从 `Is*`、绑定与查询中隐藏，逻辑 viewport/scissor 按 drawable 尺寸初始化。`eglTerminate` 标记对象延迟删除，允许当前线程继续提交客户端命令直到释放，随后同一 `EGLDisplay` 可干净重初始化；若上一会话的对象仍在某线程保持当前绑定，`eglInitialize` 返回 `EGL_NOT_INITIALIZED`。日志采集在到达行数上限时输出 `TRUNCATED`，验收程序拒绝该标记。appgl 验收为每种 worker 要求独立确定的固定工作量（主 worker 在交换 1/2/3/10 的检查点及最终 `swaps=16 draws=32 uploads=3 programs=9`，hub 客户端 `1/0/0/0`，重初始化 worker `0/0/0/1`，最终恢复 worker `1/2/2/1`），并拒绝缺失或多余检查点、少报计数、错误归属和滞后失败。诊断窗口在配对 UI 保存 AppGL 画面并写出 `/run/appgl-captured` 前保持映射，随后在最终 Home 截图前关闭。2026 年 12 月 19 日 `v417 --probe appgl` 通过完整硬件与镜像核验，包含全部九个阶段、严格逐 worker 计数和固定 appgl 画面；中间失败构建 `v389`–`v415` 均保留。最终源码回归矩阵还通过了 `v419` 干净驾驶、`v422` 地图、`v423` 干净地图、`v424` 驾驶、`v425` 视频、`v426` Motion、`v427` Apps 与 `v428` Power。AppGL、Maps、桌面、驾驶、视频与 Apps 的 `gles-worker`、`app-gles-hub`、`libGLESv2.so` 与 EGL 适配层哈希完全一致；只有 Motion 与 Power 诊断构建按已记录的 `MOTION_CHECK`/`POWER_CHECK` 计时插桩在工作进程和合成器适配层产生差异。


第四轮 Review 后，`eglSwapBuffers` 先校验调用线程当前的 draw 表面，在未绑定上下文、窗口属于其他线程、draw/read 分离时交换 read 表面以及窗口失效时以 `EGL_BAD_SURFACE` 拒绝，不产生交换；worker 重复该校验，并通过共享通道的 `failure` 字段传回可恢复的 EGL/GL 资源失败而不退出。draw/read framebuffer 缓存在回读/上传操作后跟随真实 GL 绑定，删除时只清除匹配的 FBO；并发交换、draw/read 分离和故障注入测试覆盖这些路径，`PROBE_APPGL` 故障点只编译进 appgl 探针 worker。pbuffer 通过共享深度模板纹理和 CPU shadow 在跨上下文、共享组、A→B→A 循环、销毁原上下文、局部 scissor 更新及不同尺寸下维护 24 位深度和 8 位模板，并以实际绘制和精确回读验证。共享缓冲区在最后一个绑定或属性引用消失时回收客户端、worker 和 GPU 存储，覆盖绑定 0、替换缓冲区/属性和上下文销毁。应用纹理、renderbuffer 和 framebuffer 使用独立单调分配的真实 Mesa 名称，使生成、绑定、删除、查询、附件设置和名称重用与应用内部 `0x7f...` 对象完全隔离，非法内部附件不会改变现有绑定和内容。appgl 验收要求交换 1/2/3/10 检查点及最终 `swaps=20 draws=62 uploads=3 programs=11`（深度测试新增 30 次绘制和两个程序），hub 客户端 `1/0/0/0`，重初始化 worker `0/0/0/1`，最终恢复 worker `1/2/2/1`。2026 年 12 月 19 日 `v451 --probe appgl` 通过完整硬件与镜像核验。最终源码回归矩阵还通过 `v452`–`v455`（连续四轮桌面回放，各 40 张画面与 45 次回读）、`v456` 干净驾驶、`v457` 地图、`v458` 干净地图、`v460` 驾驶（`v459` 保留为 `MProgressIndicator=137` 失败记录）、`v461` 视频、`v462` Motion、`v463` Apps、`v464` Power、`v465` 账户、`v466` 邮件、`v467` 同步、`v468` 分享、`v469` 传输、`v470` Office、`v471` 订阅源、`v472` 搜索、`v476` Settings、`v477` 壁纸、`v478` 电话、`v479` 通信历史、`v480` 键盘、`v487` 触觉反馈、`v482` 启动、`v483` 锁屏、`v484` 时钟与 `v485` 双倍分辨率专项；标准与 `--retina` 光栅专项（`v486`、`v488`）也通过。基础构建共享完全相同的 `gles-worker`、`app-gles-hub`、应用适配层和合成器适配层哈希；只有 `--probe appgl` 的 worker 带 `-DPROBE_APPGL=1` 故障点与探针计数，Motion 的 worker 与合成器适配层带 `MOTION_CHECK`，常驻 Power 演练的 worker 与合成器适配层因 `POWER_CHECK`/常驻宏集合不同而不同。Settings `--ui-check` 回放（`v476`）需要仅在 `SETTINGS_CHECK` 下启用的 64 KiB 报告缓冲和 `UI_SECONDS + 12` 桥接寿命预算，以容纳完整 sheet 跟踪与最终 Home 拖动；失败记录 `v473`（报告截断）、`v474`（待机时序）与 `v475`（结束时最终拖动未完成）均保留。

第五轮 Review 后，上文第三轮 `v417` 计数已校正为存档真实值 `swaps=16 draws=32 uploads=3 programs=9`（`v451` 保持 `swaps=20 draws=62 uploads=3 programs=11`），以下整改均在配对真机通过验收后提交。`glGenTextures`/`glGenRenderbuffers`/`glGenFramebuffers` 映射表扩容、客户端与 worker 的 Buffer shadow 分配以及 `glBindBuffer` 同类操作的可恢复分配失败改为回滚局部状态并返回 EGL/GLES 错误（`GL_OUT_OF_MEMORY`、`EGL_BAD_ALLOC` 或 `eglMakeCurrent` 真实后端错误），不再触发 `_exit(71)`、`_exit(72)` 或 worker 退出；非法 IPC 和无法恢复的通信故障仍保持致命处理（`2580ab1`）。纹理、renderbuffer 和 framebuffer 的映射表项改为跨上下文绑定和 FBO 附件的引用计数，最后引用释放后立即回收，同时支持名称立即重用、共享组隔离和内部 Mesa 名称隐藏（`2580ab1`）。销毁最后一个上下文时以两阶段事务保存 pbuffer 的颜色、深度和模板内容：若 shadow 分配、临时激活、临时 FBO 创建、读回或上下文恢复失败，worker 会保留最后一份有效 backing、`shadow_valid`/`depth_valid`/`active_group` 以及客户端与 worker 存活状态，不丢弃唯一有效像素，也不向上层虚报销毁成功；不可恢复的上下文丢失干净报错而不再静默继续（`2580ab1`）。`eglCreateImageKHR` 现把经校验的来源上下文权标传给 worker，使 GL 纹理图像在调用者指定的来源共享组中解析而非当前线程上下文（含调用线程无当前上下文情形）；仅在 `--probe appgl` 中通过 `bin/egl-image-test` 在合成器侧适配层以精确像素回读验证，应用适配层继续不声明也不导出 EGLImage 扩展（`e752686`）。桌面验收中的 Maliit 键盘跳帧规则现强制 `KEY_SKIP_MAX_DURATION=25`、`KEY_SOURCE_SUPERSEDE_MAX=25`、`KEY_BOOK_SUPERSEDE_MAX=25` 和 `KEY_COMPOSITE_MAX_LAG=50`，禁止黑/透明帧后跳过及连续漏采，要求 `display_explained()`、`early_explained()` 与 `key_edge` 使用时间有效来源，保持 `30800..35100` ms 固定采样时刻不变，并拒绝 259 ms 灰色异常帧重放反例（`f2c5210`）。扩展后的 `appgl` 专项新增 `alloc_recovery`、`object_gc` 与 `pbuffer_destroy_fail` 阶段（`2580ab1` 上 `v498` 通过，`e752686` 上 `v500` 新增 `EGLIMGTEST` 通过），主 worker 精确确定性工作量更新为检查点 `(1,2,2,1),(2,23,2,8),(3,25,2,8),(10,29,2,8)` 及最终 `swaps=20 draws=75 uploads=6 programs=16`。2026 年 12 月 19 日，基于 `f2c5210` 构建的最终 33 组 561 帧回归矩阵全部一次通过、无重试且 A/B 状态未变：`v519` 搜索、`v520`–`v523`（连续四轮桌面回放，各 40 帧、45 次回读）、`v524` AppGL（含 `EGLIMGTEST result=ok same=1 shared=1 cross=1 no_current=1 invalid=1 slots=63 restore=1`）、`v525` 干净驾驶、`v526` 地图、`v527` 干净地图、`v528` 驾驶、`v529` 视频、`v530` Motion（确认 PR1.3 `mcompositor` 加载 `libnokiaswipeextension.so`）、`v531` Apps、`v532` Power、`v533` 账户、`v534` 邮件、`v535` 同步、`v536` 分享、`v537` 传输、`v538` Office、`v539` 订阅源、`v540` Settings、`v541` 壁纸、`v542` 电话、`v543` 通信历史、`v544` 键盘、`v545` 启动、`v546` 锁屏、`v547` 时钟、`v548` 双倍分辨率、`v549` 光栅、`v551` 触觉反馈与 `v552` Retina 光栅。33 组构建的 `bin/app-gles-hub` 与 `usr/lib/fajita-gl/libEGL.so` 完全一致；`bin/gles-worker` 在 30 个基础构建中完全一致（仅 `v524` `PROBE_APPGL`、`v530` `MOTION_CHECK`、`v532` `POWER_CHECK`/常驻宏不同）；`usr/lib/fajita-app-gl/libGLESv2.so` 在全部 32 个非 `appgl` 构建中完全一致；`usr/lib/fajita-gl/libGLESv2.so` 在全部 31 个非 Motion/Power 构建中完全一致；`bin/appgl-test` 与 `bin/egl-image-test` 仅存在于 `v524`；`fajita-fault-` 标记在全部非 `appgl` 构建及全部构建（含 `v524`）的 `usr/lib/fajita-gl/libGLESv2.so` 中均不存在。失败与中间记录（`v459`、`v473`–`v475`、`v490`–`v497`、`v499`、`v501`–`v518`、`v550`）全部保留。

## Nokia Terminal

N9 的[开发者模式](https://n9.mpw.sh/developers/html/guide/html/Developer_Library_Developing_for_Harmattan_Activating_developer_mode.html)提供 `meego-terminal`。6T 桌面默认安装 [N9 镜像站的 armel 原包](https://n9.mpw.sh/n9mirror/tools/meego-terminal_0.2.2+0m6_armel.deb)中的 Terminal 0.2.2+0m6。[构建器](terminal_app.py)用 [SHA-256 清单](inputs.json)校验归档和五个文件，保留原版二进制、桌面入口、工具栏和更新记录。Blanco 图标和 Andale Mono 字体来自锁定的 PR1.3 文件系统。等宽字体沿用原版 `/etc/fonts/local.conf` 的 NB#285701 规则。

Home 按原版桌面入口直接启动程序。会话总线允许它注册 `com.nokia.meego-terminal`。桌面启动时挂载 devpts，终端通过伪终端运行 PR1.3 BusyBox 的 `/bin/sh`，身份为普通用户（UID 和 GID 均为 1000）。常用命令采用原系统的 BusyBox 链接。输入经过原版 Maliit 键盘。预装终端不启用开发者模式、SSH 或提权服务。普通 RAM 会话结束时临时文件也随之消失。

离线专项 `--replay-739 terminal` 从 Home 打开终端，经软键盘输入 `id`。回放检查命令输出和任务卡片，核对恢复后的窗口、进程和伪终端，确认关闭后两个进程都已退出，然后重新打开新会话。检查只在专项镜像生效，不提供远程命令通道。

2026 年 12 月 24 日，配对 6T 的 7.3.9 RAM 回放通过了 Terminal（15 帧）、搜索（21 帧）、双倍分辨率（12 帧）和常驻版电源菜单演练（28 帧）的界面检查。四轮均返回 fastboot，A/B 状态保持不变。环境照度持续为 0 lux，Qt 光照客户端缺少带时间戳的样本，整机校验保留该失败。单独复核了其余检查项，尚未手动触控验收。

## Angry Birds Free with Magic

原版图标始终在第八行。滚动到底后，完整层的图标中心位于 y=628，裁掉三款可选游戏后位于 y=776。回放只在恰好一个位置匹配原版 80×80 图标时点击。验收脚本根据镜像层清单核对采集帧中的图标、滚动距离和实际点击位置。

RAM 和常驻版 OverlayFS 桌面均从用户自备的锁定版 PR1.3 文件系统加载游戏和 Qt Connectivity。完整层和裁掉三款可选游戏的层都保留 Free with Magic。`/var/opt/rovio/angrybirdsfreemagic` 中的存档默认位于易失上层，启用[数据持久化](resident.zh-CN.md#数据持久化)后由配对的数据卷提供存档目录。旧版增量镜像的[选取脚本](angrybirds.py)核对 288 个原始文件并锁定原版依赖 `libQtConnectivity.so.1`。游戏文件不进 Git。

Home 读取原版 `X-Maemo-Service`，会话总线按 `-graphicssystem meego` 参数启动原程序。原版服务文件名为 `com.rovio.angrybirdsfreemagic.service`，声明的总线名为 `com.nokia.angrybirdsfreemagic`。桌面会话总线允许注册该名称。总线激活的进程不继承 Home 的预加载环境，程序的 `DT_RPATH=/usr/lib` 使它先找到了 PowerVR 库，无法连接应用图形驱动。两个版本均将该目录下不带版本号的 EGL 和 GLESv2 两个链接指向[已有的应用适配器](#应用级-gles)，复用 Rust EGL、GLES 代码和 Adreno 渲染进程。图形系统、合成和滑动手势仍由原版 MeeGo 图形插件、mcompositor 和 Nokia Swipe 负责。

中文 OverlayFS 桌面的[启动代码](session.h)在系统总线和 GConf 就绪后、请求用户会话前，将 `/meegotouch/i18n/language` 写为 `zh` 并回读。原版 `xsession/dbus` 任务通过登录 shell 启动，`/etc/profile.d/language.sh` 会清除 `LC_ALL` 并根据该键设置 `LANG=zh_CN`。过去在会话总线启动后才设置该键，游戏及其他由总线直接激活的客户端沿用了初始英文环境，影响了开始按钮、教学画面和计分文字。中文回放保留这三处的原有像素检查。

离线第一关沿用 PR1.3 OHM 资源管理器和 PulseAudio 扬声器通路。游戏加载 Qt Resource 和 libpulse。6T 扬声器配置没有运行 N9 的 syspart 和 PulseAudio xpolicy 游戏分类规则。离线运行也需要链接 Qt Connectivity。定向回放离线运行，NFC 配对、商店访问和原版关卡锁定状态保持不变。

使用 `--replay-739 angrybirds` 在已配置的离线 OverlayFS 桌面上回放 14 帧。[验收脚本](game_probe.py)将前台窗口、总线名、Qt 模块、FD630 渲染进程和未静音的 16 kHz 单声道播放流关联到同一个游戏 PID。依次核对主屏滚动、动态菜单、选关页、教学、完整目标、弹弓装载、飞行、碰撞、得分增加和滑回主屏。固定控件精确核对像素。不同回放间镜头位置、眨眼和碎片会变化，因此分别在对应区域核对小鸟、轨迹和两根支柱。[播放观察程序](tests/game_audio.c)仅读取流元数据。回放通过不能证明屏幕肉眼可见、手动触控正常或人耳听到了声音。

2026 年 12 月 23 日，已配对 6T 的 Linux 7.3.9 RAM 定向回放通过，取得 14 帧图像和 18 次回读。第一发得分从 0 变为 7870。发射前最后一次应用图形采样记录到 4,300 次交换、29,983 次绘制、37 次上传，GL 错误为零。110 秒后手机返回 fastboot，A/B 状态不变。早期启动失败和坐标校准记录单独保留。共用桌面上的第二次回放同样通过，取得 14 帧图像、18 次回读、4,100 次交换、28,210 次绘制和 37 次上传。两次均为游戏定向验收。

## 地图

原版 [maps.desktop](launcher.py) 入口显示在 Home 中，位于视频与账户之间；其 `Exec` 行为 `/usr/bin/invoker --type=e /usr/bin/maps -u %U`，因此启动器除 M booster 外也纳入原版 E booster `libebooster.so`，并将 `/usr/bin/maps` 加入允许清单。固件 `com.nokia.maps.service` 同样通过 invoker 启动并带原版地图启动画面。会话策略通过应用列表开放 `com.nokia.maps`，并开放原版变体服务器使用的 `com.ovi.maps`；5 MB 的 `variantserv.exe` 及其激活服务未打包。[输入锁](inputs.json)锁定 `/usr/bin/maps`、离线资源 `/usr/lib/nokia-maps/resource.db`、`initial.cdt`、`mwconfig` 和 `NokiaMapsThai.ttf`；构建选取 `/usr/share/maps`、`/usr/share/geoengine`、`/usr/share/geoengine-mapwidget`、`/usr/share/ovi/connector`，以及 `MapsPlugin`、`com.nokia.meego`、`com.nokia.extras`、`com.nokia.odml`、`odml`、`noasso`、`ovi.connector`、`QtComponents`、`QtMobility/location`、`syncshareplugin` QML 模块、Maps 的 GConf schema 和默认值、`mapsAppName` 语言包和地图图标。

[隔离回放](maps.py)把原版 GConf 布尔键 `/apps/maps/SsoAuthRequired` 写为 `false`（原版 schema 将其描述为 Maps 和 Drive 的 Embarco/诺基亚账户对话框标志），使离线会话跳过诺基亚账户登录页。原版应用随后显示中文首次启动「条款与隐私保护」对话框；专项触点「接受」，原版 QML 保存 `isEmbarcoCustomDisclaimerAccepted`，随后显示带搜索栏、Nokia 标志和五个底部标签的原版三维地球页面。回放绑定 `maps/Maps` 窗口、`/usr/bin/maps`、`libQtDeclarative.so.4`、进程号和 E booster 的 `BOOST app=22` 派发，然后返回 Home。截取画面以完整地球边界 `(95, 305, 385, 595)` 屏蔽地球区域，逐像素锁定其外全部画面，并用二值掩码锁定完整地球轮廓。原版地球照明随主机 UTC 昼夜变化：固定为 01:51 UTC 的捕获逐值复现了此前的暗色地球，而 07:45 UTC 捕获更亮，且变化只在地球球体内。第一轮曾改为要求非退化的纹理颜色多样性、通道均值和亮度方差，不再使用固定亮度均值；第二轮 Review 随后改为下文所述的严格动态模型。已验证首次提示和地球渲染；未尝试地图瓦片下载、搜索、路线规划、定位或诺基亚账户登录。

地图填入第四行第一列；账户、设置、计算器、文档、订阅源、备忘和用户指南各后移一位，当时 Home 有 20 个应用，用户指南结束第五行，日历仍在第二行。Home 主体参考值按配对捕获更新，带遮罩的状态菜单参考值由 40 帧桌面回放重新采样；40 张画面、更新后的 Home 与遮罩画面以及此前应用页面均匹配。三次桌面回放各自碰到此前记录过的间歇时序检查（首次 Maliit 键盘采样两次、通讯录关闭序列一次）；这些检查和其时序均未修改。该轮未更新常驻「电源管理」图标的参考值。

2026 年 12 月 18 日，两轮干净的配对 RAM 回放通过了地图专项和 `verify.py --capture --require-hardware --probe maps`。每轮收到 6 张截图，均在 96 秒后到达 fastboot，仍使用 A 槽且 A/B 状态未变。原版 invoker 和 E booster 启动了 `/usr/bin/maps`，进程拥有 `maps/Maps` 窗口并加载 `libQtDeclarative.so.4`，截取画面匹配固定的地图参考值。脚本启动、触控和显示缓冲区回读不能确认实际屏幕可见性或手指触控。

第一轮 Review 中 `v198` 在 07:45 UTC 未通过旧页面基准：原版地球按当前 UTC 绘制昼夜照明，亮度与 01:51 UTC 的参考不同。固定回 01:51 UTC 的诊断构建 `v225` 逐值复现了旧均值，而分别撤销 P2-7、P2-6 和 EGL 窗口改动的诊断构建仍保持较亮的白天画面。第一轮验收屏蔽完整地球边界，逐像素固定其外全部画面与完整轮廓，并要求两种照明状态都具备非退化地球纹理；第二轮 Review 进一步收紧了球体内部检查（见下文）。2026 年 12 月 18 日 `v226 --probe maps` 通过完整 6 帧回放，`v211 --probe maps_clean` 以刷新后的完整轮廓锁定参考通过干净账户页与锁定生命周期。

第二轮 Review 后，粗粒度的球体内部检查改为严格动态模型。验收仍逐像素固定球体外全部画面、完整轮廓与 50% 锁定遮罩；球体内部比对 2×2 网格的空间色度图（拒绝反色、通道交换、纹理错位或错误纹理），并按捕获 UTC 用原版固定管线的饱和照明模型 `min(1, AMBIENT + max(0, N·S))` 缩放固定亮度网格，环境光、赤纬、倾斜和相位参数由已验证捕获拟合。主机负向测试覆盖反色、通道交换、错位、错误纹理、锁定/未锁定亮度替换以及错误 UTC；锁定帧使用各自的页面固定值与 50% 遮罩照明范围。

2026 年 12 月 18 日 `v361 --probe maps` 与 `v366 --probe maps_clean` 通过完整硬件和镜像核验：页面精确固定、严格色度/亮度网格、完整轮廓、50% 锁定遮罩、干净账户提示及取消/恢复/重开生命周期均通过。

最终源码再次通过 `v384 --probe maps` 相同检查。

第三轮 Review 后，原版 Maps 地球模型保留原有整帧中位数/第 10、90 百分位、空间色度、完整轮廓和固定页面检查，并新增局部一致性约束。每个网格单元的归一化亮度残差必须位于 0.76–1.60（锁定页面单元按 0.5 遮罩系数、普通页面单元按 1.0 比较）；像素数不少于 32 且至少有三个邻域的单元，其残差与邻域中位数偏差不得超过 0.22；任何 8 邻接异常区域都会连同计算面积被判失败。这些界限取自全部历史真机帧（`v113`–`v384` 归一化残差最小值 0.796、最大值 1.535，最大邻域偏差 0.132）。主机测试复现了 Review 对 `v384` 普通页面亮度减半和 `v366` 锁定页面恢复未锁定亮度的 32×32、48×48、64×64 区域并全部拒绝，同时全部历史真实帧继续通过。2026 年 12 月 19 日 `v422 --probe maps` 与 `v423 --probe maps_clean` 使用更严格的局部模型通过完整硬件与镜像验收，固定页面未改动。


第四轮 Review 后，Maps 不再跳过饱和像素：`SATURATION_LEVEL=250` 与 `SATURATION_MODEL_MIN=200` 让每个饱和像素都受原版光照模型约束（预期最大值低于 200 即判失败），任何非法饱和连续区域都会连同局部覆盖率与缺失亮度证据被判失败，同时保留 UTC 光照、纹理色度、完整轮廓、锁定遮罩与固定页面检查。主机样本覆盖不同位置、大小、亮度、饱和程度与 UTC。2026 年 12 月 19 日 `v457 --probe maps` 与 `v458 --probe maps_clean` 通过完整硬件与镜像核验。

另行验证的干净普通桌面探针（`--probe maps_clean`）保持原厂 GConf（`SsoAuthRequired=true`）、不传额外启动参数，并通过原版 Home 图标与 desktop 入口启动。首次启动在 `maps/Maps` 上方显示原版 `oviplugin/Oviplugin` 中文诺基亚账户窗口（`BOOST app=30`），未输入或伪造任何凭据。点击原版返回箭头 (40, 820) 关闭账户窗口后，未修改的 Maps QML 仍在三维地球页面上保留 `appState.ssoEnabled` 的 50% 锁定遮罩（用原版地球遮罩页面、完整轮廓与非退化纹理检查核对）。最小化回 Home 后再点 Home 图标会复用同一单实例 Maps 窗口/PID 和锁定状态；重复操作仍复用同一窗口。由此确认了诺基亚账户提示、取消流程、后台恢复和重复单实例启动，未伪造登录状态，也未修改 QML。隐私条款页面和可用的地球主页面仍只在隔离专项的 `SsoAuthRequired=false` 预置下验证（或需历史上在线诺基亚账户登录成功，离线不可用），该限制与隔离诊断分别说明。2026 年 12 月 18 日 `v155 --probe maps_clean` 通过账户页、锁定地球页、进程/窗口属主和完整生命周期检查。

## 驾驶

原版 [nokia-drive-qml.desktop](launcher.py) 入口显示在 Home 中，位于地图和账户之间，直接执行 `/usr/bin/drive-qml`；被注释的 invoker 行未启用。会话策略开放原版 `MApplicationService` 注册的 `com.nokia.Drive` 名称，启动允许清单和 booster 不变。[输入锁](inputs.json)锁定 `/usr/bin/drive-qml`；构建选取完整的 549 个文件 `/usr/lib/drive-qml` QML、模型、组件和资源树、`drive` 语言包和驾驶图标。`MapsPlugin 1.0`、`noasso 1.0`、`syncshareplugin.imports 1.0`、`QtQuick 1.1` 和 `com.nokia.meego 1.1` 导入由 Maps 模块解析；原厂根文件系统没有 `/usr/share/themes/.../Drive/style/Drive.css`，因此保留原版样式表缺失警告。

原版应用从 `/home/user/.config/Nokia/Drive.ini`（`QSettings::IniFormat`）读取 `GeneralSettings/ssoDone`。隔离回放以用户属主创建该文件并写入 `ssoDone=true`（完成诺基亚账户登录后的持久状态），使离线会话进入原版首次启动「条款与隐私保护」对话框而不是诺基亚账户对话框。触点「继续」后，原版 QML 保存 `serviceAgreedOn`，显示离线空白地图区域、缩放按钮、指南针和仪表板，并报告「正在搜索 GPS」。回放通过点击 Home 图标打开驾驶，并绑定 `nokia-drive-qml/Drive-qml` 窗口、`/usr/bin/drive-qml`、`libQtDeclarative.so.4`、进程号、两行 `WM drive` 和 `com.nokia.Drive` D-Bus 所有者，随后返回 Home。未测试诺基亚账户登录、GPS 定位、地图数据、搜索、路线计算或引导。

未修改的 `/usr/bin/drive-qml` 带有优先于 `LD_LIBRARY_PATH` 的 `DT_RPATH=/usr/lib`，会加载原版 PowerVR EGL 库。应用级 GLES 适配层现通过 `FAJITA_APP_GL_PRELOAD` 在既有 paint/raster 构造函数清除 `LD_PRELOAD` 后保留在 Home 的子进程环境中（见[应用级 GLES](services.zh-CN.md#应用级-gles)）；驾驶的 QtOpenGL/QGLWidget 路径随后经应用 worker broker 创建 854 × 480 EGL 表面。

第二轮 Review 后，干净首启专项核验首次账户、最小化恢复、取消退出与重开生命周期：分别记录 account、resume、reopen 的 Drive/Ovi 窗口归属，要求 resume 复用同一 Drive 进程与窗口，reopen 使用新的 Drive PID 且仍为原版 `/usr/bin/drive-qml` 与 `libQtDeclarative.so.4`，每个阶段的 `com.nokia.Drive` D-Bus 所有者匹配该阶段进程，并核验原版 `oviplugin/Oviplugin` 窗口及其由 `/usr/lib/AccountSetup/bin/oviplugin` 映射加载 `libQtDeclarative.so.4` 的 applauncherd 进程；两次取消后 Drive 和 Ovi 账户进程都必须退出（`gone=1`、`ovi_gone=1`、无 Ovi 窗口）。仅在伴随新进程与 D-Bus 归属核验时允许 X11 窗口 ID 被系统合法复用。

2026 年 12 月 18 日 `v367 --probe drive` 与 `v369 --probe drive_clean` 通过硬件与镜像核验，包括重开后的进程、窗口、Ovi 账户与 D-Bus 身份及两次取消退出检查。

驾驶位于第四行地图之后。完整 OverlayFS 桌面的第四行还有乐随享和应用商店。第五行依次为账户、Facebook、Twitter 和设置。计算器和便签移到第六行，用户指南移到第七行。[共用网格](launcher_grid.py)只提供回放坐标，保留 Home 的原版入口。Apps 和 Interaction 点击第六行可见的图标区域。Desktop 滚动到用户指南，Motion 滚动到完整显示计算器图标和文字的位置。

旧版按文件选取的桌面在第六行依次显示用户指南、Angry Birds 和 Terminal，常驻版在第四列增加「电源管理」。这些镜像沿用各自的 Home 和下拉菜单像素基准。两种布局的日历都在第二行，临时滚动条仍位于第 471–474 列。

2026 年 12 月 18 日，两轮干净的配对 RAM 回放通过了驾驶专项和 `verify.py --capture --require-hardware --probe drive`。每轮收到 7 张截图，分别在 103 和 105 秒后到达 fastboot，仍使用 A 槽且 A/B 状态未变。原版 Home 启动、首次条款对话框、「继续」触点、导航页面和 `com.nokia.Drive` 所有者均匹配；脚本触控和显示回读不能确认实际屏幕可见性或手指触控。

另行验证的干净普通桌面探针（`--probe drive_clean`，不创建 `Drive.ini`）通过原版 Home 图标启动，首次同样在 `nokia-drive-qml/Drive-qml` 上方显示原版中文诺基亚账户窗口（`oviplugin/Oviplugin`，`BOOST app=30`）。最小化回 Home 后再打开保持同一 Drive PID 和账户页面；点击返回箭头 (40, 820) 关闭账户窗口并使 Drive 退出到 Home；再次从 Home 打开得到新的 Drive PID 和新的账户窗口，第二次取消再返回 Home。干净桌面路径未伪造 `ssoDone` 或登录状态。条款/隐私对话框和导航页面仍只在隔离专项的 `ssoDone=true` 预置或历史上在线账户登录成功后可用，离线不可用。2026 年 12 月 18 日 `v156 --probe drive_clean` 通过账户页画面、首次/新进程、D-Bus 所有者与返回 Home 检查。Review 整改后，最终源码以 `v212 --probe drive_clean` 通过相同检查。

第三轮 Review 后，干净驾驶把每项身份严格绑定到生命周期阶段：按顺序恰好存在一个 account、resume、reopen 阶段记录；每个阶段段内恰好有一条匹配的 `OWNER Drive`、`PROCESS Drive`、`OWNER DriveOvi`、`PROCESS DriveOvi`、`PROCESS DriveOviPlugin`、`OWNER DriveOviPlugin` 和 D-Bus 服务所有者，且每类身份记录和 D-Bus 回答全文恰有三条。resume 必须复用 account 的 Drive PID、窗口、Ovi PID 与 Ovi 窗口；reopen 必须使用新的 Drive PID、新 Ovi PID 和新 Ovi 窗口；两次取消均要求 `gone=1`、`ovi_gone=1` 且无残留 Ovi 窗口。三对有序 `BOOST`（`invoker` 与 `app=30 pid`）必须分别位于 account 前、account 与 resume 之间、resume 与 reopen 之间：account booster 拥有 account Ovi 窗口，reopen booster 拥有新 Ovi 窗口；resume 只允许恰好一个临时单实例 booster，它是不同 applauncherd 进程、不同 invoker，只向既有 Ovi 实例转交激活，绝不拥有 resume 窗口或替代任何阶段进程。新构建额外输出 `DRIVE dispatch_markers=1`，并要求 resume 阶段恰好有一条匹配该临时 booster 的 `DRIVE temp_dispatch pid=<booster> gone=1`；不带该标记的历史报告（包括未修改的 `v369`）继续按相同阶段与 `BOOST` 规则验证。主机负向测试覆盖缺失、重复、替换、乱序或跨阶段身份、错误 D-Bus 所有者、错误或复用 invoker/booster、额外 app 编号、位置错误的临时派发以及未退出的临时 booster。2026 年 12 月 19 日 `v419 --probe drive_clean` 通过完整验收，包含跟踪标记、resume `BOOST invoker=398 pid=389`、`DRIVE temp_dispatch pid=389 gone=1`、reopen `BOOST invoker=417 pid=399` 和两次取消退出。同一最终源码上 `v424 --probe drive` 也通过完整硬件与镜像验收，包含 7 帧驾驶流程、条款对话框、导航页面与 D-Bus 所有者。


第四轮 Review 后，干净驾驶把跟踪标记能力绑定到经核验的构建：验收从经核验的原始 init 字节中两条标记字符串确定能力，不含标记的历史构建只能通过固定旧 init 白名单接受，`check_clean_flow(text, tracked)` 要求有序的 `DRIVE dispatch_markers=1` 以及恰好一条匹配的 resume `DRIVE temp_dispatch pid=<booster> gone=1`。入口级 probes 检查现从验收传入能力。主机测试接受未改动的 `v369` 旧报告，并拒绝同时删除两条标记的 `v419` 以及此前所有生命周期故障。2026 年 12 月 19 日 `v456 --probe drive_clean` 与 `v460 --probe drive` 通过完整硬件与镜像核验；`v459` 保留为失败记录。

## 订阅源

[原版启动入口](launcher.py)指定了 `com.nokia.FeedReader`。Home 通过会话 D-Bus 激活应用。固件服务文件经 M booster 启动 `/usr/bin/feedreader -service`，使用原版两张启动图。桌面文件中占位的 `Exec` 保持原样。接入订阅源时，Home 把它排在计算器和备忘录之间。原有 14 个应用的图标和文字均与原先像素一致，包括位置移动的两个应用。拉下状态菜单后，遮罩深浅随位置变化。新参考值覆盖下半屏，包括三个发生变化的位置。

原版 `group-nw-apps.conf` 在 `MSTARTUP_DONE` 之后启动 `xsession/feedengine`。[离线会话](xsession.h)在启动 Home 后以 UID 1000、nice 5 启动该任务，保持无线设备和其余联网任务关闭。[总线检查](message_bus.py)核对 `com.nokia.FeedEngine` 的属主进程及其加载的 `libFeedsCore`。[输入锁](inputs.json)包含默认 OPML、配置、RSS/Atom 插件、命名空间插件、XQuery 文件和事件更新程序。事件插件通过原版更新程序的依赖加载 QtSparql。订阅源样式表在原先核对的 70 张配色图片基础上增加了 16 张原版 color17 图片。

首次启动会导入 Nokia Conversations 和 Reuters Top News。[订阅源回放](probe_steps.h)先核对 Tracker 中两条订阅的标题和链接，再用 PR1.3 的 `feed-utility` 加入一篇离线文章。原版工具把本地时间加上 UTC 后缀，[专项程序](feeds-check.cpp)仅为这个子进程设置 UTC。阅读后核对同一篇文章的 ID、所属频道、标题、正文、链接及 `nmo:isRead` 的变化。随后请求 FeedEngine 订阅临时本地文件，用新生成的 Tracker URI 取消订阅，并核对两条原厂订阅都还在。普通镜像不含该工具或专项程序。全程不访问在线订阅源，未验证远程文章的下载、解析、后台更新和通知。

2026 年 12 月 17 日，配对 6T 的 12 帧订阅源回放通过了应用和数据检查。首次回放在返回和查询已读状态时失败。回放脚本已修正返回按钮坐标，为返回步骤单独命名，并在离开文章后查询。最后一轮在同一阅读器窗口打开正文，返回后未读提示消失。Tracker 中同一篇文章的已读属性从未设置变为真，频道数从 2 变成 3 再回到 2。PR1.3 的 `mcompositor` 加载了 Nokia Swipe，两次侧滑均返回 Home。输入由脚本产生，画面来自显示缓冲区，未人工确认屏幕显示和手指触控。

整机验收尚未通过。设备持续报告 0 lux，Qt 环境光通道没有有效时间戳。40 帧标准桌面回放还在关闭通讯录时先观察到 `mapped=1`，随后才收到同一窗口的取消映射和重新映射事件。两项检查均保留原标准。各轮均从 RAM 启动并正常返回 fastboot，A/B 状态未变。

## 通信历史

PR1.3 的 `commhistoryd` 通过 Telepathy 观察者接收事件，使用 `libcommhistory.so.0` 中的模型。电话使用 `CallModel`，信息用 `GroupModel` 显示列表、用 `ConversationModel` 显示会话详情。所有桌面均对照原版文件系统核验[通信历史库](xsession.py)和两个 [Qt SPARQL 插件](desktop.py)。原版客户端、观察者和 D-Bus 策略保持不变。

[通信历史专项](retail-ui.zh-CN.md#专项短诊断)使用原版 Qt Contacts 和 CommHistory。锁定的 SDK 子集缺少 CommHistory 头文件，[ARM32 声明](commhistory.h)仅覆盖[测试客户端](history-check.cpp)调用的导出接口。仅本专项打包该进程。它以 UID 1000 运行，不加附属组，写入前要求临时主目录、空历史库且合成号码没有对应的联系人。本地电话账户路径只作为历史字段使用。全程不创建账户或 Telepathy 通道，不发起通话或发送信息。

原版 CommHistory 的联系人监听器需要 Qt Contacts Tracker 引擎。6T 缺少 Aegis 接口，即使只查姓名，引擎也要求读写两个标签。在隔离的 ARM32 测试中，缺少适配时 `saveContact` 返回成功，ID 却是 0，回读为空。电话和信息现在与通讯录共用[会话属主检查](desktop.zh-CN.md)。独立适配库仅在本专项中额外识别测试客户端。每次保存都必须取得非零 ID，并经独立 Tracker 查询核对该 ID、姓名和号码的关联。

1. 成功回读空的「最近通话」页后，测试客户端写入一条合成的已接来电。原版电话须在同一窗口先显示号码，再随联系人新建和改名依次显示 Mira、Nova。按 ID 删除来电后恢复原来的空列表。
2. 信息打开后，测试客户端先订阅一个空的 `GroupModel`，再创建会话并加入一条已读的接收短信。列表须显示 Nova。同一张联系人卡片再次改名后，列表显示 Iris。移除该卡片后，原有摘要须恢复显示号码。
3. 第二条接收短信以未读状态加入。测试客户端核对未读数为 1，且 Tracker 中该 ID 的已读标志为假。只有原版信息打开会话。会话总线上 `com.nokia.messaging-ui` 的属主 PID 须与前台窗口相符。独立连接必须从该属主的唯一总线名称收到同一会话的 `groupsUpdatedFull`。原先订阅的模型不重新查询，未读数须变为 0，总数仍为 2，最后一条记录 ID 不变。独立查询须读回原来两个 ID，均已读。
4. 返回列表后未读标记须消失。再次打开时仍有两条记录，追加第三条后详情页自行更新。只删除测试会话，详情页原地清空，返回后显示「无信息」列表。[验收程序](probes.py)核对状态栏下方的完整应用画面、窗口 ID、所属进程、booster 派发，以及两个客户端和测试进程加载的联系人引擎与 Tracker 直连插件。

独立连接还核对 `/CommHistoryModel` 上 `com.nokia.commhistory` 接口的 `eventsAdded`、`eventDeleted`、`groupsAdded` 和 `groupsDeleted` 信号，检查写入器的唯一总线名称和记录 ID。另起 `tracker-sparql` 进程只读核对类型、方向、已读和接听状态、文本、会话图及清理结果。测试客户端不能代替信息标记已读。真实 Telepathy 通道向守护进程交付事件仍未验证。

### 2026 年 12 月 16 日通信历史核验

在隔离的 ARM32 QEMU 中，写入器配合原版 Tracker 完成了完整流程。预放一条测试通话记录时，写入器在写入前停止，原有记录保留。把监听器改到未使用的信号路径时，尽管 Tracker 已有通话记录，专项仍判为失败。最初的会话模型还会请求一次不必要的通讯录查询。关闭写入器自身的联系人更新后，该请求消失，未新增权限。

配对 6T 的首轮 13 帧专项显示了列表变化。第二轮 15 帧核对了历史气泡、新增气泡和详情页内删除。这两轮为新增画面提供了参考。最终 16 帧专项还核对了返回后的空列表与首轮一致。三轮均回到 fastboot，A/B 状态未变。最终回放耗时 67,003 毫秒，显示更新 682 次，滑动四次，未报告内核错误。同一 PR1.3 mcompositor 进程加载了 Nokia Swipe。手机在 108 秒后返回。测试使用合成触摸，未启用触觉或无线功能。面板实际可见性和手指操作需要另行确认。

另一次 40 帧完整桌面回放不含历史写入器。40 张画面、30 张照片的索引、剪贴板、生日和 24 个总线名称均通过分项核对。完整验收在 30,828 毫秒的第一次 Maliit 源窗口采样处失败，后七次均匹配。从联系人「添加」操作算起，本轮和此前首采样失配的那一轮，首次出现同一网格签名的显示页分别耗时 1,490 和 1,483 毫秒。此前首采样匹配的两轮分别耗时 1,414 和 1,422 毫秒。网格相符不能证明整帧像素一致，也不足以解释时间差。键盘采样时序和基准值均未调整。

独立构建的同版桌面通过了完整验收，八次源窗口采样、40 张画面和十次滑动均匹配，未报告内核错误。首次采样在 30,808 毫秒时匹配，对应显示页出现在「添加」操作后 1,473 毫秒。两次完整回放均在 190 秒后返回 fastboot，A/B 状态未变。键盘采样偶发差异仍待排查。交互版和常驻候选版均不含历史写入器，均通过离线核验，未安装。

### 2026 年 12 月 17 日的改名和已读检查

隔离的 ARM32 QEMU 使用专项镜像中的程序和临时主目录。预置同号联系人时，测试在写入来电前退出，原卡片保留。缺少属主适配时，新建联系人未通过验收。没有信息客户端时，库中仍有一条已读、一条未读的记录，测试按预期失败。

配对 6T 的首次 22 帧回放中，电话窗口相隔 6256 毫秒的两次采样均显示号码，8 毫秒后才有下一次显示页更新。后续画面已经显示 Nova，但缺少 Mira，不能证明电话窗口中的两次变化。将专项首次命名的等待从 6.3 秒延至 9.5 秒，改名后等待 8.5 秒，原版服务、动画和既有图像基准保持不变。

调整后的两份独立构建均通过专项硬件和画面校验，各回读 22 帧。回放耗时分别为 106671、106681 毫秒，记录 928、924 次更新。电话从 Mira 变为 Nova 的 592 个差异像素都在姓名区域。信息从 Nova 改为 Iris 时，姓名和头像首字母均更新。未读和已读的列表相差 1007 个像素，打开和重开的两次会话画面在状态栏以下完全相同。两次均核对了已读通知、模型计数、Tracker 记录及清理结果。原版 mcompositor 加载了 Nokia Swipe。两次均在 159 秒后返回 fastboot，A/B 状态未变。RAM 测试使用合成输入，无线、蜂窝和触觉均关闭。实际屏幕可见性和手指触控仍需单独确认。

独立桌面回放不包含测试客户端。首次回放的 40 张画面单独比对通过，但完整验收失败。30852 毫秒时的首次 Maliit 采样不符，后七次相符。Home 回到前台时通讯录窗口仍映射，随后同一窗口才取消映射并重新映射。保留原采样时序和关闭检查。

使用相同程序和硬件包的另一份独立桌面构建通过完整验收。首次键盘采样在 30801 毫秒时吻合。8 次采样、40 张画面、通讯录关闭与复用、剪贴板传递、生日创建与删除均通过。两次桌面回放返回时 A/B 状态均未变化。间歇性时序差异仍待定位。交互和常驻候选镜像均对照相同的 6630 个原版输入通过离线验收，均未安装。

Review 后把键盘竞态定位为：Maliit 最终绘制的边缘像素在 30.78–30.86 秒间到达，而首采样固定为 30.8 秒；此前 200 毫秒静默门控会被动画帧之间的停顿误导。回放现在等待键盘自身三个边缘像素连续两次达到已绘制稳定值，保留 30.8 秒下界、全部八次相对偏移和精确检查；若边缘始终不出现则超时失败。通讯录关闭仍以原版 Unmap 事件为准，并保留已记录的瞬时 mapped=1 竞态处理。连续三个完整标准桌面构建 `v145`、`v146`、`v147` 通过了 40 张画面、全部八次键盘采样、通讯录关闭/重开、30 张照片索引、环境光、总线/属主和硬件返回检查，A/B 未变。此前 RSS、Office 的环境光时间戳失败发生在持续 0 lux 时：原版 ALS 通道初始缓存为 0 且只转发变化；正常环境光下的运行均收到两个时间戳。验收仍要求两个时间戳，未放宽；持续黑暗仍是原版服务的环境相关限制。

第二轮 Review 后，键盘采样不再等待目标像素匹配后才开始：`inspect_keyboard` 以首次键盘窗口生命周期事件（`WM key_map`）为锚点，在映射后 1400 毫秒加原有用例偏移 {0, 500, 700, 900, 1100, 1300, 1600, 4300} 毫秒采样。回放要求 29.5–30.5 秒唯一映射事件、各间隔误差在 ±200 毫秒内、键盘/通讯录/显示边缘精确值，以及第 7、8 次采样的通讯录与键盘边缘稳定检查。

2026 年 12 月 18 日 `v365` 完整桌面验收通过，唯一键盘映射事件、全部 8 次定时采样和 40 张画面均匹配。

最终清理前 `v365` 也通过完整桌面验收。最终源码随后连续三个完整桌面构建 `v386`、`v387`、`v388` 全部通过：40 张画面、唯一键盘映射事件与 8 次采样、通讯录关闭/重开、30 张照片索引、环境光、总线/属主和硬件返回检查均通过，A/B 未变。

第三轮 Review 后，桌面键盘采样恢复原始固定时刻 30800、31300、31500、31700、31900、32100、32400、35100 毫秒，不再等待画面稳定，并在 35.5 秒前记录每一次变化：`WM key_map`、`key_frame`、`key_paint`（首个非全黑且非全透明帧）、`key_settled`、通讯录 `book_frame`/`book_settled` 以及合成画面 `display_frame`。原版 `libmeego-keyboard.so` 的 `prepareHideShowAnimation` 使用 350 毫秒滑入（`0x15e`），因此 30.8 秒采样可能正好落在真实录得的动画中间帧。验收把未稳定的首样本绑定到 `key_settled` 前已记录的已绘制帧，把每个固定样本绑定到该时刻最新记录的源/合成帧，要求第 2–8 次键盘稳定、第 7–8 次通讯录与合成边缘稳定，并验证记录的合成过渡：映射时为已稳定通讯录背景、有限范围的滑入颜色、记录到的早期（`030303,1c1c1c,f0f0f0` 与 `f3f3f3` 均允许）、中期与最终状态，以及从中期到最终状态的单调淡变。固定样本落在已记录的中后段淡变帧时允许通过（`v418` 31.9 秒）。采样在 35.5 秒后停止，避免已销毁 Maliit 窗口产生 X 错误；上一版无界读取导致的截断报告 `v416` 保留为失败记录。负向测试仍拒绝映射延迟或缺失、帧缺失/重复/乱序、错误键盘或颜色、错误显示或通讯录值、缺失绘制/稳定事件、样本不匹配或回退、缺少动画证据、过早或过晚完成。2026 年 12 月 19 日 `v418`、`v420`、`v421` 连续通过完整桌面验收，各 40 张画面、45 次回读，翻页数分别为 1,937、1,965、1,937，均在 198 秒返回且 A/B 槽位未变。


第四轮 Review 后，键盘验收拒绝全黑、全透明、异常色彩、非灰度、透明度回退、错误动画阶段、过快以及伪造的 Maliit 中间帧，也拒绝源帧与合成结果不一致，同时保持原始固定采样时刻 30800、31300、31500、31700、31900、32100、32400 与 35100 毫秒。最终回归暴露了三个原版真实时序情况：显示采样跳过 16 ms 源帧（`v452`）、早期键盘帧下 Contacts 边缘仍处于中间背景合成值（`v453`、`v455`），以及源变化后显示边缘数毫秒后才追上（`v452`）。验收现在只允许在两个已匹配邻帧之间、源帧间隔至少 12 ms、且区间内显示帧可由既有源/背景合成解释时跳过短暂源帧；允许具有原始早期键盘边缘且 Contacts 背景处于记录范围或可解释合成的早期帧；仅当 50 ms 内下一显示帧显示采样本身源帧与背景合成时允许固定采样处的显示滞后。2026 年 12 月 19 日 `v452`–`v455` 作为连续四轮桌面回放通过，各 40 张画面与 45 次回读；P2-2 的独立验收仍为 `v435`。

第五轮之后的独立 Review 在 `f2c5210` 的键盘验收中发现了一个仍能通过完整桌面
回放的 203 ms 伪造合成画面：只把历史 `v452` 轨迹的 `display_frame=12` 和
`key_edge=1` 改成 `303030,151515,808080`，该值仍位于早中期颜色区间内，却没有
任何 Maliit 源帧和 Contacts 背景能合成它，而 30800 ms 采样后 5 ms 的显示追赶
仍接受它。验收器现在要求初始稳定帧之后的每一帧已记录合成画面都来自时间有效的
Maliit 源状态与 Contacts 背景状态：只有精确合成结果，或相邻动画步（相邻记录
采样间隔不超过 50 ms）之间的过渡合成能够产生该帧时才通过；三个通道共用一个
alpha，原有的 8 级 alpha 舍入界限只在插值这样的过渡步时可用。源状态可以从其
自身采样前 25 ms（一个采样周期内）起解释显示边缘，直到被下一个状态取代后
25 ms；没有后续变化的状态一直有效，因此合法的未变化画面可以持续任意长。
原 `early_explained()` 颜色白名单和早中期颜色区间兜底已移除；早期灰度、早中
末颜色区间与淡入单调性只保留为附加约束。固定键盘采样显示滞后时，只有它仍在
显示的上一画面本身可推导，并且现有 50 ms 追赶窗口内的下一记录显示帧等于该
采样自身源与背景的合成，才允许通过；后续正确画面不能再为更早无法解释的画面
开脱。主机测试覆盖精确的两条记录 203 ms 反例、不同起点与持续时间、区间内但
无法合成的颜色、采样后 5–50 ms 恢复、完全位于固定采样之间的异常、过期源帧或
背景状态、正常源序列中插入错误合成帧、早/中/最终淡入阶段的错误帧、颜色单调
但不可推导、单个固定采样点和单个颜色通道异常，以及合法显示保持、真实漏采和
正常显示延迟的正向对照。


键盘时序的后续独立 Review 指出，`v554` 记录了相隔 11 ms 的两个动画源观测
（`key_frame=2` 在 30351，`key_frame=3` 在 30362），而第四轮引入的
`KEY_FRAME_MIN_GAP=12` 原本针对被跳过的源帧。这里的时间戳是整数 `msec()`
记下的 UI 检查观测时刻，不是 Maliit 动画周期：检查循环通常遵循 60 Hz
`frame_deadline`，但 XDamage 会提前唤醒它。同一报告在 30351 与 30362 之间还
记录了 30353 的 `book_frame=7`，不同 background/display 观测之间最小可达
2 ms。因此单个 11 ms 区间只有在另一记录流（`book_frame` 或 `display_frame`）
严格位于该区间内、证明采样循环确实提早醒来，并且此前没有更短区间时才允许
通过。一次检查最多发出一个源采样，因此相同或倒退的时间戳会被拒绝；相邻短区间、
局部时间压缩或第二次压缩区间也都失败，匹配的像素合成结果不能为此类时序开脱。
正常的 16–17 ms 观测间距及其他密度限制继续有效；三类同流时间戳均严格递增。
先前删除的 `if book != BOOK_SETTLED: require(display_index < final_index, ...)`
推断同样不成立：`v554` 在 31901 的采样中 `book=dcddde,dcddde,e2e3e3`，
`display=484848,111111,040404`，而稳定源与这一已记录背景的 `_composite_key`
恰好等于最终值——8 位量化会在背景完全稳定之前就到达最终像素。现在，背景尚未
稳定时出现最终画面值，只有它确为该采样自身源与背景的精确合成（`direct`）才
合法；不是合成的提前最终画面仍会被拒绝，原有的 250 ms 偏差上限、最终完成
时刻界限、最终画面保持和背景完成检查继续保留。主机测试覆盖 Review 报告的
0、1、2、5 ms 时序、重复和倒退时间戳、总时长不变但局部压缩到 6 ms、相邻短
区间、带有独立唤醒证据的真实 `v554` 11 ms 记录，以及背景仍在淡变但量化已
达到最终值的真实采样。

2026 年 12 月 19 日，在未改动的 `v554` 报告上于内存中复现了上述时序反例：
整改前，0、1、2、5 ms 在经过中间的放宽后同时通过完整桌面检查与键盘检查，
未改动的 11 ms 记录也通过；整改后四种改动全部被拒绝，未改动的 11 ms 记录
仍然通过。最终检查器重新验证了 `v420`、`v435`、`v452`–`v455`、`v520`–`v523`
与 `v554`–`v557`。保留的失败记录是第一次 `v553` 启动（串口报告丢失且
215 秒内未回到 fastboot，用硬件按键复位后 A/B 未变）和第一次 `v554` 验收
（`Maliit keyboard animation frames too close`）。`v554`–`v561` 在最终规则
下全部通过，其中 `v558`–`v561` 是连续四轮全新的完整 Desktop 回放，每轮
40 张画面、45 次 readback 和八个固定键盘采样。本次为 L1：只修改了
`desktop_replay.py`、对应主机测试和中英文文档，因此此前 AppGL、Drive、Maps、
Video、Office、Mail、Search、Motion、Power 等真机结果直接复用，不重跑
33 组回归矩阵。


后续独立 Review 又在同一验收器中发现保持期间的来源有效性缺口。`v554` 中把
`display_frame=12` 的一个蓝色通道从 `f3f3f3` 改成 `f3f3f2` 后，该画面只到
30453 ms 还能经由正在到期的旧 Contacts 插值解释，30454 ms 至下一条 30717 ms
的显示帧之间已无有效来源，但持续 272 ms（其中超过 260 ms 无效）的画面仍通过；
在 30452 ms 插入一条回退到旧背景合成结果的
`display_frame=13 display=040404,1c1c1c,f1f1f2` 并持续 265 ms 也通过。验收器
现在验证完整保持区间 `[display_frame_i, next_display_frame - 1]`（最终帧一直到
最后一个固定采样），在每个候选窗口开始（`state_ms - KEY_DISPLAY_LEAD`）与
取代到期（`next_ms + supersede + 1`）处切分有效来源/背景集合可能改变的时刻，
并对每个恒定区段的代表时刻进行检查。首个不支持边界之后最多允许现有的
`KEY_DISPLAY_CATCHUP=50` ms 作为既有有界显示追赶；其余不支持区段、保持期间
再次恢复支持、出现时就不支持以及没有下一条显示变化的保持都会被拒绝。源内容
不变且持续有效的合法保持不受限制：`v452` 的 mid 边缘保持超过 1.1 秒，最终
边缘保持超过 3 秒。原先删除全部淡入显示帧的“长时间保持”正向测试并不合法
（Contacts 淡变会改变合成结果），已改用上述真实长保持。

`early_final` 负向测试也已修正。把 `v554` 的 `display_frame=17`（31866）改成
最终值，实际只命中与第 18 帧重复的检查；删掉第 18 帧后该构造通过，因为 31866
的该值可以通过相邻背景插值得到。新测试删除 16–18 帧并把 31820 的第 15 帧改成
最终值：帧编号、时间顺序与相邻唯一性都合法，背景远未稳定，结果精确地以
`no valid source` 被拒绝（`assertRaisesRegex`）。`v554` 在 31901 ms 背景尚未
完全稳定、但经 8 位量化后精确合成为最终值的合法采样继续保留。

2026 年 12 月 20 日，最终检查器重新验证了 `v420`、`v435`、`v452`–`v455`、
`v520`–`v523` 与 `v554`–`v561` 共 18 份真实存档。规则冻结后的 `v562`–`v565`
是连续四轮全新的完整 Desktop 真机回放，每轮 40 张画面、45 次 readback 和八个
固定键盘采样。本轮没有新的真机失败；此前的 `v553` 启动中断和第一次 `v554`
验收失败记录继续保留。本次仍为 L1：仅修改 `desktop_replay.py`、对应主机测试
和中英文文档。

第三轮独立复核又在 `4bce357` 的显示保持检查中发现两处漏洞。首先，保持循环从
display_frame 1 开始，display_frame 0 的整个保持区间未检查。在 v554 中删除
display_frame 1–6 后，30125 ms 的初始 Contacts 背景在来源于 30212 ms 失效后
一直保留到下一条显示变化 30362 ms：237 ms 的保持中有 150 ms 无有效来源，期间
还有 30213、30245、30278、30311、30329、30351 和 30353 ms 七次独立来源观测。
开场真正特殊的状态只存在于 Maliit 窗口刚映射、仍为黑色的阶段：首条显示是纯
Contacts 背景，不是键盘合成。现在第 0 帧的整个保持区间都按后续显示帧相同的
来源规则检查；只有在首个非黑色 Maliit 状态尚未进入有效时间前（v554 中
`key_frame=1` 的 30207 减去 25 ms 显示提前量，即 30182），才允许纯背景直接
匹配 book 状态窗口。此后开场滑动必须满足普通合成校验；取代窗口的上限仍然
生效，旧背景被后续状态取代后不能再继续存在。

第二处漏洞是新增的保持尾段宽限：首个无来源边界之后，只要下一条显示变化在
`KEY_DISPLAY_CATCHUP=50` ms 以内就接受。v554 中这让三类构造通过：删除
display_frame 4、5（保持 83 ms，其中 41 ms 无来源，30311、30329 有背景
观测）；把第 11、12 条显示替换为 30419 的 `b4b5b5,1c1c1c,f1f1f2` 回退和
30471 的 `030303,1c1c1c,f3f3f3`（50 ms 无来源，30428 有背景观测）；在
`f3f3f2` 单通道异常之后的 30504 插入 `030303,1c1c1c,f3f3f3`（50 ms 无来源；
此前 50 ms 可以通过，51 ms 才拒绝）。22 份历史存档在开场之后的无效尾段分布
为 1 ms 1 次、2 ms 2 次、3 ms 3 次、6 ms 6 次、7 ms 75 次、8 ms 22 次，均不
超过 8 ms，且没有一段内部含有 key_frame、book_frame 或 key_edge 观测。50 ms
宽限因此改为以采样证据为依据：只有当下一条显示存在、尾段不超过
`KEY_DISPLAY_SAMPLE_TICK=17` ms（一个 60 Hz `frame_deadline` 周期；
1000/60 = 16.7 ms，且整数毫秒时间戳会截断）、从 `bad_at` 到下一条显示的区间
内没有记录的 WM 来源观测，并且这段尾段不长于本帧已经获得解释的前缀时，才允许
末尾的无来源尾段。最后一项防止边界瞬间有效的帧重新获得豁免：把 display_frame=8
移到 30387 会让它在 7 ms 尾段前只剩 1 ms 有效，现在会被拒绝；两帧这样连续
申请也同样被拒绝。固定采样追赶机制未改动，仍要求自身来源有效且下一条显示精确
等于该采样的合成结果；来源始终有效的合法保持（如 v452 超过 1.1 秒的 mid 边缘
和超过 3 秒的最终边缘）仍不受限制。主机测试新增了三个精确反例、其他起点和
持续时间、间隙边界、尾段内的观测、无观测的正向对照、恢复时再次回退和重复申请
豁免等用例。三个只靠已删除宽限才通过的原正向测试，已换为合法的漏采样样本。

应用该规则后，真机运行出现两次与验收器无关的运行级中断。`v568` 记录
`UI_TEST failed=silent`（之后还有七个 failed 标签）、`EXIT media-service=135`、
UI trace 不完整，报告只到第 5 帧便截断；`v570` 以 `EXIT commhistoryd=139` 和
`[FAIL] PR1.3 bus owners rc=4` 结束，因为 `com.nokia.CommHistory` 没有 owner。
两次运行都回到 fastboot 且 A/B 未变，失败记录原样保留。随后一份完整存档
`v574` 又出现此前存档中未见的开场时序：30150 的映射时刻首条显示为
`000000,000000,000000`，正是已映射黑色 `key_frame=0` 的合成结果；30166 的
display_frame=1 才是纯的已稳定 `e0e1e2` 背景，而 `key_frame=1` 到 30221 才
记录透明。旧的 `display_frame=0 == BOOK_SETTLED` 断言因此拒绝了一份真实存档。
第 0 帧仍受保持来源校验（黑色可由黑色键盘覆盖背景推出）；纯背景的映射允许
现在适用于首个非黑色来源进入有效时间前的每个开场保持区间，不再只限第 0 帧。
旧的“首帧颜色必须精确匹配”要求改为：开场在映射延迟内开始，在 early 滑动帧
之前到达稳定背景，而到达该背景之前的显示帧只能是精确的黑色映射合成。首个
非黑色状态之后，普通合成校验不变。主机测试加入了由 v554 推导的黑色开场正向
对照，以及不可达颜色、缺失稳定背景的负向对照。

2026 年 12 月 20 日，最终检查器重新验证了 `v420`、`v435`、`v452`–`v455`、
`v520`–`v523` 与 `v554`–`v565` 共 22 份真实存档，也复验了通过的新存档
`v566`、`v567`、`v569` 与 `v571`–`v574`。`v574` 的开场修正冻结后，连续四轮
全新的完整 Desktop 真机回放 `v575`–`v578` 全部通过，每轮 40 张画面、45 次
readback 和八个固定键盘采样。这四轮没有失败；`v568`、`v570` 的运行级失败及
更早的失败记录继续保留。本次仍为 L1：仅修改 `desktop_replay.py`、对应主机测试
和中英文文档。


## 原版文件索引

视频专项中，本地 AVI 样本的元数据由原版 TagReader 提取插件提供。原版 `/etc/init/xsession/group-load-launcher.conf` 启动 `tracker-miner` 任务。其 `tracker-miner.conf` 指定了这里使用的 `tracker-miner-fs`。原版 `tracker-store`、按需启动的 `tracker-extract`、MIME 缓存和 JPEG、MP3 提取插件由[构建清单](desktop.py)锁定。Tracker 在内存中重建索引。桌面挂载的目录不包含 Android 其他目录。

`--desktop-check` 要求原版索引器最终返回 `Idle`，数据库中恰好有 30 张可用照片。另一次查询只选取有创建日期且尺寸为 480 × 854 的照片，核对全部文件名及按创建日期、文件名降序排列的结果。见[图库像素变化和音乐测试范围](desktop.zh-CN.md)。这不能证明所有媒体格式、长期数据库升级或用户媒体导入可用。

## 启动任务覆盖情况

当前日常镜像的启动记录见 [12 月 30 日 Upstart 实测](upstart.zh-CN.md#2026-年-12-月-30-日统一日常版)。下表保留早期桌面的对照数据。

2026 年 12 月 16 日，逐项对照 PR1.3 的 `/etc/init/xsession` 两组启动任务、桌面镜像的原件路径、打包程序和配对 6T 上的进程映射。任务可能有前置条件、多条命令或不同启动器。以下仅统计各项选取的目标，不按数量推算功能完成度。

| 常规桌面任务组 | 6T 已观察到的原版进程 | 目标程序未打包 | 其他任务 |
|---|---:|---:|---|
| `group-desktop`（26 项） | 11 | 11 | Upstart 管道、板级模块、动画启动信号和单点登录激活 |
| `group-load-launcher`（22 项） | 5 | 16 | 按条件执行的 `tracker-reindex` |

第一组已观察到 `mprogressindicator`、`dbus`、`timed`、`mthemedaemon`、`policy-cfd`、`applauncherd`、`mcompositor`、`sysuid`、`qmkeyd`、`meego-im-uiserver` 和 `mthome` 对应的原版进程。第二组为 `tracker-miner`、`ohm-session-agent`、`contactsd`、`commhistoryd` 和 `clipboard`。启动任务归属与总线地址要分开核对，例如 `timed` 随图形会话启动，在系统总线上提供服务。

## 尚需补齐

继续对照 PR1.3 的 `/etc/init`，按依赖顺序推进。

1. **传感器**　补测倒置姿态和两项稳定性属性。启用航向前先追踪磁力计和校准数据。
2. **电池与音频**　继续验证充电器插拔、低电量和省电模式切换。追踪其余路由策略、设备调校和反馈服务，单独验收其他声音和输出路径。
3. **触觉反馈**　在[交互桌面](#触觉反馈)继续验证通知手感、力度设置和静默情景模式。
4. **会话服务**　保留[本地通信历史](#通信历史)的联系人改名和跨客户端已读检查。传输和账户激活单独处理。后续冷启动时继续核对图库同日期照片的顺序和键盘首次采样。

### 前台应用 cgroup 归属

在 Linux 7.3.9 上，PID 1 将显示与桌面栈（`Xorg`、`mcompositor`、`meegotouchhome`、`sysuid`、`meego-im-uiserver`、`xbridge`、`gles-worker`、`app-gles-hub`）放入 cgroup2 `ui` 组，将 `applauncherd` 放入 `apps` 组（[`boost_group.h`](boost_group.h)），并通过 `GOV assign_failed=` 记录分配失败、`GOV cgroups` 上报进程计数。当观察器通过 `XQueryTree` 与 `_NET_WM_PID`（不引入 `_NET_ACTIVE_WINDOW`）识别到前台窗口 PID 时，`xbridge` 将其从 `apps` 提权至 `fg` 并将上一个前台进程降回 `apps`，完整保留原版 PR1.3 服务归属与进程边界。
