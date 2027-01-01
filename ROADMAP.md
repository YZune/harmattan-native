# Where help is needed

[简体中文](ROADMAP.zh-CN.md) · [Current support](STATUS.md) · [How to contribute](CONTRIBUTING.md) · [Source map](docs/architecture.md) · [Layering plan](docs/layering.md)

To claim a task, follow its issue link and comment with your first step. Both languages use the same task IDs. GitHub numbers issues separately. If a task has no issue link, search [existing issues](https://github.com/YZune/harmattan-native/issues) for its ID before opening a [proposal](https://github.com/YZune/harmattan-native/issues/new?template=proposal.yml). Include your host environment, first step and the checks you can run. Link the discussion from your PR.

Start with **02** for a small Python test, **07** or **08** for hardware services, or **10** for [another device](docs/porting.md). A short source analysis is a useful first contribution for a research task. Maintainers coordinate checks that need private inputs or the paired phone.

## Linux hosts

Ubuntu arm64 and macOS arm64 have produced [matching offline images](STATUS.md#reading-the-evidence). [Ubuntu 26.10 x86_64](STATUS.md#linux-x86_64-host-verification) passed the kernel-only build and host suite; a matching full offline desktop build has not been recorded.

## Start with a small change

Task 03 suits a first contribution (`good first issue`). All other tasks welcome help (`help wanted`). No phone or original media is needed for the tasks below.

| Task | Starting point | A useful first PR |
| --- | --- | --- |
| 03 · Compare a mirror listing with the lock | [Input inventory](scripts/inputs.py) and [tests](ports/fajita/tests/test_inputs_cli.py) | Write an offline example using a synthetic listing with one exact match, one newer revision and one missing name. Report both gaps and keep digest checks and locks intact. |
| 05 · Diagnose missing X11 dependencies | [Xvfb runner](ports/fajita/tests/run_windows.py) | Simulate a missing `pkg-config` module, name it without a traceback or local paths and return failure. Show the existing Xvfb test still passes with the module present. |
| 06 · Exercise graphics state | [Rust EGL tests](adapters/graphics/egl/tests.rs) and [C ABI tests](ports/fajita/tests/test_egl_objects.py) | Reproduce one context or surface lifetime edge case, check the unaffected context and compare C and Rust on the same inputs. |

## Research before changing drivers

| Topic | First question | Evidence to bring |
| --- | --- | --- |
| 07 · [Standby and wakeup](ports/fajita/linux739.md#sensors-audio-and-cpu-wakeups) · [Issue #6](https://github.com/YZune/harmattan-native/issues/6) | Which PR1.3 jobs or kernel events wake the CPU in each display state? | Map the timer or event owner and propose comparable measurements with the screen on, standby clock visible and proximity blanking active. |
| 08 · [Call audio](ports/fajita/hardware.md#original-pr13-phone-in-ram) | What could explain faint speech just after pickup despite a later hands-on two-way call? | Trace handset route setup and microphone timing. Propose a host test and a listening check that changes one variable at a time. Keep [other output routes](ports/fajita/services.md#system-sound-and-speaker) separate. |
| 09 · [Rear camera](ports/fajita/desktop.md#rear-camera-experiment) | How can we verify focus and framing in good light after the dark-scene JPEG test? | Compare the cropped preview and review with the full still. Propose near and far targets, a flash check and a way to reproduce preview blackouts without relaxing the prompt pixel check. |
| 10 · [Another SDM845 board](docs/porting.md) · [Issue #5](https://github.com/YZune/harmattan-native/issues/5) | What is shared with fajita and what is board-specific? | Compare published kernel and device-tree sources. List differences in panel, input and power. Begin with a source-only proposal. |

## Completed work

**02 · Test package search order.** The [collector tests](ports/fajita/tests/test_collect_packages.py) now store a corrupt mirror copy beside a valid flat copy. Collection reports `wrong SHA-256` without leaving output, then succeeds from the flat copy after only the corrupt file is removed, and the fixture lock stays unchanged. This closed [Issue #2](https://github.com/YZune/harmattan-native/issues/2).

**01 · Clean-host quick start.** A fresh export at `ea57bac` passed all four [offline quick-start commands](README.md#check-the-source-offline) on Ubuntu 26.10 x86_64 with Python 3.14.8; the [Linux x86_64 host record](STATUS.md#linux-x86_64-host-verification) also covers the kernel-only build and full public host suite. The quick-start examples now use `python3` and explain how to select another Python 3.12 or newer interpreter. This closed [Issue #1](https://github.com/YZune/harmattan-native/issues/1).

**04 · Linux x86_64 kernel build.** The kernel-only build at `cb46421` and the full host suite passed on Ubuntu 26.10 x86_64 and closed [Issue #3](https://github.com/YZune/harmattan-native/issues/3). The build printed `Verified 7.3.9 kernel in build/bundle`; the suite ran 1,107 tests with six expected original-media skips. A full offline desktop build on x86_64 remains separate.

**11 · Linux USB port selection.** [PR #20](https://github.com/YZune/harmattan-native/pull/20) closed [Issue #4](https://github.com/YZune/harmattan-native/issues/4). The [offline fixture](docs/development.md#linux-usb-selection-fixture) selects one matching serial port and rejects a wrong parent, a missing serial child or multiple matches. These L1 tests use synthetic data only. The USB receiver and pairing dialog still require macOS. The guided session needs an Apple Silicon Mac.

## Maintainer checks before claiming support

The [daily RAM boot](STATUS.md#daily-ram-boot-on-30-december) reached `INIT_DONE`. The next checks on that image cover a physical boot without a SIM, Wi-Fi association, Bluetooth pairing and hands-on interaction. Keep the [earlier camera, cellular and SMS tests](STATUS.md#targeted-results-from-25-to-29-december) separate. For full L4 acceptance, freeze one 7.3.9 candidate and complete the [grouped RAM checks](ports/fajita/gles.md#grouped-739-diagnostics), four consecutive Desktop passes, separate Power rehearsal, affected app and hardware checks and image comparison. Keep the resident WLAN candidate separate until matching storage evidence, explicit installation authorization and hands-on results exist. Update [the status page](STATUS.md) with the exact revision and remaining gaps. A roadmap entry grants no permission to place calls, send texts, boot another phone, enable retired trials or change persistent storage.
