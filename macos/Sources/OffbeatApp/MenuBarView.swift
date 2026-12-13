import AppKit
import SwiftUI
import OffbeatCore

struct MenuBarView: View {
    @Bindable var store: AppStore
    @Environment(\.openWindow) private var openWindow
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
                    Text("\(Int(battery.rounded()))%")
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 3)
                        .background(Capsule().fill(OffbeatTheme.surface2))
                        .overlay(Capsule().strokeBorder(OffbeatTheme.hairline, lineWidth: 1))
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
                    Rectangle().fill(OffbeatTheme.border).frame(width: 1)
                    metricCell(
                        label: "Sleep",
                        value: Formatters.hoursMinutes(day?.asleepH)
                    )
                }
                Rectangle().fill(OffbeatTheme.border).frame(height: 1)
                HStack(spacing: 0) {
                    metricCell(
                        label: "HRV",
                        value: Formatters.number(day?.hrvMs, suffix: " ms")
                    )
                    Rectangle().fill(OffbeatTheme.border).frame(width: 1)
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
                    Task { await store.syncNow() }
                } label: {
                    HStack(spacing: 6) {
                        if store.isSyncing {
                            ProgressView()
                                .controlSize(.small)
                                .colorScheme(colorScheme == .dark ? .light : .dark)
                        } else {
                            Circle()
                                .fill(store.demoMode ? OffbeatTheme.muted : OffbeatTheme.green)
                                .frame(width: 6, height: 6)
                        }
                        Text(store.isSyncing ? "Syncing…" : "Sync now")
                    }
                    .frame(maxWidth: .infinity)
                }
                .buttonStyle(OffbeatPillButtonStyle(variant: .dark, compact: true))
                .disabled(store.isSyncing)

                Button {
                    openWindow(id: "main")
                    NSApp.activate(ignoringOtherApps: true)
                } label: {
                    Text("Open")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
            }

            Rectangle()
                .fill(OffbeatTheme.hairline)
                .frame(height: 1)

            // Footer
            HStack {
                Toggle("Launch at Login", isOn: Binding(
                    get: { store.launchAtLoginEnabled },
                    set: { store.setLaunchAtLogin($0) }
                ))
                .toggleStyle(.checkbox)
                .font(.system(size: 11.5))
                .foregroundStyle(OffbeatTheme.body)

                Spacer()

                Button("Quit") {
                    NSApp.terminate(nil)
                }
                .buttonStyle(.plain)
                .font(.system(size: 11.5, weight: .medium))
                .foregroundStyle(OffbeatTheme.muted)
            }
        }
        .padding(14)
        .frame(width: 312)
        .background(OffbeatTheme.bg)
        .task {
            if store.days.isEmpty {
                await store.start()
            }
        }
    }

    private func metricCell(label: String, value: String, dot: Color? = nil) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 5) {
                if let dot {
                    Circle().fill(dot).frame(width: 6.5, height: 6.5)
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
    }

    private var statusSubtitle: String {
        if store.isSyncing { return "syncing strap…" }
        if let date = store.latestDay?.date {
            return Formatters.shortDate(date)
        }
        return "local & private"
    }
}
