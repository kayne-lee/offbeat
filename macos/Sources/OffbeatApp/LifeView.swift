import SwiftUI
import OffbeatCore

struct LifeView: View {
    let store: AppStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                if let life = store.life {
                    if let monitor = life.healthMonitor {
                        healthMonitorCard(monitor)
                    }

                    HStack(alignment: .top, spacing: 14) {
                        healthspanCard(life.healthspan)
                        vo2Card(life.vo2Max)
                    }

                    if let coach = life.sleepCoach {
                        sleepCoachCard(coach)
                    }

                    journalCard(store.recentJournalEntries)
                } else {
                    ContentUnavailableView(
                        "Offbeat Life Unavailable",
                        systemImage: "heart.text.square",
                        description: Text("Sync data or enable Demo Mode to view Health Monitor, Offbeat Age, VO2 max, and Sleep Coach.")
                    )
                    .padding(.top, 60)
                }
            }
            .padding(24)
        }
    }

    private func healthMonitorCard(_ monitor: HealthMonitor) -> some View {
        SurfaceCard {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Label("Health Monitor", systemImage: "stethoscope")
                        .font(.headline)
                    Spacer()
                    Text(monitor.statusSummary)
                        .font(.caption.weight(.medium))
                        .foregroundStyle((monitor.outOfRangeCount ?? 0) > 0 ? OffbeatTheme.red : OffbeatTheme.green)
                }

                let cols = [GridItem(.adaptive(minimum: 150, maximum: 220), spacing: 10)]
                LazyVGrid(columns: cols, spacing: 10) {
                    ForEach(monitor.vitals) { vital in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(spacing: 5) {
                                Circle()
                                    .fill(OffbeatTheme.vitalStatusColor(vital.status))
                                    .frame(width: 7, height: 7)
                                Text(vital.label)
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Text(vitalValueText(vital))
                                .font(.system(size: 18, weight: .semibold, design: .rounded))
                                .monospacedDigit()
                            if let base = vital.baseline {
                                Text("Normal \(String(format: "%.1f", base))\(vital.unit ?? "")")
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(10)
                        .background(Color.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                    }
                }

                if let flags = monitor.flags, !flags.isEmpty {
                    ForEach(flags) { flag in
                        HStack(alignment: .top, spacing: 8) {
                            Image(systemName: "exclamationmark.triangle.fill")
                                .font(.caption)
                                .foregroundStyle(OffbeatTheme.yellow)
                                .padding(.top, 2)
                            Text(flag.text)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
    }

    private func vitalValueText(_ v: HealthVital) -> String {
        guard let val = v.value else { return "–" }
        let unit = v.unit.map { " \($0)" } ?? ""
        return String(format: "%.1f%@", val, unit)
    }

    private func healthspanCard(_ span: HealthspanSummary?) -> some View {
        SurfaceCard {
            VStack(alignment: .leading, spacing: 8) {
                Label("Offbeat Age", systemImage: "figure.mind.and.body")
                    .font(.headline)
                if let span, span.available {
                    if let age = span.offbeatAge {
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Text(Formatters.number(age, decimals: 1))
                                .font(.system(size: 32, weight: .bold, design: .rounded))
                                .monospacedDigit()
                            if let offset = span.ageOffsetYears {
                                Text(String(format: "%+.1f yr", offset))
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(offset <= 0 ? OffbeatTheme.green : OffbeatTheme.yellow)
                            }
                        }
                    } else if let offset = span.ageOffsetYears {
                        Text(String(format: "%+.1f yr", offset))
                            .font(.system(size: 32, weight: .bold, design: .rounded))
                            .foregroundStyle(offset <= 0 ? OffbeatTheme.green : OffbeatTheme.yellow)
                            .monospacedDigit()
                        if let hint = span.profileHint {
                            Text(hint)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                    if let pace = span.paceOfAging {
                        Text(String(format: "Pace of aging: %.2fx", pace))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                } else {
                    Text(span?.reason ?? "Needs at least 3 days of biometric data.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func vo2Card(_ vo2: VO2MaxSummary?) -> some View {
        SurfaceCard {
            VStack(alignment: .leading, spacing: 8) {
                Label("VO2 Max (Est.)", systemImage: "lungs.fill")
                    .font(.headline)
                if let vo2, vo2.available, let val = vo2.value {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(String(format: "%.1f", val))
                            .font(.system(size: 32, weight: .bold, design: .rounded))
                            .monospacedDigit()
                        Text(vo2.unit ?? "mL/kg/min")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    HStack(spacing: 8) {
                        if let cat = vo2.category?.label {
                            Text(cat)
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(OffbeatTheme.green)
                        }
                        if let d30 = vo2.delta30d {
                            Text(String(format: "%+.1f (30d)", d30))
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                    }
                } else {
                    Text("Needs resting HR history and age/max HR in Profile.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func sleepCoachCard(_ coach: SleepCoachSummary) -> some View {
        SurfaceCard {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Label("Sleep Coach", systemImage: "bed.double.fill")
                        .font(.headline)
                    Spacer()
                    if let score = coach.consistency?.score {
                        Text("Consistency \(score)%")
                            .font(.caption.weight(.medium))
                            .foregroundStyle(.secondary)
                    }
                }

                HStack(spacing: 20) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Tonight's Need")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Text(Formatters.hoursMinutes(coach.tonightNeedH))
                            .font(.title3.weight(.semibold))
                            .monospacedDigit()
                    }
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Sleep Debt")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Text(Formatters.hoursMinutes(coach.debtH))
                            .font(.title3.weight(.semibold))
                            .monospacedDigit()
                    }
                    if let wake = coach.wakeTime {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Target Wake")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Text(wake)
                                .font(.title3.weight(.semibold))
                                .monospacedDigit()
                        }
                    }
                }

                if let plans = coach.plans, !plans.isEmpty {
                    Divider()
                    HStack(spacing: 12) {
                        ForEach(plans) { plan in
                            VStack(alignment: .leading, spacing: 3) {
                                Text(plan.label)
                                    .font(.caption.weight(.semibold))
                                Text("Bed \(plan.bedtime)")
                                    .font(.subheadline.weight(.semibold).monospacedDigit())
                                    .foregroundStyle(OffbeatTheme.indigo)
                                Text("\(Formatters.hoursMinutes(plan.sleepH)) sleep")
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(10)
                            .background(Color.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                        }
                    }
                }
            }
        }
    }

    private func journalCard(_ entries: [JournalEntry]) -> some View {
        SurfaceCard {
            VStack(alignment: .leading, spacing: 10) {
                Label("Recent Journal Habits", systemImage: "checklist")
                    .font(.headline)

                if entries.isEmpty {
                    Text("No journal entries yet. Log habits with `offbeat journal log <behavior> yes|no`.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(entries) { entry in
                        HStack(spacing: 10) {
                            Image(systemName: entry.value ? "checkmark.circle.fill" : "xmark.circle")
                                .foregroundStyle(entry.value ? OffbeatTheme.green : .secondary)
                            Text(entry.label)
                                .font(.subheadline)
                            if let notes = entry.notes, !notes.isEmpty {
                                Text("· \(notes)")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                            }
                            Spacer()
                            Text(Formatters.shortDate(entry.date))
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                        .padding(.vertical, 2)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}
