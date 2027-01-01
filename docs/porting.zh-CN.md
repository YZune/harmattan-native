# 研究其他机型的移植

[English](porting.md) · [任务 10](../ROADMAP.zh-CN.md#修改驱动前的研究) · [源码地图](architecture.zh-CN.md) · [当前支持情况](../STATUS.zh-CN.md) · [单仓分层计划](layering.zh-CN.md)

**目前仅支持一加 6T（`fajita`）。** 建议先离线对比一个子系统。首个 PR 可以只交一张差异表和一个合成数据测试。无需准备手机、固件或 SDK。

[一加 Ace 3 移植记录](../ports/astonc/README.zh-CN.md)介绍了在一台国行 12 GB PJE110 上用 Linux 7.3.9 临时启动的诊断流程。原版 PR1.3 加载器、glibc 2.10.1、QtCore 和 QtGui 4.7.4、Xorg 1.9.5 已原生运行。机主确认 N9 壁纸在 1264 × 2780 的 AA551 上居中显示。随后单独测试触控，S3910 的单指滑动和轻点经诺基亚原版 mtev 模块送达 Qt。手机直接回到引导程序 Fastboot，两槽状态不变。另一次测试完成了 438 次连续翻页。原版 mcompositor 加载了 Nokia Swipe，机主已从计算器边缘滑回原版中文桌面，软件渲染时有明显跳帧。机主确认 Adreno 740 下手动拖动流畅、跟手，回到桌面后出现一次翻页事件检查失败。完成客户端迁移并修复垂直消隐序号重复问题后，两次真机回放均验证了原版桌面和边缘返回，各记录到 48 个中间位置。实体多指和完整动画验收仍待完成。手机升级到 B 槽的 Android 17 后，传统 Fastboot 不再枚举；向 B 槽刷入官方 Android 16 的 `abl` 和 `engineering_cdt` 后已恢复。新的最小诊断、Xorg/QtGui 连续刷新和 softpipe 桌面边缘回放内存镜像随后通过恢复后的 Fastboot 运行并返回，Adreno 740 桌面和实体多指检查仍待执行。这三轮构建和采集都在 Linux x86_64 上完成。

## 实例 · 对比一加 6 和 6T

[锁定的内核源码](../ports/fajita/linux739.zh-CN.md#离线复现)以 `sdm845-7.3.7-r0` 为基线，应用两份增量补丁后得到 7.3.9。先读 `arch/arm64/boot/dts/qcom/` 下共用的 `sdm845-oneplus-common.dtsi`，再对照 `sdm845-oneplus-fajita.dts` 和 `sdm845-oneplus-enchilada.dts`。以下数据来自源码，尚未在一加 6 上验证。

| 核对项 | 一加 6T · fajita | 一加 6 · enchilada | 需要单独确认的内容 |
| --- | --- | --- | --- |
| 主板身份 | `oneplus,fajita` | `oneplus,enchilada` | 参照 [board.py](../ports/fajita/board.py)，每块主板分别核对机型和主板 ID。 |
| 面板与帧缓冲高度 | 三星 AMS641RW，2340 像素 | 三星 AMS628NW01，2280 像素 | 先确认面板绑定、显示模式和上电时序，再判断能否复用 [6T 显示代码](../ports/fajita/ams641rw.py)。 |
| 触摸传感器高度 | 覆盖为 148 毫米 | 继承 144 毫米 | 核对传感器尺寸、坐标范围和旋转方向。[6T 内核构建器](../ports/fajita/build_linux739.py)把 `syna,clip-y-high` 设为 2339。 |
| 扬声器功放 | 恩智浦 TFA9894 | 美信 MAX98927 | 先追踪主板的编解码器、供电和音频路由，再判断[原版音频策略](../ports/fajita/services.zh-CN.md#系统音频与扬声器)需要哪些接口。 |

**跟踪一次从底部边缘开始的滑动。** 在一加 6T 上，从第 0 行算起，480 × 854 的桌面占据[面板第 209 至 2130 行](../adapters/display/geometry.rs)。启用边缘处理时，如果手指在第 2131 行按下，起点就在下方黑边内。[触控处理代码](../adapters/input/touch.rs)会等到手指进入画面，再从第 2130 行发出按下事件。如果实际触点与边缘位置不同，[输入转发代码](../ports/fajita/swipe_input.h)会紧接着报告真实位置。可用合成坐标对比两端和黑边内的行为。保留诺基亚 Swipe 的原版手势阈值。

## 哪些部分可以共用

| 层次 | 从这里读起 | 需要确认什么 |
| --- | --- | --- |
| Harmattan PR1.3 | [原版文件选取](../core/pr13/retail.py)、[系统服务](../ports/fajita/services.zh-CN.md)、[EGL](../adapters/graphics/egl/lib.rs) | 找到原版调用方及其依赖的接口。保留 ARM32 ABI 和 Qt、Xorg、Home、诺基亚 Swipe 的原版行为。 |
| 骁龙 845 | [内核构建](../ports/fajita/build_linux739.py)、[Mesa](../ports/fajita/freedreno.py)、[GLES 工作进程](../adapters/graphics/gles-worker.c) | 分别核对两块主板的 AArch32 兼容、内核配置、Adreno 节点、模块依赖和固件名称。 |
| 手机硬件 | [板级检查](../ports/fajita/board.py)、[实体屏幕](../ports/fajita/README.zh-CN.md#实体屏幕)、[硬件说明](../ports/fajita/hardware.zh-CN.md) | 记录面板、触控、电源、音频、触觉和传感器差异。校准数据和硬件标识留在本地。 |
| 主机与恢复 | [配对](../scripts/start_phone.py)、[启动核验](../ports/fajita/paired_boot.py)、[USB 接收器](../ports/fajita/receiver.py) | 独立评审目标机的启动格式、返回路径和恢复方案。每份 6T 配对记录只适用于对应手机。 |

两块主板有相同需求的证据后，再考虑抽取共用代码。各机型的预期值单独维护，保留现有 6T 检查、输入锁和[来源声明](../NOTICE)。

## 首个 PR 的离线检查

在仓库根目录使用 Python 3.12 或更高版本。第一条命令核对现有 6T 板级源码和配置，第二条命令使用合成数据测试设备树、内核和模块检查。

```sh
python3.12 -B scripts/inputs.py board --check ports/fajita/kernel739
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_board.py' -v
```

如果已有两份由公开源码编译的设备树，可用[离线对比工具](../ports/fajita/hardware.zh-CN.md#离线板级核对)。将 `FAJITA_DTB` 和 `CANDIDATE_DTB` 分别指向本地文件。命令额外比较了上例中的帧缓冲高度和触摸传感器高度。

```sh
python3.12 -B ports/fajita/fdt.py diff "$FAJITA_DTB" "$CANDIDATE_DTB" --property height --property touchscreen-y-mm
```

在[提案](https://github.com/YZune/harmattan-native/issues/new?template=proposal.yml)中写明公开源码网址、版本、设备代号、节点路径、继承值和覆盖值，再给出一个测试和一个待解决的问题。公开简短摘要即可，DTB、私有输入、日志和设备标识留在本地。

## 后续移植需要哪些证据

按子系统记录移植进度。现有的 [L0–L4 分级](../ports/fajita/README.zh-CN.md#分级验证与证据复用)用于决定单次改动需要哪些检查。

1. **主板和恢复。** 确认具体机型、内核输入、启动格式和恢复路径。在接触硬件前列出尚未解决的差异。
2. **启动和显示。** 目标机另获授权后，验证限时离线启动和返回，再分别检查面板初始化与肉眼可见的画面。
3. **输入。** 核对 Linux 输入到 PR1.3 Xorg 的坐标映射。真人触控和注入事件分开记录。
4. **桌面。** 确认原版 `mcompositor` 加载诺基亚 Swipe。应用启动、切换和返回桌面均需检查[中间帧与时序](../ports/fajita/mcompositor.zh-CN.md#通过条件)。
5. **服务。** 分别记录音频、传感器、电源、存储和联网的实测版本、模式及待验项。

[一加 6T 操作流程](../ports/fajita/README.zh-CN.md#真机边界)仅适用于已配对的 6T。禁止在其他机型上复用其镜像、配对资料或恢复步骤。本研究任务不授权任何真机操作、无线试验或持久修改。
