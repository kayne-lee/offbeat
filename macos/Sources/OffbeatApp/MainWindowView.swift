import SwiftUI
import OffbeatCore

struct MainWindowView: View {
    @Bindable var store: AppStore

    var body: some View {
        NavigationSplitView {
            List(AppSection.allCases, selection: $store.selectedSection) { section in
                Label(section.rawValue, systemImage: section.symbol)
                    .tag(section)
            }
            .listStyle(.sidebar)
            .navigationSplitViewColumnWidth(min: 175, ideal: 195, max: 230)
            .safeAreaInset(edge: .bottom) {
                sidebarFooter
            }
        } detail: {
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
            .navigationTitle(store.selectedSection.rawValue)
            .toolbar {
                ToolbarItemGroup(placement: .primaryAction) {
                    if store.demoMode {
                        Text("Demo Mode")
                            .font(.caption.weight(.semibold))
                            .padding(.horizontal, 8)
                            .padding(.vertical, 3)
                            .background(Color.accentColor.opacity(0.15), in: Capsule())
                            .foregroundStyle(Color.accentColor)
                    }

                    Button {
                        Task { await store.refresh() }
                    } label: {
                        Label("Refresh", systemImage: "arrow.clockwise")
                    }
                    .help("Refresh data (⌘R)")
                    .disabled(store.isLoading)

                    Button {
                        Task { await store.syncNow() }
                    } label: {
                        if store.isSyncing {
                            ProgressView()
                                .controlSize(.small)
                        } else {
                            Label("Sync", systemImage: "arrow.triangle.2.circlepath")
                        }
                    }
                    .help("Sync strap now (⌘⇧S)")
                    .disabled(store.isSyncing)
                }
            }
        }
    }

    private var sidebarFooter: some View {
        VStack(alignment: .leading, spacing: 6) {
            Divider()
            HStack(spacing: 6) {
                Circle()
                    .fill(store.demoMode ? Color.accentColor : (store.lastError == nil ? OffbeatTheme.green : OffbeatTheme.red))
                    .frame(width: 7, height: 7)
                Text(store.demoMode ? "Synthetic demo data" : "Local SQLite")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Spacer()
                if let pct = store.status?.strap?.batteryPct {
                    Text("\(Int(pct.rounded()))%")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
            }
        }
        .padding(.horizontal, 14)
        .padding(.bottom, 10)
    }
}
