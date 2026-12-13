import SwiftUI
import OffbeatCore

struct TodayView: View {
    let store: AppStore

    var body: some View {
        OffbeatPageContainer {
            if let err = store.lastError {
                errorBanner(err)
            }

            if let day = store.activeDay {
                heroCopy(day)
                todayPanel(day)
            } else {
                OffbeatEmptyState(
                    title: "No data on this Mac yet.",
                    message: "Pair your WHOOP strap under Strap & Data, or turn on Demo Mode to explore Offbeat with synthetic data."
                )
            }
        }
    }

    // MARK: - Editorial Hero (matches Hero.tsx)

    private func heroCopy(_ day: DayMetric) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(headline(for: day))
                .font(.system(size: 42, weight: .medium))
                .tracking(-1.5)
                .lineSpacing(2)
                .foregroundStyle(OffbeatTheme.fg)
                .fixedSize(horizontal: false, vertical: true)

            Text(subtitle(for: day))
                .font(.system(size: 16.5, weight: .regular))
                .tracking(-0.15)
                .foregroundStyle(OffbeatTheme.body)
                .fixedSize(horizontal: false, vertical: true)

            Text(metadataLine)
                .font(.system(size: 12, design: .monospaced))
                .foregroundStyle(OffbeatTheme.muted)
                .padding(.top, 2)
        }
        .frame(maxWidth: 820, alignment: .leading)
        .padding(.top, 8)
    }

    private func headline(for day: DayMetric) -> String {
        if let rec = day.recovery, let asleep = day.asleepH {
            return "\(Int(rec.rounded()))% recovered after \(Formatters.hoursMinutes(asleep)) of sleep."
        }
        if let asleep = day.asleepH {
            return "\(Formatters.hoursMinutes(asleep)) of sleep."
        }
        if let strain = day.strain {
            return "Strain \(Formatters.number(strain, decimals: 1)) so far."
        }
        return "Nothing recorded for this day."
    }

    private func subtitle(for day: DayMetric) -> String {
        var out = "\(Formatters.longDate(day.date))."
        let baseHrv = store.average(of: \.hrvMs)
        if let hrv = day.hrvMs {
            if let baseHrv, baseHrv > 0 {
                let pct = Int(((hrv / baseHrv - 1.0) * 100.0).rounded())
                let rel = pct == 0 ? "right on" : "\(abs(pct))% \(pct > 0 ? "above" : "below")"
                out += " HRV \(Int(hrv.rounded())) ms, \(rel) your average"
            } else {
                out += " HRV \(Int(hrv.rounded())) ms"
            }
            if let rhr = day.restingHr {
                out += ", and resting heart rate \(Int(rhr.rounded())) bpm."
            } else {
                out += "."
            }
        } else if let rhr = day.restingHr {
            out += " Resting heart rate \(Int(rhr.rounded())) bpm."
        }
        if day.source == "whoop" {
            out += " Scored by WHOOP, from your export."
        }
        return out
    }

    private var metadataLine: String {
        let nights = store.days.filter { $0.asleepH != nil }.count
        let nightsLabel = "\(nights) \(nights == 1 ? "night" : "nights") in the last \(store.days.count) days"
        if store.demoMode {
            return "Demo data, made up  ·  \(nightsLabel)"
        }
        let syncPart = store.status?.database?.lastSync.map { "Last synced \($0)" } ?? "Local SQLite"
        return "\(syncPart)  ·  \(nightsLabel)"
    }

    // MARK: - Unified Today Panel (matches Today.tsx)

    private func todayPanel(_ day: DayMetric) -> some View {
        OffbeatPanel(
            title: Formatters.longDate(day.date),
            left: {
                HStack(spacing: 2) {
                    stepButton(systemName: "chevron.left", disabled: !store.canStepBackward) {
                        store.stepDay(-1)
                    }
                    stepButton(systemName: "chevron.right", disabled: !store.canStepForward) {
                        store.stepDay(1)
                    }
                }
            },
            right: {
                if store.demoMode {
                    OffbeatMonoBadge(text: "demo")
                } else if day.source == "whoop" {
                    OffbeatMonoBadge(text: "from WHOOP export")
                } else if day.source == "strap" {
                    OffbeatMonoBadge(text: "from strap")
                }
            }
        ) {
            VStack(alignment: .leading, spacing: 0) {
                primaryStatsRow(day)
                Rectangle().fill(OffbeatTheme.border).frame(height: 1)

                secondaryStatsRow(day)

                if day.hasSleepStages {
                    Rectangle().fill(OffbeatTheme.border).frame(height: 1)
                    sleepStagesSection(day)
                }

                let workouts = store.workouts(for: day.date)
                if !workouts.isEmpty {
                    Rectangle().fill(OffbeatTheme.border).frame(height: 1)
                    workoutsSection(workouts)
                }
            }
            .padding(.horizontal, 26)
            .padding(.bottom, 26)
        }
    }

    private func stepButton(systemName: String, disabled: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: systemName)
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(OffbeatTheme.body)
                .frame(width: 26, height: 26)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(disabled)
        .opacity(disabled ? 0.28 : 1.0)
    }

    // MARK: - 4-Column Primary Stat Row

    private func primaryStatsRow(_ day: DayMetric) -> some View {
        let baseStrain = store.average(of: \.strain)
        let baseHrv = store.average(of: \.hrvMs)

        let recoveryCaption: String = {
            guard let band = day.recoveryBand else { return "needs ~a week of nights" }
            if let model = day.recoveryModel {
                return "\(band.rawValue) · \(model)"
            }
            return band.rawValue
        }()

        let sleepCaption: String = {
            guard let start = day.sleepStart, let end = day.sleepEnd else { return " " }
            if let perf = day.sleepPerf {
                return "\(start)-\(end) · \(Int(perf.rounded()))% of need"
            }
            return "\(start)-\(end)"
        }()

        return HStack(spacing: 0) {
            primaryStat(
                label: "Recovery",
                dot: day.recovery != nil ? OffbeatTheme.recoveryColor(day.recovery) : nil,
                sub: recoveryCaption,
                leading: false
            ) {
                if let rec = day.recovery {
                    bigValue("\(Int(rec.rounded()))", unit: "%")
                } else {
                    bigValue("-", unit: nil)
                }
            }

            primaryStat(
                label: "Strain",
                dot: nil,
                sub: baseStrain.map { "avg \(Formatters.number($0, decimals: 1))" } ?? " ",
                leading: true
            ) {
                bigValue(Formatters.number(day.strain, decimals: 1), unit: nil)
            }

            primaryStat(
                label: "Sleep",
                dot: nil,
                sub: sleepCaption,
                leading: true
            ) {
                if let (h, m) = Formatters.hoursMinutesParts(day.asleepH) {
                    HStack(alignment: .firstTextBaseline, spacing: 2) {
                        Text("\(h)")
                            .font(.system(size: 40, weight: .regular))
                            .tracking(-1.4)
                            .monospacedDigit()
                            .foregroundStyle(OffbeatTheme.fg)
                        Text("h")
                            .font(.system(size: 18, weight: .regular))
                            .foregroundStyle(OffbeatTheme.muted)
                            .padding(.trailing, 4)
                        Text(String(format: "%02d", m))
                            .font(.system(size: 40, weight: .regular))
                            .tracking(-1.4)
                            .monospacedDigit()
                            .foregroundStyle(OffbeatTheme.fg)
                        Text("m")
                            .font(.system(size: 18, weight: .regular))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                } else {
                    bigValue("-", unit: nil)
                }
            }

            primaryStat(
                label: "HRV",
                dot: nil,
                sub: baseHrv.map { "avg \(Formatters.number($0, suffix: " ms"))" } ?? " ",
                leading: true
            ) {
                if let hrv = day.hrvMs {
                    bigValue(Formatters.number(hrv), unit: "ms")
                } else {
                    bigValue("-", unit: nil)
                }
            }
        }
    }

    private func primaryStat<Value: View>(
        label: String,
        dot: Color?,
        sub: String,
        leading: Bool,
        @ViewBuilder value: () -> Value
    ) -> some View {
        HStack(spacing: 0) {
            if leading {
                Rectangle()
                    .fill(OffbeatTheme.border)
                    .frame(width: 1)
            }
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 7) {
                    if let dot {
                        Circle()
                            .fill(dot)
                            .frame(width: 8, height: 8)
                    }
                    Text(label)
                        .font(.system(size: 14, weight: .regular))
                        .foregroundStyle(OffbeatTheme.muted)
                }

                value()

                Text(sub)
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
                    .lineLimit(1)
            }
            .padding(.vertical, 22)
            .padding(.leading, leading ? 22 : 0)
            .padding(.trailing, 16)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func bigValue(_ text: String, unit: String?) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 3) {
            Text(text)
                .font(.system(size: 40, weight: .regular))
                .tracking(-1.4)
                .monospacedDigit()
                .foregroundStyle(OffbeatTheme.fg)
            if let unit {
                Text(unit)
                    .font(.system(size: 18, weight: .regular))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        }
    }

    // MARK: - 6-Column Secondary Stat Row

    private func secondaryStatsRow(_ day: DayMetric) -> some View {
        HStack(spacing: 0) {
            minorStat("Resting HR", value: Formatters.number(day.restingHr), unit: day.restingHr != nil ? "bpm" : nil)
            minorStat("Sleep need", value: Formatters.hoursMinutes(day.sleepNeedH), unit: nil)
            minorStat("Steps", value: day.source == "whoop" ? "-" : Formatters.integer(day.steps), unit: nil)
            minorStat("Max HR", value: day.maxHr.map { "\($0)" } ?? "-", unit: day.maxHr != nil ? "bpm" : nil)
            minorStat("Skin temp", value: Formatters.number(day.skinTempC, decimals: 1), unit: day.skinTempC != nil ? "°C" : nil)
            minorStat("SpO₂", value: Formatters.number(day.spo2Pct, decimals: 1), unit: day.spo2Pct != nil ? "%" : nil)
        }
        .padding(.vertical, 16)
    }

    private func minorStat(_ label: String, value: String, unit: String?) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label)
                .font(.system(size: 12.5))
                .foregroundStyle(OffbeatTheme.muted)
            HStack(alignment: .firstTextBaseline, spacing: 2) {
                Text(value)
                    .font(.system(size: 20, weight: .regular))
                    .tracking(-0.4)
                    .monospacedDigit()
                    .foregroundStyle(OffbeatTheme.fg)
                if let unit {
                    Text(unit)
                        .font(.system(size: 12.5))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: - Sleep Stages Bar (matches SleepStagesChart.tsx)

    private func sleepStagesSection(_ day: DayMetric) -> some View {
        let wake = day.wakeMin ?? 0
        let rem = day.remMin ?? 0
        let light = day.lightMin ?? 0
        let deep = day.deepMin ?? 0
        let total = max(1, wake + rem + light + deep)

        let segments: [(label: String, mins: Double, color: Color)] = [
            ("Wake", wake, OffbeatTheme.stageWake),
            ("REM", rem, OffbeatTheme.stageRem),
            ("Light", light, OffbeatTheme.stageLight),
            ("Deep", deep, OffbeatTheme.stageDeep)
        ]

        return VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text("Sleep stages")
                    .font(.system(size: 14))
                    .foregroundStyle(OffbeatTheme.muted)
                Spacer()
                Text(store.demoMode ? "demo estimate" : (day.stagesModel ?? "stage totals"))
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }

            let activeSegments = segments.filter { ($0.mins / total) > 0.002 }
            GeometryReader { geo in
                let spacing: CGFloat = 1.5
                let availableWidth = max(0, geo.size.width - CGFloat(max(0, activeSegments.count - 1)) * spacing)
                HStack(spacing: spacing) {
                    ForEach(activeSegments, id: \.label) { seg in
                        Rectangle()
                            .fill(seg.color)
                            .frame(width: max(2, availableWidth * (seg.mins / total)))
                    }
                }
            }
            .frame(height: 8)
            .background(OffbeatTheme.surface2)
            .clipShape(Capsule())

            HStack(spacing: 0) {
                ForEach(segments, id: \.label) { seg in
                    let pct = Int(((seg.mins / total) * 100.0).rounded())
                    VStack(alignment: .leading, spacing: 3) {
                        HStack(spacing: 6) {
                            RoundedRectangle(cornerRadius: 2)
                                .fill(seg.color)
                                .frame(width: 8, height: 8)
                            Text(seg.label)
                                .font(.system(size: 12.5))
                                .foregroundStyle(OffbeatTheme.muted)
                        }
                        HStack(alignment: .firstTextBaseline, spacing: 5) {
                            Text(Formatters.minutes(seg.mins))
                                .font(.system(size: 13.5, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.fg)
                            Text("\(pct)%")
                                .font(.system(size: 12, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.muted)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .padding(.top, 20)
    }

    // MARK: - Workouts Section (matches Today.tsx .activity-card)

    private func workoutsSection(_ workouts: [WorkoutSummary]) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Workouts")
                .font(.system(size: 14))
                .foregroundStyle(OffbeatTheme.muted)

            ForEach(workouts) { w in
                HStack(spacing: 12) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(w.label)
                            .font(.system(size: 13.5, weight: .semibold))
                            .foregroundStyle(OffbeatTheme.fg)
                        Text(workoutSubline(w))
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                    Spacer()
                    if let strain = w.strain {
                        OffbeatMonoBadge(text: String(format: "strain %.1f", strain))
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
                .background(
                    RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                        .fill(OffbeatTheme.surface2)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                        .strokeBorder(OffbeatTheme.border, lineWidth: 1)
                )
            }
        }
        .padding(.top, 20)
    }

    private func workoutSubline(_ w: WorkoutSummary) -> String {
        var parts: [String] = []
        if let start = w.start, let end = w.end { parts.append("\(start)-\(end)") }
        if let dur = w.durationMin { parts.append("\(Int(dur.rounded()))m") }
        if let hr = w.avgHr { parts.append("avg \(Int(hr.rounded())) bpm") }
        if let kcal = w.caloriesKcal { parts.append("\(Int(kcal.rounded())) kcal") }
        return parts.joined(separator: " · ")
    }

    private func errorBanner(_ message: String) -> some View {
        HStack(spacing: 10) {
            Circle()
                .fill(OffbeatTheme.yellow)
                .frame(width: 8, height: 8)
            Text(message)
                .font(.system(size: 13.5))
                .foregroundStyle(OffbeatTheme.fg)
            Spacer()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(OffbeatTheme.yellow.opacity(0.11))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(OffbeatTheme.yellow.opacity(0.32), lineWidth: 1)
        )
    }
}
