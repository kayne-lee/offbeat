import AppKit
import SwiftUI
import OffbeatCore

struct MenuBarView: View {
    @Bindable var store: AppStore
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            // Header
            HStack(spacing: 8) {
                Image(systemName: "waveform.path.ecg")
                    .font(.headline)
                    .foregroundStyle(OffbeatTheme.recoveryColor(store.latestDay?.recovery))
                VStack(alignment: .leading, spacing: 1) {
                    HStack(spacing: 6) {
                        Text("Offbeat")
                            .font(.headline)
                        if store.demoMode {
                            Text("DEMO")
                                .font(.caption2.weight(.semibold))
                                .padding(.horizontal, 5)
                                .padding(.vertical, 1)
                                .background(Color.accentColor.opacity(0.16), in: Capsule())
                                .foregroundStyle(Color.accentColor)
                        }
                    }
                    Text(statusSubtitle)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                Spacer()
                if let battery = store.status?.strap?.batteryPct {
                    Label("\(Int(battery.rounded()))%", systemImage: batterySymbol(battery))
                        .font(.caption.weight(.medium))
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
            }

            // 2x2 Glance Grid
            let day = store.latestDay
            LazyVGrid(columns: [GridItem(.flexible(), spacing: 8), GridItem(.flexible(), spacing: 8)], spacing: 8) {
                GlanceCell(
                    label: "Recovery",
                    value: Formatters.number(day?.recovery, suffix: "%"),
                    tint: OffbeatTheme.recoveryColor(day?.recovery)
                )
                GlanceCell(
                    label: "Sleep",
                    value: Formatters.hoursMinutes(day?.asleepH),
                    tint: OffbeatTheme.indigo
                )
                GlanceCell(
                    label: "HRV",
                    value: Formatters.number(day?.hrvMs, suffix: " ms"),
                    tint: OffbeatTheme.teal
                )
                GlanceCell(
                    label: "Strain",
                    value: Formatters.number(day?.strain, decimals: 1),
                    tint: OffbeatTheme.blue
                )
            }

            if let error = store.lastError {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(OffbeatTheme.red)
                    .lineLimit(2)
            } else if let msg = store.lastSyncMessage {
                Text(msg)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
            }

            Divider()

            // Primary actions
            HStack(spacing: 8) {
                Button {
                    Task { await store.syncNow() }
                } label: {
                    HStack(spacing: 6) {
                        if store.isSyncing {
                            ProgressView()
                                .controlSize(.small)
                        } else {
                            Image(systemName: "arrow.triangle.2.circlepath")
                        }
                        Text(store.isSyncing ? "Syncing…" : "Sync Now")
                    }
                    .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.regular)
                .disabled(store.isSyncing)

                Button {
                    openWindow(id: "main")
                    NSApp.activate(ignoringOtherApps: true)
                } label: {
                    Text("Open Offbeat")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
                .controlSize(.regular)
            }

            // Launch at Login + Quit
            HStack {
                Toggle("Launch at Login", isOn: Binding(
                    get: { store.launchAtLoginEnabled },
                    set: { store.setLaunchAtLogin($0) }
                ))
                .toggleStyle(.checkbox)
                .font(.caption)

                Spacer()

                Button("Quit") {
                    NSApp.terminate(nil)
                }
                .buttonStyle(.plain)
                .font(.caption.weight(.medium))
                .foregroundStyle(.secondary)
            }
        }
        .padding(14)
        .frame(width: 300)
        .task {
            if store.days.isEmpty {
                await store.start()
            }
        }
    }

    private var statusSubtitle: String {
        if store.isSyncing { return "Syncing strap…" }
        if let strapName = store.status?.strap?.name {
            return strapName
        }
        if let date = store.latestDay?.date {
            return "Latest: \(Formatters.shortDate(date))"
        }
        return "Local & private"
    }

    private func batterySymbol(_ pct: Double) -> String {
        switch pct {
        case 75...: return "battery.100"
        case 50..<75: return "battery.75"
        case 25..<50: return "battery.50"
        default: return "battery.25"
        }
    }
}

private struct GlanceCell: View {
    let label: String
    let value: String
    let tint: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(.caption2.weight(.medium))
                .foregroundStyle(.secondary)
            Text(value)
                .font(.system(size: 16, weight: .semibold, design: .rounded))
                .foregroundStyle(tint)
                .monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .background(Color.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
    }
}
