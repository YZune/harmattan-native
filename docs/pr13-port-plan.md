# Porting the 6T from a complete PR1.3 baseline

[简体中文](pr13-port-plan.zh-CN.md) · [Phase 1 audit](../ports/fajita/pr13-audit.md) · [Shared system session](layering.md#phase-3--share-the-system-session)

**Goal.** Use the locked Nokia N9 retail filesystem as the complete inventory. Inherit applications, services, plugins, registrations and triggers by default. Account for every deviation per device. Validate boot, on-demand, first-use and recovery paths separately. Phase 1 completed the offline inventory. The [phase 2 experiments](../ports/fajita/pr13-layer.md) cover read-only transport and three media actions. [Phase 3](../ports/fajita/upstart.md) runs retail Upstart in an isolated RAM session. It now supervises the startup animation and 29 long-running services including `ohmd`, `fifo-to-initctl`, `timed`, `policy-cfd` and `qmkeyd`. Feedback adds immvibed, ngfd and mfeedbackd. Retail `celluid` and `devicelockd` prestart and respond to their session bus launch calls after `VIDEO_END` and `PIN_CODE_DONE`. Offline verification ends this branch at `DEVICE_LOCK_DONE`. Retail `group-hal` starts `csd` and `sscd`. The replay checks offline state and the Qt interface of `liblockui.so`. These offline replays keep the modem and network group off. A separate online RAM build supplies live 6T samples to retail SIM1, SSC and CSNet before Cell UI launches. It checks controlled registration loss, recovery and the original status bar. Next, trace the network group after device lock and verify ownership of its services. The code-entry screen still needs a separate check. Gallery checks track process exits and name ownership from before the first default lookup. The original `GROUP_DESKTOP_DONE` event releases the load queue. A separate diagnostic exercises input method recovery and the `mcompositor-restarted` path with Xorg and Home still running. Another restarts four services individually and checks OHM on both buses and delivery to the three existing sysuid key subscriptions after `qmkeyd` restarts. Full boot, X server recovery and physical volume buttons still need separate checks. Build defaults and installed systems are unchanged.

## Phase 2 · Coverage and capacity

### 2A · Derive differences from the full inventory

1. Use the [audit](../ports/fajita/audit_pr13.py) as input. Index by original path, job, bus and service name, association key and plugin interface. Put shared definitions in `core/pr13/`. Ports declare capabilities, adapters, prerequisites and exceptions. Preserve input locks and [NOTICE](../NOTICE). Generate inventories locally and commit only rules, tests and summaries.
2. For each entry record the file, trigger, provider, consumer, evidence and disposition. Distinguish original, adapted, dormant by condition, deferred, excluded and unclassified. Absence of a crash cannot establish support. Give deferred and excluded items a reason, impact, reopening condition and test. Report unclassified entries and resolve them before release.
3. Derive dependencies from retail declarations. Include ELF, D-Bus, MServiceFw, Telepathy, MIME, Qt/QML, GConf, ContextKit, themes, translations, permissions, links and file times. Remove a target, bus rule, plugin and event individually in negative tests. Require identification of the first broken step. Block new unexplained gaps at merge time.

### 2B · Prototype a read-only filesystem on the host

The [boot image](../ports/fajita/image.py) has a 60,500,000-byte ceiling. The unpacked initramfs must stay below 256 MiB. [Extension](../ports/fajita/hardware.py) transport and unpacked limits are separate. RAM desktop transport allows 144 MiB. The unpacked limits are 320 MiB for a normal desktop and 324 MiB for combined cellular. The [resident format](../ports/fajita/rom.py) keeps two 128 MiB banks with a 4 KiB header in each. Margins below are bytes. Transport and unpacked margins cannot be added.

| Sample | Boot image | Boot margin | Wire size | Raw extension | Raw margin |
|---|---:|---:|---:|---:|---:|
| `daily` | 59,404,288 | 1,095,712 | 142,231,390 | 338,218,381 | 1,520,243 |
| `wifi` | 58,499,072 | 2,000,928 | 138,352,315 | 329,171,615 | 6,372,705 |
| `wifi-zh` | 60,276,736 | 223,264 | 139,557,459 | 332,395,793 | 3,148,527 |
| `offline` | 59,416,576 | 1,083,424 | 103,145,867 | 263,922,998 | 71,621,322 |
| `resident` | 59,711,488 | 788,512 | 114,752,096 | 333,637,585 | 1,906,735 |

Retail regular files occupy about 1.62 GiB by inode. Three directories under `/opt` for Real Golf, Galaxy on Fire 2 and Need for Speed total 780,185,999 bytes by path. Keep them in the inventory. Separate boot-critical files from large optional data, preserving origin and restorable destination paths. Account for optional packages and their registrations explicitly.

Prototype read-only layers and volatile writable directories in managed scratch, with the read-only ext4 as reference. Measure compressed size, transfer time, peak memory and first access for core services, apps, languages and optional data. Check actual 7.3.9 filesystem support, users and groups, links, timestamps and first-run writes. Test `defaults.list`, `mimeinfo.cache` and Tracker with original readers. Advertise a capability only after its inputs are ready. Advance only with a verifiable, reversible layout within budget that preserves the old package. Partition or persistent storage changes require separate review and authorization.

### 2C · Exercise three media handlers

Start with Gallery, audio and playlists. Keep the original applications and icons intact. Trace `galleryserviceaction.desktop`, `musicsuiteinterface.desktop` and `musicsuiteplaylistinterface.desktop` through the XML, service plugins, `libcontentaction`, `mservicemapper`, activation descriptors and launcher. Inspect the actual selection made by the original client before enabling additional plugins.

**Static criterion.** Restore all three targets and actual dependencies with the retail association tables unchanged. With only this batch, unresolved default keys should fall from 60 to 12 and missing targets from nine to six. This measures lookup only. Then test cold activation and reuse of a running process, unique bus owner, foreground window, selected item, play order, return to Home and reopen. Preserve wrong-handler, blank-view and wrong-queue failures.

## Phase 3 · Restore retail startup

1. **Trace events first.** Reconstruct `group-system`, `group-dbus`, `group-dsme`, `group-mce`, `group-x` and X-session dependencies on the host. Resolve dynamic shell commands, environment and runlevels. Follow `XSESSION_DEFAULT_STARTING` through `INIT_DONE`. Track first run, device lock, no SIM and dormant conditions separately. Distinguish the first missing prerequisite from downstream timeouts.
2. **Evaluate retail Upstart.** In an isolated ARM test system, evaluate retail `/sbin/init` as that system's PID 1. Check `initctl`, libnih, the system bus, session identity and child reaping. Identify real board readiness events for retail conditions. Preserve 6T preflight and exit paths. Never fabricate readiness. Trace missing Xomap, SGX and Nokia service interfaces individually. If retail init cannot run, document the exact failing call and keep the current PID 1 path available for rollback.
3. **Transfer supervision in groups.** Check buses, GConf, DSME, MCE and sensors before Xorg, compositor, Home, keyboard, feedback and background jobs. Verify startup, on-demand activation, stop, abnormal exit and respawn limits per group. Each process has one supervisor and each bus name the expected owner. Remove the corresponding manual start before handoff. Isolate retail reboot, storage and hardware operations before testing.

The [6T network experiment](../ports/fajita/upstart.md#from-device_lock_done-to-networks_started) preserves the retail `DEVICE_LOCK_DONE → group-networks → NETWORKS_STARTED` chain. Verify BlueZ controller power and ICD2 idle state separately. The [first-use experiment](../ports/fajita/upstart.md#from-networks_started-to-network_apps_started) runs the original checker before the keyboard and Home. A fresh user awaits the wizard. A configured test session follows `MSTARTUP_DONE → group-nw-apps → NETWORK_APPS_STARTED`. Check each application independently. The [desktop handoff](../ports/fajita/upstart.md#from-network_apps_started-to-base_boot_done) follows the operator and connection dialog events through Cherry and the swipe tutorial. Only the original `BASE_BOOT_DONE` join releases the launcher in setup profiles. The [final group](../ports/fajita/upstart.md#from-base_boot_done-to-init_done) runs the original loader on the empty retail apps directory. Require its exit result, `EXT_APPS_STARTED`, the level 2 system signal, `INIT_DONE` and the RAM boot counter.

## Phase 4 · Restore complete user flows

| Batch | Initial trace | Evidence |
|---|---|---|
| Local contacts and messages | Numbers, email, vCard, `showmessage`, contactsd plugins and CommHistory | Synthetic contact and message IDs, rename, read changes and return. No real dialing or sending |
| Time and reminders | timed, Voland, reminderservice, MCE alarm, tones and icons | Creation, expiry, lock-screen reminder, snooze, cancel, time-zone change and standby wake |
| Session lifecycle | applifed, mdecorator, Tracker, clipboard and Settings plugins | Window ownership, decorations, cross-app copy, cold search, reopen and recovery |
| Setup and identity | mstartup, devicelockd, Aegis, signond, accounts and QMF | Reproducible first-run conditions, permission denials, offline account state and local mail storage |
| Board and external services | N9 hardware, telephony, WLAN, positioning, cloud and stores | Distinguish low-level interface, original client, local behavior and authorized end-to-end evidence |

## Phase 5 · Review exceptions and switch over

Prefer Rust drivers and user-space hardware adapters. Inventory membership must never auto-enable board-specific operations, diagnostics, restore, wipes, partition writes, radios or charging control. Scope exclusions to the smallest evidenced incompatibility. Preserve local features and mark unknown remote availability as pending. Track unclassified entries, unresolved targets, unmet events, duplicate owners, respawns, memory, boot time and standby cost separately.

Keep one desktop definition. Compare offline first, then freeze the candidate and use the [validation levels](../ports/fajita/README.md#validation-levels-and-evidence-reuse). For a session switch require L4 with the [full 7.3.9 checklist](../ports/fajita/gles.md#grouped-739-diagnostics), four consecutive Desktop passes, separate Power rehearsal and affected app and hardware checks. Confirm original mcompositor, Nokia Swipe, pixels, intermediate frames, timing, human visibility and touch. On a critical regression return to the previous build with the same acceptance criteria and retain failure evidence. This plan does not authorize device use or resident installation.
