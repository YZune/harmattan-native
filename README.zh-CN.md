# Harmattan Native

[English](README.md) · [一加 6T 构建与操作指南](ports/fajita/README.zh-CN.md) · [原始介质](docs/guest-inputs.zh-CN.md) · [项目声明](NOTICE)

在**一加 6T（fajita）**上运行诺基亚 N9 的 Harmattan PR1.3 应用。SDM845 Linux 内核通过 ARM 兼容模式直接执行原版 32 位程序。显示和输入桥接程序将 480 × 854 的桌面接入手机屏幕和触控设备。仓库可独立构建，无需 QEMU。

默认版本在已解锁、已配对的测试机上临时启动，提供 Home 桌面、计算器、备忘、时钟、日历和中英文键盘。基础版每轮约两分钟。可选的 [6T 硬件增强版](ports/fajita/hardware.zh-CN.md)支持 Adreno 630 异步缩放和窗口合成、扬声器播放、亮度和音量控制。增强版每轮可设置为 2 至 30 分钟。体验完整度最高的是离线 [N9 桌面版](ports/fajita/desktop.zh-CN.md)，其中增加了由 GPU 缩放的任务卡片预览、通讯录、多媒体资料、音乐、用户指南、状态菜单、本地事件卡片以及[原版设置和滑动锁屏](ports/fajita/retail-ui.zh-CN.md)。

体验原版窗口过渡时，可在配对的离线桌面版中选用 [N9 原版 mcompositor](ports/fajita/mcompositor.zh-CN.md)。诺基亚 Swipe 扩展直接在 6T 上运行。独立的动作回放通过活动显示缓冲核对侧向进场、桌面横滑、任务按钮和菜单收起。

另有[常驻桌面版](ports/fajita/resident.zh-CN.md)，沿用 A 引导链，从 `boot_a` 启动并只读加载 `system_b` 中经校验的扩展包。「电源管理」提供关机、重启和进入 fastboot。安装将覆盖原系统的部分内容，须经明确授权、备份校验、恢复演练和人工验收。安装后没有会话时限，用户数据仍只在内存中保留。

离线桌面可选用 `--performance` 开启[硬件性能监测](ports/fajita/desktop.zh-CN.md#硬件性能监测)，记录各核 CPU 负载、显示桥 GPU 时间、内存和电池读数。改用 `--threads` 还会记录进程和线程 CPU 占用及调度等待。验收后可导出离线交互图表、CSV 和 JSON。

数据只保留在内存中。通话、相机、持久存储和系统休眠尚未适配。临时启动仍有失败或影响引导元数据的风险，使用真机前请阅读[真机边界](ports/fajita/README.zh-CN.md)。**常规 Wi-Fi 版和旧扫描版仍禁止真机启动。** [驱动测试](ports/fajita/hardware.zh-CN.md#手动加载-wlan-驱动)保持接口关闭。独立的[单次被动扫描](ports/fajita/hardware.zh-CN.md#单次被动扫描)需先通过驱动验收并在手机端确认。[手动连接热点](ports/fajita/hardware.zh-CN.md#手动连接热点)首次需通过扫描验收，同版复测可使用上次成功连接的记录。每轮可能启动基带的测试都要重新预检。此前三次 RAM 会话在基带启动后进入 Qualcomm CrashDump Mode。[第三次](ports/fajita/hardware.zh-CN.md#被动扫描测试失败)发生在 WLAN 模块加载后。默认使用纯离线版。独立的 USB 以太网实验版不需要基带，目前只做过主机测试。早期[独立启动候选方案](ports/fajita/rom.zh-CN.md)包括带原版时钟的单镜像和另带日历的双文件版，都未安装或实测从手机分区启动。

## 离线检查源码

在仓库根目录使用 Python 3.12 或更高版本及本机 C 编译器运行以下命令。无需固件、SDK、USB 连接或图形会话。

```sh
python3 -B -m unittest discover -s ports/fajita/tests -p 'test_*.py' -v
python3 -B scripts/check-public-tree.py
```

构建时先[核对输入](docs/guest-inputs.zh-CN.md)，再按[适配指南](ports/fajita/README.zh-CN.md)操作。指南说明了面板驱动的固定版本、可选 X11 测试、镜像验证、设备配对与实测范围。配对启动器默认只做离线校验。

## 目录

| 路径 | 用途 |
| --- | --- |
| [ports/fajita](ports/fajita/README.zh-CN.md) | 启动镜像、内核模块、运行时桥接、USB 状态回传和测试 |
| [common/armel](common/armel/start-armel-libc.S) | ARM 启动代码和只读备忘诊断程序 |
| [docs/guest-media.json](docs/guest-media.json) 与 [ports/fajita/inputs.json](ports/fajita/inputs.json) | 原始介质和构建依赖的校验信息 |
| `downloads/`、`extracted/`、`local/`、`artifacts/` | Git 忽略的私有输入、构建目录、配对数据和本地报告 |

Git 只收录源码和元数据。分享修改前请阅读[项目声明](NOTICE)与[许可证](LICENSE)。原版应用和固件单独保管。
