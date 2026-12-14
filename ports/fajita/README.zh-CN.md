# 一加 6T 上的 Harmattan PR1.3

[English](README.md) · [输入锁](inputs.json) · [原始介质](../../docs/guest-media.json) · [项目声明](../../NOTICE)

默认构建用于在 **OnePlus 6T（fajita）** 上临时启动。手机从 RAM 运行适配 SDM845 的 64 位 Linux 内核，直接执行诺基亚 N9 固件中的 32 位 ARM 程序。安装在手机里的系统无需参与。构建、启动和验证均不运行 QEMU。

[增强版指南](hardware.zh-CN.md)介绍「6T 设置」、Adreno 异步缩放和合成、扬声器及新增配对字段。**常规 Wi-Fi 版和旧扫描版仍禁止真机启动。** [手动驱动测试](hardware.zh-CN.md#手动加载-wlan-驱动)保持接口关闭。独立的[单次被动扫描](hardware.zh-CN.md#单次被动扫描)需要通过驱动验收、重新预检并在手机端确认。[手动连接热点](hardware.zh-CN.md#手动连接热点)首次需通过扫描验收，同版复测可使用上次成功连接的记录。每轮可能启动基带的测试都要重新预检。包括[被动扫描测试](hardware.zh-CN.md#被动扫描测试失败)在内，已有三次会话在启动基带后进入 Qualcomm CrashDump Mode。另有只做过主机测试的 USB 以太网实验版。单镜像与双文件 RAM 演练的适用范围见[独立启动 ROM 方案](rom.zh-CN.md)。下文命令构建基础版。

另有沿用 A 引导链的[常驻桌面版](resident.zh-CN.md)，附「电源管理」应用。这个版本的按键时长与下文临时版不同，按住电源键约 2 秒松开可打开菜单，按住 4 至 5 秒松开可退出到 fastboot。设备专用的安装工具与 RAM 启动器相互独立。

## 使用范围

- 在 Home 左右滑动可切换应用、任务和事件三页。点图标打开应用，点任务卡恢复窗口。基础版提供计算器、备忘、时钟和日历，首次打开日历时选择离线使用。
- 离线[桌面版](desktop.zh-CN.md)增加通讯录、多媒体资料、音乐和用户指南。日历直接进入月视图。轻点时钟可调节音量、亮度并查看电量和会话剩余时间。桌面版点过的图标在 600 毫秒后可再次使用。其他版本沿用原版 5 秒的等待时间。
- 在应用内从左右边缘向内滑，或从底部向上滑，达到内容宽度或高度的三分之一即可返回桌面。上下滑动也可以从黑边起手。键盘显示时，从**键盘边缘**快速向内横滑切换英语和简体拼音，从键盘上方的侧边滑回桌面。从顶部向下滑过内容高度的三分之一，请求当前应用自行关闭。未保存的内容由应用处理。
- 交互版接受单指触控。基础版每轮约两分钟，增强版可设置为 120 至 1800 秒。默认情况下，界面出现后短按并松开电源键可请求提前结束。系统会尝试返回 fastboot。备忘、日历、设置和输入历史只存在于本次 RAM 会话。
- 选用[原版设置和锁屏](retail-ui.zh-CN.md)交互版时，短按电源键可锁屏或调亮锁屏。从任一边缘向内滑动即可划开。要提前返回 fastboot，请按住电源键约两秒再松开。锁屏用于防误触，不提供身份验证。
- 时间取自发送镜像前的一次主机 UTC 采样，使用上海时区，含传输和启动延迟。内核电量计通过 ContextKit 提供实时读数。状态栏使用原版 sysuid 和本地唤醒计时服务。未移植通话、相机、持久存储、系统休眠或完整的后台服务。没有验证闹钟唤醒、同步及其余应用。

体验诺基亚的窗口管理、手势和过渡时，可在配对的离线桌面版中选用[原版 mcompositor](mcompositor.zh-CN.md)。手势阈值和时序由原版 Swipe 扩展控制，此版本也支持独立的动作回放。

## 工作原理

[构建程序](build.py) 核对原始文件摘要，用 debugfs 只读提取程序、动态库、语言包、字体和主题，生成包含新 PID 1 的 initramfs。内核、设备树和驱动均来自锁定的 postmarketOS 软件包。Nokia ARM32 使用原版 glibc 和 Qt 4，AArch64 辅助程序使用 musl。桌面和应用以 UID 1000 运行。临时根目录和用户目录均在内存中，不挂载手机存储分区。

手机上的 Xvfb 提供本地 X11 显示。[显示桥](bridge.c) 读取 480 × 854 画面，等比放大至 1080 × 1922，在 1080 × 2340 面板上居中，在完整回读时逐行比较帧缓冲。[增强版](hardware.zh-CN.md)在两次检查之间只提交变化的行。显示桥默认的窗口管理器使用 XComposite、XShape、ICCCM 和部分 EWMH 协议。它支持原版任务卡及键盘遮罩。Qt 4 应用保留软件光栅引擎。使用该窗口管理器的增强版有两套独立的显示缓冲，将符合条件的窗口平移、音量图形绘制和画面缩放交给 Adreno。N9 桌面还会[用 GPU 缩放多任务卡片并缓存结果](desktop.zh-CN.md#桌面绘制)。触屏使用 Linux type B 触点槽，Home 另有 [Qt 4 单点触控转换](touch-context.cpp)。应用启动器只接受选定的原版桌面和 D-Bus 调用。

## 实体屏幕

实测交互版采用 [Linux v6.19 的三星 AMS641RW 驱动](https://github.com/torvalds/linux/blob/v6.19/drivers/gpu/drm/panel/panel-samsung-s6e3fc2x01.c)。[适配脚本](ams641rw.py)保留原驱动的复位、DSI 指令序列、延时、供电和显示时序。它使用独立的驱动名，限制只探测 6T，统计成功初始化和开启的次数，并在亮度传输失败时也恢复链路标志。临时设备树只为内屏指定 `samsung,s6e3fc2x01-ams641rw`，避免内置旧驱动依据通用兼容名抢先绑定。验证器逆向还原这一项，再比对完整原始设备树摘要。内核二进制保持不变。

[启动程序](display.h)检查驱动绑定、初始化和开启各成功一次、显示模式和活动状态。若驱动设置失败，提前结束本轮。新版跳过旧的帧缓冲熄屏再点屏操作。桌面第一帧写入后，[显示桥](recovery.h)在至少 350 毫秒和 1.9 秒时分别请求亮度 480 和 512，每次都重绘。短按并松开**音量加**会按原位置重新提交，间隔至少 450 毫秒重画两次，按键过程不会主动熄屏。等界面启动后，手指离开触摸屏再操作。每次间隔 5 秒，每轮最多 3 次。使用[原版设置和锁屏](retail-ui.zh-CN.md)交互版时，按住电源键约两秒再松开可请求提前退出。基础版仍使用短按。

[原驱动](https://gitlab.com/sdm845-mainline/linux/-/blob/sdm845-6.16.7-r0/drivers/gpu/drm/panel/panel-samsung-s6e3fc2x01.c#L143-175)在首次准备时可能沿用引导程序的显示状态。实测有一轮熄屏、点屏及两次按键刷新均获成功回执，实体屏幕仍然全黑。[只读 DCS 探针](panel-state/fajita_panel_state.c)显示面板报告已开启，亮度随请求在 480 与 512 之间改变，控制器没有欠载或帧超时。早期图形模式下再次关开还曾使亮着的屏幕变黑。即使这些读数正常、帧缓冲中有非黑像素，也无法证明屏幕在发光。

换用新驱动后，现场从 Finder 双击启动两次，均确认自动亮屏。其中一次在上轮返回 fastboot 三分多钟后启动。另一次打开计算器并短按音量加后，画面一直可见，仍可继续点数字。样本有限，尚不能排除间歇性问题。如果启动约 25 秒后依然全黑，可短按一次音量加，等 3 秒。若限时 RAM 版仍黑屏，请保持连接，等手机自动返回 fastboot，保留本轮记录。[常驻桌面版](resident.zh-CN.md)可改用按住电源键 4 至 5 秒松开的独立快捷操作。已经黑屏时能否通过按键恢复，仍待单独验证。

## 离线构建

在仓库根目录操作。准备 Python 3.12 或更高版本、支持 AArch32 和 AArch64 的 Clang 与 lld、llvm-readelf、ARM64 compiler-rt builtins、debugfs、zstd、cpio、支持 7-Zip 的 bsdtar 和可信的 liblzo2。可用 `HARMATTAN_ARMEL_CLANG`、`FAJITA_BUILTINS` 和 `HARMATTAN_DEBUGFS` 选择工具。编译器的目标运行库与手机已装系统相互独立。

按[原始介质说明](../../docs/guest-inputs.zh-CN.md)准备固件和 Qt SDK 安装包。这里只将安装包当作压缩文件读取。设置 `LZO_LIBRARY` 和 `APK_SOURCE`，分别指向本机 LZO 动态库和本地软件包目录。`collect_packages.py` 不带参数时列出文件名与 SHA-256，支持按镜像目录结构、原始 APK 文件名或输入锁中的缓存名收集文件。使用锁定的 Alpine 和 postmarketOS 版本，缺少精确输入时停止。所有输出目录都应为新目录。

复现已验证配置时，为这台手机设置固定的私有 `PANEL_USB_ID`，格式为 `HT6` 后接十个大写十六进制字符，与构建编号分开。基础版的[屏幕状态回传](panel_report.h)通过单向 USB 串口发送启动过程、电量、显示驱动状态、筛选后的内核信息和触摸计数。此版本接受真人操作，不包含自动点击、截图或备忘数据库提取。

构建 AMS641RW 版本时，按[输入锁](inputs.json)指定的地址和摘要，准备 SDM845 源码归档和 v6.19 面板驱动单文件，将本地路径分别设为 `SDM_SOURCE`、`PANEL_SOURCE`。`GNUMAKE` 指向 GNU Make 4.4.1 可执行文件，`NATIVE_SDK` 指向包含 `llvm/bin` 和 `sysroot` 的 SDK 目录。[build_panel.py](build_panel.py) 面向 macOS arm64，使用 Apple Clang 21.0.0 与 OpenHarmony 原生 LLVM 15.0.4 工具链。它从锁定的内核读出 IKCONFIG 配置，由 SDK Clang 生成内置符号导出表，Apple Clang 准备并编译外部模块。只有通过摘要比对的两个模块会进入内存镜像。Kbuild 需要数 GiB 本地临时空间。更换工具链可能导致摘要变化。

```sh
umask 077
mkdir -p extracted
P=ports/fajita
D="$(mktemp -d "$PWD/extracted/fajita.XXXXXX")"
python3 -B "$P/collect_packages.py"
python3 -B "$P/collect_packages.py" --source "$APK_SOURCE" --out "$D/packages"
python3 -B "$P/rootfs.py" --lzo-library "$LZO_LIBRARY" --out "$D/retail" \
  --firmware downloads/guest-media/DFL61_HARMATTAN_40.2012.21-3_PR_LEGACY_001-OEM1-958_ARM.bin
python3 -B "$P/sdk_headers.py" --out "$D/headers" \
  --sdk-exe downloads/guest-media/Qt_SDK_Win_offline_v1_1_2_en.exe
python3 -B "$P/build_panel.py" --kernel-apk "$D/packages/kernel.apk" \
  --source "$SDM_SOURCE" --driver "$PANEL_SOURCE" --make "$GNUMAKE" \
  --native "$NATIVE_SDK" --out "$D/panel"
python3 -B "$P/build.py" --rootfs "$D/retail/retail-rootfs.ext4" \
  --ams641rw "$D/panel/fajita_ams641rw.ko" --panel-state "$D/panel/fajita_panel_state.ko" \
  --packages "$D/packages" --out "$D/interactive" --panel-usb "$PANEL_USB_ID" --keyboard --system-ui \
  --power-context "$D/headers" --touch-context "$D/headers" --organiser --chinese
python3 -B "$P/verify.py" "$D/interactive" --rootfs "$D/retail/retail-rootfs.ext4"
```

构建过程会对 ELF 依赖、内核模块、设备树、启动头、解压后的归档、原版文件和模式隔离进行检查。构建器通过 inode 提取文件，验证器的 `--rootfs` 选项会按原始路径再次提取并比对每个已选文件。用同一工具链和 `--run-id` 在新目录重建可比较原始镜像与清单。实际传输时只在一次性副本中写入 UTC。请勿公开固件、SDK、字体、构建物、序列号、个人数据或设备记录。

## 真机边界

[常驻 A 版安装后](resident.zh-CN.md#安装后的开发调试)，从「电源管理」进入 fastboot。后续 RAM 测试使用与 A 槽已标记成功的状态相符的新配对配置，旧配置随原始实测记录保留。

仅在已经解锁、已确认型号、电量充足且有恢复手段的测试机上使用。产品字段 `sdm845` 无法单独识别 6T。临时启动仍可能挂起或影响引导元数据。曾有较大的试验镜像未返回报告，后续启动失败，重进引导程序后观察到当前槽被标为不可启动。根因未确定。现版本限制镜像大小，中文构建使用带 ARM 过滤器和 CRC32 校验的 XZ，启动前后核对两槽状态。如果状态变化，应停止并检查，不应循环重试。

[配对启动器](paired_boot.py) 默认只检查本地文件。使用者需在可信环境独立核对设备和镜像，提供私有 JSON 配置。字段为 `model`（`oneplus,fajita`）、`serial_sha256`（无换行的 fastboot 序列号摘要）、`image_sha256`（未写时间的镜像摘要）与 `ab`。`ab` 保存 `current-slot` 及两个槽各自的 `slot-unbootable`、`slot-successful`、`slot-retry-count`，键名含槽后缀，值均为字符串。请参照 [A/B 状态定义](https://source.android.com/docs/core/architecture/bootloader/updating)。

在私有配置中加入与构建时一致的 `panel_usb_id`。状态接收器使用 macOS 的 IOKit，每轮需要一个新的输出目录。下列命令只检查设备。

```sh
python3 -B "$P/paired_boot.py" "$D/interactive" --profile "$PRIVATE_PROFILE" \
  --fastboot "$FASTBOOT" --panel-status "$D/status" --check-phone
```

临时启动时将 `--check-phone` 换成 `--boot`。离线交互版可直接用 `--boot`，传输前会执行相同的设备检查。启动器检查电量标志和 3750 至 4500 mV 的实验范围，观察 USB 断开、同一设备返回和槽位标志。电压不能代替电量百分比。启动器不提供刷写、抹除、切槽或自动修复。macOS 仍可能为状态串口或 fastboot 询问配件授权，见 [Apple 说明](https://support.apple.com/zh-cn/102282)。

对于需要一次性凭据的[硬件测试](hardware.zh-CN.md)，先用 `--check-phone` 确认设备已连接且状态匹配。`--boot` 会先消耗凭据，再执行传输前的设备检查，检查失败也无法复用凭据。保留对应模式要求的预检和手机端确认。

配对接收器会校验镜像编号和本轮 UTC。私有的 `request.json` 在 USB 传输前记录待发送镜像信息。完整运行后，可执行 `python3 -B "$P/verify.py" "$D/interactive" --capture "$D/status"` 核对驱动绑定、初始化计数、DCS 回读、显示控制器进度、强制重绘、手动刷新和输入计数。请核查报告列出的内核错误，并单独确认实体屏幕是否可见。如需无回传版本，省略模块构建和 `--ams641rw`、`--panel-state`、`--panel-usb`、`--panel-status` 四个参数。该版本仍使用旧显示驱动。不同基础镜像需要分别核对摘要。

## 验证

```sh
python3 -B -m unittest discover -s ports/fajita/tests -p 'test_*.py' -v
python3 -B ports/fajita/tests/run_windows.py --sanitizers
```

第二项另需 Xvfb、pkg-config 和 X11、Xtst、Xcomposite、XDamage、Xext 开发文件。测试在独立本地显示上使用合成窗口，不接触手机。

自动诊断使用另一个新目录，省略面板模块和 `--ams641rw`、`--panel-state`，再将构建参数 `--panel-usb` 换成 `--diagnostic-usb`，沿用同一个 USB 标识，另加 `--shell-views` 和 `--app-cycle`。诊断版会自动输入测试文字并通过独立串口回传画面和日志。只应使用无个人数据的隔离环境。macOS 上 `receiver.py BUILD --out CAPTURE` 只接收数据，`verify.py BUILD --capture CAPTURE` 核对相同编号、原版进程与 UID、画面、输入路由及备忘数据库。诊断版本不交给交互启动器。

机上自动测试从触点槽状态机经 XTEST 到达原应用。它能验证实际 CPU、进程和帧缓冲，真人手指、面板观感、触控延迟和帧率仍需单独实测。
