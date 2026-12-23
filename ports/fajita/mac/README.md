# Harmattan Companion for macOS

[简体中文](README.zh-CN.md) · [Pairing and device precautions](../README.md#physical-device-precautions) · [Tracker](../services.md)

Harmattan 助手 is a Chinese-language SwiftUI app for a paired OnePlus 6T. It connects to a resident desktop or starts a temporary one over USB. Both need a phone image built with `--companion`. Updating the Mac app alone cannot connect an older installation. Version 1.4 shows **MyDocs 文件重启后保留** only after the phone confirms its [persistent MyDocs mount](../resident.md#persistent-mydocs). Temporary sessions and earlier installations lose files at restart. Keep independent copies on the Mac.

## Using the app

For a **resident desktop**, boot normally, open the paired app and connect USB. The app connects automatically or you can choose 连接常驻桌面. There is no countdown. Choose 断开连接 in the sidebar to leave the desktop running, then 连接常驻桌面 to reconnect. Reconnecting the cable starts a fresh authentication. Control starts off. Check your files after any interruption. The app never replays a file operation automatically.

1. For a **temporary desktop**, enter fastboot from the phone's Power menu. Keep USB connected, open Harmattan 助手.app and choose 启动临时桌面. Opening the app alone does not boot the phone. The launcher checks the paired device, boot image, hardware pack, battery and both slots.
2. 我的文件 shows `/home/user/MyDocs`. Drop or select multiple regular files. Double-click to open a folder or save a file to the Mac. Create folders, rename items or confirm deletion. Only empty directories can be removed. The top-level Pictures and Music directories are reserved. Uploads stop on a duplicate and preserve the existing file. Each file is limited to 48 MiB. Temporary MyDocs is an independently mounted ramfs volume with a 96 MiB total budget and 24 MiB reserved. It allows at most 16 nested directories below the root and 4096 entries. Persistent sessions report free space in KiB to avoid overflow above 4 GiB.
3. 照片 imports into Pictures. JPEGs transfer unchanged. Other readable images become oriented JPEGs from the first frame, up to 4096 pixels on the long edge. 音乐 imports into Music. MP3s transfer unchanged. When LAME is available at packaging time, try local conversion of unprotected M4A, AAC, WAV, AIFF and FLAC files supported by the system decoder. Conversion can discard metadata. Stock Tracker indexes media asynchronously. Refresh to see library-wide counts. Indexing alone does not establish playback.
4. 屏幕 starts a silent 360 × 780 preview. The rate counts changed frames received on the Mac. A still screen shows 画面静止. Pause and resume as needed. Screenshots always read the current 1080 × 2340 display page. Copy or save a PNG. The file view also offers a camera button and ⇧⌘S.
5. Turn on 允许操控 to control the phone from the preview. It starts off. Click, hold, drag or swipe in from the edge of the phone image. Double-click the standby clock to wake the phone. Use the mouse wheel or two-finger scrolling to pan, and pinch to zoom in supported views. Pausing, leaving the screen view, deactivating the app or taking a screenshot turns control off. Touching the phone takes priority. If interrupted, lift your fingers and enable control again.
6. For a temporary desktop only, wait for the session to finish and check the fastboot return. Closing the Mac window does not end the handset session early. If the connection breaks, leave USB attached and check 会话记录. Avoid automatic retries. Paired return and full desktop verification are reported separately. An idle desktop may produce too few compositor swaps. Check panel visibility, touch and motion by hand separately.

### Retained sessions and temporary files

Package the helper again to use the current cleanup code. The paired desktop, credentials, `sessions/usb-*` records and logs stay outside disposable storage. The helper removes the stamped image after transfer and intermediate WAV and MP3 files after conversion, including on failure. The next connection or conversion recovers abandoned work. The app keeps its own registry under `sessions`, outside the signed bundle. To inspect it, run `python3.12 -B scripts/scratch.py check --sessions "$PACKAGE/sessions"`, with `PACKAGE` set to the package output directory. After all workers stop, replace `check` with `clean` to recover abandoned work. Keep any failed session for review.

## Building locally

From the repository root, prepare original inputs, the verified 7.3.9 kernel bundle, tools and the hardware pack per the [build instructions](../README.md#offline-build). Use macOS 14 or newer, Xcode with Swift 6, Python 3.12+ and a verified fastboot executable. Use the [hardware build function](../hardware.md) and fresh private directories. This mode requires the paired Chinese offline interactive desktop. Build replays and storage surveys separately. Build the temporary desktop first.

```sh
umask 077
P=ports/fajita
B="$D/companion"
fajita_hardware_build --offline --mcompositor "$D/mesa/install/usr" --out "$B" \
  --panel-usb "$PANEL_USB_ID" --session-seconds 1800 --companion
python3.12 -B "$P/verify.py" "$B" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

After independently checking the device and build, create a new private `$B/profile.json` with the [offline hardware pairing fields](../hardware.md) and `companion` set to the key digest of the same name in the manifest. Retain the confirmed model, serial hash, A/B baseline and panel ID. Never adopt unchecked live values as the baseline. Packaging performs offline checks only. For faster lossless previews, package with Python 3.14 or newer including `compression.zstd`. Python 3.12 and 3.13 use zlib.

```sh
python3.14 -B "$P/mac/make_app.py" "$B" --fastboot "$FASTBOOT" \
  --rootfs "$D/retail/retail-rootfs.ext4" --out "$D/mac"
open "$D/mac/Harmattan 助手.app"
```

The ad hoc signed app contains a snapshot of the pairing tools and local paths. Keep the build, Python, fastboot and the sessions directory beside the app available. Keep the app, images, keys, pairing data, logs and screenshots private. Reverify and repackage after changing inputs.

### Adding a resident desktop

Prepare a separate [RAM rehearsal and candidate](../rom.md). Start with the rehearsal so the candidate can use the same pairing key.

```sh
TRIAL="$D/companion-rehearsal"
CANDIDATE="$D/companion-candidate"
fajita_hardware_build --offline --mcompositor "$D/mesa/install/usr" --out "$TRIAL" \
  --resident --rehearse-rom --panel-usb "$PANEL_USB_ID" --session-seconds 150 --companion
python3.12 -B "$P/verify.py" "$TRIAL" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
```

Pin a new private `$TRIAL/profile.json` as above, including `companion` and the verified `rom_sha256` of the complete system package. For a timed RAM test, package the app with `"$TRIAL"` in place of `"$B"` and a new output directory. Check the paired phone and choose 启动临时桌面 in that app. The generic `--boot` command rejects companion images.

Use the same duration for the candidate. Only the rehearsal has a timeout. The example uses the first system bank and temporary files. For persistent files, complete the [read-only survey](../resident.md#persistent-mydocs) and add `--mydocs-from "$SURVEY" "$SURVEY_STATUS"` to the candidate build only. For an upgrade, follow the [bank selection and recovery procedure](../resident.md#system-resources-and-upgrades) and select the opposite bank on the candidate only. Record the UTC seed locally.

```sh
SEED="$(date +%s)"
fajita_hardware_build --offline --mcompositor "$D/mesa/install/usr" --out "$CANDIDATE" \
  --resident --standalone-a "$SEED" --session-seconds 150 --companion --companion-pair "$TRIAL"
python3.12 -B "$P/verify.py" "$CANDIDATE" --rootfs "$D/retail/retail-rootfs.ext4" --check-shader
python3.14 -B "$P/mac/make_app.py" "$B" --resident "$CANDIDATE" --fastboot "$FASTBOOT" \
  --rootfs "$D/retail/retail-rootfs.ext4" --out "$D/mac-direct"
```

Keep the private `companion.key` in each build directory. Packaging performs no phone operations. Direct connections need the matching installed image and use neither fastboot nor the temporary boot image. Installation requires separate authorization and all [resident checks](../resident.md), including an independent power-menu rehearsal without `--companion`.

## Data channel and tests

Temporary desktops and RAM rehearsals use the first ACM function for status and pack delivery, the second for files and frames and the third for touch. The host checks the RAM report for the original compositor's Swipe module and the file miner. The installed desktop exposes only the data and touch functions once the desktop is ready. It provides no debug interface, boot commands or partition access. The host matches the pairing ID and USB interface numbers. Each candidate shares a key with its rehearsal. File mutations sync the parent directory before success. An upload publishes a synced anonymous file without replacing an existing name. JPEG and MP3 imports use a unique `Harmattan-*.part` name first. A same-directory rename to the requested name notifies the original file miner without overwriting another file. If USB disconnects between these operations, check the folder for a complete staged file before importing again. Other builds get independent keys. Each connection uses a fresh nonce and increasing sequence numbers. Direct connections also verify a random Mac challenge and check the link every two seconds while idle. Requests and replies use HMAC-SHA256. Payloads are unencrypted. Use a trusted Mac and a direct USB connection. The phone computes HMAC-SHA256 with user-space GLib GHmac and compares all 32 tag bytes in constant time. The read key copy is cleared immediately after creating the keyed state, and each thread verifies with independent copies.

[AppKit events](ControlSurface.swift) become one or two contacts in panel coordinates. The Mac coalesces unsent motion and ignores trackpad momentum so the original apps handle inertia. Touch travels independently of preview requests. The display thread [accepts reports](../companion_touch.h) during active mirroring and feeds the same input path as the physical panel. PR1.3 mtev and Nokia Swipe retain gesture handling. Missing updates for 450 ms release a held contact. These reports do not count as physical touches.

The [phone worker](../companion.h) forks before graphics and input devices open, closes inherited descriptors and drops to UID 1000 before serving requests. Screenshots read the complete active page. A first or resumed preview can sample that page. On subsequent successful flips, [preview buffers](../companion_preview.h) sample the rows just written and retain other rows from the previous frame. The writer and reader each own a buffer and exchange the latest frame through a third. USB and compression run outside the display thread. The phone waits up to 100 ms for a change and wakes immediately on publication. Sampling stops if the next preview request has not arrived 250 ms after a reply finishes.

[File operations](../companion_files.h) open one directory at a time, reject hidden entries, links and special files, and publish uploads by atomic no-replace rename in the same directory. On the temporary ramfs volume, upload admission and each available-space reply scan the whole MyDocs root. The budget counts page-aligned file contents plus one metadata page per entry, including hidden and nested entries, without following links or crossing filesystems. Files may be written inside the deepest allowed folder. Creating an entry at a limit fails without changing the tree. Deletion, rename and reads remain available, and deletion restores space. Available bytes are the data budget for the next new file after its metadata page. An empty file or folder may use the final metadata page when entries remain. Scan errors or an over-budget tree report zero available space. F2FS and unknown filesystems keep the `statvfs` report without scanning. Only two fixed read-only Tracker counts are available. There is no remote command execution interface.

Run the [offline tests](../../../README.md#check-the-source-offline). The local authentication C test needs `pkg-config` and GLib development files. Check input mapping and image handling with the commands below. To test audio conversion, append paths to a WAV file and the LAME executable when running the media test.

```sh
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
python3.12 -B scripts/scratch.py run -- sh -ec '
  P=ports/fajita
  T="$HARMATTAN_SCRATCH"
  xcrun swiftc -swift-version 6 "$P/mac/Connection.swift" "$P/mac/Media.swift" \
    "$P/mac/ControlSurface.swift" "$P/mac/tests/ControlTest.swift" -o "$T/control"
  "$T/control"
  xcrun swiftc -swift-version 6 "$P/mac/Connection.swift" "$P/mac/Media.swift" \
    "$P/mac/tests/MediaTest.swift" -o "$T/media"
  "$T/media"
'
```
