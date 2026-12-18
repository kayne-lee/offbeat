import Foundation

// MARK: - Envelope & Errors (matches src/offbeat/jsonout.py)

public struct CLIErrorPayload: Codable, Equatable, Sendable {
    public let code: String
    public let message: String

    public init(code: String, message: String) {
        self.code = code
        self.message = message
    }
}

/// Decodes JSON fields that can be either a number or a string (e.g. `sleep_start` in `baselines.assess()`).
public enum FlexibleJSONScalar: Codable, Equatable, Sendable {
    case number(Double)
    case string(String)

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if let n = try? container.decode(Double.self) {
            self = .number(n)
        } else if let s = try? container.decode(String.self) {
            self = .string(s)
        } else {
            throw DecodingError.typeMismatch(
                FlexibleJSONScalar.self,
                DecodingError.Context(codingPath: decoder.codingPath, debugDescription: "Expected number or string")
            )
        }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .number(let n): try container.encode(n)
        case .string(let s): try container.encode(s)
        }
    }

    public var doubleValue: Double? {
        if case .number(let n) = self { return n }
        return nil
    }

    public var stringValue: String {
        switch self {
        case .number(let n):
            return n.truncatingRemainder(dividingBy: 1) == 0 ? String(Int(n)) : String(n)
        case .string(let s):
            return s
        }
    }
}

// MARK: - Shared Formatters

public enum Formatters {
    public static func hoursMinutes(_ hours: Double?) -> String {
        guard let (h, m) = hoursMinutesParts(hours) else { return "-" }
        return "\(h)h \(String(format: "%02d", m))m"
    }

    public static func hoursMinutesParts(_ hours: Double?) -> (Int, Int)? {
        guard let hours, hours.isFinite else { return nil }
        let totalMin = Int((hours * 60.0).rounded())
        return (totalMin / 60, totalMin % 60)
    }

    public static func minutes(_ mins: Double?) -> String {
        guard let mins, mins >= 0 else { return "-" }
        let total = Int(mins.rounded())
        if total >= 60 {
            return "\(total / 60)h \(String(format: "%02d", total % 60))m"
        }
        return "\(total)m"
    }

    public static func number(_ value: Double?, decimals: Int = 0, suffix: String = "") -> String {
        guard let value, value.isFinite else { return "-" }
        return String(format: "%.\(decimals)f%@", value, suffix)
    }

    public static func integer(_ value: Int?, suffix: String = "") -> String {
        guard let value else { return "-" }
        let formatted = NumberFormatter.localizedString(from: NSNumber(value: value), number: .decimal)
        return "\(formatted)\(suffix)"
    }

    public static func shortDate(_ iso: String) -> String {
        guard let date = parseISODate(iso) else { return iso }
        let f = DateFormatter()
        f.dateFormat = "EEE, MMM d"
        return f.string(from: date)
    }

    public static func shortDateTime(_ unix: Int) -> String {
        Date(timeIntervalSince1970: TimeInterval(unix))
            .formatted(.dateTime.month(.abbreviated).day().hour().minute())
    }

    public static func longDate(_ iso: String) -> String {
        guard let date = parseISODate(iso) else { return iso }
        let f = DateFormatter()
        f.dateFormat = "EEEE, MMMM d"
        return f.string(from: date)
    }

    public static func parseISOTimestamp(_ iso: String?) -> Date? {
        guard let iso, !iso.isEmpty else { return nil }
        let withFrac = ISO8601DateFormatter()
        withFrac.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = withFrac.date(from: iso) { return d }
        let plain = ISO8601DateFormatter()
        plain.formatOptions = [.withInternetDateTime]
        return plain.date(from: iso)
    }

    public static func lastSyncStatusLabel(isSyncing: Bool, lastSync: String?, now: Date = Date()) -> String {
        if isSyncing { return "Syncing…" }
        guard let lastSync, !lastSync.isEmpty else { return "Never synced" }
        return "Synced \(relativeISO(lastSync, now: now))"
    }

    /// Formats an ISO-8601 timestamp relative to `now` (e.g., "Just now", "12 min ago", "2h ago", "Yesterday").
    public static func relativeISO(_ iso: String?, now: Date = Date()) -> String {
        guard let iso, !iso.isEmpty else { return "Never" }
        guard let date = parseISOTimestamp(iso) else { return iso }
        let delta = now.timeIntervalSince(date)
        if delta < 0 {
            let ahead = abs(delta)
            if ahead < 60 { return "In <1 min" }
            if ahead < 3600 { return "In \(Int((ahead / 60).rounded())) min" }
            return "In \(Int((ahead / 3600).rounded()))h"
        }
        if delta < 45 { return "Just now" }
        if delta < 3600 {
            let m = max(1, Int((delta / 60).rounded()))
            return "\(m) min ago"
        }
        if delta < 86_400 {
            let h = Int((delta / 3600).rounded())
            return "\(h)h ago"
        }
        let days = Int((delta / 86_400).rounded())
        if days == 1 { return "Yesterday" }
        if days < 14 { return "\(days)d ago" }
        let f = DateFormatter()
        f.dateStyle = .medium
        f.timeStyle = .none
        return f.string(from: date)
    }

    public static func parseISODate(_ iso: String) -> Date? {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f.date(from: iso)
    }
}

// MARK: - Status (`offbeat status --json`)

public struct StatusDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let strap: StrapStatus?
    public let database: DatabaseStatus?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, strap, database
    }

    public init(
        schemaVersion: Int = 1,
        command: String = "status",
        ok: Bool,
        error: CLIErrorPayload? = nil,
        strap: StrapStatus? = nil,
        database: DatabaseStatus? = nil
    ) {
        self.schemaVersion = schemaVersion
        self.command = command
        self.ok = ok
        self.error = error
        self.strap = strap
        self.database = database
    }
}

public struct StrapStatus: Codable, Equatable, Sendable {
    public let name: String?
    public let batteryPct: Double?
    public let firmware: String?
    public let unsyncedHours: Double?
    public let memoryDays: Int?

    enum CodingKeys: String, CodingKey {
        case name
        case batteryPct = "battery_pct"
        case firmware
        case unsyncedHours = "unsynced_hours"
        case memoryDays = "memory_days"
    }

    public init(name: String?, batteryPct: Double?, firmware: String?, unsyncedHours: Double?, memoryDays: Int?) {
        self.name = name
        self.batteryPct = batteryPct
        self.firmware = firmware
        self.unsyncedHours = unsyncedHours
        self.memoryDays = memoryDays
    }
}

public struct DatabaseStatus: Codable, Equatable, Sendable {
    public let path: String
    public let exists: Bool
    public let lastSync: String?
    public let dataStart: String?
    public let dataEnd: String?
    public let counts: DatabaseCounts?

    enum CodingKeys: String, CodingKey {
        case path, exists, counts
        case lastSync = "last_sync"
        case dataStart = "data_start"
        case dataEnd = "data_end"
    }

    public init(path: String, exists: Bool, lastSync: String?, dataStart: String?, dataEnd: String?, counts: DatabaseCounts?) {
        self.path = path
        self.exists = exists
        self.lastSync = lastSync
        self.dataStart = dataStart
        self.dataEnd = dataEnd
        self.counts = counts
    }
}

public struct DatabaseCounts: Codable, Equatable, Sendable {
    public let biometricRecords: Int
    public let rawFrames: Int
    public let syncs: Int
    public let whoopCycles: Int
    public let whoopSleeps: Int
    public let whoopWorkouts: Int
    public let whoopJournal: Int

    enum CodingKeys: String, CodingKey {
        case biometricRecords = "biometric_records"
        case rawFrames = "raw_frames"
        case syncs
        case whoopCycles = "whoop_cycles"
        case whoopSleeps = "whoop_sleeps"
        case whoopWorkouts = "whoop_workouts"
        case whoopJournal = "whoop_journal"
    }

    public init(
        biometricRecords: Int = 0,
        rawFrames: Int = 0,
        syncs: Int = 0,
        whoopCycles: Int = 0,
        whoopSleeps: Int = 0,
        whoopWorkouts: Int = 0,
        whoopJournal: Int = 0
    ) {
        self.biometricRecords = biometricRecords
        self.rawFrames = rawFrames
        self.syncs = syncs
        self.whoopCycles = whoopCycles
        self.whoopSleeps = whoopSleeps
        self.whoopWorkouts = whoopWorkouts
        self.whoopJournal = whoopJournal
    }
}

// MARK: - Sync (`offbeat sync --json`)

public struct SyncDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let strapName: String?
    public let complete: Bool
    public let chunks: Int
    public let newRecords: Int
    public let seconds: Double?
    public let newestRecord: String?
    public let skipped: String?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, complete, chunks, seconds, skipped
        case strapName = "strap_name"
        case newRecords = "new_records"
        case newestRecord = "newest_record"
    }
}

// MARK: - Sync progress (`sync --json` NDJSON on stderr)

public struct SyncProgressEvent: Codable, Equatable, Sendable {
    public let type: String
    public let phase: String?
    public let strapName: String?
    public let chunks: Int?
    public let records: Int?
    public let newest: Int?

    enum CodingKeys: String, CodingKey {
        case type, phase, chunks, records, newest
        case strapName = "strap_name"
    }

    public static func parse(line: String) -> SyncProgressEvent? {
        guard let event = try? JSONDecoder().decode(SyncProgressEvent.self, from: Data(line.utf8)),
              event.type == "sync_progress" else { return nil }
        return event
    }

    public var statusMessage: String? {
        switch phase {
        case "connected":
            return strapName.map { "Connected to \($0). Syncing…" } ?? "Syncing…"
        case "downloading":
            var parts: [String] = []
            if let records { parts.append("\(Formatters.integer(records)) new records") }
            if let newest { parts.append("up to \(Formatters.shortDateTime(newest))") }
            return parts.isEmpty ? "Syncing…" : "Syncing… " + parts.joined(separator: " · ")
        default:
            return nil
        }
    }
}

// MARK: - Report & Personal Normals (`offbeat report --json [--with-normals]`)

public struct ReportDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let daysRequested: Int?
    public let days: [DayMetric]
    public let normals: [DayNormal]?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, days, normals
        case daysRequested = "days_requested"
    }

    public init(
        schemaVersion: Int = 1,
        command: String = "report",
        ok: Bool = true,
        error: CLIErrorPayload? = nil,
        daysRequested: Int? = nil,
        days: [DayMetric] = [],
        normals: [DayNormal]? = nil
    ) {
        self.schemaVersion = schemaVersion
        self.command = command
        self.ok = ok
        self.error = error
        self.daysRequested = daysRequested
        self.days = days
        self.normals = normals
    }
}

public struct DayNormal: Codable, Identifiable, Equatable, Sendable {
    public var id: String { date }
    public let date: String
    public let source: String?
    public let metrics: [String: NormalMetricEntry]
    public let flags: [HealthMonitorFlag]

    public init(
        date: String,
        source: String? = nil,
        metrics: [String: NormalMetricEntry] = [:],
        flags: [HealthMonitorFlag] = []
    ) {
        self.date = date
        self.source = source
        self.metrics = metrics
        self.flags = flags
    }
}

public struct NormalMetricEntry: Codable, Equatable, Sendable {
    public let value: FlexibleJSONScalar?
    public let n: Int
    public let baseline: FlexibleJSONScalar?
    public let delta: Double?
    public let z: Double?
    public let direction: String?
    public let unusual: Bool
    public let note: String?

    public init(
        value: FlexibleJSONScalar? = nil,
        n: Int = 0,
        baseline: FlexibleJSONScalar? = nil,
        delta: Double? = nil,
        z: Double? = nil,
        direction: String? = nil,
        unusual: Bool = false,
        note: String? = nil
    ) {
        self.value = value
        self.n = n
        self.baseline = baseline
        self.delta = delta
        self.z = z
        self.direction = direction
        self.unusual = unusual
        self.note = note
    }
}

public enum RecoveryBand: String, CaseIterable, Identifiable, Sendable {
    case recovered = "Recovered"
    case steady = "Steady"
    case runDown = "Run down"

    public var id: String { rawValue }
}

public struct DayMetric: Codable, Identifiable, Equatable, Sendable {
    public var id: String { date }

    public let date: String
    public let sleepStart: String?
    public let sleepEnd: String?
    public let asleepH: Double?
    public let sleepNeedH: Double?
    public let hrvMs: Double?
    public let restingHr: Double?
    public let maxHr: Int?
    public let skinTempC: Double?
    public let spo2Pct: Double?
    public let sleepPerf: Double?
    public let recovery: Double?
    public let strain: Double?
    public let steps: Int?
    public let coverageH: Double?
    public let source: String?
    public let recoveryModel: String?
    public let wakeMin: Double?
    public let lightMin: Double?
    public let deepMin: Double?
    public let remMin: Double?
    public let stagesModel: String?

    enum CodingKeys: String, CodingKey {
        case date, recovery, strain, steps, source
        case sleepStart = "sleep_start"
        case sleepEnd = "sleep_end"
        case asleepH = "asleep_h"
        case sleepNeedH = "sleep_need_h"
        case hrvMs = "hrv_ms"
        case restingHr = "resting_hr"
        case maxHr = "max_hr"
        case skinTempC = "skin_temp_c"
        case spo2Pct = "spo2_pct"
        case sleepPerf = "sleep_perf"
        case coverageH = "coverage_h"
        case recoveryModel = "recovery_model"
        case wakeMin = "wake_min"
        case lightMin = "light_min"
        case deepMin = "deep_min"
        case remMin = "rem_min"
        case stagesModel = "stages_model"
    }

    public init(
        date: String,
        sleepStart: String? = nil,
        sleepEnd: String? = nil,
        asleepH: Double? = nil,
        sleepNeedH: Double? = nil,
        hrvMs: Double? = nil,
        restingHr: Double? = nil,
        maxHr: Int? = nil,
        skinTempC: Double? = nil,
        spo2Pct: Double? = nil,
        sleepPerf: Double? = nil,
        recovery: Double? = nil,
        strain: Double? = nil,
        steps: Int? = nil,
        coverageH: Double? = nil,
        source: String? = nil,
        recoveryModel: String? = nil,
        wakeMin: Double? = nil,
        lightMin: Double? = nil,
        deepMin: Double? = nil,
        remMin: Double? = nil,
        stagesModel: String? = nil
    ) {
        self.date = date
        self.sleepStart = sleepStart
        self.sleepEnd = sleepEnd
        self.asleepH = asleepH
        self.sleepNeedH = sleepNeedH
        self.hrvMs = hrvMs
        self.restingHr = restingHr
        self.maxHr = maxHr
        self.skinTempC = skinTempC
        self.spo2Pct = spo2Pct
        self.sleepPerf = sleepPerf
        self.recovery = recovery
        self.strain = strain
        self.steps = steps
        self.coverageH = coverageH
        self.source = source
        self.recoveryModel = recoveryModel
        self.wakeMin = wakeMin
        self.lightMin = lightMin
        self.deepMin = deepMin
        self.remMin = remMin
        self.stagesModel = stagesModel
    }

    public var recoveryBand: RecoveryBand? {
        guard let recovery else { return nil }
        if recovery >= 67 { return .recovered }
        if recovery >= 34 { return .steady }
        return .runDown
    }

    public var hasData: Bool {
        source != nil || recovery != nil || asleepH != nil || hrvMs != nil || restingHr != nil || strain != nil
    }

    public var hasSleepStages: Bool {
        (deepMin ?? 0) + (remMin ?? 0) + (lightMin ?? 0) + (wakeMin ?? 0) > 0
    }

    public var parsedDate: Date? {
        Formatters.parseISODate(date)
    }
}

// MARK: - Day Detail (`offbeat day YYYY-MM-DD --json`)

public struct DayDetailDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let date: String?
    public let minutes: [MinutePoint]
    public let activities: [WorkoutSummary]
    public let sportCatalog: [String]
    public let stages: SleepStagesDetail?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, date, minutes, activities, stages
        case sportCatalog = "sport_catalog"
    }

    public init(
        schemaVersion: Int = 1,
        command: String = "day",
        ok: Bool = true,
        error: CLIErrorPayload? = nil,
        date: String? = nil,
        minutes: [MinutePoint] = [],
        activities: [WorkoutSummary] = [],
        sportCatalog: [String] = [],
        stages: SleepStagesDetail? = nil
    ) {
        self.schemaVersion = schemaVersion
        self.command = command
        self.ok = ok
        self.error = error
        self.date = date
        self.minutes = minutes
        self.activities = activities
        self.sportCatalog = sportCatalog
        self.stages = stages
    }
}

public struct MinutePoint: Codable, Identifiable, Equatable, Sendable {
    public var id: Int { t }
    public let t: Int
    public let hr: Int?
    public let state: String?
    public let stage: String?

    public init(t: Int, hr: Int?, state: String?, stage: String? = nil) {
        self.t = t
        self.hr = hr
        self.state = state
        self.stage = stage
    }
}

public struct SleepStagesDetail: Codable, Equatable, Sendable {
    public let date: String
    public let available: Bool
    public let personalized: Bool?
    public let model: String?
    public let epochSeconds: Int?
    public let sleepStart: Int?
    public let sleepEnd: Int?
    public let totalsMin: SleepStageTotals?
    public let priors: SleepStageTotals?
    public let personalNights: Int?
    public let epochs: [SleepStageEpoch]

    enum CodingKeys: String, CodingKey {
        case date, available, personalized, model, priors, epochs
        case epochSeconds = "epoch_seconds"
        case sleepStart = "sleep_start"
        case sleepEnd = "sleep_end"
        case totalsMin = "totals_min"
        case personalNights = "personal_nights"
    }

    public init(
        date: String,
        available: Bool,
        personalized: Bool? = nil,
        model: String? = nil,
        epochSeconds: Int? = 30,
        sleepStart: Int? = nil,
        sleepEnd: Int? = nil,
        totalsMin: SleepStageTotals? = nil,
        priors: SleepStageTotals? = nil,
        personalNights: Int? = nil,
        epochs: [SleepStageEpoch] = []
    ) {
        self.date = date
        self.available = available
        self.personalized = personalized
        self.model = model
        self.epochSeconds = epochSeconds
        self.sleepStart = sleepStart
        self.sleepEnd = sleepEnd
        self.totalsMin = totalsMin
        self.priors = priors
        self.personalNights = personalNights
        self.epochs = epochs
    }
}

public struct SleepStageTotals: Codable, Equatable, Sendable {
    public let wake: Double?
    public let light: Double?
    public let deep: Double?
    public let rem: Double?

    public init(wake: Double? = nil, light: Double? = nil, deep: Double? = nil, rem: Double? = nil) {
        self.wake = wake
        self.light = light
        self.deep = deep
        self.rem = rem
    }
}

public struct SleepStageEpoch: Codable, Identifiable, Equatable, Sendable {
    public var id: Int { t }
    public let t: Int
    public let stage: String
    public let probs: SleepStageTotals?

    public init(t: Int, stage: String, probs: SleepStageTotals? = nil) {
        self.t = t
        self.stage = stage
        self.probs = probs
    }
}

// MARK: - Life (`offbeat life --json`) — all 14 sections

public struct LifeOverview: Codable, Equatable, Sendable {
    public let demo: Bool?
    public let date: String?
    public let profile: UserProfile?
    public let healthMonitor: HealthMonitor?
    public let vo2Max: VO2MaxSummary?
    public let healthspan: HealthspanSummary?
    public let hrZones: HRZonesSection?
    public let calories: CaloriesSummary?
    public let stress: StressSummary?
    public let sleepCoach: SleepCoachSummary?
    public let strainTarget: StrainTargetSummary?
    public let workouts: [WorkoutSummary]?
    public let sportCatalog: [String]?
    public let respiratoryRate: RespiratoryRateSection?
    public let journal: JournalSection?
    public let reports: PeriodReportsSection?
    public let cycle: CycleInsights?

    enum CodingKeys: String, CodingKey {
        case demo, date, profile, healthspan, calories, stress, workouts, journal, reports, cycle
        case healthMonitor = "health_monitor"
        case vo2Max = "vo2_max"
        case hrZones = "hr_zones"
        case sleepCoach = "sleep_coach"
        case strainTarget = "strain_target"
        case sportCatalog = "sport_catalog"
        case respiratoryRate = "respiratory_rate"
    }

    public init(
        demo: Bool? = nil,
        date: String? = nil,
        profile: UserProfile? = nil,
        healthMonitor: HealthMonitor? = nil,
        vo2Max: VO2MaxSummary? = nil,
        healthspan: HealthspanSummary? = nil,
        hrZones: HRZonesSection? = nil,
        calories: CaloriesSummary? = nil,
        stress: StressSummary? = nil,
        sleepCoach: SleepCoachSummary? = nil,
        strainTarget: StrainTargetSummary? = nil,
        workouts: [WorkoutSummary]? = nil,
        sportCatalog: [String]? = nil,
        respiratoryRate: RespiratoryRateSection? = nil,
        journal: JournalSection? = nil,
        reports: PeriodReportsSection? = nil,
        cycle: CycleInsights? = nil
    ) {
        self.demo = demo
        self.date = date
        self.profile = profile
        self.healthMonitor = healthMonitor
        self.vo2Max = vo2Max
        self.healthspan = healthspan
        self.hrZones = hrZones
        self.calories = calories
        self.stress = stress
        self.sleepCoach = sleepCoach
        self.strainTarget = strainTarget
        self.workouts = workouts
        self.sportCatalog = sportCatalog
        self.respiratoryRate = respiratoryRate
        self.journal = journal
        self.reports = reports
        self.cycle = cycle
    }
}

public struct UserProfile: Codable, Equatable, Sendable {
    public let birthYear: Int?
    public let age: Int?
    public let sex: String?
    public let heightCm: Double?
    public let weightKg: Double?
    public let maxHr: Int?
    public let sleepBaselineH: Double?
    public let wakeTime: String?
    public let cycleTracking: Bool?
    public let effectiveAge: Int?
    public let bmi: Double?
    public let bmrKcal: Double?
    public let empty: Bool?

    enum CodingKeys: String, CodingKey {
        case age, sex, bmi, empty
        case birthYear = "birth_year"
        case heightCm = "height_cm"
        case weightKg = "weight_kg"
        case maxHr = "max_hr"
        case sleepBaselineH = "sleep_baseline_h"
        case wakeTime = "wake_time"
        case cycleTracking = "cycle_tracking"
        case effectiveAge = "effective_age"
        case bmrKcal = "bmr_kcal"
    }

    public init(
        birthYear: Int? = nil,
        age: Int? = nil,
        sex: String? = nil,
        heightCm: Double? = nil,
        weightKg: Double? = nil,
        maxHr: Int? = nil,
        sleepBaselineH: Double? = nil,
        wakeTime: String? = nil,
        cycleTracking: Bool? = nil,
        effectiveAge: Int? = nil,
        bmi: Double? = nil,
        bmrKcal: Double? = nil,
        empty: Bool? = nil
    ) {
        self.birthYear = birthYear
        self.age = age
        self.sex = sex
        self.heightCm = heightCm
        self.weightKg = weightKg
        self.maxHr = maxHr
        self.sleepBaselineH = sleepBaselineH
        self.wakeTime = wakeTime
        self.cycleTracking = cycleTracking
        self.effectiveAge = effectiveAge
        self.bmi = bmi
        self.bmrKcal = bmrKcal
        self.empty = empty
    }
}

public struct HealthMonitorFlag: Codable, Identifiable, Equatable, Sendable {
    public let id: String
    public let signals: [String]?
    public let text: String

    public init(id: String, signals: [String]? = nil, text: String) {
        self.id = id
        self.signals = signals
        self.text = text
    }
}

public struct HealthMonitor: Codable, Equatable, Sendable {
    public let available: Bool
    public let date: String?
    public let source: String?
    public let inRangeCount: Int?
    public let outOfRangeCount: Int?
    public let statusSummary: String
    public let vitals: [HealthVital]
    public let flags: [HealthMonitorFlag]?
    public let method: String?
    public let disclaimer: String?

    enum CodingKeys: String, CodingKey {
        case available, date, source, vitals, flags, method, disclaimer
        case inRangeCount = "in_range_count"
        case outOfRangeCount = "out_of_range_count"
        case statusSummary = "status_summary"
    }

    public init(
        available: Bool,
        date: String? = nil,
        source: String? = nil,
        inRangeCount: Int? = nil,
        outOfRangeCount: Int? = nil,
        statusSummary: String,
        vitals: [HealthVital],
        flags: [HealthMonitorFlag]? = nil,
        method: String? = nil,
        disclaimer: String? = nil
    ) {
        self.available = available
        self.date = date
        self.source = source
        self.inRangeCount = inRangeCount
        self.outOfRangeCount = outOfRangeCount
        self.statusSummary = statusSummary
        self.vitals = vitals
        self.flags = flags
        self.method = method
        self.disclaimer = disclaimer
    }
}

public struct HealthVital: Codable, Identifiable, Equatable, Sendable {
    public var id: String { key }
    public let key: String
    public let label: String
    public let unit: String?
    public let value: Double?
    public let baseline: Double?
    public let delta: Double?
    public let z: Double?
    public let n: Int?
    public let status: String
    public let note: String?
    public let source: String?

    public init(
        key: String,
        label: String,
        unit: String? = nil,
        value: Double? = nil,
        baseline: Double? = nil,
        delta: Double? = nil,
        z: Double? = nil,
        n: Int? = nil,
        status: String,
        note: String? = nil,
        source: String? = nil
    ) {
        self.key = key
        self.label = label
        self.unit = unit
        self.value = value
        self.baseline = baseline
        self.delta = delta
        self.z = z
        self.n = n
        self.status = status
        self.note = note
        self.source = source
    }
}

public struct MaxHRInfo: Codable, Equatable, Sendable {
    public let maxHr: Int?
    public let source: String?
    public let method: String?

    enum CodingKeys: String, CodingKey {
        case source, method
        case maxHr = "max_hr"
    }
}

public struct VO2Cutoffs: Codable, Equatable, Sendable {
    public let fair: Double?
    public let good: Double?
    public let excellent: Double?
    public let superior: Double?
}

public struct VO2Category: Codable, Equatable, Sendable {
    public let label: String
    public let referenceGood: Double?
    public let cutoffs: VO2Cutoffs?
    public let ageUsed: Int?
    public let sexUsed: String?

    enum CodingKeys: String, CodingKey {
        case label, cutoffs
        case referenceGood = "reference_good"
        case ageUsed = "age_used"
        case sexUsed = "sex_used"
    }

    public init(
        label: String,
        referenceGood: Double? = nil,
        cutoffs: VO2Cutoffs? = nil,
        ageUsed: Int? = nil,
        sexUsed: String? = nil
    ) {
        self.label = label
        self.referenceGood = referenceGood
        self.cutoffs = cutoffs
        self.ageUsed = ageUsed
        self.sexUsed = sexUsed
    }
}

public struct VO2SeriesPoint: Codable, Identifiable, Equatable, Sendable {
    public var id: String { date }
    public let date: String
    public let vo2Max: Double?
    public let uth2004: Double?
    public let nes2011: Double?
    public let rhrNorm: Double?

    enum CodingKeys: String, CodingKey {
        case date
        case vo2Max = "vo2_max"
        case uth2004 = "uth_2004"
        case nes2011 = "nes_2011"
        case rhrNorm = "rhr_norm"
    }

    public init(date: String, vo2Max: Double?, uth2004: Double? = nil, nes2011: Double? = nil, rhrNorm: Double? = nil) {
        self.date = date
        self.vo2Max = vo2Max
        self.uth2004 = uth2004
        self.nes2011 = nes2011
        self.rhrNorm = rhrNorm
    }
}

public struct VO2MaxSummary: Codable, Equatable, Sendable {
    public let available: Bool
    public let value: Double?
    public let unit: String?
    public let method: String?
    public let methodNote: String?
    public let uth2004: Double?
    public let nes2011: Double?
    public let rhrNorm: Double?
    public let maxHrInfo: MaxHRInfo?
    public let category: VO2Category?
    public let delta30d: Double?
    public let series: [VO2SeriesPoint]?
    public let reason: String?
    public let disclaimer: String?

    enum CodingKeys: String, CodingKey {
        case available, value, unit, method, category, series, reason, disclaimer
        case methodNote = "method_note"
        case uth2004 = "uth_2004"
        case nes2011 = "nes_2011"
        case rhrNorm = "rhr_norm"
        case maxHrInfo = "max_hr_info"
        case delta30d = "delta_30d"
    }

    public init(
        available: Bool,
        value: Double? = nil,
        unit: String? = "mL/kg/min",
        method: String? = nil,
        category: VO2Category? = nil,
        delta30d: Double? = nil,
        methodNote: String? = nil,
        uth2004: Double? = nil,
        nes2011: Double? = nil,
        rhrNorm: Double? = nil,
        maxHrInfo: MaxHRInfo? = nil,
        series: [VO2SeriesPoint]? = nil,
        reason: String? = nil,
        disclaimer: String? = nil
    ) {
        self.available = available
        self.value = value
        self.unit = unit
        self.method = method
        self.category = category
        self.delta30d = delta30d
        self.methodNote = methodNote
        self.uth2004 = uth2004
        self.nes2011 = nes2011
        self.rhrNorm = rhrNorm
        self.maxHrInfo = maxHrInfo
        self.series = series
        self.reason = reason
        self.disclaimer = disclaimer
    }
}

public struct HealthspanFactor: Codable, Identifiable, Equatable, Sendable {
    public var id: String { key }
    public let key: String
    public let label: String
    public let value: Double?
    public let unit: String?
    public let target: String?
    public let logHr: Double?
    public let yearsImpact: Double?
    public let citation: String?

    enum CodingKeys: String, CodingKey {
        case key, label, value, unit, target, citation
        case logHr = "log_hr"
        case yearsImpact = "years_impact"
    }

    public init(
        key: String,
        label: String,
        value: Double? = nil,
        unit: String? = nil,
        target: String? = nil,
        logHr: Double? = nil,
        yearsImpact: Double? = nil,
        citation: String? = nil
    ) {
        self.key = key
        self.label = label
        self.value = value
        self.unit = unit
        self.target = target
        self.logHr = logHr
        self.yearsImpact = yearsImpact
        self.citation = citation
    }
}

public struct HealthspanSummary: Codable, Equatable, Sendable {
    public let available: Bool
    public let offbeatAge: Double?
    public let chronologicalAge: Int?
    public let ageOffsetYears: Double?
    public let paceOfAging: Double?
    public let paceNote: String?
    public let factorsUsed: Int?
    public let factorsPossible: Int?
    public let factors: [HealthspanFactor]?
    public let combiningRule: String?
    public let profileHint: String?
    public let reason: String?
    public let disclaimer: String?

    enum CodingKeys: String, CodingKey {
        case available, factors, reason, disclaimer
        case offbeatAge = "offbeat_age"
        case chronologicalAge = "chronological_age"
        case ageOffsetYears = "age_offset_years"
        case paceOfAging = "pace_of_aging"
        case paceNote = "pace_note"
        case factorsUsed = "factors_used"
        case factorsPossible = "factors_possible"
        case combiningRule = "combining_rule"
        case profileHint = "profile_hint"
    }

    public init(
        available: Bool,
        offbeatAge: Double? = nil,
        chronologicalAge: Int? = nil,
        ageOffsetYears: Double? = nil,
        paceOfAging: Double? = nil,
        paceNote: String? = nil,
        factorsUsed: Int? = nil,
        factorsPossible: Int? = nil,
        factors: [HealthspanFactor]? = nil,
        combiningRule: String? = nil,
        profileHint: String? = nil,
        reason: String? = nil,
        disclaimer: String? = nil
    ) {
        self.available = available
        self.offbeatAge = offbeatAge
        self.chronologicalAge = chronologicalAge
        self.ageOffsetYears = ageOffsetYears
        self.paceOfAging = paceOfAging
        self.paceNote = paceNote
        self.factorsUsed = factorsUsed
        self.factorsPossible = factorsPossible
        self.factors = factors
        self.combiningRule = combiningRule
        self.profileHint = profileHint
        self.reason = reason
        self.disclaimer = disclaimer
    }
}

public struct StrainTargetSummary: Codable, Equatable, Sendable {
    public let available: Bool
    public let recovery: Double?
    public let zone: String?
    public let label: String?
    public let targetMin: Double?
    public let targetMax: Double?
    public let currentStrain: Double?
    public let status: String?
    public let guidance: String?
    public let method: String?
    public let disclaimer: String?

    enum CodingKeys: String, CodingKey {
        case available, recovery, zone, label, status, guidance, method, disclaimer
        case targetMin = "target_min"
        case targetMax = "target_max"
        case currentStrain = "current_strain"
    }

    public init(
        available: Bool,
        recovery: Double? = nil,
        zone: String? = nil,
        label: String? = nil,
        targetMin: Double? = nil,
        targetMax: Double? = nil,
        currentStrain: Double? = nil,
        status: String? = nil,
        guidance: String? = nil,
        method: String? = nil,
        disclaimer: String? = nil
    ) {
        self.available = available
        self.recovery = recovery
        self.zone = zone
        self.label = label
        self.targetMin = targetMin
        self.targetMax = targetMax
        self.currentStrain = currentStrain
        self.status = status
        self.guidance = guidance
        self.method = method
        self.disclaimer = disclaimer
    }
}

public struct CaloriesSummary: Codable, Equatable, Sendable {
    public let available: Bool
    public let totalKcal: Int?
    public let bmrKcal: Int?
    public let activeKcal: Int?
    public let partial: Bool?
    public let source: String?
    public let reason: String?
    public let method: String?
    public let disclaimer: String?

    enum CodingKeys: String, CodingKey {
        case available, partial, source, reason, method, disclaimer
        case totalKcal = "total_kcal"
        case bmrKcal = "bmr_kcal"
        case activeKcal = "active_kcal"
    }

    public init(
        available: Bool,
        totalKcal: Int? = nil,
        bmrKcal: Int? = nil,
        activeKcal: Int? = nil,
        partial: Bool? = nil,
        source: String? = nil,
        reason: String? = nil,
        method: String? = nil,
        disclaimer: String? = nil
    ) {
        self.available = available
        self.totalKcal = totalKcal
        self.bmrKcal = bmrKcal
        self.activeKcal = activeKcal
        self.partial = partial
        self.source = source
        self.reason = reason
        self.method = method
        self.disclaimer = disclaimer
    }
}

public struct HRZoneBand: Codable, Identifiable, Equatable, Sendable {
    public var id: Int { zone }
    public let zone: Int
    public let name: String
    public let pctMin: Int?
    public let pctMax: Int?
    public let bpmMin: Int
    public let bpmMax: Int

    enum CodingKeys: String, CodingKey {
        case zone, name
        case pctMin = "pct_min"
        case pctMax = "pct_max"
        case bpmMin = "bpm_min"
        case bpmMax = "bpm_max"
    }

    public init(zone: Int, name: String, pctMin: Int? = nil, pctMax: Int? = nil, bpmMin: Int, bpmMax: Int) {
        self.zone = zone
        self.name = name
        self.pctMin = pctMin
        self.pctMax = pctMax
        self.bpmMin = bpmMin
        self.bpmMax = bpmMax
    }
}

public struct HRZoneBoundaries: Codable, Equatable, Sendable {
    public let method: String?
    public let methodNote: String?
    public let hrMax: Int?
    public let rhr: Double?
    public let zones: [HRZoneBand]?

    enum CodingKeys: String, CodingKey {
        case method, rhr, zones
        case methodNote = "method_note"
        case hrMax = "hr_max"
    }

    public init(method: String? = nil, methodNote: String? = nil, hrMax: Int? = nil, rhr: Double? = nil, zones: [HRZoneBand]? = nil) {
        self.method = method
        self.methodNote = methodNote
        self.hrMax = hrMax
        self.rhr = rhr
        self.zones = zones
    }
}

public struct HRZonesDay: Codable, Equatable, Sendable {
    public let available: Bool
    public let zones: [String: Double]?
    public let z13Min: Double?
    public let z45Min: Double?
    public let totalActiveMin: Double?

    enum CodingKeys: String, CodingKey {
        case available, zones
        case z13Min = "z1_3_min"
        case z45Min = "z4_5_min"
        case totalActiveMin = "total_active_min"
    }

    public init(available: Bool, zones: [String: Double]? = nil, z13Min: Double? = nil, z45Min: Double? = nil, totalActiveMin: Double? = nil) {
        self.available = available
        self.zones = zones
        self.z13Min = z13Min
        self.z45Min = z45Min
        self.totalActiveMin = totalActiveMin
    }
}

public struct HRZonesSection: Codable, Equatable, Sendable {
    public let boundaries: HRZoneBoundaries?
    public let day: HRZonesDay?
    public let weeklyZ13Min: Double?
    public let weeklyZ45Min: Double?
    public let disclaimer: String?

    enum CodingKeys: String, CodingKey {
        case boundaries, day, disclaimer
        case weeklyZ13Min = "weekly_z1_3_min"
        case weeklyZ45Min = "weekly_z4_5_min"
    }

    public init(
        boundaries: HRZoneBoundaries? = nil,
        day: HRZonesDay? = nil,
        weeklyZ13Min: Double? = nil,
        weeklyZ45Min: Double? = nil,
        disclaimer: String? = nil
    ) {
        self.boundaries = boundaries
        self.day = day
        self.weeklyZ13Min = weeklyZ13Min
        self.weeklyZ45Min = weeklyZ45Min
        self.disclaimer = disclaimer
    }
}

public struct StressPoint: Codable, Identifiable, Equatable, Sendable {
    public var id: Int { t }
    public let t: Int
    public let score: Double?
    public let zone: String?
    public let hr: Int?
    public let hrvMs: Double?
    public let state: String?

    enum CodingKeys: String, CodingKey {
        case t, score, zone, hr, state
        case hrvMs = "hrv_ms"
    }

    public init(t: Int, score: Double? = nil, zone: String? = nil, hr: Int? = nil, hrvMs: Double? = nil, state: String? = nil) {
        self.t = t
        self.score = score
        self.zone = zone
        self.hr = hr
        self.hrvMs = hrvMs
        self.state = state
    }
}

public struct StressSummary: Codable, Equatable, Sendable {
    public let available: Bool
    public let date: String?
    public let avgScore: Double?
    public let peakScore: Double?
    public let lowMin: Int?
    public let mediumMin: Int?
    public let highMin: Int?
    public let activityMin: Int?
    public let baselineSource: String?
    public let rhrAnchorBpm: Double?
    public let hrvAnchorMs: Double?
    public let points: [StressPoint]?
    public let method: String?
    public let disclaimer: String?

    enum CodingKeys: String, CodingKey {
        case available, date, points, method, disclaimer
        case avgScore = "avg_score"
        case peakScore = "peak_score"
        case lowMin = "low_min"
        case mediumMin = "medium_min"
        case highMin = "high_min"
        case activityMin = "activity_min"
        case baselineSource = "baseline_source"
        case rhrAnchorBpm = "rhr_anchor_bpm"
        case hrvAnchorMs = "hrv_anchor_ms"
    }

    public init(
        available: Bool,
        date: String? = nil,
        avgScore: Double? = nil,
        peakScore: Double? = nil,
        lowMin: Int? = nil,
        mediumMin: Int? = nil,
        highMin: Int? = nil,
        activityMin: Int? = nil,
        baselineSource: String? = nil,
        rhrAnchorBpm: Double? = nil,
        hrvAnchorMs: Double? = nil,
        points: [StressPoint]? = nil,
        method: String? = nil,
        disclaimer: String? = nil
    ) {
        self.available = available
        self.date = date
        self.avgScore = avgScore
        self.peakScore = peakScore
        self.lowMin = lowMin
        self.mediumMin = mediumMin
        self.highMin = highMin
        self.activityMin = activityMin
        self.baselineSource = baselineSource
        self.rhrAnchorBpm = rhrAnchorBpm
        self.hrvAnchorMs = hrvAnchorMs
        self.points = points
        self.method = method
        self.disclaimer = disclaimer
    }
}

public struct SleepCoachDayPoint: Codable, Identifiable, Equatable, Sendable {
    public var id: String { date }
    public let date: String
    public let needH: Double?
    public let asleepH: Double?
    public let debtH: Double?

    enum CodingKeys: String, CodingKey {
        case date
        case needH = "need_h"
        case asleepH = "asleep_h"
        case debtH = "debt_h"
    }

    public init(date: String, needH: Double? = nil, asleepH: Double? = nil, debtH: Double? = nil) {
        self.date = date
        self.needH = needH
        self.asleepH = asleepH
        self.debtH = debtH
    }
}

public struct SleepCoachSummary: Codable, Equatable, Sendable {
    public let available: Bool
    public let baselineH: Double?
    public let strainAddH: Double?
    public let debtH: Double?
    public let debtAddH: Double?
    public let tonightNeedH: Double?
    public let wakeTime: String?
    public let plans: [SleepPlan]?
    public let consistency: SleepConsistency?
    public let series: [SleepCoachDayPoint]?
    public let method: String?
    public let disclaimer: String?

    enum CodingKeys: String, CodingKey {
        case available, plans, consistency, series, method, disclaimer
        case baselineH = "baseline_h"
        case strainAddH = "strain_add_h"
        case debtH = "debt_h"
        case debtAddH = "debt_add_h"
        case tonightNeedH = "tonight_need_h"
        case wakeTime = "wake_time"
    }

    public init(
        available: Bool,
        baselineH: Double? = nil,
        strainAddH: Double? = nil,
        debtH: Double? = nil,
        debtAddH: Double? = nil,
        tonightNeedH: Double? = nil,
        wakeTime: String? = nil,
        plans: [SleepPlan]? = nil,
        consistency: SleepConsistency? = nil,
        series: [SleepCoachDayPoint]? = nil,
        method: String? = nil,
        disclaimer: String? = nil
    ) {
        self.available = available
        self.baselineH = baselineH
        self.strainAddH = strainAddH
        self.debtH = debtH
        self.debtAddH = debtAddH
        self.tonightNeedH = tonightNeedH
        self.wakeTime = wakeTime
        self.plans = plans
        self.consistency = consistency
        self.series = series
        self.method = method
        self.disclaimer = disclaimer
    }
}

public struct SleepPlan: Codable, Identifiable, Equatable, Sendable {
    public var id: String { goal }
    public let goal: String
    public let label: String
    public let sleepH: Double
    public let inBedH: Double
    public let bedtime: String

    enum CodingKeys: String, CodingKey {
        case goal, label, bedtime
        case sleepH = "sleep_h"
        case inBedH = "in_bed_h"
    }

    public init(goal: String, label: String, sleepH: Double, inBedH: Double, bedtime: String) {
        self.goal = goal
        self.label = label
        self.sleepH = sleepH
        self.inBedH = inBedH
        self.bedtime = bedtime
    }
}

public struct SleepConsistencyPoint: Codable, Identifiable, Equatable, Sendable {
    public var id: String { date }
    public let date: String
    public let score: Int?
    public let bedtimeSdMin: Double?
    public let wakeSdMin: Double?

    enum CodingKeys: String, CodingKey {
        case date, score
        case bedtimeSdMin = "bedtime_sd_min"
        case wakeSdMin = "wake_sd_min"
    }
}

public struct SleepConsistency: Codable, Equatable, Sendable {
    public let available: Bool
    public let score: Int?
    public let bedtimeSdMin: Double?
    public let wakeSdMin: Double?
    public let series: [SleepConsistencyPoint]?
    public let method: String?
    public let disclaimer: String?

    enum CodingKeys: String, CodingKey {
        case available, score, series, method, disclaimer
        case bedtimeSdMin = "bedtime_sd_min"
        case wakeSdMin = "wake_sd_min"
    }

    public init(
        available: Bool,
        score: Int?,
        bedtimeSdMin: Double? = nil,
        wakeSdMin: Double? = nil,
        series: [SleepConsistencyPoint]? = nil,
        method: String? = nil,
        disclaimer: String? = nil
    ) {
        self.available = available
        self.score = score
        self.bedtimeSdMin = bedtimeSdMin
        self.wakeSdMin = wakeSdMin
        self.series = series
        self.method = method
        self.disclaimer = disclaimer
    }
}

public struct SportCandidate: Codable, Equatable, Sendable {
    public let sport: String
    public let confidence: Double
    public let source: String?

    public init(sport: String, confidence: Double, source: String? = nil) {
        self.sport = sport
        self.confidence = confidence
        self.source = source
    }
}

public struct WorkoutSummary: Codable, Identifiable, Equatable, Sendable {
    public let id: String
    public let date: String
    public let start: String?
    public let end: String?
    public let startTs: Int?
    public let endTs: Int?
    public let durationMin: Double?
    public let avgHr: Double?
    public let maxHr: Double?
    public let strain: Double?
    public let caloriesKcal: Double?
    public let label: String
    public let autoLabel: String?
    public let customLabel: Bool?
    public let feedbackStatus: String?
    public let confidence: String?
    public let confidenceScore: Double?
    public let candidates: [SportCandidate]?
    public let reason: String?
    public let notes: String?
    public let zones: [String: Double]?
    public let z13Min: Double?
    public let z45Min: Double?
    public let source: String?
    public let stravaUploaded: Bool?
    public let stravaActivityId: Int?

    enum CodingKeys: String, CodingKey {
        case id, date, start, end, strain, label, confidence, candidates, reason, notes, zones, source
        case startTs = "start_ts"
        case endTs = "end_ts"
        case durationMin = "duration_min"
        case avgHr = "avg_hr"
        case maxHr = "max_hr"
        case caloriesKcal = "calories_kcal"
        case autoLabel = "auto_label"
        case customLabel = "custom_label"
        case feedbackStatus = "feedback_status"
        case confidenceScore = "confidence_score"
        case z13Min = "z1_3_min"
        case z45Min = "z4_5_min"
        case stravaUploaded = "strava_uploaded"
        case stravaActivityId = "strava_activity_id"
    }

    public init(
        id: String,
        date: String,
        start: String? = nil,
        end: String? = nil,
        startTs: Int? = nil,
        endTs: Int? = nil,
        durationMin: Double? = nil,
        avgHr: Double? = nil,
        maxHr: Double? = nil,
        strain: Double? = nil,
        caloriesKcal: Double? = nil,
        label: String,
        autoLabel: String? = nil,
        customLabel: Bool? = nil,
        feedbackStatus: String? = nil,
        confidence: String? = nil,
        confidenceScore: Double? = nil,
        candidates: [SportCandidate]? = nil,
        reason: String? = nil,
        notes: String? = nil,
        zones: [String: Double]? = nil,
        z13Min: Double? = nil,
        z45Min: Double? = nil,
        source: String? = nil,
        stravaUploaded: Bool? = nil,
        stravaActivityId: Int? = nil
    ) {
        self.id = id
        self.date = date
        self.start = start
        self.end = end
        self.startTs = startTs
        self.endTs = endTs
        self.durationMin = durationMin
        self.avgHr = avgHr
        self.maxHr = maxHr
        self.strain = strain
        self.caloriesKcal = caloriesKcal
        self.label = label
        self.autoLabel = autoLabel
        self.customLabel = customLabel
        self.feedbackStatus = feedbackStatus
        self.confidence = confidence
        self.confidenceScore = confidenceScore
        self.candidates = candidates
        self.reason = reason
        self.notes = notes
        self.zones = zones
        self.z13Min = z13Min
        self.z45Min = z45Min
        self.source = source
        self.stravaUploaded = stravaUploaded
        self.stravaActivityId = stravaActivityId
    }
}

public struct RespiratoryRatePoint: Codable, Identifiable, Equatable, Sendable {
    public var id: String { date }
    public let date: String
    public let rpm: Double
    public let source: String?

    public init(date: String, rpm: Double, source: String? = nil) {
        self.date = date
        self.rpm = rpm
        self.source = source
    }
}

public struct RespiratoryRateSection: Codable, Equatable, Sendable {
    public let latest: Double?
    public let unit: String?
    public let source: String?
    public let series: [RespiratoryRatePoint]?
    public let method: String?
    public let disclaimer: String?

    public init(
        latest: Double? = nil,
        unit: String? = "rpm",
        source: String? = nil,
        series: [RespiratoryRatePoint]? = nil,
        method: String? = nil,
        disclaimer: String? = nil
    ) {
        self.latest = latest
        self.unit = unit
        self.source = source
        self.series = series
        self.method = method
        self.disclaimer = disclaimer
    }
}

public struct JournalBehaviorDef: Codable, Identifiable, Equatable, Sendable {
    public var id: String { key }
    public let key: String
    public let label: String

    public init(key: String, label: String) {
        self.key = key
        self.label = label
    }
}

public struct JournalOutcomeImpact: Codable, Equatable, Sendable {
    public let label: String?
    public let unit: String?
    public let status: String
    public let nYes: Int?
    public let nNo: Int?
    public let adjustedForStrain: Bool?
    public let effect: Double?
    public let se: Double?
    public let ciLow: Double?
    public let ciHigh: Double?
    public let significant: Bool?

    enum CodingKeys: String, CodingKey {
        case label, unit, status, effect, se, significant
        case nYes = "n_yes"
        case nNo = "n_no"
        case adjustedForStrain = "adjusted_for_strain"
        case ciLow = "ci_low"
        case ciHigh = "ci_high"
    }

    public init(
        label: String? = nil,
        unit: String? = nil,
        status: String,
        nYes: Int? = nil,
        nNo: Int? = nil,
        adjustedForStrain: Bool? = nil,
        effect: Double? = nil,
        se: Double? = nil,
        ciLow: Double? = nil,
        ciHigh: Double? = nil,
        significant: Bool? = nil
    ) {
        self.label = label
        self.unit = unit
        self.status = status
        self.nYes = nYes
        self.nNo = nNo
        self.adjustedForStrain = adjustedForStrain
        self.effect = effect
        self.se = se
        self.ciLow = ciLow
        self.ciHigh = ciHigh
        self.significant = significant
    }
}

public struct JournalBehaviorImpact: Codable, Identifiable, Equatable, Sendable {
    public var id: String { behavior }
    public let behavior: String
    public let label: String
    public let nYes: Int
    public let nNo: Int
    public let status: String
    public let outcomes: [String: JournalOutcomeImpact]

    enum CodingKeys: String, CodingKey {
        case behavior, label, status, outcomes
        case nYes = "n_yes"
        case nNo = "n_no"
    }

    public init(
        behavior: String,
        label: String,
        nYes: Int,
        nNo: Int,
        status: String,
        outcomes: [String: JournalOutcomeImpact]
    ) {
        self.behavior = behavior
        self.label = label
        self.nYes = nYes
        self.nNo = nNo
        self.status = status
        self.outcomes = outcomes
    }
}

public struct JournalImpactSummary: Codable, Equatable, Sendable {
    public let behaviors: [JournalBehaviorImpact]
    public let catalog: [JournalBehaviorDef]?
    public let minGroupN: Int?
    public let minTotalN: Int?
    public let method: String?
    public let disclaimer: String?

    enum CodingKeys: String, CodingKey {
        case behaviors, catalog, method, disclaimer
        case minGroupN = "min_group_n"
        case minTotalN = "min_total_n"
    }

    public init(
        behaviors: [JournalBehaviorImpact] = [],
        catalog: [JournalBehaviorDef]? = nil,
        minGroupN: Int? = 5,
        minTotalN: Int? = 14,
        method: String? = nil,
        disclaimer: String? = nil
    ) {
        self.behaviors = behaviors
        self.catalog = catalog
        self.minGroupN = minGroupN
        self.minTotalN = minTotalN
        self.method = method
        self.disclaimer = disclaimer
    }
}

public struct JournalSection: Codable, Equatable, Sendable {
    public let entries: [JournalEntry]
    public let impact: JournalImpactSummary?

    public init(entries: [JournalEntry], impact: JournalImpactSummary? = nil) {
        self.entries = entries
        self.impact = impact
    }
}

public struct JournalEntry: Codable, Identifiable, Equatable, Sendable {
    public var id: String { "\(date):\(behavior)" }
    public let date: String
    public let behavior: String
    public let label: String
    public let value: Bool
    public let notes: String?
    public let source: String?

    public init(date: String, behavior: String, label: String, value: Bool, notes: String? = nil, source: String? = nil) {
        self.date = date
        self.behavior = behavior
        self.label = label
        self.value = value
        self.notes = notes
        self.source = source
    }
}

public struct RecoveryZoneCounts: Codable, Equatable, Sendable {
    public let green: Int
    public let yellow: Int
    public let red: Int

    public init(green: Int, yellow: Int, red: Int) {
        self.green = green
        self.yellow = yellow
        self.red = red
    }
}

public struct PeriodMetricDelta: Codable, Equatable, Sendable {
    public let current: Double?
    public let previous: Double?
    public let delta: Double?
    public let pctChange: Double?

    enum CodingKeys: String, CodingKey {
        case current, previous, delta
        case pctChange = "pct_change"
    }

    public init(current: Double?, previous: Double?, delta: Double?, pctChange: Double? = nil) {
        self.current = current
        self.previous = previous
        self.delta = delta
        self.pctChange = pctChange
    }
}

public struct PeriodReport: Codable, Equatable, Sendable {
    public let period: String
    public let spanDays: Int?
    public let startDate: String?
    public let endDate: String?
    public let previousStart: String?
    public let previousEnd: String?
    public let daysWithData: Int?
    public let recoveryZones: RecoveryZoneCounts?
    public let metrics: [String: PeriodMetricDelta]?
    public let method: String?
    public let disclaimer: String?

    enum CodingKeys: String, CodingKey {
        case period, metrics, method, disclaimer
        case spanDays = "span_days"
        case startDate = "start_date"
        case endDate = "end_date"
        case previousStart = "previous_start"
        case previousEnd = "previous_end"
        case daysWithData = "days_with_data"
        case recoveryZones = "recovery_zones"
    }

    public init(
        period: String,
        spanDays: Int? = nil,
        startDate: String? = nil,
        endDate: String? = nil,
        previousStart: String? = nil,
        previousEnd: String? = nil,
        daysWithData: Int? = nil,
        recoveryZones: RecoveryZoneCounts? = nil,
        metrics: [String: PeriodMetricDelta]? = nil,
        method: String? = nil,
        disclaimer: String? = nil
    ) {
        self.period = period
        self.spanDays = spanDays
        self.startDate = startDate
        self.endDate = endDate
        self.previousStart = previousStart
        self.previousEnd = previousEnd
        self.daysWithData = daysWithData
        self.recoveryZones = recoveryZones
        self.metrics = metrics
        self.method = method
        self.disclaimer = disclaimer
    }
}

public struct PeriodReportsSection: Codable, Equatable, Sendable {
    public let weekly: PeriodReport?
    public let monthly: PeriodReport?

    public init(weekly: PeriodReport? = nil, monthly: PeriodReport? = nil) {
        self.weekly = weekly
        self.monthly = monthly
    }
}

public struct CycleLogEntry: Codable, Identifiable, Equatable, Sendable {
    public var id: String { startDate }
    public let startDate: String
    public let notes: String?

    enum CodingKeys: String, CodingKey {
        case startDate = "start_date"
        case notes
    }

    public init(startDate: String, notes: String? = nil) {
        self.startDate = startDate
        self.notes = notes
    }
}

public struct CycleInsights: Codable, Equatable, Sendable {
    public let enabled: Bool
    public let available: Bool
    public let cycleDay: Int?
    public let avgCycleLength: Int?
    public let lastPeriodStart: String?
    public let predictedNextPeriod: String?
    public let phase: String?
    public let phaseNote: String?
    public let tempShiftDate: String?
    public let follicularTempC: Double?
    public let latestTempC: Double?
    public let tempDeltaC: Double?
    public let loggedStarts: [CycleLogEntry]?
    public let reason: String?
    public let method: String?
    public let disclaimer: String?

    enum CodingKeys: String, CodingKey {
        case enabled, available, phase, reason, method, disclaimer
        case cycleDay = "cycle_day"
        case avgCycleLength = "avg_cycle_length"
        case lastPeriodStart = "last_period_start"
        case predictedNextPeriod = "predicted_next_period"
        case phaseNote = "phase_note"
        case tempShiftDate = "temp_shift_date"
        case follicularTempC = "follicular_temp_c"
        case latestTempC = "latest_temp_c"
        case tempDeltaC = "temp_delta_c"
        case loggedStarts = "logged_starts"
    }

    public init(
        enabled: Bool,
        available: Bool,
        cycleDay: Int? = nil,
        avgCycleLength: Int? = nil,
        lastPeriodStart: String? = nil,
        predictedNextPeriod: String? = nil,
        phase: String? = nil,
        phaseNote: String? = nil,
        tempShiftDate: String? = nil,
        follicularTempC: Double? = nil,
        latestTempC: Double? = nil,
        tempDeltaC: Double? = nil,
        loggedStarts: [CycleLogEntry]? = nil,
        reason: String? = nil,
        method: String? = nil,
        disclaimer: String? = nil
    ) {
        self.enabled = enabled
        self.available = available
        self.cycleDay = cycleDay
        self.avgCycleLength = avgCycleLength
        self.lastPeriodStart = lastPeriodStart
        self.predictedNextPeriod = predictedNextPeriod
        self.phase = phase
        self.phaseNote = phaseNote
        self.tempShiftDate = tempShiftDate
        self.follicularTempC = follicularTempC
        self.latestTempC = latestTempC
        self.tempDeltaC = tempDeltaC
        self.loggedStarts = loggedStarts
        self.reason = reason
        self.method = method
        self.disclaimer = disclaimer
    }
}

// MARK: - Additional CLI Documents (Alarm, Doctor, Strava, Calibration, Export, Backup, Import, Workouts, Live)

public struct AlarmDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let action: String?
    public let strapName: String?
    public let enabled: Bool?
    public let alarmUnixS: Int?
    public let alarmTime: String?
    public let alarmIso: String?
    public let revision: Int?
    public let alarmId: Int?
    public let result: String?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, action, enabled, revision, result
        case strapName = "strap_name"
        case alarmUnixS = "alarm_unix_s"
        case alarmTime = "alarm_time"
        case alarmIso = "alarm_iso"
        case alarmId = "alarm_id"
    }
}

public struct DoctorCheck: Codable, Identifiable, Equatable, Sendable {
    public let id: String
    public let status: String
    public let message: String
    public let fix: String?

    public init(id: String, status: String, message: String, fix: String? = nil) {
        self.id = id
        self.status = status
        self.message = message
        self.fix = fix
    }
}

public struct DoctorDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let checks: [DoctorCheck]

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, checks
    }
}

public struct StravaStatusDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let action: String?
    public let connected: Bool?
    public let configured: Bool?
    public let clientId: String?
    public let athleteId: Int?
    public let athleteName: String?
    public let scope: String?
    public let expiresAt: Int?
    public let uploadedCount: Int?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, action, connected, configured, scope
        case clientId = "client_id"
        case athleteId = "athlete_id"
        case athleteName = "athlete_name"
        case expiresAt = "expires_at"
        case uploadedCount = "uploaded_count"
    }
}

public struct CalibrationDocument: Codable, Equatable, Sendable {
    public let version: Int?
    public let active: Bool
    public let reason: String?
    public let weights: [Double]?
    public let priorWeights: [Double]?
    public let baselineWindow: Int?
    public let daysUsed: Int?
    public let trainDays: Int?
    public let testDays: Int?
    public let personalMae: Double?
    public let personalCorr: Double?
    public let defaultMae: Double?
    public let defaultCorr: Double?
    public let rhrOffset: Double?
    public let rhrOffsetSource: String?
    public let hrvScale: Double?
    public let hrvScaleSource: String?
    public let overlapDays: Int?
    public let fittedAt: Double?
    public let dateRange: [String]?

    enum CodingKeys: String, CodingKey {
        case version, active, reason, weights
        case priorWeights = "prior_weights"
        case baselineWindow = "baseline_window"
        case daysUsed = "days_used"
        case trainDays = "train_days"
        case testDays = "test_days"
        case personalMae = "personal_mae"
        case personalCorr = "personal_corr"
        case defaultMae = "default_mae"
        case defaultCorr = "default_corr"
        case rhrOffset = "rhr_offset"
        case rhrOffsetSource = "rhr_offset_source"
        case hrvScale = "hrv_scale"
        case hrvScaleSource = "hrv_scale_source"
        case overlapDays = "overlap_days"
        case fittedAt = "fitted_at"
        case dateRange = "date_range"
    }
}

public struct ExportDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let format: String?
    public let count: Int?
    public let files: [String]?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, format, count, files
    }
}

public struct BackupDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let path: String?
    public let sizeBytes: Int?
    public let kept: Int?
    public let pruned: [String]?
    public let createdAt: String?
    public let integrityOk: Bool?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, path, kept, pruned
        case sizeBytes = "size_bytes"
        case createdAt = "created_at"
        case integrityOk = "integrity_ok"
    }
}

public struct ImportCounts: Codable, Equatable, Sendable {
    public let cycles: Int
    public let sleeps: Int
    public let workouts: Int
    public let journal: Int
}

public struct ImportDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let counts: ImportCounts?
    public let firstDate: String?
    public let lastDate: String?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, counts
        case firstDate = "first_date"
        case lastDate = "last_date"
    }
}

public struct WorkoutFeedbackResult: Codable, Equatable, Sendable {
    public let workoutId: String
    public let status: String?
    public let label: String?
    public let notes: String?
    public let mergedInto: String?

    enum CodingKeys: String, CodingKey {
        case status, label, notes
        case workoutId = "workout_id"
        case mergedInto = "merged_into"
    }
}

public struct LiveEvent: Codable, Equatable, Sendable {
    public let type: String
    public let phase: String?
    public let running: Bool?
    public let strapName: String?
    public let t: Double?
    public let bpm: Int?
    public let rrMs: [Int]?
    public let error: CLIErrorPayload?

    enum CodingKeys: String, CodingKey {
        case type, phase, running, t, bpm, error
        case strapName = "strap_name"
        case rrMs = "rr_ms"
    }

    public init(
        type: String,
        phase: String? = nil,
        running: Bool? = nil,
        strapName: String? = nil,
        t: Double? = nil,
        bpm: Int? = nil,
        rrMs: [Int]? = nil,
        error: CLIErrorPayload? = nil
    ) {
        self.type = type
        self.phase = phase
        self.running = running
        self.strapName = strapName
        self.t = t
        self.bpm = bpm
        self.rrMs = rrMs
        self.error = error
    }
}
