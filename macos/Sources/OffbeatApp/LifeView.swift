import SwiftUI
import OffbeatCore

struct LifeView: View {
    let store: AppStore
    @State private var selectedTab: LifeTab = .healthCoach

    private enum LifeTab: String, CaseIterable, Identifiable {
        case healthCoach = "Health & Coach"
        case longevity = "Longevity"
        case activity = "Activity"
        case journal = "Journal"

        var id: String { rawValue }
    }

    var body: some View {
        OffbeatPageContainer {
            // Editorial heading + capsule subtab bar
            HStack(alignment: .bottom, spacing: 20) {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Offbeat Life")
                        .font(.system(size: 36, weight: .regular))
                        .tracking(-1.2)
                        .foregroundStyle(OffbeatTheme.fg)
                    Text("Health monitor, sleep coach, longevity, workouts, and journal.")
                        .font(.system(size: 16))
                        .foregroundStyle(OffbeatTheme.body)
                }

                Spacer(minLength: 16)

                OffbeatSegmentedBar(
                    options: LifeTab.allCases,
                    selection: $selectedTab,
                    label: { $0.rawValue }
                )
            }

            if let life = store.life {
                OffbeatPanel(
                    title: selectedTab.rawValue,
                    right: { panelRightPill(life) }
                ) {
                    VStack(alignment: .leading, spacing: 18) {
                        switch selectedTab {
                        case .healthCoach:
                            healthAndCoachContent(life)
                        case .longevity:
                            longevityContent(life)
                        case .activity:
                            activityContent(life)
                        case .journal:
                            journalContent(life)
                        }
                    }
                    .padding(24)
                }
            } else {
                OffbeatEmptyState(
                    title: "Offbeat Life unavailable.",
                    message: "Sync data from your strap or turn on Demo Mode under Strap & Data to view Health Monitor, Offbeat Age, VO2 max, and Sleep Coach."
                )
            }
        }
    }

    @ViewBuilder
    private func panelRightPill(_ life: LifeOverview) -> some View {
        switch selectedTab {
        case .healthCoach:
            if let monitor = life.healthMonitor {
                OffbeatMonoBadge(
                    text: monitor.statusSummary,
                    accented: (monitor.outOfRangeCount ?? 0) == 0
                )
            }
        case .longevity:
            if let cat = life.vo2Max?.category?.label {
                OffbeatMonoBadge(text: "VO2 · \(cat)", accented: true)
            }
        case .activity:
            OffbeatMonoBadge(text: "\(life.workouts?.count ?? 0) sessions")
        case .journal:
            OffbeatMonoBadge(text: "\(store.recentJournalEntries.count) logged")
        }
    }

    // MARK: - Tab 1: Health & Coach

    @ViewBuilder
    private func healthAndCoachContent(_ life: LifeOverview) -> some View {
        if let monitor = life.healthMonitor {
            innerCard(title: "Health Monitor", pill: monitor.date.map(Formatters.shortDate)) {
                let cols = Array(repeating: GridItem(.flexible(), spacing: 10), count: 5)
                LazyVGrid(columns: cols, spacing: 10) {
                    ForEach(monitor.vitals) { vital in
                        VStack(alignment: .leading, spacing: 6) {
                            HStack(spacing: 6) {
                                Circle()
                                    .fill(OffbeatTheme.vitalStatusColor(vital.status))
                                    .frame(width: 7, height: 7)
                                Text(vital.label)
                                    .font(.system(size: 12))
                                    .foregroundStyle(OffbeatTheme.muted)
                                    .lineLimit(1)
                            }
                            HStack(alignment: .firstTextBaseline, spacing: 2) {
                                Text(vital.value.map { Formatters.number($0, decimals: 1) } ?? "-")
                                    .font(.system(size: 20, weight: .medium))
                                    .monospacedDigit()
                                    .foregroundStyle(OffbeatTheme.fg)
                                if let unit = vital.unit, vital.value != nil {
                                    Text(unit)
                                        .font(.system(size: 11.5))
                                        .foregroundStyle(OffbeatTheme.muted)
                                }
                            }
                            if let base = vital.baseline {
                                Text("normal \(Formatters.number(base, decimals: 1))\(vital.unit ?? "")")
                                    .font(.system(size: 11, design: .monospaced))
                                    .foregroundStyle(OffbeatTheme.muted)
                                    .lineLimit(1)
                            } else if let note = vital.note {
                                Text(note)
                                    .font(.system(size: 11, design: .monospaced))
                                    .foregroundStyle(OffbeatTheme.muted)
                                    .lineLimit(1)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(12)
                        .background(
                            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                                .fill(OffbeatTheme.surface)
                        )
                        .overlay(
                            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                                .strokeBorder(OffbeatTheme.hairline, lineWidth: 1)
                        )
                    }
                }

                if let flags = monitor.flags, !flags.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        ForEach(flags) { flag in
                            HStack(alignment: .top, spacing: 8) {
                                Circle()
                                    .fill(OffbeatTheme.red)
                                    .frame(width: 6, height: 6)
                                    .padding(.top, 5)
                                Text(flag.text)
                                    .font(.system(size: 13))
                                    .foregroundStyle(OffbeatTheme.fg)
                            }
                        }
                    }
                    .padding(12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(
                        RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                            .fill(OffbeatTheme.red.opacity(0.08))
                    )
                }
            }
        }

        // Strain Coach guidance derived from active recovery band
        if let day = store.activeDay, let band = day.recoveryBand {
            innerCard(title: "Strain Coach", pill: band.rawValue) {
                HStack(alignment: .center, spacing: 24) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Target strain")
                            .font(.system(size: 12.5))
                            .foregroundStyle(OffbeatTheme.muted)
                        Text(targetStrainRange(for: band))
                            .font(.system(size: 28, weight: .regular))
                            .tracking(-0.8)
                            .monospacedDigit()
                            .foregroundStyle(OffbeatTheme.fg)
                    }
                    Rectangle().fill(OffbeatTheme.border).frame(width: 1, height: 42)
                    Text(strainAdvice(for: band))
                        .font(.system(size: 14))
                        .foregroundStyle(OffbeatTheme.body)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                }
            }
        }

        if let coach = life.sleepCoach {
            innerCard(
                title: "Sleep Coach",
                pill: coach.consistency?.score.map { "Consistency \($0)%" }
            ) {
                HStack(spacing: 28) {
                    coachStat("Tonight's need", Formatters.hoursMinutes(coach.tonightNeedH))
                    coachStat("Sleep debt", Formatters.hoursMinutes(coach.debtH))
                    coachStat("Baseline", Formatters.hoursMinutes(coach.baselineH))
                    if let wake = coach.wakeTime {
                        coachStat("Target wake", wake)
                    }
                    Spacer()
                }

                if let plans = coach.plans, !plans.isEmpty {
                    let cols = Array(repeating: GridItem(.flexible(), spacing: 10), count: min(3, plans.count))
                    LazyVGrid(columns: cols, spacing: 10) {
                        ForEach(plans) { plan in
                            VStack(alignment: .leading, spacing: 4) {
                                Text(plan.label)
                                    .font(.system(size: 12.5, weight: .medium))
                                    .foregroundStyle(OffbeatTheme.body)
                                Text(plan.bedtime)
                                    .font(.system(size: 22, weight: .medium))
                                    .monospacedDigit()
                                    .foregroundStyle(OffbeatTheme.fg)
                                Text("\(Formatters.hoursMinutes(plan.sleepH)) sleep · \(Formatters.hoursMinutes(plan.inBedH)) in bed")
                                    .font(.system(size: 11, design: .monospaced))
                                    .foregroundStyle(OffbeatTheme.muted)
                                    .lineLimit(1)
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(12)
                            .background(
                                RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                                    .fill(OffbeatTheme.surface)
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                                    .strokeBorder(OffbeatTheme.hairline, lineWidth: 1)
                            )
                        }
                    }
                }
            }
        }
    }

    // MARK: - Tab 2: Longevity

    private func longevityContent(_ life: LifeOverview) -> some View {
        let cols = [GridItem(.flexible(), spacing: 16), GridItem(.flexible(), spacing: 16)]
        return LazyVGrid(columns: cols, alignment: .leading, spacing: 16) {
            innerCard(title: "Offbeat Age", pill: life.healthspan?.paceOfAging.map { String(format: "%.2fx pace", $0) }) {
                if let span = life.healthspan, span.available {
                    if let age = span.offbeatAge {
                        HStack(alignment: .firstTextBaseline, spacing: 10) {
                            Text(Formatters.number(age, decimals: 1))
                                .font(.system(size: 36, weight: .regular))
                                .tracking(-1.0)
                                .monospacedDigit()
                                .foregroundStyle(OffbeatTheme.fg)
                            if let offset = span.ageOffsetYears {
                                Text(String(format: "%+.1f yr", offset))
                                    .font(.system(size: 14, weight: .medium, design: .monospaced))
                                    .foregroundStyle(offset <= 0 ? OffbeatTheme.green : OffbeatTheme.yellow)
                            }
                        }
                    } else if let offset = span.ageOffsetYears {
                        Text(String(format: "%+.1f yr", offset))
                            .font(.system(size: 36, weight: .regular))
                            .monospacedDigit()
                            .foregroundStyle(offset <= 0 ? OffbeatTheme.green : OffbeatTheme.yellow)
                    }

                    if let chrono = span.chronologicalAge {
                        Text("Compared with chronological age \(chrono).")
                            .font(.system(size: 13.5))
                            .foregroundStyle(OffbeatTheme.body)
                    } else if let hint = span.profileHint {
                        Text(hint)
                            .font(.system(size: 13.5))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                } else {
                    Text(life.healthspan?.reason ?? "Needs at least 3 days of biometric data.")
                        .font(.system(size: 14))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }

            innerCard(title: "VO2 Max (Est.)", pill: life.vo2Max?.category?.label) {
                if let vo2 = life.vo2Max, vo2.available, let val = vo2.value {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(String(format: "%.1f", val))
                            .font(.system(size: 36, weight: .regular))
                            .tracking(-1.0)
                            .monospacedDigit()
                            .foregroundStyle(OffbeatTheme.fg)
                        Text(vo2.unit ?? "mL/kg/min")
                            .font(.system(size: 13))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                    HStack(spacing: 12) {
                        if let d30 = vo2.delta30d {
                            Text(String(format: "%+.1f over 30d", d30))
                                .font(.system(size: 12.5, design: .monospaced))
                                .foregroundStyle(d30 >= 0 ? OffbeatTheme.green : OffbeatTheme.red)
                        }
                        if let note = vo2.methodNote {
                            Text(note)
                                .font(.system(size: 12.5))
                                .foregroundStyle(OffbeatTheme.muted)
                                .lineLimit(1)
                        }
                    }
                } else {
                    Text("Needs resting HR history and age/max HR in your profile.")
                        .font(.system(size: 14))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }
        }
    }

    // MARK: - Tab 3: Activity

    @ViewBuilder
    private func activityContent(_ life: LifeOverview) -> some View {
        let workouts = life.workouts ?? []
        if workouts.isEmpty {
            Text("No workouts detected or imported yet.")
                .font(.system(size: 14.5))
                .foregroundStyle(OffbeatTheme.muted)
                .padding(.vertical, 12)
        } else {
            VStack(spacing: 8) {
                ForEach(workouts) { w in
                    HStack(spacing: 14) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(w.label)
                                .font(.system(size: 14, weight: .medium))
                                .foregroundStyle(OffbeatTheme.fg)
                            Text(workoutMeta(w))
                                .font(.system(size: 12, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.muted)
                        }
                        Spacer()
                        HStack(spacing: 10) {
                            if let kcal = w.caloriesKcal {
                                Text("\(Int(kcal.rounded())) kcal")
                                    .font(.system(size: 12, design: .monospaced))
                                    .foregroundStyle(OffbeatTheme.muted)
                            }
                            if let strain = w.strain {
                                OffbeatMonoBadge(text: String(format: "strain %.1f", strain))
                            }
                        }
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 11)
                    .background(
                        RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                            .fill(OffbeatTheme.surface2)
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                            .strokeBorder(OffbeatTheme.hairline, lineWidth: 1)
                    )
                }
            }
        }
    }

    // MARK: - Tab 4: Journal

    @ViewBuilder
    private func journalContent(_ life: LifeOverview) -> some View {
        let entries = store.recentJournalEntries
        if entries.isEmpty {
            Text("No journal entries yet. Log habits with `offbeat journal log <behavior> yes|no`.")
                .font(.system(size: 14.5))
                .foregroundStyle(OffbeatTheme.muted)
                .padding(.vertical, 12)
        } else {
            let cols = [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)]
            LazyVGrid(columns: cols, spacing: 10) {
                ForEach(entries) { entry in
                    HStack(spacing: 10) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(entry.label)
                                .font(.system(size: 13.5, weight: .medium))
                                .foregroundStyle(OffbeatTheme.fg)
                            HStack(spacing: 6) {
                                Text(Formatters.shortDate(entry.date))
                                    .font(.system(size: 11.5, design: .monospaced))
                                    .foregroundStyle(OffbeatTheme.muted)
                                if let notes = entry.notes, !notes.isEmpty {
                                    Text("· \(notes)")
                                        .font(.system(size: 11.5))
                                        .foregroundStyle(OffbeatTheme.muted)
                                        .lineLimit(1)
                                }
                            }
                        }
                        Spacer(minLength: 8)
                        Text(entry.value ? "Yes" : "No")
                            .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                            .foregroundStyle(entry.value ? Color.white : OffbeatTheme.body)
                            .padding(.horizontal, 9)
                            .padding(.vertical, 3.5)
                            .background(
                                Capsule()
                                    .fill(entry.value ? OffbeatTheme.green : OffbeatTheme.surface)
                            )
                            .overlay(
                                Capsule()
                                    .strokeBorder(entry.value ? Color.clear : OffbeatTheme.border, lineWidth: 1)
                            )
                    }
                    .padding(.horizontal, 13)
                    .padding(.vertical, 10)
                    .background(
                        RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                            .fill(OffbeatTheme.surface2)
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                            .strokeBorder(OffbeatTheme.hairline, lineWidth: 1)
                    )
                }
            }
        }
    }

    // MARK: - Helpers

    private func innerCard<Content: View>(
        title: String,
        pill: String? = nil,
        @ViewBuilder content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text(title)
                    .font(.system(size: 15.5, weight: .medium))
                    .tracking(-0.2)
                    .foregroundStyle(OffbeatTheme.fg)
                Spacer()
                if let pill {
                    Text(pill)
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.body)
                        .padding(.horizontal, 9)
                        .padding(.vertical, 3.5)
                        .background(Capsule().fill(OffbeatTheme.surface))
                        .overlay(Capsule().strokeBorder(OffbeatTheme.hairline, lineWidth: 1))
                }
            }
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(18)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(OffbeatTheme.surface2)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(OffbeatTheme.hairline, lineWidth: 1)
        )
    }

    private func coachStat(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(.system(size: 12.5))
                .foregroundStyle(OffbeatTheme.muted)
            Text(value)
                .font(.system(size: 22, weight: .regular))
                .monospacedDigit()
                .foregroundStyle(OffbeatTheme.fg)
        }
    }

    private func workoutMeta(_ w: WorkoutSummary) -> String {
        var parts = [Formatters.shortDate(w.date)]
        if let start = w.start, let end = w.end { parts.append("\(start)-\(end)") }
        if let dur = w.durationMin { parts.append("\(Int(dur.rounded()))m") }
        if let hr = w.avgHr { parts.append("avg \(Int(hr.rounded())) bpm") }
        return parts.joined(separator: " · ")
    }

    private func targetStrainRange(for band: RecoveryBand) -> String {
        switch band {
        case .recovered: return "14.0 – 18.0"
        case .steady: return "10.0 – 14.0"
        case .runDown: return "0.0 – 8.0"
        }
    }

    private func strainAdvice(for band: RecoveryBand) -> String {
        switch band {
        case .recovered:
            return "Body is primed for high-output training or peak effort."
        case .steady:
            return "Good day for steady aerobic volume or moderate strength work."
        case .runDown:
            return "Prioritize restorative movement, hydration, and an earlier bedtime."
        }
    }
}
