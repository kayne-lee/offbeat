import AppKit
import SwiftUI
import OffbeatCore

struct MenuBarView: View {
    @Bindable var store: AppStore
    var onDismiss: (() -> Void)? = nil
    @State private var alarmTime: Date = LifeFormat.parseHHMM(nil)

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            heroCard
            alarmRow

            TimelineView(.periodic(from: .now, by: 60)) { context in
                statusLine(now: context.date)
            }

            if let error = store.lastError {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(.red)
                    .lineLimit(2)
                    .padding(.horizontal, 4)
            } else if let message = (store.isSyncing ? store.syncProgressMessage : store.lastSyncMessage) {
                Text(message)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
                    .padding(.horizontal, 4)
            }

            footer
        }
        .padding(12)
        .frame(width: 340)
        .onAppear {
            seedAlarmTime()
        }
        .onChange(of: store.alarmStatus) { _, alarm in
            if let time = alarm?.alarmTime {
                alarmTime = LifeFormat.parseHHMM(time)
            }
        }
    }

    // MARK: - Header

    private var header: some View {
        HStack(spacing: 6) {
            Text("Offbeat")
                .font(.headline)

            if store.demoMode {
                Text("DEMO")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 5)
                    .padding(.vertical, 1)
                    .background(.quaternary, in: Capsule())
            }

            Spacer(minLength: 8)

            if let battery = store.status?.strap?.batteryPct {
                let pct = Int(battery.rounded())
                HStack(spacing: 3) {
                    Image(systemName: batterySymbol(for: battery))
                        .accessibilityHidden(true)
                    Text("\(pct)%")
                        .monospacedDigit()
                }
                .font(.caption)
                .foregroundStyle(pct <= 20 ? Color.red : Color.secondary)
                .help("Strap battery: \(pct)%")
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Strap battery \(pct) percent")
            } else if let refreshed = store.lastRefreshed {
                Text("Updated \(refreshed, format: .relative(presentation: .named))")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.horizontal, 4)
    }

    // MARK: - Hero

    private var heroCard: some View {
        let day = store.latestDay
        let sleepPerf = sleepPerformance(day)
        let strainTarget = strainTargetRange(day)

        return card {
            VStack(alignment: .leading, spacing: 10) {
                Text(day.map { Formatters.shortDate($0.date) } ?? "No data yet")
                    .font(.caption)
                    .foregroundStyle(.secondary)

                HStack(alignment: .top, spacing: 4) {
                    RingDial(
                        label: "Sleep",
                        value: Formatters.number(sleepPerf),
                        suffix: sleepPerf == nil ? "" : "%",
                        valueText: sleepPerf.map { "\(Int($0.rounded())) percent" } ?? "No data",
                        fraction: sleepPerf.map { $0 / 100 },
                        colors: [OffbeatTheme.ringSleepLight, OffbeatTheme.stageLight],
                        caption: day?.asleepH.map { "\(Formatters.hoursMinutes($0)) asleep" } ?? " ",
                        captionColor: .secondary
                    )
                    let recoveryCaption = day?.recoveryBand?.rawValue ?? " "
                    RingDial(
                        label: "Recovery",
                        value: Formatters.number(day?.recovery),
                        suffix: day?.recovery == nil ? "" : "%",
                        valueText: day?.recovery.map { "\(Int($0.rounded())) percent, \(day?.recoveryBand?.rawValue ?? "")" } ?? "No data",
                        fraction: day?.recovery.map { $0 / 100 },
                        colors: [OffbeatTheme.ringRecoveryLight, OffbeatTheme.green],
                        caption: recoveryCaption,
                        captionColor: day?.recoveryBand == nil ? .secondary : OffbeatTheme.recoveryColor(day?.recoveryBand)
                    )
                    RingDial(
                        label: "Strain",
                        value: Formatters.number(day?.strain, decimals: 1),
                        suffix: "",
                        valueText: strainValueText(day, target: strainTarget),
                        fraction: day?.strain.map { $0 / 21 },
                        colors: [OffbeatTheme.stageLight, OffbeatTheme.ringStrainEnd],
                        caption: strainTarget.map { "target \(Formatters.number($0.lowerBound, decimals: 1))–\(Formatters.number($0.upperBound, decimals: 1))" } ?? "of 21",
                        captionColor: .secondary,
                        targetFraction: strainTarget.map { (($0.lowerBound + $0.upperBound) / 2) / 21 },
                        headroomFrom: day?.strain.map { $0 / 21 }
                    )
                }

                HStack(spacing: 0) {
                    stat("HRV", value: Formatters.number(day?.hrvMs), unit: day?.hrvMs == nil ? nil : "ms")
                    stat("Resting HR", value: Formatters.number(day?.restingHr), unit: day?.restingHr == nil ? nil : "bpm")
                    stat("Sleep need", value: Formatters.hoursMinutes(day?.sleepNeedH))
                    stat("Steps", value: day?.source == "whoop" ? "-" : Formatters.integer(day?.steps), icon: "figure.walk")
                }
                .padding(.top, 10)
                .overlay(alignment: .top) {
                    Divider()
                }
            }
        }
    }

    private func sleepPerformance(_ day: DayMetric?) -> Double? {
        guard let day else { return nil }
        if let perf = day.sleepPerf { return perf }
        guard let asleep = day.asleepH, let need = day.sleepNeedH, need > 0 else { return nil }
        return min(100, asleep / need * 100)
    }

    private func strainTargetRange(_ day: DayMetric?) -> ClosedRange<Double>? {
        guard day?.strain != nil, let target = store.life?.strainTarget, target.available,
              let lo = target.targetMin, let hi = target.targetMax, hi > lo else { return nil }
        return lo...hi
    }

    private func strainValueText(_ day: DayMetric?, target: ClosedRange<Double>?) -> String {
        guard let strain = day?.strain else { return "No data" }
        let base = String(format: "%.1f of 21", strain)
        guard let target else { return base }
        return "\(base), target \(Formatters.number(target.lowerBound, decimals: 1)) to \(Formatters.number(target.upperBound, decimals: 1))"
    }

    private func stat(_ label: String, value: String, unit: String? = nil, icon: String? = nil) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 2) {
                if let icon {
                    Image(systemName: icon)
                        .font(.system(size: 8.5))
                        .accessibilityHidden(true)
                }
                Text(label)
                    .font(.system(size: 10))
            }
            .foregroundStyle(.secondary)
            .lineLimit(1)

            HStack(alignment: .firstTextBaseline, spacing: 2) {
                Text(value)
                    .font(.system(size: 13, weight: .semibold))
                    .monospacedDigit()
                if let unit {
                    Text(unit)
                        .font(.system(size: 9.5))
                        .foregroundStyle(.secondary)
                }
            }
            .lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }

    // MARK: - Strap haptic alarm

    private func seedAlarmTime() {
        if let time = store.alarmStatus?.alarmTime {
            alarmTime = LifeFormat.parseHHMM(time)
        } else if let wake = store.life?.sleepCoach?.wakeTime {
            alarmTime = LifeFormat.parseHHMM(wake)
        } else {
            alarmTime = LifeFormat.parseHHMM(nil)
        }
    }

    private var alarmRow: some View {
        let alarm = store.alarmStatus
        let alarmBusy = store.activeStrapOp == .alarm
        let controlsDisabled = store.demoMode || store.isStrapBusy
        let isOn = alarm?.enabled == true

        return HStack(spacing: 6) {
            HStack(spacing: 6) {
                Image(systemName: isOn ? "alarm.fill" : "alarm")
                    .foregroundStyle(isOn ? OffbeatTheme.accent : Color.secondary)
                    .accessibilityHidden(true)
                if alarmBusy {
                    ProgressView()
                        .controlSize(.mini)
                    Text("Talking to strap…")
                } else if store.demoMode {
                    Text("Alarm · Demo")
                } else {
                    Text(alarmStatusLabel(alarm))
                }
            }
            .accessibilityElement(children: .combine)

            Spacer(minLength: 4)

            if !store.demoMode {
                DatePicker("Alarm time", selection: $alarmTime, displayedComponents: .hourAndMinute)
                    .labelsHidden()
                    .datePickerStyle(.field)
                    .frame(width: 62)
                    .disabled(controlsDisabled)
                    .help("Pick an alarm time, then press Set")

                Button("Set") {
                    Task { await store.setAlarm(time: LifeFormat.formatHHMM(alarmTime)) }
                }
                .foregroundStyle(OffbeatTheme.accent)
                .disabled(controlsDisabled)
                .help("Set the strap's haptic alarm")

                if isOn {
                    Button("Off") {
                        Task { await store.disableAlarm() }
                    }
                    .disabled(controlsDisabled)
                    .help("Turn off the strap's haptic alarm")
                }

                Button {
                    Task { await store.fetchAlarm() }
                } label: {
                    if alarm == nil {
                        Text("Check")
                    } else {
                        Image(systemName: "arrow.clockwise")
                    }
                }
                .foregroundStyle(OffbeatTheme.accent)
                .disabled(controlsDisabled)
                .help("Check the alarm on the strap")
                .accessibilityLabel("Check alarm on strap")
            }
        }
        .font(.caption)
        .foregroundStyle(.secondary)
        .buttonStyle(.borderless)
        .padding(.horizontal, 4)
    }

    private func alarmStatusLabel(_ alarm: AlarmDocument?) -> String {
        guard let alarm else { return "Alarm not checked" }
        if alarm.enabled == true {
            if let time = alarm.alarmTime {
                return "Alarm \(time)"
            }
            if let iso = alarm.alarmIso, let date = Formatters.parseISOTimestamp(iso) {
                return "Alarm \(LifeFormat.formatHHMM(date))"
            }
            return "Alarm on"
        }
        if alarm.enabled == false { return "Alarm off" }
        return alarm.result ?? "Alarm checked"
    }

    // MARK: - Status

    private func statusLine(now: Date) -> some View {
        HStack(spacing: 6) {
            Text(lastSyncLabel(now: now))
            Spacer(minLength: 4)
            if let next = nextSyncLabel(now: now) {
                Text(next)
            }
        }
        .font(.caption)
        .foregroundStyle(.secondary)
        .lineLimit(1)
        .accessibilityElement(children: .combine)
        .padding(.horizontal, 4)
    }

    // MARK: - Footer

    private var footer: some View {
        HStack(spacing: 8) {
            Button {
                if store.demoMode {
                    store.selectedSection = .strap
                    onDismiss?()
                    AppWindowController.shared.openMainWindow()
                } else {
                    Task { await store.syncNow() }
                }
            } label: {
                HStack(spacing: 6) {
                    if !store.demoMode && store.isSyncing {
                        ProgressView()
                            .controlSize(.mini)
                    }
                    Text(syncLabel)
                }
            }
            .disabled(!store.demoMode && store.isSyncing)
            .accessibilityLabel(syncAccessibilityLabel)
            .help(store.demoMode ? "Inspect strap & local data settings" : "Sync WHOOP strap now")

            Button("Open") {
                onDismiss?()
                AppWindowController.shared.openMainWindow()
            }
            .accessibilityLabel("Open Offbeat dashboard")
            .help("Open the Offbeat window")

            Spacer(minLength: 8)

            Button {
                onDismiss?()
                AppWindowController.shared.openSettingsWindow()
            } label: {
                Image(systemName: "gearshape")
            }
            .help("Settings")
            .accessibilityLabel("Settings")

            Button("Quit") {
                NSApp.terminate(nil)
            }
            .keyboardShortcut("q")
            .help("Quit Offbeat")
            .accessibilityLabel("Quit Offbeat")
        }
        .buttonStyle(.borderless)
        .font(.caption)
        .foregroundStyle(.secondary)
        .padding(.horizontal, 4)
    }

    // MARK: - Card

    @ViewBuilder
    private func card<Content: View>(@ViewBuilder content: () -> Content) -> some View {
        let padded = content()
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)

        if #available(macOS 26.0, *) {
            padded.glassEffect(.regular, in: .rect(cornerRadius: 16))
        } else {
            padded
                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(.separator)
                )
        }
    }

    // MARK: - Labels

    private func lastSyncLabel(now: Date) -> String {
        guard let lastSync = store.status?.database?.lastSync, !lastSync.isEmpty else {
            return "Never synced"
        }
        return "Synced \(Formatters.relativeISO(lastSync, now: now))"
    }

    private func nextSyncLabel(now: Date) -> String? {
        if store.demoMode { return "Auto-sync paused" }
        guard let next = store.nextSyncAt else {
            return store.autoSyncInterval == .off ? "Auto-sync off" : nil
        }
        let iso = ISO8601DateFormatter().string(from: next)
        let relative = Formatters.relativeISO(iso, now: now)
        return "Next: \(relative.lowercased())"
    }

    private var syncLabel: String {
        if store.demoMode { return "Demo · Try strap" }
        if store.isSyncing { return "Syncing…" }
        if store.lastError != nil { return "Retry sync" }
        if let unsynced = store.status?.strap?.unsyncedHours, unsynced >= 1 {
            return "Sync · ~\(Int(unsynced.rounded()))h"
        }
        return "Sync now"
    }

    private var syncAccessibilityLabel: String {
        if store.demoMode { return "Demo mode, open Strap and Data" }
        if store.isSyncing { return "Syncing strap" }
        if store.lastError != nil { return "Retry strap sync" }
        if let unsynced = store.status?.strap?.unsyncedHours, unsynced >= 1 {
            return "Sync strap, about \(Int(unsynced.rounded())) hours unsynced"
        }
        return "Sync strap now"
    }

    private func batterySymbol(for pct: Double) -> String {
        switch pct {
        case 88...: return "battery.100"
        case 63..<88: return "battery.75"
        case 38..<63: return "battery.50"
        case 13..<38: return "battery.25"
        default: return "battery.0"
        }
    }
}

// MARK: - Popover ring

private struct RingDial: View {
    let label: String
    let value: String
    let suffix: String
    let valueText: String
    let fraction: Double?
    let colors: [Color]
    let caption: String
    let captionColor: Color
    var targetFraction: Double? = nil
    var headroomFrom: Double? = nil

    private let size: CGFloat = 82
    private let ringSize: CGFloat = 64
    private let lineWidth: CGFloat = 6.2

    private func clamped(_ value: Double) -> Double {
        min(max(value, 0), 1)
    }

    var body: some View {
        VStack(spacing: 3) {
            ZStack {
                ZStack {
                    Circle()
                        .stroke(Color.primary.opacity(0.08), lineWidth: lineWidth)

                    if let target = targetFraction, let from = headroomFrom {
                        let lo = min(clamped(from), clamped(target))
                        let hi = max(clamped(from), clamped(target))
                        if hi > lo {
                            Circle()
                                .trim(from: lo, to: hi)
                                .stroke(OffbeatTheme.strainHeadroom, style: StrokeStyle(lineWidth: lineWidth))
                                .rotationEffect(.degrees(-90))
                        }
                    }

                    if let fraction {
                        Circle()
                            .trim(from: 0, to: clamped(fraction))
                            .stroke(
                                LinearGradient(colors: colors, startPoint: .topLeading, endPoint: .bottomTrailing),
                                style: StrokeStyle(lineWidth: lineWidth, lineCap: .round)
                            )
                            .rotationEffect(.degrees(-90))
                    }

                    if let target = targetFraction {
                        let theta = clamped(target) * 2 * .pi
                        let dx = sin(theta)
                        let dy = -cos(theta)
                        let center = ringSize / 2
                        let radius = ringSize / 2
                        let half = lineWidth / 2 + 2.7
                        Path { path in
                            path.move(to: CGPoint(x: center + (radius - half) * dx, y: center + (radius - half) * dy))
                            path.addLine(to: CGPoint(x: center + (radius + half) * dx, y: center + (radius + half) * dy))
                        }
                        .stroke(OffbeatTheme.fg, style: StrokeStyle(lineWidth: 2.4, lineCap: .round))
                        .shadow(color: .black.opacity(0.25), radius: 1, y: 0.5)
                    }
                }
                .frame(width: ringSize, height: ringSize)

                HStack(alignment: .firstTextBaseline, spacing: 1) {
                    Text(value)
                        .font(.system(size: 18, weight: .bold, design: .rounded))
                        .monospacedDigit()
                    if !suffix.isEmpty {
                        Text(suffix)
                            .font(.system(size: 10, weight: .medium))
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .frame(width: size, height: size)

            VStack(spacing: 1) {
                Text(label)
                    .font(.system(size: 11, weight: .medium))
                    .lineLimit(1)

                Text(caption)
                    .font(.system(size: 9))
                    .foregroundStyle(captionColor)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
        }
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(label)
        .accessibilityValue(caption.trimmingCharacters(in: .whitespaces).isEmpty ? valueText : "\(valueText), \(caption)")
    }
}

