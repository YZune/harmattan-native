# 在一加 6T 上恢复 PR1.3 Upstart

[English](upstart.md) · [移植方案](../../docs/pr13-port-plan.zh-CN.md) · [原版服务](services.zh-CN.md)

## 配对 6T 的默认 RAM 桌面

普通 Linux 7.3.9 RAM 桌面统一在私有[配对配置](README.zh-CN.md#真机边界)中使用 `upstart="networks"`。构建时自动选入原版任务，无需指定 `--pr13-upstart`。逐份锁定镜像、硬件包和[零售下层](pr13-layer.zh-CN.md)的摘要，下层字段为 `pr13_sha256`。`sh start` 只规划离线流程，换用其他硬件包或旧配对文件不能开启联网。

普通 RAM 桌面和常驻版均选择 `networks` 和 `configured`。RAM 版和减法常驻版读取合并后的 PR1.3 `/etc/init`，旧版常驻布局沿用独立的任务树。减法常驻版采用日常联网服务。外层 PID 1 选择资源来源，负责存储、超时和退出。常驻版确认关机或重启后，外层 PID 1 只接受其直接子进程正常退出时的专用退出码，先同步存储，再执行相应操作。启用 MyDocs 持久化时，板级进程还要核对原版服务挂载空间中的目录与已授权目录一致。

原版 Upstart 在独立的 PID 命名空间中管理两条 D-Bus、DSME、MCE、OHM、sensord、PulseAudio、CSD、SSC、Tonegend、Xorg、合成器、输入法和 Home。原版 FIFO 读取器传递 `VIDEO_END`，启动 Cell UI 和设备锁。`DEVICE_LOCK_DONE` 触发未经修改的 `xsession/group-networks.conf`，由它启动 ICD2 并发出 `NETWORKS_STARTED`。任务失败时不会手动补起另一份 ICD2。板级管理进程负责设备、文件描述符交接、会话期限和返回 fastboot。

| 可用硬件 | ICD2 的启动条件 | 网络组之后的行为 |
| --- | --- | --- |
| 离线，含短时桌面 | 加载离线协议模块，BlueZ 无控制器 | 按已完成首启设置的路径运行到 `BASE_BOOT_DONE`、第三方应用组、`EXT_APPS_STARTED` 和 `INIT_DONE`。 |
| 日常 RAM 版，无卡、锁卡、搜网或不支持的网络 | `DEVICE_LOCK_DONE` 和原版网络组顺序 | ICD2 可以管理 WLAN，无需蜂窝账户。 |
| 同一日常镜像，主卡满足接入条件 | 启动路径相同 | GPRS 服务出现时，ICD2 可发现 RAM 接入点。IMS 使用独立的 QMAP 通道。 |
| 日常常驻候选和 USB ROM 演练 | 先启动协议栈，BlueZ 无控制器，ICD2 处于断开状态 | 执行同一套原版完成任务。只有常驻版接受本机无线授权。 |

离线桌面在 RAM 中创建 MCE 所需的可写状态目录，并使用 `pr13_setup=configured`。只开启无线总开关，避免进入飞行模式确认。实体基带未启动时，原版 Cell UI 可能等待十秒。只有在 `VIDEO_END` 后实际出现 `start-celluid` 标记，才给 Home 增加这段等待。首启延时、会话时限和图形验收各自独立。应用启动器等待 `BASE_BOOT_DONE`。

[日常 RAM 版](hardware.zh-CN.md#日常-ram-联网)与[常驻版](hardware.zh-CN.md#常驻版联网)共用[请求校验逻辑](wcn739/requests.rs)。配对日常 OverlayFS 镜像用 `--boot` 启动，在原版插件加载前，通过易失的 MCE 状态文件预选总开关、蜂窝、WLAN 和蓝牙（15）。硬件在首次音量握手后单独获准启动。减法常驻版直接读取原版默认值（7），开机请求蜂窝和 WLAN。只有旧常驻布局默认仅开启总开关（1）。两种 USB ROM 演练均不授权无线硬件上电。

联网的减法版只在独立的 `/sys/class/net` 下提供三个只读属性。租约适配器读取 `wlan0/carrier`，GPRS 服务读取每次数据连接的 `rmnet0/statistics/rx_bytes` 和 `tx_bytes`。板级进程在交接前核对客体文件的设备号、inode 和只读标记，在断开连接时卸载两项计数。

共用驱动包括 rfkill 和 pwrseq。收到蓝牙请求后，板级进程加载其余六个模块，只向使用独立 sysfs 的 Upstart 通知 hci0 已出现。蓝牙启动前任务等内核管理接口列出控制器 0 后再配置。原版网络组依次启动 BlueZ 和 ICD2，保留停止条件和重启次数限制。在原版 `group-desktop` 启动 WLAN 的位置，Upstart 记录对 `xsession/wlancond` 的启动请求。WCN3990 驱动就绪事件取代 N9 的 WL1271 校准。PID 1 只在完成驱动握手且已有 WLAN 请求时发送一次该事件。两个事件到齐后启动任务，先后顺序不限，沿用原版停止和重启规则。只有原版 FIFO 读取器消费启动事件。

系统总线按需激活 `com.nokia.eap`。适配器核对原版服务声明和 `/usr/bin/eapd` 脚本，按脚本原意导出经过核实的会话地址，再以会话用户运行原版 `eapd.real`。EAP 监听器仅为该子进程启用收发 EAPOL 所需的 `NET_RAW` 和安装密钥所需的 `NET_ADMIN`。shell、SystemInfo 和会话总线都没有这两项权限。独立的 GPRS 服务仅接受当前 ICD2 属主修改数据连接。系统总线为它的 GPRS 和连接对象补充了四项属性调用。

仅当配对 RAM 版提前启动无线硬件时，账户管理器才等待首份 SIM 状态，最多 16 秒。届时没有状态也会继续启动。常驻版不增加该等待。

日常 RAM 的会话快照可能采在欢迎动画结束、设备锁放行后，此时加载队列仍在运行。若蓝牙正在配置，检查器要求 Cell UI 和设备锁的启动任务均已运行、设备锁已经放行，并核对网络组的 post-start 和蓝牙的 pre-start 进程顺序。此时 ICD2 必须仍在等待。最终检查仍要求原版 BlueZ、ICD2 的进程归属无误，蓝牙控制器已上电，并且网络组发出了完成事件。

[Rust 基带适配层](baseband/serving.rs)向两个原版服务提供同一份射频模式、SIM 就绪、网络注册和信号采样。[SIM1 和 SSC 适配层](uim/lib.rs)拒绝过期样本。数据适配层只持有 GPRS 名称，电话适配层将基带名称留给 SSC。主卡就绪后，SIM1 只为匹配 RAM 接入点返回临时别名，不读取用户识别码或卡号。日常版没有主动掉网和重新注册的诊断操作。

日常版在 DSP 数据写入端就绪后提前准备 Xorg，等传感器首样到达再启动 MCE、OHM 和桌面组。已校验的日常版扩展包使用 Zstandard 压缩原版输入引擎、照片库、首启资源及硬件文件。启动镜像和 USB 传输上限不变。

有卡和无卡均使用 `pr13_setup=configured`。只有卡槽为空或没有复位应答，且两个 GW 会话均未选卡时，Rust 观察器才走无可用卡分支。它继续发布状态，跳过蜂窝上线、数据连接、IMS 承载和电话初始化。锁卡和初始化中不会触发这个分支。日常版 ICD2 启动前不再等待无线服务。独立 station 测试仍保留自己的等待条件。`NETWORKS_STARTED` 触发首启判断、`MSTARTUP_DONE`、网络应用组、运营商初始化、Cherry 和教程判断。原版任务发布 `DESKTOP_VISIBLE` 和 `BASE_BOOT_DONE`，放行应用启动器，再通过第三方应用组、`EXT_APPS_STARTED` 到达 `INIT_DONE`。屏幕观察服务不再补发完成信号。历史 station 和 FIFO 记录仍可复核。

### 2026 年 12 月 31 日已配置回放

源码 `b63354528ad0` 的[完整 L4 验收](gles.zh-CN.md#2026-年-12-月-31-日完整-l4-验收)中，八轮核心回放和 USB Power 演练均到达 `INIT_DONE`。每轮核实 36 个受管服务，退出时停止 98 项任务。八轮核心均在收到该事件后才开始回放。另 14 轮 RAM 诊断独立运行，不计入启动链覆盖。日常联网和已安装分区的启动情况单列。

### 2026 年 12 月 30 日共用桌面验证

- 中文日常版的 RAM 镜像、USB ROM 演练和独立常驻候选使用相同的 PR1.3 启动任务和 9,856 份原版文件。[系统资源包](resident.zh-CN.md#系统资源与升级)压缩后的 131,833,302 字节逐字节相同。离线版共用 9,796 份原版文件和 108,654,655 字节的压缩包。比对范围不含外层加载器、部署配置和 ROM 包头。
- 配对 6T 用 RAM 临时启动最终离线 Power 演练版，28 帧画面和 34 次回读通过核验。Upstart 到达 `INIT_DONE`，原版 mcompositor 加载 Nokia Swipe。外层 init 改动后，与旧版的比对未通过。独立重建最终演练版，启动镜像、系统包和清单逐字节一致。手机在 194 秒后返回 fastboot。
- 普通离线 RAM 桌面在无人触摸时同样到达 `INIT_DONE` 并加载 Nokia Swipe。只记录到 3 次 GLES 交换，低于 10 次门槛，该轮采集未通过验收。手机在 195 秒后返回。两轮双槽状态均未改变。本批未安装系统，未做实体交互、无线实测、持久化、真实关机或完整 L4 验收。

### 2026 年 12 月 30 日统一日常版

移除自动联网测试前，中文 RAM 镜像插中国移动 USIM 无人值守运行 300 秒，配对手机在 343 秒后返回 fastboot，双槽不变。独立复核确认 34 个原版服务的进程归属和 96 个任务的停止状态。两次 BlueZ 检查均发现一个已上电的 UART 控制器。ICD2 持有全部四个总线名称，加载 WLAN 和 GPRS 插件。基带发布 31 份服务状态样本，两个固定蜂窝 HTTPS 页面各访问一次且成功，数据连接正常释放。IMS 已注册，电话服务进入监听。没有拨号或发短信。

| 事件 | 设备启动后秒数 |
| --- | ---: |
| `DEVICE_LOCK_DONE` | 46.35 |
| `NETWORKS_STARTED` | 50.10 |
| `MSTARTUP_DONE` | 50.12 |
| `NETWORK_APPS_STARTED` | 52.20 |
| `DESKTOP_VISIBLE` | 52.27 |
| `BASE_BOOT_DONE` | 52.29 |
| 放行应用启动器 | 52.30 |
| `EXT_APPS_STARTED` | 55.33 |
| `INIT_DONE` | 55.35 |

网络应用组按顺序请求启动八个任务。无账户的 ActiveSync 检查按原版行为返回 5。原版第三方应用目录为空。完成信号、运行级别 2 和成功启动计数一致。软件测试覆盖双空槽、卡槽无复位应答和主卡就绪。本轮未做真机拔卡、Wi-Fi 关联、蓝牙外设配对或人工交互。合成器加载了 Nokia Swipe，静置时只记录到 3 次交换。完整验收仍要求 10 次，本轮仅计专项结果。

早期候选分别暴露了 XZ 解码过慢、Home 等待无线服务超时和 WLAN 加载阻塞首次音量读取的问题。日常包改用 Zstandard，无线服务在首次音量握手后与桌面并行启动。加载器的 15 秒限制和控制请求的 100 毫秒限制均未调整。

### 2026 年 12 月 30 日较早的无人值守验收

- 中文日常版候选镜像的 300 秒会话在第 344 秒返回，两槽状态未变。完整报告共 70,599 字节，确认 33 个受管服务和 54 个已停止任务。Cell UI 和设备锁均一次启动成功。设备锁完成 12,390 毫秒后，原版网络组发出 `NETWORKS_STARTED`。事件发生时和收尾时，ICD2 的四个总线名称均由同一个 Upstart 子进程持有。
- 第一次 HAL 回读显示基带正在启动。连接建立、状态稳定及收尾时，原版 SIM1、SSC 和 CSNet 均回报主卡就绪并已注册归属网。按基带时钟计，29 次采样从第 3,628 毫秒持续到第 267,748 毫秒，最大间隔为 10,165 毫秒。获准访问的两个固定 HTTPS 页面各成功一次。IMS 已注册，电话进入监听，两个数据连接均已释放。没有拨号或发送短信。
- 真机运行的是最先接通日常版的候选镜像。随后统一桌面启动流程并将回读时机移入 Rust，新日常镜像的硬件包逐字节一致，9,741 条原版文件来源记录相同，init 程序有变化。统一后的日常版和 Wi-Fi 版都已对照原版文件系统完成离线校验，最终镜像没有再上机。本批未验证 Wi-Fi 关联和切换。
- 无人触碰的日常版已加载 Nokia Swipe，最后记录到第 3 次交换。仍按原有至少 10 次验收，未取得完整的 `RAM_VERIFIED`，未确认肉眼可见、手指触摸或 L4 全量验收。

### 较早的默认桌面验收

- 两次 180 秒的离线会话均到达 `INIT_DONE`，各用 225 秒返回，两槽状态不变。此前失败暴露出 MCE 状态目录缺失和 Cell UI 等待时间问题。首次走通时缺少输入法和 Home 的进程映射记录。第二次核对了 34 个常驻服务的归属和 96 项作业的停止状态，Cell UI 和设备锁各尝试一次，两者完成共用 10,050 毫秒。原版启动器在 `BASE_BOOT_DONE` 后放行。第三方任务队列为空，原版介质中缺少运营商可执行文件。
- 日常版先在输入法交接处停下，改成仅在桌面组之前等传感器首样后，OHM 应答仍然超时。这两次都在基带启动前返回。改为只提前准备 Xorg 后，中文版日常会话记录到 28 个受管服务、原版动画和 FIFO 工作。接收端首次收到桌面就绪、libconic 联网、IMS 注册成功和电话监听记录分别在第 41.7、62.5、64.4、65.8 秒。两个固定 HTTPS 页面各验证成功一次，未拨号或发短信。
- 日常版接收器曾根据是否提示触摸决定缓冲区上限。最后一个完整片段停在第 186.4 秒，共 49,100 字节，135 个累计片段的摘要均一致。手机在第 342 秒返回，两槽状态不变。接收器现与手机和校验器统一使用交互版的 128 KiB 上限。使用 76,264 字节的离线真机报告复现旧版 48 KiB 上限拒收，修复后传输测试通过。当时未重复使用计费流量。上方的后续真机记录已覆盖日常版收尾和完整联网报告。
- 离线合成器已加载 Nokia Swipe。无人触碰时最后记录到第 3 次交换，仍按原有至少 10 次验收。本轮没有取得完整的 `RAM_VERIFIED`，未确认肉眼可见、手指触摸或 L4 全量验收。Wi-Fi 交互版仅完成构建和原版文件系统校验。

### 停止 OverlayFS RAM 会话

离线 OverlayFS 回放成功后，`xbridge` 写完最后的显示统计，再半关闭套接字的发送方向。它继续接收迟到的屏幕通知，直到 `screen-service` 关闭另一端，避免最后一条调暗通知引起连接重置。整个收尾过程共用 500 毫秒时限。超时、无效报文或任一进程非零退出都会使回放失败。工作进程收集两个进程的退出状态，先后不限。

`pr13_overlay.lifecycle=1` 的工作进程沿用原版 `shutdown.conf` 和 `reboot.conf` 的服务停止顺序。先等待 `stop xsession` 完成，再发出一次 `core_shutdown`，最后发出 `dsme_shutdown`。板级任务用 `stopping group-x` 取代 N9 的 SGX 依赖来停止 `xomap`，让会话中的客户端在退出时仍能使用 X。三条命令均须成功。另行核对最终进程归属、全部任务的停止状态及三个总线文件的移除。工作进程不会执行 N9 的电源任务。

只有 Desktop 回放会把原版 INFO 日志记在私有 RAM 中。检查从提出停止请求到核心事件返回期间追加的最多 128 KiB，并用同一单调时钟核对范围。报告确认会话先回到等待态，随后才处理核心事件，`group-x` 进入停止流程，`xomap` 停止。报告还记录核心事件发生时 `xsession/dbus` 所在的阶段，此时总线可能仍在停止。即使此后全部任务回到等待态，任一命令失败仍判失败。

旧采集仍须提供原有的 `xomap` 回复。新工作进程仅在启动失败且尚未建立会话时直接停止 X 做清理。此前三次 Desktop 失败保留的事件记录不足以确定具体出错的任务。

## 从原版事件出发

在仓库根目录运行以下命令。`ROOTFS` 指向已锁定的 N9 零售版 ext4，`PRIVATE` 指向本机受保护的证据目录。输出目录必须全新。脚本校验整卷摘要和[第一阶段](pr13-audit.zh-CN.md)的逐项清单，不执行原版脚本。

```sh
python3.12 -B ports/fajita/upstart.py --rootfs "$ROOTFS" --out "$PRIVATE/graph"
```

`jobs.tsv` 记录原版 147 个任务的摘要、审查分组与变量。`edges.tsv` 记录 370 条静态引用，包括直接调用、变量候选值与运行时枚举。对具体构建，用[逐镜像清单](pr13-audit.zh-CN.md)核对原版声明。没有同名任务可能是按需激活、板级接管或尚未查清的缺口。归属、事件与客户端结果仍须真机验证。

| 原版路径 | 关键依赖和 6T 边界 |
| --- | --- |
| 系统入口 | `startup → sysconfig-early → /etc/init.d/rcS → BASE_OK → group-system`。原脚本管理启动计数、设备、Aegis、时间与启动状态。6T 在外层准备内存文件系统和硬件。 |
| 运行级别 | `rc-default` 读取启动状态，通过 `telinit` 选择 2（用户模式）、5（关机充电）、3（本地测试）、0 或 6。2 和 5 触发 `group-dbus`，2 至 5 触发 `group-dsme`。原版还会执行电源和重启操作。 |
| 显示和模式 | `group-dsme` 等待 DSME 和 BME。普通路径由 `BME_OK` 经过擦除、故障和刷写检查，到 `FLASH_CHECK_DONE`。随后 `started stserver-normal` 触发 `group-mce` 和 `group-x`。6T 保留现有 DSME、MCE、OHM、传感器和显示适配。原版 BME、SGX、Xomap 的设备接口不适用。 |
| X 会话 | `group-console` 在早期配置停止后启动 `tracker-init`。原版 `xsession` 同时等待 `started xomap` 和 `stopped tracker-init`。通常发出 `XSESSION_DEFAULT_STARTING`，关机充电则走 `XSESSION_ACTDEAD_STARTING`。 |
| 桌面 | `group-desktop` 按序启动会话总线、主题、启动器、合成器、输入法和 Home 等，发出 `DESKTOP_READY` 和 `GROUP_DESKTOP_DONE`。后者触发原始 22 项负载队列。紧急呼叫会暂停队列。 |
| 解锁与首启 | FIFO 把 `VIDEO_END` 交给 celluid 启动任务。`PIN_CODE_DONE` 进入设备锁流程，`DEVICE_LOCK_DONE` 才触发网络组。`NETWORKS_STARTED` 进入首启判断，`MSTARTUP_DONE` 启动网络应用组。无 SIM、PIN、锁码和首次配置各自需要实际产生的事件。 |
| 完成条件 | `NETWORK_APPS_STARTED` 触发运营商步骤。运营商完成后还需 `CONNDLGS_READY` 才能进入 Cherry 和滑动教程。教程完成后启动桌面并发出 `DESKTOP_VISIBLE`。它与 `LOAD_LAUNCHER_DONE`、`NETWORK_APPS_STARTED` 同时满足才有 `BASE_BOOT_DONE`。第三方应用组动态读取 `/etc/init/apps`，随后 `EXT_APPS_STARTED → init-done → INIT_DONE`。 |

缺少板级就绪条件时，要从最早的缺口排查。原版的擦除、刷写、持久化锁定设置、重启与首次启动写入均未放入实验。未发送虚构的 BME、解锁、联网或整机完成信号。

## 系统与会话任务

新构建的 Linux 7.3.9 RAM 与常驻桌面及[核心回放](gles.zh-CN.md#739-合并专项)共用以下机制。核心回放沿用普通离线桌面的无线默认值和已配置任务图。显示桥等待客体的 `/run/INIT_DONE` 标记后开始动作计时。验收器核对客体事件链、输入前的回放标记、设备时间戳及分开的启动和动作预算。Apps 在受监督的索引服务启动后一次性写入测试音乐索引。故障注入等隔离专项可用较小的任务图。已装旧镜像和其他设备分开验证。

板级 PID 1 准备内存文件系统，保留独立超时保护和返回引导程序的职责。**两条总线启动前**，它先在独立的 PID、挂载和 UTS 命名空间里启动原版 ARM32 `/sbin/init`，作为内部 PID 1。桌面工作进程加入内部 PID 命名空间，保留自己的硬件挂载。这样两条总线、桌面和托管服务能识别彼此的进程号。若客户端留在总线守护进程的 PID 命名空间之外，查询它的进程号可能得到 0。桌面工作进程保留外层 proc 目录描述符以核对父子关系。各方共用内存中的 `/dev/shm`。Xorg 保留独立网络命名空间，其他客户端共用离线网络命名空间。

[构建器](upstart.py)用锁定的 N9 零售卷核验原版任务、启动器脚本、init、initctl、libnih、libnih-dbus 和加载脚本。HAL 版本的 50 个任务（反馈回放或在线诊断为 53 个）和 52 条适用的强制检查分别只读挂入内部 `/etc/init` 与 `/etc/init.conf`。网络组版本另有 4 个任务和 3 条强制检查。上述 HAL 任务包含分别记录 `VIDEO_END`、播放器退出结果和 `DEVICE_LOCK_DONE` 的三个板级任务。每个服务的任务名和程序路径固定配对。FIFO 读取脚本在内部以 root 运行。对用户服务，适配程序清空附加组，切换到 UID/GID 1000，再用原版程序替换当前进程。服务主进程是原版 init 的直接子进程。原版二进制、素材和零售卷均保持不变。

| 触发条件 | 原版启动链 | 6T 适配边界 |
| --- | --- | --- |
| `runlevel RUNLEVEL=2 PREVLEVEL=N` | `group-dbus` 启动 `dbus`，等套接字就绪，再启动 `gconfd`。 | 板级先核对套接字属主、调用 `ListNames`，再请求会话。 |
| `fajita-session-requested` | `xsession/dbus` 发布会话地址，`tracker-init` 在 RAM 中准备用户的 Tracker 目录。6T 传输离线扩展包前需要两条总线可用。Tracker 目录归 UID 1000，跳过 N9 的媒体迁移和首启时间戳改写。 | 守护进程通过描述符 5 和 6 写入地址与进程号，任务发布 `/tmp/session_bus_address.user`。启动客户端前核对地址、进程号、导出文件和实际总线调用。 |
| `fajita-x-ready` | `group-x` 启动 `xomap`。Xorg 用 `-sigstop` 报告就绪，Upstart 按 `expect stop` 接手。 | 面板、虚拟触摸节点和光栅缓冲区就绪后，6T 才发出这个事件，替代 N9 的 SGX 前置条件。保留原版 `nice -15`。 |
| 运行级别与 `fajita-mode-ready` | `group-dsme` 以 `BOOTSTATE=USER` 和 `DSME_INIT=1` 启动 `dsme`。 | 原版 `dsme-server` 加载 heartbeat、dbusproxy、state、iphb 和 dbusautoconnector。6T 通过一次性 Unix 套接字提供心跳，首次发送前核对对端 PID、UID 和 GID。继续隔离 N9 硬件看门狗监督程序和电源控制模块。 |
| `started group-dsme` 与 `fajita-sensors-ready` | IP 心跳套接字就绪后，`group-mce` 按原版顺序启动 `mce`、`ohmd` 和 `sensord`。 | 必须收到真实环境光、接近和加速度样本。映射 APDS 节点与编号匹配的 evdev `eventN`、`inputN/poll`。物理 sysfs 只绑定该轮询间隔。MCE 继续使用私有输入流和内存中的背光接口。 |
| 同一个设备就绪事件 | `group-hal` 依次启动 `pulseaudio`、`csd` 和 `sscd`。两个组各自完成后才开始桌面。 | N9 的两个组都等待 `started stserver-normal`。6T 沿用 `group-mce` 的前置条件。桌面等[扬声器监听客户端](services.zh-CN.md#系统音频与扬声器)就绪后启动。省略 N9 的 hal 和 infoserver。 |
| `started xomap`、`stopped tracker-init RESULT=ok` 与 `fajita-desktop-ready` | `xsession` 在普通用户路径发出 `XSESSION_DEFAULT_STARTING`。 | 先准备启动动画 FIFO、渲染进程和传递描述符的套接字。板级继续配置用户环境，尚未接入 Aegis 及完整的 Xsession 脚本。 |
| `XSESSION_DEFAULT_STARTING` | `xsession/group-desktop` 异步请求 `mprogressindicator` 和 `fifo-to-initctl`，随后启动 `timed`、`mthemedaemon`、`policy-cfd`、`applauncherd PAR1=--boot-mode` 和 `mcompositor`。等一秒启动 `sysuid`、`qmkeyd` 和 `devicelockd PAR1=-prestart`，再等一秒启动 `mpi-animation`、`meego-im-uiserver` 和 `mthome PAR1=-prestart`。 | 保留原版主题套接字别名和启动器脚本预留的 50 字节参数空间。开机模式推迟 booster 缓存预热，键盘启动后核对 `/tmp/boostm`。 |
| Home 预启动三秒后 | 发出 `DESKTOP_READY`，启动 `celluid PAR1=-prestart`，等一秒。在反馈回放和在线诊断中依次启动 `immvibed`、`ngfd` 和 `mfeedbackd`，最后两次各等一秒，发出 `GROUP_DESKTOP_DONE`。 | 这两种镜像都提供 6T 振动驱动和对应的设备节点。在线诊断只检查进程归属和马达的初末状态。 |
| `GROUP_DESKTOP_DONE` | 原版加载脚本依次启动文件索引、OHM 会话代理、contactsd、commhistoryd、剪贴板、SmartSearch 和 Tonegend。未启用 `--pr13-setup` 时还会启动离线 FeedEngine。 | 仅未开启首启实验的模式用这个事件代替 `BASE_BOOT_DONE` 触发 `signal-applauncherd`。首启实验将 FeedEngine 延后到原版网络应用组，等待原版的三个事件到齐才释放启动器。 |

### OverlayFS 启动器交接

一次 120 秒离线采集中，原版启动器在会话检查时已就绪。收尾检查时，`applauncherd` 与 `applifed` 均已停止，Dialogs 回退到直接启动。该次采集未保留首次退出状态。另一次采集保留了原始进程。两次记录均不足以确定首次退出原因。

生命周期版本 1 保留 `BASE_BOOT_DONE` 与原版信号作业。BusyBox 按进程名匹配时可能选中刚派生、仍沿用父进程名的 booster。现在作业从 `initctl status` 读取主进程号。适配层先核对可执行文件、父进程、信号处理函数，以及首次交接验证并保存的 PID 和 pidfs 身份，再发送一次 `SIGUSR1`。板级工作进程和原版作业看到同一内部 PID。工作进程通过保留的 pidfd 读取退出状态。

只有原版 Upstart 可按原有重启上限请求接替。前一个 pidfd 确认进程退出后，工作进程才接受新交接。原版脚本清空 `PAR1`，接替者启动时省去 `--boot-mode`，仍保留包装脚本的 50 个空格。首次进程身份和信号回执保持不变，发生退出或接替仍判采集失败。

### 系统总线启动信号

新构建的已配置桌面和首启流程由两个原版作业的 post-start 脚本发送早期信号。构建时核对锁定作业中的命令和位置。6T 仍须在加载离线扩展包前启动会话总线。

1. `xsession/dbus` 读到地址和进程号后，先发布会话地址，再发送无参数的 `session_started`。跳过 Aegis，离线传输仍须通过独立的总线握手。
2. Xorg 已启动、Tracker 初始化成功且板级图形通道准备就绪后，`xsession` 选择 USER 运行级别 2，设置 `XEVENT=XSESSION_DEFAULT_STARTING`，等待 `initctl emit "$XEVENT"` 返回，再发送带一个 32 位有符号整数 2 的 `runlevel_switch_done`。板级异步放行桌面，桌面组启动期间可以继续交接图形通道。

系统总线默认禁止发布启动信号。UID 0 只允许完成总线握手，并在原版路径和接口上发送这两个信号以及 `desktop_visible`、`base_boot_done`、`init_done`。缺少首启链的独立诊断保留单独的屏幕服务行为。

UID 1000 的 `fajita-startup-signals` 在 `starting xsession/dbus` 时订阅，Upstart 等待其 `expect stop` 握手。验收核对观察进程号、两份 post-start 记录、会话总线进程号，以及实际消息顺序、不同的发送者唯一名和参数。要求每个信号只出现一次，`session_started` 最先出现，`base_boot_done` 早于 `init_done`。向导、Cherry 或教程仍在等待时，只能出现前两个信号。原版桌面任务先异步发出事件，再发送信号，其他任务可以并行推进。这些证据能确认发布，不能证明 DSME 或 timed 如何处理。原版桌面组在启动会话总线之后才请求启动 timed。只观察 `init_done` 的历史存档仍可复核，单独保留原有结论。

### 让 Upstart 启动桌面

构建器按顺序核对锁定的 `group-desktop` 脚本和所选命令。N9 的 26 个直接启动项中，基础实验有 14 个在组内执行，反馈回放为 17 个，首启流程为 19 个。会话总线提前启动，Xorg 按 N9 的分工放在 `group-x`。早期桌面实验的 29 个常驻服务（反馈回放为 32 个）不含后续网络与首启作业，启动动画播放器单独核对。

普通反馈回放中还有 9 个直接启动项未在组内执行。下表省略 `xsession/` 前缀。

| 原版任务 | 目前的处理方式 |
| --- | --- |
| `dbus` | 已交给 Upstart 管理。传输离线扩展包前就要发布会话地址。 |
| `extra-modules`、`wl1271-cal`、`usb_moded` | 前两个依赖 OMAP3 和 WL12xx 硬件。USB 继续专用于配对传输和返回。 |
| `mstartup`、`cherryui` | 首启模式在动画和输入法之间恢复两次预启动。由各自的原版检查器决定是否显示界面。 |
| `signond-launch`、`wlancond`、`wappushd` | 单点登录激活、Wi-Fi 策略和 WAP 推送留在离线测试范围之外。 |

[图形接口](desktop_jobs.h)为每个任务分配一个仅 root 可用的 Unix 套接字，让播放器和主题服务可以按任意顺序连接。传递日志及设备描述符前，板级核对对端身份、可执行文件和任务编号。applauncherd 加入 apps 控制组，Xorg、合成器、sysuid、输入法和 Home 加入 UI 控制组。Xorg 接收渲染与扫描通道和光栅缓冲区，播放器和合成器分别接收自己的渲染通道和共享内存，Home 接收卡片通道。物理面板、X 桥接和 GPU 工作进程仍由板级管理。X 和反馈映射只接触转换后的虚拟触摸设备。

Home 使用 `-upstart -prestart` 和原版 `expect stop` 握手。RAM 和常驻桌面完成教程判断后，由[原版桌面启动任务](#从-network_apps_started-到-base_boot_done)向 `com.nokia.meegotouchhome` 的 `/org/maemo/m` 调用 `com.nokia.MApplicationIf.launch`。早期未接入首启任务的诊断由板级进程在确认 `start/running` 后发起该调用。桌面事件和欢迎动画的时间窗口分别核对。

三个信号任务通过原版 `initctl status` 查找目标。适配层核对信号、父进程、可执行文件及已安装的处理函数，再通过内核进程描述符发送信号。`mpi-animation` 给播放器发送信号 16，`signal-applauncherd` 给启动器发送 `SIGUSR1`。`mwelcome` 按原版条件 `CELLUI_READY and ohm-running and GROUP_DESKTOP_DONE` 向播放器发送 `SIGUSR2`。PID 1 核对信号回执和任务运行状态。此前 FIFO 版使用额外的板级事件 `fajita-welcome-ready`。

### 从欢迎动画到 VIDEO_END

板级以 root 创建 `/var/run/upstart.fifo`，组为 1000，权限为 0620，不打开读端或写端。任务保留原版停止条件、OOM 调整和 300 秒内最多重启三次的限制，直接执行原版 exec 行，略过创建全员可写管道的分支。Home 预启动时核对 BusyBox 解释器、脚本完整参数、内部父进程、身份和标准输入指向的管道 inode。两次完整快照必须确认同一个主进程。

原版脚本逐字节保留，读到播放器的消息后调用 `initctl emit --no-wait VIDEO_END`。147 个原版作业中，只有 `xsession/ui-startup/start-celluid` 消费这条事件。活动目录已包含它和下一项启动任务 `xsession/ui-startup/start-devlock`。独立观察任务在事件到达时读取脚本和播放器的状态。[Rust](upstart/lib.rs) 校验两条完整回执和两个在运行的 PID，[板级](startup_session.h)才请求播放器按现有方式停止。验收要求播放器正常退出、收到 `stopped xsession/mprogressindicator` 的成功结果、内核进程描述符可读、渲染进程正常退出，且原有影片、显示采样和时序检查全部通过。超时保护仍可终止卡住的播放器，出现超时即判失败。

### 从 VIDEO_END 到 DEVICE_LOCK_DONE

影片结束前两个原版进程都已启动。正常路径沿用同一个内部 init、FIFO 读取进程和会话总线。

| 触发点 | 原版任务 | 核验依据 |
| --- | --- | --- |
| `qmkeyd` 之后 | `xsession/devicelockd` 带 `-remote-theme -prestart` 启动。 | PID 早于输入法，同一个内部 PID 持有 `com.nokia.devicelockd`。 |
| `DESKTOP_READY` 之后 | `xsession/celluid` 带 `-prestart` 启动，经 FIFO 发出 `CELLUI_READY`。 | PID 晚于 Home，早于反馈服务和加载队列。进程持有 `com.nokia.celluid`，原版欢迎任务的条件必须满足。 |
| `VIDEO_END` | `xsession/ui-startup/start-celluid` 唤醒蜂窝界面服务。 | 会话总线调用必须成功返回。 |
| `PIN_CODE_DONE` | `xsession/ui-startup/start-devlock` 唤醒设备锁服务。 | 调用发生在前一项发起之后，且必须成功返回。 |
| `DEVICE_LOCK_DONE` | 板级任务记录事件到达时间。 | 两个启动任务和观察任务都须从等待转为运行，随 `xsession` 停止。普通 RAM 启动默认包含 `group-networks`。`disable-notifications` 仍未接入。 |

两个服务保留原版优先级、OOM 调整、会话停止条件和 300 秒内最多重启三次的限制。重启时去掉 `-prestart`。RAM 系统略去重启整机的指令。内部 init 已收到 `runlevel RUNLEVEL=2`，两个唤醒任务直接匹配这个事件，无需读取 utmp。[用户身份适配](init.c) 沿用板级用户环境，替代 `aegis-exec`。[Rust](upstart/lib.rs) 只接受两个固定脚本路径。两个界面服务在系统总线上只增加四项名称注册。整个过程不访问手机凭据或持久化设备锁设置。

两个脚本都用原版 `dbus-send` 在 `/org/maemo/m` 调用 `com.nokia.MApplicationIf.launch`，保留 10 秒应答超时、最多三次尝试和 5 秒重试间隔。三次失败就判定交接失败，略去原版强制替换预启动进程的兜底分支，避免新进程掩盖交接失败。记录尝试次数，通过 `/proc/uptime` 记录调用与返回时间，精度为 10 毫秒，不保存回复正文。服务可能在调用方收到应答前就发出事件，因此按两次调用的发起时间和最终事件时间检查顺序。

### 从 DEVICE_LOCK_DONE 到 NETWORKS_STARTED

[普通 RAM 桌面](#配对-6t-的默认-ram-桌面)自动选入网络组。以下参数及表格仅用于独立诊断。

诊断时，在 Upstart 构建命令中加上 `--pr13-networks "$KERNEL_WORK/bluetooth"`。给对应的 [7.3.9 内核构建器](linux739.zh-CN.md)传入 `--bluetooth`，即可导出这个目录。目录中只含校验值固定的驱动模块，服务启动前由原有的 RAM 扩展包校验并交付。原版人脸检测库也随扩展包交付。启动镜像上限仍为 60,500,000 字节。省略新参数仍可构建上一批 HAL 版本。

| 会话 | 配对配置的 `upstart` | 控制器 |
|---|---|---|
| 离线历史、键盘、媒体或反馈 | `networks` | 只加载内核协议栈，UART6 关闭 |
| 离线图形或策略恢复 | `networks-graphics` 或 `networks-recovery` | 使用同一离线协议栈 |
| 300 秒在线面板 | `networks-cellular` | 同一协议栈加原版 GPRS 插件 |
| 在线面板再加 `--pr13-bluetooth` | `networks-bluetooth` | UART6 接入 WCN3990，MCE 开启总开关、蜂窝与蓝牙 |

按镜像版本和两个载荷的实际摘要生成独立配对配置。沿用下文对应的离线回放或在线一次性命令及检查。在线验收仍须通过掉网和重新注册。只有最后一行能启用控制器。这几种模式均不启动 WLAN 驱动、WLAN 守护进程、DHCP 客户端或数据连接。

1. 原版 FIFO 传递 `DEVICE_LOCK_DONE`。Upstart 逐字节使用原版 `xsession/group-networks.conf`，依次请求启动 `bluetoothd`、`icd2`。即使任一启动命令失败，原版脚本仍会等待一秒后发出 `NETWORKS_STARTED`。独立观察任务记录事件时间，只读查询已有服务。网络组及两个服务在会话初次采样时须处于等待状态，关机后也须停止。
2. [任务定义](upstart.py)保留两个服务的停止条件、调度优先级、OOM 设置和重启上限。板级启动器承担原先由 Aegis 提供的身份切换，执行原版前台命令。Linux 蓝牙套接字需要初始网络命名空间。只有 `bluetoothd` 获得 NET_ADMIN 和 NET_RAW。原版 `icd2 -l2` 使用独立网络命名空间和可写的 RAM PID 文件。这次会话没有可供 N9 IDLETIMER 模块和 DHCP 脚本使用的数据接口。
3. 核对内外两套 PID 与实际加载的插件。事件到达和关机前各读一次，要求 BlueZ 的系统总线属主不变，ICD 的四个名称由同一进程持有，会话总线无同名服务，活动连接数为零，ContextKit 报告断开。检查原版 BlueZ 返回的适配器列表。实体版还要两次读到 `Powered` 为真，内核 HCI 两次均须确认已上电。仅收到事件不足以通过验收。

[BlueZ 4.91 的 HCI 枚举逻辑](https://github.com/bluez/bluez/blob/4.91/plugins/hciops.c#L2630-L2649)会对已上电设备直接执行初始化。对于刚配置的控制器，Linux 在自动关机等待期会把 HCI_UP 隐藏起来。实体版用蓝牙管理接口确认上电完成，再进入原版守护进程。此时蓝牙套接字、控制器和 D-Bus 对象均由实际的内核与 BlueZ 提供。

### 从 NETWORKS_STARTED 到 NETWORK_APPS_STARTED

普通离线和日常 RAM 桌面自动使用 `configured`。网络反馈回放和 300 秒在线诊断均可加 `--pr13-setup configured`。在线测试还支持 `fresh`、`cherry` 和 `tutorial`。都需要 `--pr13-upstart --pr13-networks DIR` 和匹配新镜像的配对配置。所有恢复点只存在于本次 RAM 会话。未启用首启流程的网络镜像保持原来的 FeedEngine 启动时机。

* 桌面组在 `mpi-animation` 后、输入法和 Home 之前请求 `mstartup PAR1=-prestart`。与其他作业一样，板级入口负责切换到用户身份（UID 1000），接替 Aegis。原版 `mstartup-checker` 读取当前语言、地区、时钟状态和确认文件。已配置回放为这个检查器在 RAM 中提供空的可读文件 `/var/mstartup/settings_accepted_by_user`，不写常驻系统。
* 收到 `NETWORKS_STARTED` 时，如果原版检查器确认无需向导，`xsession/ui-startup/start-suw` 发出 `MSTARTUP_DONE`。需要向导时则通过原版会话总线调用启动界面。无人操作的首启必须停在向导，不能发出完成事件或启动网络应用。PR1.3 将 `RESULT` 交给 `stopped` 监听作业。因此由监听作业执行带检查的原版退出脚本，要求正常退出、D-Bus 启动调用成功且存在用户确认文件。随 Xsession 停止未经确认的向导后，所有网络应用都应保持停止。
* 原版 Upstart 执行 `group-nw-apps` 的原始主体。独立会话没有 utmp，作业通过环境变量为原版 `runlevel` 命令提供当前运行级别。它启动 `msyncd` 和 `conndlgs`，等待一秒，再依次请求 `mission-control`、`feedengine`、`active-syncd`、`messageserver PAR1=0`、`applifed` 和 `ombengine`，再等待一秒发出 `NETWORK_APPS_STARTED`。原版允许任何一次启动失败，需独立检查作业状态、进程映射和总线归属。

[原版文件清单](../../core/pr13/first_use.py)锁定来源和摘要。仅该模式按新增可执行文件的精确字节数增加扩展包的解压上限。压缩传输上限、传输时限和启动镜像上限不变。在线首启镜像在观察面板期间提前通过 USB 传包，驱动仍等最后一次面板采样结束才启动。会话总线添加首启所需的服务名，系统总线允许持有 `com.nokia.icd_ui`。不增加数据连接、WLAN 设置、登录账户，也不发送消息。

| 作业 | 已配置但无账户时的证据 |
| --- | --- |
| `msyncd` | Upstart、原版可执行文件与会话总线的 PID 一致。 |
| `conndlgs` | Upstart 跟踪等待退出的 M invoker。其 booster 映射原版客户端，同时持有系统和会话总线名称。 |
| `mission-control` | PR1.3 启动器与日常版电话适配器都向会话总线请求同一服务，由总线启动一份原版服务进程。日常版在独立挂载命名空间中只读覆盖激活文件，仅为该进程加载 Cellular 标签适配器。电话适配器持续核对服务进程号。最终报告须确认加载该模块的进程同时持有 Mission Control 和 AccountManager 两个总线名称。 |
| `feedengine` | 会话检查点尚未出现。最终进程和会话总线名称均归属后启动的 Upstart 作业。 |
| `active-syncd` | 原版 `-D --check` 在未发现 ActiveSync 账户的分支退出，返回码为 5。保留 Upstart 的 `failed 5`，无账户测试只接受这一特定结果。 |
| `messageserver PAR1=0` | 原版 `qmftool -q` 判断无需启动。Upstart 按原作业定义把 255 视作正常退出。 |
| `applifed` | 原版脚本使用 Qt booster，检查它映射的程序及下面两条内存订阅。 |
| `ombengine` | 此测试要求正常退出并释放两个名称。尚未验证已登录账户的通知投递。 |

### 从 NETWORK_APPS_STARTED 到 BASE_BOOT_DONE

启用首启流程后，Home 在桌面作业调用前一直处于预启动状态。6T 不再在桌面组结束时提前激活 Home。显示桥允许原版飞行模式对话框和全屏向导先显示。离线回放仍需匹配标题、两个按钮和连续两次相同的 Cell UI 进程，才会点一次“否”。看到真实 SIM 提示条后才能开始 Home 验收。

| RAM 模式 | 初始条件 | 无人操作时应停留的位置 |
| --- | --- | --- |
| `fresh` | 无首启确认、Cherry 状态和教程标记 | 首启向导等待用户，尚未发出 `MSTARTUP_DONE`。 |
| `cherry` | 仅有首启确认文件 | 原版 Cherry 检查器允许启动 Ovi Startup，等待运营商和连接对话框都就绪后激活。 |
| `tutorial` | 已确认首启，Cherry 状态为已完成 | Cherry 跳过，原版 `swipe-tutorial` 占据前台。 |
| `configured` | 三个恢复点均已具备 | 激活 Home，三个前置事件到齐后释放启动器。 |

1. `group-load-launcher` 保留原版紧急状态判断、运行级别和发出 `LOAD_LAUNCHER_DONE` 的收尾逻辑。队列第七项 Tonegend 可能在动画结束后启动。仍须在 `VIDEO_END` 前检查 HAL 和锁屏插件。若 FIFO 回执早于会话快照，则要求播放器已退出、动画结束事件已触发且 Cell UI 启动任务已执行。最终快照再核对两个启动任务及 `DEVICE_LOCK_DONE`。网络应用启动后，原版 `start-operator` 启动 `operator-startup`。这版 PR1.3 有作业，没有可选的 `/usr/bin/operator-startup`。原版自己检查可执行文件并跳过命令，在 post-stop 发出 `OPERATOR_STARTUP_DONE`。
2. `cherryui` 在原版桌面组的预启动位置运行原版检查器。6T 用用户身份交接代替 Aegis 包装，交给 uid 1000 运行原版 `ovi-startup`。`start-cherry` 同时等待 `OPERATOR_STARTUP_DONE` 和原版连接对话框经 FIFO 发来的 `CONNDLGS_READY`。检查结果为否时可直接继续。结果为是时，要求激活成功、正常退出并写入状态。RAM 镜像没有激活短信发送程序，也未提供数据连接。
3. `CHERRYUI_DONE` 触发原版滑动教程作业。已有完成标记时，作业自行发出 `SWIPE_TUTORIAL_DONE`。没有标记时，由教程负责完成。`start-desktop` 在 pre-start 发起原版会话总线调用，保证切换用户时仍是 Upstart 的直接子进程。收到成功答复后，post-start 才能写入标记、发出 `DESKTOP_VISIBLE` 和 `desktop_visible` 信号。
4. 未修改的 `base-boot-done` 作业同时要求 `LOAD_LAUNCHER_DONE`、`DESKTOP_VISIBLE` 和 `NETWORK_APPS_STARTED`。它先发出系统总线信号 `base_boot_done`，再发出 `BASE_BOOT_DONE`。验收对照启动器原始 PID 核实唯一一次 `SIGUSR1` 送达。包括离线反馈回放在内，所有首启模式都只由该事件触发放行。

原版启动器在开机模式下暂不初始化缓存，重建 booster 时也不等待。进入 Home 后继续保持开机模式，便签虽在 256 毫秒内打开，Maliit 却没有映射键盘窗口。上一批随网络应用组完成退出开机模式后，原版待机队列中浏览器的启动请求又让便签等了 4.20 秒，超过原有 3.9 秒时限。降低 CPU 负载阈值没有解决排队问题，已撤销。

首启流程锁定 125 个原版文件，其中 40 个随可执行文件扩展包加载。17 张教程原图共 344,026 字节，沿用桌面资源包传输，原有摘要和路径保持不变。只有首启镜像允许这个额外目录。QML 保留在 RAM 盘内，继续遵守 60,500,000 字节的启动镜像上限。离线传感器检查从桌面标记出现时开始，保留五秒观察期，让合成器的两个方向角都可供核对。在线长时观察仍从会话开始。

已配置会话使用经过校验的私有绑定挂载。`nokia.conf` 仅省略预启动时会把取景窗口带到 Home 前面的 `camera-ui`。浏览器服务给原版 invoker 增加 `--respawn 0`，使下一枚 M booster 免去默认的 3 秒等待。已配置 Feedback 诊断仍要求严格按序派发两个服务、通话记录、Fenix、通讯录、日历、浏览器和用户打开的便签。

恢复 `com.nokia.Messaging` 也恢复了通话记录和 Fenix 之间优先级为 2 的信息预启动。在带 `pr13_local_actions` 的镜像里，该服务的 invoker 也使用零延迟，避免新增请求让后续 M booster 再等 3 秒。保留原版服务文件、程序、Fenix 参数和可见的信息入口。分开核对两个服务名、派发顺序与进程复用。早期专项在解锁附近观察到首个 Fenix 进程被信号 9 终止并重新派发，未确定发送者。继续检查额外派发，后续单独复查相机预启动。

设置回放中，`INIT_DONE` 可能早于最后一项预启动派发。一轮配对测试中，设置需要 booster 时浏览器仍在排队。点击后 3.81 秒设置才到前台，错过 2.65 秒的采样点。现在由[启动观察器](launch_check.h)在原版队列派发浏览器时发出标记。只有 Settings 在开始脚本前还需等这个条件。核对实际启动顺序和回放标记位置。派发缺失或迟到仍须保留失败记录，设置页画面仍必验。

在线观测等待当前首启步骤激活或收到启动器回执后，再执行受控掉网与重新注册。核对活动窗口与 X 焦点是否同属对应的原版进程。根窗口的共享图像句柄须与持有 `com.meego.core.MStatusBar` 的原版 Sysuid 返回值一致。应用遮挡状态栏时仍需核对原版蜂窝客户端和基带。仅已配置会话可验收 Home 的三次可见图标变化。

`libmemnotifyqt` 同时读取 `default.mn` 和 `applifed.mn`。固定内核使用 cgroup v2，没有 N9 的 v1 事件接口和独立的待机应用内存池。Qt booster 子进程仅在 RAM 中提供这两个控制入口。[适配层](memnotify.rs)每 500 毫秒采样一次 `MemTotal - MemAvailable`。两组均用整机数据，容量和用量统一以 KiB 表示以适配 32 位调用方。仅该库对系统容量做有符号校验时也使用同样的 KiB 单位。原版库计算 90% 和 85% 两个阈值。内核将控制管道的多次写入合并交付时，适配层只接受逐字节相同的重复订阅。适配层核对每组 eventfd 和传感器描述符，跨过阈值或退回时发出通知。阈值双向变化由主机测试，真机完成注册不能证明实际低内存时的表现。

### 从 BASE_BOOT_DONE 到 INIT_DONE

普通 RAM 桌面和启用 `--pr13-setup` 的诊断都由 `BASE_BOOT_DONE` 分别放行应用启动器、触发最后一个应用组。后续两个完成事件都由原版任务发出，屏幕观察服务不再重复发送。

1. `xsession/group-ext-apps` 保留原版脚本，检查运行级别、等待 3 秒、枚举 `/etc/init/apps/`，再执行 `exec /etc/init/xsession/load-launcher.sh 0 1 apps …`。此版 PR1.3 的原始目录为空。选取时核对目录模式与内容，验收时要求活动作业树中的同名目录只读且为空。主机用两个临时作业名和可控负载数据执行相同脚本，记录启动请求。两个测试作业均不进入镜像。
2. 加载器失败时，应用组的 post-stop 也会发出 `EXT_APPS_STARTED`，因此另查 Upstart 的正常退出结果。随后 `xsession/init-done` 在系统总线上发送 `com.nokia.startup.signal.init_done`，发出 `INIT_DONE`，记录事件并更新启动计数。启动观察进程在原版信号路径上读取唯一一个 32 位有符号整数。验收要求运行级别为 2、事件顺序正确、计数匹配且最终作业状态正确。启动器无需等候此信号。
3. 每个 RAM 镜像初始均无启动计数文件，即使已有用户设置标记也一样。`startup` 触发 `sysconfig-early` 的计数段，记一次启动并创建 `/var/run/first-boot`。原版 `group-desktop` 在此分支等待 5 秒，后续普通启动只等 1 秒。欢迎信号分别按 10 至 12 秒或 6 至 8 秒的窗口检查，均不含上界。影片和总播放时限不变。`group-mce` 在 MCE 前启动 `sysconfig-late` 的启动标识生成段。完成时要求只记一次完成、本地标识一致且首启标记已移除。报告只保留比对结果。
4. 设备、熵源、FIFO 与 CPU 调频仍由板级管理。略去 N9 的 `rcS`、sysctl、软件包更新、额外版本记录和调频写入。计数及标识只保存在 RAM 中。向导、Cherry 或教程仍在等待时，计数必须保持未完成，不能出现末段事件或信号回执。

在线显示观测器启动时读取首启标记，原版多等待的 4 秒与 Home 的 20 秒超时预算分开计算。影片、应用队列、用户输入和面板会话保持各自的计时方式。首启模式在收到原版欢迎信号后的首次轮询中检查一次 HAL 客户端和锁屏插件。两项都必须在完整会话快照和 `VIDEO_END` 之前就绪。如果等队列中所有进程都启动再检查，结果就会受影片剩余时长影响。

### 原版蜂窝状态与设备锁界面

上一批只启动两个界面服务，`celluid` 的 Qt 单次定时器在 10,000 毫秒后触发 `QueryManager::startResponseTimeout()`。本批恢复提供状态的用户空间服务。保留原版 `csd.sh` 的配置读取、插件枚举和 `-z` 命令，按原版默认值启用 SIM1 和 CSNet。由 Upstart 设置 OOM 优先级，在 RAM 中管理 PID 文件，略去脚本中的第二次 OOM 写入和 N9 基带复位分支。SSC 使用原版前台参数 `--no-info -f`。两者各自进入独立网络命名空间，随后以 UID 1000 运行。CSD 保留 `expect stop`。300 秒内的重启上限保持原值，CSD 为 10 次，SSC 为 3 次。两者随 `core_shutdown` 停止。

| 离线观察点 | 会话开始和退出前均须满足 |
| --- | --- |
| CSD | SIM 服务名归属原版 CSD。两个插件均已映射。`GetSIMStatus` 返回原版 `ModemNotReady`。无 Phonet 连接时未观察到 CSNet 注册总线名。 |
| SSC | `com.nokia.SSC.Modem`、`com.nokia.phone.SSC` 归属同一个 sscd。调制解调器状态为 `Starting`，电源和 Phonet 状态均为 `None`。 |
| MCE | 原版 `libradiostates.so` 已映射。六项默认值均关闭，`get_radio_states` 返回 0。 |

系统总线增加六个名称注册和四项只读调用，禁止修改无线状态。检查时关闭 D-Bus 自动激活。此路径没有启动实体基带，没有读取 SIM 身份，也没有模拟无卡或 PIN 完成事件。以上状态只说明原版服务能反映当前离线环境。

在中文飞行模式隔离专项中，[测试输入](ui_check.h)核对原版 Cell UI 窗口及其进程。[Rust](scanout/offline.rs) 连续两次匹配提示字形轮廓和两个按钮的原始像素后，回放只点击一次“否”。确认原版“SIM 卡有问题”横幅后才进入桌面回放。保留原有 6 秒桌面等待上限、整轮截止时间和像素检查。横幅反映本次离线状态，不能据此判断实体 SIM 卡是否故障。

原版 `liblockui.so` 引用的 `LockWindow::setOrientationAngle(M::OrientationAngle)` 在锁定的零售卷中没有对应导出。Qt 元调用把同一窗口指针和角度传给这个槽。[ARM32 绑定](lock-orientation.c)只把两个参数转给原版 `MWindow` 的同名方法。设备锁服务单独预加载此绑定，原版插件仍按需加载。镜像校验检查强引用与导出，另一个普通用户进程通过 [Qt 4](bus-check.cpp) 立即解析全部符号、实例化 `LockUIPlugin` 并核对接口。临时用户目录未设置锁码，不触发锁码界面。sysuid 锁屏回放覆盖另一组件。

### 实体基带与原版 SIM1 插件

在单独的 7.3.9 [射频在线诊断](hardware.zh-CN.md#直接请求射频在线)中使用 `--pr13-upstart --wcn-739 online --session-seconds 300 --chinese`。显式指定诊断用无线内核包。配对配置绑定两份镜像摘要、`upstart="hal-cellular"`、`wcn739="online"` 和 `wifi_calibration_readonly=true`。使用一次性的 `--wcn-online-once`。此路径直接启动，不使用独立的未上电预检镜像、离线回放参数、脚本输入或整屏截图。保留机型、配对、电池、双槽、USB、硬件状态和一次性上电检查。诊断可能注册到运营商网络。全程保持数据接口关闭，不启用 WLAN、通话、短信或 IMS 数据承载。 **此专用镜像会主动中断一次蜂窝注册。** 旧的 `hal-online`、`hal-network` 配置仅供核验对应旧镜像和记录。

1. 原版 `group-hal` 在 PulseAudio 之后依次启动 `csd` 和 `sscd`，后两者各自保留隔离的网络命名空间。`group-mce` 与桌面任务沿用原有事件。MCE 把总开关和蜂窝策略保存在 RAM 的 `/var/lib/mce`，回读为 3。只有硬件服务控制基带。
2. 硬件服务在开机音频空闲时请求上电，与原版桌面启动并行。冷启动时 IMSA 可能稍后才出现，保留同一次服务查询，仍受原有 5 秒期限约束。主卡选择和在线请求完成后，[Rust 观察器](baseband/serving.rs)立即读取 DMS 模式、UIM 主卡和 NAS 注册状态。LTE 已注册时加读信号，整组共用 5 秒期限。稳定时每 10 秒轮询，首次搜网和射频切换期间缩短间隔。仅在射频在线、主卡就绪、已注册且至少一个域附着时发布本地或漫游注册。
3. 每组完整样本原子替换 RAM 中的 `/run/csd-uim`。13 字节包含单调时钟、模式、主卡状态、注册类型、格数和 RSSI。沿用 [6T 的 LTE RSRP 分档](baseband/signal.rs)。不传递用户标识、运营商代码、位置或 PIN。写入端出错时撤回样本。两个 [Rust 读取端](uim/lib.rs)每 250 毫秒检查一次，16 秒即过期。最后一组保留到退出前的回读，重启后随 RAM 文件系统清除。
4. CSD 仅在加载 SIM1 和 CSNet 时去掉 `RTLD_DEEPBIND`。原版 SIM1 沿用路由和回调，应答 `GetSIMStatus`。此前 libisi 无法打开 N9 Phonet 套接字，CSNet 在注册对象前就停止初始化。现在仅在 `isi_csnet_init` 内，[ARM32 绑定](uim.c)把当前线程的 Phonet 套接字创建和绑定接到本地数据报套接字，让 libisi 安装原有监听。驱动通过原版 libcsnet 注册通知和服务状态回调传递变化，插件自行持有总线名、发布属性和信号，只提供有测量依据的状态。 通过原版信号强度回调传入格数对应的百分比和有符号 RSSI。原版 `CSNet.context` 提供 ContextKit 注册、服务及信号格属性。
5. 仅锁定版本的 `sscd` 加载 `libfajita-ssc.so`。驱动在 `isi_poll` 限制等待时间，在原有 ISI 线程调用电源、基带、SIM 和网络状态发布函数及变化分发函数。这些函数是固定地址 ARM 可执行文件的内部接口。[镜像验证](upstart.py)核对原版二进制摘要和[驱动符号](toolchain.py)。SSC 的 Phonet 链路仍为 `None`，未实现 N9 的电源指令和完整 ISI 协议。
6. [只读观察器](bus-check.cpp)在 `VIDEO_END` 前核对原版 SIM1、SSC、CSNet、MCE、Qt 蜂窝接口和 ContextKit。保留原版 FIFO、两次启动调用及设备锁事件，不注入解锁或跳过 SIM 检查。每次均须首次调用成功，在 10 秒内收到 `DEVICE_LOCK_DONE`。核对同一组服务进程在桌面、掉网、恢复、约 120 和 200 秒、退出前的回读与最新样本。按 USB 实收时间检查时效，保留九份任务快照和 128 KiB 报告上限。
7. 原版桌面已注册后，诊断通过 DMS Set Operating Mode 请求一次低功耗（1），至少 6 秒后请求一次在线（0）。不重试，不重启基带。分别核对 NAS 脱网和重新注册、主卡保持就绪、D-Bus、Qt 客户端和状态栏。仅对 X 中 20 × 20 的天线区域计算摘要，逐像素对应锁定的 Blanco 信号格或无网络素材。三次取样后才打开设置，随后检查合成器换帧。

### OHM、时钟与按键

构建器按[锁定的摘要](../../core/pr13/upstart.py)逐一核对原版任务。四个任务均保留原版停止条件、OOM 调整和 300 秒内最多重启 3 次的限制。RAM 会话省去 Aegis 初始化和整机重启。任务适配程序直接执行原版程序，板级不再重复启动。四个任务都不接收板级日志或设备描述符。板级从原版 init 的子进程快照读取实际 PID。

- `ohmd` 由 `group-mce` 在 MCE 之后、传感器服务之前启动，保留 `TZ=twilightzone`、`oom -10`、`--no-daemon` 与 `stop on stopping dbus`。保留原版 `UPSTART_JOB_RESPAWNED` 标志，让 `libohm_upstart.so` 区分首次启动和崩溃重启。桌面启动前核对原版插件、`org.freedesktop.ohm` 属主和 `initctl status ohmd` 三者对应同一进程。原版 `ohm-session-agent` 仍由 `GROUP_DESKTOP_DONE` 之后的加载队列启动。要求同一守护进程加载资源和媒体插件，持有系统总线上的 `org.maemo.resource.manager` 和会话总线上的 `org.maemo.Playback.Manager`。沿用现有的离线插件范围。
- `timed` 在主题服务之前启动。先核对可执行文件和开机时准备的 RAM 缓存，沿用[时钟适配](time-device.c)，再比对 `com.nokia.time` 属主、主进程和两项库映射。回放略过 N9 产品查询和调试开关。
- `policy-cfd` 在主题服务之后启动。按原版参数执行 `pcfd -c /etc/pcfd.conf`，沿用已有的离线配置并在系统总线上核对 `com.nokia.policy.pcfd`。上下文服务随会话停止。
- `qmkeyd` 在 sysuid 之后启动。[输入适配](sysuid.h)在内部私有的 `/dev/input` 创建 FIFO。音量扩展订阅后，核对原版 `qmkeyd2` 实际打开的文件与 FIFO 指向同一 inode。回放与物理按键隔离。qmkeyd 和 timed 均在 `core_shutdown` 时停止。

### OHM 的冷启动事件

首次启动的 `ohm-running` 来自原版 OHM 插件。原版 `runlevel-switch` 只在已有会话切回运行级别 2 时补发。离线 RAM 中，原版 init 启动时还没有系统总线。以 UID 1000 运行的 `initctl` 通过系统总线查找 `com.ubuntu.Upstart`，该名称没有属主。

[GLib 适配层](ohm-event.c)仅加载到首次启动的 `ohmd`，匹配插件原有的异步 `/sbin/initctl emit ohm-running` 调用，其他调用转回原库。板级在启动 `group-mce` 前创建一次性 Unix 套接字，核对内核提供的 PID、UID 和 GID 与原版任务进程一致。通道不接受命令参数。Rust 调用原版 `initctl`，经私有通道用 `--no-wait` 异步发出同一事件，确认执行成功后返回实际子进程 PID。缺少插件请求或对端不匹配都终止本轮。原版任务交接前后和播放器轮询期间都检查请求。即使回执丢失，也不能把同一请求发第二次。OHM 仍以普通用户运行。`mwelcome` 仍须同时等到三个条件。

### 原有 QmKeys 客户端重连

原版 sysuid 中的音量扩展、状态菜单和锁屏使用 `libqmsystem2`。每个 `QmKeysPrivate` 都会创建 `QLocalSocket` 连接 `/tmp/qmkeyd`，监听 `readyRead`，没有断线重连处理。只有这条 Upstart 路径中的 sysuid 加载 [Qt 4 适配层](qmkeys.cpp)，同时匹配父对象类型和套接字路径，复用原套接字及原版连接方法。C++ 负责 Qt 信号和定时器 ABI、Linux 对端身份读取。套接字销毁时撤销待执行操作。[Rust](qmkeys/lib.rs) 在断线后从 25 毫秒起退避到 200 毫秒，最多尝试 16 次。连接中、关闭中都等待，连接成功就停止轮询。适配层不解码按键。

服务恢复诊断等显示桥正常退出，再通过进程描述符依次终止 timed、pcfd、qmkeyd2 和 ohmd。每次只允许目标进程换 PID，核对父进程、两层 PID、运行身份、模块、原版任务状态和总线名属主。OHM 恢复时每隔 200 毫秒查询一次 `NameHasOwner`，最多 26 次，等待原会话代理重新发布会话。随后单独核对三个总线名均由新的守护进程持有。板级不代发 `NewSession`。

仅诊断版本在 qmkeyd2 退出前模拟一次音量减按下和释放，换进程后再模拟一次音量加。两次都核对隔离 FIFO 和原版读取进程。适配层仅统计 `keyEvent` 通知，不读取参数。要求前后均为同一 sysuid 进程内的三个原有订阅对象，每个对象各收到两次通知，对端分别匹配新旧进程。没有测试客户端连接服务套接字。这里验证的是原版库中的事件送达，未测实体按键、扬声器音量变化或长时间中断后的恢复。

### 重建图形通道

[板级适配](desktop_recovery.h)为 mcompositor 和输入法保留仅 root 可连接的监听套接字和进程描述符。其余任务交接后关闭监听。[Rust 观察器](upstart/lib.rs)等待旧属主退出，再比对新连接的对端、内核内外两套 PID 和原版 `initctl status` 确认的主进程。只允许相关任务换进程。输入法单独崩溃时更新日志和 PID 记录。

PR1.3 收到 `stopping xsession/mcompositor` 后停止输入法。只有合成器重启时才会执行原版 `UPSTART_JOB_RESPAWNED` 分支，发出 `mcompositor-restarted`，由此重新启动输入法。板级核对事件发送者 PID 并接收两个新客户端。旧渲染进程退出且 Xorg 通道空闲后，结束第一段 GL 日志，重新创建私有套接字对、锁定大小的共享内存、渲染描述符和 GPU 工作进程。Xorg、扫描输出通道、Home 和应用 GPU 服务保持运行。若仍有未完成的画面传输，或其他受管任务更换属主，检查失败。

恢复诊断等待启动影片成功结束，用核验过的进程描述符先单独终止输入法，再终止合成器。仅诊断镜像包含这两次故障注入。键盘回放通过独立就绪标记等待新客户端取得总线名称，音频排空仍以播放器实际结束为准。验收要求新输入法提供键盘窗口，原版插件与 Nokia Swipe 已加载，两种纹理深度均覆盖，替换后的渲染进程单独达到完整回放的换帧门槛。普通回放仍拒绝意外重启。

[Rust 观察代码](upstart/lib.rs)检查进程号映射、父进程、两条总线的参数、会话地址发布、输入设备编号、心跳对端、描述符数量、任务身份和就绪状态。[C 绑定](upstart.h)负责命名空间、设备节点、挂载、描述符和进程调用。套接字报文布局、控制组写入和各程序的 `exec` 参数涉及 Linux `SCM_RIGHTS` 接口及现有 C 启动函数持有的进程内句柄，继续与这些函数放在一起。主机把进程号与 `initctl`、进程映射、总线属主及原有应用检查交叉验证。RAM 中两条总线的自动重启均限制为 300 秒内三次。保留 MCE 和 sensord 的原版重启限制，DSME 沿用原版无自动重启的配置。移除故障时重启整机的指令。Aegis、电池启动链、刷写检查和完整 X 会话前置条件仍需单独处理。

结束时，`stop xomap` 产生 `stopping xomap`，触发 `xsession` 停止，依次停止会话任务，移除三个总线发布文件。随后 `core_shutdown` 停止 `group-x`、GConf 和 sensord，`dsme_shutdown` 停止 DSME 和系统总线，后者通过 `stopping dbus` 停止 MCE 和 OHM。要求全部 40 个任务（反馈回放为 43 个）回到等待状态，受管服务进程全部退出。

## 构建和验收

实体基带会话按上文[在线诊断说明](#实体基带与原版-sim1-插件)构建和启动。下表仅用于离线回放。

使用[已配对 6T 的流程](README.zh-CN.md)，在离线 7.3.9 中文桌面构建命令中加入以下一组参数。每个实验使用新目录。媒体回放还要准备[第二阶段的完整只读载荷](pr13-layer.zh-CN.md)。

| 目的 | 追加参数 |
| --- | --- |
| 键盘、文字输入和合成阴影 | `--offline --replay-739 keyboard --pr13-upstart` |
| 输入法单独崩溃及合成器崩溃后的键盘回放 | `--offline --replay-739 keyboard --pr13-upstart --pr13-graphics-recovery` |
| 键盘回放后逐个终止并检查四个服务，验证按键送达 | `--offline --replay-739 keyboard --pr13-upstart --pr13-policy-recovery` |
| 通知音、通知和键盘振动 | `--offline --replay-739 feedback --pr13-upstart` |
| 本地联系人、通信历史和故障恢复 | `--offline --replay-739 history --pr13-upstart` |
| 图库、音频、播放列表 | `--offline --replay-739 media --pr13-layer "$PRIVATE/retail.z" --pr13-upstart` |

先用 `verify.py "$RUN" --rootfs "$ROOTFS" --check-shader` 核对原件和镜像。为每个已核验的镜像新建私有配对配置，保留机型、USB 身份与双槽预期，绑定本次镜像和扩展包摘要，设 `ui_check` 为 `true`，普通回放的 `upstart` 设为 `"hal"`，图形恢复设为 `"hal-graphics"`，服务恢复设为 `"hal-recovery"`。上一批保留 `"cell"`、`"cell-graphics"` 和 `"cell-recovery"`。此前的 FIFO 版本依次使用 `"fifo"`、`"fifo-graphics"` 和 `"fifo-recovery"`。保留的 OHM 版本使用 `"ohm"`、`"ohm-graphics"` 和 `"ohm-recovery"`。更早的策略版本依次使用 `"policy"`、`"recovery"` 和 `"policy-recovery"`。媒体回放另设 `pr13_sha256`。上一批桌面服务版本使用 `"shell"`。此前 17、13 和 8 服务版本分别使用 `"desktop"`、`"system"` 和 `true`，各代配置不能互换。执行配对预检，按 `--ui-check-once` 启动一次。返回后在前述验证命令上加 `--capture "$RUN/status" --require-hardware --probe "$PROBE"`，按实际回放选 `keyboard`、`feedback`、`media` 或 `history`。单独核对配对返回记录和双槽。恢复默认路径时直接选择已有普通离线镜像和对应配置。

[接收端](receiver.py)和[离线校验器](verify.py)按 [init](init.c) 对应版本的缓冲区接收报告。系统服务版、桌面版、`shell`、`policy`、`ohm`、`fifo`、`cell`、`hal` 及其恢复诊断版本为任务快照预留 64 KiB。最早的 8 服务版保持 48 KiB。所有版本都为结束空字符保留一个字节，必须收到完整退出记录。

验收要求九次 `initctl list`。启动前、系统总线与 GConf 启动后、会话总线启动后、Xorg 启动后、DSME 启动后、模式组与蜂窝服务组启动后、桌面和加载队列启动后、回放结束和停止后，常驻服务数应依次为 0、2、3、4、5、10、29、29、0。反馈回放两次完整快照均应为 32 个。Home 预启动时另外用 `initctl status` 核对播放器，最终快照要求播放器已退出。

仅历史回放在界面回放和合成记录写入进程正常退出后测试剪贴板异常退出。通过内核进程描述符限定到本轮剪贴板实例。图形恢复诊断另外注入上文所列的两次故障。六项回放最后均须正常停止。所有过程均限临时 RAM。

历史回放中的 [Phone 启动兼容层](launcher-compat.c)需要读取允许核心的算力信息。[挂载适配](upstart.h)只把内核的 8 个 `cpu_capacity` 文件以只读方式挂入内部 `/sys`，启动原版 init 前关闭目录描述符。沿用原有的[单核选择算法](render_cores.h)，按板级实测的高性能核心集合复核线程亲和性。每次返回 Home 时记录窗口遍历结果和对原窗口的单次 X 查询。最小化、关闭、再次最小化须分别测得已映射、未映射、已映射。另用 X 事件确认同一窗口在下滑与重开请求之间取消映射，重开后恢复映射。保留原进程和手势检查。

## 诊断记录

- 首轮把服务就绪检查串在动画轮询前，欢迎动画延迟 10,356 ms。等待服务时继续轮询原版 MProgressIndicator，保留 6,000 至 8,000 ms 的原有窗口（不含上限）。有一次首帧缺少显示匹配，仍按失败保留。把慢速服务观察移到现有显示与进程检查之后再验证。
- 独立网络命名空间使桌面看不到 SmartSearch 的监听器。共享离线网络命名空间后监听恢复，索引仍为空。文件扫描器反复写入并查找应用目录，回放结束仍没有首次扫描和语言标记。保留独立的受限 `/dev`，仅把两侧的 `/dev/shm` 接到同一块易失存储，随后两个标记和索引均正常生成。未切换 Tracker 后端或修改原程序。诊断时扫描器也报告过 HAL 初始化失败，未据此认定 HAL 已完整恢复。
- 显示进程退出和结束记录可能乱序。历史回放依据最终 Home 帧、桥进程和记录写入进程的真实退出状态开始故障检查。主机仍单独要求结束记录成功。
- 第二阶段的只读卷晚于系统总线挂载。媒体实验仅在外层将 `/usr`、`/etc` 设为共享挂载点，内部以单向传播接收文件绑定。逐项核对文件系统、inode、非空内容和只读标记，内部任务配置和设备挂载不会反向传播。

### 系统服务交接诊断

- 同步发送运行级别时，另一项启动条件仍在等待，控制请求超时。运行级别和模式事件改用 `--no-wait`，再用原版 `initctl` 核对任务组。另一次提前返回时，会话总线进程已经存在，但还在执行 `post-start`。现在等到任务组进入 `start/running`，再读取发布的地址。
- 只给 sensord 板级别名时，Qt 传感器检查在启动加速度计时失败。消息回放打开横屏新建消息页，未收到已读通知。提供编号匹配的 evdev 节点和轮询属性后，桌面恢复 270°，原版消息从未读转为已读。触点与阈值未改。
- 另一轮历史回放完成了界面操作，但服务检查未通过。采样停止时，加载脚本刚启动文件索引，FeedEngine 也在运行。退出前 13 个服务属主均已就位。一次扫描可能跨过 fork 或 exec。现在在既有轮询次数内整次丢弃不一致的采样。清单不全、持续重复或父进程不符仍会判为失败。

### 桌面交接诊断

首轮键盘回放已进入 Home，17 个服务的父子关系也正确。原版 `-use-self-composition` 让输入法在此 X 服务器上使用 24 位窗口，未通过原版键盘阴影检查。仅去掉该参数，保留 `-remote-theme` 和 6T 的光栅参数，让原版 mcompositor 混合 32 位窗口。保留失败记录和原有像素基准。

首轮通信历史收齐 22 帧，主机却拒收最终报告。已保存的 44,020 字节前段仍未通过会话清理检查。镜像为报告预留了 64 KiB，主机却套用了普通回放的 48 KiB 上限。用新镜像和独立的配对请求取得完整的 51,121 字节报告。用同一份数据离线复现，原设置在 48 KiB 上限下拒收，匹配设备的 64 KiB 设置接收成功。原失败记录单独保留。画面、时序和服务检查均未放宽。

### 策略任务与图形恢复诊断

保留以下真机失败记录，均已核对配对返回和双槽。后续验证使用新镜像和一次性请求。

1. 合成器已换成新进程，原版 `initctl list` 却显示输入法处于 `stop/waiting`。最早的任务投影只保留了输入法随合成器停止的条件，漏掉了重启事件的发送和接收。恢复原版条件后，输入法可以单独重启，也能随合成器一起更换进程。联动重启时只允许这两个服务换进程，其余受管服务的属主必须保持不变。
2. 恢复后的键盘画面正确，但等待总线名称推迟了 `mpi-done`，音频记录了一次中断。改用独立的 `graphics-ready` 控制诊断回放，保留原有的音频排空和零中断要求。
3. 换帧序号由每个合成器进程独立计数，旧进程的序号停在 7，新进程从 1 开始。校验器现在只在已核验的图形恢复诊断中要求一次这样的重新计数。它必须发生在首个回放动作之前，两段各自连续，时间不倒退，数量与对应 GPU 日志匹配。离线复核继续发现 DMA 发布计数停在 7，合成提交为 0。桥接进程已接走光栅缓冲区，适配层因此漏传了仍然有效的 Xorg 发布套接字。修复后单独检查套接字的空闲状态，再传给新渲染进程。保留合成和光栅两种 DMA 来源的像素核验，并检查发布数量覆盖两段 GPU 日志的换帧下限。
4. 通信历史有三轮在下滑关闭 Phone 后仍测得窗口已映射。X 跟踪在 Home 回到前台后分别过了 9.536、9.140 和 8.439 毫秒才记录取消映射。第三次直接向 Xorg 查询，证实当时窗口确实可见于窗口树。三轮均保留为失败，不延时重测。启动兼容层在内部私有的 `/sys` 看不到 CPU 算力数据，原有单核规则回退到了核心 0。
5. 首次服务恢复诊断中，Upstart 已重新启动三个进程。换进程后 500 毫秒，qmkeyd2 没有打开输入节点。核对原版新连接处理路径后，当时增加了一次空连接测试，保留实际输入 inode 校验。

### OHM 与按键恢复诊断

保留以下七次失败及其返回记录。每次手机都回到配对的引导程序，双槽状态不变。改动后使用新镜像和单次请求。

1. 首轮中原有三个按键订阅都恢复了。OHM 换进程 500 毫秒后，两个系统总线名已恢复，会话总线上的播放管理尚无属主。改用有上限的被动查询，再核对真实属主。
2. 第二轮中，屏幕服务先退出，显示桥的正常退出记录稍后才到，未执行故障注入。现在与历史回放共用最多 200 毫秒的退出等待，仍要求显示桥正常退出。该轮旧镜像与改动后代码的重建结果不同，单独保留。
3. 板级核对总线名后主动发出 `ohm-running` 的试验版通过了服务、图形和媒体回放。核查原版插件后取消这条路径，试验版结果不计入下表。接入原版插件后的首次回放及随后的日志诊断都没收到欢迎信号。诊断确认插件已请求发送事件，原版客户端在系统总线上找不到 `com.ubuntu.Upstart`。最终版本不启用诊断日志。
4. 同步等待插件会卡住桌面启动。该轮原版 init 已启动八个早期服务，未返回图像。改为启动桌面时异步接收请求，最迟在原有欢迎检查时等待 1,200 毫秒。核对原版信号回执，保留原来的动画时间窗口。
5. 接入插件并异步接收后，首次完整卷回放多派发了一次图库启动请求。第二个进程拥有总线名并显示两张照片。相同代码的一次独立回放通过。未确认第一个进程未取得服务名的原因，保留单次冷启动的验收规则。
6. 反馈回放中，首次检查插件请求已晚至 Home 进程交接。对端身份匹配，但回执失败，欢迎信号缺失。修正后在各个桌面任务交接前后都非阻塞检查请求，并由 Rust 记录发送结果。任何回执失败都禁止重发。原有 3 秒套接字超时、欢迎信号时限和动画检查不变。

## 2026 年 12 月 30 日 6T 真机音频任务验收

中文日常 RAM 镜像保留了 `c11fbf3` 的全部 9,862 条原版输入记录，新增 36 项[锁定音频输入](../../core/pr13/audio.py)。原版同名任务从 72 个增至 74 个，NGFD 插件从 5 个增至 10 个，MCE 模块从 8 个增至 9 个。22 个通知音和情景模式资源为日常版增加 2,163,744 字节的解包预算，USB 传输和常驻分区内单个系统包的上限不变。日常版仅做离线核验。

| 7.3.9 离线临时启动 | 画面 / 回读 | 返回耗时 | 核验内容 |
| --- | ---: | ---: | --- |
| 已配置的反馈回放 | 8 / 14 | 94 秒 | 到达 `INIT_DONE`，98 项任务停止，两次 NGF 调用均有回执，`warning_snd` 期间新增 7,168 帧 48 kHz PCM，无断流 |
| 策略服务恢复 | 8 / 14 | 94 秒 | 最终快照的音频服务属主与会话快照一致，随后 4 个服务重启，3 个按键客户端重连 |
| 只读原版分层媒体 | 15 / 21 | 235 秒 | 通过 3 个原版处理程序完成 5 次调用，含播放列表两项按序播放 |
| USB Power 演练 | 28 / 34 | 195 秒 | 到达 `INIT_DONE`，验证锁屏长按、3 项预览和原版关机标志 |

首次反馈验收假定会话快照总是早于 `VIDEO_END`。联合核对 FIFO、播放器退出及 Cell UI 任务状态后，同一份采集通过离线复验。首次策略恢复采集确实晚于规定时间检查 HAL，保留失败记录。所有配置现均在欢迎事件后立即检查 HAL 和锁屏插件。修正后的策略恢复镜像通过真机验收。四份通过的镜像均能逐字节复现，五次启动返回时双槽状态均未改变。

以上为 L3 服务专项证据。尚未覆盖 L4、人工听感和振感、无线启动、真实通话、耳机切换和 PulseAudio 崩溃后的恢复。

## 2026 年 12 月 30 日 6T 真机启动末段验收

以下 Linux 7.3.9 临时 RAM 专项接续下方桌面启动验收。两段耗时均从实际收到 `BASE_BOOT_DONE` 起算，分辨率为 10 毫秒。两轮已配置会话均在该事件后 10 毫秒请求启动器进入正常模式。

| 会话 | `EXT_APPS_STARTED` | `INIT_DONE` | 独立核验结果 |
| --- | ---: | ---: | --- |
| 已配置，离线反馈 | +3,040 毫秒 | +3,050 毫秒 | 加载器正常退出，系统总线信号携带运行级别 2，启动只记一次完成。8 次启动器请求均通过。手机 92 秒返回。 |
| 已配置，在线 | +3,040 毫秒 | +3,060 毫秒 | 加载器、信号与计数一致。蓝牙控制器已上电，ICD2 保持空闲。38 个基带样本覆盖受控掉网和重新注册，客户端和可见状态栏图标从 5 格降至 0 格，再恢复至 5 格。自对应请求起，掉网耗时 838 毫秒，重新注册耗时 2,284 毫秒。手机 346 秒返回。 |
| 全新用户，在线 | 未触发 | 未触发 | 原版向导持有焦点，未生成用户确认标记。手机 345 秒返回。 |
| Cherry，在线 | 未触发 | 未触发 | Ovi Startup 持有焦点。手机 347 秒返回。 |
| 教程，在线 | 未触发 | 未触发 | 滑动教程持有焦点。手机 344 秒返回。 |

三轮待操作会话中，掉网和恢复时都由相应的原版应用持有焦点。基带和蜂窝客户端均报告掉网与恢复。被遮挡的图标不计为可见更新。启动器未放行，完成次数为零，未收到最终 D-Bus 信号。五轮通过的会话都停止了 96 个作业，返回后双槽状态不变，未报告内核错误。

另存四次早期结果。首次离线采集在主机按原版首启等待分支校验后通过复核。首次在线启动在网络应用组启动时触发 Home 超时。第二次在线虽到达 `INIT_DONE`，首次基带与锁屏插件检查却晚于 `VIDEO_END`，保留为失败。最终镜像在欢迎影片播放期间、会话快照之前完成这两项检查。向导首轮末包在 338,846 毫秒到达，超过 338,000 毫秒上限，记为失败。另建镜像单独复测，末包在 331,513 毫秒到达，时限不变。末包延迟的原因尚未确认。原版目录未附带第三方作业，非空队列只在主机验证。本批范围为显式启用的首启模式，未覆盖完整 L4、人工交互、真机非空队列或跨次启动持久化。

## 2026 年 12 月 30 日 6T 真机桌面启动验收

以下是接续下方首启批次的 Linux 7.3.9 临时 RAM 专项。带加号的时间以 `NETWORK_APPS_STARTED` 为起点，时间戳分辨率为 10 毫秒。启动器时间记录发送请求，另用 pidfd 回执核对信号确实送达同一进程。

| 会话 | 实测结果 |
| --- | --- |
| 已配置，离线反馈 | 运营商 +30 毫秒，Cherry +50 毫秒，教程 +70 毫秒，`DESKTOP_VISIBLE` +100 毫秒，`BASE_BOOT_DONE` +120 毫秒，启动器请求 +130 毫秒。两次亮度刷新均有内容，8 张画面和 14 次回读通过。便签 1257 毫秒进入前台，手机 90 秒返回。 |
| 已配置，在线 | 运营商 +30 毫秒，Cherry +50 毫秒，教程 +70 毫秒，`DESKTOP_VISIBLE` +110 毫秒，`BASE_BOOT_DONE` 和启动器请求 +130 毫秒。Home 可见图标、两条状态栏图像和原版蜂窝客户端一起从 4 格降至 0 格、再恢复至 5 格。基带在切换后 834 毫秒报告掉网，恢复指令后 2166 毫秒报告重新注册。 |
| 全新首启 | `NETWORKS_STARTED` 后 20 毫秒，`mstartup` 首次激活调用完成。向导持有焦点，Cherry 保持预启动。未发出 `MSTARTUP_DONE`，网络应用组未启动。 |
| Cherry | 原版检查器返回 `yes`。运营商作业在 +30 毫秒时结束，连接对话框此前已经就绪。首次激活调用在 +50 毫秒时成功返回。Ovi Startup 持续持有焦点，没有发出 `CHERRYUI_DONE`，也没有启动教程。 |
| 滑动教程 | 原版检查器决定跳过 Cherry。应用组完成 50 毫秒后收到 `CHERRYUI_DONE`。Upstart、`com.nokia.swipe-tutorial`、QtDeclarative 进程和 854 × 480 前台窗口归属一致。教程停留在前台，没有发出 `SWIPE_TUTORIAL_DONE`。 |

各在线会话持续 301 至 302 秒，蓝牙控制器保持上电，ICD2 保持断开。首启界面遮住状态栏时，核对隐藏的两条图像仍与最初注册时的信号一致，遮挡区域为纯黑。只有 Home 会话计入三次可见图标验收。五次会话都正常停止了 88 个作业，通过原文件和硬件检查，返回后两个槽位均未变化。

保留失败记录。撤掉提前激活 Home 的调用后，离线回放起初还在等 Cell UI 下方出现桌面。随后多出的一层 shell 使用户身份交接无法通过直接子进程检查。修正后，系统总线又拒绝了原版 root 作业发信。教程在获得确切的会话总线名称 `com.nokia.swipe-tutorial` 之前未能映射窗口。离线短时传感器检查和桌面刷新也曾在 Home 提供方向和画面之前开始。五秒传感器观察现在从桌面标记出现时开始。两次亮度刷新从 Home 首次提交画面时起算，最早分别在 350 毫秒和 1900 毫秒触发。保留原时限和像素检查。

主机公开套件运行 1034 项，3 项依赖私有原文件的测试按预期跳过。带原版文件系统的专项覆盖这些测试，498 项全部通过。Upstart 的 25 项 Rust 测试分别在普通、首启和全新用户配置下通过。另有 12 份早期真机采集通过离线复核。

四个起点分别使用独立的 RAM 会话。未代用户完成向导、登录账号、发送激活短信或执行教程手势。已配置分支由原版检查既有完成记录。用户亲自确认后连续走完整条链、肉眼可见性、真实触摸、常驻启动和完整 L4 均待单独验收。

## 2026 年 12 月 30 日 6T 真机首启与网络应用

本次是 Linux 7.3.9 的 RAM 专项验证。两条路径都以用户身份（UID 1000）运行原版检查器。以 `NETWORKS_STARTED` 为起点，采用分辨率为 10 毫秒的设备运行时钟。

| 会话 | 判断与事件时刻 | 独立检查 | 配对返回 |
|---|---|---|---:|
| 新用户，蜂窝与蓝牙在线 | 需要向导。首次调用在 +10 毫秒返回。包括关闭向导期间在内，未发出 `MSTARTUP_DONE` 或网络应用请求。 | Home 显示 4 格，断网前最后一次基带采样为 5 格。向导持有焦点时，两条隐藏的状态栏图像保持该图标。原版蜂窝客户端报告 4 → 0 → 5 格。 | 345 秒 |
| 已配置，离线 | 无需向导。+20 毫秒发出 `MSTARTUP_DONE`，+2120 毫秒发出 `NETWORK_APPS_STARTED`。 | 8 张画面、待机和前台派发顺序、两次键盘阴影采样和触觉反馈均通过。便签 1166 毫秒进入前台。 | 87 秒 |
| 已配置，蜂窝与蓝牙在线 | 无需向导。+20 毫秒发出 `MSTARTUP_DONE`，+2130 毫秒发出 `NETWORK_APPS_STARTED`。 | 8 次请求顺序正确。约 302 秒内同一 CSD 完成 7 次观察。可见图标和原版客户端均为 5 → 0 → 5 格。基带在射频切换后 834 毫秒报告掉网，在恢复指令后 2191 毫秒报告注册。BlueZ 始终持有一个已上电的适配器，ICD2 保持断开。 | 346 秒 |
| 修复 CSNet 后的新用户复测 | 需要向导。启动调用在 +10 毫秒返回。向导保持焦点，关闭会话时未触发完成事件或应用请求。 | 客户端报告 5 → 0 → 5 格。核对了 Home 可见图标、向导下两条隐藏图像和退出时仍上电的适配器。 | 343 秒 |

首次新用户采集和离线采集的初验均未通过。前者因 Home 采样至射频切换之间信号发生变化，后者因原有派发规则只允许便签。改为用切换前最后一条基带采样核对隐藏图标，并在原有前台时限内核对全部 8 次派发后，两份记录都通过原版文件系统复核。保留初验失败记录。四次会话都通过内核、图形和配对返回检查，停稳 72 个作业，A/B 状态不变。面板观察为自动采集，尚未人工操作完成设置、切换语言、触发真机内存压力、配置账户或执行同步。本轮未做完整 L4 验收。

最初几次已配置联网测试中，原版 CSD 仍持有两个总线名称，SIM 和 CSNet 却都超时。最后一次轮询完成于开机约 46 秒，常驻内存涨到 1 GiB 以上。停用通话记录预启动仍能复现。结合 CPU 采样和锁定版本的 ARM 代码，定位到 CSD 的 `GetAll` 属性编码逻辑。libdbus 拒绝属性值时，这条路径要求重试同一消息，导致其他客户端和 GLib 定时器都无法继续。

有两项属性依赖原版初始化流程。`RadioAccess.DataTechnology` 初始为空指针，`NetworkCell.CellNameDisplayEnabled` 初始为 −1，D-Bus 布尔值编码器不接受该值。仅初始化 RadioAccess 后，早期整组读取成功，应用组启动后仍会卡住。现在每个 CSNet 客户端挂接后首次进入 GLib 轮询时，Rust 驱动请求插件本地的 `radio_reset`，并经 libcsnet 发布 `ISI_CSNET_SIG_CLIENT_READY`。原版插件将未上报的数据制式设为 `Unknown`，启动系统、网络和无线处理逻辑，读取小区名称显示设置，再接收真实注册和信号报告。重置只作用于插件状态，不额外切换射频，也无需新增 SIM 身份读取权限。

已配置联网会话每次观察都要求原版 CSD 完整返回 RadioAccess 的 7 个属性和 NetworkCell 的 6 个属性。核对未知制式和布尔类型后，另行检查注册、服务、SIM 和界面结果。探针不记录小区内容。

## 2026 年 12 月 29 日 6T 真机网络组

两次定向验收均临时启动 Linux 7.3.9 RAM 镜像并使用原版网络组。以系统开机时钟计算事件间隔。原版脚本在两次启动请求返回后才等待一秒。蓝牙前置任务的控制器配置也会计入总间隔。

| 会话 | 设备锁完成到网络事件 | 事件时及停止前的 BlueZ | ICD2 | 服务数 / 已停止任务数 | 配对返回 |
|---|---:|---|---|---:|---:|
| 离线反馈，8 帧 | 1040 ms | 无控制器，关闭 | 断开 | 34 / 55 | 89 秒 |
| 实体蓝牙及蜂窝 | 2330 ms | 一个已上电的 UART 控制器 | 断开 | 34 / 55 | 346 秒 |

在线使用本次会话的临时地址。两次检查均由相同的原版 BlueZ 和 ICD2 进程响应，HCI_UP 和 HCI_RUNNING 均置位，HCI_RAW 已清除，没有活动数据连接。原版 WLAN 和策略插件已加载，在线时也加载了 GPRS 插件。掉网和重新注册前后，原版状态栏信号逐次匹配 5 → 0 → 5 格。在线时两次启动调用均首次成功，30 ms 内到达 `DEVICE_LOCK_DONE`。无线监控持续 301,852 ms，主机收到 169 份报告，无内核错误。每次返回后两槽状态均与启动前一致。未拨号、发送短信、请求蓝牙扫描或配对。

两个镜像均已逐字节复现。22 项 Rust 测试、带原版卷的 490 项定向测试及 73 项在线记录反例检查通过。公开主机套件运行 1,026 项，跳过的 3 项私有输入测试已在定向套件中运行。

### 保留的失败记录

- 缺少蓝牙协议栈时，BlueZ 退出，ICD2 仍运行，原版组照常发出事件。无控制器时也需提供协议栈。
- 实体版的初版镜像超过容量上限，改由已校验的 RAM 扩展包交付锁定的驱动和固件。另一次在主机高负载时传到 84 MiB 即超时。大规模编译与配对启动分开执行，保留原有超时限制。
- 控制器只有固件占位地址时保持未配置，同一轮蜂窝首次采样仍在搜索，注册偏慢仍可能触发这项失败。后一次补上地址后，内核已上电，但 BlueZ 两次均返回空列表。这两次都判为失败。启动原版守护进程前应完成配置并确认上电。

本批为 L3 定向验收。另复查六组离线和四组在线历史记录。其他回放、新版完整 L4、人眼可见性、配对、音频、数据传输和常驻启动均不在本批真机结论内。C 与 Qt 改动用于在现有监督进程及观察器中调用 Linux 模块、进程权限和 HCI 接口，衔接 Upstart 子进程及读取 D-Bus。Rust 处理控制器应答、地址生命周期与进程归属变化。原版 N9 界面、动画时序和守护进程二进制均未改动。

## 2026 年 12 月 29 日 Cell UI 时序和真机重新注册

配对 6T 在 Linux 7.3.9 下完成 300 秒的 `hal-cellular` RAM 诊断。保留原版 `group-hal`、`group-desktop`、`VIDEO_END`、`PIN_CODE_DONE` 和 `DEVICE_LOCK_DONE` 启动链。没有修改原版程序或延迟开机动画。上轮在桌面启动后才开始基带诊断，主卡检查还要等到约第 60 秒，晚于 Cell UI 查询。

| 观察点 | 真机结果 |
|---|---|
| 以基带监测开始为零点 | 第 3,553 毫秒主卡就绪、搜网，4,920 毫秒首次本地注册。主机收到首个注册样本比收到 `VIDEO_END` 早 12,692 毫秒。 |
| 原版会话 | 事件前 SIM1 为 `Ok`，SSC 为 `Normal`、`Registered`，CSNet 为 `Home`、`FullService`。两次启动均首次成功。Cell UI 调用在 20 毫秒后应答，到设备锁完成共 40 毫秒，上一轮为 10,050 毫秒。 |
| 受控掉网 | 第 21,026 毫秒收到低功耗应答，第 21,855 毫秒观察到 NAS 脱网。主卡仍就绪，SSC 网络状态为 `PowerOff`，Qt 客户端为 `NoCoverage`。 |
| 重新注册 | 第 28,414 毫秒收到在线应答，第 30,597 毫秒恢复本地注册。两次独立检查均为中国移动 LTE、本地注册、电路域和分组域均附着。 |
| 原版状态栏 | ContextKit 为 5 格、0 格、5 格。X 中依次匹配 Blanco 的 `network5`、`no-gsm-connection`、`network5`。恢复注册后的图标样本比注册样本晚 2,082 毫秒抵达主机。 |

- 同一组 CSD、SSC 和 MCE 通过七次回读。共 39 组实时样本，最大间隔 10,178 毫秒。31 次硬件监测中数据接口始终关闭。32 个服务、51 个停止任务通过检查，内核错误为零，345 秒返回，双槽未变。
- 保留四次未通过的记录。首次遇到 IMSA 冷启动晚发布。第二次桌面等待期间 USB 样本积压，且验收误把无网络图标当成零格。第三次已通过时序检查，但设置启动与第十次换帧互相等待。第四次在 Home 核对三次图标，再启动设置并确认换帧，但触摸触发保护而提前返回。最终一轮使用全新的一次性请求，在无人触碰下独立完成全部检查。
- 这是 L3 定向验证。相同运行编号重建的启动镜像、硬件包及两份清单逐字节一致。离线反馈镜像通过重建对比。九份历史记录通过复验，对本次记录做变更得到的 50 个反例均被拒绝。实测覆盖受控射频切换和 X 像素，未验证自然盲区、漫游、人眼观屏、手触、通话、短信、IMS、移动数据或完整 L4 和 Power 验收。默认启动和常驻系统未变。

## 2026 年 12 月 29 日 SSC 与 CSNet 持续状态联调

配对 6T 使用 Linux 7.3.9 运行 300 秒的 `hal-network` RAM 会话。锁定分卷中的原版 `group-hal`、CSD、SSC、SIM1 和 CSNet 文件未改动。构建沿用现有 RAM 任务适配，没有刷写分区。

- 最初的构建需要为原版加载器选择 initial-exec 线程局部存储模型。首轮真机启动后 CSNet 取得总线名并报告本地服务，但 SSC 返回 `PowerOffStarted`，卡状态为空，验收未通过。核对原版属性读取函数后确认，电源位于偏移 0x0c，SIM 位于 0x14。修正版调用各自的原版发布函数，标识参数留空。失败记录和配对返回证据均已保留。
- 修正版在基带计时 60507 到 271874 毫秒间收到 22 组 DMS、UIM 和 NAS 样本。首次主卡已就绪，网络尚未注册。70563 毫秒时 NAS 已转为本地注册，共 21 组报告本地服务。最大采样间隔 10103 毫秒。两次独立诊断均确认中国移动 LTE 本地注册，电路域和分组域均已附着。
- 初始回读为 `ModemNotReady`、`Starting` 和 `Unknown`。两次诊断及关机前，同一组原版服务均返回 SIM `Ok`、SSC `PowerOn / Normal / Ready / Registered / Normal` 和 CSNet `Home / FullService`。三次回读在上一组样本抵达 USB 后分别相隔 9420、8929、4424 毫秒。采样间隔内的短暂变化无法排除。
- 确认 32 个常驻服务归属，51 个任务全部停止。28 次基带检查均确认数据接口关闭。主机收到 145 份 USB 报告，未发现内核错误，345 秒后确认手机返回且双槽未变。镜像、硬件、着色器和图形检查通过。在线镜像复建逐字节一致，单独的离线反馈镜像也复现了参考构建。
- 验收器复核通过 8 份历史记录。最初删除首组样本仍能通过间隔检查，现已要求在线决策后 6 秒内收到首组样本。修正后拒绝了 39 份改动过的记录。公开主机测试共 1,019 项，跳过的 3 项原版输入测试已在使用锁定分卷的 402 项定向测试中通过。启用 Upstart 接口的 49 项 Rust 基带测试全部通过。
- 本次为 L3 定向验证。Cell UI 在 10 毫秒后应答，启动调用后 10050 毫秒收到 `DEVICE_LOCK_DONE`，均早于首组有效网络样本。开机查询时序、已有客户端收到状态变化、掉网后重新注册、漫游、状态栏可见性、真人触摸、完整 L4 和 Power 仍待验证。本次未测试通话、短信、IMS 或移动数据。常规启动和常驻系统保持原样。

## 2026 年 12 月 29 日原版 Upstart 与 6T 实体基带联调

使用配对 6T 和 Linux 7.3.9 临时 RAM 镜像，直接启动 300 秒在线诊断。未刷写或切换槽位。原版应用、CSD、SSC、SIM1 插件和 MCE 二进制保持不变。

- 第一次运行中，两次 NAS 读数都显示已注册，原版无线状态检查却在三个阶段均失败，未收到 `DEVICE_LOCK_DONE`。原版 MCE 在保存开关状态失败时会清零两组状态。在线镜像漏建了 `/var/lib/mce`。保留失败记录，在 RAM 中补齐该目录，并区分查询失败和读数错误。
- 第二次运行中，MCE 三次均读回 3，收到设备锁完成事件。在线诊断没有离线回放的检查触发器，缺少输入法和 Home 的模块记录，保留为失败。最终版本直接从 Upstart 的会话快照核对这三个模块，并核对振动驱动记录的外层 PID 和原版服务的内层 PID。
- 第三次运行正常返回后，主机把 Home 的模块记录误判为卡片缓存计数。在线诊断需要 Home 模块归属记录，仍禁止离线回放专用的缓存计数。保留原始失败日志。修正主机校验器后，在同一份未修改的采集上重新核对了配对返回、镜像、着色器、图形和硬件，结果均通过。
- MCE 三次均读回 3。第 60 秒左右主 USIM 已就绪，基带接受在线请求。第 120 和 200 秒左右两次采样均为中国移动 LTE 已注册、非漫游、电路域和分组域均已附着。两次采样之间的连续性未测。28 次硬件监测覆盖 271,457 毫秒，数据接口均保持关闭。
- 同一原版 CSD 在样本有效时返回 `Ok`，发布前和撤回后均返回 `ModemNotReady`。两次启动调用均首次应答，Cell UI 启动调用发出后 10,050 毫秒收到 `DEVICE_LOCK_DONE`，没有脚本或触摸输入。该事件早于第一次就绪采样，耗时接近原版 10 秒超时，无法证明 Cell UI 收到了就绪状态。原版 Upstart 管理 32 个常驻服务，退出时核对 51 项均已停止。DSME 心跳 25 / 25。收齐 124 份 USB 报告，345 秒返回，内核检查通过，双槽状态保持不变。
- 在线镜像、硬件包和清单均逐字节复现，离线反馈回放的独立重建也一致。按新校验器复核六份已保存的离线回放和一份独立在线诊断。28 个基于实测报告的反例均被拒绝。公开主机套件运行 1,016 项，跳过的三项原版资源测试在 187 项零售卷专项中通过。48 项启用 Upstart 接口的 Rust 基带测试覆盖了任一次读卡未确认主卡、正常撤回及中断撤回等情况。
- 本轮为 L3 专项，默认构建和常驻系统的启动方式均未改变。SSC 仍报告 `Starting`，CSNet 尚未注册总线名。状态栏、持续服务、SIM PIN、锁码界面、人工目视与触摸、常驻系统和含 Power 的 L4 仍待验证。本次没有测试通话、短信、移动数据或 IMS。

## 2026 年 12 月 29 日原版蜂窝状态与设备锁插件验收

同一台配对 6T 上，六项 Linux 7.3.9 临时 RAM 回放共核对 69 帧。前两列时间从回放可以检查原版画面时算起。设备锁用时从发起 Cell UI 会话调用到收到 `DEVICE_LOCK_DONE`，按 10 毫秒采样。上一批为 10,030–10,040 毫秒，本批为 1,120–1,860 毫秒。两个原版服务均首次调用就应答。插件检查在独立进程中完成，未向设备锁服务请求设置或验证锁码。

| 离线回放 | 选择“否” | 识别 SIM 横幅 | 到达设备锁完成事件 | 心跳发送 / 回复 | 常驻服务 / 停止任务 | 配对返回 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 键盘 | 842 ms | 1,606 ms | 1,170 ms | 4 / 4 | 29 / 48 | 88 s |
| 反馈 | 839 ms | 1,619 ms | 1,150 ms | 4 / 4 | 32 / 51 | 86 s |
| 图形恢复 | 92 ms | 872 ms | 1,860 ms | 4 / 4 | 29 / 48 | 88 s |
| 策略恢复 | 761 ms | 1,603 ms | 1,120 ms | 4 / 4 | 29 / 48 | 94 s |
| 通信历史 | 836 ms | 1,601 ms | 1,140 ms | 10 / 10 | 29 / 48 | 166 s |
| 完整只读卷与媒体 | 847 ms | 1,628 ms | 1,150 ms | 9 / 9 | 29 / 48 | 233 s |

- 每轮检查两次蜂窝状态、Qt 插件实例、九次任务快照、内核报告和返回后的双槽。MCE 始终报告 0，两条总线上的服务名都由预期的原版进程持有。
- 输入法和合成器重启后恢复了图形通道。四个策略服务重启后，原有三个按键订阅恢复。通知与键盘分别测到 3 和 8 次马达启动。通信历史核对了 Phone 的窗口交接和剪贴板恢复。照片、单曲和 M3U 播放列表三个入口完成五次动作，图库只派发一次。
- 原版弹窗曾挡住桌面，随后 SIM 横幅又遮住首行。两次提示画面仅六个字形像素的灰度相差 1。单独识别这两步后，桌面与应用仍按原基准逐像素验收。另一轮图形恢复用了 50,160 毫秒，仅发出三次心跳。等待任务和传输截图期间继续处理同一个 DSME 套接字后，50,154 毫秒内完成四次收发。保留全部失败记录。
- 反馈镜像曾超过 60,500,000 字节的限制，换用更高压缩级别仍超限。仅这个回放沿用常驻包已有的延后加载方式，把 1,241,792 字节的 `libnokia_facedetection.so.1` 放入校验过的扩展包，启动镜像降至 59,793,408 字节。原版文件、路径、权限和摘要均保持不变。
- 与上一批相比新增 17 个锁定输入、两个 MCE 文件和六个依赖库。22 处任务改动、724 份异常服务记录和 44 个图形、Phone、图库反例均被拒绝。此前 41 份采集通过离线复核。六套镜像和未启用 Upstart 的媒体对照构建均逐字节复现。
- 公开主机套件运行 1,011 项，跳过的 3 项原版资源测试随零售卷套件共 186 项全部通过。另有 17 项 Upstart 和 67 项显示桥 Rust 测试通过。
- 本批为 L3 专项。实际基带、SIM、PIN、锁码界面、首次设置、人工目视与触摸、常驻路径和含 Power 的完整 L4 仍待验收。

## 2026 年 12 月 29 日蜂窝界面与设备锁启动验收

配对 6T 的六轮 Linux 7.3.9 临时 RAM 专项均通过。从桌面快照到最终快照，两个预启动进程的内部 PID 均未改变，每次唤醒都在第一次调用时成功。欢迎信号从请求启动 Home 算起。调用耗时按内部系统的 10 毫秒时钟刻度计算。设备锁完成时间从调用 Cell UI 算起，包含等待 `PIN_CODE_DONE` 的时间。

| 回放 | 欢迎信号 | Cell UI 调用 | 设备锁调用 | 到达设备锁完成事件 | 常驻服务 / 停止任务 | 返回耗时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 键盘 | 6,016 ms | < 10 ms | < 10 ms | 10,030 ms | 27 / 45 | 83 s |
| 通知与键盘反馈 | 6,034 ms | 10 ms | 10 ms | 10,040 ms | 30 / 48 | 82 s |
| 输入法与合成器恢复 | 6,047 ms | < 10 ms | 10 ms | 10,030 ms | 27 / 45 | 84 s |
| 四项服务恢复 | 6,035 ms | 10 ms | 10 ms | 10,040 ms | 27 / 45 | 88 s |
| 通信历史 | 6,025 ms | 10 ms | 10 ms | 10,040 ms | 27 / 45 | 161 s |
| 完整只读卷与媒体 | 6,014 ms | 10 ms | 10 ms | 10,040 ms | 27 / 45 | 230 s |

- 每轮九次任务快照的属主和停止状态都符合预期，内核检查通过，返回后双槽状态不变，USB 与无线限制保持生效。另有一轮早期键盘试跑核对了服务名和任务状态，当时尚未记录应答时间，未计入上表。
- 图形专项恢复了输入法和合成器，策略专项恢复了四个服务和三个原有按键订阅。通信历史通过了 Phone 窗口交接和剪贴板恢复检查。完整只读卷的照片、单曲和 M3U 播放列表三个入口完成全部五次动作，图库的服务名与窗口检查均通过。两张照片分别用 282.6 和 252.5 毫秒到达前台，图库仅派发一次。
- 对照上一版 FIFO 键盘镜像，新增 16 个锁定输入和 4 个库依赖，总线规则只增加名称注册。离线校验拦截了 12 处活动任务篡改、496 份不一致的服务记录及 44 个图形、Phone 和图库反例。此前 35 份采集记录均按各自版本复核通过。
- 六套镜像分别重建，结果逐字节相同。未启用 Upstart 的媒体对照构建也逐字节相同。公开套件运行 1,006 项，其中三项需要原版介质而跳过。带零售卷的 175 项测试和 17 项 Upstart Rust 测试全部通过。并行构建的空间预留曾影响一项磁盘测试，构建结束后已单独重跑公开套件。
- 以上为隔离启动链的 L3 专项。尚未做人工目视、触摸、听感、振感、常驻启动或含 Power 的完整 L4 验收。Home 仍由现有板级路径唤醒，教学、PIN 等待图标和首次设置流程待单独恢复。

## 2026 年 12 月 29 日图库重复启动排查

上一批 OHM 留存的失败样本中，首次打开照片只有一次请求，却有两个通过身份核验的 invoker。第二个进程打开了两张照片。旧样本缺少第一个进程的退出状态和名称归属。X 轨迹显示第一次动作后 287 毫秒有两个窗口被销毁，3,482 毫秒后唯一的前台图库窗口出现。轨迹无法证明被销毁的窗口属于哪个进程。此前八份通过验收的媒体记录中，首次打开照片到前台耗时 274 至 311 毫秒。

另做三组临时离线 RAM 实验，分别构建镜像，使用独立的一次性请求，均已核验返回且双槽未变。三组都不计入验收。候选版本不包含实验中的强制退出、延时或额外打开调用。

| 实验条件 | 观察结果 |
| --- | --- |
| 首个图库子进程在注册前以 73 退出 | 一次 `--triggerdefault` 引发两次 `-service` 派发，间隔 3,206 毫秒。原版启动器回收第一个进程时两个名称均未出现。第二个进程先取得应用名，再取得接口名，3,498 毫秒时到达前台。原有单次派发检查判定失败。 |
| 核对图库进程后结束它，再打开同一张照片 | 五次明确冷开对应五个不同进程，每次都依序取得两个名称。四次主动结束均释放两个名称。重复打开超过首张照片的固定检查时间，只收到四帧，观察与回放均不完整。 |
| 首个进程保持存活，在注册前额外等 4,000 毫秒 | 仅派发一次。接口名在 4,200 毫秒时出现，窗口在 4,317 毫秒时到达前台。额外的延时标志被普通验收拒绝。 |

首进程提前退出能复现原有现象，单独延迟四秒没有触发重复启动。旧故障的具体退出原因仍未确定。保留原版激活和重试行为。[媒体验收](pr13-layer.zh-CN.md)现在把 invoker、名称变化、退出记录与两次窗口观察对齐，要求两张照片之间返回 Home 时保留同一个已映射的图库窗口。报告记录两次到达前台的时间，所有时限保持不变。

## 2026 年 12 月 29 日 FIFO 与媒体验收

七轮配对离线 RAM 专项使用 Linux 7.3.9。每轮原版读取进程的标准输入均指向预期管道，父进程始终是内部 init。每轮只有一条 `VIDEO_END` 回执，匹配该读取进程和正在运行的播放器。所有作业都已停止，内核检查通过，返回后双槽未变。桌面就绪和欢迎信号从 Home 交接时算起，播放器退出从动画开始时算起。

| 回放 | 镜像字节数 | 桌面就绪 | 欢迎信号 | 播放器退出 | 常驻服务 / 已停任务 | 回读帧数 | 返回耗时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 键盘 | 59,617,280 | 2,967 ms | 6,043 ms | 12,783 ms | 25 / 40 | 8 | 82 s |
| 通信历史 | 59,633,664 | 2,972 ms | 6,017 ms | 12,816 ms | 25 / 40 | 22 | 161 s |
| 完整只读卷与媒体 | 59,654,144 | 2,977 ms | 6,069 ms | 12,825 ms | 25 / 40 | 15 | 228 s |
| 独立媒体复测 | 59,654,144 | 2,964 ms | 6,034 ms | 12,737 ms | 25 / 40 | 15 | 228 s |
| 输入法与合成器恢复 | 59,617,280 | 2,949 ms | 6,034 ms | 12,669 ms | 25 / 40 | 8 | 84 s |
| 四个策略相关服务重启 | 59,613,184 | 2,961 ms | 6,032 ms | 12,743 ms | 25 / 40 | 8 | 89 s |
| 通知与键盘反馈 | 59,793,408 | 4,029 ms | 6,039 ms | 12,726 ms | 28 / 43 | 8 | 81 s |

两次独立媒体回放均以只读方式挂载完整 PR1.3 卷，服务侧 11 项绑定全部匹配。每轮两张照片只派发一次图库服务。同一音乐进程接收单曲、播放列表和重新打开单曲的请求，音轨依次为 1 → 3 → 4 → 1。五次操作均能滑回 Home。派发和获名时间从冷启动调用 `--triggerdefault` 前算起。到前台的时间从各自的回放动作算起，包含派发工作。

| 媒体回放 | 只读挂载 | 派发 | 应用名 | 图片服务名 | 首张到前台 | 第二张到前台 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 完整只读卷与媒体 | 80,027 ms | 59 ms | 85 ms | 187 ms | 298.7 ms | 184.8 ms |
| 独立媒体复测 | 80,290 ms | 57 ms | 77 ms | 188 ms | 320.1 ms | 226.5 ms |

- 通信历史 17 项检查与 Phone 原窗口交接通过。图形回放验证了输入法单独恢复和合成器重启后的联动恢复。策略回放恢复四个原版守护进程、播放策略和 sysuid 原有的三个按键订阅。反馈驱动记录到通知触发三次、键盘触发八次。
- 七套镜像分别独立重建，结果逐字节一致。图库观察程序完成之前的键盘回放也据此确认镜像一致。两份媒体镜像的文件清单仅 `/init` 和 `/var/lib/dbus/machine-id` 不同。未开启 Upstart 的默认媒体构建与既有基线相同。
- 16 项 Upstart Rust 测试及 invoker 参数测试通过。公共套件运行 985 项测试，跳过 3 项依赖原件的测试。使用锁定原件的 173 项专项全部通过，覆盖上述 3 项。离线复核通过 28 份既往记录。七轮记录共拒绝 433 组服务反例，两轮新媒体记录另外各拒绝 14 组激活反例和 10 组窗口反例。本批只覆盖隔离的 L3 服务路径，含 Power 的完整 L4、常驻启动、人工目视、真人触控、听感及振感均未验收。

## 2026 年 12 月 29 日 OHM 与原有按键客户端验收

配对 6T 使用 Linux 7.3.9 离线临时 RAM 启动。同一版代码完成六种回放，四项服务重启、反馈和完整卷媒体各复测一次。下表只列修正交接时序后的九次。每次均核对九份原版 Upstart 快照、插件的单次请求和任务身份、开机动画、音频排空、Nokia Swipe 及停止结果。桌面就绪与欢迎信号从请求启动 Home 开始计时。返回耗时从手机接收临时启动请求开始计时。九次均自动返回，双槽状态不变，未报告内核错误。

| 回放 | 启动镜像字节数 | 桌面就绪 | 欢迎信号 | 常驻服务 / 停止任务 | 回读帧数 | 返回耗时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 键盘 | 59,613,184 | 2,996 ms | 6,059 ms | 24 / 38 | 8 | 82 s |
| 输入法和合成器恢复 | 59,613,184 | 2,988 ms | 6,013 ms | 24 / 38 | 8 | 84 s |
| 四项服务重启 | 59,617,280 | 2,983 ms | 6,041 ms | 24 / 38 | 8 | 88 s |
| 四项服务重启复测 | 59,617,280 | 2,979 ms | 6,040 ms | 24 / 38 | 8 | 88 s |
| 通知与键盘反馈 | 59,785,216 | 4,012 ms | 6,067 ms | 27 / 41 | 8 | 82 s |
| 通知与键盘反馈复测 | 59,785,216 | 4,011 ms | 6,032 ms | 27 / 41 | 8 | 83 s |
| 通讯历史 | 59,633,664 | 2,981 ms | 6,022 ms | 24 / 38 | 22 | 162 s |
| 完整只读卷和媒体 | 59,658,240 | 2,963 ms | 6,030 ms | 24 / 38 | 15 | 228 s |
| 完整只读卷和媒体复测 | 59,658,240 | 3,002 ms | 6,061 ms | 24 / 38 | 15 | 227 s |

- 两次服务诊断中，timed、pcfd、qmkeyd2、ohmd 各自更换主进程，原版 init、两条总线、sysuid、OHM 会话代理和其余任务均保持原进程。三个原有按键订阅在重启前后各收到一次按下和一次释放通知，每轮共 12 次。两轮都在 OHM 重启后的第 13 次查询确认播放管理已恢复。两个系统总线名和一个会话总线名都指向新的 ohmd。
- 图形恢复时输入法先独立重启，随后与合成器联动重启。新渲染进程从 1 连续交换到 210，DMA 复合和光栅路径均通过像素检查。两次反馈回放中，通知各触发 3 次马达启动，键盘各触发 8 次。通讯历史完成 17 项合成记录检查，剪贴板重启、限次和手动恢复均通过。
- 两次独立回放的卷挂载耗时为 80,139 与 80,188 ms，均只读。每次图库与音乐各启动一个进程，先后打开两张照片、单曲和播放列表，再打开一次单曲。音轨顺序为 1 → 3 → 4 → 1，五次均滑回 Home。服务、反馈和媒体各自两份镜像的文件清单仅 `/init` 和 `/var/lib/dbus/machine-id` 不同。
- 上述九份镜像均与各自独立的 `--compare-with` 冷重建逐字节相同。关闭 Upstart 实验的媒体镜像仍匹配原基准。另复核 19 份历史记录。每份通过的键盘、媒体和历史回放均拒绝 49 个异常报告，反馈为 52 个，图形恢复为 60 个，服务恢复为 69 个。另拒绝 11 组错误图形轨迹或模式与 9 组错误的电话窗口交接记录。
- 主机套件运行 982 项，按原条件跳过 3 项原件检查。带零售卷的 170 项定向测试、15 项 Upstart 和 3 项重连 Rust 测试均通过。这里只覆盖 L3 范围内的专项回放。未做人工目视、触摸、实体音量键、听音、振感、常驻启动或含 Power 的完整 L4 验收。

## 2026 年 12 月 29 日时钟、策略、按键与图形恢复

配对 OnePlus 6T 在 Linux 7.3.9 上通过六项离线 RAM 专项回放。每项均验证原版 Upstart 的九次快照、三个新任务的程序和属主、时钟适配、策略上下文、隔离输入节点、原版启动影片、音频排空、桌面启动和正常停止。下表中桌面与欢迎时间从请求启动 Home 起算，返回时间从设备接受临时启动起算。含通信历史复验的七轮均自动返回，双槽状态不变，内核报告零错误。

| 回放 | 启动镜像字节数 | 桌面就绪 | 欢迎信号 | 常驻服务 / 停止任务 | 回读 | 返回耗时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 键盘 | 59,617,280 | 3,005 ms | 6,015 ms | 23 / 37 | 8 | 83 s |
| 输入法与合成器恢复 | 59,617,280 | 3,001 ms | 6,040 ms | 23 / 37 | 8 | 84 s |
| 时钟、策略与按键服务重启 | 59,617,280 | 3,016 ms | 6,018 ms | 23 / 37 | 8 | 84 s |
| 通知和键盘反馈 | 59,785,216 | 4,014 ms | 6,027 ms | 26 / 40 | 8 | 82 s |
| 完整只读卷与媒体 | 59,654,144 | 2,961 ms | 6,012 ms | 23 / 37 | 15 | 229 s |
| 通信历史 | 59,621,376 | 2,961 ms | 6,044 ms | 23 / 37 | 22 | 162 s |
| 通信历史复验 | 59,621,376 | 2,960 ms | 6,019 ms | 23 / 37 | 22 | 161 s |

- 输入法先单独重启，随后合成器故障触发第二次输入法重启。原版 init、两条总线、Xorg、Home 和应用 GPU 服务保持原有 PID。新合成器加载 Nokia Swipe，新渲染进程从序号 1 到 210 连续换帧。Xorg 累计接收 217 次发布，DMA 合成提交 157 次、光栅提交 306 次，零错误。两次便笺阴影采样均对应最后一个输入法进程，原版键盘输入与保存检查通过。启动音频零间隙、零中断。
- 服务恢复专项在界面回放结束后依次终止三个服务，原版 Upstart 均拉起新主进程。系统总线的时钟与策略服务名均转到新进程。qmkeyd2 在 500 毫秒检查点尚未打开输入，连接新客户端后打开了原 FIFO。不能据此判断原有音量客户端会自动恢复。通用桌面校验器最初把四条诊断记录当成额外的启动记录。为专用模式增加逐条核验后，同一份采集复核通过。
- 反馈回放的驱动记录确认通知启动马达 3 次、键盘 8 次。完整零售卷在 80,303 ms 内以只读方式挂载，服务侧 11 个绑定均匹配。图库复用同一进程打开两张照片，音乐复用同一进程播放单曲、依次播放列表两项并重开单曲。五次操作均返回 Home。两轮通信历史均完成 17 项合成数据检查，Phone 所有线程均在核心 4，关闭时遍历结果和 Xorg 直接查询均确认窗口未映射，重开沿用同一进程和窗口，剪贴板连续自动重启 3 次，第 4 次异常退出后保持停止，随后可用原版 initctl 手动启动。
- 七轮镜像均通过原件、着色器和真机记录校验，并与独立的 `--compare-with` 冷构建逐字节一致。两次通信历史构建各有独立的运行标识，文件差异限于 `/init` 和 `/var/lib/dbus/machine-id`。关闭 Upstart 的媒体构建与前一批普通基线一致。新版校验器复核此前 12 份真机记录。普通键盘、媒体和历史记录各拒绝 34 份篡改样本，反馈拒绝 37 份，服务恢复拒绝 41 份，图形恢复拒绝 45 份。另拒绝 11 组错误的图形跟踪或模式组合，两轮历史各拒绝 9 组错误的 Phone 窗口状态或事件。
- 公开主机套件运行 978 项，其中 3 项需私有输入而跳过。使用原版零售卷的 166 项专项测试和 13 项 Rust 单元测试通过。以上为本次隔离实验的 L3 范围专项检查。未做人工目视、触摸、听感、振感、常驻启动或含 Power 的完整 L4 验收。图形故障注入发生在影片结束后、键盘操作开始前。

## 2026 年 12 月 29 日前一批桌面服务和启动动画

第一次键盘回放播完了影片，但播放器的 `post-stop` 脚本没有收到 `RESULT`，退出证据缺失，验收失败。现在由板级任务读取真正的 `stopped xsession/mprogressindicator` 事件携带的 `RESULT`。第二次键盘回放通过了原有输入和阴影检查。

第一次反馈回放中，驱动记录内核外层的 `current->tgid`，TouchSense 客户端记录内部 PID。二者指向同一个原版 init 子进程。原检查在首次驱动采样时失败。修正后的主机校验器使用两次属主快照，分别用外层 PID 核对驱动、用内部 PID 核对客户端和 `initctl`。这份记录已通过离线复核。新版镜像在等待 32 个振动效果加载时也使用外层 PID。

第二次反馈回放暴露了另一个时序问题。异步的 `signal-applauncherd` 任务尚未确认信号送达时，板级就读取了回执。虽然随后两次快照都显示该任务在运行，但当时缺少送达确认，仍保留为失败。修正后复用动画信号读取回执的有限等待，要求进程号匹配，绝不重新发送信号。收到回执后才记录欢迎信号的时间。主机模拟复现了旧代码的失败，并检查了回执迟到、文件为空、缺失、进程号错误和事件只发送一次。

修正后的四项配对 Linux 7.3.9 离线 RAM 回放均通过 L3 范围内的专项检查。每轮核对九次快照、原版 init 托管播放器、启动器切回普通模式、mcompositor 加载 Nokia Swipe、原版键盘插件和 Home 启动结果。全部任务回到等待状态，手机自动返回，双槽状态不变，未报告内核错误。下表的桌面就绪和欢迎信号从请求启动 Home 开始计时，返回耗时从手机接受临时启动请求开始计时。反馈回放还要等待设备交接，观察到桌面就绪标记的时间较晚。

| 回放 | 启动镜像字节数 | 首次观察到桌面就绪 | 确认欢迎信号 | DSME 应答 / 心跳 | 回读 | 返回耗时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 键盘 | 59,625,472 | 2,978 ms | 6,025 ms | 3 / 3 | 8 | 83 s |
| 通知和键盘反馈 | 59,801,600 | 4,020 ms | 6,058 ms | 3 / 3 | 8 | 82 s |
| 只读卷和媒体 | 59,654,144 | 3,015 ms | 6,049 ms | 8 / 8 | 15 | 228 s |
| 通信历史 | 59,617,280 | 2,995 ms | 6,062 ms | 9 / 9 | 22 | 162 s |

- 便笺保存了输入内容，32 位深度键盘窗口的两次阴影采样均匹配。反馈回放核对了 23 个常驻服务和 37 个已停止任务。驱动读回确认通知触发 3 次马达启动，键盘触发 8 次，驱动零错误，最终空闲。未做人工手感确认。
- 完整 PR1.3 卷在 80,191 ms 内以只读方式挂载。服务侧 11 个绑定均匹配。同一个图库进程打开两张照片，同一个音乐进程播放单曲、按顺序播放列表两项、再次打开单曲。五次操作均返回 Home。
- 通信历史使用合成数据，17 项窗口观察均通过。界面测试结束后，Upstart 自动重启剪贴板三次，第四次失败后停止，再通过 `initctl` 明确启动成功。未主动终止总线或图形进程。
- 四份镜像均通过带原版卷、着色器和硬件采集的 `verify.py` 校验，分别与独立的 `--compare-with` 冷重建逐字节一致。关闭 Upstart 后，媒体镜像与上一批基线逐字节一致。新版校验器复验了 8 份旧记录。每份最终记录各构造 28 种错误，反馈回放另对 3 个任务分别注入错误，校验器全部拒绝。对六次驱动采样分别替换为错误命名空间的 PID，校验器也全部拒绝。
- 主机套件共 973 项，按规则跳过 3 项私有输入检查。使用本机原件的 96 项专项测试和 11 项 Rust 测试均通过。并发缓存测试暴露了 HFS+ 上的竞态。已打开的文件通过校验后被并发淘汰，可能导致更新最近使用时间失败。仅在确认打开的文件已无链接时，才忽略时间戳更新返回的文件不存在错误。修复后并发测试连续通过 60 轮。
- 本批结果仅覆盖隔离回放。人工目视和触摸、含 Power 的完整 L4、常驻启动和图形进程崩溃恢复不在当时验收范围内。

## 2026 年 12 月 29 日前一批桌面启动链验收

在提交 `0c81eb7` 中，主题、启动器、系统界面和播放器仍由板级程序负责。

按 L3 范围对隔离路径做服务专项检查，三项配对的 7.3.9 离线 RAM 回放均通过。每轮核对九次任务快照、原版 init 直接管理的 17 个服务、mcompositor 内的 Nokia Swipe、原版键盘插件和 Home 启动调用。停止后 26 个任务全部回到等待状态。三轮均自动返回，双槽状态不变，未报告内核错误。桌面就绪和欢迎信号均从请求启动 Home 起计时。

| 回放 | 启动镜像字节数 | 桌面就绪 | 欢迎信号 | DSME 回复 / 心跳 | 回读帧 | 返回耗时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 键盘 | 59,609,088 | 3,012 ms | 6,021 ms | 3 / 3 | 8 | 81 s |
| 只读卷与媒体 | 59,641,856 | 2,997 ms | 6,005 ms | 8 / 8 | 15 | 228 s |
| 通信历史 | 59,629,568 | 2,976 ms | 6,029 ms | 9 / 9 | 22 | 162 s |

- 备忘录完成输入和保存。键盘持有 32 位窗口，打开编辑器和输入文字两步的阴影源像素都与原版一致。
- 完整卷只读挂载耗时 80,146 ms，服务侧核对 11 项只读绑定。图库复用同一进程打开两张照片，音乐复用同一进程播放单曲、依次播放列表两项、再次播放单曲。五次均可滑回 Home。
- 通信历史用合成数据完成 17 次窗口检查，覆盖联系人改名、已读通知和清理。剪贴板连续三次自动重启，第四次异常退出后停住，再经原版 `initctl` 显式启动。未主动终止图形或总线进程做故障注入。
- 三个镜像均通过 `verify.py` 的原件、着色器和硬件回放检查，各自与 `--compare-with` 冷构建逐字节一致。关闭 Upstart 实验后，媒体构建与上一批逐字节一致。前两代 Upstart 和第二阶段媒体回放共五份旧记录复验通过。
- 主机套件共 968 项，按预期跳过 3 项。使用本机原件的 51 项定向测试和 9 项 Rust 测试均通过。三份报告各自构造 18 项错误，校验器全部拒绝。尚未做完整 L4、人工目视与触摸、图形故障恢复及常驻验收。

## 2026 年 12 月 29 日上一批系统服务交接

`facb2aa` 管理 13 个服务。以下记录中四个图形进程仍由板级直接启动。

按 L3 范围对隔离路径做服务专项检查，两项专用离线 RAM 回放均通过。各自用 `--compare-with` 独立重建，结果逐字节一致。两项均通过 `verify.py` 的 N9 原件、着色器和硬件采集检查，核对了 13 个直属服务进程、内外两套进程号、总线地址发布和清理、传感器读数及 20 项任务停止状态。两次均自动返回，双槽状态未变，未报告内核错误。

| 回放 | 启动镜像字节数 | Home 启动到欢迎动画 | DSME 应答数 / 心跳数 | 回读帧数 | 返回耗时 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 通信历史 | 59,621,376 | 6,044 ms | 10 / 10 | 22 | 160 秒 |
| 完整只读卷与媒体 | 59,637,760 | 6,039 ms | 9 / 9 | 15 | 227 秒 |

- 通信历史使用合成数据，17 次窗口观察全部通过，覆盖联系人改名、已读通知和清理。剪贴板连续三次自动重启，第四次异常退出后停住，再由原版 `initctl` 重新启动。未主动终止总线或设备服务。
- 完整卷只读挂载耗时 80,717 ms，服务侧 11 项绑定全部一致。图库复用同一进程打开两张照片。音乐复用同一进程播放单曲、依次播放列表中的两项、再次打开单曲。五次操作均返回 Home。
- 主机套件共 965 项，按规则跳过 3 项私有输入检查。含本机原件的 48 项定向测试、8 项 Rust 测试全部通过。分别在两份新记录的内存副本上构造 10 项错误，校验器全部拒绝。上批两份 Upstart 记录和第二阶段媒体记录复核通过。
- 关闭 Upstart 后另做对照，媒体镜像与 `c818728` 重建结果逐字节一致。与更早的第二阶段镜像相比，仅 `/init` 内容有差异。保留两份对照结果。本次未做人工目视和触摸、完整 L4、常驻安装或整条总线的故障恢复验收。

## 2026 年 12 月 29 日首批 8 个服务的回放

在提交 `c818728` 中，两条总线和三个设备服务仍由 Upstart 之外的路径管理。保留该代回放作对照。

两份最终镜像的独立 `--compare-with` 重建均一致，且通过 `verify.py` 的原件、着色器和真机回放校验。两次均由原版 Upstart 管理 8 个服务，停止后 12 个任务全部回到等待状态。内核错误计数为零，自动返回后 A、B 两槽状态不变。

| 回放 | 启动镜像（字节） | 欢迎动画（Home 启动后） | 画面回读 | 返回耗时 |
| --- | ---: | ---: | ---: | ---: |
| 通信历史 | 59,600,896 | 6,041 ms | 22 | 159 秒 |
| 完整卷和媒体 | 59,641,856 | 6,012 ms | 15 | 227 秒 |

- 17 次历史窗口观察覆盖联系人改名、通话记录、未读和已读变化、会话更新与清理。使用合成记录，未拨号或发送消息。剪贴板连续三次取得新进程号，第四次异常退出后保持停止。随后原版 `initctl start` 成功启动新实例。
- 完整卷以只读方式挂载，加载耗时 80,924 ms，服务侧确认 11 项相同的只读绑定。图库用同一进程打开两张照片。音乐用同一进程播放单曲、按顺序播放列表中的两项并再次打开单曲。五次操作均滑回 Home。
- 主机公开套件共 963 项，按原规则跳过 3 项原件检查。含本机原件的 46 项定向测试全部通过。另用新校验器复核第二阶段未启用 Upstart 的媒体记录。以上为自动专项验证，未做人工目视、触摸、整套 L4 或常驻安装验收。

## 下一批

若图库再次重复派发，先根据已有跟踪中的退出码或信号和名称变化缩小故障范围，再决定是否需要调整驱动。受控射频切换已覆盖原版状态栏。射频保持在线时的自然失网、漫游和已有客户端逐条收到的信号仍需单独取证。原版 `xsession/group-networks` 收到 `DEVICE_LOCK_DONE` 后依次请求启动 `bluetoothd` 和 `icd2`，即使启动失败也会在一秒后发出 `NETWORKS_STARTED`。网络组已分别检查服务归属和实际连接状态。有经过审查的第三方应用后，再在真机验证非空目录。向导交互和用户确认更换语言仍需单独验收。区分调制解调器未就绪、无卡和需要 PIN 三种状态。离线回放继续隔离蜂窝激活。核对两条总线上的按需激活及依赖客户端。另行验证 Xorg、Home 故障，以及渲染或打字过程中的恢复。保留当前默认启动和全部异常退出记录。锁码输入、首启和关机充电均待单独验收。
