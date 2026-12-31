# Contributing to Harmattan Native

[简体中文](CONTRIBUTING.zh-CN.md) · [Open tasks](ROADMAP.md) · [Source map](docs/architecture.md) · [Host checks](docs/development.md) · [Code of conduct](CODE_OF_CONDUCT.md)

English and Chinese are both welcome. Pick a small, reproducible problem. You can work on tests, tooling, service research and documentation without a phone or firmware.

For setup questions, start with [troubleshooting](docs/faq.md) or use Discussions when available. For a reproducible bug, use the [bug form](https://github.com/YZune/harmattan-native/issues/new?template=bug.yml). To research another phone, start with the [board comparison](docs/porting.md). Report [sensitive problems privately](SECURITY.md).

## Your first change

1. Run the [quick checks](README.md#check-the-source-offline). Pick a [task](ROADMAP.md) or describe a bug with the revision, build mode, expected result and a minimal reproduction. Discuss new hardware, changes to shared interfaces and large refactors before writing them.
2. Find the original component and the closest test in the [source map](docs/architecture.md). For a fix, show a failing example first. Synthetic data is ideal. Include the corresponding success case and keep existing rejection tests.
3. Keep the change focused. Update English and Chinese together. If you need help with a translation, flag the gap in the PR so it can be resolved before merging.
4. Run the [relevant tests](docs/development.md) and [close the debug session](docs/development.md#clean-up-after-debugging). Stage only intended files, then inspect both diffs and check the index.

```sh
python3.12 -B scripts/scratch.py check
git diff
git diff --cached
git diff --cached --check
python3.12 -B scripts/check-public-tree.py --index
```

## What a reviewer needs

- Describe what a user or developer observes, what changed and how to repeat the check. Link the issue if there is one.
- Identify the original PR1.3 caller, service or driver when applicable. Keep original applications, assets, gestures and timing. Start with missing device interfaces. Explain any visible differences or updated pixel references.
- List the [validation level](ports/fajita/README.md#validation-levels-and-evidence-reuse), host and tool versions, commands, failures, skips and remaining checks. Separate host tests, archive rechecks, new paired runs and hands-on observations. If you have no hardware, say so. Maintainers review the patch and complete required device checks before merging. Never reduce a threshold to get a passing run.
- Include provenance and applicable license terms for imports. Submit only changes you have the right to contribute under the applicable file license. Follow the [sharing policy](LEGAL.md) and [private reporting process](SECURITY.md). Review tool-generated changes as carefully as handwritten code.

For [incremental PR1.3 porting on the 6T](docs/pr13-port-plan.md#how-to-validate-each-change), you may commit after the affected checks pass. Record the scope and outstanding milestone L4 checks. Review and merge requirements still apply.

## From proposal to merge

1. For a [roadmap task](ROADMAP.md), look for a discussion by task ID and post your plan there. If none exists, use the [proposal form](https://github.com/YZune/harmattan-native/issues/new?template=proposal.yml). Link related work so that reviewers can help split overlapping changes.
2. A maintainer checks scope, provenance, both languages and the proposed validation level. When hardware is needed, agree on the candidate and the checks with the authorized operator. Contributors can use synthetic inputs and leave device results pending.
3. If a check fails, keep the evidence private and describe the failure with a minimal example. After a fix, repeat affected checks. Reviewers can help reproduce a failure or finish a translation.
4. Before merging, the maintainer checks the final diff and required results for that revision. Preserve attribution. Link the merged change to its discussion and record any remaining work. Update [status](STATUS.md) and [development history](CHANGELOG.md) when support changes.

## Before sharing a source revision

- Review the history and references intended for publication, including earlier filenames, commit messages and author email addresses. Publish only the reviewed branch. Leave local tooling references private. The source checker covers the selected snapshot. Check [notices](NOTICE), [distribution terms](LEGAL.md) and input locks separately.
- [Export and test the commit](docs/development.md#reproduce-the-public-checks) in a fresh directory. Record the tested commit, host and skips. Keep builds and private evidence out of the export.
- When setting up hosting, verify the [private reporting route](SECURITY.md) and review permissions for contributions from forks. Confirm the [host jobs](.github/workflows/host.yml) run on the intended runners before making them required. Keep paired devices and private files off public runners.
- Check the [issue chooser](.github/ISSUE_TEMPLATE/config.yml) against the repository URL. Test both forms, Discussions and private reporting as a contributor. Start with small [roadmap tasks](ROADMAP.md) that have a clear first result. Search by task ID before creating an issue.

## Device work

A contribution never requires another person's pairing data or a flash. A local pairing authorizes only that handset and its reviewed configuration. Public CI must have no access to private inputs, devices or maintenance credentials. Keep device preparation, replays and recovery with the authorized operator. Read [device precautions](ports/fajita/README.md#physical-device-precautions) and [AGENTS.md](AGENTS.md) before planning device work.
