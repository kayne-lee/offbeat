import SwiftUI
import OffbeatCore

struct StrapSyncView: View {
    @Bindable var store: AppStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                strapStatusCard
                databaseCard
                demoCard
            }
            .padding(24)
        }
    }

    private var strapStatusCard: some View {
        SurfaceCard {
            VStack(alignment: .leading, spacing: 14) {
                HStack {
                    Label("WHOOP Strap", systemImage: "wave.3.right.circle.fill")
                        .font(.headline)
                    Spacer()
                    if store.isSyncing {
                        HStack(spacing: 6) {
                            ProgressView()
                                .controlSize(.small)
                            Text("Syncing…")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                }

                let strap = store.status?.strap
                let cols = [GridItem(.adaptive(minimum: 150, maximum: 220), spacing: 12)]
                LazyVGrid(columns: cols, spacing: 12) {
                    infoCell("Device", strap?.name ?? (store.demoMode ? "WHOOP 5.0 (Demo)" : "Not checked"))
                    infoCell("Battery", strap?.batteryPct.map { "\(Int($0.rounded()))%" } ?? "–")
                    infoCell("Firmware", strap?.firmware ?? "–")
                    infoCell("Unsynced", strap?.unsyncedHours.map { String(format: "%.1f h", $0) } ?? "–")
                }

                if let msg = store.lastSyncMessage {
                    Text(msg)
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }

                if let err = store.lastError {
                    Text(err)
                        .font(.callout)
                        .foregroundStyle(OffbeatTheme.red)
                }

                HStack(spacing: 10) {
                    Button {
                        Task { await store.syncNow() }
                    } label: {
                        Label(store.isSyncing ? "Syncing…" : "Sync Now", systemImage: "arrow.triangle.2.circlepath")
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(store.isSyncing)

                    Button {
                        Task { await store.checkStrapOnline() }
                    } label: {
                        Label("Check Strap", systemImage: "dot.radiowaves.left.and.right")
                    }
                    .buttonStyle(.bordered)
                    .disabled(store.isLoading || store.isSyncing)
                }
            }
        }
    }

    private var databaseCard: some View {
        SurfaceCard {
            VStack(alignment: .leading, spacing: 10) {
                Label("Local Database", systemImage: "externaldrive.fill")
                    .font(.headline)

                let db = store.status?.database
                LabeledContent("Path", value: db?.path ?? OffbeatCLI.defaultDatabasePath())
                    .font(.subheadline)
                LabeledContent("Last Sync", value: db?.lastSync ?? "Never")
                    .font(.subheadline)
                if let counts = db?.counts {
                    LabeledContent("Biometric Records", value: Formatters.integer(counts.biometricRecords))
                        .font(.subheadline)
                    LabeledContent("Completed Syncs", value: Formatters.integer(counts.syncs))
                        .font(.subheadline)
                }
            }
        }
    }

    private var demoCard: some View {
        SurfaceCard {
            HStack {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Demo Mode")
                        .font(.headline)
                    Text("Use realistic synthetic 90-day data without connecting a strap.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Toggle("Demo Mode", isOn: $store.demoMode)
                    .labelsHidden()
                    .toggleStyle(.switch)
            }
        }
    }

    private func infoCell(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(.caption)
                .foregroundStyle(.secondary)
            Text(value)
                .font(.subheadline.weight(.semibold).monospacedDigit())
                .lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(Color.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
    }
}
