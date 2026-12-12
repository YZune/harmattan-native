# Working on Harmattan Native

[简体中文](AGENTS.zh-CN.md) · [Port guide](ports/fajita/README.md) · [Input guide](docs/guest-inputs.md)

- Work from this repository. Check the current Git status and diff first. The phone code is under `ports/fajita/`; `common/armel/` contains the shared ARM helpers. No sibling checkout is required.
- Keep the two documentation languages aligned. Preserve [notices](NOTICE), exact input locks and the distinctions between native execution, host tests and physical display observations.
- Use Python 3.12 or later. Run the relevant unit tests and then the [source checks](README.md) after behavioral changes. The source checker reads the Git **index** in a checkout. Stage only intended files, review the staged diff and run `git diff --cached --check`. Also inspect unstaged changes.
- Keep media, firmware, SDKs, images, private USB identifiers, pairing profiles, captures and logs out of Git. Use a fresh output directory for every build. Do not remove existing private inputs, builds or evidence during cleanup.
- For a changed image, use `verify.py` with the original filesystem where available. A matching image or panel report cannot establish that a person saw the screen or used the touchscreen. State which checks ran.
- Device operations require the user's authorization. Keep the existing model, image, battery and slot checks. Use the paired workflow in the port guide and stop on unexpected device state. Source-only work needs no phone.
