import AppKit
import SwiftUI
import OffbeatCore

final class OffbeatAppDelegate: NSObject, NSApplicationDelegate {
    func applicationWillTerminate(_ notification: Notification) {
        OffbeatCLI.terminateActiveProcesses()
    }
}

@main
struct OffbeatApp: App {
    @NSApplicationDelegateAdaptor(OffbeatAppDelegate.self) private var appDelegate
    @State private var store = AppStore()

    var body: some Scene {
        WindowGroup("Offbeat", id: "main") {
            MainWindowView(store: store)
                .preferredColorScheme(store.themePreference.colorScheme)
                .frame(minWidth: 920, minHeight: 620)
                .task {
                    await store.start()
                }
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 1160, height: 780)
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
                .preferredColorScheme(store.themePreference.colorScheme)
        } label: {
            MenuBarLabel(store: store)
        }
        .menuBarExtraStyle(.window)

        Settings {
            SettingsView(store: store)
                .preferredColorScheme(store.themePreference.colorScheme)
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
