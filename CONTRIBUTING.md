# Contributing to Harmattan Native

[简体中文](CONTRIBUTING.zh-CN.md) · [Open tasks](ROADMAP.md) · [Source map](docs/architecture.md) · [Host checks](docs/development.md)

English and Chinese are both welcome. Pick a small, reproducible problem. You can work on tests, tooling, service research and documentation without a phone or firmware.

## Your first change

1. Run the [quick checks](README.md#check-the-source-offline). Pick a [task](ROADMAP.md) or describe a bug with the revision, build mode, expected result and a minimal reproduction. Discuss new hardware, changes to shared interfaces and large refactors before writing them.
2. Find the original component and the closest test in the [source map](docs/architecture.md). For a fix, show a failing example first. Synthetic data is ideal. Include the corresponding success case and keep existing rejection tests.
3. Keep the change focused. Update English and Chinese together. If you need help with a translation, flag the gap in the PR so it can be resolved before merging.
4. Run the [relevant tests](docs/development.md), stage only intended files, then inspect both diffs and check the index.

```sh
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

## Device work

A contribution never requires another person's pairing data or a flash. A local pairing authorizes only that handset and its reviewed configuration. Public CI must have no access to private inputs, devices or maintenance credentials. Keep device preparation, replays and recovery with the authorized operator. Read [device precautions](ports/fajita/README.md#physical-device-precautions) and [AGENTS.md](AGENTS.md) before planning device work.
