# OnePlus 6T hardware build

[简体中文](hardware.zh-CN.md) · [Base build and device precautions](README.md) · [Standalone candidate](rom.md)

Use the [daily RAM desktop](#daily-ram-wi-fi) for interactive debugging on the authorized 6T. **Keep regression and acceptance tests on the radio-free Linux 7.3.9 build.** It includes Adreno scaling, the internal speaker and the original Settings app on Home. It omits the cellular modem driver pack, calibration copy and wireless features. The retired USB Ethernet experiment had only host tests. Temporary RAM sessions last 2–30 minutes. Notes, appointments, volume and clock changes disappear on reboot. Only the [opt-in resident desktop](resident.md#persistent-mydocs) can retain MyDocs. Incoming VoLTE and [camera capture](desktop.md#rear-camera-experiment) have separate test records. System suspend and complete audio routing remain unavailable. Do not rely on this port for calls, wakeup alarms or the only copy of any data.

Three earlier RAM sessions entered **Qualcomm CrashDump Mode** after modem startup and before the first scan. The first enabled the radio automatically. The second ran for about 26 minutes with the modem off, waited for manual confirmation and idle audio, then lost USB status after a successful modem start request. No modem-ready or WLAN module load message was received in that run. The [third incident](#failed-passive-scan) followed WLAN module loading. All three returned to fastboot with unchanged A/B state and failed acceptance. The last status cannot identify the cause. Stop on a crash, interrupted report, battery problem or unexpected slot state. Preserve the private evidence and do not retry.

[Pairing](paired_boot.py), [payload transfer](receiver.py) and the [ROM checker](check_rom.py) still reject ordinary Wi-Fi images with the affected kernel and older passive scan images. The former [manual WLAN driver check](#manual-wlan-driver-check), [single passive scan](#single-passive-scan) and [manual hotspot connection](#manual-hotspot-connection) procedures are retired and cannot be used for current builds. The radio hold remains in force. A different session length, run ID or payload wrapper cannot clear the hold. Do not run previous copies of the tools or images to work around it.

The [offline ICD2 diagnostic](services.md#offline-connectivity-service) checks the original connection manager with the modem, IPA and WCN3990 disabled. Its results cannot authorize radio use. The desktop installed on 22 December was built offline.

## Resident Wi-Fi

The debug and resident desktops use the same 7.3.9 settings bundle. For a resident candidate, use `--resident` with the bundle under `HARMATTAN_WCN_739` or `PACKAGES/linux-739-wcn`. Use `--offline` for radio-free diagnostics. Do not reuse a profile or install evidence across different kernels or images.

With [subtractive resident upgrades](resident.md#subtractive-resident-upgrades), the original MCE plugin reads the retail configuration directly. On an empty store the expected mask is 7 (master, cellular, WLAN). Bluetooth stays off until requested. On the installed desktop the verified HAL reply starts the existing request sequence once. The board still checks the live display, power supply, quiet interval and driver handshake. The baseband may register and the original services may incur data charges. USB rehearsals observe the same MCE state with hardware grants disabled.

The [MCE adapter](wcn739/radio.rs) and [board supervisor](wcn739/requests.rs) accept WLAN (4), cellular (2) or Bluetooth (8) as the first device request. Each local change needs its own physical contact within 15 seconds and a request from the verified MCE peer. Master alone (1) grants nothing. The supervisor checks the screen heartbeat, supply, driver report and quiet audio before granting power once.

Turning a device off cancels only its pending request. Cancelling the last request before the grant removes its file. Each new request needs a [fresh quiet check](wcn739/permit.rs). PID 1 verifies that the hardware service holds a write lock on the current request file. An old or delayed `MODEM awaiting=settings` log entry cannot authorize a new request.

After the grant the hardware service may already be loading modules, so PID 1 keeps the shared permit and lets initialization finish under supervision. The cancelled service stays off, even if readiness arrives on the same poll. A fresh local request can use the ready drivers. Losing either required marker after the grant or detecting a driver fault still triggers the safety stop.

The shared startup still brings up MSS, IPA and WLFW in the checked order and loads the seven WCN modules, including the two Bluetooth dependencies. The modem may register. `wlan0` must stay down until a WLAN request releases the `wlancond` job. Only a cellular request starts the QMI adapter and only a Bluetooth request starts the UART controller. After handoff the original services handle switch changes. Toggling another switch never reloads the common drivers.

The original Internet switch uses bit 4. The Bluetooth status menu opens the restored settings page, which uses bit 8. In the original phone stack, `Cellular::SystemControl::setPower` calls `com.nokia.SSC.Modem.RequestRadio` at `/com/nokia/ssc/modem`. On a power change `sscd` requests bit 2 from MCE. The [system bus](message_bus.py) permits that method and a read-only BlueZ adapter lookup in daily builds. Neither gives the caller a hardware permit. The phone network settings applet's online action only sets master. It cannot stand in for a cellular request.

The GPRS plugin checks the master, cellular and Internet bits together (`1 | 2 | 4`). An independent cellular hardware request alone cannot establish a data connection. The resident adapter waits for ICD2 and omits the paired CMNET connection and web probes. The original `wlancond`, `icd2`, `eapd` and `conndlgs` handle Wi-Fi selection. Settings stay in RAM. The image has no USB IAP client or embedded credentials.

USB ROM rehearsals cannot grant power. The subtractive Power replay loads the original MCE defaults with no driver permit. Earlier Power replays used the offline profile. Only paired sessions have a RAM session deadline. Driver and request timeouts, heartbeat, battery and thermal limits remain active. On 30 December, before the SSC bus rule was added, the paired USB rehearsal reached `INIT_DONE` with MCE at 1 at both checks and no WLAN job or hardware start. The phone returned to fastboot with both slots unchanged. The unattended run recorded 3 GLES swaps, below the required 10. It does not qualify as an interactive rehearsal. The images with the SSC bus rule have only passed offline checks. The original UI actions, association, data, calls and Bluetooth still need on-device testing. Retired trials remain closed.

## Daily RAM Wi-Fi

The standard paired `--mcompositor` build with `--hardware` and `--panel-usb` selects **one daily RAM desktop** for 600 seconds. The same image includes Bluetooth, WLAN and the cellular adapters with or without a SIM. Missing modules fail the build. Choose 300–1800 seconds with `--session-seconds`. Use `--offline` for radio-free tests. Short checks, replays, performance and storage tools keep their isolated paths. [Resident builds](#resident-wi-fi) and explicit diagnostics keep separate pairing and authorization.

Prepare the [`daily` inputs](../../docs/guest-inputs.md#prepare-inputs-by-profile) and the [radio kernel](linux739.md#separate-739-radio-bundle) built with `--wcn-739 --wcn-settings --rmnet --bluetooth --overlay`. Keep `rmnet.ko`, `bluetooth/` and `overlay.ko` beside `bundle/` for daily RAM. Use the [hardware build function](#build-and-verify) with the daily hardware cache and a fresh output directory. The modem may register automatically. A crash can require manual recovery. Keep USB connected and stop on failure.

```sh
export HARMATTAN_WCN_739="$D/wcn739/bundle"
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --panel-usb "$PANEL_USB_ID" \
  --out "$D/daily"
python3.12 -B "$P/verify.py" "$D/daily" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

### Wi-Fi, China Mobile data and VoLTE

The [hardware cache](#china-mobile-ipv4) can supply the pinned RMNET module. The daily pack keeps the transport filename `hardware.gz`. Its single Zstandard frame uses the pinned decoder in the boot image. The loader checks the digest, frame and exact decoded lengths before installing files. Pin the boot image, hardware pack and `pr13_sha256` for [`retail.z`](pr13-layer.md) together with `upstart="networks"`, `wcn739="daily"` and `wifi_calibration_readonly=true`. This request allows cellular registration and IMS. Cellular connections selected by the user or ICD2 can incur charges. A matching daily OverlayFS profile selects the radio mode on `--boot`. The one-use request, battery, identity and A/B checks still apply. The older `--wcn-daily-once` switch remains available for historical builds.

```sh
python3.12 -B "$P/paired_boot.py" "$D/daily" --profile "$PRIVATE_PROFILE" --boot \
  --fastboot "$FASTBOOT" --panel-status "$D/daily/status" --rootfs "$D/retail/retail-rootfs.ext4"
python3.12 -B "$P/verify.py" "$D/daily" --rootfs "$D/retail/retail-rootfs.ext4" \
  --check-shader --capture "$D/daily/status" --require-hardware
```

On [ordinary RAM boots](upstart.md#default-ram-desktops-on-the-paired-6t), device lock triggers the original network group. It starts BlueZ and ICD2 independently of SIM state or registration. The board reports driver readiness. Upstart manages the original WLAN daemon and the system bus activates EAP on demand.

**Without cellular service.** The Rust observer distinguishes an empty slot from a locked or initializing SIM. It reports PIN and PUK requirements to the original SIM1 and SSC services without reading or submitting a code. A searching phone continues sampling the network. The adapter never retries SIM activation or the RF command. A missing UIM endpoint or an initial read timeout before provisioning leaves cellular service unavailable. Driver health, voltage, authorization and ambiguous command failures still stop the session.

#### Cellular service with a ready China Mobile USIM in slot 1

The [Rust session](baseband/daily.rs) publishes the CMNET access point only after a fresh check of home China Mobile LTE registration and packet attachment. It notifies ICD2 of service loss and recovery. Original ICD2, its connection UI and user settings decide when to connect, switch and disconnect. A valid Wi-Fi lease takes DNS priority. IMS uses a separate QMAP channel. The adapter sends no scan, connect, fallback or test page request. The dedicated `mobile` and `data` diagnostics still require separate authorization.

Answer incoming VoLTE calls and place user-initiated outgoing VoLTE calls in the original CallUi. This mode never dials or answers automatically. Automated outgoing diagnostics still use the dedicated `phone` stage. The call bridge emits `Terminated` on release so CallUi closes promptly. Daily and resident OverlayFS builds keep the original `call-ui` priority-1 entry in `/etc/prestart/nokia.conf` and run CallUi through Nokia's original `applauncherd` (`invoker --type=m`), `applifed`, and D-Bus on-demand activation without manual spawning or adapter respawn loops; earlier pre-booster daily and resident images remain readable for recovery. In daily mode, OHM accepts the `call` resource class without N9 Aegis credentials so volume keys follow call mode, earpiece steps (`0`–`5`) adjust `RX0 Digital Volume` (`-20` to `+4` dB), and `PrivacyOverride` switches `VoiceMMode1` between `SLIMBUS_0_RX` and `QUAT_MI2S_RX` (`VOICE_48000`) while pausing `MultiMedia3`. Daily mode loads `snd-soc-tfa98xx.ko` with `pcm_no_constraint=1` so 8 kHz `VoiceMMode1` can open the 48 kHz fixed-BE `QUAT_MI2S_RX` loudspeaker route. The pinned `tfa98xx.cnt` container exposes only one `VOICE_48000` volume step (`max = 0`), so loudspeaker attenuation is not adjustable until a multi-step profile or DSP gain control is available. The mute icon does not guarantee microphone silence. Before the RAM timer expires, the adapter closes the call and releases any active bearers. Verification checks IMS registration and release, and the full lifecycle of any CMNET context that ICD2 requested. An idle CMNET profile is valid. A running wlancond alone cannot establish Wi-Fi connectivity. Check association, lease, browser and speech separately.

The daily image also enables the experimental [Messaging adapter](services.md#text-messages-on-the-daily-ram-desktop). It has no automatic test send. A send from Messaging can incur carrier charges. Incoming texts that the modem acknowledges and forwards may only exist in RAM. Save anything you need before the session ends. Do not rely on this image for important messages. Neither WLAN-only nor offline images enable the adapter.

#### Earlier daily RAM measurements

For the unified desktop, see [device uptime at each Upstart event](upstart.md#unified-daily-image-on-30-december-2026). The launcher reports startup times relative to the USB receiver. The panel result stores them in `daily_startup_ms`. The first complete live record determines each time. On one paired 6T run, desktop readiness took 44.2 s, CMNET 64.3 s, IMS registration 66.2 s and CallUi readiness 67.6 s. Including 7.6 s between the Mac boot request and receiver start gives about 51.8, 71.9, 73.8 and 75.2 s respectively. An earlier incoming-only image took 187.1 s from the request to CallUi readiness. These measurements exclude building and verifying the image. Network registration times vary.

The daily loader can transfer the hardware pack during panel observation. The hardware service still waits for both the panel sample and a verified pack. [Desktop preparation](services.md) overlaps sensor startup. The original wave and welcome movie retain their timing.

The `logo` and `present` entries in `daily_startup_ms` record the first USB reports of the framebuffer readback and the first X presentation. The later `LIGHT` event reflects an MCE brightness adjustment. None measures the instant the panel first emitted light.

| Paired 6T run | Logo readback from PID 1 start | Logo report from Mac request | First X presentation | Desktop ready | MCE brightness |
| --- | ---: | ---: | ---: | ---: | ---: |
| Previous 300 s | 1.234 s | 13.12 s | 40.14 s | 51.77 s | 53.66 s |
| Previous 540 s | 1.200 s | 13.07 s | 40.22 s | 51.82 s | 53.69 s |
| Parallel startup, hands-on | 0.840 s | 13.05 s | 33.69 s | 45.30 s | 47.21 s |
| Parallel startup, unattended 300 s | 0.728 s | 12.91 s | 33.59 s | 45.10 s | 47.44 s |
| Parallel startup, interactive 300 s | 0.780 s | 12.98 s | 33.66 s | 45.56 s | 47.47 s |

Except for the PID 1 column, the times include the interval from the Mac boot request to receiver start. On the Mac, add the difference between the creation times of `timeline.jsonl` and `request.json` to the receiver time. These are estimates. The three parallel runs matched 68 to 69 wave changes and 100 movie changes each. On the hands-on run the owner saw the still, wave and movie, then swiped and opened Settings immediately. A later Power key press ended that session early. On the unattended run, CMNET was up at 67.0 s, IMS registered at 68.2 s and CallUi could accept a call at 69.6 s.

For a complete interactive capture, swipe and open Settings once, then leave the USB cable connected until automatic return. The unattended run passed the animation and radio checks but reported only three compositor swaps. [Verification](compositor.py) requires at least ten for an interactive session. MPI's own swaps do not count toward that minimum. The interactive repeat reached CMNET, IMS and CallUi at 67.1, 68.9 and 70.2 s. It passed both the paired daily check and independent capture verification with the original root filesystem. The phone returned to the bootloader with both slots unchanged.

An earlier trial reached Home in 38.3 s but matched only one wave change and failed the original policy service check. It did not pass startup verification.

In a separate 540 s run the original Settings app connected to Wi-Fi. After Wi-Fi disconnected, 554 ms elapsed from the first carrier-down report to the second CMNET connection event from libconic. The owner opened a new page over cellular. Both CMNET contexts transferred traffic and closed cleanly, and IMS stayed up across the handoff. The owner verified answering, hanging up and two-way speech during an earlier combined boot. These checks do not establish that the data plan appears in the manual network list.

### Wi-Fi only

The following commands apply only to a retained `station` image. Set `STATION_IMAGE` to its directory. For a normal daily session use [the daily command](#wi-fi-china-mobile-data-and-volte). For a new isolated Settings diagnostic, see [the Settings check](#original-internet-connection-settings). Independently check the [pairing fields](README.md#physical-device-precautions) and both file digests. The station profile for the Upstart generation needs `upstart="networks"`, `wcn739="station"`, `wcn_interactive=true`, `wcn_settings=true`, `wifi_calibration_readonly=true` and `wcn_driver_sha256` pinned to the boot image of a completed [host-driver](#paired-739-radio-stages) check on this phone. Set `DRIVER_EVIDENCE` to that build directory. Omit `wcn_web`. The paired launcher recognizes the interactive profile, verifies the image, original files and predecessor, then consumes a fresh one-use request. No volume keys or extra launch flag are needed.

```sh
python3.12 -B "$P/paired_boot.py" "$STATION_IMAGE" --profile "$PRIVATE_PROFILE" --boot \
  --fastboot "$FASTBOOT" --panel-status "$STATION_IMAGE/status" \
  --rootfs "$D/retail/retail-rootfs.ext4" --driver-evidence "$DRIVER_EVIDENCE"
python3.12 -B "$P/verify.py" "$STATION_IMAGE" --rootfs "$D/retail/retail-rootfs.ext4" \
  --check-shader --capture "$STATION_IMAGE/status" --require-hardware --require-connection
```

Enter the WLAN name and passphrase only at the hidden terminal prompts. Wait for **Wi-Fi connected. Touch is now available.** An earlier touch stops the run. MCE temporarily delays blanking during the join for at most 180 s. The desktop releases this request after the original IAP connects, the kernel confirms the selected network and the first valid lease is observed. USB, battery, temperature, driver, firmware and link checks continue. A failure ends the session without reconnecting. A successful return proves local connectivity. Check visible output and physical touch separately. No automatic web requests or screenshots are scheduled.

### Original Internet connection settings

In the dedicated Settings diagnostic, the PR1.3 **Internet connection** applet and the system status menu use the same `icd2` and `wlancond` services. The original `conndlgs` process runs as the desktop user. The Rust client sets the initial access point name in RAM. Network settings disappear on reboot. The original MCE subscriber supplies `System.WlanEnabled` and ICD publishes the network state and type to `sysuid`. Only the master and WLAN radio bits are enabled.

The original MCE subscriber references two undefined Qt slots. The Rust adapter forwards both to the subscriber’s existing radio-state handler. The MCE input adapter only accepts master and WLAN changes after a local contact. PID 1 consumes the original `CONNDLGS_READY` line on the startup FIFO before accepting the one-use network input. After a deliberate disconnect, a clean exit of `eapd` permits service activation and a new bus owner check. The adapter never sends a second connection request. The usual `--require-connection` stability check still rejects interrupted leases.

Use a separate output directory, select Chinese with `--chinese`, allow at least 420 seconds and include `--wcn-settings-check` in both the build and the paired boot for the targeted screen check. Pin `wcn_settings_check=true` in that image's private profile. The script uses the panel input path after the first verified lease. It never types a password. Keep the phone untouched. This diagnostic keeps the display awake and sends real scanouts over the paired USB connection. The images can contain nearby network names and must stay private. An ordinary interactive build contains no such replay.

The replay expects a fully visible, unambiguous saved name and at least two other protected networks. It matches the connected title against the live list, then compares the selected row again before tapping Connect. A different order is fine. A missing or clipped title stops the check. The host counts distinct labels paired with original strength and lock icons. It verifies the complete 20×20 PR1.3 Wi-Fi icon on connection and reconnection and its disappearance on disconnect. The airplane icon stays visible while the cellular radio bit is off.

**Targeted check on 23 December 2026.** The 7.3.9 changes on top of `16cbf55b4771` used the replay in `wcn_ui.h` (Git blob `4a14610ef869`) and the station in `wcn_station.h` (`4592b68d40c5`). The 435 s RAM run passed `--require-hardware --require-connection` with 25 frames. Settings showed seven other protected networks. The status menu opened a fresh list with five after reconnection. The replay opened the new connection, security, advanced IP and DNS pages, changed and saved automatic use, confirmed disconnection, switched Internet off and on, then reselected the original 5 GHz network. Kernel checks and separate leases covered 120.588 s before and 110.603 s after. The phone returned to fastboot in 479 s with unchanged slots.

The same sources passed a separate 300 s daily RAM boot with the same hardware and connection checks. All 16 lease samples were valid over 150.824 s, including 117.536 s in locked standby. All three kernel checks matched on 5 GHz. There were no screenshots, physical contacts or automated web requests. Both slots were unchanged on return after 344 s. These were targeted tests. Human screen and touch checks and the full L4 checklist remain pending.

Separate development runs exercised creating and deleting a disposable RAM profile and toggling background access. Switching Internet back on without an explicit application request produced a brief association that dropped. The original “use automatically” option allows use on demand. Sustained automatic reconnection, enterprise authentication and joining other networks remain unverified.

Before the Settings changes, the default 600 s session on 23 December 2026 passed `--require-hardware --require-connection`. The original connection request took 7.795 s. The first matching lease and touch authorization arrived 173.463 s into the USB timeline. MCE entered standby 33.295 s later. All 46 consecutive lease samples over 452.318 s were valid and all five network checks matched on 5 GHz. The phone returned to fastboot after 647 s with unchanged slots and no recorded kernel errors. There were no physical contacts, screenshots or automated page visits. Host replay checked contacts on both sides of the authorization. This targeted check leaves hands-on interaction and full regression pending.

## Recover a paired 6T from Qualcomm 900E

After a paired RAM session breaks, keep USB connected and let the existing launcher finish its return checks. Preserve the private status and timeline. If fastboot is back, use the paired checks. Otherwise confirm in macOS System Information → USB that the same phone changed to Qualcomm `05c6:900e` on the same port at the time of the interruption. A QUSB_BULK label alone cannot identify it. Stop if uncertain, if another diagnostic device is attached, or if the product is 9008.

**This command reboots the phone and discards volatile session state.** Use it only for authorized recovery of the identified 6T. [Qualcomm QDL](https://github.com/qualcomm/qdl/blob/7407ab71694647452020830864d830c61cd1201e/src/sahara.c) supports a standalone Sahara reset in crash mode. It needs no programmer, memory dump, partition write or slot change. Keep all output private. From the repository root on a Mac with the command line tools, Python 3.12, pkg-config, libusb, libxml2, Meson and Ninja, run once. The quickstart environment can supply Meson and Ninja.

```sh
python3.12 -B scripts/scratch.py run -- sh -ec '
  export PATH="$PWD/extracted/quickstart/venv-cpython-312/bin:$PATH"
  cd "$HARMATTAN_SCRATCH"
  rev=7407ab71694647452020830864d830c61cd1201e
  curl -fsSL "https://codeload.github.com/qualcomm/qdl/tar.gz/$rev" -o qdl.tar.gz
  echo "324b0d8c0d5fdf5e9d080e02fbde4bddd2252a6df251a91f94573c93b9ab3821  qdl.tar.gz" | shasum -a 256 -c -
  mkdir qdl
  tar -xzf qdl.tar.gz -C qdl --strip-components=1
  cd qdl
  meson setup build -Dzip-container=disabled -Dtests=disabled -Dnbdkit=disabled -Dudev=disabled
  ninja -C build qdl
  python3.12 -B - << "PY"
import subprocess
qdl = "./build/qdl"
rows = subprocess.check_output([qdl, "list"], text=True, timeout=6).splitlines()
if len(rows) != 1 or not rows[0].startswith("05c6:900e\t"):
    raise SystemExit("Stop: expected one Qualcomm 900E device")
serial = rows[0].split("\t")[1].strip()
args = [qdl, "reset"]
if serial and serial.lower() not in ("n/a", "unknown", "-"):
    args.append("--serial=" + serial)
subprocess.run(args, check=True, timeout=32)
PY
'
python3.12 -B scripts/scratch.py check
```

A successful reset should remove 900E. Wait for USB to enumerate again. For the installed [Mac companion](mac/README.md), verify that the paired connection authenticates, storage status returns and a fresh preview loads. On 28 December the 6T returned to the resident PR1.3 system in about 43 seconds and answered a second ping after the preview. If fastboot appears instead, check the paired model, battery and both slots. If neither returns, stop and retain the output. Do not replay the interrupted radio image automatically. The reset does not diagnose the crash or complete the interrupted test.

To resume authorized RAM debugging from the installed desktop, enable control in the paired companion’s Screen view. Double-click the idle clock to wake, swipe in from the edge, then use the live preview to open Power → Enter fastboot. Read and confirm the prompt in the preview. Quit the companion after USB switches and before using the CLI. This path restored remote access for the next test. For desktop recovery alone, stop at the previous step.

## Paired 7.3.9 radio stages

The [separate kernel](linux739.md#separate-739-radio-bundle) supports authorized daily use and diagnostics in temporary RAM sessions on the paired phone. The [resident build](#resident-wi-fi) uses the same bundle with local authorization. The offline kernel, retired radio trials and USB networking restrictions are unchanged. The modem can register with a cellular network even with its data link down. A crash may require manual recovery. Stop on any failure or missing evidence. Do not retry automatically.

Use the [desktop build](linux739.md#reproduce-offline) with an explicit radio bundle and a fresh directory for each image. Replace the replay option with `--wcn-739 STAGE --session-seconds SECONDS`. Verify the image against the original filesystem and shaders. Add `wcn739` with that exact stage to the independently reviewed private panel profile. For these stages use `paired_boot.py` with the matching one-use flag, `--boot`, the pinned fastboot path, `--rootfs` and `--panel-status BUILD/status`. Check model, pairing, voltage and both slots before and after. Each powered image needs `wifi_calibration_readonly=true`. For `modem`, `baseband`, `activation`, `services` and `driver`, supply an independent `preflight_sha256` and `--preflight DIR`. A successful unpowered run on the same phone and kernel expires after an hour and is spent on the first attempt. The four calibration sources open read-only. RMTFS serves RAM copies. Automatic modem recovery stays off.

| Stage | Seconds | One-use flag | Required evidence |
|---|---:|---|---|
| `preflight` | 120 | `--wcn-preflight-once` | Set `wifi_calibration_readonly=false`. Check memory guards, offline MSS and IPA host services for at least 60 s. No modem firmware, calibration reader or power request. |
| `modem` | 300 | `--wcn-modem-once` | Only with explicit unattended authorization and a touch-free preflight. Original Settings and Nokia Swipe, live USB, power and audio checks precede the single MSS start. Monitor for at least 240 s. No WLAN firmware or driver. |
| `baseband` | 300 | `--wcn-baseband-once` | Separate authorization for [read-only cellular observation](#read-only-cellular-observation). Same unattended power and monitoring requirements as `modem`. Keep the data link down. |
| `activation` | 300 | `--wcn-activation-once` | Use the same unattended power checks for [one primary GW activation](#primary-gw-activation). Keep the data link down. |
| `online` | 300 | `--wcn-online-once` | Explicitly authorized [direct RF online request](#direct-rf-online-request). One RAM boot without a separate preflight image. Keep the data link down. |
| `ims` | 300 | `--wcn-ims-once` | Only for an explicit [IMS data observation](#ims-data-observation). One eligible IMS IPv6 request only. No separate preflight image or call. |
| `voice` | 300 | `--wcn-voice-once` | One explicitly requested [10086 test call](#china-mobile-test-call). No separate preflight image. |
| `phone` | 300 | `--wcn-phone-once` | One original CallUi request. Enter the agreed 11-digit mobile number privately at the prompt. No default destination. |
| `daily` | 300–1800 | `--boot` | [Wi-Fi, China Mobile data and VoLTE](#wi-fi-china-mobile-data-and-volte) with immediate desktop input. |
| `incoming` | 480 | `--wcn-incoming-once` | Wait for one incoming call. Answer in CallUi or explicitly request pickup over the paired USB link. |
| `data` | 300 | `--wcn-data-once` | One authorized [China Mobile IPv4 session](#china-mobile-ipv4) and two small HTTPS requests. No separate preflight image. |
| `mobile` | 420–1800 | `--wcn-mobile-once` | [Interactive China Mobile desktop](#interactive-china-mobile-desktop), with no screen captures. |
| `mobile` | 300 | `--wcn-mobile-once` | One paired [PR1.3 mobile data session](#mobile-data-through-icd2) with original Settings and Browser checks. |
| `services` | 300 | `--wcn-services-once` | Confirm on the phone. Supply `wlanmdsp.mbn` and require the WLFW endpoint alongside IPA for at least 120 s. No WLAN modules. |
| `driver` | 300 | `--wcn-driver-once` | Confirm again. Pin the completed `services` image as `wcn_services_sha256`, pass its directory as `--wlfw-evidence` and use a new preflight after its paired return. |
| `host-driver` | 300 | `--wcn-host-driver-once` | Requires explicit unattended authorization. Use `wcn_services_sha256` and `--wlfw-evidence` for a complete, paired `services` return. |
| `station` | 600 | `--wcn-station-once` | Requires explicit unattended authorization and a named access point. Use `wcn_driver_sha256` and `--driver-evidence` for a complete, paired `host-driver` return. |
| `station` with `--wcn-web` | 600 or 1800 | `--wcn-station-once --wcn-web` | Same station checks plus the private public-access setting and original browser readbacks. |

For `services` and `driver`, at the volume-key prompt wait one second, press both keys within 700 ms of each other, hold both for 1.5–5 s and release both within 700 ms. The [Rust input check](wcn739/lib.rs) consumes one physical chord. Timeout, a stuck key, malformed input or a dropped event cannot grant permission. The paired host also checks the live link, power and driver state. The 7.3.9 module order is `rfkill`, `cfg80211`, `mac80211`, `ath`, `ath10k_core`, `pwrseq-qcom-wcn`, `ath10k_snoc`. Each insertion needs a fresh check and separate USB receipts. Seven samples over at least 60 s must show a bound device with `wlan0` down before starting the unchanged PR1.3 `wlancond`. The system bus owner must match the foreground child and UID 1000 twice, 30 s apart. Only the `station` role contains an original connection manager and a client that can request a lease.

The `host-driver` and `station` roles use independent images and one-use requests. They check the paired predecessor in place of another unpowered boot and a key chord. The host still verifies the original files, board, pairing and slots. The running image checks USB, the battery, the compositor, idle audio, module status and the firmware handshake. For these unattended diagnostics a touch or a fault stops the run. Supply the station name and passphrase only at the hidden terminal prompts. The host sends one fixed-size frame over the paired USB cable after the on-device service checks. The credentials are absent from the image and the profile. See the [original connection path](services.md#original-wlan-station).

On the 6T four unpowered runs passed (100.402 s, 100.446 s, 100.544 s and 100.408 s). Separate runs with inadequate rendering, a power-key interruption and an incomplete first refresh were excluded. One authorized modem run yielded 51 readiness samples over 4.020 s with a maximum gap of 102 ms. RMTFS, IPA and the down data link remained observable for 271.665 s. The phone returned to fastboot after 344 s with unchanged slots and no recorded kernel errors. On 23 December 2026 the `services` stage recorded 251.532 s of continuous WLFW and IPA readiness. Both local `driver` attempts expired before power-on. The separately authorized `host-driver` stage recorded 261.175 s with the SNOC driver bound, `wlan0` down and two successful original daemon owner checks. Both successful boots returned after 344 s with unchanged slots. These checks cover the radio path only.

Two separate `station` boots on 23 December 2026 completed the PR1.3 connection path. The first connected in 12.467 s and produced 46 consecutive valid lease samples over 452.889 s. It predates the network identity check and qualifies for `--require-hardware` only. The second connected in 12.398 s. Two kernel replies 65.018 s apart matched the requested SSID on 5 GHz. All 46 lease samples over 452.472 s matched the address, mask and default route. This capture passed `--require-hardware --require-connection`. Both sessions returned to fastboot with unchanged slots and no recorded kernel errors. These tests used temporary profiles and did not check internet access, reconnection after reboot or long-term stability.

### Read-only cellular observation

Use `--wcn-739 baseband --session-seconds 300` only with explicit permission for an unattended modem start and status queries. The [offline registration replay](services.md#offline-cellular-registration) grants no such permission. Build a new unpowered `preflight` first and verify both images against the original filesystem and shaders. In each private profile pin the corresponding image and hardware pack. Use `wcn739="baseband"` on the powered image. Check with `--check-phone` before each boot. Supply `--preflight DIR` to both the powered phone check and the one-use launch. Use the paired commands and one-use flags above. After each paired return run `verify.py BUILD --rootfs ROOTFS --check-shader --capture BUILD/status --require-hardware`. Stop on any fault. Preserve failed runs and never reuse a receipt.

The [Rust observer](baseband/lib.rs) runs inside the hardware service after the existing four-second readiness check. It checks the live permit on every pass. At 20 seconds it looks up the remote IPA node and seven filtered QRTR services. Each listing needs its own terminator. The report gives the advertised version and instance as `version/instance`. A missing service and a service without a unique default `1/0` endpoint have separate outcomes. Host, other DSP and alternate subscription endpoints cannot receive requests.

At 120 seconds the observer can send each of four [fixed status requests](baseband/qmi.rs) once. The [UIM card status](https://freedesktop.org/software/libqmi/libqmi-glib/latest/struct.MessageUimGetCardStatusOutput.html) reports logical cards. A PIN, PUK, blocked or restricted application stops further queries. [NAS serving system](https://freedesktop.org/software/libqmi/libqmi-glib/latest/struct.MessageNasGetServingSystemOutput.html) reports network registration, circuit and packet attachment, radio and roaming state. [IMSA](https://freedesktop.org/software/libqmi/libqmi-glib/latest/class.ClientImsa.html) reports registration and service availability separately. WDA, WDS, WMS and VOICE only appear in the inventory. The adapter never selects a subscription, supplies a PIN, sets an APN, starts data, reads messages or dials. It discards location, operator text and application identifiers and clears each receive buffer. Keep the entire capture private.

Each request expires after five seconds. A bad sender, malformed reply, lost permit or endpoint change stops the diagnostic. A protocol rejection or missing optional field is recorded separately from a negative network state. The [host checks](baseband.py) require live USB receipts through the 220-second stability marker and at least 240 seconds of normal modem monitoring. The data interface stays down. Network attachment alone cannot establish internet access. An unregistered IMS client leaves VoLTE support unresolved. This stage does not publish observations to PR1.3 clients.

For the mainland China Mobile test, the same NAS response can identify a matching serving network. Only a registered 3GPP response qualifies. The observer compares the current PLMN in memory with [AOSP carrier ID 1435](https://android.googlesource.com/platform/packages/providers/TelephonyProvider/%2B/android16-release/assets/latest_carrier_id/carrier_list.textpb). It reports `cmcc=matched` only when a consistent MNC length field confirms two digits. Without that field, a matching number gives `cmcc=possible`. An absent tag leaves the serving network unconfirmed. No network codes or names are retained. Neither label identifies the SIM owner or proves home registration.

**Paired 6T results.** SIM presence was reported by the owner. Each test used a fresh unpowered preflight, a single modem start and four reads in one snapshot beginning at 120 s. The longer monitoring window covers modem health and the data interface only.

| Check | No SIM | SIM inserted | SIM inserted, GW indices enabled |
|---|---|---|---|
| Unpowered preflight, 11 samples | 100.509 s | 100.320 s | 100.522 s |
| Modem ready | 4.017 s | 4.014 s | 4.020 s |
| Data interface down, 28 samples | 271.558 s | 271.370 s | 271.606 s |
| Powered USB reports | 130 | 127 | 127 |
| Return to fastboot, preflight / powered | 162 s / 344 s | 164 s / 344 s | 162 s / 344 s |
| UIM logical cards | Two generic errors | Application detected / no answer to reset | Application detected / no answer to reset |
| Primary / secondary GW session | Not recorded | Not recorded | `none` / `none` |
| NAS | Searching, both domains detached | Searching, both domains detached | Searching, both domains detached |
| IMSA registration and services | Both rejected | Both rejected as `other` | Both rejected as `invalid-operation` |

All three tests found UIM, NAS, WDA, WDS, WMS and IMSA at `1/0` and VOICE at `2/0`. All six returns had unchanged A/B state, zero touch events and no recorded kernel errors. Cold builds reproduced the no-SIM images, packs and manifests. These targeted tests exclude human interaction and full L4 acceptance. No snapshot established China Mobile registration, VoLTE, internet access or SMS availability.

With `hardware.baseband_causes=true`, the adapter classifies [card errors](https://freedesktop.org/software/libqmi/libqmi-glib/latest/enum.UimCardError.html) and [protocol rejections](https://freedesktop.org/software/libqmi/libqmi-glib/latest/error.ProtocolError.html). A voltage mismatch stops the session. PIN and PUK restrictions suppress further reads. Both inserted-card snapshots returned `initializing` on the first logical card. Its SIM or USIM application reported [detected](https://freedesktop.org/software/libqmi/libqmi-glib/latest/enum.UimCardApplicationState.html) and had yet to report readiness. The second card's missing reset response does not establish its physical slot or the cause.

**Primary application selection.** With `hardware.baseband_gw=true`, the observer resolves both [GW provisioning indices](https://chromium.googlesource.com/chromiumos/third_party/libqmi/%2B/master/src/qmicli/qmicli-uim.c#1465) from the same UIM reply. Only `0xffff` maps to `none`. A reference to a SIM or USIM application maps to `first` or `second` by logical card. Any other index gives `unresolved`.

In the third snapshot neither GW session existed, so the primary GW session had no selected application. This identifies a missing prerequisite to investigate. The observation cannot establish why the session was absent or whether selecting an application would restore registration. Both IMSA queries returned a protocol error, leaving IMS status unknown. The observer never changes a session or exports an application identifier.

### Primary GW activation

This stage changes a modem session and may trigger network registration. When authorized, build with `--wcn-739 activation --session-seconds 300` and set `wcn739="activation"` in the paired profile. Use the same paired checks and one-use preflight described above. Build the powered image during preflight to save time. A separate read-only boot is unnecessary. The read-only image excludes the activation request.

The [adapter](baseband/lib.rs) reads UIM status about 40 seconds after monitoring begins. It considers only a detected USIM on the first logical card, with no other SIM or USIM candidate and no primary or secondary GW session. The other reader must be absent, unreported or without a reset response. The application identifier must contain 5 to 16 bytes. A lock or voltage mismatch stops the run. The adapter uses the identifier from that reply for one [UIM Change Provisioning Session](https://sources.debian.org/src/qcom-phone-utils/0.2.1/qcom-modem-setup/#L190) request to activate primary GW. It never deactivates a session, switches slots or supplies a PIN. It clears both buffers after use. Rejection or timeout ends the attempt without a retry.

`activation=skipped` means no activation was sent. `accepted` confirms only the modem's acknowledgment. At about 120 seconds, recheck application readiness and the primary selection alongside network and IMS status. This stage sets no APN and initiates no data connection, call or SMS.

**First activation result.** Within one RAM boot, the first logical card again reported `initializing` with both GW sessions `none`. The modem accepted one activation. About 80 seconds later the first card reported `ready` with primary GW pointing to `first` and secondary GW still `none`. The second reader remained at `error-no-atr`. This establishes primary application selection and readiness for that sample. Persistence across reboots is unknown.

The [network registration state](https://freedesktop.org/software/libqmi/libqmi-glib/latest/enum.NasRegistrationState.html) was `unregistered`, with both domains detached and radio `none`. The previous read-only snapshot showed `searching`. Neither sample reported registration denied. Both IMSA requests still returned `invalid-operation`. A single snapshot cannot establish whether the modem registered later.

### Radio operating mode

Current `activation` images set `hardware.baseband_rf=true`. At about 30, 120 and 200 seconds from the first modem monitor record, sample [DMS operating mode](https://freedesktop.org/software/libqmi/libqmi-glib/latest/struct.MessageDmsGetOperatingModeOutput.html) and NAS registration together. The first pair precedes the USIM activation attempt. The middle window includes UIM and both IMSA reads. Count up to nine status requests, with the initial card inspection and one activation attempt recorded separately. Earlier images keep their four-query checks.

The adapter reads the [mode](https://freedesktop.org/software/libqmi/libqmi-glib/latest/enum.DmsOperatingMode.html), hardware restriction and [offline reasons](https://freedesktop.org/software/libqmi/libqmi-glib/latest/flags.DmsOfflineReason.html) without sending a mode change. Interpret reason bits only in `offline` mode. An absent optional field is `unknown`. Online mode permits network acquisition. Use NAS to assess service and registration.

**Three samples with a China Mobile SIM.** At about 30, 120 and 200 seconds DMS returned `shutting-down` (5) each time. No sample showed `online` (0). [ModemManager's QMI implementation](https://github.com/linux-mobile-broadband/ModemManager/blob/main/src/mm-broadband-modem-qmi.c#L2420-L2433) maps the former to the off power state. The modem continued running and responding to requests. The hardware restriction field was absent throughout, leaving the presence of a hardware restriction unknown.

The first NAS sample showed `searching`. After a single primary GW activation the middle sample showed the first logical card `ready` and primary GW pointing to `first`. Both later NAS samples showed `unregistered`. All three showed no serving radio and both domains detached. Both IMSA queries still returned `invalid-operation`. These samples cannot explain the reported mode or rule out brief transitions between readings.

### Direct RF online request

Use only with authorization to enable RF and attempt operator registration. Build with `--wcn-739 online --session-seconds 300` as above. Pin `wcn739="online"` and `wifi_calibration_readonly=true` in the dedicated paired profile. Launch with `--wcn-online-once`, omitting both `--preflight` and `preflight_sha256`. The image consumes its own exclusive boot receipt. It reuses no earlier power receipt. Pairing, voltage, slot, USB, power and runtime checks still apply. Other stages retain their own authorization and prerequisites.

The `online`, `ims`, `voice`, `data` and `mobile` images include the [Rust request](baseband/qmi.rs) to set [DMS operating mode](https://freedesktop.org/software/libqmi/libqmi-glib/latest/enum.DmsOperatingMode.html) to `online`. Keep the primary GW activation sequence and three DMS/NAS sample pairs. Outside the Upstart variant, at about 60 seconds, recheck UIM for a single ready USIM selected as primary GW on the first logical card. Skip the transition if already online, if the mode is unknown or if the modem reports a hardware restriction or an offline fault. None forces network selection or resets the modem. The `online` role keeps the data interface down. Allow 30 seconds for each mode request without retry.

`online=accepted` records the command acknowledgment only. Compare `dms` / `dms_late` and `nas` / `nas_late` at 120 and 200 seconds for operating mode, registration, serving operator match, radio technology, roaming and domain attachment. Mobile data, SMS, calls and VoLTE need separate verification.

**China Mobile LTE registration succeeded.** In one direct RAM boot the 30-second readings were `shutting-down` and `searching`. After primary GW activation, the USIM was confirmed ready at 60 seconds and the modem accepted one online request. Both the 120- and 200-second samples showed `online`, `registered`, `cmcc=matched`, LTE, no roaming and both circuit and packet domains attached. The previous USIM-only trial showed no registration at either point. The two samples cannot exclude interruptions in between. The data link stayed down. Both IMSA requests still returned `invalid-operation`, leaving IMS registration unknown.

The [Upstart variant](upstart.md#physical-modem-and-retail-sim1-plugin) adds `--pr13-upstart` to this direct online request and requires `upstart="hal-cellular"` in its own profile. Primary selection and the online decision run during desktop startup so Cell UI can query a live network. **This hardware diagnostic deliberately drops registration once.** Once Home shows service, a separate QRTR client requests DMS low power once and online once at least six seconds later. Compare NAS, SIM1, SSC, CSNet, ContextKit and the retail status bar. The MCE setting records policy only. Keep the data interface down. Ordinary `online` and earlier `hal-network` images omit the drop.

### Retail network group and physical Bluetooth

Use the [network group options](upstart.md#from-device_lock_done-to-networks_started) and matching profile with the direct online command above. `--pr13-networks DIR` selects only the Bluetooth stack. Add `--pr13-bluetooth` to enable UART6 and the WCN3990 on the 6T. Both online combinations retain `--wcn-online-once` and the controlled registration loss. The default daily RAM build enables the controller automatically without the diagnostic registration cycle. Offline boots keep it off.

The extension delivers `crbtfw21.tlv` and `crnv21.bin` from the existing locked OnePlus firmware archive under the paths requested by the driver and DTB. Load the physical Bluetooth modules only after the board grant. If the sole missing controller option is its address, the [Rust adapter](upstart/bluetooth.rs) uses the Linux Bluetooth management interface to supply a random locally administered unicast address for this session. Wait for the configured index and a successful Set Powered reply before stock BlueZ enumerates the controller. Keep an existing address. The adapter reads no Bluetooth calibration partition, reports no addresses and persists no pairing state. The Bluetooth diagnostic expects MCE value 11 for master, cellular and Bluetooth. Daily RAM also enables WLAN and expects 15. Require HCI_UP and HCI_RUNNING over UART with HCI_RAW clear and one powered adapter reported by BlueZ. Discovery, pairing, audio and identity across boots need separate acceptance.

### IMS data observation

The [Rust adapter](baseband/ims.rs) publishes IMS Data v1 (QRTR service 770) before RF online and checks visibility with a separate lookup. Only the same modem node can request service. For a normal `ims` IPv6 request, recheck online mode, a single ready primary USIM in the first slot, home China Mobile LTE registration and packet attachment. Allow one WDS connection. Create a temporary QMAP interface on mux 1 after format negotiation. On receipt of a usable IPv6 address, bring up `rmnet_ipa0` and `rmnet0` (IP MTU 1492) before acknowledging activation and notifying the modem of the address. Tear down the link and remove the mux after WDS stop. Stop on a matching release or at the session limit. Leave default routes, DNS and persistent settings untouched. Keep addresses, profile numbers, handles and subscriber details out of logs. See [81voltd](https://manpages.debian.org/testing/81voltd/81voltd.1.en.html) and [libqmi IMSDCM](https://github.com/linux-mobile-broadband/libqmi/blob/main/data/qmi-service-imsdcm.json).

Bind a separate [IMSA client](https://github.com/linux-mobile-broadband/libqmi/blob/main/data/qmi-service-imsa.json) to the default subscription (value 0) and query binding, registration and services on that same connection. Read registration, voice and SMS enablement with a separate IMS settings client. Retain the two unbound reads for comparison. Report settings, bearer setup and actual registration separately.

**Interrupted paired observation.** The last USB milestone was the start of WLAN step 7. The six preceding insertions completed. The step marker precedes the last guard and the module syscall, so it cannot identify the failing instruction or prove that ath10k_snoc ran. The 4,021 ms radio window contained 51 samples with a longest gap of 101 ms, within the range of the four preceding completed boots. USB then enumerated in Qualcomm 900E diagnostic mode. No modem-ready, baseband listing or IMS Data publication was recorded. The session stopped without retry.

After recovery, the isolated diagnostic image without WLAN observed one modem request for IMS IPv6 after online. This observation-only version returned not-supported by design. Both samples showed home China Mobile LTE registration. The unbound IMSA queries still returned `invalid-operation`. The phone returned to fastboot on schedule with A/B unchanged.

**28 December IMS data run.** Relative to the online acknowledgment, USB received the modem request at about 1.66 s, successful WDS setup and IPv6 notification at 2.40 s (about 0.75 s after the request), and the WDS stop confirmation at 126.93 s. IMSA accepted the binding and returned the requested value of 1. Both bound and unbound registration and service queries returned `invalid-operation`. The IMS settings client accepted its binding but rejected the read. These results alone establish neither a network rejection nor a disabled service. Old records labelled the echoed 1 as `binding=primary`. This proves only a match. A [separate implementation](https://code.luxferre.top/luxferre/bananarchy/raw/commit/f4d3b660679218f64edc35ce3aff610d2de5178c/src/bananarchy-daemons/ims_qrtr.h) reports the same error on its IMS settings endpoint for nonzero bindings.

**Default binding comparison.** With binding 0 the client reported `registering` over WWAN and enabled registration, voice and SMS. The unbound client in the same boot still returned `invalid-operation`. Both voice and SMS service status remained unknown. One sample cannot show the final outcome. The subsequent version opens fresh clients about 75, 105, 145 and 180 seconds after modem readiness. Record registration errors by hundreds range only, omitting the raw code and text. Report whether the WDS runtime settings indicate PCO, proxy address lists and the IM-CN flag without retaining addresses. A missing field does not establish absence of a service.

**With IPA down.** At about 15, 45, 85 and 120 seconds after the online acknowledgment, all four default-bound queries reported WWAN `registering`, no registration error code, and unknown voice and SMS availability. All four NAS samples reported the 3GPP voice domain. WDS reported PCO enabled and the IM-CN flag off. Field `0x2e`, interpreted as in the implementation above, contained an IPv6 P-CSCF proxy address. Release was confirmed about 124 seconds after setup. These observations verify address delivery and status queries. Proxy reachability, completed registration and the specific cause remain unresolved.

**Transport comparison on 28 December.** Use the pinned `rmnet.ko` from the [7.3.9 radio bundle](linux739.md) for both `ims` and `voice`. On the same [WDS client](https://github.com/linux-mobile-broadband/libqmi/blob/main/data/qmi-service-wds.json) that started the bearer, sample service status and counter changes about 0, 4, 14, 34, 74 and 115 seconds after activation. Keep only categories for packets, bytes, errors and drops. Never capture SIP payloads. An unavailable counter is distinct from zero.

| Temporary link | WDS observations | Default-bound IMSA samples | NAS voice domain |
| --- | --- | --- | --- |
| IPA down | Connected 6/6. Both directions grew initially, then only transmit grew for four intervals. | 4/4 registering, voice and SMS unknown | 4/4 3GPP |
| IPA and QMAP up | Connected 6/6. Both directions grew initially, then both were unchanged for four intervals. | 4/4 registered over WWAN with voice and SMS available | 4/4 IMS |

With the link up, USB reported the bearer ready 2.72 s after online and registration at the first query (15.16 s). WDS stop was confirmed at 126.96 s. The temporary `rmnet0` saw receive traffic and no transmit traffic. Its counters have a different scope from the modem's WDS counters. The application processor configured no IPv6 address or route. The comparison tests the two interfaces together. It cannot identify a specific lost SIP message or isolate either interface as the cause.

### China Mobile test call

Only the separate `voice` image has the fixed 10086 destination in the [Rust test dialer](baseband/voice.rs). It uses the [QMI Voice](https://github.com/linux-mobile-broadband/libqmi/blob/main/data/qmi-service-voice.json) v2 endpoint on instance zero. The isolated voice and IMS diagnostics omit WLAN firmware and modules. The mobile desktop still loads both by default. The call image uses the same temporary IMS link described above.

After the online request, require a ready primary USIM, home China Mobile LTE registration and both domains attached. Request call status notifications and confirm the call list independently. If an end reason is available, retain only its category for this outgoing call. Dial [10086](https://www.10086.cn/support/service/channel/10086/index.html) once if idle. Follow only the outgoing voice call ID returned by the modem. Request release after three seconds in conversation or at most 45 seconds without connection. Check that the call ended or disappeared. A dial acknowledgment alone fails acceptance. No redial, DTMF or automatic answer. The test records only state, call type, radio technology and bounded error labels. Use the active call's type and radio to distinguish IP voice over LTE from fallback. A connected call does not verify audio, incoming calls or original Phone integration.

**Before IMS data support.** China Mobile LTE registered. One dial request was accepted. The call stayed in origination on LTE with no observed alerting or conversation. Release was sent after 25.5 seconds, accepted and confirmed by the empty call list. The call test failed. The phone returned to fastboot with the slots unchanged. The firmware rejected IMSA registration and service queries as `invalid-operation`. A separate measured mobile run reported PS preferred, LTE and IMS voice support, the [3GPP voice domain](https://www.freedesktop.org/software/libqmi/libqmi-glib/latest/enum.NasLteVoiceDomain.html) and no GSM service at the sample. This does not prove IMS registration or a working fallback.

**With an IMS IPv6 bearer and IPA still down.** On 28 December the second successful IMS bearer setup took about 0.81 s from request to notification. The idle check passed and the modem accepted one 10086 dial. It reported LTE origination with ordinary voice type. The first three NAS snapshots reported the 3GPP voice domain, the last was unknown, and none showed GSM service. About 34.7 s after dial acceptance the call disappeared, before the local 45 s cutoff. No alerting, conversation or local hangup was observed. The voice check failed. The IMS bearer stopped and late NAS again showed home China Mobile LTE. The call list alone cannot identify the release cause.

**10086 connected over VoLTE on 28 December.** A separate 6T RAM boot with IPA and QMAP up again reported WWAN registration at the first query (15.11 s after online). The modem accepted one ordinary dial after confirming idle. Relative to acceptance, USB first reported alerting at 2.95 s and conversation at 4.52 s. Origination, alerting and conversation all showed `mode=lte type=ip`. The adapter requested hangup 3.21 s after observing conversation. The modem accepted release, reported a local end and the call disappeared from the live list. WDS packet and byte counters grew in both directions over the interval containing the call. These counters cannot establish audio delivery. Both post-call IMSA samples still showed registration and both services available. The link went down and WDS stop was confirmed 126.87 s after online. This test used the diagnostic dialer below [Telepathy Ring](services.md#voice-service-boundary).

### Original PR1.3 Phone in RAM

Use the same pinned inputs and temporary IMS link as `voice`, with one of the two dedicated [Phone stages](#paired-739-radio-stages). See the [service path and permission boundary](services.md#voice-service-boundary). Neither mode changes the installed system. Use only an agreed test destination. The outgoing prompt reads one mobile number without echo. Keep it out of command lines, files and shared logs. The paired USB stream carries it separately after radio activation. Only a matching request from Ring can dial. The original CallUi receives an end request about nine seconds after connection, with a separate bounded modem release.

For a coordinated incoming test, wait for `PHONE stage=listen` before asking the caller to dial. For remote-only operation create the empty directory `defer-ui` in the current capture before ringing. The receiver consumes it at the listening stage. It delays presentation to CallUi until operator confirmation and cannot answer a call. During ringing, confirm the caller independently. If using remote pickup, create one empty directory named `answer-<offer>` inside the current private capture directory. Use the fresh 16 hexadecimal digits from `PHONE offer=`. The receiver consumes this directory once. Do not prepare a request in advance. The phone ignores a mismatched or expired reply. A successful answer requires both a new call-list check and an active LTE IP call. A quiet window or an unanswered call is not an accepted call. Normal hangup can come from either party.

Only for a coordinated acoustic test with consent, use `answer-acoustic-<offer>` in place of the ordinary answer directory. After connection the 6T plays two brief sweeps through its loudspeaker. The caller listens, speaks from seconds 8 to 14, and stays quiet otherwise until second 20. A bounded helper compares the top microphone's mean absolute level during each stimulus with twice the louder of two quiet windows. It clears each block in RAM and returns only which intervals exceeded the threshold. This tests acoustic coupling and is sensitive to ambient noise. It does not establish speech quality.

For a separately agreed second pair of cues, use `answer-repeat-<offer>`. The caller counts at seconds 8–14, listens again at seconds 20–22 and waits until after second 28 to hang up. Only a fresh active snapshot of this call can trigger the second pair. This request uses the original answer path. The 25.2 s comparison rechecks both PCM states and the RX0 setting at seconds 11 and 21. `PHONE repeat=done` reports three independent flags for the first pair, the speech interval and the last pair. Each interval must exceed twice both adjacent quiet means. Verify separately what the caller heard. An ordinary answer enables neither the cues nor the top microphone.

For an agreed comparison without a second microphone stream use `answer-cues-<offer>`. Keep the caller quiet and listen near the beginning and again around second 20. The adapter plays the same pairs as the repeat test. It checks the existing capture stream and DEC7 level after each pair. It does not start the acoustic meter, read any audio samples or allow direct pickup. The host requires the original UI answer and both playback completions. Only the caller can confirm delivery.

If both parties specifically agree to continue the acoustic test after a CallUi exit, use `answer-acoustic-if-exited-<offer>` for that single deferred offer. The adapter first requests `AnswerCall` through CallUi. Direct answer requires a confirmed exit of the original process and a fresh check of the same ringing LTE IP call. Losing the bus name alone is insufficient. Report `PHONE stage=direct-answer` separately from a Ring answer.

In the first captures `PHONE audio=duplex` indicated two prepared DSP paths. The revised [handset adapter](baseband/handset.rs) reports it only after both VoiceMMode1 streams reach ALSA `RUNNING`. The 7.3.9 WCD934x driver enables SLIMbus in its start trigger. The hostless playback stream advances its application pointer by one period before start. No PCM samples pass through the call adapter. `PHONE audio=closed` follows closing both devices and restoring their controls. Confirm what each person could hear separately. The call adapter does not save voice samples or certify touch interaction.

**Original Phone outgoing test, 28 December.** The paired 6T registered IMS over WWAN about 15.2 s after going online. The original CallUi, Mission Control and Ring created one channel. USB observations relative to modem acceptance put LTE IP alerting at 2.74 s and conversation at 22.57 s. The other party confirmed answering. About 9.62 s after conversation began, the original end action produced a local release. Both DSP directions opened and closed. The other party could not confirm hearing audio. The call used the same API as call-history, without a dial-pad tap. The capture and slot return checks passed.

**Incoming test, 28 December.** On the paired 6T, Ring announced the channel and CallUi emitted `NewCall`. The original process aborted after the remote answer request. With explicit permission the adapter answered the same ringing call directly. The modem reported 24.55 seconds of LTE IP conversation, both audio directions closed, and the call list returned to idle. The original answer failed. The caller heard silence despite two local speaker bursts. The independent microphone failed to open, so this capture fails acoustic validation. The 7.3.9 Q6ASM driver requires a multiple of 480 frames for both period and buffer. The measurement now uses 960 frames per period instead of 1024.

**Local incoming replay.** A separate, temporary 7.3.9 desktop on the paired 6T used local CSD events without loading the radio modules. The first replay left the vibrator active and failed its final-state check. A bounded replay then reproduced a CallUi abort before pickup, followed by a crash on the first image conversion in the new raster path. The corrected ARM binding passes Qt 4 image flags by address. In the next replay the same original client handled `NewCall`, `AnswerCall` and `EndCall`. The adapter received `Answer` and `Release` from the original Ring process. These simulated events do not establish network or audio behavior.

**Original Phone incoming test, 28 December.** On the paired 6T a real China Mobile VoLTE call reached the original CallUi. The operator confirmed the caller and requested `AnswerCall` over paired USB. Ring issued `Answer`, a fresh modem snapshot confirmed the same offer and the modem accepted the command. USB observations put active conversation 0.76 s after confirmation and idle 25.04 s after connection. The original process stayed connected. No direct answer was used. The 960-frame measurement completed and detected the local speaker cue only. The caller heard silence and confirmed speaking in the agreed interval. Two-way speech remains unverified. No one operated the touchscreen or listened at the earpiece.

**Audio trigger check.** A separate radio-free 6T test found the earpiece and microphone power paths on even with both PCMs merely prepared. Opening the two multimedia PCMs also powered the additional mixer and multimedia nodes. The revised call adapter started the two VoiceMMode1 streams without those extra PCMs and confirmed both were running. After close, all 30 monitored power widgets were off. This test read no audio. The earlier paired incoming call passed capture and A/B verification, but used the prepare-only adapter.

**Incoming call with both streams running, 28 December.** The same paired 6T registered IMS over WWAN about 15.21 s after going online. On a real China Mobile call the original CallUi requested pickup through Ring. The modem accepted the answer about 0.55 s after operator confirmation. USB observations showed 24.56 s of LTE IP conversation starting at 0.77 s. Both streams reached `RUNNING`. The caller clearly heard both short cues from the 6T speaker over the call and confirmed counting aloud from seconds 8 to 14. This confirms uplink transmission of the cues. The independent top microphone detected only the local cue. The counting interval did not exceed the threshold. Both streams closed and the call returned to idle. Capture and A/B return checks passed. No direct answer was used. Neither earpiece output during the call nor speech intelligibility has been confirmed.

**One offline earpiece check.** With consent, a temporary RAM build ran a single six-second comparison with the radios off and no call. MultiMedia1 played two groups of short sweeps through the same SLIMbus RX0 earpiece route at the same digital volume (75). The second group used four times the sample amplitude of the first. Both groups exceeded the same [threshold](baseband/voice.rs) on the top microphone as in the call. The test cleared each block in memory, kept only the two detection flags and restored the mixer controls. This confirms local acoustic coupling. The test did not use the VoiceMMode1 downlink. The caller's speech level was unknown, so the earlier result cannot establish silence at the earpiece. The A/B return check passed. The separate desktop check failed with three reported GLES swaps against a minimum of ten. This was a targeted audio observation only.

**Two earpiece gains in one call.** In a separate temporary build the original CallUi and Ring answered a 33.01 s LTE IP call. The caller confirmed counting at similar volume at seconds 8–14 and 19–25. The adapter checked both running PCM states and RX0 during both intervals. Only RX0 changed at 16.2 s, from 75 (−9 dB) to 84 (0 dB). At 75 neither the full interval nor a separate test for short bursts rose above the threshold. At 84 both did. The latter test required a 200 ms segment over twice both adjacent quiet means in at least three distinct seconds after DC removal. The caller heard neither cue even though the top microphone detected the pair locally. This supports testing unity gain from the start of a call and leaves uplink consistency open. No audio was saved.

**Paired call at 0 dB, 28 December.** The original CallUi and Ring answered a second China Mobile VoLTE call without direct pickup. USB observations put active conversation about 0.76 s after confirmation and idle 32.56 s after connection. Both VoiceMMode1 PCMs were still running with RX0 at 84 at seconds 11 and 21. The top microphone detected both local pairs and the speech interval at the original threshold. The caller confirmed counting at seconds 8–14 and staying quiet otherwise. This repeat with fixed gain rules out a gain transition as the only explanation for the earlier increase.

The caller heard only the late pair. Local playback completed about 3.06 s and 22.46 s after connection. Of three calls with both streams running, the caller heard the first pair only in the earliest call, with the old earpiece setting. Local detection alone cannot verify uplink delivery. There is now evidence of audio in both directions during the same call. Early uplink delivery is inconsistent. Neither the start time of audible speech nor intelligibility at the earpiece is known. No one handled the 6T, and the test saved no audio. Both the two-gain and fixed-gain calls passed capture and A/B return checks.

**Microphone first.** The 7.3.9 q6voice driver starts the DSP when both directions open. The previous adapter had prepared playback but had triggered neither stream at that point. The revised [handset adapter](baseband/handset.rs) starts capture, checks its state, opens and starts playback, and checks capture again. A host simulator exercised the real Rust open and close functions with synthetic mixer and PCM calls. It checked normal startup and ten failures, including loss of the capture state during attachment. All released the devices and restored the mixer.

In a separate temporary incoming image, each pair of cues was followed by a different short offline Mandarin speech sample. The caller did not know the words. With DEC7 still at 75 (−9 dB), capture reached `RUNNING` after 37.8 ms, playback open returned after 50.1 ms and both directions passed the final check after 69.8 ms, relative to route setup. The original CallUi and Ring answered the 32.07 s LTE IP call. The top microphone detected both local groups and activity while the caller counted. The caller heard nothing. Starting capture first alone did not fix the issue. The timing probes and speech samples were confined to the diagnostic build.

**Bottom microphone check.** A second temporary image kept capture first and set DEC7 from 75 (−9 dB) to 84 (0 dB). With consent, an independent MultiMedia4 path took ADC4 through DEC6 rather than sampling ADC3. It applied the same threshold separately to each tone pair and its following word. The caller listened quietly throughout the 31.59 s call. Capture was running after 34.4 ms, playback open returned after 46.7 ms and duplex was confirmed after 66.5 ms. All four source intervals passed. The quiet middle interval stayed below threshold. Four checks confirmed DEC7 at 84 and capture running. The caller heard nothing. This establishes acoustic input at ADC4 via DEC6. It cannot show which samples DEC7 passed to the DSP or what reached the far end. The temporary meter cleared every block in memory and returned only detection flags. No speech was saved.

**DSP control.** In a further 31.07 s call the only change from the bottom-microphone experiment was a temporary switch of `VoiceMMode1 TX Topology` from single-mic echo and noise suppression to `NONE`, before opening the voice devices. All four checks read back the requested setting. The independent ADC4 path again detected both pairs and words. The caller heard nothing. The adapter restored the original topology and confirmed its value after hangup. These trials do not justify changing the default stream order, DEC7 gain or echo processing.

**Speech heard without a parallel meter, 28 December.** A fourth 6T RAM call restored the original playback-first order, DEC7 at 75 and single-mic echo and noise suppression. The original CallUi and Ring accepted the call. It lasted about 33.09 s. The playback-only probe used the same signals as the two ADC4 tests. It opened no second capture device. Both playback completions, roughly 3.50 s and 22.94 s after the active report, passed the capture state and DEC7 checks.

In the temporary image each local playback started with two sweeps at 1 and 2 s, followed by a short Mandarin word at 2.66 s. The second playback was requested after 19 s on a fresh active snapshot. Without seeing the words, the caller reported no initial tones and tentatively identified the first word as 气球. The caller heard the later tones and identified 手表. Both words matched. These are offsets in the generated signals, not a measurement of network latency. Early speech was partly intelligible. The comparison changed both the stream order and the measurement route, so it cannot attribute the missing initial tones to either one. It also cannot distinguish suppression of test tones from loss of ordinary speech. Keep the original call settings and test speech near the start of a future call without a second capture stream.

### China Mobile IPv4

For this RAM diagnostic, build the [7.3.9 radio bundle](linux739.md#separate-739-radio-bundle) with `--wcn-739 --rmnet`. Place the extra `rmnet.ko` from the output directory in the hardware cache alongside the locked curl and TLS packages used by the web test. The original kernel archive stays unchanged. Use `--wcn-739 data --session-seconds 300`, a private `wcn739=data` profile and `--wcn-data-once`. This uses SIM data and may incur carrier charges. It does not enable WLAN or USB networking.

After the [online request](#direct-rf-online-request), the 120 s snapshot must show a ready primary SIM, unrestricted online operation and non-roaming China Mobile LTE registration with packet service attached. The [Rust adapter](baseband/data.rs) maps the modem and IPA endpoints following [ModemManager](https://github.com/linux-mobile-broadband/ModemManager/blob/main/src/mm-port-qmi.c), negotiates raw IP with QMAPv4, binds mux 1 and starts one IPv4 session with [cmnet](https://android.googlesource.com/device/sample/+/ics-mr0/etc/apns-full-conf.xml). It never writes a profile or enables autoconnect.

The [RAM network setup](baseband/rmnet.rs) installs the WDS address, MTU, DNS and an interface route. The 1500-byte IPA MTU leaves at most 1492 bytes for IP after the four-byte MAP header and four-byte uplink checksum header. The existing unprivileged probe binds the socket to the `rmnet0` address. It verifies TLS, HTTP 200 and expected content at Apple's connectivity page and example.com without following redirects. Acceptance checks both transfers, bidirectional packet counters, a live link sample, WDS stop, link removal and late registration. Only status categories leave the device. The diagnostic does not provide persistent data, a PR1.3 connection switch or IMS service.

**China Mobile IPv4 reached the public Internet on the 6T.** The first attempt reached WDS Start Network but failed when bringing up the child interface. Applying the QMAPv4 MTU limit let the child come up. The second attempt stopped at name resolution with no packets on the link. The RAM image still used `hosts: files`. Enabling `hosts: files dns` only for the cellular trial let both HTTPS checks pass. The third run recorded packets in both directions on `rmnet0` and confirmed WDS shutdown. WLAN and USB networking stayed off throughout.

### Interactive China Mobile desktop

Use the [ICD2 image](#mobile-data-through-icd2) with `--wcn-739 mobile --session-seconds 600` for a ten-minute RAM desktop. Choose any whole number from 420 to 1800. Pair the resulting image and hardware digests with `wcn739=mobile`, then boot once with `--wcn-mobile-once`. Use a China Mobile SIM with data enabled. This starts a metered CMNET connection and makes two small HTTPS requests. Keep USB attached. Leave the phone untouched until the host prints `China Mobile connected. Touch is now available.`

Open Internet connection in Settings or use an application. There is no scripted application launch or screen capture. The session includes startup, registration and cleanup. At 600 seconds the data window lasts about 333 seconds. Disconnect in Settings to finish data use early. The session permits one connection. To use data again after disconnecting, start a new session. The phone returns to fastboot at the end. This does not change the installed system. WLAN firmware and drivers load as in the 300-second check. The interface stays down.

On the paired 6T, the 420-second session kept the data interface up for about 153 seconds. The host received the touch-ready notification and 15 samples with the cellular link up and WLAN down. Both HTTPS checks passed. The automatic disconnect removed the context and the host received no frames. This was an unattended run. Physical interaction and an early disconnect from Settings still need hands-on testing.

### Mobile data through ICD2

Use the same inputs as [China Mobile IPv4](#china-mobile-ipv4) with `--wcn-739 mobile --session-seconds 300`, a separate private `wcn739=mobile` profile and `--wcn-mobile-once`. This is a direct RAM session with a real SIM, metered Internet access and two private screen readbacks. Leave the panel untouched. Keep the one-use receipt, original root filesystem verification and A/B return record.

The mobile image loads WLAN firmware and drivers by default. It adds the same ath10k firmware, board data and regulatory database as the station image. Once the modem and WLAN firmware service are ready, the kernel loads the [seven WLAN modules](wcn739.py) in order. Check that the device reports `wlfw=1 wlan_down=1` throughout. No WLAN scan, association or credentials are needed. The combined image alone has a 324 MiB unpacked hardware limit. The compressed limit stays the same. The separate `data` and offline roles keep their original inputs.

After registration, the [PR1.3 network stack](services.md#mobile-data-through-icd2) requests CMNET. The HTTPS checks still run independently. The original Internet applet and Browser are requested only after libconic reports the selected IAP. Inspect the two private frames for the selected connection and example.com content. A launch or a frame digest alone cannot establish that a page loaded. The test ends by requesting a disconnect and removing the link. The profile and DNS settings live only in RAM.

**OnePlus 6T result with a China Mobile SIM.** The two private readbacks showed “China Mobile” with “Connected” and the example.com page text in the original Browser. The independent HTTPS checks passed with two-way traffic on `rmnet0`. During the first rendering run, releasing the libconic client left another application reference active and the data test timed out. With the ICD2 user disconnect, WDS stopped and the context was deleted. The WLAN driver remained loaded with the interface down. This 300-second RAM check requests one connection and disconnects about 33 seconds after the lease. It does not exercise physical taps, repeated dialing, Wi-Fi handoff, persistent operation, calls or SMS.

**Signal and browser recheck.** Three measured sessions reported five LTE bars on the 6T. The first two browser frames, sampled 16 seconds after launch, still showed loading. With a 34-second wait, the original browser showed the page text, Settings showed Connected, and both independent HTTPS requests succeeded. Only the automated measurement window changed. Two of these sessions also queried the NAS voice domain and domain preference. Neither query changes the preference.

### Public web checks

Use a fresh `station` image with `--wcn-web` only when public access and browser captures are authorized. Use `--session-seconds 600` for a short check or `1800` for the longer run. Set `wcn_web=true` in the private profile and add `--wcn-web` to the same one-use station command. The regular station remains local. Keep all captures, timelines and profiles private.

For the original TLS check, extract the headers again with [sdk_headers.py](sdk_headers.py) in a fresh directory if the SDK tree predates the nine pinned QtNetwork headers. The SDK media and sysroot locks are unchanged. The original Qt client performs a handshake with peer verification and sends no HTTP request. In `web.qt_tls_results`, a zero means the handshake passed. A socket error uses 16 plus the Qt socket error, and a certificate error uses 64 plus the first Qt SSL error.

Run `verify.py BUILD --rootfs ROOTFS --check-shader --capture BUILD/status --require-hardware --require-internet`. This includes the connection checks and requires every scheduled HTTPS request to pass. The 600 s and 1800 s sessions require at least 400 s and 1600 s of continuous lease observations, respectively. A failed request stays in the record. The run never reconnects or resubmits that request. Inspect [the original browser](services.md#original-browser-and-internet-access) separately.

The report includes `hardware.lease_samples` and `hardware.max_lease_interval_ms`. `web.standby` times the final uninterrupted interval with a valid lease, an acknowledged screen lock and standby, and brightness set to 128. It ends at the last lease sample and counts only requests that started and finished within that interval. A wake starts a new interval. A missing interval gives `null`. This measures the low-brightness clock mode. System suspend and resume remain untested.

With pkg-config and libcurl 7.85 or newer, the [station host suite](tests/test_wcn_station.py) also runs the [curl callbacks](tests/wcn_web.c) against the actual Rust validators. It checks all four combinations of `SOCK_CLOEXEC` and `SOCK_NONBLOCK` on a stream socket, the `wlan0` address binding, error cleanup and a bounded response split across writes. All socket operations are simulated.

On 23 December 2026 two separate 1800 s RAM boots passed the public checks. The PR1.3 connection took 11.478 s and 6.987 s. Each run recorded 165 valid lease samples, spanning 1648.199 s and 1649.315 s respectively. All 15 network identity checks per run matched the selected 5 GHz WLAN. The three original services passed seven owner checks per run. Each run verified eight Apple responses and seven Example Domain responses. In low-brightness standby the two observation windows lasted 1444.683 s and 1444.872 s, with 12 verified responses in each. Both boots returned to fastboot after 1847 s with unchanged slots and no recorded kernel errors. The two windows are separate and cannot establish an uninterrupted hour online.

Two earlier 600 s diagnostics were excluded. One rejected the socket creation flags used by libcurl. The other lacked the first pre-power refresh receipt and had one unexpected document and one timeout. The failed captures still fail verification.

## On the phone

- [Settings](retail-ui.md) opens the original control panel. On the paired desktop, press Power briefly to lock or wake. Hold it while unlocked to preview the PR1.3 shutdown and leave the temporary boot.
- The 7.3.9 desktop uses the PR1.3 control panel with an initial display timeout of 30 seconds. References to **6T Settings** below describe earlier diagnostics.
- Volume 0 mutes playback. Levels 1–5 are limited. [sysuid](desktop.md) handles both volume keys and the overlay on the desktop.

### Wireless development history

**Historical only.** The wireless development modes and procedures in this section are retired and rejected by current 7.3.9 builds. The radio restrictions and CrashDump risk remain in force. Preserve the historical evidence and receipts. The steps below record the historical procedure and are not current instructions.

The [revised startup sequence](modem.h) required explicit confirmation, an idle audio check and one attempt per session. Only `modemst1`, `modemst2`, `fsg` and `fsc` were read from this handset into RAM for `rmtfs`. The modem could register on a cellular network and stay on until reboot, even after a timeout or Wi-Fi disconnect. The revised general Wi-Fi build with the web reader was tested only on the host. The [manual hotspot check](#manual-hotspot-connection) excluded the reader.

1. The old wireless pack omitted the IP Accelerator (IPA) driver and firmware selected by the 6T device tree. The revised pack added `ipa.ko` and `ipa_fws.mbn` from the [locked inputs](inputs.json). Before modem power-up, the service checked the guarded RMTFS memory window, disabled automatic recovery on the offline modem only and loaded IPA.
2. The [QRTR monitor](qrtr_watch.h) waited for the local PD mapper, TFTP and IPA services, then a fresh RAM-backed RMTFS registration. A live process alone could not authorize power-up.
3. Before loading WLAN, the service required a running modem, remote IPA and WLAN firmware services, and a registered, administratively down `rmnet_ipa0` after the [initial IPA handshake](https://gitlab.com/sdm845-mainline/linux/-/blob/sdm845-6.16.7-r0/drivers/net/ipa/ipa_qmi.c). It never configured cellular data. A timeout or lost prerequisite stopped wireless work without restarting the modem. If the modem might already have been running, the controller left the RAM file service alone.

The verifier kept the earlier manual reports separate from the `modem_ipa` evidence. Neither the missing IPA inputs nor the startup timing was established as the cause of the crashes. The general Wi-Fi hold remains in force.

Earlier builds supported manual selection among up to 24 visible networks, WPA2-Personal with CCMP, on-phone key input and IPv4 DHCP. The HTTPS reader handled UTF-8 HTML or plain text, with a 512 KiB body limit and at most 64 KiB of extracted text. It checked certificates and hostnames, rejected embedded credentials and redirects, and skipped scripts and subresources. The USB reports did not include pages, network names, addresses or passwords. The site and network could observe the corresponding traffic.

## Build and verify

Every `--hardware` build links the [scanout queue](scanout.md) into the ARM64 display bridge. Prepare the [Rust toolchain](gles.md#edit-and-check) with the `aarch64-unknown-linux-musl` target. With `--mcompositor`, also install `armv7-unknown-linux-gnueabihf` for the ARM32 EGL adapters.

From the repository root, follow the [base guide](README.md) to prepare `P`, `D`, `PANEL_USB_ID`, the original ext4, packages, headers from the current `sdk_headers.py` and the verified 7.3.9 bundle. Earlier header sets may lack Qt classes. Provide `glslangValidator` with `-V` and `--vn`, optionally via `GLSLANG_VALIDATOR`. Set `HW_SOURCE` to a local directory containing the exact inputs in the separate `hardware.packages` lock in [inputs.json](inputs.json). The tools verify and copy inputs offline. Use a fresh directory for each build.

For the desktop, refresh older caches in a new directory. The current locks include Qt Mobility light, proximity, acceleration and orientation headers, libssc, HexagonRPC and their dependencies. The [sensor service](services.md) uses the same offline desktop for paired and resident builds. Only the sensor DSP firmware and board configuration are added to the existing offline hardware selection.

For any desktop build, prepare the [startup decoder packages and host tools](retail-ui.md#building-and-checking). The collector handles the current locked APKs. After creating the fresh hardware cache, put the two locked armel packages in its top level before invoking `fajita_hardware_build`.

```sh
python3.12 -B "$P/collect_packages.py" --hardware
python3.12 -B "$P/collect_packages.py" --hardware --source "$HW_SOURCE" --out "$D/hw-cache"
# For the desktop, add the two original .deb files to "$D/hw-cache" now.
fajita_hardware_build() {
  python3.12 -B "$P/build.py" --rootfs "$D/retail/retail-rootfs.ext4" \
    --packages "$D/packages" --hardware "$D/hw-cache" --keyboard --system-ui \
    --xorg-inputs "${DUMMY_INPUTS:-$D/packages/xorg}" \
    --power-context "$D/headers" --touch-context "$D/headers" --chinese "$@"
}
# Prepare the pinned Mesa prefix as described in mcompositor.md.
fajita_hardware_build --offline --linux-739 "$D/k739/bundle" --mcompositor "$D/mesa/install/usr" \
    --out "$D/offline" --panel-usb "$PANEL_USB_ID" --session-seconds 180
python3.12 -B "$P/verify.py" "$D/offline" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

The `fajita_hardware_build` function and shell variables defined above are scoped to the current shell, and the follow-on examples in this guide and in the Mesa, desktop, Mac and ROM guides call the function without `--linux-739`. Set `HARMATTAN_LINUX_739` in that shell (as in the README example), pass `--linux-739 DIR`, or place the verified bundle at `$D/packages/linux-739` (the `PACKAGES/linux-739` convention).

These commands use the verified offline Linux 7.3.9 bundle. Build it with [build_linux739.py](linux739.md#reproduce-offline) from the documented source inputs, repository board sources and toolchain. The build selects the bundle in order from `--linux-739 DIR`, `HARMATTAN_LINUX_739` and `$D/packages/linux-739`. A missing or incomplete bundle stops before creating an output directory.

New builds, normal startup and maintenance support only 7.3.9. Historical 6.16.7 images and manifests keep their original identity for read-only verification. Legacy kernel-pairing options and retired trial modes cannot be used for current builds.

- Use `--check-shader` when verifying the image with the build compiler. It recompiles [scale.comp](scale.comp) and, for the desktop, [card.comp](card.comp). Each applicable SPIR-V module must occur exactly once in the bridge.
- `--mcompositor PREFIX` includes Home, Clock, Calendar, the keyboard, Settings and the original window manager.
- The offline desktop defaults to 120 seconds and the daily Wi-Fi desktop to 600. Both accept `--session-seconds` up to 1800. See the [standalone design](rom.md) for candidate and rehearsal modes.
- The base image contains early GPU firmware, programs and a fixed file list. Standard hardware builds put extra resources in `hardware.gz`. The host checks the image, manifest and payload, then sends it once over the serial link after matching the paired USB ID, run ID, clock and request. The phone checks the SHA-256 with kernel AF_ALG before expanding into RAM. The embedded list fixes names, modes and lengths. Do not concatenate images or send the payload with the generic receiver.
- Independently verify `image_sha256` and `panel_usb_id` in the existing [private pairing profile](README.md). Add `hardware_sha256` (`hardware.sha256` from `manifest.json`) and the boolean `wifi_calibration_readonly`. For this offline example set it to `false` and leave out `manual_wifi` and `usb_network`. For this OverlayFS desktop, also pin `upstart="networks"` and the digest of `retail.z` as `pr13_sha256`. Never trust a profile generated from an unchecked manifest.

This command checks only local files. `OFFLINE_PROFILE` points to the private profile.

```sh
python3.12 -B "$P/paired_boot.py" "$D/offline" --profile "$OFFLINE_PROFILE" --panel-status "$D/offline/status"
```

For an offline interactive session on the [paired phone](README.md#physical-device-precautions), append `--fastboot "$FASTBOOT" --boot` directly. Use `--check-phone` instead of `--boot` for a read-only check. Use a new `--panel-status` directory every time. Keep USB connected. The paired launcher repeats the model, unlock, battery and A/B checks before launch and on return. An acknowledgement, disconnection or reboot alone cannot pass a full session.

```sh
python3.12 -B "$P/verify.py" "$D/offline" --rootfs "$D/retail/retail-rootfs.ext4" \
  --capture "$D/offline/status" --require-hardware
```

Use `--require-hardware` for the radio-free build and dedicated diagnostics. Historical wireless captures remain available for offline analysis, including the original `--require-connection` checks. A passed log check cannot lift the hold.

| Option | Evidence in addition to display, paired return, Adreno and speaker path |
| --- | --- |
| `--require-radio-idle` | Wi-Fi included but never requested, with no calibration copy |
| `--require-hardware` | Radio-free builds need no wireless evidence. Historical wireless captures keep their original rules: the driver check required individual load receipts and a down interface, station reports required manual activation and a nonempty list, and passive scans required both observation windows, scan completion and a nonzero count |
| `--require-connection` | A 7.3.9 `station` requires the PR1.3 service owners and connected event, two kernel SSID matches and a sustained IPv4 lease. Historical manual captures retain their association and lease rules |
| `--require-internet` | Requires `--require-hardware`, the public station profile, full connection evidence and five or fifteen verified HTTPS responses. Browser rendering needs separate inspection. |

## Offline board checks

Three standard-library modules run the host checks offline. [fdt.py](fdt.py) parses and validates compiled FDT v17 blobs. [moduleinfo.py](moduleinfo.py) reads real ELF `.modinfo` sections and checks their dependency graph. [board.py](board.py) combines selected DT nodes, IKCONFIG and the actual `.ko` files. None of them connects to the phone, runs on-device code or changes the input lock.

Compare two DTBs with a stable path-sorted report of key property changes:

```sh
python3.12 -B ports/fajita/fdt.py diff left.dtb right.dtb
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

**Historical only.** The modem and host-authorized procedures below are retired and rejected by current 7.3.9 builds. The radio restrictions, CrashDump risk and one-use receipt rules remain in force. Preserve the historical reports and receipts. The numbered steps below record the historical procedure and are not current instructions.

These diagnostics used separate paired RAM builds. None included a Linux WLAN driver, supplicant, network client or web reader, and none could be combined with other hardware experiments, ROM modes or Wi-Fi. Each run used a fresh output directory, with the earlier CrashDump risk still present.

1. A preflight build added `--modem-check preflight --session-seconds 120` to the offline build above. Its private profile in that build directory used `profile.json`, set `modem_check` to `preflight` and `wifi_calibration_readonly` to `false`, and pointed `--panel-status` at a new `status/` subdirectory. The [preflight](modem_preflight.h) loaded the reset, modem and IPA drivers and checked the host services. It omitted modem firmware, the calibration reader, the RMTFS daemon and the modem state writer. Verification checked the original filesystem, shader, full capture and paired return with `--require-hardware`. At least 60 seconds of offline samples were required.
2. After a successful preflight, a `--modem-check power --session-seconds 300` build was used, with the new image and pack pinned separately. Its profile set `modem_check` to `power`, `wifi_calibration_readonly` to `true` and `preflight_sha256` to the previous verified base image digest, and omitted `manual_wifi` and `usb_network`. The paired launcher received `--preflight` with the previous build directory and checked the prior capture, matching phone, A/B state, panel, kernel and device tree. It created `status/power-requested` in the preflight directory before transfer, even if the attempt later failed, and that record was preserved.
3. On the phone, **6T Settings → Modem test → Power on once** was available only with at least a minute left. Without confirmation the modem stayed off. USB remained attached through the automatic return. Verification with `--require-hardware` required a single start, the remote IPA service, a registered but down `rmnet_ipa0`, and at least 30 seconds of consecutive monitoring. This measured short-term operation only and could not certify long-term stability, cellular registration, Wi-Fi or what a person saw on screen.

### Host-authorized diagnostics

**Historical only.** These host-authorized modes are retired and rejected by current builds. The radio restrictions, one-use receipt and evidence rules remain in force for historical records. The table and notes below record the historical procedure and are not current instructions.

These builds were used for unattended modem tests. Each consumed a new verified preflight from step 1 and followed step 2 with the exact mode below in both `--modem-check` and the profile. The ordinary `power` build still required a phone-side tap. Host builds had no power button in Settings. The matching one-use option was supplied only with `--boot`, and both the paired launcher and payload sender checked it.

| Mode | Seconds | One-use option | What was measured |
| --- | --- | --- | --- |
| `host-power` | 300 | `--host-power-once` | Same pack as `power`, no WLAN firmware |
| `host-wlfw` | 300 or 1800 | `--host-wlfw-once` | Added only `wlanmdsp.mbn` to the pack and required continuous WLFW service presence alongside IPA |

The [host test](host_power.h) accepted only the verified pack. PID 1 checked USB, battery, kernel monitoring, graphics, audio and application startup before granting one short-lived permission in RAM. The device could still register on a cellular network. The session left cellular data down and never scanned for Wi-Fi. A lost USB link, monitor failure or detected fatal event ended observation early if Linux could still respond. A hard CrashDump could require physical keys.

The [controller](modem.h) rechecked the active USB connection and root-owned permission before copying calibration into RAM and again immediately before the start write. The five-second window began when the controller asked PID 1 for permission, and PID 1 revoked it on exit. A failed check stopped the attempt. These checks could not cancel a write already in progress. Earlier host builds without this second check remained restricted to offline review.

The [receiver](receiver.py) saved each complete cumulative report matching this run and its clock sample. It synced new bytes and a private `timeline.jsonl` entry with the length, digest and monotonic arrival time. [Verification](verify.py) checked each prefix and compared the host intervals with the device samples. A host-authorized test required coverage through the end and at least 240 or 1740 seconds of monitoring, respectively. Interrupted reports were preserved for diagnosis and could not qualify a new attempt.

The [offline review](radio_review.py) examined the original private files for a modem, driver, passive scan or hotspot check, including an interrupted one. It checked the pinned image, payload, run, boot clock, initial phone state and available return record, and reported only known events, counters and timings. `received_ms` was the first host receipt of a complete USB report containing the event, relative to the start of the journal. For older reports it was unknown, and a missing return stayed unknown. The review could not establish a CrashDump or replace full capture verification.

```sh
python3.12 -B "$P/radio_review.py" "$BUILD" --profile "$BUILD/profile.json" --capture "$BUILD/status"
```

### OnePlus 6T results

**First attempt failed.** The preflight passed with 11 offline samples spanning 100.231 seconds. The following 300-second session recorded one manual start, then `MODEM failed=4 services=31`. All four local services and remote IPA were present. The check waited for the WLAN firmware service (WLFW) even though the image omitted WLAN firmware. The report lacked a separate IPA link observation. The display session finished normally, four subsequent driver reports showed zero crashes, and the paired A/B state was unchanged on return.

**The revised modem-only check passed on 2026-12-13.** It checked the IPA link independently of WLFW and recorded the link state on failure. A fresh preflight recorded 11 offline samples over 100.300 seconds. During the 300-second RAM session, one manual start reached `MODEM ready=1 ipa=1 link_down=1`. All 28 samples over 271.098 seconds showed the modem running, RMTFS available and the IPA interface registered but down. Four driver reports after startup showed zero crashes. The phone returned automatically to fastboot with unchanged A/B state. This short run did not reproduce CrashDump or establish the cause of the earlier crashes. Wi-Fi still requires WLFW. General Wi-Fi boot remains on hold.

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

**Historical only.** This procedure is retired and rejected by current 7.3.9 builds. The radio restrictions, preflight and one-use receipt rules remain in force. Preserve the historical records. The numbered steps below record the historical procedure and are not current instructions.

This paired 300-second RAM build (`--wlan-driver-check --session-seconds 300`) could load the Linux driver once. It kept `wlan0` down. The service contained no scanner, supplicant, DHCP client or web reader. Normal Wi-Fi and older passive scan builds stay blocked. The modem could register on a cellular network. **A hard CrashDump could still require a manual return to fastboot.** Someone had to be at the phone for this test.

1. The image and pack were verified against the original filesystem and pinned inputs, using a fresh, journaled, unpowered preflight and an independent successful `host-wlfw` session with the live USB recheck. Both had to match the paired phone, A/B state, kernel and device tree.
2. In the private panel profile, the image and pack were pinned as usual. `manual_wifi`, `wifi_calibration_readonly` and `wifi_driver_only` were set to true, and the two evidence image digests were pinned in `preflight_sha256` and `wlfw_sha256`. `--preflight` and `--wlfw-evidence` supplied the respective build directories. `--check-phone` was run first, then `--boot --wlan-driver-once`. Both receipts were consumed before transfer, including on failure.
3. After startup checks passed, **6T Settings → WLAN driver test → Confirm load** was tapped with at least two minutes remaining. PID 1 required touch input and a fresh power, USB and startup check. The service verified the permission and radio prerequisites before each module, and each insertion had a separate start and completion marker. The host journaled these and fixed kernel event categories.
4. USB remained connected through the automatic return. `--require-hardware` checked the paired return. Acceptance required the driver binding, PHY and a registered, down interface with at least 60 seconds of live monitoring through the end. An interruption, scan, connection, kernel fault or GPU fallback failed the test, and no retry was made.

**2026-12-13, one physical driver check passed.** An independent preflight recorded 11 offline samples over 100.348 seconds. The user confirmed the load on the phone. The controller sampled IPA and WLFW readiness 42 times over 4.099 seconds with a maximum gap of 102 ms. The host received separate start and completion reports for all seven modules. The first interface-ready report arrived 4.583 seconds after the driver group receipt. That interval includes the programmed settling delay and USB delivery.

During this 300-second session, 27 samples covered 260.898 seconds with the modem and RMTFS running and `wlan0` registered and down. The user confirmed the ready message on the screen. All 94 USB report prefixes verified. Four driver reports after power-up showed no crash, load failure, timeout or fatal error. There was no GPU fallback. Both runs returned automatically to fastboot with unchanged A/B state. No scan, association or network access was attempted.

The hardware payload matched the [failed trial](#failed-passive-scan) byte for byte. The startup sequence and monitoring changed together. This result does not isolate the cause of the earlier crashes or establish long-term stability.

## Single passive scan

**Historical only.** This procedure is retired and rejected by current 7.3.9 builds. The radio restrictions, preflight and one-use receipt rules remain in force. Preserve the historical records. The numbered steps below record the historical procedure and are not current instructions.

The paired `--wifi-scan-check --session-seconds 300` RAM build was used with someone at the phone. It omitted the supplicant, DHCP client and web reader. The modem could register on a cellular network. A hard CrashDump could still require manual recovery to fastboot.

1. The new image and pack were verified against the original filesystem and pinned inputs. The build had to have `scan_recheck` and the matching guarded banner. A fresh unpowered `--preflight` and a completed [driver check](#manual-wlan-driver-check) were supplied via `--driver-evidence`. Both had to have verified USB journals, paired returns and matching phone, slots, kernel and device tree. The driver payload had to match byte for byte.
2. Both new files were pinned in the private panel profile. `manual_wifi`, `wifi_calibration_readonly`, `wifi_scan_only` and `scan_recheck` were set to true, and the evidence images were pinned in `preflight_sha256` and `driver_sha256`. Both evidence paths were used with `--check-phone` and again with `--boot --passive-scan-once`. Both receipts were consumed before transfer, even if the boot failed.
3. After the startup checks, with at least 150 seconds left, **6T Settings → Wi-Fi scan test → Confirm scan** was tapped once and USB stayed connected through the return. The same driver checks ran first. Four samples had to show `wlan0` down for at least 30 seconds. The [scanner](wifi_scan.h) then brought it up and sent one nl80211 request with only the interface index. It waited for both acknowledgement and scan completion, then counted BSS records without reporting names or addresses. Multiple records could share a network name.
4. The paired return was verified with `--require-hardware`. Acceptance required a nonzero count and at least 60 seconds of live monitoring with no carrier through the end. Any fault or interruption stopped the test. The evidence was preserved and no retry was made.

The phone displayed a separate confirmation countdown. When it expired, the modem stayed off. A normal desktop exit without confirmation failed scan acceptance. If the first touch came too late, one more manual test could use the original driver evidence. It required a different verified image and a new preflight after the previous return. `expired_scan_sha256` pinned the missed image and `--expired-scan` with its build directory was added to both paired commands.

That option required a complete, matching USB journal with the first touch received at least 160 seconds after display initialization. Any earlier touch, request, modem activity, interrupt, error or abnormal return disqualified the previous run. The launcher preserved `scan-requested` and consumed `scan-after-expiry-requested` before transfer. No further extension was available.

**2026-12-13, confirmation expired.** In the first guarded build, the host received the first of seven touches 216.452 seconds after display initialization. All 47 reports verified. The phone returned to fastboot after 325 seconds with the same A/B state. There was no power request, calibration copy, WLAN driver load or scan. This run provides no BSS count or modem stability result.

**2026-12-13, one passive scan passed on the phone.** A new preflight recorded 11 offline samples over 100.263 seconds. With the new confirmation countdown, the user tapped **Confirm scan**. The modem, IPA and WLFW stayed ready for 41 samples over 4 seconds. All seven driver modules loaded. Four samples showed the interface down for 30.102 seconds. The host received the scan completion notification 4.514 seconds after the request marker. The kernel returned **20 BSS records**. The user confirmed that the phone displayed 20 results.

After the scan, 19 samples over 180.506 seconds showed no carrier. All 93 USB report prefixes verified. All four driver reports after modem startup showed no crashes, load failures, timeouts or fatal errors. There was no GPU fallback. The phone returned automatically to fastboot after 325 seconds. Both boots preserved A/B state. No association or DHCP request was attempted. This run does not establish long-term stability, isolate the cause of the three crashes or qualify normal Wi-Fi.

## Manual hotspot connection

**Historical only.** This procedure is retired and rejected by current 7.3.9 builds. The radio restrictions, preflight and one-use receipt rules remain in force. Preserve the historical records. The numbered steps below record the historical procedure and are not current instructions.

This separate, attended 600-second RAM build used `--wifi-connection-check --session-seconds 600`. The phone could still enter CrashDump and the modem could register on a cellular network. The test required a trusted WPA2 Personal (CCMP) hotspot with permission from its owner and USB connected throughout.

1. The image, pack and original filesystem were verified. For the first check, the same phone, A/B state, kernel and device tree were paired with a successful [single passive scan](#single-passive-scan) and a new unpowered preflight completed **after** its verified return. The new image and pack were pinned separately. The connection pack added the supplicant, DHCP client and their libraries, and excluded the web reader.
2. The private profile set `manual_wifi`, `wifi_calibration_readonly` and `wifi_connection_only` to true. `scan_sha256` and `preflight_sha256` pinned the two evidence image digests. The paired tool received `--scan-evidence` and `--preflight` with the respective build directories for both `--check-phone` and `--boot --wifi-connection-once`. Both receipts were consumed before transfer.
3. After startup checks, **6T Settings → Wi-Fi connection test → Confirm start** was tapped with at least 240 seconds left. The same driver checks and 30-second down interval ran first. A [single station session](station_trial.h) then requested a network list. A trusted WPA2 hotspot was selected, the password was entered only on the phone, and **Connect** was tapped with at least 135 seconds left. There was no automatic join, saved credentials, periodic list refresh or web request. The USB report excluded network names, addresses and passwords.
4. The connection remained undisturbed through the automatic return. `--require-hardware --require-connection` verified the paired return. The host required a single selection, a completed WPA2/CCMP association, DHCP, and live carrier and assigned IPv4 address checks for at least 60 seconds through the end. This check did not establish internet access. A disconnect, fault or interruption ended the trial. The private evidence was preserved and no retry was made.

**Repeating a successful check (historical).** A repeat check of the same client could reuse the previous verified connection once. It replaced `scan_sha256` and `--scan-evidence` with `connection_sha256` and `--connection-evidence` and omitted previous stop evidence. The previous check had to hold the lease through the end and return with the expected A/B state. A new preflight followed that return, with a new run ID, a separately verified image and a fresh profile. The phone, build options, kernel, device tree, original filesystem, pack and client had to match. Only `init` and the D-Bus machine ID could have different file digests because they depend on the run ID. The launcher consumed `next-connection-requested` and the new preflight receipt before transfer. Phone-side confirmations and the 600-second limit remained required.

**2026-12-13, first connection session stopped before selection.** Four samples showed the interface down for 30.101 seconds. The host received `WIFI failed=8` 2.680 seconds after the station scan marker. This shared error could indicate a control event or a listener failure. No list, selection, authentication request or lease was recorded. All 54 report prefixes verified. The phone returned to fastboot after 98 seconds with the same A/B state. This failed session cannot qualify as a connection.

The revised listener distinguished a scan result from the absence of a matching saved profile. [An example with wpa_supplicant 2.11](https://www.nxp.com/docs/en/reference-manual/RM00297.pdf#page=62) showed both events together. The old error could not identify the exact event. The new build required `station_events` and the `events=2` banner. After selection, a missing target or disconnect still ended the trial.

Only that specific controlled exit qualified for a follow-up test with a new build and a fresh preflight after the return. `station_stop_sha256` pinned the old connection image and `--station-stop-evidence` provided its build directory with both paired commands. The launcher checked the original scan receipt, identical hardware pack, journal and paired return. It preserved both original tickets and consumed a separate one-use receipt. A crash, missing report, connection attempt or second early exit could not qualify.

**2026-12-13, revised manual connection passed on the phone.** The new preflight recorded 11 offline samples over 100.313 seconds and returned to fastboot after 145 seconds. The modem and IPA/WLFW checks then held for 4.002 seconds across 41 samples. All seven WLAN modules loaded. Four samples confirmed the interface stayed down for 30.102 seconds. The listener saw a missing-profile event before selection and received actual scan results. The user chose one hotspot. The host received WPA2-Personal/CCMP completion 3.184 seconds after the request report and the DHCP lease another 3.084 seconds later. The user confirmed the phone showed a connection with an IPv4 address.

The host verified 151 cumulative USB reports. All 49 connection samples showed carrier and the assigned IPv4 address over 493.998 seconds. No driver errors, graphics fallback or CrashDump were observed. The phone returned to fastboot after 626 seconds. Both sessions preserved the A/B state. This check did not test internet access or establish long-term stability. The repeat check above was tested offline with an independent rebuild and synthetic authorization cases. No further phone boot was performed.

## Failed passive scan

**Historical record.** The third CrashDump incident and its safety conclusions remain current. The retired passive scan procedure must not be rerun.

**2026-12-13.** The user confirmed a third CrashDump with only the title visible. The one-use RAM test had no supplicant, DHCP client, web reader or automatic rescan. The paired record shows one manual request, a RAM calibration copy, a running modem, IPA and WLFW readiness, then successful insertion of seven WLAN modules. The last radio event was `MODEM failed=5 services=63 ipa_link=1`. Stage 5 was waiting for the WLAN interface. The service mask records the last known QRTR state. It cannot identify which prerequisite failed. Neither interface readiness nor a [passive scan request](wifi_scan.h) was recorded.

The last USB line was `GPU fallback step=185`, a failed [Vulkan fence wait](adreno.h). The return code was not recorded. The log establishes neither a GPU fault as the cause nor successful WLAN initialization. Fastboot returned after 217 seconds of a planned 300-second session with both slots unchanged. The report is incomplete. The paired launcher and sender still reject this image and ordinary `--wifi` builds.

**Changes after the third incident.** The [controller](radio.h) rechecks prerequisites before starting the modem. It measures four seconds from the first complete handshake, including WLFW where required. A lost prerequisite, a clock reversal or a gap above one second stops this check. The original 20-second deadline still applies. `RADIO_WINDOW` reports the duration, sample count and longest gap.

The controller checks again before each of the seven [module insertions](module_loader.h). A failure cancels subsequent insertions. An insertion already executing in the kernel cannot be cancelled this way. [Simulated faults](tests/modem.c) reproduce the same historical stage, service mask and IPA state for both a deadline and a modem state failure. New reports identify the failed check and include the numeric result of a failed Vulkan call when available. This cannot recover details lost during the incident.

## Radio-free crash review

**Historical only.** The crash-review mode is retired and rejected by current 7.3.9 builds. The radio restrictions and evidence rules remain in force. Preserve the historical records.

A historical paired base panel image ran once for 120 seconds to review the preceding private `status/request.json`. It used the AMS641RW panel, System UI and no `--hardware` option. The new image was pinned independently and `crash_review_utc` in the private profile matched the previous request's `host_utc`. Hardware and radio fields were omitted. The one-use `review-requested` file was kept. The usual phone check, paired boot and full capture verification used the original filesystem. The base image had no shader or hardware payload.

The [review](crash_review.h) mounts pstore read-only before the desktop, checks only console and kernel dump records from ramoops, and emits fixed categories and counts. It ignores application logs and never deletes a record. Booting can still overwrite RAM. An absent or unmarked record cannot establish what caused the crash. Only a matching prior time marker ties a record to the requested session.

**2026-12-13.** The authorized radio-free session mounted and opened pstore, found zero readable console or kernel dump records, reported zero read errors and unmounted it. The phone returned automatically to fastboot after 144 seconds with both slots unchanged. The empty inventory cannot rule out a kernel panic.

## USB network experiment

**Historical only.** The USB-network mode is retired and rejected by current 7.3.9 builds. It was tested on the host only. Preserve the historical records.

This separate **host-tested only** mode could request an IPv4 address from a trusted computer sharing its connection over USB Ethernet. It used [Linux CDC ECM](https://docs.kernel.org/usb/gadget-testing.html#ecm-function) in addition to the paired ACM serial port. It omitted the cellular modem, calibration inputs, Wi-Fi drivers and supplicant, and was incompatible with storage diagnostics, acoustic testing and ROM modes.

The computer could see a new Ethernet adapter as soon as USB enumerated. Neither the build tools nor the launcher changed host routes, sharing or firewall settings. Whether macOS offered this particular adapter in [Internet Sharing](https://support.apple.com/en-ie/guide/mac-help/mchlp1540/27/mac/27) was untested. Do not assume a functioning Internet connection. A historical device test used a matching private profile with `usb_network` set to `true` and `wifi_calibration_readonly` set to `false`.

On the phone, the interface started down. Opening **6T Settings → USB network** sent no DHCP request. **Connect** requested an address on `usb0` only. **Disconnect**, timeout, carrier loss or lease loss withdrew the address, route and DNS configuration. No automatic reconnection followed. The HTTPS reader used the lease. The forwarding computer could observe network traffic. The status report contains only fixed events, never MAC addresses, IP addresses, URLs or page data. For that build `--require-hardware` checked enumeration on the phone and reader startup. Adding `--require-connection` required an ordered manual request and DHCP lease. Neither establishes browsing success. [Host tests](tests/usb_network.c) simulate these transitions in a temporary directory.

## Optional host GPU test

The optional [pixel check](tests/run_gpu.py) needs a host C compiler, Python 3.12+, glslangValidator, Vulkan headers and a local library exporting vkGetInstanceProcAddr. It checks nearest and bilinear scaling with three row pitches, ordinary uploads and prefilled input buffers. It compares all dispatched rows, including padding and partial workgroups, and exercises the original task previews without a phone.

```sh
python3.12 -B ports/fajita/tests/run_gpu.py --include "$VULKAN_INCLUDE" "$VULKAN_LIBRARY"
```

## Compare final panel filters

New OnePlus 6T builds use bilinear scaling for the 1× desktop, including RAM sessions, resident images, profiling and replays. The filter smooths diagonal edges and can soften small text. It adds no source detail. Existing images retain their original filter. The dedicated Retina and Density checks keep their 2× sampling rules.

For a comparison, use [build.py](build.py) to build [Raster and Motion](gles.md#build-one-739-ram-image) twice each with `--offline --replay-739 raster` or `--offline --replay-739 motion`. Add `--nearest` to one build in each pair. Use fresh images, profiles and captures. The optional `--bilinear` flag explicitly selects the 1× default. Use the same flag when reproducing a build with `--compare-with`.

The [shader](scale.comp) keeps the 480 × 854 source, panel rectangle and input mapping. It blends four neighbouring texels with eight fractional bits per axis, clamps at the edges and rounds each channel once. The [Rust CPU scaler](scanout/bilinear.rs) checks the active page. Partial updates cover both adjacent rows. Motion tracks the original X grid and compares the corresponding filtered samples on the displayed page.

In these filtered diagnostics the PNG still shows the KMS readback. A private `faXt` chunk also carries the compressed original RGB. Keep the PNG intact. The [host verifier](bilinear.py) checks every output pixel and both black margins before the existing source checks. Compare [timed intervals](scanout.md) separately from screenshot encoding, USB transfer and offline verification. Confirm readability on the physical panel.

## Evidence and limits

The [bridge](bridge.c) wakes on XDamage and reads a private MIT-SHM surface when available. Mesa Turnip [scales](scale.comp) 480 × 854 to a centered 1080 × 1922 on Adreno 630. [Changed rows](presentation.h) bound framebuffer writes and, with Vulkan 1.1 dispatch offsets, GPU work. Other Vulkan paths retain a full dispatch.

The [two-slot queue](scanout.h) separates X11 sampling and submission from fence waits and ordered flips. On 7.3.9 the producer waits for a free slot before the next X11 read. During a forwarded gesture XDamage can wake it up to 12 ms into the frame period. New input interrupts the wait. The bridge drains pending work before readback, manual display recommit, measurement boundaries and exit.

For [synchronised flips](page_flip.h), Turnip exports three linear buffers as DMA-BUFs. KMS imports them once and presents the scaled output in the current DSI mode. The [display bridge](scanout.md) keeps separate CPU pages for startup and recovery. It checks the active CRTC framebuffer during readback and restores fb0 on exit. A GPU failure forces a full CPU repaint. A display I/O failure stops the session.

[PR1.3 mcompositor](mcompositor.md) performs all window composition in GLES2. Only its finished output enters the scaler. The bridge neither redirects application windows nor combines their pixmaps. The build verifier rejects the retired window manager and layer pipeline.

The bridge checks initial scaling, forced repaints and readbacks against an independent CPU reference. After restoring fb0, the isolated replay checks all three targets offscreen against the final scene. These checks do not count as flips. New desktop captures must account for every completed GPU frame as a direct flip. A failed import or CPU fallback cannot pass.

Full framebuffer comparisons cover the first frame, forced repaints, replay captures and the final submission. A capture of a stationary page checks the pixels already displayed against a fresh CPU reference. [Replay timings](desktop.md) measure completed writes of changed frames. Neither the display controller's interrupts nor these submissions measure physical visibility or touch latency.

On the desktop the [PR1.3 PulseAudio server](services.md#system-sound-and-speaker) mixes the ARM32 streams. An output monitor feeds the [board worker](sound.h) through a 48 kHz stereo pipe to ADSP, WCD934x and TFA9894. Standalone hardware diagnostics retain their previous PulseAudio server. Verification checks application and hardware pointer progress, active frames and drain. Earlier successful writes left the hardware pointer stationary and the speaker silent. After direct PCM writes and progress checks a listener confirmed the ringtone. A separate authorized microphone check on an earlier radio-free test build detected the reference using the handset microphone and adjusted the test device tree microphone route. That mode is retired and regular images omit microphone capture. The earlier ringtone and microphone checks predate the switch to the PR1.3 server.

On 16 December a listener confirmed the [original startup melody](services.md#startup-audio) on the PR1.3 server at level 1. This check used the internal speaker with no microphone capture. Other sounds and routes still need separate listening checks.

A person confirmed address entry and readable page content on an earlier build with a manual connection and a lease. Its Settings pixel check failed, so that session did not pass full acceptance. An IPv4 lease alone cannot prove internet access. The [station test](tests/station.c) exercises manual selection, address loss and renewal, timeout, rejection of stale requests and forgetting a network using simulated local services. The optional host test `python3.12 -B ports/fajita/tests/run_reader.py --sanitizers --loopback` uses an ephemeral certificate and loopback address to check parsing, TLS, size and time limits. X11 host tests also need XDamage development files. Run `python3.12 -B ports/fajita/tests/run_windows.py --sanitizers --keyboard-stress` to check 2,048 keyboard transitions over a synthetic settings window. It moves the candidate bar, changes the input area, verifies focus and alternates ordinary reads with MIT-SHM when available. These tests cannot establish physical interaction.
