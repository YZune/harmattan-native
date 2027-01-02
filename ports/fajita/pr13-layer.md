# Carrying the complete PR1.3 filesystem in OnePlus 6T RAM

[简体中文](pr13-layer.zh-CN.md) · [Phase 1 audit](pr13-audit.md) · [Porting plan](../../docs/pr13-port-plan.md)

## Subtractive OverlayFS RAM root (`--pr13-overlay`)

The [offline desktop](README.md#offline-build), [daily RAM desktop](hardware.md#daily-ram-wi-fi) and offline [core replays](gles.md#grouped-739-diagnostics) use this root automatically. The core scripts are Motion, Interaction, Settings, Apps and Desktop. `--pr13-overlay` can still assert this selection. Use `--offline` for a radio-free panel. A regular daily build uses the radio bundle and its own paired profile. The resident desktop and USB Power rehearsal use the same OverlayFS root. The Mac companion and isolated diagnostics have separate RAM builds.

**Reusing a layer.** The builder looks for `--pr13-layer FILE`, `HARMATTAN_PR13_LAYER` and then `PACKAGES/retail.z`, in order. Otherwise it reuses or builds `.harmattan-pr13/retail.z` beside the output directory from the locked `--rootfs`. Set `HARMATTAN_PR13_CACHE` to share a private directory on the output volume. A cold comparison looks beside the reference run. A missing explicit input, incomplete cache or failed check stops the build. The cache shares the sealed file in the image store. Keep it private and never edit the hard link.

**Outer files.** With `pr13_overlay.boot_files=1`, [the bootstrap](overlay_boot.py) copies six original files (2,240,837 bytes) into the initramfs for use before the lower layer is available. These are BusyBox, `ld-linux.so.3`, `libc.so.6`, `libgcc_s.so.1`, `libjpeg.so.62` and `nokia-logo.jpg`. Once the loader verifies and mounts the layer, it binds individual inputs for the remaining board clients from `/run/pr13/lower`. The two Qt checks then run before the session bus starts. The [hardware pack](hardware.py) carries board drivers, firmware and adapters, including the Xvid decoder. The guest desktop and services use the merged tree. Verification checks the outer files and mount table against the locked ext4. Earlier panel images without this marker retain their original checks.

**Music.** In OverlayFS sessions the [session worker](session.h) still supervises `qmafw-dbus-wrapper`. Its child checks PID 1’s merged root, enters it, drops to UID 1000 and runs the original renderer there. The renderer reads its QMAFW, Qt and GStreamer plugins from the guest. The [board bindings](upstart.py) expose `libfajita-media.so` and the decoder under `/usr/lib/fajita-mpi`. Apps indexes the original `/usr/share/sounds/ring-tones/` URLs. The numbered `/etc/tone*.mp3` names are outer bindings for `/bin/music`. No separate Music pack is built for this layout. [Apps](apps_replay.py) checks the renderer’s root and process identity, advancing playback, decoded PCM and the muted PulseAudio stream.

**Paired evidence.** Verify `boot.img`, `hardware.gz` and `retail.z` before pinning all three digests in the private profile. Use `pr13_sha256` for the layer and `upstart="networks"`. Each one-use session writes to `BUILD/status`. The receiver checks the transfer, read-only mount and merge before the guest bus starts. `verify.py --capture` checks the retail job snapshots, supervised owners, FIFO, `CELL_WAIT`, display, audio and player exit. The retail player has six texture uploads and reaches `NULL` before the stop request. Earlier additive launches keep their own `CELL`, timing and texture checks. Core actions wait for the guest’s `INIT_DONE`. These checks do not establish the sender of the animation signal, physical visibility, human touch, audio quality or L4 acceptance.

`pr13_layer.py` defaults to removing the three [optional game directories](../../core/pr13/exclusions.py) from a private clone of the locked ext4. Use `--full` to retain all 4 GiB. Reserve 9.25 GiB while trimming, including 1.25 GiB for the retained payload. Keep the generated `.z.json` with the trimmed input. Both staging and verification check the decoded image against an independent digest. If the result differs, use e2fsprogs 1.47.4 or rebuild with `--full`.

**First trim, 1 January 2027 (historical).** The earlier `debugfs unlink` left allocated game files for automatic repair to reconnect in `lost+found`. Using `debugfs rm`, read-only `e2fsck -f -n` checks around resizing and a sparse `e2image -ra` copy produced two identical 345-page images (1,447,034,880 bytes, 461,138,718 bytes in transit). Only the three game directories and their contents were removed, totaling 2,623 paths. The initial comparison covered mode, UID, GID, size, regular-file contents, symlink targets and hard-link groups. A later check found that `resize2fs -M` changed `ctime` on 21,175 retained paths and `mtime` on 1,465. Both also changed on the root directory.

**Timestamp repair, host checks.** The packer matches paths and hard-link groups before restoring timestamps on the resized clone. Two independent runs produced identical descriptors and payloads (345 pages, 461,141,368 bytes in transit). All 49,262 retained paths matched the original on the checks above. The raw and extra fields for `atime`, `mtime`, `ctime` and `crtime` matched on every retained path and the root. Neither filesystem contained inline or external extended attributes. New builds require the repaired trim (`3a5cac89f1a5`) or `--full`. Use the same packing command below with a fresh output path. The old trim (`a4b3a7928028`) remains valid only for rechecking existing images.

The Rust page loader (`retail_layer/lib.rs`) accepts any `1..=1024` 4 MiB page count. With `--pr13-overlay` (requiring `overlay.ko` exported by `build_linux739.py --overlay` or `--overlay-module PATH`), `load-pack` mounts the read-only loop ext4 at `/run/pr13/lower`, mounts `/pr13-board` (translated D-Bus policies, `aegis-exec` and `aegis-session` shims, and OverlayFS character `0/0` whiteouts generated from `/etc/pr13.whiteouts`), overlays a bounded 512 MiB volatile tmpfs upperdir at `/run/pr13/merged`, verifies every masked path returns `ENOENT` and `defaults.list` is readable, and emits `PR13 overlay=1 pages=... whiteouts=... merged=1 ...`. Inside `up_child()`, PR1.3 `/sbin/init --verbose` enters `/run/pr13/merged` via `chroot`.

The offline D-Bus projection keeps the retail activation directories, system bus account (`messagebus`) and authentication. Of 77 original configuration files, 43 policy files need Aegis or Unix ownership changes. The adapter retains the original denials and grants only supported exceptions to the Unix accounts used by their callers. With both main configurations and two mandatory local policies loaded last, D-Bus accounts for 47 of the 105 projected files. The account projection keeps all 39 user and 67 group records, locks password login and maps only the desktop and PulseAudio identities to the board IDs.

### Paired offline RAM checks, 1 January 2027

**Build 16 (`11204a557f70`) first combined an early wait record, uninterrupted startup PCM and verified feedback wakeup ownership.** The worker recorded the wait at 84,271 ms, before the unchanged 91,404 ms deadline. The first PCM drain contained 104,448 frames with `gaps=0 interrupted=0`. The `FeedbackWakeup` plugin mapped into the supervised `meegofeedbackd` process under UID and GID 1000. No vibration was requested.

Build 14 missed the wait deadline by 2,580 ms. Build 15 (`44ba43b3971d`) first reported `MODE desktop=ready` after the worker began recording the wait during an earlier poll. Builds 15 and 16 completed 120-second offline panel sessions with status 0, recording 223 and 221 updates respectively. The original `mcompositor` loaded Nokia Swipe. First use and offline HAL passed. ICD2 held four names while disconnected. BlueZ had no adapters. No radio was enabled.

For builds 15 and 16 the [targeted audit](audit_pr13.py) verified 36 supervised processes in both PID namespaces and 14 service names on each bus. Each session yielded nine lists of 92 jobs. In each final list 68 were `start/running`, 45 with a main PID. The 39 jobs with main processes in both the session and final lists kept their PIDs. At shutdown all jobs reached `stop/waiting`, the session cleared and Mapper and TrackerStore exited.

**Acceptance remains open.** The [compositor check](compositor.py) requires at least 10 observed swaps. The last sample was `swaps=10` in build 15 and `swaps=3` in build 16. Build 16 falls short of the evidence threshold. The sample cannot establish the total frame count. Build 15 reported `interrupted=1` and lacked a wakeup module observation.

The frozen `verify.py --capture` rejected both reports at the missing legacy `CELL` record. Separate [player checks](startup_audio.py) also found three differences from the old requirements. Exit took 26,131 and 26,077 ms against a 17,500 ms limit. Both runs reported six textures against the required three and logged `MPI stop` after the transition to `NULL`, where the check requires it before that transition.

The Tracker stop job's exit code, `boot-complete` and startup signal source remain unverified. At 0 lux the light probe lacked a Qt timestamp and exited with code 7. The [offline panel](verify.py) requires an empty `frames.json`. No screenshots or manual touches were recorded. Visibility, listening, online networking and L4 remain untested.

Builds 1–16 mounted the first 345-page trim read-only, verified 80 whiteouts and returned with A/B state unchanged. All 130 recorded lists matched the job inventory. Builds 1–14 failed the targeted session audit.

**First paired run with restored timestamps, build 17 (`c381bbc7b5a0`).** The repaired layer mounted in 38,112 ms with 80 whiteouts. The 120-second offline panel reached `MODE desktop=ready` and ended with status 0 and 224 updates. A/B state stayed unchanged. The original compositor loaded Nokia Swipe and met the 10-swap threshold. The startup movie played 101 frames in 4,125 ms. The first PCM drain covered 102,400 frames with `gaps=0 interrupted=0`. First use, offline HAL and disconnected networking passed.

All nine lists contained 92 jobs. The final list had 68 running, 45 with a main PID. All 39 persistent PIDs matched and every job stopped. The first [job audit](audit_pr13.py) returned `wrong overlay observation order`. The [340 ms panel poll](panel_report.h) can collect `END status=0` before PID 1 reaps the bridge (`EXIT bridge=0`, build 17) or after synchronous shutdown (`VIEWER_EXIT=finished`, builds 15 and 16). No poll runs between those markers. With that ordering corrected, offline replay of the same report verified 36 supervised processes in both PID namespaces, 14 names on each bus and feedback wakeup ownership.

The frozen `verify.py --capture` still rejected the report because it lacked the `CELL` record. The old player checks still failed on exit time (26,134 ms), six textures and stop order. The 0 lux probe again exited with code 7. No screenshots or manual touches were recorded. Full acceptance remains pending.

#### Earlier findings and retained board changes

| Area | Source fingerprints in test order | Evidence |
| --- | --- | --- |
| GConf | `d458137533ec`, `3d10b89381be`, `ecf5bb61b296` | Writes failed and retail BusyBox lacked the proposed `stat -c`. After the board handed the five existing database entries to the session user in RAM, Chinese and locale writes succeeded. Date and Pinyin settings read back correctly. |
| SystemInfo | `ecf5bb61b296`, `91b045d892e5` | `GetConfigValue` failed with `Spawn.PermissionsInvalid`. The [dispatcher](../../core/pr13/exclusions.py) runs only the original `com.nokia.SystemInfo` as the session user and passes other requests to the retail helper. The service declaration and method policies are unchanged. The model and ContextKit battery checks passed. |
| CSD | `c727de378ac3`, `3cf6a740820b`, `8388c5d7892e` | CSD wrote its PID but lacked the SIM bus name. The assertion in `dbus_connection_unregister_object_path` fits a failed GPRS initialization without kernel `AF_PHONET`. Only `ENABLE` in `/etc/default/csd-gprs` was set to 0. The other plugin defaults stayed intact and the SIM owner check passed. |
| MCE | `8388c5d7892e`, `7b9c19331cd0` | The radio state read back as 0. The board applied its offline defaults and handed the empty `/var/lib/mce` to the original plugin in RAM. The plugin retained responsibility for its state files and reported 1 with only the master switch enabled. |
| TouchSense | `4a75c7fc6deb`, `ca78900296c0` | The missing `/component/product` key blocked FIFO creation. The [job](../../core/pr13/overlay_jobs.py) now checks the existing RM-696 parameter link. The FIFO and feedback backend ownership checks passed without requesting vibration. |
| Player | `efceb114f9b5`, `03dc9012d8f8` | The [OHM exception](../../core/pr13/exclusions.py) allows `user` to call only `org.maemo.resource.client.grant` on `/org/maemo/resource/client0` for the resource callback. The player loaded XImage, Xvid, MP3 and PulseAudio modules and reached end of stream. The FIFO reader loaded retail libc. |
| ICD2 | `41e532685277`, `14c84e93e1b2` | The [only new permission](../../core/pr13/exclusions.py) transferred ownership of `org.freedesktop.NetworkManager` from root to the plugin's user. Build 14 first confirmed that the same process held this name and `com.nokia.icd`, `com.nokia.icd2` and `com.nokia.icd2.context`, with none on the session bus. |

The desktop also needs two OHM grants for the original sysuid volume bar and status menu. In the locked PR1.3 libraries, the GLib counter used by MProgressIndicator starts at zero in `libresource-glib.so.0.0.18`. The separate Qt counter in `libresourceqt.so.1.0.0` starts at one. Each sysuid plugin creates a `ScaleButtonResource` set. Both libraries pass the set ID unchanged to `libresource.so.0.0.18`, which appends it to `/org/maemo/resource/client`. The [desktop policy](../../core/pr13/dbus_subtractive.py) permits the `grant` method on exactly `client0`, `client1` and `client2`. Earlier panel images retain the single player callback.

### Review of the original 55 masked jobs

The [registry](../../core/pr13/exclusions.py) initially hid 55 of 147 jobs. Four batches restored 21 of those declarations. In the current overlay 11 retain their original bytes and 10 have registered edits. Across all 113 visible declarations, 62 are unchanged and 51 adapted. Upstart evaluates each job’s conditions. A job can stay idle, exit or run without a main process.

| Restored unchanged in the first batch | What the original job does |
|---|---|
| `klogd`, `syslogd`, `ssh`, `rich-core-dumps` | Each tests for a missing daemon or helper. The image also lacks the existing log that would trigger rotation. The four mandatory checks and both original starts in `group-mce` return. |
| `sim-snitch`, `xsession/crash-reporter-daemon`, `xsession/bugreporter` | The SIM agent stops if absent. The crash job exits normally with 99. The bug job can still read GConf. All three executables are absent. |
| `xsession/backup-framework` | The program exists. It runs only for a restore record or a backup or restore lock. The fresh RAM home contains none. |

[Host checks](pr13_layer.py) reject the seven absent programs in the source or guest bindings.

| Restored in the second batch | Behavior in that batch |
|---|---|
| `aegis`, `no-bme`, `xsession/group-actd-daemons` | Unchanged. The securityfs directory and audit helper are absent. The original fallback emits `BME_OK` when the charger job is missing. Both consumers that could wipe data or enable swap stay masked. The charging group waits for its own mode. |
| `sysconfig-early`, `group-console` | Keep the RAM boot counter and first-boot marker. Skip board mounts and sysctl writes. After successful setup the console group starts the original Tracker preparation and stops on core shutdown. |
| `pvrsrv-watch` | The script exits before any mount or dump when debugfs is absent. Only exit 0 is marked normal to avoid restarting a clean exit. |

| Restored in the third batch | Behavior in that batch |
|---|---|
| `sysconfig-middle`, `sysconfig-late` | Keep the model banner, user directory updates and per-boot `uniq_id`. Only a valid product key allows setting the isolated host name and hosts file. Skip Bluetooth writes, device and FIFO setup, duplicate DSME startup and package updates. |
| `ttyS0` | The guest lacks the serial flag and device. A failed query or absent character device uses the normal exit code 99. No serial login opens. |
| `group-system` | Restored unchanged. In this batch `rcS` is still inactive, so the group waits for the original `BASE_OK`. |

The existing `xsession/init-done` keeps its trigger and boot counter. Only the unavailable N9 release query and CPU governor write are omitted.

| Restored in the fourth batch | Behavior in the offline guest |
|---|---|
| `timeconfig` | Check board-supplied UTC against the original threshold and read back the time zone. Invalid time fails the check. No RTC access or clock setting. |
| `aegis-session` | Keep all six retail clear and set commands. The session helper stores environment settings and resource limits in RAM without granting Nokia kernel privileges. |
| `xsession/act-dead-charging-indicator` | Keep the original program and declaration. Only charging mode can trigger it. The guest lacks the N9 low-power display interface and mode switching stays masked. |

`sysconfig-early` calls the adapted retail `rcS` with its original mode `0740`. After checking the mounts, the script initializes `utmp` and emits the original synchronous `BASE_OK`. The board retains control of devices, kernel settings and networking. This lets `group-system` start `aegis`, `aegis-session` and `timeconfig`. All four stop on core shutdown.

| Still masked (34) | Original behavior and condition for review |
|---|---|
| `aegisfs` | The kernel builds FUSE as a module. The guest lacks `/dev/fuse` and protected credential storage. |
| `bme`, `dsme-thermal` | Control charging or replace thermal settings. The 6T board manages the battery and temperature. |
| `hal`, `udev`, `udevtrigger` | Isolate device discovery and event replay. HAL uses `--retain-privileges` and its default FDI rules launch the BME add-on. |
| `infoserver`, `stserver`, `stserver-normal` | All three require PhoNet first. The [6T kernel configuration](kernel739/fajita.config) disables it. The information server also needs CAL. The self-test server with `-z` exits before the expected `SIGSTOP`. |
| `sgx`, `xsession/extra-modules` | The N9 PowerVR drivers and OMAP modules do not match the 6T. |
| `xsession/mxt-configure` | `mxt_configure.sh` targets I²C device `2-004b`. If the configuration differs, it can write nonvolatile controller settings and reset the controller. |
| `select-usb-module`, `xsession/usb_moded`, `xsession/wl1271-cal` | Change USB gadget modes or calibrate TI WLAN. Preserve paired USB and offline radio isolation. |
| `dnsmasq` | The guest shares the board network namespace. A separate diagnostic checks for `lo` alone. It does not run here or establish that `127.0.0.1` is usable. The original configuration reads five `resolv.conf*` files and accepts upstream servers over D-Bus. |
| `xsession/pkgm-timed-checks`, `xsession/immvbsd` | Review scheduled package cache refreshes and the bridge that accepts UDP discovery and connects to a host. Local haptics use `immvibed`. |
| `group-local-test-mode`, `testserver`, `ttyUSB0`, `rich-core-pattern` | Isolate factory mode and USB serial login. Even without the core dump helper script, a successful certificate check can allow changes to the kernel’s `suid_dumpable`. |
| `check_malf`, `check_wipe`, `flash-check`, `mount-home`, `enable-swap` | The malfunction handler can change USB and reboot. Other paths can wipe, flash, repair partitions or enable swap. Keep storage and recovery outside the guest. |
| `rc-default`, `runlevel-switch`, `boot-watchdog`, `reboot`, `reboot-failsafe`, `shutdown`, `shutdown-failsafe` | Boot-state handling, timeouts and shutdown paths can force a restart or power-off. The outer supervisor controls the paired return. |

**First batch on the paired 6T, build 18 (`3222e8f3e9c6`).** All 348 host tests passed and the image was checked against the locked source. The offline session mounted 345 pages with 72 whiteouts, passed `CORE`, `PACK` and `SESSION_BUS`, and reached `MODE desktop=ready`. Each of nine lists contained 100 jobs. The final list showed 69 jobs in `start/running`, 45 with a main PID. All 39 long-running processes kept their PIDs. Of the eight restored jobs, `rich-core-dumps` was running without a main process and seven were waiting.

The audit verified 36 supervised processes and 14 names on each bus. All 100 jobs stopped and A/B state was unchanged. The legacy `CELL` and MPI checks still failed. Visibility and L4 remain unverified.

**Second batch, build 19 (`dd69791c06eb`), failed.** There were ten lists of 106 jobs. `missing` and `stalled` replaced the usual `session` list. With the first-boot marker present, the desktop group waited five seconds instead of one before releasing the load queue. The observer finished while `tonegend`, item 16, was still waiting. The system bus had no owner for `com.Nokia.Telephony.Tones` (rc 4). The final list confirmed the process only. Desktop readiness and unchanged A/B state could not establish a pass. The next check will preserve the retail timing and align observation with the actual queue.

**Build 20 (`d22990d2357d`) still lacked evidence.** Only a root-owned regular `/var/run/first-boot` in the overlay guest allows up to 80 extra polls at 50 ms for the four-second difference. After correcting the old audit’s rejection of early `group-console`, replay verified nine lists of 106 jobs, 14 names per bus and `tonegend` as the owner of `com.Nokia.Telephony.Tones`. The desktop reported `MODE desktop=ready`, all jobs stopped and A/B state was unchanged. The first 1,024 log reads did not capture `MPI stop`. As in build 16, the last GLES sample was `swaps=3`, below the required 10.

**Build 21 (`a171a57d82c5`).** All 446 host tests passed. With 66 whiteouts, the offline 6T reported `first_boot=1` and `MODE desktop=ready`, but `boot-complete=-1`. Each of nine lists contained 106 jobs. The final list showed 70 running, 45 with a main PID. All 39 persistent PIDs matched. The audit verified 36 supervised processes, 14 names per bus and PulseAudio. All jobs stopped, the phone returned normally and A/B state was unchanged.

The player log recorded 1,005 waveform uploads, 101 movie uploads and `MPI stop=1`. The original compositor loaded Nokia Swipe. Its last GLES sample was `swaps=3`, below the required 10. The legacy `CELL` and MPI criteria remain unmet and `--capture` still rejected the report. Visibility and L4 remain unverified.

**Third batch, build 22 (`1601dfd67c12`).** All 454 host tests and the locked source and image checks passed. The 6T mounted the overlay with 62 whiteouts and reached desktop readiness. For the first time the same run reported `first_boot=1` and `boot-complete=1`. The retail compositor loaded Nokia Swipe and the GLES sample reached `swaps=10`.

All nine lists contained 110 jobs. `sysconfig-middle` and `sysconfig-late` were running from the `system` and `devices` snapshots respectively. `ttyS0` stayed idle and `group-system` awaited `BASE_OK`. The first audit rejected the `session` snapshot during `group-networks` post-start. The original job starts `bluetoothd` before `icd2`, so the former was already running while the latter was waiting. The corrected audit replayed the same report, confirmed the same Bluetooth PID at the final check and no active controller, and verified all nine lists, 36 supervised processes and 14 names on each bus. Of 72 running jobs, 45 had a main PID. All 40 persistent PIDs matched. All jobs stopped and A/B state was unchanged. Legacy `--capture` still failed. L4 was not run.

**Fourth batch, build 23 (`8f30b586b57a`), failed.** All 461 host tests passed. On the 6T, `group-system`, `aegis`, `aegis-session` and `timeconfig` were running from the first snapshot. The charging indicator stayed idle. The overlay had 59 whiteouts. All ten lists contained 113 jobs.

The observer rejected an early `feedengine`. Its PID stayed the same across `missing`, `stalled` and `final`. Without a `session` snapshot, the observer skipped process checks. The bus query returned 0, but bus ownership, PulseAudio client identity, player handoff and feedback could not be fully verified. Separately, the light probe again exited with code 7 at 0 lux with no Qt reading.

The report recorded `boot-complete=1`, desktop readiness and `swaps=10` with Nokia Swipe. The final list had 76 running jobs, 45 with a main PID. All 113 stopped and A/B state was unchanged. Legacy `--capture` still failed. L4 was not run.

**Build 24 (`6a6818583d90`).** All 462 host tests passed and 9,834 files were checked against the retail image. The paired 6T ran offline for 120 seconds with 345 pages and 59 whiteouts. It reported `first_boot=1`, `boot-complete=1`, `MODE desktop=ready` and `swaps=10` with Nokia Swipe. The four system jobs and charging indicator behaved as in build 23. Whether every consumer inherited all five `aegis-session` settings remains unverified.

The device observer allowed concurrent retail jobs to progress and rechecked previously seen service identities at the final snapshot. The initial host audit rejected a `group-networks` snapshot during `post-start`. BlueZ was running, and the `icd2` PID at `start/pre-start` belonged to the script preparing the PID file. Only the later main process identifies the daemon.

The corrected host audit (`79fbcd79dba4`) passed 166 targeted retests. Offline replay of the same report verified nine lists of 113 jobs, 36 supervised processes and 14 names per bus. The final list showed 76 running, 45 with a main PID. All 40 persistent PIDs matched. All jobs stopped and A/B state was unchanged on return. The 21 targeted component checks passed, including sensors, PulseAudio, feedback and the compositor.

Legacy `--capture` still failed for lack of `CELL`. The original animation checks still rejected exit time, texture count and stop order. The Tracker stop code and animation signal remain unverified. No visual, touch or L4 checks were performed.

### Build the offline panel image

```sh
python3.12 -B ports/fajita/pr13_layer.py --rootfs "$ROOTFS" --out "$PRIVATE/retail-trimmed.z"
```

To reuse this specific file, add `--offline --pr13-layer "$PRIVATE/retail-trimmed.z"` to the [6T build](README.md#offline-build). Use the pinned kernel with `--bluetooth --overlay`. The extra module is locked separately beside the unchanged bundle. This path requires configured RAM with no powered radio or controller. Use a new build and one-use profile per session.

The original init reads the merged `/etc/init`. The image omits the synthetic `etc/board-jobs` tree and the selective action packs. Of 147 original jobs, 34 are excluded by the [registry](../../core/pr13/exclusions.py). Of the remaining 113, 62 keep their bytes and 51 have [registered edits](../../core/pr13/overlay_jobs.py). The separate `/etc/init.conf` retains mandatory entries for every unmasked target. The adapter hands hardware access to existing 6T components. Only specific runtime directories and verified board files are bound into the guest.

The session helper checks the address and PID published by the retail bus job before exporting them. It does not emulate the Nokia LSM. The battery status add-on can publish read-only information from the 6T provider. The N9 charging daemon stays masked. Verify against the locked rootfs to reproduce the board files and check each destination. A verified build, a successful mount and a running desktop require separate evidence.

## Earlier read-only experiment and scope

On 2026-12-29 the paired 6T mounted the complete 4 GiB retail ext4 read-only with the pinned Linux 7.3.9 kernel. The original bytes preserve directories, links, ownership, modes, timestamps and extended attributes. The existing 6T PID 1, hardware pack, temporary home and original mcompositor desktop remain in use. The experiment leaves the active root, retail Upstart and device-service startup unchanged. At the time, ordinary desktop builds omitted this payload.

All retail files arrive in the read-only layer. Reviewed bindings determine which paths desktop processes see. Mounting whole directories over the drivers, startup scripts or bus policies would break the current boot prerequisites. Extend coverage by original provider and its related actions, reviewing exceptions and observing actual calls each time.

## Three actions in the ordinary desktop

Before the switch to OverlayFS, offline and daily RAM, resident candidates and configured replays shared these [packaging rules](media_pack.py). Only the isolated Media and Local Actions checks still use these packs. The read-only experiment below uses the same retail declarations and selection. The boot archive contains three hidden entries, two XML files, two MServiceFw plugins, the Tracker playlist extractor, `/etc/magic` and `magic.mgc` at their retail paths, plus the original relative link. The ten files total 1,896,069 bytes. The manifest records `pr13_media=true`. Check paths, modes, original digests and the link target. This avoids transferring the entire filesystem or mounting files at session startup. The boot archive retains its existing ownership and timestamp rules. Use the read-only layer as the full metadata reference.

On its own, `--offline --replay-739 media` takes the configured PR1.3 startup path and requires `INIT_DONE`. Only this check and the isolated media replay below add the 52,904-byte retail `lca-tool` and disposable test playlist. Run content actions as the session user. In addition to the Gallery checks below, match the sole Music launch for the first track to the service owner. Record bus requests, foreground windows and files opened by the player separately. This cannot identify every internal plugin call. See [targeted acceptance](gles.md#targeted-acceptance) and the [route audit](pr13-audit.md).

**Media replay on 1 January 2027.** Source fingerprint `b568c155df16`, Linux 7.3.9. Chinese offline, English offline, Chinese daily RAM and a daily resident USB rehearsal passed the original-file and declaration checks. Missing default keys fell from 60 to 12 and missing targets from nine to six. Boot sizes were 60,317,696, 58,159,104, 59,817,984 and 59,932,672 bytes respectively. Daily and resident checks were host-only. Rechecked the five actions, cold activation and window traces of two earlier isolated captures for comparison only.

The paired offline replay boot image was 60,362,752 bytes. Independent cold comparison and A/B return checks passed. After 36 services and `INIT_DONE`, all five default actions, 15 frames and five swipe returns passed. Gallery reached the foreground in 329,734 and 205,450 microseconds from the two triggers, reusing one process and window. One Music process accepted a single track, a playlist and the same track again. The player opened 1 → 3 → 4 → 1. These results cover the samples and automated readbacks only. Human visibility, touch, listening and other formats remain open. L4 is pending. A separate batch stopped after AppGL with Motion built but never booted.

## Capacity and cost

| Measurement | Result |
|---|---:|
| Retail ext4 length | 4,294,967,296 B |
| Regular files counted once per inode | 1,744,018,459 B |
| Separate USB payload including lengths | 1,075,438,040 B |
| 1,024 records in the boot image | 69,632 B |
| Backing allocation on the 6T | 1,874,329,600 B |
| Boot image / hardware pack in the mount-only run | 59,703,296 / 103,145,867 B |
| Request through mount and first read | 80,869 ms |
| Of which first open and read of 32 bytes from defaults.list | 1,098 µs |
| Host repack and full decode check, wall time / peak process RSS | 27.36 s / 77,725,696 B |

Repacking produced byte-identical output. Phone timing includes USB, decompression, readback and mount. The hardware pack and UI startup run separately. Backing allocation excludes the rest of the system. The mount-only run reached the desktop without interaction. Its three GLES swaps fell below the minimum of ten. Retain this failure and keep full desktop acceptance pending. About 81 extra seconds and 1.75 GiB of backing make this suitable for experiments. Daily and installed layouts stay unchanged.

The following host estimates use each regular inode's first sorted path and zlib level 3 per file. They describe opportunities for splitting the payload. Actual transport uses ext4 pages and was measured as a whole.

| Group | Regular inodes | Original bytes | Compressed per file, bytes |
|---|---:|---:|---:|
| Base and other | 21,769 | 711,131,845 | 311,357,592 |
| Applications and assets | 18,418 | 212,372,819 | 143,454,871 |
| Locale directories | 3,802 | 40,327,796 | 14,002,639 |
| Three large game directories | 2,604 | 780,185,999 | 613,936,720 |

## Build, transport and rollback

The following commands cover the separate read-only media experiment.

1. Use the [locked inputs](../../docs/guest-inputs.md). The variables below refer to the retail ext4, a retained private evidence folder and a new replay build directory. Work from the repository root. Allow the [usual build space](../../docs/build-from-scratch.md) plus at least 1.25 GiB per independent payload.
2. Append `--pr13-layer "$PRIVATE/retail.z"` to the [paired](README.md) offline 7.3.9 desktop build. Add `--pr13-media` explicitly for the historical manual media bindings. Without that switch the ordinary desktop selects OverlayFS. For the isolated replay keep `--pr13-layer` and add `--replay-739 media` to enable bindings and fixtures. Use a fresh folder per build. Keep radios, installed images, recovery, other diagnostics and companion sessions separate.
3. Verify the boot image, hardware pack, layer and original independently. Retain the verified model, pairing, USB identity and A/B expectations. Add `pr13_sha256` with the layer's SHA-256 to the private per-image profile. The automated replay also needs `ui_check` and the single-use `--ui-check-once` request. Perform the paired checks with `status` under the build directory. Stop on any unexpected state, keep all requests, receipts and failures and never reuse a request.
4. Use the last two commands below after normal return to verify the automatic replay and inventory. Omit the media probe for manual builds. Use the previous image and matching profile for an ordinary paired session. The layer, bindings and fixtures disappear at the end of the RAM session. No phone partition writes are required.

```sh
python3.12 -B ports/fajita/pr13_layer.py --full --rootfs "$ROOTFS" --out "$PRIVATE/retail.z"
python3.12 -B ports/fajita/verify.py "$RUN" --rootfs "$ROOTFS" --check-shader \
  --capture "$RUN/status" --require-hardware --probe media
python3.12 -B ports/fajita/audit_pr13.py --rootfs "$ROOTFS" --measure-groups \
  --image media="$RUN" --out "$PRIVATE/media-audit"
```

The [host tool](../../tools/host/retail_layer.py) records compressed and plain digests per 4 MiB page and rechecks the complete original against the input lock. The host sends a sequential stream on a single request. The [Rust loader](retail_layer/lib.rs) checks boot-owned lengths and compressed digests before decoding, verifies plaintext, skips zero blocks and reads back every page, including holes. Only this stage gets a 120-second allowance. The [C interface](retail_layer.h) connects existing USB, kernel digest, zlib and Linux mount calls. A separate 2 GiB tmpfs holds the backing file. The loader attaches a read-only loop device and unlinks the file. The ext4 mount is read-only with device nodes, set-ID bits and journal replay disabled. Each binding requires an absent destination at the original path and a read-only mount check.

## Restore cross-application actions from retail declarations

The [selection rules](../../core/pr13/media_actions.py) read all 108 keys and 18 targets from the original defaults.list. For GalleryInterface and MusicSuiteService they collect the related entries, then check hidden flags, methods, XML interfaces, plugins, activation files and the stock invoker. The desktop entries, icons, defaults.list, mimeinfo.cache, applications and playback engine retain their original contents. The restored actions keep their retail visibility flags.

| Action | Keys | Original method | Evidence required |
|---|---:|---|---|
| galleryserviceaction | 15 | showMediaInFullScreen | Cold and warm Gallery with pixel matches for two different images |
| musicsuiteinterface | 27 | play | Selected title, file opened by the player and repeat launch |
| musicsuiteplaylistinterface | 6 | playPlaylist | Actual M3U parsing, two files opened in order, playback frames and exit |

The static check reduced unresolved default keys from 60 to 12 and missing targets from nine to six with zero changed associations. The remainder covers contact by number, showmessage, videosheetplayerinterface, morpheus, ovistoreclient and web-search-generic. Resolution alone says nothing about codec support. Negative tests cover missing targets, triggers, XML, plugins, bus ownership permissions, consumers, libraries, runtime data and changed association tables.

On a fresh temporary user volume the original lca-tool queries and triggers defaults as UID 1000. Compare the session bus owner, foreground window and actual process for every call. The test neither specifies an alternative application nor invokes a target method directly. The photos and sounds come from existing locked inputs. Before Tracker starts, copy two local tones and a relative M3U into the temporary Music folder without injecting database records. The C replay uses the existing PID 1 and X11 test interfaces to report known files and windows. The host checks ordering and pixels.

**Retained failures.** With absolute file URLs in a test directory, the stock tool selected the right handler but Music reported an unsupported type and closed. Moving to MyDocs and restoring Tracker's original playlist extractor allowed Tracker to identify both MP3s and the M3U. Music still reported a playback error. The third run found the Totem parser library loaded without a call to its asynchronous parsing entry point. The retail Music application first checks the local file with libmagic and takes the playlist branch for a type starting with `text`. The desktop contained the shared library but omitted its retail database reached through `/usr/share/misc/magic.mgc`. This led to checking runtime data and relative symlinks as well as linked libraries.

### Checking coverage

Manual layer builds bind ten read-only files. Automated replay adds the original lca-tool for eleven. Create the database's relative link only after mounting its target. Checks prevent dangling archive links, masking existing files and USB-specified mount destinations. Count the actual desktop sources separately from the complete backing image.

The replay's `coverage-media.tsv` partitions 51,885 original paths into 9,472 existing inputs, 11 bindings, 1,550 other matching desktop paths and 40,852 available only in the private layer. Existing inputs include relocated files. Other matching paths include directories, links and replacements. Inspect the `desktop` and `targets` columns for each path. The 682 selected retail ELF files have no unresolved static shared library dependencies. Cross-check actions, service names and dependencies in `actions.tsv`, `activation.tsv` and `needed.tsv`.

## Device evidence and next steps

The replay kept the same M3U, folder and tones after restoring `/etc/magic`, `/usr/share/file/magic.mgc` and its original relative link. A temporary diagnostic saw the stock Totem parser receive the playlist URL and emit both entries in order. The original QMAFW/GStreamer renderer opened the corresponding files sequentially. Comparing the reopened single track with its cold launch initially failed. The title matched but the control buttons differed after leaving the playlist. The checker now preserves the cold check and pins the full title and controls separately for each subsequent state. The saved capture passed offline rechecking with these distinct references. The initial failure remains on file.

After removing the temporary parser diagnostics, an independent device replay passed on a fresh build. The frozen local Git tree was `ce779939d886` on phase 1 commit `d124679`. Only host tests and documentation changed subsequently. The RSS measurements include earlier hardware pack decompression in the loader process and exclude the complete kernel-backed filesystem.

| Paired RAM replay | Layer stage | First read | Peak loader RSS | Fastboot return | Result |
|---|---:|---:|---:|---:|---|
| Temporary parser diagnostics | 80,663 ms | 894 µs | 358,872 KiB | 226 s | Saved capture passed rechecking |
| Candidate without diagnostics | 80,642 ms | 850 µs | 359,052 KiB | 227 s | Independent device replay passed |

Both runs produced 15 readbacks, five default actions and five swipe returns to Home. The same Gallery process opened the two specified photos. One Music process received the single track, playlist and single track again. The renderer opened files in order 1 → 3 → 4 → 1. Each foreground window matched its bus owner. Checks covered the original mcompositor, Nokia Swipe and hardware counters. Both kernel checks passed and both slots stayed unchanged. The final boot image was 59,559,936 bytes and the hardware pack was 103,145,161 bytes. Removing the cache option changed XZ block boundaries in one comparison. The raw CPIO, kernel and device tree were byte-identical. The mismatch remains on file. With the same compression recipe and a cold cache, `--compare-with` matched the boot image, hardware pack, retail layer and manifest exactly.

**Acceptance scope.** This offline RAM diagnostic leaves L4, human visibility, real touch and listening checks pending. Evidence covers these two photos, local MP3s and the relative M3U. The other formats represented by the 48 resolved keys still need samples. External URLs, network streams and installed images remain untested. The usual 22 replays and independent Power check remain unchanged.

## Distinguish Gallery activation from reuse

The [Upstart replay](upstart.md) with `upstart=cell` or the earlier `upstart=fifo` retains the five actions and all image and timing checks. For the two photos it also checks the following sequence.

1. Before the first `--printdefault`, an ARM32 [observer](bus-check.cpp) subscribes to the bus daemon's public `NameOwnerChanged` signals for `com.nokia.Gallery` and `com.nokia.maemo.meegotouch.GalleryInterface`. Both names must be free. The observer resolves new unique owners without activating an application. It never reads photo content or message bodies from applications.
2. The board records a monotonic timestamp just before each `--triggerdefault`. The [launcher binding](launcher-compat.c) checks the already authenticated invoker. [Rust](gallery.rs) classifies its argument suffix as Gallery service, plain Gallery or unknown. Only numeric observations leave the adapter. The original launcher still reaps its own children. Record normal exits and terminating signals separately.
3. [Verification](pr13_layer.py) joins the cold request to the booster, the two name acquisitions in order, the owner replies, the actual Gallery module and both foreground windows. Require one `-service` dispatch, no loss or transfer of a name and no second activation at the warm open. The listener drains its queue after the second owner reply. Name timestamps measure observed ownership changes. Individual D-Bus method calls are outside the trace.

The older two-dispatch failure has no first-child status. Rechecking it must still fail. Controlled experiments and normal replays are recorded [separately](upstart.md). The trace is confined to the paired offline Upstart media image.

**Next steps.** Derive each batch of providers, entries and related files from the full inventory. Check data dependencies such as libmagic alongside ELF, D-Bus and Tracker. Evaluate loading groups of private-only paths read-only and measure their individual latency and memory. Keep the complete original as the reference and the daily path unchanged. Then follow [phase 3](../../docs/pr13-port-plan.md) for retail events and startup ownership. Leave untested jobs unclassified.
