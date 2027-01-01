# 构建和测试常见问题

[English](faq.md) · [从零构建](build-from-scratch.zh-CN.md) · [主机测试](development.zh-CN.md) · [报告问题](../CONTRIBUTING.zh-CN.md)

## 没有 N9 或 6T，也能参与吗？

可以。先跑[快速入门](../README.zh-CN.md#离线检查源码)，或选一项[主机任务](../ROADMAP.zh-CN.md)。装好额外工具后，还可以运行公开套件、ARM 交叉编译和合成 X11 测试，均无需手机或固件。

## 主机检查为什么失败？

| 症状 | 检查方法 |
| --- | --- |
| 无法导入 `itertools.batched` | 检查运行那条命令的解释器。使用 `python3.12` 或更高版本。严格公开套件使用支持 `compression.zstd` 的 `python3.14`。 |
| 意外跳过或缺少预期跳过项 | 对照[预期跳过项](development.zh-CN.md#完整主机测试)的名称和原因。用 Python 3.14 运行 `scripts/doctor.py host` 并补足依赖。公开测试脚本会清除本进程的私有介质变量。 |
| Rust 目标找不到 `std` | 用 Python 3.14 运行 `scripts/doctor.py graphics`。检查 `FAJITA_RUSTC` 选中的编译器，给该编译器安装对应目标库。 |
| 缺少 `ld.lld` 或 `pkg-config` 模块 | 在当前 shell 核对 `PATH` 和 `PKG_CONFIG_PATH`。X11 环境可运行 `python3.12 -B scripts/doctor.py x11` 检查。窗口测试会自行启动 Xvfb。 |
| 锁定 LLVM 工具缺少 `libxml2.so.2` 或 `libicuuc.so.74` | 对失败的工具运行 `ldd`，用兼容的本地软件包提供缺少的 soname（Ubuntu 24.04 自带这些库）。不要替换锁定的 LLVM 归档。部分构建会清理 `LD_LIBRARY_PATH`，必要时为 `ld.lld` 提供本地包装脚本。 |
| 较新的 Linux 主机在构建内核时报告 `unexpected 7.3.9 kernel configuration` | Kconfig 探测使用 Kbuild 在工具输出目录的 `llvm/bin`（手动构建时为 `LLVM_BIN`），再在 `/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin` 中查找到的 `openssl` 可执行文件运行 `openssl list -key-managers`，不使用交互 shell 的 `PATH`。OpenSSL 3.5 或更高版本会报告 ML-DSA 并加入 `CONFIG_OPENSSL_SUPPORTS_ML_DSA`，而锁定配置中没有该项；LibreSSL 或较旧的 OpenSSL 不会。必要时请在该目录提供低于 3.5 的 `openssl` 可执行文件。用于构建主机工具的 OpenSSL 开发头文件和库与这个探测分开。不要修改配置锁。 |
| Mesa 无法解析 `%code requires` | 在构建终端运行 `bison --version`。macOS 自带的 Bison 2.3 无法通过这项检查。激活带 Bison 3.8.2 的[构建环境](build-from-scratch.zh-CN.md#使用统一入口构建)，重新执行桌面构建前检查。 |
| Xorg 需要 `pciaccess.h` 或 `pixman.h` | 运行 `prepare offline`。它会核对本地头文件，或从锁定的 libpciaccess 和 Pixman 归档中提取。Mesa 输入也应使用同一模式。 |
| 源码检查读到旧内容 | 在 Git 仓库中，检查器读取索引。先看 `git diff` 和 `git diff --cached`，再暂存预期文件。若用源码归档，改在没有生成物的全新导出目录中复验。 |
| `shell examples differ` | 对照中英文示例中的命令，包括选项顺序。整行 shell 注释可分别翻译。 |

## 找不到旧包或摘要不一致怎么办？

运行 `python3.12 -B scripts/fajita.py prepare offline`，列出[当前模式的 Linux 包](guest-inputs.zh-CN.md#按构建模式准备输入)、SHA-256 和上游链接。默认离线，只有指定 `--fetch` 才会联网。本地镜像优先于按摘要保存的缓存。即使缓存中有正确副本，本地文件摘要不符时也会停止。

`sdm845-mainline` 的 GitLab 标签可以移动。若内核归档摘要不符，按 [Linux 7.3.9 指南](../ports/fajita/linux739.zh-CN.md#离线复现)从提交 `3910829c2102a2067abc65767164961aeed2d016` 重建 `linux-sdm845-7.3.7-r0.tar.gz`，保留原锁。

核对[本地搜索顺序](guest-inputs.zh-CN.md#核对本地输入)。即使目录索引已更新，也可按准确文件名核对原镜像站。保留原锁，找不到匹配版本就停止构建。只报告公开包名和预期版本，切勿附带私有介质或二进制缓存。

## 应使用哪一种内核？

- 首次离线构建选择 `--offline`，核对 `bundle-offline`，并用配套内核导出 `--bluetooth --overlay`。若 `LLVM_BIN` 检查失败，对照 `clang --version` 与 `fajita.config` 中的 `CONFIG_CC_VERSION_TEXT`，使用同一份上游 22.1.8 发行包中的 LLVM 和 LLD。
- 日常 RAM 版使用 `--wcn-739 --wcn-settings --rmnet --bluetooth --overlay`，新常驻版省略 `--overlay`，均对应内核清单组 `bundle-daily`。仅用 `--wcn-739` 的独立诊断内核对应 `bundle-diagnostic`。三个目录分开保存。详见[无线限制](../ports/fajita/hardware.zh-CN.md)。
- 若 Kbuild 拒绝路径，另建仅含 ASCII 字母、数字、下划线、点、斜杠和连字符的绝对输出路径。保留之前的目录。

## 无卡时需要另做日常镜像吗？

直接使用[同一个日常镜像](../ports/fajita/hardware.zh-CN.md#日常-ram-联网)。基带仍在搜网时，ICD2 就可以启动。无卡、锁卡或网络不受支持时都无需更换镜像。这些情况目前只做了软件测试。需要关闭无线设备时，请用[离线体验](start.zh-CN.md)。日常 RAM 版缺少 RMNET、蓝牙或 OverlayFS 模块会导致构建失败，请核对 `bundle/` 同级的[内核导出文件](guest-inputs.zh-CN.md#核对本地输入)。

## 镜像通过验证就能确认手机可用吗？

`INIT_DONE` 记录原版启动任务已完成。[12 月 30 日的有卡实测](../STATUS.zh-CN.md#12-月-30-日统一日常版)已收到该事件，静置时只记录到 3 次合成器交换。交互验收至少需要 10 次。只有 `RAM_VERIFIED` 才能确认配对会话通过完整检查。

镜像验证覆盖本地内容和结构。各配置的实测范围见[支持情况](../STATUS.zh-CN.md)。配对设备状态异常时，停止操作并在本机保留记录，不重试、不切槽。参阅[真机边界](../ports/fajita/README.zh-CN.md#真机边界)和[私下报告流程](../SECURITY.zh-CN.md)。
