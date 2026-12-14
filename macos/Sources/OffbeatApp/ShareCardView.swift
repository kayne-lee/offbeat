import AppKit
import SwiftUI
import UniformTypeIdentifiers
import OffbeatCore

/// Privacy-safe daily summary card exporter (Copy PNG, Save PNG, native ShareLink at 2× DPI).
/// Contains only the formatted date, aggregate metrics, sleep stages bar, and Offbeat watermark —
/// zero local file paths, database names, device IDs, or personal identifiers.
struct ShareCardSheet: View {
    let day: DayMetric
    let stages: SleepStagesDetail?

    @Environment(\.dismiss) private var dismiss
    @State private var renderedPNG: ShareCardPNG?
    @State private var previewImage: NSImage?
    @State private var feedbackMessage: String?
    @State private var errorMessage: String?

    private struct RenderKey: Equatable {
        let day: DayMetric
        let stages: SleepStagesDetail?
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Share summary card")
                        .font(.system(size: 17, weight: .semibold))
                        .tracking(-0.2)
                        .foregroundStyle(OffbeatTheme.fg)
                    Text("Privacy-safe 2× PNG · no paths, device IDs, or personal identifiers.")
                        .font(.system(size: 12.5))
                        .foregroundStyle(OffbeatTheme.muted)
                }
                Spacer()
                Button("Done") { dismiss() }
                    .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                    .keyboardShortcut(.cancelAction)
            }

            ShareCardCanvas(day: day, stages: stages)
                .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(OffbeatTheme.border, lineWidth: 1)
                )
                .shadow(color: Color.black.opacity(0.24), radius: 18, y: 8)

            if let errorMessage {
                Text(errorMessage)
                    .font(.system(size: 12.5))
                    .foregroundStyle(OffbeatTheme.red)
            }

            HStack(spacing: 10) {
                Button {
                    copyPNG()
                } label: {
                    Label(feedbackMessage == "Copied" ? "Copied PNG" : "Copy PNG", systemImage: feedbackMessage == "Copied" ? "checkmark" : "doc.on.doc")
                }
                .buttonStyle(OffbeatPillButtonStyle(variant: .dark, compact: true))
                .disabled(renderedPNG == nil)

                Button {
                    savePNG()
                } label: {
                    Label(feedbackMessage == "Saved" ? "Saved PNG" : "Save PNG…", systemImage: feedbackMessage == "Saved" ? "checkmark" : "square.and.arrow.down")
                }
                .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                .disabled(renderedPNG == nil)

                if let renderedPNG, let previewImage {
                    ShareLink(
                        item: renderedPNG,
                        preview: SharePreview(
                            "Offbeat · \(Formatters.longDate(day.date))",
                            image: Image(nsImage: previewImage)
                        )
                    ) {
                        Label("Share", systemImage: "square.and.arrow.up")
                    }
                    .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                }

                Spacer()

                Text("offbeat-\(day.date).png")
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        }
        .padding(24)
        .frame(width: 768)
        .background(OffbeatTheme.bg)
        .task(id: RenderKey(day: day, stages: stages)) {
            renderCard()
        }
    }

    @MainActor
    private func renderCard() {
        let renderer = ImageRenderer(content: ShareCardCanvas(day: day, stages: stages))
        renderer.scale = 2.0
        renderer.isOpaque = true
        guard let cgImage = renderer.cgImage else {
            errorMessage = "Could not render share card."
            return
        }
        let rep = NSBitmapImageRep(cgImage: cgImage)
        guard let pngData = rep.representation(using: .png, properties: [:]) else {
            errorMessage = "Could not encode PNG."
            return
        }
        renderedPNG = ShareCardPNG(data: pngData, filename: "offbeat-\(day.date).png")
        previewImage = NSImage(cgImage: cgImage, size: NSSize(width: ShareCardCanvas.width, height: ShareCardCanvas.height))
        errorMessage = nil
    }

    @MainActor
    private func copyPNG() {
        guard let png = renderedPNG else { return }
        let pb = NSPasteboard.general
        pb.clearContents()
        pb.setData(png.data, forType: .png)
        flashFeedback("Copied")
    }

    @MainActor
    private func savePNG() {
        guard let png = renderedPNG else { return }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.png]
        panel.canCreateDirectories = true
        panel.nameFieldStringValue = png.filename
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            try png.data.write(to: url, options: .atomic)
            errorMessage = nil
            flashFeedback("Saved")
        } catch {
            errorMessage = "Failed to save PNG: \(error.localizedDescription)"
        }
    }

    @MainActor
    private func flashFeedback(_ label: String) {
        feedbackMessage = label
        Task {
            try? await Task.sleep(for: .seconds(2))
            if feedbackMessage == label {
                feedbackMessage = nil
            }
        }
    }
}

// MARK: - Transferable PNG Payload for ShareLink

private struct ShareCardPNG: Transferable {
    let data: Data
    let filename: String

    static var transferRepresentation: some TransferRepresentation {
        DataRepresentation(exportedContentType: .png) { item in
            item.data
        }
        .suggestedFileName { $0.filename }
    }
}

// MARK: - Privacy-Safe Editorial Card Canvas (matches frontend/src/shareCard.ts)

private struct ShareCardCanvas: View {
    static let width: CGFloat = 720
    static let height: CGFloat = 378

    let day: DayMetric
    let stages: SleepStagesDetail?

    private let ink = Color(red: 246 / 255, green: 247 / 255, blue: 249 / 255)
    private let muted = Color(red: 150 / 255, green: 156 / 255, blue: 168 / 255)
    private let subtle = Color(red: 128 / 255, green: 134 / 255, blue: 148 / 255)
    private let legendInk = Color(red: 218 / 255, green: 218 / 255, blue: 218 / 255)

    private var accentColor: Color {
        switch day.recoveryBand {
        case .recovered: return Color(red: 48 / 255, green: 209 / 255, blue: 88 / 255)
        case .steady: return Color(red: 255 / 255, green: 179 / 255, blue: 64 / 255)
        case .runDown: return Color(red: 255 / 255, green: 105 / 255, blue: 97 / 255)
        case nil: return Color(red: 61 / 255, green: 143 / 255, blue: 212 / 255)
        }
    }

    private var stageTotals: (deep: Double, rem: Double, light: Double, wake: Double)? {
        if let stages, stages.available, let t = stages.totalsMin {
            return (t.deep ?? 0, t.rem ?? 0, t.light ?? 0, t.wake ?? 0)
        }
        if day.hasSleepStages {
            return (day.deepMin ?? 0, day.remMin ?? 0, day.lightMin ?? 0, day.wakeMin ?? 0)
        }
        return nil
    }

    private var hasEpochs: Bool {
        stages?.available == true && !(stages?.epochs.isEmpty ?? true)
    }

    var body: some View {
        ZStack {
            LinearGradient(
                colors: [
                    Color(red: 13 / 255, green: 15 / 255, blue: 20 / 255),
                    Color(red: 20 / 255, green: 24 / 255, blue: 33 / 255)
                ],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )

            RadialGradient(
                colors: [accentColor.opacity(0.16), Color.clear],
                center: UnitPoint(x: 0.18, y: 0.18),
                startRadius: 12,
                endRadius: 340
            )

            VStack(alignment: .leading, spacing: 16) {
                headerRow

                Rectangle()
                    .fill(Color.white.opacity(0.08))
                    .frame(height: 1)

                statsGrid

                if hasEpochs || stageTotals != nil {
                    stagesStrip
                }

                Spacer(minLength: 0)

                footerRow
            }
            .padding(.horizontal, 26)
            .padding(.vertical, 22)
            .background(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .fill(Color.white.opacity(0.035))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .strokeBorder(Color.white.opacity(0.10), lineWidth: 1)
            )
            .padding(24)
        }
        .frame(width: Self.width, height: Self.height)
    }

    private var headerRow: some View {
        HStack(alignment: .center) {
            Text(Formatters.longDate(day.date))
                .font(.system(size: 20, weight: .medium))
                .tracking(-0.4)
                .foregroundStyle(ink)

            Spacer()

            if let band = day.recoveryBand {
                HStack(spacing: 6) {
                    Circle()
                        .fill(accentColor)
                        .frame(width: 6, height: 6)
                        .accessibilityHidden(true)
                    Text(band.rawValue.uppercased())
                        .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                        .foregroundStyle(accentColor)
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 5)
                .background(Capsule().fill(accentColor.opacity(0.15)))
                .overlay(Capsule().strokeBorder(accentColor.opacity(0.40), lineWidth: 1))
            }
        }
    }

    private var statsGrid: some View {
        let sleepSub: String = {
            if let perf = day.sleepPerf { return "\(Int(perf.rounded()))% of need" }
            if let s = day.sleepStart, let e = day.sleepEnd { return "\(s)–\(e)" }
            return "—"
        }()

        return HStack(spacing: 12) {
            statTile(
                label: "RECOVERY",
                value: day.recovery.map { "\(Int($0.rounded()))" } ?? "-",
                unit: day.recovery != nil ? "%" : nil,
                sub: day.recoveryBand?.rawValue ?? "—",
                accent: accentColor
            )
            statTile(
                label: "SLEEP",
                value: Formatters.hoursMinutes(day.asleepH),
                unit: nil,
                sub: sleepSub,
                accent: nil
            )
            statTile(
                label: "HRV",
                value: Formatters.number(day.hrvMs),
                unit: day.hrvMs != nil ? "ms" : nil,
                sub: day.restingHr.map { "RHR \(Formatters.number($0)) bpm" } ?? "—",
                accent: nil
            )
            statTile(
                label: "STRAIN",
                value: Formatters.number(day.strain, decimals: 1),
                unit: nil,
                sub: day.maxHr.map { "max \($0) bpm" } ?? "—",
                accent: nil
            )
        }
    }

    private func statTile(label: String, value: String, unit: String?, sub: String, accent: Color?) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(label)
                .font(.system(size: 10, weight: .medium, design: .monospaced))
                .foregroundStyle(muted)

            HStack(alignment: .firstTextBaseline, spacing: 2) {
                Text(value)
                    .font(.system(size: 28, weight: .medium))
                    .tracking(-0.8)
                    .monospacedDigit()
                    .foregroundStyle(accent ?? ink)
                    .lineLimit(1)
                    .minimumScaleFactor(0.75)
                if let unit {
                    Text(unit)
                        .font(.system(size: 13.5, weight: .regular))
                        .foregroundStyle(muted)
                }
            }

            Text(sub)
                .font(.system(size: 10.5, design: .monospaced))
                .foregroundStyle(muted)
                .lineLimit(1)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(Color.white.opacity(0.04))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(accent?.opacity(0.28) ?? Color.white.opacity(0.07), lineWidth: 1)
        )
    }

    private var stagesStrip: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("SLEEP STAGES")
                .font(.system(size: 10, weight: .medium, design: .monospaced))
                .foregroundStyle(muted)

            Group {
                if hasEpochs, let stages {
                    Canvas { ctx, size in
                        let epochS = max(1, stages.epochSeconds ?? 30)
                        let t0 = Double(stages.sleepStart ?? stages.epochs.first?.t ?? 0)
                        let t1 = Double(stages.sleepEnd ?? ((stages.epochs.last?.t ?? 0) + epochS))
                        let span = max(1.0, t1 - t0)
                        for e in stages.epochs {
                            let x = (Double(e.t) - t0) / span * size.width
                            let w = max(1.2, (Double(epochS) / span) * size.width + 0.4)
                            ctx.fill(Path(CGRect(x: x, y: 0, width: w, height: size.height)), with: .color(stageColor(e.stage)))
                        }
                    }
                } else if let t = stageTotals {
                    Canvas { ctx, size in
                        let sum = max(1.0, t.deep + t.rem + t.light + t.wake)
                        let segs: [(Color, Double)] = [
                            (OffbeatTheme.stageDeep, t.deep),
                            (OffbeatTheme.stageRem, t.rem),
                            (OffbeatTheme.stageLight, t.light),
                            (OffbeatTheme.stageWake, t.wake)
                        ].filter { $0.1 > 0 }
                        var x: CGFloat = 0
                        for (color, mins) in segs {
                            let w = size.width * (mins / sum)
                            if w > 0.5 {
                                ctx.fill(Path(CGRect(x: x, y: 0, width: w, height: size.height)), with: .color(color))
                                x += w
                            }
                        }
                    }
                }
            }
            .frame(height: 20)
            .background(Color.white.opacity(0.06))
            .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))

            if let t = stageTotals {
                let sum = max(1.0, t.deep + t.rem + t.light + t.wake)
                let items: [(String, Color, Double)] = [
                    ("Deep", OffbeatTheme.stageDeep, t.deep),
                    ("REM", OffbeatTheme.stageRem, t.rem),
                    ("Light", OffbeatTheme.stageLight, t.light),
                    ("Wake", OffbeatTheme.stageWake, t.wake)
                ]
                HStack(spacing: 18) {
                    ForEach(items, id: \.0) { label, color, mins in
                        let pct = Int(((mins / sum) * 100.0).rounded())
                        HStack(spacing: 5) {
                            RoundedRectangle(cornerRadius: 2)
                                .fill(color)
                                .frame(width: 7, height: 7)
                                .accessibilityHidden(true)
                            Text("\(label) \(Formatters.minutes(mins)) (\(pct)%)")
                                .font(.system(size: 10.5, design: .monospaced))
                                .foregroundStyle(legendInk)
                        }
                    }
                    Spacer()
                }
            }
        }
    }

    private var footerRow: some View {
        HStack(spacing: 8) {
            ShareCardMark()
                .frame(width: 18, height: 18)
                .accessibilityHidden(true)
            Text("offbeat")
                .font(.system(size: 14, weight: .medium))
                .tracking(-0.3)
                .foregroundStyle(ink)
            Spacer()
            Text("local · on-device")
                .font(.system(size: 10.5, design: .monospaced))
                .foregroundStyle(subtle)
        }
    }

    private func stageColor(_ raw: String) -> Color {
        switch raw.lowercased() {
        case "wake": return OffbeatTheme.stageWake
        case "rem": return OffbeatTheme.stageRem
        case "deep": return OffbeatTheme.stageDeep
        default: return OffbeatTheme.stageLight
        }
    }
}

private struct ShareCardMark: View {
    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 4.5, style: .continuous)
                .fill(Color(red: 246 / 255, green: 247 / 255, blue: 249 / 255))
            Canvas { ctx, size in
                let sx = size.width / 24.0
                let sy = size.height / 24.0
                var p = Path()
                p.move(to: CGPoint(x: 4 * sx, y: 13 * sy))
                p.addLine(to: CGPoint(x: 8 * sx, y: 13 * sy))
                p.addLine(to: CGPoint(x: 10.5 * sx, y: 7 * sy))
                p.addLine(to: CGPoint(x: 13.5 * sx, y: 17 * sy))
                p.addLine(to: CGPoint(x: 16 * sx, y: 13 * sy))
                p.addLine(to: CGPoint(x: 20 * sx, y: 13 * sy))
                ctx.stroke(
                    p,
                    with: .color(Color(red: 13 / 255, green: 15 / 255, blue: 20 / 255)),
                    style: StrokeStyle(lineWidth: 1.8, lineCap: .round, lineJoin: .round)
                )
            }
        }
    }
}
