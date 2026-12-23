# Reporting sensitive issues

[简体中文](SECURITY.zh-CN.md) · [Sharing policy](LEGAL.md) · [Ordinary bugs](CONTRIBUTING.md)

Treat exposed device identifiers, pairing material, unexpected storage writes and issues that could put a device or personal data at risk as private. Stop the affected operation. Do not retry, switch slots or attempt recovery on someone else's phone.

If the repository offers **Security → Report a vulnerability**, use [GitHub's private reporting form](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately). If unavailable, ask a maintainer for a private channel without disclosing details. Until one is available, keep the report local. Do not open a public issue or a pull request containing sensitive details.

Include the revision, affected code path, expected behavior, impact and a minimal reproduction with invented data. Omit actual profiles, IDs, hashes tied to a device, keys, network settings, raw logs, screenshots, media and partition contents. Preserve the original evidence privately. State whether the issue occurred on a host, in a replay or on a phone.

This project is experimental. Use the [status page](STATUS.md) to identify the relevant configuration. Older images and retired diagnostics are for historical analysis only.
