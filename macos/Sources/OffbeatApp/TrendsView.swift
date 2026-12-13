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
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                HStack {
                    Text("Biometric Trends")
                        .font(.title3.weight(.semibold))
                    Spacer()
                    Picker("Range", selection: $store.trendRange) {
                        ForEach(TrendRange.allCases) { range in
                            Text(range.label).tag(range)
                        }
                    }
                    .pickerStyle(.segmented)
                    .frame(width: 180)
                }

                let slice = store.trendDays
                if slice.allSatisfy({ !$0.hasData }) {
                    ContentUnavailableView(
                        "No Trend Data",
                        systemImage: "chart.xyaxis.line",
                        description: Text("Sync nights from your strap or turn on Demo Mode to inspect trends.")
                    )
                    .padding(.top, 50)
                } else {
                    areaChartCard(
                        title: "Recovery",
                        unit: "%",
                        points: extract(slice) { $0.recovery },
                        tint: OffbeatTheme.green,
                        domain: 0...100
                    )

                    HStack(spacing: 14) {
                        lineChartCard(
                            title: "HRV",
                            unit: "ms",
                            points: extract(slice) { $0.hrvMs },
                            tint: OffbeatTheme.teal
                        )
                        lineChartCard(
                            title: "Resting HR",
                            unit: "bpm",
                            points: extract(slice) { $0.restingHr },
                            tint: OffbeatTheme.red
                        )
                    }

                    HStack(spacing: 14) {
                        barChartCard(
                            title: "Sleep",
                            unit: "h",
                            points: extract(slice) { $0.asleepH },
                            tint: OffbeatTheme.indigo
                        )
                        barChartCard(
                            title: "Strain",
                            unit: "",
                            points: extract(slice) { $0.strain },
                            tint: OffbeatTheme.blue
                        )
                    }
                }
            }
            .padding(24)
        }
    }

    private func extract(_ days: [DayMetric], keyPath: (DayMetric) -> Double?) -> [ChartPoint] {
        days.compactMap { d in
            guard let date = d.parsedDate, let val = keyPath(d) else { return nil }
            return ChartPoint(id: d.date, date: date, value: val)
        }
    }

    private func averageText(_ points: [ChartPoint], unit: String, decimals: Int = 1) -> String {
        guard !points.isEmpty else { return "–" }
        let avg = points.reduce(0.0) { $0 + $1.value } / Double(points.count)
        let suffix = unit.isEmpty ? "" : " \(unit)"
        return String(format: "Avg %.\(decimals)f%@", avg, suffix)
    }

    private func areaChartCard(
        title: String,
        unit: String,
        points: [ChartPoint],
        tint: Color,
        domain: ClosedRange<Double>? = nil
    ) -> some View {
        SurfaceCard {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text(title).font(.headline)
                    Spacer()
                    Text(averageText(points, unit: unit, decimals: 0))
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                }

                Chart(points) { pt in
                    AreaMark(
                        x: .value("Date", pt.date),
                        y: .value(title, pt.value)
                    )
                    .foregroundStyle(LinearGradient(
                        colors: [tint.opacity(0.28), tint.opacity(0.02)],
                        startPoint: .top,
                        endPoint: .bottom
                    ))
                    .interpolationMethod(.catmullRom)

                    LineMark(
                        x: .value("Date", pt.date),
                        y: .value(title, pt.value)
                    )
                    .foregroundStyle(tint)
                    .lineStyle(StrokeStyle(lineWidth: 2))
                    .interpolationMethod(.catmullRom)
                }
                .chartYScale(domain: domain ?? autoDomain(points))
                .frame(height: 170)
            }
        }
    }

    private func lineChartCard(title: String, unit: String, points: [ChartPoint], tint: Color) -> some View {
        SurfaceCard {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text(title).font(.headline)
                    Spacer()
                    Text(averageText(points, unit: unit, decimals: 0))
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                }

                Chart(points) { pt in
                    LineMark(
                        x: .value("Date", pt.date),
                        y: .value(title, pt.value)
                    )
                    .foregroundStyle(tint)
                    .lineStyle(StrokeStyle(lineWidth: 2))
                    .interpolationMethod(.catmullRom)
                }
                .chartYScale(domain: autoDomain(points))
                .frame(height: 150)
            }
        }
    }

    private func barChartCard(title: String, unit: String, points: [ChartPoint], tint: Color) -> some View {
        SurfaceCard {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text(title).font(.headline)
                    Spacer()
                    Text(averageText(points, unit: unit, decimals: 1))
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                }

                Chart(points) { pt in
                    BarMark(
                        x: .value("Date", pt.date, unit: .day),
                        y: .value(title, pt.value)
                    )
                    .foregroundStyle(tint.gradient)
                    .cornerRadius(3)
                }
                .frame(height: 150)
            }
        }
    }

    private func autoDomain(_ points: [ChartPoint]) -> ClosedRange<Double> {
        guard let lo = points.map(\.value).min(), let hi = points.map(\.value).max() else {
            return 0...100
        }
        let pad = max(2.0, (hi - lo) * 0.15)
        return max(0, lo - pad)...(hi + pad)
    }
}
