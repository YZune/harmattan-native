# 主机开发指南

[English](development.md) · [源码地图](architecture.zh-CN.md) · [参与贡献](../CONTRIBUTING.zh-CN.md) · [从零构建](build-from-scratch.zh-CN.md) · [常见问题](faq.zh-CN.md)

在仓库根目录操作。首页的[前两组测试](../README.zh-CN.md#离线检查源码)只需要 Git 和 Python 3.12 以上版本，无需 N9 介质、图形会话或真机连接。[环境自检](../scripts/doctor.py)只报告缺失的依赖，不打印配置路径，也不安装工具。`quick` 模式还会检查 Python 的 `lzma` 和 `zlib` 模块。

## 完整主机测试

为覆盖全部测试，请使用支持 `compression.zstd` 和 SQLite 序列化的 Python 3.14。使用 Python 3.12 或 3.13 直接运行 `unittest` 会跳过 Zstandard 用例，这会导致公开检查失败。参考环境为 macOS arm64。在 Linux 主机遇到兼容性问题时，请一并报告编译器和发行版版本。Linux x86_64 上的[验证记录](../STATUS.zh-CN.md#linux-x86_64-主机验证)收录了 Ubuntu 26.10 上的运行结果。

| 依赖 | 用途 |
| --- | --- |
| 主机 C 和 C++ 编译器（`cc`、`c++`）、支持 2024 edition 的 Rust 及其主机标准库 | 本机辅助程序、图形模型与 C ABI 测试。参考版本为 Rust 1.100.1。可用 `FAJITA_RUSTC` 指定已有编译器。 |
| `clang`、`ld.lld`、`xz`、主机 zlib 和 liblzma | 构建缓存、并行压缩和常驻版 XZ 解码测试。 |
| `pkg-config`、GLib 开发文件、libcurl ≥ 7.85 | 触摸、助手和 WLAN 套接字回调测试。 |
| `e2fsprogs`（`mke2fs`、`debugfs`、`e2fsck`、`resize2fs`、`e2image`、`dumpe2fs`） | 六项测试使用合成 ext4 镜像核验精简过程和 inode 时间戳。公开 CI 必须运行这六项测试。 |
| `cpio` | 主机测试中的 initramfs 核验。 |
| Git | 临时索引测试和暂存文件检查。 |

确保能从 `PATH` 找到 `ld.lld` 和 e2fsprogs 工具。在使用 Homebrew 的 macOS 上，按 CI 的搜索顺序配置路径，避免优先用到其他版本的 `mke2fs`。

```sh
brew install lld e2fsprogs
export PATH="$(brew --prefix lld)/bin:$(brew --prefix e2fsprogs)/sbin:$PATH"
```

```sh
python3.14 -B scripts/doctor.py host
python3.14 -B scripts/check-host.py
python3.14 -B scripts/check-public-tree.py
```

测试会在 `TMPDIR` 下生成镜像夹具。空间检查会保留 8 GiB，夹具本身还需要额外空间，因此请在该卷上至少预留 10 GiB 可用空间。如果 `/tmp` 是较小的 tmpfs，请通过受管临时目录运行：

```sh
python3.14 -B scripts/scratch.py run -- python3.14 -B scripts/check-host.py
```

[公开测试脚本](../scripts/check-host.py)在查找用例前清除本进程的 `HARMATTAN_TEST_ROOTFS` 和 `HARMATTAN_DEBUGFS`。以下 13 项测试必须各按指定原因跳过一次。任何其他跳过、测试失败或报错都会使检查失败。

- [游戏](../ports/fajita/tests/test_angrybirds.py)的 `test_real_ext4_selection_install_and_verify`。
- [WLAN 设置](../ports/fajita/tests/test_wcn_settings.py)的 `test_real_ext4_selection` 和 `test_status_asset_matches_every_pixel`。
- [Upstart](../ports/fajita/tests/test_upstart.py) 的 `test_retail_first_use_jobs`、`test_retail_wireless_group` 和 `test_retail_job_graph`。
- [排除规则](../ports/fajita/tests/test_exclusions.py)的 `test_stock_optional_program_checks_and_backup_state`、`test_original_console_counter_and_conditional_jobs` 和 `test_original_completion_requires_the_real_late_boot_id_and_counts_it_once`。
- [Overlay 启动](../ports/fajita/tests/test_overlay_boot.py)的 `test_qt_client_mounts_and_permissions_against_retail`。
- [Overlay 挂载](../ports/fajita/tests/test_overlay_mounts.py)的 `test_original_mountpoints`。
- [Overlay 策略](../ports/fajita/tests/test_pr13_layer.py)的 `test_policy_lock_keeps_both_original_programs_and_activation_declarations` 和 `test_daily_policy_binds_original_radio_jobs_and_adapters`。

要在本地补测，将 `HARMATTAN_TEST_ROOTFS` 指向已核验的 [PR1.3 ext4](guest-inputs.zh-CN.md)，将 `HARMATTAN_DEBUGFS` 指向可信的可执行文件，并将 `llvm-readelf` 所在目录加入 `PATH`。启动计数测试还需要 `/bin/bash` 和 `md5sum`。先核对输入摘要，再直接运行完整套件。私有路径和输入不得进入共享自动化环境。

```sh
python3.14 -B scripts/doctor.py media
python3.14 -B -m unittest discover -s ports/fajita/tests -p 'test_*.py' -v
python3.14 -B scripts/check-public-tree.py
```

## 调试结束后清理

用 [scratch.py](../scripts/scratch.py) 运行前台测试，多步调试可以封装成一个脚本。命令通过 `$HARMATTAN_SCRATCH` 获得独立的私有目录，`TMPDIR`、`TEMP` 和 `TMP` 也指向这里。默认位置在仓库根目录，用 `run --parent DIR -- COMMAND` 可选择其他卷上的已有目录。父目录和当前工作目录都会保留。

```sh
python3.12 -B scripts/scratch.py run -- sh -ec '
  git archive HEAD > "$HARMATTAN_SCRATCH/source.tar"
  tar -tf "$HARMATTAN_SCRATCH/source.tar" >/dev/null
'
python3.12 -B scripts/scratch.py check
```

这里**只放可以丢弃的文件**，例如虚拟机临时盘、重复的离线构建和单次缓存。命令退出时会删除整个临时目录，测试失败或中断时也会清理。前台进程应等所有工作进程退出。返回前关闭虚拟机，导出并核对日志，卸载测试卷。不要让进程脱离会话在后台运行。需保留的文件直接写到独立的私有目录，包括日志、成功与失败的采集记录及对应镜像和负载、配对资料、备份和原始输入。遵循[证据保留规则](../ports/fajita/README.zh-CN.md#分级验证与证据复用)。

[主机会话管理器](../tools/host/host_work.py)区分四类文件。

| 类别 | 存放位置 | 结束后 |
| --- | --- | --- |
| 临时文件 | 已登记的临时目录 | 等前台任务退出后删除。 |
| 可重建产物 | 独立的私有构建缓存 | 复用校验通过的对象。单次缓存放在临时目录。 |
| 真机证据 | 每次新建的私有运行目录 | 即使失败也一起保留基础镜像、负载、清单、票据、报告和采集。 |
| 保护材料 | 独立的持久存储 | 原始输入、配对资料、密钥、助手构建和分区备份都不参与自动清理。 |

配对启动器、采集器、备份与常驻工具会拒绝临时路径和指向临时路径的符号链接。清理时发现已知的采集、请求、密钥或备份标记也会停止。其他格式可在目录中放置 `.harmattan-keep` 阻止清理。先将**整轮材料**移至私有持久目录，核对完整性后再清理。仅凭文件名无法识别所有重要文件。

只读的 `check` 和 Git 暂存区检查发现遗留登记都会失败。崩溃或断电后，执行 `python3.12 -B scripts/scratch.py clean` 从内到外回收已登记的临时目录。下次启动受管任务前也会自动回收。仍在运行的会话会跳过。遇到目录被替换、测试卷仍挂载或留档文件冲突时会停止清理。查明原因、解决冲突后，再运行 `clean` 和 `check`。不要手工清空私有登记目录 `.harmattan-tmp`。清理不会扫描历史工作区或删除无关文件。

用[批次管理器](../ports/fajita/gles.zh-CN.md#管理批量回放空间)运行已有的前台脚本。它只能清理脚本实际写入受管目录的文件。写死输出路径的存档脚本或内置旧版启动器仍按原有方式运行。保留锁定的历史快照，新任务使用当前工具。单独使用 `clock_image.py --out` 时，路径必须位于仍在运行的 `scratch.py run` 或批次临时目录中。创建和检查都在同一命令里完成。历史驱动和实时基准入口仍只支持离线验证。

若希望当前仓库每次提交都检查清理状态与暂存源码，执行一次 `python3.12 -B scripts/scratch.py install-hook`。它用当前 Python 解释器安装本地提交前钩子，保留已有钩子和 Git 配置。自定义钩子可自行加入 `git diff --cached --check` 和 `python3.12 -B scripts/check-public-tree.py --index`。源码检查会拒绝遗留登记及私有临时目录、镜像库和缓存路径，不会删除文件。

### 登记构建留存理由

只读的 `scratch.py check` 和 Git 暂存区检查会同时扫描 `artifacts/` 和 `local/`，包括旧脚本写入的固定路径。两处总占用超过本仓库上限（初始为 32 GiB），或任一一级条目下未登记的增量达到 64 MiB，检查就会失败。按文件已分配的块计量，同一 inode 只计一次，跳过符号链接和已登记且仍在使用的临时目录。文件系统克隆可能共享数据块，估算值可能高于实际物理占用。

同一任务的所有尝试都放在同一个一级目录下，例如 `local/BATCH/`。每个一级目录累计上限为 12 GiB，重试和失败记录也计入，登记理由不会重置预算。共享镜像库计入总额。扫描时最后统计镜像库，两个根目录中的硬链接只计一次。构建准入还会计入并发预约。`usage` 会列出用量达到上限 80% 的批次。

先检查报告列出的目录，遵循[留存规则](../ports/fajita/README.zh-CN.md#分级验证与证据复用)。将 `BATCH` 替换为核对过的目录，说明保留当前内容的理由。镜像回执不能代替留存理由。

```sh
python3.12 -B scripts/scratch.py usage
python3.12 -B scripts/scratch.py retain artifacts/BATCH --reason "Keep the paired regression and failure evidence"
python3.12 -B scripts/scratch.py check
```

迁移已有工作区时先查看 `usage`。仅在各根目录首次盘点时可以执行 `retain artifacts --reason TEXT` 或 `retain local --reason TEXT`。已有登记理由会保留。旧版工作区在开始新的本地批次前，先核对并一次性登记 `local`。首次盘点时已超出批次上限的历史目录按现有用量封顶。以后按条目登记。私有的 `.harmattan-storage/` 记录目录身份、已分配字节数和理由。新建子目录或在旧目录中增加文件仍会计入增量。需要设置本机固定上限时，在核对后的登记命令中加入 `--limit-gib N`。普通登记不会提高上限。门禁和 `clean` 都不会删除留存产物。

## 复现公开检查

[工作流](../.github/workflows/host.yml)配置了三项任务，均只读仓库，无需私有介质或真机。每项任务都检查 Git 索引。

| 运行环境 | 检查内容 |
| --- | --- |
| Ubuntu、Python 3.12 | 测试快速入门、主机工具、交叉编译辅助程序、输入筛选、构建命令、资源限制和合成固件提取，核对板级文件摘要。生成资源估算、工具链和离线输入清单，不下载归档。 |
| macOS、Python 3.14 | 在全新导出包中运行公开套件，交叉编译 ARM32 EGL、ARM64 GLES 和显示队列，运行扩展图形测试。 |
| Ubuntu、Python 3.12 | 启用 AddressSanitizer 和 UndefinedBehaviorSanitizer 的 [Xvfb 压力测试](../ports/fajita/README.zh-CN.md#验证)。 |

在本地复现 macOS 任务时，安装[两个 Rust 目标库](build-from-scratch.zh-CN.md#4-准备编译器并提取原始文件)，再将 `HEAD` 导出到全新目录。将主机编译器加入 `PATH`，或把 `FAJITA_RUSTC` 设为导出目录外的绝对路径。保持导出目录干净，避免生成文件。最后一步会检查文件类型、本地链接和章节标题，并拒绝私有目录和符号链接。

```sh
python3.14 -B scripts/scratch.py run -- bash -e -o pipefail -c '
  mkdir "$HARMATTAN_SCRATCH/src"
  git archive HEAD | tar -xf - -C "$HARMATTAN_SCRATCH/src"
  cd "$HARMATTAN_SCRATCH/src"
  export PYTHONDONTWRITEBYTECODE=1
  python3.14 -B scripts/doctor.py graphics
  python3.14 -B scripts/check-host.py
  python3.14 -B ports/fajita/check_gles.py --extended
  python3.14 -B scripts/check-public-tree.py
'
python3.14 -B scripts/check-public-tree.py --index
```

## 预览项目介绍页

用浏览器打开 [docs/index.html](index.html) 即可预览，无需构建或加载外部资源。默认跟随浏览器语言，地址末尾加 `?lang=en` 或 `?lang=zh-CN` 可指定语言。在电脑和手机宽度下分别查看两种语言，滑动切换[三张实拍图](photos/README.zh-CN.md)，核对选中的按钮和说明是否与照片一致。

合入后如需发布，在 [GitHub Pages 设置](https://docs.github.com/zh/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)中选择 **Deploy from a branch**，指定 `main` 分支和 `/docs` 目录。该目录中纳入 Git 的文件都会发布。页面资源使用相对路径，以便从仓库子路径访问。

## 选择专项检查

```sh
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_drive.py' -v
python3.12 -B ports/fajita/check_gles.py --plan-739 targeted --impact phone
python3.12 -B ports/fajita/acceptance.py plan --stage targeted --impact phone
```

将 `test_drive.py` 换为相关的[测试模块](architecture.zh-CN.md#如何定位修改点)。后两条命令只列出建议场景、启动方式、预计用时和空间预算，不接触手机。按[影响范围](pr13-port-plan.zh-CN.md#每次改动如何验收)补齐检查。定位失败时，先用 `--only` [离线复核](../ports/fajita/gles.zh-CN.md#专项验收)对应轮次，再决定是否需要重新启动。

里程碑验收期间保持候选不变。可在另一棵 Git 工作树中继续下一项的依赖审计或测试设计。单独核对冻结的文件、本地修改、工具和输入，新检出的工作树不包含未提交变更。两处共享存储预算，手机只留一个前台会话，资源紧张时串行构建。无法隔离时只做不修改冻结源码的阅读工作。

[扩展图形测试](../ports/fajita/gles.zh-CN.md#日常修改与检查)另需 Rust 的 `aarch64-unknown-linux-musl` 和 `armv7-unknown-linux-gnueabihf` 目标库。用 `python3.14 -B scripts/doctor.py graphics` 检查这两个目标库。[X11 压力测试](../ports/fajita/README.zh-CN.md#验证)另有依赖。

### Linux USB 串口选择样例

```sh
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_start.py' -k LinuxUSBSelection -v
```

[测试样例](../ports/fajita/tests/test_start.py)把查找串口和打开串口分开。先将每个 `tty` 归到所属的 USB 设备，再核对父设备的厂商 ID、产品 ID、产品名和序列号。无论枚举顺序如何，只有 `ttyStatus` 属于目标设备。父设备不符或目标设备没有串口子设备时，即使其他设备有串口，也不返回任何端口。匹配到两个不同端口时，和[接收器](../ports/fajita/receiver.py)一样，必须停止选择。

样例中的标识全部虚构。测试不读取 sysfs，也不打开串口。macOS 平台限制、配对、双槽检查和启动流程均保持不变。

## 检查构建工具

按[统一入口指南](build-from-scratch.zh-CN.md#使用统一入口构建)准备本地工具后，可用 `scripts/fajita.py doctor` 加上 `--tools` 和 `--inputs` 选择工作目录，下方独立检查仍支持环境变量。桌面检查会让 Bison 解析 Mesa 所需的 `%code requires` 语法。若系统版本过旧，请在构建用的虚拟环境中安装 Bison 3.8.2，并保持该环境激活。

按需运行对应的检查即可。自检只使用本机工具，不改动输入目录。文件另用[输入清单](guest-inputs.zh-CN.md#核对本地输入)核验。

```sh
python3.12 -B scripts/doctor.py kernel
python3.12 -B scripts/doctor.py desktop
python3.12 -B scripts/doctor.py x11
```

- `kernel` 检查主机、`GNUMAKE`、`LLVM_BIN`、LLD、编译工具和 OpenSSL，macOS 还会检查 `LINUX_INPUTS` 中的 musl 源码包。若覆盖 `OPENSSL_PREFIX`，构建内核时也传入 `--openssl "$OPENSSL_PREFIX"`。
- `desktop` 覆盖 Mesa 和打包。先启用 Mesa 的 Python 环境，设置 `LLVM`、`MESA_INPUTS`、`HARMATTAN_ARMEL_CLANG`、`LZO_LIBRARY`，按需配置 `HARMATTAN_DEBUGFS`、`HARMATTAN_LIBDEFLATE` 和 `GLSLANG_VALIDATOR`。检查会在临时目录编译一个极小的着色器。
- `x11` 检查主机 Rust 和 C/C++ 工具、Xvfb 和 X11 开发包。另按[窗口测试](../ports/fajita/README.zh-CN.md#验证)运行压力测试。

## 本地构建

1. 阅读[输入清单](guest-inputs.zh-CN.md)和[分发范围](../LEGAL.zh-CN.md)。运行 `python3.12 -B ports/fajita/collect_packages.py`，再加 `--hardware` 运行一次。两条命令仅列出锁定的 APK 输入，不下载文件。
2. 按[内核复现指南](../ports/fajita/linux739.zh-CN.md#离线复现)准备 SDM845 源码、两个补丁、仓库内 38 份板级源码和主机工具。macOS 还需锁定版本的 ELF 头文件。无需 N9 介质。
3. 构建桌面镜像时，按 [6T 离线构建](../ports/fajita/README.zh-CN.md#离线构建)准备[硬件缓存](../ports/fajita/hardware.zh-CN.md#构建和核对)与 [Mesa 前缀](../ports/fajita/mcompositor.zh-CN.md#准备本地驱动)。使用全新输出目录，并以原版文件系统核验镜像。没有获授权的配对手机时，请止于离线步骤。
4. `downloads/`、`extracted/`、`local/` 和 `artifacts/` 保持私有。主机构建通过后，仍需按影响范围完成[真机验收](../ports/fajita/README.zh-CN.md#分级验证与证据复用)。
