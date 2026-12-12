# 一加 6T 增强版

[English](hardware.md) · [基础版与真机注意事项](README.zh-CN.md) · [独立启动候选方案](rom.zh-CN.md)

**真机验证请用纯离线版。** 它包括 Adreno 缩放、内置扬声器和「6T 设置」，不包含蜂窝基带驱动包、校准复制和无线连接功能。独立的 USB 以太网实验版尚未真机验收。会话限 2 至 30 分钟，备忘、日历、音量和时钟调整在重启后丢失。仍缺持久存储、通话、相机、休眠唤醒以及完整的系统音频。不能依赖本项目接打电话、准时唤醒或保存唯一副本。

两次 RAM 演练均在启动基带后、首次扫描前进入 **Qualcomm CrashDump Mode**。第一轮自动开启无线。第二轮先离线运行约 26 分钟，等到手动确认且音频空闲后才启动。最后收到基带启动请求成功的记录，没有收到基带就绪或加载无线驱动的记录。两次回到 fastboot 后双槽复核均显示状态未变，整轮验收均未通过。仅凭中断前的记录无法确定根因。遇到崩溃、报告中断、电量或槽位异常时请停止，保留私有记录，不要重试。

[配对工具](paired_boot.py)、[载荷发送](receiver.py)、独立启动构建和 [ROM 核对工具](check_rom.py)均拒绝当前内核与 Wi-Fi 的组合。改变时限、运行编号或载荷封装都不会解除限制。请勿用旧工具或旧镜像绕过。

## 在手机上使用

- 在原版 Home 打开「6T 设置」。可查看剩余时间、缩放后端、播放状态和亮度。亮度 1 至 5 档。约 60 秒无操作后调暗，触摸恢复。保持显示链路工作，未做真正的息屏待机。
- 「试听」提供 1 个 WAV 提示音和 5 个原机 MP3 铃声。触摸播放或停止，音量 0 为静音，1 至 5 档均有限幅。播放时或在试听页短按并松开音量键可调节，显示短暂浮层。其他时候先按音量减，在 3.2 秒内可用加减键。闲置时单按音量加保留面板刷新功能。短按并松开电源键会请求提前退出到 fastboot。

### 无线功能开发记录

保留的代码仅供离线分析。手动开启版在手机端确认后，仅只读复制本机 `modemst1`、`modemst2`、`fsg`、`fsc` 到手机 RAM，供 `rmtfs` 使用。基带可能自行注册蜂窝网络，并运行到重启。断开热点不能关闭基带。

此前实现过最多 24 项可见热点的手动选择、WPA2 个人版与 CCMP、手机端密码输入和 IPv4 DHCP。「网页阅读」处理 HTTPS 下的 UTF-8 网页或纯文本，正文输入上限 512 KiB，输出文字最多 64 KiB。校验证书和域名，拒绝带账户的地址与跳转，不执行脚本，不加载子资源。网页、网络名、地址和密码不随 USB 状态报告传给主机。目标网站和网络仍能看到相应请求。

## 构建和核对

在仓库根目录按[基础版](README.zh-CN.md)准备 `P`、`D`、`PANEL_USB_ID`、原版 ext4、软件包、当前 `sdk_headers.py` 导出的头文件和面板模块。旧头文件目录可能缺少 Qt 类。另需带 `-V` 和 `--vn` 的 `glslangValidator`，可用 `GLSLANG_VALIDATOR` 指定路径。`HW_SOURCE` 是与 [inputs.json](inputs.json) 中独立的 `hardware.packages` 清单完全一致的本地目录。工具只核对和复制输入，不联网。每次构建使用新目录。

```sh
python3 -B "$P/collect_packages.py" --hardware
python3 -B "$P/collect_packages.py" --hardware --source "$HW_SOURCE" --out "$D/hw-cache"
fajita_hardware_build() {
  python3 -B "$P/build.py" --rootfs "$D/retail/retail-rootfs.ext4" \
    --ams641rw "$D/panel/fajita_ams641rw.ko" --panel-state "$D/panel/fajita_panel_state.ko" \
    --packages "$D/packages" --hardware "$D/hw-cache" --keyboard --system-ui \
    --power-context "$D/headers" --touch-context "$D/headers" --chinese "$@"
}
fajita_hardware_build --organiser --out "$D/offline" --panel-usb "$PANEL_USB_ID" --session-seconds 180
python3 -B "$P/verify.py" "$D/offline" --rootfs "$D/retail/retail-rootfs.ext4"
```

- 构建用编译器可用时，可给 `verify.py` 加 `--check-shader`。它独立编译 [scale.comp](scale.comp)，核对打包后的显示桥中恰好包含一份逐字节相同的 SPIR-V。编译器版本不同可能影响结果。真机 GPU 执行证据另行核对。
- `--organiser` 同时开启时钟和日历。只有[单镜像版](rom.zh-CN.md)单独保留原版时钟。
- `--session-seconds` 默认 120，最长 1800。`--wifi` 只保留用于 USB 构建的离线开发。独立启动和演练另见[方案](rom.zh-CN.md)。
- 基础镜像包含早期 GPU 固件、程序和固定的文件清单。一般增强版把额外资源放在 `hardware.gz`。主机核对镜像、清单和载荷后，待手机的配对 USB 标识、运行编号、时钟和接收请求匹配，再经同一串口发送一次。手机先用内核 AF_ALG 核对 SHA-256，再按内置清单解压到 RAM。只接受指定文件、权限和长度。不得手工拼接或由通用接收器发送。
- 在原有[私有配对文件](README.zh-CN.md)中独立核对 `image_sha256` 和 `panel_usb_id`，另加 `hardware_sha256`（`manifest.json` 的 `hardware.sha256`）和布尔值 `wifi_calibration_readonly`。设为 `false` 并省略 `manual_wifi` 和 `usb_network`。任何配对字段都无法解除无线限制。不要从未检查的清单自动生成可信配对记录。

下面仅做本地核对。`OFFLINE_PROFILE` 指向本机私有文件。

```sh
python3 -B "$P/paired_boot.py" "$D/offline" --profile "$OFFLINE_PROFILE" --panel-status "$D/offline-status"
```

另行获准且满足[真机要求](README.zh-CN.md)后，追加 `--fastboot "$FASTBOOT" --check-phone` 只读核对设备。明确授权本次临时启动时将 `--check-phone` 换成 `--boot`，每次给 `--panel-status` 指定新目录。全程保持连接。配对启动器会再次检查电量、机型、解锁和 A/B 状态，返回后复核。重启、断线或收到启动应答本身均不足以通过整轮验收。

```sh
python3 -B "$P/verify.py" "$D/offline" --rootfs "$D/retail/retail-rootfs.ext4" \
  --capture "$D/offline-status" --require-hardware
```

纯离线版使用 `--require-hardware`。其他无线检查仅用于离线分析已有手动模式记录。检查通过不会解除无线限制。

| 参数 | 除显示、配对返回、Adreno 和扬声器链路外还要求 |
| --- | --- |
| `--require-radio-idle` | 包含 Wi-Fi，但全程未请求开启，未复制校准数据 |
| `--require-hardware` | 纯离线包无需无线证据。联网包须按序手动开启并列出热点 |
| `--require-connection` | 已手动请求连接，完成关联并获得 IPv4 租约 |

## USB 网络实验

此模式**只做过主机验证**。设计目标是通过 USB 以太网向共享网络的可信电脑申请 IPv4 地址。除配对串口 ACM 外，还启用 [Linux CDC ECM](https://docs.kernel.org/usb/gadget-testing.html#ecm-function)。不包含蜂窝基带、校准数据、Wi-Fi 驱动或热点连接程序。不能与分区检查、声学检测、ROM 模式混用。

```sh
fajita_hardware_build --organiser --out "$D/usb-net" --panel-usb "$PANEL_USB_ID" \
    --usb-network --session-seconds 300
python3 -B "$P/verify.py" "$D/usb-net" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

USB 枚举时电脑可能看到一块新网卡。构建和配对工具不会更改电脑的路由、共享或防火墙。macOS 的[互联网共享](https://support.apple.com/zh-sg/guide/mac-help/mchlp1540/27/mac/27)能否选到这块网卡仍未验证，不能据此认定可以上网。后续真机试验需要单独授权，并在匹配的私有配对文件中将 `usb_network` 设为 `true`、`wifi_calibration_readonly` 设为 `false`。

手机端网卡初始关闭。打开「6T 设置 → USB 网络」不会发出 DHCP 请求。只有点「连接」才会在 `usb0` 上申请地址。「断开连接」、超时、掉线或租约失效会清除地址、路由和 DNS 配置，不自动重连。有租约后可以进入 HTTPS 阅读器。共享网络的电脑能观察到网络流量。网络状态报告只传固定事件，不含 MAC、IP、网址或正文。此构建的 `--require-hardware` 检查手机端网卡和阅读器启动，另加 `--require-connection` 要求先有手动请求，再有 DHCP 租约。两者都无法证明网页已加载。[主机测试](tests/usb_network.c)在临时目录中模拟状态变化。

## 验证边界

[显示桥](bridge.c)用 XDamage 跳过未变化区域的读图，优先使用私有 MIT-SHM，失败时回退普通读图。Qt 4 仍用软件光栅化。Mesa Turnip 在 Adreno 630 上执行[最终缩放](scale.comp)，把 480 × 854 放大到居中的 1080 × 1922。首帧与定期抽查均与 CPU 逐像素核对，失败可回退。完成次数、耗时与帧缓冲读回无法说明手感和屏幕是否发光。

[音频服务](sound.h)连接原版 ARM32 客户端、PulseAudio 的本地套接字、48 kHz 管道、ADSP、WCD934x 和 TFA9894。播放验证检查应用和硬件指针、有效帧及排空。曾经写入成功但硬件指针不动，现场听不到声音。改用直接 PCM 写入并验证进度后，现场已确认铃声可听。另一次经授权的 `--acoustic-check` 用机内麦克风确认参考音。此项仅限另建的无无线测试包和配对字段 `acoustic_check` 为 `true` 时使用，专用设备树调整麦克风路由。在 RAM 内比较背景和测试音，采样至多 3 秒，只报告检测和还原结果。日常构建不执行采集。

较早的联网构建曾记录手动连接和租约，使用者确认可输入网址并加载正文。该轮「6T 设置」像素自检失败，未通过整轮验收。租约不证明外网可达。[无线连接测试](tests/station.c)通过本地模拟服务验证手动选择、租约丢失与续租、超时、拒绝过期请求和忘记网络。主机可另跑 `python3 -B ports/fajita/tests/run_reader.py --sanitizers --loopback`，用本机临时证书和回环地址测试解析、TLS、体积与超时。X11 主机测试还需 XDamage 开发文件。执行 `python3 -B ports/fajita/tests/run_windows.py --sanitizers --keyboard-stress`，可在模拟设置窗口上检查 2,048 轮键盘切换，包括移动候选栏、变更输入区域及核查焦点。支持 MIT-SHM 时会交替测试共享内存和普通读图。以上测试都不替代真人操作。
