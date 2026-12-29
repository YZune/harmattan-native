# 在一加 6T 上恢复 PR1.3 Upstart

[English](upstart.md) · [移植方案](../../docs/pr13-port-plan.zh-CN.md) · [原版服务](services.zh-CN.md)

## 从原版事件出发

在仓库根目录运行以下命令。`ROOTFS` 指向已锁定的 N9 零售版 ext4，`PRIVATE` 指向本机受保护的证据目录。输出目录必须全新。脚本校验整卷摘要和[第一阶段](pr13-audit.zh-CN.md)的逐项清单，不执行原版脚本。

```sh
python3.12 -B ports/fajita/upstart.py --rootfs "$ROOTFS" --out "$PRIVATE/graph"
```

`jobs.tsv` 逐项记录 147 个任务的 SHA-256、审查分组、变量和本次用途。`edges.tsv` 包含 370 条静态引用，覆盖任务条件、命令、运行级别、加载列表和两个辅助脚本。保留条件表达式，区分明确的调用、变量候选值和运行时枚举。分支是否执行、服务是否可用都要另查运行证据。其中 8 个服务和 4 个组或会话任务进入实验。其余 135 项标为 `excluded`，仅表示未交给本次 Upstart。现有外层启动和按需激活的工作情况需另查。

| 原版路径 | 关键依赖和 6T 边界 |
| --- | --- |
| 系统入口 | `startup → sysconfig-early → /etc/init.d/rcS → BASE_OK → group-system`。原脚本管理启动计数、设备、Aegis、时间与启动状态。6T 在外层准备内存文件系统和硬件。 |
| 运行级别 | `rc-default` 读取启动状态，通过 `telinit` 选择 2（用户模式）、5（关机充电）、3（本地测试）、0 或 6。2 和 5 触发 `group-dbus`，2 至 5 触发 `group-dsme`。原版还会执行电源和重启操作。 |
| 显示和模式 | `group-dsme` 等待 DSME 和 BME。普通路径由 `BME_OK` 经过擦除、故障和刷写检查，到 `FLASH_CHECK_DONE`。随后 `started stserver-normal` 触发 `group-mce` 和 `group-x`。6T 保留现有 DSME、MCE、OHM、传感器和显示适配。原版 BME、SGX、Xomap 的设备接口不适用。 |
| X 会话 | `group-console` 在早期配置停止后启动 `tracker-init`。原版 `xsession` 同时等待 `started xomap` 和 `stopped tracker-init`。通常发出 `XSESSION_DEFAULT_STARTING`，关机充电则走 `XSESSION_ACTDEAD_STARTING`。 |
| 桌面 | `group-desktop` 按序启动会话总线、主题、启动器、合成器、输入法和 Home 等，发出 `DESKTOP_READY` 和 `GROUP_DESKTOP_DONE`。后者触发原始 22 项负载队列。紧急呼叫会暂停队列。 |
| 解锁与首启 | FIFO 把 `VIDEO_END` 交给 celluid 启动任务。`PIN_CODE_DONE` 进入设备锁流程，`DEVICE_LOCK_DONE` 才触发网络组。`NETWORKS_STARTED` 进入首启判断，`MSTARTUP_DONE` 启动网络应用组。无 SIM、PIN、锁码和首次配置各自需要实际产生的事件。 |
| 完成条件 | `NETWORK_APPS_STARTED` 触发运营商步骤。运营商完成后还需 `CONNDLGS_READY` 才能进入 Cherry 和滑动教程。教程完成后启动桌面并发出 `DESKTOP_VISIBLE`。它与 `LOAD_LAUNCHER_DONE`、`NETWORK_APPS_STARTED` 同时满足才有 `BASE_BOOT_DONE`。第三方应用组动态读取 `/etc/init/apps`，随后 `EXT_APPS_STARTED → init-done → INIT_DONE`。 |

缺少板级就绪条件时，要从最早的缺口排查。原版的擦除、刷写、设备锁、联网、重启与首次启动写入均未放入实验。未发送虚构的 BME、解锁、联网或整机完成信号。

## 首批交接

这是显式选择的 7.3.9 离线 RAM 回放。正常桌面、常驻安装和其他机型沿用原有启动路径。

1. 外层 6T PID 1 负责电源、USB、内存文件系统、硬件、超时和返回引导程序。系统总线通过 `ListNames` 后，启动隔离的 PID、挂载与 UTS 命名空间。内部 PID 1 是原版 ARM32 `/sbin/init`。原版 `initctl`、libnih、libnih-dbus 及 `load-launcher.sh` 逐项核对原件。两个原版 D-Bus 进程仍由外层管理，使进程号查询能够覆盖两侧。桌面和服务共用离线网络命名空间，保留 SmartSearch 的抽象 Unix 套接字。
2. [构建器](upstart.py)把 12 个任务的适配配置和 8 条适用的强制检查只读挂入内部 `/etc/init` 和 `/etc/init.conf`。完整零售卷中的原件不变。保留任务名、停止条件、优先级、正常退出和 `respawn limit 3 300`。移除任务失败后重启整机的指令。6T 用固定的任务与程序配对启动用户进程，清空附加组，切换为 UID/GID 1000。Aegis 会话与授权模型仍待移植。
3. `initctl emit runlevel RUNLEVEL=2 PREVLEVEL=N` 触发 `group-dbus`，后者通过原版 `start` 启动 GConf。外层随后启动会话总线和桌面。Home 启动后，板级事件 `fajita-home-started` 启动表示本次会话存续的 `xsession` 任务。它的 `started` 事件触发两个组。原版调度脚本按顺序启动文件扫描、OHM 会话代理、contactsd、commhistoryd、剪贴板和 SmartSearch。网络应用组仅启动离线 FeedEngine。对应的手工启动和直接子进程回收在该模式下停用。
4. [Rust 监督代码](upstart/lib.rs)核对父子关系、命名空间内外的进程号和唯一属主。[C 绑定](upstart.h)负责命名空间、挂载、进程、文件描述符和系统调用。主机再次比对 `initctl list`、程序和库、身份、总线名称与原有界面验收。结束时 `stop xsession` 触发会话任务的原始停止条件，`core_shutdown` 停止 GConf。全部任务须回到等待状态。

## 构建和验收

使用[已配对 6T 的流程](README.zh-CN.md)，在离线 7.3.9 中文桌面构建命令中加入以下一组参数。每个实验使用新目录。媒体回放还要准备[第二阶段的完整只读载荷](pr13-layer.zh-CN.md)。

| 目的 | 追加参数 |
| --- | --- |
| 本地联系人、通信历史和故障恢复 | `--offline --replay-739 history --pr13-upstart` |
| 图库、音频、播放列表 | `--offline --replay-739 media --pr13-layer "$PRIVATE/retail.z" --pr13-upstart` |

先用 `verify.py "$RUN" --rootfs "$ROOTFS" --check-shader` 核对原件和镜像。为每个已核验的镜像新建私有配对配置，保留机型、USB 身份与双槽预期，绑定本次镜像和扩展包摘要，设 `ui_check`、`upstart` 为真，媒体回放另设 `pr13_sha256`。执行配对预检，按 `--ui-check-once` 启动一次。返回后在前述验证命令上加 `--capture "$RUN/status" --require-hardware --probe history` 或对应的 `--probe media`。单独核对配对返回记录和双槽。恢复默认路径时直接选择已有普通离线镜像和对应配置。

验收包含启动前、系统服务就绪、会话就绪、回放结束和停止后五次任务清单。历史回放只在界面回放正常结束且合成记录写入进程成功退出后测试剪贴板异常退出。通过内核进程描述符限定到本轮剪贴板实例，禁止按进程名批量发信号。媒体回放只做正常停止。所有过程均限临时 RAM，原版应用和素材不变。

## 诊断记录

- 首轮把服务就绪检查串在动画轮询前，欢迎动画延迟 10,356 ms。等待服务时继续轮询原版 MProgressIndicator，保留 6,000 至 8,000 ms 的原有窗口（不含上限）。有一次首帧缺少显示匹配，仍按失败保留。把慢速服务观察移到现有显示与进程检查之后再验证。
- 独立网络命名空间使桌面看不到 SmartSearch 的监听器。共享离线网络命名空间后监听恢复，索引仍为空。文件扫描器反复写入并查找应用目录，回放结束仍没有首次扫描和语言标记。保留独立的受限 `/dev`，仅把两侧的 `/dev/shm` 接到同一块易失存储，随后两个标记和索引均正常生成。未切换 Tracker 后端或修改原程序。诊断时扫描器也报告过 HAL 初始化失败，未据此认定 HAL 已完整恢复。
- 显示进程退出和结束记录可能乱序。历史回放依据最终 Home 帧、桥进程和记录写入进程的真实退出状态开始故障检查。主机仍单独要求结束记录成功。
- 第二阶段的只读卷晚于系统总线挂载。媒体实验仅在外层将 `/usr`、`/etc` 设为共享挂载点，内部以单向传播接收文件绑定。逐项核对文件系统、inode、非空内容和只读标记，内部任务配置和设备挂载不会反向传播。

## 2026 年 12 月 29 日的 6T 专项验收

两份最终镜像的独立 `--compare-with` 重建均一致，且通过 `verify.py` 的原件、着色器和真机回放校验。两次均由原版 Upstart 管理 8 个服务，停止后 12 个任务全部回到等待状态。内核错误计数为零，自动返回后 A、B 两槽状态不变。

| 回放 | 启动镜像（字节） | 欢迎动画（Home 启动后） | 画面回读 | 返回耗时 |
| --- | ---: | ---: | ---: | ---: |
| 通信历史 | 59,600,896 | 6,041 ms | 22 | 159 秒 |
| 完整卷和媒体 | 59,641,856 | 6,012 ms | 15 | 227 秒 |

- 17 次历史窗口观察覆盖联系人改名、通话记录、未读和已读变化、会话更新与清理。使用合成记录，未拨号或发送消息。剪贴板连续三次取得新进程号，第四次异常退出后保持停止。随后原版 `initctl start` 成功启动新实例。
- 完整卷以只读方式挂载，加载耗时 80,924 ms，服务侧确认 11 项相同的只读绑定。图库用同一进程打开两张照片。音乐用同一进程播放单曲、按顺序播放列表中的两项并再次打开单曲。五次操作均滑回 Home。
- 主机公开套件共 963 项，按原规则跳过 3 项原件检查。含本机原件的 46 项定向测试全部通过。另用新校验器复核第二阶段未启用 Upstart 的媒体记录。以上为自动专项验证，未做人工目视、触摸、整套 L4 或常驻安装验收。

## 下一批

两条总线、DSME、MCE、传感器、Xorg、合成器、Home、输入法与反馈仍由原有路径管理。下一步先验证两条总线的按需激活与跨命名空间身份，再用真实的设备就绪条件逐组交接。保留当前默认启动和所有异常退出记录。完整 `INIT_DONE`、设备锁、首启和关机充电均待单独验收。
