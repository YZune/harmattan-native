# Harmattan Native

[English](README.md) · [一加 6T 构建与操作指南](ports/fajita/README.zh-CN.md) · [原始介质](docs/guest-inputs.zh-CN.md) · [项目声明](NOTICE)

在**一加 6T（fajita）**上运行诺基亚 N9 的 Harmattan PR1.3 应用。SDM845 Linux 内核通过 ARM 兼容模式直接执行原版 32 位程序。显示和输入桥接程序将 480 × 854 的桌面接入手机屏幕和触控设备。仓库可独立构建，无需 QEMU。

当前版本在已解锁、已配对的测试机上临时启动，提供 Home 桌面、计算器、备忘、时钟、日历和中英文键盘。每轮约两分钟，数据只保留在内存中。通话、联网、音频、相机、GPU 加速和持久存储尚未适配。临时启动仍有失败或影响引导元数据的风险，使用真机前请阅读[真机边界](ports/fajita/README.zh-CN.md)。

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
