import Charts
import SwiftUI
import OffbeatCore

// MARK: - 1-Minute Heart Rate Chart (matches HeartRateChart.tsx)

struct HeartRateDayChart: View {
    let day: DayMetric
    let detail: DayDetailDocument?
    let isLoading: Bool

    @State private var hoveredTimestamp: Date?

    private struct HRPoint: Identifiable {
        let id: Int
        let date: Date
        let hr: Int
        let state: String?
        let segment: Int
    }

    private struct TimeSpan: Identifiable {
        let id: String
        let start: Date
        let end: Date
        let label: String?
    }

    var body: some View {
        let points = buildPoints()
        let activities = detail?.activities ?? []

        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Heart rate")
                    .font(.system(size: 14))
                    .foregroundStyle(OffbeatTheme.muted)
                Spacer()
                HStack(spacing: 12) {
                    legendSwatch(color: OffbeatTheme.accent.opacity(0.14), border: OffbeatTheme.accentSoft, label: "asleep")
                    if !activities.isEmpty {
                        legendSwatch(color: OffbeatTheme.yellow.opacity(0.22), border: OffbeatTheme.yellow.opacity(0.5), label: "activity")
                    }
                }
            }

            if isLoading && detail == nil {
                placeholder("Loading heart rate…")
            } else if points.isEmpty {
                placeholder(
                    day.source == "whoop"
                        ? "WHOOP's export has no minute-by-minute heart rate, so this day has none."
                        : "No heart rate recorded for this day."
                )
            } else {
                chartBody(points: points, activities: activities)
            }
        }
        .padding(.top, 20)
        .onChange(of: day.date) { _, _ in
            hoveredTimestamp = nil
        }
    }

    private func chartBody(points: [HRPoint], activities: [WorkoutSummary]) -> some View {
        let xDomain = timeDomain(points: points)
        let yDomain = bpmDomain(points: points)
        let sleepSpans = buildSleepSpans(points: points)
        let activitySpans = buildActivitySpans(activities: activities, within: xDomain)
        let hovered = hoveredTimestamp.flatMap { nearestPoint(to: $0, in: points) }
        let hoveredActivity = hovered.flatMap { pt in
            activitySpans.first(where: { pt.date >= $0.start && pt.date < $0.end })?.label
        }

        return Chart {
            ForEach(sleepSpans) { span in
                RectangleMark(
                    xStart: .value("Sleep start", span.start),
                    xEnd: .value("Sleep end", span.end),
                    yStart: nil,
                    yEnd: nil
                )
                .foregroundStyle(OffbeatTheme.accent.opacity(0.11))
            }

            ForEach(activitySpans) { span in
                RectangleMark(
                    xStart: .value("Activity start", span.start),
                    xEnd: .value("Activity end", span.end),
                    yStart: nil,
                    yEnd: nil
                )
                .foregroundStyle(OffbeatTheme.yellow.opacity(0.18))
            }

            ForEach(points) { pt in
                LineMark(
                    x: .value("Time", pt.date),
                    y: .value("BPM", pt.hr),
                    series: .value("Segment", pt.segment)
                )
                .foregroundStyle(OffbeatTheme.fg)
                .lineStyle(StrokeStyle(lineWidth: 1.5, lineCap: .round, lineJoin: .round))
            }

            if let hovered {
                RuleMark(x: .value("Hovered", hovered.date))
                    .foregroundStyle(OffbeatTheme.muted)
                    .lineStyle(StrokeStyle(lineWidth: 1))
                    .annotation(
                        position: .top,
                        spacing: 4,
                        overflowResolution: .init(x: .fit(to: .chart), y: .fit(to: .chart))
                    ) {
                        chartTooltip(hrTooltipText(hovered, activityLabel: hoveredActivity))
                    }

                PointMark(
                    x: .value("Hovered", hovered.date),
                    y: .value("BPM", hovered.hr)
                )
                .foregroundStyle(OffbeatTheme.fg)
                .symbolSize(36)
            }
        }
        .chartXScale(domain: xDomain)
        .chartYScale(domain: yDomain)
        .chartXAxis {
            AxisMarks(values: .stride(by: .hour, count: 4)) { value in
                AxisValueLabel {
                    if let d = value.as(Date.self) {
                        Text(ClockFormatter.hhmm(d))
                            .font(.system(size: 10.5, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                }
            }
        }
        .chartYAxis {
            AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) {
                AxisGridLine(stroke: StrokeStyle(lineWidth: 0.75))
                    .foregroundStyle(OffbeatTheme.border)
                AxisValueLabel()
                    .font(.system(size: 10.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        }
        .chartOverlay { proxy in
            GeometryReader { geo in
                Color.clear
                    .contentShape(Rectangle())
                    .onContinuousHover { phase in
                        switch phase {
                        case .active(let location):
                            guard let plotAnchor = proxy.plotFrame else { return }
                            let plotRect = geo[plotAnchor]
                            let xPos = location.x - plotRect.origin.x
                            guard xPos >= 0, xPos <= plotRect.width else {
                                hoveredTimestamp = nil
                                return
                            }
                            hoveredTimestamp = proxy.value(atX: xPos, as: Date.self)
                        case .ended:
                            hoveredTimestamp = nil
                        }
                    }
            }
        }
        .frame(height: 210)
        .accessibilityLabel("Heart rate on \(Formatters.longDate(day.date))")
    }

    private func buildPoints() -> [HRPoint] {
        guard let raw = detail?.minutes, !raw.isEmpty else { return [] }
        var out: [HRPoint] = []
        out.reserveCapacity(raw.count)
        var prevT: Int?
        var segment = 0
        for m in raw {
            guard let hr = m.hr else { continue }
            if let prevT, m.t - prevT > 180 {
                segment += 1
            }
            out.append(HRPoint(
                id: m.t,
                date: Date(timeIntervalSince1970: TimeInterval(m.t)),
                hr: hr,
                state: m.state,
                segment: segment
            ))
            prevT = m.t
        }
        return out
    }

    private func buildSleepSpans(points: [HRPoint]) -> [TimeSpan] {
        var spans: [(start: Int, end: Int)] = []
        for pt in points where pt.state == "SLEEP" {
            if let last = spans.last, pt.id - last.end <= 900 {
                spans[spans.count - 1].end = pt.id + 60
            } else {
                spans.append((pt.id, pt.id + 60))
            }
        }
        return spans.map {
            TimeSpan(
                id: "sleep-\($0.start)",
                start: Date(timeIntervalSince1970: TimeInterval($0.start)),
                end: Date(timeIntervalSince1970: TimeInterval($0.end)),
                label: nil
            )
        }
    }

    private func buildActivitySpans(activities: [WorkoutSummary], within domain: ClosedRange<Date>) -> [TimeSpan] {
        activities.compactMap { act in
            guard let s = act.startTs, let e = act.endTs, e > s else { return nil }
            let start = max(domain.lowerBound, Date(timeIntervalSince1970: TimeInterval(s)))
            let end = min(domain.upperBound, Date(timeIntervalSince1970: TimeInterval(e)))
            guard end > start else { return nil }
            return TimeSpan(id: act.id, start: start, end: end, label: act.label)
        }
    }

    private func timeDomain(points: [HRPoint]) -> ClosedRange<Date> {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = .current
        let baseDay = Formatters.parseISODate(day.date) ?? points.first?.date ?? Date()
        let midnight = cal.startOfDay(for: baseDay)
        let defaultStart = midnight.addingTimeInterval(-4 * 3600)
        let defaultEnd = midnight.addingTimeInterval(24 * 3600)
        let minDate = min(defaultStart, points.first?.date ?? defaultStart)
        let maxDate = max(defaultEnd, points.last?.date ?? defaultEnd)
        return minDate...maxDate
    }

    private func bpmDomain(points: [HRPoint]) -> ClosedRange<Int> {
        let minHr = points.map(\.hr).min() ?? 40
        let maxHr = points.map(\.hr).max() ?? 160
        let lo = max(30, Int(floor(Double(minHr - 6) / 10.0)) * 10)
        let hi = max(lo + 20, Int(ceil(Double(maxHr + 6) / 10.0)) * 10)
        return lo...hi
    }

    private func nearestPoint(to target: Date, in points: [HRPoint]) -> HRPoint? {
        guard !points.isEmpty else { return nil }
        let t = target.timeIntervalSince1970
        var lo = 0
        var hi = points.count - 1
        while hi - lo > 1 {
            let mid = (lo + hi) >> 1
            if Double(points[mid].id) < t { lo = mid } else { hi = mid }
        }
        return abs(Double(points[lo].id) - t) <= abs(Double(points[hi].id) - t) ? points[lo] : points[hi]
    }

    private func hrTooltipText(_ pt: HRPoint, activityLabel: String?) -> String {
        var text = "\(ClockFormatter.hhmm(pt.date)) · \(pt.hr) bpm"
        if pt.state == "SLEEP" {
            text += " · asleep"
        } else if let activityLabel {
            text += " · \(activityLabel)"
        }
        return text
    }

    private func legendSwatch(color: Color, border: Color, label: String) -> some View {
        HStack(spacing: 5) {
            RoundedRectangle(cornerRadius: 3, style: .continuous)
                .fill(color)
                .overlay(RoundedRectangle(cornerRadius: 3, style: .continuous).strokeBorder(border, lineWidth: 1))
                .frame(width: 12, height: 9)
                .accessibilityHidden(true)
            Text(label)
                .font(.system(size: 11.5, design: .monospaced))
                .foregroundStyle(OffbeatTheme.muted)
        }
    }

    private func placeholder(_ text: String) -> some View {
        Text(text)
            .font(.system(size: 13.5))
            .foregroundStyle(OffbeatTheme.muted)
            .frame(maxWidth: .infinity, minHeight: 140)
            .background(
                RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                    .fill(OffbeatTheme.surface2)
            )
    }
}

// MARK: - 30-Second Sleep Stages Hypnogram & Summary (matches SleepStagesChart.tsx)

struct SleepStagesSection: View {
    let day: DayMetric
    let stages: SleepStagesDetail?
    let demoMode: Bool
    let isLoading: Bool

    @State private var hoveredTimestamp: Date?

    private enum StageKey: String, CaseIterable {
        case wake, rem, light, deep

        var label: String {
            switch self {
            case .wake: return "Wake"
            case .rem: return "REM"
            case .light: return "Light"
            case .deep: return "Deep"
            }
        }

        var color: Color {
            switch self {
            case .wake: return OffbeatTheme.stageWake
            case .rem: return OffbeatTheme.stageRem
            case .light: return OffbeatTheme.stageLight
            case .deep: return OffbeatTheme.stageDeep
            }
        }

        static func parse(_ raw: String) -> StageKey {
            StageKey(rawValue: raw.lowercased()) ?? .light
        }
    }

    private struct StageRun: Identifiable {
        let id: Int
        let stage: StageKey
        let start: Date
        let end: Date
    }

    private var hasEpochStages: Bool {
        guard let stages, stages.available, !stages.epochs.isEmpty, stages.totalsMin != nil else { return false }
        return true
    }

    private var hasDayTotals: Bool {
        day.hasSleepStages
    }

    private var resolvedTotals: (wake: Double, rem: Double, light: Double, deep: Double)? {
        if hasEpochStages, let t = stages?.totalsMin {
            return (t.wake ?? 0, t.rem ?? 0, t.light ?? 0, t.deep ?? 0)
        }
        if hasDayTotals {
            return (day.wakeMin ?? 0, day.remMin ?? 0, day.lightMin ?? 0, day.deepMin ?? 0)
        }
        return nil
    }

    private var showMissingStrapNotice: Bool {
        !hasEpochStages && !hasDayTotals && day.source == "strap" && day.asleepH != nil && stages != nil && stages?.available == false
    }

    var body: some View {
        Group {
            if let totals = resolvedTotals {
                VStack(alignment: .leading, spacing: 14) {
                    headerRow

                    if hasEpochStages, let stages {
                        hypnogramChart(stages)
                    }

                    proportionalBar(totals)
                    totalsLegend(totals)

                    if !hasEpochStages && (day.stagesModel == "whoop" || day.source == "whoop") {
                        Text("WHOOP's export includes nightly stage totals without a 30-second hypnogram.")
                            .font(.system(size: 12.5))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                }
                .padding(.top, 20)
            } else if isLoading && (demoMode || day.source == "strap") && day.asleepH != nil {
                VStack(alignment: .leading, spacing: 10) {
                    Text("Sleep stages")
                        .font(.system(size: 14))
                        .foregroundStyle(OffbeatTheme.muted)
                    Text("Loading sleep stages…")
                        .font(.system(size: 13))
                        .foregroundStyle(OffbeatTheme.muted)
                        .frame(maxWidth: .infinity, minHeight: 96)
                        .background(
                            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                                .fill(OffbeatTheme.surface2)
                        )
                }
                .padding(.top, 20)
            } else if showMissingStrapNotice {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Sleep stages")
                        .font(.system(size: 14))
                        .foregroundStyle(OffbeatTheme.muted)
                    Text("Not enough R-R or motion data to estimate sleep stages for this night.")
                        .font(.system(size: 13))
                        .foregroundStyle(OffbeatTheme.muted)
                }
                .padding(.top, 20)
            }
        }
        .onChange(of: day.date) { _, _ in
            hoveredTimestamp = nil
        }
    }

    private var headerRow: some View {
        HStack {
            Text("Sleep stages")
                .font(.system(size: 14))
                .foregroundStyle(OffbeatTheme.muted)
            Spacer()
            Text(badgeText)
                .font(.system(size: 11.5, design: .monospaced))
                .foregroundStyle(OffbeatTheme.muted)
        }
    }

    private var badgeText: String {
        if hasEpochStages, let stages {
            if demoMode { return "demo hypnogram" }
            if stages.personalized == true {
                return "personalised (\(stages.personalNights ?? 0) WHOOP nights)"
            }
            return "open model estimate"
        }
        if day.stagesModel == "whoop" || day.source == "whoop" {
            return "WHOOP export totals"
        }
        return day.stagesModel ?? "stage totals"
    }

    private func hypnogramChart(_ stages: SleepStagesDetail) -> some View {
        let epochS = max(1, stages.epochSeconds ?? 30)
        let runs = groupRuns(stages.epochs, epochSeconds: epochS)
        let t0Unix = stages.sleepStart ?? stages.epochs.first?.t ?? 0
        let lastEnd = (stages.epochs.last?.t ?? t0Unix) + epochS
        let t0 = Date(timeIntervalSince1970: TimeInterval(t0Unix))
        let t1 = Date(timeIntervalSince1970: TimeInterval(max(stages.sleepEnd ?? lastEnd, t0Unix + epochS)))
        let hovered = hoveredTimestamp.flatMap { nearestEpoch(to: $0, in: stages.epochs) }

        return Chart {
            ForEach(runs) { run in
                RectangleMark(
                    xStart: .value("Start", run.start),
                    xEnd: .value("End", run.end),
                    y: .value("Stage", run.stage.label),
                    height: .fixed(15)
                )
                .foregroundStyle(run.stage.color)
                .cornerRadius(3)
            }

            if let hovered {
                let stage = StageKey.parse(hovered.stage)
                let hDate = Date(timeIntervalSince1970: TimeInterval(hovered.t))
                RuleMark(x: .value("Hovered", hDate))
                    .foregroundStyle(OffbeatTheme.muted)
                    .lineStyle(StrokeStyle(lineWidth: 1))
                    .annotation(
                        position: .top,
                        spacing: 4,
                        overflowResolution: .init(x: .fit(to: .chart), y: .fit(to: .chart))
                    ) {
                        chartTooltip(stageTooltipText(hovered, stage: stage))
                    }

                PointMark(
                    x: .value("Hovered", hDate),
                    y: .value("Stage", stage.label)
                )
                .foregroundStyle(OffbeatTheme.fg)
                .symbolSize(30)
            }
        }
        .chartXScale(domain: t0...t1)
        .chartYScale(domain: StageKey.allCases.map(\.label))
        .chartXAxis {
            AxisMarks(values: .automatic(desiredCount: 5)) { value in
                AxisValueLabel {
                    if let d = value.as(Date.self) {
                        Text(ClockFormatter.hhmm(d))
                            .font(.system(size: 10.5, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                }
            }
        }
        .chartYAxis {
            AxisMarks(position: .leading) {
                AxisGridLine(stroke: StrokeStyle(lineWidth: 0.75))
                    .foregroundStyle(OffbeatTheme.border)
                AxisValueLabel()
                    .font(.system(size: 10.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        }
        .chartOverlay { proxy in
            GeometryReader { geo in
                Color.clear
                    .contentShape(Rectangle())
                    .onContinuousHover { phase in
                        switch phase {
                        case .active(let location):
                            guard let plotAnchor = proxy.plotFrame else { return }
                            let plotRect = geo[plotAnchor]
                            let xPos = location.x - plotRect.origin.x
                            guard xPos >= 0, xPos <= plotRect.width else {
                                hoveredTimestamp = nil
                                return
                            }
                            hoveredTimestamp = proxy.value(atX: xPos, as: Date.self)
                        case .ended:
                            hoveredTimestamp = nil
                        }
                    }
            }
        }
        .frame(height: 132)
        .accessibilityLabel("Estimated sleep stages hypnogram on \(Formatters.longDate(day.date))")
    }

    private func proportionalBar(_ totals: (wake: Double, rem: Double, light: Double, deep: Double)) -> some View {
        let sum = max(1, totals.wake + totals.rem + totals.light + totals.deep)
        let segs: [(StageKey, Double)] = [
            (.wake, totals.wake), (.rem, totals.rem), (.light, totals.light), (.deep, totals.deep)
        ].filter { ($0.1 / sum) > 0.002 }

        return GeometryReader { geo in
            let spacing: CGFloat = 1.5
            let avail = max(0, geo.size.width - CGFloat(max(0, segs.count - 1)) * spacing)
            HStack(spacing: spacing) {
                ForEach(segs, id: \.0) { stage, mins in
                    Rectangle()
                        .fill(stage.color)
                        .frame(width: max(2, avail * (mins / sum)))
                }
            }
        }
        .frame(height: 8)
        .background(OffbeatTheme.surface2)
        .clipShape(Capsule())
        .accessibilityLabel("Sleep stage proportions")
    }

    private func totalsLegend(_ totals: (wake: Double, rem: Double, light: Double, deep: Double)) -> some View {
        let sum = max(1, totals.wake + totals.rem + totals.light + totals.deep)
        let rows: [(StageKey, Double)] = [
            (.wake, totals.wake), (.rem, totals.rem), (.light, totals.light), (.deep, totals.deep)
        ]

        return HStack(spacing: 0) {
            ForEach(rows, id: \.0) { stage, mins in
                let pct = Int(((mins / sum) * 100.0).rounded())
                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 6) {
                        RoundedRectangle(cornerRadius: 2)
                            .fill(stage.color)
                            .frame(width: 8, height: 8)
                            .accessibilityHidden(true)
                        Text(stage.label)
                            .font(.system(size: 12.5))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                    HStack(alignment: .firstTextBaseline, spacing: 5) {
                        Text(Formatters.minutes(mins))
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

    private func groupRuns(_ epochs: [SleepStageEpoch], epochSeconds: Int) -> [StageRun] {
        var runs: [(id: Int, stage: StageKey, t0: Int, t1: Int)] = []
        for (idx, e) in epochs.enumerated() {
            let st = StageKey.parse(e.stage)
            if let last = runs.last, last.stage == st, e.t - last.t1 <= epochSeconds {
                runs[runs.count - 1].t1 = e.t + epochSeconds
            } else {
                runs.append((idx, st, e.t, e.t + epochSeconds))
            }
        }
        return runs.map {
            StageRun(
                id: $0.id,
                stage: $0.stage,
                start: Date(timeIntervalSince1970: TimeInterval($0.t0)),
                end: Date(timeIntervalSince1970: TimeInterval($0.t1))
            )
        }
    }

    private func nearestEpoch(to target: Date, in epochs: [SleepStageEpoch]) -> SleepStageEpoch? {
        guard !epochs.isEmpty else { return nil }
        let t = target.timeIntervalSince1970
        var lo = 0
        var hi = epochs.count - 1
        while hi - lo > 1 {
            let mid = (lo + hi) >> 1
            if Double(epochs[mid].t) < t { lo = mid } else { hi = mid }
        }
        return abs(Double(epochs[lo].t) - t) <= abs(Double(epochs[hi].t) - t) ? epochs[lo] : epochs[hi]
    }

    private func stageTooltipText(_ epoch: SleepStageEpoch, stage: StageKey) -> String {
        let time = ClockFormatter.hhmm(Date(timeIntervalSince1970: TimeInterval(epoch.t)))
        let prob: Double? = {
            guard let p = epoch.probs else { return nil }
            switch stage {
            case .wake: return p.wake
            case .rem: return p.rem
            case .light: return p.light
            case .deep: return p.deep
            }
        }()
        if let prob, prob > 0 {
            return "\(time) · \(stage.label) (\(Int((prob * 100.0).rounded()))%)"
        }
        return "\(time) · \(stage.label)"
    }
}

// MARK: - Shared Chart Helpers

private func chartTooltip(_ text: String) -> some View {
    Text(text)
        .font(.system(size: 11.5, weight: .medium, design: .monospaced))
        .foregroundStyle(OffbeatTheme.pillFg)
        .padding(.horizontal, 9)
        .padding(.vertical, 5)
        .background(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(OffbeatTheme.pillBg)
        )
        .fixedSize()
}

private enum ClockFormatter {
    @MainActor
    private static let formatter: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "HH:mm"
        return f
    }()

    @MainActor
    static func hhmm(_ date: Date) -> String {
        formatter.string(from: date)
    }
}
