import AppKit
import SwiftUI
import UniformTypeIdentifiers

@MainActor
final class StudioModel: ObservableObject {
    private static let storageKey = "J5FilmStudio.Profiles.v3"
    private static let colorKey = "J5FilmStudio.PhotoColors.v1"
    @Published private(set) var defaults: FilmCollection?
    @Published private(set) var collection: FilmCollection?
    @Published private(set) var photo: CGImage?
    @Published var preview: CGImage?
    @Published private(set) var photoTitle = "J5 拍攝樣本"
    @Published var selected = 0
    @Published var compareOriginal = false
    @Published var editingMix = false
    @Published var colorBand = ColorBand.yellow
    @Published private(set) var exporting = false
    @Published private(set) var savingPhoto = false
    @Published private(set) var ready = false
    @Published private(set) var curveLimit = false
    @Published var message: String?
    @Published var exportedURL: URL?
    @Published var savedPhotoURL: URL?
    @Published private var mixes: [String: ColorMix] = [:]
    private var template: FirmwareTemplate?
    private var photoURL: URL?

    var profile: FilmProfile? { collection?.profiles[selected] }
    var mix: ColorMix { profile.flatMap { mixes[$0.id] } ?? ColorMix() }

    func load() async {
        guard defaults == nil, let resources = Bundle.main.resourceURL else { return }
        do {
            let defaults = try JSONDecoder().decode(
                FilmCollection.self, from: Data(contentsOf: resources.appendingPathComponent("Defaults.json"))
            )
            try defaults.validate()
            self.defaults = defaults
            func savedProfiles(_ key: String) -> FilmCollection? {
                guard let data = UserDefaults.standard.data(forKey: key),
                      let saved = try? JSONDecoder().decode(FilmCollection.self, from: data),
                      (try? saved.validate()) != nil else { return nil }
                return saved
            }
            let previousV2 = savedProfiles("J5FilmStudio.Profiles.v2")
            if let saved = savedProfiles(Self.storageKey) {
                collection = saved
            } else if let saved = previousV2 ?? savedProfiles("J5FilmStudio.Profiles.v1") {
                let version = previousV2 == nil ? 1 : 2
                let previous = try JSONDecoder().decode(FilmCollection.self, from: Data(contentsOf:
                    resources.appendingPathComponent("Defaults-v\(version).json")))
                try previous.validate()
                let migrated = saved.updatingDefaults(from: previous, to: defaults)
                try migrated.validate()
                UserDefaults.standard.set(try JSONEncoder().encode(migrated), forKey: Self.storageKey)
                collection = migrated
            } else {
                collection = defaults
            }
            if let data = UserDefaults.standard.data(forKey: Self.colorKey),
               let saved = try? JSONDecoder().decode([String: ColorMix].self, from: data) {
                mixes = saved
            }
            let reference = resources.appendingPathComponent("Reference.jpg")
            if let image = try? PhotoPreview.read(reference) {
                photo = image
                photoURL = reference
            }
            template = try await Task.detached { try FirmwareTemplate(resources: resources) }.value
            ready = true
        } catch {
            message = error.localizedDescription
        }
    }

    func update(_ profile: FilmProfile) {
        guard var collection, collection.profiles[selected].id == profile.id,
              collection.profiles[selected] != profile || curveLimit else { return }
        guard (try? ToneCurve(profile)) != nil else {
            curveLimit = true
            return
        }
        curveLimit = false
        collection.profiles[selected] = profile
        self.collection = collection
        exportedURL = nil
        savedPhotoURL = nil
        if let data = try? JSONEncoder().encode(collection) {
            UserDefaults.standard.set(data, forKey: Self.storageKey)
        }
    }

    func reset() {
        if let profile = defaults?.profiles[selected] { update(profile) }
    }

    func updateMix(_ adjustment: ColorAdjustment, for band: ColorBand) {
        guard let profile, mix[band] != adjustment else { return }
        var changed = mix
        changed[band] = adjustment
        mixes[profile.id] = changed.isEmpty ? nil : changed
        savedPhotoURL = nil
        if let data = try? JSONEncoder().encode(mixes) {
            UserDefaults.standard.set(data, forKey: Self.colorKey)
        }
    }

    func choosePhoto() {
        let panel = NSOpenPanel()
        panel.title = "開啟預覽照片"
        panel.allowedContentTypes = [.image]
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            photo = try PhotoPreview.read(url)
            photoURL = url
            photoTitle = url.lastPathComponent
            savedPhotoURL = nil
        } catch {
            message = error.localizedDescription
        }
    }

    func savePhoto() {
        guard let source = photoURL, let profile, !savingPhoto else { return }
        let mix = self.mix
        let panel = NSSavePanel()
        panel.title = "儲存調色照片"
        panel.allowedContentTypes = [.jpeg]
        panel.nameFieldStringValue = "\(source.deletingPathExtension().lastPathComponent)-\(profile.name).jpg"
        guard panel.runModal() == .OK, let target = panel.url else { return }
        guard source.resolvingSymlinksInPath() != target.resolvingSymlinksInPath() else {
            message = "請用其他檔名儲存調色照片。"
            return
        }
        savingPhoto = true
        savedPhotoURL = nil
        Task {
            defer { savingPhoto = false }
            do {
                try await Task.detached(priority: .userInitiated) {
                    let image = try PhotoPreview.read(source, fullSize: true)
                    let rendered = try PhotoPreview.render(image, profile: profile,
                                                           curve: ToneCurve(profile), mix: mix)
                    try PhotoPreview.writeJPEG(rendered, to: target)
                }.value
                savedPhotoURL = target
            } catch {
                message = error.localizedDescription
            }
        }
    }

    func export() {
        guard let template, let collection, !exporting else { return }
        do {
            try collection.validate()
        } catch {
            message = error.localizedDescription
            return
        }
        let panel = NSOpenPanel()
        panel.title = "選擇匯出韌體的資料夾或記憶卡"
        panel.prompt = "匯出到這裡"
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let folder = panel.url else { return }
        exporting = true
        exportedURL = nil
        Task {
            defer { exporting = false }
            do {
                exportedURL = try await Task.detached(priority: .userInitiated) {
                    try FirmwareTemplate.save(template.make(collection), to: folder)
                }.value
            } catch {
                message = error.localizedDescription
            }
        }
    }
}

@main
struct FilmStudioApp: App {
    var body: some Scene {
        WindowGroup("J5 Film Studio") {
            StudioView()
                .frame(minWidth: 915, minHeight: 660)
                .preferredColorScheme(.dark)
        }
        .defaultSize(width: 1130, height: 820)
    }
}

private struct StudioView: View {
    @StateObject private var model = StudioModel()
    private let panel = Color(red: 0.115, green: 0.12, blue: 0.13)
    private let surface = Color(red: 0.075, green: 0.08, blue: 0.09)
    private let accent = Color(red: 0.99, green: 0.65, blue: 0.40)

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider()
            HStack(alignment: .top, spacing: 20) {
                viewer
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                if let profile = model.profile {
                    editor(profile)
                        .frame(width: 321)
                }
            }
            .padding(20)
            .frame(maxHeight: .infinity)
            statusBar
        }
        .background(surface)
        .tint(accent)
        .task { await model.load() }
        .task(id: PreviewRequest(profile: model.profile, photo: model.photo.map(ObjectIdentifier.init),
                                 mix: model.mix)) {
            try? await Task.sleep(for: .milliseconds(24))
            guard !Task.isCancelled else { return }
            guard let profile = model.profile, let photo = model.photo,
                  let curve = try? ToneCurve(profile) else {
                model.preview = nil
                return
            }
            let mix = model.mix
            let render = Task.detached(priority: .userInitiated) {
                try? PhotoPreview.render(photo, profile: profile, curve: curve, mix: mix)
            }
            let image = await withTaskCancellationHandler {
                await render.value
            } onCancel: {
                render.cancel()
            }
            if !Task.isCancelled { model.preview = image }
        }
        .alert("J5 Film Studio", isPresented: Binding(
            get: { model.message != nil },
            set: { if !$0 { model.message = nil } }
        )) {
            Button("好") { model.message = nil }
        } message: {
            Text(model.message ?? "")
        }
    }

    private var header: some View {
        HStack(spacing: 13) {
            Image(systemName: "camera.aperture")
                .font(.system(size: 25, weight: .medium))
                .foregroundStyle(accent)
                .frame(width: 39, height: 39)
                .background(accent.opacity(0.12), in: RoundedRectangle(cornerRadius: 11))
            VStack(alignment: .leading, spacing: 3) {
                Text("J5 Film Studio").font(.system(size: 23, weight: .semibold))
                Text("Nikon 1 J5 · C1.01").font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary)
            }
            Spacer()
            Button("開啟照片", systemImage: "photo") { model.choosePhoto() }
                .controlSize(.large)
            Button("匯出韌體", systemImage: "square.and.arrow.down") { model.export() }
                .buttonStyle(.borderedProminent)
                .tint(accent)
                .foregroundStyle(.black)
                .controlSize(.large)
                .disabled(!model.ready || model.exporting)
                .keyboardShortcut("e", modifiers: [.command])
                .help("將全域色彩與明暗設定寫入 J5 更新檔")
        }
        .padding(.horizontal, 21)
        .padding(.vertical, 14)
    }

    private var viewer: some View {
        VStack(alignment: .leading, spacing: 11) {
            HStack {
                Text(model.photoTitle).font(.system(.subheadline, design: .monospaced)).lineLimit(1)
                Spacer()
                Picker("預覽顯示", selection: $model.compareOriginal) {
                    Text("原色").tag(true)
                    Text("調整後").tag(false)
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .frame(width: 142)
            }
            ZStack {
                Color.black.opacity(0.4)
                if let image = (model.compareOriginal ? model.photo : (model.preview ?? model.photo)) {
                    Image(decorative: image, scale: 1)
                        .resizable()
                        .scaledToFit()
                        .accessibilityLabel(model.compareOriginal ? "原始照片" : "風格預覽")
                } else {
                    Button("開啟照片以預覽") { model.choosePhoto() }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .clipShape(RoundedRectangle(cornerRadius: 11))
            .overlay(RoundedRectangle(cornerRadius: 11).strokeBorder(.white.opacity(0.09)))
            if let profile = model.profile {
                VStack(alignment: .leading, spacing: 6) {
                    Text("階調曲線").font(.subheadline.weight(.medium))
                    curvePlot(profile)
                        .frame(height: 105)
                    HStack {
                        Text("陰影")
                        Spacer()
                        Text("高光")
                    }
                    .font(.caption)
                    .foregroundStyle(.secondary)
                }
                .padding(12)
                .background(panel, in: RoundedRectangle(cornerRadius: 9))
            }
            Text((model.editingMix || !model.mix.isEmpty)
                 ? "分色套用在預覽和儲存的 JPEG。匯出韌體採用全域和明暗設定。"
                 : "預覽依照載入的照片近似呈現，成片以 J5 實拍 JPEG 為準。")
                .foregroundStyle(.secondary)
                .font(.caption)
        }
    }

    private func curvePlot(_ profile: FilmProfile) -> some View {
        let values = (try? ToneCurve(profile).lookup) ?? []
        return Canvas { context, size in
            for fraction in [0.25, 0.5, 0.75] {
                let x = size.width * fraction, y = size.height * fraction
                var grid = Path()
                grid.move(to: CGPoint(x: x, y: 0))
                grid.addLine(to: CGPoint(x: x, y: size.height))
                grid.move(to: CGPoint(x: 0, y: y))
                grid.addLine(to: CGPoint(x: size.width, y: y))
                context.stroke(grid, with: .color(.white.opacity(0.10)), lineWidth: 1)
            }
            var diagonal = Path()
            diagonal.move(to: CGPoint(x: 0, y: size.height))
            diagonal.addLine(to: CGPoint(x: size.width, y: 0))
            context.stroke(diagonal, with: .color(.white.opacity(0.32)),
                           style: StrokeStyle(lineWidth: 1, dash: [3, 4]))
            guard !values.isEmpty else { return }
            var trace = Path()
            for sample in 0...128 {
                let x = Double(sample) / 128
                let y = Double(values[min(8191, sample*64)]) / 8190
                let point = CGPoint(x: x*size.width, y: (1-y)*size.height)
                if sample == 0 { trace.move(to: point) } else { trace.addLine(to: point) }
            }
            context.stroke(trace, with: .color(accent), style: StrokeStyle(lineWidth: 2.3, lineCap: .round))
            for i in profile.knots.indices {
                let point = CGPoint(x: Double(i)*size.width/4,
                                    y: (1-Double(profile.knots[i])/8190)*size.height)
                context.fill(Path(ellipseIn: CGRect(x: point.x-3.2, y: point.y-3.2, width: 6.4, height: 6.4)),
                             with: .color(accent))
            }
        }
        .padding(4)
        .accessibilityLabel("五個可調階調點的曲線")
    }

    private func editor(_ profile: FilmProfile) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Picker("風格", selection: $model.selected) {
                ForEach(Array((model.collection?.profiles ?? []).enumerated()), id: \.element.id) { index, item in
                    Text(item.name).tag(index)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            Picker("調整範圍", selection: $model.editingMix) {
                Text("全域").tag(false)
                Text("分色").tag(true)
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            ScrollView {
                if model.editingMix {
                    colorMixEditor
                        .padding(14)
                } else {
                    VStack(alignment: .leading, spacing: 9) {
                        HStack {
                            Text("色彩").font(.headline)
                            Spacer()
                            Button("回復預設") { model.reset() }
                                .buttonStyle(.borderless)
                                .font(.caption)
                        }
                        colorSlider("飽和度", profile, \.saturation, -3...3)
                        colorSlider("色相", profile, \.hue, -3...3)
                        colorSlider("暖度", profile, \.warmth, -6...6)
                        colorSlider("偏綠", profile, \.greenTint, -6...6)
                            .help("正值偏綠，負值偏洋紅")
                        Divider().padding(.vertical, 5)
                        Text("明暗").font(.headline)
                        colorSlider("對比", profile, \.contrast, -3...3)
                        colorSlider("亮度", profile, \.brightness, -1...1)
                        ForEach(Array(["黑位", "暗部", "中間調", "高光", "白位"].enumerated()), id: \.offset) { index, label in
                            pointSlider(label, profile, index)
                        }
                    }
                    .padding(14)
                }
            }
            .background(panel, in: RoundedRectangle(cornerRadius: 10))
        }
    }

    private var colorMixEditor: some View {
        let band = model.colorBand
        return VStack(alignment: .leading, spacing: 16) {
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 6), count: 4),
                      spacing: 6) {
                ForEach(ColorBand.allCases, id: \.self) { color in
                    Button {
                        model.colorBand = color
                    } label: {
                        HStack(spacing: 4) {
                            Circle()
                                .fill(Color(hue: Double(color.degrees) / 360, saturation: 0.84, brightness: 0.95))
                                .frame(width: 9, height: 9)
                            Text(color.title)
                                .font(.caption)
                        }
                        .frame(maxWidth: .infinity, minHeight: 29)
                        .background((band == color ? Color.white.opacity(0.14) : Color.black.opacity(0.20)),
                                    in: RoundedRectangle(cornerRadius: 6))
                        .overlay {
                            RoundedRectangle(cornerRadius: 6)
                                .strokeBorder(band == color ? accent : .clear, lineWidth: 1)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(band == color ? .isSelected : [])
                }
            }
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text(band.title).font(.headline)
                    Spacer()
                    Button("重設此色") { model.updateMix(ColorAdjustment(), for: band) }
                        .buttonStyle(.borderless)
                        .font(.caption)
                        .disabled(model.mix[band] == ColorAdjustment())
                }
                mixSlider("色相", key: \.hue, range: ColorAdjustment.hueRange, unit: "°")
                mixSlider("飽和度", key: \.saturation, range: ColorAdjustment.saturationRange, unit: "%")
                if band == .yellow || band == .orange {
                    Text(band == .yellow
                         ? "色相往左偏金橙，往右偏黃綠。"
                         : "色相往右偏金黃，往左偏紅。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            Divider()
            Button("儲存照片…", systemImage: "square.and.arrow.down") { model.savePhoto() }
                .disabled(model.photo == nil || model.savingPhoto)
        }
    }

    private func mixSlider(_ label: String, key: WritableKeyPath<ColorAdjustment, Int>,
                           range: ClosedRange<Int>, unit: String) -> some View {
        let color = model.colorBand
        let value = model.mix[color][keyPath: key]
        return slider(label, value: "\(value > 0 ? "+" : "")\(value)\(unit)", binding: Binding(
            get: { Double(model.mix[color][keyPath: key]) },
            set: { changed in
                var adjustment = model.mix[color]
                adjustment[keyPath: key] = Int(changed.rounded())
                model.updateMix(adjustment, for: color)
                model.compareOriginal = false
            }
        ), range: Double(range.lowerBound)...Double(range.upperBound))
    }

    private func colorSlider(_ label: String, _ profile: FilmProfile,
                             _ key: WritableKeyPath<FilmProfile, Int>, _ range: ClosedRange<Double>) -> some View {
        let value = profile[keyPath: key]
        return slider(label, value: value > 0 ? "+\(value)" : "\(value)", binding: Binding(
            get: { Double(model.profile?[keyPath: key] ?? value) },
            set: { changed in
                guard var active = model.profile, active.id == profile.id else { return }
                active[keyPath: key] = Int(changed.rounded())
                model.update(active)
            }
        ), range: range, step: 1)
    }

    private func pointSlider(_ label: String, _ profile: FilmProfile, _ index: Int) -> some View {
        let lower = index > 0 ? profile.knots[index-1] : 0
        let upper = index < 4 ? profile.knots[index+1] : 8190
        let value = profile.knots[index]
        return slider(label, value: String(format: "%.1f%%", Double(value)*100/8192), binding: Binding(
            get: { Double(model.profile?.knots[index] ?? value) },
            set: { changed in
                guard var active = model.profile, active.id == profile.id else { return }
                active.knots[index] = max(lower, min(upper, Int(changed.rounded())))
                model.update(active)
            }
        ), range: Double(lower)...Double(max(lower + 1, upper)))
        .disabled(lower == upper)
    }

    private func slider(_ label: String, value: String, binding: Binding<Double>,
                        range: ClosedRange<Double>, step: Double? = nil) -> some View {
        HStack(spacing: 8) {
            Text(label).font(.subheadline).frame(width: 57, alignment: .leading)
            Group {
                if let step {
                    Slider(value: binding, in: range, step: step) { Text(label) }
                } else {
                    // Thousands of discrete marks stall SwiftUI layout when switching profiles.
                    // The binding still rounds the continuous value to a J5 curve coordinate.
                    Slider(value: binding, in: range) { Text(label) }
                }
            }
            .labelsHidden()
            .accessibilityValue(value)
            Text(value)
                .font(.system(.caption, design: .monospaced))
                .foregroundStyle(.secondary)
                .frame(width: 52, alignment: .trailing)
        }
    }

    private var statusBar: some View {
        HStack(spacing: 8) {
            if model.exporting {
                ProgressView().controlSize(.small)
                Text("正在製作與校驗更新檔")
            } else if model.savingPhoto {
                ProgressView().controlSize(.small)
                Text("正在儲存 JPEG")
            } else if let url = model.savedPhotoURL ?? model.exportedURL {
                Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
                Text("\(model.savedPhotoURL == nil ? "已校驗" : "已儲存") \(url.lastPathComponent)")
                Spacer()
                Button("在 Finder 顯示") { NSWorkspace.shared.activateFileViewerSelecting([url]) }
                    .buttonStyle(.borderless)
            } else if model.curveLimit {
                Text("已達 J5 曲線可用範圍，可先調整相鄰的階調點。")
            } else {
                Text(model.ready ? "匯出 J5_0101.bin" : "正在核對 J5 韌體底稿")
            }
            Spacer(minLength: 0)
        }
        .font(.caption)
        .foregroundStyle(.secondary)
        .padding(.horizontal, 20)
        .padding(.vertical, 9)
        .background(panel)
    }
}

private struct PreviewRequest: Equatable {
    let profile: FilmProfile?
    let photo: ObjectIdentifier?
    let mix: ColorMix
}
