import AppKit
import Observation
import SwiftUI
import OffbeatCore

enum OffbeatAppStorageKey {
    static let showMenuBarRecovery = "offbeat.showMenuBarRecovery"
    static let globalHotkeyEnabled = "offbeat.globalHotkeyEnabled"
}

@MainActor
@Observable
final class AppUIState {
    var isCommandPalettePresented: Bool = false

    func toggleCommandPalette() {
        isCommandPalettePresented.toggle()
    }
}

/// Manages single-window activation, quiet menu-bar `.accessory` background lifecycle, Settings, and custom About panel.
@MainActor
final class AppWindowController {
    static let shared = AppWindowController()

    private var openWindowAction: OpenWindowAction?
    private var openSettingsAction: OpenSettingsAction?
    private var aboutWindow: NSWindow?
    private var observersInstalled = false
    private var observers: [NSObjectProtocol] = []

    private init() {}

    func register(openWindow: OpenWindowAction) {
        self.openWindowAction = openWindow
    }

    func register(openSettings: OpenSettingsAction) {
        self.openSettingsAction = openSettings
    }

    func installWindowObservers() {
        guard !observersInstalled else { return }
        observersInstalled = true

        let center = NotificationCenter.default
        observers.append(
            center.addObserver(forName: NSWindow.willCloseNotification, object: nil, queue: .main) { note in
                guard let closing = note.object as? NSWindow else { return }
                Task { @MainActor in
                    AppWindowController.shared.handleWindowWillClose(closing)
                }
            }
        )
        observers.append(
            center.addObserver(forName: NSWindow.didBecomeMainNotification, object: nil, queue: .main) { note in
                guard let window = note.object as? NSWindow else { return }
                Task { @MainActor in
                    AppWindowController.shared.handleWindowDidFocus(window)
                }
            }
        )
    }

    func openMainWindow(using action: OpenWindowAction? = nil) {
        ensureRegularPolicy()
        if let action = action ?? openWindowAction {
            action(id: "main")
        }
        focusMainWindow()
        // Re-assert activation after MenuBarExtra popover dismissal so the window never lands behind other apps.
        DispatchQueue.main.async { [weak self] in
            self?.focusMainWindow()
        }
    }

    func openSettingsWindow(using action: OpenSettingsAction? = nil) {
        ensureRegularPolicy()
        if let action = action ?? openSettingsAction {
            action()
        } else {
            NSApp.sendAction(Selector(("showSettingsWindow:")), to: nil, from: nil)
        }
        focusSettingsWindow()
        DispatchQueue.main.async { [weak self] in
            self?.focusSettingsWindow()
        }
    }

    private func focusMainWindow() {
        NSApp.activate(ignoringOtherApps: true)
        if let existing = NSApp.windows.first(where: { isMainDashboardWindow($0) }) {
            if existing.isMiniaturized {
                existing.deminiaturize(nil)
            }
            existing.makeKeyAndOrderFront(nil)
        }
    }

    private func focusSettingsWindow() {
        NSApp.activate(ignoringOtherApps: true)
        if let settingsWin = NSApp.windows.first(where: { isSettingsWindow($0) }) {
            if settingsWin.isMiniaturized {
                settingsWin.deminiaturize(nil)
            }
            settingsWin.makeKeyAndOrderFront(nil)
        }
    }

    func showAboutPanel(store: AppStore) {
        ensureRegularPolicy()
        if let aboutWindow {
            aboutWindow.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            return
        }

        let host = NSHostingController(rootView: AboutOffbeatView(store: store))
        let window = NSWindow(contentViewController: host)
        window.title = "About Offbeat"
        window.styleMask = [.titled, .closable]
        window.isReleasedWhenClosed = false
        window.center()
        self.aboutWindow = window
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func handleWindowDidFocus(_ window: NSWindow) {
        guard isRegularAppWindow(window) else { return }
        ensureRegularPolicy()
    }

    private func handleWindowWillClose(_ closing: NSWindow) {
        guard isRegularAppWindow(closing) else { return }
        // Defer one runloop turn so SwiftUI/AppKit finishes ordering out the closing window.
        DispatchQueue.main.async {
            let hasOtherRegular = NSApp.windows.contains { win in
                win !== closing && (win.isVisible || win.isMiniaturized) && self.isRegularAppWindow(win)
            }
            if !hasOtherRegular, NSApp.activationPolicy() != .accessory {
                NSApp.setActivationPolicy(.accessory)
            }
        }
    }

    private func ensureRegularPolicy() {
        if NSApp.activationPolicy() != .regular {
            NSApp.setActivationPolicy(.regular)
        }
    }

    private func isRegularAppWindow(_ window: NSWindow) -> Bool {
        guard !(window is NSPanel), window.level == .normal, window.styleMask.contains(.titled) else {
            return false
        }
        return window.canBecomeMain || window.canBecomeKey
    }

    private func isMainDashboardWindow(_ window: NSWindow) -> Bool {
        guard isRegularAppWindow(window) else { return false }
        return window.identifier?.rawValue == "main" || window.title == "Offbeat"
    }

    private func isSettingsWindow(_ window: NSWindow) -> Bool {
        guard isRegularAppWindow(window) else { return false }
        let id = window.identifier?.rawValue.lowercased() ?? ""
        return id.contains("settings") || window.title.localizedCaseInsensitiveContains("settings")
    }
}

@MainActor
final class OffbeatAppDelegate: NSObject, NSApplicationDelegate {
    let store = AppStore()
    let uiState = AppUIState()

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Ensure unbundled `swift run Offbeat` launches get a full macOS menu bar, Dock icon, and MenuBarExtra.
        if Bundle.main.bundleURL.pathExtension != "app" {
            NSApp.setActivationPolicy(.regular)
            NSApp.applicationIconImage = OffbeatMark.makeAppIconImage()
            NSApp.activate(ignoringOtherApps: true)
        } else if NSApp.applicationIconImage == nil {
            NSApp.applicationIconImage = OffbeatMark.makeAppIconImage()
        }
        AppWindowController.shared.installWindowObservers()
        Task { @MainActor in
            await store.start()
        }
        let hotkeyEnabled = UserDefaults.standard.bool(forKey: OffbeatAppStorageKey.globalHotkeyEnabled)
        GlobalHotkeyManager.shared.configure(enabled: hotkeyEnabled) {
            AppWindowController.shared.openMainWindow()
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            AppWindowController.shared.openMainWindow()
        }
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        GlobalHotkeyManager.shared.unregister()
        OffbeatCLI.terminateActiveProcesses()
    }
}

@main
struct OffbeatApp: App {
    @NSApplicationDelegateAdaptor(OffbeatAppDelegate.self) private var appDelegate

    private var store: AppStore { appDelegate.store }
    private var uiState: AppUIState { appDelegate.uiState }

    var body: some Scene {
        Window("Offbeat", id: "main") {
            MainWindowView(store: store, uiState: uiState)
                .preferredColorScheme(store.themePreference.colorScheme)
                .frame(minWidth: 920, minHeight: 620)
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 1160, height: 780)
        .commands {
            CommandGroup(replacing: .appInfo) {
                Button("About Offbeat") {
                    AppWindowController.shared.showAboutPanel(store: store)
                }
            }
            CommandGroup(replacing: .newItem) {}
            CommandMenu("Navigate") {
                Button("Command Palette…") {
                    AppWindowController.shared.openMainWindow()
                    uiState.toggleCommandPalette()
                }
                .keyboardShortcut("k", modifiers: .command)

                Divider()

                ForEach(AppSection.allCases) { section in
                    Button(section.rawValue) {
                        store.selectedSection = section
                    }
                    .keyboardShortcut(KeyEquivalent(Character(section.shortcutDigit)), modifiers: .command)
                }

                Divider()

                Button("Previous Day") {
                    store.stepDay(-1)
                }
                .keyboardShortcut("[", modifiers: .command)
                .disabled(!store.canStepBackward)

                Button("Next Day") {
                    store.stepDay(1)
                }
                .keyboardShortcut("]", modifiers: .command)
                .disabled(!store.canStepForward)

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
    @AppStorage(OffbeatAppStorageKey.showMenuBarRecovery) private var showMenuBarRecovery = true
    private static let templateIcon: NSImage = OffbeatMark.makeMenuBarTemplateImage()

    var body: some View {
        HStack(spacing: 4) {
            if store.isSyncing {
                Image(systemName: "arrow.triangle.2.circlepath")
            } else {
                Image(nsImage: Self.templateIcon)
            }
            if showMenuBarRecovery, let recovery = store.latestDay?.recovery {
                Text("\(Int(recovery.rounded()))%")
                    .monospacedDigit()
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityLabel)
    }

    private var accessibilityLabel: String {
        if store.isSyncing {
            return "Offbeat, syncing strap"
        }
        if let recovery = store.latestDay?.recovery {
            return "Offbeat, \(Int(recovery.rounded())) percent recovery"
        }
        return "Offbeat"
    }
}

private struct AboutOffbeatView: View {
    let store: AppStore

    private var versionString: String {
        let short = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0.1.2"
        if let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String,
           !build.isEmpty,
           build != short {
            return "Version \(short) (\(build))"
        }
        return "Version \(short)"
    }

    var body: some View {
        VStack(spacing: 14) {
            OffbeatMark(size: 56)

            VStack(spacing: 4) {
                Text("Offbeat")
                    .font(.system(size: 22, weight: .semibold))
                    .tracking(-0.4)
                    .foregroundStyle(OffbeatTheme.fg)
                Text(versionString)
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
            }

            Text("Syncs your WHOOP 5.0 / MG strap directly to this Mac over Bluetooth into local SQLite. No account, no subscription, no cloud.")
                .font(.system(size: 13))
                .foregroundStyle(OffbeatTheme.body)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)

            Rectangle()
                .fill(OffbeatTheme.hairline)
                .frame(height: 1)

            HStack(spacing: 12) {
                Link("GitHub Repository", destination: URL(string: "https://github.com/kayne-lee/offbeat")!)
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(OffbeatTheme.accent)
                Text("·")
                    .foregroundStyle(OffbeatTheme.muted)
                    .accessibilityHidden(true)
                Text("MIT License · Local-only")
                    .font(.system(size: 12))
                    .foregroundStyle(OffbeatTheme.muted)
            }
        }
        .padding(26)
        .frame(width: 340)
        .background(OffbeatTheme.bg)
        .preferredColorScheme(store.themePreference.colorScheme)
    }
}
