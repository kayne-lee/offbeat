import SwiftUI
import OffbeatCore

// MARK: - Tab 5: Reports

struct LifeReportsSection: View {
    let life: LifeOverview

    @State private var selectedPeriod: ReportPeriod = .weekly

    private enum ReportPeriod: String, CaseIterable, Identifiable {
        case weekly = "Weekly"
        case monthly = "Monthly"

        var id: String { rawValue }
    }

    private static let metricRows: [(label: String, key: String, unit: String, decimals: Int)] = [
        ("Recovery", "recovery", "%", 1),
        ("HRV", "hrv_ms", " ms", 1),
        ("Resting HR", "resting_hr", " bpm", 1),
        ("Sleep duration", "asleep_h", " h", 2),
        ("Sleep performance", "sleep_perf", "%", 1),
        ("Sleep consistency", "sleep_consistency", "%", 1),
        ("Daily strain", "strain", "", 1),
        ("Daily steps", "steps", "", 0),
        ("Daily calories", "calories_kcal", " kcal", 0),
        ("VO2 max (est.)", "vo2_max", " mL/kg/min", 1),
        ("Workouts", "workouts_count", "", 0),
        ("Workout time", "workout_minutes", " min", 0)
    ]

    private var activeReport: PeriodReport? {
        selectedPeriod == .weekly ? life.reports?.weekly : life.reports?.monthly
    }

    var body: some View {
        LifeInnerCard(title: "\(selectedPeriod.rawValue) Performance Report") {
            periodSwitcher
        } content: {
            if let report = activeReport {
                reportHeaderMeta(report)
                performanceTable(report)
                LifeMethodDisclosure(method: report.method, disclaimer: report.disclaimer)
            } else {
                Text("Not enough history yet for a \(selectedPeriod.rawValue.lowercased()) report.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.muted)
                    .padding(.vertical, 8)
            }
        }
    }

    private var periodSwitcher: some View {
        HStack(spacing: 2) {
            ForEach(ReportPeriod.allCases) { period in
                let active = selectedPeriod == period
                Button {
                    withAnimation(.easeOut(duration: 0.14)) {
                        selectedPeriod = period
                    }
                } label: {
                    Text(period.rawValue)
                        .font(.system(size: 12.5, weight: active ? .medium : .regular))
                        .foregroundStyle(active ? OffbeatTheme.fg : OffbeatTheme.body)
                        .padding(.horizontal, 11)
                        .padding(.vertical, 5)
                        .background(Capsule().fill(active ? OffbeatTheme.surface : Color.clear))
                        .overlay(Capsule().strokeBorder(active ? OffbeatTheme.hairline : Color.clear, lineWidth: 0.5))
                        .shadow(color: active ? Color.black.opacity(0.08) : .clear, radius: 2, y: 1)
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(active ? .isSelected : [])
            }
        }
        .padding(3)
        .background(Capsule().fill(OffbeatTheme.surface2))
        .overlay(Capsule().strokeBorder(OffbeatTheme.border, lineWidth: 1))
    }

    private func reportHeaderMeta(_ report: PeriodReport) -> some View {
        HStack(spacing: 14) {
            if let start = report.startDate, let end = report.endDate {
                Text("\(Formatters.shortDate(start)) – \(Formatters.shortDate(end))")
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }

            Spacer(minLength: 8)

            if let zones = report.recoveryZones {
                HStack(spacing: 12) {
                    zoneCount(color: OffbeatTheme.green, label: "Green", count: zones.green)
                    zoneCount(color: OffbeatTheme.yellow, label: "Yellow", count: zones.yellow)
                    zoneCount(color: OffbeatTheme.red, label: "Red", count: zones.red)
                }
            }
        }
    }

    private func zoneCount(color: Color, label: String, count: Int) -> some View {
        HStack(spacing: 5) {
            LifeStatusDot(color: color, size: 7)
            Text("\(label) \(count)")
                .font(.system(size: 12, design: .monospaced))
                .monospacedDigit()
                .foregroundStyle(OffbeatTheme.body)
        }
    }

    private func performanceTable(_ report: PeriodReport) -> some View {
        let metrics = report.metrics ?? [:]
        let span = report.spanDays ?? (selectedPeriod == .weekly ? 7 : 30)
        let visibleRows = Self.metricRows.filter { metrics[$0.key] != nil }

        return Group {
            if visibleRows.isEmpty {
                Text("No comparable metrics recorded in this window.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.muted)
                    .padding(.vertical, 6)
            } else {
                VStack(spacing: 0) {
                    HStack(spacing: 10) {
                        Text("Metric").frame(maxWidth: .infinity, alignment: .leading)
                        Text("Current (\(span)d)").frame(width: 130, alignment: .trailing)
                        Text("Previous (\(span)d)").frame(width: 130, alignment: .trailing)
                        Text("Change").frame(width: 120, alignment: .trailing)
                    }
                    .font(.system(size: 11, weight: .medium, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
                    .padding(.bottom, 8)

                    Rectangle().fill(OffbeatTheme.border).frame(height: 1)

                    ForEach(visibleRows, id: \.key) { row in
                        if let m = metrics[row.key] {
                            HStack(spacing: 10) {
                                Text(row.label)
                                    .font(.system(size: 13))
                                    .foregroundStyle(OffbeatTheme.fg)
                                    .frame(maxWidth: .infinity, alignment: .leading)

                                Text(formatReportValue(m.current, unit: row.unit, decimals: row.decimals))
                                    .font(.system(size: 12.5, design: .monospaced))
                                    .monospacedDigit()
                                    .foregroundStyle(OffbeatTheme.body)
                                    .frame(width: 130, alignment: .trailing)

                                Text(formatReportValue(m.previous, unit: row.unit, decimals: row.decimals))
                                    .font(.system(size: 12.5, design: .monospaced))
                                    .monospacedDigit()
                                    .foregroundStyle(OffbeatTheme.muted)
                                    .frame(width: 130, alignment: .trailing)

                                Text(formatReportDelta(m.delta, unit: row.unit, decimals: row.decimals))
                                    .font(.system(size: 12.5, weight: .medium, design: .monospaced))
                                    .monospacedDigit()
                                    .foregroundStyle(deltaColor(m.delta))
                                    .frame(width: 120, alignment: .trailing)
                            }
                            .padding(.vertical, 8)

                            Rectangle().fill(OffbeatTheme.hairline).frame(height: 1)
                        }
                    }
                }
            }
        }
    }

    private func formatReportValue(_ value: Double?, unit: String, decimals: Int) -> String {
        guard let value, value.isFinite else { return "-" }
        let body = decimals == 0
            ? Formatters.integer(Int(value.rounded()))
            : LifeFormat.compact(value, maxDecimals: decimals)
        return "\(body)\(unit)"
    }

    private func formatReportDelta(_ delta: Double?, unit: String, decimals: Int) -> String {
        guard let delta, delta.isFinite else { return "-" }
        let sign = delta > 0 ? "+" : ""
        let body = decimals == 0
            ? Formatters.integer(Int(delta.rounded()))
            : LifeFormat.compact(delta, maxDecimals: decimals)
        return "\(sign)\(body)\(unit)"
    }

    private func deltaColor(_ delta: Double?) -> Color {
        guard let delta, delta != 0 else { return OffbeatTheme.muted }
        return delta > 0 ? OffbeatTheme.green : OffbeatTheme.red
    }
}

// MARK: - Tab 6: Profile & Cycle

struct LifeProfileCycleSection: View {
    let store: AppStore
    let life: LifeOverview
    var onProfileSaved: () -> Void = {}

    // Profile form state
    @State private var birthYearText: String = ""
    @State private var sexValue: String = ""
    @State private var heightText: String = ""
    @State private var weightText: String = ""
    @State private var maxHrText: String = ""
    @State private var sleepBaselineText: String = ""
    @State private var wakeTimeText: String = ""
    @State private var cycleTracking: Bool = false
    @State private var isSavingProfile: Bool = false
    @State private var profileMessage: String?
    @State private var profileError: String?

    // Cycle logger state
    @State private var periodDate: Date = Date()
    @State private var isLoggingPeriod: Bool = false
    @State private var cycleMessage: String?
    @State private var cycleError: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            profileCard
            cycleCard
        }
        .onAppear {
            syncFormFromProfile(life.profile)
        }
        .onChange(of: life.profile) { _, newProfile in
            syncFormFromProfile(newProfile)
        }
    }

    // MARK: - Editable Local Profile Form

    private var profileCard: some View {
        LifeInnerCard(title: "Your Profile (local SQLite only)") {
            if store.demoMode {
                Text("Editing disabled in Demo Mode")
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        } content: {
            let cols = [GridItem(.adaptive(minimum: 200), spacing: 12)]
            LazyVGrid(columns: cols, alignment: .leading, spacing: 12) {
                profileField("Birth year") {
                    TextField("e.g. 1994", text: $birthYearText)
                        .textFieldStyle(.roundedBorder)
                        .disabled(store.demoMode)
                }

                profileField("Sex") {
                    Picker("Sex", selection: $sexValue) {
                        Text("Prefer not to set").tag("")
                        Text("Female").tag("female")
                        Text("Male").tag("male")
                        Text("Other").tag("other")
                    }
                    .labelsHidden()
                    .disabled(store.demoMode)
                }

                profileField("Height (cm)") {
                    TextField("e.g. 178", text: $heightText)
                        .textFieldStyle(.roundedBorder)
                        .disabled(store.demoMode)
                }

                profileField("Weight (kg)") {
                    TextField("e.g. 74", text: $weightText)
                        .textFieldStyle(.roundedBorder)
                        .disabled(store.demoMode)
                }

                profileField("Max HR override (bpm)") {
                    TextField("Auto", text: $maxHrText)
                        .textFieldStyle(.roundedBorder)
                        .disabled(store.demoMode)
                }

                profileField("Sleep baseline (h)") {
                    TextField("e.g. 7.8", text: $sleepBaselineText)
                        .textFieldStyle(.roundedBorder)
                        .disabled(store.demoMode)
                }

                profileField("Default wake time (HH:MM)") {
                    TextField("07:00", text: $wakeTimeText)
                        .textFieldStyle(.roundedBorder)
                        .disabled(store.demoMode)
                }

                VStack(alignment: .leading, spacing: 5) {
                    Text("Cycle tracking")
                        .font(.system(size: 12))
                        .foregroundStyle(OffbeatTheme.muted)
                    Toggle("Enable Cycle Insights (opt-in)", isOn: $cycleTracking)
                        .toggleStyle(.checkbox)
                        .font(.system(size: 13))
                        .foregroundStyle(OffbeatTheme.fg)
                        .disabled(store.demoMode)
                }
                .padding(.top, 2)
            }

            if let err = profileError {
                Text(err)
                    .font(.system(size: 12.5))
                    .foregroundStyle(OffbeatTheme.red)
            } else if let msg = profileMessage {
                Text(msg)
                    .font(.system(size: 12.5))
                    .foregroundStyle(OffbeatTheme.green)
            }

            Rectangle().fill(OffbeatTheme.border).frame(height: 1)

            HStack(spacing: 12) {
                Text(bmiBmrSummary)
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)

                Spacer()

                Button(isSavingProfile ? "Saving…" : "Save profile") {
                    Task { await saveProfile() }
                }
                .buttonStyle(OffbeatPillButtonStyle(variant: .dark, compact: true))
                .disabled(store.demoMode || isSavingProfile)
                .opacity(store.demoMode || isSavingProfile ? 0.55 : 1.0)
            }
        }
    }

    private func profileField<Field: View>(_ label: String, @ViewBuilder field: () -> Field) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(label)
                .font(.system(size: 12))
                .foregroundStyle(OffbeatTheme.muted)
            field()
        }
    }

    private var bmiBmrSummary: String {
        var parts: [String] = []
        if let bmi = life.profile?.bmi {
            parts.append("BMI \(LifeFormat.compact(bmi))")
        }
        if let bmr = life.profile?.bmrKcal {
            parts.append("BMR \(Formatters.integer(Int(bmr.rounded()))) kcal/day")
        }
        return parts.isEmpty ? "All fields optional; nothing leaves your Mac." : parts.joined(separator: " · ")
    }

    private func syncFormFromProfile(_ profile: UserProfile?) {
        guard let p = profile else { return }
        let currentYear = Calendar.current.component(.year, from: Date())
        if let birthYear = p.birthYear ?? p.effectiveAge.map({ currentYear - $0 }) {
            birthYearText = String(birthYear)
        } else {
            birthYearText = ""
        }
        sexValue = p.sex ?? ""
        heightText = p.heightCm.map { LifeFormat.compact($0) } ?? ""
        weightText = p.weightKg.map { LifeFormat.compact($0) } ?? ""
        maxHrText = p.maxHr.map(String.init) ?? ""
        sleepBaselineText = p.sleepBaselineH.map { LifeFormat.compact($0) } ?? ""
        wakeTimeText = p.wakeTime ?? ""
        cycleTracking = p.cycleTracking ?? false
    }

    private func saveProfile() async {
        profileError = nil
        profileMessage = nil

        let currentYear = Calendar.current.component(.year, from: Date())
        let maxBirthYear = currentYear - 10
        let birthYearTrim = birthYearText.trimmingCharacters(in: .whitespacesAndNewlines)
        var parsedBirthYear: Int?
        if !birthYearTrim.isEmpty {
            guard let v = Int(birthYearTrim), (1900...maxBirthYear).contains(v) else {
                profileError = "Birth year must be a whole number between 1900 and \(maxBirthYear)."
                return
            }
            parsedBirthYear = v
        }

        let heightTrim = heightText.trimmingCharacters(in: .whitespacesAndNewlines)
        var parsedHeight: Double?
        if !heightTrim.isEmpty {
            guard let v = Double(heightTrim), (100...250).contains(v) else {
                profileError = "Height must be between 100 and 250 cm."
                return
            }
            parsedHeight = v
        }

        let weightTrim = weightText.trimmingCharacters(in: .whitespacesAndNewlines)
        var parsedWeight: Double?
        if !weightTrim.isEmpty {
            guard let v = Double(weightTrim), (30...250).contains(v) else {
                profileError = "Weight must be between 30 and 250 kg."
                return
            }
            parsedWeight = v
        }

        let maxHrTrim = maxHrText.trimmingCharacters(in: .whitespacesAndNewlines)
        var parsedMaxHr: Int?
        if !maxHrTrim.isEmpty {
            guard let v = Int(maxHrTrim), (120...230).contains(v) else {
                profileError = "Max HR override must be between 120 and 230 bpm."
                return
            }
            parsedMaxHr = v
        }

        let sleepTrim = sleepBaselineText.trimmingCharacters(in: .whitespacesAndNewlines)
        var parsedSleepBaseline: Double?
        if !sleepTrim.isEmpty {
            guard let v = Double(sleepTrim), (5.0...11.0).contains(v) else {
                profileError = "Sleep baseline must be between 5.0 and 11.0 hours."
                return
            }
            parsedSleepBaseline = v
        }

        let wakeTrim = wakeTimeText.trimmingCharacters(in: .whitespacesAndNewlines)
        var parsedWake: String?
        if !wakeTrim.isEmpty {
            let parts = wakeTrim.split(separator: ":")
            guard parts.count == 2,
                  let h = Int(parts[0]), (0...23).contains(h),
                  let m = Int(parts[1]), (0...59).contains(m) else {
                profileError = "Default wake time must use 24-hour HH:MM format (e.g. 07:00)."
                return
            }
            parsedWake = String(format: "%02d:%02d", h, m)
        }

        isSavingProfile = true
        defer { isSavingProfile = false }

        let ok = await store.updateProfile(
            birthYear: parsedBirthYear,
            sex: sexValue.isEmpty ? nil : sexValue,
            heightCm: parsedHeight,
            weightKg: parsedWeight,
            maxHr: parsedMaxHr,
            sleepBaselineH: parsedSleepBaseline,
            wakeTime: parsedWake,
            cycleTracking: cycleTracking
        )
        if ok {
            onProfileSaved()
            profileMessage = "Profile saved locally on this Mac."
        } else {
            profileError = store.lastError ?? "Couldn't save profile."
        }
    }

    // MARK: - Opt-in Cycle Insights & Period Start Logger

    private var cycleCard: some View {
        let cycle = life.cycle
        let phasePill: String? = {
            guard let c = cycle, c.available, let phase = c.phase else { return nil }
            let dayPart = c.cycleDay.map { "Day \($0) · " } ?? ""
            return "\(dayPart)\(phase.capitalized)"
        }()

        return LifeInnerCard(title: "Cycle Insights (opt-in)", pill: phasePill) {
            if let cycle {
                if !cycle.enabled || !cycle.available {
                    Text(cycle.reason ?? "Cycle insights are opt-in. Enable 'Cycle tracking' in Profile to use this panel.")
                        .font(.system(size: 13.5))
                        .foregroundStyle(OffbeatTheme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    if let note = cycle.phaseNote, !note.isEmpty {
                        Text(note)
                            .font(.system(size: 13.5))
                            .foregroundStyle(OffbeatTheme.body)
                            .fixedSize(horizontal: false, vertical: true)
                    }

                    Text(cycleSummaryLine(cycle))
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                        .fixedSize(horizontal: false, vertical: true)

                    if let starts = cycle.loggedStarts, !starts.isEmpty {
                        HStack(spacing: 6) {
                            Text("Logged starts:")
                                .font(.system(size: 11.5, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.muted)
                            ForEach(Array(starts.suffix(5).reversed())) { entry in
                                LifeCardPill(text: entry.startDate)
                            }
                        }
                    }
                }

                if cycle.enabled {
                    HStack(spacing: 10) {
                        Text("Period start date")
                            .font(.system(size: 12.5))
                            .foregroundStyle(OffbeatTheme.body)

                        DatePicker("Period start date", selection: $periodDate, displayedComponents: .date)
                            .labelsHidden()
                            .datePickerStyle(.field)
                            .disabled(store.demoMode || isLoggingPeriod)

                        Button(isLoggingPeriod ? "Logging…" : "Log period start") {
                            Task { await logPeriodStart() }
                        }
                        .buttonStyle(LifeInlineButtonStyle(activeFill: OffbeatTheme.pillBg, activeForeground: OffbeatTheme.pillFg))
                        .disabled(store.demoMode || isLoggingPeriod)

                        Spacer()
                    }
                    .padding(.top, 4)

                    if let err = cycleError {
                        Text(err)
                            .font(.system(size: 12.5))
                            .foregroundStyle(OffbeatTheme.red)
                    } else if let msg = cycleMessage {
                        Text(msg)
                            .font(.system(size: 12.5))
                            .foregroundStyle(OffbeatTheme.green)
                    }
                }

                LifeMethodDisclosure(method: cycle.method, disclaimer: cycle.disclaimer)
            } else {
                Text("Cycle insights are opt-in. Enable 'Cycle tracking' in Profile to use this panel.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        }
    }

    private func cycleSummaryLine(_ cycle: CycleInsights) -> String {
        var parts: [String] = []
        if let last = cycle.lastPeriodStart { parts.append("Last period: \(last)") }
        if let avg = cycle.avgCycleLength { parts.append("Avg length: \(avg)d") }
        if let next = cycle.predictedNextPeriod { parts.append("Predicted next: \(next)") }
        if let shift = cycle.tempShiftDate {
            let delta = cycle.tempDeltaC.map { " (\(LifeFormat.signed($0, decimals: 2, suffix: "°C")))" } ?? ""
            parts.append("Temp shift: \(shift)\(delta)")
        }
        return parts.joined(separator: " · ")
    }

    private func logPeriodStart() async {
        cycleError = nil
        cycleMessage = nil
        isLoggingPeriod = true
        defer { isLoggingPeriod = false }

        let iso = LifeFormat.formatISODate(periodDate)
        let ok = await store.logCycle(date: iso)
        if ok {
            cycleMessage = "Saved period start \(iso) locally."
        } else {
            cycleError = store.lastError ?? "Couldn't log period start."
        }
    }
}
