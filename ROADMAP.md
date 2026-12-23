# Where help is needed

[简体中文](ROADMAP.zh-CN.md) · [Current support](STATUS.md) · [How to contribute](CONTRIBUTING.md) · [Source map](docs/architecture.md)

These are proposed tasks in dependency order. Choose one small outcome, describe your approach in an issue and link it from the PR. Mention your host and the checks you can run. Maintainers coordinate access to private inputs and paired-device testing.

## Start without a phone

| Task | Starting point | A useful first PR |
| --- | --- | --- |
| Improve first-run instructions | [Host setup](docs/development.md) | Try the quick checks on a clean host. Document one missing dependency or ambiguous step in both languages and include the command and result. |
| Test the package collector | [Collector tests](ports/fajita/tests/test_collect_packages.py) | Use synthetic APKs to cover a nested mirror and a flat cache with conflicting inputs. Require the locked digest and preserve existing output directories. |
| Reproduce a Linux host run | [Host suite](docs/development.md#full-host-suite) | Record distribution, architecture, compiler versions and exact skipped tests. Isolate the first platform-specific failure. Keep the kernel build claim separate. |
| Exercise graphics state | [Rust EGL tests](ports/fajita/egl/tests.rs) and [C ABI tests](ports/fajita/tests/test_egl_objects.py) | Reproduce one context or surface lifetime edge case, check the unaffected context and compare C and Rust on the same inputs. |

## Research before changing drivers

| Topic | First question | Evidence to bring |
| --- | --- | --- |
| [Standby and wakeup](ports/fajita/linux739.md#sensors-audio-and-cpu-wakeups) | Which PR1.3 jobs or kernel events wake the CPU in each display state? | Map the timer or event owner and propose comparable measurements with the screen on, standby clock visible and proximity blanking active. |
| [Audio](ports/fajita/services.md#system-sound-and-speaker) | Where does one missing output route diverge from the original policy? | Trace the PR1.3 client, PulseAudio route and device endpoint. Specify a host fixture and the listening check still required. |
| [Camera and applications](ports/fajita/desktop.md#offline-applications) | Which interface does the original client request first? | Identify one missing call and its owner. Provide an expected result, a failure case and a bounded adapter proposal. |
| [Another SDM845 board](ports/fajita/hardware.md#offline-board-checks) | What is shared with fajita and what is board-specific? | Compare published kernel and device-tree sources. List differences in panel, input and power. Begin with a source-only proposal. |

## Maintainer checks before claiming support

Freeze one 7.3.9 candidate and complete the [grouped RAM checks](ports/fajita/gles.md#grouped-739-diagnostics), four consecutive Desktop passes, separate Power rehearsal, affected app and hardware checks and image comparison. Keep the resident WLAN candidate separate until matching storage evidence, explicit installation authorization and hands-on results exist. Update [the status page](STATUS.md) with the exact revision and remaining gaps. A roadmap entry grants no permission to boot another phone, enable retired trials or change persistent storage.
