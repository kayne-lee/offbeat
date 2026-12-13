import SwiftUI
import OffbeatCore

struct MainWindowView: View {
    @Bindable var store: AppStore
    @State private var hoveredTab: AppSection?

    var body: some View {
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
        .background(WindowDragAccessor())
    }

    // MARK: - Sticky Top Header (matches Header.tsx)

    private var topHeaderBar: some View {
        VStack(spacing: 0) {
            ZStack {
                HStack(spacing: 0) {
                    // Left: Brand wordmark + badge (clears macOS traffic lights)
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

                    Spacer(minLength: 16)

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
                        .help("Theme: \(store.themePreference.label) (click for \(store.themePreference.next.label))")

                        syncPillCTA
                    }
                }

                // Center: 5 horizontal text tabs with crisp 2pt accent underline
                HStack(spacing: 26) {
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
                            }
                            .fixedSize(horizontal: true, vertical: false)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .onHover { hovering in
                            hoveredTab = hovering ? section : (hoveredTab == section ? nil : hoveredTab)
                        }
                    }
                }
            }
            .padding(.leading, 80)
            .padding(.trailing, 24)
            .frame(height: 56)
            .background(OffbeatTheme.glass)
            .background(.ultraThinMaterial)

            Rectangle()
                .fill(OffbeatTheme.hairline)
                .frame(height: 1)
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
        .disabled(!store.demoMode && store.isSyncing)
        .opacity(!store.demoMode && store.isSyncing ? 0.65 : 1.0)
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
}
