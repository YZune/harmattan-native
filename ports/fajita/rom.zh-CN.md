# 一加 6T 独立启动候选方案

[English](rom.md) · [增强版构建](hardware.zh-CN.md) · [真机注意事项](README.zh-CN.md)

早期单镜像和 B 槽方案已停用。[常驻 A 目标](resident.zh-CN.md)与配对会话共用同一套 PR1.3 桌面。下方只读布局检查不授权安装。

## 布局

常驻目标只使用经校验的 `boot_a` 候选镜像和固定、只读加载的 `system_b` 扩展包。[加载器](load-pack.c)核对预期槽位、设备容量、封装、摘要和填充。配对演练通过 USB 将同一扩展包传到 RAM。两个分区都有原有数据。任何单独授权的改动都要遵循[备份与恢复要求](resident.zh-CN.md)。

## 只读检查

先按[增强版指南](hardware.zh-CN.md)准备构建函数和目录。以下构建步骤离线执行。每次构建、演练和容量记录均使用新路径。

```sh
fajita_hardware_build --offline --mcompositor "$D/mesa/install/usr" --out "$D/survey" --panel-usb "$PANEL_USB_ID" --storage-survey --boot-audit
python3.12 -B "$P/verify.py" "$D/survey" --check-shader --rootfs "$D/retail/retail-rootfs.ext4"
```

按增强版流程使用专用配对文件 `SURVEY_PROFILE` 在已配对手机上进行一次 120 秒的 `survey` 临时启动，状态目录用 `$D/survey-status`。在离线版字段上将 `storage_survey` 和 `boot_audit` 均设为 `true`。滑动桌面并打开应用，供原版合成器验收。禁用无线和麦克风。分区勘测只返回[限定标签](survey.h)、容量和格式名称。引导检查另报告槽位、分区表校验结果和固件对比结果。不会列出文件、复制分区、回传原始字节、磁盘编号或用户内容。

下列第二条命令通过 fastboot 只读查询已配对手机的分区容量。它复核同一次诊断和前后 A/B 状态，仅核对 boot、system、vendor 各自 A/B 和 userdata 共七项容量。失败立即停止。

```sh
python3.12 -B "$P/verify.py" "$D/survey" --check-shader --rootfs "$D/retail/retail-rootfs.ext4" \
  --capture "$D/survey-status" --require-hardware
python3.12 -B "$P/paired_boot.py" "$D/survey" --profile "$SURVEY_PROFILE" \
  --panel-status "$D/survey-status" --fastboot "$FASTBOOT" --check-layout > "$D/checked-sizes.log"
```

## 候选版与演练版

下例用于首次安装。[升级](resident.zh-CN.md#系统资源与升级)时，仅在独立候选版命令上加 `--system-bank` 并指定另一处。两个构建使用相同时限和功能。下例全程使用 7.3.9 离线内核包。[联网候选版](hardware.zh-CN.md#常驻版联网)必须使用对应的内核、勘测和演练记录，不可套用离线版安装证据。记录 `SEED` 和各自的运行编号，便于在新目录复现。

```sh
SEED="$(date -u +%s)"
fajita_hardware_build --offline --mcompositor "$D/mesa/install/usr" --resident --out "$D/candidate" --standalone-a "$SEED" --session-seconds 180
fajita_hardware_build --offline --mcompositor "$D/mesa/install/usr" --resident --out "$D/rehearsal" --panel-usb "$PANEL_USB_ID" --rehearse-rom --session-seconds 180
python3.12 -B "$P/verify.py" "$D/candidate" --check-shader --rootfs "$D/retail/retail-rootfs.ext4" &&
python3.12 -B "$P/verify.py" "$D/rehearsal" --check-shader --rootfs "$D/retail/retail-rootfs.ext4" &&
cmp "$D/candidate/system_b.img" "$D/rehearsal/system_b.img"
```

指定另一个私有配对文件，除了增强版字段，再将 `rom_sha256` 固定为核对后的 `system_b.img` 完整摘要。仅对 **rehearsal** 目录按配对 RAM 流程启动，状态目录用 `$D/rehearsal-status`。主机经 USB 发送与候选版相同的完整封装。它在 RAM 中执行相同的头部、摘要、解压和应用检查，**不会读取实际 system_b 或切换槽位**。完成一整轮后离线执行下列核对。

```sh
python3.12 -B "$P/check_rom.py" "$D/candidate" --rootfs "$D/retail/retail-rootfs.ext4" \
  --rehearsal "$D/rehearsal" --capture "$D/rehearsal-status" \
  --survey "$D/survey" --survey-capture "$D/survey-status" --sizes "$D/checked-sizes.log"
```

[核对工具](check_rom.py)比对内核、设备树、原始文件、载荷、配置、演练时限、配对返回和两路容量记录。除传输和时钟不同的 `init`、`bin/load-pack` 及按运行编号生成的 D-Bus machine-id 外，所有文件条目必须一致。纯离线方案的 Wi-Fi 打包、扫描和地址获取三项均为否。保留完整的本机证据，不把配对信息和镜像放进 Git。

## 独立使用之前

1. 先确认现有系统和设备专用恢复材料能恢复原启动链。首次勘测时两个槽均没有标记为启动成功。按 [Android A/B 启动规则](https://source.android.com/docs/core/architecture/bootloader/updating)，未成功的槽可能耗尽重试次数。[postmarketOS 针对 SDM845 的处理](https://gitlab.com/postmarketOS/pmaports/-/merge_requests/3190)说明了系统侧确认的必要性。本文的两种方案均不标记启动成功。首次勘测没有验证可用的后备系统。
2. 单独验证引导程序对槽位参数、[AVB](https://source.android.com/docs/security/features/verifiedboot/avb)、设备树与回退的实际处理。保留可独立核对的原版恢复方案。RAM 演练无法覆盖这些行为，也无法排除[此前无线测试](hardware.zh-CN.md#被动扫描测试失败)中出现的整机崩溃。
3. [MyDocs 持久化](resident.zh-CN.md#mydocs-持久化)仅覆盖文件。保存备忘和日历需要另设数据区并获得明确授权。不保存无线密码、校准内容、输入历史或录音。这些数据库仍使用 RAM。[主机演练](tests/run_calendar.py)通过 SQLite 备份生成两个交替记录，最后写入提交标记。可用支持 SQLite 序列化的 Python 执行 `python3.12 -B "$P/tests/run_calendar.py" --rootfs "$D/retail/retail-rootfs.ext4"`。它只复制摘要匹配的原厂空库，使用合成条目在内存中测试更新中断、损坏、删除和容量不足。尚未实测介质掉电恢复、加密和原版应用重新打开。
4. 实际安装、选择槽位、标记成功、写入数据区均须在用户明确要求的范围内。当前方案没有为这些操作发出命令。
