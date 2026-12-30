# 一加 6T 增强版

[English](hardware.md) · [基础版与真机注意事项](README.zh-CN.md) · [独立启动候选方案](rom.zh-CN.md)

获授权的 6T 默认使用[日常 RAM 联网](#日常-ram-联网)进行交互调试。**回归和验收仍使用纯离线的 Linux 7.3.9 版。** 它包括 Adreno 缩放、内置扬声器和桌面的原版「设置」，不包含蜂窝基带驱动包、校准复制和无线连接功能。已退役的 USB 以太网实验仅做过主机测试。临时 RAM 会话限 2 至 30 分钟，备忘、日历、音量和时钟调整在重启后丢失。仅[专门启用的常驻版](resident.zh-CN.md#mydocs-持久化)可保留 MyDocs。VoLTE 来电与[相机拍照](desktop.zh-CN.md#后置主摄实验)有各自的专项记录。系统休眠唤醒和完整音频路由仍待完善。不能依赖本项目接打电话、准时唤醒或保存唯一副本。

此前三次 RAM 会话均在启动基带后、首次扫描前进入 **Qualcomm CrashDump Mode**。第一轮自动开启无线。第二轮先离线运行约 26 分钟，等到手动确认且音频空闲后才启动。最后收到基带启动请求成功的记录，没有收到基带就绪或加载无线驱动的记录。[第三次](#被动扫描测试失败)发生在 WLAN 模块加载后。三次返回 fastboot 后双槽状态均未变化，整轮验收均未通过。仅凭中断前的记录无法确定根因。遇到崩溃、报告中断、电量或槽位异常时请停止，保留私有记录，不要重试。

[配对工具](paired_boot.py)、[载荷发送](receiver.py)和 [ROM 核对工具](check_rom.py)仍拒绝使用上述故障内核的常规 Wi-Fi 镜像和旧扫描版。原[手动加载 WLAN 驱动](#手动加载-wlan-驱动)、[单次被动扫描](#单次被动扫描)和[手动连接热点](#手动连接热点)流程已退役，不能用于现行构建。无线限制继续生效。改变时限、运行编号或载荷封装都不会解除限制。请勿用旧工具或旧镜像绕过。

[离线 ICD2 诊断](services.zh-CN.md#离线连接服务)在基带、IPA 和 WCN3990 均禁用时检查原版连接管理器。其结果不能用于授权无线测试。12 月 22 日安装的常驻桌面为离线版。

## 常驻版联网

调试版和常驻版使用相同的 7.3.9 联网内核包和原版游戏。常驻候选版使用 `--resident`，内核包放在 `HARMATTAN_WCN_739` 指向的路径或 `PACKAGES/linux-739-wcn`。无无线驱动的诊断加 `--offline`。不同内核或镜像不能混用配对文件和安装证据。

[MCE 适配器](wcn739/radio.rs)在实体触屏后接收原版「互联网连接」开关的 Wi-Fi 启动请求。板级进程核对原版 MCE 进程身份、屏幕心跳、供电、驱动报告及音频空闲状态后才允许上电。等待期间关闭开关可取消请求。原版 `wlancond`、`icd2`、`eapd` 和 `conndlgs` 负责选网。设置保存在 RAM 中，镜像不含 USB IAP 客户端或预置凭据。

USB ROM 演练无法发放许可。电源回放始终使用离线配置。共享驱动获准启动后，蜂窝适配器和蓝牙控制器还需各自的实体触屏事件和单独的 MCE 请求。常驻版等待 ICD2 请求蜂窝数据，不主动发起配对测试中的 CMNET 连接，也不包含其网页探测工具。只有配对会话受 RAM 时限约束。驱动启动和单次请求的超时、屏幕心跳、电池与温度限制继续生效。本地开关、热点关联、数据业务、通话和蓝牙均未在新常驻系统上实测。已退役的实验继续停用。

## 日常 RAM 联网

配对 6T 的常规构建指定 `--mcompositor`、`--hardware` 和 `--panel-usb` 时，统一生成 **一个日常 RAM 版本**，默认运行 600 秒。有卡和无卡使用同一镜像，均包含蓝牙、WLAN 和蜂窝适配。缺少驱动时构建直接报错。用 `--session-seconds` 指定 300 至 1800 秒。无线关闭的回归使用 `--offline`。短时检查、回放、性能和存储工具保持隔离。[常驻版](#常驻版联网)和显式专项诊断继续使用各自的配对和授权流程。

先准备 [`daily` 输入](../../docs/guest-inputs.zh-CN.md#按构建模式准备输入)，再用 `--wcn-739 --wcn-settings --rmnet --bluetooth` 构建[无线内核包](linux739.zh-CN.md#独立的-739-无线内核包)。将 `rmnet.ko` 和 `bluetooth/` 留在 `bundle/` 同级。使用[硬件构建函数](#构建和核对)、日常版硬件缓存和新的输出目录。基带可能自动注册蜂窝网络，崩溃后可能需要手动恢复。请保持 USB 连接，遇到失败即停止。

```sh
export HARMATTAN_WCN_739="$D/wcn739/bundle"
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --panel-usb "$PANEL_USB_ID" \
  --out "$D/daily"
python3.12 -B "$P/verify.py" "$D/daily" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

### Wi-Fi、中国移动蜂窝数据和 VoLTE

[硬件缓存](#中国移动-ipv4)提供 TLS 依赖，也可提供锁定的 RMNET 模块。日常版沿用传输文件名 `hardware.gz`，内容改为单帧 Zstandard。启动镜像内的锁定解码器在写文件前检查摘要、帧长和解包长度。将新镜像和硬件包摘要与 `upstart="networks"`、`wcn739="daily"`、`wifi_calibration_readonly=true` 一并写入私有配对文件。第一卡槽有就绪的中国移动 USIM 时，会使用计费流量检查两个固定的 HTTPS 页面。无需单独启动预检镜像或按音量键。

```sh
python3.12 -B "$P/paired_boot.py" "$D/daily" --profile "$PRIVATE_PROFILE" --boot --wcn-daily-once \
  --fastboot "$FASTBOOT" --panel-status "$D/daily/status" --rootfs "$D/retail/retail-rootfs.ext4"
python3.12 -B "$P/verify.py" "$D/daily" --rootfs "$D/retail/retail-rootfs.ext4" \
  --check-shader --capture "$D/daily/status" --require-hardware
```

[普通 RAM 启动](upstart.zh-CN.md#配对-6t-的默认-ram-桌面)由设备锁完成事件触发 `group-networks`，依次启动 BlueZ 和 ICD2。板级进程加载共用驱动，启动 WLAN 和 EAP 服务。Rust 适配层向 SIM1、SSC 和 CSNet 提供基带状态。

**无卡时**，只有 UIM 确认卡槽为空或无复位应答，且两个 GW 会话均未选卡，ICD2 才只等待 WLAN、EAP 和 CSNet。此时跳过蜂窝数据、蜂窝 HTTPS 检查、IMS 和电话初始化。锁卡和初始化中的卡不会触发此路径。目前仅有[软件测试](../../STATUS.zh-CN.md#12-月-30-日统一日常版)。

#### 卡槽 1 有就绪的中国移动 USIM 时

桌面出现即可操作。[Rust 会话](baseband/daily.rs)在后台检查主用 USIM、请求一次射频在线并等待本地中国移动 LTE 注册。IMS 和 CMNET 通过不同的 QMAP 通道共用 IPA 父接口。原版 ICD2 发现 CMNET 接入点后再连接。在手机设置中选择 Wi-Fi 并输入密码。获取有效租约后优先使用 Wi-Fi。ICD2 释放蜂窝数据时 IMS 可以保持在线。Wi-Fi 断开后，libconic 会请求一次恢复原先的 CMNET 连接，可能重新产生计费流量。只有收到新的 ICD2 连接请求后才会重新建立数据通道。适配层不会重复开机的两次 HTTPS 检查，也不会在拨号遭拒后重试。

在原版 CallUi 接听 VoLTE 来电。此模式不会自动外呼或接听，外呼测试仍走专用的 `phone` 阶段。静音图标变化不能保证麦克风已静音。RAM 计时结束前，适配层会结束通话并释放两条数据连接。验收检查两次 HTTPS 请求以及 IMS 注册和释放。仅凭 wlancond 运行无法确认 Wi-Fi 已联网，需分别确认关联、租约、浏览器和通话声音。

日常联网版还启用了试验性的[短信适配器](services.zh-CN.md#日常-ram-桌面短信)。镜像不会自动发送测试短信。通过「信息」发送短信可能产生运营商费用。基带已确认并转交的来信可能只保存在 RAM 中，请在会话结束前保存需要的内容。重要短信请勿依赖此镜像。仅 WLAN 版和离线版均不启用此适配器。

#### 较早的日常 RAM 实测

统一镜像的结果见 [Upstart 各事件的设备时间](upstart.zh-CN.md#2026-年-12-月-30-日统一日常版)。启动器从 USB 接收开始计算各项用时，以首次收到完整记录为准，结果保存在面板报告的 `daily_startup_ms` 中。配对 6T 的一次实测中，桌面就绪用时 44.2 秒、CMNET 联网 64.3 秒、IMS 注册 66.2 秒、CallUi 可接听 67.6 秒。计入 Mac 发起启动到开始接收的约 7.6 秒，分别约为 51.8、71.9、73.8 和 75.2 秒。先前来电专用镜像从启动请求到可接听约 187.1 秒。以上均不含构建和镜像验证，网络注册耗时会波动。

日常版在观察面板状态时就能传输硬件包。面板采样和硬件包校验都完成后，才启动硬件服务。[桌面准备](services.zh-CN.md)与传感器启动并行，原版波纹和欢迎动画的时序保持不变。

`daily_startup_ms` 中的 `logo` 和 `present` 分别记录 USB 首次收到开机图帧缓冲回读结果和 X 首帧显示报告的时间。稍后的 `LIGHT` 表示 MCE 调整亮度。这些事件都无法精确测出面板首次发光的时刻。

| 配对 6T 实测 | PID 1 启动至开机图回读 | Mac 请求至开机图报告 | X 首帧 | 桌面就绪 | MCE 亮度调整 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 上一版 300 秒 | 1.234 秒 | 13.12 秒 | 40.14 秒 | 51.77 秒 | 53.66 秒 |
| 上一版 540 秒 | 1.200 秒 | 13.07 秒 | 40.22 秒 | 51.82 秒 | 53.69 秒 |
| 并行启动，手测 | 0.840 秒 | 13.05 秒 | 33.69 秒 | 45.30 秒 | 47.21 秒 |
| 并行启动，无人操作 300 秒 | 0.728 秒 | 12.91 秒 | 33.59 秒 | 45.10 秒 | 47.44 秒 |
| 并行启动，交互复测 300 秒 | 0.780 秒 | 12.98 秒 | 33.66 秒 | 45.56 秒 | 47.47 秒 |

除 PID 1 一列外，各列均从 Mac 发出启动请求开始计时。在 Mac 上用 `timeline.jsonl` 与 `request.json` 的创建时间差估算接收前的耗时，再加上接收端计时。三次并行启动各匹配到 68 至 69 次波纹变化和 100 次欢迎动画画面变化。手测时机主确认开机图、波纹和欢迎动画过渡正常，进入桌面后能立即滑动并打开设置，随后按电源键提前结束会话。无人操作复测中，CMNET 联网用时 67.0 秒，IMS 注册 68.2 秒，CallUi 可接听 69.6 秒。

要取得完整交互记录，请先滑动并打开一次设置，再保持 USB 连接，等待设备自动返回。无人操作复测通过了动画和通信单项检查，但合成器只报告了 3 次换帧。[交互验收](compositor.py)要求至少 10 次，开机动画进程 MPI 自身的换帧不计入此项。交互复测中，CMNET 联网、IMS 注册和 CallUi 可接听分别用时 67.1、68.9 和 70.2 秒。该次通过日常版配对启动检查和使用原版根文件系统的独立记录校验，设备自动返回引导模式，两个槽位状态均未改变。

早期试验虽在 38.3 秒进入桌面，但只匹配到 1 次波纹变化，原版策略服务检查也失败，该次启动未通过验收。

另一次 540 秒实测中，原版设置成功连接 Wi-Fi。断开 Wi-Fi 后，从首次报告无线链路断开到 libconic 再次报告 CMNET 已连接，用时 554 毫秒。机主确认切回蜂窝后能打开新网页。两次 CMNET 连接均有流量收发并正常释放，切换期间 IMS 保持在线。此前的合并联网版本另由机主确认接听、挂断和双向语音。尚未确认手动选择网络的列表中是否显示中国移动。

### 仅使用 Wi-Fi

以下命令仅用于复查保留的 `station` 镜像。将 `STATION_IMAGE` 指向对应目录。普通日常会话请用[日常版命令](#wi-fi中国移动蜂窝数据和-volte)。新建单独的 Wi-Fi 设置诊断请参阅[原版互联网连接设置](#原版互联网连接设置)。独立核对[配对字段](README.zh-CN.md#真机边界)和两个文件摘要。启用 Upstart 的 station 镜像配对文件需要 `upstart="networks"`、`wcn739="station"`、`wcn_interactive=true`、`wcn_settings=true` 和 `wifi_calibration_readonly=true`。`wcn_driver_sha256` 锁定本机已完成的 [host-driver](#配对的-739-无线诊断) 启动镜像，`DRIVER_EVIDENCE` 指向该次构建目录。省略 `wcn_web`。启动器识别交互配对文件，核验镜像、原版文件和前序实测证据后消耗新的一次性请求。无需按音量键或另加无线启动参数。

```sh
python3.12 -B "$P/paired_boot.py" "$STATION_IMAGE" --profile "$PRIVATE_PROFILE" --boot \
  --fastboot "$FASTBOOT" --panel-status "$STATION_IMAGE/status" \
  --rootfs "$D/retail/retail-rootfs.ext4" --driver-evidence "$DRIVER_EVIDENCE"
python3.12 -B "$P/verify.py" "$STATION_IMAGE" --rootfs "$D/retail/retail-rootfs.ext4" \
  --check-shader --capture "$STATION_IMAGE/status" --require-hardware --require-connection
```

只在终端隐藏提示中输入网络名和密码。等主机显示 **Wi-Fi connected. Touch is now available.** 再触屏，提前触屏会中止本轮。连接期间通过 MCE 暂缓息屏，最长 180 秒。原版 IAP 连接成功、内核确认目标网络并取得第一份有效租约后，桌面立即撤销暂缓请求。USB、电量、温度、驱动、固件和链路检查持续生效。异常时结束会话，不自动重连。验收通过可证明局域网连接，实体显示和手指操作需单独确认。日常模式不会安排网页访问或截屏。

### 原版互联网连接设置

在设置专项诊断中，PR1.3 的**互联网连接**设置和系统状态菜单共用 `icd2` 与 `wlancond` 服务。原版 `conndlgs` 以桌面用户身份运行。Rust 客户端将初始接入点名称写入内存，重启后网络设置随即清除。原版 MCE 订阅插件提供 `System.WlanEnabled`，ICD 将网络状态和类型发布给 `sysuid`。无线状态仅开启总开关与 WLAN。

原版 MCE 订阅插件引用了两个未定义的 Qt 槽。Rust 适配层把这两个调用交回原插件的无线状态处理函数。MCE 输入适配层只在本机触控后接受总开关和 WLAN 位的变更。PID 1 从启动 FIFO 收到原版 `CONNDLGS_READY` 整行通知后才接收一次性联网输入。主动断开后，`eapd` 正常退出才会触发服务重新激活和总线所有者复核。适配层不会发起第二次连接请求。日常 `--require-connection` 稳定性验收仍拒绝中断的租约。

专项画面检查使用独立输出目录、`--chinese` 和至少 420 秒的会话，在构建和配对启动时都加上 `--wcn-settings-check`，并在该镜像的私有配对文件中锁定 `wcn_settings_check=true`。脚本收到首次有效租约后，经面板输入路径回放操作，不键入密码。请勿触碰手机。专项检查保持亮屏，通过配对 USB 回传实际显示帧。截图可能包含附近的网络名，须私下保存。普通交互镜像不含此回放。

回放要求已保存的网络名称完整可见、能唯一识别，附近还需至少两个加密网络。回放会在实时列表中比对已连接的名称，点「连接」前再次核对选中行。网络排序可以变化。名称缺失或截断会中止检查。主机按名称去重，只统计带原版信号强度图标与锁标识的网络，同时逐像素核对连接和重连时的 20×20 原版 Wi-Fi 图标，并检查断开后图标消失。蜂窝无线位保持关闭时，飞行模式图标仍会显示。

**2026 年 12 月 23 日定向验收。** 基于 `16cbf55b4771` 的 7.3.9 改动使用 `wcn_ui.h` 回放（Git 文件对象 `4a14610ef869`）和 `wcn_station.h` 联网流程（`4592b68d40c5`）。435 秒 RAM 会话通过 `--require-hardware --require-connection`，共回读 25 帧。「设置」显示 7 个其它加密网络，重连后从状态菜单打开的新列表显示 5 个。回放打开新建连接、安全方式、高级 IP 和 DNS 页面，修改并保存「自动使用」，确认断开，关闭再打开互联网总开关，最后重新选中原来的 5 GHz 网络。内核核对通过，断开前后两段有效租约分别持续 120.588 秒和 110.603 秒。手机在 479 秒后返回 fastboot，双槽状态未变。

同一份代码的 300 秒日常 RAM 镜像也通过了相同的硬件和连接检查。16 次连续租约采样均有效，覆盖 150.824 秒，其中锁屏待机 117.536 秒。三次内核检查都匹配指定的 5 GHz 网络。全程没有截图、实体触摸或自动访问网页，344 秒后返回，双槽状态未变。两轮均为定向验收，肉眼和手指实操、完整 L4 验收仍待进行。

另在开发调试中验证了新建和删除临时 RAM 配置，以及切换后台连接开关。未由应用明确请求联网时，重新打开互联网总开关曾短暂连上后断开。原版「自动使用」允许按需联网。持续自动重连、企业认证和接入其它网络尚未验证。

本次「设置」适配之前，2026 年 12 月 23 日的默认 600 秒会话通过 `--require-hardware --require-connection`。原版服务从发起连接到确认成功用时 7.795 秒。USB 记录开始后第 173.463 秒收到首份匹配租约和允许触屏的通知，33.295 秒后 MCE 进入待机。连续 46 次租约采样均有效，覆盖 452.318 秒，五次网络核对均匹配指定的 5 GHz 网络。手机在 647 秒后返回 fastboot，双槽状态未变，未记录到内核错误。本轮没有实体触摸、截屏或自动访问网页。主机回放检查了允许触屏前后的输入处理。此次为专项验证，手指实操和完整回归仍待进行。

## 从高通 900E 恢复配对的 6T

配对的 RAM 会话中断时，保持 USB 连接，等原启动器完成返回检查，保留私有状态和时间线。如果已经返回 fastboot，直接走配对检查。否则在 macOS「系统信息 → USB」中核对同一端口的这台 6T 是否在中断时变为高通 `05c6:900e`。仅凭 QUSB_BULK 名称不能确认设备。身份不明、还有其他诊断设备或产品号为 9008 时停止。

**此命令会重启手机，丢弃内存中的临时会话。** 仅用于已获授权且已确认身份的 6T 恢复。[高通 QDL](https://github.com/qualcomm/qdl/blob/7407ab71694647452020830864d830c61cd1201e/src/sahara.c) 支持在崩溃模式单独执行 Sahara 重启，无需上传刷写程序、读取内存转储、写分区或切换槽位。输出仅在本机保留。在装有命令行工具、Python 3.12、pkg-config、libusb、libxml2、Meson 和 Ninja 的 Mac 上，从仓库根目录执行一次。快速启动环境可提供 Meson 和 Ninja。

```sh
python3.12 -B scripts/scratch.py run -- sh -ec '
  export PATH="$PWD/extracted/quickstart/venv-cpython-312/bin:$PATH"
  cd "$HARMATTAN_SCRATCH"
  rev=7407ab71694647452020830864d830c61cd1201e
  curl -fsSL "https://codeload.github.com/qualcomm/qdl/tar.gz/$rev" -o qdl.tar.gz
  echo "324b0d8c0d5fdf5e9d080e02fbde4bddd2252a6df251a91f94573c93b9ab3821  qdl.tar.gz" | shasum -a 256 -c -
  mkdir qdl
  tar -xzf qdl.tar.gz -C qdl --strip-components=1
  cd qdl
  meson setup build -Dzip-container=disabled -Dtests=disabled -Dnbdkit=disabled -Dudev=disabled
  ninja -C build qdl
  python3.12 -B - << "PY"
import subprocess
qdl = "./build/qdl"
rows = subprocess.check_output([qdl, "list"], text=True, timeout=6).splitlines()
if len(rows) != 1 or not rows[0].startswith("05c6:900e\t"):
    raise SystemExit("Stop: expected one Qualcomm 900E device")
serial = rows[0].split("\t")[1].strip()
args = [qdl, "reset"]
if serial and serial.lower() not in ("n/a", "unknown", "-"):
    args.append("--serial=" + serial)
subprocess.run(args, check=True, timeout=32)
PY
'
python3.12 -B scripts/scratch.py check
```

重启后应看到 900E 消失，等待 USB 重新枚举。若回到带 [Mac 助手](mac/README.zh-CN.md)的常驻系统，核对配对认证、存储状态和最新投屏画面。12 月 28 日实测，6T 约 43 秒后回到常驻 PR1.3 系统，回读预览后再次 ping 成功。若返回 fastboot，核对配对机型、电量及两个槽位。两者均未返回时停止并保留记录。不要自动重跑中断的无线镜像。重启成功不能定位崩溃原因，也不能代替中断的测试。

若还需继续已授权的 RAM 调试，可在配对助手的「屏幕」页开启「允许操控」。双击待机时钟唤醒，从画面边缘向内滑，按最新预览打开「电源管理 → 进入 fastboot」，核对提示后在画面上确认。待 USB 切换后退出助手，再运行命令行启动器。本次实测可通过这条路径恢复调试。若只需恢复常驻桌面，到上一步即可。

## 配对的 7.3.9 无线诊断

[独立内核](linux739.zh-CN.md#独立的-739-无线内核包)用于配对手机上经授权的临时 RAM 交互调试和分阶段诊断。[常驻版](#常驻版联网)使用同一内核包，在本机授权。离线内核、旧无线禁令和 USB 网络限制保持原状。即使数据接口关闭，基带仍可能自行注册蜂窝网络。崩溃后可能需要手动恢复。任何检查失败或证据缺失都应停止，禁止自动重试。

按[桌面构建说明](linux739.zh-CN.md#离线复现)显式传入无线内核包，每份镜像使用新目录。把回放参数换成 `--wcn-739 STAGE --session-seconds SECONDS`，用原版文件系统和着色器校验镜像。独立核对私有面板配对文件，增加与阶段名完全相同的 `wcn739` 字段。通过 `paired_boot.py` 指定对应的一次性参数、`--boot`、锁定的 fastboot 路径、`--rootfs` 和 `--panel-status BUILD/status`。启动前后核对机型、配对、电压和双槽。每份上电镜像都要求 `wifi_calibration_readonly=true`。`modem`、`baseband`、`activation`、`services` 和 `driver` 另需专属的 `preflight_sha256` 和 `--preflight DIR`。同一手机、同一内核的成功预检一小时内有效，首次尝试即消耗。四个校准来源只读打开，RMTFS 使用 RAM 副本，关闭基带自动恢复。

| 阶段 | 秒数 | 一次性参数 | 证据要求 |
|---|---:|---|---|
| `preflight` | 120 | `--wcn-preflight-once` | 设 `wifi_calibration_readonly=false`。核对内存保护页、MSS 离线和 IPA 主机服务至少 60 秒。无基带固件、校准读取或上电请求。 |
| `modem` | 300 | `--wcn-modem-once` | 仅限已明确授权无人操作且通过无触摸预检。原版设置、Nokia Swipe、实时 USB、电源和音频检查通过后只启动一次 MSS，观察至少 240 秒。不含 WLAN 固件和驱动。 |
| `baseband` | 300 | `--wcn-baseband-once` | 单独授权[只读蜂窝观察](#只读蜂窝观察)。沿用 `modem` 的无人值守上电和监测要求，数据接口保持关闭。 |
| `activation` | 300 | `--wcn-activation-once` | 在同一套无人值守上电检查下[激活主用 GW 会话](#激活主用-gw-会话)，只尝试一次，保持数据接口关闭。 |
| `online` | 300 | `--wcn-online-once` | 明确授权后[直接请求射频在线](#直接请求射频在线)。单次 RAM 启动，不需要单独的预检镜像。数据接口保持关闭。 |
| `ims` | 300 | `--wcn-ims-once` | 经授权[观察 IMS 数据请求](#ims-数据请求观察)。仅响应一次符合条件的 IMS IPv6 请求，无需单独预检，不拨号。 |
| `voice` | 300 | `--wcn-voice-once` | 仅在明确要求时[试拨一次 10086](#中国移动试拨)。无需单独的预检镜像。 |
| `phone` | 300 | `--wcn-phone-once` | 通过原版 CallUi 试拨一次。在私密提示下输入事先约好的 11 位手机号码。无默认号码。 |
| `daily` | 300–1800 | `--wcn-daily-once` | [Wi-Fi、中国移动蜂窝数据和 VoLTE](#wi-fi中国移动蜂窝数据和-volte)，桌面出现即可操作。 |
| `incoming` | 480 | `--wcn-incoming-once` | 等待一通来电。在原版 CallUi 接听，或通过配对 USB 明确请求接听。 |
| `data` | 300 | `--wcn-data-once` | 经授权建立一次[中国移动 IPv4 数据连接](#中国移动-ipv4)，发出两次小型 HTTPS 请求。无需单独的预检镜像。 |
| `mobile` | 420–1800 | `--wcn-mobile-once` | [中国移动交互桌面](#中国移动交互桌面)，不回读画面。 |
| `mobile` | 300 | `--wcn-mobile-once` | 在配对真机上进行一次 [PR1.3 蜂窝联网](#通过-icd2-使用蜂窝数据)，检查原版设置和浏览器。 |
| `services` | 300 | `--wcn-services-once` | 手机端确认。增加 `wlanmdsp.mbn`，要求 WLFW 端点与 IPA 同时稳定至少 120 秒。不含 WLAN 模块。 |
| `driver` | 300 | `--wcn-driver-once` | 再次在手机端确认。用 `wcn_services_sha256` 锁定已完成的 `services` 镜像，用 `--wlfw-evidence` 指定其目录，并提供该轮配对返回之后的新预检。 |
| `host-driver` | 300 | `--wcn-host-driver-once` | 需要明确的无人值守授权。用 `wcn_services_sha256` 和 `--wlfw-evidence` 指定完整回程的同机 `services` 记录。 |
| `station` | 600 | `--wcn-station-once` | 需要明确的无人值守授权和指定网络。用 `wcn_driver_sha256` 和 `--driver-evidence` 指定完整回程的同机 `host-driver` 记录。 |
| 启用 `--wcn-web` 的 `station` | 600 或 1800 | `--wcn-station-once --wcn-web` | 保留上述连接检查，另核对私有配对文件中的公网选项并回读原版浏览器画面。 |

`services` 和 `driver` 在收到音量键提示后等一秒，在 700 毫秒内按下两个音量键，同时按住 1.5 至 5 秒，松开两键的间隔不超过 700 毫秒。[Rust 输入检查](wcn739/lib.rs)仅接受一次实体按键组合。超时、按键卡住、事件异常或丢失都不会授权。配对主机还核对实时链路、电源和驱动状态。7.3.9 按顺序加载 `rfkill`、`cfg80211`、`mac80211`、`ath`、`ath10k_core`、`pwrseq-qcom-wcn`、`ath10k_snoc`。每次加载前重新检查，并分别记录开始与完成的 USB 回传。至少 60 秒内取得七次驱动绑定且 `wlan0` 关闭的采样后，才启动未经修改的原版 `wlancond`。两次检查系统总线属主，相隔 30 秒，都须匹配前台子进程和 UID 1000。只有 `station` 包含原版连接管理器和能请求租约的客户端。

`host-driver` 和 `station` 使用独立镜像和一次性请求，核验同机前序实测结果，省去额外的不上电启动和组合按键。电脑仍核对原版文件、板级状态、配对和双槽。手机实时检查 USB、电池、合成器、音频空闲状态、模块状态及固件握手。在这些无人值守诊断中，触屏或故障会中止本轮。只在终端隐藏输入提示中提供网络名和密码。手机完成服务检查后，电脑通过配对 USB 线传送一次定长数据。镜像和配对文件中均不包含凭据。详见[原版 WLAN 连接路径](services.zh-CN.md#原版-wlan-连接路径)。

6T 四次不上电检查分别通过 100.402、100.446、100.544 和 100.408 秒观察。静置时渲染未达标、电源键中止及缺少首次刷新记录的会话均未计入。一次经授权的基带上电在 4.020 秒内取得 51 次就绪采样，最大间隔 102 毫秒。RMTFS 和 IPA 持续可用，数据接口保持关闭，观察共 271.665 秒。手机在 344 秒后返回 fastboot，双槽状态不变，未记录内核错误。2026 年 12 月 23 日，`services` 阶段 WLFW 与 IPA 持续就绪 251.532 秒。两轮按键版 `driver` 在上电前超时。独立授权的 `host-driver` 记录到 SNOC 驱动绑定且 `wlan0` 保持关闭 261.175 秒，两次原版守护进程属主检查均通过。两轮成功启动都在 344 秒后返回，双槽状态不变。以上均为无线专项检查。

2026 年 12 月 23 日，两次独立的 `station` 启动都通过原版 PR1.3 服务完成连接。第一轮耗时 12.467 秒，46 次连续有效的租约采样覆盖 452.889 秒。该版本尚未核对网络名，只能通过 `--require-hardware`。第二轮耗时 12.398 秒，两次内核查询间隔 65.018 秒，均匹配指定 SSID 和 5 GHz 频段。46 次租约采样覆盖 452.472 秒，地址、掩码及默认路由均一致。该轮通过 `--require-hardware --require-connection`。两轮均返回 fastboot，双槽未变，未记录内核错误。测试使用临时配置，未验证公网访问、重启重连或长期稳定性。

### 只读蜂窝观察

只有已明确授权无人值守启动基带并查询状态，才使用 `--wcn-739 baseband --session-seconds 300`。[离线注册回放](services.zh-CN.md#离线蜂窝注册)不能授权无线操作。先新建不上电的 `preflight`，两份镜像都要用原版文件系统和着色器校验。在各自的私有配对文件中锁定对应的镜像与硬件包，上电镜像设为 `wcn739="baseband"`。每次启动前先运行 `--check-phone`。上电镜像的手机检查与单次启动都要传入 `--preflight DIR`，沿用上方的配对流程和一次性参数。每次配对返回后运行 `verify.py BUILD --rootfs ROOTFS --check-shader --capture BUILD/status --require-hardware`。出现故障即停止，保留失败记录，不得重复使用回执。

[Rust 观察程序](baseband/lib.rs)在现有四秒就绪检查通过后才进入硬件服务的轮询，每轮都检查实时授权。第 20 秒开始定位远端 IPA 节点，按服务号分别查询七项 QRTR 服务。每份列表必须有单独的结束标记。报告用 `版本/实例` 表示端点声明，服务缺失和无法选出唯一默认 `1/0` 端点分别记录。主机、其他 DSP 和其他订阅实例都不会收到查询。

第 120 秒开始，最多发送四条[固定的状态查询](baseband/qmi.rs)，每条只发一次。[UIM 卡状态](https://freedesktop.org/software/libqmi/libqmi-glib/latest/struct.MessageUimGetCardStatusOutput.html)按逻辑卡记录，遇到 PIN、PUK、锁定或受限的卡应用就跳过后续查询。[NAS 当前网络](https://freedesktop.org/software/libqmi/libqmi-glib/latest/struct.MessageNasGetServingSystemOutput.html)给出网络注册、电路域和分组域附着、制式和漫游状态。[IMSA](https://freedesktop.org/software/libqmi/libqmi-glib/latest/class.ClientImsa.html)分别报告注册状态与业务可用性。WDA、WDS、WMS 和 VOICE 只列出端点。适配器不选择订阅、不提交 PIN、不配置 APN、不开启数据、不读短信、不拨号。丢弃位置、运营商文本和卡应用标识，每次接收后清空缓冲区。完整记录只保留在本机。

每次请求限时五秒。来源不符、回包格式错误、授权失效或端点变化都会中止诊断。协议拒绝、缺少可选字段与网络明确返回不可用分别记录。[主机验收](baseband.py)要求实时 USB 回执覆盖第 220 秒的稳定标记，并通过原有至少 240 秒的基带监测。数据接口始终保持关闭。网络附着不能证明已能上网，IMS 未注册也不能据此判定不支持 VoLTE。本阶段不向 PR1.3 客户端发布观察结果。

针对中国大陆的中国移动测试，观察器仅在 NAS 返回已注册且网络类型为 3GPP 时，用同一回包中的当前服务网代码与 [AOSP 运营商编号 1435](https://android.googlesource.com/platform/packages/providers/TelephonyProvider/%2B/android16-release/assets/latest_carrier_id/carrier_list.textpb) 在内存中比对。仅当号码匹配且长度字段与号码一致、能确认 MNC 为两位时，才报告 `cmcc=matched`。号码匹配但缺少长度字段时只报告 `cmcc=possible`。没有标记表示未确认。不会保留网络号码或名称。两种标记都不能识别持卡人或证明已在归属网注册。

**6T 配对真机对照。** 插卡情况由机主确认。每轮都重新进行不上电预检，基带只启动一次，在第 120 秒开始的一次快照中读取四项状态。较长的监测窗口只反映基带健康和数据接口状态。

| 观察项 | 无卡 | 已插卡 | 已插卡，启用 GW 索引解析 |
|---|---|---|---|
| 不上电预检，11 个采样点 | 100.509 秒 | 100.320 秒 | 100.522 秒 |
| 基带就绪耗时 | 4.017 秒 | 4.014 秒 | 4.020 秒 |
| 数据接口关闭，28 个监测点 | 271.558 秒 | 271.370 秒 | 271.606 秒 |
| 上电会话 USB 报告 | 130 份 | 127 份 | 127 份 |
| 回到 fastboot，预检 / 上电 | 162 秒 / 344 秒 | 164 秒 / 344 秒 | 162 秒 / 344 秒 |
| UIM 逻辑卡 | 两项均为通用错误 | 检测到应用 / 未收到复位应答 | 检测到应用 / 未收到复位应答 |
| 主用 / 次用 GW 会话 | 未记录 | 未记录 | `none` / `none` |
| NAS | 搜网中，两域均未附着 | 搜网中，两域均未附着 | 搜网中，两域均未附着 |
| IMSA 注册与业务 | 两条查询均被拒绝 | 两条均被拒绝，归为 `other` | 两条均被拒绝，归为 `invalid-operation` |

三轮都发现了 UIM、NAS、WDA、WDS、WMS 和 IMSA 的 `1/0` 端点，VOICE 为 `2/0`。六次返回时 A/B 状态都未变，无触摸事件，未记录到内核错误。无卡时的两份启动镜像、硬件包和清单都已通过冷重建复现。三轮仅做专项诊断，人工交互和完整 L4 验收另计。三次快照都未能确认中国移动注册、VoLTE、上网或短信可用性。

启用 `hardware.baseband_causes=true` 后，适配器会对[卡错误](https://freedesktop.org/software/libqmi/libqmi-glib/latest/enum.UimCardError.html)和[协议拒绝](https://freedesktop.org/software/libqmi/libqmi-glib/latest/error.ProtocolError.html)分类。电压不匹配会中止会话，PIN、PUK 限制会阻止后续查询。两次插卡快照的第一项逻辑卡均为 `initializing`，表示其 SIM 或 USIM 应用返回了[已检测到](https://freedesktop.org/software/libqmi/libqmi-glib/latest/enum.UimCardApplicationState.html)的状态，尚未报告就绪。第二项没有收到复位应答，无法据此确定物理卡槽或原因。

**主用应用选择。** 启用 `hardware.baseband_gw=true` 后，观察器从同一份 UIM 回包解析两个 [GW 会话索引](https://chromium.googlesource.com/chromiumos/third_party/libqmi/%2B/master/src/qmicli/qmicli-uim.c#1465)。仅 `0xffff` 对应无会话（`none`）。指向 SIM 或 USIM 应用时按逻辑卡记录为 `first` 或 `second`，其余索引均记为无法解析（`unresolved`）。

第三次快照中两个 GW 会话都不存在，主用 GW 会话没有选中卡应用。这是需要优先排查的环节。当前观察无法确定会话缺失的原因，也无法证明选中应用后就能恢复注册。两项 IMSA 查询均返回协议错误，IMS 状态仍未知。观察器不改变会话，不导出卡应用标识。

### 激活主用 GW 会话

本阶段会改变基带会话，可能触发运营商网络注册。授权后用 `--wcn-739 activation --session-seconds 300` 构建，在配对文件中设 `wcn739="activation"`。沿用上面的配对检查和一次性预检。可以在预检运行时构建上电镜像，无需先跑一轮只读镜像。只读镜像不编入激活请求。

[适配器](baseband/lib.rs)在首个监测点约 40 秒后读取 UIM 卡状态。仅当第一项逻辑卡上的 USIM 已检测到、它是唯一的 SIM 或 USIM 候选、没有主用或次用 GW 会话、第二项未报告或为无卡或无复位应答时，才考虑激活。要求应用标识长度为 5 到 16 字节，遇到锁卡或电压不匹配即停止。用同一回包的标识发送一次 [UIM Change Provisioning Session](https://sources.debian.org/src/qcom-phone-utils/0.2.1/qcom-modem-setup/#L190)，只激活主用 GW，不停用原会话、不切槽、不提交 PIN。请求和响应缓冲区用完清零。拒绝或超时后不重试。

`activation=skipped` 表示没有发送激活请求，`accepted` 仅表示基带接受了请求。约第 120 秒重新读取卡应用状态与主用指向，同时检查网络和 IMS。全程不配置 APN，不发起数据连接、通话或短信。

**首次激活实测。** 同一次 RAM 启动中，激活前再现了第一项逻辑卡 `initializing`，主用和次用 GW 均为 `none`。一次激活获基带接受。约 80 秒后，第一项变为 `ready`，主用 GW 指向 `first`，次用保持 `none`。第二项仍为 `error-no-atr`。本次已验证主用应用选择和就绪，未验证重启后能否保持。

[网络注册状态](https://freedesktop.org/software/libqmi/libqmi-glib/latest/enum.NasRegistrationState.html)快照为 `unregistered`，电路域和分组域均未附着，当前制式为 `none`。上轮只读快照为 `searching`。两轮都没有收到明确拒绝注册的状态。两项 IMSA 查询仍返回 `invalid-operation`。单次快照无法判断后续是否完成注册。

### 射频工作模式

新构建的 `activation` 镜像带有 `hardware.baseband_rf=true`。从首次基带监测开始计时，约第 30 秒、120 秒和 200 秒各读取一次 [DMS 工作模式](https://freedesktop.org/software/libqmi/libqmi-glib/latest/struct.MessageDmsGetOperatingModeOutput.html)和 NAS 注册状态。第一个时间点在尝试激活 USIM 之前。第 120 秒也读取 UIM 和两项 IMSA 状态。共计最多九项状态查询，激活前的卡检查与一次性激活请求单独记录。旧镜像仍按原来的四项快照复核。

适配器只读工作模式，不发送切换模式命令。分别记录[模式](https://freedesktop.org/software/libqmi/libqmi-glib/latest/enum.DmsOperatingMode.html)、硬件限制和[离线原因](https://freedesktop.org/software/libqmi/libqmi-glib/latest/flags.DmsOfflineReason.html)。仅当模式为 `offline` 时解释原因位。缺少可选字段时记录为 `unknown`。在线模式只表示基带允许搜网，能否驻网和完成注册要看 NAS。

**三次采样结果。** 本轮使用中国移动测试卡。在约第 30、120 和 200 秒，DMS 均返回 `shutting-down`（5），没有一次返回 `online`（0）。[ModemManager 的 QMI 实现](https://github.com/linux-mobile-broadband/ModemManager/blob/main/src/mm-broadband-modem-qmi.c#L2420-L2433)将前者归入关闭状态。基带仍在运行并响应请求。三次均未报告硬件限制字段，无法据此断定硬件受限或排除硬件限制。

首次 NAS 采样为 `searching`。一次主用 GW 激活后，第一项逻辑卡在中间采样时为 `ready`，主用指向 `first`。后两次 NAS 均为 `unregistered`。三个时间点均无服务制式，两域未附着。两项 IMSA 查询仍返回 `invalid-operation`。这些离散样本没有说明模式停留在该值的原因，也不能排除采样间隔内的短暂变化。

### 直接请求射频在线

仅用于已获准开启射频并尝试注册运营商网络的测试。按上表构建 `--wcn-739 online --session-seconds 300`，在独立的配对文件中指定 `wcn739="online"` 和 `wifi_calibration_readonly=true`。用 `--wcn-online-once` 启动，不传 `--preflight` 或 `preflight_sha256`。本镜像只消耗自己的一次性启动回执，不复用其他镜像的上电回执。配对、电压、双槽、USB、供电和运行监测不变。其他阶段继续使用各自的授权与前置检查。

`online`、`ims`、`voice`、`data` 和 `mobile` 镜像会编入这条 [Rust 请求](baseband/qmi.rs)将 [DMS 工作模式](https://freedesktop.org/software/libqmi/libqmi-glib/latest/enum.DmsOperatingMode.html)设为 `online`。沿用主用 GW 激活流程和三组 DMS/NAS 读数。除下述 Upstart 组合外，约第 60 秒重新读取 UIM，确认第一项逻辑卡上唯一的 USIM 已就绪，并已选为主用 GW。若已在线、状态不明、明确报告硬件限制或离线故障，则跳过切换。这些镜像均不强制选网或复位基带。`online` 单独测试时保持数据接口关闭。一次切换最多等待 30 秒，不重试。

`online=accepted` 只表示该请求获接受。分别查看第 120、200 秒的 `dms` / `dms_late` 和 `nas` / `nas_late`。用注册状态、服务网络匹配、制式、漫游和两域附着判断结果。移动数据、短信、通话与 VoLTE 仍需独立验证。

**中国移动 LTE 注册成功。** 在一次直接 RAM 启动中，第 30 秒仍为 `shutting-down` 和 `searching`。主用 GW 激活后，第 60 秒确认 USIM 就绪，基带接受一次在线请求。第 120 和 200 秒均为 `online`、`registered`、`cmcc=matched`、LTE、非漫游，电路域和分组域均已附着。上轮只激活 USIM 时，两个对应时间点均未注册。两次注册读数无法说明期间是否有过中断。数据接口保持关闭。两项 IMSA 请求仍返回 `invalid-operation`，IMS 注册状态未知。

[原版 Upstart 组合验证](upstart.zh-CN.md#实体基带与原版-sim1-插件)在此直接在线路径增加 `--pr13-upstart`，并在独立配对文件中指定 `upstart="hal-cellular"`。此模式在桌面启动期间选择主卡并请求在线，让原版 Cell UI 及时取得网络状态。**此项真机诊断会主动掉网一次。** 桌面已显示注册后，单独的 QRTR 客户端请求一次 DMS 低功耗，至少 6 秒后请求一次在线。核对 NAS、SIM1、SSC、CSNet、ContextKit 及原版状态栏，MCE 数值仅代表策略。数据接口始终关闭。普通 `online` 和旧的 `hal-network` 镜像均无此掉网操作。

### 原版网络组与实体蓝牙

在上述直接在线命令中使用 [网络组参数](upstart.zh-CN.md#从-device_lock_done-到-networks_started)和对应配对版本。仅添加 `--pr13-networks DIR` 时，蓝牙只有协议栈。再指定 `--pr13-bluetooth` 才会启用 6T 的 UART6 和 WCN3990。两种在线组合都沿用 `--wcn-online-once` 与一次受控掉网测试。普通日常 RAM 构建自动启用实体蓝牙，不执行诊断中的掉网测试。离线启动保持控制器关闭。

扩展包沿用锁定的一加固件归档。按设备树的路径交付 `crbtfw21.tlv` 和 `crnv21.bin`。板级授权生效后才加载蓝牙模块。内核若仅缺少控制器地址，[Rust 适配器](upstart/bluetooth.rs)通过 Linux 蓝牙管理接口为本次会话分配随机的本地单播地址，等内核发布已配置的控制器并确认 Set Powered 成功后，再由原版 BlueZ 枚举。已有地址保持不变。不读蓝牙校准分区，不输出地址或保存配对信息。蓝牙诊断要求 MCE 返回 11，表示总开关、蜂窝及蓝牙策略开启。日常 RAM 版还开启 WLAN，期望值为 15。内核须通过 UART 返回 HCI_UP、HCI_RUNNING 且无 HCI_RAW，同时原版 BlueZ 须报告一个已上电的适配器。扫描、配对、音频和跨重启标识均需单独验收。

### IMS 数据请求观察

[Rust 适配器](baseband/ims.rs) 在请求射频上线之前发布 IMS Data v1（QRTR 服务号 770），通过独立查询确认本机可见。只处理同一基带节点的请求。收到普通 `ims` IPv6 请求时，重新核对在线模式、唯一就绪的第一张主用 USIM、中国移动 LTE 本网注册和分组域附着。通过后限建一条 WDS 连接。格式协商后在复用通道 1 上创建临时 QMAP 接口。取得可用 IPv6 地址后，先启用 `rmnet_ipa0` 和 `rmnet0`（IP 层 MTU 为 1492 字节），再回复成功并把地址通知基带。WDS 停止后关闭链路并移除复用接口。收到对应释放请求或到达会话期限即停止。不改默认路由、DNS 或持久配置，不记录地址、配置编号、连接标识或用户信息。协议参考 [81voltd](https://manpages.debian.org/testing/81voltd/81voltd.1.en.html) 和 [libqmi IMSDCM](https://github.com/linux-mobile-broadband/libqmi/blob/main/data/qmi-service-imsdcm.json)。

使用独立的 [IMSA 客户端](https://github.com/linux-mobile-broadband/libqmi/blob/main/data/qmi-service-imsa.json)绑定默认订阅（值 0），在同一连接查询绑定、注册和服务状态。另用 IMS 设置客户端读取注册、语音和短信开关。保留原先未绑定的两次状态读取作对照。开关、数据连接和实际注册分别记录。

**真机观察中断。** USB 最后一条进度为 WLAN 第 7 步开始，前 6 个模块均已完成加载。该标记在最后的状态检查和加载模块的系统调用之前发出，不能定位故障指令，也无法证明执行到了 ath10k_snoc。无线就绪窗口为 4,021 毫秒，含 51 个样本，最长间隔 101 毫秒，均在之前四次完整启动的范围内。随后 USB 枚举为高通 900E 诊断模式。没有收到基带就绪、服务枚举或 IMS Data 发布记录。

恢复后，在不加载 WLAN 的独立诊断镜像上，基带上线后主动请求一次 IMS IPv6 连接。该观察版按设计回复不支持。两次中国移动 LTE 采样均为本网注册，未绑定的 IMSA 查询仍返回 `invalid-operation`。手机按时回到 fastboot，A/B 不变。

**12 月 28 日的 IMS 数据实测。** 在线请求获准后约 1.66 秒收到基带请求，约 2.40 秒完成 WDS 建链和 IPv6 地址通知。两者相隔约 0.75 秒，时间取自 USB 接收记录。约 126.93 秒时确认 WDS 已停止。IMSA 绑定成功，读回的绑定值与请求值 1 一致。绑定前后两种客户端的注册和服务查询均返回 `invalid-operation`，IMS 设置客户端也接受绑定但拒绝读取。不能仅凭这些返回值判断网络拒绝注册或服务开关关闭。旧记录把读回的 1 标为 `binding=primary`，实际只能证明请求值和回读值一致。[另一份实现](https://code.luxferre.top/luxferre/bananarchy/raw/commit/f4d3b660679218f64edc35ce3aff610d2de5178c/src/bananarchy-daemons/ims_qrtr.h)记录了 IMS 设置端点在非零绑定值下也会遇到同一错误。

**默认绑定的对照结果。** 改用值 0 后，在同一轮测试中，绑定的客户端读到蜂窝网络 `registering` 和注册、语音、短信三个开关开启，未绑定的客户端仍返回 `invalid-operation`。此时语音和短信服务均为未知。单次采样不能确认最终注册结果。后续版本在基带就绪后约 75、105、145 和 180 秒分别建立临时客户端采样，记录注册错误码的百位范围，不记录原始错误码或错误文本。WDS 的运行时设置只报告 PCO、代理地址列表和 IM-CN 标志的有无或未知，不保留代理地址。未返回某个字段不能证明网络没有提供该服务。

**IPA 接口关闭时的连续采样。** 在射频上线获准后约 15、45、85 和 120 秒，四次默认绑定查询均返回蜂窝网络 `registering`，无注册错误码，语音与短信服务状态均未知。四次 NAS 语音域采样都是 3GPP。WDS 返回 PCO 标志开启、IM-CN 标志关闭，按上述实现对字段 `0x2e` 的解释，存在 IPv6 P-CSCF 代理地址。建链约 124 秒后确认释放。这里验证了基带获取地址和查询状态的路径，仍未验证代理可达、注册完成或具体失败原因。

**12 月 28 日信令传输对照。** `ims` 和 `voice` 均使用 [7.3.9 无线内核包](linux739.zh-CN.md)锁定的 `rmnet.ko`。通过建立承载的同一个 [WDS 客户端](https://github.com/linux-mobile-broadband/libqmi/blob/main/data/qmi-service-wds.json)，在激活后约 0、4、14、34、74 和 115 秒读取服务状态与计数变化。包数、字节数、错误和丢包均只记录类别，不采集 SIP 报文内容。计数不可用与零值分开记录。

| 临时链路 | WDS 观察 | 默认绑定的 IMSA 采样 | NAS 语音域 |
| --- | --- | --- | --- |
| IPA 关闭 | 6 次均已连接。起初收发均增长，随后 4 个间隔仅发送增长。 | 4 次均在注册中，语音和短信状态未知 | 4 次均为 3GPP |
| IPA 和 QMAP 启用 | 6 次均已连接。起初收发均增长，随后 4 个间隔收发均未变化。 | 4 次均已通过蜂窝网络注册，语音和短信服务可用 | 4 次均为 IMS |

启用链路后，USB 在射频上线获准后 2.72 秒报告承载就绪，首次查询（15.16 秒）已注册，126.96 秒确认 WDS 停止。临时接口 `rmnet0` 有接收、无发送，其统计范围与基带的 WDS 计数不同。应用处理器上未配置 IPv6 地址或路由。此次同时启用了两个接口，无法单独归因，也无法判定丢失了哪条 SIP 消息。

### 中国移动试拨

只有独立的 `voice` 镜像在 [Rust 试拨程序](baseband/voice.rs)中固定使用 10086，使用实例 0 上的 [QMI Voice](https://github.com/linux-mobile-broadband/libqmi/blob/main/data/qmi-service-voice.json) v2 端点。独立的语音和 IMS 诊断不加载 WLAN 固件和模块。蜂窝联网桌面仍默认加载两者。试拨版使用上面同一套临时 IMS 链路。

射频上线后，要求主用 USIM 就绪、已注册中国移动本地 LTE 网络、电路域和分组域均已附着。请求通话状态通知，另行读取通话列表确认状态。若有结束原因，仅保留本次呼出的原因类别。仅在空闲时拨一次 [10086](https://www.10086.cn/support/service/channel/10086/index.html)。只跟踪基带为本次呼出返回的语音通话编号。接通约 3 秒或最多等待 45 秒仍未接通时请求挂断，随后核对这通电话已结束或从列表消失。仅有拨号应答不能通过验收。不重拨、不发送按键、不自动接听。只记录状态、通话类型、无线制式和限定的错误类别。用接通时的通话类型和无线制式区分 LTE 上的 IP 语音与语音回落。接通不能证明音频、来电或原版电话应用已可用。

**未接入 IMS 数据服务时的试拨。** 已注册中国移动 LTE。基带接受了一次拨号，始终报告 LTE 呼出中，未观察到振铃或接通。约 25.5 秒后发送挂断，基带接受，随后确认通话列表已空。本次通话验收失败。手机返回 fastboot，两个启动槽未变。IMSA 注册和服务查询均被拒绝，原因为 `invalid-operation`。另一次蜂窝联网测试中，语音偏好为分组域优先，LTE 和 IMS 语音支持位均为是，[语音域为 3GPP](https://www.freedesktop.org/software/libqmi/libqmi-glib/latest/enum.NasLteVoiceDomain.html)，采样时 GSM 无服务。不能据此确认 IMS 已注册或语音回落可用。

**接入 IMS IPv6、IPA 接口仍关闭时的试拨。** 12 月 28 日第二次成功建链，从基带请求到通知地址约 0.81 秒。确认空闲后基带接受了一次 10086 拨号，只观察到普通语音类型的 LTE 呼出。四次 NAS 采样中，前三次语音域为 3GPP，最后一次未知，均未观察到 GSM 服务。拨号获准约 34.7 秒后，通话已从列表消失，早于本地 45 秒上限。未观察到振铃、接通或本地主动挂断。语音验收失败。IMS 连接随后已释放，后期采样再次确认中国移动 LTE 本网注册。仅凭通话列表无法确定释放原因。

**12 月 28 日通过 VoLTE 接通 10086。** 一加 6T 在另一次 RAM 启动中启用 IPA 和 QMAP，首次查询（射频上线获准后 15.11 秒）再次确认已通过蜂窝网络注册 IMS。确认空闲后，基带接受了一次普通拨号。以拨号获准为起点，USB 在约 2.95 秒时首次报告振铃，4.52 秒时报告接通。呼出、振铃、接通三个状态均为 `mode=lte type=ip`。观察到接通后约 3.21 秒，适配器请求挂断。基带接受挂断并报告本地结束，随后确认该通话已从活动列表消失。覆盖此次通话的采样间隔内，WDS 收发包数和字节数均增长，不能据此确认音频送达。挂断后的两次 IMSA 采样仍为已注册，语音和短信服务均可用。临时链路关闭，射频上线获准后 126.87 秒确认 WDS 停止。本次使用 [Telepathy Ring](services.zh-CN.md#语音服务接口) 下层的诊断拨号程序。

### RAM 中的 PR1.3 原版电话

沿用 `voice` 的锁定输入和临时 IMS 链路，选择表中的一种[电话测试模式](#配对的-739-无线诊断)。详见[服务路径与权限范围](services.zh-CN.md#语音服务接口)。两种模式均不改变已安装系统。只拨打事先约好的测试号码。呼出提示仅接收一个手机号码，输入时不回显。不要将号码写入命令行、文件或共享日志。射频上线后，主机通过配对 USB 单独发送号码。只有 Ring 发来匹配的请求才会拨号。接通约 9 秒后，请求原版 CallUi 挂断。适配器另设基带释放时限。

协调来电测试时，等到 `PHONE stage=listen` 再通知对方拨入。若只能远程操作，可在振铃前于本次采集目录中创建空目录 `defer-ui`。接收工具在待接听阶段消费该目录，将来电呈现给 CallUi 的时间推迟到操作员确认后。这个目录本身不能接听来电。振铃期间，通过其他渠道确认来电者。如需远程接听，在本次私有采集目录中创建空目录 `answer-<offer>`，末尾使用当前 `PHONE offer=` 后的 16 个十六进制字符。接收工具只消费一次该目录。请勿预先准备接听请求。手机忽略不匹配或已过期的回复。接听成功要求重新读取通话列表，并确认 LTE 上的 IP 通话已激活。等待期间没有来电或来电未接均不能算作接通。双方都可以正常挂断。

只有在通话双方同意并约好声学测试时，才用 `answer-acoustic-<offer>` 替代普通接听目录。接通后 6T 通过扬声器播放两声短扫频提示。主叫先听，然后在第 8 到 14 秒说话，其余时间保持安静至第 20 秒。限时运行的辅助进程比较顶部麦克风在两个测试时段的平均绝对振幅和两个安静时段中较大值的两倍。每个采样块在内存中使用后即清零，进程只返回哪些时段超出阈值。该测试会受环境声干扰，只能观察声学耦合，不能判断语音质量。

若双方另行同意在通话后段再播一组提示音，用 `answer-repeat-<offer>`。主叫在第 8 到 14 秒数数，第 20 到 22 秒再听第二组，28 秒后挂断。只有重新查询并确认同一通话仍在接通状态，才会触发第二组。此请求要求原版服务接听。25.2 秒的比较过程在第 11 和 21 秒复查双向 PCM 运行状态和 RX0 设置。`PHONE repeat=done` 分别报告首组、说话时段和末组是否超过各自前后两个安静时段均值的两倍。请另行确认主叫听到了哪些声音。普通接听不会播放提示音，也不会启用顶部测量麦克风。

经双方同意，如需在不打开第二条麦克风采集流的情况下对照，使用 `answer-cues-<offer>`。主叫保持安静，在接通开头和约第 20 秒聆听。适配器播放与两组测试相同的提示音，每组播完后检查现有通话采集流的状态和 DEC7 音量。此模式不启动声学测量，不读取音频采样，也不允许直接接听。主机要求原版界面接听并完成两次播放，声音是否送达须向主叫另行确认。

如果双方明确同意在 CallUi 退出后继续声学测试，可针对本次延迟呈现的来电使用 `answer-acoustic-if-exited-<offer>`。适配器先通过 CallUi 请求 `AnswerCall`。只有确认原版进程已退出，且复查仍是同一通处于振铃状态的 LTE IP 来电时，才会直接请求基带接听。仅丢失总线名称不足以触发直接接听。报告中应将 `PHONE stage=direct-answer` 与 Ring 接听分开记录。

最初几轮采集中的 `PHONE audio=duplex` 表示 DSP 两个方向准备完毕。更新后的[通话适配器](baseband/handset.rs)只有在 VoiceMMode1 两个方向都进入 ALSA `RUNNING` 后才报告此事件。7.3.9 的 WCD934x 驱动在启动回调中启用 SLIMbus。播放侧启动前将应用指针推进一个周期，通话适配器不读写语音采样。关闭设备并恢复控制项后报告 `PHONE audio=closed`。请另行确认两端各自的听感。适配器不保存通话语音。上述检查也不能证明真人触控操作正常。

**12 月 28 日原版电话呼出测试。** 配对的 6T 上线约 15.2 秒后，IMS 已通过蜂窝网络注册。原版 CallUi、Mission Control 和 Ring 创建了一个通话通道。以基带接受拨号为起点，USB 报告显示约 2.74 秒后回铃，22.57 秒后接通，全程为 LTE 上的 IP 通话。对方确认接听。接通约 9.62 秒后，原版挂断操作触发本地释放。DSP 双向通道成功打开和关闭。对方未能确认听到声音。本次调用与通话记录应用相同的接口，未点击拨号键盘。采集报告及返回后的槽位检查通过。

**12 月 28 日来电测试。** 配对的 6T 上，Ring 发出通道通知，CallUi 随后发出 `NewCall`。在远程请求接听后，原版进程异常终止。经单独授权，适配器直接接起了仍在振铃的同一通来电。基带报告 LTE IP 通话持续约 24.55 秒，双向音频关闭后通话列表回到空闲。原版接听失败。本机向扬声器发送了两次提示音，主叫反馈全程无声。独立测量麦克风打开失败，本次声学验收未通过。7.3.9 的 Q6ASM 驱动要求周期和缓冲区帧数都是 480 的整数倍。测量周期已由 1024 帧改为 960 帧。

**本地来电回放。** 在配对 6T 上另用 7.3.9 临时桌面，未加载无线模块，由本地 CSD 事件模拟来电。第一次回放结束时仍有振动请求，最终状态检查失败。改用限时回放后，先复现了原版 CallUi 在接听前中止，又发现新增光栅路径在第一次图像转换时崩溃。修正后的 ARM 绑定通过地址传递 Qt 4 图像转换参数。随后回放中，原版客户端处理了 `NewCall`、`AnswerCall` 和 `EndCall`，适配器收到原版 Ring 的 `Answer` 和 `Release`。模拟事件不能证明网络接通或通话音频可用。

**12 月 28 日原版电话来电测试。** 配对 6T 上，中国移动 VoLTE 实际来电进入原版 CallUi。操作员确认主叫后，通过配对 USB 请求 `AnswerCall`。Ring 发出 `Answer`，复查仍为同一通来电后，基带接受接听。USB 报告显示，确认约 0.76 秒后进入通话，接通约 25.04 秒后回到空闲。原版进程保持连接，未使用直接接听。960 帧周期的测量顺利完成，仅检测到本机提示音。主叫反馈全程无声，并确认按约定时段说话。双向语音未通过。未手动操作触屏，也没有人在听筒旁确认听感。

**通话音频启动检查。** 6T 离线测试显示，两个 PCM 仅完成准备时，听筒和麦克风供电路径已经开启。额外打开两个多媒体 PCM 后，混音器和多媒体节点也会上电。修正后的通话适配器在未打开这些额外 PCM 时就能启动 VoiceMMode1 并确认双向运行。关闭后所观察的 30 个供电节点全部断电。本次检查未读取音频。之前的实网来电已通过采集及 A/B 返回校验，使用的是仅准备 PCM 的旧版适配器。

**12 月 28 日双向音频流启动后的来电测试。** 同一台配对 6T 上线约 15.21 秒后通过 WWAN 注册 IMS。中国移动实际来电由原版 CallUi 经 Ring 接听。操作员确认约 0.55 秒后，基带接受接听。USB 观测显示，确认约 0.77 秒后进入 LTE IP 通话，持续 24.56 秒。两个音频流均进入 `RUNNING`。主叫清楚听到 6T 扬声器发出的两声短提示音，并确认在第 8 至 14 秒连续数数。这证实提示音通过了上行链路。独立的顶部麦克风仅检测到本机提示音，数数时段未超过阈值。结束后双向音频流关闭，通话回到空闲。采集和 A/B 返回检查通过，未使用直接接听。尚未确认通话时听筒是否出声，也未验证人声清晰度。

**单次离线听筒校验。** 经同意，临时 RAM 镜像在无线关闭、无通话时做了一次约 6 秒的比较。MultiMedia1 经相同的 SLIMbus RX0 听筒通路播放两组短扫频音，数字音量与通话相同（75）。第二组采样振幅是第一组的四倍。顶部麦克风测到的两组信号均超过通话使用的[同一阈值](baseband/voice.rs)。校验逐块清零内存中的采样，测量仅保留两组是否过阈值，结束后恢复混音器控制项。这证实顶部麦克风能测到听筒的本地播放。校验未经过 VoiceMMode1 通话下行，主叫语音响度也未知，先前未检出数数声不能证明听筒无声。A/B 返回检查通过。独立的桌面检查只报告了 3 次 GLES 换帧，低于 10 次的最低要求，未通过。本次仅记录音频专项结果。

**同一通话内比较两档听筒音量。** 单独的临时镜像通过原版 CallUi 和 Ring 接听了一通约 33.01 秒的 LTE IP 电话。主叫确认第 8 至 14 秒和第 19 至 25 秒都按时数数，音量相近。适配器在两段内分别复查双向 PCM 运行状态和 RX0，第 16.2 秒只将 RX0 从 75（−9 dB）调到 84（0 dB）。75 时整段响度和独立的短音判据均未过阈值，84 时两项均通过。短音判据要求去除直流偏移后，至少三个不同的秒段中各有一个 200 毫秒片段同时超过前后两个安静时段均值的两倍。顶部麦克风检出了本机提示音，主叫却反馈全程无声。下一轮从接通起就使用 0 dB，仍需复查上行稳定性。未保存录音。

**12 月 28 日固定 0 dB 的实网复测。** 中国移动 VoLTE 再次由原版 CallUi 和 Ring 接听，未使用直接接听。USB 观测显示，操作员确认约 0.76 秒后进入通话，接通约 32.56 秒后回到空闲。第 11 和 21 秒复查时，VoiceMMode1 双向 PCM 均在运行，RX0 均为 84。顶部麦克风按原有阈值检出了前后两组本机提示音和说话时段的响度变化。主叫确认在第 8 至 14 秒数数，其余时间保持安静。固定音量后再次检出，说明之前的变化不能仅用切换增益解释。

主叫只听到了后面一组。本机分别在接通约 3.06 秒和 22.46 秒后报告播放完成。双向音频流启动后的三次实网通话中，主叫仅有一次听到了开头的提示音，当时使用旧听筒音量。本机检出提示音不能证明上行送达。目前同一通电话中已有两个方向传声的证据，接通初期的上行仍不稳定。尚不能确定何时开始听到人声，也未验证听筒语音清晰度。无人现场操作 6T，未保存音频。两档音量对照与固定音量复测均通过采集及 A/B 返回校验。

**先启动麦克风。** 7.3.9 的 q6voice 驱动在两个方向都打开时启动 DSP。旧适配器此时只准备好了播放流，两个方向均未触发。新版[听筒和麦克风适配器](baseband/handset.rs)先启动采集并确认运行，再打开并启动播放，随后复查采集状态。主机模拟器用模拟混音器和 PCM 接口执行实际 Rust 打开及关闭函数，覆盖正常启动和 10 个失败点，包括接入 DSP 时采集状态丢失。所有情况都释放了设备并恢复混音器。

单独的临时来电镜像在每组提示音后接一个不同的离线合成普通话短词，事先不向主叫透露词语。DEC7 仍为 75（−9 dB）时，从设置通话路由开始，约 37.8 毫秒后采集进入 `RUNNING`，50.1 毫秒后播放设备打开返回，69.8 毫秒后双向状态复查通过。原版 CallUi 和 Ring 接起这通约 32.07 秒的 LTE IP 来电。顶部麦克风检出两组本机声音和主叫数数时段的响度变化，主叫反馈全程无声。单独提前启动麦克风未解决问题。计时探针和短词只用于诊断镜像。

**底部麦克风检查。** 第二个临时镜像沿用采集先启动的顺序，将 DEC7 由 75（−9 dB）调至 84（0 dB）。经同意，MultiMedia4 的独立测量通路改由 ADC4 经 DEC6 取样，停用 ADC3 测量。两组提示音及各自随后的短词分开比较，使用相同阈值。这通约 31.59 秒的电话安排主叫全程安静聆听。采集在 34.4 毫秒后进入运行，播放设备打开在 46.7 毫秒后返回，66.5 毫秒后确认双向运行。四个测试时段均检出响度变化，中间的安静时段未过阈值。四次复查均确认 DEC7 为 84、采集流正在运行。主叫反馈全程无声。由此可以确认独立的 DEC6 通路能测到 ADC4 的声音，尚不能证明 DEC7 送往 DSP 的信号或远端实际收到的内容。临时测量程序在内存中逐块清零，只返回是否检出的标记，不保存语音。

**DSP 对照。** 又一通约 31.07 秒的实网来电沿用底部麦克风测试，只在打开通话设备前将 `VoiceMMode1 TX Topology` 从单麦回声与噪声抑制临时切到 `NONE`。四次复查均读回了指定设置。独立的 ADC4 通路再次检出两组提示音和短词，主叫仍反馈全程无声。挂断后适配器恢复原设置并读回确认。这些试验不足以支持更改默认启动顺序、DEC7 增益或回声处理。

**12 月 28 日无并行测量时听到了短词。** 第四通 6T 临时系统实测恢复原先先打开播放流的顺序、DEC7 音量 75 及单麦回声与噪声抑制。原版 CallUi 和 Ring 接听，通话约 33.09 秒。仅播放模式沿用前两次 ADC4 实验的测试信号，没有打开第二条采集流。进入通话后约 3.50 秒和 22.94 秒收到播放完成报告，两个时点的通话采集状态及 DEC7 音量检查均通过。

临时镜像每组信号在第 1 和 2 秒分别播放一声扫频音，从第 2.66 秒起播放普通话短词。第二组在约 19 秒后复查同一通电话仍在接通状态才触发。事先未告知词语，主叫反馈开头未听到提示音，隐约听到“气球”，后段听到提示音和“手表”。两个词均吻合。上述时间是测试信号的编排时间，不能据此推断网络延迟。开头的语音已部分可辨。本次同时恢复了音频启动顺序并关闭了并行测量，无法将差异归因于其中一项。仅凭提示音缺失也无法区分测试音被抑制和正常语音丢失。保留原通话设置，后续可在无并行采集的条件下直接测试接通开头的人声。

### 中国移动 IPv4

本次 RAM 诊断用 `--wcn-739 --rmnet` 构建 [7.3.9 无线内核包](linux739.zh-CN.md#独立的-739-无线内核包)。将输出目录中的 `rmnet.ko` 放到硬件缓存中，同时准备公网测试所用的已锁定 curl 和 TLS 软件包。原内核归档保持不变。使用 `--wcn-739 data --session-seconds 300`、私有的 `wcn739=data` 配对配置和 `--wcn-data-once`。测试会使用 SIM 卡流量，可能产生运营商费用。全程不开启 WLAN 或 USB 网络。

[请求射频在线](#直接请求射频在线)后，第 120 秒的快照必须显示主用 SIM 就绪、基带在线且未报告限制、非漫游状态下注册中国移动 LTE 并已附着分组域。[Rust 适配层](baseband/data.rs)参照 [ModemManager](https://github.com/linux-mobile-broadband/ModemManager/blob/main/src/mm-port-qmi.c) 映射基带和 IPA 端口，协商裸 IP 和 QMAPv4，绑定复用通道 1，用 [cmnet](https://android.googlesource.com/device/sample/+/ics-mr0/etc/apns-full-conf.xml) 建立一次 IPv4 连接。不写入接入点配置，不开启自动连接。

[临时网络配置](baseband/rmnet.rs)使用 WDS 返回的地址、MTU 和 DNS，添加指向该接口的路由。IPA 的 MTU 为 1500 字节，扣除各占 4 字节的 MAP 头和上行校验和头，IP 层最多可用 1492 字节。复用已有的低权限检查程序，将套接字绑定到 `rmnet0` 的地址。分别验证苹果联网检测页和 example.com 的 TLS 证书、HTTP 200 和预期正文，禁止重定向。验收时检查两次访问、双向包计数、链路启用时的监测样本、WDS 停止、接口移除和后期注册状态。只向主机报告状态类别。本诊断不提供常驻联网、PR1.3 连接开关或 IMS 服务。

**一加 6T 已通过中国移动 IPv4 访问公网。** 首次测试中，WDS 接受了拨号请求，但子接口启用失败。按 QMAPv4 的开销限制 MTU 后，子接口成功启用。第二次测试停在域名解析，链路收发计数均为零，RAM 镜像仍只使用 `hosts: files`。为蜂窝测试镜像启用 `hosts: files dns` 后，两次 HTTPS 请求均通过验证。第三次测试在 `rmnet0` 上记录到双向收发，并确认 WDS 已停止本次连接。全程未开启 WLAN 或 USB 网络。

### 中国移动交互桌面

按 [ICD2 镜像](#通过-icd2-使用蜂窝数据) 的流程构建，使用 `--wcn-739 mobile --session-seconds 600` 启动十分钟 RAM 桌面，也可选择 420 到 1800 之间的整数秒数。使用 `wcn739=mobile` 配对该镜像和硬件包的摘要，再通过 `--wcn-mobile-once` 启动一次。需要已开通数据业务的中国移动 SIM 卡。系统自动连接 CMNET 并发起两次小流量 HTTPS 请求，可能产生费用。保持 USB 连接，等主机提示 `China Mobile connected. Touch is now available.` 后再触控。

可以打开原版设置的互联网连接页，或直接使用应用。系统不会自动启动应用或回读画面。总时长包含启动、注册和收尾。选择 600 秒时，实际联网窗口约 333 秒。可以在设置中提前断开。每次会话只连接一次，断开后如需再次联网，请启动新会话。到期自动回到 fastboot，不改变已安装系统。WLAN 固件和驱动与 300 秒验收版一样默认加载，接口保持关闭。

一加 6T 真机的 420 秒会话中，蜂窝数据接口保持在线约 153 秒。主机收到可触控提示，15 次采样均显示蜂窝链路已启用、WLAN 接口关闭。两次 HTTPS 检查通过，自动断开后数据上下文已删除，主机没有收到画面。本次无人操作，尚待手动验证触控和在原版设置里提前断开。

### 通过 ICD2 使用蜂窝数据

沿用[中国移动 IPv4](#中国移动-ipv4) 的输入，使用 `--wcn-739 mobile --session-seconds 300` 构建，配备独立的私有 `wcn739=mobile` 配对文件并用 `--wcn-mobile-once` 启动。此模式直接进入临时 RAM 系统，会用真实 SIM 卡流量，可能产生费用，还会私下回读两张画面。请勿触碰屏幕。保留一次性请求凭据、原版文件系统比对结果和 A/B 返回记录。

蜂窝联网镜像默认加载 WLAN 固件和驱动。它采用与 station 镜像相同的 ath10k 固件、板级数据和无线监管数据库。基带和 WLAN 固件服务就绪后，内核依次加载 [7 个 WLAN 模块](wcn739.py)。全程检查设备是否报告 `wlfw=1 wlan_down=1`。无需扫描、关联或填写 WLAN 凭据。仅此镜像把硬件包解压上限调整到 324 MiB，压缩上限不变。独立的 `data` 诊断和离线镜像仍使用各自原有的输入。

注册成功后由 [PR1.3 网络服务](services.zh-CN.md#通过-icd2-使用蜂窝数据) 请求 CMNET。两次 HTTPS 检查仍独立执行。只有 libconic 确认目标接入点已连通，才请求打开原版互联网设置和浏览器。检查两张私有画面，核实设置显示的连接和 example.com 正文。进程已启动或画面摘要匹配都不足以证明网页加载成功。测试最后请求断开并移除链路。接入点和 DNS 设置仅保存在 RAM 中。

**一加 6T 中国移动实测。** 两张私有回读画面分别显示原版设置中的「China Mobile」「Connected」和原版浏览器里的 example.com 正文。独立的两次 HTTPS 检查通过，`rmnet0` 有双向流量。首次显示网页时，释放 libconic 客户端后仍有其他应用引用，测试超时。改用 ICD2 用户断开请求后，WDS 已停止，上下文已删除。WLAN 驱动保持加载，接口未启用。这是 300 秒的临时 RAM 测试，连接一次，拿到地址约 33 秒后请求断开。尚未验证手动触控、重复拨号、与 WLAN 切换、常驻联网、通话和短信。

**信号和浏览器复测。** 6T 的三次自动测量均报告五格 LTE 信号。前两次在浏览器启动 16 秒后采样，画面仍在加载。等待 34 秒后，原版浏览器显示网页正文，设置显示已连接，两次独立 HTTPS 请求也均成功。只调整了自动测量窗口。其中两次还读取了 NAS 语音域和语音偏好，没有改写设置。

### 公网检查

只有在获准访问公网和采集浏览器画面时，才为新的 `station` 镜像增加 `--wcn-web`。短测使用 `--session-seconds 600`，长测使用 `1800`。在私有配对文件中设置 `wcn_web=true`，并给同一条一次性连接命令增加 `--wcn-web`。普通连接测试仍只检查本地连接。所有画面、时间线和配对文件均私下保留。

原版 TLS 检查用到 9 个已锁定的 QtNetwork 头文件。旧 SDK 目录缺少这些文件时，用 [sdk_headers.py](sdk_headers.py) 在新目录重新提取。SDK 介质和 sysroot 锁定值保持不变。原版 Qt 客户端验证对端身份并完成握手检查，不发送 HTTP 请求。`web.qt_tls_results` 中的 0 表示握手成功，套接字错误为 16 加 Qt 套接字错误码，证书错误为 64 加第一项 Qt SSL 错误码。

执行 `verify.py BUILD --rootfs ROOTFS --check-shader --capture BUILD/status --require-hardware --require-internet`。这会一并检查本地连接，并要求每次计划内的 HTTPS 请求都通过。600 秒和 1800 秒的会话分别要求连续观测到至少 400 秒和 1600 秒的有效租约。请求失败时保留结果，测试程序不会重连或补发该次请求。另行核对[原版浏览器](services.zh-CN.md#原版浏览器与公网访问)画面。

报告用 `hardware.lease_samples` 和 `hardware.max_lease_interval_ms` 记录有效租约采样次数与最大采样间隔。`web.standby` 统计最后一段连续的低亮度待机时间。计时要求已有有效租约，锁屏和待机均收到应答，亮度已调到 128。终点取最后一次有效租约采样，只统计完整落在该区间内的请求。唤醒会中断计时，没有符合条件的区间时返回 `null`。此处测量的是低亮度时钟状态，尚未验证系统挂起和恢复。

主机安装了 pkg-config 和 libcurl 7.85 或更高版本时，[连接测试](tests/test_wcn_station.py)还会联测 [curl 回调](tests/wcn_web.c)和实际的 Rust 验证代码。测试覆盖 `SOCK_CLOEXEC` 与 `SOCK_NONBLOCK` 的四种组合、`wlan0` 地址绑定、失败时的资源释放，以及分次写入时的响应长度限制。所有套接字操作均为模拟操作。

2026 年 12 月 23 日，两轮独立的 1800 秒 RAM 会话通过公网检查。PR1.3 分别用 11.478 秒和 6.987 秒完成连接。每轮均取得 165 次有效租约采样，两轮分别覆盖 1648.199 秒和 1649.315 秒。每轮 15 次网络身份比对均匹配指定的 5 GHz 无线网络，三项原版服务均通过 7 次属主核对。每轮均成功验证 Apple 的 8 次响应和 Example Domain 的 7 次响应。两轮低亮度待机观测分别持续 1444.683 秒和 1444.872 秒，各有 12 次响应通过验证。两轮均在 1847 秒后返回 fastboot，A/B 状态未变，未记录到内核错误。两轮之间发生过重启，无法据此确认连续一小时在线。

先前两轮 600 秒调试未计入长测。第一轮拒绝了 libcurl 使用的套接字创建标志。另一轮缺少上电前的首次刷新回执，还有一次网页正文不匹配和一次请求超时。两轮旧记录仍无法通过公网验收。

## 在手机上使用

- [设置](retail-ui.zh-CN.md)打开原版控制面板。配对桌面中短按电源键锁定或唤醒。在解锁状态长按，预览原版关机并提前结束临时启动。
- 7.3.9 桌面使用 PR1.3 原版控制面板，显示超时初始值为 30 秒。下文的「6T 设置」出现在早期诊断中。
- 音量 0 为静音，1 至 5 档均有限幅。桌面上由原版 [sysuid](desktop.zh-CN.md) 处理两个音量键和音量浮层。

### 无线功能开发记录

**仅历史记录。** 本节中的无线开发模式和流程已退役，现行 7.3.9 构建会拒绝这些模式。无线限制和 CrashDump 风险继续生效。请保留历史证据和回执。下文步骤仅记录历史流程，不是现行操作指引。

[修订后的启动流程](modem.h)要求手机端明确确认、等待音频空闲，并且每次会话只允许尝试一次。仅将本机 `modemst1`、`modemst2`、`fsg`、`fsc` 只读复制到 RAM，供 `rmtfs` 使用。即使超时或断开热点，基带也可能自行注册蜂窝网络并运行到重启。带网页阅读器的修订版常规 Wi-Fi 流程仅在主机上测试过。[手动连接热点](#手动连接热点)测试不含阅读器。

1. 旧无线包缺少 6T 设备树指定的 IP 加速器（IPA）驱动和固件。修订后的包从[已锁定的输入](inputs.json)中补入 `ipa.ko` 和 `ipa_fws.mbn`。基带上电前，服务先核对 RMTFS 共享内存的保护页边界，仅对仍处于离线状态的基带关闭自动恢复，再加载 IPA。
2. [QRTR 监听器](qrtr_watch.h)等待本机的 PD 映射、TFTP 和 IPA 服务就绪，再等待本轮使用 RAM 副本的 RMTFS 服务完成注册。仅有进程存活不能授权上电。
3. 加载 WLAN 驱动前，服务要求基带正在运行、远端 IPA 和 WLAN 固件服务均已注册，并在 [IPA 首次握手](https://gitlab.com/sdm845-mainline/linux/-/blob/sdm845-6.16.7-r0/drivers/net/ipa/ipa_qmi.c)后看到已注册且未启用的 `rmnet_ipa0`。整个过程不配置蜂窝数据连接。若超时或丢失必要服务，就停止无线操作，不重启基带。如果基带可能已运行，控制程序不主动停止 RAM 文件服务。

核验工具将旧版手动启动记录与 `modem_ipa` 记录分开。现有证据无法确认崩溃是否由缺失 IPA 或启动时序引起，常规 Wi-Fi 版的真机限制继续生效。

此前实现过最多 24 项可见热点的手动选择、WPA2 个人版与 CCMP、手机端密码输入和 IPv4 DHCP。「网页阅读」处理 HTTPS 下的 UTF-8 网页或纯文本，正文输入上限 512 KiB，输出文字最多 64 KiB。校验证书和域名，拒绝带账户的地址与跳转，不执行脚本，不加载子资源。网页、网络名、地址和密码不随 USB 状态报告传给主机。目标网站和网络仍能看到相应请求。

## 构建和核对

所有 `--hardware` 构建都将[显示队列](scanout.zh-CN.md)链接到 ARM64 显示桥。请准备含 `aarch64-unknown-linux-musl` 目标库的 [Rust 工具链](gles.zh-CN.md#日常修改与检查)。使用 `--mcompositor` 时还需为 ARM32 EGL 适配库准备 `armv7-unknown-linux-gnueabihf` 目标库。

在仓库根目录按[基础版](README.zh-CN.md)准备 `P`、`D`、`PANEL_USB_ID`、原版 ext4、软件包、当前 `sdk_headers.py` 导出的头文件和已核验的 7.3.9 内核包。旧头文件目录可能缺少 Qt 类。另需带 `-V` 和 `--vn` 的 `glslangValidator`，可用 `GLSLANG_VALIDATOR` 指定路径。`HW_SOURCE` 是与 [inputs.json](inputs.json) 中独立的 `hardware.packages` 清单完全一致的本地目录。工具只核对和复制输入，不联网。每次构建使用新目录。

构建桌面时，请在新目录补齐旧缓存缺少的 Qt Mobility 环境光、接近、加速度和方向传感器头文件、libssc、HexagonRPC 和依赖。配对与常驻构建使用同一套离线桌面和[传感器服务](services.zh-CN.md)。固件方面仅在原有离线硬件选择中增加传感器 DSP 固件和板级配置。

所有桌面构建都需要[开机动画解码包和主机工具](retail-ui.zh-CN.md#构建和检查)。收集脚本处理当前锁定的 APK。新建硬件缓存后，将两个锁定的 armel 软件包放在缓存顶层，再调用 `fajita_hardware_build`。

```sh
python3.12 -B "$P/collect_packages.py" --hardware
python3.12 -B "$P/collect_packages.py" --hardware --source "$HW_SOURCE" --out "$D/hw-cache"
# 构建桌面时，在这一步将两个原始 .deb 文件放入 "$D/hw-cache"。
fajita_hardware_build() {
  python3.12 -B "$P/build.py" --rootfs "$D/retail/retail-rootfs.ext4" \
    --packages "$D/packages" --hardware "$D/hw-cache" --keyboard --system-ui \
    --xorg-inputs "${DUMMY_INPUTS:-$D/packages/xorg}" \
    --power-context "$D/headers" --touch-context "$D/headers" --chinese "$@"
}
# 先按 mcompositor.zh-CN.md 准备锁定的 Mesa 驱动。
fajita_hardware_build --offline --linux-739 "$D/k739/bundle" --mcompositor "$D/mesa/install/usr" \
    --out "$D/offline" --panel-usb "$PANEL_USB_ID" --session-seconds 180
python3.12 -B "$P/verify.py" "$D/offline" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

上面的 `fajita_hardware_build` 函数和 shell 变量只在当前 shell 生效。本指南后续以及 Mesa、桌面、Mac 和 ROM 指南中的示例调用该函数时都不带 `--linux-739`。请在该 shell 中设置 `HARMATTAN_LINUX_739`（如 README 示例），或在命令中传入 `--linux-739 DIR`，或将已核验内核包放到 `$D/packages/linux-739`（即 `PACKAGES/linux-739` 约定）。

以上命令使用已核验的离线 Linux 7.3.9 内核包。按 [build_linux739.py](linux739.zh-CN.md#离线复现) 用文档中列出的源码输入、仓库内板级源码和工具链构建。构建按 `--linux-739 DIR`、`HARMATTAN_LINUX_739`、`$D/packages/linux-739` 的顺序选择内核包。缺少或不完整时会在创建输出目录前停止。

新构建、常规启动和维护只支持 7.3.9。历史 6.16.7 镜像和清单保留原身份，仅用于只读核验。旧内核配对参数和已退役试验模式不能用于现行构建。

- 核验镜像时配合构建编译器使用 `--check-shader`，重新编译 [scale.comp](scale.comp)。桌面还会编译 [card.comp](card.comp)。每个适用的 SPIR-V 模块在显示桥中必须恰好出现一次。
- `--mcompositor PREFIX` 一并启用 Home、时钟、日历、键盘、设置和原版窗口管理器。
- 离线桌面默认 120 秒，日常联网桌面默认 600 秒，`--session-seconds` 最长均为 1800 秒。独立启动和演练另见[方案](rom.zh-CN.md)。
- 基础镜像包含早期 GPU 固件、程序和固定的文件清单。一般增强版把额外资源放在 `hardware.gz`。主机核对镜像、清单和载荷后，待手机的配对 USB 标识、运行编号、时钟和接收请求匹配，再经同一串口发送一次。手机先用内核 AF_ALG 核对 SHA-256，再按内置清单解压到 RAM。只接受指定文件、权限和长度。不得手工拼接或由通用接收器发送。
- 在原有[私有配对文件](README.zh-CN.md)中独立核对 `image_sha256` 和 `panel_usb_id`，另加 `hardware_sha256`（`manifest.json` 的 `hardware.sha256`）和布尔值 `wifi_calibration_readonly`。本离线示例设为 `false` 并省略 `manual_wifi` 和 `usb_network`。旧版无线禁令继续生效。不要从未检查的清单自动生成可信配对记录。

下面仅做本地核对。`OFFLINE_PROFILE` 指向本机私有文件。

```sh
python3.12 -B "$P/paired_boot.py" "$D/offline" --profile "$OFFLINE_PROFILE" --panel-status "$D/offline-status"
```

在[已配对的手机](README.zh-CN.md#真机边界)上启动离线交互版时，直接追加 `--fastboot "$FASTBOOT" --boot`。只读核对设备时将 `--boot` 换成 `--check-phone`。每次启动给 `--panel-status` 指定新目录。全程保持连接。配对启动器会再次检查电量、机型、解锁和 A/B 状态，返回后复核。重启、断线或收到启动应答本身均不足以通过整轮验收。

```sh
python3.12 -B "$P/verify.py" "$D/offline" --rootfs "$D/retail/retail-rootfs.ext4" \
  --capture "$D/offline-status" --require-hardware
```

纯离线版和专项测试使用 `--require-hardware`。历史无线采集仍可离线分析，包括原有的 `--require-connection` 检查。检查通过不会解除无线限制。

| 参数 | 除显示、配对返回、Adreno 和扬声器链路外还要求 |
| --- | --- |
| `--require-radio-idle` | 包含 Wi-Fi，但全程未请求开启，未复制校准数据 |
| `--require-hardware` | 纯离线包无需无线证据。历史无线采集保留原有规则：驱动测试需逐项收到加载回报且接口保持关闭，联网记录需按序手动开启并列出热点，被动扫描需通过前后两段观察、确认扫描完成且结果非空 |
| `--require-connection` | 7.3.9 `station` 需要核实原版各服务的属主、连接成功事件、两次内核 SSID 匹配和持续有效的 IPv4 租约。旧版手动连接记录沿用原有的关联和租约要求 |
| `--require-internet` | 需启用 `--require-hardware`，核实公网连接测试配置、完整的连接证据和 5 次或 15 次经过验证的 HTTPS 响应。浏览器渲染另行检查。 |

## 离线板级核对

三个标准库模块在主机上离线完成核对。[fdt.py](fdt.py) 解析并校验编译后的 FDT v17。[moduleinfo.py](moduleinfo.py) 读取真实 ELF 的 `.modinfo` 节并校验依赖图。[board.py](board.py) 将会选中的设备树节点、IKCONFIG 与实际 `.ko` 文件对应起来。它们不连接手机、不在真机上运行，也不修改输入锁。

离线比较两份 DTB，按路径稳定排序输出关键属性变化：

```sh
python3.12 -B ports/fajita/fdt.py diff left.dtb right.dtb
# 开头的 diff 可省略。可用 --property NAME 追加要比较的属性。
```

`fdt.py` 要求 FDT 版本 17 且 `last_comp_version` 为 16。它核对各块边界、4/8 字节对齐与填充、内存保留区终止项、保留区重叠与 64 位溢出、重复节点与属性、节点属性顺序、`FDT_END` 和 NUL 字符串列表。字符串块不要求 4 字节对齐。没有属性时允许空字符串块。节点的启用状态包含所有祖先，并用迭代方式遍历。比较忽略 phandle 编号。禁用的节点移动后仍显示为旧路径删除和新路径新增，但不要求对应固件存在。

`build.py` 和 `verify.py` 将已校验的启动树与硬件 `records` 交给 `board.verify`。它们直接把已解压的内核字节交给 IKCONFIG 提取。`build_linux739.py` 在打包核对中使用同一套 DTB、配置与模块检查。`packages.kernel_module` 对旧 `.ko.zst` 使用原始 `.ko` 文件名进行校验。

`moduleinfo.py` 要求真实的小端 ELF64 `ET_REL` AArch64 对象。它核对 ELF 版本 1、64 字节的 ELF 头与节头，以及有界的节表。它只从 `.modinfo` 节读取模块元数据，并核对模块名、发行版与归一化依赖。不同检查可以分别调用它。在明确的加载顺序中，缺失、重复、倒置或成环的依赖都会被拒绝。这些检查只验证选定的板级约束，不覆盖所有外设。

配置检查覆盖 `ARM64=y`、`MODULES=y` 与 `QCOM_GPI_DMA=m`。选中的内核模块必须对应构建它的 Kconfig 选项，包括 `qcom_common` 对应 `CONFIG_QCOM_RPROC_COMMON=m`，`qcom_q6v5` 对应 `CONFIG_QCOM_Q6V5_COMMON=m`。外部 `fajita_*` 驱动不做 Kconfig 映射，由各自的模块规则核对。选中 `uinput` 或 `algif_hash` 时，还分别要求 `INPUT_UINPUT=m` 与 `CRYPTO_USER_API_HASH=m`。旧内核要求 `REGULATOR_QCOM_REFGEN=m` 与 `INPUT_QCOM_SPMI_HAPTICS=m`。7.3.9 内核要求 `REGULATOR_QCOM_REFGEN=y` 与 `INPUT_QCOM_PMI8998_HAPTICS=n`。为支持存储勘测、恢复和常驻路径，7.3.9 内核还要求内置 `SCSI=y`、`BLK_DEV_SD=y`、`EFI_PARTITION=y`、`SCSI_UFSHCD=y`、`SCSI_UFSHCD_PLATFORM=y`、`SCSI_UFS_QCOM=y`、`PHY_QCOM_QMP=y`、`PHY_QCOM_QMP_UFS=y`、`F2FS_FS=y`、`FS_ENCRYPTION=y`、`FS_ENCRYPTION_INLINE_CRYPT=y`、`BLK_INLINE_ENCRYPTION=y` 与 `SCSI_UFS_CRYPTO=y`。配置错误会给出选项名，模块被选中时也会给出模块路径。

集中绑定表按真实 `.modinfo` 别名与已启用的设备树节点核对选中的 `.ko` 文件。该表覆盖 `rmi_i2c`、`bq27xxx_battery_i2c`、可选的 `qcom-spmi-rradc` 与 `qcom_smbx`、`snd-soc-sdm845`、`snd-soc-tfa98xx`、`qcom_q6v5_pas`、桌面版 `fastrpc`、旧内核选中的调制解调器、IPA 与 ATH10K 驱动，以及外部 `fajita_vibra` 驱动。所需的 `.modinfo` 别名必须包含精确的 `of:N*T*C<compatible>` 项。对应节点必须包含该 compatible 字符串，且节点与其所有祖先都必须启用。禁用的 `gpi` 节点不会被推广为必须启用。

两份 DTB 都要求 `syna,clip-y-high = 2339`。旧 DTB 还要求 `syna,clip-x-high = 1079`。7.3.9 DTB 移除了该属性。7.3.9 DTB 要求启用的 `/soc@0/regulator@ff1000` 节点，且 compatible 为 `qcom,sdm845-refgen-regulator`。同样的存储路径还要求启用 `/soc@0/ufshc@1d84000`（`qcom,sdm845-ufshc`）和 `/soc@0/phy@1d87000`（`qcom,sdm845-qmp-ufs-phy`）节点。即使缺少 `modem_check`，Wi-Fi 也要求 MSS 节点启用。硬件包要求 TFA 固件 `lib/firmware/tfa98xx.cnt`。检查覆盖 GPU、ADSP、SLPI 和 CDSP 节点以及选定的固件与模块边界，不检查所有外设。

运行期加载顺序是明确的。7.3.9 桌面硬件包的组顺序为 `common -> sensors -> audio`。专用 `--rescue-copy --storage-survey --boot-audit` 非桌面 7.3.9 硬件不载入 sensors 组，只加载 `common -> audio`。`--install-plan` 是独立的维护构建，也使用相同的非桌面硬件组。7.3.9 的普通存储勘测使用原版桌面，并同时传入 `--mcompositor PREFIX --storage-survey --boot-audit`。6.16.7 的硬件组顺序为 `common -> audio -> sensors`。两个发行版中 `fajita_panel_state` 都早于硬件组加载。`algif_hash` 与 `fajita_panel_state` 相互独立，因此不假定两者之间的先后顺序。两者都必须没有外部依赖。`uinput` 在硬件组之后的界面阶段加载。`fajita_vibra` 在 `uinput` 之后加载。可选电源模块在硬件组之前加载。7.3.9 中禁用的 IPA、MSS 与蓝牙节点仍会核对 compatible 与禁用状态，包含祖先。它们的 `firmware-name` 属性可省略；存在时必须是合法的 FDT 字符串列表，路径变化由 `fdt.py diff` 展示，不作为板级失败条件。原包与 DTB 摘要锁仍独立校验。CDSP 固件文件不要求存在。外部 `fajita_trial` 槽位仅限根层的 `trial-1.ko` 与 `trial-2.ko`，根层其他额外模块仅允许 `fajita_amp.ko`。

设备树格式参考 [Devicetree Specification](https://devicetree-specification.readthedocs.io/en/stable/flattened-format.html)。`.modinfo` 由 Linux [modpost](https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/scripts/mod/modpost.c) 生成。结构化 DTB 比较与 `.ko` 依赖核验思路借鉴 [PaeoniaOS/gki-sdk](https://github.com/PaeoniaOS/gki-sdk)，本仓库仅用标准库自主实现，未复制外部源码或引入依赖。

## 不含 Wi-Fi 的基带诊断

**仅历史记录。** 下文基带及主机授权流程已退役，现行 7.3.9 构建会拒绝这些模式。无线限制、CrashDump 风险和一次性回执规则继续生效。请保留历史报告和回执。以下编号步骤仅记录历史流程，不是现行操作指引。

各项诊断曾分别使用配对的 RAM 镜像，均不含 Linux WLAN 驱动、认证程序、联网客户端或网页阅读器，也不能与其他硬件实验、ROM 模式或 Wi-Fi 混用。每轮使用新的输出目录，仍有再次出现 CrashDump 的风险。

1. 预检版在上述离线构建参数中加入 `--modem-check preflight --session-seconds 120`。私有配对文件保存在该构建目录下的 `profile.json`，其中 `modem_check` 设为 `preflight`、`wifi_calibration_readonly` 设为 `false`，新的 `status/` 子目录传给 `--panel-status`。[预检](modem_preflight.h)加载复位、基带和 IPA 驱动并检查本机服务。镜像不含基带固件、校准读取代码、RMTFS 进程或基带状态写入代码。验收用 `--require-hardware` 核对了原始文件系统、着色器、完整回传和配对返回，离线状态需连续采样至少 60 秒。
2. 预检通过后，构建改用 `--modem-check power --session-seconds 300`，并独立固定新镜像和载荷。配对文件将 `modem_check` 设为 `power`、`wifi_calibration_readonly` 设为 `true`、`preflight_sha256` 设为已核验的预检基础镜像摘要，并省略 `manual_wifi` 和 `usb_network`。配对启动器获得 `--preflight` 和上一轮构建目录，核对预检报告、手机、双槽、面板、内核与设备树，在传输前于预检目录创建 `status/power-requested`。即使后续失败也不删除该记录。
3. 手机端「6T 设置 → 基带测试 → 确认上电」仅在剩余至少一分钟时可用。未确认时基带保持关闭。USB 在自动返回前保持连接，随后按上文用 `--require-hardware` 核对。验证要求仅有一次启动、远端 IPA 服务已注册、`rmnet_ipa0` 已注册且未启用，并连续监测至少 30 秒。结果只反映短时运行状态，不能证明长期稳定性、蜂窝注册、Wi-Fi 功能或人眼实际所见。

### 主机授权的诊断

**仅历史记录。** 这些主机授权模式已退役，现行构建会拒绝这些模式。历史记录仍适用无线限制、一次性回执和证据规则。下表及说明仅记录历史流程，不是现行操作指引。

无人值守的基带测试曾使用下列模式。每次按第 1 步重新预检并核验，证据只能用一次。按第 2 步设置配对参数，将 `--modem-check` 和配对文件中的模式同时改为下表对应值。普通 `power` 版仍需手机端确认，主机授权版的设置页没有上电按钮。对应的单次授权参数仅随 `--boot` 提供，配对启动器和载荷发送器各自核对授权。

| 模式 | 秒数 | 单次授权参数 | 观察范围 |
| --- | --- | --- | --- |
| `host-power` | 300 | `--host-power-once` | 载荷与 `power` 相同，不含 WLAN 固件 |
| `host-wlfw` | 300 或 1800 | `--host-wlfw-once` | 载荷仅增加 `wlanmdsp.mbn`，当时要求 WLFW 与 IPA 服务同时持续存在 |

[主机授权测试](host_power.h)仅接收已核验的载荷。PID 1 先检查 USB、电量、内核监测、图形、音频和应用启动状态，再在内存中授予短时有效的单次上电许可。基带仍可能自行注册蜂窝网络，但测试期间蜂窝数据接口保持关闭，也未扫描 Wi-Fi。USB 断开、监测失效或发现致命事件时，只要 Linux 仍可响应就提前结束观察。发生整机 CrashDump 时可能需要按实体键返回。

[控制程序](modem.h)在复制校准数据到内存前和写入启动命令前，分别复查 USB 连接及由 root 持有的许可文件。许可从请求 PID 1 起只有 5 秒有效期，PID 1 进入退出流程时撤销。任一检查失败即停止本次尝试，已执行中的写入无法撤回。未实现这项复查的旧主机授权镜像仅限离线分析。

[接收器](receiver.py)只保留与运行编号和时钟采样匹配的完整累积报告，并将新增内容和私有的 `timeline.jsonl` 条目同步写入磁盘。条目含长度、摘要和主机单调时钟记录的相对接收时间。[核验工具](verify.py)逐段检查报告，并比对主机接收间隔与手机采样时间。主机授权测试需持续监测至会话末尾，短测和长测分别至少覆盖 240 秒和 1740 秒。中断记录保留供分析，不得用于放行下一轮。

[离线取证工具](radio_review.py)用于复核基带、驱动、被动扫描或热点连接测试（包括中断会话）的原始私有文件。它核对固定镜像、载荷、运行编号、启动时间、初始手机状态和已有返回记录，只输出已知事件、计数及时间。`received_ms` 表示自日志开始记录起主机首次收到包含该事件的完整 USB 报告所经过的毫秒数。旧记录没有该时间，缺少返回记录时返回状态为未知。离线分析无法单独确认 CrashDump，也不能替代完整验收。

```sh
python3.12 -B "$P/radio_review.py" "$BUILD" --profile "$BUILD/profile.json" --capture "$BUILD/status"
```

### 一加 6T 实测结果

**首次基带验收未通过。** 预检通过，11 次离线采样覆盖 100.231 秒。随后 300 秒的会话中，手动启动一次后记录了 `MODEM failed=4 services=31`。四项本机服务和远端 IPA 均已注册。这版镜像未包含 WLAN 固件，检测却仍在等待 WLAN 固件服务（WLFW），且没有独立记录 IPA 接口状态。显示会话正常结束，上电后四次驱动报告的崩溃计数均为零，返回时配对的 A/B 状态未变。

**2026 年 12 月 13 日，修订后的基带专项复测通过。** 此版将 IPA 接口检查与 WLFW 分开，失败时另报了接口状态。新一轮预检的 11 次离线采样覆盖 100.300 秒。随后 300 秒的 RAM 会话中，手动上电一次，收到 `MODEM ready=1 ipa=1 link_down=1`。就绪后 271.098 秒内的 28 次采样均显示基带运行、RMTFS 可用、IPA 接口已注册且未启用。上电后四次驱动报告的崩溃计数均为零。手机自动返回 fastboot，A/B 状态未变。本次短时复测未复现 CrashDump，仍无法确定此前崩溃的根因。Wi-Fi 路径仍要求 WLFW，常规 Wi-Fi 版的真机限制继续生效。

**扫描事故后的配对实测，2026 年 12 月 13 日。** 下表每轮上电前均完成一次独立的 120 秒预检。预检不启动基带，11 次离线采样覆盖 100 秒以上。随后每轮仅上电一次，基带、RMTFS 和 IPA 检查持续通过，数据接口保持关闭。仅携带 WLAN 固件的测试要求 WLFW 持续可用。这些会话均自动回到 fastboot，双槽状态未变。

| 构建 | 会话时限 | 就绪后连续监测 | 采样次数 | 上电后驱动报告数 |
| --- | ---: | ---: | ---: | ---: |
| 仅基带 | 300 秒 | 271.304 秒 | 28 | 5 |
| 增加 WLAN 固件 | 300 秒 | 271.352 秒 | 28 | 5 |
| WLAN 固件及握手后连续检查 | 1800 秒 | 1765.878 秒 | 177 | 30 |
| WLAN 固件、握手后连续检查及启动前 USB 复查 | 300 秒 | 270.996 秒 | 28 | 5 |

长测在完整握手后连续观察 4.054 秒，取得 41 次就绪采样，最长间隔为 103 毫秒。主机收到 307 份有新增内容的报告。各轮驱动报告均未记录崩溃、致命错误或超时。测试镜像均省去七个 Linux WLAN 模块，未覆盖接口创建、扫描、关联或联网，也未人工验收画面与触控。Wi-Fi 真机启动限制继续生效。

只有最后一轮使用新版 USB 和许可复查。真机验证了正常启动流程。在写入启动命令前断开 USB、撤销许可或许可过期的情况均由主机模拟，未在真机运行时人为断开连接。

## 手动加载 WLAN 驱动

**仅历史记录。** 此流程已退役，现行 7.3.9 构建会拒绝该模式。无线限制、预检和一次性回执规则继续生效。请保留历史记录。以下编号步骤仅记录历史流程，不是现行操作指引。

此版使用 `--wlan-driver-check --session-seconds 300` 构建，当时只允许在配对的 RAM 会话中加载一次 Linux 驱动，`wlan0` 保持关闭。服务不含扫描程序、热点认证程序、DHCP 客户端或网页阅读器。常规 Wi-Fi 和旧扫描版继续禁用。基带可能自行注册蜂窝网络。**仍可能出现需要手动返回 fastboot 的整机 CrashDump。** 当时测试需要有人在设备旁。

1. 镜像及载荷按原版文件系统和锁定输入核验，使用新一轮带实时记录的不上电预检，以及独立通过且含 USB 复查的 `host-wlfw` 会话。两者的配对手机、A/B 状态、内核及设备树都必须匹配。
2. 私有配对文件照常固定镜像和载荷摘要，将 `manual_wifi`、`wifi_calibration_readonly`、`wifi_driver_only` 设为 true。`preflight_sha256` 和 `wlfw_sha256` 固定两份证据的镜像摘要，`--preflight` 和 `--wlfw-evidence` 指定对应构建目录。先执行 `--check-phone`，再执行 `--boot --wlan-driver-once`。传输前即消耗两份凭据，失败也不能复用。
3. 启动检查通过后，在剩余至少两分钟时点击了「6T 设置 → WLAN 驱动测试 → 确认加载」。PID 1 要求有触摸输入，并复查供电、USB 及启动状态。服务在每个模块加载前复查许可与无线服务。主机逐项保存开始、完成标记和固定类别的内核事件。
4. USB 保持连接至手机自动返回，随后用 `--require-hardware` 验收并核对配对返回状态。验收要求驱动已绑定、物理无线设备存在、接口已注册且未启用，实时采样至少覆盖最后 60 秒。报告中断、扫描、连接、内核故障或图形回退均视为未通过，也未重试。

**2026 年 12 月 13 日，一次真机驱动专项测试通过。** 独立预检的 11 次离线采样覆盖 100.348 秒。用户在手机端确认加载。控制程序在 4.099 秒内采集了 42 次 IPA 和 WLFW 就绪状态，最长间隔为 102 毫秒。七个模块均分别收到了开始和完成回报。主机收到驱动组加载完成回报后，过了 4.583 秒收到接口就绪回报。该间隔包含程序预设的等待和 USB 传输时间。

本次 300 秒会话中，27 次采样覆盖 260.898 秒，基带和 RMTFS 持续运行，`wlan0` 已注册且保持关闭。用户确认屏幕显示「驱动就绪，WLAN 接口关闭」。主机核验了 94 份累积 USB 报告。上电后四次驱动状态报告均未记录崩溃、加载失败、超时或致命错误，图形也未回退。两次启动均自动返回 fastboot，A/B 状态未变。未尝试扫描、关联或联网。

硬件载荷与[上次中断的测试](#被动扫描测试失败)逐字节一致。本轮同时调整了启动流程和监测方式，一次通过仍无法确定此前的崩溃根因或证明长期稳定性。

## 单次被动扫描

**仅历史记录。** 此流程已退役，现行 7.3.9 构建会拒绝该模式。无线限制、预检和一次性回执规则继续生效。请保留历史记录。以下编号步骤仅记录历史流程，不是现行操作指引。

配对 RAM 测试版使用 `--wifi-scan-check --session-seconds 300` 构建，测试时需有人在设备旁。镜像不含热点认证程序、DHCP 客户端或网页阅读器。基带可能自行注册蜂窝网络，整机 CrashDump 仍可能需要手动返回 fastboot。

1. 新镜像与载荷按原始文件系统和锁定输入验证，验证要求构建带有 `scan_recheck` 及相应的启动标记。`--preflight` 指定了新的不上电预检，`--driver-evidence` 指定了已通过的[驱动测试](#手动加载-wlan-驱动)。两者均需核验 USB 记录和配对返回，手机、槽位、内核和设备树须一致，驱动测试的硬件载荷还需逐字节相同。
2. 私有配对文件锁定新镜像与载荷，`manual_wifi`、`wifi_calibration_readonly`、`wifi_scan_only`、`scan_recheck` 设为 true。`preflight_sha256` 和 `driver_sha256` 锁定两份证据的镜像。先执行 `--check-phone`，再执行 `--boot --passive-scan-once`，两次都指定两份证据的路径。传输前即消耗两份凭据，启动失败也不可复用。
3. 启动检查完成后，在剩余至少 150 秒时打开「6T 设置 → Wi-Fi 扫描测试」并点了一次「确认扫描」。USB 保持连接直到返回。沿用驱动测试的检查，先用四次采样确认 `wlan0` 保持关闭至少 30 秒。[扫描程序](wifi_scan.h)随后启用接口，仅带接口索引发出一次 nl80211 扫描请求。收到请求应答和扫描完成通知后才统计 BSS 条数，不回传热点名称或地址。同一网络名称可能对应多条记录。
4. 核对配对返回并用 `--require-hardware` 验收。验收要求结果非空，扫描后继续实时观察至少 60 秒直到结束均未检测到载波。遇到故障或中断时停止，保留证据，未重试。

手机单独显示确认倒计时，超时后基带保持关闭。桌面正常退出但未收到确认时，扫描验收仍不通过。首次触摸已错过时限时，原流程允许使用原驱动证据再进行一次手动测试。该流程要求另行核验新镜像，并在上一次返回后重新预检。`expired_scan_sha256` 锁定超时镜像，两次配对命令均增加 `--expired-scan` 指定该镜像的构建目录。

该流程要求核验上轮全部 USB 记录，且主机在显示初始化至少 160 秒后才收到第一次触摸。更早触摸、请求上电或发生无线活动、中断、错误或异常返回均不可使用。配对工具保留原来的 `scan-requested`，在传输前消耗 `scan-after-expiry-requested`，此后不可再次延用。

**2026 年 12 月 13 日，确认超时。** 首轮受控扫描版中，主机在显示初始化 216.452 秒后收到第一次触摸，共记录七次。47 份报告校验通过。手机在 325 秒后回到 fastboot，双槽状态不变。未请求上电，未复制校准数据，未加载 WLAN 驱动，未发起扫描。这一轮没有 BSS 计数，无法据此评估基带稳定性。

**2026 年 12 月 13 日，真机单次被动扫描通过。** 新预检的 11 次离线采样覆盖 100.263 秒。用户在新增的确认倒计时内点了「确认扫描」。基带、IPA 和 WLFW 连续 4 秒的 41 次就绪采样均通过。七个驱动模块加载成功，四次采样确认接口保持关闭 30.102 秒。主机在收到扫描请求标记 4.514 秒后收到内核完成通知。内核返回 **20 条 BSS 记录**，用户确认手机显示「扫描完成，20 条结果」。

扫描后 19 次采样覆盖 180.506 秒，均未检测到载波。主机核验了全部 93 份累积 USB 报告。上电后 4 次驱动报告均未记录崩溃、加载失败、超时或致命错误，图形没有回退。手机在 325 秒后自动返回 fastboot。两次启动均未改变双槽状态。未尝试关联热点或发起 DHCP 请求。本轮结果无法证明长期稳定性，也无法确定前三次崩溃的根因，常规 Wi-Fi 版仍禁用。

## 手动连接热点

**仅历史记录。** 此流程已退役，现行 7.3.9 构建会拒绝该模式。无线限制、预检和一次性回执规则继续生效。请保留历史记录。以下编号步骤仅记录历史流程，不是现行操作指引。

独立 RAM 测试版使用 `--wifi-connection-check --session-seconds 600` 构建。测试需有人在设备旁，仍有 CrashDump 风险，基带可能自行注册蜂窝网络。测试要求连接有权使用的可信 WPA2 个人版（CCMP）热点，并全程保持 USB 连接。

1. 镜像、载荷与原始文件系统按此核验。首次使用已通过的[单次被动扫描](#单次被动扫描)以及在该轮核验返回**之后**完成的新不上电预检。手机、双槽、内核和设备树均须匹配。新镜像和载荷单独锁定，连接版只增加认证程序、DHCP 客户端及所需库，不含网页阅读器。
2. 私有配对文件将 `manual_wifi`、`wifi_calibration_readonly` 和 `wifi_connection_only` 设为 true，用 `scan_sha256` 和 `preflight_sha256` 锁定上述两份证据的镜像。配对工具先执行 `--check-phone`，再执行 `--boot --wifi-connection-once`。两次都用 `--scan-evidence` 和 `--preflight` 指定对应构建目录。传输前即消耗两份凭据。
3. 启动检查通过且剩余至少 240 秒时，在「6T 设置 → Wi-Fi 连接测试」点了「确认开启」。沿用驱动检查，先确认接口保持关闭至少 30 秒。[单次连接程序](station_trial.h)随后请求一次热点列表。选择可信 WPA2 热点，仅在手机上输入密码，在剩余至少 135 秒时点「连接」。不自动加入热点、不保存密码、不周期刷新列表、不发起网页请求。USB 报告不含网络名称、地址或密码。
4. 连接保持不动直到手机自动返回，随后用 `--require-hardware --require-connection` 验收并核验配对返回。主机需确认只选择了一次热点、WPA2/CCMP 关联成功、获得 DHCP 租约，并持续核对载波及接口实际配置的 IPv4 地址至少 60 秒直到结束。这项测试不能证明能访问互联网。断开连接、出现异常或中断均结束本轮，保留私有证据，未重试。

**同版复测（历史）。** 同版复测曾可复用上一次通过验收的连接记录一次：用 `connection_sha256` 和 `--connection-evidence` 替换 `scan_sha256` 和 `--scan-evidence`，不再传入旧版提前停止的凭据。上次须保持租约到结束，且返回后双槽状态符合预期。返回之后重新预检，另用新运行编号、单独核验的新镜像和新配对文件。手机、构建选项、内核、设备树、原始文件系统、载荷与连接程序均须匹配，只有随运行编号变化的 `init` 和 D-Bus 机器标识允许文件摘要不同。传输前即消耗 `next-connection-requested` 和新预检凭据。手机端手动确认及 600 秒时限不变。

**2026 年 12 月 13 日，首次连接测试在选择热点前停止。** 四次采样确认接口保持关闭 30.101 秒。主机收到搜索标记后 2.680 秒收到了 `WIFI failed=8`。该错误码同时涵盖控制事件和监听异常。没有列出热点、选择网络、请求认证或获取租约的记录。54 份报告均通过前缀核验，手机在 98 秒后返回 fastboot，双槽状态一致。本轮未通过连接验收。

新版监听程序区分扫描完成和没有匹配配置这两个事件，[wpa_supplicant 2.11 的操作示例](https://www.nxp.com/docs/en/reference-manual/RM00297.pdf#page=62)同时展示了两者。旧错误码无法确认具体触发事件。新版要求有 `station_events` 和 `events=2` 启动标记。选择热点后若找不到目标或连接断开，测试仍会停止。

当时仅上述特定保护退出符合复测条件。复测须使用新镜像，并在本轮返回后重新预检。`station_stop_sha256` 锁定旧连接镜像，两次配对命令都用 `--station-stop-evidence` 指定其构建目录。工具核对原始扫描凭据、相同的硬件载荷、完整记录和配对返回，保留原有凭据，另消耗一次新凭据。崩溃、缺少报告、已请求连接或再次提前结束均不符合条件。

**2026 年 12 月 13 日，修订版手动连接通过真机验收。** 新预检的 11 次离线采样覆盖 100.313 秒，手机在 145 秒后返回 fastboot。随后连接测试中，基带运行且 IPA 和 WLFW 服务就绪的连续 41 次采样覆盖 4.002 秒。七个 WLAN 模块均加载成功，四次采样确认接口保持关闭 30.102 秒。选择热点前，监听程序收到了没有匹配配置的通知，也收到了实际扫描结果。用户手动选择一个热点。主机收到连接请求回报后 3.184 秒收到 WPA2 个人版与 CCMP 关联成功回报，又过 3.084 秒收到 DHCP 租约回报。用户确认手机显示已连接并获取了 IPv4 地址。

主机核验了 151 份累积 USB 报告。49 次连接采样覆盖 493.998 秒，均有载波且接口地址与租约一致。未观察到驱动错误、图形回退或 CrashDump。手机在 626 秒后自动返回 fastboot。两轮的双槽状态均未改变。本次没有验证外网访问，也无法据此确定长期稳定性。上述同版复测入口只用独立复建的镜像和模拟授权用例做了离线验证，未再次启动手机。

## 被动扫描测试失败

**历史记录。** 第三次 CrashDump 及其安全结论继续有效。不得重跑已退役的被动扫描流程。

**2026 年 12 月 13 日。** 用户确认第三次出现 CrashDump，屏幕仅显示标题。这次一次性 RAM 测试未包含热点认证程序、DHCP 客户端、网页阅读器或自动重扫功能。配对记录显示手动请求一次，校准数据复制到 RAM，基带运行，IPA 和 WLFW 就绪，七个 WLAN 模块均加载成功。最后一条无线事件为 `MODEM failed=5 services=63 ipa_link=1`。第 5 阶段正在等待 WLAN 接口，服务位掩码只反映最后已知的 QRTR 状态，无法据此判断哪项条件失效。未收到接口就绪或[被动扫描请求](wifi_scan.h)记录。

USB 最后一行是 `GPU fallback step=185`，表示[等待 Vulkan 栅栏](adreno.h)未成功。没有记录具体返回码，无法确定 GPU 是否引发崩溃，也不能认定 WLAN 初始化成功。原定 300 秒的会话在 217 秒后回到 fastboot，双槽状态未变，报告不完整。配对启动器和发送器仍禁止启动这份镜像和常规 `--wifi` 版。

**第三次崩溃后的改动。** [控制程序](radio.h)在启动基带前重新检查各项条件。从首次完整握手起连续观察 4 秒，需要 WLFW 的模式也要确认该服务就绪。若就绪条件丢失、时钟倒退或采样间隔超过 1 秒，立即停止，原有 20 秒期限不延长。`RADIO_WINDOW` 记录观察时长、采样次数和最长间隔。

控制程序在[逐个加载七个 WLAN 模块](module_loader.h)前复查条件，失败即取消后续加载，已在内核中执行的加载操作无法取消。[模拟故障测试](tests/modem.c)证明等待超时和基带状态异常都能产生上次相同的阶段号、服务位掩码及 IPA 状态。新报告会标明失败的检查项，并在 Vulkan 调用失败且有返回码时记录该数值。旧记录中缺失的细节仍无法补回。

## 不启动无线的崩溃取证

**仅历史记录。** 崩溃取证模式已退役，现行 7.3.9 构建会拒绝该模式。无线限制和证据规则继续生效。请保留历史记录。

历史上曾在配对手机上运行一次 120 秒的基础面板版，用于复核上一轮的私有 `status/request.json`。该版使用 AMS641RW 面板和系统界面，省略 `--hardware`。新镜像经过独立核对，私有配对文件中的 `crash_review_utc` 与上一轮请求的 `host_utc` 一致，并省略增强载荷和无线字段。单次使用记录 `review-requested` 当时予以保留。按常规流程检查手机、配对启动并用原始文件系统核对完整回传。基础版不含着色器和增强载荷。

[取证程序](crash_review.h)在桌面启动前以只读方式挂载 pstore，仅检查 ramoops 的控制台和内核转储记录，只回传固定分类及计数。程序跳过应用日志，不删除记录，但启动本身仍可能覆盖 RAM。记录缺失或没有时间标记时，不能据此确定崩溃原因。只有上一轮时间标记匹配才能将记录归到目标会话。

**2026 年 12 月 13 日。** 本次授权的取证会话成功挂载、打开并卸载 pstore，可读的控制台和内核转储记录为 0，读取错误为 0。手机在 144 秒后自动返回 fastboot，双槽状态未变。没有读到记录，仍不能排除内核崩溃。

## USB 网络实验

**仅历史记录。** USB 网络模式已退役，现行 7.3.9 构建会拒绝该模式。该模式只做过主机验证。请保留历史记录。

该模式**只做过主机验证**，设计目标是通过 USB 以太网向共享网络的可信电脑申请 IPv4 地址。除配对串口 ACM 外，曾启用 [Linux CDC ECM](https://docs.kernel.org/usb/gadget-testing.html#ecm-function)。不包含蜂窝基带、校准数据、Wi-Fi 驱动或热点连接程序，也不能与分区检查、声学检测、ROM 模式混用。

USB 枚举时电脑可能看到一块新网卡。构建和配对工具不会更改电脑的路由、共享或防火墙。macOS 的[互联网共享](https://support.apple.com/zh-sg/guide/mac-help/mchlp1540/27/mac/27)能否选到这块网卡仍未验证，不能据此认定可以上网。历史真机试验使用匹配的私有配对文件，其中 `usb_network` 设为 `true`、`wifi_calibration_readonly` 设为 `false`。

手机端网卡初始关闭。打开「6T 设置 → USB 网络」不会发出 DHCP 请求。只有点「连接」才会在 `usb0` 上申请地址。「断开连接」、超时、掉线或租约失效会清除地址、路由和 DNS 配置，不自动重连。有租约后可以进入 HTTPS 阅读器。共享网络的电脑能观察到网络流量。网络状态报告只传固定事件，不含 MAC、IP、网址或正文。当时该构建的 `--require-hardware` 检查手机端网卡和阅读器启动，另加 `--require-connection` 要求先有手动请求，再有 DHCP 租约。两者都无法证明网页已加载。[主机测试](tests/usb_network.c)在临时目录中模拟状态变化。

## 可选的主机 GPU 测试

[主机像素检查](tests/run_gpu.py)需要 C 编译器、Python 3.12+、glslangValidator、Vulkan 头文件和导出 vkGetInstanceProcAddr 的本地库。无需手机即可检查最近邻和双线性缩放、三种行跨度、常规上传与直接写入输入缓冲区。它比对所有实际调度的行，包括行尾填充和局部更新对齐后的边界，同时检查原版任务预览布局。

```sh
python3.12 -B ports/fajita/tests/run_gpu.py --include "$VULKAN_INCLUDE" "$VULKAN_LIBRARY"
```

## 对照面板缩放算法

新构建的一加 6T 镜像在 1× 桌面上默认使用双线性缩放，覆盖 RAM 会话、常驻镜像、性能采样和回放。斜线更平滑，小字边缘可能更柔和，原图细节量保持不变。已有镜像沿用原来的缩放方式。Retina 和 Density 专项保留各自的 2× 采样规则。

对照时用 [build.py](build.py) 按[具名回放流程](gles.zh-CN.md#构建一份-739-ram-镜像)分别执行 `--offline --replay-739 raster` 和 `--offline --replay-739 motion`，每项各构建两份，其中一份加上 `--nearest` 使用最近邻。每轮新建镜像、配对配置和采集目录。也可以用 `--bilinear` 显式选择 1× 默认算法。用 `--compare-with` 复现时保持缩放选项一致。

[着色器](scale.comp)保留 480 × 854 底图、面板显示区和触摸映射。在边缘重复最外侧的像素，每个轴使用 8 位小数权重，对四个相邻像素加权后，各通道只舍入一次。[Rust CPU 缩放器](scanout/bilinear.rs)用于核对活动页。局部刷新覆盖上下相邻行。Motion 继续跟踪原始 X 画面的网格，并对照活动页上对应的滤波结果。

双线性专项的 PNG 仍显示 KMS 回读画面，另在私有 `faXt` 数据块内保存压缩后的原始 RGB。请完整保留 PNG。[主机核验](bilinear.py)先逐像素核对输出和上下黑边，再执行已有的底图检查。对比[逐帧计时](scanout.zh-CN.md#逐帧计时)时，单独区分截图编码、USB 传输和离线核验耗时。实际可读性仍需在手机面板上确认。

## 验证边界

[显示桥](bridge.c)收到 XDamage 变化通知后唤醒，优先读取私有 MIT-SHM 画面。Mesa Turnip 在 Adreno 630 上执行[缩放](scale.comp)，把 480 × 854 放大到居中的 1080 × 1922。显示桥只写入[发生变化的行](presentation.h)。支持 Vulkan 1.1 调度偏移时，GPU 也只处理相应的工作组，其他 Vulkan 路径仍做整帧调度。

[双槽队列](scanout.h)把 X11 读图和提交交给主线程，把栅栏等待与顺序翻页交给工作线程。7.3.9 上，主线程会等到有空槽再读取下一帧。转发手势时，每帧开始后的 12 毫秒内可由 XDamage 唤醒，新触摸输入会打断等待。回读、手动重新提交显示、计时区间边界和退出前会先完成在途任务。

[同步翻页](page_flip.h)时，Turnip 通过 DMA-BUF 导出三块线性缓冲区。KMS 只需导入一次，就能沿用当前 DSI 模式直接显示缩放结果。[显示桥](scanout.zh-CN.md)为启动和故障恢复保留独立的 CPU 页面。回读时核对当前 CRTC 使用的帧缓冲，退出前恢复原来的 fb0。GPU 故障会触发 CPU 全帧重画，显示读写错误则终止会话。

[PR1.3 原版合成器](mcompositor.zh-CN.md)用 GLES2 完成所有窗口合成。缩放器只接收最终画面。显示桥不重定向应用窗口，也不混合各窗口的像素图。镜像验证拒绝旧窗口管理器和旧图层合成路径。

显示桥将首次缩放、强制重绘和回读结果与独立 CPU 参考比对。恢复 fb0 后，隔离回放用最后一帧合成画面检查三块缓冲区的屏外缩放结果。屏外检查不计入翻页次数。新桌面必须能为每一帧已完成的 GPU 输出核对直接翻页记录。导入失败或回退到 CPU 均不能通过验收。

首帧、强制重绘、回放截图和最后一次提交均有完整帧缓冲比较。对静止页面截图时，直接把已提交的像素与重新计算的 CPU 结果比较。[回放计时](desktop.zh-CN.md)统计已写完的变化帧。显示控制器中断和这些提交次数均不能证明屏幕实际可见或测出触控延迟。

桌面使用 [PR1.3 PulseAudio 服务](services.zh-CN.md#系统音频与扬声器)混合 ARM32 音频流。输出监听端通过 48 kHz 立体声管道把混音送给[板级进程](sound.h)，经 ADSP、WCD934x 和 TFA9894 播放。独立硬件诊断保留原有 PulseAudio 服务。播放验证检查应用和硬件指针、有效帧及排空。曾经写入成功但硬件指针不动，现场听不到声音。改用直接 PCM 写入并验证进度后，现场已确认铃声可听。另一次经授权的麦克风检查在早期单独构建的无无线测试包上用机内麦克风确认了参考音，并调整了专用设备树的麦克风路由。该模式已退役，常规镜像不执行麦克风采集。上述铃声和麦克风验证均早于切换 PR1.3 服务。

12 月 16 日，现场确认在 PR1.3 服务下，内置扬声器第 1 档可以听到[原版启动旋律](services.zh-CN.md#启动音)。这次没有使用麦克风采集。其他声音和输出路径仍需单独试听。

较早的联网构建曾记录手动连接和租约，使用者确认可输入网址并加载正文。该轮「6T 设置」像素自检失败，未通过整轮验收。租约不证明外网可达。[无线连接测试](tests/station.c)通过本地模拟服务验证手动选择、租约丢失与续租、超时、拒绝过期请求和忘记网络。主机可另跑 `python3.12 -B ports/fajita/tests/run_reader.py --sanitizers --loopback`，用本机临时证书和回环地址测试解析、TLS、体积与超时。X11 主机测试还需 XDamage 开发文件。执行 `python3.12 -B ports/fajita/tests/run_windows.py --sanitizers --keyboard-stress`，可在模拟设置窗口上检查 2,048 轮键盘切换，包括移动候选栏、变更输入区域及核查焦点。支持 MIT-SHM 时会交替测试共享内存和普通读图。以上测试都不替代真人操作。
