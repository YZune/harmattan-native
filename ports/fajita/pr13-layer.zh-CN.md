# 在一加 6T 的 RAM 中承载完整 PR1.3

[English](pr13-layer.md) · [第一阶段审计](pr13-audit.zh-CN.md) · [分阶段方案](../../docs/pr13-port-plan.zh-CN.md)

## 减法式 OverlayFS RAM 根目录（`--pr13-overlay`）

[离线桌面](README.zh-CN.md#离线构建)、[日常 RAM 桌面](hardware.zh-CN.md#日常-ram-联网)和离线[核心回放](gles.zh-CN.md#739-合并专项)都会自动选择此根目录。五项核心脚本为 Motion、Interaction、Settings、Apps 和 Desktop。仍可显式传入 `--pr13-overlay` 要求使用此路径。需要关闭无线时请加 `--offline`。普通日常版使用无线内核包和自己的配对配置。常驻桌面和 USB Power 演练使用相同的 OverlayFS 根目录。Mac 助手和隔离专项使用独立 RAM 构建。

**复用下层。** 构建器依次查找 `--pr13-layer FILE`、`HARMATTAN_PR13_LAYER` 和 `PACKAGES/retail.z`。否则复用输出目录旁的 `.harmattan-pr13/retail.z`，首次从锁定的 `--rootfs` 生成。可通过 `HARMATTAN_PR13_CACHE` 指定输出卷上的私有共享目录。冷重建从参考构建旁查找。指定的输入缺失、缓存不完整或核验失败都会停止构建。缓存与镜像库共用一份封存文件，务必保密，请勿原地修改硬链接。

**外层文件。** 当 `pr13_overlay.boot_files=1` 时，[启动程序](overlay_boot.py)将下层挂载前需要的六份原件放入 initramfs，合计 2,240,837 字节。它们是 BusyBox、`ld-linux.so.3`、`libc.so.6`、`libgcc_s.so.1`、`libjpeg.so.62` 和 `nokia-logo.jpg`。加载器核验并挂载下层后，从 `/run/pr13/lower` 逐个绑定其他板级客户端的输入文件。两项 Qt 检查随后在会话总线启动前运行。[硬件包](hardware.py)提供板级驱动、固件和适配器，包括 Xvid 解码器。原版桌面与服务使用合并后的目录树。核验时按锁定的 ext4 复查外层原件和挂载清单。早期不带此标记的面板镜像沿用原有检查。

**音乐。** OverlayFS 会话仍由[会话工作进程](session.h)监督 `qmafw-dbus-wrapper`。子进程核验并进入 PID 1 使用的合并根目录，降权至 UID 1000，随后在其中运行原版播放器后端。后端直接读取客体中的 QMAFW、Qt 和 GStreamer 插件。[板级绑定](upstart.py)提供 `libfajita-media.so` 及 `/usr/lib/fajita-mpi` 下的解码器。Apps 按原版 `/usr/share/sounds/ring-tones/` 路径建立歌曲索引。带编号的 `/etc/tone*.mp3` 仅供外层 `/bin/music` 通过挂载读取。这套布局无需单独打包音乐组件。[Apps](apps_replay.py) 核验播放器后端的根目录与进程归属、实际播放进度、解码 PCM 和静音 PulseAudio 流。

**配对证据。** 先核验 `boot.img`、`hardware.gz`、`retail.z`，在私有配置中锁定三份摘要。下层字段用 `pr13_sha256`，启动方式用 `upstart="networks"`。每次请求只用一次，采集目录为 `BUILD/status`。接收器检查传输、只读挂载和合并均先于客体总线启动。`verify.py --capture` 核对原版任务快照、受监督进程归属、FIFO、`CELL_WAIT`、显示、音频和播放器退出。原版播放器上传六个纹理，在请求停止前先转入 `NULL`。旧加法镜像仍按原有 `CELL`、时限和纹理数检查。核心回放等待客体 `INIT_DONE` 后才执行动作。以上检查无法确认动画信号发送者、屏幕可见性、人工触摸、听感或 L4 验收。

`pr13_layer.py` 默认在锁定原版 ext4 的私有克隆上移除[三款可选游戏的目录](../../core/pr13/exclusions.py)。用 `--full` 可保留完整的 4 GiB。裁剪时预留 9.25 GiB，其中 1.25 GiB 用于保留传输文件。请将生成的 `.z.json` 与裁剪文件放在一起。组装和验证分别用独立锁定的摘要核对解码内容。如结果不一致，请用 e2fsprogs 1.47.4 或加 `--full` 重建。

**2027 年 1 月 1 日首次裁剪（历史记录）。** 原先的 `debugfs unlink` 会留下仍占用空间的游戏文件，自动修复时会把它们重新链接到 `lost+found`。改用 `debugfs rm` 删除，缩容前及生成 `e2image -ra` 稀疏副本后均用 `e2fsck -f -n` 只读检查。两次构建的 345 页镜像逐字节相同，解码后 1,447,034,880 字节，传输 461,138,718 字节。仅移除三个游戏目录及其内容，共 2,623 条路径。初次比对覆盖类型和权限、UID、GID、大小、普通文件内容、符号链接目标及硬链接分组。后来复查发现，`resize2fs -M` 改写了 21,175 条保留路径的 `ctime` 和 1,465 条的 `mtime`。另计的根目录两项也都改变。

**时间戳修复后的主机检查。** 打包工具先核对路径和硬链接分组，再在缩容后的克隆上恢复时间戳。两次独立打包的描述符和传输文件完全一致，均为 345 页，传输 461,141,368 字节。保留的 49,262 条路径在上述检查项上均与原盘一致。所有保留路径及根目录的 `atime`、`mtime`、`ctime`、`crtime` 原始字段和扩展字段全部匹配。原盘与修复盘都没有行内或外置扩展属性。新组装须使用修复盘（`3a5cac89f1a5`）或 `--full`，沿用下方打包命令并指定新输出路径。旧裁剪盘（`a4b3a7928028`）仅供复核已有镜像。

Rust 分页加载器（`retail_layer/lib.rs`）支持任意 `1..=1024` 个 4 MiB 页。启用 `--pr13-overlay`（需 `build_linux739.py --overlay` 导出的 `overlay.ko`，或通过 `--overlay-module PATH` 指定）后，`load-pack` 将只读 loop ext4 挂载到 `/run/pr13/lower`，将板级覆盖层 `/pr13-board`（含转换后的 D-Bus 策略、`aegis-exec`/`aegis-session` 垫片及由 `/etc/pr13.whiteouts` 生成的字符设备 `0/0` whiteout）作为上层只读 lowerdir，再叠挂有界 512 MiB 易失 tmpfs upperdir 到 `/run/pr13/merged`，逐项校验所有屏蔽路径均返回 `ENOENT` 且 `defaults.list` 可读，并输出 `PR13 overlay=1 pages=... whiteouts=... merged=1 ...`。`up_child()` 中原版 `/sbin/init --verbose` 通过 `chroot` 进入 `/run/pr13/merged`。

离线 D-Bus 适配保留原版激活目录、系统总线账户（`messagebus`）和认证方式。原版 77 个配置中有 43 个策略文件需要转换 Aegis 规则或调整 Unix 身份。保留原有拒绝规则，仅按实际调用方的 Unix 身份授权已适配的例外。计入两份主配置和最后加载的两份强制本地策略，105 个投影文件中有 47 个与 D-Bus 有关。账户适配保留全部 39 个用户和 67 个组，锁定密码登录，只把桌面用户和 PulseAudio 的身份映射到板级 ID。

### 2027 年 1 月 1 日配对离线 RAM 检查

**第十六版（`11204a557f70`）首次同时核实了提前采集的等待记录、连续的启动 PCM 和反馈唤醒模块归属。** 工作进程在 84,271 毫秒记下等待，早于原定的 91,404 毫秒截止时间。首次排空 PCM 缓冲区时记录到 104,448 帧，`gaps=0 interrupted=0`。`FeedbackWakeup` 插件由受监督的 `meegofeedbackd` 进程加载，UID 和 GID 均为 1000。未请求振动。

第十四版写入等待记录比截止晚 2,580 毫秒。第十五版（`44ba43b3971d`）在较早一次轮询中记录了等待，首次报告 `MODE desktop=ready`。第十五、十六版的 120 秒普通离线面板会话都以状态码 0 结束，分别记录到 223 和 221 次更新。原版 `mcompositor` 加载了 Nokia Swipe。首次使用和离线 HAL 检查通过。ICD2 在断开状态下持有四个名称。BlueZ 无适配器，未开启无线。

两次会话的[定向审计](audit_pr13.py)均核实了 36 个受监督进程在内外 PID 命名空间中的身份和两条总线各 14 个名称的归属。每次均有 9 份清单，每份 92 项任务。最终快照中 68 项为 `start/running`，其中 45 项有主进程 PID。会话与最终快照中均有主进程的 39 项任务均未更换 PID。关机后所有任务均为 `stop/waiting`，会话已清理，Mapper 和 TrackerStore 均已退出。

**验收仍待完成。** [合成器检查](compositor.py)要求观测到至少 10 次缓冲区交换。第十五版最后一次采样为 `swaps=10`，第十六版为 `swaps=3`。第十六版的观测值未达到门槛，无法据此推定整个会话的帧数。第十五版音频计量为 `interrupted=1`，也未记录反馈唤醒模块映射。

冻结的 `verify.py --capture` 因缺少旧板级任务的 `CELL` 记录而拒绝了两份报告。另行[核对播放器](startup_audio.py)也发现三项未满足旧判据。退出用时分别为 26,131 和 26,077 毫秒，超过 17,500 毫秒上限。两版均记录了六个纹理，旧判据要求三个。两版的 `MPI stop` 均记录在转入 `NULL` 之后，旧判据要求在转换前。

Tracker 停止任务的退出码、`boot-complete` 和启动信号来源仍未核实。光照为 0 勒克斯时，光线探针缺少 Qt 时间戳，以状态码 7 退出。[普通离线面板](verify.py)要求 `frames.json` 为空。未保留截图，未记录手动触摸。屏幕可见性、听感、在线网络和 L4 均未验证。

第 1–16 版均只读挂载首次裁剪的 345 页镜像，核实了 80 个屏蔽路径，返回后 A/B 状态未变。全部 130 份列表均与任务清单一致。前 14 版均未通过定向会话审计。

**第十七版（`c381bbc7b5a0`）首次在配对设备上使用恢复时间戳的镜像。** 修复后的原版层挂载耗时 38,112 毫秒，核实了 80 个屏蔽路径。120 秒离线面板会话达到 `MODE desktop=ready`，以状态码 0 结束，记录到 224 次更新。返回后 A/B 状态未变。原版合成器加载了 Nokia Swipe，达到 10 次缓冲区交换的观测门槛。启动影片在 4,125 毫秒内播放了 101 帧。首次排空 PCM 缓冲区时记录到 102,400 帧，`gaps=0 interrupted=0`。首次使用、离线 HAL 和断网状态检查通过。

9 份清单均含 92 项任务。最终快照中有 68 项运行，45 项有主进程 PID。39 个持续运行的进程 PID 均一致，关机后所有任务均已停止。首次[任务审计](audit_pr13.py)报告 `wrong overlay observation order`。[面板轮询](panel_report.h)间隔为 340 毫秒。第十七版在 PID 1 回收显示桥（`EXIT bridge=0`）前读到 `END status=0`，第十五、十六版则在同步关停完成（`VIEWER_EXIT=finished`）后读到。两个标记之间不轮询。修正审计顺序后，离线复核同一份报告，核实了 36 个受监督进程在两个 PID 命名空间中的身份、两条总线各 14 个名称以及反馈唤醒模块归属。

冻结的 `verify.py --capture` 仍因缺少 `CELL` 记录而拒绝该报告。退出用时 26,134 毫秒、六个纹理和停止顺序仍未满足播放器旧判据。0 勒克斯下光线探针再次以状态码 7 退出。未保留截图，未记录手动触摸。完整验收仍待进行。

#### 之前的定位结果和保留的板级改动

| 项目 | 按测试顺序排列的源码指纹 | 实测依据 |
| --- | --- | --- |
| GConf | `d458137533ec`、`3d10b89381be`、`ecf5bb61b296` | 写入失败，原版 BusyBox 也不支持尝试使用的 `stat -c`。板级在 RAM 内将已有的五个数据库节点交给会话用户后，中文和区域设置写入成功，日期和拼音设置回读正确。 |
| SystemInfo | `ecf5bb61b296`、`91b045d892e5` | `GetConfigValue` 报错 `Spawn.PermissionsInvalid`。[分派器](../../core/pr13/exclusions.py)仅以会话用户身份运行原版 `com.nokia.SystemInfo`，其余请求交给原版助手。服务声明和方法调用规则未变。机型和 ContextKit 电量检查通过。 |
| CSD | `c727de378ac3`、`3cf6a740820b`、`8388c5d7892e` | CSD 已写入 PID，但未持有 SIM 总线名称。`dbus_connection_unregister_object_path` 断言与内核缺少 `AF_PHONET` 时 GPRS 初始化失败的路径吻合。仅将 `/etc/default/csd-gprs` 的 `ENABLE` 改为 0，保留其他插件默认设置，SIM 名称归属检查通过。 |
| MCE | `8388c5d7892e`、`7b9c19331cd0` | 无线状态回读为 0。板级应用离线默认配置，并在 RAM 内将空的 `/var/lib/mce` 交给原版插件。状态文件交由原版插件自行创建。仅总开关开启，回读为 1。 |
| TouchSense | `4a75c7fc6deb`、`ca78900296c0` | 缺少 `/component/product` 键导致 FIFO 未能创建。[原版任务](../../core/pr13/overlay_jobs.py)改为核对已有的 RM-696 参数链接。FIFO 和反馈后端名称归属检查通过，未请求振动。 |
| 播放器 | `efceb114f9b5`、`03dc9012d8f8` | 对资源回调，[OHM 例外](../../core/pr13/exclusions.py)仅允许 `user` 对 `/org/maemo/resource/client0` 调用 `org.maemo.resource.client.grant`。播放器加载了 XImage、Xvid、MP3 和 PulseAudio 模块，播放到流末尾。FIFO 读取进程加载了原版 libc。 |
| ICD2 | `41e532685277`、`14c84e93e1b2` | [此次权限调整](../../core/pr13/exclusions.py)仅将 `org.freedesktop.NetworkManager` 的持有权限从 root 转给插件用户。第十四版首次确认同一进程同时持有此名称及 `com.nokia.icd`、`com.nokia.icd2`、`com.nokia.icd2.context`，会话总线无重名。 |

桌面还需为原版 sysuid 音量条和状态菜单补齐两个 OHM 授权回调。锁定的 PR1.3 库中，MProgressIndicator 使用的 `libresource-glib.so.0.0.18` 计数器从 0 开始，`libresourceqt.so.1.0.0` 的独立计数器从 1 开始。两个 sysuid 插件各创建一个 `ScaleButtonResource` 资源集。两种库都将资源集编号原样交给 `libresource.so.0.0.18`，由它将编号追加至 `/org/maemo/resource/client`。[桌面策略](../../core/pr13/dbus_subtractive.py)仅允许在 `client0`、`client1`、`client2` 上调用 `grant`。早期面板镜像仍只保留播放器回调。

### 最初屏蔽的 55 项任务复核

[登记表](../../core/pr13/exclusions.py)最初屏蔽了原版 147 项任务中的 55 项。四批共恢复 21 份声明，在当前叠加层中有 11 份保留原文，10 份有登记改动。全部 113 份可见声明中，62 份原样保留，51 份经过适配。Upstart 逐项判断启动条件，任务可以保持等待、退出或在没有主进程时保持运行。

| 首批原样恢复 | 原版任务的实际行为 |
|---|---|
| `klogd`、`syslogd`、`ssh`、`rich-core-dumps` | 各自检查的守护进程或脚本均缺失，也没有会触发轮转的旧日志。恢复四条强制检查和 `group-mce` 中的两条原启动命令。 |
| `sim-snitch`、`xsession/crash-reporter-daemon`、`xsession/bugreporter` | SIM 代理缺失时任务自行停止。崩溃报告任务以 99 正常退出。问题报告任务仍可能查询 GConf。三个可执行文件均不存在。 |
| `xsession/backup-framework` | 原程序存在，仅在有恢复记录、备份锁或恢复锁时执行。新建的内存用户目录中均不存在。 |

[主机检查](pr13_layer.py)会拒绝原盘或客体绑定意外引入上述七个程序。

| 第二批恢复 | 当批离线客体中的行为 |
|---|---|
| `aegis`、`no-bme`、`xsession/group-actd-daemons` | 原样保留。客体缺少 securityfs 目录和审计程序。充电任务缺失时原版回退逻辑发出 `BME_OK`，其两个接收方会擦除数据或开启交换，仍受屏蔽。关机充电组等待对应模式。 |
| `sysconfig-early`、`group-console` | 保留内存启动计数和首次启动标记，跳过板级挂载和 sysctl 写入。早期配置成功后由原版控制台组启动 Tracker 准备任务，核心关停时该组退出。 |
| `pvrsrv-watch` | 缺少 debugfs 时原脚本会在挂载或转储前退出。仅将退出码 0 视为正常，避免反复重启。 |

| 第三批恢复 | 当批离线客体中的行为 |
|---|---|
| `sysconfig-middle`、`sysconfig-late` | 保留机型提示、用户目录更新和每次启动的 `uniq_id`。只有取得有效产品键才设置隔离的主机名和 hosts 文件。跳过蓝牙写入、设备和 FIFO 设置、重复启动 DSME 及软件包更新。 |
| `ttyS0` | 客体缺少串口标志和串口设备。查询失败或缺少字符设备时沿用正常退出码 99，不开放串口登录。 |
| `group-system` | 原样恢复。在这一批中尚未调用 `rcS`，该组等待原版 `BASE_OK`。 |

原有的 `xsession/init-done` 保留启动条件和计数逻辑，只去掉无法读取的 N9 发布号查询和 CPU 调频策略写入。

| 第四批恢复 | 离线客体中的行为 |
|---|---|
| `timeconfig` | 按原阈值检查板级提供的 UTC 时间并回读时区。无效时返回失败，不访问 RTC 或设置时钟。 |
| `aegis-session` | 保留六条原版清空和设置命令。会话助手在 RAM 中保存环境和资源限制，不授予 Nokia 内核权限。 |
| `xsession/act-dead-charging-indicator` | 原版程序和声明均保留。只在关机充电模式触发。客体没有 N9 低功耗显示接口，仍屏蔽模式切换。 |

`sysconfig-early` 恢复调用经适配的 `rcS`，后者保留原权限 `0740`。脚本核对挂载后初始化 `utmp`，同步发出原有 `BASE_OK`。设备、内核和网络配置仍由板级管理。`group-system` 据此启动 `aegis`、`aegis-session` 和 `timeconfig`。四项均随核心关停退出。

| 仍屏蔽的 34 项 | 原版行为及复核条件 |
|---|---|
| `aegisfs` | 内核将 FUSE 编译为模块。客体缺少 `/dev/fuse` 和受保护的凭据存储。 |
| `bme`、`dsme-thermal` | 控制充电或改写温控设置。6T 板级负责电池和热管理。 |
| `hal`、`udev`、`udevtrigger` | 设备探测和事件重放需要隔离。HAL 使用 `--retain-privileges`，默认 FDI 规则会启动 BME 插件。 |
| `infoserver`、`stserver`、`stserver-normal` | 三者都先要使用 PhoNet，[6T 内核配置](kernel739/fajita.config)未启用该协议。信息服务还依赖 CAL。自检服务使用 `-z` 时会在预期的 `SIGSTOP` 前退出。 |
| `sgx`、`xsession/extra-modules` | N9 的 PowerVR 驱动和 OMAP 模块与 6T 硬件不匹配。 |
| `xsession/mxt-configure` | `mxt_configure.sh` 固定访问 I²C 设备 `2-004b`。配置不同时可能写入控制器的非易失设置并复位控制器。 |
| `select-usb-module`、`xsession/usb_moded`、`xsession/wl1271-cal` | 会切换 USB 功能或校准 TI 无线芯片。须保留配对 USB 和离线无线隔离。 |
| `dnsmasq` | 客体与板级共享网络命名空间。检查是否仅有 `lo` 的独立诊断未在当前叠加层执行，也无法证明 `127.0.0.1` 可用。原配置读取五个 `resolv.conf*` 文件，并接受经 D-Bus 设置的上游服务器。 |
| `xsession/pkgm-timed-checks`、`xsession/immvbsd` | 定时刷新软件包缓存和接收 UDP 广播后连接主机的桥接服务均需复核网络边界。本机触觉使用 `immvibed`。 |
| `group-local-test-mode`、`testserver`、`ttyUSB0`、`rich-core-pattern` | 工厂模式和 USB 串口登录需要隔离。即使缺少转储辅助脚本，证书检查通过后仍可改写内核的 `suid_dumpable`。 |
| `check_malf`、`check_wipe`、`flash-check`、`mount-home`、`enable-swap` | 故障处理可切换 USB 并重启，其余路径可能擦除、刷写、修复分区或启用交换。存储和恢复操作留在客体外。 |
| `rc-default`、`runlevel-switch`、`boot-watchdog`、`reboot`、`reboot-failsafe`、`shutdown`、`shutdown-failsafe` | 启动状态处理、超时和关机路径均可能强制重启或断电。配对返回仍由外层监督器管理。 |

**首批配对 6T 实测，第十八版（`3222e8f3e9c6`）。** 348 项主机测试全部通过，镜像已对照锁定原盘核验。离线会话挂载 345 页，核实了 72 个屏蔽路径，通过 `CORE`、`PACK` 和 `SESSION_BUS`，达到 `MODE desktop=ready`。9 份清单各有 100 项。最终 69 项为 `start/running`，45 项有主进程，39 个持续运行的进程 PID 均未变。恢复的 8 项中，`rich-core-dumps` 显示运行但无主进程，另 7 项等待。

审计核实了 36 个受监督进程和两条总线各 14 个名称。关停后 100 项全部停止，A/B 状态未变。旧 `CELL` 和 MPI 判据仍未通过。目视可见性和 L4 仍待验证。

**第二批第十九版（`dd69791c06eb`）未通过。** 共 10 份清单，每份 106 项。通常的 `session` 清单缺失，多出 `missing` 和 `stalled` 两份。首次启动标记使桌面组在放行加载队列前等待 5 秒，平时为 1 秒。观察结束时，队列第 16 项 `tonegend` 仍在等待，系统总线上的 `com.Nokia.Telephony.Tones` 没有属主，检查返回 4。最终清单仅确认进程已运行。虽有桌面就绪标记且 A/B 状态未变，该次仍判失败。后续将保留原版时序，按队列实际进度核对进程和总线归属。

**第二十版（`d22990d2357d`）仍因证据不足未通过。** 仅当叠加层客体内的 `/var/run/first-boot` 是 root 所有的普通文件时，才为这 4 秒增加最多 80 次轮询，每次间隔 50 毫秒。修正旧审计对提前运行的 `group-console` 的误判后，复核确认 9 份清单各 106 项，两条总线各 14 个名称，`tonegend` 进程持有 `com.Nokia.Telephony.Tones`。桌面就绪，关停后全部任务停止，A/B 状态未变。前 1,024 次日志读取未捕获 `MPI stop`。与第十六版相同，GLES 末次采样为 `swaps=3`，未达 10 的门槛。

**第二十一版（`a171a57d82c5`）。** 446 项主机测试全部通过。离线 6T 核实了 66 个屏蔽路径，报告 `first_boot=1` 和 `MODE desktop=ready`，但 `boot-complete=-1`。9 份清单各 106 项，最终 70 项运行，45 项有主进程，39 个持续运行的进程 PID 均未变。审计核实了 36 个受监督进程、两条总线各 14 个名称和 PulseAudio。关停后全部任务停止，手机正常返回，A/B 状态未变。

播放器日志记录了 1,005 次波形上传、101 次影片上传和 `MPI stop=1`。原版合成器加载了 Nokia Swipe，GLES 末次采样为 `swaps=3`，未达 10 的门槛。旧 `CELL` 和 MPI 判据仍未满足，`--capture` 仍拒绝该报告。目视可见性和 L4 仍待验证。

**第三批第二十二版（`1601dfd67c12`）。** 454 项主机测试、锁定原盘和镜像校验均通过。6T 挂载后核实了 62 个屏蔽路径，桌面就绪，首次在同一次运行中记录到 `first_boot=1` 和 `boot-complete=1`。原版合成器加载了 Nokia Swipe，GLES 采样达到 `swaps=10`。

9 份清单各 110 项。`sysconfig-middle` 和 `sysconfig-late` 分别从 `system` 和 `devices` 快照起处于运行状态。`ttyS0` 保持等待，`group-system` 仍在等 `BASE_OK`。首次审计拒绝了 `group-networks` 处于 `post-start` 时的 `session` 快照。按原版启动顺序，此时 `bluetoothd` 已运行，`icd2` 仍在等待。修正审计后重放同一份报告，确认末次检查时蓝牙进程 PID 未变、控制器未开启，9 份清单、36 个受监督进程和两条总线各 14 个名称均通过复核。最终 72 项运行，45 项有主进程，40 个持续运行的进程 PID 均未变。关停后全部任务停止，A/B 状态未变。旧 `--capture` 仍未通过，未做 L4。

**第四批第二十三版（`8f30b586b57a`）未通过。** 461 项主机测试通过。6T 首份快照中，`group-system`、`aegis`、`aegis-session` 和 `timeconfig` 均已运行，关机充电指示器保持等待。叠加层有 59 个屏蔽路径，10 份清单各 113 项。

观察器拒绝了提前运行的 `feedengine`。该进程在 `missing`、`stalled` 和 `final` 三份快照中的 PID 一致。缺少 `session` 快照后，观察器跳过了后续进程检查。总线查询返回 0，但总线归属、PulseAudio 客户端身份、播放器交接和反馈仍缺少完整证据。另有独立的光线探针异常，0 勒克斯时 Qt 再次缺少读数，探针以 7 退出。

报告记录了 `boot-complete=1`、桌面就绪，以及加载 Nokia Swipe 后的 `swaps=10`。最终 76 项运行，45 项有主进程。关停后 113 项全部停止，A/B 状态未变。旧 `--capture` 仍未通过，未做 L4。

**第二十四版（`6a6818583d90`）。** 462 项主机测试通过，9,834 个文件已对照原盘核验。配对 6T 离线运行 120 秒，挂载 345 页，核实 59 个屏蔽路径。实测 `first_boot=1`、`boot-complete=1`、`MODE desktop=ready`，加载 Nokia Swipe 后采到 `swaps=10`。四项系统任务和充电指示器的状态与第二十三版一致。尚未核实所有使用方是否都继承了 `aegis-session` 的五项设置。

设备端观察器允许原版任务并发推进，在最终快照复核先前已看到的服务身份。首次主机审计拒绝了 `group-networks` 处于 `post-start` 时的快照。此时 BlueZ 已运行，`icd2` 在 `start/pre-start` 阶段显示的是准备 PID 文件的临时脚本进程，守护进程身份须以后续主进程为准。

修正主机审计后（`79fbcd79dba4`），166 项定向复测通过。离线重放同一份报告，核实了 9 份各 113 项的清单、36 个受监督进程和两条总线各 14 个名称。最终 76 项运行，45 项有主进程，40 个持续运行的进程 PID 均未变。全部任务停止，返回后 A/B 状态未变。21 项定向组件检查均通过，涵盖传感器、PulseAudio、反馈和合成器。

旧 `--capture` 仍因缺少 `CELL` 而失败，原版动画的退出时长、纹理数和停止顺序仍未满足判据。Tracker 停止返回码和动画信号尚未核实。未做目视、触摸或 L4 验收。

### 构建离线面板镜像

```sh
python3.12 -B ports/fajita/pr13_layer.py --rootfs "$ROOTFS" --out "$PRIVATE/retail-trimmed.z"
```

按[6T 离线构建说明](README.zh-CN.md#离线构建)准备配对面板镜像。复用这份文件时附加 `--offline --pr13-layer "$PRIVATE/retail-trimmed.z"`。用锁定的内核和 `--bluetooth --overlay` 构建，单独锁定原内核包旁的额外模块。此路径仅用于已配置的离线 RAM，不给无线硬件或控制器上电。每次使用新的构建目录和一次性配对配置。

原版 init 直接读取合并后的 `/etc/init`。镜像不生成合成的 `etc/board-jobs` 任务树，也不打包按动作选取的文件集。原版 147 项任务中，[登记表](../../core/pr13/exclusions.py)排除 34 项。保留的 113 项中，62 项逐字节保留，51 项有[登记改动](../../core/pr13/overlay_jobs.py)。单独的 `/etc/init.conf` 保留所有未屏蔽路径的强制检查。硬件访问沿用已有的 6T 适配组件，仅绑定指定运行目录和经过核验的板级文件。

会话助手核对原版总线任务发布的地址和 PID 后才导出，不模拟 Nokia LSM。电量插件可发布来自 6T 提供方的只读状态，仍屏蔽 N9 充电守护进程。校验时传入锁定的原盘，重新生成板级文件并检查每个目标路径。构建、挂载、进入桌面三项分别记录证据。

## 早期只读实验与边界

2026-12-29，用已配对的 6T 和锁定的 Linux 7.3.9 完成只读承载实验。设备能挂载完整的 4 GiB 零售 ext4，保留原版文件数据、目录、链接、属主、模式、时间戳和扩展属性。现有 6T PID 1、硬件扩展、临时用户目录和原版 mcompositor 桌面继续工作。没有切换系统根目录，没有启动零售 Upstart 或批量启动原版硬件服务。当时普通桌面不带这个载荷。

实验把两个问题分开。所有原版文件都随只读层抵达设备。桌面进程能看见哪些路径，由本批审核过的绑定决定。若把整棵原版目录直接挂在 6T 的驱动、启动脚本或总线策略之上，就会遮住当前启动所需的文件。接下来的扩展单位是原版提供方及其关联项。每批都要复核例外和调用结果。

## 普通桌面中的三个动作

切换 OverlayFS 前，普通离线和日常 RAM、常驻候选及已配置回放共用这套[打包规则](media_pack.py)。仅独立的 Media 和 Local Actions 专项仍沿用此方式。与下文的只读实验共用同一份原版声明和选取结果。直接把 3 个隐藏入口、2 份 XML、2 个 MServiceFw 插件、Tracker 的播放列表提取器、`/etc/magic` 和 `magic.mgc` 放在原路径，另保留原版相对链接。10 个文件合计 1,896,069 字节。清单标记为 `pr13_media=true`。检查路径、文件权限、原件摘要和链接目标。无需传输完整文件系统或在会话启动时挂载文件。启动归档沿用原有属主和时间戳规则，完整的零售元数据仍以只读层为参照。

`--offline --replay-739 media` 单独使用时走已配置的 PR1.3 启动链，要求到达 `INIT_DONE`。只有此专项及下文的隔离媒体回放加入 52,904 字节的原版 `lca-tool` 和临时测试列表。用普通用户触发内容动作。除以下图库判据外，还要确认首次单曲对应的唯一 Music 启动记录和服务属主一致。分开记录总线请求、前台窗口和播放器打开的文件。尚不能据此定位插件内部的每次调用。见[专项验收](gles.zh-CN.md#专项验收)和[路径审计](pr13-audit.zh-CN.md)。

**2027 年 1 月 1 日，媒体专项。** 源码指纹 `b568c155df16`，Linux 7.3.9。普通中文离线、英文离线、中文日常 RAM 和日常常驻 USB 演练包均通过原件与声明核对，缺少目标的默认键由 60 个降至 12 个，缺失目标由 9 个降至 6 个。四份启动包分别为 60,317,696、58,159,104、59,817,984、59,932,672 字节。仅在主机核对日常和常驻包。复查此前两份隔离回放的五次动作、冷启动和窗口轨迹，仅用于对照。

配对 6T 的离线专项启动包为 60,362,752 字节。独立冷构建和 A/B 返回核对通过。36 项服务和 `INIT_DONE` 达标后，五次默认动作、15 帧和五次滑回均通过。图库两次从触发到前台分别为 329,734 和 205,450 微秒，进程与窗口均复用。单曲、列表和再开单曲始终由同一 Music 进程接收，播放器依次打开 1 → 3 → 4 → 1。只覆盖上述样本及自动回读。人工可见性、触控、听感和其余格式待验。L4 待验，另一个批次只完成 AppGL 后即停止，未启动已备好的 Motion 镜像。

## 容量和开销

| 实测项 | 结果 |
|---|---:|
| 原版 ext4 长度 | 4,294,967,296 B |
| 原版普通文件按 inode 去重 | 1,744,018,459 B |
| 独立的 USB 只读载荷，含长度字段 | 1,075,438,040 B |
| 启动包里的 1,024 条分页记录 | 69,632 B |
| 6T 上后备文件实际分配 | 1,874,329,600 B |
| 只挂载时的启动包 / 硬件扩展包 | 59,703,296 / 103,145,867 B |
| 从发出请求到挂载并首次读取 | 80,869 ms |
| 其中首次打开并读取 defaults.list 前 32 字节 | 1,098 µs |
| 主机重打包并完整解码校验，墙钟 / 进程峰值 RSS | 27.36 s / 77,725,696 B |

重复生成的传输文件逐字节相同。真机计时包含 USB、解压、读回和挂载，未计入常规硬件包和界面启动。后备文件分配量不代表整机内存峰值。首轮只挂载并进入桌面，未操作屏幕，GLES 交换次数仅 3 次，低于 10 次的门槛。保留这次失败，不能据此判定完整桌面通过。多出的约 81 秒和 1.75 GiB 后备空间使这个实现适合验证，暂不作为日用默认值或常驻布局。

以下在主机上按每个普通 inode 第一个排序路径归类，各文件单独做 zlib 级别 3 压缩。分类用于估算拆分收益，不等同于按 ext4 页传输的实测大小或分组传输时间。

| 类别 | 普通 inode 数 | 原始字节 | 分文件压缩字节 |
|---|---:|---:|---:|
| 基础系统及其他 | 21,769 | 711,131,845 | 311,357,592 |
| 应用与资源 | 18,418 | 212,372,819 | 143,454,871 |
| 语言目录 | 3,802 | 40,327,796 | 14,002,639 |
| 三个大型游戏目录 | 2,604 | 780,185,999 | 613,936,720 |

## 构建、传输和回退

以下命令用于独立的只读媒体实验。

1. 用[锁定原件](../../docs/guest-inputs.zh-CN.md)生成本机私有文件。下面的变量分别指向零售 ext4、持久保留的私有证据目录以及新的回放构建目录。从仓库根目录运行，先按[资源预算](../../docs/build-from-scratch.zh-CN.md)预留常规构建空间，每个独立载荷再预留至少 1.25 GiB。
2. 在[现有配对流程](README.zh-CN.md)的 7.3.9 离线桌面构建中追加 `--pr13-layer "$PRIVATE/retail.z"`。手动媒体绑定实验还需显式添加 `--pr13-media`。普通桌面省略该选项时使用 OverlayFS。隔离专项保留 `--pr13-layer` 并加 `--replay-739 media`，启用媒体绑定和专用测试数据。每次构建使用新目录。禁止与无线、常驻、救援、其他专项和伴侣会话混用。
3. 分别核对启动包、硬件包、层和原件的摘要。沿用已确认的机型、配对、USB 和 A/B 状态，在该镜像的私有配置中增加 `pr13_sha256`，值等于载荷的 SHA-256。自动回放还需要 `ui_check` 和一次性 `--ui-check-once`。执行配对检查，使用构建目录下的 `status`。任何异常都停下，保留请求、回执和失败证据，不重复使用请求。
4. 仅在正常返回后用下面后两条命令复核自动专项和文件清单。人工模式不用 `--probe media`。普通配对回退使用原先的镜像和匹配配置。整层、绑定和测试数据随 RAM 会话结束消失，未向手机持久分区写入。

```sh
python3.12 -B ports/fajita/pr13_layer.py --full --rootfs "$ROOTFS" --out "$PRIVATE/retail.z"
python3.12 -B ports/fajita/verify.py "$RUN" --rootfs "$ROOTFS" --check-shader \
  --capture "$RUN/status" --require-hardware --probe media
python3.12 -B ports/fajita/audit_pr13.py --rootfs "$ROOTFS" --measure-groups \
  --image media="$RUN" --out "$PRIVATE/media-audit"
```

[主机工具](../../tools/host/retail_layer.py)按 4 MiB 分页。每页记录原件和压缩数据的摘要，整份原件再次对照输入锁。主机只在收到一次请求后按顺序发送。设备上的 [Rust 加载器](retail_layer/lib.rs)先核对启动包内的长度和压缩数据摘要，再解码、核对明文、跳过全零块并读回全部页面，包括空洞。独立阶段限时 120 秒，不改普通回放阈值。[C 接口](retail_layer.h)连接现有 USB、内核摘要、zlib 和 Linux 挂载调用。后备文件位于专用 2 GiB tmpfs，打开只读 loop 后移除文件名。ext4 使用只读、禁止设备和特权位、禁止日志回放的挂载选项。只在目标不存在时按同名路径绑定，逐个复核只读标志。

## 从原版声明恢复跨应用入口

[选择规则](../../core/pr13/media_actions.py)读取原版 defaults.list 的全部 108 个键、18 个目标。对本批的 GalleryInterface 与 MusicSuiteService，从原版声明列出所有相关入口，检查隐藏属性、方法、XML 接口、插件、激活文件和原版 invoker。原版桌面入口、图标、defaults.list、mimeinfo.cache、应用程序和播放引擎保持原样。新增的入口都保留原版隐藏属性。

| 原版入口 | 关联键 | 原版方法 | 判据 |
|---|---:|---|---|
| galleryserviceaction | 15 | showMediaInFullScreen | 冷开和复用图库，两张不同照片逐像素相符 |
| musicsuiteinterface | 27 | play | 曲目内容、播放器文件和再次打开 |
| musicsuiteplaylistinterface | 6 | playPlaylist | M3U 的实际解析、两首文件依序打开、播放画面与退出 |

静态核对发现默认关联无目标的键从 60 个降到 12 个，缺失目标从 9 个降到 6 个，改写的键为零。剩余的是按号码打开联系人、showmessage、videosheetplayerinterface、morpheus、ovistoreclient 和 web-search-generic。目标存在只能证明查得到文件，不能推断每种格式都能打开。负向测试覆盖缺失描述、触发键、XML、插件、属主权限、消费者、共享库、运行时数据库和被改写的关联表。

在空白临时用户卷里，用原版 lca-tool 以 UID 1000 查询并触发默认动作，逐次比较会话总线属主、前台窗口和实际进程。没有指定替代程序，也没有直接调用目标方法。测试照片与音频均为现有锁定素材。用于回放的两首本地提示音及相对路径 M3U 在 Tracker 启动前复制到临时 Music 目录，未写入测试数据库。C 回放代码沿用现有 PID 1 和 X11 的固定测试接口，记录已知文件和窗口，主机端核对顺序与画面。

**保留的失败。** 首轮在测试目录用绝对文件地址打开 M3U。原版工具选对目标，Music 显示不支持该类型并退出。第二轮将文件移至 MyDocs，恢复原版 Tracker 播放列表提取模块。Tracker 已识别两首 MP3 和 M3U，Music 仍提示无法播放。第三轮观察到播放器已装载 Totem 解析库，但没有调用其异步解析入口。追踪原版 Music 的本地文件判断发现，它先调用 libmagic，只有类型以 `text` 开头才走播放列表分支。原桌面虽有共享库，却没有它经 `/usr/share/misc/magic.mgc` 读取的原版规则库。由此补查运行时数据文件与相对符号链接。

### 如何复核范围

只读层实验的手动构建绑定 10 个文件。回放另绑定原版 lca-tool，共 11 个。运行时在目标挂载后才建立原版规则库的相对链接。检查器禁止提前留下悬空链接、隐藏已存在的文件或从 USB 指定挂载目标。构建与回放保留原版入口的来源，不把完整 ext4 内所有路径都算成桌面可用。

在自动回放的 `coverage-media.tsv` 中，51,885 条原版路径分成既有构建输入 9,472、另行绑定 11、其他同名桌面路径 1,550 和仍只在私有层中可用的路径 40,852。既有输入含改放到其他路径的文件，其他同名项包括目录、链接和替换文件。逐项核对 `desktop` 与 `targets` 两列。所选原版 ELF 为 682 个，静态共享库检查未发现缺失项。使用 `actions.tsv`、`activation.tsv` 和 `needed.tsv` 复核动作、服务名与依赖。

## 真机证据与后续

恢复 `/etc/magic`、`/usr/share/file/magic.mgc` 和原版的相对链接后，保留同一份 M3U、目录和提示音。带临时诊断的回放观察到原版 Totem 收到列表地址并按顺序发出两项，原版 QMAFW/GStreamer 播放器也依次打开两首文件。第一次按冷启动画面检查再次打开的单曲时失败。比对回读发现标题相同，播放列表退出后的控制按钮不同。保留原来的冷启动校验，给后续三个状态各自锁定完整标题和控制区像素。保留失败记录，再用同一份采集离线复核通过。

去掉临时解析诊断后，重新构建并在真机上独立通过了媒体专项。冻结候选的本地 Git 树为 `ce779939d886`，基于第一阶段提交 `d124679`。后续仅增补主机测试和文档。下表中的峰值 RSS 属于加载进程，包含先前解压硬件包的开销，未计入内核持有的整个文件系统。

| 配对 RAM 回放 | 载荷阶段 | 首读 | 加载进程峰值 RSS | 返回 Fastboot | 结果 |
|---|---:|---:|---:|---:|---|
| 含临时解析诊断 | 80,663 ms | 894 µs | 358,872 KiB | 226 s | 同份采集复核通过 |
| 去除诊断的候选 | 80,642 ms | 850 µs | 359,052 KiB | 227 s | 独立真机专项通过 |

两轮均有 15 帧回读、5 次默认动作与 5 次滑回桌面。图库复用同一个进程打开两张指定照片。音乐进程接收单曲、列表和再次打开单曲三次请求，播放器实际打开文件的顺序是 1 → 3 → 4 → 1。每个前台窗口对应正确的总线属主。检查了原版 mcompositor、Nokia Swipe 和硬件计数。两轮内核检查通过，A/B 状态均未变化。最终启动镜像 59,559,936 字节，硬件包 103,145,161 字节。一次去掉缓存参数的对比改变了 XZ 分块，原始 CPIO、内核和设备树仍逐字节一致。保留该差异，用原压缩配置和全冷缓存执行 `--compare-with`，启动镜像、硬件包、原版层和清单四项完全一致。

**验收范围。** 这是离线 RAM 专项，未做完整 L4、人工目视、真人触控或听感验收。结果覆盖这两张照片、这些本地 MP3 与这份相对路径 M3U。这 48 个已恢复关联的键中，未实测的格式仍需各自样本。未验证任意外部地址、网络流或常驻安装。没有改动常规 22 次回放及独立 Power 检查。

## 区分图库冷启动与复用

[Upstart 专项](upstart.zh-CN.md)的 `upstart=cell` 和此前的 `upstart=fifo` 媒体回放保留五次动作及全部画面与时序要求。两张照片另核对以下过程。

1. 第一次 `--printdefault` 前，ARM32 [观察程序](bus-check.cpp)只订阅会话总线守护进程为 `com.nokia.Gallery` 和 `com.nokia.maemo.meegotouch.GalleryInterface` 发出的公开 `NameOwnerChanged` 信号。开始时两个名称都应空闲。按新所有者的唯一名称查询 PID，不激活应用，也不读取照片内容或应用消息正文。
2. 板级在每次 `--triggerdefault` 前记录单调时钟。[启动器绑定](launcher-compat.c)只检查已经核验身份的 invoker，由 [Rust](gallery.rs) 把参数末尾分为图库服务、普通图库或未知。适配层只导出数字。原版启动器自行回收子进程，正常退出码与终止信号分开记录。
3. [验收工具](pr13_layer.py)将冷启动请求与 booster、两次依序获名、总线所有者回复、实际图库模块及两张照片的前台窗口逐项对齐。只允许一次 `-service` 派发，名称不能丢失或转移，第二张照片不得再次激活。收到第二次所有者回复后读完监听队列。时间戳表示观察到归属变化的时间，不追踪应用内部的方法调用。

旧的两次派发记录缺少第一个子进程的退出状态，复核时仍须失败。[诊断与正常验收](upstart.zh-CN.md)分开记录。这些跟踪仅用于配对离线 Upstart 媒体镜像。

**接下来。** 继续从整份清单计算每批应出现的服务、入口和关联文件。把 libmagic 这类数据依赖与 ELF、D-Bus、Tracker 一起检查。先针对仅在私有层中的路径研究只读分组加载，分别测量延迟和内存。保留完整原件作参照，暂不替换日用路径。再按[第三阶段](../../docs/pr13-port-plan.zh-CN.md)验证原版事件和启动责任。未验证的任务仍列为待判定。
