# What belongs in Harmattan Native

[简体中文](LEGAL.zh-CN.md) · [Notice and credits](NOTICE) · [License text](LICENSE) · [Original inputs](docs/guest-inputs.md)

Harmattan Native is an independent port by community contributors. Nokia, OnePlus and other vendor names identify the original software and compatible hardware. Their owners have no affiliation with the project and have not endorsed it.

## Source and attribution

Check the file header first. Keep upstream headers, authorship and license terms when moving or modifying code. [NOTICE](NOTICE) identifies the origin of shared code and the default for additions without a more specific notice.

| Material | Terms and provenance |
| --- | --- |
| Project additions without a specific notice | [GPL-2.0-or-later](https://spdx.org/licenses/GPL-2.0-or-later.html). The [license file](LICENSE) contains version 2. |
| [ARM startup](common/armel/start-armel-libc.S), Notes reader, media extraction and graphics adaptations | Based on [Harmattan QEMU](https://github.com/YZune/harmattan-qemu/tree/b9a2aa33c665e4fc5faecea94f6943a8e4a61769). See the file list and credits in NOTICE. |
| [Board sources](ports/fajita/linux739.md#reproduce-offline), panel and haptics adaptations, kernel modules | The 38 locked board files and sources marked [GPL-2.0-only](https://spdx.org/licenses/GPL-2.0-only.html) use version 2 only. Preserve the Caleb Connolly, NXP and GOODIX notices. |
| [Mac companion](ports/fajita/mac/README.md), its phone-side helpers and other files carrying an explicit license | Follow each file's identifier, including GPL-2.0-only on the companion sources. |
| External inputs | Retain the original notices for Linux, the Xorg driver, HexagonRPC, libssc and the decoder packages described in NOTICE. The project license does not grant redistribution rights for external inputs. |

When importing source, include the upstream URL, revision, original path, license and changes. Keep the [media lock](docs/guest-media.json) and [port lock](ports/fajita/inputs.json) intact. Digests identify inputs. They confer no distribution rights.

## What can be shared

Share reviewed source, build recipes, documentation, synthetic tests and input metadata. Use copies of the [N9 PR1.3 firmware and Qt SDK](docs/guest-inputs.md) you have the right to use. Extraction and packaging happen locally. For example, [game selection](ports/fajita/angrybirds.py) checks the original files on your machine. The game, icon and data stay there.

The only camera images included in the documentation are the [three reviewed 6T demonstration frames](docs/photos/README.md). The [source checker](scripts/check-public-tree.py) verifies each filename and digest. This exception covers only those JPEGs. The project license does not relicense the interface or artwork depicted in them.

Keep the following out of Git history, issue and PR attachments, CI logs, caches and release downloads.

- Firmware, SDK installers, original applications, games, fonts, themes, sounds, original recordings, other media and extracted filesystems.
- Boot and system images, hardware packs, backups, compiled modules and the [locally packaged Mac app](ports/fajita/mac/README.md), which references private paths and a paired build.
- Pairing profiles, keys, USB identifiers, serial numbers and their digests, wireless details, personal data, raw captures, screenshots and logs.

Report a problem with a minimal synthetic example and a short, redacted summary. Before sharing source, review the staged diff and the history that would become public, including commit identities. Inspect a fresh export separately. The [source checker](scripts/check-public-tree.py) scans the current index or exported files. It cannot determine authorship, clear rights or review prior commits.
