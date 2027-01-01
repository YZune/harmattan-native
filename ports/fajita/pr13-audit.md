# OnePlus 6T and Nokia N9 PR1.3 inventory

[简体中文](pr13-audit.zh-CN.md) · [Porting plan](../../docs/pr13-port-plan.md) · [Original services](services.md) · [Host audit](audit_pr13.py)

**RAM audit.** For an offline, daily or core replay [OverlayFS build](pr13-layer.md), compare the locked filesystem with the guest view before transient runtime mounts. The audit subtracts the recorded game directories, checks the packaged whiteouts against [the registry](../../core/pr13/exclusions.py) and applies `pr13-board/`. In `coverage-<profile>.tsv` each path is retained from retail, pruned, masked, overridden or added. `effective-jobs.tsv` reads the resulting `/etc/init`. Additive images use `etc/board-jobs`. Record each mapping once in the merged tree even when a board client also reads that file from the lower layer.

Check `overlay-job-gaps.tsv` for missing mandatory paths, lost event sources and starts of absent jobs. The first required gap per consumer appears in `summary.json` under `overlay_coverage`. Optional starts, alternatives and load-launcher attempts are separate. A literal in the supervisor may indicate a board event source. Confirm emission and service ownership on the phone. D-Bus include files and wildcard declarations give static evidence only.

For the retail session bus, check the daemon arguments, both file descriptors, shutdown trigger and original post-start publication sequence. The static signal check covers direct rules in the main configuration. A matching declaration stays unobserved until the runtime evidence identifies the sender and consumer. The previous injected signal observer is absent from the retail job tree.

The five samples below are historical. Compare setup states, service overrides in `activation-overrides.tsv`, association changes in `association-changes.tsv` and missing keys per profile in `summary.json`.

Compare each default key and its target. A media projection must resolve the approved keys without losing or remapping unrelated entries. Previously missing targets can become available independently. Keep the historical totals as observations. For each exception record the retail trigger, board condition, provider, consumer, reason, affected profiles, review condition and positive and negative checks.

To gate a change, add `--baseline before` to a run with `--image before="$BEFORE" --image after="$AFTER"`. Choose a comparable verified reference. The audit records resolved and new missing targets, removals and additions by key in `defaults-delta.tsv`. A new gap fails the command after it saves the reports, even when the total stays the same. Without a baseline the inventory can also compare deliberately different profiles.

When comparing a core replay with the ordinary offline desktop from the same tree, add `--same-startup` to the baseline command. It also rejects differences in supervisor, setup branch, radio profile, board jobs and helpers, prestart settings, bus activation files and both bus policies. Inspect `startup-delta.tsv` before treating two builds as equivalent. For intentionally different configurations, omit `--same-startup` to keep those differences informational. Check runtime ownership separately.

### From default actions to providers

[Retail declarations](../../core/pr13/action_routes.py) give the expected routes for 108 distinct keys and 18 targets. Even for a missing entry, `action-routes.tsv` lists the method, explicit service, XML interface and plugin, session bus candidates, programs, `first_gap` and all `gaps` by profile. A method prefix may differ from the bus name. For example, Calendar has two bus candidates and only Calendar declares the matching XML interface. Candidates alone cannot identify the actual receiver.

`projected` covers recognized declarations, file bytes, session policy, mode bits for 1000:1000 with no supplementary groups and direct ELF libraries in the standard directories. A missing input gives `gap`. Inspect `retail_unresolved` for an absent original, an unrecognized command or ambiguous candidates. With no other gap these give `unresolved`. Directory access, ACLs, dynamic loading, runtime mounts and application choices require separate evidence.

With `--baseline`, a previously projected route that becomes missing or unresolved appears in `summary.json` under `action_regressions` and fails the comparison. Images with `pr13_media=true` must pass all three media routes including original associations, clients, playlist extractor, libmagic data and relative link. Add `--require-media` to extend this to all images except the baseline, including the read-only experiment.

**[Offline overlay builds 15 and 16](pr13-layer.md).** Both retained 67/67 application `.desktop` files and 125/125 session and 15/15 system bus `.service` declarations. All 108 default keys in `defaults.list` and 159 candidate keys in `mimeinfo.cache` kept their mappings. All 18 default targets and 34 candidate targets were present.

Of the 18 default routes, 3 passed the static checks (`projected`). For 14 (`unresolved`), the retail session bus wildcard `own="*"` falls outside the checker's explicit ownership rules. The one `gap`, `showmessage`, retains the Telepathy declarations and lacks the older offline profile's narrow allowlist. The overlay explicitly denies `MessagingIf.sendSMS`. This inventory cannot establish runtime dispatch, UI behavior or message delivery. Both `--capture` rechecks failed. Their `observations` record individual findings only and do not grant acceptance.

**Ordinary offline image after the first media batch.** Twelve targets passed the static checks. Six targets covering twelve keys remain. Group them by the evidence needed next.

| Target | Keys | Findings beyond the missing entry and next check |
|---|---:|---|
| opencontactcardforphonenumber | 4 | Contacts provider present. Check a synthetic number, reuse and return for each trigger without dialing or sending |
| showmessage | 1 | The same messaging-ui program needs activation and ownership for `com.nokia.Messaging`. Check `MessagingIf.showMessage` with a local message ID |
| videosheetplayerinterface | 4 | The separate VideoSheetPlayer executable and its in-process renderer need their own checks |
| morpheus and ovistoreclient | 2 | Both programs missing. Store also lacks activation and ownership. Separate local behavior and remote availability |
| web-search-generic | 1 | Missing desktop entry. PR1.3 chooses the declared browser service before considering Exec |

### Local number and message ID

Read the [retail declarations](../../core/pr13/local_actions.py) alongside `mime_keys`, `app_service`, `rule` and `clients` in `action-routes.tsv`. Builds marked `pr13_local_actions=true` must pass both routes. Use `--require-local-actions` to cover every build except the named baseline. Five default keys and nine candidate MIME keys point to these two entries. Two WTAI keys, instant messages and MMS appear only among the candidates.

| Retail action | Client route | Evidence to distinguish |
|---|---|---|
| `opencontactcardforphonenumber` | `lca-tool --string` recognizes a synthetic number. The Contacts XML points to `ContactsInterface.openContactCardForPhoneNumber` | Match the standby Contacts owner, service owner and card window. Check the unique synthetic record and rendered content |
| `showmessage` | `lca-tool --tracker` identifies a synthetic incoming SMS by `message:<id>` and requests `MessagingIf.showMessage` | Verify the unread event ID first. Match the application name, service name, window and sender of the precise `groupsUpdatedFull` or `groupsUpdated` group update. Independently read back the same event as read |

[Packaging](local_actions.py) retains both hidden entries and the complete `highlight1.xml`. The latter also declares email, HTTP, FTP, feed, SIP and Ovi Music highlights. Track untested types separately. The existing files include `tracker1.xml` and the Contacts plugin. Offline images also need the retail `com.nokia.messaging.service`. Daily images already include it and retain their existing bus rules. Both names can start messaging-ui. Only `com.nokia.Messaging` declares `MessagingIf`. The offline session restricts calls on that interface to `showMessage` at `/` and permits the lowercase `ping` at `/` that applifed sends without an interface. The retail bus also applies an interface deny to calls with no interface. Keep `MApplicationIf` and the daily policy intact. No SMS Telepathy client, system bus send permissions or radio grants are added.

**Lookup and activation.** In the first paired diagnostic a bare number opened the stock temporary card for an unknown contact. The retail Contacts method checks the prefix before starting a phone-number lookup. Pass a fixed synthetic `tel:` string to `--string` and require the exact default before triggering it. Do not dispatch a URI. Restoring the second service descriptor also restores the priority-two Messaging prestart in `nokia.conf`. Match both aliases to the same process before and after the handoff. Record any extra dispatch separately.

**1 January 2027 · Two more targets.** With source `035f4d8e170b`, 14 of 18 targets passed the static checks. Seven default keys still lack four targets. The Chinese offline, daily RAM and daily resident USB rehearsal builds were 60,321,792, 59,789,312 and 59,928,576 bytes respectively. All three passed the original-file checks with no changed default keys or lost routes. The offline image has only 178,208 bytes of boot headroom. Measure the compressed image and extension before enabling another group.

The paired offline replay opened the two-message conversation by unread event ID. An earlier diagnostic confirmed the event could still be unread while that page was visible. The retail Inbox button calls `GroupModel::markAsReadGroup`. The replay uses the History button coordinates and timing, checks the updated inbox, matches the notification to the prestarted process and reads the same event back from Tracker before cleanup. Daily and resident checks in this batch were host-only.

**Web search.** The five original search entries declare `com.nokia.browser` and an Exec command naming `/usr/bin/browser`, absent even from the retail filesystem. For an explicit service with no method, retail libcontentaction selects the service first and uses `MApplicationIf.launch` at `/org/maemo/m`. The audit retains `desktop_exec` but checks the active service command, which launches grob. The browser excludes the generic entry from its engine list. A useful offline test needs the other four original provider entries (Baidu, Bing, Google and Yandex) and their icons. Stop at the chooser. No provider request has been tested.

**Video links.** All four RTSP and MMS stream keys select the same hidden direct command through invoker. Its desktop file, videosheetplayer and stylesheet total 187,237 uncompressed bytes. The 24 direct library dependencies are already packaged. Check launcher admission, the application name `com.nokia.maemo.videosheetplayer` and its `mafw_in_process_gst_renderer` before enabling it. A local AVI defaults to Video Suite. The sample currently lacks the MMS source and ASF demuxer (173,220 bytes together). Candidate RTSP/RTP plugins and libraries add about 608 KB before compression. These are partial dependency lists. Test string and scheme classification separately from stream playback.

### Startup signals and session activation

Read `handoffs.tsv` or `summary.json` → `handoffs` by image and setup branch. `--require-handoffs` requires all four rows to be `projected` for every image except the named baseline. This checks the files in the image. A `gap` lists the failed checks. `legacy` records the former launcher, `partial-upstart` a session without the setup chain and `isolated` a diagnostic without Upstart. Keep these profiles separate. `--same-startup` also compares the old binary markers.

| Item | Static checks | Example retail client input |
|---|---|---|
| `session_started` | `xsession/dbus` publishes after writing the session address | `timed` |
| `runlevel_switch_done` | `xsession` emits the USER session event, then sends runlevel 2 as an integer | DSME `state.so` |
| `Mapper` | `com.nokia.MServiceFw` activates `mservicemapper` on the session bus. Check exit at bus shutdown | `libcontentaction.so.0` |
| `TrackerStore` | `org.freedesktop.Tracker1` activates `tracker-store`. `stopped xsession` triggers `xsession/tracker-stop` and `tracker-control -t` | `tracker-miner-fs` |

The audit checks the original declarations, projected commands, one publisher per signal, the observer before session bus startup, root-only signal permissions, unique session service names, ownership rules and executable bytes. `client_input` names the expected retail file. A missing or changed client adds a gap. Its presence cannot establish that the client used the service or received a signal. `manual` lists the old signal names in `screen-service`, old launcher log paths in PID 1 or matching board commands. PID 1 also uses the executable paths to identify processes, so those strings alone carry no launch evidence.

For an offline recheck, add `--capture after="$AFTER/status"` to the baseline comparison. Each capture must match one image label. The audit rechecks the manifest, applicable one-use ticket, clock-stamped boot request, returned A/B state and [hardware verification](verify.py). It saves the report before failing on missing files (`missing`), rejected evidence (`rejected`) or a failed recheck (`failed`). Omit `--capture` for static work. A verified historical capture can still have `runtime=unobserved`. Only the new receipts can show `published`, an idle Mapper, an owner at the ready check (`ready`) or first seen later (`later`), process exit, both Desktop lookups (`resolved`) and the Tracker stop result (`stop`). These checks cannot establish which application made the first request or replace device acceptance.

### Earlier measurements

**31 December 2026, verified Chinese builds.** The offline desktop, the five configured core replays and an archived USB Power rehearsal each had 9,832 verified original inputs and 98 job files. All six comparisons with the desktop matched the startup files and profile, default targets and association mappings. Of the 147 retail jobs, 3 matched byte for byte, 70 had adapted files and 74 had no same-name file. The remaining 25 files were board additions. The daily RAM sample also included `xsession/wlancond`. Its separate Mission Control override changed the activation command. The service count must come from runtime evidence. A previous offline desktop with the same 60 unresolved default keys differed in six startup files. The isolated media sample resolved the approved 48 keys, leaving 12. Opening content still requires a client test.

**2026-12-29 · Phase 1, offline.** Cross-application actions are the first priority. Gallery and Music are present, yet three hidden media handlers account for 48 default association keys with missing targets. The main system change is the transfer of startup from Upstart to the 6T PID 1. Restoring jobs requires their event sources, permissions, data directories and process ownership.

## Samples and evidence

The source is the 4 GiB ext4 from the [PR1.3 retail firmware](../../docs/guest-inputs.md), checked against `retail_rootfs` in the [6T lock](inputs.json). The walk covers every directory entry except the root itself. For each of five Linux 7.3.9 desktop builds, [verify.py](verify.py) checked the boot image, extension, all declared original inputs and embedded shaders. The comparison reads the boot archive and every extension record in `/etc/hardware.list`, preserving case. No guest program ran.

The build snapshot is `ed77247` with the SMS changes at the time, frozen at Git tree `57c4ea452fba`. We reused an existing `daily` and built the four controls offline from the same tree. A separate pre-SMS archive with the same settings passed the `ed77247` verifier. Its 9,319 original inputs differ from `daily` by exactly `Messaging.client`, `com.nokia.messaging.service` and `org.freedesktop.Telepathy.Client.Messaging.service`. Device adapters also changed. The earlier archive is outside the five-way comparison.

| Sample | Language and build settings | Boot + extension records | Verified inputs → distinct retail paths | Retail ELF files |
|---|---|---:|---:|---:|
| `daily` | English, WLAN + cellular RAM, 300 s | 5,842 + 6,196 | 9,322 → 9,321 | 745 |
| `wifi` | English, WLAN RAM, 600 s | 5,795 + 6,184 | 9,298 → 9,297 | 733 |
| `wifi-zh` | Chinese, WLAN RAM, 600 s | 5,800 + 6,526 | 9,641 → 9,640 | 734 |
| `offline` | Chinese, radio-free RAM, 1,800 s | 5,651 + 6,499 | 9,556 → 9,555 | 692 |
| `resident` | Chinese, USB rehearsal package for resident WLAN, 600 s | 5,802 + 6,527 | 9,641 → 9,640 | 734 |

Durations are build settings. No phone was connected, rehearsed, installed or measured. `resident` identifies a build only. It says nothing about the installed OS or live connectivity. “Selected” counts paths recorded in `sources` and verified byte for byte. “Same path” checks destination names. Neither measures service execution, user interaction or effective privileges. Dedicated probes, optional camera, Mac pairing and persistent MyDocs are outside this sample.

## Files, packages and dynamic dependencies

There are 51,885 retail paths and 50,984 distinct inodes. The tree contains 47,494 regular file paths, 2,672 directories, 1,665 symlinks and 54 device nodes. Regular files total 1,748,256,172 bytes by path and 1,744,018,459 bytes by inode. All five builds share 9,213 source paths and together use 9,664. Two destinations for `libODML.so` explain the one-record difference in each row.

| Sample | Same bytes, mode and owners | Mode or owner only | Different bytes | Different type | Missing path | Of which selected elsewhere |
|---|---:|---:|---:|---:|---:|---:|
| `daily` | 4,549 | 4,445 | 361 | 260 | 37,879 | 140 |
| `wifi` | 4,533 | 4,442 | 362 | 252 | 37,905 | 140 |
| `wifi-zh` | 4,874 | 4,444 | 362 | 252 | 37,562 | 140 |
| `offline` | 4,828 | 4,416 | 359 | 243 | 37,648 | 140 |
| `resident` | 4,874 | 4,444 | 362 | 251 | 37,563 | 141 |

The first five counts sum to 47,494 regular retail paths per row. The last column is a subset of missing paths. For example, `/usr/bin/dbus-daemon` moves to `/bin/dbus-daemon`. A link now connects `calendar.desktop` to the copy used for date updates. Of the 361 changed files in `daily`, 344 are under `usr/share/X11`. Others include bus configuration, account files, fonts, MCE, OHM, ContextKit, feedback and time settings. The 1,216 additional paths include directories, aliases and board support. Metadata compares packaged mode, UID and GID only. Timestamps, extended attributes, runtime mounts and subsequent permission changes are outside this comparison.

The 1,069 installed packages come from retail `dpkg/status` and their `.list` ownership records. Counts use existing regular files only. Even a full selection can lack links, installation side effects or a runtime environment. None of the five selects the retail database files under `var/lib/dpkg`.

| Sample | All | Partial | None | No regular files |
|---|---:|---:|---:|---:|
| `daily` | 292 | 226 | 505 | 46 |
| `wifi` | 286 | 220 | 517 | 46 |
| `wifi-zh` / `resident` | 287 | 220 | 516 | 46 |
| `offline` | 276 | 211 | 536 | 46 |

The 2,502 retail ELF paths declare 19,280 `DT_NEEDED` entries with 607 distinct library names. Looking up names and links only in `/lib` and `/usr/lib` leaves 38 unresolved on retail itself, 224 on `daily`, 230 on each WLAN-only build and the resident rehearsal, and 238 on `offline`. **Restricting callers to the retail ELF files selected by each build leaves zero missing names in all five.** This lookup cannot test symbol versions, private search paths, `dlopen`, Qt plugin discovery or IPC.

## Startup and services

These are declarations at the same path, including changed content or type. The 147 original jobs comprise 61 directly under `/etc/init`, 80 under `xsession` and six under `xsession/ui-startup`. Retail `/etc/init/apps` has no `.conf`. Each of `/etc/xdg/autostart` and `/usr/share/autostart` has a Tracker entry absent at that path in the images. The [6T session](xsession.h) starts the miner.

| Declaration | PR1.3 | daily | wifi | wifi-zh | offline | resident |
|---|---:|---:|---:|---:|---:|---:|
| `etc/init/*.conf` | 61 | 0 | 0 | 0 | 0 | 0 |
| `etc/init/xsession/*.conf` | 80 | 16 | 16 | 16 | 16 | 16 |
| `etc/init/xsession/ui-startup/*.conf` | 6 | 0 | 0 | 0 | 0 | 0 |
| D-Bus `system-services` | 15 | 2 | 2 | 2 | 2 | 2 |
| D-Bus `services` | 125 | 48 | 46 | 46 | 46 | 46 |
| `usr/share/applications/*.desktop` | 67 | 31 | 31 | 31 | 31 | 31 |
| `.desktop` (other) | 126 | 81 | 81 | 81 | 80 | 81 |
| MServiceFw XML | 11 | 5 | 5 | 5 | 5 | 5 |
| ContextKit `.context` | 25 | 8 | 7 | 7 | 5 | 7 |
| Telepathy `.client` | 4 | 3 | 1 | 1 | 1 | 1 |
| Telepathy `.manager` | 5 | 1 | 0 | 0 | 0 | 0 |

**Boot order.** Retail `xsession.conf` waits for `started xomap` and `stopped tracker-init`. On `XSESSION_DEFAULT_STARTING`, `group-desktop` schedules 26 entries and emits `DESKTOP_READY` and `GROUP_DESKTOP_DONE`. Then `group-load-launcher` schedules 22 entries according to load. `group-networks` waits for `DEVICE_LOCK_DONE` and `group-nw-apps` for `MSTARTUP_DONE`. The latter includes Mission Control, FeedEngine, sync and mail jobs.

```text
LOAD_LAUNCHER_DONE + DESKTOP_VISIBLE + NETWORK_APPS_STARTED
  → BASE_BOOT_DONE → group-ext-apps → EXT_APPS_STARTED → INIT_DONE
```

A missing event can prevent later jobs from ever starting. There are 71 explicit `respawn` declarations. The [6T PID 1](init.c) and [session code](session.h) manage processes, environment, waits and exits directly. The daily image lacks `/sbin/init`, `/sbin/initctl` and their dependencies `libnih.so.1` and `libnih-dbus.so.1` at the relevant paths. No full Upstart instance runs the 16 retained definitions.

**Group review.** The [buses](message_bus.py), [compositor](compositor_session.h), [animation](startup_session.h), [feedback](feedback.h) and [Home](session.h) have launch paths. [xsession.h](xsession.h) directly starts six `group-load-launcher` members — Tracker, the OHM agent, contactsd, commhistoryd, clipboard and smartsearch. FeedEngine belongs to a different group. [screen-service.c](screen-service.c) calls the retail calendar icon script even though `calendarupdateicon` is absent. Retail `tracker-reindex` checks first-boot and timestamp conditions. `backup-framework` checks restore state. The remaining 16 entries need individual assessment.

**Bus activation.** The system bus retains two activation paths, GConf and SystemInfo. Both files differ. All 48 session activation names in `daily` have explicit `allow own` entries. Eight other retail names have such entries without corresponding session activation files, including Mission Control, Ring, CallUi and Calendar.Splashless. Check the [phone startup path](cellular/phone.rs) for the telephony cases. A literal `allow own` match cannot establish effective permissions, owner identity or activation. The [6T launcher](launcher_policy.h) also filters target programs.

### Review of all 147 jobs

The [audit](audit_pr13.py) requires exactly one review group per retail job and emits `jobs.tsv`. These groups direct investigation. They grant no permission, disable no jobs and make no claim of runtime support.

| Group | Count | What to check |
|---|---:|---|
| session | 29 | PID 1 launches, user, prerequisites, unique owner, exit and recovery |
| events | 28 | Group jobs, runlevels, initial indexing, emitters and blocked transitions |
| platform | 21 | Power, display, input, modem and device nodes. Isolate direct board operations first |
| onboarding | 15 | Separate first run, device code, SIM, tutorial and normal desktop conditions |
| diagnostics | 13 | Keep debug, logging, test mode and diagnostic endpoints separate from daily use |
| maintenance | 12 | Isolate restore, wipe, mount, update, power and restart effects |
| accounts | 9 | Distinguish local message storage, sign-in, sync and remote availability |
| local | 8 | App lifecycle, decoration, positioning, tones, calendar and indexing gaps |
| messaging | 5 | Check SIM, carrier provisioning and push triggers |
| profile | 4 | Compare icd2, conndlgs, wlancond and Mission Control between builds |
| identity | 3 | Identify Aegis, session identity and permission boundaries |

## Cross-application actions and plugins

All five retain the original `defaults.list` and `mimeinfo.cache` contents. The 109 default mappings contain one duplicate `audio/x-amr` line, leaving 108 keys and 18 targets. Nine absent targets account for 60 keys. The 159 cache keys reference 34 targets. Of these, 23 targets are missing and 94 keys have no resolvable listed target. The tables overlap. Counts below refer to default keys only, with `.desktop` omitted.

| Missing entry | Keys | Retail route to test |
|---|---:|---|
| `musicsuiteinterface` | 27 | `MusicSuiteInterface.play` from another application |
| `musicsuiteplaylistinterface` | 6 | `playPlaylist`, track order and queue |
| `galleryserviceaction` | 15 | `GalleryInterface.showMediaInFullScreen` on the selected photo |
| `opencontactcardforphonenumber` | 4 | Contact action for highlighted numbers, `tel`, `callto` and `sms` |
| `showmessage` | 1 | `MessagingIf.showMessage` with a specific local SMS record |
| `videosheetplayerinterface` | 4 | `videosheetplayer` and MMS or RTSP links |
| `morpheus` | 1 | Ovi Music links |
| `ovistoreclient` | 1 | Ovi Store links |
| `web-search-generic` | 1 | System web search dispatch |

Of 67 application entries, 36 are absent and 23 of these specify `NotShowIn=X-MeeGo`. The other 13 cover AP News, three games, Facebook, JoikuSpot, Morpheus, Ovi Store, Skype, TNP UI, Twitter, weather and YouTube. Missing entries do not measure the number of usable apps lost. [Nokia Terminal](services.md) is a separate 6T addition and is excluded from the retail denominator.

Gallery and Music have their executables and D-Bus activation files. Both the GalleryInterface and MusicSuiteService MServiceFw XML descriptors and their plugins are absent. Each plugin has nine direct dependencies with candidates on the daily image's standard paths. Trace whether the actual dispatch uses them. Further gaps include `reminderservice`, `com.nokia.voland.service` and the MCE `libalarm.so` module. Clock launch leaves expiry, lock screen, snooze, dismissal and wake untested.

These are selected regular files by retail subtree, including data and configuration. The WLAN column groups `wifi`, `wifi-zh` and `resident`, which agree for the listed directories.

| Directory | Retail | daily | WLAN | offline |
|---|---:|---:|---:|---:|
| `lib/dsme` | 20 | 5 | 5 | 5 |
| `usr/lib/mce` | 14 | 8 | 8 | 7 |
| `usr/lib/ohm` | 22 | 10 | 10 | 10 |
| `usr/lib/sensord` | 33 | 12 | 12 | 12 |
| `usr/lib/icd2` | 15 | 15 | 14 | 0 |
| `usr/lib/csd` | 13 | 0 | 0 | 0 |
| `usr/lib/telepathy` | 9 | 2 | 0 | 0 |
| `usr/lib/mission-control-plugins.0` | 4 | 1 | 0 | 0 |
| `usr/lib/contactsd-1.0` | 6 | 3 | 3 | 3 |
| `usr/lib/qmf` | 6 | 5 | 5 | 5 |
| `usr/lib/AccountSetup` | 26 | 26 | 26 | 26 |
| `usr/lib/qt4/plugins` | 77 | 17 | 17 | 16 |
| `usr/lib/qt4/imports` | 597 | 319 | 319 | 319 |
| `usr/lib/duicontrolpanel/applets` | 49 | 13 | 13 | 12 |
| `usr/lib/meegotouch/applicationextensions` | 14 | 10 | 10 | 10 |
| `usr/lib/maemo-meegotouch-services` | 22 | 10 | 10 | 10 |
| `usr/lib/gstreamer-0.10` | 126 | 42 | 42 | 42 |
| `usr/lib/pulse-0.9.19` | 58 | 28 | 28 | 28 |
| `usr/lib/tracker-0.10/extract-modules` | 20 | 8 | 8 | 8 |
| `usr/lib/xorg/modules` | 22 | 4 | 4 | 4 |

**Controls.** Chinese WLAN adds 343 source paths to English WLAN — 278 help files, 63 translations, one font and one input engine. Chinese WLAN and the resident rehearsal have identical retail source sets with 85 more paths than the Chinese offline build. English `daily` adds 24 to English WLAN, including call, Ring, messaging and connection components. Launch conditions can still differ for identical files.

**Known exceptions.** Retail CSD expects Nokia ISI. The 6T has a [cellular adapter](cellular/lib.rs). The [battery interface](bme-socket.h) reads the 6T gauge. N9 charging control must stay isolated. The original mcompositor and Nokia Swipe run over the [Adreno adaptation](mcompositor.md). The [mail investigation](services.md) records an unresolved symbol in the QMF Exchange plugin. Full AccountSetup file coverage cannot establish remote sign-in. These cases require distinct board, ABI, client and service evidence.

## Reproducing the comparison offline

From the repository root use Python 3.12+, debugfs, llvm-readelf, cpio and the [desktop verification tools](README.md). Set `ROOTFS` to the locked ext4 and `DAILY` and related variables to local build directories with `manifest.json`, `boot.img` and the full extension. Keep one or more `--image` arguments. Labels name columns only. Use the verifier matching each build. Output goes to a new private directory. Investigate revision and input mismatches if an older build fails verification.

```sh
umask 077
mkdir -p artifacts
D="$(mktemp -d "$PWD/artifacts/pr13-audit.XXXXXXXX")"
python3.12 -B ports/fajita/audit_pr13.py --rootfs "$ROOTFS" \
  --image "daily=$DAILY" --image "wifi=$WIFI" --image "wifi-zh=$WIFI_ZH" \
  --image "offline=$OFFLINE" --image "resident=$RESIDENT_REHEARSAL" --out "$D/report"
python3.12 -B -m unittest discover -s ports/fajita/tests -p test_audit_pr13.py
```

| Output | Use |
|---|---|
| `summary.json` | Written last. Includes profile settings, retail digest, totals and missing association targets |
| `files.tsv`, `packed.tsv` | Look up retail inode, digest, permissions, ownership, link, packages, per-image state and relocated copies. Reverse lookup by destination |
| `effective-jobs.tsv`, `activation-overrides.tsv` | Compare the retail declarations with the packaged board jobs and the two possible activation overrides |
| `handoffs.tsv` | Four rows per image with the startup trigger, provider, expected client, policy, shutdown, gaps and separate capture evidence |
| `association-changes.tsv` | Original and packaged targets of each modified key |
| `defaults-delta.tsv`, `startup-delta.tsv` | Per-image differences from the selected baseline. Generated only with `--baseline` |
| `packages.tsv`, `directories.tsv` | Selected regular files by package or directory. Directory rows count immediate files. Add descendants for subtree totals |
| `jobs.tsv`, `programs.tsv` | Job review group, literal events, starts, respawn and absolute program references. Blanks can reflect dynamic scripts, indirect commands, relocation or absence |
| `components.tsv`, `activation.tsv` | 546 retail descriptors and 140 activation names. Columns separate service paths from explicit `allow own` rules |
| `actions.tsv`, `needed.tsv` | Default and alternative action targets, direct library names by ELF caller and providers on standard paths |

Paths are relative to the guest root. `same`, `metadata`, `changed`, `type`, `absent` and `added` distinguish equality, metadata alone, content change, type change, absence and additions. `device` compares node types only, without device numbers. A path absent on both sides has a blank cell. Job scanning does not interpret shell code. Program references are limited to literal absolute executable paths found on retail. Runtime owners, asynchronous events, panel visibility and touch require separate validation. Keep inputs, manifests and generated inventories local.
