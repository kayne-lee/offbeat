import Charts
import SwiftUI
import OffbeatCore

// MARK: - Tab 3: Stress & Workouts

struct LifeActivitySection: View {
    let store: AppStore
    let life: LifeOverview

    @State private var editingWorkoutId: String?
    @State private var editLabel: String = ""
    @State private var savingWorkoutId: String?
    @State private var dismissedWorkout: WorkoutSummary?
    @State private var uploadingWorkoutId: String?
    @State private var actionFeedback: String?
    @State private var actionError: String?

    private var stravaConnected: Bool {
        !store.demoMode && (store.stravaStatus?.connected == true)
    }

    private var isMutatingWorkout: Bool {
        savingWorkoutId != nil || uploadingWorkoutId != nil
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            if let stress = life.stress {
                stressMonitorCard(stress)
            }
            workoutsCard
        }
        .task {
            if !store.demoMode && store.stravaStatus == nil {
                await store.fetchStravaStatus()
            }
        }
    }

    // MARK: - Stress Monitor

    private func stressMonitorCard(_ stress: StressSummary) -> some View {
        let pill: String? = stress.available
            ? "avg \(LifeFormat.compact(stress.avgScore)) · peak \(LifeFormat.compact(stress.peakScore))"
            : nil

        return LifeInnerCard(title: "Stress Monitor (0–3 scale)", pill: pill) {
            let points = stress.points ?? []
            if points.contains(where: { $0.score != nil }) {
                IntradayStressChart(points: points)
            } else {
                Text("No quiet waking windows recorded on this day.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.muted)
                    .padding(.vertical, 8)
            }

            if stress.available {
                Text("Low \(stress.lowMin ?? 0)m · Medium \(stress.mediumMin ?? 0)m · High \(stress.highMin ?? 0)m · Activity excluded \(stress.activityMin ?? 0)m")
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }

            LifeMethodDisclosure(method: stress.method, disclaimer: stress.disclaimer)
        }
    }

    // MARK: - Workouts List (Rename, Dismiss + Undo, Send to Strava)

    private var workoutsCard: some View {
        let workouts = life.workouts ?? []
        return LifeInnerCard(title: "Workouts (\(workouts.count))") {
            if store.demoMode {
                Text("Editing disabled in Demo Mode")
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            } else {
                Text("Auto-detected from HR + motion & WHOOP import")
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        } content: {
            if let dismissed = dismissedWorkout {
                undoBanner(for: dismissed)
            }

            if let feedback = actionFeedback {
                Text(feedback)
                    .font(.system(size: 12.5))
                    .foregroundStyle(OffbeatTheme.green)
            }

            if let err = actionError {
                Text(err)
                    .font(.system(size: 12.5))
                    .foregroundStyle(OffbeatTheme.red)
            }

            if workouts.isEmpty {
                Text("No workouts detected or imported in this window.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.muted)
                    .padding(.vertical, 8)
            } else {
                VStack(spacing: 8) {
                    ForEach(workouts) { workout in
                        workoutRow(workout)
                    }
                }
            }
        }
    }

    private func undoBanner(for dismissed: WorkoutSummary) -> some View {
        HStack(spacing: 10) {
            Text("Dismissed \(dismissed.label) (\(Formatters.shortDate(dismissed.date))).")
                .font(.system(size: 13))
                .foregroundStyle(OffbeatTheme.fg)
            Spacer()
            Button("Undo") {
                Task { await restoreDismissed(dismissed) }
            }
            .buttonStyle(LifeInlineButtonStyle(activeFill: OffbeatTheme.accentSoft, activeForeground: OffbeatTheme.accent))
            .disabled(store.demoMode || isMutatingWorkout)

            Button {
                dismissedWorkout = nil
            } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(OffbeatTheme.muted)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Close undo notice")
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .background(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .fill(OffbeatTheme.surface)
        )
        .overlay(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .strokeBorder(OffbeatTheme.border, lineWidth: 1)
        )
    }

    private func workoutRow(_ w: WorkoutSummary) -> some View {
        let isEditing = editingWorkoutId == w.id
        let isBusy = isMutatingWorkout

        return VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .center, spacing: 12) {
                VStack(alignment: .leading, spacing: 3) {
                    if isEditing {
                        HStack(spacing: 6) {
                            TextField("Workout label", text: $editLabel)
                                .textFieldStyle(.roundedBorder)
                                .frame(maxWidth: 220)
                                .onSubmit {
                                    Task { await saveRename(w) }
                                }

                            if let catalog = life.sportCatalog, !catalog.isEmpty {
                                Menu {
                                    ForEach(catalog, id: \.self) { sport in
                                        Button(sport) { editLabel = sport }
                                    }
                                } label: {
                                    Image(systemName: "chevron.down.circle")
                                        .foregroundStyle(OffbeatTheme.muted)
                                }
                                .menuStyle(.borderlessButton)
                                .fixedSize()
                                .help("Choose from sport catalog")
                            }

                            Button("Save") {
                                Task { await saveRename(w) }
                            }
                            .buttonStyle(LifeInlineButtonStyle(activeFill: OffbeatTheme.pillBg, activeForeground: OffbeatTheme.pillFg))
                            .disabled(editLabel.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || isBusy)

                            Button("Cancel") {
                                editingWorkoutId = nil
                            }
                            .buttonStyle(LifeInlineButtonStyle())
                        }
                    } else {
                        Text(w.label)
                            .font(.system(size: 14, weight: .medium))
                            .foregroundStyle(OffbeatTheme.fg)
                    }

                    Text(workoutMeta(w))
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                }

                Spacer(minLength: 8)

                HStack(spacing: 8) {
                    if let kcal = w.caloriesKcal {
                        Text("\(Int(kcal.rounded())) kcal")
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                    if let strain = w.strain {
                        LifeCardPill(text: "strain \(LifeFormat.compact(strain))")
                    }

                    if !isEditing {
                        Button("Rename") {
                            actionError = nil
                            actionFeedback = nil
                            editingWorkoutId = w.id
                            editLabel = w.label
                        }
                        .buttonStyle(LifeInlineButtonStyle())
                        .disabled(store.demoMode || isBusy)
                    }

                    if w.source == "strap" {
                        stravaControl(for: w)

                        Button("Dismiss") {
                            Task { await dismissWorkout(w) }
                        }
                        .buttonStyle(LifeInlineButtonStyle())
                        .disabled(store.demoMode || isBusy)
                    }
                }
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
        .background(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .fill(OffbeatTheme.surface)
        )
        .overlay(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .strokeBorder(OffbeatTheme.hairline, lineWidth: 1)
        )
    }

    @ViewBuilder
    private func stravaControl(for w: WorkoutSummary) -> some View {
        if w.stravaUploaded == true {
            if !store.demoMode,
               let activityId = w.stravaActivityId,
               let url = URL(string: "https://www.strava.com/activities/\(activityId)") {
                Link("Sent ↗", destination: url)
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(OffbeatTheme.green)
                    .padding(.horizontal, 9)
                    .padding(.vertical, 4.5)
                    .background(
                        RoundedRectangle(cornerRadius: 7, style: .continuous)
                            .fill(OffbeatTheme.green.opacity(0.12))
                    )
            } else {
                LifeCardPill(text: "Sent", tint: OffbeatTheme.green)
            }
        } else if stravaConnected {
            let uploading = uploadingWorkoutId == w.id
            Button(uploading ? "Sending…" : "Send to Strava") {
                Task { await sendToStrava(w) }
            }
            .buttonStyle(LifeInlineButtonStyle(activeFill: OffbeatTheme.accentSoft, activeForeground: OffbeatTheme.accent))
            .disabled(store.demoMode || isMutatingWorkout)
        }
    }

    // MARK: - Actions

    private func saveRename(_ w: WorkoutSummary) async {
        let trimmed = editLabel.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        savingWorkoutId = w.id
        actionError = nil
        actionFeedback = nil
        defer { savingWorkoutId = nil }

        let ok = await store.relabelWorkout(id: w.id, label: trimmed)
        if ok {
            editingWorkoutId = nil
        } else {
            actionError = store.lastError ?? "Couldn't rename workout."
        }
    }

    private func dismissWorkout(_ w: WorkoutSummary) async {
        if editingWorkoutId == w.id { editingWorkoutId = nil }
        savingWorkoutId = w.id
        actionError = nil
        actionFeedback = nil
        defer { savingWorkoutId = nil }

        let ok = await store.dismissWorkout(id: w.id)
        if ok {
            dismissedWorkout = w
        } else {
            actionError = store.lastError ?? "Couldn't dismiss workout."
        }
    }

    private func restoreDismissed(_ w: WorkoutSummary) async {
        savingWorkoutId = w.id
        actionError = nil
        actionFeedback = nil
        defer { savingWorkoutId = nil }

        let ok = await store.restoreWorkout(id: w.id)
        if ok {
            dismissedWorkout = nil
        } else {
            actionError = store.lastError ?? "Couldn't restore workout."
        }
    }

    private func sendToStrava(_ w: WorkoutSummary) async {
        uploadingWorkoutId = w.id
        actionError = nil
        actionFeedback = nil
        defer { uploadingWorkoutId = nil }

        do {
            _ = try await store.cli.uploadToStrava(workoutId: w.id)
            actionFeedback = "Sent \(w.label) to Strava."
            await store.fetchLifeFor(date: store.activeDay?.date)
        } catch {
            actionError = error.localizedDescription
        }
    }

    private func workoutMeta(_ w: WorkoutSummary) -> String {
        var parts = [Formatters.shortDate(w.date)]
        if let start = w.start, let end = w.end { parts.append("\(start)–\(end)") }
        if let dur = w.durationMin { parts.append("\(Int(dur.rounded()))m") }
        if let avg = w.avgHr, let max = w.maxHr {
            parts.append("HR \(Int(avg.rounded()))/\(Int(max.rounded())) bpm")
        } else if let avg = w.avgHr {
            parts.append("avg \(Int(avg.rounded())) bpm")
        }
        return parts.joined(separator: " · ")
    }
}

// MARK: - Intraday Stress Swift Chart (0–3 scale with sleep/activity bands + hover tooltip)

private struct IntradayStressChart: View {
    let points: [StressPoint]

    private struct Band: Identifiable {
        let id: Int
        let zone: String
        let start: Date
        let end: Date
    }

    private struct SegmentedPoint: Identifiable {
        let id: Int
        let segment: Int
        let date: Date
        let score: Double
    }

    @State private var hovered: StressPoint?

    private var bands: [Band] {
        var out: [Band] = []
        for i in points.indices {
            let p = points[i]
            guard p.zone == "sleep" || p.zone == "activity" else { continue }
            let step: Int = (i + 1 < points.count)
                ? min(900, max(60, points[i + 1].t - p.t))
                : 300
            let start = Date(timeIntervalSince1970: TimeInterval(p.t))
            let end = Date(timeIntervalSince1970: TimeInterval(p.t + step))
            if let last = out.last,
               last.zone == p.zone,
               start.timeIntervalSince(last.end) <= TimeInterval(step) {
                out[out.count - 1] = Band(id: last.id, zone: last.zone, start: last.start, end: end)
            } else {
                out.append(Band(id: out.count, zone: p.zone ?? "sleep", start: start, end: end))
            }
        }
        return out
    }

    private var segmentedSeries: [SegmentedPoint] {
        var out: [SegmentedPoint] = []
        var segment = 0
        var inSegment = false
        for p in points {
            if let score = p.score {
                if !inSegment {
                    segment += 1
                    inSegment = true
                }
                out.append(SegmentedPoint(
                    id: p.t,
                    segment: segment,
                    date: Date(timeIntervalSince1970: TimeInterval(p.t)),
                    score: min(3.0, max(0.0, score))
                ))
            } else {
                inSegment = false
            }
        }
        return out
    }

    var body: some View {
        let bandList = bands
        let series = segmentedSeries
        let hasSleep = bandList.contains { $0.zone == "sleep" }
        let hasActivity = bandList.contains { $0.zone == "activity" }

        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 14) {
                legendItem(color: OffbeatTheme.accent, label: "stress")
                if hasSleep {
                    legendItem(color: OffbeatTheme.accentSoft, label: "sleep")
                }
                if hasActivity {
                    legendItem(color: OffbeatTheme.yellow.opacity(0.32), label: "activity")
                }
                Spacer()
                if let h = hovered {
                    Text(hoverSummary(h))
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.fg)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(Capsule().fill(OffbeatTheme.surface))
                        .overlay(Capsule().strokeBorder(OffbeatTheme.border, lineWidth: 1))
                }
            }

            Chart {
                ForEach(bandList) { b in
                    RectangleMark(
                        xStart: .value("Start", b.start),
                        xEnd: .value("End", b.end),
                        yStart: .value("Min", 0.0),
                        yEnd: .value("Max", 3.0)
                    )
                    .foregroundStyle(b.zone == "sleep" ? OffbeatTheme.accentSoft : OffbeatTheme.yellow.opacity(0.16))
                }

                ForEach(series) { pt in
                    LineMark(
                        x: .value("Time", pt.date),
                        y: .value("Stress", pt.score),
                        series: .value("Segment", pt.segment)
                    )
                    .foregroundStyle(OffbeatTheme.accent)
                    .lineStyle(StrokeStyle(lineWidth: 1.8, lineCap: .round, lineJoin: .round))
                }

                if let h = hovered {
                    let hDate = Date(timeIntervalSince1970: TimeInterval(h.t))
                    RuleMark(x: .value("Cursor", hDate))
                        .foregroundStyle(OffbeatTheme.muted.opacity(0.7))
                        .lineStyle(StrokeStyle(lineWidth: 1, dash: [2, 3]))
                    if let s = h.score {
                        PointMark(x: .value("Cursor", hDate), y: .value("Stress", min(3.0, max(0.0, s))))
                            .foregroundStyle(OffbeatTheme.accent)
                            .symbolSize(36)
                    }
                }
            }
            .chartYScale(domain: 0...3)
            .chartYAxis {
                AxisMarks(position: .leading, values: [0, 1, 2, 3]) {
                    AxisGridLine(stroke: StrokeStyle(lineWidth: 0.75, dash: [2, 3]))
                        .foregroundStyle(OffbeatTheme.border)
                    AxisValueLabel()
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }
            .chartXAxis {
                AxisMarks(values: .automatic(desiredCount: 5)) {
                    AxisValueLabel(format: .dateTime.hour(.twoDigits(amPM: .omitted)).minute(.twoDigits))
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }
            .chartOverlay { proxy in
                GeometryReader { geo in
                    Rectangle()
                        .fill(Color.clear)
                        .contentShape(Rectangle())
                        .onContinuousHover { phase in
                            switch phase {
                            case .active(let loc):
                                guard let plotFrame = proxy.plotFrame else { return }
                                let xPos = loc.x - geo[plotFrame].origin.x
                                guard let date = proxy.value(atX: xPos, as: Date.self) else { return }
                                let ts = date.timeIntervalSince1970
                                hovered = points.min(by: { abs(Double($0.t) - ts) < abs(Double($1.t) - ts) })
                            case .ended:
                                hovered = nil
                            }
                        }
                }
            }
            .frame(height: 175)
        }
    }

    private func legendItem(color: Color, label: String) -> some View {
        HStack(spacing: 6) {
            RoundedRectangle(cornerRadius: 3)
                .fill(color)
                .frame(width: 12, height: 8)
                .accessibilityHidden(true)
            Text(label)
                .font(.system(size: 11.5, design: .monospaced))
                .foregroundStyle(OffbeatTheme.muted)
        }
    }

    private func hoverSummary(_ h: StressPoint) -> String {
        let clock = LifeFormat.formatClock(unixSeconds: h.t)
        let hrPart = h.hr.map { " · \($0) bpm" } ?? ""
        if let score = h.score {
            let zone = h.zone.map { " (\($0))" } ?? ""
            let hrvPart = h.hrvMs.map { " · HRV \(Int($0.rounded())) ms" } ?? ""
            return "\(clock) · \(String(format: "%.1f", score))\(zone)\(hrPart)\(hrvPart)"
        }
        let state = h.zone == "sleep" ? "asleep" : (h.zone == "activity" ? "activity" : "no reading")
        return "\(clock) · \(state)\(hrPart)"
    }
}
