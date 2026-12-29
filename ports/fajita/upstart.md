# Restoring PR1.3 Upstart on the OnePlus 6T

[简体中文](upstart.zh-CN.md) · [Porting plan](../../docs/pr13-port-plan.md) · [Retail services](services.md)

## Trace the original events

Run from the repository root. Set `ROOTFS` to the locked N9 retail ext4 and `PRIVATE` to a private evidence directory. The output directory must be new. The tool checks the volume digest and [phase 1 inventory](pr13-audit.md) without executing retail scripts.

```sh
python3.12 -B ports/fajita/upstart.py --rootfs "$ROOTFS" --out "$PRIVATE/graph"
```

`jobs.tsv` records the SHA-256, review group, variables and role of all 147 jobs. `edges.tsv` contains 370 static references from job conditions, commands, runlevels, load lists and two helper scripts. It keeps conditions intact and distinguishes direct calls, possible variable expansions and runtime enumeration. The five replays together use 27 retail service definitions and 12 groups or helper jobs. This includes a transient player and three feedback services used only by the feedback replay. The remaining 108 entries carry the label `excluded` for this projection. Check board launches and on-demand activation separately.

| Retail path | Dependencies and 6T boundary |
| --- | --- |
| System entry | `startup → sysconfig-early → /etc/init.d/rcS → BASE_OK → group-system`. The original scripts manage boot counts, devices, Aegis, time and boot state. The outer 6T supervisor prepares the volatile filesystems and hardware. |
| Runlevel | `rc-default` reads boot state and calls `telinit` to select 2 (user), 5 (charging while off), 3 (local test), 0 or 6. Levels 2 and 5 trigger `group-dbus`, levels 2 through 5 trigger `group-dsme`. The original path also controls power and reboot. |
| Display and mode | `group-dsme` waits for DSME and BME. The normal path goes from `BME_OK` through wipe, malfunction and flash checks to `FLASH_CHECK_DONE`. Then `started stserver-normal` triggers `group-mce` and `group-x`. The 6T keeps its DSME, MCE, OHM, sensor and display integration. The N9 device contracts for BME, SGX and Xomap do not fit this board. |
| X session | `group-console` starts `tracker-init` when early configuration stops. Retail `xsession` waits for both `started xomap` and `stopped tracker-init`. It emits `XSESSION_DEFAULT_STARTING` in normal use or `XSESSION_ACTDEAD_STARTING` for charging while off. |
| Desktop | `group-desktop` orders the session bus, theme, launcher, compositor, keyboard, Home and other tasks. It emits `DESKTOP_READY` and then `GROUP_DESKTOP_DONE`. The latter triggers the original 22-entry load queue. Emergency calls suspend the queue. |
| Unlock and first use | The FIFO relays `VIDEO_END` to the celluid startup task. `PIN_CODE_DONE` enters device lock. `DEVICE_LOCK_DONE` releases the network group. `NETWORKS_STARTED` leads to the setup decision and `MSTARTUP_DONE` releases the network applications. No-SIM, PIN, lock code and first use each need real event evidence. |
| Completion | `NETWORK_APPS_STARTED` starts the operator step. Its completion and `CONNDLGS_READY` lead to Cherry and the swipe tutorial. Tutorial completion starts the desktop step and produces `DESKTOP_VISIBLE`. This event, `LOAD_LAUNCHER_DONE` and `NETWORK_APPS_STARTED` must all arrive before `BASE_BOOT_DONE`. The third-party group enumerates `/etc/init/apps` at runtime, followed by `EXT_APPS_STARTED → init-done → INIT_DONE`. |

Investigate the first missing prerequisite before downstream timeouts. The experiment excludes retail wipe, flash, device lock, network, reboot and persistent first-use writes. It never manufactures BME, unlock, network or system-complete events.

## System and session jobs

Only the six paired offline Linux 7.3.9 RAM replays below select this path. Ordinary builds, installed systems and other boards retain their existing startup.

The board PID 1 prepares the volatile filesystems and keeps the independent deadline and bootloader return. It starts the original ARM32 `/sbin/init` as PID 1 in private PID, mount and UTS namespaces **before** either D-Bus daemon starts. The desktop worker joins the guest PID namespace with its own hardware mounts. Both buses, the desktop and the supervised jobs can now resolve one another's process IDs. A client outside a daemon's PID namespace could otherwise appear as PID zero. The worker retains an outer proc descriptor for the ownership check. The services share volatile `/dev/shm`. Xorg keeps its separate network namespace. Other clients use the shared offline network namespace.

The [builder](upstart.py) checks the original jobs, launcher wrapper, init, initctl, libnih, libnih-dbus and load script against the locked N9 volume. It mounts 37 jobs (40 with feedback) and 35 applicable mandatory checks read-only over the guest’s `/etc/init` and `/etc/init.conf`. These counts include one board task that records the player’s exit. Upstart runs each service through a fixed job and program pair. The adapter clears supplementary groups, switches to UID/GID 1000 and replaces itself with the retail process. The main service is a direct child of retail init. Original binaries, media and the retail volume stay unchanged.

| Trigger | What runs | Board boundary |
| --- | --- | --- |
| `runlevel RUNLEVEL=2 PREVLEVEL=N` | `group-dbus` starts `dbus`, waits for its socket and starts `gconfd`. | The board checks the socket owner and calls `ListNames` before requesting a session. |
| `fajita-session-requested` | `xsession/dbus` publishes the session and `tracker-init` prepares the user’s Tracker directories in RAM. The 6T needs both buses before transferring the offline package. The task uses UID 1000 here and skips N9 media migration and first-boot timestamp changes. | The daemon writes its address and PID to descriptors 5 and 6. Its job publishes `/tmp/session_bus_address.user`. Check the address, PID, export and live bus before launching clients. |
| `fajita-x-ready` | `group-x` starts `xomap`. Xorg signals readiness with `-sigstop` and Upstart uses `expect stop`. | Wait for the panel, virtual touch node and raster buffers. The board replaces the N9 SGX prerequisite. Keep the retail `nice -15` setting. |
| Runlevel and `fajita-mode-ready` | `group-dsme` starts `dsme` with `BOOTSTATE=USER` and `DSME_INIT=1`. | Keep the retail `dsme-server` with heartbeat, dbusproxy, state, iphb and dbusautoconnector. The 6T supplies the heartbeat through a one-use Unix socket. Match its peer PID, UID and GID before the first pulse. The N9 hardware watchdog supervisor and power modules remain excluded. |
| `started group-dsme` and `fajita-sensors-ready` | `group-mce` starts `mce` then `sensord` after the IP heartbeat socket and OHM startup. | Require actual light, proximity and acceleration samples. Map the APDS node and the matched evdev `eventN` and `inputN/poll` interval. Only the interval receives a sysfs bind. MCE keeps the private input streams and RAM backlight controls. |
| `started xomap` and `stopped tracker-init RESULT=ok` and `fajita-desktop-ready` | `xsession` emits `XSESSION_DEFAULT_STARTING` on the normal user path. | Prepare the startup FIFO, renderer and descriptor sockets first. The board sets the user environment in place of Aegis and the full Xsession shell. |
| `XSESSION_DEFAULT_STARTING` | `xsession/group-desktop` requests `mprogressindicator` without waiting, then starts `timed`, `mthemedaemon`, `policy-cfd`, `applauncherd PAR1=--boot-mode` and `mcompositor`. One second later it starts `sysuid` and `qmkeyd`. After another second it starts `mpi-animation`, `meego-im-uiserver` and `mthome PAR1=-prestart`. | Keep the retail theme socket alias and the launcher wrapper’s 50 bytes of argument padding. Boot mode defers booster caching. Check `/tmp/boostm` after the keyboard starts. |
| Three seconds after Home prestart | Emit `DESKTOP_READY`, wait one second, start `immvibed`, `ngfd` and `mfeedbackd` in the feedback replay, wait twice for one second and emit `GROUP_DESKTOP_DONE`. | Only the feedback replay provides the 6T vibration driver and corresponding device node. |
| `GROUP_DESKTOP_DONE` | The original load script starts the file miner, OHM session agent, contactsd, commhistoryd, clipboard and SmartSearch in order. The network applications group starts only the offline FeedEngine. | This event also releases `signal-applauncherd` in place of `BASE_BOOT_DONE`. FeedEngine shares the trigger in this replay. The board emits neither `BASE_BOOT_DONE` nor `MSTARTUP_DONE`. |

### Handing the desktop to Upstart

The builder checks the selected commands against the locked `group-desktop` script in order. Of its 26 direct starts, eleven run inside the group, or fourteen with feedback. The session bus starts earlier, and Xorg belongs to `group-x` as on the N9. The total of 23 long-running services (26 with feedback) covers the whole experiment. Count the startup player separately.

The remaining 12 direct starts in the feedback replay fall into these groups. All names below omit the `xsession/` prefix.

| Retail jobs | Current handling |
| --- | --- |
| `dbus` | Already supervised by Upstart. Session publication precedes the offline payload transfer. |
| `fifo-to-initctl` | The board reads the startup FIFO. Verify the downstream consumer before handing over the reader so two processes cannot race for `VIDEO_END`. |
| `extra-modules`, `wl1271-cal`, `usb_moded` | The first two target OMAP3 and WL12xx hardware. USB remains dedicated to the paired transfer and return. |
| `devicelockd`, `mstartup`, `cherryui`, `celluid` | These depend on device lock, first-use checks or cellular state. The offline replay leaves their prestarts out. |
| `signond-launch`, `wlancond`, `wappushd` | Single sign-on activation, Wi-Fi policy and WAP push remain outside the offline test. |

The [graphics bindings](desktop_jobs.h) provide one root-only Unix socket per job so the player and theme can connect in either order. Before transferring the log and any device descriptors, the board checks the peer credentials, executable and job slot. Applauncherd joins the apps cgroup. Xorg, mcompositor, sysuid, the input method and Home join the UI cgroup. Xorg receives the render and scan channels and raster buffer. The player and compositor each receive their own renderer channel and shared memory. Home receives the card channel. The board retains the physical panel, X bridge and GPU workers. Only translated touch reaches X and the feedback reaction maps.

Home uses `-upstart -prestart` and the retail `expect stop` handshake. After `start/running`, the board calls `com.nokia.MApplicationIf.launch` on `com.nokia.meegotouchhome` at `/org/maemo/m` as the retail `xsession/ui-startup/start-desktop` task would. The separate tutorial, lock and cellular sequence is incomplete. Do not synthesize `SWIPE_TUTORIAL_DONE` or `DESKTOP_VISIBLE`. The progress indicator waits for both successful desktop event emissions and the original minimum delay before the welcome signal.

The three signal jobs resolve their targets with retail `initctl status`. The adapter validates the signal, parent, executable and installed handler and uses a kernel process descriptor. `mpi-animation` sends signal 16 to the player. `signal-applauncherd` sends `SIGUSR1` to the launcher. `mwelcome` sends `SIGUSR2` to the player after both `GROUP_DESKTOP_DONE` and the board event `fajita-welcome-ready`, at least six seconds after the Home launch request. Do not synthesize `CELLUI_READY`.

The [startup observer](startup_session.h) waits for `VIDEO_END` from the original FIFO. A successful run needs the player’s normal exit, the `stopped xsession/mprogressindicator` result, a readable process descriptor confirming exit, a clean renderer exit and the existing movie, scanout and timing checks. The deadline can still terminate a stuck player. A timeout fails the replay.

### Time, policy and keys

The builder checks each original job against [its pinned digest](../../core/pr13/upstart.py). The three jobs retain their stop conditions, OOM adjustment and three respawns per 300 seconds. The RAM session omits Aegis setup and whole-device reboot. Each program replaces the job adapter. There is no parallel board launch. None of these jobs depends on a board log socket or a descriptor handoff. The board reads the real PIDs from snapshots of the retail init’s children.

- `timed` starts before the theme daemon. Check its executable and the RAM cache prepared at boot. Keep the [clock adapter](time-device.c), then compare the owner of `com.nokia.time` with the main PID and the two library mappings. The replay omits the N9 product query and debug switch.
- `policy-cfd` starts after the theme daemon. Run `pcfd -c /etc/pcfd.conf` with the existing offline configuration and verify `com.nokia.policy.pcfd` on the system bus. The board still starts OHM before the sensor group. The context daemon stops with the session.
- `qmkeyd` starts after sysuid. The [input adapter](sysuid.h) creates a FIFO inside the guest’s private `/dev/input`. Verify that the original `qmkeyd2` actually opened the same inode after the volume extension subscribed. This isolates the replay from physical key presses. Both qmkeyd and timed stop on `core_shutdown`.

After keyboard replay, the service diagnostic uses process descriptors to terminate timed, pcfd and qmkeyd2 in turn. Allow one main PID to change at a time. Check both PID views, parent, credentials, modules, Upstart status and the two new system bus owners. Retail qmkeyd2 opens its input when a client connects. First record whether it has already reopened the input. Then open an empty connection to `/tmp/qmkeyd` and verify the peer PID, UID, GID and open FIFO. This test sends and reads no key events. It does not prove that an existing sysuid client reconnects automatically.

### Rebuilding graphics channels

[The board](desktop_recovery.h) retains root-only listeners and process descriptors for mcompositor and the input method. Every other handoff closes its listener. The [Rust observer](upstart/lib.rs) waits for the old owner to exit, then checks each new main PID against the authenticated connection, both kernel PID views and retail `initctl status`. Only the affected jobs may change. A standalone input method crash renews its log and PID record.

PR1.3 stops the input method on `stopping xsession/mcompositor`. Only a compositor respawn runs the original `UPSTART_JOB_RESPAWNED` branch and emits `mcompositor-restarted`. This event starts the input method again. The board checks the emitter PID and accepts both new clients. It waits for the old renderer to exit and for the Xorg endpoint to be idle, closes the first GL log, then creates a new private socket pair, sealed-size shared memory, render descriptor and GPU worker. Xorg, the scanout channel, Home and the application GPU hub stay in place. A pending screen transfer or an unexpected owner change fails the check.

The recovery diagnostic waits for a successful startup movie, then terminates the input method alone and next the compositor using the verified process descriptors. Only the diagnostic build contains these two injections. A separate readiness marker holds the keyboard replay until both replacements have bus owners. The audio drain still follows the actual end of playback. Require new keyboard windows, the original plugins and Nokia Swipe, both texture depths and the full replay swap threshold from the replacement worker alone. Ordinary replays reject unexpected restarts.

The [Rust observer](upstart/lib.rs) checks the PID translation, parent, daemon arguments, session publication, input index, heartbeat peer, descriptor counts, job identities and readiness. The [C bindings](upstart.h) handle namespaces, device nodes, mounts, file descriptors and process calls. The socket message layout, cgroup write and per-program `exec` arguments stay next to the board’s existing C descriptor and launcher functions because they share the Linux `SCM_RIGHTS` ABI and those process-local handles. Host verification matches the observed IDs to `initctl`, process mappings, D-Bus owners and the existing application checks. Both daemons use a bounded three restarts per 300 seconds in RAM. Keep the original MCE and sensord restart limits, and DSME's absence of automatic respawn. Omit whole-device reboot on failure. Aegis, battery startup, flash checks and full X-session prerequisites remain separate work.

At shutdown `stop xomap` triggers `stopping xomap`, which stops `xsession`. This releases the session jobs and removes all three published bus files. `core_shutdown` stops `group-x`, GConf and sensord. `dsme_shutdown` stops DSME and the system bus, whose `stopping dbus` event stops MCE. Require all 37 jobs (40 with feedback) waiting and no managed service processes remaining.

## Build and verify

Use the [paired 6T workflow](README.md) with one of these option sets on the offline 7.3.9 Chinese desktop build. Use a new directory per experiment. Media needs the [phase 2 read-only payload](pr13-layer.md).

| Purpose | Options |
| --- | --- |
| Keyboard, text input and compositor shadow | `--offline --replay-739 keyboard --pr13-upstart` |
| Keyboard after an isolated input method failure and a compositor failure | `--offline --replay-739 keyboard --pr13-upstart --pr13-graphics-recovery` |
| Three independent service failures after keyboard replay | `--offline --replay-739 keyboard --pr13-upstart --pr13-policy-recovery` |
| Notification and keyboard vibration | `--offline --replay-739 feedback --pr13-upstart` |
| Local contacts, communications history and fault recovery | `--offline --replay-739 history --pr13-upstart` |
| Gallery, audio and playlist | `--offline --replay-739 media --pr13-layer "$PRIVATE/retail.z" --pr13-upstart` |

Check the source and image with `verify.py "$RUN" --rootfs "$ROOTFS" --check-shader`. Use a fresh private per-image profile with the same model, USB identity and expected slots. Pin the new image and hardware digests. Set `ui_check` to `true` and `upstart` to `"policy"` for ordinary replays, `"recovery"` for graphics recovery or `"policy-recovery"` for service recovery. Include `pr13_sha256` for media. Earlier desktop shell builds use `"shell"`. Retained 17-service, 13-service and eight-service builds use `"desktop"`, `"system"` and `true` respectively. The profiles are generation specific. Run paired preflight and boot once with `--ui-check-once`. After return add `--capture "$RUN/status" --require-hardware --probe "$PROBE"` using `keyboard`, `feedback`, `media` or `history` as appropriate. Check the paired return and both slots separately. To use the default path, choose the retained ordinary offline build and its matching profile.

The [receiver](receiver.py) and [offline verifier](verify.py) match the report buffer in [init](init.c). The system, desktop, shell, policy and both recovery generations reserve 64 KiB for the job snapshots. The eight-service generation retains its 48 KiB bound. Reserve one byte for the terminating NUL and require a complete exit record in every case.

Require nine `initctl list` snapshots. Expect 0, 2, 3, 4, 5, 7, 23, 23 and 0 long-running services before startup, after the system bus and GConf, after the session bus, after Xorg, after DSME, after MCE and sensord, after the desktop and load jobs, at replay completion and after shutdown. The feedback replay expects 26 at both full snapshots. Check the player independently with `initctl status` at Home prestart and require its absence by the final snapshot.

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
5. In the first service diagnostic Upstart replaced all three processes. The new qmkeyd2 had no open input 500 ms after replacement. Checking the original connection handler led to the new subscription test above. Keep the input inode check.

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

Trace the downstream consumers of `VIDEO_END` before transferring the FIFO reader. Check on-demand activation and dependent clients on both buses. Test Xorg and Home failures, active rendering and recovery during typing separately. Keep the default boot and all unexpected exits. The full path to `INIT_DONE`, device lock, first use and charging while off each need separate acceptance.
