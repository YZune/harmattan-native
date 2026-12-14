# Resident desktop on the paired OnePlus 6T

[简体中文](resident.zh-CN.md) · [Device precautions](README.md#physical-device-precautions) · [Hardware](hardware.md) · [Earlier designs](rom.md)

## Using the phone

This offline N9 desktop boots from `boot_a` on an unlocked test phone. The loader requires exactly one A suffix, finds `system_b` by name, opens it read-only and validates the fixed header, length, padding and SHA-256 before use. It keeps the active slot, firmware and `userdata` intact. There is no session countdown or USB host requirement. The installed image contains no installer.

- Wait for Home. Press Power to lock or wake. Double-tap the standby clock to wake. Swipe inward from an edge of the full lock to unlock. This guards against accidental touches and provides no authentication.
- Tap the **Power** icon on Home. Choose **Power off**, **Restart** or **Enter fastboot**. Read the warning, wait for the button to activate and confirm within 12 seconds. Cancel, backgrounding, locking or expiry clears the pending choice. Only PID 1 can execute these fixed commands. The Qt client runs as the desktop user.
- The icon is the only entry to this menu. On an unlocked desktop, PR1.3 MCE requests power-off at 1.5 seconds while Power is still down. DSME sends its shutdown indication and sysuid shows the Nokia logo. After the original five-second grace period only the installed desktop can power off. The paired RAM rehearsal previews this sequence. An earlier installation retains its previous bindings until explicitly updated. Holding Power on the full lock screen leaves the phone locked and returns it to standby on release.
- Notes, settings, new media and the clock adjustment live in RAM. The clock starts at a build-time seed in the Shanghai time zone. Check the time after every boot. Calls, Wi-Fi, camera, secure lock and suspend are unavailable. Dimming does not suspend the device. Battery and thermal checks can stop a session. The charger uses the two locked kernel modules without user-space limit changes. Long-term operation and unattended charging remain unqualified.

## Observed on the test handset

On 14 December 2026, a paired RAM replay of the PR1.3 key path passed with 27 scanout readbacks. A 2,420 ms hold on the full lock screen left it locked. On Home, DSME announced shutdown at 1,539 ms, before release at 2,408 ms. Two readbacks matched the original shutdown logo pixel for pixel and the next two were black. The Power icon opened its three previews. The candidate and both RAM exercises used the same system image. This test did not operate the physical button, cut power or replace the installed desktop.

**Earlier installation.** An operator confirmed the visible desktop, touch and a real menu return to fastboot during the temporary candidate boot and again after an ordinary boot from storage. The operator then verified restart, shutdown with the cable removed, cold boot without USB and a final menu return to fastboot. Paired checks still showed A active and successful, B unchanged and seven attempts for each. This does not establish shutdown behavior with a charger connected, long-term reliability or real-device rollback. Use the new A status when preparing a future pairing profile and retain the original evidence unchanged.

## Development after installation

1. For daily use, start the phone normally. To test a change, build in a fresh directory and follow the [paired RAM workflow](README.md#physical-device-precautions). The installed desktop has no USB debug channel. For a power-menu rehearsal use `--mcompositor PREFIX --resident --rehearse-rom --panel-usb ID` on the offline hardware build. This sends the payload to RAM and previews the power commands.
2. Pin the verified RAM image and any hardware or ROM payload in a **new** private profile for the same handset. Keep the serial digest and panel identity. Use the verified post-install A/B record. On this phone only `slot-successful:a` changed from `no` to `yes`. Never learn a new baseline from a failed check. Keep all old profiles and one-use receipts with their original builds.
3. On the phone, choose **Power → Enter fastboot** and confirm. Connect USB and use `paired_boot.py --check-phone` with that build, profile and a fresh capture path. If it matches, use `--boot` for one temporary session. The [radio restrictions and preflights](hardware.md) still apply.
4. Let the session return to fastboot. Verify the paired return, both slots and the capture before choosing **Start** for a normal boot into the installed desktop. Stop on unexpected state and keep the logs. Routine tests never rerun the installer, select a slot or acknowledge A again. A permanent upgrade requires separate authorization and a new recovery plan.

## Evidence before installation

Use fresh, private directories and the [hardware build inputs](hardware.md). Keep the pairing profile, one-use keys, USB IDs, all builds, raw copies and reports outside Git. For every build run [verify.py](verify.py) with the original `--rootfs` and `--check-shader`. Check the model, USB pairing, battery, image and both slot records before each run. Stop after a mismatch, crash, timeout or incomplete write. Never loop on a failed boot.

1. Use a dedicated paired `--storage-survey --boot-audit` build and the independent `--check-layout` reading. The supported case starts on A with both slots unconfirmed, seven attempts, neither unbootable, 4096-byte sectors and 96 boot GPT entries. The firmware pairs differ on the test phone. Do not activate B. The existing OS and any fallback depending on `system_b` may become unusable.
2. Use a fresh survey build with `--rescue-copy` for the paired one-use readback. [rescue.py](rescue.py) checks the phone's digests, the full 64 MiB `boot_a`, all 2860 MiB of `system_b` and the two boot GPT headers and common entries. Preserve a second checked copy. Keep the original profile, receipts and verified recovery tools. A local copy cannot guarantee recovery if the bootloader becomes unreachable.
3. Build a Chinese offline `--mcompositor PREFIX --resident` desktop. Use `--standalone-a UTC_SECONDS` for the candidate and `--panel-usb ID --rehearse-rom` for a separate matching RAM build. Use the same `--session-seconds` for both. The number limits the rehearsal only. Compare both envelopes and [check the ROM](check_rom.py). In a separate 150-second RAM build, add `--power-check` and use the paired UI check to verify all three previews, cancellation, expiry and return to Home. Confirm light, touch and keys by hand. Preview actions never execute a power command.
4. The private context file maps `candidate`, `rehearsal`, `capture`, `menu`, `menu_capture`, `survey`, `survey_capture`, `sizes`, `copy`, `backup` and `rootfs` to their paths. Capture paths refer to the matching returned sessions. Keep one private history directory. [commission.py](commission.py) checks this evidence and can emit a single offline plan with `--prepare`. Build each operation separately with `--install-plan` and a fresh paired offline hardware build. Check the recovery plans against the backup. The normal [RAM launcher](paired_boot.py) rejects maintenance and standalone images.

## Order and recovery

Only proceed within explicit authorization for the two writes and the separate A success mark. Each maintenance image accepts one fixed operation via `--execute-once`. It checks the paired device, battery, both GPT copies and full partition hashes. The phone buffers and verifies all data before the final host confirmation. Installation is not atomic. Keep reliable power and USB throughout.

| Operation | Required observation |
| --- | --- |
| `rehearse` | Apply and restore both extents on anonymous RAM files on the phone, compare with original bytes, return to fastboot with unchanged slots. |
| `system` | Replace only the envelope at the start of `system_b`. Verify the entire partition including its untouched tail. Leave `boot_a` intact. |
| [desktop_boot.py](desktop_boot.py) `--once trial` | Temporarily boot the exact candidate, load the real envelope, check light and touch, then use Power to return to fastboot. Avoid restart and shutdown during this trial. |
| `boot` with `--trial-observed` | Write the verified boot image with zero padding to `boot_a`, flush and compare all 64 MiB. |
| `--once first` | Request one ordinary reboot. Observe the actual desktop from storage and return through the menu. Recheck A attempts and both slot states. |
| `accept-a` with `--desktop-observed` | Only if A still needs acknowledgement. Bind the actual attributes. Change the success bit of the A boot entry and checksums, secondary copy first. Recheck both GPTs and require fastboot to report A successful. |
| `--once exercise` | Start the accepted A desktop. Check restart, shutdown and cold boot by hand. Return via the menu and compare both slot records. |
| `--once launch` | Start the accepted desktop normally. Keep USB connected while checking for an early return throughout the RAM duration plus 65 seconds. Check the screen separately and leave the desktop running. |

[Android's A/B rules](https://source.android.com/docs/core/architecture/bootloader/updating) make unacknowledged retries finite. The installed runtime never marks success itself. The [GPT checks](boot_gpt.h) follow the [UEFI format](https://uefi.org/specs/UEFI/2.11/05_GUID_Partition_Table_Format.html) and restrict updates to the measured layout.

For authorized restoration of an intact, recognized installation, restore the original boot image first with `restore-boot`, then the original envelope extent with `restore-system`. After a system-only change, only the latter is needed. Use the current verified A flags and the original evidence. Neither operation selects a slot or changes success flags. A partial write, changed tail, unknown digest, inconsistent GPT or missing fastboot needs separate diagnosis. Preserve the evidence. Never replay a request, overwrite a whole GPT from a file or relock this bootloader on custom images.
