# Where help is needed

[简体中文](ROADMAP.zh-CN.md) · [Current support](STATUS.md) · [How to contribute](CONTRIBUTING.md) · [Source map](docs/architecture.md)

These are proposals. The same task IDs appear in both languages and are independent of issue numbers. Search existing issues for the ID before opening a [proposal](.github/ISSUE_TEMPLATE/proposal.yml). Give your host, a small first step and the checks you can run. Link the discussion from your PR.

Suggested labels are `good first issue` for 01–03 and `help wanted` for 04–10. For research tasks, start with a short source analysis. Maintainers coordinate checks that need private inputs or the paired phone.

## Start without a phone

| Task | Starting point | A useful first PR |
| --- | --- | --- |
| 01 · Try the quick start on a clean host | [Setup](docs/development.md) and [FAQ](docs/faq.md) | Run the quick checks from a fresh export. Record the host and the first unclear step, then test a bilingual fix in another fresh directory. |
| 02 · Test package search order | [Collector tests](ports/fajita/tests/test_collect_packages.py) | Put a corrupt synthetic APK at the mirror path and a valid copy in the flat cache. Expect a digest failure and no output. Remove the corrupt file and show the fallback succeeds. |
| 03 · Compare a mirror listing with the lock | [Input inventory](scripts/inputs.py) and [tests](ports/fajita/tests/test_inputs_cli.py) | Write an offline example using a synthetic listing with one exact match, one newer revision and one missing name. Report both gaps and keep digest checks and locks intact. |
| 04 · Reproduce a Linux host run | [Host suite](docs/development.md#full-host-suite) | Record distribution, architecture, compiler versions and exact skipped tests. Isolate the first platform-specific failure. Keep the kernel build claim separate. |
| 05 · Diagnose missing X11 dependencies | [Xvfb runner](ports/fajita/tests/run_windows.py) | Simulate a missing `pkg-config` module, name it without a traceback or local paths and return failure. Show the existing Xvfb test still passes with the module present. |
| 06 · Exercise graphics state | [Rust EGL tests](ports/fajita/egl/tests.rs) and [C ABI tests](ports/fajita/tests/test_egl_objects.py) | Reproduce one context or surface lifetime edge case, check the unaffected context and compare C and Rust on the same inputs. |

## Research before changing drivers

| Topic | First question | Evidence to bring |
| --- | --- | --- |
| 07 · [Standby and wakeup](ports/fajita/linux739.md#sensors-audio-and-cpu-wakeups) | Which PR1.3 jobs or kernel events wake the CPU in each display state? | Map the timer or event owner and propose comparable measurements with the screen on, standby clock visible and proximity blanking active. |
| 08 · [Audio](ports/fajita/services.md#system-sound-and-speaker) | Where does one missing output route diverge from the original policy? | Trace the PR1.3 client, PulseAudio route and device endpoint. Specify a host fixture and the listening check still required. |
| 09 · [Camera and applications](ports/fajita/desktop.md#offline-applications) | Which interface does the original client request first? | Identify one missing call and its owner. Provide an expected result, a failure case and a bounded adapter proposal. |
| 10 · [Another SDM845 board](ports/fajita/hardware.md#offline-board-checks) | What is shared with fajita and what is board-specific? | Compare published kernel and device-tree sources. List differences in panel, input and power. Begin with a source-only proposal. |

## Maintainer checks before claiming support

Freeze one 7.3.9 candidate and complete the [grouped RAM checks](ports/fajita/gles.md#grouped-739-diagnostics), four consecutive Desktop passes, separate Power rehearsal, affected app and hardware checks and image comparison. Keep the resident WLAN candidate separate until matching storage evidence, explicit installation authorization and hands-on results exist. Update [the status page](STATUS.md) with the exact revision and remaining gaps. A roadmap entry grants no permission to boot another phone, enable retired trials or change persistent storage.
