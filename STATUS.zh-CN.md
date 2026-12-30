# 一加 6T 支持情况与验证记录

[English](STATUS.md) · [项目首页](README.zh-CN.md) · [开发记录](CHANGELOG.zh-CN.md) · [分级验证](ports/fajita/README.zh-CN.md#分级验证与证据复用)

**开发者预览 · 实测截至 2026 年 12 月 30 日 · fajita · Linux 7.3.9。** [最新日常 RAM 镜像](#12-月-30-日统一日常版)已在一部配对 6T 上跑到 PR1.3 原版 `INIT_DONE` 事件。**完整 L4 验收仍待进行。** 下表还收录了同一部手机此前的专项结果。[常驻桌面](#如何选择构建方式)单独记录。重要通话和短信请使用其他手机，数据请另行备份。

## 已有能力与待验证项

| 功能 | 已有证据 | 限制或下一步 |
| --- | --- | --- |
| [面板缩放](ports/fajita/hardware.zh-CN.md#对照面板缩放算法) | 1× 桌面默认使用双线性。配对真机的 Raster 和 Motion 对照均采用 480 × 854 底图。 | 小字可能显得更柔和，可用 `--nearest` 对照。已安装的系统沿用原来的缩放方式。 |
| [PR1.3 启动](ports/fajita/upstart.zh-CN.md) | Upstart 管理 34 个服务。原版网络组启动 BlueZ 和 ICD2。应用启动器在 `BASE_BOOT_DONE` 后进入正常模式。 | 真机使用已完成首启设置的用户，卡槽 1 插中国移动 USIM。无卡启动仅做了软件测试。 |
| [Home、Swipe 与输入](ports/fajita/mcompositor.zh-CN.md) | 原版 PR1.3 `mcompositor` 与诺基亚 Swipe、ARM32 应用和中英文输入。较早版本的 Desktop 回放连续通过四轮。 | 最新无人值守启动只记录到 3 次合成器交换，交互验收要求至少 10 次。 |
| [应用](ports/fajita/desktop.zh-CN.md) | 计算器、备忘、图库、音乐等原版应用有各自的检查。`e0302f3` 有游戏、搜索、动效、像素密度和电源专项记录。 | 实际触摸、屏幕可见性和游戏听感仍需单独确认。 |
| [Nokia Terminal](ports/fajita/services.zh-CN.md#nokia-terminal) | 配对 RAM 回放共 15 帧，核对了软键盘输入、普通用户执行 `id`（UID 1000）、任务切换、退出和重开。 | 尚未手动触控验收。回放时照度为 0 lux，Qt 光照检查未通过。 |
| [后置主摄实验](ports/fajita/desktop.zh-CN.md#后置主摄实验) | 暗场回放中，原版 `camera-ui` 和 `libqcamera` 收到了 IMX519 的取景画面，关闭和开启闪光灯各拍出一张 4656×3496 的 JPEG 照片。界面沿用 N9 的 **7M** 预设标签。 | 仅限静态照片。常规镜像仍提示缺少相机设备。本次实验不含前摄、副摄、录像、点按对焦和地理标记。照片重启后丢失。 |
| [蓝牙](ports/fajita/upstart.zh-CN.md#2026-年-12-月-30-日统一日常版) | 网络组启动时和关机前，BlueZ 均报告一个已上电的 UART 控制器。 | 尚未验证扫描、外设配对和音频。 |
| [日常 Wi-Fi](ports/fajita/hardware.zh-CN.md#日常-ram-联网) | 统一镜像已加载 WLAN 驱动和 ICD2 插件。此前 `16cbf55` 和 `9c82122` 的 RAM 检查覆盖联网、原版设置和状态菜单。 | 本次未连接热点。单独的网站探针不能证明浏览器普遍兼容。 |
| [中国移动数据](ports/fajita/hardware.zh-CN.md#wi-fi中国移动蜂窝数据和-volte) | 旧版已验证中国移动 LTE、IMS、CMNET 和 Wi-Fi 切换。当时的客户端在 Wi-Fi 断开后主动请求一次重连。 | 当前日常适配层将网络选择交给 ICD2，不发起测试请求。使用蜂窝数据仍可能产生费用。新的切换路径待真机复测。 |
| [VoLTE 通话](ports/fajita/hardware.zh-CN.md#ram-中的-pr13-原版电话) | 在日常 RAM 版上，体验者用原版 CallUi 接听来电，确认双向语音并挂断。独立的 `phone` 诊断通过原版 Phone 和 Ring 验证了外呼接通与挂断。 | 外呼测试调用了电话接口，尚未确认手动点按拨号盘和外呼语音。静音图标不能保证麦克风已静音。 |
| [日常 RAM 实验性短信](ports/fajita/services.zh-CN.md#日常-ram-桌面短信) | 原版「信息」接口发出运营商查询。适配器将两段回复合为一条，Ring 确认接收，Tracker 查到同一会话中的收发记录。 | 请等蜂窝账户上线后再打开「信息」，否则短信处理程序可能注册失败。最后一次检查时回复仍为未读，屏幕显示和手动已读待确认。 |
| [常驻桌面](ports/fajita/resident.zh-CN.md) | 12 月 22 日安装的离线版已人工确认显示、触摸、锁屏唤醒、振动和扬声器。 | `e0302f3` 的联网候选仅完成构建和离线核验，尚未验证安装、关联热点、DHCP 和公网访问。 |
| [存储与 Mac 助手](ports/fajita/mac/README.zh-CN.md) | 配对版支持 USB 媒体导入和投屏操控。常驻版可单独配置 [MyDocs 持久化](ports/fajita/resident.zh-CN.md#mydocs-持久化)。 | 临时 MyDocs、设置、应用数据和网络选择重启后丢失。请保留备份。 |
| [电源与硬件](ports/fajita/hardware.zh-CN.md) | 锁屏唤醒、亮度、传感器与扬声器输出有专项记录。 | 系统休眠、闹钟唤醒和完整音频路由仍待完善。锁屏不提供身份验证。 |

## 如何选择构建方式

首次构建请从[离线构建指南](docs/build-from-scratch.zh-CN.md)开始。下表的内核包名称对应[输入清单分组](docs/guest-inputs.zh-CN.md#核对本地输入)。内核包匹配只能证明构建输入相符。

| 桌面模式 | Linux 7.3.9 内核包 | 用途与验证范围 |
| --- | --- | --- |
| 常规 RAM 加 `--offline` | `bundle-offline` | 用于首次体验（180 秒）和回归测试，排除基带、WLAN 和相机拍摄。[12 月 24 日的全套验收](#12-月-24-日默认启用双线性缩放)只覆盖当时的构建。 |
| [主摄实验](ports/fajita/desktop.zh-CN.md#后置主摄实验) | `bundle-offline` 加 16 个锁定的相机模块 | 使用 `--offline --camera <modules>` 单独构建 RAM 镜像。相机专项诊断与分组回放分开运行。 |
| [Wi-Fi 诊断](ports/fajita/hardware.zh-CN.md#仅使用-wi-fi) | `bundle-daily` | 保留的 `station` 记录和显式设置专项检查使用各自的配对配置。 |
| [日常 RAM 版](ports/fajita/hardware.zh-CN.md#wi-fi中国移动蜂窝数据和-volte) | `bundle-daily` 加 RMNET 和蓝牙模块 | 单一配对镜像包含蓝牙和 Wi-Fi，无卡启动由软件测试覆盖。卡槽 1 有就绪的中国移动 USIM 时可用 CMNET、VoLTE 来电和实验性短信。短信可能产生费用，历史记录仅存于 RAM。 |
| [独立电话诊断](ports/fajita/hardware.zh-CN.md#配对的-739-无线诊断) | `bundle-diagnostic` 加锁定的 `rmnet.ko` | 外呼（`phone`）和来电（`incoming`）分别使用独立的配对 RAM 会话。每次实网测试都需要明确授权。 |
| 常驻加 `--offline` | `bundle-offline` | 12 月 22 日安装的桌面已有人工实测。 |
| [常驻联网](ports/fajita/hardware.zh-CN.md#常驻版联网) | `bundle-daily` | 新 `--resident` 桌面开机时 Wi-Fi、蜂窝和蓝牙均关闭。已通过离线校验，尚待交互和安装后验证。 |

USB ROM 和电源演练不能启动无线设备。[旧无线试验](ports/fajita/hardware.zh-CN.md#被动扫描测试失败)继续停用。

RAM 临时启动可能影响引导元数据。常驻安装会覆盖现有系统的部分内容。请先读[真机边界](ports/fajita/README.zh-CN.md#真机边界)和[恢复要求](ports/fajita/resident.zh-CN.md#安装前的证据)。

## 如何理解验证结果

### 12 月 30 日网络启动专项

配对 6T 插入中国移动 USIM，用两个日常 RAM 构建各运行 300 秒，均返回 fastboot，双槽状态不变。最终版在设备锁流程完成 3.63 秒后由原版网络组发出 `NETWORKS_STARTED`。两次检查中，WLAN 系统总线属主都与 Upstart 任务一致。IMS 注册成功，电话服务进入监听，蜂窝接入点保持空闲。两轮均未请求 CMNET 连接，也未发起 HTTPS 探测。

主机测试覆盖空卡槽、PIN 和 PUK 状态、缺少 UIM、搜网 135 秒后恢复、掉网与重获信号、漫游和其他运营商。Wi-Fi 关联、EAP 激活、锁卡提示和无覆盖场景仍需真机手测。两次待机均记录到 3 次合成器换帧，未达到 10 次门槛，完整 L4 验收仍待进行。

### 12 月 30 日统一日常版

移除自动联网测试前，配对 6T 的中文桌面无人值守运行 300 秒。开机后 52.29 秒，原版任务发出 `BASE_BOOT_DONE`，应用启动器在 10 毫秒后进入正常模式。第三方应用目录为空，原版加载器执行完毕。Upstart 在 55.33 秒发出 `EXT_APPS_STARTED`，在 **55.35 秒**发出 `INIT_DONE`。[事件时序](ports/fajita/upstart.zh-CN.md#2026-年-12-月-30-日统一日常版)以设备启动为起点。此前从 Mac 发起启动到桌面就绪的计时，起点和终点都不同。

- **有卡真机。** 通过中国移动数据访问两个固定 HTTPS 页面，均成功。IMS 完成注册，电话服务开始监听。没有拨号或发短信。手机在 343 秒后回到 fastboot，双槽状态不变。
- **主机。** 软件测试覆盖双空槽、卡槽无复位应答和主卡就绪。固定运行标识后，重建的启动镜像和硬件包均与实测版本逐字节一致。默认 600 秒构建也通过离线核验。
- **待验证。** 本轮没有人工确认屏幕显示或触摸，合成器交换次数未达到门槛，仅计启动和无线专项结果。仍未获得 `RAM_VERIFIED`，完整 L4 验收待进行。

### 12 月 25 至 29 日专项结果

- **[PR #10](https://github.com/YZune/harmattan-native/pull/10) · 相机（`69b1296`）。** 早期有光场景未通过半透明提示框像素比对，最终暗场回放通过。取景器输入约 30 fps，回放核对了连续自动对焦的镜头控制指令。仍需在光线充足时人工确认屏幕取景能否持续稳定，以及亮度、构图、闪光照明和远近对焦效果。取景和回看会裁掉照片上下两端的部分画面。手动体验版仅通过预检。
- **[PR #15](https://github.com/YZune/harmattan-native/pull/15) · 蜂窝诊断。** 多次独立 RAM 实测验证了中国移动 [ICD2 IPv4 数据连接](ports/fajita/hardware.zh-CN.md#通过-icd2-使用蜂窝数据)、IPv6 上的 IMS 注册和 VoLTE 通话。一次来电测试中，主叫辨认出了两组短词，但开头的短词较模糊，提示音缺失。下行仅检测到声学变化。后续的日常 RAM 实测中，体验者确认了双向语音。最后加入的音频设备关闭状态保护仅做了主机测试。
- **[PR #16](https://github.com/YZune/harmattan-native/pull/16) · 日常 RAM 启动。** 从 Mac 发起启动到桌面就绪，用时从 **51.77–51.82 秒缩短至 45.10–45.56 秒**。体验者看到了原版开机图、波浪和欢迎动画，随后立即滑动并打开设置。完整交互实测中，CMNET、IMS 和 CallUi 分别在 67.1、68.9 和 70.2 秒就绪。[这些计时](ports/fajita/hardware.zh-CN.md#wi-fi中国移动蜂窝数据和-volte)不含构建时间，也无法确定屏幕首次发光的时刻。38.3 秒的试验未通过动画和策略服务检查。
- **[PR #18](https://github.com/YZune/harmattan-native/pull/18) · 短信（`67932d9`，L3）。** 实网诊断中，USB 记录中的短信提交与 Ring 确认接收回复相隔约 3.25 秒。退出时恢复了基带路由，返回后双槽未变。另一次合成短信接收测试未达到交互帧数阈值。日常版不会自动发送查询。
- **[PR #20](https://github.com/YZune/harmattan-native/pull/20) · Linux USB（`8912072`，L1）。** Debian x86_64 上的四项[合成串口选择测试](docs/development.zh-CN.md#linux-usb-串口选择样例)通过。测试未读取真实 sysfs 数据或打开串口。引导配对和真机启动仍需 Apple Silicon Mac。

**L4 验收范围。** 合入日常 RAM 的其他改动前，开机动画退出修复通过了含连续四轮 Desktop 在内的命名 RAM 回放和独立 Power 演练。PR #16 的组合版本（`80bd79b`）离线复核了 300 秒交互和 540 秒联网切换两份记录，未在该版本上重新启动真机。完整 L4 须在同一个冻结版本上完成 [7.3.9 全套检查](ports/fajita/gles.zh-CN.md#739-合并专项)，包括连续四轮 Desktop、独立 Power 演练、受影响的应用和硬件检查以及镜像比对。历史通过记录只适用于受测版本。

### 12 月 25 日通用交互调度器

- **主机检查（`3f422ef`）。** 全部 868 项单元测试通过（4 项跳过），`check_gles.py --extended` 通过，Xvfb ASan/UBSan 压力测试通过（含 `_NET_WM_PID` 延迟设置、变更与客户端退出后同 XID 复用失效测试）。故障注入验证覆盖部分 uclamp 回滚、空闲/退出重试 GPU 恢复、CPU 采样失败重置基线、拖动/退回桌面/取消触摸排除启动归因、最近秩 P50 一致性、`boost_report.py` 拒绝配对 `status/` 子目录，以及绑定 `trace.bin` 的 `opening_calc` 淡入重叠。
- **同口径 ABBA 对比（`perf-a3` → `3f422ef`）。** 两侧共用完全一致的前台识别、仅静止点击启动归因、最近秩 P50 和 `motion_replay.py`；`appgl` 与 `services` 两侧启动计数均为 `0`，`navigation_comms` 两侧均为 `7 (5c/2r)`，全部 C 与 Python P50 精确一致，`status/` 子目录与构建目录输出完全一致。全部加速版均报告 `GOV cgroups ui=9 apps=3`、`WM boost err=0 off=0`。
  - *严格光照配对（`5/9`：`apps`、`raster`、`retina`、`navigation_comms`、`desktop`；累计 `idle/act/launch` 为 `285867/32270/264318 ms`）：* 启动 active P50 `194 → 107 ms`（−44.8%）、flip P50 `207 → 124 ms`（−40.1%）、settle P50 `585 → 481 ms`（−17.8%）；冷启动 flip P50 `364 (n=21) → 242 ms (n=21)`（−33.5%）、settle P50 `759 → 612 ms`（−19.4%）；恢复 flip P50 `58 (n=11) → 54 ms (n=11)`（−6.9%）、settle P50 `369 → 360 ms`（−2.4%）；触摸响应 P50/P95 `110/143 → 109/129 ms`；键盘首绘/稳定 `199/488 → 180/394 ms`（−9.5%/−19.3%）；超过 25 ms 的间隔 `23 → 14`（−39.1%：桌面 `8 → 5`、锁屏 `4 → 2`、设置 `11 → 7`）。
  - *完整 9/9 诊断对比（含 4 组 0 lux 采集且只读复核除传感器外全通过：`services`、`interaction`、`motion-a2`、`appgl-b2`；累计 `idle/act/launch` 为 `545311/58547/378348 ms`）：* 启动 active P50 `209 → 149 ms`（−28.7%）、flip P50 `227 → 152 ms`（−33.0%）、settle P50 `585 → 483 ms`（−17.4%）；冷启动 flip P50 `364 (n=27) → 242 ms (n=27)`（−33.5%）、settle P50 `759 → 612 ms`（−19.4%）；恢复 flip P50 `57 (n=14) → 54 ms (n=14)`（−5.3%）、settle P50 `365 → 358 ms`（−1.9%）；触摸响应 P50/P95 `109/137 → 109/132 ms`；键盘首绘/稳定 `199/488 → 180/394 ms`；超过 25 ms 的间隔 `31 → 27`（桌面 `14 → 16`、锁屏 `6 → 4`、设置 `11 → 7`）；桌面帧率 `59.91 → 59.84`、锁屏 `59.30 → 59.53`、设置 `57.88 → 58.71`；设置 P95 read-to-flip `12.91 → 13.51 ms`。
- **保留的早期失败记录。** 在 `3f422ef` 批次中，`motion-a1`（实时时钟缩略图 2 LSB）、`appgl-b1`（`xbridge` 启动前 `DRIVER events ... crashes=1`）和 `desktop-b1`（Gallery `faces` 校验）均安全返回 A/B 且未计入上表。上一版 `9a95a8e` 的 `motion-b1`～`b4` 亦保持原样。
- **L4 套件（`3f422ef` 与早期 `9a95a8e`）。** 光照条件下，`9a95a8e` 曾一次通过 23/23 轮严格 L4（522 张图像、628 次回读/检查、29,364 次翻页，电池 `17.0–17.7 °C`，双槽未变）。在冻结提交 `3f422ef` 上，23 轮 L4 运行均一次返回且双槽未变（522 张图像、630 次回读/检查、29,381 次翻页，连续 4 轮 Desktop 键盘稳定 `388–396 ms`，`GOV cgroups ui=8/9 apps=3`，全部 `err=0 off=0`，电池 `16.0–16.6 °C`，`01-appgl` 与 `07-services` 均为 `WM launch n=0`）。只有 `06-navigation_comms` 严格通过，其余 22 轮在 0 lux 下触发 `EXIT sensor-check=7`，只读离线复核除传感器外全部检查通过（含绑定 `trace.bin` 的 `02-motion` 与 `23-power`）。
- **待测限制。** 在 >0 lux 光照下重跑 `3f422ef` 严格 L4 以及真人手指触摸手感、面板可见性、扬声器听感、长期耗电和热平衡尚未实测。
- **迁入 Rust（`70a20fa`、`318eb45`、`1bf6cd6` 及后续修复）。** 已将交互调度器（`scanout/governor/boost.rs`）、前台 cgroup 升降级策略与重试状态机（`scanout/governor/focus.rs`、`FocusState`、`boost_focus_retries() = 3`，区分 `ENOENT`/`ESRCH` 退出与真实读写错误并在 `tests/boost.c` 注入模拟路径隔离系统 cgroup）、`_NET_WM_PID` 缓存与监听表（`scanout/governor/pid_cache.rs`）及启动/触摸响应统计（`scanout/governor/metrics.rs`）以 `#![forbid(unsafe_code)]` `no_std` 模块形式迁入 `libfajita_scanout.a`，采用 `MaybeUninit<u8>` 安全输出缓冲 FFI、`boost_latency_us()` 统一延迟来源、区分已跟踪取消与未转发触摸的门控（被忽略触摸不再清除上一次有效点击统计）、显式输出 `incomplete=` 未完成启动计数（修正此前对 `apps` `11 → 10` 的误判：`trace.bin` 显示 Camera 短暂进入前台约 38 ms 无翻页即退回桌面并消费点击），并限制 `boost_report.py` 仅归一化 `status/`（详见[显示桥记录](ports/fajita/scanout.zh-CN.md#2026-年-12-月-25-日交互调度器迁入-rust)）。`check_gles.py --extended`（11.43 秒，20 项 `scanout` Rust 测试）、`tests/windows.c` 编译与全部 870 项主机测试（5 项跳过）通过；配对 6T 定向 RAM 验证（`local/perf-rust-v4.n1kb9d`：`desktop`、`motion`、`apps`）均为 `GOV cgroups ui=9 apps=3`、`err=0 off=0`、`incomplete=0`、Rust/Python P50 精确一致且双槽未变（`apps` `n=11`，`opening_calc` `7` 位置 / `120.87 ms`，仅 0 lux `EXIT sensor-check=7`，非传感器离线复核全通过）。Rust 重构版在 >0 lux 下的严格 L4 仍待补跑。

### 12 月 24 日默认启用双线性缩放

使用 LLVM 22.1.8 的 7.3.9 离线构建通过了 [22 轮命名回放](ports/fajita/gles.zh-CN.md#739-合并专项)和独立 USB Power 演练。23 轮均通过传感器检查，核验了 522 张图像和 629 次回读。另用 `--nearest` 验证了 Raster，用新默认值验证了游戏。25 轮通过的测试返回时，A/B 状态均未变化。

一次 Raster 真机对照中，双线性和最近邻的桌面横滑分别为 59.73 和 60.03 fps，设置滚动分别为 57.83 和 58.44 fps。单独进行的 3 分钟上手体验中，体验者更喜欢双线性。用新默认值重建的镜像、硬件包和清单与体验版逐字节一致。

首轮 Motion 有一个变化的像素落在时钟缩略图掩膜外，独立回放沿用相同掩膜并通过。设置回放发现，音量滑块和壁纸动画的检查都假定屏幕像素未经过滤波。修正检查后重新运行了设置回放，并确认前 9 项重建结果逐字节一致。像素基准和计时阈值均未调整。

### 早期记录

[完整离线 RAM 验收](ports/fajita/linux739.zh-CN.md#真机状态)使用 `c56ea8a`，通过 22 轮命名回放，其中 Desktop 连续通过四轮，另有一次独立 Power 演练。23 次返回的 A/B 状态均未变化。`3dc147f` 和 `c7769dc` 离线复验了这批归档，并各自进行了专项真机测试。

### 在 `fb23840` 上使用上游 LLVM 重建

**此版本未通过完整 L4 验收。** 环境光为 0 lux 时，原版 Qt 光线传感器没有返回带时间戳的读数。下列 24 个用例均未通过 `sensor-check`，检查程序提前退出，缺少末尾的传感器汇总，以及相关用例的锁屏观测结果。后续在稳定光照下复跑时沿用了相同的传感器检查标准。

- **主机构建。** 在 macOS arm64 和 Ubuntu 24.04 arm64 上使用 LLVM 22.1.8 [构建离线桌面](docs/build-from-scratch.zh-CN.md#比较两次构建)，内核包完全一致。使用相同测试标识时，`boot.img`、`hardware.gz` 和 `manifest.json` 逐字节一致。两端均核验了 54 个模块、2,575 个 SDK 头文件和 9,554 个 PR1.3 原版文件。Linux x86_64 已锁定工具归档，尚无该平台的实测构建结果。
- **主机测试。** macOS 使用私有介质通过全部 753 项测试，公开源码导出按预期跳过 3 项介质测试。Ubuntu 使用 Python 3.12 和私有介质时，仅跳过 `compression.zstd`。X11 键盘、锁屏和交接压力测试在启用内存及未定义行为检查时通过。日常和常驻 Wi-Fi 镜像仅做离线核验。
- **归档复验。** 当前校验器使用原镜像复验了上一组 22 轮回放、独立 Power 演练和游戏记录，全部通过。结果只适用于相应的历史构建。
- **配对 6T。** [22 轮离线 RAM 回放](ports/fajita/gles.zh-CN.md#739-合并专项)、独立 USB Power 预览和游戏回放共返回 536 帧、647 次回读。对采集结果单独做离线复核，其余检查通过，包括连续四轮 Desktop 和原版 `mcompositor` 加载诺基亚 Swipe。本次未做人工体验或常驻安装。
- **另有两次早期尝试未计入。** `navigation_comms` 中 `MProgressIndicator` 以状态码 137 退出，播放检查失败。Desktop 中，电话窗口下滑关闭后回到 Home 时仍报告为已映射。两次失败均保留。新镜像复跑通过了这两项检查，根因仍待确认。全部 26 次返回的 A/B 状态均未变化。离线复现的每份启动镜像和载荷都与原件一致。

每条结果都应记录版本和构建模式，区分主机检查、归档复验、新的真机运行与人工体验。L0–L4 描述一项改动所需的验证范围。帧缓冲匹配无法单独证明屏幕可见、真人触摸或听感。
