# Porting the 6T from a complete PR1.3 baseline

[简体中文](pr13-port-plan.zh-CN.md) · [Phase 1 audit](../ports/fajita/pr13-audit.md) · [Shared system session](layering.md#phase-3--share-the-system-session)

**Goal.** Start from the complete, locked Nokia N9 retail filesystem. Keep original applications, services, plugins, registrations and triggers wherever possible. Record each device-specific exception. Check normal boot, on-demand activation, first use and recovery separately.

**The default RAM desktop uses OverlayFS.** Ordinary offline RAM, daily RAM and the five offline core replays share the [same retail root](../ports/fajita/pr13-layer.md). The builder selects `--pr13-overlay` automatically and can prepare or reuse the private layer. The outer archives carry the bootstrap and device adapters. Original desktop applications and assets stay in the read-only layer. Resident builds and USB Power rehearsals use the same OverlayFS root. Isolated RAM diagnostics keep their own layouts.
- **Filesystem.** By default, `tools/host/retail_layer.py` uses `e2fsprogs` to remove only three optional games (`opt/realgolf2011`, `opt/gof2`, `opt/ea-mobile-nfsshift`, 780,185,999 bytes) from a cloned ext4 image. The goal is to preserve all remaining files and metadata. After [restoring timestamps changed by resizing](../ports/fajita/pr13-layer.md), host checks matched all 49,262 retained paths by mode, UID/GID, size, regular-file contents, symlink target and hard-link grouping. All four ext4 timestamps matched, including on the root directory. Neither image had extended attributes. OverlayFS uses the clone as its read-only lowerdir and a bounded volatile tmpfs as its upperdir (`ports/fajita/retail_layer.h`). Resident `boot_a`/`system_b` partitions remain untouched until a separate layout review.
- **Explicit exclusions (`core/pr13/exclusions.py`).** Each exception records its category, reason and reopening condition. The 59 OverlayFS whiteouts hide 34 of 147 Upstart jobs, 8 of 59 D-Bus `system.d` policies and 17 executable or script paths. On the offline desktop, 62 of the 113 visible retail declarations retain their original bytes and 51 have registered edits. Daily radio changes are listed separately. Game removal is separate.
- **Subtractive D-Bus (`core/pr13/dbus_subtractive.py`).** Retain retail `system.conf`, `session.conf`, `system.d/` and `session.d/`, translating Aegis `creds="..."` policies for standard Linux 7.3.9 `dbus-daemon`, and enforcing explicit safety `<deny>` overrides last in `system-local.conf` (shutdown/reboot/powerup, BME, USB mode switching, SIM lock, package manager and offline radio restrictions).
- **Aegis compatibility (`ports/fajita/aegis_exec/lib.rs`, `ports/fajita/aegis-exec.c`).** A Rust-backed `aegis-exec` shim and an `aegis-session` shim that stores settings in RAM allow unmodified retail Upstart jobs to drop to standard Unix UID/GID (`user`=1000, `pulse`=1002, `root`=0) and execute directly from the OverlayFS root.

The [first review of masked jobs](../ports/fajita/pr13-layer.md#review-of-the-original-55-masked-jobs) restored eight unmodified declarations. Seven check for absent programs. The eighth requires a restore record or lock file before starting the backup program. The second batch restored six more, three unchanged and three with scoped edits for RAM setup, shutdown and clean exits. The third batch restored two configuration jobs, a serial job that exits cleanly without a UART and the system group waiting for the original `BASE_OK`. The fourth batch retains the `BASE_OK` emitted by `rcS` and restores time checks, session settings and the indicator declaration for charging mode only. Of the original 55 masked jobs, 21 are now visible, 11 unchanged and 10 adapted.

[Targeted offline checks on the 6T](../ports/fajita/pr13-layer.md#paired-offline-ram-checks-1-january-2027) recorded desktop readiness in builds 15–24. Builds 1–16 used the first trim, now accepted only for rechecking existing images. Build 17 was the first to use the trim with restored ext4 timestamps. Builds 19 and 20 failed targeted checks. Build 21 verified the 106-job lists, bus ownership, PulseAudio and player stop. Build 22 recorded `first_boot=1` and `boot-complete=1` together for the first time and reached the GLES threshold. The first audit rejected the network group snapshot. Replay of the same report verified the retail start order during `post-start`, the unchanged Bluetooth PID and the inactive controller.

Build 23 lacked a session snapshot. In build 24 the first audit rejected a snapshot showing the ICD2 pre-start script. Replay of the same report verified nine lists of 113 jobs, 36 supervised processes and 14 names per bus. All 21 targeted component checks passed. The legacy capture and three animation checks failed at the time. The [current capture checks](../ports/fajita/pr13-layer.md) follow the original jobs and player lifecycle. Full acceptance remains pending.

**Historical progress before the flip.** The five [Phase 1](../ports/fajita/pr13-audit.md) samples are a historical baseline. Phase 2A compares declarations and first gaps by profile for 108 default keys and 18 targets. The [complete read-only layer](../ports/fajita/pr13-layer.md) from 2B verified mounting the locked retail ext4 on the 6T. The earlier additive `media_pack` and `local_actions` packs closed out with 7 of 108 default keys unresolved (4 missing targets of 18) and remain for isolated Media and Local Actions checks and historical verification.

| Ordinary offline desktop | Default keys with no target (of 108) | Missing targets (of 18) |
|---|---:|---:|
| Phase 1 baseline | 60 | 9 |
| Gallery, audio and playlists | 12 | 6 |
| Contact card and message display added | 7 | 4 |

The [Phase 3](../ports/fajita/upstart.md) retail sequence runs in ordinary offline and daily RAM, new resident candidates and [core replays](../ports/fajita/gles.md#grouped-739-diagnostics). The [paired daily boot](../STATUS.md#daily-ram-boot-on-30-december) reached `INIT_DONE` with a SIM. Later offline Desktop, Interaction and Apps captures recorded both startup signals, session bus activation and shutdown of Mapper and Tracker Store. The first requester and recovery after service failure need separate checks. The [full offline L4 pass](../STATUS.md#configured-replays-on-31-december) on `b63354528ad0` applies only to that candidate. Track installed versions and isolated diagnostics separately.

## How to validate each change

Use [targeted checks](../ports/fajita/gles.md#targeted-acceptance) for incremental porting on the 6T. Trace the retail trigger through the provider to the original client. Pick the smallest [validation level](../ports/fajita/README.md#validation-levels-and-evidence-reuse) covering the change and add every affected path. The initial checks below help find failures early.

| Change | Start with | Evidence needed for the change |
|---|---|---|
| 2A, host-only inventory | L1 tests and matching archives | Positive and missing-dependency cases, per-profile differences and the first broken link |
| 2C, media actions | Three static routes and `--impact media` | Open gallery, audio and playlist from their real callers in an ordinary image. Check cold and warm activation, selected content, queue and return |
| 3, service activation | `--impact session`, `mapper` or `tracker` as applicable | Record the first requester, sole supervisor, bus owner and actual consumers. Test first use, stop and recovery under the affected startup configuration |
| 4, contacts and messages | `--impact local-actions` for the two defaults, `--impact contacts` for the models | Follow synthetic records across the relevant clients and check IDs, updates and return |

**Commit once the affected checks pass.** Record the tested revision, scope, results, reused evidence, failures and remaining checks with “L4 pending”. No separate approval is needed to defer L4 on these commits. Examples of milestones include bringing all three media actions into ordinary images and switching a complete group of session services to retail startup. Freeze all changes since the last full pass together. Run the 22 RAM checks once, including the eight core runs, plus separate Power and affected app and hardware checks. Do not combine results across candidates. Keep the existing L4 rules for global infrastructure changes and uncertain scope.

## Phase 2 · Coverage and capacity

### 2A · Derive differences from the full inventory

1. Use the [audit](../ports/fajita/audit_pr13.py) as input. Index by original path, job, bus and service name, association key and plugin interface. Put shared definitions in `core/pr13/`. Ports declare capabilities, adapters, prerequisites and exceptions. Preserve input locks and [NOTICE](../NOTICE). Generate inventories locally and commit only rules, tests and summaries.
2. For each entry record the file, trigger, provider, consumer, evidence and disposition. Distinguish original, adapted, dormant by condition, deferred, excluded and unclassified. Absence of a crash cannot establish support. Give deferred and excluded items a reason, impact, reopening condition and test. Report unclassified entries and resolve them before release.
3. Derive dependencies from retail declarations. Include ELF, D-Bus, MServiceFw, Telepathy, MIME, Qt/QML, GConf, ContextKit, themes, translations, permissions, links and file times. Remove a target, bus rule, plugin and event individually in negative tests. Require identification of the first broken step. Block new unexplained gaps at merge time.

### 2B · Prototype a read-only filesystem on the host

The [boot image](../ports/fajita/image.py) has a 60,500,000-byte ceiling. The unpacked initramfs must stay below 256 MiB. [Extension](../ports/fajita/hardware.py) transport and unpacked limits are separate. RAM desktop transport allows 144 MiB. The table records phase 1 images with unpacked limits of 320 MiB for ordinary desktops and 324 MiB for combined cellular. The unified daily image adds the exact pinned sizes of setup resources, additional Bluetooth modules and selected language assets to the unpacked budget. Each [resident extent](../ports/fajita/rom.py) allows 640 MiB, including up to 128 MiB for the hardware envelope and 512 MiB for the compressed retail layer. Margins below are bytes. Transport and unpacked margins cannot be added.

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

**Historical decision for the additive batch.** The retail services and applications were already present. Reuse the selection from the read-only experiment and place ten files and one relative link directly at their original paths. This avoids transferring and mounting about 1.08 GB of additional payload per boot. The first media-only Chinese offline boot image was 60,317,696 bytes, only 182,304 below the limit. This decision covers these files alone. Check the tightest boot and extension budgets before choosing a layout for the next group. For the [two local actions](../ports/fajita/pr13-audit.md#local-number-and-message-id), the ordinary offline desktop adds four original files (2,615 bytes). Daily already includes the Messaging service and adds three (2,479 bytes). The command-line client is confined to the two diagnostic cases.

## Phase 3 · Restore retail startup

1. **Trace events first.** Reconstruct `group-system`, `group-dbus`, `group-dsme`, `group-mce`, `group-x` and X-session dependencies on the host. Resolve dynamic shell commands, environment and runlevels. Follow `XSESSION_DEFAULT_STARTING` through `INIT_DONE`. Track first run, device lock, no SIM and dormant conditions separately. Distinguish the first missing prerequisite from downstream timeouts.
2. **Evaluate retail Upstart.** In an isolated ARM test system, evaluate retail `/sbin/init` as that system's PID 1. Check `initctl`, libnih, the system bus, session identity and child reaping. Identify real board readiness events for retail conditions. Preserve 6T preflight and exit paths. Never fabricate readiness. Trace missing Xomap, SGX and Nokia service interfaces individually. If retail init cannot run, document the exact failing call and keep the current PID 1 path available for rollback.
3. **Transfer supervision in groups.** Check buses, GConf, DSME, MCE and sensors before Xorg, compositor, Home, keyboard, feedback and background jobs. Verify startup, on-demand activation, stop, abnormal exit and respawn limits per group. Each process has one supervisor and each bus name the expected owner. Remove the corresponding manual start before handoff. Isolate retail reboot, storage and hardware operations before testing.

The [6T network group](../ports/fajita/upstart.md#from-device_lock_done-to-networks_started) preserves the retail `DEVICE_LOCK_DONE → group-networks → NETWORKS_STARTED` chain. Check BlueZ controller power independently of ICD2 connectivity. The [first-use experiment](../ports/fajita/upstart.md#from-networks_started-to-network_apps_started) runs the original checker before the keyboard and Home. A fresh user awaits the wizard. A configured RAM session follows `MSTARTUP_DONE → group-nw-apps → NETWORK_APPS_STARTED`. Check each application independently. The [desktop handoff](../ports/fajita/upstart.md#from-network_apps_started-to-base_boot_done) follows the operator and connection dialog events through Cherry and the swipe tutorial. Only the original `BASE_BOOT_DONE` join releases the launcher on ordinary RAM desktops. The [final group](../ports/fajita/upstart.md#from-base_boot_done-to-init_done) runs the original loader on the empty retail apps directory. Require its exit result, `EXT_APPS_STARTED`, the level 2 system signal, `INIT_DONE` and the RAM boot counter.

## Phase 4 · Restore complete user flows

**1 January 2027 · Two local defaults.** On the paired 6T, source `035f4d8e170b` reached `INIT_DONE` with the configured offline session. The retail client opened a saved contact from a synthetic `tel:` string and selected an unread message by its Tracker event ID. Both apps reused their prestarted processes. The original Inbox button committed the read. The same Messaging process sent `groupsUpdatedFull`, the subscribed model changed from one unread to zero and Tracker confirmed the event. All nine frames and both Home returns passed. No dialing, sending or personal data was involved.

Check the [remaining action routes](../ports/fajita/pr13-audit.md#local-number-and-message-id) against their actual callers. The search chooser needs its provider descriptors. The video keys need a separate player and protocol plugins. The local result does not establish email, vCard handling, all URI schemes, service recovery or full L4 acceptance.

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
