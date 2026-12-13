import SwiftUI
import OffbeatCore

struct TodayView: View {
    let store: AppStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                if let err = store.lastError {
                    errorBanner(err)
                }

                if let day = store.latestDay {
                    heroHeader(day)
                    vitalsGrid(day)
                    if day.hasSleepStages {
                        sleepStagesCard(day)
                    }
                    workoutsCard(store.todayWorkouts)
                } else {
                    ContentUnavailableView(
                        "No Biometric Data Yet",
                        systemImage: "waveform.path.ecg",
                        description: Text("Sync your WHOOP strap or enable Demo Mode in Settings to explore Offbeat.")
                    )
                    .padding(.top, 60)
                }
            }
            .padding(24)
        }
    }

    private func errorBanner(_ message: String) -> some View {
        HStack(spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(OffbeatTheme.yellow)
            Text(message)
                .font(.callout)
            Spacer()
        }
        .padding(12)
        .background(OffbeatTheme.yellow.opacity(0.12), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
    }

    private func heroHeader(_ day: DayMetric) -> some View {
        SurfaceCard {
            HStack(spacing: 24) {
                RecoveryRing(score: day.recovery, size: 116, lineWidth: 11)

                VStack(alignment: .leading, spacing: 6) {
                    Text(Formatters.shortDate(day.date))
                        .font(.title2.weight(.semibold))

                    if let band = day.recoveryBand {
                        HStack(spacing: 6) {
                            Circle()
                                .fill(OffbeatTheme.recoveryColor(band))
                                .frame(width: 8, height: 8)
                            Text(band.rawValue)
                                .font(.headline)
                                .foregroundStyle(OffbeatTheme.recoveryColor(band))
                            if let src = day.source {
                                Text("· \(src == "strap" ? "Strap" : "WHOOP Export")")
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }

                    HStack(spacing: 18) {
                        if let start = day.sleepStart, let end = day.sleepEnd {
                            Label("\(start) – \(end)", systemImage: "bed.double")
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                        }
                        if let perf = day.sleepPerf {
                            Label("Sleep perf \(Int(perf.rounded()))%", systemImage: "moon.zzz")
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                        }
                    }
                    .padding(.top, 2)
                }
                Spacer()
            }
        }
    }

    private func vitalsGrid(_ day: DayMetric) -> some View {
        let columns = [GridItem(.adaptive(minimum: 180, maximum: 260), spacing: 14)]
        return LazyVGrid(columns: columns, spacing: 14) {
            MetricTile(
                title: "Sleep",
                value: Formatters.hoursMinutes(day.asleepH),
                subtitle: day.sleepNeedH.map { "Need \(Formatters.hoursMinutes($0))" },
                symbol: "moon.stars.fill",
                tint: OffbeatTheme.indigo
            )
            MetricTile(
                title: "HRV",
                value: Formatters.number(day.hrvMs, suffix: " ms"),
                subtitle: "Nocturnal RMSSD",
                symbol: "waveform.path.ecg",
                tint: OffbeatTheme.teal
            )
            MetricTile(
                title: "Resting HR",
                value: Formatters.number(day.restingHr, suffix: " bpm"),
                subtitle: day.maxHr.map { "Peak \($0) bpm" },
                symbol: "heart.fill",
                tint: OffbeatTheme.red
            )
            MetricTile(
                title: "Strain",
                value: Formatters.number(day.strain, decimals: 1),
                subtitle: "0 – 21 scale",
                symbol: "flame.fill",
                tint: OffbeatTheme.blue
            )
            MetricTile(
                title: "Steps",
                value: Formatters.integer(day.steps),
                subtitle: day.coverageH.map { String(format: "%.1fh worn", $0) },
                symbol: "figure.walk",
                tint: OffbeatTheme.green
            )
            MetricTile(
                title: "Temp & SpO2",
                value: Formatters.number(day.skinTempC, decimals: 1, suffix: "°C"),
                subtitle: day.spo2Pct.map { String(format: "SpO2 %.1f%%", $0) } ?? "No SpO2 reading",
                symbol: "thermometer.medium",
                tint: OffbeatTheme.yellow
            )
        }
    }

    private func sleepStagesCard(_ day: DayMetric) -> some View {
        let deep = day.deepMin ?? 0
        let rem = day.remMin ?? 0
        let light = day.lightMin ?? 0
        let wake = day.wakeMin ?? 0
        let total = max(1, deep + rem + light + wake)

        return SurfaceCard {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Text("Sleep Stages")
                        .font(.headline)
                    Spacer()
                    Text("In bed \(Formatters.minutes(total))")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }

                GeometryReader { geo in
                    HStack(spacing: 2) {
                        stageSegment(width: geo.size.width * (deep / total), color: OffbeatTheme.indigo)
                        stageSegment(width: geo.size.width * (rem / total), color: OffbeatTheme.purple)
                        stageSegment(width: geo.size.width * (light / total), color: OffbeatTheme.blue.opacity(0.65))
                        stageSegment(width: geo.size.width * (wake / total), color: OffbeatTheme.yellow.opacity(0.7))
                    }
                }
                .frame(height: 14)
                .clipShape(Capsule())

                HStack(spacing: 18) {
                    stageLegend("Deep", minutes: deep, color: OffbeatTheme.indigo)
                    stageLegend("REM", minutes: rem, color: OffbeatTheme.purple)
                    stageLegend("Light", minutes: light, color: OffbeatTheme.blue.opacity(0.65))
                    stageLegend("Awake", minutes: wake, color: OffbeatTheme.yellow.opacity(0.7))
                    Spacer()
                }
            }
        }
    }

    private func stageSegment(width: CGFloat, color: Color) -> some View {
        Rectangle()
            .fill(color)
            .frame(width: max(0, width))
    }

    private func stageLegend(_ title: String, minutes: Double, color: Color) -> some View {
        HStack(spacing: 6) {
            Circle()
                .fill(color)
                .frame(width: 8, height: 8)
            Text(title)
                .font(.caption)
                .foregroundStyle(.secondary)
            Text(Formatters.minutes(minutes))
                .font(.caption.weight(.semibold))
                .monospacedDigit()
        }
    }

    private func workoutsCard(_ workouts: [WorkoutSummary]) -> some View {
        SurfaceCard {
            VStack(alignment: .leading, spacing: 10) {
                Text("Today's Workouts")
                    .font(.headline)

                if workouts.isEmpty {
                    Text("No workouts detected or logged for this day.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(workouts) { w in
                        HStack {
                            Image(systemName: "figure.run.circle.fill")
                                .font(.title3)
                                .foregroundStyle(OffbeatTheme.blue)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(w.label)
                                    .font(.subheadline.weight(.semibold))
                                if let start = w.start, let end = w.end {
                                    Text("\(start) – \(end)")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                            }
                            Spacer()
                            HStack(spacing: 14) {
                                if let dur = w.durationMin {
                                    Text("\(Int(dur.rounded())) min")
                                        .font(.caption.monospacedDigit())
                                        .foregroundStyle(.secondary)
                                }
                                if let avg = w.avgHr {
                                    Text("\(Int(avg.rounded())) bpm")
                                        .font(.caption.monospacedDigit())
                                        .foregroundStyle(.secondary)
                                }
                                if let strain = w.strain {
                                    Text(String(format: "Strain %.1f", strain))
                                        .font(.caption.weight(.semibold).monospacedDigit())
                                        .foregroundStyle(OffbeatTheme.blue)
                                }
                            }
                        }
                        .padding(.vertical, 4)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}
