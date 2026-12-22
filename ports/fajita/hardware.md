# OnePlus 6T hardware build

[简体中文](hardware.zh-CN.md) · [Base build and device precautions](README.md) · [Standalone candidate](rom.md)

**Use the radio-free, offline build for routine device tests.** It includes Adreno scaling, the internal speaker and the original Settings app on Home. It omits the cellular modem driver pack, calibration copy and wireless features. A separate USB Ethernet experiment has no device acceptance. Sessions last 2–30 minutes. Notes, appointments, volume and clock changes disappear on reboot. Only the [opt-in resident desktop](resident.md#persistent-mydocs) can retain MyDocs. Calls, camera, suspend/resume and complete system audio remain unavailable. Do not rely on this port for calls, wakeup alarms or the only copy of any data.

Three RAM sessions entered **Qualcomm CrashDump Mode** after modem startup and before the first scan. The first enabled the radio automatically. The second ran for about 26 minutes with the modem off, waited for manual confirmation and idle audio, then lost USB status after a successful modem start request. No modem-ready or WLAN module load message was received in that run. The [third incident](#failed-passive-scan) followed WLAN module loading. All three returned to fastboot with unchanged A/B state and failed acceptance. The last status cannot identify the cause. Stop on a crash, interrupted report, battery problem or unexpected slot state. Preserve the private evidence and do not retry.

[Pairing](paired_boot.py), [payload transfer](receiver.py), standalone Wi-Fi builds and the [ROM checker](check_rom.py) reject ordinary Wi-Fi images with the affected kernel. Older passive scan images are blocked. The [single passive scan](#single-passive-scan) requires a new build and separate driver evidence. Only the dedicated [manual hotspot check](#manual-hotspot-connection) may attempt a connection. A different session length, run ID or payload wrapper cannot clear the hold. Do not run previous copies of the tools or images to work around it.

## On the phone

- [Settings](retail-ui.md) opens the original control panel. On the paired desktop, press Power briefly to lock or wake. Hold it while unlocked to preview the PR1.3 shutdown and leave the temporary boot.
- The separate hardware diagnostic uses **6T Settings** to report time remaining, scaling, playback and brightness. The desktop uses only the PR1.3 control panel. Its initial display timeout is 30 seconds.
- Volume 0 mutes playback. Levels 1–5 are limited. On the offline desktop, [sysuid](desktop.md) owns the key overlay. Volume Up can refresh the panel manually only in the separate hardware diagnostic.

### Wireless development history

The [revised startup sequence](modem.h) keeps the explicit confirmation, idle audio check and one attempt per session. Only `modemst1`, `modemst2`, `fsg` and `fsc` are read from this handset into RAM for `rmtfs`. The modem may register on a cellular network and stay on until reboot, even after a timeout or Wi-Fi disconnect. The revised general Wi-Fi build with the web reader has only been tested on the host. The [manual hotspot check](#manual-hotspot-connection) excludes the reader.

1. The old wireless pack omitted the IP Accelerator (IPA) driver and firmware selected by the 6T device tree. The new pack adds `ipa.ko` and `ipa_fws.mbn` from the [locked inputs](inputs.json). Before powering the modem, the service checks the guarded RMTFS memory window, disables automatic recovery on the offline modem only and loads IPA.
2. The [QRTR monitor](qrtr_watch.h) waits for the local PD mapper, TFTP and IPA services, then a fresh RAM-backed RMTFS registration. A live process alone cannot authorize power-up.
3. Before loading WLAN, the service requires a running modem, remote IPA and WLAN firmware services, and a registered, administratively down `rmnet_ipa0` after the [initial IPA handshake](https://gitlab.com/sdm845-mainline/linux/-/blob/sdm845-6.16.7-r0/drivers/net/ipa/ipa_qmi.c). It never configures cellular data. A timeout or lost prerequisite stops wireless work without restarting the modem. If the modem may already be running, the controller leaves the RAM file service alone.

The verifier keeps the earlier manual reports separate from the new `modem_ipa` evidence. Neither the missing IPA inputs nor the startup timing has been established as the cause of the crashes. The general Wi-Fi hold remains in force.

Earlier builds supported manual selection among up to 24 visible networks, WPA2-Personal with CCMP, on-phone key input and IPv4 DHCP. The HTTPS reader handled UTF-8 HTML or plain text, with a 512 KiB body limit and at most 64 KiB of extracted text. It checked certificates and hostnames, rejected embedded credentials and redirects, and skipped scripts and subresources. The USB reports did not include pages, network names, addresses or passwords. The site and network could observe the corresponding traffic.

## Build and verify

Every `--hardware` build links the [scanout queue](scanout.md) into the ARM64 display bridge. Prepare the [Rust toolchain](gles.md#edit-and-check) with the `aarch64-unknown-linux-musl` target. With `--mcompositor`, also install `armv7-unknown-linux-gnueabihf` for the ARM32 EGL adapters.

From the repository root, follow the [base guide](README.md) to prepare `P`, `D`, `PANEL_USB_ID`, the original ext4, packages, headers from the current `sdk_headers.py` and the panel modules. Earlier header sets may lack Qt classes. Provide `glslangValidator` with `-V` and `--vn`, optionally via `GLSLANG_VALIDATOR`. Set `HW_SOURCE` to a local directory containing the exact inputs in the separate `hardware.packages` lock in [inputs.json](inputs.json). The tools verify and copy inputs offline. Use a fresh directory for each build.

For the desktop, refresh older caches in a new directory. The current locks include Qt Mobility light, proximity, acceleration and orientation headers, libssc, HexagonRPC and their dependencies. The [sensor service](services.md) uses the same offline desktop for paired and resident builds. Only the sensor DSP firmware and board configuration are added to the existing offline hardware selection.

For any desktop build, prepare the [startup decoder packages and host tools](retail-ui.md#building-and-checking). The collector handles APKs. After creating the fresh hardware cache, put the two locked armel packages in its top level before invoking `fajita_hardware_build`.

```sh
python3 -B "$P/collect_packages.py" --hardware
python3 -B "$P/collect_packages.py" --hardware --source "$HW_SOURCE" --out "$D/hw-cache"
# For the desktop, add the two original .deb files to "$D/hw-cache" now.
fajita_hardware_build() {
  python3 -B "$P/build.py" --rootfs "$D/retail/retail-rootfs.ext4" \
    --packages "$D/packages" --hardware "$D/hw-cache" --keyboard --system-ui \
    --xorg-inputs "${DUMMY_INPUTS:-$D/packages/xorg}" \
    --power-context "$D/headers" --touch-context "$D/headers" --chinese "$@"
}
# Prepare the pinned Mesa prefix as described in mcompositor.md.
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --out "$D/offline" --panel-usb "$PANEL_USB_ID" --session-seconds 180
python3 -B "$P/verify.py" "$D/offline" --rootfs "$D/retail/retail-rootfs.ext4"
```

These commands use the default development kernel 7.3.9. Its verified bundle is selected in order from `--linux-739 DIR`, `HARMATTAN_LINUX_739` and `$D/packages/linux-739`. Build the bundle with [build_linux739.py](linux739.md#reproduce-offline). A missing or incomplete bundle stops before creating an output directory. To build the historical 6.16.7 image, pass both `--ams641rw "$D/panel/fajita_ams641rw.ko"` and `--panel-state "$D/panel/fajita_panel_state.ko"` and do not pass `--linux-739`. This pair is only for explicit legacy builds and cannot be mixed with 7.3.9.

- Use `--check-shader` with the build compiler. It recompiles [scale.comp](scale.comp) and, for the desktop, [card.comp](card.comp). Each applicable SPIR-V module must occur exactly once in the bridge.
- `--mcompositor PREFIX` includes Home, Clock, Calendar, the keyboard, Settings and the original window manager.
- `--session-seconds` defaults to 120 and accepts up to 1800. `--wifi` is retained only for offline development of USB builds. See the [standalone design](rom.md) for candidate and rehearsal modes.
- The base image contains early GPU firmware, programs and a fixed file list. Standard hardware builds put extra resources in `hardware.gz`. The host checks the image, manifest and payload, then sends it once over the serial link after matching the paired USB ID, run ID, clock and request. The phone checks the SHA-256 with kernel AF_ALG before expanding into RAM. The embedded list fixes names, modes and lengths. Do not concatenate images or send the payload with the generic receiver.
- Independently verify `image_sha256` and `panel_usb_id` in the existing [private pairing profile](README.md). Add `hardware_sha256` (`hardware.sha256` from `manifest.json`) and the boolean `wifi_calibration_readonly`. Set it to `false` and leave out `manual_wifi` and `usb_network`. No pairing field overrides the hold. Never trust a profile generated from an unchecked manifest.

This command checks only local files. `OFFLINE_PROFILE` points to the private profile.

```sh
python3 -B "$P/paired_boot.py" "$D/offline" --profile "$OFFLINE_PROFILE" --panel-status "$D/offline-status"
```

For an offline interactive session on the [paired phone](README.md#physical-device-precautions), append `--fastboot "$FASTBOOT" --boot` directly. Use `--check-phone` instead of `--boot` for a read-only check. Use a new `--panel-status` directory every time. Keep USB connected. The paired launcher repeats the model, unlock, battery and A/B checks before launch and on return. An acknowledgement, disconnection or reboot alone cannot pass a full session.

```sh
python3 -B "$P/verify.py" "$D/offline" --rootfs "$D/retail/retail-rootfs.ext4" \
  --capture "$D/offline-status" --require-hardware
```

Use `--require-hardware` for the radio-free build and dedicated diagnostics. Use `--require-connection` for the dedicated hotspot check. Historical station sessions remain available for offline analysis. A passed log check cannot lift the hold.

| Option | Evidence in addition to display, paired return, Adreno and speaker path |
| --- | --- |
| `--require-radio-idle` | Wi-Fi included but never requested, with no calibration copy |
| `--require-hardware` | Radio-free builds need no wireless evidence. The driver check requires individual load receipts and a down interface. Historical station reports require manual activation and a nonempty list. The single passive scan requires both observation windows, scan completion and a nonzero count |
| `--require-connection` | Manual connection request followed by association and an IPv4 lease |

## Offline board checks

Three standard-library modules run the host checks offline. [fdt.py](fdt.py) parses and validates compiled FDT v17 blobs. [moduleinfo.py](moduleinfo.py) reads real ELF `.modinfo` sections and checks their dependency graph. [board.py](board.py) combines selected DT nodes, IKCONFIG and the actual `.ko` files. None of them connects to the phone, runs on-device code or changes the input lock.

Compare two DTBs with a stable path-sorted report of key property changes:

```sh
python3 -B ports/fajita/fdt.py diff left.dtb right.dtb
# The leading `diff` is optional. Add --property NAME for another property.
```

`fdt.py` requires FDT version 17 with `last_comp_version` 16. It checks block bounds, 4/8-byte alignment and padding, the memory-reservation terminator, reservation overlap and 64-bit overflow, duplicate nodes and properties, node property order, `FDT_END` and NUL string lists. The strings block does not need 4-byte alignment. An empty strings block is valid when no properties exist. Node enablement includes every ancestor without recursive traversal. The comparison ignores phandle numbering. It reports a moved disabled node as a removal and an addition without requiring its firmware file to exist.

`build.py` and `verify.py` pass the verified boot tree and hardware `records` to `board.verify`. They pass the decompressed kernel bytes directly to IKCONFIG extraction. `build_linux739.py` uses the same DTB, configuration and module checks for its bundle. `packages.kernel_module` validates old `.ko.zst` entries with the original `.ko` basename.

`moduleinfo.py` requires a real little-endian ELF64 `ET_REL` AArch64 object. It checks ELF version 1, 64-byte ELF and section headers, and a bounded section table. It reads module metadata only from the `.modinfo` section and validates the module name, release and normalized dependencies. It can be called separately for different checks. It rejects missing, duplicate, reversed or cyclic dependencies in the explicit load order. These checks validate selected board constraints, not every peripheral.

The configuration checks cover `ARM64=y`, `MODULES=y` and `QCOM_GPI_DMA=m`. Selected in-kernel modules must match the Kconfig option that builds them, including `qcom_common` with `CONFIG_QCOM_RPROC_COMMON=m` and `qcom_q6v5` with `CONFIG_QCOM_Q6V5_COMMON=m`. External `fajita_*` drivers are exempt from Kconfig mapping and checked by their own module rules. `INPUT_UINPUT=m` and `CRYPTO_USER_API_HASH=m` are required when `uinput` or `algif_hash` is selected. The old kernel requires `REGULATOR_QCOM_REFGEN=m` and `INPUT_QCOM_SPMI_HAPTICS=m`. The 7.3.9 kernel requires `REGULATOR_QCOM_REFGEN=y` and `INPUT_QCOM_PMI8998_HAPTICS=n`. For the storage survey, recovery and resident paths, the 7.3.9 kernel also requires built-in `SCSI=y`, `BLK_DEV_SD=y`, `EFI_PARTITION=y`, `SCSI_UFSHCD=y`, `SCSI_UFSHCD_PLATFORM=y`, `SCSI_UFS_QCOM=y`, `PHY_QCOM_QMP=y`, `PHY_QCOM_QMP_UFS=y`, `F2FS_FS=y`, `FS_ENCRYPTION=y`, `FS_ENCRYPTION_INLINE_CRYPT=y`, `BLK_INLINE_ENCRYPTION=y` and `SCSI_UFS_CRYPTO=y`. Config failures name the option and the module path when a module is selected.

A centralized binding table checks selected `.ko` files against real `.modinfo` aliases and enabled DT nodes. The table covers `rmi_i2c`, `bq27xxx_battery_i2c`, optional `qcom-spmi-rradc` and `qcom_smbx`, `snd-soc-sdm845`, `snd-soc-tfa98xx`, `qcom_q6v5_pas`, desktop `fastrpc`, the old selected modem, IPA and ATH10K drivers, and the external `fajita_vibra` driver. Each required `.modinfo` alias must contain the exact `of:N*T*C<compatible>` entry. The matching node must contain the compatible string, and the node and its ancestors must be enabled. The disabled `gpi` node is not generalized into an enabled requirement.

Both DTBs require `syna,clip-y-high = 2339`. The old DTB also requires `syna,clip-x-high = 1079`. The 7.3.9 DTB removes that property. The 7.3.9 DTB requires the enabled `/soc@0/regulator@ff1000` node with compatible `qcom,sdm845-refgen-regulator`. It also requires enabled `/soc@0/ufshc@1d84000` (`qcom,sdm845-ufshc`) and `/soc@0/phy@1d87000` (`qcom,sdm845-qmp-ufs-phy`) nodes for the same storage paths. Wi-Fi requires an enabled MSS node even when `modem_check` is absent. Hardware packs require the TFA firmware `lib/firmware/tfa98xx.cnt`. The checks cover the GPU, ADSP, SLPI and CDSP nodes and the selected firmware and module boundaries, but not every peripheral.

The runtime load order is explicit. In 7.3.9 desktop hardware packs the groups load in the order `common -> sensors -> audio`. Dedicated non-desktop 7.3.9 hardware for the `--rescue-copy --storage-survey --boot-audit` build omits the sensors group and loads only `common -> audio`. `--install-plan` is a separate maintenance build with the same non-desktop hardware groups. The ordinary 7.3.9 storage survey uses the original desktop together with `--mcompositor PREFIX --storage-survey --boot-audit`. In 6.16.7 the groups load in the order `common -> audio -> sensors`. In both releases `fajita_panel_state` loads before the hardware groups. `algif_hash` and `fajita_panel_state` are independent, so their relative order is not fixed. Both must have no external dependencies. `uinput` loads at the UI stage after the hardware groups. `fajita_vibra` loads after `uinput`. Optional power modules load before the hardware groups. Disabled IPA, MSS and Bluetooth nodes on 7.3.9 are still checked for compatible and disabled status, including ancestors. Their `firmware-name` property is optional; when present it must be a valid FDT string list, and path changes are shown by `fdt.py diff` rather than treated as board failures. The package and DTB digest locks remain independent checks. No CDSP firmware file is required. External `fajita_trial` slots are limited to root-level `trial-1.ko` and `trial-2.ko`, and `fajita_amp.ko` is the only other root-level extra module.

The device tree format follows the [Devicetree Specification](https://devicetree-specification.readthedocs.io/en/stable/flattened-format.html). `.modinfo` is produced by Linux [modpost](https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/scripts/mod/modpost.c). The structured comparison and module dependency approach was informed by [PaeoniaOS/gki-sdk](https://github.com/PaeoniaOS/gki-sdk) and implemented independently with no copied source or external dependency.

## Modem diagnostics with Wi-Fi excluded

These diagnostics use separate paired RAM builds. None includes a Linux WLAN driver, supplicant, network client or web reader. They cannot be combined with other hardware experiments, ROM modes or Wi-Fi. Use a fresh output directory for each run. The earlier CrashDump risk still applies.

1. Add `--modem-check preflight --session-seconds 120` to the offline build above. Keep its private profile in `profile.json` inside that build directory, set `modem_check` to `preflight` and `wifi_calibration_readonly` to `false`, and use the new `status/` subdirectory for `--panel-status`. The [preflight](modem_preflight.h) loads the reset, modem and IPA drivers and checks the host services. It omits modem firmware, the calibration reader, the RMTFS daemon and the modem state writer. Verify the original filesystem, shader, full capture and paired return with `--require-hardware`. At least 60 seconds of offline samples are required.
2. After a successful preflight, use `--modem-check power --session-seconds 300`. Pin the new image and pack separately. Set `modem_check` to `power`, `wifi_calibration_readonly` to `true` and `preflight_sha256` to the previous verified base image digest. Omit `manual_wifi` and `usb_network` in both profiles. Pass `--preflight` with the previous build directory to the paired launcher. It checks the prior capture, matching phone, A/B state, panel, kernel and device tree. It creates `status/power-requested` in the preflight directory before transfer, even if the attempt subsequently fails. Preserve that record.
3. On the phone, **6T Settings → Modem test → Power on once** is available only with at least a minute left. Without confirmation the modem stays off. Keep USB attached through the automatic return. Verify with `--require-hardware` as above. The verifier requires a single start, the remote IPA service, a registered but down `rmnet_ipa0`, and at least 30 seconds of consecutive monitoring. This measures short-term operation only. It cannot certify long-term stability, cellular registration, Wi-Fi or what a person saw on screen.

### Host-authorized diagnostics

Use these builds when the task calls for an unattended modem test. Each consumes a new verified preflight from step 1. Follow step 2 with the exact mode below in both `--modem-check` and the profile. The ordinary `power` build still requires a tap. Host builds have no power button in Settings. Only supply the matching one-use option with `--boot`. The paired launcher and the payload sender both check it.

| Mode | Seconds | One-use option | What is measured |
| --- | --- | --- | --- |
| `host-power` | 300 | `--host-power-once` | Same pack as `power`, no WLAN firmware |
| `host-wlfw` | 300 or 1800 | `--host-wlfw-once` | Adds only `wlanmdsp.mbn` to the pack and requires continuous WLFW service presence alongside IPA |

The [host test](host_power.h) accepts only the verified pack. PID 1 checks USB, battery, kernel monitoring, graphics, audio and application startup before it grants one short-lived permission in RAM. The device can still register on a cellular network. The session leaves cellular data down and never scans for Wi-Fi. A lost USB link, monitor failure or a detected fatal event ends the observation early if Linux can still respond. A hard CrashDump may require physical keys.

The [controller](modem.h) rechecks the active USB connection and root-owned permission before copying calibration into RAM and again immediately before the start write. The five-second window begins when the controller asks PID 1 for permission. PID 1 revokes it on exit. A failed check stops the attempt. These checks cannot cancel a write already in progress. Earlier host builds without this second check are now restricted to offline review.

The [receiver](receiver.py) saves each complete cumulative report matching this run and its clock sample. It syncs new bytes and a private `timeline.jsonl` entry with the length, digest and monotonic arrival time. [Verification](verify.py) checks each prefix and compares the host intervals with the device samples. A host-authorized test needs coverage through the end and at least 240 or 1740 seconds of monitoring, respectively. Preserve interrupted reports for diagnosis. They cannot qualify a new attempt.

For a modem, driver, passive scan or hotspot check, including an interrupted one, use the [offline review](radio_review.py) on the original private files. It checks the pinned image, payload, run, boot clock, initial phone state and available return record. It reports only known events, counters and timings. `received_ms` is the first host receipt of a complete USB report containing the event, relative to the start of the journal. For older reports it is unknown. A missing return stays unknown. The review cannot establish a CrashDump or replace full capture verification.

```sh
python3 -B "$P/radio_review.py" "$BUILD" --profile "$BUILD/profile.json" --capture "$BUILD/status"
```

### OnePlus 6T results

**First attempt failed.** The preflight passed with 11 offline samples spanning 100.231 seconds. The following 300-second session recorded one manual start, then `MODEM failed=4 services=31`. All four local services and remote IPA were present. The check waited for the WLAN firmware service (WLFW) even though the image omitted WLAN firmware. The report lacked a separate IPA link observation. The display session finished normally, four subsequent driver reports showed zero crashes, and the paired A/B state was unchanged on return.

**The revised modem-only check passed on 2026-12-13.** It checks the IPA link independently of WLFW and records the link state on failure. A fresh preflight recorded 11 offline samples over 100.300 seconds. During the 300-second RAM session, one manual start reached `MODEM ready=1 ipa=1 link_down=1`. All 28 samples over 271.098 seconds showed the modem running, RMTFS available and the IPA interface registered but down. Four driver reports after startup showed zero crashes. The phone returned automatically to fastboot with unchanged A/B state. This short run did not reproduce CrashDump or establish the cause of the earlier crashes. Wi-Fi still requires WLFW. General Wi-Fi boot remains on hold.

**Paired tests after the scan incident, 2026-12-13.** Each run below had its own verified 120-second preflight without modem power. Each preflight recorded 11 offline samples over more than 100 seconds. Each powered run used one start. The modem, RMTFS and IPA checks remained valid, and the data link stayed down. WLFW was required only in the firmware tests. All of these runs returned automatically to fastboot with unchanged A/B state.

| Build | Session | Monitored after readiness | Samples | Driver reports after start |
| --- | ---: | ---: | ---: | ---: |
| Modem only | 300 s | 271.304 s | 28 | 5 |
| With WLAN firmware | 300 s | 271.352 s | 28 | 5 |
| With WLAN firmware and measured handshake | 1800 s | 1765.878 s | 177 | 30 |
| WLAN firmware, measured handshake and pre-start USB recheck | 300 s | 270.996 s | 28 | 5 |

The long run recorded 41 readiness samples over 4.054 seconds with a maximum gap of 103 ms. The host received 307 distinct reports. No driver report recorded a crash, fatal error or timeout. The tests omitted all seven Linux WLAN modules. They did not exercise interface creation, scanning, association or Internet access. No one confirmed visibility or touch during these tests. These results do not clear the Wi-Fi hold.

Only the last run used the revised USB and permission checks. The normal path was exercised on the phone. Loss of USB, revocation and expiration before the start write were simulated on the host. The tests did not deliberately disconnect a running phone.

## Manual WLAN driver check

This paired 300-second RAM build (`--wlan-driver-check --session-seconds 300`) can load the Linux driver once. It keeps `wlan0` down. The service contains no scanner, supplicant, DHCP client or web reader. Normal Wi-Fi and older passive scan builds stay blocked. The modem may register on a cellular network. **A hard CrashDump can still require a manual return to fastboot.** Someone must be at the phone for this test.

1. Verify the image and pack against the original filesystem and pinned inputs. Use a fresh, journaled, unpowered preflight and an independent successful `host-wlfw` session with the live USB recheck. Both must match the paired phone, A/B state, kernel and device tree.
2. In the private panel profile, pin the image and pack as usual. Set `manual_wifi`, `wifi_calibration_readonly` and `wifi_driver_only` to true. Pin the two evidence image digests in `preflight_sha256` and `wlfw_sha256`. Supply both `--preflight` and `--wlfw-evidence` with the respective build directories. Run `--check-phone` first, then `--boot --wlan-driver-once`. Both receipts are consumed before transfer, including on failure.
3. After startup checks pass, tap **6T Settings → WLAN driver test → Confirm load** with at least two minutes remaining. PID 1 requires touch input and a fresh power, USB and startup check. The service verifies the permission and radio prerequisites before each module. Each insertion has a separate start and completion marker. The host journals these and fixed kernel event categories.
4. Leave USB connected through the automatic return. Use `--require-hardware` and check the paired return. Acceptance requires the driver binding, PHY and a registered, down interface with at least 60 seconds of live monitoring through the end. An interruption, scan, connection, kernel fault or GPU fallback fails the test. Do not retry.

**2026-12-13, one physical driver check passed.** An independent preflight recorded 11 offline samples over 100.348 seconds. The user confirmed the load on the phone. The controller sampled IPA and WLFW readiness 42 times over 4.099 seconds with a maximum gap of 102 ms. The host received separate start and completion reports for all seven modules. The first interface-ready report arrived 4.583 seconds after the driver group receipt. That interval includes the programmed settling delay and USB delivery.

During this 300-second session, 27 samples covered 260.898 seconds with the modem and RMTFS running and `wlan0` registered and down. The user confirmed the ready message on the screen. All 94 USB report prefixes verified. Four driver reports after power-up showed no crash, load failure, timeout or fatal error. There was no GPU fallback. Both runs returned automatically to fastboot with unchanged A/B state. No scan, association or network access was attempted.

The hardware payload matched the [failed trial](#failed-passive-scan) byte for byte. The startup sequence and monitoring changed together. This result does not isolate the cause of the earlier crashes or establish long-term stability.

## Single passive scan

Use the paired `--wifi-scan-check --session-seconds 300` RAM build with someone at the phone. It omits the supplicant, DHCP client and web reader. The modem may register on a cellular network. A hard CrashDump may still require manual recovery to fastboot.

1. Verify the new image and pack against the original filesystem and pinned inputs. The build must have `scan_recheck` and the matching guarded banner. Supply a fresh unpowered `--preflight` and a completed [driver check](#manual-wlan-driver-check) via `--driver-evidence`. Both must have verified USB journals, paired returns and matching phone, slots, kernel and device tree. The driver payload must match byte for byte.
2. Pin both new files in the private panel profile. Set `manual_wifi`, `wifi_calibration_readonly`, `wifi_scan_only` and `scan_recheck` to true. Pin the evidence images in `preflight_sha256` and `driver_sha256`. Use both evidence paths with `--check-phone` and again with `--boot --passive-scan-once`. Both receipts are consumed before transfer, even if the boot fails.
3. Wait for the startup checks. With at least 150 seconds left, tap **6T Settings → Wi-Fi scan test → Confirm scan** once. Keep USB connected through the return. The same driver checks run first. Four samples must show `wlan0` down for at least 30 seconds. The [scanner](wifi_scan.h) then brings it up and sends one nl80211 request with only the interface index. It waits for both acknowledgement and scan completion, then counts BSS records without reporting names or addresses. Multiple records can share a network name.
4. Verify the paired return and use `--require-hardware`. Acceptance requires a nonzero count and at least 60 seconds of live monitoring with no carrier through the end. Stop on any fault or interruption. Preserve the evidence and do not retry.

The phone shows a separate confirmation countdown. When it expires, the modem stays off. A normal desktop exit without confirmation fails scan acceptance. If the first touch came too late, one more manual test can use the original driver evidence. It requires a different verified image and a new preflight after the previous return. Pin the missed image in `expired_scan_sha256` and add `--expired-scan` with its build directory to both paired commands.

This option requires a complete, matching USB journal with the first touch received at least 160 seconds after display initialization. Any earlier touch, request, modem activity, interrupt, error or abnormal return disqualifies the previous run. The launcher preserves `scan-requested` and consumes `scan-after-expiry-requested` before transfer. No further extension is available.

**2026-12-13, confirmation expired.** In the first guarded build, the host received the first of seven touches 216.452 seconds after display initialization. All 47 reports verified. The phone returned to fastboot after 325 seconds with the same A/B state. There was no power request, calibration copy, WLAN driver load or scan. This run provides no BSS count or modem stability result.

**2026-12-13, one passive scan passed on the phone.** A new preflight recorded 11 offline samples over 100.263 seconds. With the new confirmation countdown, the user tapped **Confirm scan**. The modem, IPA and WLFW stayed ready for 41 samples over 4 seconds. All seven driver modules loaded. Four samples showed the interface down for 30.102 seconds. The host received the scan completion notification 4.514 seconds after the request marker. The kernel returned **20 BSS records**. The user confirmed that the phone displayed 20 results.

After the scan, 19 samples over 180.506 seconds showed no carrier. All 93 USB report prefixes verified. All four driver reports after modem startup showed no crashes, load failures, timeouts or fatal errors. There was no GPU fallback. The phone returned automatically to fastboot after 325 seconds. Both boots preserved A/B state. No association or DHCP request was attempted. This run does not establish long-term stability, isolate the cause of the three crashes or qualify normal Wi-Fi.

## Manual hotspot connection

This separate, attended 600-second RAM build uses `--wifi-connection-check --session-seconds 600`. The phone can still enter CrashDump and the modem may register on a cellular network. Use a trusted WPA2 Personal (CCMP) hotspot with permission from its owner. Keep USB connected.

1. Verify the image, pack and original filesystem. For the first check, pair the same phone, A/B state, kernel and device tree with a successful [single passive scan](#single-passive-scan) and a new unpowered preflight **after** its verified return. Pin the new image and pack separately. The connection pack adds the supplicant, DHCP client and their libraries. It excludes the web reader.
2. Set `manual_wifi`, `wifi_calibration_readonly` and `wifi_connection_only` to true in the private profile. Set `scan_sha256` and `preflight_sha256` to the two evidence image digests. Supply `--scan-evidence` and `--preflight` with the respective build directories to the paired tool for both `--check-phone` and `--boot --wifi-connection-once`. Both receipts are consumed before transfer.
3. After startup checks, tap **6T Settings → Wi-Fi connection test → Confirm start** with at least 240 seconds left. The same driver checks and 30-second down interval run first. A [single station session](station_trial.h) then requests a network list. Select a trusted WPA2 hotspot, enter the password only on the phone and tap **Connect** with at least 135 seconds left. No automatic join, saved credentials, periodic list refresh or web request. The USB report excludes network names, addresses and passwords.
4. Leave the connection undisturbed through the automatic return. Use `--require-hardware --require-connection` and verify the paired return. The host requires a single selection, a completed WPA2/CCMP association, DHCP, and live carrier and assigned IPv4 address checks for at least 60 seconds through the end. This check does not establish internet access. A disconnect, fault or interruption ends the trial. Preserve the private evidence and do not retry.

**Repeating a successful check.** A repeat check of the same client can use the previous verified connection once. Replace `scan_sha256` and `--scan-evidence` with `connection_sha256` and `--connection-evidence`. Omit previous stop evidence. The previous check must have held the lease through the end and returned with the expected A/B state. Use a new preflight after that return, a new run ID, a separately verified image and a fresh profile. The phone, build options, kernel, device tree, original filesystem, pack and client must match. Only `init` and the D-Bus machine ID may have different file digests because they depend on the run ID. The launcher consumes `next-connection-requested` and the new preflight receipt before transfer. Keep the manual confirmations and the 600-second limit.

**2026-12-13, first connection session stopped before selection.** Four samples showed the interface down for 30.101 seconds. The host received `WIFI failed=8` 2.680 seconds after the station scan marker. This shared error could indicate a control event or a listener failure. No list, selection, authentication request or lease was recorded. All 54 report prefixes verified. The phone returned to fastboot after 98 seconds with the same A/B state. This failed session cannot qualify as a connection.

The revised listener distinguishes a scan result from the absence of a matching saved profile. [An example with wpa_supplicant 2.11](https://www.nxp.com/docs/en/reference-manual/RM00297.pdf#page=62) shows both events together. The old error cannot identify the exact event. The new build requires `station_events` and the `events=2` banner. After selection, a missing target or disconnect still ends the trial.

Only that specific controlled exit qualifies for a follow-up test with a new build and a fresh preflight after the return. Pin the old connection image in `station_stop_sha256` and provide its build directory using `--station-stop-evidence` with both paired commands. The launcher checks the original scan receipt, identical hardware pack, journal and paired return. It preserves both original tickets and consumes a separate one-use receipt. A crash, missing report, connection attempt or second early exit cannot qualify.

**2026-12-13, revised manual connection passed on the phone.** The new preflight recorded 11 offline samples over 100.313 seconds and returned to fastboot after 145 seconds. The modem and IPA/WLFW checks then held for 4.002 seconds across 41 samples. All seven WLAN modules loaded. Four samples confirmed the interface stayed down for 30.102 seconds. The listener saw a missing-profile event before selection and received actual scan results. The user chose one hotspot. The host received WPA2-Personal/CCMP completion 3.184 seconds after the request report and the DHCP lease another 3.084 seconds later. The user confirmed the phone showed a connection with an IPv4 address.

The host verified 151 cumulative USB reports. All 49 connection samples showed carrier and the assigned IPv4 address over 493.998 seconds. No driver errors, graphics fallback or CrashDump were observed. The phone returned to fastboot after 626 seconds. Both sessions preserved the A/B state. This check did not test internet access or establish long-term stability. The repeat check above was tested offline with an independent rebuild and synthetic authorization cases. No further phone boot was performed.

## Failed passive scan

**2026-12-13.** The user confirmed a third CrashDump with only the title visible. The one-use RAM test had no supplicant, DHCP client, web reader or automatic rescan. The paired record shows one manual request, a RAM calibration copy, a running modem, IPA and WLFW readiness, then successful insertion of seven WLAN modules. The last radio event was `MODEM failed=5 services=63 ipa_link=1`. Stage 5 was waiting for the WLAN interface. The service mask records the last known QRTR state. It cannot identify which prerequisite failed. Neither interface readiness nor a [passive scan request](wifi_scan.h) was recorded.

The last USB line was `GPU fallback step=185`, a failed [Vulkan fence wait](adreno.h). The return code was not recorded. The log establishes neither a GPU fault as the cause nor successful WLAN initialization. Fastboot returned after 217 seconds of a planned 300-second session with both slots unchanged. The report is incomplete. The paired launcher and sender still reject this image and ordinary `--wifi` builds.

**Changes after the third incident.** The [controller](radio.h) rechecks prerequisites before starting the modem. It measures four seconds from the first complete handshake, including WLFW where required. A lost prerequisite, a clock reversal or a gap above one second stops this check. The original 20-second deadline still applies. `RADIO_WINDOW` reports the duration, sample count and longest gap.

The controller checks again before each of the seven [module insertions](module_loader.h). A failure cancels subsequent insertions. An insertion already executing in the kernel cannot be cancelled this way. [Simulated faults](tests/modem.c) reproduce the same historical stage, service mask and IPA state for both a deadline and a modem state failure. New reports identify the failed check and include the numeric result of a failed Vulkan call when available. This cannot recover details lost during the incident.

## Radio-free crash review

Run the paired base panel image once for 120 seconds with `--crash-review` pointing to the preceding private `status/request.json`. Use the AMS641RW panel, System UI and no `--hardware` option. Pin the new image independently and match `crash_review_utc` in the private profile to the previous request's `host_utc`. Omit hardware and radio fields. Keep the one-use `review-requested` file. Use the usual phone check, paired boot and full capture verification with the original filesystem. The base image has no shader or hardware payload.

The [review](crash_review.h) mounts pstore read-only before the desktop, checks only console and kernel dump records from ramoops, and emits fixed categories and counts. It ignores application logs and never deletes a record. Booting can still overwrite RAM. An absent or unmarked record cannot establish what caused the crash. Only a matching prior time marker ties a record to the requested session.

**2026-12-13.** The authorized radio-free session mounted and opened pstore, found zero readable console or kernel dump records, reported zero read errors and unmounted it. The phone returned automatically to fastboot after 144 seconds with both slots unchanged. The empty inventory cannot rule out a kernel panic.

## USB network experiment

This separate **host-tested only** mode can request an IPv4 address from a trusted computer sharing its connection over USB Ethernet. It uses [Linux CDC ECM](https://docs.kernel.org/usb/gadget-testing.html#ecm-function) in addition to the paired ACM serial port. It omits the cellular modem, calibration inputs, Wi-Fi drivers and supplicant. It is incompatible with storage diagnostics, acoustic testing and ROM modes.

```sh
fajita_hardware_build --organiser --out "$D/usb-net" --panel-usb "$PANEL_USB_ID" \
    --usb-network --session-seconds 300
python3 -B "$P/verify.py" "$D/usb-net" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

The computer can see a new Ethernet adapter as soon as USB enumerates. Neither the build tools nor the launcher change host routes, sharing or firewall settings. Whether macOS offers this particular adapter in [Internet Sharing](https://support.apple.com/en-ie/guide/mac-help/mchlp1540/27/mac/27) is untested. Do not assume a functioning Internet connection. A device test requires a matching private profile with `usb_network` set to `true` and `wifi_calibration_readonly` set to `false`.

On the phone, the interface starts down. Opening **6T Settings → USB network** sends no DHCP request. **Connect** requests an address on `usb0` only. **Disconnect**, timeout, carrier loss or lease loss withdraws the address, route and DNS configuration. No automatic reconnection follows. The HTTPS reader uses the lease. The forwarding computer can observe network traffic. The status report contains only fixed events, never MAC addresses, IP addresses, URLs or page data. For this build `--require-hardware` checks enumeration on the phone and reader startup. Adding `--require-connection` requires an ordered manual request and DHCP lease. Neither establishes browsing success. [Host tests](tests/usb_network.c) simulate these transitions in a temporary directory.

## Optional host GPU test

The optional [pixel check](tests/run_gpu.py) needs a host C compiler, Python 3.12+, glslangValidator, Vulkan headers and a local library exporting vkGetInstanceProcAddr. It checks both slots, three row pitches, partial updates and the original task preview layouts without a phone.

```sh
python3.12 -B ports/fajita/tests/run_gpu.py --include "$VULKAN_INCLUDE" "$VULKAN_LIBRARY"
```

## Evidence and limits

The [bridge](bridge.c) wakes on XDamage and reads a private MIT-SHM surface when available. Mesa Turnip [scales](scale.comp) 480 × 854 to a centered 1080 × 1922 on Adreno 630. [Changed rows](presentation.h) bound framebuffer writes and, with Vulkan 1.1 dispatch offsets, GPU work. Other Vulkan paths retain a full dispatch.

The [two-slot queue](scanout.h) separates X11 sampling and submission from fence waits and ordered writes to the display. Each slot owns its input, output, descriptors, commands and fence until the ordered write completes. The producer can read another change into a separate CPU image while both slots are busy. It waits for space only before submitting that change. For a forwarded gesture XDamage can wake the producer up to 12 ms into the frame period. New touch input interrupts this wait. It drains pending work before readback, manual display recommit, measurement boundaries and exit. A GPU error or pixel mismatch retires the queue, discards dependent changes and repaints the latest scene on the CPU. A framebuffer I/O error fails the session.

On the desktop, [synchronised page flips](page_flip.h) use two KMS framebuffers in the existing DSI mode. This pair is separate from the Vulkan queue. Writes cover changes to the current and previous frame so the back page catches up. Readbacks check the current CRTC framebuffer. The original fb0 is restored before exit. A failure to open this path leaves fb0 available, but the new desktop's hardware check requires the matching flip and restore evidence.

[PR1.3 mcompositor](mcompositor.md) performs all window composition in GLES2. Only its finished output enters the scaler. The bridge neither redirects application windows nor combines their pixmaps. The build verifier rejects the retired window manager and layer pipeline.

The bridge compares initial scaling, forced repaints and readbacks with an independent CPU reference. The isolated replay also checks both GPU slots against the last composed frame offscreen. These checks do not count as presentations. GPU failure stops hardware acceptance.

Full framebuffer comparisons cover the first frame, forced repaints, replay captures and the final submission. A capture of a stationary page checks the pixels already displayed against a fresh CPU reference. [Replay timings](desktop.md) measure completed writes of changed frames. Neither the display controller's interrupts nor these submissions measure physical visibility or touch latency.

On the desktop the [PR1.3 PulseAudio server](services.md#system-sound-and-speaker) mixes the ARM32 streams. An output monitor feeds the [board worker](sound.h) through a 48 kHz stereo pipe to ADSP, WCD934x and TFA9894. Standalone hardware diagnostics retain their previous PulseAudio server. Verification checks application and hardware pointer progress, active frames and drain. Earlier successful writes left the hardware pointer stationary and the speaker silent. After direct PCM writes and progress checks a listener confirmed the ringtone. A separate authorized `--acoustic-check` also detected the reference using the handset microphone. This requires a separate radio-free test build and `acoustic_check` set to `true` in its profile. The test device tree adjusts the microphone route. It samples for at most three seconds, compares the background and reference in RAM and reports only test and restoration status. Regular images omit microphone capture. The earlier ringtone and microphone checks predate the switch to the PR1.3 server.

On 16 December a listener confirmed the [original startup melody](services.md#startup-audio) on the PR1.3 server at level 1. This check used the internal speaker with no microphone capture. Other sounds and routes still need separate listening checks.

A person confirmed address entry and readable page content on an earlier build with a manual connection and a lease. Its Settings pixel check failed, so that session did not pass full acceptance. An IPv4 lease alone cannot prove internet access. The [station test](tests/station.c) exercises manual selection, address loss and renewal, timeout, rejection of stale requests and forgetting a network using simulated local services. The optional host test `python3 -B ports/fajita/tests/run_reader.py --sanitizers --loopback` uses an ephemeral certificate and loopback address to check parsing, TLS, size and time limits. X11 host tests also need XDamage development files. Run `python3 -B ports/fajita/tests/run_windows.py --sanitizers --keyboard-stress` to check 2,048 keyboard transitions over a synthetic settings window. It moves the candidate bar, changes the input area, verifies focus and alternates ordinary reads with MIT-SHM when available. These tests cannot establish physical interaction.
