# Where help is needed

[简体中文](ROADMAP.zh-CN.md) · [Current support](STATUS.md) · [How to contribute](CONTRIBUTING.md) · [Source map](docs/architecture.md) · [Layering plan](docs/layering.md)

To claim a task, follow its issue link and comment with your first step. Both languages use the same task IDs. GitHub numbers issues separately. If a task has no issue link, search [existing issues](https://github.com/YZune/harmattan-native/issues) for its ID before opening a [proposal](https://github.com/YZune/harmattan-native/issues/new?template=proposal.yml). Include your host environment, first step and the checks you can run. Link the discussion from your PR.

Start with **02** for a small Python test, **04** or **11** for Linux, **07** or **08** for hardware services, or **10** for [another device](docs/porting.md). A short source analysis is a useful first contribution for a research task. Maintainers coordinate checks that need private inputs or the paired phone.

## Linux hosts

Ubuntu arm64 and macOS arm64 have produced [matching offline images](STATUS.md#reading-the-evidence). Linux x86_64 has a pinned LLVM toolchain but still needs a recorded build. The guided USB session depends on macOS for both the receiver and the pairing dialog.

| Task | Starting point | A useful first PR |
| --- | --- | --- |
| 04 · Reproduce the Linux x86_64 build · [Issue #3](https://github.com/YZune/harmattan-native/issues/3) | [Host suite](docs/development.md#full-host-suite) and [kernel build](docs/build-from-scratch.md#2-build-the-offline-linux-739-bundle) | Record the distribution, architecture, tool versions and skips. Isolate the first platform-specific failure or report verification of the kernel bundle. Report a full desktop build separately. |
| 11 · Test USB device selection on Linux · [Issue #4](https://github.com/YZune/harmattan-native/issues/4) | [Receiver](ports/fajita/receiver.py), [pairing](scripts/start_phone.py) and [startup tests](ports/fajita/tests/test_start.py) | Use a synthetic Linux USB tree to match one serial port to its expected parent. Reject a wrong identity, a missing child and multiple matches. Keep discovery separate from opening a port. Leave real pairing, slot checks and startup unchanged. |

## Start with a small change

Tasks 01–03 suit a first contribution (`good first issue`). All other tasks welcome help (`help wanted`). No phone or original media is needed for the tasks below.

| Task | Starting point | A useful first PR |
| --- | --- | --- |
| 01 · Try the quick start on a clean host · [Issue #1](https://github.com/YZune/harmattan-native/issues/1) | [Setup](docs/development.md) and [FAQ](docs/faq.md) | Run the quick checks from a fresh export. Record the host and the first unclear step, then test a bilingual fix in another fresh directory. |
| 02 · Test package search order · [Issue #2](https://github.com/YZune/harmattan-native/issues/2) | [Collector tests](ports/fajita/tests/test_collect_packages.py) | Put a corrupt synthetic APK at the mirror path and a valid copy in the flat cache. Expect a digest failure and no output. Remove the corrupt file and show the fallback succeeds. |
| 03 · Compare a mirror listing with the lock | [Input inventory](scripts/inputs.py) and [tests](ports/fajita/tests/test_inputs_cli.py) | Write an offline example using a synthetic listing with one exact match, one newer revision and one missing name. Report both gaps and keep digest checks and locks intact. |
| 05 · Diagnose missing X11 dependencies | [Xvfb runner](ports/fajita/tests/run_windows.py) | Simulate a missing `pkg-config` module, name it without a traceback or local paths and return failure. Show the existing Xvfb test still passes with the module present. |
| 06 · Exercise graphics state | [Rust EGL tests](adapters/graphics/egl/tests.rs) and [C ABI tests](ports/fajita/tests/test_egl_objects.py) | Reproduce one context or surface lifetime edge case, check the unaffected context and compare C and Rust on the same inputs. |

## Research before changing drivers

| Topic | First question | Evidence to bring |
| --- | --- | --- |
| 07 · [Standby and wakeup](ports/fajita/linux739.md#sensors-audio-and-cpu-wakeups) · [Issue #6](https://github.com/YZune/harmattan-native/issues/6) | Which PR1.3 jobs or kernel events wake the CPU in each display state? | Map the timer or event owner and propose comparable measurements with the screen on, standby clock visible and proximity blanking active. |
| 08 · [Audio](ports/fajita/services.md#system-sound-and-speaker) | Where does one missing output route diverge from the original policy? | Trace the PR1.3 client, PulseAudio route and device endpoint. Specify a host fixture and the listening check still required. |
| 09 · [Camera and applications](ports/fajita/desktop.md#offline-applications) | Which interface does the original client request first? | Identify one missing call and its owner. Provide an expected result, a failure case and a bounded adapter proposal. |
| 10 · [Another SDM845 board](docs/porting.md) · [Issue #5](https://github.com/YZune/harmattan-native/issues/5) | What is shared with fajita and what is board-specific? | Compare published kernel and device-tree sources. List differences in panel, input and power. Begin with a source-only proposal. |

## Maintainer checks before claiming support

Freeze one 7.3.9 candidate and complete the [grouped RAM checks](ports/fajita/gles.md#grouped-739-diagnostics), four consecutive Desktop passes, separate Power rehearsal, affected app and hardware checks and image comparison. Keep the resident WLAN candidate separate until matching storage evidence, explicit installation authorization and hands-on results exist. Update [the status page](STATUS.md) with the exact revision and remaining gaps. A roadmap entry grants no permission to boot another phone, enable retired trials or change persistent storage.
