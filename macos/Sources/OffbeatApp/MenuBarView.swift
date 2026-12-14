import AppKit
import SwiftUI
import OffbeatCore

struct MenuBarView: View {
    @Bindable var store: AppStore
    @Environment(\.openWindow) private var openWindow
    @Environment(\.openSettings) private var openSettings
    @Environment(\.colorScheme) private var colorScheme

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            // Header
            HStack(spacing: 8) {
                OffbeatMark(size: 20)
                VStack(alignment: .leading, spacing: 1) {
                    HStack(spacing: 6) {
                        Text("Offbeat")
                            .font(.system(size: 14.5, weight: .medium))
                            .tracking(-0.3)
                            .foregroundStyle(OffbeatTheme.fg)
                        if store.demoMode {
                            Text("DEMO")
                                .font(.system(size: 9.5, weight: .semibold, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.accent)
                                .padding(.horizontal, 5)
                                .padding(.vertical, 1.5)
                                .background(Capsule().fill(OffbeatTheme.accentSoft))
                        }
                    }
                    Text(statusSubtitle)
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                        .lineLimit(1)
                }
                Spacer()
                if let battery = store.status?.strap?.batteryPct {
                    let pct = Int(battery.rounded())
                    HStack(spacing: 4) {
                        Image(systemName: batterySymbol(for: battery))
                            .font(.system(size: 11))
                            .accessibilityHidden(true)
                        Text("\(pct)%")
                            .font(.system(size: 11.5, design: .monospaced))
                            .monospacedDigit()
                    }
                    .foregroundStyle(battery <= 20 ? OffbeatTheme.red : OffbeatTheme.muted)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(Capsule().fill(OffbeatTheme.surface2))
                    .overlay(Capsule().strokeBorder(OffbeatTheme.hairline, lineWidth: 1))
                    .help("Strap battery: \(pct)%")
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel("Strap battery \(pct) percent")
                }
            }

            // Single surface card with hairline-divided 2x2 metrics
            let day = store.latestDay
            VStack(spacing: 0) {
                HStack(spacing: 0) {
                    metricCell(
                        label: "Recovery",
                        value: Formatters.number(day?.recovery, suffix: "%"),
                        dot: day?.recovery != nil ? OffbeatTheme.recoveryColor(day?.recovery) : nil
                    )
                    Rectangle().fill(OffbeatTheme.border).frame(width: 1).accessibilityHidden(true)
                    metricCell(
                        label: "Sleep",
                        value: Formatters.hoursMinutes(day?.asleepH)
                    )
                }
                Rectangle().fill(OffbeatTheme.border).frame(height: 1).accessibilityHidden(true)
                HStack(spacing: 0) {
                    metricCell(
                        label: "HRV",
                        value: Formatters.number(day?.hrvMs, suffix: " ms")
                    )
                    Rectangle().fill(OffbeatTheme.border).frame(width: 1).accessibilityHidden(true)
                    metricCell(
                        label: "Strain",
                        value: Formatters.number(day?.strain, decimals: 1)
                    )
                }
            }
            .background(OffbeatTheme.surface)
            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .strokeBorder(OffbeatTheme.border, lineWidth: 1)
            )

            // Relative last sync + next auto-sync schedule
            TimelineView(.periodic(from: .now, by: 60)) { context in
                HStack(spacing: 6) {
                    Text(lastSyncLabel(now: context.date))
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    if let nextLabel = nextSyncLabel(now: context.date) {
                        Text(nextLabel)
                            .lineLimit(1)
                    }
                }
                .font(.system(size: 11, design: .monospaced))
                .foregroundStyle(OffbeatTheme.muted)
                .accessibilityElement(children: .combine)
            }

            if let error = store.lastError {
                Text(error)
                    .font(.system(size: 11.5))
                    .foregroundStyle(OffbeatTheme.red)
                    .lineLimit(2)
            } else if let msg = store.lastSyncMessage {
                Text(msg)
                    .font(.system(size: 11.5))
                    .foregroundStyle(OffbeatTheme.muted)
                    .lineLimit(2)
            }

            // Primary pill actions
            HStack(spacing: 8) {
                Button {
                    if store.demoMode {
                        store.selectedSection = .strap
                        AppWindowController.shared.openMainWindow(using: openWindow)
                    } else {
                        Task { await store.syncNow() }
                    }
                } label: {
                    HStack(spacing: 6) {
                        if !store.demoMode && store.isSyncing {
                            ProgressView()
                                .controlSize(.small)
                                .colorScheme(colorScheme == .dark ? .light : .dark)
                        } else {
                            Circle()
                                .fill(syncDotColor)
                                .frame(width: 6, height: 6)
                                .accessibilityHidden(true)
                        }
                        Text(syncLabel)
                    }
                    .frame(maxWidth: .infinity)
                }
                .buttonStyle(OffbeatPillButtonStyle(variant: .dark, compact: true))
                .disabled(!store.demoMode && store.isSyncing)
                .accessibilityLabel(syncAccessibilityLabel)
                .help(store.demoMode ? "Inspect strap & local data settings" : "Sync WHOOP strap now")

                Button {
                    AppWindowController.shared.openMainWindow(using: openWindow)
                } label: {
                    Text("Open")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                .accessibilityLabel("Open Offbeat dashboard")
            }

            Rectangle()
                .fill(OffbeatTheme.hairline)
                .frame(height: 1)
                .accessibilityHidden(true)

            // Footer
            HStack(spacing: 12) {
                Toggle("Launch at Login", isOn: Binding(
                    get: { store.launchAtLoginEnabled },
                    set: { store.setLaunchAtLogin($0) }
                ))
                .toggleStyle(.checkbox)
                .font(.system(size: 11.5))
                .foregroundStyle(OffbeatTheme.body)

                Spacer()

                Button("Settings…") {
                    AppWindowController.shared.openSettingsWindow(using: openSettings)
                }
                .buttonStyle(.plain)
                .offbeatFocusRing(RoundedRectangle(cornerRadius: 4, style: .continuous))
                .font(.system(size: 11.5, weight: .medium))
                .foregroundStyle(OffbeatTheme.muted)

                Button("Quit") {
                    NSApp.terminate(nil)
                }
                .buttonStyle(.plain)
                .offbeatFocusRing(RoundedRectangle(cornerRadius: 4, style: .continuous))
                .font(.system(size: 11.5, weight: .medium))
                .foregroundStyle(OffbeatTheme.muted)
            }
        }
        .padding(14)
        .frame(width: 312)
        .background(OffbeatTheme.bg)
        .onAppear {
            AppWindowController.shared.register(openWindow: openWindow)
            AppWindowController.shared.register(openSettings: openSettings)
        }
    }

    private func metricCell(label: String, value: String, dot: Color? = nil) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 5) {
                if let dot {
                    Circle()
                        .fill(dot)
                        .frame(width: 6.5, height: 6.5)
                        .accessibilityHidden(true)
                }
                Text(label)
                    .font(.system(size: 11.5))
                    .foregroundStyle(OffbeatTheme.muted)
            }
            Text(value)
                .font(.system(size: 20, weight: .regular))
                .tracking(-0.5)
                .monospacedDigit()
                .foregroundStyle(OffbeatTheme.fg)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 12)
        .padding(.vertical, 11)
        .accessibilityElement(children: .combine)
    }

    private var statusSubtitle: String {
        if store.isSyncing { return "syncing strap…" }
        if let date = store.latestDay?.date {
            return Formatters.shortDate(date)
        }
        return "local & private"
    }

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

    private var syncDotColor: Color {
        if store.demoMode { return OffbeatTheme.muted }
        if store.isSyncing { return OffbeatTheme.accent }
        if store.lastError != nil { return OffbeatTheme.red }
        if let unsynced = store.status?.strap?.unsyncedHours, unsynced >= 1 { return OffbeatTheme.yellow }
        if store.status?.database?.lastSync != nil { return OffbeatTheme.green }
        return OffbeatTheme.yellow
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
