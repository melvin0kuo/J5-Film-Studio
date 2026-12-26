import Foundation

@main
struct BuilderVerification {
    static func main() throws {
        let resources = URL(fileURLWithPath: CommandLine.arguments[1])
        let output = URL(fileURLWithPath: CommandLine.arguments[2])
        let template = try FirmwareTemplate(resources: resources)
        var collection = try JSONDecoder().decode(FilmCollection.self, from: Data(contentsOf:
            resources.appendingPathComponent("Defaults.json")))
        let previous = try JSONDecoder().decode(FilmCollection.self, from: Data(contentsOf:
            resources.appendingPathComponent("Defaults-v1.json")))
        var edited = previous
        edited.profiles[0].hue = -3
        edited.profiles[1].knots[2] += 40
        edited.profiles[2].warmth = 5
        var expected = collection
        expected.profiles[0].hue = -3
        expected.profiles[1].knots = edited.profiles[1].knots
        expected.profiles[2].warmth = 5
        precondition(edited.updatingDefaults(from: previous, to: collection).profiles == expected.profiles)
        let v2 = try JSONDecoder().decode(FilmCollection.self, from: Data(contentsOf:
            resources.appendingPathComponent("Defaults-v2.json")))
        precondition(v2.updatingDefaults(from: v2, to: collection).profiles == collection.profiles)
        let fujiControls = try collection.profiles[0].validatedControls()
        precondition(Array(fujiControls.prefix(6)) == [128, 128, 128, 128, 1, 2])
        let factory = try template.make(collection)
        precondition(factory.sha256 == template.defaultSHA256)
        precondition(factory.data.count == 24_487_666)

        collection.profiles[0].warmth = 4
        collection.profiles[0].greenTint = -3
        collection.profiles[0].saturation = 1
        collection.profiles[0].knots[1] = 2240
        let changed = try template.make(collection)
        precondition(changed.sha256 != factory.sha256)
        precondition(changed.data.count == factory.data.count)
        try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
        let file = output.appendingPathComponent("J5_0101.bin")
        try factory.data.write(to: file, options: .atomic)
        _ = try FirmwareTemplate.save(changed, to: output)
        let saved = try Data(contentsOf: file)
        precondition(saved == changed.data)
        let backups = try FileManager.default.contentsOfDirectory(at: output, includingPropertiesForKeys: nil)
            .filter { $0.pathExtension == "bak" }
        precondition(backups.count == 1)
        let backup = try Data(contentsOf: backups[0])
        precondition(backup == factory.data)
        let reference = try PhotoPreview.read(resources.appendingPathComponent("Reference.jpg"))
        let preview = try PhotoPreview.render(reference, profile: collection.profiles[0],
                                              curve: ToneCurve(collection.profiles[0]))
        precondition(preview.width == reference.width && preview.height == reference.height)
        var mix = ColorMix()
        mix[.yellow] = ColorAdjustment(hue: -14, saturation: 25)
        let mixer = SelectiveColor(mix)
        let yellow = SIMD3(0.88, 0.82, 0.35)
        let gold = mixer.apply(yellow)
        precondition(gold.x > yellow.x && gold.y < yellow.y && gold.z < yellow.z)
        for untouched in [SIMD3(0.5, 0.5, 0.5), SIMD3(0.8, 0.5, 0.2), SIMD3(0.15, 0.3, 0.8)] {
            precondition(mixer.apply(untouched) == untouched)
        }
        let savedMix = try JSONDecoder().decode(ColorMix.self, from: JSONEncoder().encode(mix))
        precondition(savedMix == mix)
        let mixedPreview = try PhotoPreview.render(reference, profile: collection.profiles[0],
                                                   curve: ToneCurve(collection.profiles[0]), mix: mix)
        precondition(mixedPreview.dataProvider?.data != preview.dataProvider?.data)
        let jpeg = output.appendingPathComponent("Color-Check.jpg")
        try PhotoPreview.writeJPEG(mixedPreview, to: jpeg)
        let reopened = try PhotoPreview.read(jpeg, fullSize: true)
        precondition(reopened.width == reference.width && reopened.height == reference.height)

        collection.profiles[0].knots = [0, 8190, 8190, 8190, 8190]
        do {
            _ = try template.make(collection)
            fatalError("Overflowing tone curve was accepted")
        } catch StudioError.invalidCurve {}
        print("Validated firmware export and backup, curve bounds, selective gold and JPEG output.")
        print(changed.sha256)
    }
}
