import AppKit
import SwiftUI
import OffbeatCore

struct SettingsView: View {
    @Bindable var store: AppStore
    @AppStorage(OffbeatAppStorageKey.showMenuBarRecovery) private var showMenuBarRecovery = true
    @AppStorage(OffbeatAppStorageKey.globalHotkeyEnabled) private var globalHotkeyEnabled = false

    var body: some View {
        Form {
            Section("Appearance & Menu Bar") {
                Picker("Theme", selection: $store.themePreference) {
                    ForEach(ThemePreference.allCases) { pref in
                        Text(pref.label).tag(pref)
                    }
                }
                .pickerStyle(.segmented)

                Toggle("Show Recovery % in Menu Bar", isOn: $showMenuBarRecovery)
            }

            Section("CLI & Database") {
                HStack(spacing: 8) {
                    TextField(
                        "Offbeat CLI path",
                        text: $store.cliPathOverride,
                        prompt: Text(store.resolvedCLIPath ?? "/opt/homebrew/bin/offbeat")
                    )
                    .onSubmit { Task { await store.refresh() } }

                    Button("Browse…") {
                        browseForFile(
                            title: "Select Offbeat CLI Executable",
                            initialPath: store.cliPathOverride.isEmpty ? store.resolvedCLIPath : store.cliPathOverride
                        ) { path in
                            store.cliPathOverride = path
                            Task { await store.refresh() }
                        }
                    }
                    .controlSize(.small)
                    .accessibilityLabel("Browse for Offbeat CLI path")
                }

                HStack(spacing: 8) {
                    TextField(
                        "Database path",
                        text: $store.dbPathOverride,
                        prompt: Text(OffbeatCLI.defaultDatabasePath())
                    )
                    .onSubmit { Task { await store.refresh() } }

                    Button("Browse…") {
                        browseForFile(
                            title: "Select Offbeat SQLite Database",
                            initialPath: store.dbPathOverride.isEmpty ? OffbeatCLI.defaultDatabasePath() : store.dbPathOverride
                        ) { path in
                            store.dbPathOverride = path
                            Task { await store.refresh() }
                        }
                    }
                    .controlSize(.small)
                    .accessibilityLabel("Browse for Offbeat database path")
                }

                HStack {
                    Text("Detected CLI:")
                        .foregroundStyle(.secondary)
                    Spacer()
                    Text(store.resolvedCLIPath ?? "Not found (using Demo Mode)")
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Button("Reload") {
                        Task { await store.refresh() }
                    }
                    .controlSize(.small)
                    .disabled(store.isLoading)
                }
            }

            Section("Sync, Notifications & Shortcuts") {
                Picker("Background Auto-Sync", selection: $store.autoSyncInterval) {
                    ForEach(AutoSyncInterval.allCases) { interval in
                        Text(interval.label).tag(interval)
                    }
                }

                Toggle("Notifications (morning readiness & sync alerts)", isOn: $store.notificationsEnabled)

                Toggle("Launch at Login", isOn: Binding(
                    get: { store.launchAtLoginEnabled },
                    set: { store.setLaunchAtLogin($0) }
                ))

                Toggle("Global Hotkey (⌥⇧O) to Open Offbeat", isOn: $globalHotkeyEnabled)
                    .onChange(of: globalHotkeyEnabled) { _, enabled in
                        GlobalHotkeyManager.shared.setEnabled(enabled)
                    }
            }

            Section("Preview") {
                Toggle("Demo Mode (synthetic 90-day data)", isOn: $store.demoMode)
            }
        }
        .formStyle(.grouped)
        .frame(width: 500, height: 470)
    }

    private func browseForFile(title: String, initialPath: String?, onSelect: (String) -> Void) {
        let panel = NSOpenPanel()
        panel.title = title
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.showsHiddenFiles = true
        if let initialPath, !initialPath.isEmpty {
            let expanded = (initialPath as NSString).expandingTildeInPath
            let url = URL(fileURLWithPath: expanded)
            panel.directoryURL = url.deletingLastPathComponent()
        }
        if panel.runModal() == .OK, let selected = panel.url {
            onSelect(selected.path)
        }
    }
}
