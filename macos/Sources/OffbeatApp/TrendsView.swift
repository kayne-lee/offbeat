import Charts
import SwiftUI
import OffbeatCore

struct TrendsView: View {
    @Bindable var store: AppStore
    @State private var range: RangeOption = .d30

    private enum RangeOption: Int, CaseIterable, Identifiable {
        case d7 = 7
        case d30 = 30
        case d90 = 90
        case y1 = 365

        var id: Int { rawValue }
        var label: String { self == .y1 ? "1y" : "\(rawValue)d" }
        var lede: String {
            self == .y1
                ? "The last year against your average for the same stretch."
                : "The last \(rawValue) days against your average for the same stretch."
        }
        var rangeDescription: String { self == .y1 ? "1 year" : "\(rawValue) days" }
    }

    var body: some View {
        let slice = Array(store.days.suffix(range.rawValue))
        let fromStrap = slice.filter { $0.source == "strap" }.count
        let fromWhoop = slice.filter { $0.source == "whoop" }.count

        OffbeatPageContainer {
            HStack(alignment: .bottom, spacing: 20) {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Trends")
                        .font(.system(size: 36, weight: .regular))
                        .tracking(-1.2)
                        .foregroundStyle(OffbeatTheme.fg)
                    Text(range.lede)
                        .font(.system(size: 16))
                        .foregroundStyle(OffbeatTheme.body)

                    if fromWhoop > 0 {
                        sourceLegend(strapCount: fromStrap, whoopCount: fromWhoop)
                    }
                }

                Spacer(minLength: 16)

                OffbeatSegmentedBar(
                    options: RangeOption.allCases,
                    selection: $range,
                    label: { $0.label }
                )
                .accessibilityLabel("Trend range")
            }

            if slice.allSatisfy({ !$0.hasData }) {
                OffbeatEmptyState(
                    title: "No trend data yet.",
                    message: "Sync nights from your strap or turn on Demo Mode under Strap & Data to inspect trends."
                )
            } else {
                TrendChartPanel(
                    title: "Recovery",
                    rangeLabel: range.rangeDescription,
                    style: .recoveryBars,
                    points: extract(slice, value: { $0.recovery }),
                    height: 185,
                    onPick: { store.openDay($0) }
                )

                let cols = [GridItem(.flexible(), spacing: 20), GridItem(.flexible(), spacing: 20)]
                LazyVGrid(columns: cols, spacing: 20) {
                    TrendChartPanel(
                        title: "HRV",
                        rangeLabel: range.rangeDescription,
                        style: .line(tint: OffbeatTheme.accent, unit: "ms", decimals: 0),
                        points: extract(slice, value: { $0.hrvMs }),
                        height: 165,
                        onPick: { store.openDay($0) }
                    )
                    TrendChartPanel(
                        title: "Resting heart rate",
                        rangeLabel: range.rangeDescription,
                        style: .line(tint: OffbeatTheme.fg, unit: "bpm", decimals: 0),
                        points: extract(slice, value: { $0.restingHr }),
                        height: 165,
                        onPick: { store.openDay($0) }
                    )
                    TrendChartPanel(
                        title: "Sleep",
                        rangeLabel: range.rangeDescription,
                        style: .sleepBars,
                        points: extract(slice, value: { $0.asleepH }, secondary: { $0.sleepNeedH }),
                        height: 165,
                        onPick: { store.openDay($0) }
                    )
                    TrendChartPanel(
                        title: "Strain",
                        rangeLabel: range.rangeDescription,
                        style: .bars(tint: OffbeatTheme.fg.opacity(0.82), unit: "", decimals: 1, domain: 0...21),
                        points: extract(slice, value: { $0.strain }),
                        height: 165,
                        onPick: { store.openDay($0) }
                    )
                }

                SleepTimingChart(days: slice, onPick: { store.openDay($0) })
            }
        }
        .onAppear {
            if let synced = RangeOption(rawValue: store.trendRange.rawValue), range != .y1 {
                range = synced
            }
        }
        .onChange(of: range) { _, next in
            if let mapped = TrendRange(rawValue: next.rawValue) {
                store.trendRange = mapped
            }
        }
    }

    private func sourceLegend(strapCount: Int, whoopCount: Int) -> some View {
        HStack(spacing: 14) {
            if strapCount > 0 {
                HStack(spacing: 6) {
                    RoundedRectangle(cornerRadius: 2.5, style: .continuous)
                        .fill(OffbeatTheme.fg)
                        .frame(width: 12, height: 8)
                    Text("Strap · \(strapCount)d")
                }
            }
            HStack(spacing: 6) {
                RoundedRectangle(cornerRadius: 2.5, style: .continuous)
                    .fill(OffbeatTheme.fg.opacity(0.32))
                    .overlay(
                        RoundedRectangle(cornerRadius: 2.5, style: .continuous)
                            .strokeBorder(OffbeatTheme.muted, lineWidth: 0.75)
                    )
                    .frame(width: 12, height: 8)
                Text("WHOOP · \(whoopCount)d")
            }
        }
        .font(.system(size: 11.5, design: .monospaced))
        .foregroundStyle(OffbeatTheme.muted)
        .padding(.top, 2)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(strapCount) days from strap, \(whoopCount) days from WHOOP export")
    }

    private func extract(
        _ days: [DayMetric],
        value: (DayMetric) -> Double?,
        secondary: ((DayMetric) -> Double?)? = nil
    ) -> [TrendPoint] {
        days.compactMap { d in
            guard let date = d.parsedDate, let val = value(d) else { return nil }
            return TrendPoint(
                id: d.date,
                date: date,
                value: val,
                secondary: secondary?(d),
                isWhoop: d.source == "whoop"
            )
        }
    }
}

private struct TrendPoint: Identifiable, Equatable {
    let id: String
    let date: Date
    let value: Double
    let secondary: Double?
    let isWhoop: Bool
}

private enum TrendStyle {
    case recoveryBars
    case sleepBars
    case bars(tint: Color, unit: String, decimals: Int, domain: ClosedRange<Double>?)
    case line(tint: Color, unit: String, decimals: Int)

    var isBar: Bool {
        switch self {
        case .line: return false
        default: return true
        }
    }

    var unit: String {
        switch self {
        case .recoveryBars: return "%"
        case .sleepBars: return ""
        case .bars(_, let unit, _, _), .line(_, let unit, _): return unit
        }
    }

    var decimals: Int {
        switch self {
        case .recoveryBars: return 0
        case .sleepBars: return 1
        case .bars(_, _, let d, _), .line(_, _, let d): return d
        }
    }

    func formatValue(_ v: Double) -> String {
        switch self {
        case .sleepBars: return Formatters.hoursMinutes(v)
        default: return Formatters.number(v, decimals: decimals)
        }
    }

    func formatWithUnit(_ v: Double) -> String {
        switch self {
        case .sleepBars: return Formatters.hoursMinutes(v)
        case .recoveryBars: return "\(Formatters.number(v, decimals: 0))%"
        default:
            let s = Formatters.number(v, decimals: decimals)
            return unit.isEmpty ? s : "\(s) \(unit)"
        }
    }
}

private struct TrendChartPanel: View {
    let title: String
    let rangeLabel: String
    let style: TrendStyle
    let points: [TrendPoint]
    let height: CGFloat
    let onPick: (String) -> Void

    @State private var hovered: TrendPoint?

    var body: some View {
        let avg = average(points.map(\.value))
        let hasNeed = points.contains { $0.secondary != nil }

        OffbeatPanel(
            title: title,
            right: {
                summaryAside(avg: avg, hasNeed: hasNeed)
            }
        ) {
            VStack(alignment: .leading, spacing: 14) {
                latestHeadline

                if points.isEmpty {
                    Text("No data in this range yet.")
                        .font(.system(size: 14))
                        .foregroundStyle(OffbeatTheme.muted)
                        .frame(maxWidth: .infinity)
                        .frame(height: height)
                        .background(
                            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                                .fill(OffbeatTheme.surface2)
                        )
                } else {
                    chartBody(avg: avg)
                        .frame(height: height)
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel(accessibilitySummary(avg: avg))
                }
            }
            .padding(22)
        }
    }

    @ViewBuilder
    private func chartBody(avg: Double?) -> some View {
        let baseChart = Chart {
            switch style {
            case .recoveryBars:
                ForEach(points) { pt in
                    BarMark(
                        x: .value("Date", pt.date, unit: .day),
                        y: .value("Recovery", pt.value)
                    )
                    .foregroundStyle(OffbeatTheme.recoveryColor(pt.value).opacity(barOpacity(pt)))
                    .cornerRadius(points.count > 90 ? 1 : 3)
                }

            case .sleepBars:
                ForEach(points) { pt in
                    BarMark(
                        x: .value("Date", pt.date, unit: .day),
                        y: .value("Sleep", pt.value)
                    )
                    .foregroundStyle(OffbeatTheme.accent.opacity(barOpacity(pt)))
                    .cornerRadius(points.count > 90 ? 1 : 3)
                }
                ForEach(points) { pt in
                    if let need = pt.secondary {
                        LineMark(
                            x: .value("Date", pt.date, unit: .day),
                            y: .value("Sleep need", need)
                        )
                        .foregroundStyle(OffbeatTheme.fg.opacity(0.75))
                        .lineStyle(StrokeStyle(lineWidth: 1.4, lineCap: .round, dash: [4, 3]))
                    }
                }

            case .bars(let tint, _, _, _):
                ForEach(points) { pt in
                    BarMark(
                        x: .value("Date", pt.date, unit: .day),
                        y: .value(title, pt.value)
                    )
                    .foregroundStyle(tint.opacity(barOpacity(pt)))
                    .cornerRadius(points.count > 90 ? 1 : 3)
                }

            case .line(let tint, _, _):
                let interp: InterpolationMethod = points.count > 90 ? .linear : .catmullRom
                ForEach(points) { pt in
                    AreaMark(
                        x: .value("Date", pt.date),
                        y: .value(title, pt.value)
                    )
                    .foregroundStyle(
                        LinearGradient(
                            colors: [tint.opacity(0.14), tint.opacity(0.0)],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                    .interpolationMethod(interp)

                    LineMark(
                        x: .value("Date", pt.date),
                        y: .value(title, pt.value)
                    )
                    .foregroundStyle(tint)
                    .lineStyle(StrokeStyle(lineWidth: 1.8, lineCap: .round, lineJoin: .round))
                    .interpolationMethod(interp)

                    if pt.isWhoop && points.count <= 120 {
                        PointMark(
                            x: .value("Date", pt.date),
                            y: .value(title, pt.value)
                        )
                        .symbol {
                            Circle()
                                .fill(OffbeatTheme.surface)
                                .overlay(Circle().strokeBorder(OffbeatTheme.muted, lineWidth: 1.4))
                                .frame(width: 5.5, height: 5.5)
                        }
                    }
                }
                if let hovered {
                    PointMark(
                        x: .value("Date", hovered.date),
                        y: .value(title, hovered.value)
                    )
                    .symbol {
                        Circle()
                            .fill(OffbeatTheme.surface)
                            .overlay(Circle().strokeBorder(tint, lineWidth: 2))
                            .frame(width: 8, height: 8)
                    }
                }
            }

            if let avg {
                RuleMark(y: .value("Average", avg))
                    .foregroundStyle(OffbeatTheme.muted)
                    .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 4]))
            }

            if let hovered {
                if style.isBar {
                    RuleMark(x: .value("Selected", hovered.date, unit: .day))
                        .foregroundStyle(OffbeatTheme.muted.opacity(0.7))
                        .lineStyle(StrokeStyle(lineWidth: 1))
                } else {
                    RuleMark(x: .value("Selected", hovered.date))
                        .foregroundStyle(OffbeatTheme.muted.opacity(0.7))
                        .lineStyle(StrokeStyle(lineWidth: 1))
                }
            }
        }
        .chartYScale(domain: yDomain)
        .modifier(CalmChartAxes(ySuffix: isSleep ? "h" : nil))
        .chartOverlay { proxy in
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
                                    hovered = nearestPoint(at: loc, in: plotArea, proxy: proxy)
                                case .ended:
                                    hovered = nil
                                }
                            }
                            .gesture(
                                SpatialTapGesture().onEnded { value in
                                    if let picked = nearestPoint(at: value.location, in: plotArea, proxy: proxy) ?? hovered {
                                        hovered = nil
                                        onPick(picked.id)
                                    }
                                }
                            )

                        if let hovered, let rawX = tooltipX(for: hovered, proxy: proxy) {
                            let xPos = plotArea.width > 180
                                ? min(max(plotArea.minX + rawX, plotArea.minX + 90), plotArea.maxX - 90)
                                : plotArea.midX
                            ChartTooltipPill(text: tooltipText(for: hovered))
                                .position(x: xPos, y: max(14, plotArea.minY + 14))
                                .allowsHitTesting(false)
                        }
                    }
                }
            }
        }

        baseChart
    }

    private var isSleep: Bool {
        if case .sleepBars = style { return true }
        return false
    }

    private var latestHeadline: some View {
        let latest = points.last?.value
        return HStack(alignment: .firstTextBaseline, spacing: 3) {
            Text(latest.map { style.formatValue($0) } ?? "-")
                .font(.system(size: 34, weight: .regular))
                .tracking(-1.1)
                .monospacedDigit()
                .foregroundStyle(OffbeatTheme.fg)
            if !style.unit.isEmpty, latest != nil {
                Text(style.unit)
                    .font(.system(size: 15))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        }
    }

    private func summaryAside(avg: Double?, hasNeed: Bool) -> some View {
        let lo = points.map(\.value).min()
        let hi = points.map(\.value).max()

        return HStack(spacing: 10) {
            if isSleep && hasNeed {
                HStack(spacing: 4) {
                    Rectangle()
                        .fill(OffbeatTheme.fg.opacity(0.7))
                        .frame(width: 10, height: 1.5)
                    Text("need")
                }
                .font(.system(size: 11, design: .monospaced))
                .foregroundStyle(OffbeatTheme.muted)
            }
            if let avg {
                Text("avg \(style.formatWithUnit(avg))")
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }
            if let lo, let hi, points.count > 1 {
                Text("\(style.formatValue(lo))–\(style.formatValue(hi))")
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        }
    }

    private var yDomain: ClosedRange<Double> {
        switch style {
        case .recoveryBars:
            return 0...100
        case .bars(_, _, _, let fixed):
            if let fixed { return fixed }
            return autoDomain(values: points.map(\.value), floorZero: true)
        case .sleepBars:
            let all = points.map(\.value) + points.compactMap(\.secondary)
            return autoDomain(values: all, floorZero: true)
        case .line:
            return autoDomain(values: points.map(\.value), floorZero: false)
        }
    }

    private func autoDomain(values: [Double], floorZero: Bool) -> ClosedRange<Double> {
        guard let lo = values.min(), let hi = values.max() else { return 0...100 }
        let pad = max(isSleep ? 0.6 : 2.0, (hi - lo) * 0.16)
        let lower = floorZero ? 0.0 : max(0.0, lo - pad)
        return lower...(hi + pad)
    }

    private func barOpacity(_ pt: TrendPoint) -> Double {
        let base: Double = pt.isWhoop ? 0.45 : 1.0
        let dim: Double = (hovered != nil && hovered?.id != pt.id) ? 0.35 : 1.0
        return base * dim
    }

    private func nearestPoint(at location: CGPoint, in plotArea: CGRect, proxy: ChartProxy) -> TrendPoint? {
        guard location.x >= plotArea.minX, location.x <= plotArea.maxX,
              location.y >= plotArea.minY, location.y <= plotArea.maxY else {
            return nil
        }
        let plotX = location.x - plotArea.origin.x
        guard let targetDate = proxy.value(atX: plotX, as: Date.self) else { return nil }
        // Day-unit bars span [00:00, 24:00); compare against noon so pointer inside a bar always hits that day.
        let centerOffset: TimeInterval = style.isBar ? 43_200 : 0
        return points.min {
            abs($0.date.addingTimeInterval(centerOffset).timeIntervalSince(targetDate))
                < abs($1.date.addingTimeInterval(centerOffset).timeIntervalSince(targetDate))
        }
    }

    private func tooltipX(for pt: TrendPoint, proxy: ChartProxy) -> CGFloat? {
        if style.isBar {
            return proxy.position(forX: pt.date.addingTimeInterval(43_200)) ?? proxy.position(forX: pt.date)
        }
        return proxy.position(forX: pt.date)
    }

    private func tooltipText(for pt: TrendPoint) -> String {
        let base = "\(Formatters.shortDate(pt.id)) · \(style.formatWithUnit(pt.value))"
        let needPart: String
        if isSleep, let need = pt.secondary {
            needPart = " of \(Formatters.hoursMinutes(need)) needed"
        } else {
            needPart = ""
        }
        let srcPart = pt.isWhoop ? " · WHOOP" : ""
        return base + needPart + srcPart
    }

    private func accessibilitySummary(avg: Double?) -> String {
        var parts = ["\(title) over \(rangeLabel)"]
        if let last = points.last {
            parts.append("latest \(style.formatWithUnit(last.value))")
        }
        if let avg {
            parts.append("average \(style.formatWithUnit(avg))")
        }
        if isSleep, let avgNeed = average(points.compactMap(\.secondary)) {
            parts.append("average sleep need \(Formatters.hoursMinutes(avgNeed))")
        }
        if let lo = points.map(\.value).min(), let hi = points.map(\.value).max(), points.count > 1 {
            parts.append("range \(style.formatValue(lo)) to \(style.formatValue(hi))")
        }
        return parts.joined(separator: ", ") + "."
    }

    private func average(_ values: [Double]) -> Double? {
        guard !values.isEmpty else { return nil }
        return values.reduce(0.0, +) / Double(values.count)
    }
}

private struct CalmChartAxes: ViewModifier {
    var ySuffix: String? = nil

    func body(content: Content) -> some View {
        content
            .chartXAxis {
                AxisMarks(values: .automatic(desiredCount: 5)) {
                    AxisValueLabel()
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }
            .chartYAxis {
                AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) { value in
                    AxisGridLine(stroke: StrokeStyle(lineWidth: 0.75, dash: [2, 3]))
                        .foregroundStyle(OffbeatTheme.border)
                    AxisValueLabel {
                        if let ySuffix, let n = value.as(Double.self) {
                            Text("\(Int(n.rounded()))\(ySuffix)")
                                .font(.system(size: 10.5, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.muted)
                        } else if let n = value.as(Double.self) {
                            Text(Formatters.number(n, decimals: n.truncatingRemainder(dividingBy: 1) == 0 ? 0 : 1))
                                .font(.system(size: 10.5, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.muted)
                        }
                    }
                }
            }
    }
}
