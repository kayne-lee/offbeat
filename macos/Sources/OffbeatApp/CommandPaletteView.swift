import AppKit
import SwiftUI
import OffbeatCore

struct CommandPaletteView: View {
    @Bindable var store: AppStore
    let onDismiss: () -> Void
    let onOpenSettings: () -> Void

    @State private var query: String = ""
    @State private var selectedIndex: Int = 0
    @State private var keyMonitor: Any?
    @FocusState private var searchFocused: Bool
    @Environment(\.colorScheme) private var colorScheme

    private struct PaletteCommand: Identifiable {
        let id: String
        let title: String
        let subtitle: String?
        let symbol: String
        let shortcut: String?
        let keywords: String
        let isEnabled: Bool
        let action: () -> Void
    }

    private var allCommands: [PaletteCommand] {
        var items: [PaletteCommand] = AppSection.allCases.map { section in
            PaletteCommand(
                id: "section.\(section.rawValue)",
                title: "Go to \(section.rawValue)",
                subtitle: store.selectedSection == section ? "Current view" : nil,
                symbol: section.symbol,
                shortcut: "⌘\(section.shortcutDigit)",
                keywords: "jump navigate tab view \(section.rawValue.lowercased())",
                isEnabled: true,
                action: { store.selectedSection = section }
            )
        }

        items.append(contentsOf: [
            PaletteCommand(
                id: "day.previous",
                title: "Previous Day",
                subtitle: store.canStepBackward ? "Step backward one day" : "Already at earliest day",
                symbol: "chevron.left",
                shortcut: "⌘[",
                keywords: "step back earlier yesterday date history",
                isEnabled: store.canStepBackward,
                action: { store.stepDay(-1) }
            ),
            PaletteCommand(
                id: "day.next",
                title: "Next Day",
                subtitle: store.canStepForward ? "Step forward one day" : "Already at latest day",
                symbol: "chevron.right",
                shortcut: "⌘]",
                keywords: "step forward tomorrow newer date",
                isEnabled: store.canStepForward,
                action: { store.stepDay(1) }
            ),
            PaletteCommand(
                id: "strap.sync",
                title: store.demoMode ? "Inspect Strap & Data" : "Sync Strap Now",
                subtitle: store.demoMode ? "Demo Mode active — opens Strap & Data" : (store.isSyncing ? "Sync in progress…" : "Download new records over Bluetooth"),
                symbol: "arrow.triangle.2.circlepath",
                shortcut: "⌘⇧S",
                keywords: "bluetooth download whoop sync strap",
                isEnabled: store.demoMode || !store.isSyncing,
                action: {
                    if store.demoMode {
                        store.selectedSection = .strap
                    } else {
                        Task { await store.syncNow() }
                    }
                }
            ),
            PaletteCommand(
                id: "data.refresh",
                title: "Refresh Data",
                subtitle: "Reload local SQLite metrics & status",
                symbol: "arrow.clockwise",
                shortcut: "⌘R",
                keywords: "reload database sqlite refresh",
                isEnabled: !store.isLoading,
                action: { Task { await store.refresh() } }
            ),
            PaletteCommand(
                id: "theme.cycle",
                title: "Cycle Theme",
                subtitle: "\(store.themePreference.label) → \(store.themePreference.next.label)",
                symbol: store.themePreference.symbol,
                shortcut: nil,
                keywords: "appearance dark light auto system theme",
                isEnabled: true,
                action: { store.cycleTheme() }
            ),
            PaletteCommand(
                id: "demo.toggle",
                title: store.demoMode ? "Turn Off Demo Mode" : "Turn On Demo Mode",
                subtitle: store.demoMode ? "Switch back to your local Offbeat database" : "Preview with synthetic 90-day data",
                symbol: "sparkles",
                shortcut: nil,
                keywords: "synthetic preview sample mock demo mode",
                isEnabled: true,
                action: { store.demoMode.toggle() }
            ),
            PaletteCommand(
                id: "app.settings",
                title: "Open Settings…",
                subtitle: "CLI path, database, auto-sync, menu bar & hotkey",
                symbol: "gearshape",
                shortcut: "⌘,",
                keywords: "preferences config options settings",
                isEnabled: true,
                action: { onOpenSettings() }
            )
        ])

        return items
    }

    private var filteredCommands: [PaletteCommand] {
        let trimmed = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !trimmed.isEmpty else { return allCommands }
        let terms = trimmed.split(separator: " ").map(String.init)
        return allCommands.filter { cmd in
            let haystack = "\(cmd.title) \(cmd.subtitle ?? "") \(cmd.keywords)".lowercased()
            return terms.allSatisfy { haystack.contains($0) }
        }
    }

    var body: some View {
        ZStack(alignment: .top) {
            Color.black.opacity(colorScheme == .dark ? 0.48 : 0.22)
                .ignoresSafeArea()
                .onTapGesture { onDismiss() }
                .accessibilityHidden(true)

            VStack(spacing: 0) {
                // Search field
                HStack(spacing: 10) {
                    Image(systemName: "magnifyingglass")
                        .font(.system(size: 14, weight: .medium))
                        .foregroundStyle(OffbeatTheme.muted)
                        .accessibilityHidden(true)

                    TextField("Type a command…", text: $query)
                        .textFieldStyle(.plain)
                        .font(.system(size: 15))
                        .foregroundStyle(OffbeatTheme.fg)
                        .focused($searchFocused)
                        .accessibilityLabel("Search commands")
                        .onSubmit { executeSelected() }

                    if !query.isEmpty {
                        Button {
                            query = ""
                        } label: {
                            Image(systemName: "xmark.circle.fill")
                                .font(.system(size: 13))
                                .foregroundStyle(OffbeatTheme.muted)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Clear search")
                    }

                    Text("ESC")
                        .font(.system(size: 10, weight: .medium, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2.5)
                        .background(RoundedRectangle(cornerRadius: 5, style: .continuous).fill(OffbeatTheme.surface2))
                        .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).strokeBorder(OffbeatTheme.hairline, lineWidth: 1))
                        .accessibilityHidden(true)
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 13)

                Rectangle()
                    .fill(OffbeatTheme.border)
                    .frame(height: 1)

                // Results list
                let commands = filteredCommands
                if commands.isEmpty {
                    Text("No matching commands")
                        .font(.system(size: 13.5))
                        .foregroundStyle(OffbeatTheme.muted)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 28)
                } else {
                    ScrollViewReader { proxy in
                        ScrollView {
                            LazyVStack(spacing: 2) {
                                ForEach(Array(commands.enumerated()), id: \.element.id) { index, cmd in
                                    commandRow(cmd, isSelected: index == selectedIndex)
                                        .id(cmd.id)
                                        .onTapGesture {
                                            execute(cmd)
                                        }
                                }
                            }
                            .padding(8)
                        }
                        .frame(maxHeight: 340)
                        .onChange(of: selectedIndex) { _, newIdx in
                            guard commands.indices.contains(newIdx) else { return }
                            withAnimation(.easeOut(duration: 0.1)) {
                                proxy.scrollTo(commands[newIdx].id, anchor: .center)
                            }
                        }
                    }
                }
            }
            .frame(width: 520)
            .background(OffbeatTheme.surface)
            .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .strokeBorder(OffbeatTheme.border, lineWidth: 1)
            )
            .shadow(color: Color.black.opacity(colorScheme == .dark ? 0.52 : 0.18), radius: 32, y: 14)
            .padding(.top, 84)
            .accessibilityElement(children: .contain)
            .accessibilityAddTraits(.isModal)
            .accessibilityLabel("Command Palette")
        }
        .onAppear {
            selectedIndex = 0
            searchFocused = true
            installKeyMonitor()
        }
        .onDisappear {
            removeKeyMonitor()
        }
        .onChange(of: query) { _, _ in
            selectedIndex = 0
        }
        .onExitCommand {
            onDismiss()
        }
    }

    private func installKeyMonitor() {
        removeKeyMonitor()
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            guard event.modifierFlags.intersection([.command, .option, .control]).isEmpty else {
                return event
            }
            switch event.keyCode {
            case 126: // Up arrow
                moveSelection(-1)
                return nil
            case 125: // Down arrow
                moveSelection(1)
                return nil
            case 53: // Escape
                onDismiss()
                return nil
            default:
                return event
            }
        }
    }

    private func removeKeyMonitor() {
        if let monitor = keyMonitor {
            NSEvent.removeMonitor(monitor)
            keyMonitor = nil
        }
    }

    private func commandRow(_ cmd: PaletteCommand, isSelected: Bool) -> some View {
        HStack(spacing: 11) {
            Image(systemName: cmd.symbol)
                .font(.system(size: 13.5, weight: .medium))
                .foregroundStyle(isSelected ? OffbeatTheme.accent : OffbeatTheme.muted)
                .frame(width: 22)
                .accessibilityHidden(true)

            VStack(alignment: .leading, spacing: 1) {
                Text(cmd.title)
                    .font(.system(size: 13.5, weight: .medium))
                    .foregroundStyle(cmd.isEnabled ? OffbeatTheme.fg : OffbeatTheme.muted)
                if let subtitle = cmd.subtitle {
                    Text(subtitle)
                        .font(.system(size: 11.5))
                        .foregroundStyle(OffbeatTheme.muted)
                        .lineLimit(1)
                }
            }

            Spacer(minLength: 8)

            if let shortcut = cmd.shortcut {
                Text(shortcut)
                    .font(.system(size: 11, weight: .medium, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2.5)
                    .background(RoundedRectangle(cornerRadius: 5, style: .continuous).fill(OffbeatTheme.surface2))
                    .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).strokeBorder(OffbeatTheme.hairline, lineWidth: 1))
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .background(
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .fill(isSelected ? OffbeatTheme.accentSoft : Color.clear)
        )
        .contentShape(RoundedRectangle(cornerRadius: 9, style: .continuous))
        .opacity(cmd.isEnabled ? 1.0 : 0.5)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(cmd.subtitle.map { "\(cmd.title), \($0)" } ?? cmd.title)
        .accessibilityAddTraits(isSelected ? [.isButton, .isSelected] : .isButton)
    }

    private func moveSelection(_ delta: Int) {
        let count = filteredCommands.count
        guard count > 0 else { return }
        selectedIndex = (selectedIndex + delta + count) % count
    }

    private func executeSelected() {
        let commands = filteredCommands
        guard commands.indices.contains(selectedIndex) else { return }
        execute(commands[selectedIndex])
    }

    private func execute(_ cmd: PaletteCommand) {
        guard cmd.isEnabled else { return }
        onDismiss()
        cmd.action()
    }
}
