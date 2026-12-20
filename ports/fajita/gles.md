# Rust object management for the 6T GLES worker

[简体中文](gles.zh-CN.md) · [Linux 7.3.9](linux739.md) · [Motion checks](mcompositor.md) · [Validation levels](README.md#validation-levels-and-evidence-reuse)

## Edit and check

Run from the repository root with Python 3.12+, Git, a host C compiler and Rust. The tested Rust toolchain is 1.100.1 with the host standard library and the `aarch64-unknown-linux-musl` target. With rustup, preinstall the target for the selected toolchain using `rustup target add aarch64-unknown-linux-musl`. [The build](toolchain.py) checks `FAJITA_RUSTC`, then `local/rust-1.100.1/bin/rustc`, then `rustc` on PATH. The compiler and target libraries stay outside Git. No Cargo registry or download is used during a build.

```sh
P=ports/fajita
python3.12 -B "$P/check_gles.py"
```

This runs the [Rust tests](gles/tests.rs), [C ABI tests](tests/gles_objects.c), GLES wire and pixel tests, AppGL checks, 7.3.9 scanout tests, Desktop replay checks, cache and pairing tests, and an ARM64 static library build in parallel. The cache test needs Clang and LLD. If `ld.lld` is missing from PATH, this test group also looks for the LLD driver bundled with the selected Rust compiler. Image builds still use the configured cross toolchain. The [MCE touch stream test](linux739.md#mce-touch-activity) uses pkg-config and host GLib development files. Skips appear in the summary. Use this during editing without firmware, a display or the phone. After staging the intended files, add `--index` to run the [source check](../../README.md#check-the-source-offline) once the tests pass. The tests use the working tree. The source check reads the index. Shared rendering changes still need L4 hardware acceptance.

For the broader 7.3.9 check, include the app and system service tests, Motion, native helpers, image inputs, transport and replay verification. This includes the quick set once. Both modes exercise the [input deadlines](ime_deadline.h) with simulated scanout timing. The [Xvfb check](README.md#validation) additionally exercises real X11 notifications. After staging, run the following command.

```sh
python3.12 -B "$P/check_gles.py" --extended --index
```

## Build one 7.3.9 RAM image

Use the verified bundle and private inputs from the [7.3.9 build](linux739.md#reproduce-offline). Set `RUN` to a new directory for each run. Keep the private cache separate. The case selector requires `--linux-739`, selects the original Chinese desktop, the 150 second session and parallel XZ, and rejects conflicting replay modes. For example, start with the AppGL diagnostic.

```sh
CASE=appgl
ROOTFS="$D/retail/retail-rootfs.ext4"
python3.12 -B "$P/build.py" --linux-739 "$D/k739/bundle" --replay-739 "$CASE" \
  --rootfs "$ROOTFS" --packages "$D/packages" --hardware "$D/hw-cache" \
  --power-context "$D/headers" --touch-context "$D/headers" \
  --mcompositor "$D/mesa/install/usr" --xorg-inputs "$DUMMY_INPUTS" \
  --panel-usb "$PANEL_USB_ID" --build-cache "$D/build-cache" --out "$RUN"
```

The [case list](retail_ui.py) includes `motion`, `desktop`, `apps`, `settings`, each named diagnostic and `retina` for the double-resolution raster diagnostic. For an offline image check alone run `python3.12 -B "$P/verify.py" "$RUN" --rootfs "$ROOTFS" --check-shader`.

## Run and verify one paired replay

Follow the [phone precautions](README.md#physical-device-precautions) and [isolated UI check](retail-ui.md#isolated-ui-check). Set `PROFILE` to a fresh private profile independently pinning the paired phone, A/B state, USB identity, exact image and hardware payload. For Settings, place the phone face up before boot with the proximity sensor clear for the [standby clock checks](linux739.md#mce-touch-activity). Keep USB connected and leave the handset untouched. The following command requests one temporary RAM boot.

```sh
python3.12 -B "$P/paired_boot.py" "$RUN" --profile "$PROFILE" --fastboot "$FASTBOOT" \
  --panel-status "$RUN/status" --rootfs "$ROOTFS" --replay-739 "$CASE" --boot --ui-check-once
```

The launcher matches the case, checks the image, embedded shaders and original files, then reads the paired phone state before consuming the one-use request. It repeats the device checks at transfer. After a complete report and paired return, it runs [the offline verifier](verify.py) with the image, original files, shaders, capture, hardware and matching probe. After verification the last line identifies the case, renderer, image and scanout counts, slot status and elapsed device time. Motion also writes a private `motion-review` directory. The command stops on failure. Preserve all records and never retry a consumed image. A probe counts only for that diagnostic. Four consecutive Desktop passes still require four fresh images. Panel reports cannot establish visibility, physical touch, sound or haptics.

## Ownership and failure handling

The [C worker](gles-worker.c) owns EGL, GBM, Mesa calls, pbuffer handoff and dispatch. Its [private C interface](gles_objects.h) uses one opaque store per worker and integer context tokens. Calls are synchronous on that worker's dispatch thread. The [FFI layer](gles/lib.rs) holds no channel pointers between calls. The [allocator](gles/runtime.rs) uses the worker's existing libc. The static library runs in ARM64 userspace. The kernel, ARM32 clients, shared packet format, original applications, mcompositor and Nokia Swipe need no Rust runtime.

- [Object tables](gles/objects.rs) distinguish reserved names, live instances and deleted instances held by bindings. Textures and renderbuffers share the EGL group's lifetime. Framebuffers belong to one context. Deleting a name can leave a different context or an unbound framebuffer referring to the earlier instance.
- [Buffer storage](gles/buffers.rs) tracks array, element and vertex attribute bindings. The last release runs with that group's context active. An upload prepares replacement bytes first and commits only on Mesa success. Checked byte ranges support unaligned little-endian indices.
- Both state modules forbid unsafe Rust. Tests cover genuine allocation failure, named AppGL faults, rollback, counter wrap, context isolation and immediate name reuse. Independent models check 100,000 texture operations and 20,000 buffer operations with fixed seeds. Device checks exercise EGL ordering, sampling times and pixels separately.
- The two ARM32 adapters share a SONAME. Their private link destinations follow the full guest path, and each probe links to its own adapter. The worker link cache includes the freshly compiled Rust archive. Compiler inputs, boot image identities, original files and returned reports remain subject to their normal checks.

## Local measurements

On an ARM64 Mac, three runs per mode with the same inputs gave these median wall times. They describe this checkout and toolchain. Both host sets cross-compile the ARM64 library. Each includes a suite of 13 Rust tests and the C ABI test, counted as two unittest entries. The serial and parallel measurements used the same test groups with one or five workers. No tests were skipped. Phone time is separate.

| Operation | Before | After |
|---|---:|---:|
| Quick host check, 144 entries | 5.31 s | 1.50 s |
| Extended host check, 360 entries | 23.97 s | 7.31 s |
| Same 518 staged files, one Git process per blob then one batch process | 4.16 s | 0.095 s |

One 7.3.9 AppGL build took 45.03 s with an empty private cache. Another took 19.46 s with that cache, including a fresh Rust archive. Checking the two images against the original filesystem and shaders took a further 6.31 and 7.22 s respectively. The AppGL worker grew from 84,344 to 102,208 bytes with the same four dynamic dependencies. A regular Desktop worker is 98,448 bytes and contains no AppGL fault points.

## Paired 7.3.9 observations

On 20 December 2026 the AppGL diagnostic passed allocation recovery, context sharing, pbuffer destruction failure and object collection. The final texture, renderbuffer and framebuffer counts were all zero. With the [input window scheduling fix](linux739.md#input-surface-updates) and [MCE input change](linux739.md#mce-touch-activity), four consecutive Desktop replays passed with 160 screenshots, 180 readbacks and 7,775 flips. From keyboard window mapping, the first paint took 196–212 ms and settling took 539–555 ms.

Motion matched all 181 active pages during the Home sweep. Of the original swaps during uninterrupted entries, 19 of 20 for Clock and 19 of 19 for Contacts matched distinct displayed pages. The [motion checks](mcompositor.md#what-qualifies-as-a-pass) allow one coalesced tick. Home flip interval P95 was 18 ms. Frame age P95 was 24 ms against a 34 ms limit. At displacements of +273.091, −273.091 and +273.091 px, the Calculator launch, Calculator raise and Contacts restore matched the earlier 7.3.9 C worker pixel for pixel below the status bar. Menu dismissals sampled different subpixel offsets on the original curve. No reference or time limit changed.

The 32 fresh [7.3.9 RAM cases](retail_ui.py) passed on the paired 6T. All used the same kernel, device tree and PR1.3 filesystem. The four Desktop images differed only in init and the D-Bus machine ID. The ordinary ARM64 worker was identical in 30 images. AppGL and Motion used their respective diagnostic builds. Each run verified the original mcompositor, Nokia Swipe and GLES in the same process, FD630 rendering, completed display updates, clean exit and unchanged A/B state.

| Scope | Runs | Images captured | Readbacks | Page flips |
|---|---:|---:|---:|---:|
| Desktop × 4, Motion, Apps and [Settings](linux739.md#mce-touch-activity) | 7 | 284 | 319 | 13,422 |
| Isolated diagnostics, including both raster resolutions | 25 | 249 | 357 | 18,692 |
| Total | 32 | 533 | 676 | 32,114 |

The first Wallpaper preflight could not find the paired phone. It stopped before issuing a request. Two independent read-only checks matched the handset and slot state. The table counts the subsequent run on a fresh verified image. Earlier failures and instrumented runs remain separate. The earlier C comparison used the same 7.3.9 kernel.

This covers the offline RAM portion of L4. Power [requires a resident rehearsal](build.py) and was outside this run, as were the earlier kernel and any installed build. Automated playback cannot confirm physical visibility, touch, sound or vibration.
