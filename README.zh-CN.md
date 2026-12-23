# Harmattan Native

[English](README.md) · [一加 6T 构建与操作指南](ports/fajita/README.zh-CN.md) · [原始介质](docs/guest-inputs.zh-CN.md) · [支持情况](STATUS.zh-CN.md) · [分发范围](LEGAL.zh-CN.md) · [项目声明](NOTICE)

在**一加 6T（fajita）**上运行诺基亚 N9 的 Harmattan PR1.3 应用。SDM845 Linux 内核通过 ARM 兼容模式直接执行原版 32 位程序。显示和输入桥接程序将 480 × 854 的桌面接入手机屏幕和触控设备。仓库可独立构建，无需 QEMU。

项目只维护一套 [PR1.3 桌面](ports/fajita/desktop.zh-CN.md)，使用原版 Home、应用、[设置和锁屏](ports/fajita/retail-ui.zh-CN.md)，支持中英文输入。已解锁、已配对的一加 6T 可临时启动到 RAM，每轮 2 至 30 分钟。[硬件指南](ports/fajita/hardware.zh-CN.md)介绍 Adreno 630 显示路径、扬声器和设备检查。内核只维护 Linux 7.3.9。其构建不依赖历史 6.16.7 镜像、清单或备份。内核输入与源码出处见 [Linux 7.3.9 指南](ports/fajita/linux739.zh-CN.md#离线复现)，受控恢复规则见[常驻指南](ports/fajita/resident.zh-CN.md#顺序与恢复)。

[Mac 助手](ports/fajita/mac/README.zh-CN.md)通过 USB 管理 MyDocs、导入照片和音乐、投屏并保存原分辨率 PNG 截屏。投屏时可开启鼠标和触控板操控。临时桌面和常驻版都需要配对并在构建时开启 `--companion`。侧栏会提示重启后是否保留 MyDocs。重要文件请在 Mac 上备份。

桌面构建必须提供 [`--mcompositor PREFIX`](ports/fajita/mcompositor.zh-CN.md)。PR1.3 原版合成器和诺基亚 Swipe 扩展负责窗口过渡与边缘手势。显示桥读取已合成画面。缺少经校验的驱动或合成器时，桌面无法启动。动作回放从活动显示缓冲核对应用入场、桌面横滑、任务编辑和菜单收起。

同一桌面可[常驻启动](ports/fajita/resident.zh-CN.md)，沿用 A 引导链，从 `boot_a` 启动并只读加载 `system_b` 中经校验的扩展包。「电源管理」提供关机、重启和进入 fastboot。安装将覆盖原系统的部分内容，须经明确授权、备份校验、恢复演练和人工验收。安装后没有会话时限。可选用 [MyDocs 持久化](ports/fajita/resident.zh-CN.md#mydocs-持久化)保留导入文件。

离线桌面可选用 `--performance` 开启[硬件性能监测](ports/fajita/desktop.zh-CN.md#硬件性能监测)，记录各核 CPU 负载、显示桥 GPU 时间、内存和电池读数。改用 `--threads` 还会记录进程和线程 CPU 占用及调度等待。验收后可导出离线交互图表、CSV 和 JSON。

设置和应用数据库只保留在内存中。通话、相机和系统休眠尚未适配。临时启动仍有失败或影响引导元数据的风险，使用真机前请阅读[真机边界](ports/fajita/README.zh-CN.md)。[日常配对 RAM 桌面](ports/fajita/hardware.zh-CN.md#日常-ram-联网)默认启用 Wi-Fi，构建时加 `--offline` 即可排除基带和 WLAN。命名回放和 Mac 助手临时版保持离线。新[常驻构建](ports/fajita/hardware.zh-CN.md#常驻版联网)包含 WLAN，开机时开关关闭。12 月 22 日安装的版本仍为离线版。旧版 WLAN、扫描、基带和 USB 网络模式继续禁用。历史预检、手机端确认、回执和 CrashDump 观察记录均按历史材料保留。此前三次 RAM 会话在基带启动后进入 Qualcomm CrashDump Mode，[第三次](ports/fajita/hardware.zh-CN.md#被动扫描测试失败)发生在 WLAN 模块加载后。[驱动测试](ports/fajita/hardware.zh-CN.md#手动加载-wlan-驱动)、[单次被动扫描](ports/fajita/hardware.zh-CN.md#单次被动扫描)、[手动连接热点](ports/fajita/hardware.zh-CN.md#手动连接热点)和仅做过主机测试的 USB 以太网实验均仅为历史记录。

## 离线检查源码

在仓库根目录使用 Python 3.12 或更高版本、Git、本机 C 编译器及带主机标准库的 Rust。无需固件、SDK、USB 连接或图形会话。[GLES 日常检查](ports/fajita/gles.zh-CN.md#日常修改与检查)还会交叉编译 ARM64 和 ARMv7 静态库。

```sh
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_*.py' -v
python3.12 -B scripts/check-public-tree.py
```

跳过的测试需单独报告。[构建缓存测试](ports/fajita/tests/test_build_cache.py)会在 `PATH` 中查找 `clang`、`ld.lld` 和 `xz`。[触摸输入](ports/fajita/tests/test_linux739.py)和[助手](ports/fajita/tests/test_companion.py)的 GLib 测试需要 `pkg-config` 和 GLib 开发文件。[恢复模型](ports/fajita/tests/test_rom.py)需要 SQLite 序列化支持。助手的 Zstandard 测试请使用带 `compression.zstd` 的 Python 3.14 或更高版本。

构建时先[核对输入](docs/guest-inputs.zh-CN.md)，再按[适配指南](ports/fajita/README.zh-CN.md)操作。指南说明了面板驱动的固定版本、可选 X11 测试、镜像验证、设备配对与实测范围。配对启动器默认只做离线校验。

## 目录

| 路径 | 用途 |
| --- | --- |
| [ports/fajita](ports/fajita/README.zh-CN.md) | 启动镜像、内核模块、运行时桥接、USB 状态回传和测试 |
| [common/armel](common/armel/start-armel-libc.S) | ARM 启动代码和只读备忘诊断程序 |
| [docs/guest-media.json](docs/guest-media.json) 与 [ports/fajita/inputs.json](ports/fajita/inputs.json) | 原始介质和构建依赖的校验信息 |
| `downloads/`、`extracted/`、`local/`、`artifacts/` | Git 忽略的私有输入、构建目录、配对数据和本地报告 |

Git 只收录源码和元数据。分享修改前请阅读[项目声明](NOTICE)与[许可证](LICENSE)。原版应用和固件单独保管。
