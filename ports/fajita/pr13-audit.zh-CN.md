# 一加 6T 与 Nokia N9 PR1.3 差异审计

[English](pr13-audit.md) · [后续移植方案](../../docs/pr13-port-plan.zh-CN.md) · [原版服务](services.zh-CN.md) · [主机审计程序](audit_pr13.py)

**RAM 审计。** 对于离线、日常或核心回放的 [OverlayFS 镜像](pr13-layer.zh-CN.md)，把锁定原盘与运行时临时挂载前的合并根比较。审计从原盘扣除已登记的游戏目录，按[排除表](../../core/pr13/exclusions.py)核对实包白化清单，再叠加 `pr13-board/`。`coverage-<profile>.tsv` 逐路径区分原版保留、游戏剥离、白化、板级覆盖和新增。`effective-jobs.tsv` 读取合并后的 `/etc/init`，加法镜像仍读取 `etc/board-jobs`。即使板级客户端也从下层读取同一个文件，仍按合并目录中的路径只计一次。

在 `overlay-job-gaps.tsv` 查看必需路径缺失、事件来源丢失和指向不存在任务的启动命令。`summary.json` 的 `overlay_coverage` 按调用方列出首个必需依赖缺口。允许失败的启动、备选条件及 load-launcher 尝试单列。外层监督进程里的字符串可提示板级事件来源，实际发射和服务归属须在手机上核实。D-Bus 引入的策略文件与通配声明只作静态证据。

原版会话总线需核对守护进程参数、两个文件描述符、停止条件与原版 post-start 发布顺序。信号静态检查覆盖主配置中的直接规则。声明匹配后，仍须有运行证据确认发送者与实际使用者。旧版注入的信号观察任务不在原版任务树中。

下列五份样本保留为历史基线。比较启动模式与首启状态，在 `activation-overrides.tsv` 核对服务激活覆盖，在 `association-changes.tsv` 查改写的关联，在 `summary.json` 查各配置缺失的键。

逐键核对默认关联和目标。媒体投影须补齐获准的键，其他项不得丢失或改写。允许其他缺失目标独立补齐。历史总数仅作观察记录。每项例外记录原触发、板级条件、提供方、消费者、原因、适用配置、复查条件与正反例。

验证变更时，选择配置可比、核验过的基线，在同一条命令中加入 `--image before="$BEFORE" --image after="$AFTER" --baseline before`。`defaults-delta.tsv` 逐键列出已补齐与新增的目标缺失、映射删除和增加。只要有新缺口，即使总数不变，也会在保存报告后返回失败。省略基线可并排查看有意不同的配置。

核对核心回放与同一源码的普通离线桌面时，在基线命令中加 `--same-startup`。监督方式、首启分支、无线配置、板级任务及辅助文件、预启动配置、总线激活文件和双总线策略出现差异时也会失败。先看 `startup-delta.tsv` 再判断两份构建能否互相对照。对有意不同的配置省略 `--same-startup`，保留启动差异供分析。运行时归属另验。

### 从默认动作追到提供方

[原版声明](../../core/pr13/action_routes.py)给出 108 个去重键、18 个目标的预期路径。即使镜像缺少入口，`action-routes.tsv` 仍按配置列出方法、显式服务名、XML 接口与插件、会话总线激活候选、程序以及 `first_gap` 和全部 `gaps`。方法前缀不一定是总线名。例如日历有两个总线候选，只有 Calendar 的 XML 声明了对应接口。候选列表不能证明实际接收方。

`projected` 表示已核对该路径上可识别的声明、文件字节、会话策略、以 1000:1000 且无补充组访问文件的模式位和标准目录中的直接 ELF 库。缺项记为 `gap`。原件自身缺失、命令无法解析或候选不唯一时查 `retail_unresolved`，无其他缺口时状态为 `unresolved`。这项检查不模拟目录权限、ACL、动态加载、运行时挂载或应用选路。

带 `--baseline` 时，已通过的路径退回缺失或待判定会写入 `summary.json` 的 `action_regressions` 并返回失败。带 `pr13_media=true` 的镜像必须通过三个媒体入口，含原版关联表、客户端、播放列表提取器、libmagic 数据及相对链接。可加 `--require-media` 把要求扩展至基线以外的所有镜像，含只读层实验。

**[第 15、16 版离线叠加镜像](pr13-layer.zh-CN.md)。** 两版均保留了 67/67 份应用 `.desktop` 文件、125/125 份会话总线和 15/15 份系统总线 `.service` 声明。`defaults.list` 的 108 个默认键和 `mimeinfo.cache` 的 159 个候选键均沿用原版映射，18 个默认目标和 34 个候选目标全部找到。

18 条默认路径中，3 条通过静态核对（`projected`）。14 条待判定（`unresolved`），因为原版会话总线用 `own="*"` 通配授权，超出审计器逐名核对的范围。唯一的 `gap` 是 `showmessage`，它保留了 Telepathy 声明，未沿用旧离线版的窄白名单。叠加镜像明确拒绝 `MessagingIf.sendSMS`。这些文件与策略记录无法证实实际调用、界面表现或消息收发。两版的 `--capture` 复核均失败，`observations` 只记录分项结果，不能据此通过验收。

**第一批媒体接入后的普通离线镜像。** 12 个目标通过静态核对。剩余 6 个目标涉及 12 个键，按下一次验证所需的证据分组。

| 目标 | 键数 | 除入口文件外的发现和下一步 |
|---|---:|---|
| opencontactcardforphonenumber | 4 | 已找到 Contacts 提供方。用合成联系人检查指定号码、复用与返回，分别核查四种触发，禁止真实拨号和发送 |
| showmessage | 1 | 同一个 messaging-ui 程序还需 `com.nokia.Messaging` 的激活文件及持名权限。用本地消息 ID 核对 `MessagingIf.showMessage` |
| videosheetplayerinterface | 4 | 独立的 VideoSheetPlayer 程序和进程内播放后端需另验 |
| morpheus、ovistoreclient | 2 | 缺两个程序，商店另缺激活与权限。区分本地处理和远端可用性 |
| web-search-generic | 1 | 缺入口文件。原版先选声明的浏览器服务，再考虑 Exec |

### 本地号码和指定消息

从[原版声明](../../core/pr13/local_actions.py)和 `action-routes.tsv` 的 `mime_keys`、`app_service`、`rule`、`clients` 复核入口。带 `pr13_local_actions=true` 的构建强制检查两项，加 `--require-local-actions` 可覆盖具名基线以外的所有构建。两项共有 5 个默认键和 9 个候选 MIME 键。额外的两个 WTAI 键、即时消息和 MMS 只出现在候选中。

| 原版入口 | 原版客户端的选路 | 需要区分的证据 |
|---|---|---|
| `opencontactcardforphonenumber` | `lca-tool --string` 识别合成号码。Contacts XML 对应 `ContactsInterface.openContactCardForPhoneNumber` | 已预启动的通讯录属主、服务属主与名片窗口须一致。核对唯一合成记录及画面 |
| `showmessage` | `lca-tool --tracker` 按 `message:<id>` 识别一条合成入站短信，经 `MessagingIf.showMessage` 打开 | 触发前核对未读事件 ID。对照应用名、服务名、窗口和 `groupsUpdatedFull` 或 `groupsUpdated` 的精确会话 ID 与发送者，独立回读同一事件的已读状态 |

[打包](local_actions.py)保留两个隐藏入口和完整 `highlight1.xml`。后者同时声明邮件、HTTP、FTP、Feed、SIP 和 Ovi Music 高亮，未实测的触发类型单列。原件已有 `tracker1.xml` 和通讯录插件。离线版还需原版 `com.nokia.messaging.service`。日常版已含此文件，保持既有总线规则。两个名称都可启动 messaging-ui，只有 `com.nokia.Messaging` 声明 `MessagingIf`。离线会话把该接口的方法限制在根路径的 `showMessage`，同时允许 applifed 在根路径发送不带接口的小写 `ping`。原版总线的接口拒绝规则也会匹配省略接口的调用。保留应用原有的 `MApplicationIf` 和日常版策略，不引入 Telepathy 短信客户端、系统总线发送权限或无线授权。

**查询与激活。** 首次配对诊断中，纯数字打开了原版的未知联系人临时名片。原版通讯录方法先判断前缀，再按号码查找。通过 `--string` 传入固定的合成 `tel:` 文本，确认唯一默认入口后才触发，不派发 URI。补回第二份服务声明还恢复了 `nokia.conf` 中优先级为 2 的信息预启动。交接前后都应检查两个名称由同一进程持有，任何额外派发单列。

**2027 年 1 月 1 日，再接入两个目标。** 源码指纹 `035f4d8e170b` 的 18 个目标中，14 个通过静态检查，仍有 7 个默认键缺少 4 个目标。中文离线、日常 RAM、日常常驻 USB 演练启动包依次为 60,321,792、59,789,312、59,928,576 字节。三份均通过原件核对，没有改写默认键，也没有丢失已能解析的路径。离线启动包只剩 178,208 字节余量。下一批接入前先实测压缩后的启动包与扩展包。

配对离线回放按未读事件 ID 打开含两条消息的会话。此前诊断确认，会话页已显示时该事件仍可能未读。原版收件箱按钮会调用 `GroupModel::markAsReadGroup`。回放沿用 History 的按钮位置与时机，核对更新后的列表，将通知与预启动进程对应，再从 Tracker 读回同一事件，最后清理。本批日常和常驻包仅在主机验证。

**网页搜索。** 五份原版搜索描述都声明了 `com.nokia.browser`，Exec 命令列出的 `/usr/bin/browser` 在零售原件中也不存在。显式声明服务且未指定方法时，原版 libcontentaction 优先选择服务，在 `/org/maemo/m` 上调用 `MApplicationIf.launch`。审计保留 `desktop_exec`，实际检查服务启动 grob 的命令。浏览器会从引擎列表排除通用入口，离线验证还需百度、必应、Google 和 Yandex 四个原版提供方入口及图标。先停在选择页，未验证任何提供方的联网请求。

**视频链接。** 四个 RTSP 和 MMS 流媒体键都选中同一隐藏入口，经 invoker 直接执行。入口文件、videosheetplayer 和样式表共 187,237 字节，未计压缩。24 个直接库依赖均已打包。启用前还需核对启动许可、应用名 `com.nokia.maemo.videosheetplayer` 和进程内的 `mafw_in_process_gst_renderer`。本地 AVI 默认交给 Video Suite。本批还缺 MMS 源及 ASF 解封装插件，共 173,220 字节。候选 RTSP/RTP 插件和库未压缩约 608 KB。这些依赖清单仍不完整。文本与协议分类应和流媒体播放分别验证。

### 启动信号和会话服务激活

按镜像及首启分支查 `handoffs.tsv` 或 `summary.json` 的 `handoffs`。加 `--require-handoffs` 后，除具名基线外，每份镜像的四项都须达到 `projected`，只核对实包文件。`gap` 列出未通过的检查，`legacy` 代表旧启动路径，`partial-upstart` 代表没有首启链的会话，`isolated` 代表未启用 Upstart 的隔离诊断。分别记录这些配置。`--same-startup` 也会比较旧版二进制标记。

| 项目 | 静态核对内容 | 原版客户端样例 |
|---|---|---|
| `session_started` | `xsession/dbus` 写好会话地址后发布 | `timed` |
| `runlevel_switch_done` | `xsession` 发出 USER 会话事件，再以整数发送运行级别 2 | DSME 的 `state.so` |
| `Mapper` | `com.nokia.MServiceFw` 在会话总线上激活 `mservicemapper`，随总线关闭核对退出 | `libcontentaction.so.0` |
| `TrackerStore` | `org.freedesktop.Tracker1` 激活 `tracker-store`。`stopped xsession` 触发 `xsession/tracker-stop` 和 `tracker-control -t` | `tracker-miner-fs` |

逐项核对原版声明、投影命令、信号唯一发布方、会话总线启动前的观察器、仅限 root 的发送权限、会话服务名唯一性、名称持有授权和程序字节。`client_input` 列出预期的原版文件，缺失或改写都会记为缺口。文件存在不能证明客户端已调用服务或收到信号。`manual` 列出 `screen-service` 中的旧信号名、PID 1 中的旧启动日志路径或匹配的板级命令。PID 1 还要用程序路径核对进程身份，单有路径字符串不足以判定手工启动。

离线复核时，给基线对比命令加 `--capture after="$AFTER/status"`。每份记录须对应一个镜像标签。审计重新核验清单、适用的单次凭据、写入主机时间的启动请求、返回后的 A/B 状态和[硬件验证](verify.py)。缺文件（`missing`）、证据不匹配（`rejected`）或复核失败（`failed`）都会在保存报告后报错。只查静态文件时省略 `--capture`。历史记录通过核验仍可标为 `runtime=unobserved`。新回执可区分已发布（`published`）、Mapper 空闲、就绪检查时已有属主（`ready`）、之后才观察到属主（`later`）、进程已退出、Desktop 两次解析成功（`resolved`）及 Tracker 停止结果（`stop`）。这些检查无法确定哪个应用最先发出请求，也不能替代真机验收。

### 历史测量

**2026 年 12 月 31 日，已核验的中文构建。** 普通离线桌面、五类已配置核心回放和一份 USB Power 演练存档各含 9,832 个已核验原版输入和 98 个任务文件。以普通离线桌面为基线，其余六份样本的启动文件与配置、默认目标和关联映射均无差异。147 个原版任务中，3 个字节一致，70 个有同名适配，74 个没有同名文件。另有 25 个板级新增文件。日常 RAM 样本另含 `xsession/wlancond` 同名适配。Mission Control 的激活覆盖单独改变了启动命令。实际服务数须以运行记录为准。较早的普通离线版同样有 60 个缺少目标的默认键，启动文件却有六处差异。隔离媒体专项补齐获准的 48 个键，余下 12 个，能否打开内容仍需客户端实测。

**2026-12-29 · 第一阶段，离线。** 最值得先恢复的是跨应用调用。图库、音乐等应用已经在镜像中，原版用来打开内容的隐藏入口却有缺口。三个媒体入口涉及 48 个默认关联键。系统级的主要差异是启动责任从 Upstart 转到 6T 的 PID 1。恢复原版任务时，需要同时解决事件来源、权限、数据目录和进程归属。

## 样本和证据边界

对照 [PR1.3 零售固件](../../docs/guest-inputs.zh-CN.md)解出的 4 GiB ext4，SHA-256 与 [6T 输入锁](inputs.json)的 `retail_rootfs` 一致。扫描整个目录树，根目录本身除外。比较 Linux 7.3.9 下的五份普通桌面构建。逐份用 [verify.py](verify.py) 检查启动镜像、扩展包、所有声明的原版输入和内嵌着色器。读入启动归档与 `/etc/hardware.list` 描述的全部扩展记录，保留大小写，不执行 guest 程序。

构建源码以 `ed77247` 加当时的短信适配为准，冻结的 Git 树为 `57c4ea452fba`。`daily` 复用已构建样本，其余四份用同树离线构建。额外用 `ed77247` 的检查器核验短信接入前的同配置存档，9,319 个原版输入比 `daily` 少 `Messaging.client`、`com.nokia.messaging.service` 和 `org.freedesktop.Telepathy.Client.Messaging.service`。原版文件集差异仅这三项，设备适配器也有变化。该对照单列。

| 样本 | 语言与构建配置 | 启动包条目 + 扩展条目 | 已核验原版输入 → 不同源路径 | 原版 ELF |
|---|---|---:|---:|---:|
| `daily` | 英文，WLAN + 蜂窝 RAM，300 秒 | 5,842 + 6,196 | 9,322 → 9,321 | 745 |
| `wifi` | 英文，WLAN RAM，600 秒 | 5,795 + 6,184 | 9,298 → 9,297 | 733 |
| `wifi-zh` | 中文，WLAN RAM，600 秒 | 5,800 + 6,526 | 9,641 → 9,640 | 734 |
| `offline` | 中文，禁用无线的 RAM，1,800 秒 | 5,651 + 6,499 | 9,556 → 9,555 | 692 |
| `resident` | 中文，常驻 WLAN 的 USB 演练包，600 秒 | 5,802 + 6,527 | 9,641 → 9,640 | 734 |

秒数是构建参数。全程未连接手机，也没有执行演练、安装或测量真机行为。`resident` 只表示该构建，不能推断已安装系统或实际联网状态。下文的“已选”指记录在 `sources` 中且与原件逐字节相符。“同路径”只检查目标名称。两者都不能证明服务运行、交互可用或实际权限相同。专项镜像、可选相机、Mac 配对和持久化 MyDocs 不计入这组样本。

## 文件、软件包和动态依赖

共 51,885 个原版路径、50,984 个不同 inode，包括 47,494 个普通文件路径、2,672 个目录、1,665 个符号链接和 54 个设备节点。普通文件按路径共 1,748,256,172 字节，按 inode 去重后为 1,744,018,459 字节。五份镜像共同引用 9,213 个源路径，合计引用 9,664 个。`libODML.so` 有两个安装目标，解释了每份输入数与源路径数相差一项。

| 样本 | 同内容及模式和属主 | 仅模式或属主变化 | 同路径内容变化 | 类型变化 | 原路径缺失 | 其中另址取用 |
|---|---:|---:|---:|---:|---:|---:|
| `daily` | 4,549 | 4,445 | 361 | 260 | 37,879 | 140 |
| `wifi` | 4,533 | 4,442 | 362 | 252 | 37,905 | 140 |
| `wifi-zh` | 4,874 | 4,444 | 362 | 252 | 37,562 | 140 |
| `offline` | 4,828 | 4,416 | 359 | 243 | 37,648 | 140 |
| `resident` | 4,874 | 4,444 | 362 | 251 | 37,563 | 141 |

每行前五项合计 47,494，按原版普通文件原路径比较。另址取用是缺失列的子集。例如 `/usr/bin/dbus-daemon` 移到了 `/bin/dbus-daemon`。`calendar.desktop` 则改为通过链接访问日历图标更新所用的副本。`daily` 的 361 项同址内容变化中，344 项位于 `usr/share/X11`，其余涉及两条总线、账户文件、字体、MCE、OHM、ContextKit、反馈和时间等。另有 1,216 个原版不存在的路径，含目录、别名和板级支持文件。元数据仅比较打包时的 mode、UID、GID，未覆盖时间戳、扩展属性、运行时挂载和权限调整。

按原版 `dpkg/status` 的 1,069 个已安装包及其 `.list` 归属统计。下表只数清单中实际存在的普通文件。文件全选仍可能缺少链接、安装脚本的副作用或运行环境。五份样本均未选入 `var/lib/dpkg` 下的原版数据库文件。

| 样本 | 全选 | 部分选取 | 未选 | 无普通文件 |
|---|---:|---:|---:|---:|
| `daily` | 292 | 226 | 505 | 46 |
| `wifi` | 286 | 220 | 517 | 46 |
| `wifi-zh` / `resident` | 287 | 220 | 516 | 46 |
| `offline` | 276 | 211 | 536 | 46 |

原版 2,502 个 ELF 路径中共读出 19,280 项 `DT_NEEDED`，涉及 607 个不同库名。只在 `/lib`、`/usr/lib` 中按名称和链接查找，原版自己也有 38 个名称找不到，`daily` 为 224 个，两个 WLAN 样本和常驻演练各 230 个，离线版 238 个。**仅考察每份镜像实际选入的原版 ELF，五份缺失名称均为零。** 这项检查不验证符号版本、私有搜索目录、`dlopen`、Qt 插件发现或跨进程调用。

## 启动和服务

以下按同路径统计声明，含内容或类型变化。`/etc/init` 顶层 61 份、`xsession` 直属 80 份、`xsession/ui-startup` 内 6 份，合计 147 份。`/etc/init/apps` 在该原版中没有 `.conf`。`/etc/xdg/autostart` 与 `/usr/share/autostart` 各有一份 Tracker 文件，镜像均未保留同名文件，索引器由 [6T 会话](xsession.h)启动。

| 声明 | PR1.3 | daily | wifi | wifi-zh | offline | resident |
|---|---:|---:|---:|---:|---:|---:|
| `etc/init/*.conf` | 61 | 0 | 0 | 0 | 0 | 0 |
| `etc/init/xsession/*.conf` | 80 | 16 | 16 | 16 | 16 | 16 |
| `etc/init/xsession/ui-startup/*.conf` | 6 | 0 | 0 | 0 | 0 | 0 |
| D-Bus `system-services` | 15 | 2 | 2 | 2 | 2 | 2 |
| D-Bus `services` | 125 | 48 | 46 | 46 | 46 | 46 |
| `usr/share/applications/*.desktop` | 67 | 31 | 31 | 31 | 31 | 31 |
| `.desktop` (other) | 126 | 81 | 81 | 81 | 80 | 81 |
| MServiceFw XML | 11 | 5 | 5 | 5 | 5 | 5 |
| ContextKit `.context` | 25 | 8 | 7 | 7 | 5 | 7 |
| Telepathy `.client` | 4 | 3 | 1 | 1 | 1 | 1 |
| Telepathy `.manager` | 5 | 1 | 0 | 0 | 0 | 0 |

**启动顺序。** 原版 `xsession.conf` 等待 `started xomap` 和 `stopped tracker-init`。`group-desktop` 在 `XSESSION_DEFAULT_STARTING` 后安排 26 项，发出 `DESKTOP_READY` 和 `GROUP_DESKTOP_DONE`。随后 `group-load-launcher` 按负载分批安排 22 项。`group-networks` 等待 `DEVICE_LOCK_DONE`，`group-nw-apps` 等待 `MSTARTUP_DONE`。后者包括 Mission Control、FeedEngine、同步和邮件任务。

```text
LOAD_LAUNCHER_DONE + DESKTOP_VISIBLE + NETWORK_APPS_STARTED
  → BASE_BOOT_DONE → group-ext-apps → EXT_APPS_STARTED → INIT_DONE
```

漏发一个事件就可能使后续任务永远不启动。71 份原版配置显式声明 `respawn`。6T 的 [PID 1](init.c) 与[启动代码](session.h)直接负责进程、环境、等待和退出。`/sbin/init`、`/sbin/initctl` 及其依赖 `libnih.so.1`、`libnih-dbus.so.1` 在日常包的相应路径缺失。保留的 16 份配置没有交给完整 Upstart 执行。

**逐组核对。** [系统与会话总线](message_bus.py)、[合成器](compositor_session.h)、[启动动画](startup_session.h)、[触觉](feedback.h)和 [Home](session.h)已有启动路径。`group-load-launcher` 的 Tracker、OHM 代理、contactsd、commhistoryd、clipboard 和 smartsearch 由 [xsession.h](xsession.h)直接启动。FeedEngine 归属另一个组。日历图标由 [screen-service.c](screen-service.c) 调原版脚本，`calendarupdateicon` 本身缺失。原版 `tracker-reindex` 有首启和时间戳条件，`backup-framework` 会检查恢复状态。不能把 22 减去 6 算成 16 个故障。

**总线激活。** 系统总线只保留 GConf 和 SystemInfo 两个激活路径，两份文件均有差异。`daily` 的 48 个会话激活名称均能在会话规则中找到显式 `allow own`。另有 8 个原版名称有此规则却没有相应会话激活文件，如 Mission Control、Ring、CallUi 和 Calendar.Splashless。前几项需查[通话启动路径](cellular/phone.rs)。`allow own` 仅代表找到字面规则，不能据此认定权限足够、存在属主或可按需唤起。6T 的[启动器](launcher_policy.h)还会筛选目标程序。

### 147 项任务的审查分组

[审计程序](audit_pr13.py)要求每个原版任务恰好归入一组，输出 `jobs.tsv`。分组决定要查什么，不能用来自动放行、屏蔽或认定已移植。

| 分组 | 数量 | 后续判定依据 |
|---|---:|---|
| session | 29 | 核对 PID 1 已接管的进程、用户、启动条件、唯一属主、退出与恢复 |
| events | 28 | 追踪组任务、运行级别、首轮索引和事件发出方，识别阻塞点 |
| platform | 21 | 对照供电、显示、输入、基带和设备节点，先隔离板级直接操作 |
| onboarding | 15 | 分开首启、锁码、SIM、教程与日常进桌面条件 |
| diagnostics | 13 | 识别调试、日志、测试模式和诊断端点，保持与日常配置隔离 |
| maintenance | 12 | 隔离恢复、擦除、挂载、升级、电源和重启副作用 |
| accounts | 9 | 区分本地消息库、登录、同步和远端服务可用性 |
| local | 8 | 检查应用生命周期、窗口装饰、定位、音调、日历和索引等缺口 |
| messaging | 5 | 按原版触发条件审查 SIM、运营商配置和推送 |
| profile | 4 | 比较 icd2、conndlgs、wlancond、Mission Control 的配置差异 |
| identity | 3 | 明确 Aegis、会话身份和权限边界 |

## 跨应用入口和插件

五份镜像的原版 `defaults.list` 和 `mimeinfo.cache` 内容均一致。`defaults.list` 有 109 行映射，其中 `audio/x-amr` 完全重复一次。去重得到 108 个键、18 个目标。9 个目标缺失，影响 60 个键。`mimeinfo.cache` 的 159 个键指向 34 个不同目标，缺少 23 个目标，94 个键没有任何列出的目标可解析。两张表相互重叠，不能相加。下表按默认键统计，文件名均省略 `.desktop`。

| 缺失入口 | 键数 | 原版路径和待验证内容 |
|---|---:|---|
| `musicsuiteinterface` | 27 | `MusicSuiteInterface.play`，从外部打开本地音频 |
| `musicsuiteplaylistinterface` | 6 | `playPlaylist`，核对曲目顺序和队列 |
| `galleryserviceaction` | 15 | `GalleryInterface.showMediaInFullScreen`，定位所选照片 |
| `opencontactcardforphonenumber` | 4 | 高亮号码、`tel`、`callto`、`sms` 的联系人动作 |
| `showmessage` | 1 | `MessagingIf.showMessage` 打开指定本地 SMS 记录 |
| `videosheetplayerinterface` | 4 | `videosheetplayer` 与 MMS、RTSP 链接处理 |
| `morpheus` | 1 | Ovi Music 链接 |
| `ovistoreclient` | 1 | Ovi Store 链接 |
| `web-search-generic` | 1 | 系统网页搜索分派 |

原版 67 个应用入口中缺 36 个，其中 23 个带 `NotShowIn=X-MeeGo`。另外 13 个是 AP News、三款游戏、Facebook、JoikuSpot、Morpheus、Ovi Store、Skype、TNP UI、Twitter、天气和 YouTube 的入口。不能按缺少的入口数推算缺了多少个可用应用。6T 单独加入的 [Nokia Terminal](services.zh-CN.md) 没有计入原版分母。

图库、音乐的进程和相应 D-Bus 激活声明都在，但 GalleryInterface 与 MusicSuiteService 的 MServiceFw XML 和同名插件均缺。两个插件各有 9 个直接库依赖，在日常包的标准路径均有候选。先追实际分派是否经过这些插件。另有 `reminderservice`、`com.nokia.voland.service` 与 MCE 的 `libalarm.so` 缺口。原版时钟能打开仍需单独核验到期提醒、锁屏、稍后提醒、取消与唤醒。

下表按原版目录递归汇总普通文件的选取数，包括配置和资源。`wifi`、`wifi-zh` 和 `resident` 在所列目录中相同，合并为 WLAN 列。

| 目录 | 原版 | daily | WLAN | offline |
|---|---:|---:|---:|---:|
| `lib/dsme` | 20 | 5 | 5 | 5 |
| `usr/lib/mce` | 14 | 8 | 8 | 7 |
| `usr/lib/ohm` | 22 | 10 | 10 | 10 |
| `usr/lib/sensord` | 33 | 12 | 12 | 12 |
| `usr/lib/icd2` | 15 | 15 | 14 | 0 |
| `usr/lib/csd` | 13 | 0 | 0 | 0 |
| `usr/lib/telepathy` | 9 | 2 | 0 | 0 |
| `usr/lib/mission-control-plugins.0` | 4 | 1 | 0 | 0 |
| `usr/lib/contactsd-1.0` | 6 | 3 | 3 | 3 |
| `usr/lib/qmf` | 6 | 5 | 5 | 5 |
| `usr/lib/AccountSetup` | 26 | 26 | 26 | 26 |
| `usr/lib/qt4/plugins` | 77 | 17 | 17 | 16 |
| `usr/lib/qt4/imports` | 597 | 319 | 319 | 319 |
| `usr/lib/duicontrolpanel/applets` | 49 | 13 | 13 | 12 |
| `usr/lib/meegotouch/applicationextensions` | 14 | 10 | 10 | 10 |
| `usr/lib/maemo-meegotouch-services` | 22 | 10 | 10 | 10 |
| `usr/lib/gstreamer-0.10` | 126 | 42 | 42 | 42 |
| `usr/lib/pulse-0.9.19` | 58 | 28 | 28 | 28 |
| `usr/lib/tracker-0.10/extract-modules` | 20 | 8 | 8 | 8 |
| `usr/lib/xorg/modules` | 22 | 4 | 4 | 4 |

**配置对照。** 中文 WLAN 比英文 WLAN 多 343 个原版源路径，分别是 278 个帮助文件、63 个翻译文件、一个字体和一个输入法库。中文 WLAN 与常驻演练所用原版源路径集合相同，比中文离线包多 85 个。英文 `daily` 比英文 WLAN 多 24 个，包含通话、Ring、短信和连接组件。不同配置选取同一文件也可能有不同启动条件。

**已知例外。** 原版 CSD 依赖 Nokia ISI，6T 有[蜂窝适配器](cellular/lib.rs)。[电池接口](bme-socket.h)读取 6T 电量，不能直接运行 N9 充电控制。保留原版 mcompositor 和 Nokia Swipe，图形后端使用 [Adreno 适配](mcompositor.zh-CN.md)。[邮件记录](services.zh-CN.md#邮件)已指出 QMF Exchange 插件存在未解析符号。AccountSetup 文件齐全也无法证明外部账号能登录。这些案例分别需要板级、ABI、客户端和远端可用性证据。

## 如何离线复核

从仓库根目录使用 Python 3.12+、debugfs、llvm-readelf、cpio 和[桌面核验工具](README.zh-CN.md)。设置 `ROOTFS` 为锁定 ext4，`DAILY` 等指向含 `manifest.json`、`boot.img` 和完整扩展包的本地构建目录。多个 `--image` 可删至一个，样本名只作列名。选择与镜像匹配的源码检查器。命令只在新目录输出私有明细。旧构建验证失败时先查版本和输入，不能跳过校验。

```sh
umask 077
mkdir -p artifacts
D="$(mktemp -d "$PWD/artifacts/pr13-audit.XXXXXXXX")"
python3.12 -B ports/fajita/audit_pr13.py --rootfs "$ROOTFS" \
  --image "daily=$DAILY" --image "wifi=$WIFI" --image "wifi-zh=$WIFI_ZH" \
  --image "offline=$OFFLINE" --image "resident=$RESIDENT_REHEARSAL" --out "$D/report"
python3.12 -B -m unittest discover -s ports/fajita/tests -p test_audit_pr13.py
```

| 产物 | 用法 |
|---|---|
| `summary.json` | 最后生成。含样本参数、输入摘要、各项总数和找不到的默认目标 |
| `files.tsv`、`packed.tsv` | 从原路径查 inode、摘要、模式、属主、链接、归属包、各镜像状态与另址取用。反向查每份镜像实际安装位置和来源 |
| `effective-jobs.tsv`、`activation-overrides.tsv` | 将原版声明与实包的板级任务、两项可能的激活覆盖对照 |
| `handoffs.tsv` | 每份镜像四行，分列启动触发条件、提供方、预期客户端、授权、停机、缺口和独立的运行记录 |
| `association-changes.tsv` | 每个改写键的原版目标与包内目标 |
| `defaults-delta.tsv`、`startup-delta.tsv` | 各镜像对选定基线的差异，仅在指定 `--baseline` 时生成 |
| `packages.tsv`、`directories.tsv` | 查各包的已选普通文件数。目录表只计直接子文件，汇总子树需累加下级目录 |
| `jobs.tsv`、`programs.tsv` | 查每个任务的审查组、字面事件、启动关系、重启标记和绝对程序路径。空白可能来自动态脚本、间接命令、移位或缺件 |
| `components.tsv`、`activation.tsv` | 查 546 份原版声明和 140 个总线激活名称。分开记录声明路径与显式 `allow own` |
| `actions.tsv`、`needed.tsv` | 按默认或候选动作逐项查目标，按 ELF 调用方逐项查直接库名和标准目录提供方 |

路径相对 guest 根目录。`same`、`metadata`、`changed`、`type`、`absent`、`added` 对应相同、仅元数据变化、内容变化、类型变化、缺失和新增。`device` 只标出同类型设备节点，未对比设备号。两边均无此路径时留空。任务扫描不解释 shell，程序引用只提取原版中存在的绝对可执行路径。运行后的属主、异步事件、可见界面和触控需要另行验收。原始输入、清单及生成的逐文件明细均留在本机。
