import SwiftUI
import OffbeatCore

struct LifeView: View {
    let store: AppStore

    @State private var selectedTab: LifeTab = .healthCoach
    @State private var wakeOverride: String = ""
    @State private var isUpdatingLife: Bool = false
    @State private var wakeReloadTask: Task<Void, Never>?

    enum LifeTab: String, CaseIterable, Identifiable {
        case healthCoach = "Health & Coach"
        case longevity = "Longevity"
        case activity = "Stress & Workouts"
        case journal = "Journal"
        case reports = "Reports"
        case profile = "Profile & Cycle"

        var id: String { rawValue }
    }

    var body: some View {
        OffbeatPageContainer {
            // Editorial heading + 6-tab capsule bar
            VStack(alignment: .leading, spacing: 14) {
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Offbeat Life")
                            .font(.system(size: 36, weight: .regular))
                            .tracking(-1.2)
                            .foregroundStyle(OffbeatTheme.fg)
                        Text("Health monitor, coaches, longevity, stress, workouts, journal, reports, and profile.")
                            .font(.system(size: 15.5))
                            .foregroundStyle(OffbeatTheme.body)
                    }

                    Spacer(minLength: 12)

                    if let date = store.life?.date ?? store.activeDay?.date {
                        OffbeatMonoBadge(text: Formatters.shortDate(date))
                    }
                }

                subtabBar
            }

            if let error = store.lifeError {
                errorBanner(error)
            }

            if let life = store.life {
                OffbeatPanel(
                    title: selectedTab.rawValue,
                    right: { panelRightAside(life) }
                ) {
                    VStack(alignment: .leading, spacing: 18) {
                        switch selectedTab {
                        case .healthCoach:
                            LifeCoachSection(
                                store: store,
                                life: life,
                                wakeOverride: $wakeOverride,
                                onWakeChange: { newWake in
                                    scheduleWakeReload(newWake)
                                }
                            )
                        case .longevity:
                            LifeLongevitySection(life: life)
                        case .activity:
                            LifeActivitySection(store: store, life: life)
                        case .journal:
                            LifeJournalSection(store: store, life: life)
                        case .reports:
                            LifeReportsSection(life: life)
                        case .profile:
                            LifeProfileCycleSection(
                                store: store,
                                life: life,
                                onProfileSaved: {
                                    wakeReloadTask?.cancel()
                                    wakeOverride = ""
                                }
                            )
                        }
                    }
                    .padding(24)
                }
            } else if store.lifeError == nil {
                OffbeatEmptyState(
                    title: isUpdatingLife ? "Loading Offbeat Life…" : "Offbeat Life unavailable.",
                    message: isUpdatingLife
                        ? "Computing local estimates from your stored metrics."
                        : "Sync data from your strap or turn on Demo Mode under Strap & Data to view Health Monitor, Offbeat Age, VO2 max, and Sleep Coach."
                )
            }
        }
        .task(id: store.activeDay?.date) {
            await syncLifeForActiveDay()
        }
        .onChange(of: store.life?.profile?.wakeTime) { _, _ in
            wakeReloadTask?.cancel()
            wakeOverride = ""
        }
        .onDisappear {
            wakeReloadTask?.cancel()
        }
    }

    // MARK: - Subtab Bar (accessible, fits 920pt cleanly)

    private var subtabBar: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 2) {
                ForEach(LifeTab.allCases) { tab in
                    let active = selectedTab == tab
                    Button {
                        withAnimation(.easeOut(duration: 0.16)) {
                            selectedTab = tab
                        }
                    } label: {
                        Text(tab.rawValue)
                            .font(.system(size: 13, weight: active ? .medium : .regular))
                            .foregroundStyle(active ? OffbeatTheme.fg : OffbeatTheme.body)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 6)
                            .background(
                                Capsule()
                                    .fill(active ? OffbeatTheme.surface : Color.clear)
                            )
                            .overlay(
                                Capsule()
                                    .strokeBorder(active ? OffbeatTheme.hairline : Color.clear, lineWidth: 0.5)
                            )
                            .shadow(color: active ? Color.black.opacity(0.08) : .clear, radius: 2, y: 1)
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(active ? .isSelected : [])
                }
            }
            .padding(3)
            .background(Capsule().fill(OffbeatTheme.surface2))
            .overlay(Capsule().strokeBorder(OffbeatTheme.hairline, lineWidth: 1))
        }
    }

    // MARK: - Panel Header Right & Errors

    @ViewBuilder
    private func panelRightAside(_ life: LifeOverview) -> some View {
        HStack(spacing: 8) {
            if isUpdatingLife {
                HStack(spacing: 5) {
                    ProgressView()
                        .controlSize(.mini)
                    Text("Updating…")
                        .font(.system(size: 11, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }
            switch selectedTab {
            case .healthCoach:
                if let monitor = life.healthMonitor {
                    OffbeatMonoBadge(
                        text: monitor.statusSummary,
                        accented: (monitor.outOfRangeCount ?? 0) == 0
                    )
                }
            case .longevity:
                if let cat = life.vo2Max?.category?.label {
                    OffbeatMonoBadge(text: "VO2 · \(cat)", accented: true)
                }
            case .activity:
                OffbeatMonoBadge(text: "\(life.workouts?.count ?? 0) sessions")
            case .journal:
                let dayEntries = (life.journal?.entries ?? []).filter { $0.date == life.date }
                OffbeatMonoBadge(text: "\(dayEntries.count) logged today")
            case .reports:
                if let span = life.reports?.weekly?.daysWithData {
                    OffbeatMonoBadge(text: "\(span)d weekly data")
                }
            case .profile:
                if let bmi = life.profile?.bmi {
                    OffbeatMonoBadge(text: "BMI \(LifeFormat.compact(bmi))")
                } else {
                    OffbeatMonoBadge(text: "Local SQLite only")
                }
            }
        }
    }

    private func errorBanner(_ message: String) -> some View {
        HStack(spacing: 12) {
            LifeStatusDot(color: OffbeatTheme.red, size: 7)
            Text(message)
                .font(.system(size: 13.5))
                .foregroundStyle(OffbeatTheme.fg)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            Button("Retry") {
                Task { await reloadLife(wake: wakeOverride.isEmpty ? nil : wakeOverride) }
            }
            .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
            .disabled(isUpdatingLife)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
        .background(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .fill(OffbeatTheme.red.opacity(0.08))
        )
        .overlay(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .strokeBorder(OffbeatTheme.red.opacity(0.25), lineWidth: 1)
        )
    }

    // MARK: - Reload logic (avoids redundant double-fetch)

    private func syncLifeForActiveDay() async {
        wakeReloadTask?.cancel()
        guard !store.demoMode else { return }
        let targetDate = store.activeDay?.date
        let wakeArg = wakeOverride.isEmpty ? nil : wakeOverride
        if let existing = store.life, (targetDate == nil || existing.date == targetDate), wakeArg == nil {
            return
        }
        await reloadLife(wake: wakeArg)
    }

    private func scheduleWakeReload(_ newWake: String) {
        wakeReloadTask?.cancel()
        guard !store.demoMode else { return }
        wakeReloadTask = Task {
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled else { return }
            await reloadLife(wake: newWake)
        }
    }

    private func reloadLife(wake: String?) async {
        guard !store.demoMode else { return }
        isUpdatingLife = true
        defer { isUpdatingLife = false }
        await store.fetchLifeFor(date: store.activeDay?.date, wake: wake)
    }
}

// MARK: - Shared Lightweight Primitives for Life Sections

struct LifeStatusDot: View {
    let color: Color
    var size: CGFloat = 7

    var body: some View {
        Circle()
            .fill(color)
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }
}

struct LifeInnerCard<Right: View, Content: View>: View {
    let title: String
    let right: Right
    let content: Content

    init(
        title: String,
        @ViewBuilder right: () -> Right = { EmptyView() },
        @ViewBuilder content: () -> Content
    ) {
        self.title = title
        self.right = right()
        self.content = content()
    }

    init(
        title: String,
        pill: String?,
        @ViewBuilder content: () -> Content
    ) where Right == LifeCardPill {
        self.title = title
        self.right = LifeCardPill(text: pill)
        self.content = content()
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .center, spacing: 10) {
                Text(title)
                    .font(.system(size: 15.5, weight: .medium))
                    .tracking(-0.2)
                    .foregroundStyle(OffbeatTheme.fg)
                    .lineLimit(1)
                Spacer(minLength: 8)
                right
            }
            content
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(18)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(OffbeatTheme.surface2)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(OffbeatTheme.hairline, lineWidth: 1)
        )
    }
}

struct LifeCardPill: View {
    let text: String?
    var tint: Color? = nil

    var body: some View {
        if let text, !text.isEmpty {
            Text(text)
                .font(.system(size: 11.5, design: .monospaced))
                .foregroundStyle(tint ?? OffbeatTheme.body)
                .padding(.horizontal, 9)
                .padding(.vertical, 3.5)
                .background(Capsule().fill(tint?.opacity(0.12) ?? OffbeatTheme.surface))
                .overlay(Capsule().strokeBorder(tint?.opacity(0.25) ?? OffbeatTheme.hairline, lineWidth: 1))
                .lineLimit(1)
        }
    }
}

struct LifeMethodDisclosure: View {
    let method: String?
    let disclaimer: String?

    @State private var expanded = false

    var body: some View {
        let hasMethod = method.map { !$0.isEmpty } ?? false
        let hasDisclaimer = disclaimer.map { !$0.isEmpty } ?? false
        if hasMethod || hasDisclaimer {
            VStack(alignment: .leading, spacing: 6) {
                Rectangle()
                    .fill(OffbeatTheme.border)
                    .frame(height: 1)
                DisclosureGroup(isExpanded: $expanded) {
                    VStack(alignment: .leading, spacing: 5) {
                        if let method, !method.isEmpty {
                            Text(method)
                                .font(.system(size: 12.5))
                                .foregroundStyle(OffbeatTheme.body)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        if let disclaimer, !disclaimer.isEmpty {
                            Text(disclaimer)
                                .font(.system(size: 12))
                                .foregroundStyle(OffbeatTheme.muted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .padding(.top, 4)
                } label: {
                    Text("How it's computed · estimate, not medical advice")
                        .font(.system(size: 12))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }
            .padding(.top, 2)
        }
    }
}

struct LifeInlineButtonStyle: ButtonStyle {
    var activeFill: Color? = nil
    var activeForeground: Color? = nil

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12, weight: .medium))
            .foregroundStyle(activeForeground ?? OffbeatTheme.fg)
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(activeFill ?? OffbeatTheme.surface)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .strokeBorder(activeFill == nil ? OffbeatTheme.border : Color.clear, lineWidth: 1)
            )
            .opacity(configuration.isPressed ? 0.78 : 1.0)
    }
}

enum LifeFormat {
    static func compact(_ value: Double?, maxDecimals: Int = 1) -> String {
        guard let value, value.isFinite else { return "-" }
        if maxDecimals == 0 || abs(value.rounded() - value) < 0.005 {
            return String(Int(value.rounded()))
        }
        return String(format: "%.\(maxDecimals)f", value)
    }

    static func signed(_ value: Double?, decimals: Int = 1, suffix: String = "") -> String {
        guard let value, value.isFinite else { return "-" }
        let sign = value > 0 ? "+" : ""
        let body = decimals == 0 ? String(Int(value.rounded())) : String(format: "%.\(decimals)f", value)
        return "\(sign)\(body)\(suffix)"
    }

    static func parseHHMM(_ hhmm: String?) -> Date {
        let cal = Calendar.current
        var comps = cal.dateComponents([.year, .month, .day], from: Date())
        let parts = (hhmm ?? "07:00").split(separator: ":").compactMap { Int($0) }
        comps.hour = parts.count >= 1 ? max(0, min(23, parts[0])) : 7
        comps.minute = parts.count >= 2 ? max(0, min(59, parts[1])) : 0
        return cal.date(from: comps) ?? Date()
    }

    static func formatHHMM(_ date: Date) -> String {
        let comps = Calendar.current.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", comps.hour ?? 7, comps.minute ?? 0)
    }

    static func formatClock(unixSeconds: Int) -> String {
        let date = Date(timeIntervalSince1970: TimeInterval(unixSeconds))
        return formatHHMM(date)
    }

    static func formatISODate(_ date: Date) -> String {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: date)
    }
}
