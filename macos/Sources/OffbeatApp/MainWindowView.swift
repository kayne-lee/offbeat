import SwiftUI
import OffbeatCore

struct MainWindowView: View {
    @Bindable var store: AppStore
    var uiState: AppUIState = AppUIState()

    @Environment(\.openWindow) private var openWindow
    @Environment(\.openSettings) private var openSettings

    @State private var hoveredTab: AppSection?
    @State private var isFullScreen: Bool = false

    var body: some View {
        ZStack {
            VStack(spacing: 0) {
                topHeaderBar

                Group {
                    switch store.selectedSection {
                    case .today:
                        TodayView(store: store)
                    case .trends:
                        TrendsView(store: store)
                    case .life:
                        LifeView(store: store)
                    case .nights:
                        NightsView(store: store)
                    case .strap:
                        StrapSyncView(store: store)
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            .background(OffbeatTheme.bg.ignoresSafeArea())

            if uiState.isCommandPalettePresented {
                CommandPaletteView(
                    store: store,
                    onDismiss: {
                        withAnimation(.easeOut(duration: 0.14)) {
                            uiState.isCommandPalettePresented = false
                        }
                    },
                    onOpenSettings: {
                        AppWindowController.shared.openSettingsWindow(using: openSettings)
                    }
                )
                .transition(.opacity.combined(with: .scale(scale: 0.98)))
                .zIndex(10)
            }
        }
        .animation(.easeOut(duration: 0.14), value: uiState.isCommandPalettePresented)
        .onAppear {
            AppWindowController.shared.register(openWindow: openWindow)
            AppWindowController.shared.register(openSettings: openSettings)
        }
    }

    // MARK: - Sticky Responsive Top Header (matches Header.tsx)

    private var topHeaderBar: some View {
        VStack(spacing: 0) {
            GeometryReader { geo in
                let isCompact = geo.size.width < 1040
                HStack(spacing: 0) {
                    // Left: Brand wordmark + badge (clears traffic lights when not in Full Screen)
                    Button {
                        store.selectedSection = .today
                    } label: {
                        HStack(spacing: 8) {
                            OffbeatMark(size: 22)
                            Text("Offbeat")
                                .font(.system(size: 19, weight: .medium))
                                .tracking(-0.5)
                                .foregroundStyle(OffbeatTheme.fg)
                            if store.demoMode {
                                Text("DEMO")
                                    .font(.system(size: 10, weight: .semibold, design: .monospaced))
                                    .tracking(0.4)
                                    .foregroundStyle(OffbeatTheme.accent)
                                    .padding(.horizontal, 7)
                                    .padding(.vertical, 2.5)
                                    .background(Capsule().fill(OffbeatTheme.accentSoft))
                            }
                        }
                    }
                    .buttonStyle(.plain)
                    .offbeatFocusRing(RoundedRectangle(cornerRadius: 8, style: .continuous))
                    .accessibilityLabel(store.demoMode ? "Offbeat, Demo Mode" : "Offbeat")
                    .accessibilityHint("Go to Today view")
                    .fixedSize(horizontal: true, vertical: false)

                    Spacer(minLength: 12)

                    // Center: 5 horizontal text tabs (never collides with right pill at minWidth 920)
                    HStack(spacing: isCompact ? 16 : 24) {
                        ForEach(AppSection.allCases) { section in
                            let isActive = store.selectedSection == section
                            let isHovered = hoveredTab == section
                            Button {
                                store.selectedSection = section
                            } label: {
                                VStack(spacing: 4) {
                                    Text(section.rawValue)
                                        .font(.system(size: 14.5, weight: isActive ? .medium : .regular))
                                        .tracking(-0.15)
                                        .foregroundStyle(isActive || isHovered ? OffbeatTheme.fg : OffbeatTheme.body)
                                    Capsule()
                                        .fill(isActive ? OffbeatTheme.accent : Color.clear)
                                        .frame(height: 2)
                                        .accessibilityHidden(true)
                                }
                                .fixedSize(horizontal: true, vertical: false)
                                .padding(.horizontal, 2)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .offbeatFocusRing(RoundedRectangle(cornerRadius: 6, style: .continuous))
                            .accessibilityLabel(section.rawValue)
                            .accessibilityAddTraits(isActive ? .isSelected : [])
                            .accessibilityHint("Switch to \(section.rawValue) view")
                            .onHover { hovering in
                                hoveredTab = hovering ? section : (hoveredTab == section ? nil : hoveredTab)
                            }
                        }
                    }
                    .layoutPriority(1)

                    Spacer(minLength: 12)

                    // Right: Theme toggle + Sync pill CTA
                    HStack(spacing: 8) {
                        Button {
                            store.cycleTheme()
                        } label: {
                            Image(systemName: store.themePreference.symbol)
                                .font(.system(size: 13.5, weight: .medium))
                                .foregroundStyle(OffbeatTheme.fg)
                                .frame(width: 32, height: 32)
                                .background(Circle().fill(OffbeatTheme.surface2))
                                .overlay(Circle().strokeBorder(OffbeatTheme.border, lineWidth: 1))
                        }
                        .buttonStyle(.plain)
                        .offbeatFocusRing(Circle())
                        .accessibilityLabel("Theme: \(store.themePreference.label)")
                        .accessibilityHint("Switch to \(store.themePreference.next.label) theme")
                        .help("Theme: \(store.themePreference.label) (click for \(store.themePreference.next.label))")

                        syncPillCTA
                    }
                    .fixedSize(horizontal: true, vertical: false)
                }
                .padding(.leading, isFullScreen ? 24 : 80)
                .padding(.trailing, 24)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .animation(.easeInOut(duration: 0.2), value: isFullScreen)
            }
            .frame(height: 56)
            .background(
                HeaderWindowDragView { fullScreen in
                    if isFullScreen != fullScreen {
                        isFullScreen = fullScreen
                    }
                }
            )
            .background(OffbeatTheme.glass)
            .background(.ultraThinMaterial)

            Rectangle()
                .fill(OffbeatTheme.hairline)
                .frame(height: 1)
                .accessibilityHidden(true)
        }
    }

    private var syncPillCTA: some View {
        Button {
            if store.demoMode {
                store.selectedSection = .strap
            } else {
                Task { await store.syncNow() }
            }
        } label: {
            HStack(spacing: 8) {
                Circle()
                    .fill(syncDotColor)
                    .frame(width: 7, height: 7)
                    .accessibilityHidden(true)
                Text(syncLabel)
                    .font(.system(size: 13.5, weight: .medium))
                    .tracking(-0.1)
            }
            .foregroundStyle(OffbeatTheme.pillFg)
            .padding(.horizontal, 15)
            .padding(.vertical, 8)
            .background(Capsule().fill(OffbeatTheme.pillBg))
        }
        .buttonStyle(.plain)
        .offbeatFocusRing(Capsule())
        .disabled(!store.demoMode && store.isSyncing)
        .opacity(!store.demoMode && store.isSyncing ? 0.65 : 1.0)
        .accessibilityLabel(syncAccessibilityLabel)
        .help(store.demoMode ? "Inspect strap & local data settings" : "Sync WHOOP strap (⌘⇧S)")
    }

    private var syncDotColor: Color {
        if store.demoMode { return OffbeatTheme.muted }
        if store.isSyncing { return OffbeatTheme.accent }
        if store.lastError != nil { return OffbeatTheme.red }
        if let unsynced = store.status?.strap?.unsyncedHours, unsynced >= 1 { return OffbeatTheme.yellow }
        if store.status?.database?.lastSync != nil { return OffbeatTheme.green }
        return OffbeatTheme.yellow
    }

    private var syncLabel: String {
        if store.demoMode { return "Demo · Try strap" }
        if store.isSyncing { return "Syncing…" }
        if store.lastError != nil { return "Retry sync" }
        if let unsynced = store.status?.strap?.unsyncedHours, unsynced >= 1 {
            return "Sync · ~\(Int(unsynced.rounded()))h"
        }
        return "Sync strap"
    }

    private var syncAccessibilityLabel: String {
        if store.demoMode { return "Demo mode, open Strap and Data" }
        if store.isSyncing { return "Syncing strap" }
        if store.lastError != nil { return "Retry strap sync" }
        if let unsynced = store.status?.strap?.unsyncedHours, unsynced >= 1 {
            return "Sync strap, about \(Int(unsynced.rounded())) hours unsynced"
        }
        return "Sync strap"
    }
}
