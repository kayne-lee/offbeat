import Charts
import SwiftUI
import OffbeatCore

// MARK: - Tab 1: Health & Coach

struct LifeCoachSection: View {
    let store: AppStore
    let life: LifeOverview
    @Binding var wakeOverride: String
    let onWakeChange: (String) -> Void

    @State private var wakeDate: Date = LifeFormat.parseHHMM(nil)
    @State private var alarmFeedbackError: String?

    private var effectiveWakeHHMM: String {
        if !wakeOverride.isEmpty { return wakeOverride }
        return life.sleepCoach?.wakeTime ?? "07:00"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            if let monitor = life.healthMonitor {
                healthMonitorCard(monitor)
            }

            let twoCols = [GridItem(.adaptive(minimum: 340), spacing: 14, alignment: .top)]
            LazyVGrid(columns: twoCols, alignment: .leading, spacing: 14) {
                if let strain = life.strainTarget {
                    strainCoachCard(strain)
                }
                caloriesAndZonesCard
            }

            if let coach = life.sleepCoach {
                sleepCoachCard(coach)
            }
        }
        .onAppear {
            wakeDate = LifeFormat.parseHHMM(effectiveWakeHHMM)
        }
        .onChange(of: life.sleepCoach?.wakeTime) { _, newValue in
            guard wakeOverride.isEmpty, let newValue else { return }
            let parsed = LifeFormat.parseHHMM(newValue)
            if LifeFormat.formatHHMM(wakeDate) != newValue {
                wakeDate = parsed
            }
        }
        .onChange(of: wakeOverride) { _, newValue in
            guard newValue.isEmpty else { return }
            let target = life.sleepCoach?.wakeTime ?? "07:00"
            if LifeFormat.formatHHMM(wakeDate) != target {
                wakeDate = LifeFormat.parseHHMM(target)
            }
        }
    }

    // MARK: - Health Monitor (5 vitals, adaptive grid)

    private func healthMonitorCard(_ monitor: HealthMonitor) -> some View {
        LifeInnerCard(title: "Health Monitor", pill: monitor.date.map(Formatters.shortDate)) {
            let cols = [GridItem(.adaptive(minimum: 155), spacing: 10)]
            LazyVGrid(columns: cols, spacing: 10) {
                ForEach(monitor.vitals) { vital in
                    vitalTile(vital)
                }
            }

            if let flags = monitor.flags, !flags.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(flags) { flag in
                        HStack(alignment: .top, spacing: 8) {
                            LifeStatusDot(color: OffbeatTheme.red, size: 6)
                                .padding(.top, 5)
                            Text(flag.text)
                                .font(.system(size: 13))
                                .foregroundStyle(OffbeatTheme.fg)
                                .fixedSize(horizontal: false, vertical: true)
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

            LifeMethodDisclosure(method: monitor.method, disclaimer: monitor.disclaimer)
        }
    }

    private func vitalTile(_ vital: HealthVital) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                LifeStatusDot(color: OffbeatTheme.vitalStatusColor(vital.status), size: 7)
                Text(vital.label)
                    .font(.system(size: 12))
                    .foregroundStyle(OffbeatTheme.muted)
                    .lineLimit(1)
            }

            HStack(alignment: .firstTextBaseline, spacing: 3) {
                Text(LifeFormat.compact(vital.value))
                    .font(.system(size: 20, weight: .medium))
                    .monospacedDigit()
                    .foregroundStyle(OffbeatTheme.fg)
                if let unit = vital.unit, !unit.isEmpty, vital.value != nil {
                    Text(unit)
                        .font(.system(size: 11.5))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }

            if let base = vital.baseline {
                let zPart = vital.z.map { " · z \(LifeFormat.signed($0, decimals: 1))" } ?? ""
                Text("normal \(LifeFormat.compact(base))\(zPart)")
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
                    .lineLimit(1)
                    .minimumScaleFactor(0.85)
            } else if let note = vital.note, !note.isEmpty {
                Text(note)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
                    .lineLimit(2)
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

    // MARK: - Strain Coach (100% from life.strainTarget)

    private func strainCoachCard(_ strain: StrainTargetSummary) -> some View {
        LifeInnerCard(title: "Strain Coach") {
            HStack(spacing: 6) {
                if let status = strain.status {
                    LifeCardPill(
                        text: formatStrainStatus(status),
                        tint: strainStatusColor(status)
                    )
                }
                if let label = strain.label {
                    LifeCardPill(text: label)
                }
            }
        } content: {
            if strain.available {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text("\(LifeFormat.compact(strain.targetMin))–\(LifeFormat.compact(strain.targetMax))")
                        .font(.system(size: 32, weight: .regular))
                        .tracking(-0.9)
                        .monospacedDigit()
                        .foregroundStyle(OffbeatTheme.fg)
                    Text("target strain")
                        .font(.system(size: 13))
                        .foregroundStyle(OffbeatTheme.muted)
                }

                if let current = strain.currentStrain {
                    HStack(spacing: 8) {
                        LifeStatusDot(color: strainZoneColor(strain.zone), size: 7)
                        Text("Current strain \(LifeFormat.compact(current))")
                            .font(.system(size: 12.5, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.body)
                        if let rec = strain.recovery {
                            Text("· \(Int(rec.rounded()))% recovery")
                                .font(.system(size: 12, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.muted)
                        }
                    }
                }

                if let guidance = strain.guidance, !guidance.isEmpty {
                    Text(guidance)
                        .font(.system(size: 13.5))
                        .foregroundStyle(OffbeatTheme.body)
                        .fixedSize(horizontal: false, vertical: true)
                }
            } else {
                Text(strain.guidance ?? "Sync a night of recovery data to compute your daily strain target.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }

            LifeMethodDisclosure(method: strain.method, disclaimer: strain.disclaimer)
        }
    }

    // MARK: - Calories & HR Zones

    private var caloriesAndZonesCard: some View {
        let calories = life.calories
        let hrZones = life.hrZones
        let hrMaxPill = hrZones?.boundaries?.hrMax.map { "HRmax \($0)" }

        return LifeInnerCard(title: "Calories & HR Zones", pill: hrMaxPill) {
            if let cal = calories, cal.available {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(alignment: .firstTextBaseline, spacing: 5) {
                        Text(Formatters.integer(cal.totalKcal))
                            .font(.system(size: 32, weight: .regular))
                            .tracking(-0.9)
                            .monospacedDigit()
                            .foregroundStyle(OffbeatTheme.fg)
                        Text("kcal")
                            .font(.system(size: 13))
                            .foregroundStyle(OffbeatTheme.muted)
                        if cal.partial == true {
                            LifeCardPill(text: "partial")
                        }
                    }
                    Text("BMR \(Formatters.integer(cal.bmrKcal)) · active \(Formatters.integer(cal.activeKcal))")
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            } else {
                Text(calories?.reason ?? "Add age and weight in Profile to estimate daily calories.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if let day = hrZones?.day, day.available {
                let zones = day.zones ?? [:]
                let sumZones = (1...5).reduce(0.0) { $0 + (zones["z\($1)"] ?? 0) }
                let total = max(1.0, day.totalActiveMin ?? sumZones)

                VStack(spacing: 7) {
                    ForEach(1...5, id: \.self) { z in
                        let mins = zones["z\(z)"] ?? 0
                        let frac = min(1.0, max(0.0, mins / total))
                        HStack(spacing: 8) {
                            Text("Z\(z)")
                                .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.body)
                                .frame(width: 24, alignment: .leading)

                            GeometryReader { geo in
                                ZStack(alignment: .leading) {
                                    Capsule()
                                        .fill(OffbeatTheme.surface)
                                    Capsule()
                                        .fill(hrZoneColor(z))
                                        .frame(width: max(mins > 0 ? 4 : 0, geo.size.width * frac))
                                }
                            }
                            .frame(height: 8)

                            Text("\(Int(mins.rounded()))m")
                                .font(.system(size: 11.5, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.muted)
                                .frame(width: 42, alignment: .trailing)
                        }
                    }
                }
                .padding(.top, 2)

                if let w13 = hrZones?.weeklyZ13Min, let w45 = hrZones?.weeklyZ45Min {
                    Text("7d total · Z1–3 \(Int(w13.rounded()))m · Z4–5 \(Int(w45.rounded()))m")
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }

            let combinedMethod = [calories?.method, hrZones?.boundaries?.methodNote]
                .compactMap { $0 }
                .filter { !$0.isEmpty }
                .joined(separator: " ")
            LifeMethodDisclosure(
                method: combinedMethod.isEmpty ? nil : combinedMethod,
                disclaimer: calories?.disclaimer ?? hrZones?.disclaimer
            )
        }
    }

    // MARK: - Sleep Coach, Respiratory Rate & Strap Haptic Alarm

    private func sleepCoachCard(_ coach: SleepCoachSummary) -> some View {
        LifeInnerCard(title: "Sleep Need, Debt & Planner") {
            HStack(spacing: 8) {
                Text("Wake at")
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
                DatePicker("Target wake time", selection: $wakeDate, displayedComponents: .hourAndMinute)
                    .labelsHidden()
                    .datePickerStyle(.field)
                    .frame(width: 82)
                    .onChange(of: wakeDate) { _, newDate in
                        let formatted = LifeFormat.formatHHMM(newDate)
                        guard formatted != effectiveWakeHHMM else { return }
                        wakeOverride = formatted
                        onWakeChange(formatted)
                    }
            }
        } content: {
            let statsCols = [GridItem(.adaptive(minimum: 160), spacing: 12)]
            LazyVGrid(columns: statsCols, alignment: .leading, spacing: 12) {
                sleepStat(
                    label: "Tonight's need",
                    value: Formatters.hoursMinutes(coach.tonightNeedH),
                    sub: "base \(LifeFormat.compact(coach.baselineH))h + strain \(LifeFormat.compact(coach.strainAddH))h + debt \(LifeFormat.compact(coach.debtAddH))h"
                )
                sleepStat(
                    label: "Rolling sleep debt",
                    value: Formatters.hoursMinutes(coach.debtH),
                    sub: "7-night decayed deficit"
                )
                sleepStat(
                    label: "Sleep consistency",
                    value: coach.consistency?.score.map { "\($0)%" } ?? "-",
                    sub: consistencySubline(coach.consistency)
                )
                sleepStat(
                    label: "Respiratory rate",
                    value: life.respiratoryRate?.latest.map { "\(LifeFormat.compact($0)) \(life.respiratoryRate?.unit ?? "rpm")" } ?? "-",
                    sub: respiratorySourceLabel(life.respiratoryRate?.source)
                )
            }

            if let plans = coach.plans, !plans.isEmpty {
                let planCols = [GridItem(.adaptive(minimum: 190), spacing: 10)]
                LazyVGrid(columns: planCols, spacing: 10) {
                    ForEach(plans) { plan in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(plan.label)
                                .font(.system(size: 12.5, weight: .medium))
                                .foregroundStyle(OffbeatTheme.body)
                            Text("Bed \(plan.bedtime)")
                                .font(.system(size: 21, weight: .medium))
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

            hapticAlarmBar

            let combinedMethod = [coach.method, life.respiratoryRate?.method]
                .compactMap { $0 }
                .filter { !$0.isEmpty }
                .joined(separator: " ")
            LifeMethodDisclosure(
                method: combinedMethod.isEmpty ? nil : combinedMethod,
                disclaimer: coach.disclaimer ?? life.respiratoryRate?.disclaimer
            )
        }
    }

    private var hapticAlarmBar: some View {
        let alarmBusy = store.activeStrapOp == .alarm
        let disabled = store.demoMode || store.isStrapBusy
        let targetWake = effectiveWakeHHMM

        return VStack(alignment: .leading, spacing: 8) {
            Rectangle()
                .fill(OffbeatTheme.border)
                .frame(height: 1)

            HStack(spacing: 10) {
                Text("Strap haptic alarm")
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(OffbeatTheme.fg)

                if alarmBusy {
                    ProgressView().controlSize(.mini)
                    Text("Talking to strap…")
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                } else {
                    Text(alarmStatusText)
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                }

                Spacer(minLength: 8)

                Button("Set for \(targetWake)") {
                    Task { await runAlarm { await store.setAlarm(time: targetWake) } }
                }
                .buttonStyle(LifeInlineButtonStyle())
                .disabled(disabled)

                Button("Check") {
                    Task { await runAlarm { await store.fetchAlarm() } }
                }
                .buttonStyle(LifeInlineButtonStyle())
                .disabled(disabled)

                Button("Disable") {
                    Task { await runAlarm { await store.disableAlarm() } }
                }
                .buttonStyle(LifeInlineButtonStyle())
                .disabled(disabled)
            }

            if store.demoMode {
                Text("Strap haptic alarm controls are disabled in Demo Mode.")
                    .font(.system(size: 11.5))
                    .foregroundStyle(OffbeatTheme.muted)
            } else if let err = alarmFeedbackError {
                Text(err)
                    .font(.system(size: 12))
                    .foregroundStyle(OffbeatTheme.red)
            }
        }
        .padding(.top, 2)
    }

    private var alarmStatusText: String {
        guard let alarm = store.alarmStatus else { return "Not checked" }
        if alarm.enabled == true, let time = alarm.alarmTime {
            return "Set for \(time)"
        }
        if alarm.enabled == false {
            return "Off"
        }
        return alarm.result ?? "Checked"
    }

    private func runAlarm(_ action: () async -> Void) async {
        alarmFeedbackError = nil
        await action()
        if let err = store.alarmStatus?.error?.message {
            alarmFeedbackError = err
        } else if let err = store.lastError {
            alarmFeedbackError = err
        }
    }

    // MARK: - Formatting helpers

    private func sleepStat(label: String, value: String, sub: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(.system(size: 12))
                .foregroundStyle(OffbeatTheme.muted)
            Text(value)
                .font(.system(size: 22, weight: .regular))
                .monospacedDigit()
                .foregroundStyle(OffbeatTheme.fg)
            Text(sub)
                .font(.system(size: 11, design: .monospaced))
                .foregroundStyle(OffbeatTheme.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func consistencySubline(_ c: SleepConsistency?) -> String {
        guard let bed = c?.bedtimeSdMin, let wake = c?.wakeSdMin else { return "needs 3+ nights" }
        return "±\(Int(bed.rounded()))m bed / ±\(Int(wake.rounded()))m wake"
    }

    private func respiratorySourceLabel(_ source: String?) -> String {
        switch source {
        case "strap_rsa": return "strap RSA"
        case let s? where !s.isEmpty: return s
        default: return "-"
        }
    }

    private func formatStrainStatus(_ status: String) -> String {
        switch status {
        case "in_target": return "In target"
        case "below_target": return "Below target"
        case "above_target": return "Above target"
        default: return status.replacingOccurrences(of: "_", with: " ").capitalized
        }
    }

    private func strainStatusColor(_ status: String) -> Color {
        switch status {
        case "in_target": return OffbeatTheme.green
        case "below_target": return OffbeatTheme.accent
        case "above_target": return OffbeatTheme.yellow
        default: return OffbeatTheme.muted
        }
    }

    private func strainZoneColor(_ zone: String?) -> Color {
        switch zone {
        case "green": return OffbeatTheme.green
        case "yellow": return OffbeatTheme.yellow
        case "red": return OffbeatTheme.red
        default: return OffbeatTheme.muted
        }
    }

    private func hrZoneColor(_ zone: Int) -> Color {
        switch zone {
        case 1: return OffbeatTheme.muted
        case 2: return OffbeatTheme.accent
        case 3: return OffbeatTheme.green
        case 4: return OffbeatTheme.yellow
        default: return OffbeatTheme.red
        }
    }
}

// MARK: - Tab 2: Longevity

struct LifeLongevitySection: View {
    let life: LifeOverview

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            let cols = [GridItem(.adaptive(minimum: 340), spacing: 14, alignment: .top)]
            LazyVGrid(columns: cols, alignment: .leading, spacing: 14) {
                vo2MaxCard
                offbeatAgeCard
            }

            if let span = life.healthspan, span.available, let factors = span.factors, !factors.isEmpty {
                healthspanFactorsCard(span, factors: factors)
            }
        }
    }

    // MARK: - VO2 Max + Swift Chart sparkline

    private var vo2MaxCard: some View {
        let vo2 = life.vo2Max
        return LifeInnerCard(title: "VO2 Max (est.)", pill: vo2?.category?.label) {
            if let vo2, vo2.available, let val = vo2.value {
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

                HStack(spacing: 10) {
                    if let d30 = vo2.delta30d {
                        Text("\(LifeFormat.signed(d30, decimals: 1)) vs 30d")
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundStyle(d30 >= 0 ? OffbeatTheme.green : OffbeatTheme.red)
                    }
                    if let hunt = vo2.nes2011 {
                        Text("HUNT \(String(format: "%.1f", hunt))")
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                    if let uth = vo2.uth2004 {
                        Text("Uth \(String(format: "%.1f", uth))")
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                }

                if let series = vo2.series {
                    VO2SparklineChart(series: series)
                }
            } else {
                Text(vo2?.reason ?? "Needs resting HR history and age/max HR in your profile.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }

            LifeMethodDisclosure(method: vo2?.methodNote, disclaimer: vo2?.disclaimer)
        }
    }

    // MARK: - Offbeat Age & Pace of Aging

    private var offbeatAgeCard: some View {
        let span = life.healthspan
        let pacePill = span?.paceOfAging.map { String(format: "Pace %.2f×", $0) }

        return LifeInnerCard(title: "Offbeat Age & Pace of Aging", pill: pacePill) {
            if let span, span.available {
                if let age = span.offbeatAge {
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Text(String(format: "%.1f", age))
                            .font(.system(size: 36, weight: .regular))
                            .tracking(-1.0)
                            .monospacedDigit()
                            .foregroundStyle(OffbeatTheme.fg)
                        Text("yrs")
                            .font(.system(size: 13))
                            .foregroundStyle(OffbeatTheme.muted)
                        if let offset = span.ageOffsetYears {
                            Text(LifeFormat.signed(offset, decimals: 1, suffix: " yr"))
                                .font(.system(size: 13.5, weight: .medium, design: .monospaced))
                                .foregroundStyle(offset <= 0 ? OffbeatTheme.green : OffbeatTheme.yellow)
                        }
                    }
                } else if let offset = span.ageOffsetYears {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(LifeFormat.signed(offset, decimals: 1))
                            .font(.system(size: 36, weight: .regular))
                            .tracking(-1.0)
                            .monospacedDigit()
                            .foregroundStyle(offset <= 0 ? OffbeatTheme.green : OffbeatTheme.yellow)
                        Text("yr offset")
                            .font(.system(size: 13))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                }

                if let chrono = span.chronologicalAge {
                    let offsetPart = span.ageOffsetYears.map { " · offset \(LifeFormat.signed($0, decimals: 1, suffix: " yr"))" } ?? ""
                    Text("Chronological \(chrono)\(offsetPart)")
                        .font(.system(size: 12.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.body)
                } else if let hint = span.profileHint, !hint.isEmpty {
                    Text(hint)
                        .font(.system(size: 13))
                        .foregroundStyle(OffbeatTheme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }

                if let paceNote = span.paceNote, !paceNote.isEmpty {
                    Text(paceNote)
                        .font(.system(size: 13))
                        .foregroundStyle(OffbeatTheme.body)
                        .fixedSize(horizontal: false, vertical: true)
                }
            } else {
                Text(span?.reason ?? "Needs at least 3 days of biometric data.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }

            LifeMethodDisclosure(method: span?.combiningRule, disclaimer: span?.disclaimer)
        }
    }

    // MARK: - Healthspan 9-factor Table

    private func healthspanFactorsCard(_ span: HealthspanSummary, factors: [HealthspanFactor]) -> some View {
        let used = span.factorsUsed ?? factors.count
        let possible = span.factorsPossible ?? factors.count
        return LifeInnerCard(title: "Healthspan Factors (\(used)/\(possible))", pill: nil) {
            VStack(spacing: 0) {
                HStack(spacing: 10) {
                    Text("Input").frame(maxWidth: .infinity, alignment: .leading)
                    Text("Current").frame(width: 115, alignment: .trailing)
                    Text("Reference").frame(width: 90, alignment: .leading)
                    Text("Offset").frame(width: 78, alignment: .trailing)
                    Text("Published source").frame(width: 170, alignment: .leading)
                }
                .font(.system(size: 11, weight: .medium, design: .monospaced))
                .foregroundStyle(OffbeatTheme.muted)
                .padding(.bottom, 8)

                Rectangle().fill(OffbeatTheme.border).frame(height: 1)

                ForEach(factors) { factor in
                    HStack(spacing: 10) {
                        Text(factor.label)
                            .font(.system(size: 13))
                            .foregroundStyle(OffbeatTheme.fg)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .lineLimit(1)

                        Text(formatFactorValue(factor))
                            .font(.system(size: 12.5, design: .monospaced))
                            .monospacedDigit()
                            .foregroundStyle(OffbeatTheme.body)
                            .frame(width: 115, alignment: .trailing)
                            .lineLimit(1)

                        Text(factor.target ?? "-")
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.muted)
                            .frame(width: 90, alignment: .leading)
                            .lineLimit(1)

                        Text(factor.yearsImpact.map { LifeFormat.signed($0, decimals: 2, suffix: " yr") } ?? "-")
                            .font(.system(size: 12.5, weight: .medium, design: .monospaced))
                            .monospacedDigit()
                            .foregroundStyle(offsetColor(factor.yearsImpact))
                            .frame(width: 78, alignment: .trailing)

                        Text(factor.citation ?? "-")
                            .font(.system(size: 12))
                            .foregroundStyle(OffbeatTheme.muted)
                            .frame(width: 170, alignment: .leading)
                            .lineLimit(1)
                    }
                    .padding(.vertical, 8)

                    Rectangle().fill(OffbeatTheme.hairline).frame(height: 1)
                }
            }
        }
    }

    private func formatFactorValue(_ f: HealthspanFactor) -> String {
        guard let v = f.value else { return "-" }
        let formatted = v >= 1000 ? Formatters.integer(Int(v.rounded())) : LifeFormat.compact(v)
        if let unit = f.unit, !unit.isEmpty {
            return "\(formatted) \(unit)"
        }
        return formatted
    }

    private func offsetColor(_ impact: Double?) -> Color {
        guard let impact else { return OffbeatTheme.muted }
        if impact < 0 { return OffbeatTheme.green }
        if impact > 0 { return OffbeatTheme.yellow }
        return OffbeatTheme.muted
    }
}

// MARK: - VO2 Max Sparkline (Swift Charts)

private struct VO2SparklineChart: View {
    let series: [VO2SeriesPoint]

    private struct PlotPoint: Identifiable {
        let id: String
        let date: Date
        let dateISO: String
        let value: Double
    }

    @State private var hovered: PlotPoint?

    private var points: [PlotPoint] {
        series.compactMap { pt in
            guard let date = Formatters.parseISODate(pt.date), let val = pt.vo2Max else { return nil }
            return PlotPoint(id: pt.date, date: date, dateISO: pt.date, value: val)
        }
    }

    var body: some View {
        let pts = points
        if pts.count >= 2 {
            let vals = pts.map(\.value)
            let lo = floor((vals.min() ?? 30) - 1)
            let hi = ceil((vals.max() ?? 60) + 1)

            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    RoundedRectangle(cornerRadius: 2)
                        .fill(OffbeatTheme.accent)
                        .frame(width: 12, height: 3)
                        .accessibilityHidden(true)
                    Text("VO2 max (\(pts.count)d)")
                        .font(.system(size: 11, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                    Spacer()
                    if let hovered {
                        Text("\(Formatters.shortDate(hovered.dateISO)) · \(String(format: "%.1f", hovered.value)) mL/kg/min")
                            .font(.system(size: 11, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.fg)
                    }
                }

                Chart {
                    ForEach(pts) { pt in
                        AreaMark(
                            x: .value("Date", pt.date),
                            yStart: .value("Base", lo),
                            yEnd: .value("VO2", pt.value)
                        )
                        .foregroundStyle(
                            LinearGradient(
                                colors: [OffbeatTheme.accent.opacity(0.14), OffbeatTheme.accent.opacity(0.0)],
                                startPoint: .top,
                                endPoint: .bottom
                            )
                        )
                        .interpolationMethod(.catmullRom)

                        LineMark(
                            x: .value("Date", pt.date),
                            y: .value("VO2", pt.value)
                        )
                        .foregroundStyle(OffbeatTheme.accent)
                        .lineStyle(StrokeStyle(lineWidth: 1.8, lineCap: .round, lineJoin: .round))
                        .interpolationMethod(.catmullRom)
                    }

                    if let hovered {
                        RuleMark(x: .value("Selected", hovered.date))
                            .foregroundStyle(OffbeatTheme.muted.opacity(0.6))
                            .lineStyle(StrokeStyle(lineWidth: 1, dash: [2, 3]))
                        PointMark(x: .value("Selected", hovered.date), y: .value("VO2", hovered.value))
                            .foregroundStyle(OffbeatTheme.accent)
                            .symbolSize(34)
                    }
                }
                .chartYScale(domain: lo...hi)
                .chartXAxis {
                    AxisMarks(values: .automatic(desiredCount: 3)) {
                        AxisValueLabel(format: .dateTime.month(.abbreviated).day())
                            .font(.system(size: 10, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                }
                .chartYAxis {
                    AxisMarks(position: .leading, values: .automatic(desiredCount: 3)) {
                        AxisGridLine(stroke: StrokeStyle(lineWidth: 0.75, dash: [2, 3]))
                            .foregroundStyle(OffbeatTheme.border)
                        AxisValueLabel()
                            .font(.system(size: 10, design: .monospaced))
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
                                    hovered = pts.min(by: { abs($0.date.timeIntervalSince(date)) < abs($1.date.timeIntervalSince(date)) })
                                case .ended:
                                    hovered = nil
                                }
                            }
                    }
                }
                .frame(height: 112)
            }
            .padding(.top, 4)
        }
    }
}
