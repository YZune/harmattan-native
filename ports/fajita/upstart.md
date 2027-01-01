# Restoring PR1.3 Upstart on the OnePlus 6T

[简体中文](upstart.zh-CN.md) · [Porting plan](../../docs/pr13-port-plan.md) · [Retail services](services.md)

## Default RAM desktops on the paired 6T

All ordinary Linux 7.3.9 RAM desktops use `upstart="networks"` in the private [pairing profile](README.md#physical-device-precautions). The builder selects the retail jobs automatically. No `--pr13-upstart` switch is needed. Pin the image, hardware pack and `pr13_sha256` for [the retail layer](pr13-layer.md) to that build. `sh start` plans the offline workflow. A different payload or an old profile cannot enable a live bearer.

The ordinary RAM and resident desktops both select `networks` and `configured`. RAM and subtractive resident boots use the merged PR1.3 `/etc/init`. Older resident builds keep their separate job tree. The subtractive resident image uses the daily network services. Outer PID 1 owns the resource source, storage, time limit and exit. It accepts a confirmed shutdown or restart only through reserved normal exit codes from its direct worker and flushes storage before acting. With persistent MyDocs, the worker checks that retail services see the same directory as the authorized mount.

Retail Upstart runs in its own PID namespace. It owns both buses, DSME, MCE, OHM, sensord, PulseAudio, CSD, SSC, Tonegend, Xorg, the compositor, input method and Home. Its FIFO reader passes `VIDEO_END` to Cell UI and the device lock. `DEVICE_LOCK_DONE` triggers the unmodified `xsession/group-networks.conf`. This group starts ICD2 and emits `NETWORKS_STARTED`. There is no fallback launch of ICD2 if the job fails. The board supervisor handles devices, file descriptors, session deadlines and return to fastboot.

| Available hardware | What ICD2 waits for | What follows the network group |
| --- | --- | --- |
| Offline, including the short desktop | The offline protocol modules. BlueZ has no controller. | The configured setup path reaches `BASE_BOOT_DONE`, the third-party group, `EXT_APPS_STARTED` and `INIT_DONE`. |
| Daily RAM, absent or locked SIM, searching or unsupported network | `DEVICE_LOCK_DONE` and the original group order | ICD2 can manage WLAN. No cellular account is required. |
| Same daily RAM image, eligible primary USIM | Same startup path | ICD2 can discover the RAM access point when GPRS appears. IMS uses its own QMAP channel. |
| Daily resident candidate and USB ROM rehearsal | Protocol stack only. BlueZ has no controller and ICD2 starts disconnected. | The same original completion jobs run. Only the installed system accepts local radio grants. |

The offline desktop supplies a writable MCE state directory and sets `pr13_setup=configured` in RAM. Only the master radio switch is on, avoiding the flight-mode confirmation. Without an active modem, Cell UI can wait ten seconds. The Home deadline accounts for this only after the actual `start-celluid` record following `VIDEO_END`. The first-use allowance, session timer and graphics checks remain independent. The launcher waits for `BASE_BOOT_DONE`.

The [daily RAM build](hardware.md#daily-ram-wi-fi) and [resident build](hardware.md#resident-wi-fi) share [request checks](wcn739/requests.rs). A paired daily OverlayFS boot (`--boot`) preselects master, cellular, WLAN and Bluetooth (15) in the volatile MCE files before the original plugin loads. The separate hardware permit follows the first volume handshake. The subtractive resident image reads the retail defaults (7) directly and requests cellular and WLAN at boot. Only the legacy resident layout starts with the master switch alone (1). Neither USB ROM rehearsal can grant hardware power.

The live overlay exposes only three read-only network attributes under the private `/sys/class/net`. The lease hook reads `wlan0/carrier`. The GPRS provider reads `rmnet0/statistics/rx_bytes` and `tx_bytes` for each new data link. The board verifies the guest inode and read-only mount before handoff and detaches both counters on disconnect.

The common driver set includes rfkill and pwrseq. On a Bluetooth request the board loads the six remaining modules and reports the appearance of hci0 across the private sysfs boundary. The Bluetooth pre-start waits for index zero in the kernel management interface before controller setup. The original group starts BlueZ and ICD2 in order, retaining stop conditions and respawn limits. At the original WLAN step in `group-desktop`, Upstart records the request for `xsession/wlancond`. The job also needs the WCN3990 readiness event, which replaces N9 WL1271 calibration. PID 1 emits that event once both the driver handshake and WLAN request are present. Either event may arrive first. The job retains its stop and respawn rules. Only the retail FIFO reader consumes startup events.

The system bus activates `com.nokia.eap` on demand. The adapter verifies the retail service declaration and the exact `/usr/bin/eapd` script, copies its validated session address export and executes the original `eapd.real` as the session user. Only this child of the EAP listener receives effective `NET_RAW` for EAPOL and `NET_ADMIN` for key installation. The shell, SystemInfo and session bus receive neither capability. The separate GPRS provider accepts context changes from the live ICD2 owner. Its system bus policy adds four property calls on the GPRS and context objects.

On paired RAM boots that start the radio early, the account manager waits up to 16 seconds for the first published SIM status. An absent sample still allows account startup. This wait does not apply to resident boots.

On daily RAM the session snapshot can fall after the welcome movie and device lock while the load queue is still running. During Bluetooth configuration the checker requires both launch jobs, the completed lock, the network group’s post-start process and the Bluetooth pre-start process in order. ICD2 must still be waiting. The final checks independently require the original BlueZ and ICD2 owners, a powered controller and the network completion event.

The [Rust modem adapter](baseband/serving.rs) publishes one observation of mode, SIM readiness, registration and signal for both original services. The [SIM1 and SSC bindings](uim/lib.rs) reject stale samples. The data adapter owns only GPRS and the call adapter leaves the modem name to SSC. SIM1 returns the RAM access point alias only for a ready primary card. It never reads the subscriber ID or card number. The daily path contains no deliberate loss and re-registration cycle.

The desktop prepares Xorg when the DSP writers appear. MCE, OHM and the desktop group wait for the first sensor sample. The authenticated daily pack uses Zstandard for the original input engine, photo library, first-use resources and hardware files. Boot image and USB size limits remain unchanged.

Both card states use `pr13_setup=configured`. The Rust observer accepts empty or no-ATR readers only when neither GW session is selected. It keeps the status feed running and skips online mode, packet data, IMS bearer and phone setup in that case. A locked or initializing card cannot trigger this path. The daily ICD2 job has no radio readiness barrier. The dedicated station test retains its barrier. `NETWORKS_STARTED` drives first-use selection, `MSTARTUP_DONE`, the network application group, operator setup, Cherry and tutorial decisions. The stock jobs publish `DESKTOP_VISIBLE` and `BASE_BOOT_DONE`, release the launcher and run the third-party group through `EXT_APPS_STARTED` and `INIT_DONE`. The screen observer no longer emits those completion signals. Retained station and FIFO captures remain readable.

### Configured replays on 31 December 2026

In the [full L4 batch](gles.md#full-l4-on-31-december-2026) on `b63354528ad0`, all eight core runs and the USB Power rehearsal reached `INIT_DONE`. Each verified 36 supervised services and stopped 98 jobs on exit. The eight core runs began replay after the event. The other 14 RAM diagnostics ran in isolation and provide no startup coverage. The daily radio and installed boot paths remain separate.

### Shared desktop checks on 30 December 2026

- The Chinese daily RAM build, USB ROM rehearsal and standalone candidate used identical PR1.3 jobs, 9,856 original files and the same 131,833,302 bytes of compressed [system resources](resident.md#system-resources-and-upgrades). The offline builds shared 9,796 originals and 108,654,655 compressed bytes. These comparisons exclude the outer loader, deployment settings and ROM header.
- On the paired 6T, the final offline Power rehearsal in RAM passed all 28 frames and 34 readbacks. Upstart reached `INIT_DONE` and PR1.3 mcompositor loaded Nokia Swipe. After a change to the outer init, the old image no longer matched. An independent rebuild of the final rehearsal matched its boot image, system package and manifest exactly. The phone returned to fastboot in 194 s.
- The untouched offline RAM desktop also reached `INIT_DONE` and loaded Nokia Swipe. It reported three GLES swaps against the required ten, so its capture failed acceptance. It returned in 195 s. Both runs preserved slot state. No installation, physical interaction, on-device radio test, storage persistence test, real shutdown or full L4 acceptance was performed in this batch.

### Unified daily image on 30 December 2026

Before the removal of automatic connection tests, the unattended 300 s Chinese RAM boot used an inserted China Mobile USIM. The paired phone returned to fastboot after 343 s with both slots unchanged. The independently checked report contains 34 original service owners and 96 stopped jobs. Both BlueZ reads showed one powered UART controller. ICD2 kept all four bus names and its WLAN and GPRS plugins. The modem published 31 serving samples. The two fixed cellular HTTPS requests succeeded once each and the data context closed. IMS registered and the call service reached listening. No call or SMS was sent.

| Event | Device uptime (s) |
| --- | ---: |
| `DEVICE_LOCK_DONE` | 46.35 |
| `NETWORKS_STARTED` | 50.10 |
| `MSTARTUP_DONE` | 50.12 |
| `NETWORK_APPS_STARTED` | 52.20 |
| `DESKTOP_VISIBLE` | 52.27 |
| `BASE_BOOT_DONE` | 52.29 |
| Launcher release | 52.30 |
| `EXT_APPS_STARTED` | 55.33 |
| `INIT_DONE` | 55.35 |

All eight network application starts were requested. The account-free ActiveSync check returned its expected code 5. The original third-party directory was empty. The final signal, runlevel 2 and successful boot counter agreed. Software tests cover two empty slots, a reader without a reset response, and a ready primary card. Physical no-SIM boot, Wi-Fi association, Bluetooth peer pairing and human interaction remain untested here. The compositor loaded Nokia Swipe and reported three swaps at rest. Full acceptance still requires ten. This is a targeted result.

Earlier candidates exposed a slow XZ decode, Home timing out while waiting for the radio, and a blocked first volume request during WLAN insertion. The daily pack now uses Zstandard. Radio work overlaps desktop startup after the first volume handshake. The original 15 s loader and 100 ms control limits remain in force.

### Earlier unattended checks on 30 December 2026

- A 300 s Chinese daily candidate returned in 344 s with both slots unchanged. Its complete 70,599-byte report verified 33 service owners and 54 stopped jobs. Cell UI and the device lock each started on their first attempt. The original group emitted `NETWORKS_STARTED` 12,390 ms after lock completion. All four ICD2 bus names belonged to the same Upstart process at the event and at shutdown.
- The first HAL read showed the modem starting. Original SIM1, SSC and CSNet then reported a ready card and home registration at connection, after stabilization and at shutdown. The 29 hardware samples spanned 3,628 to 267,748 ms on the modem clock with a maximum gap of 10,165 ms. The two authorized HTTPS checks each succeeded once. IMS registered, the phone entered listening mode and both data contexts closed. No call or SMS was sent.
- The phone ran the initial daily integration. After unifying the desktops and moving readback scheduling to Rust, the rebuilt daily image retained the exact hardware package and all 9,741 original source records. Its init binary changed. The common daily and Wi-Fi images passed offline verification against the original filesystem. Neither final image ran on the phone. Wi-Fi association and handover remain untested here.
- The unattended daily session loaded Nokia Swipe and reported three swaps. The minimum remains ten. These checks do not establish `RAM_VERIFIED`, physical visibility, touch or full L4 acceptance.

### Earlier default desktop checks

- Two 180 s offline sessions reached `INIT_DONE` and returned in 225 s each with both slots unchanged. The earlier failures exposed the missing MCE state directory and the Cell UI wait. The first successful boot lacked the keyboard and Home mapping records. The second verified 34 service owners, 96 stopped jobs, one Cell UI and lock attempt each, and a 10,050 ms wait to completion of that pair. The stock launcher was released after `BASE_BOOT_DONE`. The third-party queue was empty. The operator executable was absent.
- The first daily image stalled at the keyboard handoff. Waiting for the sensor sample just before the desktop group still left the OHM reply late. Both attempts returned before modem startup. With only Xorg prepared early, the Chinese daily session reported 28 supervised services, the stock animation and a working FIFO. The first USB reports containing desktop readiness, libconic, IMS registration and phone listening arrived at 41.7, 62.5, 64.4 and 65.8 s. Both fixed HTTPS checks succeeded once. No calls or messages were sent.
- The daily receiver used the touch prompt to choose its buffer size. The last intact prefix held 49,100 bytes at 186.4 s. All 135 prefix digests match. The phone returned in 342 s with both slots unchanged. The receiver now uses the same 128 KiB interactive limit as the device and verifier. A 76,264-byte offline capture reproduced the old 48 KiB rejection and passed the corrected transport check. We did not repeat the metered run at that point. The later candidate above supplied shutdown and the complete network report.
- The offline compositor loaded Nokia Swipe. The last recorded swap count was three during the untouched session. The original minimum of ten still applies. These results do not establish a full `RAM_VERIFIED` pass, physical visibility, touch or L4 acceptance. The interactive Wi-Fi image was built and verified against the original filesystem only.

### Stopping an OverlayFS RAM session

After a successful offline OverlayFS replay, `xbridge` writes its final display statistics and shuts down the sending half of its socket. It drains late screen notifications until `screen-service` closes its end. This lets a final dim notification arrive without resetting the connection. The entire drain has one 500 ms deadline. A timeout, invalid packet or nonzero exit from either process fails the replay. The worker collects both statuses in either order.

For `pr13_overlay.lifecycle=1`, the worker follows the service order in the retail `shutdown.conf` and `reboot.conf`. It waits for `stop xsession`, emits `core_shutdown` once, then emits `dsme_shutdown`. The board's `stopping group-x` event releases `xomap` in place of the N9 SGX dependency. This keeps X available to session clients during teardown. All three commands must succeed. The final owners, stopped jobs and removal of all three bus files are checked separately. The worker never runs the N9 power jobs.

Only the Desktop replay records the retail INFO log in private RAM. It checks up to 128 KiB appended from the stop request through the core event, using the same monotonic clock. The report confirms that the session reached waiting before the core event, then `group-x` requested a stop and `xomap` stopped. It also records the phase of `xsession/dbus` at the core event. The bus can still be stopping at that point. A failed command remains a failure even when every job later reaches waiting.

Earlier captures require their original `xomap` reply. A new worker only stops X directly to clean up an unsuccessful boot without an established session. The three earlier Desktop failures did not retain enough event history to identify the failing job.

## Trace the original events

Run from the repository root. Set `ROOTFS` to the locked N9 retail ext4 and `PRIVATE` to a private evidence directory. The output directory must be new. The tool checks the volume digest and [phase 1 inventory](pr13-audit.md) without executing retail scripts.

```sh
python3.12 -B ports/fajita/upstart.py --rootfs "$ROOTFS" --out "$PRIVATE/graph"
```

`jobs.tsv` records the digests, review groups and variables of all 147 retail jobs. `edges.tsv` records 370 static references including direct calls, variable candidates and runtime enumeration. To check a specific build, compare the [per-image inventory](pr13-audit.md) with the original declarations. A missing namesake can mean deferred activation, a board replacement or an unresolved gap. Verify ownership, events and client results on the device.

| Retail path | Dependencies and 6T boundary |
| --- | --- |
| System entry | `startup → sysconfig-early → /etc/init.d/rcS → BASE_OK → group-system`. The original scripts manage boot counts, devices, Aegis, time and boot state. The outer 6T supervisor prepares the volatile filesystems and hardware. |
| Runlevel | `rc-default` reads boot state and calls `telinit` to select 2 (user), 5 (charging while off), 3 (local test), 0 or 6. Levels 2 and 5 trigger `group-dbus`, levels 2 through 5 trigger `group-dsme`. The original path also controls power and reboot. |
| Display and mode | `group-dsme` waits for DSME and BME. The normal path goes from `BME_OK` through wipe, malfunction and flash checks to `FLASH_CHECK_DONE`. Then `started stserver-normal` triggers `group-mce` and `group-x`. The 6T keeps its DSME, MCE, OHM, sensor and display integration. The N9 device contracts for BME, SGX and Xomap do not fit this board. |
| X session | `group-console` starts `tracker-init` when early configuration stops. Retail `xsession` waits for both `started xomap` and `stopped tracker-init`. It emits `XSESSION_DEFAULT_STARTING` in normal use or `XSESSION_ACTDEAD_STARTING` for charging while off. |
| Desktop | `group-desktop` orders the session bus, theme, launcher, compositor, keyboard, Home and other tasks. It emits `DESKTOP_READY` and then `GROUP_DESKTOP_DONE`. The latter triggers the original 22-entry load queue. Emergency calls suspend the queue. |
| Unlock and first use | The FIFO relays `VIDEO_END` to the celluid startup task. `PIN_CODE_DONE` enters device lock. `DEVICE_LOCK_DONE` releases the network group. `NETWORKS_STARTED` leads to the setup decision and `MSTARTUP_DONE` releases the network applications. No-SIM, PIN, lock code and first use each need real event evidence. |
| Completion | `NETWORK_APPS_STARTED` starts the operator step. Its completion and `CONNDLGS_READY` lead to Cherry and the swipe tutorial. Tutorial completion starts the desktop step and produces `DESKTOP_VISIBLE`. This event, `LOAD_LAUNCHER_DONE` and `NETWORK_APPS_STARTED` must all arrive before `BASE_BOOT_DONE`. The third-party group enumerates `/etc/init/apps` at runtime, followed by `EXT_APPS_STARTED → init-done → INIT_DONE`. |

Investigate the first missing prerequisite before downstream timeouts. The experiment excludes retail wipe, flash, persistent lock changes, reboot and persistent first-use writes. It never manufactures BME, unlock, network or system-complete events.

## System and session jobs

New Linux 7.3.9 RAM and resident desktops and [core replays](gles.md#grouped-739-diagnostics) use this mechanism. Core runs use the ordinary offline radio defaults and the configured job graph. The bridge waits for the guest’s `/run/INIT_DONE` marker before starting the action clock. The verifier checks the guest event sequence, the replay marker, device timestamps and separate startup and action budgets. The Apps test seeds its music index once after the supervised miner starts. Fault injection and other isolated tests can use a smaller graph. Keep earlier installed images and other boards separate.

The board PID 1 prepares the volatile filesystems and keeps the independent deadline and bootloader return. It starts the original ARM32 `/sbin/init` as PID 1 in private PID, mount and UTS namespaces **before** either D-Bus daemon starts. The desktop worker joins the guest PID namespace with its own hardware mounts. Both buses, the desktop and the supervised jobs can now resolve one another's process IDs. A client outside a daemon's PID namespace could otherwise appear as PID zero. The worker retains an outer proc descriptor for the ownership check. The services share volatile `/dev/shm`. Xorg keeps its separate network namespace. Other clients use the shared offline network namespace.

The [builder](upstart.py) checks the original jobs, launcher wrapper, init, initctl, libnih, libnih-dbus and load script against the locked N9 volume. The HAL generation mounts 50 jobs (53 for feedback or the online diagnostic) and 52 applicable mandatory checks read-only over the guest’s `/etc/init` and `/etc/init.conf`. The network generation adds four jobs and three mandatory checks. Three board jobs record `VIDEO_END`, the player’s exit and `DEVICE_LOCK_DONE`. Upstart runs each service through a fixed job and program pair. The FIFO reader runs under the guest init as root. For user services the adapter clears supplementary groups, switches to UID/GID 1000 and replaces itself with the retail process. The main service is a direct child of retail init. Original binaries, media and the retail volume stay unchanged.

| Trigger | What runs | Board boundary |
| --- | --- | --- |
| `runlevel RUNLEVEL=2 PREVLEVEL=N` | `group-dbus` starts `dbus`, waits for its socket and starts `gconfd`. | The board checks the socket owner and calls `ListNames` before requesting a session. |
| `fajita-session-requested` | `xsession/dbus` publishes the session and `tracker-init` prepares the user’s Tracker directories in RAM. The 6T needs both buses before transferring the offline package. The task uses UID 1000 here and skips N9 media migration and first-boot timestamp changes. | The daemon writes its address and PID to descriptors 5 and 6. Its job publishes `/tmp/session_bus_address.user`. Check the address, PID, export and live bus before launching clients. |
| `fajita-x-ready` | `group-x` starts `xomap`. Xorg signals readiness with `-sigstop` and Upstart uses `expect stop`. | Wait for the panel, virtual touch node and raster buffers. The board replaces the N9 SGX prerequisite. Keep the retail `nice -15` setting. |
| Runlevel and `fajita-mode-ready` | `group-dsme` starts `dsme` with `BOOTSTATE=USER` and `DSME_INIT=1`. | Keep the retail `dsme-server` with heartbeat, dbusproxy, state, iphb and dbusautoconnector. The 6T supplies the heartbeat through a one-use Unix socket. Match its peer PID, UID and GID before the first pulse. The N9 hardware watchdog supervisor and power modules remain excluded. |
| `started group-dsme` and `fajita-sensors-ready` | Once the IP heartbeat socket is ready, `group-mce` starts `mce`, `ohmd` and `sensord` in retail order. | Require actual light, proximity and acceleration samples. Map the APDS node and the matched evdev `eventN` and `inputN/poll` interval. Only the interval receives a sysfs bind. MCE keeps the private input streams and RAM backlight controls. |
| Same device readiness event | `group-hal` starts `pulseaudio`, `csd` and `sscd` in order. Both groups finish starting before the desktop. | Both N9 groups wait for `started stserver-normal`. The 6T uses the existing `group-mce` prerequisites for both. Wait for the [speaker monitor](services.md#system-sound-and-speaker) before releasing the desktop. Omit N9 hal and infoserver. |
| `started xomap` and `stopped tracker-init RESULT=ok` and `fajita-desktop-ready` | `xsession` emits `XSESSION_DEFAULT_STARTING` on the normal user path. | Prepare the startup FIFO, renderer and descriptor sockets first. The board sets the user environment in place of Aegis and the full Xsession shell. |
| `XSESSION_DEFAULT_STARTING` | `xsession/group-desktop` requests `mprogressindicator` and `fifo-to-initctl` without waiting, then starts `timed`, `mthemedaemon`, `policy-cfd`, `applauncherd PAR1=--boot-mode` and `mcompositor`. One second later it starts `sysuid`, `qmkeyd` and `devicelockd PAR1=-prestart`. After another second it starts `mpi-animation`, `meego-im-uiserver` and `mthome PAR1=-prestart`. | Keep the retail theme socket alias and the launcher wrapper’s 50 bytes of argument padding. Boot mode defers booster caching. Check `/tmp/boostm` after the keyboard starts. |
| Three seconds after Home prestart | Emit `DESKTOP_READY`, start `celluid PAR1=-prestart`, wait one second, start `immvibed`, `ngfd` and `mfeedbackd` in the feedback replay and online diagnostic, wait twice for one second and emit `GROUP_DESKTOP_DONE`. | Both images provide the 6T vibration driver and device node. The online diagnostic checks ownership and the initial and final actuator states only. |
| `GROUP_DESKTOP_DONE` | The original load script starts the file miner, OHM session agent, contactsd, commhistoryd, clipboard, SmartSearch and Tonegend in order. Without `--pr13-setup`, this also starts the offline FeedEngine. | Only profiles without setup use this event in place of `BASE_BOOT_DONE` to release `signal-applauncherd`. The setup profile defers FeedEngine to the original network application group. The original three-event join releases the launcher in setup images. |

### Launcher handoff on OverlayFS

In a 120-second offline capture, the original launcher was ready at the session check. At the final check both `applauncherd` and `applifed` were stopped and Dialogs had fallen back to a direct launch. The capture did not retain the first exit status. A separate run kept the original owner. Neither run establishes why the first launcher exited.

Lifecycle version 1 keeps `BASE_BOOT_DONE` and the original signal job. BusyBox can match a newly forked booster by its inherited program name. The job now takes the main PID from `initctl status`. Before delivering `SIGUSR1` once, the adapter checks the executable, parent, handler and the PID and pidfs identity saved at the first authenticated handoff. The worker and the job see the same inner PID. The worker reads exit status from the retained pidfd.

Only retail Upstart can request a replacement under its original restart limit. The worker accepts that handoff after the previous pidfd reports exit. The original script clears `PAR1`, so a replacement starts without `--boot-mode` and keeps the wrapper’s 50 spaces. The first owner and signal receipt stay fixed. An exit or a replacement still fails capture acceptance.

### Startup signals on the system bus

On new configured and first-use desktops, two original post-start scripts own the early signals. The builder checks their commands and positions against the locked jobs. The 6T still needs the session bus before loading the offline package.

1. `xsession/dbus` reads the address and PID, publishes the session address and sends the empty `session_started` signal. It skips Aegis. The independent bus handshake still gates the offline transfer.
2. After Xorg starts, Tracker initialization succeeds and the board supplies the graphics channels, `xsession` selects USER runlevel 2 and waits for `initctl emit "$XEVENT"` with `XEVENT=XSESSION_DEFAULT_STARTING`. It then sends `runlevel_switch_done` with signed int32 value 2. The board releases the desktop asynchronously so channel handoff can proceed while the group starts.

The default system-bus policy denies startup signal publication. UID 0 can perform the bus handshake and send only these two signals plus `desktop_visible`, `base_boot_done` and `init_done` at the original path and interface. Isolated diagnostics without the setup chain retain their separate screen-service behavior.

The UID 1000 `fajita-startup-signals` observer subscribes on `starting xsession/dbus`. Upstart waits for its `expect stop` handshake. The verifier checks the observer PID, the two post-start records, the session bus PID and the actual message order, unique senders and payloads. Require one of each signal, with `session_started` first and `base_boot_done` before `init_done`. While the wizard, Cherry or tutorial is pending, require only the early pair. The original desktop job queues its event before sending its signal, so other jobs may overlap. This evidence shows publication. It cannot prove how DSME or timed handled a signal. The retail group requests timed after starting the session bus. Older captures with only an `init_done` observer remain readable and do not attest to the new handoff.

### Handing the desktop to Upstart

The builder checks the selected commands against the locked `group-desktop` script in order. Of its 26 direct starts, fourteen run inside the group in the base experiment, seventeen with feedback and nineteen with setup. The session bus starts earlier, and Xorg belongs to `group-x` as on the N9. The earlier desktop-only counts of 29 long-running services (32 with feedback) exclude subsequent network and setup jobs. Count the startup player separately.

The nine direct starts outside the ordinary feedback replay fall into these groups. All names below omit the `xsession/` prefix.

| Retail jobs | Current handling |
| --- | --- |
| `dbus` | Already supervised by Upstart. Session publication precedes the offline payload transfer. |
| `extra-modules`, `wl1271-cal`, `usb_moded` | The first two target OMAP3 and WL12xx hardware. USB remains dedicated to the paired transfer and return. |
| `mstartup`, `cherryui` | Setup profiles put both prestarts back between the animation and the keyboard. Their own checkers decide which interfaces appear. |
| `signond-launch`, `wlancond`, `wappushd` | Single sign-on activation, Wi-Fi policy and WAP push remain outside the offline test. |

The [graphics bindings](desktop_jobs.h) provide one root-only Unix socket per job so the player and theme can connect in either order. Before transferring the log and any device descriptors, the board checks the peer credentials, executable and job slot. Applauncherd joins the apps cgroup. Xorg, mcompositor, sysuid, the input method and Home join the UI cgroup. Xorg receives the render and scan channels and raster buffer. The player and compositor each receive their own renderer channel and shared memory. Home receives the card channel. The board retains the physical panel, X bridge and GPU workers. Only translated touch reaches X and the feedback reaction maps.

Home uses `-upstart -prestart` and the retail `expect stop` handshake. On RAM and resident desktops the [original desktop job](#from-network_apps_started-to-base_boot_done) calls `com.nokia.MApplicationIf.launch` on `com.nokia.meegotouchhome` at `/org/maemo/m` after the tutorial decision. In earlier diagnostics without setup jobs, the board issued that call after `start/running`. Check the actual desktop events and the welcome timing window independently.

The three signal jobs resolve their targets with retail `initctl status`. The adapter validates the signal, parent, executable and installed handler and uses a kernel process descriptor. `mpi-animation` sends signal 16 to the player. `signal-applauncherd` sends `SIGUSR1` to the launcher. `mwelcome` sends `SIGUSR2` to the player on the retail condition `CELLUI_READY and ohm-running and GROUP_DESKTOP_DONE`. PID 1 checks the signal receipt and the running job. Earlier FIFO images used the additional board event `fajita-welcome-ready`.

### From the welcome movie to VIDEO_END

The board creates `/var/run/upstart.fifo` as root with group 1000 and mode 0620. It opens neither end. The job keeps the original stop condition, OOM adjustment and limit of three respawns in 300 seconds. It goes directly to the original exec line, skipping the branch that would create a world-writable pipe. At Home prestart check the BusyBox interpreter, exact script arguments, guest parent, credentials and the inode on standard input. Require the same main process in both full snapshots.

The unchanged retail script reads the player’s message and runs `initctl emit --no-wait VIDEO_END`. Of all 147 retail jobs, only `xsession/ui-startup/start-celluid` consumes that event. The active directory includes this task and its successor, `xsession/ui-startup/start-devlock`. A local observer records the reader and player statuses on that event. [Rust](upstart/lib.rs) requires both complete replies and the two expected live PIDs before the [board](startup_session.h) requests the player’s existing stop. A successful run needs the player’s normal exit, the `stopped xsession/mprogressindicator` result, a readable process descriptor confirming exit, a clean renderer exit and the existing movie, scanout and timing checks. The deadline can still terminate a stuck player. A timeout fails the replay.

### From VIDEO_END to DEVICE_LOCK_DONE

The two retail processes already exist when the movie ends. The normal path uses one guest init, one FIFO reader and the existing session bus.

| Event or position | Retail job | Evidence |
| --- | --- | --- |
| After `qmkeyd` | `xsession/devicelockd` starts with `-remote-theme -prestart`. | Its PID precedes the input method. The same guest PID owns `com.nokia.devicelockd`. |
| After `DESKTOP_READY` | `xsession/celluid` starts with `-prestart`. It emits `CELLUI_READY` through the FIFO. | Its PID follows Home and precedes feedback and the load queue. It owns `com.nokia.celluid`. The retail welcome condition must complete. |
| `VIDEO_END` | `xsession/ui-startup/start-celluid` calls Cell UI. | The session call must return successfully. |
| `PIN_CODE_DONE` | `xsession/ui-startup/start-devlock` calls Device Lock. | The call must start after Cell UI was invoked and return successfully. |
| `DEVICE_LOCK_DONE` | A board job timestamps the event. | Both launch jobs and the observer must move from waiting to running and stop with `xsession`. Ordinary RAM boots include `group-networks` by default. The projection still excludes `disable-notifications`. |

Both daemons keep the retail priority, OOM adjustment, session stop condition and three respawns per 300 seconds. Respawns drop `-prestart`. The RAM system omits the reboot directive. Its init already receives `runlevel RUNLEVEL=2`, so the two launch jobs match that event directly without reading utmp. The [UID adapter](init.c) replaces `aegis-exec` with the board's existing user environment. [Rust](upstart/lib.rs) accepts only the two fixed script paths. The two UI jobs add only four name registrations on the system bus. There is no access to the phone's credentials or persistent lock settings.

Both scripts use the original `dbus-send` to call `com.nokia.MApplicationIf.launch` at `/org/maemo/m`. Keep the 10 s reply timeout, up to three attempts and 5 s between attempts. Exhaustion fails verification. The retail fallback that forcibly replaces the prestarted process is excluded so a replacement cannot count as a successful handoff. Record the attempt number and the call and reply times from `/proc/uptime` at 10 ms resolution. Discard the reply body. A daemon can emit its event before its reply reaches the caller. Compare the starts of the calls with each other and with the final event.

### From DEVICE_LOCK_DONE to NETWORKS_STARTED

[Ordinary RAM desktops](#default-ram-desktops-on-the-paired-6t) select the network group automatically. The options and table below cover separate diagnostics.

For these diagnostics, add `--pr13-networks "$KERNEL_WORK/bluetooth"` to the Upstart command. Export that directory with [the 7.3.9 builder](linux739.md#separate-739-radio-bundle) and `--bluetooth` for the matching kernel. The directory contains only pinned driver modules. The existing authenticated RAM extension delivers them before the services run. These images also deliver the original face detection library in that extension. The boot image limit remains 60,500,000 bytes. Without the new argument the HAL generation remains available.

| Session | Profile `upstart` | Controller |
|---|---|---|
| Offline history, keyboard, media or feedback | `networks` | Kernel protocol stack only, UART6 disabled |
| Offline graphics or policy recovery | `networks-graphics` or `networks-recovery` | Same offline stack |
| 300 s online panel | `networks-cellular` | Same stack and the original GPRS plugin |
| Same panel plus `--pr13-bluetooth` | `networks-bluetooth` | WCN3990 on UART6, MCE master, cellular and Bluetooth enabled |

Use a new paired image profile with its exact generation and both payload digests. Keep the original offline replay or online one-use command and the corresponding checks below. A successful online run also requires the existing loss and re-registration cycle. Only the last row can enable the controller. No WLAN driver, WLAN daemon, DHCP client or data connection is requested.

1. The stock FIFO delivers `DEVICE_LOCK_DONE`. Upstart runs the original `xsession/group-networks.conf` byte for byte. It requests `bluetoothd` then `icd2`, tolerates failure of either command, sleeps one second and emits `NETWORKS_STARTED`. A separate observer timestamps that event and reads the services without activating them. The group and both daemons must be waiting at the initial session snapshot and stopped after shutdown.
2. The [job definitions](upstart.py) preserve both stop conditions, niceness, OOM adjustments and respawn limits. The board launcher supplies the user identity in place of Aegis and runs the original foreground commands. Bluetooth sockets require Linux’s initial network namespace. Only `bluetoothd` receives NET_ADMIN and NET_RAW. The original `icd2 -l2` has a private network namespace and a writable RAM PID file. The N9 IDLETIMER module and DHCP hooks have no interface to operate on in this session.
3. Check the two PID views and plugin mappings. At the event and again before shutdown, require the same BlueZ system bus owner, four ICD names sharing one owner, no session bus shadows, zero active connections and a disconnected ContextKit property. Check the real BlueZ adapter list. The controller build also requires both `Powered` replies and two successful kernel HCI reads. An event alone cannot establish readiness.

[BlueZ 4.91 HCI enumeration](https://github.com/bluez/bluez/blob/4.91/plugins/hciops.c#L2630-L2649) initializes an already powered controller immediately. For a newly configured controller, Linux can hide HCI_UP during the automatic power-off interval. The hardware adapter waits for a positive power reply before entering the original daemon. The kernel and BlueZ supply the sockets, controller and D-Bus objects.

### From NETWORKS_STARTED to NETWORK_APPS_STARTED

Offline and daily RAM desktops use `configured` automatically. For a diagnostic, add `--pr13-setup configured` to the network feedback replay or the 300 s network panel. The panel also accepts `fresh`, `cherry` and `tutorial`. Use `--pr13-upstart --pr13-networks DIR` and a new image-specific paired profile. All resume points are private to RAM. Diagnostics without setup retain the earlier FeedEngine timing.

* The desktop group requests `mstartup PAR1=-prestart` just after `mpi-animation`, ahead of the keyboard and Home. The board replaces Aegis with the same uid 1000 handoff used by the other jobs. The original `mstartup-checker` reads the session language and region, clock state and acceptance file. For this checker the configured replay supplies an empty, readable `/var/mstartup/settings_accepted_by_user` in RAM. It records no preference on the installed system.
* At `NETWORKS_STARTED`, `xsession/ui-startup/start-suw` emits `MSTARTUP_DONE` for a genuine negative result. A positive result takes the original session bus launch path. An unattended fresh boot must retain the wizard, with no completion or network application starts. PR1.3 passes `RESULT` to listeners of `stopped`. A listener runs the guarded post-stop body and requires a successful exit, a completed D-Bus launch and the acceptance file. Stopping the untouched wizard with Xsession must leave every network application stopped.
* The original `group-nw-apps` body runs under PR1.3 Upstart. The private session lacks utmp, so the job supplies the session runlevel to the original `runlevel` command. It starts `msyncd` and `conndlgs`, waits one second, requests `mission-control`, `feedengine`, `active-syncd`, `messageserver PAR1=0`, `applifed` and `ombengine`, waits another second and emits `NETWORK_APPS_STARTED`. Each start tolerates failure. Check job state, process mappings and bus ownership independently.

The file list and digests live in [first_use.py](../../core/pr13/first_use.py). Only this profile adds the exact executable byte count to the raw extension budget. The compressed transfer budget, transfer deadline and boot image size limit stay fixed. The online setup image starts the existing USB transfer during panel observation. Drivers still wait for the last panel sample. The session bus adds the named first-use clients. The system bus grants ownership of `com.nokia.icd_ui`. This adds no data bearer, WLAN settings, account or message.

| Job | Evidence in a configured, account-free session |
| --- | --- |
| `msyncd` | The same PID in Upstart, the original executable and the session service. |
| `conndlgs` | Upstart tracks the waiting M invoker. Its booster maps the original client and owns both the system and session names. |
| `mission-control` | The PR1.3 launcher and the daily phone adapter both request the same service from the session bus. The bus starts one retail server. A read-only activation override in the daily namespace loads the Cellular label adapter only into that server. The phone adapter checks the service PID throughout the session. The final report must match that server’s module mapping and both bus owners (Mission Control and AccountManager). |
| `feedengine` | Absent at the session checkpoint. The final process and session name agree with the late Upstart owner. |
| `active-syncd` | The original `-D --check` path returns 5 in the branch for missing ActiveSync accounts. Preserve Upstart's `failed 5` and accept only this specific result in the account-free fixture. |
| `messageserver PAR1=0` | The original `qmftool -q` gate declines startup. Upstart treats exit 255 as normal. |
| `applifed` | The original wrapper uses the Qt booster. Check its mapped executable and the memory subscriptions below. |
| `ombengine` | Require a normal stop and release of both names in this fixture. Delivery to a configured account remains untested. |

### From NETWORK_APPS_STARTED to BASE_BOOT_DONE

In a setup image, the original Home stays in prestart mode until the desktop job calls it. The board no longer asks Home to launch at the end of the desktop group. The display bridge can show the original flight dialog or a full-screen setup client before Home. The offline replay still requires both button regions, the title and two matching Cell UI owners before declining flight mode once. It must see the real SIM banner before starting the Home checks.

| RAM profile | Starting state | Last expected step without user input |
| --- | --- | --- |
| `fresh` | No acceptance, Cherry state or tutorial marker | The first-use wizard holds the chain before `MSTARTUP_DONE`. |
| `cherry` | Only the acceptance file | The original Cherry checker permits Ovi Startup. The launch waits for both the operator event and the connection dialogs. |
| `tutorial` | Acceptance and a completed Cherry state | Cherry declines. The original `swipe-tutorial` owns the screen. |
| `configured` | All three resume points | Home is activated and the three-way join can release the launcher. |

1. `group-load-launcher` retains the emergency check, runlevel and `LOAD_LAUNCHER_DONE` tail. The seventh selected service, Tonegend, can start after the movie ends. HAL and lock plugin checks still precede `VIDEO_END`. If the FIFO receipt precedes the session snapshot, require a stopped player, an active video event and a released Cell UI launcher. Check both launches and `DEVICE_LOCK_DONE` at the final snapshot. The original `start-operator` starts `operator-startup` after the network applications. This PR1.3 edition has the job but lacks the optional `/usr/bin/operator-startup`. Its own executable test skips the command and its post-stop emits `OPERATOR_STARTUP_DONE`.
2. `cherryui` runs the stock checker at the desktop group's prestart position. The board hands the original `ovi-startup` process to uid 1000 in place of the Aegis wrapper. `start-cherry` waits for `OPERATOR_STARTUP_DONE` and `CONNDLGS_READY` from the original dialog service through the FIFO. A negative decision can advance immediately. A positive one requires a successful launch, normal exit and saved state. The RAM image omits the activation SMS sender and provides no data connection.
3. `CHERRYUI_DONE` starts the original swipe tutorial job. A previously completed tutorial lets the job emit `SWIPE_TUTORIAL_DONE`. With no marker the tutorial owns completion. `start-desktop` issues the stock session call in pre-start so its uid handoff is a direct child of Upstart. Only a successful reply permits the post-start marker, `DESKTOP_VISIBLE` and `desktop_visible` signal.
4. The unmodified `base-boot-done` job requires `LOAD_LAUNCHER_DONE`, `DESKTOP_VISIBLE` and `NETWORK_APPS_STARTED`. It sends `base_boot_done` on the system bus and emits `BASE_BOOT_DONE`. Verify the single `SIGUSR1` receipt against the launcher's original PID. Every setup profile uses this trigger, including offline feedback.

The launcher's own boot mode disables cache initialization and removes the booster respawn delay. Leaving it enabled after Home appeared let Notes open in 256 ms but Maliit never mapped a keyboard. In the earlier experiment, releasing it with the application group restored normal mode. With the original standby delays the browser request then held up Notes for 4.20 s, beyond the existing 3.9 s limit. Reducing the CPU threshold had not fixed this queue and was discarded.

The 125 locked first-use inputs include 40 files in the executable payload. The 17 original tutorial images (344,026 bytes) travel in the existing desktop resource pack with their original hashes and paths. Only setup images permit this additional directory. The QML stays in the RAM disk. This keeps the existing 60,500,000 byte boot limit. The five-second offline sensor check starts at the desktop marker so both compositor angles exist in its observation window. The longer online observation still starts with the session.

The configured session uses checked private bind mounts. In `nokia.conf` it omits only `camera-ui`, whose prestart raised a viewfinder over Home. The browser service passes `--respawn 0` to the retail invoker so the next M booster is available without the default three-second delay. The configured Feedback diagnostic still checks the two service launches, Call History, Fenix, Contacts, Calendar, the browser and the user's Notes launch in order.

Restoring `com.nokia.Messaging` also restores the original priority-two Messaging standby request between Call History and Fenix. On images marked `pr13_local_actions`, use the same zero delay on this service's invoker so adding it does not impose another three seconds on the following M booster. Keep the original service files and binaries intact, including Fenix's flags and the visible Messaging launcher. Verify both service names, dispatch order and reuse independently. An earlier diagnostic saw the first Fenix process killed by signal 9 and dispatched again near unlock. The sender was not established. Keep detecting extra launches and revisit the separate camera exception with its prestart path.

In the Settings replay, `INIT_DONE` can precede the last standby dispatch. On a paired run the browser was still queued when Settings needed a booster. The panel reached the foreground 3.81 s after the tap, missing the 2.65 s check. The [launch observer](launch_check.h) now signals the dispatch of the browser from the original queue. Only Settings waits for this second condition before starting its script. Check the actual launch sequence and the position of the replay marker. A missing or late dispatch cannot substitute for a Settings image.

For online observations, wait for the active setup step or the launcher receipt before testing the controlled loss and return of service. Match the active window and X focus to the original process. Compare the root pixmap handle with the one reported by the Sysuid owner of `com.meego.core.MStatusBar`. Check the original cellular client and modem even when an application hides the status bar. Only the configured session can certify all three Home icons.

`libmemnotifyqt` opens both `default.mn` and `applifed.mn`. The pinned kernel uses cgroup v2 without the N9's v1 event controls or separate standby pool. The Qt booster child exposes just the two requested controls in RAM. [The adapter](memnotify.rs) samples `MemTotal - MemAvailable` every 500 ms. Both pools use the same whole-device reading. The limit and reading use KiB so they fit the 32-bit consumer. This library alone uses the same KiB scale for its signed sysinfo capacity check. The original library derives thresholds of 90% and 85%. When the kernel coalesces repeated writes to a control pipe, the adapter accepts only byte-identical registrations. It checks each eventfd and sensor pair and signals a crossing in either direction. Test crossings on the host. Device registration alone cannot prove low-memory behavior.

### From BASE_BOOT_DONE to INIT_DONE

In standard RAM sessions and diagnostics with `--pr13-setup`, `BASE_BOOT_DONE` independently releases the launcher and starts the final application group. Original jobs emit both completion events. The screen observer no longer duplicates them.

1. `xsession/group-ext-apps` keeps the retail script, including the runlevel check, three-second pause, enumeration of `/etc/init/apps/` and `exec /etc/init/xsession/load-launcher.sh 0 1 apps …`. The original directory is empty in this PR1.3 release. Check its mode and contents at selection and require an empty read-only directory in the active job tree. On the host, run the same scripts with two temporary job names, a controlled load sample and recorded start calls. The image contains neither test job.
2. The group's post-stop emits `EXT_APPS_STARTED` even on a loader failure. Require a separate successful Upstart exit result. `xsession/init-done` then sends `com.nokia.startup.signal.init_done` on the system bus, emits `INIT_DONE`, logs the event and completes the boot counter. The startup observer reads the single signed 32-bit runlevel on the original signal path. Require level 2, the ordered events, a matching counter and the final job states. The launcher does not wait for this signal.
3. Each RAM image starts without a boot counter, even when it has user setup markers. At `startup` the counter section of `sysconfig-early` records one start and creates `/var/run/first-boot`. The original `group-desktop` branch sleeps five seconds there. Its usual one-second branch applies to subsequent boots. Check the welcome signal in the corresponding 10–12 or 6–8 second window, with the upper bound excluded. Keep the movie and total playback limits. Before MCE, `group-mce` starts the boot ID section of `sysconfig-late`. Only a completed boot may have one finish, the matching local ID and no first-boot marker. The report contains only the comparison result.
4. The board retains device, entropy, FIFO and CPU frequency management. Skip N9 `rcS`, sysctl, package updates, extra version logging and the governor write. The counter and ID live in RAM. A pending wizard, Cherry or tutorial must leave the count unfinished and produce none of the final events or signal receipts.

The online display observer reads the first-boot marker at startup. It accounts for the extra four seconds of the retail wait separately from the 20-second Home watchdog. The movie, application queue, user input and panel session retain their own clocks. During setup, sample the HAL clients and lock plugin once on the first poll after the real welcome signal. Both must be ready before the full session snapshot and `VIDEO_END`. Waiting for every queued process before launching these checks made their order depend on the remaining movie time.

### Original cellular state and the device lock UI

With only the two UI services, Cell UI's Qt timer called `QueryManager::startResponseTimeout()` after 10,000 ms. The new projection restores the producers of cellular state. It keeps the defaults, plugin discovery and `-z` command from `csd.sh`, enabling SIM1 and CSNet. Upstart sets the OOM adjustment. The PID file lives in RAM. The projected script omits a second OOM write and the N9 modem reset branch. SSC uses its foreground arguments `--no-info -f`. Both daemons enter separate network namespaces before dropping to UID 1000. CSD keeps `expect stop`. Their respective respawn limits are ten and three per 300 seconds. Both stop on `core_shutdown`.

| Offline source | Required at session startup and again before exit |
| --- | --- |
| CSD | The retail daemon owns the SIM name and maps both plugins. `GetSIMStatus` returns the original `ModemNotReady` error. No CSNet name was observed without Phonet. |
| SSC | The same sscd owns `com.nokia.SSC.Modem` and `com.nokia.phone.SSC`. The modem state is `Starting`. Power and Phonet states are both `None`. |
| MCE | The original `libradiostates.so` is mapped. All six defaults are off and `get_radio_states` returns 0. |

The system bus permits six additional name registrations and four read methods. It denies changes to the radio state. Observers disable D-Bus auto-activation. This path leaves the physical modem off, reads no SIM identity and supplies no synthetic SIM or PIN events. The results cover the offline environment only.

In the isolated Chinese flight-mode replay, the [input check](ui_check.h) identifies the original Cell UI window and its owner. [Rust](scanout/offline.rs) matches the prompt glyphs and exact pixels of both buttons in two consecutive samples before the replay taps No once. The replay checks the original SIM error banner before starting the desktop steps. Keep the six-second Home budget, total replay deadline and pixel checks. The banner alone cannot diagnose a physical SIM.

The locked volume has no export for the strong `LockWindow::setOrientationAngle(M::OrientationAngle)` reference in `liblockui.so`. The Qt metacall passes the same window pointer and angle to this slot. The [ARM32 binding](lock-orientation.c) forwards the two arguments to the original `MWindow` method. Only the device lock daemon preloads this binding. The plugin still loads on demand. Image verification checks the strong imports and exports. A separate unprivileged [Qt 4 observer](bus-check.cpp) resolves all symbols immediately, instantiates `LockUIPlugin` and checks its interface. The empty RAM home has no lock code and does not trigger the code-entry screen. The sysuid screen lock replay exercises another component.

### Physical modem and retail SIM1 plugin

Use `--pr13-upstart --wcn-739 online --session-seconds 300 --chinese` for the separate [direct RF diagnostic](hardware.md#direct-rf-online-request). Supply the diagnostic radio bundle explicitly. Pin both payloads, `upstart="hal-cellular"`, `wcn739="online"` and `wifi_calibration_readonly=true` in the profile. Use the one-use `--wcn-online-once` launch. Omit the unpowered predecessor, offline replay options, scripted input and full-screen captures. Model, pairing, battery, slots, USB, hardware and single power permit checks remain active. This may register with an operator. Keep the data interface down. WLAN, calls, SMS and IMS bearers stay disabled. **This diagnostic deliberately interrupts cellular registration once.** Keep `hal-online` and `hal-network` only for their matching earlier images and captures.

1. Retail `group-hal` starts `pulseaudio`, `csd` and `sscd` in order. CSD and SSC keep their own network namespaces. `group-mce` and the desktop jobs follow the original events. MCE stores master and cellular policy in RAM at `/var/lib/mce` and reports 3. Only the hardware service controls the modem.
2. The hardware service requests power while audio is idle, in parallel with desktop startup. A late IMSA announcement can complete the same cold lookup within its five-second deadline. After primary selection and the online decision, the [Rust observer](baseband/serving.rs) immediately reads DMS mode, the selected UIM card and NAS registration. Registered LTE adds signal measurement within the same five-second deadline. Poll every ten seconds in steady state and more frequently during initial search and RF transitions. Home and roaming require online mode, a ready selected primary card, registration and at least one attached domain.
3. Each complete sample atomically replaces `/run/csd-uim` in RAM. Its 13 bytes carry a monotonic timestamp, mode, card readiness, registration class, bars and RSSI. Use the [6T LTE RSRP scale](baseband/signal.rs). No subscriber identifier, operator code, location or PIN crosses this boundary. The writer withdraws on error. Both [Rust consumers](uim/lib.rs) check freshness every 250 ms and expire samples at 16 seconds. The last sample remains available through the final read and the RAM filesystem is discarded at reboot.
4. CSD opens only SIM1 and CSNet without `RTLD_DEEPBIND`. The original SIM1 route and callbacks report `GetSIMStatus`. CSNet used to stop before registering its objects because libisi could not open an N9 Phonet socket. During `isi_csnet_init` alone, the [ARM32 binding](uim.c) supplies a local datagram socket for that thread's Phonet socket and bind calls. This lets libisi install its watch. The driver delivers registration changes through the original libcsnet notification and service status callback. The plugin owns the name, properties and signals. Only measured status is supplied. The original signal strength callback receives the level as a percentage and signed RSSI. The retail `CSNet.context` exposes registration, service and signal bars through ContextKit.
5. Only the pinned `sscd` loads `libfajita-ssc.so`. Its `isi_poll` binding bounds the wait and calls the retail power, modem, SIM and network publishers and change dispatcher on the ISI thread. These functions are local to this fixed-address ARM executable. [Image verification](upstart.py) requires the exact retail binary and [checks the driver symbols](toolchain.py). SSC leaves the Phonet link at `None`. The binding does not implement N9 power commands or the full ISI protocol.
6. Before `VIDEO_END`, the [read-only observer](bus-check.cpp) checks retail SIM1, SSC, CSNet, MCE, Qt cellular and ContextKit. Preserve the original FIFO, both launch calls, SIM check and device lock events. Require both first attempts to succeed and `DEVICE_LOCK_DONE` within ten seconds. Cross-check fresh readings from the same owners at Home, loss, recovery, around 120 and 200 seconds and before exit. Verify USB delivery times, nine job snapshots and the 128 KiB report limit.
7. Once Home shows service, the diagnostic sends DMS Set Operating Mode once for low power (1) and once for online (0) at least six seconds later. There is no retry or modem reboot. Check NAS detachment and registration, continued SIM readiness, D-Bus, Qt clients and the status bar. Hash only the 20 × 20 antenna tile from X and compare it with the locked Blanco bars or no-connection asset. Open Settings after all three observations and then verify compositor swaps.

### OHM, time and keys

The builder checks each original job against [its pinned digest](../../core/pr13/upstart.py). The four jobs retain their stop conditions, OOM adjustment and three respawns per 300 seconds. The RAM session omits Aegis setup and whole-device reboot. Each program replaces the job adapter. There is no parallel board launch. None of these jobs receives a board log or device descriptor. The board reads the real PIDs from snapshots of the retail init’s children.

- `ohmd` starts as the middle job of `group-mce`. Preserve `TZ=twilightzone`, `oom -10`, `--no-daemon` and `stop on stopping dbus`. Preserve `UPSTART_JOB_RESPAWNED` so `libohm_upstart.so` can distinguish cold start from respawn. Before desktop launch match the plugin, `org.freedesktop.ohm` and `initctl status ohmd` to the same process. The original `ohm-session-agent` still joins through the load queue after `GROUP_DESKTOP_DONE`. Match the resource and media plugins to the same daemon that owns `org.maemo.resource.manager` on the system bus and `org.maemo.Playback.Manager` on the session bus. Keep the existing offline plugin selection.
- `timed` starts before the theme daemon. Check its executable and the RAM cache prepared at boot. Keep the [clock adapter](time-device.c), then compare the owner of `com.nokia.time` with the main PID and the two library mappings. The replay omits the N9 product query and debug switch.
- `policy-cfd` starts after the theme daemon. Run `pcfd -c /etc/pcfd.conf` with the existing offline configuration and verify `com.nokia.policy.pcfd` on the system bus. The context daemon stops with the session.
- `qmkeyd` starts after sysuid. The [input adapter](sysuid.h) creates a FIFO inside the guest’s private `/dev/input`. Verify that the original `qmkeyd2` actually opened the same inode after the volume extension subscribed. This isolates the replay from physical key presses. Both qmkeyd and timed stop on `core_shutdown`.

### Cold boot event from OHM

The original OHM plugin requests `ohm-running` at cold start. The separate `runlevel-switch` only reissues it when an existing session switches back to runlevel 2. In offline RAM the retail init starts before the system bus. As UID 1000, `initctl` looks for `com.ubuntu.Upstart` on that bus and finds no owner.

Only the first `ohmd` loads the [GLib binding](ohm-event.c). It matches the plugin’s asynchronous `/sbin/initctl emit ohm-running` invocation and passes other calls to GLib. Before starting `group-mce`, the board creates a one-use Unix socket. It checks the kernel peer PID, UID and GID against the supervised daemon. The channel accepts no command arguments. Rust runs the original `initctl` on its private connection with `--no-wait` to keep the request asynchronous, returning the actual child PID on success. A missing request or wrong peer fails startup. Check for a pending request around each desktop handoff and while observing the player. Never resend it after a lost reply. OHM remains unprivileged. All three conditions still gate `mwelcome`.

### Reconnecting the original QmKeys clients

The volume extension, status menu and screen lock in retail sysuid use `libqmsystem2`. Each `QmKeysPrivate` connects a `QLocalSocket` to `/tmp/qmkeyd` and listens for `readyRead`. It has no reconnect handler. Only on this Upstart path, sysuid loads a [Qt 4 adapter](qmkeys.cpp) that targets this parent class and socket path. It calls the original connection method on the existing socket. The C++ binding uses Qt's signal and timer ABI and Linux peer credentials. Destroying the socket cancels queued work. [Rust](qmkeys/lib.rs) retries after disconnect, starting at 25 ms and backing off to 200 ms, with at most 16 attempts. It waits through connecting or closing and stops polling on success. No keys are decoded by the adapter.

After the display bridge exits successfully, the service diagnostic uses process descriptors to terminate timed, pcfd, qmkeyd2 and ohmd one at a time. Require only the targeted PID to change. Check the parent, both PID views, credentials, modules, retail job status and bus owners. For OHM, wait for the existing session agent by polling `NameHasOwner` up to 26 times, 200 ms apart. Then independently match all three names to the new daemon. The board never sends `NewSession`.

Only the diagnostic writes a synthetic volume-down press and release before qmkeyd2 exits and volume-up after replacement. Check the isolated FIFO and original reader on both sides. The adapter counts `keyEvent` notifications without inspecting their arguments. Require exactly two notifications per subscription on each side, the same three object tokens in the same sysuid process and the correct old and new peers. No test client opens the service socket. This checks delivery through the retail library. It does not measure physical buttons, a change in speaker volume or recovery after a prolonged outage.

### Rebuilding graphics channels

[The board](desktop_recovery.h) retains root-only listeners and process descriptors for mcompositor and the input method. Every other handoff closes its listener. The [Rust observer](upstart/lib.rs) waits for the old owner to exit, then checks each new main PID against the authenticated connection, both kernel PID views and retail `initctl status`. Only the affected jobs may change. A standalone input method crash renews its log and PID record.

PR1.3 stops the input method on `stopping xsession/mcompositor`. Only a compositor respawn runs the original `UPSTART_JOB_RESPAWNED` branch and emits `mcompositor-restarted`. This event starts the input method again. The board checks the emitter PID and accepts both new clients. It waits for the old renderer to exit and for the Xorg endpoint to be idle, closes the first GL log, then creates a new private socket pair, sealed-size shared memory, render descriptor and GPU worker. Xorg, the scanout channel, Home and the application GPU hub stay in place. A pending screen transfer or an unexpected owner change fails the check.

The recovery diagnostic waits for a successful startup movie, then terminates the input method alone and next the compositor using the verified process descriptors. Only the diagnostic build contains these two injections. A separate readiness marker holds the keyboard replay until both replacements have bus owners. The audio drain still follows the actual end of playback. Require new keyboard windows, the original plugins and Nokia Swipe, both texture depths and the full replay swap threshold from the replacement worker alone. Ordinary replays reject unexpected restarts.

The [Rust observer](upstart/lib.rs) checks the PID translation, parent, daemon arguments, session publication, input index, heartbeat peer, descriptor counts, job identities and readiness. The [C bindings](upstart.h) handle namespaces, device nodes, mounts, file descriptors and process calls. The socket message layout, cgroup write and per-program `exec` arguments stay next to the board’s existing C descriptor and launcher functions because they share the Linux `SCM_RIGHTS` ABI and those process-local handles. Host verification matches the observed IDs to `initctl`, process mappings, D-Bus owners and the existing application checks. Both daemons use a bounded three restarts per 300 seconds in RAM. Keep the original MCE and sensord restart limits, and DSME's absence of automatic respawn. Omit whole-device reboot on failure. Aegis, battery startup, flash checks and full X-session prerequisites remain separate work.

At shutdown `stop xomap` triggers `stopping xomap`, which stops `xsession`. This releases the session jobs and removes all three published bus files. `core_shutdown` stops `group-x`, GConf and sensord. `dsme_shutdown` stops DSME and the system bus, whose `stopping dbus` event stops MCE and OHM. Require all 40 jobs (43 with feedback) waiting and no managed service processes remaining.

## Build and verify

For a physical modem session follow the [online instructions](#physical-modem-and-retail-sim1-plugin) above. The options below are for offline replays only.

Use the [paired 6T workflow](README.md) with one of these option sets on the offline 7.3.9 Chinese desktop build. Use a new directory per experiment. Media needs the [phase 2 read-only payload](pr13-layer.md).

| Purpose | Options |
| --- | --- |
| Keyboard, text input and compositor shadow | `--offline --replay-739 keyboard --pr13-upstart` |
| Keyboard after an isolated input method failure and a compositor failure | `--offline --replay-739 keyboard --pr13-upstart --pr13-graphics-recovery` |
| Four service failures and key delivery after keyboard replay | `--offline --replay-739 keyboard --pr13-upstart --pr13-policy-recovery` |
| Notification sound, notification and keyboard vibration | `--offline --replay-739 feedback --pr13-upstart` |
| Local contacts, communications history and fault recovery | `--offline --replay-739 history --pr13-upstart` |
| Gallery, audio and playlist | `--offline --replay-739 media --pr13-layer "$PRIVATE/retail.z" --pr13-upstart` |

Check the source and image with `verify.py "$RUN" --rootfs "$ROOTFS" --check-shader`. Use a fresh private per-image profile with the same model, USB identity and expected slots. Pin the new image and hardware digests. Set `ui_check` to `true` and `upstart` to `"hal"` for ordinary replays, `"hal-graphics"` for graphics recovery or `"hal-recovery"` for service recovery. Earlier builds retain `"cell"`, `"cell-graphics"` and `"cell-recovery"`. Retained FIFO builds use `"fifo"`, `"fifo-graphics"` and `"fifo-recovery"`. Retained OHM builds use `"ohm"`, `"ohm-graphics"` and `"ohm-recovery"`. The earlier policy generation uses `"policy"`, `"recovery"` and `"policy-recovery"` respectively. Include `pr13_sha256` for media. Earlier desktop shell builds use `"shell"`. Retained 17-service, 13-service and eight-service builds use `"desktop"`, `"system"` and `true` respectively. The profiles are generation specific. Run paired preflight and boot once with `--ui-check-once`. After return add `--capture "$RUN/status" --require-hardware --probe "$PROBE"` using `keyboard`, `feedback`, `media` or `history` as appropriate. Check the paired return and both slots separately. To use the default path, choose the retained ordinary offline build and its matching profile.

The [receiver](receiver.py) and [offline verifier](verify.py) match the report buffer in [init](init.c). The system, desktop, shell, policy, OHM, FIFO, Cell UI and HAL builds including their recovery variants reserve 64 KiB for the job snapshots. The eight-service generation retains its 48 KiB bound. Reserve one byte for the terminating NUL and require a complete exit record in every case.

Require nine `initctl list` snapshots. Expect 0, 2, 3, 4, 5, 10, 29, 29 and 0 long-running services before startup, after the system bus and GConf, after the session bus, after Xorg, after DSME, after the mode and cellular groups, after the desktop and load jobs, at replay completion and after shutdown. The feedback replay expects 32 at both full snapshots. Check the player independently with `initctl status` at Home prestart and require its absence by the final snapshot.

Only history tests abnormal clipboard exits, after the UI replay and synthetic writer exit normally. A kernel process descriptor selects this session’s clipboard instance. The graphics diagnostic also injects the two failures described above. Require an orderly final shutdown in all six cases. Keep all changes in temporary RAM.

The [Phone launcher adapter](launcher-compat.c) needs the capacity of each allowed CPU. In the history replay [the board](upstart.h) binds only the eight kernel `cpu_capacity` files read-only into the guest `/sys`. It closes the directory descriptor before starting retail init. Keep the [single-core selection](render_cores.h) and compare thread affinity with the measured fast cluster. On each return to Home, record the window scan and query the swipe origin once through X. Require mapped, unmapped and mapped for minimize, close and the final minimize. Also require an X unmap of that same window between the downward close and the reopen request, followed by its remap. Keep the original process and gesture checks.

## Diagnostic evidence

- The first synchronous readiness check delayed the welcome animation by 10,356 ms after Home. Continue polling the original MProgressIndicator while waiting for services. The existing window stays at 6,000 ms inclusive to 8,000 ms exclusive. One run lacked a display match for frame one and remains a failure. Move the slower service observation behind the existing display and process checks and verify again.
- A separate network namespace hid the SmartSearch listener from the desktop. Sharing the offline network namespace restored the listener but the index remained empty. The file miner repeatedly wrote and looked up the applications directory. First-scan and locale markers were still absent at teardown. Keeping a separate restricted `/dev` and sharing just the volatile `/dev/shm` restored both markers and the index. The Tracker backend and original programs remain unchanged. A diagnostic miner log also reported a HAL initialization failure. Full HAL coverage remains unverified.
- Display exit and the end record can arrive in either order. History uses the final Home frame and successful bridge and writer exits to begin the recovery check. Host verification independently requires a successful end record.
- The phase 2 read-only volume arrives after system bus startup. Only media marks the outer `/usr` and `/etc` as shared mounts. The guest receives file binds through one-way propagation. Check each device number, inode, nonempty file and read-only flag. Guest job and device mounts cannot propagate back.

### System handoff diagnostics

- A synchronous runlevel request timed out with a second prerequisite still pending. Emit the runlevel and mode events with `--no-wait` and check the resulting groups through retail `initctl`. A separate early return showed the session daemon running its `post-start` script. Wait for the group to reach `start/running` before reading the exported address.
- Giving sensord only the board alias caused the Qt sensor check to exit at acceleration startup. The messaging replay showed the landscape compose view and missed the read notification. Exposing the matched evdev number and poll attribute restored the 270° desktop and the original unread-to-read interaction without changing taps or thresholds.
- Another history run completed the UI sequence but failed the service check. The snapshot stopped while the load script had only started the miner and FeedEngine was running. All 13 owners were present at teardown. A scan can span a fork or exec. Discard inconsistent samples as a whole within the existing poll budget. A partial list, a persistent duplicate or a wrong parent still fails verification.

### Desktop handoff diagnostics

The first keyboard replay reached Home and all 17 owners passed. The retail `-use-self-composition` switch produced a depth-24 input window on this X server. The original keyboard shadow check failed. Omit only that switch, keep `-remote-theme` and the 6T raster settings, and let retail mcompositor blend the depth-32 window. Retain the failure and the unchanged pixel references.

The first history run returned all 22 frames but the host rejected the final report. Its saved 44,020-byte prefix still fails the session cleanup check. The host had applied the ordinary 48 KiB limit to an image with a 64 KiB report buffer. A fresh, separately paired run produced a complete 51,121-byte report. Feeding the same bytes through the old and corrected receiver settings reproduced the rejection at 48 KiB and acceptance at 64 KiB. The original failed run stays separate. No frame, timing or service checks changed.

### Policy and graphics recovery diagnostics

Keep the following failed captures. Each run returned to the paired bootloader with unchanged slots. Subsequent tests used new images and fresh one-use requests.

1. A new compositor ran, but retail `initctl list` showed the input method in `stop/waiting`. The earlier projection kept the input method’s stop rule and omitted both ends of the restart event. Restoring the original conditions permits independent input method recovery and a joint restart. The latter allows exactly two replacements and keeps all other ownership checks.
2. The recovered keyboard rendered correctly, but waiting for the new bus names delayed `mpi-done`. Audio reported one interruption. A separate `graphics-ready` marker now controls the diagnostic replay. Keep the normal drain and zero-interruption requirement.
3. The process-local swap serial went from 7 to 1. Only the verified recovery diagnostic requires a single reset. It must precede the first replay step, with consecutive serials in each stream, nondecreasing timestamps and totals covering both worker logs. Offline rechecking then exposed a DMA publication count stuck at seven with no composite submissions. The bridge had taken the raster buffer, causing the adapter to skip the still-valid Xorg publication socket. Check the idle socket independently and pass it to the new renderer. Require pixel checks of both DMA sources and enough publications to cover the two workers’ reported swap counts.
4. Three history runs still found the Phone window mapped on a downward close. The trace recorded the unmap 9.536, 9.140 and 8.439 ms after Home came to the front. On the third run a direct Xorg query confirmed that the window was still mapped. Keep all three failures. No delayed resampling is used. The masked guest `/sys` hid the capacity files from the launcher, whose existing single-core rule fell back to core 0.
5. In the first service diagnostic Upstart replaced all three processes. The new qmkeyd2 had no open input 500 ms after replacement. Checking the original connection handler led to an empty test connection in that generation. Keep the input inode check.

### OHM and key recovery diagnostics

Keep these seven failures and their return records. Each returned to the paired bootloader with unchanged slots. Changes were tested with fresh images and one-use requests.

1. All three key subscriptions recovered in the first run. At 500 ms after OHM replacement, both system names had returned and the session playback name had no owner. A bounded passive wait now precedes the owner checks.
2. In the second run the screen service exited first. The successful bridge exit arrived too late for fault injection. Both the history and service diagnostics now allow up to 200 ms for the actual bridge exit. Keep the unmatched comparison of this earlier image with the changed source separately.
3. An intermediate build emitted `ohm-running` on a bus owner match. Service, graphics and media replays passed. Inspection of the retail plugin led to removal of this path. Those results are excluded from the table below. Both the first plugin run and a logging diagnostic missed the welcome signal. The plugin requested emission but the retail client could not find `com.ubuntu.Upstart` on the system bus. Diagnostic logging is disabled in the final build.
4. Waiting synchronously for the plugin blocked desktop startup after eight services. This run returned no frames. The desktop worker now accepts the request while observing the player, allowing up to 1,200 ms at the welcome check. Keep the original signal receipt and animation timing window.
5. After asynchronous reception was introduced, the first full-volume run had one extra Gallery dispatch. The second process owned the bus name and showed both photos. One independent run of the same code passed. The reason the first process did not acquire the name remains unresolved. Keep the single cold launch requirement.
6. In the feedback replay the first check for a request came as late as the Home handoff. The peer matched but the reply failed and the welcome signal was missing. Poll without blocking before and after each desktop handoff. Rust records the outcome and prevents a second emission even on a failed reply. The three-second socket timeout, welcome timing and animation checks remain unchanged.

## Audio jobs on the paired 6T, 30 December 2026

The Chinese daily RAM image retained all 9,862 source records from `c11fbf3` and added 36 [locked audio inputs](../../core/pr13/audio.py). The original job count rose from 72 to 74, the NGFD plugin count from five to ten and the MCE module count from eight to nine. The 22 notification and profile files add 2,163,744 bytes to the daily unpacking allowance. The USB transfer and resident bank limits are unchanged. The daily image passed offline checks only.

| Temporary offline 7.3.9 run | Frames / readbacks | Return | Verified behavior |
| --- | ---: | ---: | --- |
| Configured feedback | 8 / 14 | 94 s | `INIT_DONE`, 98 jobs stopped, both NGF replies and 7,168 new 48 kHz PCM frames with zero gaps during `warning_snd` |
| Policy recovery | 8 / 14 | 94 s | Audio owners matched through the final snapshot. Four services then restarted and three key clients reconnected |
| Media with the read-only layer | 15 / 21 | 235 s | Five calls through three original handlers, including ordered playback of both playlist entries |
| Power over USB | 28 / 34 | 195 s | `INIT_DONE`, locked hold, three previews and the retail shutdown logo |

The first feedback check assumed the session snapshot always preceded `VIDEO_END`. The original capture passed offline rechecking with the FIFO, player exit and Cell UI states checked together. The first policy capture actually checked HAL too late and remains rejected. All profiles now check HAL and the lock plugin at welcome. A new policy build passed on the phone. All four passing images reproduced byte for byte. All five boots returned with unchanged slots.

This is targeted L3 service evidence. It excludes L4, physical listening and vibration, wireless startup, live calls, headset switching and recovery from a PulseAudio crash.

## Final startup events on the paired 6T, 30 December 2026

These targeted Linux 7.3.9 RAM checks continue the desktop checks below. The baseline for both intervals is the real `BASE_BOOT_DONE` event, sampled at 10 ms resolution. The launcher received its normal-mode request 10 ms after that event in each configured session.

| Session | `EXT_APPS_STARTED` | `INIT_DONE` | Independent checks |
| --- | ---: | ---: | --- |
| Configured, offline feedback | +3,040 ms | +3,050 ms | The loader exited normally. The system signal carried level 2 and the boot counter finished once. All eight launcher requests passed. The phone returned in 92 s. |
| Configured, online | +3,040 ms | +3,060 ms | The loader, signal and counter agreed. The Bluetooth controller was powered and ICD2 stayed idle. The 38 modem samples covered controlled loss and registration. The client and visible status icons went from five bars to zero and back to five. Loss took 838 ms and registration took 2,284 ms from the corresponding requests. The phone returned in 346 s. |
| Fresh, online | Pending | Pending | The stock wizard held focus. Its acceptance marker was absent. The phone returned in 345 s. |
| Cherry, online | Pending | Pending | Ovi Startup held focus. The phone returned in 347 s. |
| Tutorial, online | Pending | Pending | Swipe Tutorial held focus. The phone returned in 344 s. |

In all three pending sessions the original application held focus through loss and recovery. The modem and cellular client reported loss and restored service. Covered icons do not count as visible updates. There was no launcher release, successful boot count or final D-Bus signal. All five accepted sessions stopped 96 jobs, returned with unchanged slots and reported no kernel errors.

Keep four earlier results separate. The first offline capture passed reinspection after the host accounted for the first-boot wait. The first online session hit the Home watchdog while the network apps were starting. The next reached `INIT_DONE`, but its session probes finished after `VIDEO_END`. Preserve that rejection. The final images ran the probes during the welcome movie, before the session snapshot. One wizard run delivered its last packet at 338,846 ms, exceeding the 338,000 ms limit. It remains a failure. An isolated run with a new image finished at 331,513 ms under the same limit. The cause of the delayed packet remains unconfirmed. The source directory held no third-party jobs. Only the host test used a nonempty queue. These checks cover the opt-in setup profiles. Full L4, human interaction, a populated device queue and persistence across boots remain untested in this batch.

## Desktop completion on the paired 6T, 30 December 2026

These targeted Linux 7.3.9 RAM checks follow the earlier first-use batch below. Times marked with + start at `NETWORK_APPS_STARTED`. The timestamps have 10 ms resolution. The launcher timestamp records the request. A separate pidfd receipt confirms delivery to the same process.

| Session | Observed outcome |
| --- | --- |
| Configured, offline feedback | Operator +30 ms, Cherry +50 ms, tutorial +70 ms, `DESKTOP_VISIBLE` +100 ms, `BASE_BOOT_DONE` +120 ms, launcher request +130 ms. Both brightness repaints had content. Eight captures and 14 readbacks passed. Notes became active in 1257 ms. The phone returned in 90 s. |
| Configured, online | Operator +30 ms, Cherry +50 ms, tutorial +70 ms, `DESKTOP_VISIBLE` +110 ms, `BASE_BOOT_DONE` and launcher request +130 ms. The visible Home tile, both status strips and the cellular client followed 4 → 0 → 5 bars. The modem reported loss after 834 ms and registration after 2166 ms. |
| First use | The first `mstartup` activation call completed 20 ms after `NETWORKS_STARTED`. The wizard owned focus while Cherry stayed prestarted. There was no `MSTARTUP_DONE` or network application launch. |
| Cherry | The original checker returned yes. The operator job finished at +30 ms with dialogs already ready. The first activation call succeeded at +50 ms. Ovi Startup retained focus. No `CHERRYUI_DONE` or tutorial followed. |
| Swipe tutorial | The original checker skipped Cherry. `CHERRYUI_DONE` arrived 50 ms after the application group. Upstart, `com.nokia.swipe-tutorial`, the QtDeclarative process and the 854 × 480 foreground agreed. The tutorial kept control without `SWIPE_TUTORIAL_DONE`. |

Each online session ran for 301–302 seconds with a powered Bluetooth controller and disconnected ICD2. The setup screens covered the status bar. Check the two hidden strips against the initial registered signal and the covered tile against black. Only the Home run counts as three visible icon samples. All five sessions stopped 88 jobs, passed the original-file and hardware checks and returned without changing either slot.

Initial failures remain with the verified evidence. Removing the early Home call first left the offline replay waiting for a desktop underneath Cell UI. An extra shell then prevented the direct-child handoff. After that fix, the system bus blocked the original root publication. The tutorial could only map a window after the session policy admitted `com.nokia.swipe-tutorial`. The short offline sensor check and desktop refresh initially ran before Home could supply orientation and a painted frame. The five-second sensor observation now starts at the desktop marker. The 350 ms and 1900 ms minimum repaint intervals start with the first Home submission. The original pixel and timing checks still apply.

The public host suite ran 1034 tests with three expected private-input skips. All 498 targeted tests with the original filesystem passed, including those three. The 25 Rust Upstart tests passed in each of the ordinary, setup and fresh builds. Twelve earlier device captures also passed offline review.

The four starting states are independent RAM sessions. The tests did not complete the wizard, sign in, send an activation message or perform tutorial gestures. The configured path used the original checks for a previously completed setup. Following the whole chain through real user input, confirming panel visibility and touch by hand, installed boot and full L4 still need separate validation.

## First use and network applications on the paired 6T, 30 December 2026

Targeted Linux 7.3.9 RAM tests. Both branches ran the original checker as uid 1000. Times start at `NETWORKS_STARTED` and use guest uptime with 10 ms resolution.

| Session | Decision and measured events | Independent checks | Paired return |
|---|---|---|---:|
| Fresh, cellular and Bluetooth | Yes. The first launch returned at +10 ms. No `MSTARTUP_DONE` or network application requests, even while stopping the wizard. | Home showed four bars. The last serving sample before RF loss reported five. With the wizard focused, both hidden strips held that icon. The cellular client reported 4 → 0 → 5. | 345 s |
| Configured, offline | No. `MSTARTUP_DONE` at +20 ms and `NETWORK_APPS_STARTED` at +2120 ms. | All eight frames, exact standby and foreground dispatch, both keyboard shadow samples and haptic checks passed. Notes became active in 1166 ms. | 87 s |
| Configured, cellular and Bluetooth | No. `MSTARTUP_DONE` at +20 ms and `NETWORK_APPS_STARTED` at +2130 ms. | All eight starts in order. One CSD served seven observations over 302 s. The visible icon and original client tracked 5 → 0 → 5 bars. The modem reported loss 834 ms after the RF command and registration 2191 ms after restoration. BlueZ retained one powered adapter. ICD2 stayed disconnected. | 346 s |
| Fresh after the CSNet fix | Yes. The launch returned at +10 ms. The wizard retained focus. Shutdown emitted no completion or application request. | The client tracked 5 → 0 → 5 bars. Verified the visible Home icon, both hidden strips under the wizard and the powered adapter at shutdown. | 343 s |

The first fresh and offline checks initially rejected their captures. The signal changed between Home and RF loss on the first. The previous dispatch list expected only Notes on the second. Both passed rechecking against the original filesystem after tying the hidden icon to the last pre-transition sample and validating all eight dispatches with the original foreground deadline. Keep the initial failures with the accepted results. All four sessions passed kernel, graphics and paired return checks, stopped 72 jobs and left A/B state unchanged. All panel observations were automated. The tests did not complete setup by hand, change languages, induce memory pressure, configure accounts or exercise synchronization. Full L4 remains pending.

The first configured online sessions stopped answering SIM and CSNet requests while the original CSD still owned both names. The last poll completed about 46 s into boot. Resident memory grew past 1 GiB. Omitting Call History did not help. CPU samples and the pinned ARM code led to CSD's `GetAll` property encoder. When libdbus rejects a value, this path returns the retry result and redispatches the same message. Other clients and the GLib timer then stall.

Two properties needed the original initialization sequence. `RadioAccess.DataTechnology` starts as a null string, and `NetworkCell.CellNameDisplayEnabled` starts at −1, which the D-Bus boolean encoder rejects. Initializing only RadioAccess passed its early aggregate reads but still stalled after the application group started. On the first GLib poll for each attached CSNet client, the Rust driver requests the plugin's local `radio_reset` and delivers `ISI_CSNET_SIG_CLIENT_READY` through libcsnet. The plugin initializes the unreported technology to `Unknown`, starts its system, network and radio handlers, and reads the cell name display setting. The real registration and signal reports follow. The reset affects plugin state only. There is no extra RF command or new subscriber identity access.

In configured online sessions, every observation requires seven RadioAccess properties and six NetworkCell properties from the original CSD. Check the unknown technology and the boolean type, then check the separate registration, service, SIM and UI results. The probe never logs cell information.

## Network group on the paired 6T, 29 December 2026

Both targeted Linux 7.3.9 RAM sessions used the original network group. Check the elapsed interval on the guest uptime clock. The one-second wait starts after the two start requests return. The Bluetooth pre-start can add controller setup time.

| Session | Device lock to network event | BlueZ at event and before stop | ICD2 | Services / stopped jobs | Paired return |
|---|---:|---|---|---:|---:|
| Offline feedback, 8 frames | 1040 ms | No controller, power off | Disconnected | 34 / 55 | 89 s |
| Physical Bluetooth and cellular | 2330 ms | One powered UART controller | Disconnected | 34 / 55 | 346 s |

The online run used a session address. Both checks saw the original BlueZ and ICD2 owners, HCI_UP and HCI_RUNNING with HCI_RAW clear, and no active data connection. The original WLAN and policy plugins were mapped. The GPRS plugin was present online. The retail status bar matched 5 → 0 → 5 bars across loss and re-registration. The two launch calls succeeded on their first attempts and reached `DEVICE_LOCK_DONE` in 30 ms online. The radio monitor ran for 301,852 ms, with 169 host reports and no kernel errors. Both slots matched their starting values after each return. Neither test issued calls, sent messages or requested discovery or pairing.

Both builds reproduced byte for byte. The 22 Rust tests, 490 targeted tests with the original volume and 73 negative checks on the online receipt passed. The public host suite ran 1,026 tests with three private-input skips. The targeted suite included all three.

### Failures retained with the candidate

- With no Bluetooth protocol stack, BlueZ exited while ICD2 ran and the original group still emitted the event. Provide the protocol stack even in controller-free runs.
- An early hardware image exceeded the boot limit. Move the pinned drivers and firmware to the authenticated RAM extension. In another run the transfer stopped at 84 MiB under compiler load. Keep bulk compilation separate from paired startup. The original transfer deadline still applies.
- A controller with only the firmware placeholder stayed unconfigured. The same run also saw a searching client at the first cellular check, so slow registration can still fail that gate. A later run powered HCI after address setup but BlueZ returned an empty list twice. Both runs failed acceptance. Complete controller setup and confirm power before starting the retail daemon.

This is targeted L3 evidence. Historical captures covered six offline and four online profiles. They do not extend the current device results to other replays, the full L4 suite, physical visibility, pairing, audio, data transfer or an installed boot. The C and Qt changes bind Linux module loading, capabilities, HCI status, Upstart process handoff and D-Bus reads to the existing supervisor and observer. Rust checks the controller replies, address lifecycle and owner transitions. The original N9 UI, timing and daemon executables are unchanged.

## Cell UI timing and registration recovery on 29 December 2026

The paired 6T completed the 300-second `hal-cellular` Linux 7.3.9 RAM diagnostic. The retail `group-hal`, `group-desktop`, `VIDEO_END`, `PIN_CODE_DONE` and `DEVICE_LOCK_DONE` chain ran with unchanged retail binaries and movie timing. The previous diagnostic started after the desktop and deferred primary selection confirmation until about 60 seconds, too late for the Cell UI query.

| Observation | Hardware result |
|---|---|
| From the first modem monitor | The primary card was ready and searching at 3,553 ms. Home registration first appeared at 4,920 ms. The host received that registration 12,692 ms before it received `VIDEO_END`. |
| Retail session | Before the event, SIM1 reported `Ok`, SSC reported `Normal` and `Registered`, and CSNet reported `Home` and `FullService`. Both calls succeeded on the first attempt. Cell UI replied in 20 ms. Device lock completed 40 ms after the Cell UI call, down from 10,050 ms. |
| Controlled loss | The low-power acknowledgment arrived at 21,026 ms. NAS showed detachment at 21,855 ms. The card remained ready, SSC reported network `PowerOff` and the Qt client reported `NoCoverage`. |
| Registration recovery | The online acknowledgment arrived at 28,414 ms. Home registration returned at 30,597 ms. Both independent checks showed China Mobile LTE with no roaming and both circuit and packet domains attached. |
| Retail status bar | ContextKit reported 5, 0 and 5 bars. The X tile matched Blanco `network5`, `no-gsm-connection` and `network5` in order. The host received the restored icon sample 2,082 ms after the registration sample. |

- The same CSD, SSC and MCE owners passed seven readbacks. The 39 live samples had a maximum gap of 10,178 ms. The data interface stayed down at all 31 hardware checks. The run verified 32 services and 51 stopped jobs, with zero kernel errors. The phone returned in 345 seconds with both slots unchanged.
- Four failed runs are retained. Cold IMSA publication arrived late on the first. Startup waits delayed USB samples on the second and the verifier expected zero bars instead of the separate loss icon. The third passed timing checks but Settings and the tenth compositor swap waited on each other. The fourth verified the three icons in Home before opening Settings and checking swaps. Touch input stopped it early. The final unattended run used a fresh one-use request and passed all diagnostic checks independently.
- Targeted L3 only. Rebuilding with the same run ID reproduced the boot image, hardware pack and both manifests byte for byte. The offline feedback build passed comparison. Nine historical captures passed rechecks and 50 altered records were rejected. This covered controlled RF changes and X pixels. Natural dead zones, roaming, human visibility and touch, calls, SMS, IMS, mobile data, full L4 and Power remain untested here. Default and installed startup are unchanged.

## Live SSC and CSNet on 29 December 2026

The paired 6T ran the `hal-network` Linux 7.3.9 RAM session for 300 seconds. The original `group-hal`, CSD, SSC, SIM1 and CSNet binaries or scripts remained intact on the locked volume. The build retains the existing RAM job adaptations. No partition was flashed.

- The initial binding needed the initial-exec TLS model for the original loader. The first boot then registered the CSNet name and returned home service, but SSC reported `PowerOffStarted` and an empty card state. The check rejected this result. The original property reader uses offset 0x0c for power and 0x14 for SIM. The corrected binding uses the matching local publishers and passes empty identity arguments. The original failure and its paired return were retained.
- The corrected run delivered 22 DMS/UIM/NAS samples between 60,507 and 271,874 ms on the modem clock. The first sample showed a ready primary card without registration. At 70,563 ms NAS showed home registration. 21 samples reported home service. The longest gap was 10,103 ms. Both independent diagnostics confirmed home LTE registration on China Mobile with the circuit and packet domains attached.
- Initially the retail services returned `ModemNotReady`, `Starting` and `Unknown`. The same owners returned SIM `Ok`, SSC `PowerOn / Normal / Ready / Registered / Normal` and CSNet `Home / FullService` at both diagnostics and before shutdown. The three reads arrived 9,420, 8,929 and 4,424 ms after the respective preceding sample on USB. The status checks cover sampled changes. They cannot rule out brief changes between polls.
- The verifier confirmed ownership of 32 long-running services and all 51 jobs stopped. All 28 modem checks found the data interface down. The host received 145 USB reports, found no kernel errors and confirmed return after 345 seconds with both slots unchanged. Image, hardware, shader and graphics checks passed. Online rebuilds matched byte for byte and a separate offline feedback rebuild reproduced its reference.
- The verifier accepted eight historical captures. The initial gap check missed deletion of the first sample. The verifier now requires delivery within six seconds of the online decision and rejected 39 alterations of this run. The host suite ran 1,019 tests with three original-input skips. The 402 targeted tests with the locked input included those three. All 49 Rust modem tests with the Upstart interface passed.
- This was a targeted L3 check. Cell UI replied in 10 ms. `DEVICE_LOCK_DONE` arrived 10,050 ms after the launch call, before the first valid network sample. Initial query timing, reception of changes by existing clients, registration loss and recovery, roaming, the visible status area, human touch and the full L4 and Power checks remain open. This run did not test calls, SMS, IMS or mobile data. Ordinary and installed startup are unchanged.

## Retail Upstart and the physical 6T modem on 29 December 2026

The paired 6T booted a Linux 7.3.9 RAM image directly into the 300-second online diagnostic. There was no flash or slot change. The retail applications, CSD, SSC, SIM1 plugin and MCE binaries were unchanged.

- On the first run both NAS samples showed registration. The radio check failed at all three stages and the session lacked `DEVICE_LOCK_DONE`. The original MCE module clears both sets of states when it cannot save them. The online build lacked `/var/lib/mce`. We retained the failure, added the RAM directory and separated invalid replies from unexpected state values in the observer.
- The second session returned 3 for all three MCE reads and reached the device lock event. It lacked the replay trigger for input method and Home module records. We retained this failure. The final build inspects those three modules using the Upstart session snapshot and the verifier checks both the outer vibration driver PID and the inner service PID.
- The third boot returned normally. The host mistook Home module records for card cache counters. The online panel requires the Home module owner record and forbids the cache counters specific to replays. After separating these checks we retained the failure log and verified paired return, image, shaders, graphics and hardware on the unmodified capture. The results below cover that run.
- All three MCE reads returned 3 for master and cellular. The primary USIM was ready around 60 seconds and the modem accepted the online request. Samples at about 120 and 200 seconds both showed China Mobile LTE registration with no roaming and both circuit and packet domains attached. These samples do not establish continuity. The data interface remained down across 28 hardware observations spanning 271,457 ms.
- The same retail CSD returned `Ok` inside the sample window and `ModemNotReady` before publication and after withdrawal. Both launch calls succeeded on the first attempt. `DEVICE_LOCK_DONE` followed the Cell UI call by 10,050 ms without scripted input or touches. This was close to the 10-second retail timeout and preceded the first ready sample. It cannot establish that Cell UI consumed a ready SIM status. Retail Upstart managed 32 long-running services. All 51 jobs were stopped on exit. The DSME heartbeat count was 25 / 25. The host received 124 USB reports. The phone returned in 345 seconds, kernel checks passed and both slots were unchanged.
- The online image, hardware package and manifest reproduced byte for byte. A separate offline feedback rebuild also matched. The updated verifier rechecked six retained offline replays and one independent online diagnostic. It rejected 28 altered copies of the new report. The public host suite ran 1,016 tests. Its three private-input skips passed in the 187 targeted tests with the retail volume. All 48 Rust modem tests with the Upstart interface passed, covering each missing card confirmation, scheduled expiry and early loss of the session.
- This was a targeted L3 session. Default and installed startup remain unchanged. SSC still reported `Starting` and CSNet had no bus owner. Status indicators, continuous service, SIM PIN, lock-code entry, hands-on visibility and touch, installed operation and full L4 including Power remain open. This run did not test calls, SMS, mobile data or IMS.

## Cellular state and device lock plugin on 29 December 2026

The six Linux 7.3.9 temporary RAM replays on the paired 6T checked 69 frames. The first two timings start when the replay can observe the display. The device lock interval runs from the Cell UI launch request to `DEVICE_LOCK_DONE`, sampled every 10 ms. It fell from 10,030–10,040 ms in the previous batch to 1,120–1,860 ms. Both retail services answered on the first attempt each time. The separate plugin observer made no request to set or verify a lock code.

| Offline replay | No selected | SIM banner recognized | Device lock done | Heartbeats sent / received | Services / jobs stopped | Paired return |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Keyboard | 842 ms | 1,606 ms | 1,170 ms | 4 / 4 | 29 / 48 | 88 s |
| Feedback | 839 ms | 1,619 ms | 1,150 ms | 4 / 4 | 32 / 51 | 86 s |
| Graphics recovery | 92 ms | 872 ms | 1,860 ms | 4 / 4 | 29 / 48 | 88 s |
| Policy recovery | 761 ms | 1,603 ms | 1,120 ms | 4 / 4 | 29 / 48 | 94 s |
| Communications history | 836 ms | 1,601 ms | 1,140 ms | 10 / 10 | 29 / 48 | 166 s |
| Full read-only volume and media | 847 ms | 1,628 ms | 1,150 ms | 9 / 9 | 29 / 48 | 233 s |

- Every run checked two cellular snapshots, the Qt plugin instance, nine job lists, the kernel report and both slots after return. MCE reported 0 in every sample. Both buses retained their expected owners.
- Input method and compositor restarts restored the graphics channels. All three existing key subscriptions survived four policy service restarts. Notification and keyboard checks recorded 3 and 8 motor starts respectively. History checked the Phone window handoff and clipboard recovery. The photo, track and M3U playlist entry points completed five actions with a single Gallery dispatch.
- The stock dialog and then the SIM banner covered Home in early runs. Two prompt captures differed by one shade in six glyph pixels. The replay now observes both steps separately and retains the existing desktop and application pixel checks. Another graphics run sent three heartbeats in 50,160 ms and failed. Polling the same DSME socket during job waits and frame transfers produced four acknowledged heartbeats in 50,154 ms. All failures were retained.
- The feedback image exceeded the 60,500,000-byte limit even with a higher compression preset. That replay alone reuses the resident pack’s deferred delivery of the 1,241,792-byte `libnokia_facedetection.so.1`. The verified extension restores the same file, path, permissions and digest. The boot image now occupies 59,793,408 bytes.
- The projection adds 17 pinned inputs, two MCE files and six dependencies. Verification rejected 22 job mutations, 724 inconsistent service reports and 44 graphics, Phone and Gallery counterexamples. All 41 earlier captures passed offline checks. The six image sets and the separate media build without Upstart reproduced byte for byte.
- The public host suite ran 1,011 tests. The three skips needing original media passed in the separate 186-test retail volume run. All 17 Upstart and 67 display bridge Rust tests passed.
- These are targeted L3 checks. Physical modem, SIM, PIN, lock-code UI, first use, human display and touch checks, resident startup and full L4 including Power remain pending.

## Cell UI and Device Lock on 29 December 2026

Six targeted Linux 7.3.9 RAM replays passed on the paired 6T. Both prestarted processes retained the same guest PIDs from the desktop snapshot to the final snapshot. Each launch succeeded on the first call. Welcome is relative to Home launch. Call durations use the guest's 10 ms clock ticks. The completion interval starts with the Cell UI call and includes the wait for `PIN_CODE_DONE`.

| Replay | Welcome | Cell UI call | Lock call | Time to DEVICE_LOCK_DONE | Services / stopped jobs | Return |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Keyboard | 6,016 ms | < 10 ms | < 10 ms | 10,030 ms | 27 / 45 | 83 s |
| Feedback | 6,034 ms | 10 ms | 10 ms | 10,040 ms | 30 / 48 | 82 s |
| Graphics recovery | 6,047 ms | < 10 ms | 10 ms | 10,030 ms | 27 / 45 | 84 s |
| Service recovery | 6,035 ms | 10 ms | 10 ms | 10,040 ms | 27 / 45 | 88 s |
| Communications history | 6,025 ms | 10 ms | 10 ms | 10,040 ms | 27 / 45 | 161 s |
| Full volume and media | 6,014 ms | 10 ms | 10 ms | 10,040 ms | 27 / 45 | 230 s |

- All nine job lists per run matched the expected owners and shutdown states. Each kernel check passed and both slots were unchanged. The USB and radio restrictions stayed in force. An earlier keyboard pilot verified the service names and job transitions before the reply timestamps were added. It is outside the table.
- The graphics replay restored the input method and compositor. The policy replay restored four daemons and all three existing key subscriptions. History retained the Phone window and clipboard recovery checks. The read-only media replay completed all five actions across the photo, track and M3U playlist entry points, including the Gallery name and window checks. The two photos reached the foreground in 282.6 ms and 252.5 ms with a single Gallery dispatch.
- Compared with the previous FIFO keyboard image, 16 pinned inputs and four library dependencies were added. Only name ownership changed in the bus rules. Offline checks rejected 12 altered job files, 496 inconsistent service reports and 44 invalid graphics, Phone and Gallery observations. All 35 earlier captures passed their own versioned checks.
- All six image sets reproduced byte for byte, as did the separate media build without Upstart. The public suite ran 1,006 tests with three original-media skips. All 175 tests with the retail volume and 17 Upstart Rust tests passed. The public suite passed on its own after a concurrent build's live reservation affected a disk-space test.
- These targeted L3 checks cover the isolated startup path. Human observation, touch, sound, vibration, resident boot and full L4 including Power remain outstanding. Home still uses the existing board launch. The remaining tutorial, PIN spinner and first-use sequence are separate work.

## Gallery activation on 29 December 2026

The retained OHM failure had one photo request and two verified invokers. The second process opened both photos. The first process's exit status and service names were absent from that capture. Its X trace shows two window destructions 287 ms after the first action. Only one Gallery window came to the foreground, after 3,482 ms. The trace does not identify the owner of those destroyed windows. Eight previously accepted media captures took 274–311 ms to bring the first photo forward.

Three temporary offline RAM diagnostics isolated the conditions. Each had its own build, one-use request and verified return with unchanged slots. They are excluded from acceptance. None of their forced exits, delays or extra open calls ships in the candidate.

| Intervention | Observations |
| --- | --- |
| Exit the first Gallery child with code 73 before registration | One `--triggerdefault` led to two `-service` dispatches 3,206 ms apart. The original launcher reaped the first child before either name was observed. The second acquired the application name and then the interface, and took the foreground at 3,498 ms. The original single-dispatch check failed. |
| End each verified Gallery process before opening again | Five explicit cold opens yielded five distinct processes and five ordered pairs of name acquisitions. Four intentional terminations each released both names. Repeated opens extended past the fixed first-photo checkpoint. Only four readbacks arrived. The observer and replay were incomplete. |
| Keep the first child alive for an extra 4,000 ms before registration | Only one dispatch. The interface appeared after 4,200 ms and the window came forward after 4,317 ms. The extra delay marker fails the ordinary trace contract. |

An early exit can reproduce the original symptom. A four-second delay alone did not. The original exit cause remains unknown. Keep the original activation path and its retry behavior. [Media verification](pr13-layer.md) now joins the invoker to name changes, process status and both windows. It requires exactly one mapped Gallery window across Home and the two photos. The trace records foreground times for comparison without changing any deadline.

## FIFO and media acceptance on 29 December 2026

Seven targeted paired offline RAM replays used Linux 7.3.9. In all seven, the retail reader had the expected pipe on standard input and stayed under guest init. One `VIDEO_END` receipt matched that reader and the live player. All jobs stopped, the kernel checks passed and both slots were unchanged on return. Desktop ready and welcome use the Home handoff as their origin. Player exit uses animation start.

| Replay | Image bytes | Desktop ready | Welcome | Player exit | Services / jobs stopped | Readbacks | Return |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Keyboard | 59,617,280 | 2,967 ms | 6,043 ms | 12,783 ms | 25 / 40 | 8 | 82 s |
| Communications history | 59,633,664 | 2,972 ms | 6,017 ms | 12,816 ms | 25 / 40 | 22 | 161 s |
| Read-only volume and media | 59,654,144 | 2,977 ms | 6,069 ms | 12,825 ms | 25 / 40 | 15 | 228 s |
| Independent media repeat | 59,654,144 | 2,964 ms | 6,034 ms | 12,737 ms | 25 / 40 | 15 | 228 s |
| Input method and compositor recovery | 59,617,280 | 2,949 ms | 6,034 ms | 12,669 ms | 25 / 40 | 8 | 84 s |
| Four policy service restarts | 59,613,184 | 2,961 ms | 6,032 ms | 12,743 ms | 25 / 40 | 8 | 89 s |
| Notification and keyboard feedback | 59,793,408 | 4,029 ms | 6,039 ms | 12,726 ms | 28 / 43 | 8 | 81 s |

For each independent media run, the full PR1.3 volume mounted read-only. All eleven service-side bindings matched. One service invocation handled both photos. One Music process handled the single track, playlist and repeated track. The playback order was 1 → 3 → 4 → 1. All five swipes returned to Home. Invoker and name times start immediately before the cold `--triggerdefault`. Foreground times start at the corresponding replay action and include dispatch work.

| Media replay | Read-only mount | Invoker | Application name | Interface name | First foreground | Second foreground |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Read-only volume and media | 80,027 ms | 59 ms | 85 ms | 187 ms | 298.7 ms | 184.8 ms |
| Independent media repeat | 80,290 ms | 57 ms | 77 ms | 188 ms | 320.1 ms | 226.5 ms |

- The 17 communications checks and the retained Phone window handoff passed. The graphics replay recovered the input method both alone and after the compositor restarted. The policy replay restored all four original daemons, playback policy and delivery to all three existing sysuid subscriptions. The feedback driver recorded three notification starts and eight keyboard starts.
- Each of the seven image sets matched a separate rebuild. This also established that the keyboard run before completion of the media observer used identical image bytes. Only `/init` and `/var/lib/dbus/machine-id` differed in the two media file inventories. The default media build without Upstart matched the previous baseline.
- All 16 Upstart Rust tests passed, along with the invoker argument tests. The public suite ran 985 tests with three original-media skips. All 173 tests with the locked originals passed, including those three. Offline checks accepted 28 earlier captures. Across seven captures, 433 invalid service observations were rejected. Each new media capture also rejected 14 modified activation records and ten modified window traces. These targeted checks cover the isolated L3 service paths. Full L4 including Power, the installed system, human visibility, touch, listening and vibration remain untested.

## OHM and existing key clients on 29 December 2026

The paired 6T ran six offline RAM scenarios on Linux 7.3.9 from the same source. The table lists nine runs of the revised handoff, including repeats of service recovery, feedback and media. Each run checked nine retail Upstart snapshots, the plugin's one request and job identity, the startup movie, audio drain, Nokia Swipe and shutdown. Desktop and welcome times start at the request to launch Home. Return time starts when the phone accepts the temporary boot. All nine returned automatically with unchanged slots and no reported kernel errors.

| Replay | Boot bytes | Desktop ready | Welcome | Services / jobs stopped | Readbacks | Return time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Keyboard | 59,613,184 | 2,996 ms | 6,059 ms | 24 / 38 | 8 | 82 s |
| Input method and compositor recovery | 59,613,184 | 2,988 ms | 6,013 ms | 24 / 38 | 8 | 84 s |
| Four service restarts | 59,617,280 | 2,983 ms | 6,041 ms | 24 / 38 | 8 | 88 s |
| Four service restarts repeat | 59,617,280 | 2,979 ms | 6,040 ms | 24 / 38 | 8 | 88 s |
| Notification and keyboard feedback | 59,785,216 | 4,012 ms | 6,067 ms | 27 / 41 | 8 | 82 s |
| Notification and keyboard feedback repeat | 59,785,216 | 4,011 ms | 6,032 ms | 27 / 41 | 8 | 83 s |
| Communications history | 59,633,664 | 2,981 ms | 6,022 ms | 24 / 38 | 22 | 162 s |
| Read-only volume and media | 59,658,240 | 2,963 ms | 6,030 ms | 24 / 38 | 15 | 228 s |
| Read-only volume and media repeat | 59,658,240 | 3,002 ms | 6,061 ms | 24 / 38 | 15 | 227 s |

- In both service runs timed, pcfd, qmkeyd2 and ohmd each acquired a new main process. Retail init, both buses, sysuid, the OHM session agent and all other jobs kept their PIDs. The three existing key subscriptions each received press and release notifications on both sides, 12 notifications per run. In both runs the 13th poll after OHM replacement confirmed playback management was available. Both system names and the session name matched the new ohmd.
- The input method restarted alone and then with the compositor. The new renderer completed consecutive swaps 1 through 210. Both DMA paths passed pixel checks. In each feedback run the motor started three times for notifications and eight times for keyboard feedback. History completed 17 checks on synthetic records. Clipboard respawns, rate limiting and manual recovery also passed.
- Two independent runs mounted the volume read-only in 80,139 and 80,188 ms. Each started Gallery and Music once, opened both photos, a track, the playlist and the track again, and returned to Home by swiping five times. The track order was 1 → 3 → 4 → 1. Only `/init` and `/var/lib/dbus/machine-id` differed within each pair of service, feedback and media builds.
- All nine builds matched their own cold `--compare-with` rebuilds byte for byte. The media build with Upstart disabled matched the original baseline. The verifier rechecked 19 earlier captures. Each successful keyboard, media and history run rejected 49 modified reports, feedback rejected 52, graphics recovery 60 and service recovery 69. It also rejected 11 incorrect graphics trace or mode combinations and nine invalid Phone handoffs.
- The host suite ran 982 tests with three expected private-input skips. All 170 targeted tests with the retail volume, 15 Upstart Rust tests and three Rust reconnection tests passed. These targeted replays cover part of L3. Hands-on display, touch, volume buttons, listening, vibration, installed boot and full L4 including Power remain untested.

## Time, policy, keys and graphics recovery on 29 December 2026

All six targeted offline RAM replays passed on the paired OnePlus 6T with Linux 7.3.9. Each checked nine retail Upstart snapshots, the three new job executables and owners, clock adapter, policy context, isolated input node, original startup movie, audio drain, desktop launch and orderly shutdown. Desktop and welcome times start at the request to launch Home. Return time starts when the phone accepts the temporary boot. All seven runs, including the history repeat, returned automatically with both slots unchanged and zero reported kernel errors.

| Replay | Boot bytes | Desktop ready | Welcome | Services / jobs stopped | Readbacks | Return time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Keyboard | 59,617,280 | 3,005 ms | 6,015 ms | 23 / 37 | 8 | 83 s |
| Input method and compositor recovery | 59,617,280 | 3,001 ms | 6,040 ms | 23 / 37 | 8 | 84 s |
| Time, policy and key service restarts | 59,617,280 | 3,016 ms | 6,018 ms | 23 / 37 | 8 | 84 s |
| Notification and keyboard feedback | 59,785,216 | 4,014 ms | 6,027 ms | 26 / 40 | 8 | 82 s |
| Full read-only volume and media | 59,654,144 | 2,961 ms | 6,012 ms | 23 / 37 | 15 | 229 s |
| Communications history | 59,621,376 | 2,961 ms | 6,044 ms | 23 / 37 | 22 | 162 s |
| Communications history repeat | 59,621,376 | 2,960 ms | 6,019 ms | 23 / 37 | 22 | 161 s |

- The input method restarted independently, then again on compositor failure. Retail init, both buses, Xorg, Home and the application GPU hub kept their PIDs. The new compositor loaded Nokia Swipe. Its renderer produced consecutive swap serials 1 through 210. Xorg received 217 publications overall. The DMA path submitted 157 composite and 306 raster frames with no errors. Both Notes shadow samples came from the last input method process. The original keyboard input and save checks passed. Startup audio recorded zero gaps and interruptions.
- After the UI replay, the service diagnostic terminated each new service in turn. Retail Upstart replaced all three main processes. Both system bus names moved to the correct replacements. At 500 ms qmkeyd2 still had no input open. A new connection caused it to open the original FIFO. Reconnection of existing volume clients remains unverified. The common desktop checker initially rejected the four extra diagnostic records. The same capture passed after checking those records separately in this mode.
- Driver records confirmed three notification motor starts and eight keyboard starts. The full volume mounted read-only in 80,303 ms with all 11 service-side binds verified. One Gallery process opened both photos. One Music process played a track, both playlist entries in order and the track again. All five actions returned to Home. Both history runs completed 17 checks with synthetic data. All Phone threads ran on CPU 4. Both the scan and a direct Xorg query confirmed the unmap on close. Phone reopened with the same process and window. Clipboard respawned three times, remained stopped after the fourth failure and started through retail initctl on request.
- All seven builds passed original, shader and hardware capture verification and matched independent cold `--compare-with` rebuilds byte for byte. The history builds had distinct run IDs. Only `/init` and `/var/lib/dbus/machine-id` differed in their file inventories. The media build with Upstart disabled matched the earlier ordinary baseline. The current verifier rechecked 12 earlier captures. It rejected 34 modified reports each for ordinary keyboard, media and history, 37 for feedback, 41 for service recovery and 45 for graphics recovery. It also rejected 11 incorrect graphics trace or mode combinations and nine invalid Phone window states or event sequences per history run.
- The public host suite ran 978 tests with three expected private-input skips. All 166 targeted tests with the retail volume and 13 Rust unit tests passed. This evidence covers the isolated L3 service scenarios. Hands-on display, touch, audio, vibration, installed startup and full L4 including Power remain untested. Both graphics faults occurred after the movie and before keyboard interaction.

## Earlier desktop services and startup animation on 29 December 2026

The first keyboard run reached the end of the movie, but the player’s `post-stop` script had no `RESULT`. The observer correctly rejected the missing exit evidence. A board task now reads `RESULT` from the actual `stopped xsession/mprogressindicator` event. The next keyboard run passed with the original input and shadow checks.

In the first feedback run the driver reported the kernel’s outer `current->tgid` while the TouchSense client reported the guest PID. Both referred to the same child of retail init. The original check failed at the first driver sample. The corrected host check matches the outer ID to the driver and the inner ID to the client and `initctl`, using both ownership snapshots. That capture passed offline rechecking. The revised device build also uses the outer ID when waiting for the 32 effects.

The second feedback replay showed a separate race. The board read the launcher receipt before the asynchronous `signal-applauncherd` task had confirmed delivery. Both later snapshots showed the task running, but the recorded acknowledgement was missing. Keep this run as a failure. The corrected binding waits for a matching PID using the same bounded read loop as the animation signals. It never resends the signal. Measure welcome time after acknowledgement. A host simulation reproduced the old failure, then checked delayed, empty, missing and mismatched receipts as well as single event delivery.

All four paired offline Linux 7.3.9 RAM replays passed the targeted L3 checks on the revised code. Each verified nine snapshots, the player under retail init, the launcher’s return to normal mode, Nokia Swipe in mcompositor, the original keyboard plugin and a successful Home launch. All jobs returned to waiting. Each run returned automatically with unchanged A/B state and zero reported kernel errors. Desktop readiness and welcome are measured from the Home launch request. Return time starts when the phone accepts the temporary boot. In the feedback replay the observer also waits for the device handoff before it reads the desktop marker.

| Replay | Boot bytes | First desktop-ready observation | Welcome acknowledged | DSME replies / pulses | Readbacks | Return time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Keyboard | 59,625,472 | 2,978 ms | 6,025 ms | 3 / 3 | 8 | 83 s |
| Notification and keyboard feedback | 59,801,600 | 4,020 ms | 6,058 ms | 3 / 3 | 8 | 82 s |
| Read-only volume and media | 59,654,144 | 3,015 ms | 6,049 ms | 8 / 8 | 15 | 228 s |
| Communications history | 59,617,280 | 2,995 ms | 6,062 ms | 9 / 9 | 22 | 162 s |

- Notes stored the typed text. The depth-32 keyboard shadow matched at both sample points. The feedback replay checked 23 long-running services and 37 stopped jobs. Driver readbacks confirmed three motor starts for the notification and eight for the keyboard with no driver errors and an idle final state. Physical feel was not evaluated.
- The full PR1.3 volume mounted read-only in 80,191 ms. All 11 service-side binds matched. A single Gallery process opened both photos. One Music process played a single track, both playlist entries in order and the single track again. All five actions returned to Home.
- All 17 communications history observations passed with synthetic data. After the UI test, Upstart restarted clipboard three times, stopped after the fourth failure and accepted an explicit restart through `initctl`. No bus or graphics process was deliberately killed.
- All four images passed `verify.py` with the original volume, shaders and hardware captures and matched independent cold `--compare-with` rebuilds. The media image without Upstart matched the previous baseline byte for byte. The updated verifier accepted eight older captures. It rejected 28 altered reports per current capture and three additional feedback job changes. Driver checks rejected the wrong PID namespace at every sample.
- The public suite ran 973 tests with three expected private-input skips. All 96 targeted tests with local originals and 11 Rust tests passed. A concurrent cache test exposed a host filesystem race on HFS+. An open file evicted after validation could fail the recency update. The reader ignores a missing-file error only after verifying that the open inode has no remaining links. The concurrency test passed 60 consecutive runs after the fix.
- This evidence covers the isolated replays. Hands-on display and touch, full L4 including Power, installed boot and recovery after graphics failures were outside this earlier batch.

## Earlier desktop handoff on 29 December 2026

Commit `0c81eb7` left the theme, launcher, system UI and player with the board supervisor.

All three paired offline 7.3.9 RAM replays passed the targeted service checks within the L3 scope. Each recorded nine snapshots, 17 direct service children of retail init, Nokia Swipe in mcompositor, the real keyboard plugin and a successful Home launch. The shutdown sequence left all 26 jobs waiting. All three runs returned automatically with unchanged A/B state and no reported kernel errors. Desktop ready and welcome times are measured from the Home launch request.

| Replay | Boot bytes | Desktop ready | Welcome | DSME replies / pulses | Readbacks | Return time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Keyboard | 59,609,088 | 3,012 ms | 6,021 ms | 3 / 3 | 8 | 81 s |
| Read-only volume and media | 59,641,856 | 2,997 ms | 6,005 ms | 8 / 8 | 15 | 228 s |
| Communications history | 59,629,568 | 2,976 ms | 6,029 ms | 9 / 9 | 22 | 162 s |

- Notes accepted and stored text. The keyboard owned a depth-32 window and the original shadow source matched at both the note and text steps.
- The complete volume mounted read-only in 80,146 ms. The service side confirmed all 11 read-only binds. One Gallery process opened two photos and one Music process played a track, both playlist items in sequence and the track again. All five swipes returned to Home.
- History passed all 17 window observations, including contact renames, read notifications and cleanup. The data was synthetic. Upstart restarted clipboard three times, stopped after the fourth failure and accepted an explicit restart through `initctl`. No graphics or bus daemon was deliberately stopped for fault injection.
- All three images passed `verify.py` with the original volume, shaders and hardware captures. Each matched its own cold `--compare-with` rebuild. With Upstart disabled the media build matched the previous batch byte for byte. The two earlier Upstart generations and the phase 2 media run passed re-verification across five retained captures.
- The public suite ran 968 tests with three expected skips. All 51 targeted tests with local originals and nine Rust tests passed. The verifier rejected 18 modified copies of each report in memory. Full L4, hands-on display and touch, graphics recovery and installed use remain open.

## Earlier system handoff on 29 December 2026

Commit `facb2aa` managed 13 services. The board still started the four graphics processes in these captures.

Both dedicated offline RAM replays passed targeted service checks within the L3 scope. Each build matched its own independent `--compare-with` rebuild. Both passed `verify.py` with the N9 filesystem, shader checks and hardware captures. Each run verified the 13 direct service children, the two PID views, the bus publication and removal, sensor samples and 20 stopped jobs. Both returned automatically with unchanged A/B state and no reported kernel errors.

| Replay | Boot bytes | Welcome after Home launch | DSME replies / pulses | Readbacks | Return time |
| --- | ---: | ---: | ---: | ---: | ---: |
| Communications history | 59,621,376 | 6,044 ms | 10 / 10 | 22 | 160 s |
| Read-only volume and media | 59,637,760 | 6,039 ms | 9 / 9 | 15 | 227 s |

- History passed all 17 window observations with synthetic data, including contact renames, read notifications and cleanup. Clipboard respawned three times, stopped at the fourth failure and restarted through retail `initctl`. Neither bus nor any device service was deliberately killed.
- The full volume mounted read-only in 80,717 ms. All 11 service-side mounts matched. One Gallery instance opened two photos and one Music instance played a track, both items in a playlist and the track again. All five actions returned to Home.
- The host suite ran 965 tests with three expected private-input skips. All 48 targeted tests using local originals and eight Rust tests passed. The verifier rejected ten altered copies of each new report in memory. The previous two Upstart captures and the phase 2 media capture still verify.
- A separate comparison with Upstart disabled matched the media build from `c818728` byte for byte. Comparing the same build to the earlier phase 2 image showed a change in `/init` only. Retain both results. Hands-on display and touch, the full L4 matrix, installed use and whole-bus failure recovery remain untested here.

## Earlier eight-service replay on 29 December 2026

Commit `c818728` ran both buses and the three device services outside Upstart. Keep these captures as the baseline for that generation.

Both final images matched independent `--compare-with` rebuilds and passed original-file, shader and hardware capture checks in `verify.py`. Retail Upstart managed eight services in each run. All 12 jobs returned to waiting on shutdown. Both had zero reported kernel errors and returned automatically with both A/B slots unchanged.

| Replay | Boot bytes | Welcome after Home launch | Readbacks | Return time |
| --- | ---: | ---: | ---: | ---: |
| Communications history | 59,600,896 | 6,041 ms | 22 | 159 s |
| Full volume and media | 59,641,856 | 6,012 ms | 15 | 227 s |

- Seventeen history window observations covered contact renames, call history, unread and read transitions, conversation updates and cleanup. All records were synthetic. No calls or messages were sent. Clipboard obtained fresh PIDs on three successive restarts, remained stopped on the fourth abnormal exit and started again through retail `initctl start`.
- The full volume mounted read-only in 80,924 ms. The service side confirmed all 11 identical read-only binds. One Gallery process opened two photos. One Music process played a track, both playlist items in order and the track again. All five actions returned to Home by swiping.
- The public host suite ran 963 tests with its three expected private-media skips. All 46 targeted tests with local originals passed. The new verifier also rechecked the phase 2 media capture without Upstart. This automated scope excludes hands-on visibility and touch, full L4 and installed acceptance.

## Next handoff

If a duplicate launch recurs, use the recorded exit code or signal and name history to narrow the failure before changing the driver. The controlled RF transition covers the retail status bar. Natural coverage loss with RF still on, roaming and individual signal traces from long-lived clients need separate evidence. On `DEVICE_LOCK_DONE`, retail `xsession/group-networks` requests `bluetoothd` and then `icd2`. It emits `NETWORKS_STARTED` after a one-second wait even if the starts fail. The network generation checks ownership and actual connection state separately. Test a populated third-party directory on hardware when a reviewed application is available. Keep interactive setup and a user-confirmed language change as separate checks. Distinguish an unavailable modem from an absent SIM or a PIN request. Keep cellular activation outside offline replays. Check on-demand activation and dependent clients on both buses. Test Xorg and Home failures, active rendering and recovery during typing separately. Keep the default boot and all unexpected exits. Lock-code entry, first use and charging while off each need separate acceptance.
