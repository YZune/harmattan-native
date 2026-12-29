# Restoring PR1.3 Upstart on the OnePlus 6T

[简体中文](upstart.zh-CN.md) · [Porting plan](../../docs/pr13-port-plan.md) · [Retail services](services.md)

## Trace the original events

Run from the repository root. Set `ROOTFS` to the locked N9 retail ext4 and `PRIVATE` to a private evidence directory. The output directory must be new. The tool checks the volume digest and [phase 1 inventory](pr13-audit.md) without executing retail scripts.

```sh
python3.12 -B ports/fajita/upstart.py --rootfs "$ROOTFS" --out "$PRIVATE/graph"
```

`jobs.tsv` records the SHA-256, review group, variables and role of all 147 jobs. `edges.tsv` contains 370 static references from job conditions, commands, runlevels, load lists and two helper scripts. It keeps condition expressions intact and distinguishes direct calls, possible variable expansions and runtime enumeration. Branch decisions and readiness still require runtime evidence. The experiment projects 17 services and nine groups or tasks. The other 121 carry the label `excluded` only for this Upstart projection. Check outer launches and on-demand activation separately.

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

Only the three paired offline Linux 7.3.9 RAM replays below select this path. Ordinary builds, installed systems and other boards retain their existing startup.

The board PID 1 prepares the volatile filesystems and keeps the independent deadline and bootloader return. It starts the original ARM32 `/sbin/init` as PID 1 in private PID, mount and UTS namespaces **before** either D-Bus daemon starts. The desktop worker joins the guest PID namespace with its own hardware mounts. Both buses, the desktop and the supervised jobs can now resolve one another's process IDs. A client outside a daemon's PID namespace could otherwise appear as PID zero. The worker retains an outer proc descriptor for the ownership check. The services share volatile `/dev/shm`. Xorg keeps its separate network namespace. Other clients use the shared offline network namespace.

The [builder](upstart.py) checks the original jobs, init, initctl, libnih, libnih-dbus and load script against the locked N9 volume. It mounts 26 adapted jobs and 27 applicable mandatory checks read-only over the guest's `/etc/init` and `/etc/init.conf`. Upstart runs each job through a fixed job and program pair. The adapter clears supplementary groups, switches to UID/GID 1000 and replaces itself with the retail process. The main service is a direct child of retail init. Original binaries, media and the retail volume stay unchanged.

| Trigger | What runs | Board boundary |
| --- | --- | --- |
| `runlevel RUNLEVEL=2 PREVLEVEL=N` | `group-dbus` starts `dbus`, waits for its socket and starts `gconfd`. | The board checks the socket owner and calls `ListNames` before requesting a session. |
| `fajita-session-requested` | `xsession/dbus` publishes the session and `tracker-init` prepares the user’s Tracker directories in RAM. The 6T needs both buses before transferring the offline package. The task uses UID 1000 here and skips N9 media migration and first-boot timestamp changes. | The daemon writes its address and PID to descriptors 5 and 6. Its job publishes `/tmp/session_bus_address.user`. Check the address, PID, export and live bus before launching clients. |
| `fajita-x-ready` | `group-x` starts `xomap`. Xorg signals readiness with `-sigstop` and Upstart uses `expect stop`. | Wait for the panel, virtual touch node and raster buffers. The board replaces the N9 SGX prerequisite. Keep the retail `nice -15` setting. |
| Runlevel and `fajita-mode-ready` | `group-dsme` starts `dsme` with `BOOTSTATE=USER` and `DSME_INIT=1`. | Keep the retail `dsme-server` with heartbeat, dbusproxy, state, iphb and dbusautoconnector. The 6T supplies the heartbeat through a one-use Unix socket. Match its peer PID, UID and GID before the first pulse. The N9 hardware watchdog supervisor and power modules remain excluded. |
| `started group-dsme` and `fajita-sensors-ready` | `group-mce` starts `mce` then `sensord` after the IP heartbeat socket, policy launch and timed launch. | Require actual light, proximity and acceleration samples. Map the APDS node and the matched evdev `eventN` and `inputN/poll` interval. Only the interval receives a sysfs bind. MCE keeps the private input streams and RAM backlight controls. |
| `started xomap` and `stopped tracker-init RESULT=ok` and `fajita-desktop-ready` | `xsession` emits `XSESSION_DEFAULT_STARTING` on the normal user path. | Prepare the theme, progress indicator and graphics worker first. The board keeps the user environment setup in place of Aegis and the full Xsession shell. |
| `XSESSION_DEFAULT_STARTING` | `xsession/group-desktop` starts `mcompositor`, waits twice for one second, then starts `meego-im-uiserver` and `mthome PAR1=-prestart`. After three seconds it emits `DESKTOP_READY`, then after three one-second waits it emits `GROUP_DESKTOP_DONE`. | Keep sysuid and the animation signal between the compositor and keyboard. The board starts applauncherd after the keyboard for the existing M booster path. |
| `GROUP_DESKTOP_DONE` | The original load script starts the file miner, OHM session agent, contactsd, commhistoryd, clipboard and SmartSearch in order. The network applications group starts only the offline FeedEngine. | `group-load-launcher` uses the retail trigger again. FeedEngine shares this trigger for the offline replay. The system does not emit `MSTARTUP_DONE`. |

### Handing the desktop to Upstart

The N9 `group-desktop` script contains 26 direct job starts. This subset keeps the three starts for mcompositor, the input method and Home in that script. The session bus starts earlier, and Xorg belongs to `group-x` as on the N9. The 17 managed services span the whole experiment. They do not measure coverage of the 26 desktop starts.

The [graphics bindings](desktop_jobs.h) send a log and each client's existing file descriptors to the corresponding job over a private, root-only Unix socket in RAM. The board checks the peer credentials, executable and job slot before assigning the waiting process to the UI cgroup. The four job processes then replace themselves with the retail binaries. Xorg receives the render and scan channels and raster buffer, the compositor receives its renderer channel and shared memory, the input method only receives its log and Home receives the card channel. Only the translated touch device enters the guest for X input. The board keeps physical panel access, the X bridge and GPU workers.

Home uses `-upstart -prestart` and the retail `expect stop` handshake. After `start/running`, the board calls `com.nokia.MApplicationIf.launch` on `com.nokia.meegotouchhome` at `/org/maemo/m` as the retail `xsession/ui-startup/start-desktop` task would. The separate tutorial, lock and cellular sequence is incomplete. Do not synthesize `SWIPE_TUTORIAL_DONE` or `DESKTOP_VISIBLE`. The progress indicator waits for both successful desktop event emissions and the original minimum delay before the welcome signal.

All four jobs retain their retail bounded respawn settings. The descriptor socket closes after the first Home handoff. Recovery after a graphics process exits still needs a fresh set of channels and dependent client checks. A failed start fails the replay. Keep the original jobs and the generated subset distinct when diagnosing a failure.

The [Rust observer](upstart/lib.rs) checks the PID translation, parent, daemon arguments, session publication, input index, heartbeat peer, descriptor counts, job identities and readiness. The [C bindings](upstart.h) handle namespaces, device nodes, mounts, file descriptors and process calls. The socket message layout, cgroup write and per-program `exec` arguments stay next to the board’s existing C descriptor and launcher functions because they share the Linux `SCM_RIGHTS` ABI and those process-local handles. Host verification matches the observed IDs to `initctl`, process mappings, D-Bus owners and the existing application checks. Both daemons use a bounded three restarts per 300 seconds in RAM. Keep the original MCE and sensord restart limits, and DSME's absence of automatic respawn. Omit whole-device reboot on failure. Aegis, battery startup, flash checks and full X-session prerequisites remain separate work.

At shutdown `stop xomap` triggers `stopping xomap`, which stops `xsession`. This releases the session jobs and removes all three published bus files. `core_shutdown` stops `group-x`, GConf and sensord. `dsme_shutdown` stops DSME and the system bus, whose `stopping dbus` event stops MCE. Require all 26 jobs waiting and no managed service processes remaining.

## Build and verify

Use the [paired 6T workflow](README.md) with one of these option sets on the offline 7.3.9 Chinese desktop build. Use a new directory per experiment. Media needs the [phase 2 read-only payload](pr13-layer.md).

| Purpose | Options |
| --- | --- |
| Keyboard, text input and compositor shadow | `--offline --replay-739 keyboard --pr13-upstart` |
| Local contacts, communications history and fault recovery | `--offline --replay-739 history --pr13-upstart` |
| Gallery, audio and playlist | `--offline --replay-739 media --pr13-layer "$PRIVATE/retail.z" --pr13-upstart` |

Check the source and image with `verify.py "$RUN" --rootfs "$ROOTFS" --check-shader`. Use a fresh private per-image profile with the same model, USB identity and expected slots. Pin the new image and hardware digests. Set `ui_check` to `true` and `upstart` to `"desktop"`. Include `pr13_sha256` for media. Retained thirteen-service builds use `"system"` and eight-service builds use `true`. The profiles are generation specific. Run paired preflight and boot once with `--ui-check-once`. After return add `--capture "$RUN/status" --require-hardware --probe history` or the matching `--probe keyboard` or `--probe media` to the verification command. Check the paired return and both slots separately. To use the default path, choose the retained ordinary offline build and its matching profile.

The [receiver](receiver.py) and [offline verifier](verify.py) match the report buffer in [init](init.c). The system and desktop generations reserve 64 KiB for the job snapshots. The eight-service generation retains its 48 KiB bound. Reserve one byte for the terminating NUL and require a complete exit record in every case.

Require nine `initctl list` snapshots. Expect 0, 2, 3, 4, 5, 7, 17, 17 and 0 managed services before startup, after the system bus and GConf, after the session bus, after Xorg, after DSME, after MCE and sensord, after the desktop and load jobs, at replay completion and after shutdown. The history replay only tests abnormal clipboard exits after the UI replay completes normally and the synthetic history writer exits successfully. A kernel process descriptor selects this session's clipboard instance. Never signal processes by name. Media and keyboard use orderly shutdown only. All changes stay in temporary RAM and preserve the retail applications and assets.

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

## Targeted desktop acceptance on 29 December 2026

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

Next, move the theme daemon, sysuid, progress indicator and feedback into `xsession/group-desktop` as their real prerequisites become available. Resolve the M booster startup order before moving applauncherd. Exercise descriptor renewal, compositor restart and keyboard reconnection together. Check activation and restart of dependent clients on both buses before expanding beyond the isolated replays. Retain the default boot and all unexpected exits. The full path to `INIT_DONE`, device lock, first use and charging while off each need separate acceptance.
