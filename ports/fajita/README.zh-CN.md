# 一加 6T 上的 Harmattan PR1.3

[English](README.md) · [输入锁](inputs.json) · [原始介质](../../docs/guest-media.json) · [项目声明](../../NOTICE)

**一加 6T（fajita）** 从 RAM 启动 64 位 Linux 内核，在骁龙 845 上直接执行诺基亚 N9 的原版 32 位 ARM 程序。临时启动独立于已安装的系统。构建和验证均无需 QEMU。

## 选择 RAM 会话

- **首次体验或回归测试。** 按[三分钟快速入门](../../docs/start.zh-CN.md)操作，或[构建离线版](#离线构建)。网络服务会启动，基带、WLAN 与蓝牙控制器保持关闭。
- **配对真机的日常测试。** [日常 RAM 桌面](hardware.zh-CN.md#日常-ram-联网)在同一镜像中提供蓝牙、[Wi-Fi](services.zh-CN.md#原版-wlan-连接路径)和蜂窝网络，默认运行 600 秒。ICD2 启动无需等待蜂窝账户。配对后的日常版使用 `--boot` 启动，网络选择交给原版连接设置。使用蜂窝数据可能产生费用。详见[已验证的配置](../../STATUS.zh-CN.md)。

两种会话都从 [PR1.3 OverlayFS 根目录](pr13-layer.zh-CN.md)启动，由 [PR1.3 原版 Upstart](upstart.zh-CN.md) 管理两条总线、桌面、设备锁和网络组。Upstart 启动 `bluetoothd` 和 `icd2`，沿已完成首启设置的路径运行到 `INIT_DONE`。日常版向 SSC 和 CSNet 提供真实基带状态。[实体基带诊断](upstart.zh-CN.md#实体基带与原版-sim1-插件)另行验证掉网与重新注册。移植过程见 [PR1.3 差异审计](pr13-audit.zh-CN.md)和[移植方案](../../docs/pr13-port-plan.zh-CN.md)。

[硬件指南](hardware.zh-CN.md)介绍配对、显示、音频和[独立无线诊断](hardware.zh-CN.md#配对的-739-无线诊断)。[Wi-Fi 公网检查](hardware.zh-CN.md#公网检查)需另行启用。USB 网络和麦克风实验仍禁用。包括[被动扫描测试](hardware.zh-CN.md#被动扫描测试失败)在内，曾有三次会话在基带启动后进入 Qualcomm CrashDump Mode。请遵守[真机边界](#真机边界)。RAM 启动不能安装 ROM。新[常驻构建](hardware.zh-CN.md#常驻版联网)开机时 Wi-Fi、蜂窝和蓝牙均关闭，任一设备的 MCE 请求均可触发共用驱动启动。

[常驻桌面](resident.zh-CN.md)使用当前的 A 启动链。电源菜单只能从桌面的「电源管理」图标打开。长按实体键不会调出这个菜单。设备专用安装器和 RAM 启动器分开，临时验证不改变已安装的旧版本。

仅使用 `--companion` 构建的[Mac 助手版](mac/README.zh-CN.md)增加独立的 USB 数据和触控接口。用助手连接已配对的常驻版或启动临时桌面，可管理 MyDocs、导入媒体、投屏和截屏。投屏时可开启鼠标和触控板操控。

## 使用范围

- 在 Home 左右滑动切换应用、任务和事件。点图标启动应用，点任务卡恢复窗口。
- [离线桌面](desktop.zh-CN.md)沿用原版启动器的 5 秒等待时间。通讯录和日历首次打开时显示原版设置向导。
- 在应用左右边缘内滑或从底部上滑可返回桌面。从顶部下滑可请求关闭。诺基亚 Swipe 负责距离、速度和取消判定，应用自行处理未保存的数据。
- 可以在记事本中试用原版键盘。交互版默认启用[触控与通知反馈](services.zh-CN.md#触觉反馈)，无需添加测试参数或使用一次性测试配置。
- RAM 桌面暂时默认静音[开机铃声](services.zh-CN.md#启动音)。如需试听，请在离线构建时加上 `--startup-sound`。这个选项会关闭日常无线配置的自动选择。媒体音量和常驻版保持不变。
- 离线 RAM 会话可设为 120 至 1800 秒，日常 RAM 会话可设为 300 至 1800 秒。设置、备忘、日历和输入历史只在本轮有效。
- 桌面上短按电源键锁定，再按一次唤醒。双击待机时钟也能显示完整[锁屏](retail-ui.zh-CN.md)。从边缘向内滑动解锁，锁屏不提供身份验证。解锁后按住电源键 1.5 秒，原版服务会触发关机流程。临时启动会显示原版画面并返回 fastboot。请保持 USB 连接。
- RAM 临时启动的时间取自发送镜像前的一次主机 UTC 采样，使用上海时区，含传输和启动延迟。内核电量计通过 ContextKit 提供实时读数。状态栏使用原版 sysuid 和 DSME 心跳服务。通话需要蜂窝服务，拍照需使用[独立实验镜像](desktop.zh-CN.md#后置主摄实验)。系统休眠和部分后台服务仍不可用。[同步回放](services.zh-CN.md#同步)仅检查无设备时的界面。数据同步和闹钟唤醒仍未验证。

所有桌面会话都由[原版合成器](mcompositor.zh-CN.md)和诺基亚 Swipe 扩展处理这些交互。

## 工作原理

参考[原版服务与驱动适配](services.zh-CN.md)，按启动依赖检查设备接口、系统总线、会话服务和原版客户端。文中列出仍需补齐的接口和验证方法。

[构建程序](build.py) 核对原始文件摘要，用 debugfs 只读提取程序、动态库、语言包、字体和主题，生成包含新 PID 1 的 initramfs。内核、设备树和驱动来自由锁定源码输入、仓库内板级源码和工具链构建的已核验 7.3.9 内核包。Nokia ARM32 使用原版 glibc 和 Qt 4，AArch64 辅助程序使用 musl。桌面和应用以 UID 1000 运行。根目录和用户主目录在内存中。[配对常驻版](resident.zh-CN.md#mydocs-持久化)可单独挂载 MyDocs。

本机 PR1.3 Xorg 的画布为 854 × 480。XComposite、焦点和层级由原版窗口管理器负责。[显示桥](bridge.c)观察窗口变化、映射触摸坐标，将已合成的画面旋转并缩放至 1080 × 1922，居中显示在 1080 × 2340 面板上。[双槽队列](scanout.zh-CN.md)轮换使用三块 Vulkan 缓冲区，由 KMS 直接送显。核验时将活动显示页像素与独立的 CPU 参考逐一比对。

新构建的 1× 桌面默认使用[双线性缩放](hardware.zh-CN.md#对照面板缩放算法)。在下方桌面构建命令中加上 `--nearest` 可对照像素边缘。

## 实体屏幕

[7.3.9 构建器](build_linux739.py)从打好补丁的内核树中读取三星 AMS641RW 驱动，按 [Linux v6.19 同名源文件](https://github.com/torvalds/linux/blob/v6.19/drivers/gpu/drm/panel/panel-samsung-s6e3fc2x01.c)的锁定摘要校验。[适配脚本](ams641rw.py)保留原驱动的复位、DSI 指令序列、延时、供电和显示时序。它使用独立的驱动名，限制只探测 6T，统计成功初始化和开启的次数，并在亮度传输失败时也恢复链路标志。临时设备树只为内屏指定 `samsung,s6e3fc2x01-ams641rw`。[7.3.9 配置](kernel739/fajita.config)已禁用内核树中的同名面板驱动。验证器还原设备树中的面板绑定，再比对完整原始设备树摘要。内核二进制保持不变。

[启动程序](display.h)检查驱动绑定、初始化和开启各成功一次、显示模式和活动状态。若驱动设置失败，提前结束本轮。新版跳过旧的帧缓冲熄屏再点屏操作。桌面第一帧写入后，[显示桥](recovery.h)在至少 350 毫秒和 1.9 秒时分别请求亮度 480 和 512，每次都重绘。原版桌面将两个音量键都交给 sysuid。在临时桌面解锁后，按住电源键 1.5 秒可启动关机预览，随后返回 fastboot。

[原驱动](https://gitlab.com/sdm845-mainline/linux/-/blob/sdm845-6.16.7-r0/drivers/gpu/drm/panel/panel-samsung-s6e3fc2x01.c#L143-175)在首次准备时可能沿用引导程序的显示状态。实测有一轮熄屏、点屏及两次按键刷新均获成功回执，实体屏幕仍然全黑。[只读 DCS 探针](panel-state/fajita_panel_state.c)显示面板报告已开启，亮度随请求在 480 与 512 之间改变，控制器没有欠载或帧超时。早期图形模式下再次关开还曾使亮着的屏幕变黑。即使这些读数正常、帧缓冲中有非黑像素，也无法证明屏幕在发光。

换用新驱动后，现场从 Finder 双击启动两次，均确认自动亮屏。其中一次在上轮返回 fastboot 三分多钟后启动。另一次打开计算器并短按音量加后，画面一直可见，仍可继续点数字。样本有限，尚不能排除间歇性问题。若限时 RAM 版仍黑屏，请保持连接，等手机自动返回 fastboot，保留本轮记录。[常驻桌面](resident.zh-CN.md)不会定时返回。解锁时长按电源键可能会关机。已经黑屏时能否通过按键恢复，仍待单独验证。

## 离线构建

新驱动在配对 6T 上使用 [Linux 7.3.9 RAM 桌面](linux739.zh-CN.md)。新构建、常规启动和维护只支持 7.3.9，不会回退到其他内核。已核验的离线内核包按 `--linux-739 DIR`、`HARMATTAN_LINUX_739`、`PACKAGES/linux-739` 的顺序选择。清单只记录来源类别，缺失或不完整时会在创建输出目录前尽早报错并给出处理提示。

历史 6.16.7 镜像和无标记或明确标记的清单均保留原身份，仅用于只读核验。原有包锁保持原值。旧内核配对参数以及时钟、热内核、热显示、面板开发、实时会话、驱动、无线和麦克风等旧试验模式已退役，不能用于新构建。

后续 [GLES 开发](gles.zh-CN.md)复用该内核包，使用 `--replay-739 CASE`，也可显式传入 `--linux-739 DIR`。按场景回放仅接受 7.3.9 离线 RAM 镜像。所有显示桥构建都使用 Rust 处理[触摸输入](scanout.zh-CN.md#触摸输入)，需要 `aarch64-unknown-linux-musl` 目标库。硬件构建还使用 [Rust 显示队列](scanout.zh-CN.md)。使用 `--mcompositor` 构建时，两个 EGL/GLES 适配库还需要 `armv7-unknown-linux-gnueabihf` 目标库。

7.3.9 的普通存储勘测使用配对的原版桌面，参数为 `--mcompositor PREFIX --storage-survey --boot-audit`，可选 `--userdata-check`。专用 `--rescue-copy` 构建同样需要 `--storage-survey --boot-audit`，且不带 `--mcompositor`。`--install-plan` 是独立的维护构建。

在仓库根目录操作。准备 Python 3.12 或更高版本、支持 AArch32 和 AArch64 的上游 Clang 和 LLD 22.1.8、llvm-readelf、ARM64 compiler-rt builtins、debugfs、zstd、cpio、支持 7-Zip 的 bsdtar 和可信的 liblzo2。将 `FAJITA_BUILTINS` 指向 [Mesa 构建](mcompositor.zh-CN.md#准备本地驱动)校验过的静态库。可用 `HARMATTAN_ARMEL_CLANG` 和 `HARMATTAN_DEBUGFS` 选择工具。编译器的目标运行库与手机已装系统相互独立。

按[原始介质说明](../../docs/guest-inputs.zh-CN.md)准备固件和 Qt SDK 安装包。这里只将安装包当作压缩文件读取。设置 `LZO_LIBRARY` 和 `APK_SOURCE`，分别指向本机 LZO 动态库和本地软件包目录。`collect_packages.py` 不带参数时列出当前 Alpine 和 postmarketOS 输入的文件名与 SHA-256。该脚本不列取旧内核 APK。它支持按镜像目录结构、原始 APK 文件名或输入锁中的缓存名收集文件。使用锁定的 Alpine 和 postmarketOS 版本，缺少精确输入时停止。所有输出目录都应为新目录。

复现已验证配置时，为这台手机设置固定的私有 `PANEL_USB_ID`，格式为 `HT6` 后接十个大写十六进制字符，与构建编号分开。交互会话的[屏幕状态回传](panel_report.h)通过单向 USB 串口发送启动过程、电量、显示驱动状态、筛选后的内核信息和触摸计数。默认版本接受真人操作，不包含自动点击、截图或备忘数据库提取。

构建 [7.3.9 内核包](linux739.zh-CN.md#离线复现)时，将 `GNUMAKE` 指向 GNU Make 4.4.1，`LLVM_BIN` 指向上游 LLVM 22.1.8 的 `bin` 目录。将 SDM845 源码包和两个补丁放入 `LINUX_INPUTS`。macOS 另需锁定版本的 musl 源码包，仅用于提供 ELF 头文件。内核构建无需原机介质、Alpine 软件包或 Mesa。

构建器按 [inputs.json](inputs.json) 核对源码，按 [llvm739.py](llvm739.py) 核对配置和产物摘要，包括两份设备树、`kernel.tar` 和 54 个模块。构建过程不更新锁。每次构建预留数 GiB 空间。用 `diff -r` 比较两次全新构建的 `bundle` 目录，核对可复现性。

```sh
umask 077
mkdir -p extracted
P=ports/fajita
D="$(mktemp -d "$PWD/extracted/fajita.XXXXXX")"

# 内核构建。使用 LINUX_INPUTS、仓库内源码和工具链。
python3.12 -B "$P/build_linux739.py" --inputs "$LINUX_INPUTS" \
  --make "$GNUMAKE" --llvm "$LLVM_BIN" --bluetooth --overlay --out "$D/k739"
export HARMATTAN_LINUX_739="$D/k739/bundle"

# 后续桌面输入。内核构建不使用这些输入。
python3.12 -B "$P/collect_packages.py"
python3.12 -B "$P/collect_packages.py" --source "$APK_SOURCE" --out "$D/packages"
python3.12 -B "$P/rootfs.py" --lzo-library "$LZO_LIBRARY" --out "$D/retail" \
  --firmware downloads/guest-media/DFL61_HARMATTAN_40.2012.21-3_PR_LEGACY_001-OEM1-958_ARM.bin
python3.12 -B "$P/sdk_headers.py" --out "$D/headers" \
  --sdk-exe downloads/guest-media/Qt_SDK_Win_offline_v1_1_2_en.exe
```

上面的 `export` 只对本次示例的当前 shell 生效并供后续步骤复用。后续未传 `--linux-739` 的 `fajita_hardware_build` 离线示例会使用该环境。已有内核包的用户可直接设置 `HARMATTAN_LINUX_739`，或在命令中传入 `--linux-739 DIR`，或按 `PACKAGES/linux-739` 约定放置。离线桌面和核心回放均需在 `bundle/` 旁放置匹配的 `bluetooth/` 和 `overlay.ko`。单独存放时可分别设置 `HARMATTAN_BT_739` 和 `HARMATTAN_OVERLAY_739`。未指定[零售下层](pr13-layer.zh-CN.md)时，首次构建会从锁定的 ext4 生成私有副本。

先准备[硬件缓存](hardware.zh-CN.md#构建和核对)、[Mesa 和显示驱动的锁定输入](mcompositor.zh-CN.md)。将 `DUMMY_INPUTS` 指向显示驱动源码和头文件目录。所有桌面构建共用这些输入。

```sh
fajita_hardware_build --offline --linux-739 "$D/k739/bundle" \
    --mcompositor "$D/mesa/install/usr" --out "$D/interactive" \
    --panel-usb "$PANEL_USB_ID" --session-seconds 1800
python3.12 -B "$P/verify.py" "$D/interactive" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

常驻版和终端专项包含 [Nokia Terminal](services.zh-CN.md#nokia-terminal)。将应用列表滑到底，点第六行第三格的 Terminal。单独验收时使用新的输出目录，将上面的 `--session-seconds 1800` 换为 `--replay-739 terminal`。

常驻版和游戏专项包含来自锁定版 PR1.3 文件系统的 [Angry Birds Free with Magic](services.zh-CN.md#angry-birds-free-with-magic)。单独验收游戏时，使用新输出目录，把上面的 `--session-seconds 1800` 换成 `--replay-739 angrybirds`，配合该镜像的私有配对文件回放。

构建过程会对 ELF 依赖、内核模块、设备树、启动头、解压后的归档、原版文件和模式隔离进行检查。构建器通过 inode 提取文件，验证器的 `--rootfs` 选项会按原始路径再次提取并比对每个已选文件。用同一工具链和 `--run-id` 在新目录重建可比较原始镜像与清单。实际传输时只在一次性副本中写入 UTC。主机优先使用独立的写时复制文件（APFS 或 Linux FICLONE），只改写 512 字节的命令行区域。文件系统不支持时分块复制。写入 USB 请求记录前核对完整基础镜像摘要，并逐字节检查传输副本。常驻候选的 RAM 试启动使用未经修改的独立副本。两条路径均不通过硬链接写入。请勿公开固件、SDK、字体、构建物、序列号、个人数据或设备记录。

日常 RAM 桌面请使用[专用内核包、配对文件和启动命令](hardware.zh-CN.md#日常-ram-联网)。下方示例使用上面生成的离线镜像。

## 真机边界

真机崩溃后若 USB 显示 900E，请先保存现场，再按[高通 900E 远程恢复](hardware.zh-CN.md#从高通-900e-恢复配对的-6t)操作。

从[常驻桌面](resident.zh-CN.md#安装后的开发调试)准备命令行 RAM 测试时，先退出 Mac 助手，在手机上选择「电源管理 → 进入 fastboot」并确认。保持 USB 连接。自动回放时将手机在有光处正面朝上静置，保持传感器无遮挡。私有配对配置须匹配已验收的 A/B 状态，旧配置随原始采集保留。

仅在已经解锁、已确认型号、电量充足且有恢复手段的测试机上使用。产品字段 `sdm845` 无法单独识别 6T。临时启动仍可能挂起或影响引导元数据。曾有较大的试验镜像未返回报告，后续启动失败，重进引导程序后观察到当前槽被标为不可启动。根因未确定。现版本限制镜像大小，中文构建使用带 ARM 过滤器和 CRC32 校验的 XZ，启动前后核对两槽状态。如果状态变化，应停止并检查，不应循环重试。

[配对启动器](paired_boot.py) 默认只检查本地文件。使用者需在可信环境独立核对设备和镜像，提供私有 JSON 配置。字段为 `model`（`oneplus,fajita`）、`serial_sha256`（无换行的 fastboot 序列号摘要）、`image_sha256`（未写时间的镜像摘要）与 `ab`。`ab` 保存 `current-slot` 及两个槽各自的 `slot-unbootable`、`slot-successful`、`slot-retry-count`，键名含槽后缀，值均为字符串。请参照 [A/B 状态定义](https://source.android.com/docs/core/architecture/bootloader/updating)。

离线和日常 OverlayFS 镜像均指定 `upstart="networks"`，并将 `pr13_sha256` 设为独立核验的 `retail.z` 摘要。每次启动消耗一次请求，采集目录固定为 `BUILD/status`。在私有配置中加入构建时的 `panel_usb_id` 和[硬件配对字段](hardware.zh-CN.md)。接收器使用 macOS IOKit，每轮使用新目录。下列命令只检查设备。

```sh
python3.12 -B "$P/paired_boot.py" "$D/interactive" --profile "$PRIVATE_PROFILE" \
  --fastboot "$FASTBOOT" --panel-status "$D/interactive/status" --check-phone
```

临时启动时将 `--check-phone` 换成 `--boot`。离线交互版可直接用 `--boot`，传输前会执行相同的设备检查。启动器检查电量标志和 3750 至 4500 mV 的实验范围，观察 USB 断开、同一设备返回和槽位标志。电压不能代替电量百分比。启动器不提供刷写、抹除、切槽或自动修复。macOS 仍可能为状态串口或 fastboot 询问配件授权，见 [Apple 说明](https://support.apple.com/zh-cn/102282)。

[命名回放](gles.zh-CN.md#配对真机单次回放与验收)使用 `--replay-739`，启动器在消耗一次性许可前检查手机，传输前再次核对。[Power 演练](gles.zh-CN.md#单独演练-power)和[救援读回](resident.zh-CN.md#安装前的证据)等其他一次性操作先单独运行 `--check-phone`。一次性请求一经记录，即使传输或返回核验失败也不得复用。

配对接收器校验镜像编号和本轮 UTC。私有的 `request.json` 在 USB 传输前记录待发送镜像信息。交互会话返回后，完整核验采集记录，检查报告中的内核错误，并单独确认实体屏幕是否可见。

```sh
python3.12 -B "$P/verify.py" "$D/interactive" --rootfs "$D/retail/retail-rootfs.ext4" \
  --check-shader --capture "$D/interactive/status" --require-hardware
```

## 验证

修改[触摸输入](scanout.zh-CN.md#触摸输入)时可用 `python3.12 -B ports/fajita/check_gles.py --touch`。修改[显示队列](scanout.zh-CN.md)时可用 `python3.12 -B ports/fajita/check_gles.py --scanout`。修改 ARM32 [EGL](gles.zh-CN.md#arm32-egl-资源归属) 和 [GLES](gles.zh-CN.md#arm32-gles-缓冲区和绘制) 适配库时可用 `python3.12 -B ports/fajita/check_gles.py --egl`。修改 GLES 工作进程时，先用 `python3.12 -B ports/fajita/check_gles.py` 运行[离线快速检查](gles.zh-CN.md#日常修改与检查)，再按下方适用级别验收。

使用 `python3.12 -B ports/fajita/check_gles.py --plan-739` 可列出 [7.3.9 RAM 回放清单](gles.zh-CN.md#739-合并专项)，不会访问手机。减法式适配可追加 [`targeted --impact session`](gles.zh-CN.md#专项验收) 或指定场景。追加 `quick` 列出 AppGL 和 Motion，追加 `graphics` 再列出 Raster 和 Retina。追加 `core` 只列使用已配置 Upstart 的八轮，含合并专项 Interaction。完整清单用 15 次启动覆盖 25 个专项，另有七轮完整回放，包含连续四轮 Desktop。L4 还需单独[演练 Power](gles.zh-CN.md#单独演练-power)。[12 月 31 日验收结果](gles.zh-CN.md#2026-年-12-月-31-日完整-l4-验收)按启动路径列出了通过的 23 轮。

```sh
python3.12 -B ports/fajita/check_gles.py --extended --index
python3.12 -B ports/fajita/tests/run_windows.py --sanitizers --linux-739 \
  --keyboard-stress --lock-stress --handoff-stress
```

第一项在暂存改动后运行，包含 7.3.9 相关的主机回归测试和暂存区检查。要另行运行整个移植项目的主机测试，可用 `python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_*.py' -v`。

第二项另需 Xvfb、pkg-config 和 X11、Xtst、Xcomposite、XDamage、Xfixes、Xext、XCB、X11-XCB 开发文件（Ubuntu 上的 X11-XCB 开发包为 `libx11-xcb-dev`）。测试在独立本地显示上使用合成窗口，不接触手机。

7.3.9 显示桥测试同时检查输入法窗口销毁、已排队的合成器通知、等待键盘新画面的时间上限，以及[设置中各张位图的独立改动通知](tests/pixmap_x11.cpp)。

[隔离 UI 验收](retail-ui.zh-CN.md)和[动作回放](mcompositor.zh-CN.md)使用独立私有配置和一次性许可，检查同一套原版桌面。日常会话不包含自动输入、截图或备忘数据库提取。

机上回放把脚本触点送入与面板共用的[坐标转换](../../adapters/input/touch.rs)，由 [Linux 输入设备](panel_input.h)交给原版 Xorg 的诺基亚 mtev 驱动。它能验证实际 CPU、进程和帧缓冲。真人手指、面板观感和触控延迟仍需单独实测。


### 分级验证与证据复用

按实际影响范围选择最小级别；任何级别都不降低原有验收标准。每次修改都要
写明验证级别、影响范围、重新执行的项目和复用的证据。

| 级别 | 适用范围 | 必须执行 |
| --- | --- | --- |
| L0 | 说明文档、历史记录、无行为变化的注释 | 文档一致性检查、Git 差异检查、仓库规定的源码检查；无需重新启动真机。 |
| L1 | 仅修改主机端验收与测试工具（批次规划和管理、Python 验收逻辑、报告解析、像素验证、负向测试），不涉及真机运行代码、镜像内容或采集逻辑 | 运行相关单元测试、完整正反例并复验全部相关真机存档。仅改报告或解析、通过条件不变且存档充分时，可凭主机检查收口。通过条件变化、缺少样本或新增场景时，补对应真机专项，保留连续轮次要求。 |
| L2 | 单个原版 App 移植或局部适配 | 该 App 的完整真机验收；启动器、启动、退出、重入、任务切换、窗口归属和生命周期检查；直接相关的原版服务、数据库和关联应用；受影响的 Home、Search、应用列表或其他页面回归；已有相关专项负向测试。若修改确实只限于该 App，无需逐次重跑无关应用。 |
| L3 | 共享系统服务与公共兼容层：账户、Tracker、Contacts、Telepathy、媒体服务、数据库、共享运行库、公共启动机制等 | 修改组件的专项真机验收；全部直接和间接受影响的消费者应用；跨应用数据流、服务归属、生命周期和异常恢复验证；必要的 Desktop 或系统交互回归。无法可靠确定影响范围时主动升级到 L4。每批至少用当前启动配置跑通一条完整的消费者路径。改动启动主链或全局策略时升至 L4。 |
| L4 | 系统基础设施及重大变更：公共 EGL/GLES、mcompositor、Nokia Swipe、显示驱动、输入驱动、系统启动、全局渲染路径、系统级调度等 | 原有完整真机回归矩阵；全部受影响的应用和硬件专项；Motion、Desktop、Apps、Power 等原有系统级验收；公共二进制一致性及对应的完整镜像检查。冻结同一候选，执行 [22 轮清单](gles.zh-CN.md#739-合并专项)，含当前启动链的 8 轮核心回放和连续四次 Desktop，另跑 Power。按启动配置列出通过、失败、未测和不适用项。 |

### 减法式适配的提交与里程碑

每次修改先追踪原版调用方、激活条件、服务属主和消费者，按影响范围选择[专项验收](gles.zh-CN.md#专项验收)，保留这些路径的全部必测项。范围明确的单项服务任务或激活声明可按 L3 验证。涉及启动主链时，登记里程碑 L4 要求，先验证受影响的激活链和消费路径再作阶段内提交。

**受影响的检查通过后允许先提交。** 此授权适用于后续 6T PR1.3 减法式适配，无需逐次另行请求。在提交说明或关联的变更记录中写明实测源码树或指纹、受影响的消费者、预期和实测启动方式、主机检查、存档复用、真机结果及失败。明确列出未测路径，记录“L4 待验”和需带入下一里程碑的项目。专项通过只覆盖本次检查的范围。

在一组应用接入普通镜像、系统会话切换等阶段性里程碑，以及常驻安装或正式交付前，冻结同一候选集中执行完整回归，覆盖自上次完整通过以来的累积影响。影响范围无法界定时按 L4 执行。其他系统基础设施改动保留原有 L4 要求。既往完整验收结果只属于各自构建。

默认保留构建与采集。用户明确要求清理时，先盘点受影响的构建，说明会失去哪些复验或恢复能力。保护当前常驻版和助手、相关勘测与备份恢复材料、最近一轮完整回归所需的镜像及配套包。保留清单、回执、采集和失败记录。缺少匹配镜像或配套包时，记录仍可用于分析，不能据此认定已完整复验或可恢复。

新调试会话的一次性测试盘、离线副本和短期构建缓存放入[受管临时目录](../../docs/development.zh-CN.md#调试结束后清理)。配对构建目录和所有真机采集都必须保存在外面。新批次使用[回放管理器和镜像库](gles.zh-CN.md#管理批量回放空间)，将镜像库与各轮目录一起保留。自动清理覆盖已登记的临时目录和限额构建缓存中的已校验对象。

真机证据只在已验证的范围内复用。

1. 已经通过正式真机验收的证据持续保留，不得覆盖原始存档。
2. 当相关运行时二进制、输入资源、配置、采集逻辑和测试场景都没有变化时，可以用最新检查器重新验证已有真机存档。
3. 复用前核对构建身份、文件哈希、运行参数及证据完整性；不能仅根据构建编号判断。
4. 修改涉及真机运行行为、采集逻辑或相关二进制时，必须重新执行受影响的真机验收。
5. 已有存档不得代替新增功能、行为变化或新运行路径所需的真机验证。
6. 提交前完成本次改动所需的检查。[减法式适配](#减法式适配的提交与里程碑)按专项结果先提交，冻结的里程碑候选通过全部必要检查后才能报告完整验收通过。
7. 保留全部失败记录；对重复出现的异常调查根因，禁止选择性只保留成功样本。
8. 调试时优先使用离线回放和针对性诊断。正式验收仍遵守相同规则。
9. 每次明确说明验证级别、影响范围、重新执行的项目及复用的证据，使验证覆盖可以追溯。

**L1 历史示例。** 203 ms 键盘合成画面修正只涉及 [desktop_replay.py](desktop_replay.py) 和主机测试。当时的方案是先复现反例，修正检查器并补足正负向测试，用更新后的检查器复验 `v420`、`v435`、`v452`–`v455` 和 `v520`–`v523`，再连续运行四轮完整 Desktop 真机验收，每轮 40 帧、45 次回读和八个固定键盘采样。此前 AppGL、Drive、Maps、Video、Office、Mail、Search、Motion 和 Power 的结果可继续保留，无需重跑当时的全部 33 组真机回归。若排查涉及运行代码、采集机制或公共图形组件的改动，按实际影响提高验证级别。
