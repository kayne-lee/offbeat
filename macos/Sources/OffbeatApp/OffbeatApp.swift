import AppKit
import SwiftUI
import OffbeatCore

@main
struct OffbeatApp: App {
    @State private var store = AppStore()

    var body: some Scene {
        WindowGroup("Offbeat", id: "main") {
            MainWindowView(store: store)
                .frame(minWidth: 880, minHeight: 580)
                .task {
                    await store.start()
                }
        }
        .windowStyle(.automatic)
        .defaultSize(width: 1060, height: 700)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandMenu("Navigate") {
                ForEach(AppSection.allCases) { section in
                    Button(section.rawValue) {
                        store.selectedSection = section
                    }
                    .keyboardShortcut(KeyEquivalent(Character(section.shortcutDigit)), modifiers: .command)
                }
                Divider()
                Button("Refresh Data") {
                    Task { await store.refresh() }
                }
                .keyboardShortcut("r", modifiers: .command)

                Button("Sync Strap Now") {
                    Task { await store.syncNow() }
                }
                .keyboardShortcut("s", modifiers: [.command, .shift])
                .disabled(store.isSyncing)
            }
        }

        MenuBarExtra {
            MenuBarView(store: store)
        } label: {
            MenuBarLabel(store: store)
        }
        .menuBarExtraStyle(.window)

        Settings {
            SettingsView(store: store)
        }
    }
}

private struct MenuBarLabel: View {
    let store: AppStore

    var body: some View {
        HStack(spacing: 4) {
            Image(systemName: store.isSyncing ? "arrow.triangle.2.circlepath" : "waveform.path.ecg")
            if let recovery = store.latestDay?.recovery {
                Text("\(Int(recovery.rounded()))%")
                    .monospacedDigit()
            }
        }
    }
}
