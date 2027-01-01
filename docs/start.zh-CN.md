# 第一次运行 Harmattan

[English](start.md) · [可复制给 Agent 的一句话](../README.zh-CN.md#用-agent-快速开始) · [手动构建](build-from-scratch.zh-CN.md) · [真机边界](../ports/fajita/README.zh-CN.md#真机边界)

## 先准备好手机和电脑

- **真机运行**需要 Apple Silicon Mac、Apple Clang 21 命令行工具、可传数据的 USB 线和已解锁、有恢复手段的一加 6T（fajita）测试机。先备份，充足电，核实机型。临时启动也可能影响引导元数据。只连接这一台手机。不要为试用而让 Agent 解锁、刷机或切槽。
- **仅构建**也支持 Linux arm64。Linux x86_64 有锁定的 LLVM 工具包；[仅内核构建和主机测试](../STATUS.zh-CN.md#linux-x86_64-主机验证)已验证，完整桌面尚未对比。USB 接收器依赖 macOS。首次构建建议预留约 20 GiB，另计原始介质、Python 包和 Rust。详见[空间规划](build-from-scratch.zh-CN.md#估算磁盘与内存用量)。
- 在仓库根目录运行。macOS 缺少系统依赖时需有 [Homebrew](https://brew.sh/zh-cn/)。Ubuntu 24.04 使用 apt。系统要求授权时，只在本机完成。已有环境可用 Python 3.12 或更高版本。
- 使用你有权使用的[原始介质](guest-inputs.zh-CN.md)。将两份文件按原名放入 `downloads/guest-media/`，或设置 `GUEST_INPUTS`。若你明确允许下载，可在构建或运行命令末尾追加 `--fetch-media`。脚本只下载缺失文件，按[介质锁](guest-media.json)核对大小和 SHA-256 后保存到本机。不会执行 SDK 安装程序。

## 只选一条命令

| 目的 | 命令 |
| --- | --- |
| 只看资源、缺少的包和文件名，不联网、不访问手机 | `sh start` |
| 在本地构建和核验，不访问手机 | `sh start build --setup` |
| 构建并在一加 6T 上临时启动一次 | `sh start run --setup` |

`--setup` 允许安装缺少的主机工具、准备私有 Python 环境和 Rust 目标库，并通过 HTTPS 下载缺失的[公开构建输入](guest-inputs.zh-CN.md#按构建模式准备输入)。需要时会安装 fastboot。已备齐工具和缓存可去掉 `--setup`。手机始终使用离线配置。下载与编译可能很久，保持前台进程运行，同一轮只执行一次。

## 选择下载来源

默认使用上游地址。中国大陆网络可加 `--china` 优先使用[镜像清单](mirrors.json)。命令不会根据语言或 IP 选择地区。需要时还可以指定自己信任的 HTTPS 镜像。

把下例中的示意地址替换为自己的地址，保存到本地的 `downloads/mirrors.json`。只写需要调整的项目。

```json
{
  "llvm": ["https://mirror.example.org/llvm/{file}"],
  "sdk": ["https://mirror.example.org/qt/{file}"]
}
```

```sh
export HARMATTAN_MIRRORS="$PWD/downloads/mirrors.json"
sh start sources
```

核对清单后，在同一终端执行构建或启动命令。键名可用 `firmware`、`sdk` 或[公开输入分组](../scripts/dependencies.py)中的来源名。`{file}` 代表原包文件名，`{path}` 保留来源目录下的相对路径。也可直接写完整的 HTTPS 文件地址。禁止在地址中放账号、密码、查询参数或片段。清单输出含自定义地址，请保存在本机。

同名配置替换预设列表，空数组表示该组只用上游。连接失败时按顺序尝试，最后用原站。摘要不符立即停止。镜像不能修改输入版本、摘要或介质授权。已有的 `PIP_INDEX_URL`、`RUSTUP_DIST_SERVER`、`RUSTUP_UPDATE_ROOT`、`HOMEBREW_API_DOMAIN` 和 `HOMEBREW_BOTTLE_DOMAIN` 优先。

## 中国大陆网络和离线文件

在中国大陆，可执行 `sh start run --setup --china --fetch-media`。已有两份介质时省去 `--fetch-media`。无需修改系统软件源。下载站的可达性随网络和时间变化。

| 可能卡住的下载 | 怎么处理 |
| --- | --- |
| Internet Archive 上的 [N9 PR1.3 固件](https://archive.org/details/RM696)和 [Qt SDK 1.1.2](https://archive.org/details/nokia-qt-sdk-1.1.2)，共约 3.16 GB | 优先准备。没有配置国内镜像。将获准使用的两份原件放入 `downloads/guest-media/`。 |
| LLVM 22.1.8（Mac 约 1.48 GB） | `--china` 优先从[兰州大学](https://mirror.lzu.edu.cn/hpc/llvm-project/llvmorg-22.1.8/)下载 Mac ARM64、Linux ARM64 或 Linux x64 包，保留 GitHub 原站。 |
| GitHub 上的 [glslang 11.0.0](https://github.com/KhronosGroup/glslang/tree/11.0.0) 和 GitLab 上的 [SDM845 内核基线](https://gitlab.com/sdm845-mainline/linux/-/tree/3910829c2102a2067abc65767164961aeed2d016) | 连接可能中断。`sdm845-7.3.7-r0` 标签可以移动，[Linux 7.3.9 指南](../ports/fajita/linux739.zh-CN.md#离线复现)给出按锁定提交重建归档的方法。可提前把原包放入 `downloads/public/`。 |
| Buildroot 的 musl、Debian 归档的两个解码包、Mesa 和两个 X.Org 源码包 | 仍从各自原站下载。若原站不可用，也可放入 `downloads/public/`。 |
| Mac 缺少 fastboot 时需要 Google 的 [Android SDK 平台工具](https://developer.android.google.cn/tools/releases/platform-tools?hl=zh-cn) | Homebrew 镜像未覆盖该安装包。可使用已有的安装版本，或将 `FASTBOOT` 指向可信的可执行文件。 |

- `sh start network --china --direct` 忽略环境变量及系统代理，抽测首选来源和预设软件源，不安装软件、不访问手机。去掉 `--direct` 沿用网络设置。此选项只用于抽测。两份介质只发 HEAD 请求，其他站点只读开头。Alpine 和 postmarketOS 各抽一份。最后一行 `NETWORK` 中的 `unavailable` 列出失败项。重定向、限速或服务器拒绝 HEAD 都可能影响结果。抽测通过不保证大文件能下载完。去掉 `--china` 可检查默认来源。
- `sh start sources --china` 离线列出每份原件和公开构建文件的 SHA-256、存放路径和下载地址。按列出的文件名保存原包，不解压、不改版本。例如 glslang 应保存为 `downloads/public/glslang-11.0.0.tar.gz`。脚本先找本地文件和缓存，再下载缺项。遇到摘要不符就停止。
- `--china` 仅对本次命令生效。公开构建文件中，[清华](https://mirrors.tuna.tsinghua.edu.cn/help/alpine/)提供 Alpine 和 GNU Make，[中科大](https://mirrors.ustc.edu.cn/)提供 postmarketOS 和内核增量补丁。连接镜像失败时尝试原站，仍按同一摘要校验。主机工具使用[清华 PyPI](https://mirrors.tuna.tsinghua.edu.cn/help/pypi/)、[中科大 Rust](https://mirrors.ustc.edu.cn/help/rust-static.html) 和 [Homebrew](https://mirrors.ustc.edu.cn/help/homebrew-bottles.html) 镜像，由各自的包管理器校验。apt 沿用系统配置。

## 手机上的三分钟

1. 在已解锁的 6T 上进入引导菜单（fastboot）。关机后同时按住音量加、音量减和电源键，参见 [LineageOS 的 6T 按键说明](https://lineageos.github.io/lineage_wiki/devices/fajita/variant1/#special-boot-modes)。已在常驻 Harmattan 桌面时，退出 Mac 助手，在手机「电源管理」中选择「进入 fastboot」并确认。接上 USB，遇到 Mac 配件授权弹窗时确认连接的是自己的测试机。
2. 首次配对时，在 Mac 弹窗中输入从手机上独立核对的序列号。不要发给 Agent。核对当前槽和 A/B 状态，确认后才会启动。无法核实机型或状态时取消。下次运行自动核对这份本地记录，状态变化时停止。
3. 启动后可左右滑动 Home，点开记事本，再从屏幕边缘向内滑返回。保持 USB 连接，让 180 秒会话自然结束。提前关机可能导致时长核验失败。回到 fastboot 后，等待电脑完成最后核验。

## 看最后一行

| 结果 | 下一步 |
| --- | --- |
| `PLAN` | 仅列出计划。确认所需的构建或运行命令。 |
| `NEED_HOST` 或 `UNSUPPORTED` | 检查主机和 Python 版本。Linux 只能在这里构建镜像。 |
| `NEED_MEDIA` | 按列出的文件名补齐介质，或在有明确授权时使用 `--fetch-media`。 |
| `BUSY` | 等待正在运行的命令，不要启动第二份。 |
| `STOP` | 根据最后一步检查本机环境、磁盘或[原始输入](faq.zh-CN.md)。保留失败记录和原锁。 |
| `IMAGE_VERIFIED` | 镜像、原版文件和着色器核验通过。未访问手机。 |
| `DEVICE_STOP` | 停止操作。检查手机和本机记录，禁止自动重试、重配或修改槽位。 |
| `RAM_VERIFIED` | 真机桌面回传、硬件检查和配对返回通过。屏幕是否可见、触控和声音需本人确认。 |

没有最终结果时不能宣布成功。Agent 收到进程编号时应等待原进程。若进程中断，先检查本机记录和手机，保留已发出的请求。

## 再次运行和私有记录

工作目录默认为 `extracted/quickstart/`。每次新建 `run-*/`，镜像在其中的 `image/desktop/`，真机回传在 `image/desktop/status/`。保留首次成功构建供后续核验和复用。每轮重新生成镜像、核对摘要并单独绑定设备。保留工作目录中的共享镜像库 `.harmattan-images/` 和每轮的 `image-set.json`。下载缓存默认为 `extracted/fajita-cache/`。工作目录、介质、配对、日志与回传[仅限本机](../LEGAL.zh-CN.md)，不要上传。

离线 RAM 桌面默认由[原版 Upstart](../ports/fajita/upstart.zh-CN.md)启动，按已完成首启设置的状态运行。蓝牙服务使用 Linux 7.3.9 的协议模块，蓝牙控制器、基带和 WLAN 保持关闭。复用旧内核包时，若同级没有 `bluetooth/`，首次构建会用锁定的源码重新生成模块并缓存到工作目录的 `bluetooth-739/`。也可设置 `HARMATTAN_BT_739` 指向已导出的模块目录。

非默认配置可用绝对路径设置 `HARMATTAN_WORKSPACE`（新建的私有目录，路径用英文字母、数字、点、斜杠、下划线和连字符）和 `HARMATTAN_INPUT_CACHE`。已有[分步构建](build-from-scratch.zh-CN.md#使用统一入口构建)可用 `HARMATTAN_TOOLS`、`HARMATTAN_LINUX_739`、`HARMATTAN_REUSE_FROM` 分别指向工具目录、离线内核 bundle 和首次桌面目录。已配对的维护者可将 `HARMATTAN_PAIRING` 指向同机的可信私有配对文件，仅沿用机型、序列号摘要、面板标识和双槽状态。旧镜像及无线授权不会沿用。
