import SwiftUI
import OffbeatCore

// MARK: - Tab 4: Journal

struct LifeJournalSection: View {
    let store: AppStore
    let life: LifeOverview

    @State private var customHabit: String = ""
    @State private var savingBehavior: String?
    @State private var journalError: String?

    private var targetDate: String {
        life.date ?? store.activeDay?.date ?? LifeFormat.formatISODate(Date())
    }

    private var todayEntriesByKey: [String: JournalEntry] {
        var map: [String: JournalEntry] = [:]
        for entry in life.journal?.entries ?? [] where entry.date == targetDate {
            map[entry.behavior] = entry
        }
        return map
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            dailyJournalCard
            behaviorImpactCard
        }
    }

    // MARK: - Daily Habit Logger

    private var dailyJournalCard: some View {
        let catalog = life.journal?.impact?.catalog ?? []
        let todayMap = todayEntriesByKey
        let catalogKeys = Set(catalog.map(\.key))
        let extraToday = todayMap.values
            .filter { !catalogKeys.contains($0.behavior) }
            .sorted { $0.label.localizedCaseInsensitiveCompare($1.label) == .orderedAscending }

        return LifeInnerCard(title: "Daily Journal · \(Formatters.shortDate(targetDate))") {
            if store.demoMode {
                Text("Editing disabled in Demo Mode")
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        } content: {
            if let err = journalError {
                Text(err)
                    .font(.system(size: 12.5))
                    .foregroundStyle(OffbeatTheme.red)
            }

            if !catalog.isEmpty {
                let cols = [GridItem(.adaptive(minimum: 270), spacing: 10)]
                LazyVGrid(columns: cols, spacing: 10) {
                    ForEach(catalog) { behavior in
                        habitRow(
                            key: behavior.key,
                            label: behavior.label,
                            value: todayMap[behavior.key]?.value
                        )
                    }
                }
            }

            if !extraToday.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Custom entries logged")
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                    let cols = [GridItem(.adaptive(minimum: 270), spacing: 10)]
                    LazyVGrid(columns: cols, spacing: 10) {
                        ForEach(extraToday) { entry in
                            habitRow(key: entry.behavior, label: entry.label, value: entry.value)
                        }
                    }
                }
            }

            // Custom habit entry form
            HStack(spacing: 8) {
                TextField("Log custom behavior (e.g. creatine, stretching)…", text: $customHabit)
                    .textFieldStyle(.roundedBorder)
                    .disabled(store.demoMode || savingBehavior != nil)
                    .onSubmit {
                        Task { await submitCustomHabit() }
                    }

                Button("Log Yes") {
                    Task { await submitCustomHabit() }
                }
                .buttonStyle(LifeInlineButtonStyle(activeFill: OffbeatTheme.pillBg, activeForeground: OffbeatTheme.pillFg))
                .disabled(store.demoMode || savingBehavior != nil || customHabit.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
            .padding(.top, 4)
        }
    }

    private func habitRow(key: String, label: String, value: Bool?) -> some View {
        let busy = savingBehavior != nil
        return HStack(spacing: 10) {
            Text(label)
                .font(.system(size: 13.5))
                .foregroundStyle(OffbeatTheme.fg)
                .lineLimit(1)
            Spacer(minLength: 6)
            HStack(spacing: 5) {
                Button("Yes") {
                    Task { await logBehavior(key, value: true) }
                }
                .buttonStyle(LifeInlineButtonStyle(
                    activeFill: value == true ? OffbeatTheme.green : nil,
                    activeForeground: value == true ? .white : OffbeatTheme.body
                ))
                .accessibilityLabel("\(label): Yes")
                .accessibilityAddTraits(value == true ? .isSelected : [])
                .disabled(store.demoMode || busy)

                Button("No") {
                    Task { await logBehavior(key, value: false) }
                }
                .buttonStyle(LifeInlineButtonStyle(
                    activeFill: value == false ? OffbeatTheme.pillBg : nil,
                    activeForeground: value == false ? OffbeatTheme.pillFg : OffbeatTheme.body
                ))
                .accessibilityLabel("\(label): No")
                .accessibilityAddTraits(value == false ? .isSelected : [])
                .disabled(store.demoMode || busy)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .background(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .fill(OffbeatTheme.surface)
        )
        .overlay(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .strokeBorder(OffbeatTheme.hairline, lineWidth: 1)
        )
    }

    // MARK: - Estimated Behavior Impact (OLS regression table)

    private var behaviorImpactCard: some View {
        let impact = life.journal?.impact
        let behaviors = impact?.behaviors ?? []

        return LifeInnerCard(title: "Estimated Behavior Impact", pill: "Next-day regression · 95% CI") {
            if behaviors.isEmpty {
                Text("Log behaviors daily to see their estimated effect on recovery, HRV, and sleep.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.muted)
                    .padding(.vertical, 6)
            } else {
                VStack(spacing: 0) {
                    HStack(spacing: 10) {
                        Text("Behavior").frame(maxWidth: .infinity, alignment: .leading)
                        Text("Yes / No").frame(width: 68, alignment: .trailing)
                        Text("Recovery").frame(width: 155, alignment: .trailing)
                        Text("HRV").frame(width: 145, alignment: .trailing)
                        Text("Sleep").frame(width: 145, alignment: .trailing)
                    }
                    .font(.system(size: 11, weight: .medium, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
                    .padding(.bottom, 8)

                    Rectangle().fill(OffbeatTheme.border).frame(height: 1)

                    ForEach(behaviors) { row in
                        HStack(spacing: 10) {
                            Text(row.label)
                                .font(.system(size: 13))
                                .foregroundStyle(OffbeatTheme.fg)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .lineLimit(1)

                            Text("\(row.nYes) / \(row.nNo)")
                                .font(.system(size: 12, design: .monospaced))
                                .monospacedDigit()
                                .foregroundStyle(OffbeatTheme.muted)
                                .frame(width: 68, alignment: .trailing)

                            outcomeCell(row.outcomes["recovery"], width: 155)
                            outcomeCell(row.outcomes["hrv_ms"], width: 145)
                            outcomeCell(row.outcomes["asleep_h"], width: 145)
                        }
                        .padding(.vertical, 8)

                        Rectangle().fill(OffbeatTheme.hairline).frame(height: 1)
                    }
                }
            }

            LifeMethodDisclosure(method: impact?.method, disclaimer: impact?.disclaimer)
        }
    }

    @ViewBuilder
    private func outcomeCell(_ outcome: JournalOutcomeImpact?, width: CGFloat) -> some View {
        if let o = outcome, o.status == "ok", let effect = o.effect {
            let unit = o.unit ?? ""
            let decimals = unit == "h" ? 2 : 1
            let effectStr = LifeFormat.signed(effect, decimals: decimals, suffix: unit)
            let ciPart: String = {
                if let lo = o.ciLow, let hi = o.ciHigh {
                    return " [\(LifeFormat.compact(lo, maxDecimals: decimals)), \(LifeFormat.compact(hi, maxDecimals: decimals))]"
                }
                return ""
            }()
            let sig = o.significant == true ? "*" : ""
            let color: Color = o.significant == true
                ? (effect > 0 ? OffbeatTheme.green : OffbeatTheme.red)
                : OffbeatTheme.body

            Text("\(effectStr)\(ciPart)\(sig)")
                .font(.system(size: 11.5, weight: o.significant == true ? .medium : .regular, design: .monospaced))
                .monospacedDigit()
                .foregroundStyle(color)
                .frame(width: width, alignment: .trailing)
                .lineLimit(1)
                .minimumScaleFactor(0.85)
        } else {
            Text("needs more data")
                .font(.system(size: 11.5, design: .monospaced))
                .foregroundStyle(OffbeatTheme.muted)
                .frame(width: width, alignment: .trailing)
        }
    }

    // MARK: - Actions

    private func logBehavior(_ key: String, value: Bool) async {
        savingBehavior = key
        journalError = nil
        defer { savingBehavior = nil }

        let ok = await store.logJournal(behavior: key, value: value, date: targetDate)
        if !ok {
            journalError = store.lastError ?? "Couldn't save journal entry."
        }
    }

    private func submitCustomHabit() async {
        let trimmed = customHabit.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        savingBehavior = trimmed
        journalError = nil
        defer { savingBehavior = nil }

        let ok = await store.logJournal(behavior: trimmed, value: true, date: targetDate)
        if ok {
            customHabit = ""
        } else {
            journalError = store.lastError ?? "Couldn't save custom behavior."
        }
    }
}
