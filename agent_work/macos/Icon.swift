import AppKit

let output = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let pixels = size * scale
        guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels,
            pixelsHigh: pixels, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
            isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
            let graphics = NSGraphicsContext(bitmapImageRep: bitmap) else { exit(1) }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = graphics
        let context = graphics.cgContext
        context.scaleBy(x: CGFloat(pixels) / 32, y: CGFloat(pixels) / 32)
        context.setShadow(offset: CGSize(width: 0, height: -0.5), blur: 0.8,
                          color: NSColor.black.withAlphaComponent(0.25).cgColor)
        NSColor(srgbRed: 86/255, green: 225/255, blue: 173/255, alpha: 1).setFill()
        NSBezierPath(roundedRect: NSRect(x: 3, y: 3, width: 26, height: 26),
                     xRadius: 5.8, yRadius: 5.8).fill()
        context.setShadow(offset: .zero, blur: 0, color: nil)
        NSColor(srgbRed: 16/255, green: 53/255, blue: 43/255, alpha: 1).setFill()
        NSRect(x: 8, y: 19, width: 16, height: 4.5).fill()
        NSRect(x: 13.5, y: 8, width: 5, height: 12).fill()
        NSGraphicsContext.restoreGraphicsState()
        let suffix = scale == 2 ? "@2x" : ""
        let name = "icon_\(size)x\(size)\(suffix).png"
        guard let png = bitmap.representation(using: .png, properties: [:]) else { exit(1) }
        try png.write(to: output.appendingPathComponent(name))
    }
}
