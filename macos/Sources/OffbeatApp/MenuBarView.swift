import AppKit
import SwiftUI
import OffbeatCore

struct MenuBarView: View {
    @Bindable var store: AppStore
    var onDismiss: (() -> Void)? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            heroCard

            TimelineView(.periodic(from: .now, by: 60)) { context in
                statusLine(now: context.date)
            }

            if let error = store.lastError {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(.red)
                    .lineLimit(2)
                    .padding(.horizontal, 4)
            } else if let message = store.lastSyncMessage {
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

        return card {
            VStack(alignment: .leading, spacing: 10) {
                Text(day.map { Formatters.shortDate($0.date) } ?? "No data yet")
                    .font(.caption)
                    .foregroundStyle(.secondary)

                HStack(spacing: 8) {
                    MetricRing(
                        label: "Sleep",
                        text: Formatters.number(sleepPerf, suffix: "%"),
                        valueText: sleepPerf.map { "\(Int($0.rounded())) percent" } ?? "No data",
                        fraction: sleepPerf.map { $0 / 100 },
                        color: OffbeatTheme.stageRem
                    )
                    MetricRing(
                        label: "Recovery",
                        text: Formatters.number(day?.recovery, suffix: "%"),
                        valueText: day?.recovery.map { "\(Int($0.rounded())) percent" } ?? "No data",
                        fraction: day?.recovery.map { $0 / 100 },
                        color: OffbeatTheme.recoveryColor(day?.recovery)
                    )
                    MetricRing(
                        label: "Strain",
                        text: Formatters.number(day?.strain, decimals: 1),
                        valueText: day?.strain.map { String(format: "%.1f of 21", $0) } ?? "No data",
                        fraction: day?.strain.map { $0 / 21 },
                        color: OffbeatTheme.stageLight
                    )
                }

                HStack(spacing: 12) {
                    stat("HRV", Formatters.number(day?.hrvMs, suffix: " ms"))
                    stat("Resting HR", Formatters.number(day?.restingHr, suffix: " bpm"))
                    stat("Sleep need", Formatters.hoursMinutes(day?.sleepNeedH))
                }
                .padding(.top, 2)
            }
        }
    }

    private func sleepPerformance(_ day: DayMetric?) -> Double? {
        guard let day else { return nil }
        if let perf = day.sleepPerf { return perf }
        guard let asleep = day.asleepH, let need = day.sleepNeedH, need > 0 else { return nil }
        return min(100, asleep / need * 100)
    }

    private func stat(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(label)
                .font(.caption2)
                .foregroundStyle(.secondary)
            Text(value)
                .font(.callout)
                .monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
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

private struct MetricRing: View {
    let label: String
    let text: String
    let valueText: String
    let fraction: Double?
    let color: Color

    var body: some View {
        VStack(spacing: 6) {
            ZStack {
                Circle()
                    .stroke(.quaternary, lineWidth: 6)

                if let fraction {
                    Circle()
                        .trim(from: 0, to: min(max(fraction, 0), 1))
                        .stroke(color, style: StrokeStyle(lineWidth: 6, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                }

                Text(text)
                    .font(.system(size: 15, weight: .semibold, design: .rounded))
                    .monospacedDigit()
            }
            .frame(width: 66, height: 66)

            Text(label)
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(label)
        .accessibilityValue(valueText)
    }
}
