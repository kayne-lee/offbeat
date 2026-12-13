import SwiftUI
import OffbeatCore

struct SettingsView: View {
    @Bindable var store: AppStore

    var body: some View {
        Form {
            Section("CLI & Database") {
                TextField(
                    "Offbeat CLI path (auto-detected if empty)",
                    text: $store.cliPathOverride,
                    prompt: Text(store.resolvedCLIPath ?? "/opt/homebrew/bin/offbeat")
                )
                TextField(
                    "Database path (default if empty)",
                    text: $store.dbPathOverride,
                    prompt: Text(OffbeatCLI.defaultDatabasePath())
                )
                HStack {
                    Text("Detected CLI:")
                        .foregroundStyle(.secondary)
                    Spacer()
                    Text(store.resolvedCLIPath ?? "Not found (using Demo Mode)")
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
            }

            Section("Sync & Startup") {
                Picker("Background Auto-Sync", selection: $store.autoSyncInterval) {
                    ForEach(AutoSyncInterval.allCases) { interval in
                        Text(interval.label).tag(interval)
                    }
                }

                Toggle("Launch at Login", isOn: Binding(
                    get: { store.launchAtLoginEnabled },
                    set: { store.setLaunchAtLogin($0) }
                ))
            }

            Section("Preview") {
                Toggle("Demo Mode (synthetic 90-day data)", isOn: $store.demoMode)
            }
        }
        .formStyle(.grouped)
        .frame(width: 480, height: 320)
    }
}
