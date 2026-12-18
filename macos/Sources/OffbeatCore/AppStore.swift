import AppKit
import Foundation
import Observation
import ServiceManagement
import UserNotifications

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

public enum StrapOperation: String, Equatable, Sendable {
    case sync
    case status
    case live
    case alarm
    case doctor
}

/// Safe `UNUserNotificationCenter` wrapper that gracefully no-ops in unbundled processes (`swift test`, `swift run`).
@MainActor
public final class OffbeatNotifier {
    public static let actionableBlockerCodes: Set<String> = [
        "bluetooth_denied",
        "bluetooth_off",
        "strap_not_paired",
        "sigabrt"
    ]

    private var lastAlertedBlockerCode: String?
    private var authorizationRequested = false

    public init() {}

    public var isSupportedInProcess: Bool {
        Bundle.main.bundleIdentifier != nil
            && Bundle.main.bundleURL.pathExtension == "app"
            && ProcessInfo.processInfo.environment["XCTestConfigurationFilePath"] == nil
    }

    public func clearBlockerDeduplication() {
        lastAlertedBlockerCode = nil
    }

    public func notifyBackgroundFailure(code: String?, message: String, enabled: Bool) {
        guard enabled, let code, Self.actionableBlockerCodes.contains(code) else { return }
        guard lastAlertedBlockerCode != code else { return }
        lastAlertedBlockerCode = code
        deliver(
            identifier: "offbeat.blocker.\(code)",
            title: "Offbeat needs attention",
            body: message
        )
    }

    public func notifyMorningReadiness(day: DayMetric, enabled: Bool) {
        guard enabled, day.hasData else { return }
        var parts: [String] = []
        if let rec = day.recovery {
            parts.append("\(Int(rec.rounded()))% recovered")
        }
        if let asleep = day.asleepH {
            parts.append("\(Formatters.hoursMinutes(asleep)) sleep")
        }
        if let hrv = day.hrvMs {
            parts.append("HRV \(Int(hrv.rounded())) ms")
        }
        guard !parts.isEmpty else { return }
        deliver(
            identifier: "offbeat.readiness.\(day.date)",
            title: "Morning readiness · \(Formatters.shortDate(day.date))",
            body: parts.joined(separator: " · ")
        )
    }

    private func deliver(identifier: String, title: String, body: String) {
        guard isSupportedInProcess else { return }
        if !authorizationRequested {
            authorizationRequested = true
            UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { granted, _ in
                guard granted else { return }
                Self.enqueue(identifier: identifier, title: title, body: body)
            }
            return
        }
        UNUserNotificationCenter.current().getNotificationSettings { settings in
            guard settings.authorizationStatus == .authorized || settings.authorizationStatus == .provisional else {
                return
            }
            Self.enqueue(identifier: identifier, title: title, body: body)
        }
    }

    private nonisolated static func enqueue(identifier: String, title: String, body: String) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        let request = UNNotificationRequest(identifier: identifier, content: content, trigger: nil)
        UNUserNotificationCenter.current().add(request)
    }
}

/// Holds the NSWorkspace wake observer token and removes it automatically on deallocation (avoids @MainActor deinit issues).
private final class WakeObserverBox: @unchecked Sendable {
    private var token: NSObjectProtocol?

    func register(handler: @escaping @Sendable () -> Void) {
        unregister()
        token = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didWakeNotification,
            object: nil,
            queue: .main
        ) { _ in
            handler()
        }
    }

    func unregister() {
        if let token {
            NSWorkspace.shared.notificationCenter.removeObserver(token)
            self.token = nil
        }
    }

    deinit {
        unregister()
    }
}

@MainActor
@Observable
public final class AppStore {
    // Navigation & UI state
    public var selectedSection: AppSection = .today
    public var trendRange: TrendRange = .month
    public var nightFilter: NightFilter = .all
    public var selectedDayDate: String?
    public var selectedNightDate: String? { activeDay?.date }

    // Core data
    public var status: StatusDocument?
    public var days: [DayMetric] = []
    public var normalsByDate: [String: DayNormal] = [:]
    public var life: LifeOverview?
    public var dayDetails: [String: DayDetailDocument] = [:]

    // Diagnostics, integrations & live stream state
    public var doctorReport: DoctorDocument?
    public var alarmStatus: AlarmDocument?
    public var stravaStatus: StravaStatusDocument?
    public var calibration: CalibrationDocument?
    public var liveEvents: [LiveEvent] = []
    public var liveBPM: Int?
    public var livePhase: String?

    // Activity & feedback
    public var isLoading: Bool = false
    public var isSyncing: Bool = false
    public private(set) var activeStrapOp: StrapOperation?
    public var lastSyncMessage: String?
    public var syncProgressMessage: String?
    public var lastError: String?
    public var lastErrorCode: String?
    public var lifeError: String?
    public var lastRefreshed: Date?
    public var nextSyncAt: Date?
    public private(set) var isEphemeralDemoFallback: Bool = false

    // Persisted preferences
    public var demoMode: Bool {
        didSet {
            if !suppressDemoPersistence {
                defaults.set(demoMode, forKey: Keys.demoMode)
                isEphemeralDemoFallback = false
            }
            guard !suppressDemoReload, demoMode != oldValue else { return }
            rescheduleAutoSync()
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
    public var notificationsEnabled: Bool {
        didSet { defaults.set(notificationsEnabled, forKey: Keys.notificationsEnabled) }
    }
    public private(set) var launchAtLoginEnabled: Bool = false

    private let defaults: UserDefaults
    private let notifier = OffbeatNotifier()
    private let wakeObserver = WakeObserverBox()
    private var autoSyncTask: Task<Void, Never>?
    private var wakeCatchUpTask: Task<Void, Never>?
    private var liveTask: Task<Void, Never>?
    internal var lastSyncAttemptAt: Date?
    private var lastNotifiedNightDate: String?
    private var hasStarted: Bool = false
    private var needsRefresh: Bool = false
    private var suppressDemoReload: Bool = false
    private var suppressDemoPersistence: Bool = false

    private enum Keys {
        static let demoMode = "offbeat.demoMode"
        static let cliPath = "offbeat.cliPath"
        static let dbPath = "offbeat.dbPath"
        static let autoSyncInterval = "offbeat.autoSyncInterval"
        static let themePreference = "offbeat.themePreference"
        static let notificationsEnabled = "offbeat.notificationsEnabled"
        static let lastNotifiedNightDate = "offbeat.lastNotifiedNightDate"
    }

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        self.demoMode = defaults.bool(forKey: Keys.demoMode)
        self.cliPathOverride = defaults.string(forKey: Keys.cliPath) ?? ""
        self.dbPathOverride = defaults.string(forKey: Keys.dbPath) ?? ""
        if defaults.object(forKey: Keys.autoSyncInterval) != nil {
            let savedInterval = defaults.integer(forKey: Keys.autoSyncInterval)
            self.autoSyncInterval = AutoSyncInterval(rawValue: savedInterval) ?? .hour1
        } else {
            self.autoSyncInterval = .hour1
        }
        let savedTheme = defaults.string(forKey: Keys.themePreference) ?? ThemePreference.system.rawValue
        self.themePreference = ThemePreference(rawValue: savedTheme) ?? .system
        if defaults.object(forKey: Keys.notificationsEnabled) != nil {
            self.notificationsEnabled = defaults.bool(forKey: Keys.notificationsEnabled)
        } else {
            self.notificationsEnabled = true
        }
        self.lastNotifiedNightDate = defaults.string(forKey: Keys.lastNotifiedNightDate)
        self.launchAtLoginEnabled = SMAppService.mainApp.status == .enabled
    }

    // MARK: - Computed slices

    public var isStrapBusy: Bool {
        activeStrapOp != nil
    }

    public var hasAnyRecordedData: Bool {
        days.contains { $0.hasData }
    }

    public var latestDay: DayMetric? {
        days.reversed().first(where: { $0.hasData })
    }

    public var activeDay: DayMetric? {
        guard hasAnyRecordedData else { return nil }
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
    }

    public func openDay(_ date: String) {
        selectedDayDate = date
        selectedSection = .today
    }

    public func cycleTheme() {
        themePreference = themePreference.next
    }

    public func normal(for date: String?) -> DayNormal? {
        guard let date else { return nil }
        return normalsByDate[date]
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

    public var resolvedInvocation: String {
        cli.resolvedInvocationDescription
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
            lastErrorCode = nil
        } catch {
            launchAtLoginEnabled = SMAppService.mainApp.status == .enabled
            lastError = "Launch at Login requires running from the packaged Offbeat.app bundle (\(error.localizedDescription))."
            lastErrorCode = "launch_at_login_failed"
        }
    }

    // MARK: - Lifecycle & Data loading

    public func start() async {
        guard !hasStarted else { return }
        hasStarted = true
        installWakeObserver()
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
            async let reportReq = bridge.fetchReport(days: 365, withNormals: true)
            async let lifeResult: Result<LifeOverview, Error> = {
                do {
                    return .success(try await bridge.fetchLife(days: 90))
                } catch {
                    return .failure(error)
                }
            }()

            let (fetchedStatus, fetchedReport, fetchedLifeResult) = try await (statusReq, reportReq, lifeResult)

            if demoMode { return }

            let hasData = fetchedReport.days.contains { $0.hasData }
            if autoFallbackToDemo && fetchedStatus.database?.exists == false && !hasData {
                enableDemoFallback(message: "No local database yet — showing Demo Mode. Turn it off once your strap is synced.")
                return
            }

            // Preserve any previously fetched online strap info when offline status returns nil strap.
            let preservedStrap = self.status?.strap
            self.status = StatusDocument(
                schemaVersion: fetchedStatus.schemaVersion,
                command: fetchedStatus.command,
                ok: fetchedStatus.ok,
                error: fetchedStatus.error,
                strap: fetchedStatus.strap ?? preservedStrap,
                database: fetchedStatus.database
            )
            self.days = fetchedReport.days
            self.normalsByDate = Dictionary(
                uniqueKeysWithValues: (fetchedReport.normals ?? []).map { ($0.date, $0) }
            )
            switch fetchedLifeResult {
            case .success(let ov):
                self.life = ov
                self.lifeError = nil
            case .failure(let err):
                self.lifeError = err.localizedDescription
            }
            self.dayDetails.removeAll()
            self.lastError = nil
            self.lastErrorCode = nil
            self.lastRefreshed = Date()
            if self.lastNotifiedNightDate == nil, let latest = self.latestDay?.date {
                self.lastNotifiedNightDate = latest
                defaults.set(latest, forKey: Keys.lastNotifiedNightDate)
            }
        } catch {
            if demoMode { return }
            if autoFallbackToDemo,
               case OffbeatCLIError.executableNotFound = error {
                enableDemoFallback(message: "Offbeat CLI not found — showing Demo Mode.")
            } else if autoFallbackToDemo,
                      case OffbeatCLIError.overrideNotExecutable = error {
                enableDemoFallback(message: "Offbeat CLI not found — showing Demo Mode.")
            } else {
                recordError(error)
            }
        }
    }

    private func enableDemoFallback(message: String) {
        isEphemeralDemoFallback = true
        suppressDemoPersistence = true
        suppressDemoReload = true
        demoMode = true
        suppressDemoReload = false
        suppressDemoPersistence = false
        rescheduleAutoSync()
        loadDemoData()
        lastSyncMessage = message
    }

    public func fetchDayDetail(date: String, force: Bool = false) async -> DayDetailDocument? {
        if !force, let cached = dayDetails[date] {
            return cached
        }
        if demoMode {
            let metric = days.first(where: { $0.date == date })
            let detail = DemoData.dayDetail(for: date, metric: metric, workouts: life?.workouts ?? [])
            dayDetails[date] = detail
            return detail
        }
        do {
            let detail = try await cli.fetchDayDetail(date: date)
            dayDetails[date] = detail
            return detail
        } catch {
            recordError(error)
            return nil
        }
    }

    public func fetchLifeFor(date: String? = nil, wake: String? = nil) async {
        guard !demoMode else { return }
        do {
            life = try await cli.fetchLife(days: 90, date: date, wake: wake)
            lifeError = nil
        } catch {
            lifeError = error.localizedDescription
        }
    }

    // MARK: - Strap operations (single-owner lock via `activeStrapOp`)

    public func checkStrapOnline() async {
        guard !demoMode else {
            lastSyncMessage = "Demo strap connected (84% battery)."
            return
        }
        guard activeStrapOp == nil else {
            lastSyncMessage = "Strap is busy (\(activeStrapOp?.rawValue ?? "running"))."
            return
        }
        activeStrapOp = .status
        defer {
            if activeStrapOp == .status {
                activeStrapOp = nil
            }
        }
        do {
            let onlineStatus = try await cli.fetchStatus(offline: false)
            status = onlineStatus
            lastError = nil
            lastErrorCode = nil
            if let name = onlineStatus.strap?.name {
                lastSyncMessage = "Connected to \(name)."
            }
        } catch {
            recordError(error)
        }
    }

    public func syncNow(maxMinutes: Int = 15, background: Bool = false) async {
        guard activeStrapOp == nil else { return }
        activeStrapOp = .sync
        isSyncing = true
        syncProgressMessage = "Connecting to strap…"
        lastSyncAttemptAt = Date()
        if !background {
            lastError = nil
            lastErrorCode = nil
            lastSyncMessage = "Connecting to strap…"
        }
        defer {
            if activeStrapOp == .sync {
                activeStrapOp = nil
            }
            isSyncing = false
            syncProgressMessage = nil
            if background {
                updateNextSyncDate()
            } else {
                rescheduleAutoSync()
            }
        }

        if demoMode {
            try? await Task.sleep(for: .milliseconds(650))
            loadDemoData()
            lastSyncMessage = "Demo sync complete (up to date)."
            return
        }

        let previousLatestNight = latestDay?.date

        do {
            let result = try await cli.syncStrap(maxMinutes: maxMinutes, skipIfLocked: background) { [weak self] event in
                guard let message = event.statusMessage else { return }
                Task { @MainActor [weak self] in
                    guard let self, self.isSyncing else { return }
                    self.syncProgressMessage = message
                }
            }
            notifier.clearBlockerDeduplication()

            if result.skipped == "already_running" {
                if !background {
                    lastSyncMessage = "Another Offbeat sync is already running."
                }
                return
            }

            let state = result.complete ? "Sync complete" : "Stopped early — sync again"
            lastSyncMessage = "\(state): \(result.newRecords) new records."
            lastError = nil
            lastErrorCode = nil

            // Populate live strap telemetry (name, battery, firmware, unsynced) right after a successful sync
            // so Strap & Data immediately reflects the connected strap instead of "Not checked / -".
            if let onlineStatus = try? await cli.fetchStatus(offline: false) {
                self.status = onlineStatus
            } else if let strapName = result.strapName, self.status?.strap == nil {
                let fallbackStrap = StrapStatus(
                    name: strapName,
                    batteryPct: nil,
                    firmware: nil,
                    unsyncedHours: result.complete ? 0 : nil,
                    memoryDays: nil
                )
                self.status = StatusDocument(
                    schemaVersion: self.status?.schemaVersion ?? 1,
                    command: "status",
                    ok: true,
                    error: nil,
                    strap: fallbackStrap,
                    database: self.status?.database
                )
            }
            await refresh()

            if let newest = latestDay,
               newest.hasData,
               newest.date != previousLatestNight,
               newest.date != lastNotifiedNightDate {
                lastNotifiedNightDate = newest.date
                defaults.set(newest.date, forKey: Keys.lastNotifiedNightDate)
                notifier.notifyMorningReadiness(day: newest, enabled: notificationsEnabled)
            }
        } catch {
            recordError(error)
            if !background {
                lastSyncMessage = nil
            } else {
                notifier.notifyBackgroundFailure(
                    code: lastErrorCode,
                    message: error.localizedDescription,
                    enabled: notificationsEnabled
                )
            }
        }
    }

    public func fetchAlarm() async {
        guard !demoMode else { return }
        guard activeStrapOp == nil else { return }
        activeStrapOp = .alarm
        defer { activeStrapOp = nil }
        do {
            alarmStatus = try await cli.fetchAlarm()
            lastError = nil
            lastErrorCode = nil
        } catch {
            alarmStatus = nil
            recordError(error)
        }
    }

    public func setAlarm(time: String) async {
        guard !demoMode else { return }
        guard activeStrapOp == nil else { return }
        activeStrapOp = .alarm
        defer { activeStrapOp = nil }
        do {
            alarmStatus = try await cli.setAlarm(time: time)
            lastError = nil
            lastErrorCode = nil
        } catch {
            alarmStatus = nil
            recordError(error)
        }
    }

    public func disableAlarm() async {
        guard !demoMode else { return }
        guard activeStrapOp == nil else { return }
        activeStrapOp = .alarm
        defer { activeStrapOp = nil }
        do {
            alarmStatus = try await cli.disableAlarm()
            lastError = nil
            lastErrorCode = nil
        } catch {
            alarmStatus = nil
            recordError(error)
        }
    }

    public func startLiveHR(seconds: Int = 300) {
        guard activeStrapOp == nil else { return }
        activeStrapOp = .live
        liveEvents = []
        liveBPM = nil
        livePhase = "connecting"
        lastError = nil
        lastErrorCode = nil

        if demoMode {
            liveTask = Task { [weak self] in
                guard let self else { return }
                defer {
                    if self.activeStrapOp == .live { self.activeStrapOp = nil }
                    self.liveTask = nil
                    self.livePhase = "stopped"
                }
                self.livePhase = "streaming"
                for step in 0..<seconds {
                    guard !Task.isCancelled else { break }
                    let bpm = Int((66.0 + sin(Double(step) * 0.25) * 6.0).rounded())
                    let rr = [Int((60_000.0 / Double(bpm)).rounded())]
                    let ev = LiveEvent(type: "hr", t: Date().timeIntervalSince1970, bpm: bpm, rrMs: rr)
                    self.liveBPM = bpm
                    self.liveEvents.append(ev)
                    if self.liveEvents.count > 300 { self.liveEvents.removeFirst(self.liveEvents.count - 300) }
                    try? await Task.sleep(for: .seconds(1))
                }
            }
            return
        }

        let stream = cli.streamLiveHR(seconds: seconds)
        liveTask = Task { [weak self] in
            guard let self else { return }
            defer {
                if self.activeStrapOp == .live { self.activeStrapOp = nil }
                self.liveTask = nil
                if self.livePhase == "streaming" || self.livePhase == "connecting" {
                    self.livePhase = "stopped"
                }
            }
            do {
                for try await event in stream {
                    guard !Task.isCancelled else { break }
                    if event.type == "state" {
                        self.livePhase = event.phase
                        if let err = event.error {
                            self.lastErrorCode = err.code
                            self.lastError = err.message
                        }
                    } else if event.type == "hr", let bpm = event.bpm {
                        self.liveBPM = bpm
                        self.liveEvents.append(event)
                        if self.liveEvents.count > 300 { self.liveEvents.removeFirst(self.liveEvents.count - 300) }
                    }
                }
            } catch {
                self.livePhase = "failed"
                self.recordError(error)
            }
        }
    }

    public func stopLiveHR() {
        if let task = liveTask {
            task.cancel()
            // `liveTask`'s defer releases `activeStrapOp == .live` once the child process finishes unwinding.
        } else {
            if activeStrapOp == .live {
                activeStrapOp = nil
            }
            livePhase = "stopped"
        }
    }

    // MARK: - Diagnostics, Profile, Journal, Workouts, Cycle, Strava, Data tools

    public func runDoctor(noBluetooth: Bool = false) async {
        guard !demoMode else { return }
        if !noBluetooth {
            guard activeStrapOp == nil else {
                lastSyncMessage = "Strap is busy (\(activeStrapOp?.rawValue ?? "running"))."
                return
            }
            activeStrapOp = .doctor
        }
        defer {
            if !noBluetooth, activeStrapOp == .doctor {
                activeStrapOp = nil
            }
        }
        do {
            doctorReport = try await cli.fetchDoctor(noBluetooth: noBluetooth)
            lastError = nil
            lastErrorCode = nil
        } catch {
            recordError(error)
        }
    }

    public func updateProfile(
        birthYear: Int? = nil,
        age: Int? = nil,
        sex: String? = nil,
        heightCm: Double? = nil,
        weightKg: Double? = nil,
        maxHr: Int? = nil,
        sleepBaselineH: Double? = nil,
        wakeTime: String? = nil,
        cycleTracking: Bool? = nil
    ) async -> Bool {
        guard !demoMode else { return false }
        do {
            _ = try await cli.updateProfile(
                birthYear: birthYear, age: age, sex: sex, heightCm: heightCm,
                weightKg: weightKg, maxHr: maxHr, sleepBaselineH: sleepBaselineH,
                wakeTime: wakeTime, cycleTracking: cycleTracking
            )
            await refresh()
            return true
        } catch {
            recordError(error)
            return false
        }
    }

    public func logJournal(behavior: String, value: Bool, date: String? = nil, notes: String? = nil) async -> Bool {
        guard !demoMode else { return false }
        do {
            _ = try await cli.logJournal(behavior: behavior, value: value, date: date, notes: notes)
            await fetchLifeFor(date: activeDay?.date)
            return true
        } catch {
            recordError(error)
            return false
        }
    }

    public func confirmWorkout(id: String) async -> Bool {
        guard !demoMode else { return false }
        do {
            _ = try await cli.confirmWorkout(id: id)
            dayDetails.removeAll()
            await fetchLifeFor(date: activeDay?.date)
            return true
        } catch {
            recordError(error)
            return false
        }
    }

    public func relabelWorkout(id: String, label: String) async -> Bool {
        guard !demoMode else { return false }
        do {
            _ = try await cli.relabelWorkout(id: id, label: label)
            dayDetails.removeAll()
            await fetchLifeFor(date: activeDay?.date)
            return true
        } catch {
            recordError(error)
            return false
        }
    }

    public func dismissWorkout(id: String) async -> Bool {
        guard !demoMode else { return false }
        do {
            _ = try await cli.dismissWorkout(id: id)
            dayDetails.removeAll()
            await fetchLifeFor(date: activeDay?.date)
            return true
        } catch {
            recordError(error)
            return false
        }
    }

    public func restoreWorkout(id: String) async -> Bool {
        guard !demoMode else { return false }
        do {
            _ = try await cli.restoreWorkout(id: id)
            dayDetails.removeAll()
            await fetchLifeFor(date: activeDay?.date)
            return true
        } catch {
            recordError(error)
            return false
        }
    }

    public func logCycle(date: String, notes: String? = nil) async -> Bool {
        guard !demoMode else { return false }
        do {
            _ = try await cli.logCycle(date: date, notes: notes)
            await fetchLifeFor(date: activeDay?.date)
            return true
        } catch {
            recordError(error)
            return false
        }
    }

    public func fetchStravaStatus() async {
        guard !demoMode else { return }
        do {
            stravaStatus = try await cli.fetchStravaStatus()
        } catch {
            recordError(error)
        }
    }

    public func calibrateRecovery() async {
        guard !demoMode else { return }
        do {
            calibration = try await cli.calibrateRecovery()
            await refresh()
        } catch {
            recordError(error)
        }
    }

    public func importWhoopExport(path: String) async -> ImportDocument? {
        guard !demoMode else { return nil }
        do {
            let doc = try await cli.importExport(path: path)
            await refresh()
            return doc
        } catch {
            recordError(error)
            return nil
        }
    }

    public func exportData(format: String, outDir: String, days: Int = 30) async -> ExportDocument? {
        guard !demoMode else { return nil }
        do {
            return try await cli.exportData(format: format, outDir: outDir, days: days)
        } catch {
            recordError(error)
            return nil
        }
    }

    public func backupDatabase(outDir: String, keep: Int = 7) async -> BackupDocument? {
        guard !demoMode else { return nil }
        do {
            return try await cli.backupDatabase(outDir: outDir, keep: keep)
        } catch {
            recordError(error)
            return nil
        }
    }

    // MARK: - Demo data & scheduling

    public func loadDemoData(referenceDate: Date = Date()) {
        let bundle = DemoData.generate(referenceDate: referenceDate, daysCount: 90)
        status = bundle.status
        days = bundle.days
        normalsByDate = Dictionary(uniqueKeysWithValues: bundle.normals.map { ($0.date, $0) })
        life = bundle.life
        dayDetails.removeAll()
        lastError = nil
        lastErrorCode = nil
        lifeError = nil
        lastRefreshed = referenceDate
    }

    private func recordError(_ error: Error) {
        if let cliErr = error as? OffbeatCLIError {
            lastErrorCode = cliErr.code
        } else {
            lastErrorCode = nil
        }
        lastError = error.localizedDescription
    }

    private func installWakeObserver() {
        wakeObserver.register { [weak self] in
            Task { @MainActor [weak self] in
                self?.scheduleWakeCatchUp(settleSeconds: 10)
            }
        }
    }

    internal func scheduleWakeCatchUp(settleSeconds: TimeInterval = 10) {
        wakeCatchUpTask?.cancel()
        wakeCatchUpTask = Task { [weak self] in
            if settleSeconds > 0 {
                try? await Task.sleep(for: .seconds(settleSeconds))
            }
            guard !Task.isCancelled, let self else { return }
            await self.performWakeCatchUpIfDue()
        }
    }

    internal func shouldCatchUpAfterWake(now: Date = Date()) -> Bool {
        guard autoSyncInterval != .off, !demoMode else { return false }
        let intervalSeconds = TimeInterval(autoSyncInterval.rawValue * 60)
        guard let lastAttempt = lastSyncAttemptAt else { return true }
        return now.timeIntervalSince(lastAttempt) >= intervalSeconds
    }

    private func performWakeCatchUpIfDue() async {
        guard shouldCatchUpAfterWake() else { return }
        await syncNow(background: true)
    }

    private func updateNextSyncDate() {
        guard autoSyncInterval != .off, !demoMode else {
            nextSyncAt = nil
            return
        }
        nextSyncAt = Date().addingTimeInterval(TimeInterval(autoSyncInterval.rawValue * 60))
    }

    private func rescheduleAutoSync() {
        autoSyncTask?.cancel()
        autoSyncTask = nil
        guard autoSyncInterval != .off, !demoMode else {
            nextSyncAt = nil
            return
        }
        let minutes = autoSyncInterval.rawValue
        nextSyncAt = Date().addingTimeInterval(TimeInterval(minutes * 60))
        autoSyncTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(minutes * 60))
                guard !Task.isCancelled, let self else { break }
                if !self.demoMode {
                    await self.syncNow(background: true)
                }
            }
        }
    }
}
