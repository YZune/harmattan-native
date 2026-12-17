// SPDX-License-Identifier: GPL-2.0-only
// Local fixtures only. No application launch, pairing, USB or user media.
import Foundation
import ImageIO
import UniformTypeIdentifiers

@main
struct MediaTest {
    static func main() throws {
        let fm = FileManager.default
        let folder = fm.temporaryDirectory.appending(path: UUID().uuidString)
        try fm.createDirectory(at: folder, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer { try? fm.removeItem(at: folder) }

        var bgra = Data(count: 1080 * 2340 * 4)
        bgra[2] = 255
        let png = try Media.png(bgra)
        let source = CGImageSourceCreateWithData(png as CFData, nil)!
        let decoded = CGImageSourceCreateImageAtIndex(source, 0, nil)!
        precondition(decoded.width == 1080 && decoded.height == 2340)
        let first = decoded.cropping(to: CGRect(x: 0, y: 0, width: 1, height: 1))!
        let context = CGContext(data: nil, width: 1, height: 1, bitsPerComponent: 8, bytesPerRow: 4,
                                space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        context.draw(first, in: CGRect(x: 0, y: 0, width: 1, height: 1))
        let rgb = context.data!.assumingMemoryBound(to: UInt8.self)
        precondition(rgb[0] > 240 && rgb[1] < 10 && rgb[2] < 10)

        let photo = folder.appending(path: "测试.png")
        try png.write(to: photo)
        let (name, jpeg) = try Media.prepare(photo, for: .photos, lame: nil)
        precondition(name == "测试.jpg" && jpeg.prefix(2) == Data([0xff, 0xd8]))
        let original = folder.appending(path: name)
        try jpeg.write(to: original)
        let copy = try Media.prepare(original, for: .photos, lame: nil)
        precondition(copy.1 == jpeg)
        let file = try Media.prepare(photo, for: .files, lame: nil)
        precondition(file.1 == png)
        if CommandLine.arguments.count == 3 {
            let (track, bytes) = try Media.prepare(URL(filePath: CommandLine.arguments[1]), for: .tracks,
                                                   lame: CommandLine.arguments[2])
            precondition(track.hasSuffix(".mp3") && bytes.count > 1024)
            let music = folder.appending(path: track)
            try bytes.write(to: music)
            let duplicate = try Media.prepare(music, for: .tracks, lame: nil)
            precondition(duplicate.1 == bytes)
        }
        print("Media checks passed")
    }
}
