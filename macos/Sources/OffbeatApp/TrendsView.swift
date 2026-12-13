import Charts
import SwiftUI
import OffbeatCore

struct TrendsView: View {
    @Bindable var store: AppStore

    private struct ChartPoint: Identifiable {
        let id: String
        let date: Date
        let value: Double
    }

    var body: some View {
        OffbeatPageContainer {
            // Section header + range selector (matches Trends.tsx)
            HStack(alignment: .bottom, spacing: 20) {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Trends")
                        .font(.system(size: 36, weight: .regular))
                        .tracking(-1.2)
                        .foregroundStyle(OffbeatTheme.fg)
                    Text("The last \(store.trendRange.rawValue) days against your average for the same stretch.")
                        .font(.system(size: 16))
                        .foregroundStyle(OffbeatTheme.body)
                }

                Spacer(minLength: 16)

                OffbeatSegmentedBar(
                    options: TrendRange.allCases,
                    selection: $store.trendRange,
                    label: { $0.label }
                )
            }

            let slice = store.trendDays
            if slice.allSatisfy({ !$0.hasData }) {
                OffbeatEmptyState(
                    title: "No trend data yet.",
                    message: "Sync nights from your strap or turn on Demo Mode under Strap & Data to inspect trends."
                )
            } else {
                // Full-width Recovery bar panel
                recoveryPanel(points: extract(slice) { $0.recovery })

                // 2-column grid of metric panels
                let cols = [GridItem(.flexible(), spacing: 20), GridItem(.flexible(), spacing: 20)]
                LazyVGrid(columns: cols, spacing: 20) {
                    linePanel(
                        title: "HRV",
                        unit: "ms",
                        points: extract(slice) { $0.hrvMs },
                        tint: OffbeatTheme.accent,
                        decimals: 0
                    )
                    linePanel(
                        title: "Resting heart rate",
                        unit: "bpm",
                        points: extract(slice) { $0.restingHr },
                        tint: OffbeatTheme.fg,
                        decimals: 0
                    )
                    barPanel(
                        title: "Sleep",
                        unit: "h",
                        points: extract(slice) { $0.asleepH },
                        tint: OffbeatTheme.accent,
                        domain: nil,
                        decimals: 1
                    )
                    barPanel(
                        title: "Strain",
                        unit: "",
                        points: extract(slice) { $0.strain },
                        tint: OffbeatTheme.fg.opacity(0.82),
                        domain: 0...21,
                        decimals: 1
                    )
                }
            }
        }
    }

    // MARK: - Chart Panels

    private func recoveryPanel(points: [ChartPoint]) -> some View {
        let avg = average(points)
        return OffbeatPanel(
            title: "Recovery",
            right: {
                summaryAside(points: points, unit: "%", decimals: 0)
            }
        ) {
            VStack(alignment: .leading, spacing: 14) {
                latestHeadline(points: points, unit: "%", decimals: 0)

                Chart {
                    ForEach(points) { pt in
                        BarMark(
                            x: .value("Date", pt.date, unit: .day),
                            y: .value("Recovery", pt.value)
                        )
                        .foregroundStyle(OffbeatTheme.recoveryColor(pt.value))
                        .cornerRadius(3)
                    }
                    if let avg {
                        RuleMark(y: .value("Average", avg))
                            .foregroundStyle(OffbeatTheme.muted)
                            .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 4]))
                    }
                }
                .chartYScale(domain: 0...100)
                .modifier(CalmChartAxes())
                .frame(height: 185)
            }
            .padding(22)
        }
    }

    private func linePanel(
        title: String,
        unit: String,
        points: [ChartPoint],
        tint: Color,
        decimals: Int
    ) -> some View {
        let avg = average(points)
        return OffbeatPanel(
            title: title,
            right: {
                summaryAside(points: points, unit: unit, decimals: decimals)
            }
        ) {
            VStack(alignment: .leading, spacing: 14) {
                latestHeadline(points: points, unit: unit, decimals: decimals)

                Chart {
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
                        .interpolationMethod(.catmullRom)

                        LineMark(
                            x: .value("Date", pt.date),
                            y: .value(title, pt.value)
                        )
                        .foregroundStyle(tint)
                        .lineStyle(StrokeStyle(lineWidth: 1.8, lineCap: .round, lineJoin: .round))
                        .interpolationMethod(.catmullRom)
                    }
                    if let avg {
                        RuleMark(y: .value("Average", avg))
                            .foregroundStyle(OffbeatTheme.muted)
                            .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 4]))
                    }
                }
                .chartYScale(domain: autoDomain(points))
                .modifier(CalmChartAxes())
                .frame(height: 165)
            }
            .padding(22)
        }
    }

    private func barPanel(
        title: String,
        unit: String,
        points: [ChartPoint],
        tint: Color,
        domain: ClosedRange<Double>?,
        decimals: Int
    ) -> some View {
        let avg = average(points)
        return OffbeatPanel(
            title: title,
            right: {
                summaryAside(points: points, unit: unit, decimals: decimals)
            }
        ) {
            VStack(alignment: .leading, spacing: 14) {
                latestHeadline(points: points, unit: unit, decimals: decimals)

                Chart {
                    ForEach(points) { pt in
                        BarMark(
                            x: .value("Date", pt.date, unit: .day),
                            y: .value(title, pt.value)
                        )
                        .foregroundStyle(tint)
                        .cornerRadius(3)
                    }
                    if let avg {
                        RuleMark(y: .value("Average", avg))
                            .foregroundStyle(OffbeatTheme.muted)
                            .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 4]))
                    }
                }
                .chartYScale(domain: domain ?? autoDomain(points, floorZero: true))
                .modifier(CalmChartAxes())
                .frame(height: 165)
            }
            .padding(22)
        }
    }

    // MARK: - Helpers

    private func latestHeadline(points: [ChartPoint], unit: String, decimals: Int) -> some View {
        let latest = points.last?.value
        return HStack(alignment: .firstTextBaseline, spacing: 3) {
            Text(latest.map { Formatters.number($0, decimals: decimals) } ?? "-")
                .font(.system(size: 34, weight: .regular))
                .tracking(-1.1)
                .monospacedDigit()
                .foregroundStyle(OffbeatTheme.fg)
            if !unit.isEmpty, latest != nil {
                Text(unit)
                    .font(.system(size: 15))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        }
    }

    private func summaryAside(points: [ChartPoint], unit: String, decimals: Int) -> some View {
        let avg = average(points)
        let lo = points.map(\.value).min()
        let hi = points.map(\.value).max()
        let suffix = unit.isEmpty ? "" : (unit == "%" ? "%" : " \(unit)")

        return HStack(spacing: 10) {
            if let avg {
                Text("avg \(Formatters.number(avg, decimals: decimals))\(suffix)")
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }
            if let lo, let hi, points.count > 1 {
                Text("\(Formatters.number(lo, decimals: decimals))–\(Formatters.number(hi, decimals: decimals))")
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        }
    }

    private func extract(_ days: [DayMetric], keyPath: (DayMetric) -> Double?) -> [ChartPoint] {
        days.compactMap { d in
            guard let date = d.parsedDate, let val = keyPath(d) else { return nil }
            return ChartPoint(id: d.date, date: date, value: val)
        }
    }

    private func average(_ points: [ChartPoint]) -> Double? {
        guard !points.isEmpty else { return nil }
        return points.reduce(0.0) { $0 + $1.value } / Double(points.count)
    }

    private func autoDomain(_ points: [ChartPoint], floorZero: Bool = false) -> ClosedRange<Double> {
        guard let lo = points.map(\.value).min(), let hi = points.map(\.value).max() else {
            return 0...100
        }
        let pad = max(2.0, (hi - lo) * 0.16)
        let lower = floorZero ? 0.0 : max(0.0, lo - pad)
        return lower...(hi + pad)
    }
}

private struct CalmChartAxes: ViewModifier {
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
                AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) {
                    AxisGridLine(stroke: StrokeStyle(lineWidth: 0.75, dash: [2, 3]))
                        .foregroundStyle(OffbeatTheme.border)
                    AxisValueLabel()
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }
    }
}
