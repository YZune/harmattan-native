# Harmattan 助手（macOS）

[English](README.md) · [配对与真机边界](../README.zh-CN.md#真机边界) · [Tracker](../services.zh-CN.md)

「Harmattan 助手」是配对一加 6T 的中文 SwiftUI 应用。可连接配对的常驻桌面或启动临时桌面。两种镜像都要在构建时启用 `--companion`，只更新 Mac 应用无法连接旧版常驻系统。手机不挂载 `userdata`，**手机重启会清空文件**。重要文件请先导出到 Mac。

## 使用

**常驻桌面**正常开机，打开配对的助手并用 USB 连接。助手自动识别手机，也可点「连接常驻桌面」。没有会话倒计时。点侧栏「断开连接」可保留当前手机桌面，再点「连接常驻桌面」恢复连接。重新插线时助手会重新认证。操控默认关闭，中断的文件操作不会自动重放，请先核对文件。

1. 使用**临时桌面**时，从手机的电源管理进入 fastboot。保持 USB 连接，打开「Harmattan 助手.app」，点「启动临时桌面」。仅打开应用不会启动手机。启动器检查配对设备、镜像、增强包、电量与两个槽位。
2. 「我的文件」显示本轮的 `/home/user/MyDocs`。拖入或选择多个普通文件，双击进入文件夹或存到 Mac。可新建文件夹、重命名和确认删除。只可删除空目录，保留根目录的 Pictures 和 Music。同名上传会停止并保留已有内容。单个文件上限 48 MiB，共享的 96 MiB 主目录另给系统预留 24 MiB。
3. 「照片」导入 Pictures，JPEG 原样传输，其他可读图片取首帧，按方向转成最长边不超过 4096 像素的 JPEG。「音乐」导入 Music，MP3 原样传输。打包时找到 LAME 才会启用本机转码，可尝试系统能解码的无保护 M4A、AAC、WAV、AIFF 和 FLAC。转换可能丢失元数据。原版 Tracker 异步收录，数量是全库统计，可刷新。收录不能证明歌曲能播放。
4. 进入「屏幕」开始 360 × 780 无声投屏。帧率只统计 Mac 收到的变化帧，画面不变时显示「画面静止」。可暂停和继续。截屏始终读取当前 1080 × 2340 显示页，可复制或保存 PNG。文件页也可用工具栏相机或 ⇧⌘S 截屏。
5. 「允许操控」默认关闭。开启后可在手机画面内单击、长按、拖动或从画面边缘向内滑，双击待机时钟可唤醒手机。用鼠标滚轮或触控板双指滚动滑动画面，在支持缩放的界面可双指捏合。暂停、离开「屏幕」、切到其他应用或截屏都会关闭操控。手机上的实际触摸优先。操控中断时，抬起手指再重新开启。
6. 仅临时桌面需要等待本轮结束并复核 fastboot 返回。关闭 Mac 窗口不会主动结束手机会话。连接中断时请保持接线，检查「会话记录」，勿自动重试。配对返回与完整桌面校验分别报告。无人操作时可能没有足够的合成换帧样本。真人亮屏、触摸和滑动观感需另行检查。

## 本机打包

在仓库根目录按[构建说明](../README.zh-CN.md#离线构建)准备原始输入、面板模块、工具链和硬件包。使用 macOS 14 或更高版本、带 Swift 6 的 Xcode、Python 3.12+ 和已核验的 fastboot。沿用[增强版构建函数](../hardware.zh-CN.md)，指定全新私有目录。仅限配对的中文离线交互桌面，不与自动回放、无线、存储诊断或热更新混用。先构建临时桌面。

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

### 增加常驻桌面

另外准备一组 [RAM 演练与常驻候选镜像](../rom.zh-CN.md)。先构建演练镜像，供候选镜像沿用同一配对密钥。

```sh
TRIAL="$D/companion-rehearsal"
CANDIDATE="$D/companion-candidate"
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --out "$TRIAL" \
  --resident --rehearse-rom --panel-usb "$PANEL_USB_ID" --session-seconds 150 --companion
python3.12 -B "$P/verify.py" "$TRIAL" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

按上文新建私有 `$TRIAL/profile.json`，包括 `companion` 和已核验的完整系统包摘要 `rom_sha256`。限时 RAM 演练时，把上文打包命令中的 `"$B"` 换成 `"$TRIAL"`，另选全新输出目录。核对配对手机后，在这个助手里点「启动临时桌面」。通用 `--boot` 命令拒绝启动助手镜像。

候选镜像使用相同的时长参数，只有演练会计时结束。下例使用系统包的第一个存放位置。升级时遵循[位置选择与恢复流程](../resident.zh-CN.md#系统资源与升级)，只在候选镜像上选择另一位置。在本地记录 UTC 时间种子。

```sh
SEED="$(date +%s)"
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --out "$CANDIDATE" \
  --resident --standalone-a "$SEED" --session-seconds 150 --companion --companion-pair "$TRIAL"
python3.12 -B "$P/verify.py" "$CANDIDATE" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
python3.14 -B "$P/mac/make_app.py" "$B" --resident "$CANDIDATE" --fastboot "$FASTBOOT" \
  --rootfs "$D/retail/retail-rootfs.ext4" --out "$D/mac-direct"
```

各构建目录的 `companion.key` 需私下保留。打包不会操作手机。常驻直连要求手机已安装配套镜像，连接过程不使用 fastboot 或临时启动镜像。安装须单独授权并完成[常驻版全部检查](../resident.zh-CN.md)，包括独立构建、不带 `--companion` 的电源菜单演练。

## 数据通道与测试

临时桌面与 RAM 演练的首个 ACM 接口传状态与增强包，第二个传文件与画面，第三个传触控。主机检查 RAM 报告里的原版合成器 Swipe 模块与文件索引进程。常驻版在桌面就绪后仅开放数据和触控两个接口，不提供调试接口、启动命令或分区访问。主机按配对标识与 USB 接口编号识别各接口。每组候选与演练镜像共享配对密钥，其他构建各自生成密钥。每次连接使用新随机数与递增序号。常驻直连还要校验 Mac 发出的随机质询，空闲时每两秒检查连接。请求与响应均校验 HMAC-SHA256，数据未加密，只在可信 Mac 和直连 USB 上使用。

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
