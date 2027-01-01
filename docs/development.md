# Host development

[简体中文](development.zh-CN.md) · [Source map](architecture.md) · [Contributing](../CONTRIBUTING.md) · [Build from scratch](build-from-scratch.md) · [Troubleshooting](faq.md)

Run commands from the repository root. The [first two tests](../README.md#check-the-source-offline) need only Git and Python 3.12+. They run without the N9 inputs, a graphical session or a connected device. [The environment check](../scripts/doctor.py) reports missing tools without printing configured paths or installing anything. Its `quick` mode also checks the Python `lzma` and `zlib` modules.

## Full host suite

Use Python 3.14 with `compression.zstd` and SQLite serialization for full coverage. Running `unittest` directly on Python 3.12 or 3.13 skips the Zstandard case, which fails the public check. The reference host is macOS arm64. For a Linux host, report compiler and distribution versions with any portability issue. The [Linux x86_64 result](../STATUS.md#linux-x86_64-host-verification) records the Ubuntu 26.10 run.

| Dependency | Used by |
| --- | --- |
| Host C and C++ compilers (`cc`, `c++`), Rust with edition 2024 and its host standard library | Native helpers, graphics models and C ABI tests. The reference Rust version is 1.100.1. Set `FAJITA_RUSTC` to an existing compiler if needed. |
| `clang`, `ld.lld`, `xz`, host zlib and liblzma | Build cache, parallel compression and the resident XZ decoder test. |
| `pkg-config`, GLib development files, libcurl ≥ 7.85 | Touch and companion tests, WLAN socket callbacks. |
| `e2fsprogs` (`mke2fs`, `debugfs`, `e2fsck`, `resize2fs`, `e2image`, `dumpe2fs`) | Six tests build synthetic ext4 images to check trimming and inode timestamps. They must run in public CI. |
| `cpio` | Initramfs verification in the host tests. |
| Git | Temporary index tests and checks of staged files. |

Make sure `ld.lld` and the e2fsprogs tools are on `PATH`. On macOS with Homebrew, use the same search order as CI so another `mke2fs` cannot take precedence.

```sh
brew install lld e2fsprogs
export PATH="$(brew --prefix lld)/bin:$(brew --prefix e2fsprogs)/sbin:$PATH"
```

```sh
python3.14 -B scripts/doctor.py host
python3.14 -B scripts/check-host.py
python3.14 -B scripts/check-public-tree.py
```

The suite creates image fixtures under `TMPDIR`. Its space checks reserve 8 GiB and the fixtures need additional room, so allow at least 10 GiB free on that volume. If `/tmp` is a small tmpfs, run it with managed scratch storage:

```sh
python3.14 -B scripts/scratch.py run -- python3.14 -B scripts/check-host.py
```

The [public runner](../scripts/check-host.py) clears `HARMATTAN_TEST_ROOTFS` and `HARMATTAN_DEBUGFS` for its process before discovering tests. It requires exactly one skip for each of the 13 tests below, with the recorded reason. Any other skip, test failure or error fails the check.

- [Game](../ports/fajita/tests/test_angrybirds.py) — `test_real_ext4_selection_install_and_verify`.
- [WLAN settings](../ports/fajita/tests/test_wcn_settings.py) — `test_real_ext4_selection` and `test_status_asset_matches_every_pixel`.
- [Upstart](../ports/fajita/tests/test_upstart.py) — `test_retail_first_use_jobs`, `test_retail_wireless_group` and `test_retail_job_graph`.
- [Exclusions](../ports/fajita/tests/test_exclusions.py) — `test_stock_optional_program_checks_and_backup_state`, `test_original_console_counter_and_conditional_jobs` and `test_original_completion_requires_the_real_late_boot_id_and_counts_it_once`.
- [Overlay boot](../ports/fajita/tests/test_overlay_boot.py) — `test_qt_client_mounts_and_permissions_against_retail`.
- [Overlay mounts](../ports/fajita/tests/test_overlay_mounts.py) — `test_original_mountpoints`.
- [Overlay policy](../ports/fajita/tests/test_pr13_layer.py) — `test_policy_lock_keeps_both_original_programs_and_activation_declarations` and `test_daily_policy_binds_original_radio_jobs_and_adapters`.

To run them privately, point `HARMATTAN_TEST_ROOTFS` to the verified [PR1.3 ext4](guest-inputs.md), set `HARMATTAN_DEBUGFS` to the trusted executable and put `llvm-readelf` on `PATH`. The boot counter test also needs `/bin/bash` and `md5sum`. Check the input digest and run the suite directly. Keep these paths and inputs out of shared automation.

```sh
python3.14 -B scripts/doctor.py media
python3.14 -B -m unittest discover -s ports/fajita/tests -p 'test_*.py' -v
python3.14 -B scripts/check-public-tree.py
```

## Clean up after debugging

Use [scratch.py](../scripts/scratch.py) for a foreground test, including scripts that need several steps. It gives the command a private directory in `$HARMATTAN_SCRATCH` and points `TMPDIR`, `TEMP` and `TMP` there. The default location is the checkout. Use `run --parent DIR -- COMMAND` to choose an existing directory on another volume. The parent and working directory stay intact.

```sh
python3.12 -B scripts/scratch.py run -- sh -ec '
  git archive HEAD > "$HARMATTAN_SCRATCH/source.tar"
  tar -tf "$HARMATTAN_SCRATCH/source.tar" >/dev/null
'
python3.12 -B scripts/scratch.py check
```

Put **only disposable files** there, including temporary VM disks, duplicate offline builds and one-off caches. The entire temporary directory is removed on exit, including after a failed check or interrupt. Keep the foreground process running until all workers exit. Shut down the VM, export and verify its logs, and unmount any test volumes before returning. Do not detach processes. Write retained files directly to a separate private directory, including logs, successful and failed captures, their images and payloads, pairing data, backups and original inputs. Follow the [evidence rules](../ports/fajita/README.md#validation-levels-and-evidence-reuse).

The [host session manager](../tools/host/host_work.py) separates four kinds of files.

| Kind | Where it belongs | On exit |
| --- | --- | --- |
| Disposable work | A registered temporary directory | Remove it after the foreground jobs exit. |
| Rebuildable objects | A dedicated private build cache | Reuse verified objects. A one-off cache goes in scratch. |
| Device evidence | A fresh private run directory | Keep the base image, payload, manifest, tickets, reports and captures together even on failure. |
| Protected inputs and recovery material | Separate durable storage | Keep originals, pairing data, keys, companion builds and partition backups out of automatic cleanup. |

The paired launcher, receiver, backup and resident tools reject temporary paths, including symlinks into them. Cleanup also stops if it finds a known capture, request, key or backup marker. Put `.harmattan-keep` in a directory to block cleanup of an unrecognized format. Move the **whole run** to a private location, verify its contents, then retry cleanup. Names alone cannot identify every valuable file.

The read-only `check` and the Git index check fail on abandoned registrations. After a crash or power loss, `python3.12 -B scripts/scratch.py clean` recovers registered temporary directories, innermost first. The next managed run also does this before starting. Active sessions are skipped. A changed directory, mounted volume or conflicting result stops cleanup. Inspect the failure, resolve the conflict and rerun `clean` and `check`. Never erase the private `.harmattan-tmp` register by hand. Cleanup does not search old workspaces or remove unrelated files.

Use the [batch supervisor](../ports/fajita/gles.md#manage-replay-storage) to run an existing foreground driver. It can only clean files the driver actually places in its managed directories. An archived script with fixed output paths or a bundled older launcher keeps its original behaviour. Leave pinned snapshots intact. Use current tools for new work. The standalone `clock_image.py --out` command requires a path under a live `scratch.py run` or batch lease. Keep both creation and inspection inside that command. Historical driver and live benchmark entries remain offline only.

To enforce cleanup and the staged source check on every commit in this checkout, run `python3.12 -B scripts/scratch.py install-hook` once. It installs a local pre-commit hook using the current Python interpreter, leaving existing hooks and Git configuration untouched. For a customized hook, include `git diff --cached --check` and `python3.12 -B scripts/check-public-tree.py --index` yourself. The source check rejects abandoned registrations and private work, image and cache paths. It never deletes files.

### Record retained builds

The read-only `scratch.py check` and Git index check inspect both `artifacts/` and `local/`, including fixed paths created by older scripts. They reject a combined total over the checkout limit (32 GiB initially) or at least 64 MiB of unregistered growth under any one top-level entry. The scan counts allocated file blocks once per inode, skips symbolic links and excludes live registered scratch directories. Filesystem clones can share blocks, so the estimate can exceed physical usage.

Keep all attempts for one task under the same top-level directory, such as `local/BATCH/`. Its cumulative limit is 12 GiB including retries and failures. Registration never resets the budget. The shared image store counts towards the combined total. The scanner visits stores last so hard-linked files count once across both roots. Admission also includes concurrent reservations. The usage report lists batches at 80% or more.

Inspect the reported entries and follow the [retention rules](../ports/fajita/README.md#validation-levels-and-evidence-reuse). Replace `BATCH` with the reviewed directory and give the reason for keeping its current contents. An image receipt alone does not explain why a build should be retained.

```sh
python3.12 -B scripts/scratch.py usage
python3.12 -B scripts/scratch.py retain artifacts/BATCH --reason "Keep the paired regression and failure evidence"
python3.12 -B scripts/scratch.py check
```

When migrating an existing checkout, review `usage` first. Only the initial inventory of each root accepts `retain artifacts --reason TEXT` or `retain local --reason TEXT`. A checkout with an older catalog keeps its existing reasons. Review and register `local` once before any new local batch. The initial snapshot freezes oversized historical batches at their current size. Later registrations cover individual entries. The private `.harmattan-storage/` catalog records directory identity, allocated bytes and the reason. New subdirectories and additional bytes in old directories count again. To set a fixed local limit, add `--limit-gib N` to a reviewed registration. Registration alone leaves the limit unchanged. Neither the gate nor `clean` deletes retained artifacts.

## Reproduce the public checks

The [workflow](../.github/workflows/host.yml) defines three jobs with read-only repository access and no private media or hardware. Each job checks the Git index.

| Runner | Checks |
| --- | --- |
| Ubuntu, Python 3.12 | Quick start, host tools, cross-compilation helpers, input selection, build commands, resource limits, synthetic firmware extraction and board checksums. Print resource, tool and offline input plans without downloading archives. |
| macOS, Python 3.14 | Full public suite, then cross-compile ARM32 EGL and ARM64 GLES and scanout and run the extended graphics tests on a clean export. |
| Ubuntu, Python 3.12 | [Xvfb stress tests](../ports/fajita/README.md#validation) with AddressSanitizer and UndefinedBehaviorSanitizer. |

To repeat the macOS job locally, install [both Rust targets](build-from-scratch.md#4-prepare-compilers-and-extract-the-original-files) and export `HEAD` into a new directory. Put the host compiler on `PATH` or set `FAJITA_RUSTC` to an absolute path outside the archive. Keep the directory free of generated files. The last step checks file types, local links and section headings and rejects private directories and symlinks.

```sh
python3.14 -B scripts/scratch.py run -- bash -e -o pipefail -c '
  mkdir "$HARMATTAN_SCRATCH/src"
  git archive HEAD | tar -xf - -C "$HARMATTAN_SCRATCH/src"
  cd "$HARMATTAN_SCRATCH/src"
  export PYTHONDONTWRITEBYTECODE=1
  python3.14 -B scripts/doctor.py graphics
  python3.14 -B scripts/check-host.py
  python3.14 -B ports/fajita/check_gles.py --extended
  python3.14 -B scripts/check-public-tree.py
'
python3.14 -B scripts/check-public-tree.py --index
```

## Preview the project website

Open [docs/index.html](index.html) in a browser. The static page needs no build or external assets. Use `?lang=en` or `?lang=zh-CN` to override the browser language. Check both layouts at desktop and phone widths. Swipe through the [three photos](photos/README.md) and check that the selected button and caption follow the image.

To publish after merging, choose **Deploy from a branch** in [GitHub Pages settings](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) and select `main` and `/docs`. This publishes the entire tracked docs directory. Keep asset URLs relative so the site works under the repository path.

## Choose a focused check

```sh
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_drive.py' -v
python3.12 -B ports/fajita/check_gles.py --plan-739 targeted --impact phone
python3.12 -B ports/fajita/acceptance.py plan --stage targeted --impact phone
```

Replace `test_drive.py` with the relevant [test module](architecture.md#find-the-right-change). These two plans list suggested checks, startup modes, estimated time and storage without contacting a phone. Choose the [affected paths](pr13-port-plan.md#how-to-validate-each-change) and use [offline review](../ports/fajita/gles.md#targeted-acceptance) with `--only` to diagnose a recorded run before another boot.

During a milestone batch keep the candidate unchanged. You can use a separate Git worktree for the next dependency audit or test design. Check the frozen files, local edits, tools and inputs explicitly. A fresh checkout omits uncommitted changes. Share the storage budget across worktrees, keep one foreground device session and serialize builds on constrained hosts. Without isolation, limit other work to reading the frozen sources.

[Extended graphics tests](../ports/fajita/gles.md#edit-and-check) additionally need the `aarch64-unknown-linux-musl` and `armv7-unknown-linux-gnueabihf` Rust targets. Run `python3.14 -B scripts/doctor.py graphics` to check for both target libraries. [X11 stress tests](../ports/fajita/README.md#validation) have separate dependencies.

### Linux USB selection fixture

```sh
python3.12 -B -m unittest discover -s ports/fajita/tests -p 'test_start.py' -k LinuxUSBSelection -v
```

The [fixture](../ports/fajita/tests/test_start.py) models discovery separately from opening a port. Group each `tty` under its USB device before comparing vendor ID, product ID, product name and serial with the expected parent. In either enumeration order only `ttyStatus` belongs to the matching device. A wrong parent or a match without a serial child yields no port, even if another device has one. Two distinct matches are ambiguous and must stop selection, as in [the receiver](../ports/fajita/receiver.py).

All identifiers are invented. The test reads no sysfs entries and opens no ports. It leaves the macOS requirement, pairing, slot checks and boot sequence unchanged.

## Check build tools

After [setting up the local tools](build-from-scratch.md#build-with-one-entry-point), use `scripts/fajita.py doctor` with `--tools` and `--inputs` to select them. The standalone checks below still use environment variables. The desktop check asks Bison to parse the `%code requires` syntax used by Mesa. If the system version is too old, install Bison 3.8.2 in the build environment and keep that environment active.

Run only the check for the task at hand. These checks use local tools and leave the input directories untouched. Check files separately with the [input inventory](guest-inputs.md#check-local-inputs).

```sh
python3.12 -B scripts/doctor.py kernel
python3.12 -B scripts/doctor.py desktop
python3.12 -B scripts/doctor.py x11
```

- `kernel` checks the host, `GNUMAKE`, `LLVM_BIN`, LLD, build utilities and OpenSSL. On macOS it also checks the musl archive in `LINUX_INPUTS`. Pass any custom `OPENSSL_PREFIX` to the builder with `--openssl "$OPENSSL_PREFIX"`.
- `desktop` covers Mesa and packaging. Activate the Mesa Python environment, set `LLVM`, `MESA_INPUTS`, `HARMATTAN_ARMEL_CLANG` and `LZO_LIBRARY`, and configure `HARMATTAN_DEBUGFS`, `HARMATTAN_LIBDEFLATE` and `GLSLANG_VALIDATOR` as needed. The check compiles a tiny shader into a temporary directory.
- `x11` checks the host Rust and C/C++ tools, Xvfb and the X11 development packages. See the [window tests](../ports/fajita/README.md#validation) for the separate stress run.

## Build locally

1. Read the [input inventory](guest-inputs.md) and [sharing policy](../LEGAL.md). Use `python3.12 -B ports/fajita/collect_packages.py` and repeat with `--hardware` to list locked APK inputs without fetching them.
2. Follow [kernel reproduction](../ports/fajita/linux739.md#reproduce-offline) for the SDM845 tree, two patches, 38 in-tree board files and host tools. macOS also needs a pinned ELF header. No N9 media is required.
3. For a desktop image, follow the [6T offline build](../ports/fajita/README.md#offline-build), including the [hardware cache](../ports/fajita/hardware.md#build-and-verify) and [Mesa prefix](../ports/fajita/mcompositor.md#prepare-the-private-driver). Use fresh output directories and verify the image against the original filesystem. Stop before the device steps unless you have an authorized paired handset.
4. Keep `downloads/`, `extracted/`, `local/` and `artifacts/` private. A successful host build does not complete the [device acceptance plan](../ports/fajita/README.md#validation-levels-and-evidence-reuse).
