# Original N9 compositor on OnePlus 6T

[简体中文](mcompositor.zh-CN.md) · [Desktop](desktop.md) · [Paired RAM sessions](README.md#physical-device-precautions) · [Notices](../../NOTICE)

The desktop always uses the **PR1.3 window manager and Nokia Swipe**. Supply `--mcompositor PREFIX` to identify the pinned ARM64 Mesa build. Paired RAM sessions, monitoring, resident packaging and replays use this same desktop. For repeatable timings, run `--motion-check` separately from profiling. Storage, acoustic and networking probes are separate engineering tools.

## What to look for

After unlocking from the left, open Calculator. Its black splash enters from the right at full size as Home shrinks and darkens. As soon as the application has painted, its content fades in. Swipe from the right to return and tap Calculator again. The existing window enters from the left. Open a task card to check restore. Home’s five-second icon timeout governs the pressed state. Window motion belongs to the original compositor and Swipe extension.

Let Calculator settle. Drag in slowly from either side. The application should remain visible until its own movement reveals Home. Drag a short distance from the top and retrace the gesture. Calculator should stay open without a flash of Home. Restore Contacts from a card and drag from the bottom as well.

Drag the launcher slowly back and forth, watching for a horizontal break through the same icon. Hold a task card and inspect the edges around each close button. Tap outside the cards to finish editing. Open the clock menu, dismiss it several times and watch the sliders, labels and area below the moving edge. Try a bottom drag and hold in Clock to bring up the quick launch bar. The original extension decides how far to move the window, whether to snap it back and when to activate a gesture.

## Graphics and input

- [Input identities](compositor.py) pin `mcompositor`, `libmcompositor.so.1` and `libnokiaswipeextension.so`. The builder takes them unchanged from the verified PR1.3 filesystem. [Init](compositor_session.h) starts two processes as UID 1000. Only the ARM64 GLES worker receives the Adreno render node from init. The pair exchanges checked records and replies over a private socket pair and a size-sealed RAM mapping.
- The [ARM32 EGL window](egl-window.c) and [GLES client](gles-client.c) implement the subset used by this compositor. The [worker](gles-worker.c) executes its shaders, vertex data, texture uploads and draw calls with Freedreno on Adreno 630. It checks a test pattern through EGL, GBM and the same DMA buffer mapping as a real frame. The [read-only mapping](frame_map.h) belongs to one GBM buffer and closes with it. Each acquired frame still requires a successful DMA read start, a copy and a read end before release. The worker copies completed rows directly into a private MIT-SHM surface. Both ends check every channel of the startup pattern, including the last scanline. XSync completes the X server read before the worker can reuse the surface. Applications still use Qt 4 raster painting.
- [Compatibility code](compositor-compat.c) handles shader projection and shared program state. The original `MSGrabber` calls XGrabServer and XUngrabServer unchanged. To keep scanout independent of server grabs, [the display reader and its observer](damage.h) use XTestGrabControl on their own two connections. XTEST supplies no desktop input. PR1.3 Xorg supplies named pixmaps in the native 854 × 480 orientation. The [bridge](windows.h) observes focus and stacking, maps [panel coordinates](swipe_input.h), reads the composed image and relays lock and standby state. Nokia mtev supplies XInput events directly to the original Swipe and Qt clients.
- The original `MSwipeGestureExtension::motionEvent` and `startSwipeAnim` initiate the drag. For a direct fullscreen app, `MCompositeManagerPrivate::showOverlayWindow(true)` redirects the app before expanding the overlay. Xorg briefly exposes Home on the root. The [EGL adapter](egl-window.c) marks the start on the same X connection as the redirect and clears the marker after the first full put or when the manager hides the overlay again. The [reader](surface.h) receives the markers and reads the root on one connection. It checks before and after the read, keeping the active page and continuing input throughout the handoff. A [two-client test](tests/handoff.h) starts redirection after the damage poll.
- The [EGL driver](egl_pixmap.h) supplies native pixmaps and GL texture images to the original resource manager. Each texture retains its source after release of the EGL handle. Only a confirmed XComposite window backing can skip a read when its own XDamage region is empty. The driver clears that region before copying. A clock can change in shared memory with no X request, so other pixmaps are compared pixel by pixel on first use per frame. [Two-client tests](tests/upload.h) cover both paths, concurrent repaints, independent texture bindings, both depths, large images and direct writes to shared memory.
- [Texture transfers](texture_rows.h) retain X row order and premultiplied alpha, swap red and blue, and set alpha to opaque for 24-bit sources. The status texture and each of the 22 shadow samples follow the native pixmap. Removing the Qt round trip changed some antialiased menu glyphs by one channel level. The original Swipe gradient independently fixes the direction of the shadow.
- [Raster adjustments](raster.cpp) keep aligned, quarter-turned pixmaps sharp. They clear damaged pixels on translucent viewports before Qt repaints them. [Home](paint.cpp) retains the clipping path and button artwork. Four preview layouts have independent GPU checks against Qt. The original [system UI](sysuid.py) owns the entire status menu.
- During a drag the [bridge](bridge.c) paces display reads while continuing to process input. This keeps old frames from queuing up. After release it wakes on [swap notifications](damage.h) and XDamage. Qt's 16 ms animation tick can otherwise overtake the 60 Hz poll. The original extension continues to choose the window transform and timing.
- A [quarter turn](rotate.h) yields 480 × 854. Turnip scales this to 1080 × 1922. [KMS page flips](page_flip.h) replace the primary framebuffer on the active 60 Hz DSI output. The worker updates the back page with changes since that page was last used and waits for the matching event before reuse. Each checked readback identifies the active page. Exit restores the original framebuffer. The verifier rejects unsynchronised fallback.

## Prepare the private driver

Work from the repository root with Python 3.12 or newer. First prepare the [base inputs](README.md), original ext4, verified SDK headers, panel modules and [hardware build function](hardware.md#build-and-verify) in a private workspace `D`. Keep all inputs, binaries and captures outside Git.

Set `MESA_INPUTS` to a directory holding `mesa-25.2.7.tar.xz` ([release checksums](https://www.mail-archive.com/mesa-dev%40lists.freedesktop.org/msg225080.html)) and the exact AArch64 APKs in [freedreno.py](freedreno.py) from Alpine v3.23 main. The script checks the source and package digests before use. It makes one local change to request cache-coherent reads for linear render targets, builds only the MSM Freedreno driver offline, then checks the installed libraries and headers. The package list is separate from the base image lock.

Set `LLVM` to the OpenHarmony native SDK's `llvm` directory, including compiler-rt for AArch64. The verified build used Clang 15, pkg-config, Meson 1.12.1, Ninja 1.13.2, Mako 1.4.3, PLY 3.11, PyYAML 6.0.4, packaging 26.4, Flex 2.6.4 and Bison 3.8.2. Use a fresh output directory. If hashes differ, investigate the inputs and toolchain before using the output.

```sh
python3.12 -B "$P/freedreno.py" --inputs "$MESA_INPUTS" --llvm "$LLVM" --out "$D/mesa"
fajita_hardware_build --mcompositor "$D/mesa/install/usr" \
    --motion-check --panel-usb "$PANEL_USB_ID" --session-seconds 150 --out "$D/motion"
python3.12 -B "$P/verify.py" "$D/motion" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

## Paired replay

Follow the [isolated UI check](retail-ui.md#isolated-ui-check) with Chinese enabled. Use a new private profile `MOTION_PROFILE` independently matched to this device, image and hardware payload. Set `wifi_calibration_readonly` to false and `ui_check` to true. Use the dedicated paired 6T in fastboot, keep USB connected and leave the phone untouched. A physical contact stops the replay.

```sh
python3.12 -B "$P/paired_boot.py" "$D/motion" --profile "$MOTION_PROFILE" \
    --fastboot "$FASTBOOT" --panel-status "$D/motion-status" --check-phone
```

For one run replace `--check-phone` with `--boot --ui-check-once`. The launcher records a one-use request before transfer. Stop on an unexpected phone state or interrupted report and keep all evidence. Do not retry the image. After a complete return, check the captured session.

Images travel separately from the text report. Even with all 40 images, a motion replay needs a complete report. [Init](init.c) reserves 64 KiB for the per-swap motion trace, the same as for workload reports. Ordinary and radio sessions keep the 48 KiB limit. Each report keeps whole lines and reserves one byte for a trailing NUL. If the missing `VIEWER_EXIT=finished` line can no longer fit, both the [receiver](receiver.py) and the [offline verifier](verify.py) report the lack of space. Reduce extra diagnostic output in the next build.

```sh
python3.12 -B "$P/verify.py" "$D/motion" --rootfs "$D/retail/retail-rootfs.ext4" \
    --check-shader --capture "$D/motion-status" --require-hardware \
    --motion-out "$D/motion-review"
```

The optional [offline review](motion_report.py) writes `index.html` to a new private directory after the paired return and hardware checks. Switch languages, compare before, during and after a transition, or open the original PNG. Select a detail to view the original pixels. Use the left and right arrows to compare the same area across frames. The chart plots actual swap positions against OutQuint. Its highlighted point identifies the readback. Expand the entry timeline to compare Clock and Contacts swaps with the corresponding page flips. Hollow points have no distinct matching page. The Edge drags tab (`index.html#edge-drags`) links early swaps to active pages, timed from press. The Unlock chart compares the window position to the input drag. The Tasks tab magnifies the button edges from the same edit-mode image. The page includes the 40 verified images and selected measurements. Keep it out of Git.

Use separate builds and profiles for `--desktop-check`, `--apps-check` and `--ui-check`. For hands-on use omit all replay flags and the profile's `ui_check` field, choose 120–1800 seconds, use `--boot` alone and a fresh status path. The interactive image omits replay and screenshot capture. Press Power briefly to lock or wake. To end the session early, unlock and hold Power for 1.5 seconds. Keep USB connected through the shutdown preview and the return to fastboot. All data stays in RAM.

## What qualifies as a pass

Every paired desktop report, including a timed resident rehearsal or a monitored session, must identify the processes and libraries used at runtime. [Verification](compositor.py) matches the reported window manager PID to the PR1.3 compositor, Nokia Swipe and the GLES client. The separate renderer must load Freedreno. It also checks the original theme and launch services, sysuid lock and volume extensions, key and policy services, MCE and DSME. These checks use fixed module names and process owners. They require no screenshots or user actions. A normal startup alone cannot establish gesture or animation fidelity.

Run `python3.12 -B ports/fajita/tests/run_windows.py --sanitizers --handoff-stress` to race a reader against 1,024 transitions on a private Xvfb display. The test repeats with MIT-SHM when available. It cancels every third transition before painting. It counts exposed desktop reads, including those caught only after the read (`late`). Counts vary with scheduling. Any exposed desktop accepted as a frame fails the test. The ordinary X11 test also forces a redirect after the damage poll without relying on timing.

For graphics changes, run the [offline tests](../../README.md#check-the-source-offline), the X11 tests and the relevant device replays. The [motion replay](motion_check.h) uses 40 full readbacks, intermediate positions and a continuous Home pan. [Verification](motion_replay.py) checks the following.

| Interaction | Evidence required |
|---|---|
| Launch, raise and restore | Matching process owners and modules, actual swaps of the fullscreen quad and the correct direction. Each position must fit a whole millisecond on the 300 ms OutQuint path within 0.002 px. Allow 35 ms separately for the difference between the animation tick and the measured swap time relative to the first swap. Full paths need 14 distinct intermediate positions, no swap gap over 42 ms and at most two over 25 ms. Only an observed PR1.3 crossFadeTo may finish a running group early. Its swap must immediately precede zero, after at least 120 ms and seven distinct positions. Check the easing at every intermediate point. The sampled application must retain its full height and scale. Use the measured subpixel position to check the same horizontal translation on every scanline. Use the pinned Swipe extension’s Home zoom (0.8), dimming (0.3) and 22 shadow levels to check the exposed launcher against its earlier frame. Read Home’s unscaled Calculator button and caption independently for the same swap. Apply the measured press state before filtering. No part of the previous icon row is excluded. Exposed status graphics must match the adjacent states. |
| Cold start | Match the booster PID, both splash matches, the decoded 1 × 1 black Calculator or 854 × 480 Clock image and the target X window. Check the original linear 250 ms crossfade from the decoded splash to the verified app. Require at least 13 distinct RGB samples, 11 intermediate active pages and matching order. Check the 37 × 36 grid totals, tick tolerance of 35 ms, final intensity and no reversal. This catches a stale white texture even when the application is correct after unredirect. |
| Uninterrupted entry | Open Clock and Contacts without encoding a PNG during either animation. Check the same 37 × 36 RGB grid at the original swap, on the submitted image and on the active page after the matching flip event. Require at least 14 distinct matches per entry, from one of the first two swaps to within one pixel of the final position. Allow at most one swap without a separate matching flip over the entire entry. Require the final RGB sample to reach the active page. Reject a delay over 50 ms, a gap over 42 ms or more than two gaps over 25 ms. |
| Application edge drags | Cover all four edges in six 700 ms gestures including a reversal. Require one redirect and release each. Check every active page. For the first 200 ms, match each composed page to a distinct original swap in order. A direct app update before redirection (such as a Clock tick) must match an independent read of the same mapped window at every RGB pixel. Require the last such page to match the first compositor grid. Check at least four composed pages per gesture. Independently [sample the app](edge_watch.h) before pressing. One translation must reproduce at least 96% of stable samples. Check the window and body again after reversal. |
| First unlock | Follow a 395 px, 900 ms drag. The first moving swap must appear within 250 ms of the synthetic press, including gesture recognition. Require at least 32 moving swaps, no position jump over 24 px and P95 frame interval at most 25 ms. |
| Home pan | Check both directions in the readbacks down to the bottom scanline. Require a single horizontal offset per submitted launcher image during the timed sweep. Confirm the RGB grid on every corresponding active page. At least 50 submissions/s, P95 at most 25 ms and at most 5% over 25 ms. |
| Task editing | Decode the pinned 48 × 48 Blanco icon directly from the verified image. For each of three buttons, reproduce the source-over blend against its own dimmed background. Check 1,488 opaque pixels exactly and allow one level of rounding on 250 partially transparent pixels. Also match the full reviewed tile digest. Check the surrounding card brightness against Home’s 1.08 and 0.5 styles, a stationary second sample and exact restoration outside the sweep of the Clock hands. Limit this exception to a radius of 86 px around the pivot, keeping the lower edge of the close button in the comparison. GPU calibration replies are counted separately from previews used by Home. |
| Status menu | Five separate dismissals spanning at least 100 px. Locate the last solid row of the Bluetooth icon on the X source and the active page. Require the same position on both. Test every visible menu row, the complete labels and the shadow against one whole millisecond of the 350 ms InOutQuint slide. Derive one opacity from the exposed Home pixels. Check both original masks against every underlying RGB channel and require the fade to follow the slide. Compare all 15 status bars with their neighbours, allowing a clock rollover and charging animation inside the battery outline when charging. |

During the timed Home and lock drags, measure both the interval between consecutive flips and the age of each frame. Age starts at the source read and ends at the matching flip event. Require a measurement for every changed frame, P95 age at most 34 ms and queue blocking time at most 5% of the span. A full queue can keep a regular cadence while displaying old frames. Neither measurement includes the time from a physical touch to a change in panel light.

The [negative tests](tests/test_motion.py) deliberately introduce a wrong curve, an exposed desktop at press, a missing handoff marker, missing or reordered page flips, broken scanlines, missing glyphs, stale menu or keyboard pixels, a bad shadow and inconsistent GPU evidence. Keep the original pixel references until a difference is explained against the firmware, an independent rendering path or a verified capture. Record the reason for any new reference. A new digest alone cannot establish visual fidelity.

These checks cover synthetic input, composition, active framebuffer contents and completed page flips. Verify physical visibility, tearing on the panel, touch, Power and audio separately. The compatibility layer targets this firmware and its single display. It does not provide general EGL support for other applications.

## Device results

### PR1.3 Xorg and mtev

Paired sessions, resident images, profiling and replays all use PR1.3 Xorg 1.9.5, Nokia `mtev.so` and the [memory display driver](build_dummy.py). The N9 display controller cannot drive the 6T panel. Xorg runs without root in a private network namespace. Its firmware build lacks a TCP transport and would abort on `-nolisten tcp`. Xvfb remains confined to hardware probes and host tests. A virtual touchscreen translated one scripted contact into type A events. Repeating the last point before a separate `BTN_TOUCH=0` report allowed sysuid to unlock. With axis maxima of 853 and 479, Xorg mapped (480, 291) to (481, 292). With 854 and 480 it reported the requested point exactly.

The [6T input driver](panel_input.h) converts a type B slot to the type A format read by Nokia's driver. The original Qt input context (`MInputContext`) handles application input. The desktop no longer overrides Swipe's `XISelectEvents` call, installs a Qt event filter or disables multitouch in GConf. The [verifier](xserver.py) requires all five X modules in the same Xorg process. At this stage [slot handling](contacts.h) still cancels a drag on a second contact. Scripted single-finger tests cannot establish pinch support or physical touch response.

On 15 December 2026 the paired 6T ran the original X server, mtev, `mcompositor` and Nokia Swipe. The standard motion replay passed all 40 images and 44 page readbacks with 1,067 flips and no CPU fallback. It checked 57 samples across 236 pages of six edge drags. Lock and Home had 49 and 181 frames respectively. Both had an 18 ms P95 interval. P95 ages were 17 and 20 ms. The Calculator and Clock crossfades had 15 and 16 intermediate frames.

A previous check skipped a rectangle in the second launcher row. Calculator now occupies the third row. The locked `MButtonIconStyle:pressed` uses half content opacity. Home can cache a painted button and apply that opacity when drawing it again. The [replay](motion_sample.h) compares every channel of the original 112 × 118 Home button with the pre-tap image, including the label. On this run it observed the unmodified button during the cold launch and exactly one quarter of the channel values during the warm raise. The [verifier](motion_replay.py) uses that observation to check the complete exposed launcher, with the same filtering and shadow tolerance for both states.

Later, one warm raise failed the uniform-opacity check. In a separate 6T diagnostic, eight warm raises left the icon at full opacity and only the caption dimmed. The PR1.3 Home binary paints a child into the launcher button cache before drawing the pixmap with `MButtonIconStyle::contentOpacity`. Four independent reads of the Home window gave an identical value for each of the caption’s 162 input levels. All agree with Qt 4 premultiplication at alpha 191. For example, 253 becomes 189, one below nearest rounding.

The extra check starts at row 444, in the gap between the icon and the first caption pixels at row 449. It allows this state only when **every unscaled channel** across the icon and label matches on the sampled swap. A report with only the three old readings cannot establish it. Reconstructing the background from the pre-tap Home reproduced the exposed pixels on all eight raises and the earlier failure with the original zoom, dimming and window shadow checks. Only the fixed replay and host checks changed.

Before the display driver fix, the second cold launch lost its edge gestures. Reversing Calculator and Clock moved the failure with it. The dummy driver deferred RandR 1.0 setup until the first client query. By then `mcompositor` was watching the root window. RandR sent a `ConfigureNotify` for the root itself and `MRestacker` included it among its children. The trace showed repeated `BadMatch` errors when restacking the root relative to the first minimized app. After the next splash closed, the failed restack left Nokia Swipe without a current application.

The [driver callback](dummy_randr.h) runs `RRGetInfo(screen, TRUE)` once on the first pass through the Xorg event loop. The root exists at this point and the compositor has yet to subscribe. Calling it while creating the root was too early and aborted Xorg. The fix leaves the original compositor, Swipe, mtev and applications unchanged.

| Paired RAM replay | Images | Edge gestures | Active pages during drags | Checked samples |
|---|---:|---:|---:|---:|
| Calculator first, standard replay | 40 | 6 | 235 | 56 |
| Clock first, diagnostic order | 40 | 6 | 236 | 56 |

Both orders completed five exits and one top-edge drag that retracted into Calculator. Each returned with unchanged A/B state. The standard trial passed the experimental image's full [motion checks](motion_replay.py) with 44 readbacks, 1,064 flips, no GLES errors and no CPU fallback. Calculator and Clock had 15 and 16 verified intermediate fade frames over 248 and 261 ms respectively. Clock and Contacts each matched 19 entrance swaps to active pages. The lock and Home drags had P95 frame intervals of 20 and 21 ms.

The Clock-first control recorded 1,060 updates. The standard verifier expects Calculator first. A separate review in recorded order checked both fades and all six edge gestures. The lower left Clock card initially missed 648 pixels on rows 774–776. The original `MNavigationBarStyle` draws `meegotouch-menu-shadow-top.png` above the 72 px bottom toolbar. Applying the alpha of each row of that 32 × 12 black gradient to the dimmed card explains rows 770–781 in both orders within one level per channel. Coverage now extends through row 781. This diagnostic control remains separate from the standard replay.

For every desktop build, place `xorg-server-1.9.5.tar.bz2`, `xf86-video-dummy-0.3.4.tar.bz2`, `pciaccess.h` and the Pixman 0.46.4 headers `pixman.h` and `pixman-version.h` in `DUMMY_INPUTS`. Use the [prepared packages and SDK headers](README.md) and Clang 15 with LLD. The [offline builder](build_dummy.py) checks the inputs and the final module against the paired binary's SHA-256. Pass `--xorg-inputs "$DUMMY_INPUTS"`. The default directory is `PACKAGES/xorg`. To build the module independently, use the following command.

```sh
HARMATTAN_ARMEL_CLANG="$LLVM/bin/clang" python3.12 -B "$P/build_dummy.py" \
    --inputs "$DUMMY_INPUTS" --packages "$D/packages" --headers "$D/headers" --out "$D/dummy"
```

### Maliit window shape

The old Xvfb workaround copied the keyboard's input region into its bounding shape. This cut off pixels that belong to the keyboard but do not accept input. The [desktop observer](windows.h) now leaves both regions to Maliit and the original compositor. Only isolated Xvfb hardware probes still need the workaround. A [host test](tests/observer.h) changes the input region 2,048 times and verifies the independent outline and application focus after every change.

PR1.3 `KeyboardShadowStyle` in `libmeego-keyboard.css` specifies a full-width, 13 px high `meegotouch-keyboard-border-top.png`. Each row of the 13 × 13 original is uniform. The first three rows are transparent and the last is opaque. On the paired 6T the two Contacts captures each recovered 4,800 pixels at rows 526–535. Every other pixel below the status bar was unchanged. The [checker](retail_pixels.py) uses the original gradient on `#e0e1e2` for Contacts and white for Notes. With Pinyin it moves up 65 pixels above the candidate strip.

The [fixed replays](ui_check.h) read all 480 × 13 ARGB pixels directly from Maliit before saving each of the eight corresponding display frames. Check the source against the original asset and the displayed RGB separately. The two earlier paired runs with and without monitoring agree on all 65 rows of the Pinyin ribbon, both empty and populated. [Notes](apps_replay.py) now checks those entire rows, including the top six and bottom three outside the earlier comparison.

In the three Pinyin frames, the final shadow row is uniformly `#404041` in Maliit. At (456, 470) the imported texel is also `#404041`, but GLES readback, Xorg and the panel page all contain `#414142`. Disabling dithering or increasing shader precision in separate RAM diagnostics left the difference intact. Changing only the keyboard sampler from linear to nearest eliminated it in the shadow but changed another 955 pixels in the populated keyboard. Keep the original linear sampling. The host requires that exact display result and the unchanged source, with no tolerance on adjacent pixels. None of the sampler or precision experiments ship.

### Home and Quick Launch

PR1.3 Home reads `launcherbuttons.data` and its four shortcut links. [The input checks](launcher.py) pin the launcher data and stock entries. Compare the nine retained icons and labels in their new cells before updating the full Home reference. Each 114 × 144 crop matched. All four restored icons matched the original Blanco 80 × 80 PNGs over black. The daily Calendar image moved to (29, 208). Its 31 original references still apply. The resident [power replay](power_replay.py) verifies the one additional tile including its label at (126, 480), then requires the ordinary Home page everywhere else.

Nokia Swipe raises and shades Clock. The [app replay](apps_replay.py) checks the 346 alarm rows, all 160 rows of the original shortcut strip and each icon against Home. The individual icons differ by at most one level per channel at translucent edges. Opening Web shows the original grob bookmarks. The camera reference covers the location question and the original hardware error on the 6T. The welcome pages and Gallery consent prompt use the default PR1.3 settings. The new brightness and timeout references follow the shipped GConf defaults of 3 and 30 seconds.

On the paired 6T the Calculator splash crossed 11 positions before settling. The original compositor produced 17 intermediate fade frames for Calculator and 16 for Clock. Home crossed 106 positions in 184 displayed frames. Both timed drags had a P95 interval of 18 ms.

### Original system UI

On 14 December 2026, two 150-second runs on the paired 6T checked all 18 process and module records outside scripted replays. The first rehearsed the resident payload in RAM. The second ran the interactive desktop with thread monitoring. Each entered lock and standby, completed 25 flips and four readbacks without CPU fallback, collected no screenshots and returned with unchanged A/B state. The standalone candidate matched all 7,722 session entries in the rehearsal. It was checked offline only.

With the original sysuid extensions, the paired replay on 14 December 2026 verified 40 images, 44 full readbacks and 1,024 flips. The five dismissals moved 10, 72, 290, 293 and 74 px. Home returned intact each time. All 19 swaps matched active pages for both Clock and Contacts. Calculator and Clock showed 15 and 16 verified fade intermediates. The six edge gestures covered 236 pages, 56 of them checked in the first 200 ms.

Two earlier replays missed the first unlock timing target with P95 intervals of 27 and 31 ms. Waking early for edge swaps still gave 29 ms. Keeping one DMA mapping per GBM buffer reduced cumulative read time for the first 100 GL frames from 225–237 ms in those two runs to 91–98 ms in the next two. The passing run recorded 50 unlock and 182 Home flips. Their P95 intervals were 23 and 18 ms, with P95 frame ages of 24 and 27 ms.

A separate run with the mapping change passed the drag timing checks but failed the minimum splash trajectory. The original crossFadeTo took over after 111.6 ms and six distinct intermediate positions. All 16 subsequent Calculator fade samples matched. The acceptance limits remain 120 ms and seven positions. The passing replay recorded 160.4 ms and nine positions.

The motion, desktop, music and Settings replays, the power preview and an interactive RAM rehearsal together checked 177 images, 201 full readbacks and 5,971 flips. No run used CPU fallback or changed A/B state. The muted Music run decoded 452,608 PCM frames. All 7,237 candidate entries matched the interactive rehearsal. The candidate and both resident rehearsals used identical ROM payloads and 5,733 verified firmware inputs. The candidate was never installed.

### Original launcher

After restoring applauncherd, the paired 6T ran one native PR1.3 mcompositor with Nokia Swipe. The motion replay checked 40 images, 44 full readbacks and 1,055 KMS flips. Calculator, Clock and Contacts each used one verified invoker and M booster. Raising Calculator and restoring Contacts reused the existing windows.

| Original operation | Measured on the 6T |
|---|---|
| Calculator cold start | The 1 × 1 black splash was at +273 px in the sample. Its slide had eight intermediate positions before the original crossFadeTo took over. The fade supplied 15 intermediate active pages over 243 ms. |
| Clock cold start | The 854 × 480 splash matched the application PID and window. Its fade had 16 intermediate active pages over 261 ms. |
| Raise and card restore | The Calculator and Contacts samples were at −273 and +273 px. Each path had 17 distinct intermediate positions. |
| Continuous entry | All 19 swaps matched active pages in each of Clock and Contacts. Maximum swap-to-flip delays were 27.2 and 20.0 ms. |
| Edge gestures | Six gestures, 230 active pages and 54 verified samples in the first 200 ms. These included one direct Clock update before redirection. |
| Unlock and Home | 50 and 183 flips with P95 intervals of 19 and 18 ms. The Home sweep matched all 183 submissions to active pages. |

The replay checks compositor time against the corresponding page-flip event. A matching image after release alone would miss the white texture that appeared during early splash handoffs. That fault was traced to a stale EGL image after the application had painted. The corrected driver follows XComposite window writes and separately refreshes pixmaps that can change without a server request.

Six paired replays covered 217 images. The unmonitored and monitored desktop runs recorded 1,212 and 1,203 flips, applications 1,315, Settings 1,900 and the resident menu 510 in addition to the motion run above. A seventh, unscripted 150-second RAM rehearsal ran the resident path through standby with 24 flips and four readbacks. Both rehearsals used the exact payload of the uninstalled candidate. All seven returned with unchanged A/B state and no CPU fallback. These checks did not exercise physical touch.

### Pixel references

The first two monitored desktop checks failed the keyboard comparison. At 2.4 s after opening the form the Contacts scroll indicator was still fading below the translucent right edge of Maliit. Sampling the two windows and the final scene separately showed unchanged ARGB key corners while the underlying colour changed. The settled form sample is now at 3.15 s. For the earlier Qt conversion, we used the verified upper-case form by taking just the settled indicator rectangle [470,476) × [536,628) from the same replay’s lower-case frame.

After switching to native EGL images, every channel below the status bar in both captures differed by at most one level. With PR1.3 Xorg restored, 63 pixels on row 536 of the Contacts keyboard were one level brighter in the earlier Xvfb references. The same columns changed on the second opening of the English keyboard in Notes under Xvfb, but matched Xorg on the first opening.

The original `libmeego-keyboard.css` specifies 15 px margins on all four sides. Map the middle 226 columns of the 256 px source onto 450 columns at pixel centres and preserve both ends. Blending the first row of black pixels by alpha over the Contacts background `#e0e1e2` and white Notes background matches all 1,440 channels in each Xorg readback. The [verifier](retail_pixels.py) rebuilds that row from the pinned firmware image. The remaining 317 rows match the previous verified Contacts captures exactly in both states. The entire 480 × 318 keyboard still requires exact equality, including the indicator strip and both corners.

The User Guide thumbnail strip occupies [16,472) × [112,372). Eight complete captures agreed byte for byte including the 22 columns beyond the previous check. Eight others had three identical blank areas. A full viewport update alone could still leave them blank until the next repaint. One diagnostic recorded three decoded images with empty source and destination rectangles 153–154 ms after show. After one queued damage request at 159 ms, Qt drew all three with valid rectangles at 163–165 ms. A persistent empty item cannot queue repeated repaints.

The [reference calculation](retail_pixels.py) checks the original NFC, close and quick launch PNGs independently of the full-page crop. It fits each 427 × 240 image into its 216 × 122 box. The native 16.16 nearest sampling step starts at the origin of the rotated screen. Restarting it at each tile would change column 86 in the left tiles. All 78,408 displayed pixels across the three 216 × 121 crops must match.

Full viewport updates also fixed part of the Gallery photo just below the title. With partial updates, 1,745 pixels in rows 80–89 differed from the same photo without controls. Two independent full repaints matched that earlier unobstructed photo exactly across rows 80–772. The entire bottom toolbar changed by at most one level per channel, with the same 182 pixels changing when the star was selected. Both checks now cover the whole toolbar and every unobstructed photo row.

Music uses the 40 × 40 Blanco play and pause icons. A separate draw trace measured a smooth quarter turn at (220, 634.5) on the settled player. Partial redraws placed the play triangle on row 635 while the pause bars already used 634.5. That changed 887 channels by up to 93 levels. The [reference calculation](retail_pixels.py) checks the old integer crop and both fractional crops directly from the original PNGs, with premultiplication before interpolation. The new 84 × 62 crops match the latter byte for byte on two boots. The trace is absent from the delivered driver.

### Earlier measurements

Immediately after removing the bridge window manager, the monitored desktop replay passed all 40 images and 1,234 flips. A separate non-executing resident rehearsal verified 17 images and 535 flips. Its payload was byte-identical to the uninstalled candidate.

On 14 December 2026, all five instrumented drags from an app exposed Home or the task switcher for one page before the first compositor swap. Consecutive flip events were 16.7–30.0 ms apart at that point. After the change the first active page matched the original compositor for all five drags. The expanded replay added a top-edge reversal and verified 227 active pages across six gestures, including 47 sourced in the first 200 ms. Each handoff had a start and a release. Substituting each of the five old exposure tags into separate copies of the new trace failed verification.

Two separate diagnostic builds saved the first two full active pages of all six gestures. With the reader protection disabled, the first page showed Home five times and task cards once. With protection enabled, all six first pages retained the app. Over the full body, at least 99.88% of the stable application pixels matched after translation. The extra readbacks occupied the display writer for 38.8–42.2 ms each. Both diagnostics exceeded the 50 ms frame age limit and failed timing acceptance. The protected diagnostic also recorded a P95 of 29 ms during its first unlock, before those readbacks. Keep the full images for content review and use the ordinary replay for timing.

A separate timing build recorded the original compositor swaps and the display writer’s timestamps without the extra readbacks. All 49 unlock flips matched the RGB samples of the corresponding swaps. P95 was 20 ms between flips. The longest interval was 26.6 ms between the third and fourth pages. All subsequent intervals were at most 17.1 ms. This did not reproduce or explain the earlier 29 ms P95. The six edge gestures matched on all 224 active pages, with 44 early pages linked to distinct swaps.

An earlier capture included a custom brightness track. Its two independent text positions and half-pixel exception no longer apply. In a later diagnostic the lower edge of the original Bluetooth icon moved up 60 rows but stale content remained below it. PR1.3 MWindow requests a translucent surface. Clearing the damaged area to transparent before painting restored the dimmed launcher. The new checks use the original dimmer and 12 px shadow, and reject the earlier trailing image.

The original base theme’s statusindicatormenu.css specifies a 350 ms InOutQuint exit for both slide and fade. The panel reaches row 382, including the 36 rows under the status bar. Blanco adds a 12 px shadow. The [check](motion_replay.py) evaluates all 394 px at integer milliseconds. A layout probe on the phone found separate MLabel widgets for the upper controls and connection rows. PR1.3 QtGui 4.7.4 converts glyph positions in units of 1/64 px. At 83 and 84 ms the Bluetooth icon moves five rows in both cases, but the upper labels move four and five respectively. At 171 ms the icon moves 175 rows and both connection labels move 176. Each difference must agree with the full shadow at that tick. Detached rows and an independently moved subtitle still fail.

With the handoff fix, the paired 6T completed separate Motion, Apps, Desktop and Settings replays with the original compositor. Across those four runs, the verifier checked 160 PNGs, 176 full readbacks and 5,336 KMS flips. Adreno 630 ran the original compositor’s GLES commands through Freedreno. Turnip handled the final scale. The display bridge restored the original framebuffer each time.

| Motion replay | Observation |
|---|---|
| Calculator launch, raise and Contacts card restore | The sampled window offsets were +273, −273 and +273 px, respectively. Each path had 17 distinct intermediate positions. The app kept its size while Home shrank and dimmed behind Calculator. |
| Clock and Contacts launched without a mid-animation screenshot | Each of the 19 measured swaps per application matched a separate active page. The longest swap-to-flip delay was 34.2 ms. |
| Timed Home sweep | All 182 submissions matched the sampled pixels on the active page. The launcher showed no split rows in the submitted images. There were 59.06 changed frames/s. P95 was 18 ms for both the flip interval and the time from source read to flip. Three intervals exceeded 25 ms. |
| Task cards and status menu | Three close buttons matched their original artwork over the correct backing in both edit samples. The five dismissals moved up 72, 98, 220, 225 and 30 px at capture. The launcher returned intact after each one. |

Separate five- and thirty-minute interactive RAM sessions reported dim standby without any touch input or screenshots. Including boot and restart, they took 329 and 1,829 seconds to return. All six sessions returned to fastboot with unchanged A/B state. These records do not establish physical visibility, touch, Power or sound. The dimmed clock does not establish suspend.
