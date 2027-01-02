# OnePlus 6T standalone candidates

[简体中文](rom.zh-CN.md) · [Hardware build](hardware.md) · [Device precautions](README.md)

The earlier single-image and slot B experiments are retired. The [resident A target](resident.md) uses the same PR1.3 desktop as the paired session. The read-only layout checks below do not authorize installation.

## Layout

The only resident target is a verified `boot_a` candidate with a fixed, read-only `system_b` payload. The [loader](load-pack.c) checks the expected slot, device size, envelope, hash and padding. A paired rehearsal consumes the same payload in RAM over USB. Both partitions contain existing data. Follow the [backup and recovery requirements](resident.md) before any separately authorized change.

## Read-only survey

For the two-file plan, prepare the function and directories from the [hardware instructions](hardware.md). Set `HARMATTAN_WCN_739` to the same 7.3.9 settings bundle for the survey, candidate and rehearsal. The builds below run offline. Use fresh paths for every build, rehearsal and capacity record.

```sh
fajita_hardware_build --offline --daily-board --linux-739 "$HARMATTAN_WCN_739" --mcompositor "$D/mesa/install/usr" --out "$D/survey" --panel-usb "$PANEL_USB_ID" --storage-survey --boot-audit
python3.12 -B "$P/verify.py" "$D/survey" --check-shader --rootfs "$D/retail/retail-rootfs.ext4"
```

Use a dedicated `SURVEY_PROFILE` for one 120-second `survey` RAM boot per the hardware guide, with `$D/survey-status` for the report. Add `storage_survey` and `boot_audit` set to `true` to the radio-free fields. Swipe on Home and open an application for the compositor check. The microphone and radio are disabled. The survey returns only [allowlisted labels](survey.h), sizes and format names. The boot audit also reports slot attributes, table checks and firmware comparisons. It never lists files, copies partitions or sends raw bytes, disk identifiers or user content.

The second command below reads partition sizes from the paired phone via fastboot. It verifies the same completed survey, matches the before/after A/B states and compares seven capacities covering both boot, system and vendor pairs plus userdata. Stop on any failure.

```sh
python3.12 -B "$P/verify.py" "$D/survey" --check-shader --rootfs "$D/retail/retail-rootfs.ext4" \
  --capture "$D/survey-status" --require-hardware
python3.12 -B "$P/paired_boot.py" "$D/survey" --profile "$SURVEY_PROFILE" \
  --panel-status "$D/survey-status" --fastboot "$FASTBOOT" --check-layout > "$D/checked-sizes.log"
```

## Candidate and rehearsal

First installation defaults to bank 0. For an [upgrade](resident.md#system-resources-and-upgrades), set `--system-bank` only on the standalone candidate. Supply the matching Bluetooth modules, `overlay.ko` and trimmed retail layer. Use identical features and durations for both desktops. Keep `SEED` and both run IDs locally for reproduction in fresh directories.

```sh
SEED="$(date -u +%s)"
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --resident --out "$D/candidate" --standalone-a "$SEED" --session-seconds 150
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --resident --out "$D/rehearsal" --panel-usb "$PANEL_USB_ID" --rehearse-rom --session-seconds 150
python3.12 -B "$P/verify.py" "$D/candidate" --check-shader --rootfs "$D/retail/retail-rootfs.ext4" &&
python3.12 -B "$P/verify.py" "$D/rehearsal" --check-shader --rootfs "$D/retail/retail-rootfs.ext4" &&
cmp "$D/candidate/system_b.img" "$D/rehearsal/system_b.img"
```

Use a separate private pairing profile with the hardware fields, plus `upstart="networks"`, `pr13_sha256` for the verified `retail.z` and `rom_sha256` for the complete `system_b.img`. For a paired RAM boot use **only the rehearsal directory** and `$D/rehearsal/status`. The host supplies the same complete envelope over USB. This exercises header, digest, decompression and application checks in RAM **without reading the actual system_b or switching slots**. After a full session run this offline comparison.

```sh
python3.12 -B "$P/check_rom.py" "$D/candidate" --rootfs "$D/retail/retail-rootfs.ext4" \
  --rehearsal "$D/rehearsal" --capture "$D/rehearsal/status" \
  --survey "$D/survey" --survey-capture "$D/survey-status" --sizes "$D/checked-sizes.log"
```

The [checker](check_rom.py) compares kernel, device tree, original files, payload, configuration, time limit, paired return and both capacity readings. All file entries must match except for the transport and clock specific `init` and `bin/load-pack` and both copies of the run-derived D-Bus machine ID. The daily package includes Wi-Fi. The USB rehearsal must keep the modem and WLAN off, with no scan or address acquisition. Keep complete evidence locally and all pairing data and images outside Git.

## Before standalone use

1. Establish a recoverable original boot chain with the correct device-specific recovery material. Neither slot was marked successful in the initial survey. The [Android A/B boot contract](https://source.android.com/docs/core/architecture/bootloader/updating) allows an unconfirmed slot to run out of retries. The [postmarketOS SDM845 work](https://gitlab.com/postmarketOS/pmaports/-/merge_requests/3190) illustrates the need for OS-side acknowledgement. Neither design on this page marks a slot successful. The original survey did not establish a usable fallback.
2. Independently verify the bootloader's actual slot arguments, [AVB](https://source.android.com/docs/security/features/verifiedboot/avb), device tree and rollback behavior. Retain an independently checked recovery plan. A RAM rehearsal cannot cover these steps or rule out another full crash like the [earlier radio incidents](hardware.md#failed-passive-scan).
3. MyDocs lives in RAM. Saving Notes and Calendar would require a separate data area and explicit authorization. Exclude network keys, calibration, input history and recordings. These databases remain in RAM. The [host rehearsal](tests/run_calendar.py) uses SQLite backup and two alternating records with the commit marker last. Run `python3.12 -B "$P/tests/run_calendar.py" --rootfs "$D/retail/retail-rootfs.ext4"` with SQLite serialization support. This copies only the pinned empty factory calendar and uses synthetic entries. It checks interrupted updates, corruption, deletion and capacity in memory. Actual storage durability, encryption and PR1.3 application restore remain untested.
4. Installation, slot selection, marking success and writing a data area require an explicit user request covering those changes. No such operations are issued here.
