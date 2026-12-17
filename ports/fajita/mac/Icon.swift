// SPDX-License-Identifier: GPL-2.0-only
// Render the app icon locally without shipping any phone artwork.
import AppKit

for points in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let width = points * scale
        let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: width,
            bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        let size = CGFloat(width) / 1024
        NSGraphicsContext.current!.cgContext.scaleBy(x: size, y: size)
        let background = NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824),
                                      xRadius: 188, yRadius: 188)
        NSGradient(colors: [.systemIndigo, .systemBlue, .systemTeal])!.draw(in: background, angle: 58)
        NSColor.white.setStroke()
        let phone = NSBezierPath(roundedRect: NSRect(x: 344, y: 232, width: 336, height: 560),
                                 xRadius: 64, yRadius: 64)
        phone.lineWidth = 44
        phone.stroke()
        NSColor.systemBlue.setFill()
        NSRect(x: 300, y: 344, width: 424, height: 336).fill()
        let arrows = NSBezierPath()
        for direction: CGFloat in [-1, 1] {
            let y = 512 + direction * 69
            arrows.move(to: NSPoint(x: 512 - 208 * direction, y: y))
            arrows.line(to: NSPoint(x: 512 + 264 * direction, y: y))
            arrows.move(to: NSPoint(x: 512 + 184 * direction, y: y + 80))
            arrows.line(to: NSPoint(x: 512 + 264 * direction, y: y))
            arrows.line(to: NSPoint(x: 512 + 184 * direction, y: y - 80))
        }
        arrows.lineWidth = 44
        arrows.lineCapStyle = .round
        arrows.lineJoinStyle = .round
        arrows.stroke()
        NSGraphicsContext.restoreGraphicsState()
        let name = "icon_\(points)x\(points)" + (scale == 2 ? "@2x" : "") + ".png"
        try bitmap.representation(using: .png, properties: [:])!.write(
            to: URL(filePath: CommandLine.arguments[1]).appending(path: name))
    }
}
