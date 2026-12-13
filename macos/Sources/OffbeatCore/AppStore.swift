import Foundation
import Observation
import ServiceManagement

public enum AppSection: String, CaseIterable, Identifiable, Hashable, Sendable {
    case today = "Today"
    case trends = "Trends"
    case life = "Life"
    case nights = "Nights"
    case strap = "Strap & Data"

    public var id: String { rawValue }

    public var symbol: String {
        switch self {
        case .today: return "sun.max"
        case .trends: return "chart.xyaxis.line"
        case .life: return "heart.text.square"
        case .nights: return "moon.stars"
        case .strap: return "wave.3.right.circle"
        }
    }

    public var shortcutDigit: String {
        switch self {
        case .today: return "1"
        case .trends: return "2"
        case .life: return "3"
        case .nights: return "4"
        case .strap: return "5"
        }
    }
}

public enum TrendRange: Int, CaseIterable, Identifiable, Sendable {
    case week = 7
    case month = 30
    case quarter = 90

    public var id: Int { rawValue }
    public var label: String { "\(rawValue)d" }
}

public enum NightFilter: String, CaseIterable, Identifiable, Sendable {
    case all = "All"
    case recovered = "Recovered"
    case steady = "Steady"
    case runDown = "Run down"

    public var id: String { rawValue }
}

public enum ThemePreference: String, CaseIterable, Identifiable, Sendable {
    case system
    case light
    case dark

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .system: return "Auto"
        case .light: return "Light"
        case .dark: return "Dark"
        }
    }

    public var next: ThemePreference {
        switch self {
        case .system: return .light
        case .light: return .dark
        case .dark: return .system
        }
    }
}

public enum AutoSyncInterval: Int, CaseIterable, Identifiable, Sendable {
    case off = 0
    case min15 = 15
    case min30 = 30
    case hour1 = 60
    case hour4 = 240

    public var id: Int { rawValue }

    public var label: String {
        switch self {
        case .off: return "Off"
        case .min15: return "Every 15 min"
        case .min30: return "Every 30 min"
        case .hour1: return "Every hour"
        case .hour4: return "Every 4 hours"
        }
    }
}

@MainActor
@Observable
public final class AppStore {
    // Navigation & UI state
    public var selectedSection: AppSection = .today
    public var trendRange: TrendRange = .month
    public var nightFilter: NightFilter = .all
    public var selectedNightDate: String?
    public var selectedDayDate: String?

    // Data
    public var status: StatusDocument?
    public var days: [DayMetric] = []
    public var life: LifeOverview?

    // Activity & feedback
    public var isLoading: Bool = false
    public var isSyncing: Bool = false
    public var lastSyncMessage: String?
    public var lastError: String?
    public var lastRefreshed: Date?

    // Persisted preferences
    public var demoMode: Bool {
        didSet {
            defaults.set(demoMode, forKey: Keys.demoMode)
            guard !suppressDemoReload, demoMode != oldValue else { return }
            Task { await refresh() }
        }
    }
    public var cliPathOverride: String {
        didSet { defaults.set(cliPathOverride, forKey: Keys.cliPath) }
    }
    public var dbPathOverride: String {
        didSet { defaults.set(dbPathOverride, forKey: Keys.dbPath) }
    }
    public var autoSyncInterval: AutoSyncInterval {
        didSet {
            defaults.set(autoSyncInterval.rawValue, forKey: Keys.autoSyncInterval)
            rescheduleAutoSync()
        }
    }
    public var themePreference: ThemePreference {
        didSet { defaults.set(themePreference.rawValue, forKey: Keys.themePreference) }
    }
    public private(set) var launchAtLoginEnabled: Bool = false

    private let defaults: UserDefaults
    private var autoSyncTask: Task<Void, Never>?
    private var hasStarted: Bool = false
    private var needsRefresh: Bool = false
    private var suppressDemoReload: Bool = false

    private enum Keys {
        static let demoMode = "offbeat.demoMode"
        static let cliPath = "offbeat.cliPath"
        static let dbPath = "offbeat.dbPath"
        static let autoSyncInterval = "offbeat.autoSyncInterval"
        static let themePreference = "offbeat.themePreference"
    }

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        self.demoMode = defaults.bool(forKey: Keys.demoMode)
        self.cliPathOverride = defaults.string(forKey: Keys.cliPath) ?? ""
        self.dbPathOverride = defaults.string(forKey: Keys.dbPath) ?? ""
        let savedInterval = defaults.integer(forKey: Keys.autoSyncInterval)
        self.autoSyncInterval = AutoSyncInterval(rawValue: savedInterval) ?? .off
        let savedTheme = defaults.string(forKey: Keys.themePreference) ?? ThemePreference.system.rawValue
        self.themePreference = ThemePreference(rawValue: savedTheme) ?? .system
        self.launchAtLoginEnabled = SMAppService.mainApp.status == .enabled
    }

    // MARK: - Computed slices

    public var latestDay: DayMetric? {
        days.reversed().first(where: { $0.hasData }) ?? days.last
    }

    public var activeDay: DayMetric? {
        if let selectedDayDate, let match = days.first(where: { $0.date == selectedDayDate }) {
            return match
        }
        return latestDay
    }

    public var activeDayIndex: Int? {
        guard let date = activeDay?.date else { return nil }
        return days.firstIndex(where: { $0.date == date })
    }

    public var canStepBackward: Bool {
        guard let idx = activeDayIndex else { return false }
        return idx > 0
    }

    public var canStepForward: Bool {
        guard let idx = activeDayIndex else { return false }
        return idx < days.count - 1
    }

    public func stepDay(_ delta: Int) {
        guard let idx = activeDayIndex else { return }
        let next = idx + delta
        guard days.indices.contains(next) else { return }
        selectedDayDate = days[next].date
        selectedNightDate = days[next].date
    }

    public func openDay(_ date: String) {
        selectedDayDate = date
        selectedNightDate = date
        selectedSection = .today
    }

    public func cycleTheme() {
        themePreference = themePreference.next
    }

    public func average(of keyPath: (DayMetric) -> Double?, in slice: [DayMetric]? = nil) -> Double? {
        let vals = (slice ?? days).compactMap(keyPath)
        guard !vals.isEmpty else { return nil }
        return vals.reduce(0, +) / Double(vals.count)
    }

    public func workouts(for date: String?) -> [WorkoutSummary] {
        guard let date else { return [] }
        return (life?.workouts ?? []).filter { $0.date == date }
    }

    public var trendDays: [DayMetric] {
        let count = trendRange.rawValue
        return Array(days.suffix(count))
    }

    public var filteredNights: [DayMetric] {
        let withData = days.filter { $0.hasData }.reversed()
        switch nightFilter {
        case .all:
            return Array(withData)
        case .recovered:
            return withData.filter { $0.recoveryBand == .recovered }
        case .steady:
            return withData.filter { $0.recoveryBand == .steady }
        case .runDown:
            return withData.filter { $0.recoveryBand == .runDown }
        }
    }

    public var todayWorkouts: [WorkoutSummary] {
        guard let targetDate = latestDay?.date else { return [] }
        return (life?.workouts ?? []).filter { $0.date == targetDate }
    }

    public var recentJournalEntries: [JournalEntry] {
        Array((life?.journal?.entries ?? []).reversed().prefix(12))
    }

    public var cli: OffbeatCLI {
        OffbeatCLI(
            executableOverride: cliPathOverride.isEmpty ? nil : cliPathOverride,
            databasePathOverride: dbPathOverride.isEmpty ? nil : dbPathOverride
        )
    }

    public var resolvedCLIPath: String? {
        cli.resolveInvocation()?.executablePath
    }

    // MARK: - Launch at Login

    public func setLaunchAtLogin(_ enabled: Bool) {
        do {
            if enabled {
                try SMAppService.mainApp.register()
            } else {
                try SMAppService.mainApp.unregister()
            }
            launchAtLoginEnabled = SMAppService.mainApp.status == .enabled
            lastError = nil
        } catch {
            launchAtLoginEnabled = SMAppService.mainApp.status == .enabled
            lastError = "Launch at Login requires running from the packaged Offbeat.app bundle (\(error.localizedDescription))."
        }
    }

    // MARK: - Data loading

    public func start() async {
        guard !hasStarted else { return }
        hasStarted = true
        rescheduleAutoSync()
        await refresh(autoFallbackToDemo: true)
    }

    public func refresh(autoFallbackToDemo: Bool = false) async {
        if isLoading {
            needsRefresh = true
            return
        }
        isLoading = true
        defer { isLoading = false }

        var shouldFallback = autoFallbackToDemo
        repeat {
            needsRefresh = false
            await performRefresh(autoFallbackToDemo: shouldFallback)
            shouldFallback = false
        } while needsRefresh
    }

    private func performRefresh(autoFallbackToDemo: Bool) async {
        if demoMode {
            loadDemoData()
            return
        }

        let bridge = cli
        do {
            async let statusReq = bridge.fetchStatus(offline: true)
            async let reportReq = bridge.fetchReport(days: 90)
            async let lifeReq = try? bridge.fetchLife(days: 90)

            let (fetchedStatus, fetchedReport, fetchedLife) = try await (statusReq, reportReq, lifeReq)

            // If user toggled into Demo Mode while CLI was running, let the next loop handle it.
            if demoMode { return }

            // If DB doesn't exist yet on first launch, gracefully offer demo mode.
            if autoFallbackToDemo && fetchedStatus.database?.exists == false && fetchedReport.days.allSatisfy({ !$0.hasData }) {
                enableDemoFallback(message: "No local database yet — showing Demo Mode. Toggle it off in Settings once synced.")
                return
            }

            self.status = fetchedStatus
            self.days = fetchedReport.days
            self.life = fetchedLife
            self.lastError = nil
            self.lastRefreshed = Date()
            if selectedNightDate == nil {
                selectedNightDate = latestDay?.date
            }
        } catch {
            if demoMode { return }
            if autoFallbackToDemo {
                enableDemoFallback(message: "Offbeat CLI or database not found — showing Demo Mode.")
            } else {
                lastError = error.localizedDescription
            }
        }
    }

    private func enableDemoFallback(message: String) {
        suppressDemoReload = true
        demoMode = true
        suppressDemoReload = false
        loadDemoData()
        lastSyncMessage = message
    }

    public func checkStrapOnline() async {
        guard !demoMode else {
            lastSyncMessage = "Demo strap connected (84% battery)."
            return
        }
        isLoading = true
        defer { isLoading = false }
        do {
            let onlineStatus = try await cli.fetchStatus(offline: false)
            status = onlineStatus
            lastError = nil
            if let name = onlineStatus.strap?.name {
                lastSyncMessage = "Connected to \(name)."
            }
        } catch {
            lastError = error.localizedDescription
        }
    }

    public func syncNow() async {
        guard !isSyncing else { return }
        isSyncing = true
        lastError = nil
        lastSyncMessage = "Connecting to strap…"
        defer { isSyncing = false }

        if demoMode {
            try? await Task.sleep(for: .milliseconds(650))
            loadDemoData()
            lastSyncMessage = "Demo sync complete (up to date)."
            return
        }

        do {
            let result = try await cli.syncStrap(maxMinutes: 15)
            let state = result.complete ? "Sync complete" : "Stopped early — sync again"
            lastSyncMessage = "\(state): \(result.newRecords) new records."
            await refresh()
        } catch {
            lastError = error.localizedDescription
            lastSyncMessage = nil
        }
    }

    public func loadDemoData(referenceDate: Date = Date()) {
        let bundle = DemoData.generate(referenceDate: referenceDate, daysCount: 90)
        status = bundle.status
        days = bundle.days
        life = bundle.life
        lastError = nil
        lastRefreshed = referenceDate
        if selectedNightDate == nil {
            selectedNightDate = latestDay?.date
        }
    }

    private func rescheduleAutoSync() {
        autoSyncTask?.cancel()
        autoSyncTask = nil
        guard autoSyncInterval != .off else { return }
        let minutes = autoSyncInterval.rawValue
        autoSyncTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(minutes * 60))
                guard !Task.isCancelled, let self else { break }
                if !self.demoMode {
                    await self.syncNow()
                }
            }
        }
    }
}
