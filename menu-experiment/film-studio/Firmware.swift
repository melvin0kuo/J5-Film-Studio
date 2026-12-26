import CryptoKit
import Foundation

struct FilmProfile: Codable, Hashable, Identifiable, Sendable {
    var id: String
    var contrast: Int
    var brightness: Int
    var saturation: Int
    var hue: Int
    var warmth: Int
    private var tint: Int? = nil
    var knots: [Int]

    var greenTint: Int {
        get { tint ?? 0 }
        set { tint = newValue == 0 ? nil : newValue }
    }

    var name: String {
        switch id {
        case "fuji_soft": return "FuJi Soft"
        case "leica_vivid": return "Leica Vivid"
        default: return "Kodak Warm"
        }
    }

    func validatedControls() throws -> [UInt8] {
        guard (-3...3).contains(contrast), (-1...1).contains(brightness),
              (-3...3).contains(saturation), (-3...3).contains(hue),
              (-6...6).contains(warmth), (-6...6).contains(greenTint) else {
            throw StudioError.invalidProfile(name)
        }
        return [UInt8(contrast + 128), UInt8(brightness + 128),
                UInt8(saturation + 128), UInt8(hue + 128),
                UInt8(bitPattern: Int8(-warmth)), UInt8(bitPattern: Int8(greenTint)), 0, 0]
    }
}

struct FilmCollection: Codable, Sendable {
    static let order = ["fuji_soft", "leica_vivid", "kodak_warm"]
    var profiles: [FilmProfile]

    // The caller validates all three collections and their profile order.
    func updatingDefaults(from previous: Self, to current: Self) -> Self {
        var result = current
        let controls: [WritableKeyPath<FilmProfile, Int>] = [
            \.contrast, \.brightness, \.saturation, \.hue, \.warmth, \.greenTint
        ]
        for i in profiles.indices {
            let saved = profiles[i], old = previous.profiles[i]
            for key in controls where saved[keyPath: key] != old[keyPath: key] {
                result.profiles[i][keyPath: key] = saved[keyPath: key]
            }
            // Adjacent points share tangents. Preserve an edited curve as one unit.
            if saved.knots != old.knots { result.profiles[i].knots = saved.knots }
        }
        return result
    }

    func validate() throws {
        guard profiles.map(\.id) == Self.order else { throw StudioError.invalidCollection }
        for profile in profiles {
            _ = try profile.validatedControls()
            _ = try ToneCurve(profile)
        }
    }
}

enum StudioError: LocalizedError {
    case invalidCollection, invalidProfile(String), invalidCurve(String), invalidTemplate
    case invalidPhoto, writePhoto, verificationFailed

    var errorDescription: String? {
        switch self {
        case .invalidCollection: return "三個風格的設定順序或格式有誤。"
        case .invalidProfile(let name): return "\(name) 的色彩值超出 J5 支援範圍。"
        case .invalidCurve(let name): return "\(name) 的階調曲線超出 J5 可處理的範圍。請縮小相鄰階調點的落差。"
        case .invalidTemplate: return "內建的 J5 C1.01 韌體底稿未通過驗證。"
        case .invalidPhoto: return "無法讀取這張預覽照片。"
        case .writePhoto: return "無法儲存 JPEG 照片。"
        case .verificationFailed: return "匯出的韌體未通過檔案校驗。"
        }
    }
}

struct ToneCurve: Sendable {
    struct Segment: Sendable {
        let a, b, c, d: Int

        func evaluate(_ step: Int, checking: Bool) -> Int? {
            let first = (a << 8) * step
            let second = ((first >> 11) + (b << 8)) * step
            let third = ((second >> 11) + (c << 8)) * step
            if checking && (Int32(exactly: first) == nil || Int32(exactly: second) == nil ||
                            Int32(exactly: third) == nil) {
                return nil
            }
            return d + (((third >> 11) + 128) >> 8)
        }
    }

    let segments: [Segment]
    let lookup: [Int]

    init(_ profile: FilmProfile) throws {
        let knots = profile.knots
        guard knots.count == 5, knots.allSatisfy({ (0...8190).contains($0) }),
              zip(knots, knots.dropFirst()).allSatisfy({ $0 <= $1 }) else {
            throw StudioError.invalidCurve(profile.name)
        }
        let differences = zip(knots, knots.dropFirst()).map { $1 - $0 }
        func edgeTangent(_ delta: Int, _ neighbor: Int) -> Int {
            let rounded = Int((Double(3 * delta - neighbor) / 2).rounded(.toNearestOrEven))
            return max(0, min(3 * delta, rounded))
        }
        var slopes = [edgeTangent(differences[0], differences[1])]
        for (a, b) in zip(differences, differences.dropFirst()) {
            let slope = a + b == 0 ? 0 : Int((Double(2 * a * b) / Double(a + b)).rounded(.toNearestOrEven))
            slopes.append(slope)
        }
        slopes.append(edgeTangent(differences[3], differences[2]))
        let calculated = differences.enumerated().map { (i, delta) in
            Segment(a: slopes[i] + slopes[i+1] - 2 * delta,
                    b: 3 * delta - 2 * slopes[i] - slopes[i+1], c: slopes[i], d: knots[i])
        }
        var values: [Int] = []
        values.reserveCapacity(8192)
        for x in 0..<8192 {
            let polynomial = calculated[x / 2048]
            guard let y = polynomial.evaluate(x % 2048, checking: true), (0...8190).contains(y),
                  y >= (values.last ?? 0) else {
                throw StudioError.invalidCurve(profile.name)
            }
            values.append(y)
        }
        segments = calculated
        lookup = values
    }

    var firmwareBytes: [UInt8] {
        segments.flatMap { segment in
            [segment.a, segment.b, segment.c, segment.d].flatMap { value -> [UInt8] in
                let bits = UInt16(bitPattern: Int16(value))
                return [UInt8(truncatingIfNeeded: bits), UInt8(bits >> 8)]
            }
        }
    }
}

private struct FirmwareLayout: Decodable, Sendable {
    let size: Int
    let decodedSHA256: String
    let defaultSHA256: String
    let controlsOffset: Int
    let curvesOffset: Int
}

struct FirmwareTemplate: Sendable {
    struct Image: Sendable {
        let data: Data
        let sha256: String
    }

    private static let crcTable: [UInt16] = (0..<256).map { index in
        (0..<8).reduce(UInt16(index) << 8) { state, _ in
            state & 0x8000 == 0 ? state << 1 : (state << 1) ^ 0x1021
        }
    }

    private static func crc(_ data: [UInt8], _ range: Range<Int>) -> UInt16 {
        var state: UInt16 = 0
        for i in range {
            state = (state << 8) ^ crcTable[Int(UInt8(state >> 8) ^ data[i])]
        }
        return state
    }

    static func digest(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    private let layout: FirmwareLayout
    private let decoded: [UInt8]
    private let xor: [UInt8]
    private let section: Range<Int>
    var defaultSHA256: String { layout.defaultSHA256 }

    init(resources: URL) throws {
        let layout = try JSONDecoder().decode(FirmwareLayout.self, from: Data(contentsOf:
            resources.appendingPathComponent("Template.json")))
        let source = try Data(contentsOf: resources.appendingPathComponent("Firmware.template"))
        let decoded = [UInt8](source)
        let xor = [UInt8](try Data(contentsOf: resources.appendingPathComponent("XorTables.dat")))
        func bigEndian(_ i: Int) -> Int {
            decoded[i..<i+4].reduce(0) { ($0 << 8) | Int($1) }
        }
        guard decoded.count == 24_487_666, decoded.count == layout.size, xor.count == 768,
              Self.digest(source) == layout.decodedSHA256,
              bigEndian(0x20) == 1, bigEndian(0x24) == 0x50 else {
            throw StudioError.invalidTemplate
        }
        let start = bigEndian(0x40)
        let end = start + bigEndian(0x44)
        func validBlock(_ offset: Int, _ count: Int) -> Bool {
            // The editable data must be in the firmware extension's audited area.
            (0x367b1c...(0x368400-count)).contains(offset) &&
            offset >= start && offset <= end - 2 - count
        }
        guard start == 0x50, end > start+2, end+2 <= decoded.count,
              validBlock(layout.controlsOffset, 24), validBlock(layout.curvesOffset, 96),
              abs(layout.controlsOffset - layout.curvesOffset) >=
                (layout.controlsOffset < layout.curvesOffset ? 24 : 96),
              Self.crc(decoded, start..<end) == 0, Self.crc(decoded, 0..<end+2) == 0 else {
            throw StudioError.invalidTemplate
        }
        self.layout = layout
        self.decoded = decoded
        self.xor = xor
        self.section = start..<end
    }

    func make(_ collection: FilmCollection) throws -> Image {
        guard collection.profiles.map(\.id) == FilmCollection.order else {
            throw StudioError.invalidCollection
        }
        var bytes = decoded
        for (index, profile) in collection.profiles.enumerated() {
            let controls = try profile.validatedControls()
            let curve = try ToneCurve(profile).firmwareBytes
            let control = layout.controlsOffset + index*8
            let tone = layout.curvesOffset + index*32
            bytes.replaceSubrange(control..<control+8, with: controls)
            bytes.replaceSubrange(tone..<tone+32, with: curve)
        }
        let end = section.upperBound
        func setCRC(_ value: UInt16, at offset: Int) {
            bytes[offset] = UInt8(value >> 8)
            bytes[offset+1] = UInt8(truncatingIfNeeded: value)
        }
        setCRC(Self.crc(bytes, section.lowerBound..<end-2), at: end-2)
        setCRC(Self.crc(bytes, 0..<end), at: end)
        guard Self.crc(bytes, section) == 0, Self.crc(bytes, 0..<end+2) == 0 else {
            throw StudioError.verificationFailed
        }
        for i in 32..<bytes.count {
            bytes[i] ^= xor[i & 255] ^ xor[256 + ((i >> 8) & 255)] ^ xor[512 + ((i >> 16) & 255)]
        }
        let output = Data(bytes)
        return Image(data: output, sha256: Self.digest(output))
    }

    static func save(_ image: Image, to folder: URL) throws -> URL {
        let file = folder.appendingPathComponent("J5_0101.bin")
        let fm = FileManager.default
        if fm.fileExists(atPath: file.path) {
            let existing = try Data(contentsOf: file)
            if existing == image.data { return file }
            let stamp = Date().formatted(.iso8601.year().month().day().time(includingFractionalSeconds: false)
                .dateSeparator(.omitted).timeSeparator(.omitted))
            let backup = folder.appendingPathComponent("J5_0101-backup-\(stamp)-\(UUID().uuidString.prefix(6)).bak")
            try fm.copyItem(at: file, to: backup)
            guard try Data(contentsOf: backup) == existing else { throw StudioError.verificationFailed }
        }
        try image.data.write(to: file, options: .atomic)
        guard try Self.digest(Data(contentsOf: file)) == image.sha256 else { throw StudioError.verificationFailed }
        return file
    }
}
