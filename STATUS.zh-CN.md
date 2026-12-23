# 一加 6T 支持情况与验证记录

[English](STATUS.md) · [项目首页](README.zh-CN.md) · [开发记录](CHANGELOG.zh-CN.md) · [分级验证](ports/fajita/README.zh-CN.md#分级验证与证据复用)

**开发者预览 · 2026 年 12 月 23 日 · fajita · Linux 7.3.9。** 本页记录的最新运行版本为 `e0302f3`，该版本的完整 L4 验收仍待进行。记录来自一部已配对手机。请另备可正常通话的手机，重要数据单独备份。

## 已有能力与待验证项

| 功能 | 已有证据 | 限制或下一步 |
| --- | --- | --- |
| [Home、Swipe 与输入](ports/fajita/mcompositor.zh-CN.md) | 原版 PR1.3 `mcompositor` 与诺基亚 Swipe、ARM32 应用和中英文输入。`c56ea8a` 通过了离线 RAM 全套回放。 | 启动器和 WLAN 改动后，需在同一固定候选版本上重新跑完整套件。 |
| [应用](ports/fajita/desktop.zh-CN.md) | 计算器、备忘、图库、音乐等原版应用有各自的检查。`e0302f3` 有游戏、搜索、动效、像素密度和电源专项记录。 | 打开电话或相机界面不能证明可以通话或拍照。实际触摸、屏幕可见性和游戏听感仍需单独确认。 |
| [日常 Wi-Fi](ports/fajita/hardware.zh-CN.md#日常-ram-联网) | `16cbf55` 和 `9c82122` 的配对 RAM 检查覆盖联网、原版设置和状态菜单。 | 独立的网站探针无法证明浏览器普遍兼容。保留历史无线故障记录。 |
| [常驻桌面](ports/fajita/resident.zh-CN.md) | 12 月 22 日安装的离线版已人工确认显示、触摸、锁屏唤醒、振动和扬声器。 | `e0302f3` 的联网候选仅完成构建和离线核验，尚未验证安装、关联热点、DHCP 和公网访问。 |
| [存储与 Mac 助手](ports/fajita/mac/README.zh-CN.md) | 配对版支持 USB 媒体导入和投屏操控。常驻版可单独配置 [MyDocs 持久化](ports/fajita/resident.zh-CN.md#mydocs-持久化)。 | 临时 MyDocs、设置、应用数据和网络选择重启后丢失。请保留备份。 |
| [电源与硬件](ports/fajita/hardware.zh-CN.md) | 锁屏唤醒、亮度、传感器与扬声器输出有专项记录。 | 系统休眠、闹钟唤醒、完整音频路由、通话和拍照仍待完善。锁屏不提供身份验证。 |

## 如何选择构建方式

首次构建请从[离线构建指南](docs/build-from-scratch.zh-CN.md)开始。下表的内核包名称对应[输入清单分组](docs/guest-inputs.zh-CN.md#核对本地输入)。内核包匹配只能证明构建输入相符。

| 桌面模式 | Linux 7.3.9 内核包 | 用途与验证范围 |
| --- | --- | --- |
| RAM 加 `--offline` | `bundle-offline` | 用于首次构建和回归测试，排除基带和 WLAN。上次完整验收版本为 `c56ea8a`。 |
| [日常 RAM](ports/fajita/hardware.zh-CN.md#日常-ram-联网) | `bundle-daily` | 符合条件的配对交互会话默认联网。联网和界面专项结果仅适用于此模式。 |
| 常驻加 `--offline` | `bundle-offline` | 12 月 22 日安装的桌面已有人工实测。 |
| [常驻联网](ports/fajita/hardware.zh-CN.md#常驻版联网) | `bundle-daily` | 新 `--resident` 桌面默认选择此包，**开机时 Wi-Fi 关闭**。仅完成离线核验。 |

USB ROM 和电源演练不能启动无线设备。[旧无线试验](ports/fajita/hardware.zh-CN.md#被动扫描测试失败)继续停用。

RAM 临时启动可能影响引导元数据。常驻安装会覆盖现有系统的部分内容。请先读[真机边界](ports/fajita/README.zh-CN.md#真机边界)和[恢复要求](ports/fajita/resident.zh-CN.md#安装前的证据)。

## 如何理解验证结果

[最近一次完整离线 RAM 验收](ports/fajita/linux739.zh-CN.md#真机状态)使用 `c56ea8a`，通过 22 轮命名回放，其中 Desktop 连续通过四轮，另有一次独立 Power 演练。23 次返回的 A/B 状态均未变化。`3dc147f` 和 `c7769dc` 离线复验了这批归档，并各自进行了专项真机测试。

每条结果都应记录版本和构建模式，区分主机检查、归档复验、新的真机运行与人工体验。L0–L4 描述一项改动所需的验证范围。帧缓冲匹配无法单独证明屏幕可见、真人触摸或听感。
