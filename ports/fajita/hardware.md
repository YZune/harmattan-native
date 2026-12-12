# OnePlus 6T hardware build

[简体中文](hardware.zh-CN.md) · [Base build and device precautions](README.md) · [Standalone candidate](rom.md)

**Use the radio-free, offline build for device tests.** It includes Adreno scaling, the internal speaker and 6T Settings. It omits the cellular modem driver pack, calibration copy and wireless features. A separate USB Ethernet experiment has no device acceptance. Sessions last 2–30 minutes. Notes, appointments, volume and clock changes disappear on reboot. Persistent storage, calls, camera, suspend/resume and complete system audio remain unavailable. Do not rely on this port for calls, wakeup alarms or the only copy of any data.

Two RAM rehearsals entered **Qualcomm CrashDump Mode** after modem startup and before the first scan. The first enabled the radio automatically. The second ran for about 26 minutes with the modem off, waited for manual confirmation and idle audio, then lost USB status after a successful modem start request. No modem-ready or WLAN module load message was received in that run. Both checks on return to fastboot found the previous A/B state unchanged. Neither session passed. The last status cannot identify the cause. Stop on a crash, interrupted report, battery problem or unexpected slot state. Preserve the private evidence and do not retry.

[Pairing](paired_boot.py), [payload transfer](receiver.py), standalone Wi-Fi builds and the [ROM checker](check_rom.py) reject the affected kernel and Wi-Fi combination. A different session length, run ID or payload wrapper cannot clear the hold. Do not run previous copies of the tools or images to work around it.

## On the phone

- Open **6T Settings** in the original Home. It shows time remaining, the scaling backend, playback state and brightness. Set brightness from 1 to 5. After about 60 seconds of inactivity it dims until touched. The display stays active throughout.
- **Sounds** offers one WAV alert and five original MP3 ringtones. Tap to play or stop. Volume 0 mutes playback and levels 1–5 are limited. During playback or on the Sounds page, press and release either volume key to adjust the level and show a temporary overlay. Otherwise, start with Volume Down and use either key within 3.2 seconds. Volume Up alone while idle retains the panel refresh function. Briefly press and release Power to request early return to fastboot.

### Wireless development history

The retained code is for offline analysis. The manual variant copied only `modemst1`, `modemst2`, `fsg` and `fsc` from this handset read-only into RAM for `rmtfs` after confirmation. The modem could register on a cellular network and stay on until reboot. Disconnecting Wi-Fi did not stop it.

Earlier builds supported manual selection among up to 24 visible networks, WPA2-Personal with CCMP, on-phone key input and IPv4 DHCP. The HTTPS reader handled UTF-8 HTML or plain text, with a 512 KiB body limit and at most 64 KiB of extracted text. It checked certificates and hostnames, rejected embedded credentials and redirects, and skipped scripts and subresources. The USB reports did not include pages, network names, addresses or passwords. The site and network could observe the corresponding traffic.

## Build and verify

From the repository root, follow the [base guide](README.md) to prepare `P`, `D`, `PANEL_USB_ID`, the original ext4, packages, headers from the current `sdk_headers.py` and the panel modules. Earlier header sets may lack Qt classes. Provide `glslangValidator` with `-V` and `--vn`, optionally via `GLSLANG_VALIDATOR`. Set `HW_SOURCE` to a local directory containing the exact inputs in the separate `hardware.packages` lock in [inputs.json](inputs.json). The tools verify and copy inputs offline. Use a fresh directory for each build.

```sh
python3 -B "$P/collect_packages.py" --hardware
python3 -B "$P/collect_packages.py" --hardware --source "$HW_SOURCE" --out "$D/hw-cache"
fajita_hardware_build() {
  python3 -B "$P/build.py" --rootfs "$D/retail/retail-rootfs.ext4" \
    --ams641rw "$D/panel/fajita_ams641rw.ko" --panel-state "$D/panel/fajita_panel_state.ko" \
    --packages "$D/packages" --hardware "$D/hw-cache" --keyboard --system-ui \
    --power-context "$D/headers" --touch-context "$D/headers" --chinese "$@"
}
fajita_hardware_build --organiser --out "$D/offline" --panel-usb "$PANEL_USB_ID" --session-seconds 180
python3 -B "$P/verify.py" "$D/offline" --rootfs "$D/retail/retail-rootfs.ext4"
```

- With the build's compiler available, add `--check-shader` to `verify.py`. It compiles [scale.comp](scale.comp) separately and checks that the exact SPIR-V occurs once inside the packaged bridge. Different compiler versions can change this result. Runtime GPU evidence is checked independently.
- `--organiser` selects Clock and Calendar. Only the [self-contained build](rom.md) includes Clock by itself.
- `--session-seconds` defaults to 120 and accepts up to 1800. `--wifi` is retained only for offline development of USB builds. See the [standalone design](rom.md) for candidate and rehearsal modes.
- The base image contains early GPU firmware, programs and a fixed file list. Standard hardware builds put extra resources in `hardware.gz`. The host checks the image, manifest and payload, then sends it once over the serial link after matching the paired USB ID, run ID, clock and request. The phone checks the SHA-256 with kernel AF_ALG before expanding into RAM. The embedded list fixes names, modes and lengths. Do not concatenate images or send the payload with the generic receiver.
- Independently verify `image_sha256` and `panel_usb_id` in the existing [private pairing profile](README.md). Add `hardware_sha256` (`hardware.sha256` from `manifest.json`) and the boolean `wifi_calibration_readonly`. Set it to `false` and leave out `manual_wifi` and `usb_network`. No pairing field overrides the hold. Never trust a profile generated from an unchecked manifest.

This command checks only local files. `OFFLINE_PROFILE` points to the private profile.

```sh
python3 -B "$P/paired_boot.py" "$D/offline" --profile "$OFFLINE_PROFILE" --panel-status "$D/offline-status"
```

With separate authorization and after meeting the [device requirements](README.md), append `--fastboot "$FASTBOOT" --check-phone` for a read-only check. With explicit permission for this temporary boot, replace `--check-phone` with `--boot`. Use a new `--panel-status` directory every time. Keep USB connected. The paired launcher repeats the model, unlock, battery and A/B checks before launch and on return. An acknowledgement, disconnection or reboot alone cannot pass a full session.

```sh
python3 -B "$P/verify.py" "$D/offline" --rootfs "$D/retail/retail-rootfs.ext4" \
  --capture "$D/offline-status" --require-hardware
```

Use `--require-hardware` for the radio-free build. Other wireless checks describe offline analysis of recorded manual-mode sessions only. A passed log check cannot lift the hold.

| Option | Evidence in addition to display, paired return, Adreno and speaker path |
| --- | --- |
| `--require-radio-idle` | Wi-Fi included but never requested, with no calibration copy |
| `--require-hardware` | Radio-free builds need no wireless evidence. Wi-Fi builds require ordered manual activation and a nonempty list |
| `--require-connection` | Manual connection request followed by association and an IPv4 lease |

## USB network experiment

This separate **host-tested only** mode can request an IPv4 address from a trusted computer sharing its connection over USB Ethernet. It uses [Linux CDC ECM](https://docs.kernel.org/usb/gadget-testing.html#ecm-function) in addition to the paired ACM serial port. It omits the cellular modem, calibration inputs, Wi-Fi drivers and supplicant. It is incompatible with storage diagnostics, acoustic testing and ROM modes.

```sh
fajita_hardware_build --organiser --out "$D/usb-net" --panel-usb "$PANEL_USB_ID" \
    --usb-network --session-seconds 300
python3 -B "$P/verify.py" "$D/usb-net" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

The computer can see a new Ethernet adapter as soon as USB enumerates. Neither the build tools nor the launcher change host routes, sharing or firewall settings. Whether macOS offers this particular adapter in [Internet Sharing](https://support.apple.com/en-ie/guide/mac-help/mchlp1540/27/mac/27) is untested. Do not assume a functioning Internet connection. A future device experiment requires separate authorization and a matching private profile with `usb_network` set to `true` and `wifi_calibration_readonly` set to `false`.

On the phone, the interface starts down. Opening **6T Settings → USB network** sends no DHCP request. **Connect** requests an address on `usb0` only. **Disconnect**, timeout, carrier loss or lease loss withdraws the address, route and DNS configuration. No automatic reconnection follows. The HTTPS reader uses the lease. The forwarding computer can observe network traffic. The status report contains only fixed events, never MAC addresses, IP addresses, URLs or page data. For this build `--require-hardware` checks enumeration on the phone and reader startup. Adding `--require-connection` requires an ordered manual request and DHCP lease. Neither establishes browsing success. [Host tests](tests/usb_network.c) simulate these transitions in a temporary directory.

## Evidence and limits

The [bridge](bridge.c) uses XDamage to skip unchanged reads, preferring a private MIT-SHM surface with ordinary readback as fallback. Qt 4 still rasterizes in software. Mesa Turnip executes the [final scaling pass](scale.comp) on Adreno 630 from 480 × 854 to a centered 1080 × 1922. It checks pixels against the CPU on the first GPU frame and periodically thereafter, with a fallback on failure. Counters, timings and framebuffer readback cannot establish latency or physical visibility.

The [audio service](sound.h) connects ARM32 clients, a local PulseAudio socket, a 48 kHz pipe, ADSP, WCD934x and TFA9894. Verification checks application and hardware pointer progress, active frames and drain. Earlier successful writes left the hardware pointer stationary and the speaker silent. After direct PCM writes and progress checks a listener confirmed the ringtone. A separate authorized `--acoustic-check` also detected the reference using the handset microphone. This requires a separate radio-free test build and `acoustic_check` set to `true` in its profile. The test device tree adjusts the microphone route. It samples for at most three seconds, compares the background and reference in RAM and reports only test and restoration status. Regular images omit capture.

A person confirmed address entry and readable page content on an earlier build with a manual connection and a lease. Its Settings pixel check failed, so that session did not pass full acceptance. An IPv4 lease alone cannot prove internet access. The [station test](tests/station.c) exercises manual selection, address loss and renewal, timeout, rejection of stale requests and forgetting a network using simulated local services. The optional host test `python3 -B ports/fajita/tests/run_reader.py --sanitizers --loopback` uses an ephemeral certificate and loopback address to check parsing, TLS, size and time limits. X11 host tests also need XDamage development files. Run `python3 -B ports/fajita/tests/run_windows.py --sanitizers --keyboard-stress` to check 2,048 keyboard transitions over a synthetic settings window. It moves the candidate bar, changes the input area, verifies focus and alternates ordinary reads with MIT-SHM when available. These tests cannot establish physical interaction.
