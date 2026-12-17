# Harmattan Companion for macOS

[简体中文](README.zh-CN.md) · [Pairing and device precautions](../README.md#physical-device-precautions) · [Tracker](../services.md)

Harmattan 助手 is a Chinese-language SwiftUI app for a paired OnePlus 6T. It uses USB and a separate offline RAM build. The resident and ordinary interactive builds lack this data interface. The phone never mounts `userdata`. **Files on the phone disappear at the end of the session.** Export anything you want to keep to your Mac.

## Using the app

1. Enter fastboot from the phone's Power menu. Keep USB connected, open Harmattan 助手.app and choose 启动临时桌面. Opening the app alone does not boot the phone. The launcher checks the paired device, boot image, hardware pack, battery and both slots.
2. 我的文件 shows this session's `/home/user/MyDocs`. Drop or select multiple regular files. Double-click to open a folder or save a file to the Mac. Create folders, rename items or confirm deletion. Only empty directories can be removed. The top-level Pictures and Music directories are reserved. Uploads stop on a duplicate and preserve the existing file. Each file is limited to 48 MiB. The shared 96 MiB home reserves 24 MiB for system use.
3. 照片 imports into Pictures. JPEGs transfer unchanged. Other readable images become oriented JPEGs from the first frame, up to 4096 pixels on the long edge. 音乐 imports into Music. MP3s transfer unchanged. When LAME is available at packaging time, try local conversion of unprotected M4A, AAC, WAV, AIFF and FLAC files supported by the system decoder. Conversion can discard metadata. Stock Tracker indexes media asynchronously. Refresh to see library-wide counts. Indexing alone does not establish playback.
4. 屏幕 starts a read-only 360 × 780 preview. The rate counts changed frames received on the Mac. A still screen shows 画面静止. Pause and resume as needed. Screenshots always read the current 1080 × 2340 display page. Copy or save a PNG. The file view also offers a camera button and ⇧⌘S. Mirroring carries no audio or remote touch input.
5. Wait for the session to finish and check the fastboot return. Closing the Mac window does not end the handset session early. If the connection breaks, leave USB attached and check 会话记录. Avoid automatic retries. Paired return and full desktop verification are reported separately. An idle desktop may produce too few compositor swaps. Check panel visibility, touch and motion by hand separately.

## Building locally

From the repository root, prepare original inputs, panel modules, tools and the hardware pack per the [build instructions](../README.md#offline-build). Use macOS 14 or newer, Xcode with Swift 6, Python 3.12+ and a verified fastboot executable. Use the [hardware build function](../hardware.md) and fresh private directories. This mode requires the paired Chinese offline interactive desktop. Keep it separate from replays, resident images, radio, storage diagnostics and live updates.

```sh
umask 077
P=ports/fajita
B="$D/companion"
fajita_hardware_build --mcompositor "$D/mesa/install/usr" --out "$B" \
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

## Data channel and tests

The first ACM interface still handles status and pack delivery. Only the companion build adds a second interface. The host identifies it by pairing ID and USB interface number, checks the current report and looks for the original compositor's Swipe module and the file miner. Each build gets a separate key. Each session uses a random nonce and increasing sequence numbers. Requests and replies use HMAC-SHA256. Payloads are unencrypted. Use a trusted Mac and a direct USB connection.

The [phone worker](../companion.h) forks before graphics and input devices open, closes inherited descriptors and drops to UID 1000 before serving requests. Screenshots read the complete active page. A first or resumed preview can sample that page. On subsequent successful flips, [preview buffers](../companion_preview.h) sample the rows just written and retain other rows from the previous frame. The writer and reader each own a buffer and exchange the latest frame through a third. USB and compression run outside the display thread. The phone waits up to 100 ms for a change and wakes immediately on publication. Sampling stops if the next preview request has not arrived 250 ms after a reply finishes.

[File operations](../companion_files.h) open one directory at a time, reject hidden entries, links and special files, and publish uploads by atomic no-replace rename in the same directory. Only two fixed read-only Tracker counts are available. There is no remote command execution interface.

Run the [offline tests](../../../README.md#check-the-source-offline). Check image handling with the commands below. To test audio conversion, append paths to a WAV file and the LAME executable when running the test program.

```sh
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
T="$(mktemp -d)"
xcrun swiftc -swift-version 6 "$P/mac/Connection.swift" "$P/mac/Media.swift" \
  "$P/mac/tests/MediaTest.swift" -o "$T/media"
"$T/media"
```
