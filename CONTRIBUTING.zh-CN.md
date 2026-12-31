# 参与 Harmattan Native 开发

[English](CONTRIBUTING.md) · [可认领任务](ROADMAP.zh-CN.md) · [源码地图](docs/architecture.zh-CN.md) · [主机检查](docs/development.zh-CN.md) · [社区行为准则](CODE_OF_CONDUCT.zh-CN.md)

欢迎使用中文或英文交流。先选一个范围小、容易复现的问题。没有手机或固件，也能参与测试、工具开发、服务研究和文档编写。

环境问题可先查阅[常见问题](docs/faq.zh-CN.md)，或在 Discussions 开放后发帖提问。能复现的问题请用[问题反馈表单](https://github.com/YZune/harmattan-native/issues/new?template=bug.yml)。研究其他机型可以先读[主板对比实例](docs/porting.zh-CN.md)。敏感问题请[私下报告](SECURITY.zh-CN.md)。

## 第一次修改

1. 跑通[快速检查](README.zh-CN.md#离线检查源码)。选择一项[任务](ROADMAP.zh-CN.md)，或报告问题，写明版本、构建模式、预期结果和最小复现步骤。接入新硬件、改动共享接口或大规模重构前，请先讨论方案。
2. 在[源码地图](docs/architecture.zh-CN.md)里找到原版组件和最相关的测试。修复问题时先用一个失败用例说明现象，尽量用合成数据。补上对应的成功用例，保留已有的负向测试。
3. 每次修改集中解决一个问题。同步更新中英文文档。翻译需要协助时在 PR 中注明，合入前一起补齐。
4. 运行[相关测试](docs/development.zh-CN.md)，完成[调试清理](docs/development.zh-CN.md#调试结束后清理)。只暂存本次修改，再检查未暂存和已暂存的差异，核对索引。

```sh
python3.12 -B scripts/scratch.py check
git diff
git diff --cached
git diff --cached --check
python3.12 -B scripts/check-public-tree.py --index
```

## 评审需要哪些信息

- 说明用户或开发者能观察到的现象、改动内容和复现方法。有关联 Issue 时请附链接。
- 涉及移植时写清 PR1.3 原版调用方、服务或驱动。保留原版应用、资源、手势和时序。优先补齐缺失的设备接口。说明可见差异或更新像素基准的原因。
- 列出[验证级别](ports/fajita/README.zh-CN.md#分级验证与证据复用)、主机和工具版本、执行命令、失败、跳过项及待验范围。区分主机测试、归档复验、新的配对真机测试和人工体验。没有硬件时直接注明。维护者评审补丁后，在合入前完成要求的真机检查。不得降低验收阈值。
- 引入外部代码时注明来源和适用许可。只提交有权按相应文件许可贡献的内容。遵循[分发范围](LEGAL.zh-CN.md)和[私下报告流程](SECURITY.zh-CN.md)。工具生成的代码与手写代码都要认真审阅。

[6T 的 PR1.3 减法式适配](docs/pr13-port-plan.zh-CN.md#每次改动如何验收)允许受影响的专项通过后先提交。记录本次覆盖范围和里程碑 L4 待验项，评审和合入要求保持不变。

## 从提案到合入

1. 认领[路线图任务](ROADMAP.zh-CN.md)时，先按编号搜索已有讨论，回复说明计划。还没有讨论时，可填写[提案表单](https://github.com/YZune/harmattan-native/issues/new?template=proposal.yml)。附上相关工作链接，便于评审者协调有重叠的改动。
2. 维护者核对范围、来源、中英文文档和拟采用的验证级别。涉及硬件时，与获授权的操作人约定候选版本和检查项。贡献者可以使用合成输入，并将真机结果标为待验。
3. 检查失败时，在本地保留证据，用最小示例说明问题。修复后重跑受影响的检查。评审者可以协助复现或补齐翻译。
4. 合入前由维护者核对最终差异和该版本所需的验收结果。保留原作者署名，在相关讨论中附上合入链接并记录待办。支持范围变化时，同步更新[状态页](STATUS.zh-CN.md)和[开发记录](CHANGELOG.zh-CN.md)。

## 公开源码前的核对

- 检查准备公开的历史和引用范围，包括旧文件名、提交说明和作者邮箱。仅发布经过审阅的分支，本地工具生成的引用保留在本机。源码检查器只覆盖选定快照，需另行核对[来源声明](NOTICE)、[分发范围](LEGAL.zh-CN.md)和输入锁。
- 在新目录[导出并测试该次提交](docs/development.zh-CN.md#复现公开检查)，记录提交号、主机和跳过项。导出包中不要包含构建产物和私有证据。
- 设置托管仓库时，确认[私下报告渠道](SECURITY.zh-CN.md)可用，核对来自派生仓库的贡献能使用哪些权限。先确认[主机检查](.github/workflows/host.yml)能在目标环境运行，再决定哪些检查设为必需。公开运行环境不得接触配对设备和私有文件。
- 对照仓库地址核对 [Issue 入口](.github/ISSUE_TEMPLATE/config.yml)。以贡献者身份检查两种表单、Discussions 和私下报告渠道。从[路线图](ROADMAP.zh-CN.md)选择首个成果明确的小任务，建 Issue 前先按任务编号查重。

## 涉及设备的工作

贡献代码无需他人的配对资料或刷机。每次本地配对只覆盖已核对的手机和配置。公开 CI 不得访问私有输入、真机或维护凭据。设备准备、回放和恢复由获授权的操作人完成。规划真机工作前请阅读[真机边界](ports/fajita/README.zh-CN.md#真机边界)和 [AGENTS.zh-CN.md](AGENTS.zh-CN.md)。
