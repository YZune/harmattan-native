## Change / 改动

Describe the problem, the smallest fix and any related issue. For a port, name the PR1.3 component, its caller and any visible differences.

说明问题、最小修复和关联 Issue。移植改动请注明 PR1.3 原版组件、调用方及可见差异。

## Verification / 验证

Give the revision, environment, commands, results and validation level. Mark checks you could not run.

写明版本、环境、命令、结果和验证级别，标出未执行项。

- Host tests and replay / 主机测试与离线回放
- Paired device checks / 配对真机检查
- For incremental 6T ports, affected consumers, targeted results and pending milestone L4 checks / 6T 减法式适配请注明受影响的消费者、专项结果和里程碑 L4 待验项
- Hands-on observations / 人工体验
- Failures, skips and remaining checks / 失败、跳过与待验项

## Before submitting / 提交前

- [ ] I removed disposable debug files and kept the evidence private. / 已清理调试临时文件，并在本地保留验收和失败记录。
- [ ] I checked the staged files and excluded private inputs, paths, identifiers, pairing data, captures and raw logs. / 已核对暂存文件，排除私有输入、个人路径、标识、配对资料、截图和原始日志。
- [ ] I identified the source and license of any new third-party code. / 已注明新增第三方代码的来源和许可。
- [ ] I updated both languages or requested translation help. / 已同步中英文文档或说明需要翻译协助。
