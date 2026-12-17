# Harmattan 助手（macOS）

[English](README.md) · [配对与真机边界](../README.zh-CN.md#真机边界) · [Tracker](../services.zh-CN.md)

「Harmattan 助手」是配对一加 6T 的中文 SwiftUI 应用。使用 USB 和独立的离线 RAM 镜像。常驻系统和普通交互镜像没有这个数据接口。手机不挂载 `userdata`，**会话结束会清空手机上的文件**。重要文件请先导出到 Mac。

## 使用

1. 从手机的电源管理进入 fastboot。保持 USB 连接，打开「Harmattan 助手.app」，点「启动临时桌面」。仅打开应用不会启动手机。启动器检查配对设备、镜像、增强包、电量与两个槽位。
2. 「我的文件」显示本轮的 `/home/user/MyDocs`。拖入或选择多个普通文件，双击进入文件夹或存到 Mac。可新建文件夹、重命名和确认删除。只可删除空目录，保留根目录的 Pictures 和 Music。同名上传会停止并保留已有内容。单个文件上限 48 MiB，共享的 96 MiB 主目录另给系统预留 24 MiB。
3. 「照片」导入 Pictures，JPEG 原样传输，其他可读图片取首帧，按方向转成最长边不超过 4096 像素的 JPEG。「音乐」导入 Music，MP3 原样传输。打包时找到 LAME 才会启用本机转码，可尝试系统能解码的无保护 M4A、AAC、WAV、AIFF 和 FLAC。转换可能丢失元数据。原版 Tracker 异步收录，数量是全库统计，可刷新。收录不能证明歌曲能播放。
4. 进入「屏幕」开始 360 × 780 无声投屏。帧率只统计 Mac 收到的变化帧，画面不变时显示「画面静止」。可暂停和继续。截屏始终读取当前 1080 × 2340 显示页，可复制或保存 PNG。文件页也可用工具栏相机或 ⇧⌘S 截屏。
5. 「允许操控」默认关闭。开启后可在手机画面内单击、长按、拖动或从画面边缘向内滑，双击待机时钟可唤醒手机。用鼠标滚轮或触控板双指滚动滑动画面，在支持缩放的界面可双指捏合。暂停、离开「屏幕」、切到其他应用或截屏都会关闭操控。手机上的实际触摸优先。操控中断时，抬起手指再重新开启。
6. 等待本轮结束并复核 fastboot 返回。关闭 Mac 窗口不会主动结束手机会话。连接中断时请保持接线，检查「会话记录」，勿自动重试。配对返回与完整桌面校验分别报告。无人操作时可能没有足够的合成换帧样本。真人亮屏、触摸和滑动观感需另行检查。

## 本机打包

在仓库根目录按[构建说明](../README.zh-CN.md#离线构建)准备原始输入、面板模块、工具链和硬件包。使用 macOS 14 或更高版本、带 Swift 6 的 Xcode、Python 3.12+ 和已核验的 fastboot。沿用[增强版构建函数](../hardware.zh-CN.md)，指定全新私有目录。仅限配对的中文离线交互桌面，不与回放、常驻、无线、存储诊断或热更新混用。

```sh
umask 077
P=ports/fajita
B="$D/companion"
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --out "$B" \
  --panel-usb "$PANEL_USB_ID" --session-seconds 1800 --companion
python3.12 -B "$P/verify.py" "$B" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

独立核验手机和构建后，新建私有 `$B/profile.json`，使用[离线增强版配对字段](../hardware.zh-CN.md)，增加 `companion`，其值为清单中同名的密钥摘要。保留已确认的机型、序列号摘要、A/B 基准和面板标识。不要把未核验的现场值当作基准。打包只做离线检查。推荐用带有 `compression.zstd` 的 Python 3.14 或更高版本打包以启用快速无损预览。用 Python 3.12 或 3.13 打包会使用 zlib。

```sh
python3.14 -B "$P/mac/make_app.py" "$B" --fastboot "$FASTBOOT" \
  --rootfs "$D/retail/retail-rootfs.ext4" --out "$D/mac"
open "$D/mac/Harmattan 助手.app"
```

应用包含配对工具源码快照和本机路径，使用本地临时签名。保留构建、Python、fastboot 和应用旁的 sessions 目录。不要分发应用、镜像、密钥、配对配置、日志或截屏。输入变更后需重新核验打包。

## 数据通道与测试

首个 ACM 接口传状态与增强包。助手版增加第二个接口传文件与画面，第三个接口传触控。只有两个接口的旧版镜像需重新构建后再打包。主机按配对标识与 USB 接口编号识别各接口，检查本轮报告、原版合成器的 Swipe 模块与文件索引进程。每份构建使用独立密钥，每轮使用随机数与递增序号。请求与响应均校验 HMAC-SHA256，数据未加密，只在可信 Mac 和直连 USB 上使用。

助手将 [AppKit 事件](ControlSurface.swift)转换为一到两个面板触点，合并尚未发送的移动，忽略触控板的惯性滚动，由原版应用处理惯性。触控传输独立于投屏请求。投屏期间，显示线程[接收触点](../companion_touch.h)，交给实体面板使用的输入路径，保留 PR1.3 的 mtev 与 Nokia Swipe 手势处理。按下后连续 450 毫秒未收到更新会释放触点。远程输入不计入实体触摸次数。

[手机进程](../companion.h)在打开图形和输入设备前分离，关闭继承的描述符，降至 UID 1000 后处理请求。截屏从当前显示页完整读取。投屏首帧和中断恢复时可从当前页取样。连续翻页成功后，[预览缓冲区](../companion_preview.h)从刚写入的行取样，其余行沿用上一帧。读写双方各持有一个缓冲区，通过第三个交换最新帧。USB 和压缩在显示线程外执行。没有新帧时，手机最多等待 100 毫秒，新帧可提前唤醒等待。响应发完后 250 毫秒内没有收到下一次预览请求，就停止取样。

[文件操作](../companion_files.h)逐级打开目录，拒绝隐藏项、链接和特殊文件，使用同目录临时文件和禁止覆盖的原子重命名。只有两个固定的 Tracker 只读计数查询。没有远程命令执行接口。

运行[离线测试](../../../README.zh-CN.md#离线检查源码)。可用下列命令检查输入映射和本机图像处理，给媒体测试程序追加 WAV 路径与 LAME 可执行文件路径可检查音频转换。

```sh
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
T="$(mktemp -d)"
xcrun swiftc -swift-version 6 "$P/mac/Connection.swift" "$P/mac/Media.swift" \
  "$P/mac/ControlSurface.swift" "$P/mac/tests/ControlTest.swift" -o "$T/control"
"$T/control"
xcrun swiftc -swift-version 6 "$P/mac/Connection.swift" "$P/mac/Media.swift" \
  "$P/mac/tests/MediaTest.swift" -o "$T/media"
"$T/media"
```
