// SPDX-License-Identifier: GPL-2.0-only
import Foundation
import ImageIO
import UniformTypeIdentifiers

enum SectionID: String, CaseIterable, Identifiable {
    case files = "我的文件", photos = "照片", tracks = "音乐", screen = "屏幕"
    var id: Self { self }

    var symbol: String {
        switch self {
        case .files: "folder"
        case .photos: "photo.on.rectangle.angled"
        case .tracks: "music.note"
        case .screen: "rectangle.on.rectangle"
        }
    }

    var root: String {
        switch self {
        case .photos: "Pictures"
        case .tracks: "Music"
        default: ""
        }
    }

    var action: String {
        switch self {
        case .photos: "导入照片"
        case .tracks: "导入音乐"
        default: "上传文件"
        }
    }
}

enum Media {
    static func image(_ bytes: Data, width: Int = 360, height: Int = 780) throws -> CGImage {
        let flags = CGBitmapInfo.byteOrder32Little.rawValue | CGImageAlphaInfo.noneSkipFirst.rawValue
        guard bytes.count == width * height * 4, let provider = CGDataProvider(data: bytes as CFData),
              let image = CGImage(width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 32,
                    bytesPerRow: width * 4, space: CGColorSpaceCreateDeviceRGB(),
                    bitmapInfo: CGBitmapInfo(rawValue: flags), provider: provider, decode: nil,
                    shouldInterpolate: true, intent: .defaultIntent) else { throw Failure("无效的屏幕数据。") }
        return image
    }

    static func png(_ data: Data) throws -> Data {
        try encode(image(data, width: 1080, height: 2340), as: .png)
    }

    static func encode(_ image: CGImage, as type: UTType) throws -> Data {
        let data = NSMutableData()
        guard let encoder = CGImageDestinationCreateWithData(data, type.identifier as CFString, 1, nil)
        else { throw Failure("无法创建图像。") }
        CGImageDestinationAddImage(encoder, image, [kCGImageDestinationLossyCompressionQuality: 0.94] as CFDictionary)
        guard CGImageDestinationFinalize(encoder) else { throw Failure("图像编码失败。") }
        return data as Data
    }

    static func prepare(_ url: URL, for section: SectionID, python: String?) throws -> (String, Data) {
        let values = try url.resourceValues(forKeys: [.isRegularFileKey, .fileSizeKey, .isSymbolicLinkKey])
        guard values.isRegularFile == true, values.isSymbolicLink != true, !url.lastPathComponent.hasPrefix(".")
        else { throw Failure("请选择普通文件。") }
        let ext = url.pathExtension.lowercased()
        let base = url.deletingPathExtension().lastPathComponent
        if section == .photos {
            guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
                  let type = CGImageSourceGetType(source), CGImageSourceGetCount(source) > 0,
                  UTType(type as String)?.conforms(to: .image) == true else { throw Failure("无法读取照片。") }
            if !["jpg", "jpeg"].contains(ext) || type as String != UTType.jpeg.identifier {
                let options = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                               kCGImageSourceCreateThumbnailWithTransform: true,
                               kCGImageSourceThumbnailMaxPixelSize: 4096] as CFDictionary
                guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options)
                else { throw Failure("无法将这张照片转换成 JPEG。") }
                return (base + ".jpg", try encode(image, as: .jpeg))
            }
        }
        if section == .tracks && ext != "mp3" {
            guard let python, let resources = Bundle.main.resourceURL,
                  ["m4a", "aac", "wav", "aif", "aiff", "flac"].contains(ext)
            else { throw Failure("请选择 MP3 或支持转换的本地音频文件。") }
            let process = Process(), pipe = Pipe()
            process.executableURL = URL(filePath: python)
            process.arguments = ["-I", "-B", resources.appending(path: "ports/fajita/mac/transcode.py").path,
                                 resources.appending(path: "desktop.json").path, url.path]
            process.standardOutput = pipe
            process.standardError = FileHandle.nullDevice
            try process.run()
            let data = try pipe.fileHandleForReading.readToEnd() ?? Data()
            process.waitUntilExit()
            guard process.terminationStatus == 0, !data.isEmpty, data.count <= 48 << 20 else {
                throw Failure("音频转换失败，请检查磁盘空间、文件大小和音频格式。")
            }
            return (base + ".mp3", data)
        }
        return (url.lastPathComponent, try load(url))
    }

    private static func load(_ url: URL) throws -> Data {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        let limit = 48 << 20
        guard try handle.seekToEnd() <= limit else { throw Failure(code: 27) }
        try handle.seek(toOffset: 0)
        let bytes = try handle.read(upToCount: limit + 1) ?? Data()
        guard bytes.count <= limit else { throw Failure(code: 27) }
        return bytes
    }
}
