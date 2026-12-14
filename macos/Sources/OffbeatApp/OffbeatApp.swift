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
    private weak var mainWindow: NSWindow?
    private var aboutWindow: NSWindow?
    private var observersInstalled = false
    private var observers: [NSObjectProtocol] = []
    var onPolicyChange: (() -> Void)?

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
        if let existing = NSApp.windows.first(where: { isMainDashboardWindow($0) }) ?? mainWindow {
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
        if isMainDashboardWindow(window) {
            window.isReleasedWhenClosed = false
            mainWindow = window
        }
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
                self.onPolicyChange?()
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

/// Native AppKit menu bar status item + popover controller.
/// Uses `NSStatusBar.system` directly instead of SwiftUI `MenuBarExtra` so the menu bar icon appears
/// reliably in both unbundled `swift run Offbeat` launches (no `CFBundleIdentifier`) and packaged `.app` bundles.
@MainActor
final class StatusBarController: NSObject {
    private var statusItem: NSStatusItem?
    private let popover = NSPopover()
    private var defaultsObserver: NSObjectProtocol?
    private weak var store: AppStore?
    private let templateIcon: NSImage = OffbeatMark.makeMenuBarTemplateImage()
    private var isStopped = false

    func install(store: AppStore) {
        self.store = store
        isStopped = false

        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.autosaveName = "dev.getoffbeat.Offbeat.statusItem"
        item.isVisible = true
        if let button = item.button {
            button.imagePosition = .imageLeading
            button.image = templateIcon
            button.target = self
            button.action = #selector(togglePopover(_:))
            button.toolTip = "Offbeat"
        }
        statusItem = item

        let root = MenuBarPopoverRoot(store: store) { [weak self] in
            self?.closePopover()
        }
        let hosting = NSHostingController(rootView: root)
        hosting.sizingOptions = [.preferredContentSize]
        popover.contentViewController = hosting
        popover.contentSize = NSSize(width: 312, height: 340)
        popover.behavior = .transient
        popover.animates = true

        defaultsObserver = NotificationCenter.default.addObserver(
            forName: UserDefaults.didChangeNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor [weak self] in
                self?.updateButton()
            }
        }

        observeStore()
    }

    func remove() {
        isStopped = true
        closePopover()
        if let defaultsObserver {
            NotificationCenter.default.removeObserver(defaultsObserver)
            self.defaultsObserver = nil
        }
        if let statusItem {
            NSStatusBar.system.removeStatusItem(statusItem)
            self.statusItem = nil
        }
    }

    func closePopover() {
        if popover.isShown {
            popover.performClose(nil)
        }
    }

    func ensureVisible() {
        statusItem?.isVisible = true
        updateButton()
    }

    @objc private func togglePopover(_ sender: Any?) {
        guard let button = statusItem?.button else { return }
        if popover.isShown {
            popover.performClose(sender)
        } else {
            updateButton()
            if let store, !store.isLoading && store.lastRefreshed == nil {
                Task { @MainActor in
                    await store.refresh(autoFallbackToDemo: true)
                }
            }
            if let hosting = popover.contentViewController {
                hosting.view.layoutSubtreeIfNeeded()
                let fit = hosting.view.fittingSize
                if fit.width > 0 && fit.height > 0 {
                    popover.contentSize = NSSize(width: max(312, fit.width), height: fit.height)
                }
            }
            NSApp.activate(ignoringOtherApps: true)
            popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
            popover.contentViewController?.view.window?.makeKey()
        }
    }

    private func observeStore() {
        guard !isStopped, let store else { return }
        withObservationTracking {
            _ = store.isSyncing
            _ = store.isLoading
            _ = store.latestDay?.recovery
            _ = store.themePreference
        } onChange: { [weak self] in
            Task { @MainActor [weak self] in
                self?.observeStore()
            }
        }
        updateButton()
    }

    private func updateButton() {
        guard let button = statusItem?.button, let store else { return }
        statusItem?.isVisible = true
        let showRecovery: Bool
        if UserDefaults.standard.object(forKey: OffbeatAppStorageKey.showMenuBarRecovery) == nil {
            showRecovery = true
        } else {
            showRecovery = UserDefaults.standard.bool(forKey: OffbeatAppStorageKey.showMenuBarRecovery)
        }

        let isBusy = store.isSyncing || store.isLoading
        if isBusy {
            let syncImg = NSImage(
                systemSymbolName: "arrow.triangle.2.circlepath",
                accessibilityDescription: store.isSyncing ? "Offbeat syncing strap" : "Offbeat loading"
            )
            syncImg?.isTemplate = true
            button.image = syncImg ?? templateIcon
        } else {
            button.image = templateIcon
        }

        if showRecovery, let recovery = store.latestDay?.recovery {
            let pct = Int(recovery.rounded())
            button.title = store.isSyncing ? " …" : " \(pct)%"
            button.font = .monospacedDigitSystemFont(ofSize: 12, weight: .medium)
            button.toolTip = store.isSyncing ? "Offbeat — syncing strap" : "Offbeat — \(pct)% recovery"
            button.setAccessibilityLabel(store.isSyncing ? "Offbeat, syncing strap" : "Offbeat, \(pct) percent recovery")
        } else if isBusy {
            button.title = " …"
            button.font = .monospacedDigitSystemFont(ofSize: 12, weight: .medium)
            button.toolTip = store.isSyncing ? "Offbeat — syncing strap" : "Offbeat — loading"
            button.setAccessibilityLabel(store.isSyncing ? "Offbeat, syncing strap" : "Offbeat, loading")
        } else {
            button.title = ""
            button.toolTip = "Offbeat"
            button.setAccessibilityLabel("Offbeat")
        }

        switch store.themePreference {
        case .system: popover.appearance = nil
        case .light: popover.appearance = NSAppearance(named: .aqua)
        case .dark: popover.appearance = NSAppearance(named: .darkAqua)
        }
    }
}

private struct MenuBarPopoverRoot: View {
    @Bindable var store: AppStore
    let onDismiss: () -> Void

    var body: some View {
        MenuBarView(store: store, onDismiss: onDismiss)
            .preferredColorScheme(store.themePreference.colorScheme)
    }
}

@MainActor
final class OffbeatAppDelegate: NSObject, NSApplicationDelegate {
    let store = AppStore()
    let uiState = AppUIState()
    private let statusBar = StatusBarController()

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Ensure unbundled `swift run Offbeat` launches get a full macOS menu bar, Dock icon, and status item.
        if Bundle.main.bundleURL.pathExtension != "app" {
            NSApp.setActivationPolicy(.regular)
            NSApp.applicationIconImage = OffbeatMark.makeAppIconImage()
            NSApp.activate(ignoringOtherApps: true)
        } else if NSApp.applicationIconImage == nil {
            NSApp.applicationIconImage = OffbeatMark.makeAppIconImage()
        }
        statusBar.install(store: store)
        AppWindowController.shared.onPolicyChange = { [weak self] in
            self?.statusBar.ensureVisible()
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

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        false
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            AppWindowController.shared.openMainWindow()
        }
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        statusBar.remove()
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

        Settings {
            SettingsView(store: store)
                .preferredColorScheme(store.themePreference.colorScheme)
        }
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
