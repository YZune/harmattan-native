# Offline desktop on the OnePlus 6T

[简体中文](desktop.zh-CN.md) · [Build and pairing](README.md) · [Settings and screen lock](retail-ui.md) · [Hardware](hardware.md)

Use `--organiser --retail-ui` with the offline hardware build on a paired OnePlus 6T. Data lives in RAM. Restarting clears contacts, notes, calendar entries, favorites, wallpaper choices and settings. Use test data and keep copies elsewhere. Interactive builds send no screenshots over USB.

## Using Home

- **Unlock and navigate** by swiping inward from any edge across a third of the view. Swipe horizontally on Home to move between applications, open tasks and Events. A task card resumes its window. Two local Events cards open 6T Controls and Gallery. Refresh has no external service.
- **Switch directly from an app** by dragging up about one icon row from the bottom and holding still for 350 ms. Lift your finger, then tap Contacts, Gallery, Calculator or Notes in Home's [quick launch bar](quick_launch.h). Tap outside to dismiss. The four shortcuts point to offline apps. The bar is unavailable on the lock screen and when the keyboard owns the initial touch.
- **Return or close** by starting at an edge of the application. Swipe in from either side across a third of the width or up from the bottom across a third of the content height to return to Home. A vertical gesture can start in the black margin. The keyboard keeps touches that start on its own keys. Shorter swipes spring back. Both transitions ease over 150 ms. A new press can interrupt them immediately. Swipe down from the top over a third of the content height to ask the application to close. Home's theme override in `custom.css` reduces the launch timeout from five seconds to 600 ms. The launcher still reuses a running application.
- **Open the status menu** by tapping the clock at the top right. The PR1.3 sysuid components show profiles and media volume. Settings → Sounds and vibrations and 6T Controls share the same volume. Step 0 mutes audio. Steps 1–5 select the playback level. The port adds a brightness slider, a battery gauge and a countdown below them. The countdown uses the display session’s monotonic deadline and updates only while the menu is visible. The same five brightness levels appear in Settings. While an indexed track plays or is paused, the [Music row](menu-player.h) below the countdown shows the track title and the previous, play or pause, and next buttons. The menu queries the original MAFW renderer only while visible. Opening the menu cannot start playback. Selecting a sound profile does not establish call or vibration support.
- **Lock or leave** with the Power button. A short press locks the screen or brightens the lock. Double-tap the standby clock to return to the full lock. To end early, hold Power for about two seconds and release. Keep USB connected through the paired device and A/B return checks. The swipe lock offers no authentication.

## Offline applications

| Entry | Try this | Scope |
|---|---|---|
| Contacts | Tap plus, add a contact, save it, close and reopen | The original UI uses the Qt Mobility memory engine. A [Contacts-only adapter](contacts-memory.cpp) saves snapshots to this session's private tmpfs, up to 1,024 cards and 4 MiB. Calls, SIM access, group sync and cloud services are unavailable |
| Gallery | Browse 30 original wallpapers, tap to view full screen, swipe between pictures, tap to show the toolbar and select the star | [Tracker](desktop.py) indexes content prepared for the session. Choose a lock background in Settings → Wallpaper |
| Music | Open Songs, choose Nokia tune, pause and resume | The original player and GStreamer use the same five PR1.3 ringtone files as 6T Controls. The local index groups them as Nokia N9. No streaming, downloads or media import |
| User Guide | Open the quick guide, select a chapter and scroll through illustrated instructions | The manual describes the N9 hardware. Video files, web links and external tutorial services are unavailable |
| Calculator, Clock, Calendar | Calculate a result, return to Home and reopen. Check the local clock. Tap plus in Calendar, enter a title and save the event | Uses host UTC and Shanghai time. Home selects the original icon for the date. Calendar skips online setup. Alarm wakeup is unverified |
| Notes | Save and reopen text. Swipe quickly from the keyboard edge to switch between English and Simplified Chinese Pinyin | Start a side swipe above the keyboard to return to Home |
| Settings, 6T Controls | Choose a wallpaper, adjust the display timeout, check the session countdown and preview tones | See [supported settings](retail-ui.md). This build has no modem, network, camera, persistent storage or suspend |

## Shortening the development cycle

1. Prepare the [hardware inputs](hardware.md) and use the current [sdk_headers.py](sdk_headers.py) to extract headers into a new directory. Reuse the SDK, PR1.3 filesystem and package cache. Build into a new directory each time.
2. Follow the [Settings and lock guide](retail-ui.md) to build and check the original files and shader. Optionally add `--parallel-xz` to build a single XZ stream in 24 MiB blocks with up to eight workers using the host `xz` command. It retains the ARM filter, 8 MiB dictionary and CRC32. The [kernel decoder](https://raw.githubusercontent.com/torvalds/linux/v6.16/lib/xz/xz_dec_stream.c) processes successive blocks. This option changes the digest and usually adds a little size. If the command is unavailable, host memory is limited or the image exceeds 60,500,000 bytes, rebuild in a fresh directory without that option. The default build has no xz command dependency.
3. For a verified offline image and an authorized boot, run the paired boot command directly. The standalone `--check-phone` command is optional. The `--boot` path already checks model, pairing, image, battery and slot state. After return, use `verify.py --rootfs … --check-shader --capture … --require-hardware` to check the whole session. Stop on unexpected device state.

Each image check decompresses the archive once. The verifier uses that same archive for manifest comparison, canonical repacking and independent cpio listing. Before transfer the launcher rechecks the base image and reads back the exact temporary copy with the session clock. Host tests and screenshot replays are development tools. Interactive boots do not require running them first.

The builder groups [read-only filesystem queries](retail.py) and [ELF inspections](toolchain.py). It matches the output sections to the requested commands and paths in order. An unfamiliar output format triggers individual queries. Each executable and plugin still has its own dependency and symbol checks. No results carry over to the next build. To reproduce an image for a host-side comparison, supply its original `--run-id` and compression options in a fresh output directory. Keep that copy off the phone.

## Isolated replays and performance

Choose one build flag per replay. Follow the [isolated UI test](retail-ui.md) using the corresponding flag below in place of `--ui-check`. Use Chinese, 150 seconds, a fresh output directory and a separate private profile. All three profiles use the boolean `ui_check=true` and the same authorized launch options `--boot --ui-check-once`. The request is recorded before transfer. Only use these builds without personal data. A real contact stops replay.

| Build flag | Readbacks | Checks |
|---|---:|---|
| [`--ui-check`](ui_check.h) | 40 | Original Settings, main volume 1 → 2 → 1, wallpaper, standby, three lock and resume cycles |
| [`--desktop-check`](desktop_check.h) | 40 | Status menu, saving a contact across a process restart, browsing and starring pictures, scrolling an illustrated guide, three task cards and Events |
| [`--apps-check`](apps_check.h) | 40 | Calculator 2 + 3, bottom swipe and fast resume, quick launch from Clock to Notes, Pinyin input for 你好, month view, four task cards, both Events actions, muted Music playback, pause and resume through the menu |

The [media index](desktop.py) inserts only the chosen wallpaper and sound records into Tracker. The local service answers the file miner’s status query only after that transaction succeeds. A [Music-only adapter](playlist.cpp) gives the active queue a name from a pool of 16 exact D-Bus entries. No file system scan or network access is needed.

The Music replay mutes through the status menu before selecting a song. It checks the original app, the renderer, the track, progression of the seek bar, the pause button change, the hidden, paused and playing states in the menu, and non-silent PCM blocks before attenuation. It records counters only. A pass cannot establish how the speaker sounds.

Each measurement runs from the first completed write of a changed frame through the last. Submissions per second are `(frames - 1) × 1,000,000 / span_us`. P95 is the 95th percentile of intervals rounded up to milliseconds, with 100 representing 100 ms or longer. Captures and idle waits are outside these intervals. The lock drag lasts 0.9 seconds and the Home pan reverses over 3.2 seconds. The desktop replay pans after opening three apps. The apps replay pans before opening any. Account for this difference in background load.

[Timing counters](frame_time.h) cover X11 source reads, scaling, framebuffer writes and readbacks. Reading back the whole framebuffer on every frame dominated the old path. The updated bridge alternates 16 and 17 ms intervals during activity and waits on XDamage and input while idle. The [hardware guide](hardware.md) details the full comparisons. Native execution and fixed gestures cannot establish physical visibility, touch, key operation or audible playback.

The [session launcher](session.h) checks the allowed CPU mask and the kernel's capacity data once for the three display tasks. If the 6T's four higher-capacity cores are available, it assigns the Home, Xvfb and xbridge main threads to that cluster. Missing topology data or an unsupported affinity request leaves normal scheduling in place. There are no frequency, voltage or thermal overrides. In two interleaved runs with three background apps, the six samples per configuration averaged 56.83 submissions/s on the default scheduler and 59.93 with all three tasks on the faster cluster. These figures describe this handset and workload. Power consumption was not measured.

### Measurements on 13 December 2026

One paired 6T completed all three Chinese replays with 40 verified framebuffer captures each. All returned to fastboot with unchanged A/B state. The baseline used the previous presentation path with timing added. Compare the first two rows for the same Home gesture after returning from Settings.

| Gesture and session | Changed frames | Writes/s | P95 | Intervals over 25 ms |
|---|---:|---:|---:|---:|
| Home after Settings, previous path | 48 | 15.48 | 70 ms | 47 / 47 |
| Home after Settings, updated path | 185 | 60.06 | 19 ms | 0 / 184 |
| Home with Contacts, Gallery and User Guide open | 184 | 59.66 | 19 ms | 1 / 183 |
| Home before opening apps | 184 | 59.70 | 19 ms | 2 / 183 |
| Lock drag, previous Settings replay | 14 | 15.89 | 68 ms | 13 / 13 |
| Lock drag, updated Settings replay | 53 | 60.21 | 19 ms | 0 / 52 |

On the earlier Home pan, full readbacks took an average of 54.36 ms per changed frame. The updated run kept full comparisons outside that pan. Each of the three updated runs used Adreno scaling with no CPU fallback. Short measurement windows can exceed 60 completed writes per second. The panel mode remained 60 Hz. These numbers cannot show how many distinct frames were visible.
