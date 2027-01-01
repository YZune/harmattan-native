# Offline desktop on the OnePlus 6T

[简体中文](desktop.zh-CN.md) · [Build and pairing](README.md) · [Settings and screen lock](retail-ui.md) · [Hardware](hardware.md)

Use `--mcompositor PREFIX` for the shared desktop. Add `--resident` for an installed candidate, or `--offline` for a radio-free check. Settings and app databases live in RAM. Temporary sessions lose MyDocs on restart. The [resident desktop](resident.md#persistent-mydocs) can retain MyDocs when explicitly configured.

The [PR1.3 compositor](mcompositor.md) loads Nokia Swipe for every desktop session, including the resident target and performance checks.

## Using Home

- **Unlock and navigate** by swiping inward from an edge. Swipe sideways on Home to change pages. Tap a task card to return to its window.
- **Resize task cards** on the open applications page. Pinch two fingers together to see three columns. Spread them apart to return to two columns.
- **Quick launch** by swiping up from the bottom of an app and pausing. Lift and tap Phone, Messaging, Camera or Web. Nokia Swipe controls the hold. Home follows the four original PR1.3 shortcut links.
- **Return or close** by swiping inward from either side or up from the bottom to return Home, or down from the top to request a close. The display bridge forwards edge contacts to the plugin.
- **Open the status menu** by tapping the clock at the top right. Use the original profile and media controls. In the offline trial the Internet and Bluetooth indicators leave the radios off. See [daily RAM](hardware.md#daily-ram-wi-fi) for connectivity. Change brightness in Settings and control playback in Music.
- **Lock or leave** with Power. A short press locks the device. Press again or double-tap the standby clock to reveal the full lock. Swipe inward to unlock. Holding Power on the unlocked desktop starts the original shutdown sequence. A RAM run returns to fastboot after the preview. Keep USB attached through the paired return check.

## Offline applications

| Entry | Try this | Scope |
|---|---|---|
| Contacts | Skip the welcome screen, tap plus, add a contact, save it, close and reopen | The original Qt Contacts Tracker plugin keeps contacts in this session’s private database until reboot. SIM access, sync and cloud services are unavailable |
| Search | Type `Maths` and tap the local Calculator result. After saving a contact, let the phone enter standby for about half a minute, then unlock and search by name | [Original SmartSearch](services.md#local-search) runs in this session. The web search entry remains visible but is unavailable offline |
| Documents | Browse indexed documents in the original Office front page | [Office and Tracker](services.md#office) use the session's MyDocs. Only the dedicated replay supplies a PDF and an ODT file |
| Feeds | Open the stock subscriptions and read local posts | [FeedEngine and Tracker](services.md#feeds) run in this session. The ordinary desktop has no preloaded posts. Downloads are unavailable offline |
| Gallery | Choose how to handle the original face recognition prompt | An ordinary session starts with no personal photos. The 30 stock wallpapers remain available in Settings → Wallpaper |
| Music | Open the library | The initial library is empty. No streaming, downloads or media import |
| Video | Open the video list and play the local sample clip | [Video & TV and Tracker](services.md#video) use the session's MyDocs. Only the dedicated replay supplies a silent Motion JPEG sample |
| Maps | The factory clean desktop first shows the original Nokia Account page; cancelling closes it and leaves Maps' original locked overlay | [Maps and QML modules](services.md#maps) run offline. The privacy notice and usable 3D globe require the isolated `SsoAuthRequired=false` diagnostic preset or a historical online account sign-in unavailable offline; searching, routing and positioning were not exercised |
| Drive | A clean desktop with no `Drive.ini` first shows the original Nokia Account page; cancelling exits Drive and reopening returns the prompt | [Drive and navigation](services.md#drive) run without a GPS fix or map data. The Terms/Privacy and navigation screen require the isolated `ssoDone=true` diagnostic preset or a historical online sign-in unavailable offline; routing and guidance were not exercised |
| Mail | Open the setup screen and continue to the account provider list | [Fenix Mail](services.md#mail) runs offline. No mailbox is created, no message is synchronized or sent, and QMF transfer is not exercised |
| Accounts | Open Accounts, choose Add new account and open a provider setup page | [Accounts and provider setup](services.md#accounts) run as UID 1000. Creating an account, saving credentials and online sign-in were not exercised |
| [Angry Birds Free with Magic](services.md#angry-birds-free-with-magic) | Scroll to the bottom, tap Angry Birds next to User Guide and turn the phone sideways. Select the first level, dismiss the tutorial, pull back and release | The first level works offline. No NFC pairing. Progress stays in RAM |
| User Guide | Open the quick guide, select a chapter and scroll through illustrated instructions | The manual describes the N9 hardware. Video files, web links and external tutorial services are unavailable |
| Calculator, Clock, Calendar | Calculate a result and reopen. Check local time. Skip Calendar setup and save an event | Uses Shanghai time. The original `calendar_update_icon.sh` updates the day icon in a private RAM mount. Alarm wakeup is unverified |
| Notes | Save and reopen text. Swipe quickly from the keyboard edge to switch between English and Simplified Chinese Pinyin | Start a side swipe above the keyboard to return to Home |
| Phone, Messaging, Web | Open the dial pad, message list or browser bookmarks | Offline only. No calls, texts or web access |
| Camera | Check the original location prompt | Standard images retain the missing-device alert. The [rear camera experiment](#rear-camera-experiment) needs a separate offline RAM build |
| Settings | Choose a wallpaper or change the display timeout | See [supported settings](retail-ui.md). No persistent storage or suspend |

Both desktops list 22 applications in PR1.3 order. The launcher scrolls vertically and shows a transient scrollbar for the overflowing row. The only extra icon on the [resident desktop](resident.md) is Power. Events starts empty. The hardware diagnostic runs separately. The original Contacts welcome page may still name the N9. The board publishes its actual model through the product-name cache. The PR1.3 translations are unchanged.

## Rear camera experiment

Add `--camera` to the [offline 7.3.9 kernel build](linux739.md) to export the 16 pinned modules into `$D/k739/camera` alongside `bundle`. The kernel, config and device tree are unchanged. Add `--camera "$D/k739/camera"` to the paired `build.py --offline` desktop command. For the separate camera diagnostic, select `--replay-739 camera` on both build and paired launch and use `--ui-check-once` on launch. Follow the [paired precautions](README.md#physical-device-precautions). Keep this private test separate from resident, WLAN, Apps and grouped replays.

The kernel waits for all three sensors to register. The [Rust adapter](camera/main.rs) only routes the rear IMX519 through CSIPHY0, CSID0 and VFE0 RDI0. It starts capture on demand from the user’s Camera process and releases the device if requests stop. Live preview reads the full sensor in the 2328×1748 RAW10 mode with 2×2 binning. The adapter sends the first frame before it initializes autofocus so lens setup can overlap viewfinder negotiation. At the shutter, Rust stops the stream, releases the DMA buffers and configures every pad for unbinned 4656×3496 RAW10. It converts exposure time between the two line lengths. When the still reaches the adapter, Rust restarts preview while PR1.3 encodes the photo. If live frames have accumulated during negotiation, the worker takes the most recent one. It never drains the still queue this way. The [Rust image processor](camera/pixels.rs) reconstructs RGB at every RGGB site and packs the result as UYVY. Exposure and white balance are approximate. Stock `camera-ui` and `libqcamera` still own the interface, shutter and file handling. A board profile and the [GStreamer adapter](camera/lib.rs) connect the PR1.3 pipeline to the new source and software codecs.

Before showing its original location prompt, Camera asks Qt Mobility for the default positioning source. The PR1.3 Maemo backend can wait ten times for 200 ms if the session bus has no positioning service. The [launcher build](launcher.py) checks the original Qt Location digest and looks for positioningd, a D-Bus service file or a Qt positioning plugin across the whole image, including files sent later. Only when the known backend has no provider does it link the [Rust device query](position.rs) into the existing session adapter. The booster loads this library before dispatch. Any client using it receives Qt’s usual null result immediately. Named sources and permission prompts stay with the original components. This adapter supplies no coordinates.

Only the Camera booster gets `M_USE_SOFTWARE_RENDERING=1` to use the built-in viewfinder on Qt raster. The N9 texture sink needs PowerVR EGL extensions. Its X11 fallback created a separate window over the controls. Seeding automatic scene, ISO, white balance, color and exposure settings in the RAM GConf profile resolves the stock missing-icon blocks. It also moves the shutter glyph two pixels left. The diagnostic checks both the indicators and the shutter. The original **7M** label still refers to the N9 preset. The JPEG is **4656×3496**. The viewfinder and post-capture preview both fill the 848×480 pad with a centered crop. The saved photo retains more of the scene above and below. Rust meters the selected native exposure separately and lifts underexposed midtones by up to 4× in linear light before encoding. Above 4× analogue gain, a linear segment near black limits sensor noise amplification without changing midtones. The small review comes from the same demosaiced pixels as the JPEG input. A flash exposure has its own target and leaves the live exposure unchanged. The binned mode targets the original pad’s 30 fps. Expect a pause for each full-resolution exposure. The diagnostic times startup from the loading of the Camera adapter through the first live buffer at the viewfinder sink. It measures three points before and after each shutter. It records the VFE completion times of selected frames and observes the original wrapper’s `vfsrc` output and the viewfinder sink input. Across the asynchronous queue it matches up to eight live timestamps, counting each once. It excludes repeated still buffers and reports the time from the driver request to the first new live buffer. These measurements do not cover panel presentation. Color accuracy, orientation and focus still need a lit scene.

The Rust source completes interrupted and short transfers at the next byte. It never resends a shutter command. During live preview the driver requeues damaged buffers within a single buffer pool and checks a sudden drop to near black against the next exposure. A covered lens still has a sensor black level. The driver rejects empty DMA frames and stops on persistent errors. Timed stills keep their separate exposure checks.

On the tested IMX519 module the [Rust lens driver](camera/camss.rs) controls an [SA3103](https://sna-ic.com/en/company/history) through the same CCI bus as the main sensor. The pinned board has a dedicated 2.8 V focus switch but no lens subdevice or userspace regulator consumer. While streaming, Rust holds the sensor awake across mode changes. It temporarily unbinds only the idle `main_cam_vaf` fixed regulator, requests its enable line through the GPIO character device, then switches it off, rebinds the regulator and restores automatic power management on close. It leaves the OIS supply alone. The driver reads only the four autofocus calibration bytes in the module EEPROM. If the range, actuator state or position readback fails validation, it stops focus control for that session. Other module variants have not been tested.

[Continuous autofocus](camera/pixels.rs) compares green samples near the center before scaling the preview. After the exposure settles, it searches the calibrated range, refines around the strongest edges and holds until the subject changes. An early shutter selects the best position measured so far. Dark or featureless frames do not start a sweep. The diagnostic checks a small round trip and target retention through both shutter cycles. A register readback confirms the commanded position only. To verify optical focus, point the center at a high-contrast target in good light and alternate near and far subjects. Check the details in the original Camera’s full-size photos.

The [Rust flash adapter](camera/flash.rs) reads the stock `flash-mode` property through the board source. Auto uses the IMX519 exposure estimate, so it can work even when the front ambient light sensor is covered. Off suppresses the flash and On requests a single exposure. Fill uses one pulse. Red-eye uses Auto without a preflash. Preview and mode changes never light the LEDs.

The [board source](camera/source.rs) waits for the stock wrapper to switch to the image pad before requesting a still. Switching can flush a queued buffer. The source can resupply the small buffer up to three times without another pulse. Simply changing the sensor size still yielded 848×480 JPEGs because the live and image paths shared one format. A Rust board filter uses the original `image-filter` slot to pass the corresponding full frame to PR1.3 encodebin. It uses the timestamp to reject mismatches and transfers ownership only once. The diagnostic checks RAW10 stride, both native exposures, luma and actual JPEG dimensions. It compares the compressed scans in RAM without their metadata.

On a still request, the worker uses the PMI8998 LED class driver with a 130 ms hardware timeout and requests 75 mA white and 50 mA yellow. It limits integration to 135 lines and uses the live exposure estimate to set analogue gain between 1× and 4×, leaving headroom for the flash. Once those settings have taken effect, it measures frame spacing, times the pulse for the next complete rolling exposure and accepts a CAMSS completion 102–115 ms after both channels turn on. It turns them off before conversion. It allows at least 1.5 s between requests for light. A fault disables further pulses for the worker’s lifetime. Check actual illumination separately. Strobe readback measures driver state.

Choose Cancel on the location prompt. Use a private scene for testing. MyDocs is a 256 MiB RAM volume and photos disappear on reboot. The diagnostic uses the stock controls to take two photos, first with flash off and then on. It checks both JPEGs inside the phone. Screen captures can include the scene. Keep all evidence private. This path targets stills only. Front and secondary cameras, tap-to-focus, recording, positioning and geotagging are outside this test.

## System UI and volume keys

[The system UI input list](sysuid.py) pins all ten PR1.3 extensions and descriptors. Blanco selects `StatusIndicatorMenuVerticalView`. The filter in the original `sysuid` selects volume, call, Internet, Bluetooth, DLNA, presence and transfers. Alarms belongs to the base theme’s drop-down list. The process check requires the seven vertical modules, screen lock and volume overlay in a single original process.

In two configured Motion boots, all ten open menus showed “No Internet connection” with the disconnected icon. MCE reported master only (1), ICD2 was disconnected and BlueZ had no controller. The previous isolated session also showed “Flight mode on” and a plane. Below the status bar only the Internet row changed (logical x 29–261, y 235–288). [Check the entire two-row region](desktop_replay.py) against one exact reference selected by the verified session. Bluetooth stays off in both. Keep the original controls, shading and slide checks.

[Device setup](sysuid.h) exposes just the two volume keys through the original GPIO keypad name. The unprivileged PR1.3 `qmkeyd2`, OHM resource manager and policy context provider serve the original volume extension. Only the local policy modules are installed. The decision engine uses the original rules without its TCP console. Desktop and Apps send ARM32 key records through a [private FIFO](volume_keys.h). The full retail volume restores ContextKit’s `kbslider-1.so`. Policy context requests `/maemo/InternalKeyboard/Open`, so the slider plugin can open the same keypad and read a record before checking its type. Separate evdev opens get separate queues. A shared FIFO lets one reader consume another’s event. OverlayFS replays therefore bind a dedicated FIFO over `/dev/input/gpio-keys` only in the private mount namespace of the original `qmkeyd2` job. Other subscribers keep an idle FIFO. The board worker and bridge reach the dedicated queue through a root-only directory under `/proc/1/root/dev`. The worker checks the reader’s open inode and the distinct idle inode. The bind ends with the job. The writer requires a FIFO owned by root with group 1000 and mode 0640. The original reader has read access only. Desktop checks the ringer strip at two positions, the entire underlying launcher and its return. An interactive session uses the real evdev device. Neither test confirms a physical press.

The N9 audio route and speaker tuning are unavailable on this board. The [PR1.3 PulseAudio server](services.md#system-sound-and-speaker) runs Nokia MainVolume with six bounded media levels, including mute. A [board client](main_volume.h) follows the original step signals and passes the level to the PCM worker. The [original QMAFW policy plugin](sysuid.py) requests playback resources from OHM. The original system UI chooses the ringer profile or media volume. The driver never applies a second volume step to a key already handled by sysuid.

On 14 December 2026 a paired 6T loaded the seven menu modules, screen lock and volume overlay in one original sysuid process. The five profile and slider crops matched the earlier PR1.3 controls exactly. The two key overlays changed the underlying launcher by at most two levels per channel during redirection. After dismissal all launcher pixels matched. A separate Music replay confirmed that the QMAFW playback policy and renderer shared one process. A timed resident rehearsal verified that qmkeyd2 opened the physical volume keypad. These were RAM runs without hands-on input.

## applauncherd

The original `mthemedaemon` serves the shared theme. Its Unix socket and the single-instance locks live in RAM. Start the daemon before prewarming Qt. The input server must be ready when the M booster creates the input context.

[The game selector](angrybirds.py) pins the game launcher. [The input list](launcher.py) pins the other 21 Home application launchers, the hidden Synchronization, Share and Transfer UIs, the original AccountSetup provider wrappers and setup binaries and the Fenix QMF pieces, along with their service files, invoker, applauncherd, M and E boosters and single-instance plugin, to the original PR1.3 filesystem. The session starts the original daemon as the same unprivileged user as Home. X and language settings reach D-Bus activation and desktop launches alike. When an application requests a splash, the booster sends `_MEEGO_SPLASH_SCREEN` to [mcompositor](mcompositor.md). The display bridge has no application activation command.

This kernel lacks Nokia Aegis. The [compatibility library](launcher-compat.c) checks the Unix peer, user, groups and the immutable invoker and application files in the verified RAM image. It can only launch the listed applications under the current user. It cannot reproduce the original security domains. Keep this session isolated.

The original Qt Contacts Tracker plugin requires both read and write labels even for a name lookup. The booster maps those labels to the session user only for Contacts, Phone and Messaging. The [owner check](tracker_owner.h) requires a private home and a writable cache belonging to the same user on that filesystem. It grants no metadata group. A separate adapter checks the executable for [contactsd](services.md#session-services) and, only in the [history diagnostic](services.md#communication-history), the test client. It exposes no booster entry points. The Contacts and history checks verify the loaded plugin and both requests without forwarding contact fields in the booster log.

Clock, Calendar and Notes now use their stock launch arguments. Their status bar occupies 36 pixels. The clock title, month and saved note headings match the earlier references shifted by 36 rows. The empty note prompt moves down 18 rows and the bottom toolbar stays in place. Clock and Calendar retain the same bottom corners. The moving Quick Launch alarm list and the English and Chinese editing samples differ by at most one channel level at matched glyph edges. Pin the resulting RGB regions exactly. Keep the keyboard in screen coordinates and check the dimmed alarm list against all 346 corresponding rows in Clock. The live EGL path also preserves premultiplied alpha. In the full-width translucent Pinyin candidate strip the largest change from the Qt copy is four channel levels. The selected phrase differs by at most one. Compare both regions exactly.

In PR1.3 Contacts, `main` calls `MApplication::setPrestartMode(3)`. The SDK’s `meegotouch/mnamespace.h` defines this as `LazyShutdownMultiWindow`. Compare an ordinary side swipe with a top-edge close. The former keeps the window mapped. The latter must unmap the window and return to Home. Reopening must map the same window in the original process, with the saved contact still present.

### Phone startup and window reuse

The [desktop replay](desktop_replay.py) launches Phone with Contacts, Gallery and User Guide still running. It checks the cold-start image, raises the window after a side swipe, closes it from the top and reopens it. After Messaging appears, the original Phone process must still have the dialer module loaded. Both applications must have the original communication history library mapped. A replacement process or window fails the check.

For Linux 7.3.9 Desktop and [all dialer schedules](probe_groups.py) with a version 2 [trace](replay_trace.py), the same window must map, unmap after the downward close, and map again after the next launch request from Home. Neither side swipe may unmap it. The window list can still show Phone when Home first comes forward. In that case the trace must show Home taking over from that window and a subsequent unmap before the next request. A missing event, a destroyed window or a different process fails the check. The dedicated Upstart History test also requires its three direct X samples.

On the 6T, Phone aborted during cold start with workers on multiple CPUs. Constraining the booster and its children to one CPU per process allowed 28 cold starts across two diagnostic runs. The harness requested exit and sent SIGTERM between launches. Each run reached the 40-image limit after 12 Phone captures. These results cover startup and the captured pixels. They do not establish normal process shutdown or identify the exact failing memory operation.

The PR1.3 Qt and GLib builds target a single-core system. Their synchronization on multiple CPUs is a possible cause. Before loading Phone, the [launcher adapter](launcher-compat.c) limits only the child selected for Phone to one CPU from its inherited mask. It prefers a high-capacity core and stops the launch if it cannot [verify every live thread](phone_threads.h). The launcher and other applications keep their usual scheduling. Phone still uses the original binary and direct Tracker backend.

With this change, two offline RAM replays on the paired 6T each passed all 40 image checks and 10 swipes. In both runs, all 10 Phone threads were restricted to CPU 4 after Messaging took focus. In a separate diagnostic with scripted termination, 10 distinct Phone processes each matched the reference image and had all 11 threads restricted to CPU 4 at the time of inspection. These tests used scripted input and did not exercise calls or physical touch.

## Shortening the development cycle

1. Reuse verified [hardware inputs](hardware.md), including the SDK headers, PR1.3 filesystem and package cache. If headers are missing or fail the current checks, extract them into a fresh directory with [sdk_headers.py](sdk_headers.py). Build into a new directory each time.
2. Follow the [Settings and lock guide](retail-ui.md) to build and check the original files and shader. Optionally add `--parallel-xz` to build a single XZ stream in 24 MiB blocks with up to eight workers using the host `xz` command. It retains the ARM filter, 8 MiB dictionary and CRC32. The [kernel decoder](https://raw.githubusercontent.com/torvalds/linux/v6.16/lib/xz/xz_dec_stream.c) processes successive blocks. This option changes the digest and usually adds a little size. If the command is unavailable, host memory is limited or the image exceeds 60,500,000 bytes, rebuild in a fresh directory without that option. The default build has no xz command dependency. Paired offline builds can also use the private [incremental build cache](retail-ui.md#incremental-builds).
3. For a verified offline interactive image, run the paired boot command directly. The standalone `--check-phone` command is optional. The `--boot` path already checks model, pairing, image, battery and slot state. After return, use `verify.py --rootfs … --check-shader --capture … --require-hardware` to check the whole session. Stop on unexpected device state.

Each image check decompresses the archive once. The verifier uses that same archive for manifest comparison, canonical repacking and independent cpio listing. Before transfer the launcher rechecks the base image and reads back the exact temporary copy with the session clock. Host tests and screenshot replays are development tools. Interactive boots do not require running them first.

The builder groups [read-only filesystem queries](../../core/pr13/retail.py) and [ELF inspections](toolchain.py). It matches the output sections to the requested commands and paths in order. An unfamiliar output format triggers individual queries. Each executable and plugin still has its own dependency and symbol checks. No results carry over to the next build. To reproduce an image for a host-side comparison, supply its original `--run-id` and compression options in a fresh output directory. Keep that copy off the phone.

## PR1.3 input on the 6T

On 15 December 2026 the [Xorg and mtev port](mcompositor.md#pr13-xorg-and-mtev) passed the following RAM replays. Each used PR1.3 Xorg and the original compositor with Nokia Swipe. Applications used the original Maliit input context. All runs returned to fastboot with unchanged slots. Fixed inputs on the phone cannot establish panel visibility or confirm finger input.

| Replay | Images | Flips | Thread samples |
|---|---:|---:|---:|
| Settings and lock | 40 | 1,877 | — |
| Desktop | 40 | 1,391 | — |
| Desktop with monitoring | 40 | 1,399 | 146 |
| Applications | 40 | 1,372 | — |
| Applications with monitoring | 40 | 1,339 | 146 |
| Resident power preview | 27 | 563 | — |

After enabling multiple contacts, two [motion replays](mcompositor.md#pr13-xorg-and-mtev) passed with 44 images each. Settings, the monitored desktop, applications and the resident power preview passed another 147 images in total. They recorded 1,882, 1,385, 1,350 and 563 flips respectively. The desktop run collected 145 thread samples.

An earlier monitored replay stopped after Contacts reopened. Home returned and the booster received the Gallery request, but no Gallery window was recorded. The [validator](verify.py) now reports that foreground failure before checking incomplete workload counters. A separate diagnostic started 11 Gallery processes and recorded 10 normal exits from top swipes. An earlier browser launch also lost the foreground. Six diagnostic cold starts reached the browser and five deliberate closes exited normally. Neither original failure has a confirmed cause. The table excludes diagnostic runs.

## Home rendering

The [launcher](session.h) starts Xorg with GLX disabled. Both original ARM32 graphics plugins (`libqglgraphicssystem.so` and `libqmeegographicssystem.so`) link to `libGLESv2.so`. The PR1.3 EGL and GLES libraries target PowerVR SGX530. Changing the Qt startup flag alone cannot connect them to the 64-bit Turnip driver. Applications that do not request OpenGL keep the Qt 4 `raster` engine; QtOpenGL and EGL clients load the [application GLES adapter](services.md#application-gles) and a private Freedreno worker instead. In PR1.3, MWindow chooses FullViewportUpdate for a QGLWidget. The [raster adapter](../../adapters/graphics/raster.cpp) applies that same damage policy to MWindow on show if Qt selected MinimalViewportUpdate. If a decoded image reaches the active viewport with both rectangles null, the driver requests one queued repaint. It waits for a complete paint before rearming. This lets Qt finish its posted model update without waiting for a user tap. See the [independent thumbnail checks](mcompositor.md#pixel-references).

The [original compositor](mcompositor.md) runs its own ES2 code on Adreno through an ARM32 adapter and an ARM64 Freedreno worker. It uses the original 854 × 480 X orientation, with 368 × 216 task textures before rotation. The quarter-turn path checks full-size and status-cropped previews in both rows independently.

The [paint adapter](../../adapters/graphics/paint.cpp) loads into Home only. It recognizes the two smooth 480 × 854 to 216 × 368 task preview transforms, with and without the 36-row status area. It keeps the upper and lower rows distinct because the ARM rasterizer rounds some interpolation weights differently after translation. Qt retains the path, clipping, opacity, text and press feedback. Other sizes, transforms and drawing operations continue through Qt.

The old cache walked all application widgets when Home imported a pixmap. It could force a black background and change the repaint mode on any full-screen graphics view. In a paired 6T diagnostic, four walks checked 16 full-screen windows. All four graphics views were MWindow instances already using full updates. Neither setter ran. The cache no longer searches for windows or changes their background or repaint mode. The [image check](retail_ui.py) rejects those calls in the cache library.

After removal, nine task views matched the earlier run pixel for pixel below the status bar outside the circle swept by the live clock hands. These included both held pinch positions and the edit controls. Two 44-image motion runs passed, one with extra timestamps. The monitored desktop and applications replays each passed all 40 images. Two earlier motion runs failed the uninterrupted Clock launch check. One matched only 18 of 20 swaps. In the other, two consecutive pages shared the first swap’s RGB sample. A third run reached Calculator’s original crossfade after nine swaps in 118.6 ms, below both minimums of ten swaps and 120 ms. A fourth exceeded the first unlock limit with three intervals over 25 ms and a P95 of 27 ms. All four runs remain excluded.

On a cache miss, Home sends a ticket, X pixmap ID and layout number over a private inherited socket. A [worker in xbridge](cards.h) reads that pixmap into owner-only XShm, returns the segment ID and runs the [Adreno filter](card.comp) with its own buffers and fence. Qt can map the same pixels read-only for the first comparison of each transform in each row or for a fallback. Home detaches before its next request. The cached texture owns a separate copy.

When a layout first appears, a Qt pool task checks the full GPU preview against the ARM raster engine on the same snapshot. Only this task can read replies until it detaches and publishes the result. It allows 16 ms for the snapshot notice and 32 ms overall for replies. During this check, Home keeps using the original Qt brush on cache misses. A missing or unequal reference leaves that layout on Qt for this session.

For a verified layout, the GUI allows 4 ms for the snapshot notice and 8 ms from the same start for the filtered result. These limits apply to polling. A fallback Qt paint can take longer. Late packets are discarded by ticket. The six-entry cache holds about 1.82 MiB of filtered pixels when full. XDamage invalidates each entry independently, even if the application updates an existing pixmap.

The bridge GPU counter includes [scaling and presentation](hardware.md#evidence-and-limits) and the thumbnail filter. The original compositor has its own GLES worker. The report separates filter replies, background checks, original paints during checks, GPU results used by Home and paints served by the cache.

## Isolated replays and performance

Choose one build flag per replay. Use the [core plan](gles.md#grouped-739-diagnostics) for named replays. The [UI test](retail-ui.md) also accepts the corresponding flag below in place of `--ui-check`. The configured offline session waits for `INIT_DONE` before the first action and reserves an additional 30 seconds for startup (45 for Settings, which waits for the last standby dispatch). Use Chinese, 150 seconds, a fresh output directory and a separate private profile. All four profiles use the boolean `ui_check=true` and the same launch options `--boot --ui-check-once`. The request is recorded before transfer. Only use these builds without personal data. A real contact stops replay.

| Build flag | Readbacks | Checks |
|---|---:|---|
| [`--ui-check`](ui_check.h) | 40 | Original Settings, main volume 1 → 2 → 1, wallpaper, standby, four lock and resume cycles |
| [`--desktop-check`](desktop_check.h) | 40 | [Clipboard transfer and birthday changes](services.md#session-services), stock status menu and ringer, Contacts welcome and save across close and reopen, Gallery prompt and favourites, User Guide, three task cards, empty Events, Phone startup, resume and reopen, Messaging |
| [`--motion-check`](motion_check.h) | 44 | Requires [`--mcompositor PREFIX`](mcompositor.md). Side entry, raise and card restore, pan timing and row alignment, pinch between two and three columns, task button shadows and five menu dismissals |
| [`--apps-check`](apps_check.h) | 40 | Calculator 2 + 3 and fast resume, Pinyin input for 你好, Calendar welcome and month, four task cards, empty Events, quick launch from Clock to Web, Camera prompt and muted playback in Music |

At 93% charge the original sysuid displayed a charging banner over the first icon row. The first capture at 1,500 ms failed the clock glyph and Home pixel checks. After unlock the very same minute matched. Before taking the first capture, the [replay](ui_check.h) compares a line of the first icon row in Home's own X window with the composed scene. If covered, it defers the entire script in 100 ms steps, for up to 4,500 ms. The original banner remains visible for its normal lifetime. The original version shifted every action by the same amount. All 40 or 44 image checks remain, including the initial clock checks where applicable. The 150-second watchdog stays in effect. A host test of the line comparison identified the covered scene and three unobstructed samples. Neither of the first two phone replays logged an extra wait. Later 7.3.9 runs exercised both the Home and lock waits described below.

On 7.3.9 a Sysuid charging preview appeared after Home and was still visible in the first lock image. Eight pixels in the wallpaper check differed by one channel level. The final lock matched in the same session. The failed run is retained. The replay now [checks the X window stack](lock_preview.h) before the first lock capture. Only a mapped Sysuid notification above Screen Lock can defer that capture and the remaining steps. Waits use 100 ms increments and share the original 4,500 ms budget with Home. The 150 s limit, stock UI, motion intervals and pixel references remain unchanged. The [Xvfb test](tests/observer.h) covers visibility, stacking, identity and disappearance. In a separate RAM boot the lock preview delayed capture by 2,800 ms after a 200 ms Home wait. Both lock images passed. The last capture left about 3 s before the deadline and the final standby state was missing. This run also failed.

The [Desktop schedule](desktop_check.h) now recovers only the accumulated wait. At 14 settled images between reopening Contacts and returning from Events, [the replay](ui_check.h) may shorten the idle gap after readback, leaving at least 600 ms before the next input. It leaves the keyboard samples, active scrolling, gesture durations and final power key sequence unchanged. A simulation with 62 saved 7.3.9 Desktop traces covered 46 delays from 0 through 4,500 ms per trace. All 2,852 combinations recovered the delay before Phone launched.

Four consecutive replays with the updated schedule passed on the paired 6T. They included three 200 ms Home waits and one run without a wait. Each adjusted gap measured at least 652 ms. The last lock left 5.88–6.07 s before exit, and all four runs confirmed the final standby transition. None of these four required the longer lock preview wait.

All desktops start the original [Tracker services](services.md). Only the Gallery replay [copies the 30 factory JPEGs](home.h) into the RAM user's Pictures directory. The copies retain their factory modification time. The PR1.3 file miner and extractor supply Gallery's metadata. The screen service has no Tracker name or status handler.

The old replay assigned one creation date to all 30 photos. With the original metadata, the seven JPEGs without embedded dates come first. The same tap and swipe open Feathers and Brown-Feathers in place of Typographic003 and Typographic001. This changes the image behind the face prompt, the grid, both photos and the translucent toolbar before and after selecting a favourite. The favourite still changes the same 182 pixels. The [six exact comparisons](desktop_replay.py) keep their original rectangles, input coordinates and timing.

In the first session-services replay, two thumbnails behind the prompt exchanged places despite the successful metadata check. The seven undated files have the same factory timestamp. The original Gallery query sorts by creation time alone, while the diagnostic query also sorts by filename. The [birthday test](session-check.cpp) now waits for the 30 dated images and their dimensions before writing to Tracker. This separates the two tests without assigning new dates to the files. The prompt and grid matched on the next run. That result cannot establish a stable order for tied dates.

Only the Music replay [inserts a fixed album](desktop.py) with five PR1.3 ringtones outside Pictures. A [Music-only adapter](playlist.cpp) gives the active queue a name from a pool of 16 exact D-Bus entries. This checks playback of a known album. It does not test music import.

The Music replay mutes through the status menu before selecting a song. During playback it presses Volume Down. It derives the muted track from the 20 × 20 original image with 3 px borders, then checks the entire overlay and its disappearance. It checks the original app and renderer, the track, seek position, both pause and resume controls, and non-silent PCM blocks before attenuation. It records counters only. A pass cannot establish how the speaker sounds.

The [Apps schedule](apps_check.h) samples Songs 2,400 ms after the list tap, leaving 200 ms before song selection. One capture started at 1,913.732 ms while the original alphabet index still covered the rightmost 70 pixels. The first page with the earlier passing grid appeared at 2,315.266 ms. A grid match alone cannot verify the image. Keep the same exact 480 × 659 comparison, both taps, the playback schedule and all 40 images.

In one run the composed progress strip showed two seconds while the player window already showed three. Seven traces put the last volume fade read at or before 3,306.023 ms after selection and the next display update read at or after 3,793.209 ms. The 3,800 ms snapshot could straddle the next tick. The [schedule](apps_check.h) now samples at 3,550 ms with the same taps, key events and subsequent readbacks. The entire 480 × 90 strip and the original window checksums must still agree on the second.

On the configured Apps replay the server can mute the stream before the 6T monitor. Measure both sides. The [renderer binding](media-compat.c) reads S16LE data before the original PulseAudio call takes ownership. The [Rust counter](player_pcm/lib.rs) counts non-silent blocks of 1,024 frames across split writes. Commit counts only after a successful write. Match the stream number, sample rate, channels and renderer PID against the original server, then check the muted monitor separately. Only metadata and counters leave the process. The other sessions omit this observer. Keep the original monitor check for archived launches.

The playback position varies by a second at the same sampling point. At 0:04 and 0:06 the elapsed texture has a 94 or 141 px stretched centre. The top edge matches a one-sixteenth-pixel vertical interpolation with the transparent row above. Only the two fixed ends retain the opaque top colour. Panel repeats check out and the [rotation adapter](../../adapters/graphics/raster.cpp) leaves stretches to Qt 4. The [reference calculation](retail_pixels.py) reproduces both edges from the original 24 × 10 Blanco texture at nine observed widths.

At 0:01 both 27 px edges match the original texture and the full edge samples match the raw window. At 0:03 the straight edges span 73 px. With the overlay up, red and blue decrease by one at x = 75, 77, 79, 81, 92, 94 and 96 on row 724. The bottom edge matches the locked texture. The original window’s edge samples match its first 50 px. Require the exact 480 × 90 readback and matching raw window checksums at the same second.

At 0:02 the inner 16 columns stretch to 48 pixels. Qt's fixed-point step rounds down at the exact thirds. In the 16 December paired replay, the two 50 px edges read from the player's own X window matched that calculation. The readback with the media volume overlay differed at x = 75, 77 and 79 on row 724. Each red and blue component was one lower. The same 480 × 90 strip appeared in two boots. At 0:06, after the overlay faded, the entire strip matched the X window. The [replay](apps_replay.py) checks the exact strips including both time labels and the handle at these three positions, and binds the two-second overlay to the original player window. The input schedule and player are unchanged. In `v165` the raw window read happened after the snapshot pipeline's row comparison, frame retirement, scaling and framebuffer readback, so the one-second Music progress tick landed between the root snapshot (0:02) and the raw X read (0:03). The raw read now runs in the same instant right after the root image read in [`bridge.c`](bridge.c), before frame processing, keeping the exact strip expectations and sampling schedule unchanged; `v166 --apps-check` passed all 40 images, the redirected strip and the A/B check.

Each measurement runs from the first completed write of a changed frame through the last. Submissions per second are `(frames - 1) × 1,000,000 / span_us`. P95 is the 95th percentile of intervals rounded up to milliseconds, with 100 representing 100 ms or longer. Captures and idle waits are outside these intervals. The lock drag lasts 0.9 seconds and the Home pan reverses over 3.2 seconds. The desktop replay pans after opening three apps. The apps replay pans before opening any. Account for this difference in background load.

[Timing counters](frame_time.h) cover X11 source reads, scaling, framebuffer writes and readbacks. Reading back the whole framebuffer on every frame dominated the old path. The updated bridge alternates 16 and 17 ms intervals during activity and waits on XDamage and input while idle. The [hardware guide](hardware.md) details the full comparisons. Native execution and fixed gestures cannot establish physical visibility, touch, key operation or audible playback.

The [session launcher](session.h) checks the allowed CPU mask and the kernel's capacity data once for the three display tasks. The original compositor and GLES worker also take part. If the 6T's four higher-capacity cores are available, it assigns the Home, Xorg and xbridge main threads to that cluster. Missing topology data or an unsupported affinity request leaves normal scheduling in place. There are no frequency, voltage or thermal overrides. In two interleaved runs with three background apps, the six samples per configuration averaged 56.83 submissions/s on the default scheduler and 59.93 with all three tasks on the faster cluster. These figures describe this handset and workload. Power consumption was not measured.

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

## Hardware performance monitoring

Monitoring uses the [same PR1.3 window manager](mcompositor.md). Keep motion timing checks separate from monitoring. Results below from earlier window managers are historical measurements only.

Prepare the offline desktop using the [Settings and lock guide](retail-ui.md). Add `--performance` at build time for an interactive desktop or any of the three isolated replays. It is off by default. Interactive builds send no screenshots. Replays still use `--ui-check-once` and capture screenshots. This example builds a five-minute interactive session.

```sh
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --performance --panel-usb "$PANEL_USB_ID" \
    --session-seconds 300 --out "$D/monitor"
python3.12 -B "$P/verify.py" "$D/monitor" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

Independently check a [private profile](README.md) for the new image. Preserve device, power, slot and hardware pack checks. Follow the paired boot procedure above with a fresh `$D/monitor-status` directory. Monitoring leaves the clock, charging and suspend policies unchanged. Keep USB connected and stop on unexpected state.

After pack loading the [sampler](performance.h) reads counters about once a second using the device monotonic clock. Numeric records share the serial link with the cumulative report but travel separately. The [receiver](receiver.py) displays the second reading and then every fifth reading, saving the raw stream in private `performance.txt`. After a complete run use the following command.

```sh
python3.12 -B "$P/verify.py" "$D/monitor" --rootfs "$D/retail/retail-rootfs.ext4" \
    --check-shader --capture "$D/monitor-status" --require-hardware \
    --performance-out "$D/monitor-report"
```

The [validator](performance.py) checks the run ID, session UTC, sequence, intervals, ranges, count and CRC32. After hardware verification and paired return, the new directory contains an interactive offline `index.html`, per-sample `samples.csv` and `summary.json`. Omitting `--performance-out` still verifies the capture and prints summary statistics. Retain partial or corrupt evidence. An early exit, lost sample or damaged stream cannot pass a full run. Keep all captures and exports private.

| Metric | Interpretation |
|---|---|
| CPU | Per-core differences from `/proc/stat`. Idle and I/O wait are excluded from busy time. Guest time is counted once. Aggregate load uses total ticks across valid cores. Per-core clocks come from `scaling_cur_freq` |
| GPU | The change in the MSM `drm-engine-gpu` counter for the same xbridge [DRM client](https://docs.kernel.org/6.16/gpu/drm-usage-stats.html) divided by elapsed time measures display bridge engine use. Whole-device GPU utilization and panel frame rate remain unknown. The `devfreq` snapshot may retain a pre-idle clock |
| Memory | `MemTotal − MemAvailable` estimates system usage. The separate RSS measurements for Home, Xorg, xbridge and sysuid may count shared pages repeatedly. Values are in MiB |
| Battery | Reuses guard readings roughly every 3.5 seconds. Voltage times signed current gives net battery power. USB power prevents inferring total consumption or battery life. Each gauge timestamp counts once in the summary |
| Context | `read_ms` measures counter collection in milliseconds. The last acknowledged UI state in `screen` is −1 unknown, 0 unlocked, 1 locked or 2 dim clock. This does not establish physical visibility or suspend |

CPU and GPU percentages are weighted by valid elapsed time. The first reading sets the baseline. Unavailable counters, regressions and GPU client changes leave the affected intervals blank. Clock and memory snapshots use the arithmetic mean of valid samples. State breakdowns use intervals with the same known state at both ends. An unlocked device may still be idle. Sampling adds reads and USB traffic. Match the monitoring option, workload and power conditions across comparisons.

The [sampler](performance_counters.h) leaves the MSM debugfs `perf` file closed. In the [pinned kernel](inputs.json), `drivers/gpu/drm/msm/msm_perf.c` starts profiling on open. `msm_gpu_perfcntr_start` in `msm_gpu.c` takes a runtime power reference, and the software `%BUSY` counter tracks time with outstanding fences on any ring. Using it would change idle behavior and would still leave shader utilization unknown.

### CPU and scheduler time by thread

Use `--threads` in place of `--performance` in the build above. It includes the basic monitor and uses the same paired boot, capture and export commands. The [sampler](thread_samples.h) reads only known clients, confirming each executable against the [fixed list](thread_counters.h). The numeric stream contains no thread names, kernel symbols or input. Each poll prioritizes main threads, then workers, within 64 threads and a 4 KiB record. The report counts incomplete polls and invalid intervals. Brief tasks can start and exit between polls.

- `threads.csv` contains consecutive observations matched by role, PID, TID and thread start time. A thread at 100% occupied one core for the interval. The process column appears on leader rows and includes workers. Its tick counters have coarser resolution and may include workers that have exited. Do not add the two columns.
- Linux [schedstat](https://docs.kernel.org/6.16/scheduler/sched-stats.html) provides CPU time, time waiting to run and timeslices. Other elapsed time includes normal sleep and input waits. A queue delay can be accounted for across an interval boundary. Missing scheduler counters fall back to CPU ticks with blank queue and other times. The last CPU and the wait-channel category describe only the sampling instant. A futex sample cannot identify a lock owner or measure lock contention.
- For monitored desktop and app replays, choose an action in the report or use `action_threads.csv` for the main threads. A newly observed process contributes lifetime counters only if its birth falls inside the measured window. `workloads.csv` also includes X11 read, Vulkan fence wait and framebuffer write durations. The writer's fence waits are included in scaling. `producer_block_us` measures how long the X11 thread waited for space or a required drain. These wall times overlap CPU accounting and can overlap across the two threads. The queue P95 in the replay measures sampling to completed write for unchecked GPU frames. It includes waiting for a free slot after sampling and excludes input processing and physical scanout. Boundary reads and periodic monitoring add work. The report shows the cost of reading counters separately.

### Measuring individual operations

Combining `--performance` with `--desktop-check` or `--apps-check` adds [counter reads](workload.h) at selected action boundaries. The [validator](workload.py) matches each window to the next verified image and rejects missing or overlapping markers. The offline report can switch between the full window and the first second. It also exports `workloads.csv` and the `workloads` array in `summary.json`. The ordinary once-per-second charts include capture and startup work. These offline workload reports and motion replays have a 64 KiB limit. The ordinary and radio diagnostic limits remain 48 KiB. An incomplete report fails even if all 40 images arrived.

- The lock drag and Home pan span the contact up to release. There are no intermediate reads from the bridge during timed motion. For write cadence use the separate changed-frame timings above.
- Other windows begin immediately before the first input and end before rendering and encoding the next screenshot. They include animation and settling time. The playback-only window runs from completion of the playing screenshot to the start of the next one. USB transfers, sampling and background work can still contribute.
- Both `first` and `end` start at the recorded `begin` timestamp, after the display queue drains. The first checkpoint falls on the first loop iteration at least one second after that timestamp. The [counter test](tests/workload.c) varies the preceding wait from 0 to 34 ms. Read `span_us` for the measured duration. Do not add overlapping intervals or interpret their duration as launch latency. `cpu_count` gives the number of valid cores, `bridge_gpu_pct` covers xbridge alone and `end_mib` is a system snapshot.

With `--threads`, each snapshot records its first task with `@<time in microseconds>` and the following tasks with consecutive ordinals beginning at `+1`. The closing `STAGES` record repeats the time and task count. This leaves room for the final frame counters in the same 64 KiB. The [reader](thread_metrics.py) also accepts older reports that repeat the full time on every row. It rejects mixed formats, missing or reordered ordinals, mismatched timestamps and incomplete snapshots.

### Monitoring results on 13 December 2026

One 300-second interactive Chinese offline RAM session took 325 seconds through paired return with unchanged A/B state. The 291 samples covered 296.697 seconds with a median interval of 1.020 seconds and a longest interval of 1.048 seconds. Counter reads took 1–4 milliseconds each. The additional energy cost of monitoring was not measured separately. There were no touches, screenshots or unlocks. These results cover one idle handset only.

| Screen | Time in stable intervals | Mean CPU load | Mean GPU busy time for the bridge | Mean system RAM used |
|---|---:|---:|---:|---:|
| Lock | 18.341 s | 1.057% | 0.003671% | 605.20 MiB |
| Dim clock | 276.297 s | 0.497% | 0.000664% | 577.01 MiB |

All eight CPUs had 290 valid intervals. The GPU had 289 because no client counter was available before the initial work. The gauge provided 85 readings. Battery level stayed at 51% and battery temperature fell from 29.5 °C to 29.0 °C. This run did not test gestures, application load, physical screen visibility or battery life.

### Monitored replays on 13 December 2026

Two separate 150-second offline RAM replays on the same phone each returned to fastboot after 175 seconds with A/B unchanged. Each provided 40 verified images, 144 periodic samples and zero physical contacts. Across 26 action windows the bridge logged all eight cores, a consistent DRM client and no framebuffer readbacks within a window. Selected results follow. “First” uses the measured initial interval. Other rows use the full gesture or playback window.

| Action | Window | CPU | Bridge GPU | System RAM at end |
|---|---:|---:|---:|---:|
| Home pan before opening apps | 3.207 s | 7.40% | 7.37% | 645.48 MiB |
| Home pan with Contacts, Gallery and User Guide open | 3.204 s | 14.93% | 13.34% | 907.75 MiB |
| Launch Gallery, first | 1.012 s | 14.00% | 9.26% | 641.25 MiB |
| Next photo, first | 1.016 s | 8.77% | 7.59% | 644.90 MiB |
| Open the four-card switcher, first | 1.002 s | 14.14% | 7.03% | 852.32 MiB |
| Return to Contacts from the three-card switcher, first | 1.005 s | 5.85% | 1.64% | 842.41 MiB |
| Open Music, first | 1.003 s | 20.65% | 0.52% | 752.13 MiB |
| Muted playback between screenshots | 2.394 s | 2.44% | 0.013% | 744.26 MiB |

Before opening apps and with three background apps, Home wrote 59.70 and 60.07 changed frames/s respectively. Both P95 intervals were 19 ms. The gestures occurred at different times after boot, once per condition. With three background apps the system RAM estimate rose from 658.64 to 907.75 MiB during the pan and fell to 670.57 MiB by the last sample. The four process RSS series do not explain that rise. These data cannot isolate its cause. Playback progress and 404,480 muted PCM frames were verified across the music test. The short window above cannot establish long-term playback cost.

### Thread measurements on 13 December 2026

Two further 150 s offline RAM replays with `--threads` each returned to fastboot with unchanged slots, 143 samples, 40 verified images and no physical touches. Thread reads took a mean 5.37 ms per poll for the desktop and 6.25 ms for apps. No thread sample hit the limit or yielded a regressing interval. The desktop run missed the input method because its PID file lacked a newline. The apps run included the fix and measured the input method during Pinyin composition. After comparing the desktop keyboard with a prior capture, we accepted one additional exact hash. The difference was at most two gray levels at 901 dark key-edge pixels.

| Operation | All eight cores | Home main | Xvfb main | xbridge main | Home queued |
|---|---:|---:|---:|---:|---:|
| Home pan before opening apps, 3.202 s | 7.41% | 21.24% | 11.93% | 12.96% | 3.07 ms |
| Home pan with three apps open, 3.202 s | 15.00% | 71.25% | 20.09% | 15.26% | 8.82 ms |
| Four-card switcher, first 1.004 s | 14.25% | 71.98% | 17.42% | 8.61% | 2.98 ms |

Thread percentages use one core as 100%. Home used the most CPU on the second pan. Its queue time was 0.28% of that window. The bridge wrote 59.38 changed frames/s with a 20 ms P95 interval. These single observations at different times after boot do not establish a CPU ceiling or identify which calls cost Home the most time.

### Asynchronous display and task previews on 13 December 2026

One paired phone ran the same Chinese `--desktop-check --threads` workload twice on `563aba7` and twice with the changes. The Home pan lasted 3.2 s with Contacts, Gallery and User Guide open. CPU covers all eight cores. Main thread percentages use one core as 100%. GPU covers the bridge only. Each row is one run.

| Build | CPU | Home main | Xvfb main | Bridge main | Bridge GPU | Writes | Gap P95 | Gaps >25 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Original 1 | 14.92% | 70.56% | 19.74% | 15.54% | 13.26% | 185 | 19 ms | 0 |
| Original 2 | 15.21% | 71.37% | 19.94% | 15.43% | 13.24% | 185 | 20 ms | 0 |
| Updated 1 | 9.37% | 27.07% | 12.82% | 7.95% | 12.98% | 185 | 19 ms | 0 |
| Updated 2 | 9.46% | 27.50% | 12.99% | 8.17% | 12.97% | 185 | 19 ms | 1 |

The writer spent 459.3 and 476.3 ms waiting for fences in the two updated pans. The producer spent 0.00 and 2.92 ms waiting for free slots or draining the queue. The whole bridge process, including workers, went from 15.6% to 16.9% of one core on average. Moving work to the writer accounts for part of the main thread reduction.

A separate run with only timing probes added to the original bridge measured a mean of 5.50 ms and P95 of 7 ms from sampling to write completion over 185 frames. The updated means were 5.80 and 5.96 ms with a P95 of 7 ms in both runs. These times exclude input processing, waiting for Qt to redraw and panel scanout.

Each updated session reached two frames in flight. Over each full 150 s session two samples began before the previous write completed. During both measured pans every write finished before the next sample. The bridge composited 348 frames across the two runs and reused both source images on 329 of them.

Home served 1,007 paints from the cache. It used 37 GPU previews and generated one in Qt when the reply missed its deadline. All four layouts passed their background pixel comparisons in each session. Home drew ten paths with the original brush during these checks. During the first second of switching to three task cards, mean Home main thread usage dropped from 59.8% to 16.0% of one core. The sample windows ranged from 1.004 to 1.073 s.

The battery readings during the original pans were 29.8 and 29.4 °C, compared with 26.1 and 25.9 °C during the updated pans. To check for a run-order effect, we repeated the original build after the updated runs. At a battery reading of 25.8 °C, it used 15.09% CPU and 71.16% of one core on the Home main thread. The battery gauge does not measure chip temperature. This additional run is separate from the four above.

These short tests reflect CPU usage with the combined cache and GPU paths. Both versions stayed close to 60 writes/s. Only the second updated pan had an interval over 25 ms. These measurements cannot isolate any single change or establish a higher visible frame rate.

## Generic interaction governor on Linux 7.3.9

[PID 1](init.c) and the [session launcher](session.h) share [Rust process groups and weights](scanout/governor/groups.rs). PID 1 links these rules statically from `libfajita_scanout.a`. The desktop processes (Xorg, mcompositor, meegotouchhome, sysuid, meego-im-uiserver, xbridge, gles-worker and app-gles-hub) enter the cgroup2 `ui` group with weight 1000. applauncherd enters `apps` with weight 100. The `fg` group has weight 1000 and holds the foreground app.

The [interaction governor](scanout/governor/boost.rs) uses touch, completed frames, cgroup membership and elapsed CPU time. While work is active it requests `uclamp.min` of 100% for runnable `ui` and `fg` threads. For 500 ms after release, the display and foreground keep that floor even if no further frames arrive. Each new release starts a fresh `apps` CPU sample. The governor checks intervals of at least 100 ms and requests a 60% floor for `apps` only when this group uses at least 20% of one core over the measured interval. The next quiet interval removes that floor. The limit remains 4 seconds from the last release. Processes can start and draw throughout the measurement. The floor is a scheduling hint. Apps can still use full CPU capacity. Window and process ownership determine which client enters the foreground group.

For 5 s after a release or activation, a new page can renew the foreground hint for 100 ms. Three distinct page completions separated by at most 50 ms also qualify without any recent input. Repeated polls of one page do not count. On a quiet screen the hint expires 100 ms after the last page, subject to the launch window and active touches.

The governor requests 200 µs through `/dev/cpu_dma_latency` while active. This allows WFI and excludes the deeper states reported on this board (811 and 885 µs). The [device parser](scanout/governor/devices.rs) selects the highest listed Adreno frequency within `max_freq`, requiring at least 60% of that ceiling and a gain over the original minimum. Invalid tables disable the hint. Kernel frequency ceilings, voltage and thermal controls are unchanged.

The [Linux binding](boost_sys.h) writes one group at a time as directed by Rust. When switching between interaction and launch, only the background group changes. The two unchanged floors require no writes from the input thread. On a failed promotion the [governor](scanout/governor/boost.rs) stops raising floors and writes zero once to each group. A failed reset does not prevent the remaining writes. Each subsystem tracks its own applied state. Idle and exit restore outstanding settings. Failed CPU reads reset the sampling baseline. The [display thread](scanout/governor/render.rs) requests a minimum utilization of 768/1024 on input or frame submission and rechecks the scheduling attributes before restoring defaults after 160 ms of inactivity.

[Foreground selection](scanout/governor/foreground.rs) scans viewable X11 children from bottom to top. Only managed input/output windows the size of the canvas qualify. Home clears the candidate below it. The keyboard, lock surface, 32-bit overlays and windows without a PID leave the candidate intact. The [PID cache](scanout/governor/pid_cache.rs) keeps only watched, nonzero `_NET_WM_PID` values and handles invalidation and XID reuse on property changes, creation, destruction, mapping and unmapping. Baseline and governor builds share these rules without `_NET_ACTIVE_WINDOW`. [Focus transitions](scanout/governor/focus.rs) distinguish clean exits (`ENOENT` and `ESRCH`) from I/O errors, record failures and retry incomplete switches up to three times.

The [X11 observer](windows.h) still reads the stacking order on every scan. A bounded Rust cache remembers only unviewable or undersized children by XID. A map, unmap, resize, move, reparent, creation or destruction invalidates the corresponding entry. Collisions lead to another query. The observer still reads visible clients’ classes and attributes, including clients unknown to the launcher.

The [Rust scan](scanout/governor/foreground.rs) submits read-only requests for up to 32 children at once. The [X11 binding](window_query.h) uses XCB on the existing Xlib connection. It collects attributes, geometry and `WM_CLASS` replies in tree order, even if a window vanishes. Xlib still reads every event and handles oversized or incomplete class hints. The observer leaves focus and stacking to the original window manager.

Before publishing the foreground, keyboard, lock and swipe state, the observer checks queued server notifications without removing them. A structural change or a watched PID or class change can invalidate the batch even when its event serial equals the tree request serial. Rust allows one fresh tree read in that case. A continuously changing client cannot keep the input thread in a rescan loop. Changes during the second pass remain queued for the next inspection. An unchanged tree needs no extra round trip.

[Launch and response metrics](scanout/governor/metrics.rs) consume [forwarding state](scanout/input/forward.rs) directly. Leaving the viewport, disabled input, slot replacement or a failed write cancels a tracked touch. A touch that was never forwarded leaves the previous valid tap intact. Response frames must start reading after the press. Only taps within 80 pixels that do not return to Home can arm a launch, at most once per release. Samples distinguish cold starts (`c`), resumes (`r`) and switches (`w`). A foreground visit that ends before its flip contributes to `incomplete=`.

The [ABI](scanout/governor/mod.rs) accepts output buffers through `MaybeUninit<u8>`. The [report tool](boost_report.py) resolves only exact `status/` subdirectories to their build directories, requires `manifest.json` and acceptance logs (`boot.log` or `capverify.log`), shows nonzero `incomplete=` counts and uses nearest-rank percentiles matching Rust and `replay_trace.p95`. A/B comparisons exclude failed and unpaired captures. Compare first-flip P50, P95 and maximum across completed launches. Check the counts and P95 for cold starts, resumes and switches separately. The table pairs runs by case. The individual launches within a pair can differ.
