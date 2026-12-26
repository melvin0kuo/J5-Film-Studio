import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

enum ColorBand: String, CaseIterable, Codable, Sendable {
    case red, orange, yellow, green, cyan, blue, purple, magenta

    var degrees: Int {
        switch self {
        case .red: 0
        case .orange: 30
        case .yellow: 55
        case .green: 120
        case .cyan: 180
        case .blue: 230
        case .purple: 275
        case .magenta: 320
        }
    }

    var title: String {
        switch self {
        case .red: "紅色"
        case .orange: "橙色"
        case .yellow: "黃色"
        case .green: "綠色"
        case .cyan: "青色"
        case .blue: "藍色"
        case .purple: "紫色"
        case .magenta: "洋紅"
        }
    }
}

struct ColorAdjustment: Codable, Equatable, Sendable {
    static let hueRange = -30...30
    static let saturationRange = -100...100
    var hue = 0
    var saturation = 0
}

struct ColorMix: Codable, Equatable, Sendable {
    private var values: [ColorBand: ColorAdjustment] = [:]
    var isEmpty: Bool { values.isEmpty }

    subscript(band: ColorBand) -> ColorAdjustment {
        get {
            guard let value = values[band] else { return ColorAdjustment() }
            return ColorAdjustment(hue: min(30, max(-30, value.hue)),
                                   saturation: min(100, max(-100, value.saturation)))
        }
        set { values[band] = newValue == ColorAdjustment() ? nil : newValue }
    }
}

struct SelectiveColor {
    // Smoothly blend neighboring hue controls, with a circular transition around red.
    private let adjustments: [SIMD2<Double>]

    init(_ mix: ColorMix) {
        let bands = ColorBand.allCases
        var table: [SIMD2<Double>] = []
        for (index, band) in bands.enumerated() {
            let next = bands[(index + 1) % bands.count]
            let span = (next.degrees - band.degrees + 360) % 360
            let left = mix[band], right = mix[next]
            let a = SIMD2(Double(left.hue), Double(left.saturation) / 100)
            let b = SIMD2(Double(right.hue), Double(right.saturation) / 100)
            for degree in 0..<span {
                let fraction = Double(degree) / Double(span)
                let weight = fraction * fraction * (3 - 2 * fraction)
                table.append(a + (b - a) * weight)
            }
        }
        adjustments = table
    }

    func apply(_ rgb: SIMD3<Double>) -> SIMD3<Double> {
        let high = max(rgb.x, rgb.y, rgb.z)
        let low = min(rgb.x, rgb.y, rgb.z)
        let chroma = high - low
        guard chroma > 0.015 else { return rgb }

        let sector: Double
        if high == rgb.x { sector = (rgb.y - rgb.z) / chroma }
        else if high == rgb.y { sector = 2 + (rgb.z - rgb.x) / chroma }
        else { sector = 4 + (rgb.x - rgb.y) / chroma }
        let angle = sector < 0 ? sector * 60 + 360 : sector * 60
        let degree = min(359, Int(angle))
        let a = adjustments[degree], b = adjustments[(degree + 1) % 360]
        let edit = a + (b - a) * (angle - Double(degree))
        guard edit.x != 0 || edit.y != 0 else { return rgb }

        // Reduce the effect on almost-neutral pixels, where hue is unreliable.
        let strength = min(1, (chroma - 0.015) / 0.085)
        let lightness = (high + low) / 2
        let newChroma = min(1 - abs(2 * lightness - 1), chroma * (1 + edit.y * strength))
        let shifted = (angle + edit.x * strength + 360)
            .truncatingRemainder(dividingBy: 360) / 60
        let second = newChroma * (1 - abs(shifted.truncatingRemainder(dividingBy: 2) - 1))
        let result: SIMD3<Double>
        switch Int(shifted) {
        case 0: result = SIMD3(newChroma, second, 0)
        case 1: result = SIMD3(second, newChroma, 0)
        case 2: result = SIMD3(0, newChroma, second)
        case 3: result = SIMD3(0, second, newChroma)
        case 4: result = SIMD3(second, 0, newChroma)
        default: result = SIMD3(newChroma, 0, second)
        }
        return result + SIMD3(repeating: lightness - newChroma / 2)
    }
}

enum PhotoPreview {
    static func read(_ url: URL, fullSize: Bool = false) throws -> CGImage {
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else {
            throw StudioError.invalidPhoto
        }
        var size = 1000
        if fullSize {
            let info = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any]
            guard let width = info?[kCGImagePropertyPixelWidth] as? Int,
                  let height = info?[kCGImagePropertyPixelHeight] as? Int,
                  width > 0, height > 0 else { throw StudioError.invalidPhoto }
            size = max(width, height)
        }
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceThumbnailMaxPixelSize: size,
              ] as CFDictionary) else { throw StudioError.invalidPhoto }
        return image
    }

    static func writeJPEG(_ image: CGImage, to url: URL) throws {
        let data = NSMutableData()
        guard let destination = CGImageDestinationCreateWithData(data, UTType.jpeg.identifier as CFString,
                                                                 1, nil) else { throw StudioError.writePhoto }
        CGImageDestinationAddImage(destination, image,
                                   [kCGImageDestinationLossyCompressionQuality: 0.96] as CFDictionary)
        guard CGImageDestinationFinalize(destination) else { throw StudioError.writePhoto }
        try (data as Data).write(to: url, options: .atomic)
    }

    static func render(_ image: CGImage, profile: FilmProfile,
                       curve: ToneCurve, mix: ColorMix = ColorMix()) throws -> CGImage {
        let width = image.width, height = image.height
        let stride = width * 4
        guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(data: nil, width: width, height: height,
                                      bitsPerComponent: 8, bytesPerRow: stride, space: colorSpace,
                                      bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue |
                                                  CGBitmapInfo.byteOrder32Big.rawValue),
              let data = context.data else { throw StudioError.invalidPhoto }
        context.setFillColor(genericGray(0))
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        let pixels = data.bindMemory(to: UInt8.self, capacity: stride * height)
        let saturation = 1.0 + Double(profile.saturation) * 0.12
        let contrast = 1.0 + Double(profile.contrast) * 0.08
        let lift = Double(profile.brightness) * 0.04
        let warmth = Double(profile.warmth) * 0.012
        let tint = Double(profile.greenTint) * 0.014
        let redGain = (1 + warmth) * (1 - tint / 2)
        let greenGain = 1 + tint
        let blueGain = (1 - warmth) * (1 - tint / 2)
        let radians = Double(profile.hue) * .pi / 90
        let cosine = cos(radians), sine = sin(radians)
        let mixer = mix.isEmpty ? nil : SelectiveColor(mix)

        func byte(_ value: Double) -> UInt8 {
            UInt8(max(0, min(255, (value * 255).rounded())))
        }

        for y in 0..<height {
            if y.isMultiple(of: 64) { try Task.checkCancellation() }
            for x in 0..<width {
                let i = y * stride + x * 4
                let r = Double(pixels[i]) / 255 * redGain
                let g = Double(pixels[i+1]) / 255 * greenGain
                let b = Double(pixels[i+2]) / 255 * blueGain
                let luma = 0.2126*r + 0.7152*g + 0.0722*b
                let red = r - luma, blue = b - luma
                let adjustedRed = (red*cosine - blue*sine) * saturation
                let adjustedBlue = (blue*cosine + red*sine) * saturation
                let adjustedGreen = -(0.2126*adjustedRed + 0.0722*adjustedBlue) / 0.7152
                let level = (luma - 0.5) * contrast + 0.5 + lift
                let index = Int(max(0, min(8191, level * 8192)))
                let mapped = Double(curve.lookup[index]) / 8190
                let rgb = SIMD3(mapped + adjustedRed, mapped + adjustedGreen, mapped + adjustedBlue)
                let graded = mixer?.apply(rgb.clamped(lowerBound: .zero, upperBound: SIMD3(repeating: 1))) ?? rgb
                pixels[i] = byte(graded.x)
                pixels[i+1] = byte(graded.y)
                pixels[i+2] = byte(graded.z)
            }
        }
        guard let image = context.makeImage() else { throw StudioError.invalidPhoto }
        return image
    }

    private static func genericGray(_ value: CGFloat) -> CGColor {
        CGColor(gray: value, alpha: 1)
    }
}
