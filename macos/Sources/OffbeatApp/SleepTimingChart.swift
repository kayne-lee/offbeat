import Charts
import SwiftUI
import OffbeatCore

struct SleepTimingChart: View {
    let days: [DayMetric]
    let onPick: (String) -> Void

    @State private var hovered: NightBar?

    private struct NightBar: Identifiable, Equatable {
        let id: String
        let date: Date
        let sleepStart: String
        let sleepEnd: String
        let bedMin: Double
        let wakeMin: Double
        let isWhoop: Bool
    }

    private struct Spread {
        let mean: Double
        let sd: Double
    }

    var body: some View {
        let nights = extractNights(days)
        let bed = Self.spread(nights.map(\.bedMin))
        let wake = Self.spread(nights.map(\.wakeMin))
        let bounds = yBounds(for: nights)
        let tickValues = Self.tickMinutes(lo: bounds.lo, hi: bounds.hi)

        OffbeatPanel(
            title: "Sleep timing",
            right: {
                VStack(alignment: .trailing, spacing: 2) {
                    if let bed, let wake {
                        Text("bedtime ±\(Int(bed.sd.rounded()))m, \(Self.consistencyWord(bed.sd))")
                        Text("wake ±\(Int(wake.sd.rounded()))m, \(Self.consistencyWord(wake.sd))")
                    } else {
                        Text("needs two nights")
                    }
                }
                .font(.system(size: 11.5, design: .monospaced))
                .foregroundStyle(OffbeatTheme.muted)
            }
        ) {
            VStack(alignment: .leading, spacing: 14) {
                headline(bed: bed, wake: wake)

                if nights.isEmpty {
                    Text("No nights in this range yet.")
                        .font(.system(size: 14))
                        .foregroundStyle(OffbeatTheme.muted)
                        .frame(maxWidth: .infinity)
                        .frame(height: 185)
                        .background(
                            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                                .fill(OffbeatTheme.surface2)
                        )
                } else {
                    // Negate minutes so evening bedtimes sit near the top and wake times sit lower, matching SleepTiming.tsx.
                    Chart {
                        ForEach(nights) { night in
                            let baseOpacity: Double = night.isWhoop ? 0.45 : 1.0
                            let dimFactor: Double = (hovered != nil && hovered?.id != night.id) ? 0.35 : 1.0
                            BarMark(
                                x: .value("Date", night.date, unit: .day),
                                yStart: .value("Wake", -night.wakeMin),
                                yEnd: .value("Bedtime", -night.bedMin)
                            )
                            .foregroundStyle(OffbeatTheme.accent.opacity(baseOpacity * dimFactor))
                            .cornerRadius(nights.count > 90 ? 1 : 3)
                        }
                        if let bed {
                            RuleMark(y: .value("Mean bedtime", -bed.mean))
                                .foregroundStyle(OffbeatTheme.muted)
                                .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 4]))
                        }
                        if let wake {
                            RuleMark(y: .value("Mean wake", -wake.mean))
                                .foregroundStyle(OffbeatTheme.muted)
                                .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 4]))
                        }
                        if let hovered {
                            RuleMark(x: .value("Selected", hovered.date, unit: .day))
                                .foregroundStyle(OffbeatTheme.muted.opacity(0.7))
                                .lineStyle(StrokeStyle(lineWidth: 1))
                        }
                    }
                    .chartYScale(domain: (-bounds.hi)...(-bounds.lo))
                    .chartXAxis {
                        AxisMarks(values: .automatic(desiredCount: 5)) {
                            AxisValueLabel()
                                .font(.system(size: 10.5, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.muted)
                        }
                    }
                    .chartYAxis {
                        AxisMarks(position: .leading, values: tickValues.map { -$0 }) { value in
                            AxisGridLine(stroke: StrokeStyle(lineWidth: 0.75, dash: [2, 3]))
                                .foregroundStyle(OffbeatTheme.border)
                            AxisValueLabel {
                                if let v = value.as(Double.self) {
                                    Text(Self.formatNightMinutes(-v))
                                        .font(.system(size: 10.5, design: .monospaced))
                                        .foregroundStyle(OffbeatTheme.muted)
                                }
                            }
                        }
                    }
                    .chartOverlay { proxy in
                        ChartInteractiveOverlay(
                            proxy: proxy,
                            items: nights,
                            hovered: $hovered,
                            itemDate: \.date,
                            isDayUnit: true,
                            label: { "\(Formatters.shortDate($0.id)) · \($0.sleepStart)–\($0.sleepEnd)\($0.isWhoop ? " · WHOOP" : "")" },
                            onPick: { onPick($0.id) }
                        )
                    }
                    .frame(height: 185)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(accessibilitySummary(bed: bed, wake: wake, count: nights.count))
                }
            }
            .padding(22)
        }
        .onChange(of: days) { _, _ in
            hovered = nil
        }
    }

    // MARK: - Subviews

    private func headline(bed: Spread?, wake: Spread?) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            if let bed, let wake {
                Text(Self.formatNightMinutes(bed.mean))
                    .font(.system(size: 34, weight: .regular))
                    .tracking(-1.1)
                    .monospacedDigit()
                    .foregroundStyle(OffbeatTheme.fg)
                Text("to")
                    .font(.system(size: 15))
                    .foregroundStyle(OffbeatTheme.muted)
                Text(Self.formatNightMinutes(wake.mean))
                    .font(.system(size: 34, weight: .regular))
                    .tracking(-1.1)
                    .monospacedDigit()
                    .foregroundStyle(OffbeatTheme.fg)
            } else {
                Text("-")
                    .font(.system(size: 34, weight: .regular))
                    .foregroundStyle(OffbeatTheme.fg)
            }
        }
    }

    // MARK: - Helpers

    private func extractNights(_ days: [DayMetric]) -> [NightBar] {
        days.compactMap { d in
            guard let date = d.parsedDate,
                  let startStr = d.sleepStart,
                  let endStr = d.sleepEnd,
                  let a = Self.nightMinutes(startStr),
                  let b = Self.nightMinutes(endStr),
                  b > a else {
                return nil
            }
            return NightBar(
                id: d.date,
                date: date,
                sleepStart: startStr,
                sleepEnd: endStr,
                bedMin: a,
                wakeMin: b,
                isWhoop: d.source == "whoop"
            )
        }
    }

    private func yBounds(for nights: [NightBar]) -> (lo: Double, hi: Double) {
        guard let minBed = nights.map(\.bedMin).min(),
              let maxWake = nights.map(\.wakeMin).max() else {
            return (-120, 480)
        }
        let lo = floor((minBed - 30.0) / 60.0) * 60.0
        let hi = ceil((maxWake + 30.0) / 60.0) * 60.0
        return (lo, max(lo + 60.0, hi))
    }

    private func accessibilitySummary(bed: Spread?, wake: Spread?, count: Int) -> String {
        guard let bed, let wake else {
            return "Sleep timing over \(days.count) days, \(count) recorded nights."
        }
        return "Sleep timing over \(days.count) days: average bedtime \(Self.formatNightMinutes(bed.mean)), varying by plus or minus \(Int(bed.sd.rounded())) minutes, \(Self.consistencyWord(bed.sd)); average wake \(Self.formatNightMinutes(wake.mean)), varying by plus or minus \(Int(wake.sd.rounded())) minutes, \(Self.consistencyWord(wake.sd))."
    }

    /// Parses "HH:MM" as minutes relative to midnight; 16:00–23:59 map to negative values so nights stay contiguous across midnight.
    static func nightMinutes(_ hhmm: String?) -> Double? {
        guard let hhmm else { return nil }
        let parts = hhmm.split(separator: ":")
        guard parts.count == 2,
              let h = Int(parts[0]),
              let m = Int(parts[1]),
              (0..<24).contains(h),
              (0..<60).contains(m) else {
            return nil
        }
        let mins = h * 60 + m
        return Double(mins >= 16 * 60 ? mins - 24 * 60 : mins)
    }

    static func formatNightMinutes(_ value: Double) -> String {
        let mins = ((Int(value.rounded()) % 1440) + 1440) % 1440
        return String(format: "%02d:%02d", mins / 60, mins % 60)
    }

    static func consistencyWord(_ sd: Double) -> String {
        sd <= 30 ? "steady" : sd <= 60 ? "fairly regular" : "irregular"
    }

    private static func spread(_ values: [Double]) -> Spread? {
        guard values.count >= 2 else { return nil }
        let mean = values.reduce(0.0, +) / Double(values.count)
        let variance = values.reduce(0.0) { $0 + ($1 - mean) * ($1 - mean) } / Double(values.count - 1)
        return Spread(mean: mean, sd: sqrt(variance))
    }

    private static func tickMinutes(lo: Double, hi: Double) -> [Double] {
        let span = hi - lo
        let step: Double = span > 12 * 60 ? 240 : (span > 6 * 60 ? 120 : 60)
        var ticks: [Double] = []
        var m = ceil(lo / step) * step
        while m <= hi + 0.001 {
            ticks.append(m)
            m += step
        }
        return ticks
    }
}

struct ChartInteractiveOverlay<Item: Identifiable>: View {
    let proxy: ChartProxy
    let items: [Item]
    @Binding var hovered: Item?
    let itemDate: (Item) -> Date
    let isDayUnit: Bool
    let label: (Item) -> String
    let onPick: (Item) -> Void

    var body: some View {
        GeometryReader { geo in
            if let anchor = proxy.plotFrame {
                let plotArea = geo[anchor]
                ZStack(alignment: .topLeading) {
                    Rectangle()
                        .fill(.clear)
                        .contentShape(Rectangle())
                        .onContinuousHover { phase in
                            switch phase {
                            case .active(let loc):
                                hovered = nearestItem(at: loc, in: plotArea)
                            case .ended:
                                hovered = nil
                            }
                        }
                        .gesture(
                            SpatialTapGesture().onEnded { value in
                                if let picked = nearestItem(at: value.location, in: plotArea) ?? hovered {
                                    hovered = nil
                                    onPick(picked)
                                }
                            }
                        )

                    if let hovered, let rawX = tooltipX(for: hovered) {
                        let text = label(hovered)
                        let halfW = CGFloat(text.count) * 3.7 + 14
                        let xPos = plotArea.width > halfW * 2
                            ? min(max(plotArea.minX + rawX, plotArea.minX + halfW), plotArea.maxX - halfW)
                            : plotArea.midX
                        ChartTooltipPill(text: text)
                            .position(x: xPos, y: max(14, plotArea.minY + 14))
                            .allowsHitTesting(false)
                    }
                }
            }
        }
    }

    private func nearestItem(at location: CGPoint, in plotArea: CGRect) -> Item? {
        guard location.x >= plotArea.minX, location.x <= plotArea.maxX,
              location.y >= plotArea.minY, location.y <= plotArea.maxY else {
            return nil
        }
        let plotX = location.x - plotArea.origin.x
        guard let targetDate = proxy.value(atX: plotX, as: Date.self) else { return nil }
        // Day-unit bars span [00:00, 24:00); compare against noon so any pointer inside a bar hits that day.
        let centerOffset: TimeInterval = isDayUnit ? 43_200 : 0
        return items.min {
            abs(itemDate($0).addingTimeInterval(centerOffset).timeIntervalSince(targetDate))
                < abs(itemDate($1).addingTimeInterval(centerOffset).timeIntervalSince(targetDate))
        }
    }

    private func tooltipX(for item: Item) -> CGFloat? {
        let d = itemDate(item)
        if isDayUnit {
            return proxy.position(forX: d.addingTimeInterval(43_200)) ?? proxy.position(forX: d)
        }
        return proxy.position(forX: d)
    }
}

struct ChartTooltipPill: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 11.5, weight: .medium, design: .monospaced))
            .foregroundStyle(OffbeatTheme.pillFg)
            .lineLimit(1)
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .fill(OffbeatTheme.pillBg)
            )
            .shadow(color: Color.black.opacity(0.18), radius: 6, y: 2)
    }
}
