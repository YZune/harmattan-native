# OnePlus 6T standalone candidates

[简体中文](rom.zh-CN.md) · [Hardware build](hardware.md) · [Device precautions](README.md)

**The two earlier designs here are for offline comparison and paired RAM rehearsal only.** The [resident A desktop](resident.md) uses a separate build, power service and installation procedure. Passing size and rehearsal checks gives no permission to flash. The paired launcher rejects both standalone images. Use only radio-free images. Both automatic and manual modem starts have been followed by a full system crash.

## Single boot image

The [hardware build function](hardware.md) can put the desktop, Adreno, audio and the original Clock directly in `boot.img`. This mode needs no USB interface, loader, extension file, slot argument or system partition. It deliberately leaves out Calendar and its dependency tree to stay within 60,500,000 bytes. It retains Home, Notes, Calculator, Chinese and English input, local time adjustment, brightness, speaker playback and the time limit. All data is volatile. There is no radio, recording or storage survey.

```sh
SEED="$(date -u +%s)"
fajita_hardware_build --out "$D/single" --self-contained "$SEED" --session-seconds 1800
python3 -B "$P/verify.py" "$D/single" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

Do not add `--organiser` to this command. Keep the UTC seed and run ID for offline reproduction. Check Shanghai time on each startup. A 30-minute build measured 58,445,824 bytes with 3,817 original files checked against PR1.3. Offline verification checks every embedded module, firmware and library from the hardware lock, absence of the secondary loader and separation from the USB builds. No handset has booted this image. It lacks a storage-backed boot test and a confirmed slot fallback. The two-file rehearsal below cannot validate this mode.

## Two-file layout with Calendar

This design targets the observed layout with A current and two consistent size observations. B already has an Android boot header and an ext signature. Even a dedicated handset needs a fallback. Replacing B would destroy its existing contents.

| Object | Read-only observation | Design |
| --- | --- | --- |
| `boot_b` | 64 MiB, Android boot header | `boot.img` with pinned kernel, device tree, temporary root and PR1.3 desktop. Retain the 60,500,000 byte limit |
| `system_b` | 2,860 MiB, ext signature | `system_b.img`, a single raw payload aligned to 4 KiB. It has no Android filesystem. Do not treat it as free space or an ext image |
| A, `vendor`, `odm`, `dtbo`, `vbmeta`, `misc` | Two AVB headers found, DTBO type unconfirmed. No content read from `misc` | Leave intact. Installed boot chain, verification and rollback behavior remain untested |
| `userdata` | F2FS signature | Never mount, format or use for this port |

The [loader](load-pack.c) requires a unique `androidboot.slot_suffix=_b` on the kernel command line before attempting a read-only open. It checks the exact label, device number and 2,998,927,360 byte capacity. It rejects aliases, duplicates, other slots and malformed headers. The [envelope](rom.py) binds the target, compressed length, inner SHA-256 and zero padding. The loader checks the embedded plan before decompression. The candidate has no USB session and uses a provisional UTC seed provided at build time. Check and confirm Shanghai time in **6T Settings**. Time adjustments affect the kernel session clock only. Battery monitoring, time limits and the Power key return to fastboot remain in place.

## Read-only survey

For the two-file plan, prepare the function and directories from the [hardware instructions](hardware.md). The builds below run offline. Use fresh paths for every build, rehearsal and capacity record.

```sh
fajita_hardware_build --organiser --out "$D/survey" --panel-usb "$PANEL_USB_ID" --storage-survey
python3 -B "$P/verify.py" "$D/survey" --rootfs "$D/retail/retail-rootfs.ext4"
```

Use a dedicated `SURVEY_PROFILE` for one 120-second `survey` RAM boot per the hardware guide, with `$D/survey-status` for the report. Add `storage_survey` set to `true` to the radio-free fields. The microphone and radio are disabled. The survey returns only [allowlisted labels](survey.h), sizes and format names. It tests a few fixed signature bytes according to type. It never lists files, copies partitions or sends raw bytes, disk identifiers or user content.

The second command below reads partition sizes from the paired phone via fastboot. It verifies the same completed survey, matches the before/after A/B states and compares seven capacities covering both boot, system and vendor pairs plus userdata. Stop on any failure.

```sh
python3 -B "$P/verify.py" "$D/survey" --rootfs "$D/retail/retail-rootfs.ext4" \
  --capture "$D/survey-status" --require-hardware
python3 -B "$P/paired_boot.py" "$D/survey" --profile "$SURVEY_PROFILE" \
  --panel-status "$D/survey-status" --fastboot "$FASTBOOT" --check-layout > "$D/checked-sizes.log"
```

## Candidate and rehearsal

Use the same duration and features for both builds. The [radio hold](hardware.md) blocks Wi-Fi candidates, pairing and ROM comparison with the pinned kernel. Keep `SEED` and both run IDs locally for reproduction in fresh directories.

```sh
SEED="$(date -u +%s)"
fajita_hardware_build --organiser --out "$D/candidate" --standalone-b "$SEED" --session-seconds 180
fajita_hardware_build --organiser --out "$D/rehearsal" --panel-usb "$PANEL_USB_ID" --rehearse-rom --session-seconds 180
python3 -B "$P/verify.py" "$D/candidate" --rootfs "$D/retail/retail-rootfs.ext4" &&
python3 -B "$P/verify.py" "$D/rehearsal" --rootfs "$D/retail/retail-rootfs.ext4" &&
cmp "$D/candidate/system_b.img" "$D/rehearsal/system_b.img"
```

Use a separate private pairing profile with the hardware fields, plus `rom_sha256` pinned to the verified digest of the complete `system_b.img`. For a paired RAM boot use **only the rehearsal directory** and `$D/rehearsal-status`. The host supplies the same complete envelope over USB. This exercises header, digest, decompression and application checks in RAM **without reading the actual system_b or switching slots**. After a full session run this offline comparison.

```sh
python3 -B "$P/check_rom.py" "$D/candidate" --rootfs "$D/retail/retail-rootfs.ext4" \
  --rehearsal "$D/rehearsal" --capture "$D/rehearsal-status" \
  --survey "$D/survey" --survey-capture "$D/survey-status" --sizes "$D/checked-sizes.log"
```

The [checker](check_rom.py) compares kernel, device tree, original files, payload, configuration, time limit, paired return and both capacity readings. All file entries must match except for the transport and clock specific `init` and `bin/load-pack` and the run-derived D-Bus machine ID. The radio-free plan reports false for Wi-Fi inclusion, scanning and address acquisition. Keep complete evidence locally and all pairing data and images outside Git.

## Before standalone use

1. Establish a recoverable original boot chain with the correct device-specific recovery material. Neither slot was marked successful in the initial survey. The [Android A/B boot contract](https://source.android.com/docs/core/architecture/bootloader/updating) allows an unconfirmed slot to run out of retries. The [postmarketOS SDM845 work](https://gitlab.com/postmarketOS/pmaports/-/merge_requests/3190) illustrates the need for OS-side acknowledgement. Neither design on this page marks a slot successful. The original survey did not establish a usable fallback.
2. Independently verify the bootloader's actual slot arguments, [AVB](https://source.android.com/docs/security/features/verifiedboot/avb), device tree and rollback behavior. Retain an independently checked recovery plan. A RAM rehearsal cannot cover these steps or rule out another full crash like the [earlier radio incidents](hardware.md#failed-passive-scan).
3. A future persistent version needs a dedicated data area and explicit scope for Notes and Calendar. Exclude network keys, calibration, input history and recordings. Current sessions always use RAM. The [host rehearsal](tests/run_calendar.py) uses SQLite backup and two alternating records with the commit marker last. Run `python3 -B "$P/tests/run_calendar.py" --rootfs "$D/retail/retail-rootfs.ext4"` with SQLite serialization support. This copies only the pinned empty factory calendar and uses synthetic entries. It checks interrupted updates, corruption, deletion and capacity in memory. Actual storage durability, encryption and PR1.3 application restore remain untested.
4. Installation, slot selection, marking success and writing a data area require an explicit user request covering those changes. No such operations are issued here.
