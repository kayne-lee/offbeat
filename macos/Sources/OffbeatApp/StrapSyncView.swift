import SwiftUI
import OffbeatCore

struct StrapSyncView: View {
    @Bindable var store: AppStore
    @Environment(\.colorScheme) private var colorScheme

    var body: some View {
        OffbeatPageContainer {
            VStack(alignment: .leading, spacing: 8) {
                Text("Strap & Data")
                    .font(.system(size: 36, weight: .regular))
                    .tracking(-1.2)
                    .foregroundStyle(OffbeatTheme.fg)
                Text("Bluetooth strap status, local SQLite storage, and synthetic preview mode.")
                    .font(.system(size: 16))
                    .foregroundStyle(OffbeatTheme.body)
            }

            let cols = [GridItem(.flexible(), spacing: 20), GridItem(.flexible(), spacing: 20)]
            LazyVGrid(columns: cols, alignment: .leading, spacing: 20) {
                strapPanel
                databasePanel
            }
        }
    }

    // MARK: - Left Panel: WHOOP Strap

    private var strapPanel: some View {
        let strap = store.status?.strap

        return OffbeatPanel(
            title: "WHOOP Strap",
            right: {
                HStack(spacing: 7) {
                    Circle()
                        .fill(connectionDotColor)
                        .frame(width: 7, height: 7)
                    Text(connectionText)
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.body)
                }
            }
        ) {
            VStack(alignment: .leading, spacing: 18) {
                // 2x2 hairline KV grid
                VStack(spacing: 0) {
                    HStack(spacing: 0) {
                        kvCell("Device", strap?.name ?? (store.demoMode ? "WHOOP 5.0 (Demo)" : "Not checked"))
                        Rectangle().fill(OffbeatTheme.border).frame(width: 1)
                        kvCell("Battery", strap?.batteryPct.map { "\(Int($0.rounded()))%" } ?? "-", leadingPad: true)
                    }
                    Rectangle().fill(OffbeatTheme.border).frame(height: 1)
                    HStack(spacing: 0) {
                        kvCell("Firmware", strap?.firmware ?? "-")
                        Rectangle().fill(OffbeatTheme.border).frame(width: 1)
                        kvCell("Unsynced", strap?.unsyncedHours.map { String(format: "%.1f h", $0) } ?? "-", leadingPad: true)
                    }
                }
                .overlay(
                    VStack {
                        Rectangle().fill(OffbeatTheme.border).frame(height: 1)
                        Spacer()
                        Rectangle().fill(OffbeatTheme.border).frame(height: 1)
                    }
                )

                if let err = store.lastError {
                    noticeBox(err, tint: OffbeatTheme.red)
                } else if let msg = store.lastSyncMessage {
                    noticeBox(msg, tint: OffbeatTheme.muted)
                }

                HStack(spacing: 10) {
                    Button {
                        Task { await store.syncNow() }
                    } label: {
                        HStack(spacing: 7) {
                            if store.isSyncing {
                                ProgressView()
                                    .controlSize(.small)
                                    .colorScheme(colorScheme == .dark ? .light : .dark)
                            }
                            Text(store.isSyncing ? "Syncing…" : "Sync now")
                        }
                    }
                    .buttonStyle(OffbeatPillButtonStyle(variant: .dark))
                    .disabled(store.isSyncing)

                    Button {
                        Task { await store.checkStrapOnline() }
                    } label: {
                        Text("Check strap")
                    }
                    .buttonStyle(OffbeatPillButtonStyle(variant: .ghost))
                    .disabled(store.isLoading || store.isStrapBusy)
                }
            }
            .padding(22)
        }
    }

    // MARK: - Right Panel: Local Database & Demo Mode

    private var databasePanel: some View {
        let db = store.status?.database

        return OffbeatPanel(
            title: "Local Database",
            right: {
                OffbeatMonoBadge(text: store.demoMode ? "demo" : "sqlite")
            }
        ) {
            VStack(alignment: .leading, spacing: 0) {
                kvRow("Path", db?.path ?? OffbeatCLI.defaultDatabasePath(), mono: true)
                kvRow("Last sync", db?.lastSync ?? "Never", mono: true)
                if let counts = db?.counts {
                    kvRow("Records", Formatters.integer(counts.biometricRecords), mono: true)
                    kvRow("Syncs", Formatters.integer(counts.syncs), mono: true)
                }
                kvRow("CLI", store.resolvedCLIPath ?? "Not detected", mono: true)

                // Demo Mode toggle row
                HStack(spacing: 14) {
                    VStack(alignment: .leading, spacing: 3) {
                        Text("Demo Mode")
                            .font(.system(size: 14, weight: .medium))
                            .foregroundStyle(OffbeatTheme.fg)
                        Text("Explore synthetic 90-day data without connecting a strap.")
                            .font(.system(size: 12.5))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                    Spacer()
                    Toggle("Demo Mode", isOn: $store.demoMode)
                        .labelsHidden()
                        .toggleStyle(.switch)
                }
                .padding(.top, 16)
            }
            .padding(22)
        }
    }

    // MARK: - Helpers

    private var connectionDotColor: Color {
        if store.isSyncing { return OffbeatTheme.accent }
        if store.lastError != nil { return OffbeatTheme.red }
        if store.status?.strap != nil { return OffbeatTheme.green }
        return OffbeatTheme.muted
    }

    private var connectionText: String {
        if store.isSyncing { return "syncing" }
        if store.lastError != nil { return "error" }
        if store.demoMode { return "simulated" }
        if store.status?.strap != nil { return "ready" }
        return "idle"
    }

    private func kvCell(_ label: String, _ value: String, leadingPad: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label)
                .font(.system(size: 12.5))
                .foregroundStyle(OffbeatTheme.muted)
            Text(value)
                .font(.system(size: 18, weight: .regular))
                .monospacedDigit()
                .foregroundStyle(OffbeatTheme.fg)
                .lineLimit(1)
        }
        .padding(.vertical, 12)
        .padding(.leading, leadingPad ? 16 : 0)
        .padding(.trailing, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func kvRow(_ label: String, _ value: String, mono: Bool = false) -> some View {
        VStack(spacing: 0) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Text(label)
                    .font(.system(size: 13))
                    .foregroundStyle(OffbeatTheme.muted)
                    .frame(width: 84, alignment: .leading)
                Text(value)
                    .font(mono ? .system(size: 12.5, design: .monospaced) : .system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.fg)
                    .lineLimit(1)
                    .truncationMode(.middle)
                Spacer(minLength: 0)
            }
            .padding(.vertical, 10)

            Rectangle()
                .fill(OffbeatTheme.border)
                .frame(height: 1)
        }
    }

    private func noticeBox(_ text: String, tint: Color) -> some View {
        Text(text)
            .font(.system(size: 13))
            .foregroundStyle(tint == OffbeatTheme.red ? OffbeatTheme.red : OffbeatTheme.body)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 13)
            .padding(.vertical, 10)
            .background(
                RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                    .fill(tint == OffbeatTheme.red ? OffbeatTheme.red.opacity(0.08) : OffbeatTheme.surface2)
            )
            .overlay(
                RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                    .strokeBorder(tint == OffbeatTheme.red ? OffbeatTheme.red.opacity(0.28) : OffbeatTheme.hairline, lineWidth: 1)
            )
    }
}
