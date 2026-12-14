import AppKit
import SwiftUI
import OffbeatCore

struct TodayView: View {
    let store: AppStore

    @State private var loadingDetailDate: String?
    @State private var busyWorkoutId: String?
    @State private var uploadingStravaId: String?
    @State private var dismissedWorkout: DismissedWorkout?
    @State private var undoBusy = false
    @State private var stravaError: String?
    @State private var showingShareCard = false

    private struct DismissedWorkout: Equatable {
        let id: String
        let label: String
        let start: String?
        let end: String?
    }

    private struct DayLoadKey: Equatable {
        let date: String
        let demoMode: Bool
        let refreshedAt: Date?
    }

    var body: some View {
        OffbeatPageContainer {
            if let err = store.lastError {
                errorBanner(err)
            }

            if let day = store.activeDay {
                heroCopy(day)
                todayPanel(day)
                    .task(id: DayLoadKey(date: day.date, demoMode: store.demoMode, refreshedAt: store.lastRefreshed)) {
                        stravaError = nil
                        dismissedWorkout = nil
                        loadingDetailDate = day.date
                        _ = await store.fetchDayDetail(date: day.date)
                        if loadingDetailDate == day.date {
                            loadingDetailDate = nil
                        }
                        if !store.demoMode && store.stravaStatus == nil {
                            await store.fetchStravaStatus()
                        }
                    }
                    .sheet(isPresented: $showingShareCard) {
                        ShareCardSheet(day: day, stages: store.dayDetails[day.date]?.stages)
                    }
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
        let syncPart = store.status?.database?.lastSync.map { "Last synced \(Formatters.relativeISO($0))" } ?? "Local SQLite"
        return "\(syncPart)  ·  \(nightsLabel)"
    }

    // MARK: - Unified Today Panel (matches Today.tsx)

    private func todayPanel(_ day: DayMetric) -> some View {
        let normal = store.normalsByDate[day.date]
        let detail = store.dayDetails[day.date]
        let isDetailLoading = loadingDetailDate == day.date
        let workouts = (detail?.activities).flatMap { ($0.isEmpty && day.source == "whoop") ? nil : $0 } ?? store.workouts(for: day.date)
        let sportCatalog = (detail?.sportCatalog.isEmpty == false ? detail?.sportCatalog : store.life?.sportCatalog) ?? []

        return OffbeatPanel(
            title: Formatters.longDate(day.date),
            left: {
                HStack(spacing: 2) {
                    stepButton(
                        systemName: "chevron.left",
                        label: "Previous day",
                        disabled: !store.canStepBackward
                    ) {
                        store.stepDay(-1)
                    }
                    stepButton(
                        systemName: "chevron.right",
                        label: "Next day",
                        disabled: !store.canStepForward
                    ) {
                        store.stepDay(1)
                    }
                }
            },
            right: {
                HStack(spacing: 8) {
                    if day.hasData {
                        Button {
                            showingShareCard = true
                        } label: {
                            HStack(spacing: 5) {
                                Image(systemName: "square.and.arrow.up")
                                    .font(.system(size: 10.5, weight: .medium))
                                Text("Share card")
                                    .font(.system(size: 11, weight: .medium, design: .monospaced))
                            }
                            .foregroundStyle(OffbeatTheme.body)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 4)
                            .background(Capsule().fill(OffbeatTheme.surface2))
                            .overlay(Capsule().strokeBorder(OffbeatTheme.hairline, lineWidth: 1))
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Share daily summary card")
                        .help("Preview, copy, save, or share a privacy-safe PNG card")
                    }

                    if store.demoMode {
                        OffbeatMonoBadge(text: "demo")
                    } else if day.source == "whoop" {
                        OffbeatMonoBadge(text: "from WHOOP export")
                    } else if day.source == "strap" {
                        OffbeatMonoBadge(text: "from strap")
                    }
                }
            }
        ) {
            VStack(alignment: .leading, spacing: 0) {
                if let normal, !normal.flags.isEmpty {
                    bodyStrainBanner(normal.flags)
                }

                primaryStatsRow(day, normal: normal)
                Rectangle().fill(OffbeatTheme.border).frame(height: 1)

                secondaryStatsRow(day, normal: normal)
                Rectangle().fill(OffbeatTheme.border).frame(height: 1)

                HeartRateDayChart(day: day, detail: detail, isLoading: isDetailLoading)

                if let dismissedWorkout {
                    undoDismissBanner(dismissedWorkout, activeDate: day.date)
                }

                if let stravaError {
                    Text(stravaError)
                        .font(.system(size: 12.5))
                        .foregroundStyle(OffbeatTheme.red)
                        .padding(.top, 10)
                }

                if !workouts.isEmpty {
                    workoutsSection(workouts, sportCatalog: sportCatalog, activeDate: day.date)
                }

                if shouldRenderSleepStages(day: day, detail: detail, isLoading: isDetailLoading) {
                    Rectangle().fill(OffbeatTheme.border).frame(height: 1)
                        .padding(.top, 20)
                    SleepStagesSection(
                        day: day,
                        stages: detail?.stages,
                        demoMode: store.demoMode,
                        isLoading: isDetailLoading
                    )
                }
            }
            .padding(.horizontal, 26)
            .padding(.bottom, 26)
        }
    }

    private func shouldRenderSleepStages(day: DayMetric, detail: DayDetailDocument?, isLoading: Bool) -> Bool {
        if let s = detail?.stages {
            if s.available && !s.epochs.isEmpty && s.totalsMin != nil { return true }
            if !s.available && day.source == "strap" && day.asleepH != nil { return true }
        }
        if day.hasSleepStages { return true }
        return isLoading && (store.demoMode || day.source == "strap") && day.asleepH != nil
    }

    private func stepButton(systemName: String, label: String, disabled: Bool, action: @escaping () -> Void) -> some View {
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
        .accessibilityLabel(label)
        .help(label)
    }

    // MARK: - 28-Day Body Strain Alert Banner

    private func bodyStrainBanner(_ flags: [HealthMonitorFlag]) -> some View {
        let summary = flags.map(\.text).joined(separator: " ")
        return HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text("BODY STRAIN")
                .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                .tracking(0.4)
                .foregroundStyle(Color(red: 29 / 255, green: 29 / 255, blue: 31 / 255))
                .padding(.horizontal, 7)
                .padding(.vertical, 2.5)
                .background(Capsule().fill(OffbeatTheme.yellow))

            Text("\(summary) Observations against your 28-day normal, not a medical diagnosis.")
                .font(.system(size: 13))
                .foregroundStyle(OffbeatTheme.fg)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(OffbeatTheme.yellow.opacity(0.12))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(OffbeatTheme.yellow.opacity(0.30), lineWidth: 1)
        )
        .padding(.top, 16)
    }

    // MARK: - 4-Column Primary Stat Row

    private func primaryStatsRow(_ day: DayMetric, normal: DayNormal?) -> some View {
        let baseStrain = store.average(of: \.strain)
        let baseHrv = store.average(of: \.hrvMs)
        let m = normal?.metrics ?? [:]

        let recoveryCaption: String = {
            guard let band = day.recoveryBand else {
                return day.source == "whoop" ? " " : "needs ~a week of nights"
            }
            if day.recoveryModel == "personal" {
                return "\(band.rawValue) · personal"
            }
            if day.recoveryModel == "default" {
                return "\(band.rawValue) · default"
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
                normalEntry: nil,
                normalUnit: "",
                normalDigits: 0,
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
                normalEntry: m["strain"],
                normalUnit: "",
                normalDigits: 1,
                sub: baseStrain.map { "avg \(Formatters.number($0, decimals: 1))" } ?? " ",
                leading: true
            ) {
                bigValue(Formatters.number(day.strain, decimals: 1), unit: nil)
            }

            primaryStat(
                label: "Sleep",
                dot: nil,
                normalEntry: m["asleep_h"],
                normalUnit: " h",
                normalDigits: 1,
                sub: sleepCaption,
                leading: true
            ) {
                if let (h, mins) = Formatters.hoursMinutesParts(day.asleepH) {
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
                        Text(String(format: "%02d", mins))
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
                normalEntry: m["hrv_ms"],
                normalUnit: " ms",
                normalDigits: 0,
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
        normalEntry: NormalMetricEntry?,
        normalUnit: String,
        normalDigits: Int,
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
                HStack(spacing: 6) {
                    if let dot {
                        Circle()
                            .fill(dot)
                            .frame(width: 8, height: 8)
                            .accessibilityHidden(true)
                    }
                    Text(label)
                        .font(.system(size: 14, weight: .regular))
                        .foregroundStyle(OffbeatTheme.muted)
                    NormalDeviationArrow(entry: normalEntry, unit: normalUnit, digits: normalDigits)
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

    private func secondaryStatsRow(_ day: DayMetric, normal: DayNormal?) -> some View {
        let m = normal?.metrics ?? [:]
        return HStack(spacing: 0) {
            minorStat(
                "Resting HR",
                value: Formatters.number(day.restingHr),
                unit: day.restingHr != nil ? "bpm" : nil,
                normalEntry: m["resting_hr"],
                normalUnit: " bpm",
                normalDigits: 1
            )
            minorStat(
                "Sleep need",
                value: Formatters.hoursMinutes(day.sleepNeedH),
                unit: nil
            )
            minorStat(
                "Steps",
                value: day.source == "whoop" ? "-" : Formatters.integer(day.steps),
                unit: nil,
                normalEntry: day.source == "whoop" ? nil : m["steps"],
                normalUnit: "",
                normalDigits: 0
            )
            minorStat(
                "Max HR",
                value: day.maxHr.map { "\($0)" } ?? "-",
                unit: day.maxHr != nil ? "bpm" : nil
            )
            minorStat(
                "Skin temp",
                value: Formatters.number(day.skinTempC, decimals: 1),
                unit: day.skinTempC != nil ? "°C" : nil,
                normalEntry: m["skin_temp_c"],
                normalUnit: " °C",
                normalDigits: 1
            )
            minorStat(
                "SpO₂",
                value: Formatters.number(day.spo2Pct, decimals: 1),
                unit: day.spo2Pct != nil ? "%" : nil,
                normalEntry: m["spo2_pct"],
                normalUnit: "%",
                normalDigits: 1
            )
        }
        .padding(.vertical, 16)
    }

    private func minorStat(
        _ label: String,
        value: String,
        unit: String?,
        normalEntry: NormalMetricEntry? = nil,
        normalUnit: String = "",
        normalDigits: Int = 1
    ) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 4) {
                Text(label)
                    .font(.system(size: 12.5))
                    .foregroundStyle(OffbeatTheme.muted)
                NormalDeviationArrow(entry: normalEntry, unit: normalUnit, digits: normalDigits)
            }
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

    // MARK: - Interactive Workouts Section (matches Today.tsx .activity-card)

    private func workoutsSection(_ workouts: [WorkoutSummary], sportCatalog: [String], activeDate: String) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(workouts) { w in
                workoutCard(w, sportCatalog: sportCatalog, activeDate: activeDate)
            }
        }
        .padding(.top, 14)
    }

    private func workoutCard(_ w: WorkoutSummary, sportCatalog: [String], activeDate: String) -> some View {
        let isStrap = w.source != "whoop"
        let isUploadingStrava = uploadingStravaId == w.id
        let isConfirmed = w.feedbackStatus == "confirmed"
        let alts = (w.candidates ?? []).filter { $0.sport != w.label }.prefix(2)
        let stravaConnected = store.stravaStatus?.connected == true
        let controlsDisabled = store.demoMode || busyWorkoutId != nil || uploadingStravaId != nil

        return VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 12) {
                VStack(alignment: .leading, spacing: 3) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(w.label)
                            .font(.system(size: 13.5, weight: .semibold))
                            .foregroundStyle(OffbeatTheme.fg)
                        Text(workoutSubline(w))
                            .font(.system(size: 11.5, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                    if let reason = w.reason, !reason.isEmpty {
                        Text(reason)
                            .font(.system(size: 11.5))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                }
                Spacer(minLength: 8)
                if let strain = w.strain {
                    OffbeatMonoBadge(text: String(format: "strain %.1f", strain))
                }
            }

            if isStrap {
                HStack(spacing: 6) {
                    if !isConfirmed {
                        workoutPill("Confirm", primary: true, disabled: controlsDisabled) {
                            Task { await performConfirm(w, date: activeDate) }
                        }
                        .help(store.demoMode ? "Disabled in Demo Mode" : "Confirm detected sport")
                    }

                    ForEach(Array(alts), id: \.sport) { candidate in
                        workoutPill(candidate.sport, primary: false, disabled: controlsDisabled) {
                            Task { await performRelabel(w, label: candidate.sport, date: activeDate) }
                        }
                        .help(store.demoMode ? "Disabled in Demo Mode" : "Relabel workout as \(candidate.sport)")
                    }

                    if !sportCatalog.isEmpty {
                        Menu {
                            ForEach(sportCatalog, id: \.self) { sport in
                                Button {
                                    Task { await performRelabel(w, label: sport, date: activeDate) }
                                } label: {
                                    if sport == w.label {
                                        Label(sport, systemImage: "checkmark")
                                    } else {
                                        Text(sport)
                                    }
                                }
                            }
                        } label: {
                            HStack(spacing: 4) {
                                Text("Switch sport")
                                Image(systemName: "chevron.up.chevron.down")
                                    .font(.system(size: 9))
                            }
                            .font(.system(size: 11, weight: .medium))
                            .foregroundStyle(OffbeatTheme.fg)
                            .padding(.horizontal, 9)
                            .padding(.vertical, 4)
                            .background(Capsule().fill(OffbeatTheme.surface))
                            .overlay(Capsule().strokeBorder(OffbeatTheme.border, lineWidth: 1))
                        }
                        .menuStyle(.borderlessButton)
                        .fixedSize()
                        .disabled(controlsDisabled)
                        .opacity(controlsDisabled ? 0.5 : 1.0)
                        .accessibilityLabel("Change sport for \(w.label)")
                        .help(store.demoMode ? "Disabled in Demo Mode" : "Pick from full sport catalog")
                    }

                    if w.source == "strap" && w.stravaUploaded == true {
                        if !store.demoMode, let actId = w.stravaActivityId,
                           let url = URL(string: "https://www.strava.com/activities/\(actId)") {
                            workoutPill("Sent to Strava", primary: false, disabled: false) {
                                NSWorkspace.shared.open(url)
                            }
                            .help("Open activity on Strava")
                        } else {
                            OffbeatMonoBadge(text: "Sent to Strava")
                        }
                    } else if w.source == "strap" && stravaConnected {
                        workoutPill(isUploadingStrava ? "Sending…" : "Send to Strava", primary: false, disabled: controlsDisabled) {
                            Task { await performStravaUpload(w, date: activeDate) }
                        }
                        .help(store.demoMode ? "Disabled in Demo Mode" : "Upload workout to Strava as TCX")
                    }

                    Spacer(minLength: 4)

                    workoutPill("Dismiss", primary: false, disabled: controlsDisabled) {
                        Task { await performDismiss(w, date: activeDate) }
                    }
                    .help(store.demoMode ? "Disabled in Demo Mode" : "Hide false positive")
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
                .strokeBorder(OffbeatTheme.border, lineWidth: 1)
        )
    }

    private func workoutPill(_ title: String, primary: Bool, disabled: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(OffbeatTheme.fg)
                .padding(.horizontal, 9)
                .padding(.vertical, 4)
                .background(Capsule().fill(primary ? OffbeatTheme.accentSoft : Color.clear))
                .overlay(Capsule().strokeBorder(primary ? OffbeatTheme.accent : OffbeatTheme.border, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .disabled(disabled)
        .opacity(disabled ? 0.5 : 1.0)
    }

    private func undoDismissBanner(_ item: DismissedWorkout, activeDate: String) -> some View {
        let range = (item.start != nil && item.end != nil) ? " · \(item.start!)-\(item.end!)" : ""
        return HStack(spacing: 10) {
            Text("Dismissed \(item.label)\(range)")
                .font(.system(size: 13))
                .foregroundStyle(OffbeatTheme.fg)
            Spacer()
            workoutPill(undoBusy ? "Restoring…" : "Undo", primary: true, disabled: undoBusy) {
                Task { await performRestore(item, date: activeDate) }
            }
            Button {
                dismissedWorkout = nil
            } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(OffbeatTheme.muted)
                    .frame(width: 22, height: 22)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Dismiss undo banner")
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .fill(OffbeatTheme.accentSoft)
        )
        .overlay(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .strokeBorder(OffbeatTheme.accent, lineWidth: 1)
        )
        .padding(.top, 12)
    }

    private func workoutSubline(_ w: WorkoutSummary) -> String {
        var parts: [String] = []
        if let start = w.start, let end = w.end { parts.append("\(start)-\(end)") }
        if let dur = w.durationMin { parts.append("\(Int(dur.rounded()))m") }
        if let hr = w.avgHr { parts.append("avg \(Int(hr.rounded())) bpm") }
        if let kcal = w.caloriesKcal { parts.append("\(Int(kcal.rounded())) kcal") }
        return parts.joined(separator: " · ")
    }

    // MARK: - Workout Actions

    @MainActor
    private func performConfirm(_ workout: WorkoutSummary, date: String) async {
        guard !store.demoMode, busyWorkoutId == nil, uploadingStravaId == nil else { return }
        busyWorkoutId = workout.id
        defer { if busyWorkoutId == workout.id { busyWorkoutId = nil } }
        if await store.confirmWorkout(id: workout.id) {
            dismissedWorkout = nil
            _ = await store.fetchDayDetail(date: date, force: true)
        }
    }

    @MainActor
    private func performRelabel(_ workout: WorkoutSummary, label: String, date: String) async {
        guard !store.demoMode, busyWorkoutId == nil, uploadingStravaId == nil else { return }
        busyWorkoutId = workout.id
        defer { if busyWorkoutId == workout.id { busyWorkoutId = nil } }
        if await store.relabelWorkout(id: workout.id, label: label) {
            dismissedWorkout = nil
            _ = await store.fetchDayDetail(date: date, force: true)
        }
    }

    @MainActor
    private func performDismiss(_ workout: WorkoutSummary, date: String) async {
        guard !store.demoMode, busyWorkoutId == nil, uploadingStravaId == nil else { return }
        busyWorkoutId = workout.id
        defer { if busyWorkoutId == workout.id { busyWorkoutId = nil } }
        if await store.dismissWorkout(id: workout.id) {
            dismissedWorkout = DismissedWorkout(id: workout.id, label: workout.label, start: workout.start, end: workout.end)
            _ = await store.fetchDayDetail(date: date, force: true)
        }
    }

    @MainActor
    private func performRestore(_ item: DismissedWorkout, date: String) async {
        guard !store.demoMode else { return }
        undoBusy = true
        defer { undoBusy = false }
        if await store.restoreWorkout(id: item.id) {
            dismissedWorkout = nil
            _ = await store.fetchDayDetail(date: date, force: true)
        }
    }

    @MainActor
    private func performStravaUpload(_ workout: WorkoutSummary, date: String) async {
        guard !store.demoMode, busyWorkoutId == nil, uploadingStravaId == nil else { return }
        uploadingStravaId = workout.id
        stravaError = nil
        defer { if uploadingStravaId == workout.id { uploadingStravaId = nil } }
        do {
            _ = try await store.cli.uploadToStrava(workoutId: workout.id)
            _ = await store.fetchDayDetail(date: date, force: true)
            await store.fetchLifeFor(date: date)
        } catch {
            stravaError = error.localizedDescription
        }
    }

    private func errorBanner(_ message: String) -> some View {
        HStack(spacing: 10) {
            Circle()
                .fill(OffbeatTheme.yellow)
                .frame(width: 8, height: 8)
                .accessibilityHidden(true)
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

// MARK: - 28-Day Normal Deviation Arrow (|z| >= 2.5, matches Today.tsx)

private struct NormalDeviationArrow: View {
    private static let thresholdZ = 2.5

    let entry: NormalMetricEntry?
    let unit: String
    let digits: Int

    var body: some View {
        if let entry, let z = entry.z, abs(z) >= Self.thresholdZ {
            let up = z > 0
            let baseText = entry.baseline?.doubleValue.map {
                "\(Formatters.number($0, decimals: digits))\(unit)"
            } ?? "your normal"
            let tip = "\(up ? "Higher" : "Lower") than your 28-day normal (\(baseText); \(String(format: "%.1f", abs(z)))× typical spread)"

            Text(up ? "↑" : "↓")
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(up ? OffbeatTheme.yellow : OffbeatTheme.accent)
                .help(tip)
                .accessibilityLabel(tip)
        }
    }
}
