# Restoring PR1.3 Upstart on the OnePlus 6T

[简体中文](upstart.zh-CN.md) · [Porting plan](../../docs/pr13-port-plan.md) · [Retail services](services.md)

## Trace the original events

Run from the repository root. Set `ROOTFS` to the locked N9 retail ext4 and `PRIVATE` to a private evidence directory. The output directory must be new. The tool checks the volume digest and [phase 1 inventory](pr13-audit.md) without executing retail scripts.

```sh
python3.12 -B ports/fajita/upstart.py --rootfs "$ROOTFS" --out "$PRIVATE/graph"
```

`jobs.tsv` records the SHA-256, review group, variables and role of all 147 jobs. `edges.tsv` contains 370 static references from job conditions, commands, runlevels, load lists and two helper scripts. It keeps condition expressions intact and distinguishes direct calls, possible variable expansions and runtime enumeration. Branch decisions and readiness still require runtime evidence. The experiment projects eight services and four group or session jobs. The other 135 carry the label `excluded` only for this Upstart projection. Check outer launches and on-demand activation separately.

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

## First handoff

This is an explicit offline 7.3.9 RAM replay. Ordinary desktop, installed and other board paths retain their existing startup.

1. The outer 6T PID 1 owns power, USB, volatile filesystems, hardware, deadlines and bootloader return. After the system bus passes `ListNames`, it creates private PID, mount and UTS namespaces. The original ARM32 `/sbin/init` runs as inner PID 1. Each of `initctl`, libnih, libnih-dbus and `load-launcher.sh` is checked against its retail source. Both original D-Bus daemons remain outside so process ID queries can see both sets of clients. The desktop and services share the offline network namespace to preserve SmartSearch's abstract Unix socket.
2. The [builder](upstart.py) projects 12 adapted jobs and eight applicable mandatory checks into a read-only guest `/etc/init` and `/etc/init.conf`. The retail volume remains unchanged. Keep job names, stop conditions, priority, normal exits and `respawn limit 3 300`. Omit the device reboot directive on failure. The 6T launches fixed job and program pairs, clears supplementary groups and switches to UID/GID 1000. Aegis sessions and authorization remain separate work.
3. `initctl emit runlevel RUNLEVEL=2 PREVLEVEL=N` triggers `group-dbus`, which starts GConf through retail `start`. The outer supervisor then starts the session bus and desktop. After Home launches, the board event `fajita-home-started` starts an `xsession` job representing this session's lifetime. Its `started` event releases two groups. The retail load script starts the file miner, OHM session agent, contactsd, commhistoryd, clipboard and SmartSearch in order. Only the offline FeedEngine runs from the network applications group. This mode removes the corresponding direct launches and child reaping.
4. The [Rust supervisor](upstart/lib.rs) checks parentage, PID translations and unique ownership. The [C bindings](upstart.h) handle namespaces, mounts, processes, descriptors and system calls. Host verification cross-checks `initctl list`, programs, modules, identities, bus names and the existing UI acceptance checks. At teardown `stop xsession` triggers the session jobs' original stop conditions and `core_shutdown` stops GConf. All jobs must return to the waiting state.

## Build and verify

Use the [paired 6T workflow](README.md) with one of these option sets on the offline 7.3.9 Chinese desktop build. Use a new directory per experiment. Media needs the [phase 2 read-only payload](pr13-layer.md).

| Purpose | Options |
| --- | --- |
| Local contacts, communications history and fault recovery | `--offline --replay-739 history --pr13-upstart` |
| Gallery, audio and playlist | `--offline --replay-739 media --pr13-layer "$PRIVATE/retail.z" --pr13-upstart` |

Check the source and image with `verify.py "$RUN" --rootfs "$ROOTFS" --check-shader`. Use a fresh private per-image profile with the same model, USB identity and expected slots. Pin the new image and hardware digests. Set both `ui_check` and `upstart` to true and include `pr13_sha256` for media. Run paired preflight and boot once with `--ui-check-once`. After return add `--capture "$RUN/status" --require-hardware --probe history` or the matching `--probe media` to the verification command. Check the paired return and both slots separately. To use the default path, choose the retained ordinary offline build and its matching profile.

Require job lists before startup, at system readiness, at session readiness, at the end of the replay and after shutdown. The history replay only tests abnormal clipboard exits after the UI replay completes normally and the synthetic history writer exits successfully. A kernel process descriptor selects this session's clipboard instance. Never signal processes by name. Media uses orderly shutdown only. All changes stay in temporary RAM and preserve the retail applications and assets.

## Diagnostic evidence

- The first synchronous readiness check delayed the welcome animation by 10,356 ms after Home. Continue polling the original MProgressIndicator while waiting for services. The existing window stays at 6,000 ms inclusive to 8,000 ms exclusive. One run lacked a display match for frame one and remains a failure. Move the slower service observation behind the existing display and process checks and verify again.
- A separate network namespace hid the SmartSearch listener from the desktop. Sharing the offline network namespace restored the listener but the index remained empty. The file miner repeatedly wrote and looked up the applications directory. First-scan and locale markers were still absent at teardown. Keeping a separate restricted `/dev` and sharing just the volatile `/dev/shm` restored both markers and the index. The Tracker backend and original programs remain unchanged. A diagnostic miner log also reported a HAL initialization failure. Full HAL coverage remains unverified.
- Display exit and the end record can arrive in either order. History uses the final Home frame and successful bridge and writer exits to begin the recovery check. Host verification independently requires a successful end record.
- The phase 2 read-only volume arrives after system bus startup. Only media marks the outer `/usr` and `/etc` as shared mounts. The guest receives file binds through one-way propagation. Check each device number, inode, nonempty file and read-only flag. Guest job and device mounts cannot propagate back.

## Targeted 6T acceptance on 29 December 2026

Both final images matched independent `--compare-with` rebuilds and passed original-file, shader and hardware capture checks in `verify.py`. Retail Upstart managed eight services in each run. All 12 jobs returned to waiting on shutdown. Both had zero reported kernel errors and returned automatically with both A/B slots unchanged.

| Replay | Boot bytes | Welcome after Home launch | Readbacks | Return time |
| --- | ---: | ---: | ---: | ---: |
| Communications history | 59,600,896 | 6,041 ms | 22 | 159 s |
| Full volume and media | 59,641,856 | 6,012 ms | 15 | 227 s |

- Seventeen history window observations covered contact renames, call history, unread and read transitions, conversation updates and cleanup. All records were synthetic. No calls or messages were sent. Clipboard obtained fresh PIDs on three successive restarts, remained stopped on the fourth abnormal exit and started again through retail `initctl start`.
- The full volume mounted read-only in 80,924 ms. The service side confirmed all 11 identical read-only binds. One Gallery process opened two photos. One Music process played a track, both playlist items in order and the track again. All five actions returned to Home by swiping.
- The public host suite ran 963 tests with its three expected private-media skips. All 46 targeted tests with local originals passed. The new verifier also rechecked the phase 2 media capture without Upstart. This automated scope excludes hands-on visibility and touch, full L4 and installed acceptance.

## Next handoff

The existing path still manages both buses, DSME, MCE, sensors, Xorg, compositor, Home, keyboard and feedback. Check on-demand activation and cross-namespace identities on both buses before moving more groups against real device readiness. Retain the default boot and all unexpected exits. The full path to `INIT_DONE`, device lock, first use and charging while off each need separate acceptance.
