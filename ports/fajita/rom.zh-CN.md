# 一加 6T 独立启动候选方案

[English](rom.md) · [增强版构建](hardware.zh-CN.md) · [真机注意事项](README.zh-CN.md)

**本文的两个早期方案只供离线核对和配对 RAM 演练。** [A 槽常驻桌面版](resident.zh-CN.md)使用独立的构建、电源服务和安装流程。即使容量和演练检查都通过，也不能据此刷写。配对启动器拒绝直接发送两种候选镜像。仅使用纯离线包。自动和手动开启基带后都出现过整机崩溃。

## 单启动镜像

使用[增强版构建函数](hardware.zh-CN.md)可将桌面、Adreno、音频和原版时钟直接放进 `boot.img`。此模式无需 USB 接口、额外加载器、扩展文件、槽位参数或 system 分区。为遵守 60,500,000 字节上限，去掉了日历及其依赖。保留 Home、备忘、计算器、中英文输入、校时、亮度、扬声器播放和会话时限。数据只在 RAM 中，无无线、录音或分区检查功能。

```sh
SEED="$(date -u +%s)"
fajita_hardware_build --out "$D/single" --self-contained "$SEED" --session-seconds 1800
python3 -B "$P/verify.py" "$D/single" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

该命令不要加 `--organiser`。保留 UTC 初值和运行编号以便离线复现。每次启动都需核对上海时间。一次 30 分钟配置的构建实测为 58,445,824 字节，按 PR1.3 原始路径核对了 3,817 个文件。离线检查逐一核对硬件锁所列的内嵌模块、固件、库以及与额外加载器、USB 构建的隔离。此镜像尚未在手机上启动过，缺少从存储启动和槽位回退的验证。下方双文件演练无法验收本模式。

## 含日历的双文件布局

本方案只适用于当前槽为 A 且两路检查相符的指定布局。实测 B 已有 Android 启动头和 ext 文件系统签名。独占使用也仍需保护回退路径。覆盖 B 会破坏原有内容。

| 对象 | 本机只读检查 | 候选用途 |
| --- | --- | --- |
| `boot_b` | 64 MiB，Android 启动头 | `boot.img`，含固定内核、设备树、临时根目录和 PR1.3 桌面。继续限制在 60,500,000 字节内 |
| `system_b` | 2,860 MiB，ext 签名 | `system_b.img`，单个按 4 KiB 对齐的原始载荷。它没有 Android 文件系统，不能当作空闲空间或普通 ext 镜像 |
| A 槽、`vendor`、`odm`、`dtbo`、`vbmeta`、`misc` | 检出两份 AVB 头，DTBO 类型未确认。`misc` 不读内容 | 保留原状。尚未验证已安装启动链、签名和回退行为 |
| `userdata` | F2FS 签名 | 不挂载、不格式化、不用作本系统的数据区 |

[加载器](load-pack.c)只在内核参数中出现唯一的 `androidboot.slot_suffix=_b` 时尝试打开指定分区。它按精确标签、设备号和 2,998,927,360 字节容量核对，只读打开，拒绝别名、重复、其他槽位和异常头部。[封装](rom.py)固定目标、压缩长度、内部 SHA-256 和零填充。解压前与启动镜像内的清单核对。候选版无 USB 会话，初始时钟为构建时提供的临时 UTC 值，请在「6T 设置」核对并确认上海时间。校时只改内核会话时钟。保留电量监控、时限和按键返回 fastboot 的逻辑。

## 只读检查

先按[增强版指南](hardware.zh-CN.md)准备构建函数和目录。以下构建步骤离线执行。每次构建、演练和容量记录均使用新路径。

```sh
fajita_hardware_build --organiser --out "$D/survey" --panel-usb "$PANEL_USB_ID" --storage-survey
python3 -B "$P/verify.py" "$D/survey" --rootfs "$D/retail/retail-rootfs.ext4"
```

按增强版流程使用专用配对文件 `SURVEY_PROFILE` 在已配对手机上进行一次 120 秒的 `survey` 临时启动，状态目录用 `$D/survey-status`。在离线版字段上加 `storage_survey` 为 `true`。禁用无线和麦克风。手机只返回[限定标签](survey.h)、容量和格式名称，按类型只检查固定签名字节。不会列出文件、复制分区、回传原始字节、磁盘编号或用户内容。

下列第二条命令通过 fastboot 只读查询已配对手机的分区容量。它复核同一次诊断和前后 A/B 状态，仅核对 boot、system、vendor 各自 A/B 和 userdata 共七项容量。失败立即停止。

```sh
python3 -B "$P/verify.py" "$D/survey" --rootfs "$D/retail/retail-rootfs.ext4" \
  --capture "$D/survey-status" --require-hardware
python3 -B "$P/paired_boot.py" "$D/survey" --profile "$SURVEY_PROFILE" \
  --panel-status "$D/survey-status" --fastboot "$FASTBOOT" --check-layout > "$D/checked-sizes.log"
```

## 候选版与演练版

两个构建使用相同时限和功能。由于[无线故障](hardware.zh-CN.md)，当前锁定内核不允许构建含 Wi-Fi 的独立候选版，配对和 ROM 核对也会拒绝联网包。记录 `SEED` 和各自的运行编号，便于在新目录复现。

```sh
SEED="$(date -u +%s)"
fajita_hardware_build --organiser --out "$D/candidate" --standalone-b "$SEED" --session-seconds 180
fajita_hardware_build --organiser --out "$D/rehearsal" --panel-usb "$PANEL_USB_ID" --rehearse-rom --session-seconds 180
python3 -B "$P/verify.py" "$D/candidate" --rootfs "$D/retail/retail-rootfs.ext4" &&
python3 -B "$P/verify.py" "$D/rehearsal" --rootfs "$D/retail/retail-rootfs.ext4" &&
cmp "$D/candidate/system_b.img" "$D/rehearsal/system_b.img"
```

指定另一个私有配对文件，除了增强版字段，再将 `rom_sha256` 固定为核对后的 `system_b.img` 完整摘要。仅对 **rehearsal** 目录按配对 RAM 流程启动，状态目录用 `$D/rehearsal-status`。主机经 USB 发送与候选版相同的完整封装。它在 RAM 中执行相同的头部、摘要、解压和应用检查，**不会读取实际 system_b 或切换槽位**。完成一整轮后离线执行下列核对。

```sh
python3 -B "$P/check_rom.py" "$D/candidate" --rootfs "$D/retail/retail-rootfs.ext4" \
  --rehearsal "$D/rehearsal" --capture "$D/rehearsal-status" \
  --survey "$D/survey" --survey-capture "$D/survey-status" --sizes "$D/checked-sizes.log"
```

[核对工具](check_rom.py)比对内核、设备树、原始文件、载荷、配置、演练时限、配对返回和两路容量记录。除传输和时钟不同的 `init`、`bin/load-pack` 及按运行编号生成的 D-Bus machine-id 外，所有文件条目必须一致。纯离线方案的 Wi-Fi 打包、扫描和地址获取三项均为否。保留完整的本机证据，不把配对信息和镜像放进 Git。

## 独立使用之前

1. 先确认现有系统和设备专用恢复材料能恢复原启动链。首次勘测时两个槽均没有标记为启动成功。按 [Android A/B 启动规则](https://source.android.com/docs/core/architecture/bootloader/updating)，未成功的槽可能耗尽重试次数。[postmarketOS 针对 SDM845 的处理](https://gitlab.com/postmarketOS/pmaports/-/merge_requests/3190)说明了系统侧确认的必要性。本文的两种方案均不标记启动成功。首次勘测没有验证可用的后备系统。
2. 单独验证引导程序对槽位参数、[AVB](https://source.android.com/docs/security/features/verifiedboot/avb)、设备树与回退的实际处理。保留可独立核对的原版恢复方案。RAM 演练无法覆盖这些行为，也无法排除[此前无线测试](hardware.zh-CN.md#被动扫描测试失败)中出现的整机崩溃。
3. 首个持久化版本应另设专用数据区，范围限于用户同意的备忘和日历，不保存无线密码、校准内容、输入历史或录音。当前版本始终使用 RAM。[主机演练](tests/run_calendar.py)通过 SQLite 备份生成两个交替记录，最后写入提交标记。可用支持 SQLite 序列化的 Python 执行 `python3 -B "$P/tests/run_calendar.py" --rootfs "$D/retail/retail-rootfs.ext4"`。它只复制摘要匹配的原厂空库，使用合成条目在内存中测试更新中断、损坏、删除和容量不足。尚未实测介质掉电恢复、加密和原版应用重新打开。
4. 实际安装、选择槽位、标记成功、写入数据区均须在用户明确要求的范围内。当前方案没有为这些操作发出命令。
