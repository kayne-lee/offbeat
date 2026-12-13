#!/usr/bin/env swift
import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

// Deterministic generator for macos/Resources/AppIcon.icns matching OffbeatMark in Theme.swift.

let scriptURL = URL(fileURLWithPath: CommandLine.arguments[0]).standardizedFileURL
let defaultOutput = scriptURL
    .deletingLastPathComponent()
    .deletingLastPathComponent()
    .appendingPathComponent("Resources/AppIcon.icns")
let outputURL = CommandLine.arguments.count > 1
    ? URL(fileURLWithPath: CommandLine.arguments[1]).standardizedFileURL
    : defaultOutput

let entries: [(String, Int)] = [
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
]

func renderIcon(size: Int, to url: URL) throws {
    let s = CGFloat(size)
    guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
          let ctx = CGContext(
              data: nil,
              width: size,
              height: size,
              bitsPerComponent: 8,
              bytesPerRow: 0,
              space: colorSpace,
              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
          )
    else {
        throw NSError(domain: "generate-icon", code: 1, userInfo: [NSLocalizedDescriptionKey: "Failed to create CGContext"])
    }

    ctx.setAllowsAntialiasing(true)
    ctx.setShouldAntialias(true)
    ctx.interpolationQuality = .high

    // Flip to top-down coordinates so ECG geometry matches SwiftUI's OffbeatMark 1:1.
    ctx.translateBy(x: 0, y: s)
    ctx.scaleBy(x: 1, y: -1)

    // macOS HIG icon tile inset (~10% transparent margin) with #1D1D1F squircle fill.
    let inset = s * 0.098
    let tile = s - 2 * inset
    let tileRect = CGRect(x: inset, y: inset, width: tile, height: tile)
    let cornerRadius = tile * 0.225
    let tilePath = CGPath(roundedRect: tileRect, cornerWidth: cornerRadius, cornerHeight: cornerRadius, transform: nil)

    ctx.addPath(tilePath)
    ctx.setFillColor(red: 29.0 / 255.0, green: 29.0 / 255.0, blue: 31.0 / 255.0, alpha: 1.0)
    ctx.fillPath()

    // Crisp white ECG waveform (coordinates from ECGPulseShape in Theme.swift).
    let sx = tile / 24.0
    let sy = tile / 24.0
    let ox = tileRect.minX
    let oy = tileRect.minY
    let points: [(CGFloat, CGFloat)] = [
        (4.0, 13.0),
        (7.5, 13.0),
        (9.5, 8.0),
        (12.5, 17.0),
        (14.5, 11.0),
        (16.0, 13.0),
        (20.0, 13.0),
    ]

    ctx.beginPath()
    for (index, pt) in points.enumerated() {
        let p = CGPoint(x: ox + pt.0 * sx, y: oy + pt.1 * sy)
        if index == 0 {
            ctx.move(to: p)
        } else {
            ctx.addLine(to: p)
        }
    }
    ctx.setStrokeColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 1.0)
    ctx.setLineWidth(max(1.5, tile * 0.085))
    ctx.setLineCap(.round)
    ctx.setLineJoin(.round)
    ctx.strokePath()

    guard let image = ctx.makeImage(),
          let dest = CGImageDestinationCreateWithURL(url as CFURL, UTType.png.identifier as CFString, 1, nil)
    else {
        throw NSError(domain: "generate-icon", code: 2, userInfo: [NSLocalizedDescriptionKey: "Failed to create PNG destination"])
    }
    CGImageDestinationAddImage(dest, image, nil)
    guard CGImageDestinationFinalize(dest) else {
        throw NSError(domain: "generate-icon", code: 3, userInfo: [NSLocalizedDescriptionKey: "Failed to write \(url.path)"])
    }
}

let fm = FileManager.default
let tempDir = fm.temporaryDirectory.appendingPathComponent("offbeat-icon-\(ProcessInfo.processInfo.processIdentifier).iconset")
try? fm.removeItem(at: tempDir)
try fm.createDirectory(at: tempDir, withIntermediateDirectories: true)
defer { try? fm.removeItem(at: tempDir) }

for (name, size) in entries {
    try renderIcon(size: size, to: tempDir.appendingPathComponent(name))
}

try fm.createDirectory(at: outputURL.deletingLastPathComponent(), withIntermediateDirectories: true)

let proc = Process()
proc.executableURL = URL(fileURLWithPath: "/usr/bin/iconutil")
proc.arguments = ["-c", "icns", tempDir.path, "-o", outputURL.path]
try proc.run()
proc.waitUntilExit()
guard proc.terminationStatus == 0 else {
    fputs("error: iconutil exited with status \(proc.terminationStatus)\n", stderr)
    exit(proc.terminationStatus)
}

print("Generated \(outputURL.path)")
